"""Behaviours 9, 10, 11, 12: what "verified" means and who may say it."""

from __future__ import annotations

import datetime as dt
import re
import shutil
from pathlib import Path

import pytest
from django.conf import settings
from django.core.management import CommandError, call_command

from apps.content.loading import ContentError, read_content
from apps.content.models import Day
from apps.content.services import days_for_child, load_content

pytestmark = pytest.mark.django_db

REAL_CONTENT = Path(settings.CONTENT_DIR)
#: The stats "Днес тренирах" may feed (game.toml, training.skills).
SKILLS = settings.GAME["training"]["skills"]


REVIEW_BLOCK = re.compile(r"^\[review\]\n.*\Z", re.M | re.S)
UNSIGNED = '[review]\nreviewed_by = ""\nreviewed_on = ""\nreviewed_hash = ""\n'


@pytest.fixture
def content_copy(tmp_path: Path) -> Path:
    """A copy of the real content with every sign-off taken off.

    The rules are tested from a known start - nothing verified - so the tests
    hold whether or not the owner has already signed the real days.
    """
    target = tmp_path / "content"
    shutil.copytree(REAL_CONTENT, target)
    for path in (target / "days").glob("day-*.toml"):
        text = path.read_text(encoding="utf-8")
        path.write_text(REVIEW_BLOCK.sub(UNSIGNED, text, count=1), encoding="utf-8")
    return target


def without_sources(content: Path, number: int) -> Path:
    """Empty one day's sources in a copy, so the test never depends on which
    real days still wait for a source."""
    path = content / "days" / f"day-{number:02d}.toml"
    text = path.read_text(encoding="utf-8")
    text = re.sub(r"^sources = \[.*?\]$", "sources = []", text, count=1, flags=re.M | re.S)
    path.write_text(text, encoding="utf-8")
    return path


def sign_off(path: Path, day: Day, *, by: str = "Rosen", digest: str | None = None) -> None:
    """Write a review block by hand, the way verify_content would."""
    text = path.read_text(encoding="utf-8")
    block = (
        "[review]\n"
        f'reviewed_by = "{by}"\n'
        f'reviewed_on = "{dt.date(2026, 12, 2).isoformat()}"\n'
        f'reviewed_hash = "{digest or day.current_hash}"\n'
    )
    marker = text.index("[review]")
    path.write_text(text[:marker] + block, encoding="utf-8")


# --- 9: no sources, no sign-off -------------------------------------------


def test_a_day_without_sources_cannot_be_verified(content_copy: Path) -> None:
    path = without_sources(content_copy, 1)
    load_content(content_copy)
    day_one = Day.objects.get(number=1)
    assert day_one.sources == []
    sign_off(path, day_one)

    problems = []
    with pytest.raises(ContentError) as error:
        read_content(content_copy, SKILLS)
    problems = error.value.problems
    assert any("needs at least one source" in problem for problem in problems)


def test_verify_command_refuses_a_day_without_sources(content_copy: Path, settings) -> None:
    # On a copy: if the refusal ever stopped working, the command would sign
    # the real file in the repo.
    settings.CONTENT_DIR = content_copy
    settings.CONTENT_DAYS_DIR = content_copy / "days"
    path = without_sources(content_copy, 1)
    with pytest.raises(CommandError, match="няма източници"):
        call_command("verify_content", "--day", "1", "--by", "Rosen")
    assert 'reviewed_by = ""' in path.read_text(encoding="utf-8")


def test_verify_command_refuses_an_unknown_day() -> None:
    call_command("load_content")
    with pytest.raises(CommandError, match="Няма ден 99"):
        call_command("verify_content", "--day", "99", "--by", "Rosen")


# --- 11: an edit after the sign-off unverifies the day ---------------------


def test_a_signed_day_is_verified(content_copy: Path) -> None:
    load_content(content_copy)
    day_two = Day.objects.get(number=2)
    assert not day_two.is_verified

    sign_off(content_copy / "days" / "day-02.toml", day_two)
    load_content(content_copy)

    assert Day.objects.get(number=2).is_verified


def test_editing_a_verified_day_unverifies_it(content_copy: Path) -> None:
    load_content(content_copy)
    path = content_copy / "days" / "day-02.toml"
    sign_off(path, Day.objects.get(number=2))
    load_content(content_copy)
    assert Day.objects.get(number=2).is_verified

    path.write_text(
        path.read_text(encoding="utf-8").replace("най-скучната част", "най-скучното нещо"),
        encoding="utf-8",
    )
    load_content(content_copy)

    day_two = Day.objects.get(number=2)
    assert not day_two.is_verified
    assert day_two.reviewed_by == "Rosen", "следата кой е проверявал остава"


def test_reflowing_whitespace_does_not_unverify_a_day(content_copy: Path) -> None:
    load_content(content_copy)
    path = content_copy / "days" / "day-02.toml"
    sign_off(path, Day.objects.get(number=2))
    load_content(content_copy)

    path.write_text(
        path.read_text(encoding="utf-8").replace("Зидан е известен", "Зидан  е  известен"),
        encoding="utf-8",
    )
    load_content(content_copy)
    assert Day.objects.get(number=2).is_verified


def test_a_wrong_hash_is_not_a_sign_off(content_copy: Path) -> None:
    load_content(content_copy)
    sign_off(
        content_copy / "days" / "day-02.toml",
        Day.objects.get(number=2),
        digest="f" * 64,
    )
    load_content(content_copy)
    assert not Day.objects.get(number=2).is_verified


def test_a_hash_that_is_not_a_digest_is_refused(content_copy: Path) -> None:
    load_content(content_copy)
    sign_off(
        content_copy / "days" / "day-02.toml", Day.objects.get(number=2), digest="да, прочетох го"
    )
    with pytest.raises(ContentError, match="problem"):
        read_content(content_copy, SKILLS)


# --- 12: loading never signs anything off ---------------------------------


def test_loading_never_marks_anything_as_verified(content_copy: Path) -> None:
    before = {p.name: p.read_bytes() for p in (content_copy / "days").glob("day-*.toml")}
    load_content(content_copy)
    assert Day.objects.count() > 0
    assert not any(day.is_verified for day in Day.objects.all())
    assert Day.objects.exclude(reviewed_by="").count() == 0
    after = {p.name: p.read_bytes() for p in (content_copy / "days").glob("day-*.toml")}
    assert after == before, "зареждането не пише във файловете"


# --- 10: unverified content never reaches a child in production ------------


def test_unverified_days_are_hidden_when_debug_is_off(content_copy: Path, settings) -> None:
    load_content(content_copy)
    settings.SERVE_UNVERIFIED_CONTENT = False
    assert days_for_child() == []

    sign_off(content_copy / "days" / "day-02.toml", Day.objects.get(number=2))
    load_content(content_copy)
    assert [day.number for day in days_for_child()] == [2]


def test_unverified_days_are_shown_in_development(content_copy: Path, settings) -> None:
    load_content(content_copy)
    settings.SERVE_UNVERIFIED_CONTENT = True
    assert len(days_for_child()) == Day.objects.count()
