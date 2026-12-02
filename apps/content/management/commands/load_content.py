"""manage.py load_content [--check] [--require-media]

Reads data/content/ and makes the database match it. Running it twice changes
nothing. One broken file means nothing is loaded.

--check validates the files and touches no database. Missing video files are
reported but do not fail it, because the clips live outside the repository and
CI will never have them. --require-media turns a missing video into a failure,
for the checklist before a pilot.
"""

from __future__ import annotations

from typing import Any

from django.core.management.base import BaseCommand, CommandError

from apps.content.loading import ContentError
from apps.content.services import check_content, load_content


class Command(BaseCommand):
    help = "Зарежда съдържанието от data/content/ в базата (идемпотентно)."

    def add_arguments(self, parser: Any) -> None:
        parser.add_argument(
            "--check",
            action="store_true",
            help="Само проверява файловете, без да пише в базата.",
        )
        parser.add_argument(
            "--require-media",
            action="store_true",
            help="Липсващо видео е грешка, а не предупреждение.",
        )

    def handle(self, *args: Any, **options: Any) -> None:
        try:
            report = check_content() if options["check"] else load_content()
        except ContentError as error:
            for problem in error.problems:
                self.stderr.write(self.style.ERROR(problem))
            raise CommandError(
                f"Съдържанието не е заредено: {len(error.problems)} проблем(а)."
            ) from error

        verb = "Проверени" if options["check"] else "Заредени"
        self.stdout.write(
            f"{verb}: {report.days} дни, {report.clips} клипа, {report.habits} навика."
        )

        if report.missing_videos:
            message = "Липсващи видео файлове: " + ", ".join(sorted(report.missing_videos))
            if options["require_media"]:
                raise CommandError(message)
            self.stdout.write(self.style.WARNING(message))
            self.stdout.write("Следобедната фаза за тези дни ще показва надпис вместо плейър.")
