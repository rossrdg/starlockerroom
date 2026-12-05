"""Slice 5, behaviours 1-30: the daily cycle through the real pages and database.

The rules on their own are in test_progress_rules.py. Here every behaviour goes
through what the child actually does: a GET of /play/ and a POST of a form.
Tests run with DEBUG off, like production; the content fixture turns on serving
unverified days explicitly (all 30 are unverified), and the tests of behaviour 6
turn it off again.
"""

from __future__ import annotations

import copy
import datetime as dt
import threading
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from django.db import IntegrityError, connection, transaction
from django.test import Client
from django.urls import reverse

from apps.accounts import services as accounts_services
from apps.accounts.models import Child
from apps.content.models import Clip, Day
from apps.content.services import load_content
from apps.progress import services
from apps.progress.labels import STAT_LABELS
from apps.progress.models import Action
from apps.progress.rules import Kind, Refusal

pytestmark = pytest.mark.django_db

SOFIA = ZoneInfo("Europe/Sofia")


# --- Fixtures and helpers ------------------------------------------------------


@pytest.fixture
def video_dir(settings, tmp_path: Path) -> Path:
    folder = tmp_path / "clips"
    folder.mkdir()
    settings.CONTENT_VIDEO_DIR = folder
    return folder


@pytest.fixture
def content(settings, video_dir: Path) -> None:
    """The real 30 days, served although unverified (as with DEBUG on)."""
    settings.SERVE_UNVERIFIED_CONTENT = True
    load_content()


@pytest.fixture
def videos(content, video_dir: Path) -> None:
    for clip in Clip.objects.all():
        (video_dir / clip.filename).write_bytes(b"\x00\x00\x00\x18ftypmp42 not really a video")


@pytest.fixture
def child(child_and_code) -> Child:
    return child_and_code[0]


@pytest.fixture
def kid(child_and_code, clock) -> Client:
    """The child's own browser, signed in with the link and the code."""
    child, code = child_and_code
    browser = Client()
    response = browser.post(
        reverse("accounts:child-enter", args=[child.link_token]), {"code": code}
    )
    assert response.status_code == 302
    return browser


def page(kid: Client) -> str:
    return kid.get(reverse("progress:play")).content.decode()


def post(kid: Client, name: str, **data) -> str:
    """POST an action, follow the redirect, return the page the child lands on."""
    response = kid.post(reverse(f"progress:{name}"), data)
    assert response.status_code == 302, response.status_code
    assert response["Location"] == reverse("progress:play")
    return page(kid)


def read(kid: Client, number: int) -> str:
    return post(kid, "story", day=number)


def answer(kid: Client, number: int, *, right: bool) -> str:
    options = Day.objects.get(number=number).options.all()
    option = next(o for o in options if o.is_correct is right)
    return post(kid, "quiz", day=number, option=option.option_id)


def report(kid: Client, water: str = "yes", sleep: str = "yes") -> str:
    return post(kid, "habits", habit_water=water, habit_sleep=sleep)


def actions(child: Child, kind: Kind | None = None) -> list[Action]:
    rows = Action.objects.filter(child=child)
    return list(rows.filter(kind=kind.value) if kind else rows)


def xp(child: Child) -> int:
    return sum(action.xp for action in actions(child))


def tomorrow(clock, days: int = 1) -> None:
    clock.advance(days=days)


def open_day(kid: Client) -> int | None:
    progress = kid.get(reverse("progress:play")).context["progress"]
    return progress.today.day_number


def verify(number: int, on: dt.date) -> None:
    """Sign a day off in the test database only - the files are never touched."""
    day = Day.objects.prefetch_related("options").get(number=number)
    day.reviewed_by = "test"
    day.reviewed_on = on
    day.reviewed_hash = day.current_hash
    day.save()


# --- 1-6: the day of content -----------------------------------------------------


def test_1_the_first_visit_opens_day_one(content, kid) -> None:
    html = page(kid)
    assert "Ден 1" in html
    assert Day.objects.get(number=1).title in html
    assert open_day(kid) == 1


def test_2_a_read_story_starts_the_day_and_after_midnight_comes_the_next(
    content, kid, clock
) -> None:
    read(kid, 1)
    assert open_day(kid) == 1
    clock.moment = clock.moment.replace(hour=23, minute=59)
    assert open_day(kid) == 1
    clock.advance(minutes=1)
    assert open_day(kid) == 2


def test_3_an_unread_story_waits_for_the_child(content, kid, clock) -> None:
    read(kid, 1)
    tomorrow(clock)
    assert open_day(kid) == 2
    tomorrow(clock, days=4)
    assert open_day(kid) == 2


def test_4_at_most_one_new_day_per_calendar_day(content, kid, clock) -> None:
    read(kid, 1)
    html = read(kid, 2)
    assert "Този ден свърши" in html
    assert [a.day_number for a in actions(kid_child(kid), Kind.STORY)] == [1]


def kid_child(kid: Client) -> Child:
    return kid.get(reverse("progress:play")).context["child"]


def test_5_a_started_day_closes_at_midnight(content, kid, clock, child) -> None:
    read(kid, 1)
    tomorrow(clock)
    html = answer(kid, 1, right=True)
    assert "Този ден свърши" in html
    assert actions(child, Kind.QUIZ) == []


def test_6_without_verified_days_the_child_waits(settings, content, kid) -> None:
    settings.SERVE_UNVERIFIED_CONTENT = False
    html = page(kid)
    assert "Денят още не е готов" in html
    assert "Прочетох" not in html


def test_6_an_unverified_next_day_is_waited_for_never_skipped(
    settings, content, kid, clock, child
) -> None:
    settings.SERVE_UNVERIFIED_CONTENT = False
    verify(1, clock.now().date())
    verify(3, clock.now().date())
    read(kid, 1)
    tomorrow(clock)
    html = page(kid)
    assert "Браво! Утре идва нов ден." in html
    assert "Прочетох" not in html
    # Habits are still there while waiting.
    assert "Отчети" in html
    verify(2, clock.now().date())
    assert open_day(kid) == 2
    # The day of waiting did not break the streak.
    read(kid, 2)
    assert kid.get(reverse("progress:play")).context["progress"].streak == 2


def test_6_an_edited_day_stops_being_available(settings, content, kid, clock) -> None:
    settings.SERVE_UNVERIFIED_CONTENT = False
    verify(1, clock.now().date())
    Day.objects.filter(number=1).update(title="Друго заглавие")
    assert "Денят още не е готов" in page(kid)


# --- 7-14: actions and XP, decided by the server ---------------------------------


def test_7_the_story_gives_10_xp_once(content, kid, child) -> None:
    html = read(kid, 1)
    assert "+10 XP." in html
    assert "Прочетено" in html
    again = read(kid, 1)
    assert "Това вече е отбелязано." in again
    assert xp(child) == 10


def test_8_clip_and_question_wait_for_the_story(content, videos, kid, child) -> None:
    html = page(kid)
    assert "Отговори" not in html
    assert "Гледах" not in html
    assert "Първо прочети историята." in post(kid, "clip", day=1)
    assert "Първо прочети историята." in answer(kid, 1, right=True)
    assert actions(child) == []


def test_9_the_clip_gives_15_xp_only_when_its_video_exists(content, video_dir, kid, child) -> None:
    read(kid, 1)
    html = page(kid)
    assert "Гледах" not in html
    assert "Клипът още го няма." in post(kid, "clip", day=1)
    assert actions(child, Kind.CLIP) == []

    clip = Clip.objects.get(content_id="clip-01")
    (video_dir / clip.filename).write_bytes(b"video")
    html = page(kid)
    assert clip.title in html
    assert "Гледах" in html
    assert "+15 XP. +1 Дрибъл." in post(kid, "clip", day=1)
    assert "Това вече е отбелязано." in post(kid, "clip", day=1)
    assert [(a.xp, a.stat) for a in actions(child, Kind.CLIP)] == [(15, "dribble")]


def test_9_an_unverified_clip_is_not_served_in_production(
    settings, content, videos, kid, clock, child
) -> None:
    settings.SERVE_UNVERIFIED_CONTENT = False
    verify(1, clock.now().date())
    read(kid, 1)
    assert "Гледах" not in page(kid)
    assert "Клипът още го няма." in post(kid, "clip", day=1)


def test_10_a_right_answer_gives_25_xp(content, kid, child) -> None:
    read(kid, 1)
    html = answer(kid, 1, right=True)
    assert "+25 XP. +1 Игрови разум." in html
    assert Day.objects.get(number=1).quiz_feedback_correct in html


def test_10_a_wrong_answer_gives_12_and_the_first_answer_stays(content, kid, child) -> None:
    read(kid, 1)
    html = answer(kid, 1, right=False)
    day = Day.objects.get(number=1)
    assert "+12 XP." in html
    assert "Игрови разум." not in html
    assert day.quiz_feedback_wrong in html
    assert f"Верният отговор: {day.correct_option.text}" in html
    assert "Отговори" not in html
    assert "Това вече е отбелязано." in answer(kid, 1, right=True)
    assert [(a.xp, a.correct) for a in actions(child, Kind.QUIZ)] == [(12, False)]


def test_11_reporting_habits_gives_10_whatever_the_answers(content, kid, child, clock) -> None:
    html = report(kid, water="no", sleep="no")
    assert "+10 XP. +1 Дисциплина." in html
    assert "Отчетени за днес" in html
    assert "Това вече е отбелязано." in report(kid)
    tomorrow(clock)
    assert "+10 XP." in report(kid, water="yes", sleep="no")
    assert [a.xp for a in actions(child, Kind.HABITS)] == [10, 10]
    # Without a story: habits do not start a day.
    assert actions(child, Kind.STORY) == []
    assert open_day(kid) == 1


def test_11_every_habit_needs_an_answer(content, kid, child) -> None:
    html = post(kid, "habits", habit_water="yes")
    assert "Отговори за всеки навик" in html
    html = post(kid, "habits", habit_water="yes", habit_sleep="maybe")
    assert "Отговори за всеки навик" in html
    assert actions(child) == []


def test_12_a_repeated_post_gives_xp_once(content, kid, child) -> None:
    for _ in range(3):
        read(kid, 1)
        report(kid)
    answer(kid, 1, right=True)
    answer(kid, 1, right=True)
    assert len(actions(child)) == 3
    assert xp(child) == 45


def _row(child: Child, kind: str, on: dt.date, number: int | None = None, **extra) -> Action:
    return Action.objects.create(
        child=child,
        kind=kind,
        day_number=number,
        on_date=on,
        xp=10,
        created_at=dt.datetime.combine(on, dt.time(12), tzinfo=SOFIA),
        **extra,
    )


@pytest.mark.parametrize(
    ("first", "second"),
    [
        # The same day of content twice, even on another date.
        (("story", 0, 1), ("story", 1, 1)),
        (("quiz", 0, 1), ("quiz", 0, 1)),
        # A second new day of content on the same date.
        (("story", 0, 1), ("story", 0, 2)),
        # Habits and bonuses: once per date.
        (("habits", 0, None), ("habits", 0, None)),
        (("streak_bonus", 0, None), ("streak_bonus", 0, None)),
    ],
)
def test_12_the_database_refuses_a_second_row(child, first, second) -> None:
    today = dt.date(2026, 12, 4)

    def make(kind: str, offset: int, number: int | None) -> Action:
        correct = False if kind == "quiz" else None
        return _row(child, kind, today + dt.timedelta(days=offset), number, correct=correct)

    make(*first)
    with pytest.raises(IntegrityError), transaction.atomic():
        make(*second)


@pytest.mark.parametrize(
    ("fields", "why"),
    [
        ({"kind": "habits", "day_number": 1}, "a habit report has no day of content"),
        ({"kind": "story", "day_number": None}, "a story has a day of content"),
        ({"kind": "story", "day_number": 1, "correct": True}, "only the question is right"),
        ({"kind": "quiz", "day_number": 1, "correct": None}, "the question is right or wrong"),
    ],
)
def test_12_the_database_refuses_a_row_that_makes_no_sense(child, clock, fields, why) -> None:
    with pytest.raises(IntegrityError), transaction.atomic():
        Action.objects.create(
            child=child, on_date=clock.now().date(), xp=10, created_at=clock.now(), **fields
        )


def test_12_a_row_that_makes_sense_is_kept(child, clock) -> None:
    for kind, number, correct in (("story", 1, None), ("quiz", 1, True), ("habits", None, None)):
        _row(child, kind, clock.now().date(), number, correct=correct)
    assert Action.objects.count() == 3


@pytest.mark.django_db(transaction=True)
def test_12_requests_at_the_same_moment_give_xp_once(settings, video_dir, child, clock) -> None:
    settings.SERVE_UNVERIFIED_CONTENT = True
    load_content()
    now = clock.now()
    results = []
    start = threading.Barrier(5)

    def tap() -> None:
        try:
            start.wait()
            results.append(services.act(child, Kind.STORY, now, day_number=1).refused)
        finally:
            connection.close()

    threads = [threading.Thread(target=tap) for _ in range(5)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert results.count(None) == 1
    assert Action.objects.filter(child=child, kind="story").count() == 1


def test_13_the_client_cannot_send_points(content, kid, child) -> None:
    kid.post(reverse("progress:story"), {"day": 1, "xp": 1000, "stat": "dribble"})
    assert [(a.xp, a.stat) for a in actions(child)] == [(10, "")]


def test_13_a_forged_form_is_refused(content, kid, child) -> None:
    read(kid, 1)
    assert kid.post(reverse("progress:story"), {}).status_code == 400
    assert kid.post(reverse("progress:story"), {"day": "abc"}).status_code == 400
    assert kid.post(reverse("progress:quiz"), {"day": 1}).status_code == 400
    assert kid.post(reverse("progress:quiz"), {"day": 1, "option": "z"}).status_code == 400
    assert "Този ден свърши" in answer_for_day(kid, 1, 5)
    assert actions(child, Kind.QUIZ) == []


def answer_for_day(kid: Client, real_day: int, claimed_day: int) -> str:
    option = Day.objects.get(number=real_day).correct_option.option_id
    return post(kid, "quiz", day=claimed_day, option=option)


def test_14_only_a_signed_in_child_plays(content, child, parent) -> None:
    stranger = Client()
    assert "Още не си в съблекалнята" in stranger.get(reverse("progress:play")).content.decode()
    for name in ("story", "clip", "quiz", "habits"):
        response = stranger.post(reverse(f"progress:{name}"), {"day": 1, "option": "a"})
        assert response["Location"] == reverse("progress:play")
    assert stranger.get(reverse("progress:video"))["Location"] == reverse("progress:play")

    grown_up = Client()
    grown_up.force_login(parent)
    assert "Още не си в съблекалнята" in grown_up.get(reverse("progress:play")).content.decode()
    grown_up.post(reverse("progress:story"), {"day": 1})
    assert Action.objects.count() == 0


def test_14_a_child_plays_only_its_own_game(content, kid, child, parent) -> None:
    sibling, _ = accounts_services.create_child(parent)
    kid.post(reverse("progress:story"), {"day": 1, "child": sibling.pk})
    assert actions(sibling) == []
    assert len(actions(child)) == 1


def test_14_only_post_changes_anything(content, kid, child) -> None:
    assert kid.get(reverse("progress:story")).status_code == 405
    assert kid.post(reverse("progress:play")).status_code == 405
    assert actions(child) == []


# --- 15-18: the streak -----------------------------------------------------------


def streak(kid: Client) -> int:
    return kid.get(reverse("progress:play")).context["progress"].streak


def test_15_one_missed_day_is_tolerated_two_are_not(content, kid, clock) -> None:
    read(kid, 1)
    tomorrow(clock)
    read(kid, 2)
    tomorrow(clock, days=2)
    assert streak(kid) == 2
    html = read(kid, 3)
    assert "Стрийк 3" in html
    tomorrow(clock, days=3)
    assert streak(kid) == 0
    read(kid, 4)
    assert streak(kid) == 1


def test_16_the_end_of_the_season_freezes_the_streak(settings, content, kid, clock) -> None:
    settings.GAME = copy.deepcopy(settings.GAME)
    settings.GAME["season"]["days"] = 2
    read(kid, 1)
    tomorrow(clock)
    read(kid, 2)
    tomorrow(clock, days=10)
    assert streak(kid) == 2


def test_17_bonuses_at_3_5_7_and_again_from_10(content, kid, clock, child) -> None:
    messages = {}
    for number in range(1, 15):
        html = read(kid, number)
        messages[number] = html
        tomorrow(clock)
    assert "Стрийк 3: бонус +10 XP." in messages[3]
    assert "Стрийк 5: бонус +20 XP." in messages[5]
    assert "Стрийк 7: бонус +40 XP." in messages[7]
    assert "Стрийк 10: бонус +10 XP." in messages[10]
    assert "бонус" not in messages[8]
    bonuses = [a.xp for a in actions(child, Kind.STREAK_BONUS)]
    assert bonuses == [10, 20, 40, 10, 20, 40]
    assert streak(kid) == 14


def test_18_habits_alone_do_not_keep_the_streak(content, kid, clock) -> None:
    read(kid, 1)
    for _ in range(3):
        tomorrow(clock)
        report(kid)
    # Days 2 and 3 had habits but no story: two missed days.
    assert streak(kid) == 0


# --- 19-23: levels, the card, the award ------------------------------------------


def test_19_20_the_first_session_reaches_level_2_even_with_a_wrong_answer(
    content, kid, child
) -> None:
    read(kid, 1)
    answer(kid, 1, right=False)
    html = report(kid)
    assert xp(child) == 32
    assert "Ниво 2!" in html
    progress = kid.get(reverse("progress:play")).context["progress"]
    assert progress.level.number == 2
    assert "Още 68 XP до ниво 3" in page(kid)


def test_21_the_card_grows_from_actions_only(content, videos, kid, clock) -> None:
    read(kid, 1)
    post(kid, "clip", day=1)
    answer(kid, 1, right=True)
    report(kid)
    tomorrow(clock)
    read(kid, 2)
    answer(kid, 2, right=False)
    stats = kid.get(reverse("progress:play")).context["progress"].stats
    assert stats == {
        "dribble": 41,
        "shooting": 40,
        "passing": 40,
        "speed": 40,
        "discipline": 41,
        "game_iq": 41,
    }


def test_22_without_any_video_the_skills_say_how_to_unlock(content, kid) -> None:
    card = {s["name"]: s for s in kid.get(reverse("progress:play")).context["card"]}
    assert all(card[name]["locked"] for name in ("dribble", "shooting", "passing", "speed"))
    assert not card["discipline"]["locked"]
    assert not card["game_iq"]["locked"]
    assert page(kid).count("Отключва се с клиповете") == 4


def test_22_with_a_video_the_skills_show_numbers(content, videos, kid) -> None:
    assert "Отключва се с клиповете" not in page(kid)


def test_23_the_award_is_shown_once(content, kid) -> None:
    assert "+10 XP." in read(kid, 1)
    assert "+10 XP." not in page(kid)


def test_stat_labels_cover_exactly_the_names_in_game_toml(settings) -> None:
    assert set(STAT_LABELS) == set(settings.GAME["stats"]["names"])


# --- 24: the end of the season ---------------------------------------------------


def test_24_after_the_last_day_the_season_is_over(settings, content, kid, clock, child) -> None:
    settings.GAME = copy.deepcopy(settings.GAME)
    settings.GAME["season"]["days"] = 1
    read(kid, 1)
    tomorrow(clock)
    html = page(kid)
    assert "Сезон 1 завърши" in html
    assert "Прочетох" not in html
    assert "Отчети" not in html
    before = xp(child)
    read(kid, 2)
    assert "Днес няма нов ден." in report(kid)
    assert xp(child) == before


# --- 25: midnight in Sofia -------------------------------------------------------


@pytest.mark.parametrize(
    ("moment", "date"),
    [
        # 23:30 UTC on 4 Dec is 01:30 on 5 Dec in Sofia (winter, UTC+2).
        (dt.datetime(2026, 12, 4, 23, 30, tzinfo=dt.UTC), dt.date(2026, 12, 5)),
        (dt.datetime(2026, 12, 4, 21, 59, tzinfo=dt.UTC), dt.date(2026, 12, 4)),
        (dt.datetime(2026, 12, 4, 22, 0, tzinfo=dt.UTC), dt.date(2026, 12, 5)),
        # Summer (UTC+3): local midnight is 21:00 UTC.
        (dt.datetime(2027, 6, 1, 21, 0, tzinfo=dt.UTC), dt.date(2027, 6, 2)),
        (dt.datetime(2027, 6, 1, 20, 59, tzinfo=dt.UTC), dt.date(2027, 6, 1)),
    ],
)
def test_25_the_day_changes_at_midnight_in_sofia_not_utc(moment, date) -> None:
    assert services.game_date(moment) == date


@pytest.mark.parametrize(
    "night",
    [
        # Clocks go forward at 03:00 on 28 March 2027 and back at 04:00 on 31 October 2027.
        dt.datetime(2027, 3, 27, 23, 59, tzinfo=SOFIA),
        dt.datetime(2027, 10, 30, 23, 59, tzinfo=SOFIA),
    ],
)
def test_25_a_daylight_saving_night_is_one_day(content, child, night) -> None:
    assert services.act(child, Kind.STORY, night, day_number=1).refused is None
    midnight = (night + dt.timedelta(minutes=1)).astimezone(dt.UTC)
    assert services.today_for(child, midnight).day_number == 2
    # The next local midnight is 23 or 25 real hours later, not 24.
    hours = 23 if night.month == 3 else 25
    almost = midnight + dt.timedelta(hours=hours, minutes=-1)
    assert services.game_date(almost) == night.date() + dt.timedelta(days=1)
    assert services.game_date(almost + dt.timedelta(minutes=1)) == night.date() + dt.timedelta(
        days=2
    )


# --- 27: the video ---------------------------------------------------------------


def test_27_the_video_goes_only_to_the_child_and_only_today_s_clip(content, video_dir, kid) -> None:
    assert kid.get(reverse("progress:video")).status_code == 404
    clip = Clip.objects.get(content_id="clip-01")
    (video_dir / clip.filename).write_bytes(b"clip one")
    response = kid.get(reverse("progress:video"))
    assert response.status_code == 200
    assert response["Content-Type"] == "video/mp4"
    assert b"".join(response.streaming_content) == b"clip one"
    assert "private" in response["Cache-Control"]


def test_27_no_file_name_ever_comes_from_the_request(content, video_dir, kid) -> None:
    (video_dir.parent / "secret.mp4").write_bytes(b"not for you")
    for path in ("/play/video/../secret.mp4", "/play/video/secret.mp4"):
        assert kid.get(path).status_code == 404


# --- 28-30: data ---------------------------------------------------------------


def test_28_answers_are_kept_nowhere(content, kid, child) -> None:
    read(kid, 1)
    answer(kid, 1, right=False)
    report(kid, water="no", sleep="yes")
    fields = {field.name for field in Action._meta.concrete_fields}
    assert fields == {
        "id",
        "child",
        "kind",
        "day_number",
        "on_date",
        "xp",
        "correct",
        "stat",
        "created_at",
    }
    for action in actions(child):
        assert action.stat in {"", "discipline"}
    assert {(a.kind, a.correct) for a in actions(child)} == {
        ("story", None),
        ("quiz", False),
        ("habits", None),
    }


def test_29_deleting_the_child_deletes_its_progress(content, kid, child) -> None:
    read(kid, 1)
    report(kid)
    accounts_services.delete_child(child)
    assert Action.objects.count() == 0


def test_12_the_constraint_is_the_last_line_behind_the_lock(
    content, child, clock, monkeypatch
) -> None:
    """Even if the rules were fooled into allowing it, the database gives XP once."""
    assert services.act(child, Kind.STORY, clock.now(), day_number=1).refused is None
    monkeypatch.setattr(services, "history", lambda _child: [])
    award = services.act(child, Kind.STORY, clock.now(), day_number=1)
    assert award.refused is Refusal.DONE
    assert Action.objects.filter(child=child).count() == 1


def test_an_action_reads_well_in_a_log(content, child, clock) -> None:
    services.act(child, Kind.STORY, clock.now(), day_number=1)
    services.act(child, Kind.HABITS, clock.now())
    texts = [str(action) for action in actions(child)]
    assert texts == [
        f"{child.nickname} - story (ден 1), 10 XP",
        f"{child.nickname} - habits ({clock.now().date()}), 10 XP",
    ]
