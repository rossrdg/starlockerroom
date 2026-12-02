"""Behaviour 3: the clock comes from outside, in Europe/Sofia, and is fakeable only in dev."""

from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

from django.test import override_settings

from config import clock

SOFIA = ZoneInfo("Europe/Sofia")


def test_now_is_timezone_aware_and_in_sofia() -> None:
    moment = clock.now()
    assert moment.tzinfo is not None
    assert moment.utcoffset() == dt.datetime.now(tz=SOFIA).utcoffset()


@override_settings(DEBUG=True, FAKE_NOW=dt.datetime(2026, 12, 2, 7, 30, tzinfo=SOFIA))
def test_fake_now_is_honoured_in_development() -> None:
    assert clock.now() == dt.datetime(2026, 12, 2, 7, 30, tzinfo=SOFIA)


@override_settings(DEBUG=False, FAKE_NOW=dt.datetime(2026, 12, 2, 7, 30, tzinfo=SOFIA))
def test_fake_now_is_ignored_when_debug_is_off() -> None:
    assert clock.now() != dt.datetime(2026, 12, 2, 7, 30, tzinfo=SOFIA)


def test_game_day_converts_to_sofia() -> None:
    utc_evening = dt.datetime(2026, 12, 2, 22, 30, tzinfo=dt.UTC)
    assert clock.game_day(utc_evening).date() == dt.date(2026, 12, 3)


def test_application_refuses_to_start_with_fake_now_in_production(start_app) -> None:
    finished = start_app(DJANGO_DEBUG="false", FAKE_NOW="2026-12-02T07:30:00")
    assert finished.returncode != 0
    assert "FAKE_NOW" in finished.stderr


def test_application_refuses_a_malformed_fake_now(start_app) -> None:
    finished = start_app(DJANGO_DEBUG="true", FAKE_NOW="вчера сутринта")
    assert finished.returncode != 0
    assert "FAKE_NOW" in finished.stderr
