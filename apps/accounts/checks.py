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
