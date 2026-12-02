"""The one clock of the application.

Nothing calls ``datetime.now()`` directly: the daily cycle, the streak and the
day boundary all depend on the time, so the time has to be something a test can
hand in. Everything else calls :func:`now`.

``FAKE_NOW`` exists for local work and for walking through 30 days by hand. It
is honoured only while ``DEBUG`` is on; with ``DEBUG`` off and ``FAKE_NOW`` set,
the application refuses to start (see ``config.settings``).
"""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from django.conf import settings

TIMEZONE = ZoneInfo("Europe/Sofia")


def now() -> datetime:
    """Return the current moment, as an aware datetime in Europe/Sofia."""
    fake = getattr(settings, "FAKE_NOW", None)
    if fake is not None and settings.DEBUG:
        return fake
    return datetime.now(tz=TIMEZONE)


def game_day(moment: datetime | None = None) -> datetime:
    """Return ``moment`` (default: :func:`now`) in the game's own timezone.

    The day boundary is local midnight in Europe/Sofia, not UTC midnight: a
    child who finishes the evening phase at 23:30 has finished it today.
    """
    moment = moment or now()
    return moment.astimezone(TIMEZONE)
