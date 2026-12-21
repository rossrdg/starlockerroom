"""manage.py load_content [--check]

Reads data/content/ and data/rewards.toml and makes the database match them.
Running it twice changes nothing. One broken file means nothing is loaded.

--check validates the files and touches no database. Missing or unchecked
pictures of the rewards are reported but do not fail it (slice 7): CI has no
pictures to judge.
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
            f"{verb}: {report.days} дни, {report.habits} навика, "
            f"{report.activities} дейности, {report.rules} правила, "
            f"{report.games} игри, "
            f"{report.heroes} героя, {report.items} предмета, {report.stickers} стикера, "
            f"{report.figures} фигури."
        )
        self._reward_warnings(report)
        if report.unchecked_games:
            self.stdout.write(
                self.style.WARNING(
                    f"Игри: {report.unchecked_games} не са проверени (manage.py check_game). "
                    "Дотогава детето не ги вижда."
                )
            )

    def _reward_warnings(self, report: Any) -> None:
        found = report.rewards
        if found.missing_art or found.unchecked_art:
            self.stdout.write(
                self.style.WARNING(
                    f"Картинки: {len(found.missing_art)} липсват, "
                    f"{len(found.unchecked_art)} не са проверени. Списъкът: "
                    "manage.py check_art --missing. Дотогава детето вижда плочка."
                )
            )
