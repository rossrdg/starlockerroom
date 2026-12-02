"""Behaviour 1: the app refuses to start without a required variable, and names it."""

from __future__ import annotations

import pytest
from django.core.exceptions import ImproperlyConfigured

from config import env


def test_missing_required_variable_names_itself(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SLR_TEST_VARIABLE", raising=False)
    with pytest.raises(ImproperlyConfigured) as error:
        env.required("SLR_TEST_VARIABLE")
    assert "SLR_TEST_VARIABLE" in str(error.value)


def test_empty_required_variable_counts_as_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SLR_TEST_VARIABLE", "")
    with pytest.raises(ImproperlyConfigured):
        env.required("SLR_TEST_VARIABLE")


@pytest.mark.parametrize("raw", ["true", "1", "yes", "on", "TRUE"])
def test_boolean_true_spellings(monkeypatch: pytest.MonkeyPatch, raw: str) -> None:
    monkeypatch.setenv("SLR_TEST_BOOL", raw)
    assert env.required_bool("SLR_TEST_BOOL") is True


@pytest.mark.parametrize("raw", ["false", "0", "no", "off"])
def test_boolean_false_spellings(monkeypatch: pytest.MonkeyPatch, raw: str) -> None:
    monkeypatch.setenv("SLR_TEST_BOOL", raw)
    assert env.required_bool("SLR_TEST_BOOL") is False


def test_boolean_rejects_nonsense(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SLR_TEST_BOOL", "maybe")
    with pytest.raises(ImproperlyConfigured):
        env.required_bool("SLR_TEST_BOOL")


def test_application_refuses_to_start_without_database_name(start_app) -> None:
    finished = start_app(DB_NAME=None)
    assert finished.returncode != 0
    assert "DB_NAME" in finished.stderr
    assert "Traceback" not in finished.stderr.split("ImproperlyConfigured")[-1]


def test_application_refuses_to_start_without_video_directory(start_app) -> None:
    finished = start_app(CONTENT_VIDEO_DIR=None)
    assert finished.returncode != 0
    assert "CONTENT_VIDEO_DIR" in finished.stderr


def test_application_starts_when_video_directory_is_missing_on_disk(start_app) -> None:
    """The clips live outside the repo: a missing folder is no reason not to start."""
    finished = start_app(CONTENT_VIDEO_DIR="/nonexistent/starlockerroom-media/clips")
    assert finished.returncode == 0, finished.stderr
