"""System checks of the accounts app, run by `manage.py check` (and so in CI)."""

from __future__ import annotations

from typing import Any

from django.conf import settings
from django.core import checks

from apps.accounts import nicknames


@checks.register()
def nickname_words(app_configs: Any = None, **kwargs: Any) -> list[checks.CheckMessage]:
    """A broken data/nicknames.toml would only show when a parent adds a child."""
    try:
        nicknames.load(settings.NICKNAMES_PATH)
    except nicknames.NicknameError as error:
        return [
            checks.Error(f"data/nicknames.toml: {problem}", id="accounts.E001")
            for problem in error.problems
        ]
    return []


@checks.register(checks.Tags.security, deploy=True)
def site_url_is_https(app_configs: Any = None, **kwargs: Any) -> list[checks.CheckMessage]:
    """The links in the emails of `cleanup` must not send a parent to plain http.

    A deploy check, not a refusal to start: locally SITE_URL is
    http://127.0.0.1:8000 also when DEBUG is switched off for a test.
    """
    if settings.SITE_URL.startswith("https://"):
        return []
    return [
        checks.Warning(
            f"SITE_URL is {settings.SITE_URL!r}; in production it must be https.",
            id="accounts.W001",
        )
    ]
