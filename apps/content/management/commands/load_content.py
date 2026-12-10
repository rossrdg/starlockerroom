"""manage.py load_content [--check] [--require-media]

Reads data/content/ and data/rewards.toml and makes the database match them.
Running it twice changes nothing. One broken file means nothing is loaded.

--check validates the files and touches no database. Missing video files are
reported but do not fail it, because the clips live outside the repository and
CI will never have them. --require-media turns a missing video into a failure,
for the checklist before a pilot. The rewards' pictures and a reward unlocked
by clips while no video exists are warnings in the same way (slice 7).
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
            f"{verb}: {report.days} дни, {report.clips} клипа, {report.habits} навика, "
            f"{report.heroes} героя, {report.items} предмета, {report.stickers} стикера, "
            f"{report.figures} фигури."
        )
        self._reward_warnings(report)

        if report.missing_videos:
            message = "Липсващи видео файлове: " + ", ".join(sorted(report.missing_videos))
            if options["require_media"]:
                raise CommandError(message)
            self.stdout.write(self.style.WARNING(message))
            self.stdout.write("Клипът за тези дни няма да се показва, докато видеото липсва.")

    def _reward_warnings(self, report: Any) -> None:
        found = report.rewards
        if found.clips_without_videos:
            self.stdout.write(
                self.style.WARNING(
                    "Награди с условие клипове, а видео няма нито едно - никое дете не може "
                    "да ги вземе: " + ", ".join(found.clips_without_videos)
                )
            )
        if found.missing_art or found.unchecked_art:
            self.stdout.write(
                self.style.WARNING(
                    f"Картинки: {len(found.missing_art)} липсват, "
                    f"{len(found.unchecked_art)} не са проверени. Списъкът: "
                    "manage.py check_art --missing. Дотогава детето вижда плочка."
                )
            )
