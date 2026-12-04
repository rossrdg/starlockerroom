"""Deletes what has outlived its purpose. Meant to run daily (cron, once hosted).

    manage.py cleanup

- accounts whose email was never confirmed, after UNVERIFIED_ACCOUNT_MAX_AGE,
  together with their consent records;
- attempt and sent-email records, after ATTEMPT_RECORD_MAX_AGE.
"""

from __future__ import annotations

from typing import Any

from django.core.management.base import BaseCommand

from apps.accounts.services import cleanup
from config import clock


class Command(BaseCommand):
    help = "Delete unconfirmed accounts and old attempt records."

    def handle(self, *args: Any, **options: Any) -> None:
        accounts, attempts = cleanup(clock.now())
        self.stdout.write(
            f"Deleted {accounts} unconfirmed account(s), {attempts} attempt record(s)."
        )
