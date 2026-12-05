"""Helpers shared by the skeleton tests."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def start_app():
    """Try to start Django in a separate process with a patched environment.

    Returns the finished process, so a test can assert both that the
    application refused to start and what it said about why.
    """

    def _start(**overrides: str | None) -> subprocess.CompletedProcess[str]:
        environment = dict(os.environ)
        for name, value in overrides.items():
            if value is None:
                environment.pop(name, None)
            else:
                environment[name] = value
        environment["DJANGO_SETTINGS_MODULE"] = "config.settings"
        return subprocess.run(
            [sys.executable, "-c", "import django; django.setup()"],
            cwd=ROOT,
            env=environment,
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )

    return _start


# --- Parent accounts (slice 4a) ------------------------------------------------

#: A password that passes every validator: 15+ characters, a phrase with spaces.
GOOD_PASSWORD = "зелена топка на прозореца"


class FakeClock:
    """Stands in for config.clock.now; `advance` walks time forward."""

    def __init__(self) -> None:
        import datetime as dt
        from zoneinfo import ZoneInfo

        self.moment = dt.datetime(2026, 12, 4, 18, 0, tzinfo=ZoneInfo("Europe/Sofia"))

    def now(self):
        return self.moment

    def advance(self, **delta: float) -> None:
        import datetime as dt

        self.moment += dt.timedelta(**delta)


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> FakeClock:
    from config import clock as real_clock

    fake = FakeClock()
    monkeypatch.setattr(real_clock, "now", fake.now)
    return fake


@pytest.fixture
def open_registration(settings) -> None:
    """The legal texts are drafts; tests run with DEBUG off, like production."""
    settings.SERVE_DRAFT_LEGAL_TEXTS = True


@pytest.fixture
def parent(django_user_model, clock: FakeClock):
    """A confirmed, active parent."""
    return django_user_model.objects.create_user(
        "parent@example.com", GOOD_PASSWORD, is_active=True, email_verified_at=clock.now()
    )


@pytest.fixture(autouse=True)
def plain_http(settings) -> None:
    """CI runs with DEBUG off, which turns on the HTTPS redirect for every request.

    The test client speaks plain HTTP; the redirect itself is checked by
    `check --deploy` and by the cookie test in a fresh process.
    """
    settings.SECURE_SSL_REDIRECT = False


# --- Children (slice 4b) -------------------------------------------------------


@pytest.fixture
def make_parent(django_user_model, clock: FakeClock):
    """Another confirmed parent, by email."""

    def _make(email: str):
        return django_user_model.objects.create_user(
            email, GOOD_PASSWORD, is_active=True, email_verified_at=clock.now()
        )

    return _make


@pytest.fixture
def child_and_code(parent):
    """A child of `parent`, with its code in clear (as shown once to the parent)."""
    from apps.accounts import services

    return services.create_child(parent)
