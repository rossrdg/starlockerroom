"""Reading configuration from the environment.

Every variable the project reads goes through this module, so that:

* a missing required variable stops the application at startup with a clear
  message instead of a stack trace deep inside Django, and
* ``tests/test_env_example.py`` can compare what the code reads with what
  ``.env.example`` documents.

No third-party configuration library: ``uv run --env-file .env`` (and the
PyCharm run configuration) put the values into the environment.
"""

from __future__ import annotations

import os

from django.core.exceptions import ImproperlyConfigured

#: Names of every variable read through this module, in order of first access.
#: Filled in while ``config.settings`` is imported.
READ_VARIABLES: list[str] = []

#: Subset of :data:`READ_VARIABLES` that the application cannot start without.
REQUIRED_VARIABLES: list[str] = []

_MISSING = object()


def _record(name: str, *, required: bool) -> None:
    if name not in READ_VARIABLES:
        READ_VARIABLES.append(name)
    if required and name not in REQUIRED_VARIABLES:
        REQUIRED_VARIABLES.append(name)


def required(name: str) -> str:
    """Return the value of ``name`` or refuse to start."""
    _record(name, required=True)
    value = os.environ.get(name, _MISSING)
    if value is _MISSING or value == "":
        raise ImproperlyConfigured(
            f"Required environment variable {name} is not set. "
            f"See .env.example; locally run scripts/dev.py setup."
        )
    return value


def optional(name: str, default: str = "") -> str:
    """Return the value of ``name`` or ``default``."""
    _record(name, required=False)
    return os.environ.get(name) or default


def required_bool(name: str) -> bool:
    raw = required(name).strip().lower()
    if raw in {"1", "true", "yes", "on"}:
        return True
    if raw in {"0", "false", "no", "off"}:
        return False
    raise ImproperlyConfigured(
        f"Environment variable {name} must be a boolean (true/false), got {raw!r}."
    )


def required_list(name: str) -> list[str]:
    return [part.strip() for part in required(name).split(",") if part.strip()]
