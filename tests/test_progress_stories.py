"""The stories page: days 1 to the day reached, to read again (decisions.md, "Истории").

The rule on its own (rules.reached_day) is in test_progress_rules.py. Here it
goes through the real pages: /play/, /play/stories/ and one story. Tests run
with DEBUG off; the content fixture serves the 30 days explicitly, as in
test_progress_cycle.py.
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import pytest
from django.test import Client
from django.urls import reverse

from apps.accounts.models import Child
from apps.content.models import Day
from apps.content.services import load_content
from apps.progress.models import Action

pytestmark = pytest.mark.django_db


# --- Fixtures and helpers (as in test_progress_cycle.py) -------------------------


@pytest.fixture
def content(settings, tmp_path: Path) -> None:
    folder = tmp_path / "clips"
    folder.mkdir()
    settings.CONTENT_VIDEO_DIR = folder
    settings.SERVE_UNVERIFIED_CONTENT = True
    load_content()


@pytest.fixture
def child(child_and_code) -> Child:
    return child_and_code[0]


@pytest.fixture
def kid(child_and_code, clock) -> Client:
    child, code = child_and_code
    browser = Client()
    response = browser.post(
        reverse("accounts:child-enter", args=[child.link_token]), {"code": code}
    )
    assert response.status_code == 302
    return browser


def read(kid: Client, number: int) -> None:
    response = kid.post(reverse("progress:story"), {"day": number})
    assert response.status_code == 302


def play_days(kid: Client, clock, count: int) -> None:
    """Read the story of days 1..count, one calendar day each; ends on the last one."""
    for number in range(1, count + 1):
        if number > 1:
            clock.advance(days=1)
        read(kid, number)


def shelf(kid: Client):
    response = kid.get(reverse("progress:stories"))
    assert response.status_code == 200
    return response.context["shelf"]


def opened(kid: Client) -> list[int]:
    return [entry.number for entry in shelf(kid).entries if entry.day is not None]


def story(kid: Client, number: int):
    return kid.get(reverse("progress:stories-day", args=[number]))


# --- Which days are open -----------------------------------------------------------


def test_the_first_day_is_open_before_its_story_is_read(content, kid) -> None:
    assert opened(kid) == [1]
    assert story(kid, 1).status_code == 200
    assert story(kid, 2).status_code == 404


def test_on_day_nine_days_one_to_nine_are_open(content, kid, clock) -> None:
    play_days(kid, clock, 8)
    clock.advance(days=1)  # day 9 is open today, its story not read yet
    assert opened(kid) == list(range(1, 10))
    assert story(kid, 9).status_code == 200
    assert story(kid, 10).status_code == 404
    assert "9 от 30" in kid.get(reverse("progress:play")).content.decode()


def test_a_week_away_brings_the_next_day_not_seven(content, kid, clock) -> None:
    play_days(kid, clock, 5)
    clock.advance(days=7)
    assert opened(kid) == list(range(1, 7))
    assert story(kid, 7).status_code == 404


def test_after_the_season_all_thirty_stay_open(settings, content, kid, clock) -> None:
    play_days(kid, clock, settings.GAME["season"]["days"])
    clock.advance(days=40)
    assert "завърши" in kid.get(reverse("progress:play")).content.decode()
    assert opened(kid) == list(range(1, 31))
    assert story(kid, 30).status_code == 200
    assert story(kid, 31).status_code == 404


def test_a_reached_day_edited_after_review_waits(settings, content, kid, clock) -> None:
    play_days(kid, clock, 2)
    for number in (1, 2):
        day = Day.objects.prefetch_related("options").get(number=number)
        day.reviewed_by, day.reviewed_on, day.reviewed_hash = "test", dt.date(2026, 12, 1), "x"
        if number == 1:
            day.reviewed_hash = day.current_hash
        day.save()
    settings.SERVE_UNVERIFIED_CONTENT = False
    entries = shelf(kid).entries
    assert entries[0].day is not None
    assert entries[1].reached and entries[1].day is None
    assert story(kid, 2).status_code == 404
    assert "скоро отново" in kid.get(reverse("progress:stories")).content.decode()


# --- What a story page is and is not -------------------------------------------------


def test_a_locked_day_shows_its_number_only(content, kid) -> None:
    html = kid.get(reverse("progress:stories")).content.decode()
    assert Day.objects.get(number=1).title in html
    assert "Ден 2" in html
    assert Day.objects.get(number=2).title not in html


def test_the_story_page_has_the_text_only(content, kid) -> None:
    day = Day.objects.prefetch_related("options").get(number=1)
    html = story(kid, 1).content.decode()
    assert day.title in html
    assert day.sources and not any(source in html for source in day.sources)
    assert "Научи още" not in html
    assert day.quiz_question not in html
    assert all(option.text not in html for option in day.options.all())
    assert "<form" not in html


def test_reading_again_gives_nothing(content, kid, clock, child) -> None:
    play_days(kid, clock, 3)
    before = list(Action.objects.filter(child=child).values_list("pk", flat=True))
    for number in (1, 2, 3):
        assert story(kid, number).status_code == 200
    kid.get(reverse("progress:stories"))
    assert list(Action.objects.filter(child=child).values_list("pk", flat=True)) == before


def test_only_get_is_allowed(content, kid) -> None:
    assert kid.post(reverse("progress:stories")).status_code == 405
    assert kid.post(reverse("progress:stories-day", args=[1])).status_code == 405


def test_only_a_signed_in_child_reads(content, child, parent) -> None:
    stranger = Client()
    for url in (reverse("progress:stories"), reverse("progress:stories-day", args=[1])):
        response = stranger.get(url)
        assert response.status_code == 302
        assert response["Location"] == reverse("progress:play")
    grown_up = Client()
    grown_up.force_login(parent)
    response = grown_up.get(reverse("progress:stories-day", args=[1]))
    assert response.status_code == 302
