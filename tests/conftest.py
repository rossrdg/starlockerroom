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
