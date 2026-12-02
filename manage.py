#!/usr/bin/env python
"""Django's command-line utility for administrative tasks."""

import os
import sys


def main() -> None:
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    try:
        from django.core.management import execute_from_command_line
    except ImportError as exc:  # pragma: no cover - only hit without dependencies
        raise ImportError(
            "Couldn't import Django. Is the virtual environment active? Run scripts/dev.py setup."
        ) from exc
    execute_from_command_line(sys.argv)


if __name__ == "__main__":
    main()
