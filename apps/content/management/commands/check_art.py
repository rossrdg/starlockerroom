"""manage.py check_art <id> --by "Име"   |   manage.py check_art --missing

The only thing in the project that may mark a picture as checked against
docs/art-checklist.md. It writes art_checked_by, art_checked_on and the SHA-256
of the file as it stands into data/rewards.toml, and reloads the content.

Run by the owner, after looking at the picture on a phone and going through the
checklist. Never by an assistant (CLAUDE.md; a test holds that nothing else in
the code calls it), and never to "fix" a picture that went unchecked after the
file changed - that is the check working.

--missing lists every picture that is not there yet or not checked, with the
folder and the size in pixels it has to have: the artist's worklist, made from
the catalogue instead of copied into a document.
"""

from __future__ import annotations

import re
from typing import Any

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.content import art
from apps.content.loading import ContentError
from apps.content.models import DefaultLayer, Figure, Hero, Reward
from apps.content.rewards import (
    ACCESSORY_FOLDER,
    BACKGROUND_FOLDER,
    FIGURE_FOLDER,
    STICKER_FOLDER,
)
from apps.content.services import load_content

#: The sizes are decided in decisions.md, slice 7; scripts/check_images.py holds them.
LAYER_SIZE = "768x1024"
STICKER_SIZE = "512x512"

ID_LINE = re.compile(r'^\s*id\s*=\s*"(?P<id>[^"]*)"\s*$')
ART_LINE = re.compile(r"^\s*(?P<key>art_checked_by|art_checked_on|art_hash)\s*=")


def requirement(path: str) -> str:
    if path.startswith(STICKER_FOLDER):
        return f"{STICKER_SIZE}, прозрачност по желание"
    if path.startswith(BACKGROUND_FOLDER):
        return f"{LAYER_SIZE}, без прозрачност"
    if path.startswith(ACCESSORY_FOLDER):
        return f"{LAYER_SIZE}, прозрачен фон, само аксесоарът, на мястото си върху този герой"
    if path.startswith(FIGURE_FOLDER):
        return f"{LAYER_SIZE}, прозрачен фон, героят облечен, на мястото на образеца"
    return f"{LAYER_SIZE}, прозрачен фон, нарисуван на мястото си върху платното"


def write_check(text: str, content_id: str, values: dict[str, str]) -> str:
    """Replace the three art_checked lines of the entry with ``content_id``.

    Only those lines change; comments, order and everything else in the file
    stay as the owner wrote them.
    """
    lines = text.splitlines(keepends=True)
    start = next(
        (i for i, line in enumerate(lines) if (m := ID_LINE.match(line)) and m["id"] == content_id),
        None,
    )
    if start is None:
        raise CommandError(f'Не намирам id = "{content_id}" в {settings.REWARDS_PATH}.')
    replaced: set[str] = set()
    for index in range(start + 1, len(lines)):
        if lines[index].lstrip().startswith("[["):
            break
        match = ART_LINE.match(lines[index])
        if match:
            key = match["key"]
            ending = "\n" if lines[index].endswith("\n") else ""
            lines[index] = f'{key} = "{values[key]}"{ending}'
            replaced.add(key)
    missing = set(values) - replaced
    if missing:
        raise CommandError(f"{content_id}: липсват редовете {', '.join(sorted(missing))}.")
    return "".join(lines)


class Command(BaseCommand):
    help = "Маркира картинка на награда като проверена (единственият начин това да се случи)."

    def add_arguments(self, parser: Any) -> None:
        parser.add_argument("content_id", nargs="?", help="id на героя, предмета или стикера.")
        parser.add_argument("--by", help="Кой е минал списъка docs/art-checklist.md.")
        parser.add_argument(
            "--missing", action="store_true", help="Само изброява липсващите и непроверените."
        )

    def handle(self, *args: Any, **options: Any) -> None:
        try:
            load_content()
        except ContentError as error:
            for problem in error.problems:
                self.stderr.write(self.style.ERROR(problem))
            raise CommandError("Поправи файловете, преди да проверяваш картинки.") from error

        if options["missing"]:
            self._missing()
            return

        content_id = (options["content_id"] or "").strip()
        reviewer = (options["by"] or "").strip()
        if not content_id or not reviewer:
            raise CommandError('Нужни са id и --by "Име" (или само --missing).')

        entry: Hero | Reward | Figure | DefaultLayer | None = (
            Hero.objects.filter(content_id=content_id).first()
            or Reward.objects.filter(content_id=content_id).exclude(art="").first()
            or Figure.objects.filter(content_id=content_id).first()
            or DefaultLayer.objects.filter(content_id=content_id).first()
        )
        if entry is None:
            raise CommandError(
                f"Няма герой, предмет, стикер или фигура {content_id}. "
                "Екипът и аксесоарът се проверяват по фигурите си (<предмет>-<герой>)."
            )
        digest = art.file_hash(entry.art)
        if digest is None:
            raise CommandError(
                f"Липсва файл static/{entry.art}. Проверява се картинка, не празно място."
            )

        from config import clock

        today = clock.game_day().date().isoformat()
        path = settings.REWARDS_PATH
        text = path.read_text(encoding="utf-8")
        values = {"art_checked_by": reviewer, "art_checked_on": today, "art_hash": digest}
        path.write_text(write_check(text, content_id, values), encoding="utf-8", newline="")

        load_content()
        self.stdout.write(
            self.style.SUCCESS(
                f"Картинката на {content_id} е отбелязана като проверена от {reviewer} на {today}."
            )
        )

    def _missing(self) -> None:
        entries: list[Hero | Reward | Figure | DefaultLayer] = [
            *Hero.objects.all(),
            *Reward.objects.exclude(art=""),
            *Figure.objects.select_related("item"),
            *DefaultLayer.objects.all(),
        ]
        rows = []
        for entry in entries:
            if not entry.art_present:
                rows.append((entry, "липсва"))
            elif not entry.art_is_checked:
                rows.append((entry, "не е проверена"))
        for entry, state in rows:
            self.stdout.write(
                f"{entry.content_id}: static/{entry.art} - {state} ({requirement(entry.art)})"
            )
        self.stdout.write(f"Общо {len(rows)} от {len(entries)} картинки чакат.")
