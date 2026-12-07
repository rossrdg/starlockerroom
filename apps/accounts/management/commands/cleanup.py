"""Deletes what has outlived its purpose. Meant to run daily (cron, once hosted).

    manage.py cleanup
    manage.py cleanup --dry-run    # only counts: sends nothing, deletes nothing

- accounts whose email was never confirmed, after UNVERIFIED_ACCOUNT_MAX_AGE,
  together with their consent records (no proof stays: it never counted);
- attempt and sent-email records, after ATTEMPT_RECORD_MAX_AGE;
- inactive accounts: warnings by email before INACTIVE_ACCOUNT_MAX_AGE runs
  out, deletion only after the last warning is old enough (slice 6);
- what is left of the consent of deleted accounts, after CONSENT_PROOF_MAX_AGE.
"""

from __future__ import annotations

from typing import Any

from django.core.management.base import BaseCommand, CommandParser

from apps.accounts.services import cleanup
from config import clock


class Command(BaseCommand):
    help = (
        "Delete unconfirmed accounts, old attempt records and old consent proofs; "
        "warn, then delete, inactive accounts."
    )

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Only count what would happen: no email is sent, nothing is deleted.",
        )

    def handle(self, *args: Any, **options: Any) -> None:
        dry_run = options["dry_run"]
        report = cleanup(clock.now(), dry_run=dry_run)
        prefix = "Dry run - would have: " if dry_run else ""
        self.stdout.write(
            f"{prefix}deleted {report.unverified} unconfirmed account(s), "
            f"{report.attempts} attempt record(s), {report.proofs} old consent proof(s); "
            f"warned {report.warned} inactive account(s), deleted {report.deleted}."
        )
        if report.failed:
            self.stderr.write(
                f"{report.failed} inactivity warning(s) could not be sent; "
                "they are tried again on the next run and nothing is deleted meanwhile."
            )
