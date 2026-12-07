"""Behaviour 2: every variable the code reads is documented in .env.example."""

from __future__ import annotations

from pathlib import Path

from django.conf import settings

ROOT = Path(__file__).resolve().parent.parent
ENV_EXAMPLE = ROOT / ".env.example"


def documented_variables() -> set[str]:
    names = set()
    for raw in ENV_EXAMPLE.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        names.add(line.split("=", 1)[0].strip())
    return names


def test_every_read_variable_is_documented() -> None:
    missing = sorted(set(settings.ENV_VARIABLES_READ) - documented_variables())
    assert not missing, f"Read by the code but missing from .env.example: {', '.join(missing)}"


def test_env_example_documents_nothing_unused() -> None:
    unused = sorted(documented_variables() - set(settings.ENV_VARIABLES_READ))
    assert not unused, f"Documented in .env.example but never read: {', '.join(unused)}"


def test_required_variables_are_known() -> None:
    """Guard against a required variable quietly becoming optional."""
    assert set(settings.ENV_VARIABLES_REQUIRED) == {
        "DJANGO_SECRET_KEY",
        "DJANGO_DEBUG",
        "DJANGO_ALLOWED_HOSTS",
        "SITE_URL",
        "DB_NAME",
        "DB_USER",
        "DB_PASSWORD",
        "DB_HOST",
        "DB_PORT",
        "CONTENT_VIDEO_DIR",
    }
