"""manage.py verify_content --day N --by "Име"

The only thing in the whole project that may mark content as verified. It
writes reviewed_by, reviewed_on and the hash of the text as it stands into the
TOML file itself, because the file is the source of truth, and then reloads.

Run by the owner, after reading the text. Never by an assistant, and never to
"fix" a day that has gone unverified after an edit - that is the warning
working, not a problem to clear.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.content.loading import ContentError
from apps.content.models import Day
from apps.content.services import load_content

REVIEW_BLOCK = re.compile(
    r'\[review\]\s*\nreviewed_by\s*=\s*".*?"\s*\nreviewed_on\s*=\s*".*?"\s*\nreviewed_hash\s*=\s*".*?"\s*',
    re.DOTALL,
)


class Command(BaseCommand):
    help = "Маркира ден като проверен (единственият начин това да се случи)."

    def add_arguments(self, parser: Any) -> None:
        parser.add_argument("--day", type=int, required=True, help="Номер на деня.")
        parser.add_argument("--by", required=True, help="Кой е прочел и сверил текста.")

    def handle(self, *args: Any, **options: Any) -> None:
        from config import clock

        number: int = options["day"]
        reviewer: str = options["by"].strip()
        if not reviewer:
            raise CommandError("--by не може да е празно.")

        try:
            load_content()
        except ContentError as error:
            for problem in error.problems:
                self.stderr.write(self.style.ERROR(problem))
            raise CommandError("Поправи файловете, преди да проверяваш дни.") from error

        day = Day.objects.filter(number=number).first()
        if day is None:
            raise CommandError(f"Няма ден {number}.")
        if not day.sources:
            raise CommandError(f"Ден {number} няма източници. Проверен ден без източници не става.")

        path = Path(settings.CONTENT_DAYS_DIR) / f"day-{number:02d}.toml"
        if not path.is_file():
            raise CommandError(f"Липсва файл {path}.")

        digest = day.current_hash
        today = clock.game_day().date().isoformat()
        block = (
            "[review]\n"
            f'reviewed_by = "{reviewer}"\n'
            f'reviewed_on = "{today}"\n'
            f'reviewed_hash = "{digest}"\n'
        )
        text = path.read_text(encoding="utf-8")
        if not REVIEW_BLOCK.search(text):
            raise CommandError(f"Не намирам блока [review] в {path}.")
        path.write_text(REVIEW_BLOCK.sub(block, text, count=1), encoding="utf-8")

        load_content()
        self.stdout.write(
            self.style.SUCCESS(f"Ден {number} е отбелязан като проверен от {reviewer} на {today}.")
        )
