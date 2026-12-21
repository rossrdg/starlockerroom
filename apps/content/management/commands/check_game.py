"""manage.py check_game <id> --by "Име"

The only thing in the project that may mark a football game as checked. It
writes checked_by, checked_on and the hash of the game as it stands - its card
(name, description, day, rule) and every byte of its HTML file - into
data/content/games.toml, and reloads the content.

Run by the owner, after playing the game on a phone. Never by an assistant
(CLAUDE.md; .claude/settings.json denies it and a test holds that nothing else
in the code calls it), and never to "fix" a game that went unchecked after its
file changed - that is the check working.
"""

from __future__ import annotations

import re
from typing import Any

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.content.loading import ContentError
from apps.content.models import Game
from apps.content.services import load_content

ID_LINE = re.compile(r'^\s*id\s*=\s*"(?P<id>[^"]*)"\s*$')
CHECK_LINE = re.compile(r"^\s*(?P<key>checked_by|checked_on|checked_hash)\s*=")


def write_check(text: str, content_id: str, values: dict[str, str]) -> str:
    """Replace the three checked_* lines of the [[game]] with ``content_id``.

    Only those lines change; comments, order and everything else in the file
    stay as the owner wrote them.
    """
    lines = text.splitlines(keepends=True)
    start = next(
        (i for i, line in enumerate(lines) if (m := ID_LINE.match(line)) and m["id"] == content_id),
        None,
    )
    if start is None:
        raise CommandError(f'Не намирам id = "{content_id}" в games.toml.')
    replaced: set[str] = set()
    for index in range(start + 1, len(lines)):
        if lines[index].lstrip().startswith("[["):
            break
        match = CHECK_LINE.match(lines[index])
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
    help = "Маркира футболна игра като проверена (единственият начин това да се случи)."

    def add_arguments(self, parser: Any) -> None:
        parser.add_argument("content_id", help="id на играта от data/content/games.toml.")
        parser.add_argument("--by", required=True, help="Кой е изиграл и проверил играта.")

    def handle(self, *args: Any, **options: Any) -> None:
        reviewer = options["by"].strip()
        content_id = options["content_id"].strip()
        if not reviewer:
            raise CommandError("--by не може да е празно.")
        try:
            load_content()
        except ContentError as error:
            for problem in error.problems:
                self.stderr.write(self.style.ERROR(problem))
            raise CommandError("Поправи файловете, преди да проверяваш игри.") from error

        game = Game.objects.filter(content_id=content_id).first()
        if game is None:
            raise CommandError(f"Няма игра {content_id}.")

        from config import clock

        today = clock.game_day().date().isoformat()
        path = settings.CONTENT_DIR / "games.toml"
        text = path.read_text(encoding="utf-8")
        values = {"checked_by": reviewer, "checked_on": today, "checked_hash": game.current_hash}
        path.write_text(write_check(text, content_id, values), encoding="utf-8", newline="")

        load_content()
        self.stdout.write(
            self.style.SUCCESS(
                f"Играта {content_id} (картата и целият файл) е отбелязана като проверена "
                f"от {reviewer} на {today}."
            )
        )
