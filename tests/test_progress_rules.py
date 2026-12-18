"""Slice 5: apps/progress/rules.py on its own - no database, no clock, no settings.

The CI gate wants 100 % of the branches of rules.py, so every rule of the game
has a test here in its own words. The same behaviours through the real pages
are in test_progress_cycle.py.
"""

from __future__ import annotations

import datetime as dt

import pytest

from apps.progress import rules
from apps.progress.rules import Kind, Record, Refusal, Screen, Today

D1 = dt.date(2026, 12, 7)
ALL = dict.fromkeys(range(1, 31), dt.date.min)
SEASON = 30
XP = {"story": 10, "clip": 15, "quiz": 25, "habits": 10}
BONUS = {"3": 10, "5": 20, "7": 40}
THRESHOLDS = [0, 30, 100, 200, 330, 490, 680, 900, 1150, 1430, 1740, 2080, 2450, 2850, 3280]
NAMES = ["dribble", "shooting", "passing", "speed", "discipline", "game_iq"]


def day(n: int) -> dt.date:
    """Calendar day n of the test, counted from 1."""
    return D1 + dt.timedelta(days=n - 1)


def read(content_day: int, on: dt.date) -> Record:
    return Record(Kind.STORY, on, content_day, xp=10)


def reading(*calendar_days: int) -> list[Record]:
    """Stories read on these calendar days, one content day after the other."""
    return [read(index, day(n)) for index, n in enumerate(calendar_days, start=1)]


def streak_on(history: list[Record], n: int, available=ALL, season=SEASON) -> int:
    return rules.streak(history, day(n), available, season, missed_allowed=1)


# --- The day of content (behaviours 1-6) -----------------------------------------


def test_the_first_visit_opens_day_one() -> None:
    state = rules.today([], D1, ALL, SEASON)
    assert state == Today(Screen.PLAY, day_number=1, first_time=True)


def test_a_read_story_starts_the_day_and_tomorrow_brings_the_next() -> None:
    history = [read(1, day(1))]
    assert rules.today(history, day(1), ALL, SEASON).day_number == 1
    assert rules.today(history, day(1), ALL, SEASON).started
    assert rules.today(history, day(2), ALL, SEASON).day_number == 2
    assert not rules.today(history, day(2), ALL, SEASON).started


def test_an_unread_story_waits_no_story_is_lost() -> None:
    history = [read(1, day(1))]
    for later in (2, 3, 9):
        assert rules.today(history, day(later), ALL, SEASON).day_number == 2


def test_two_midnights_without_play_do_not_skip_a_day() -> None:
    history = reading(1, 2)
    assert rules.today(history, day(5), ALL, SEASON).day_number == 3


def test_a_started_day_closes_at_midnight() -> None:
    history = [read(1, day(1))]
    tomorrow = rules.today(history, day(2), ALL, SEASON)
    assert rules.refusal(tomorrow, Kind.QUIZ, day_number=1) is Refusal.DAY_OVER
    assert rules.refusal(tomorrow, Kind.CLIP, day_number=1, video_available=True) is (
        Refusal.DAY_OVER
    )


def test_the_done_flags_belong_to_the_open_day() -> None:
    history = [
        read(1, day(1)),
        Record(Kind.CLIP, day(1), 1, xp=15, stat="dribble"),
        Record(Kind.QUIZ, day(1), 1, xp=12, correct=False),
        Record(Kind.HABITS, day(1), xp=10, stat="discipline"),
    ]
    state = rules.today(history, day(1), ALL, SEASON)
    assert (state.clip_done, state.quiz_done, state.quiz_correct, state.habits_done) == (
        True,
        True,
        False,
        True,
    )
    next_day = rules.today(history, day(2), ALL, SEASON)
    assert (next_day.clip_done, next_day.quiz_done, next_day.habits_done) == (False, False, False)


def test_an_unavailable_next_day_means_waiting_never_skipping() -> None:
    available = {1: dt.date.min, 3: dt.date.min}
    state = rules.today([read(1, day(1))], day(2), available, SEASON)
    assert state.screen is Screen.WAITING
    assert not state.first_time


def test_a_day_becomes_available_on_its_date() -> None:
    available = {1: day(3)}
    assert rules.today([], day(2), available, SEASON).screen is Screen.WAITING
    assert rules.today([], day(3), available, SEASON).day_number == 1


def test_no_available_day_at_all_is_waiting_for_the_first_time() -> None:
    state = rules.today([], D1, {}, SEASON)
    assert state == Today(Screen.WAITING, first_time=True)


def test_after_the_last_day_the_season_is_over() -> None:
    history = reading(*range(1, 31))
    assert rules.today(history, day(30), ALL, SEASON).day_number == 30
    assert rules.today(history, day(31), ALL, SEASON).screen is Screen.SEASON_OVER


def test_a_story_dated_after_today_still_counts_as_today() -> None:
    """A clock that moved back must not open a second day."""
    state = rules.today([read(1, day(2))], day(1), ALL, SEASON)
    assert (state.day_number, state.started) == (1, True)


# --- What the child may do (behaviours 8, 9, 10, 11, 13, 24) ----------------------


def playing(**flags: bool) -> Today:
    return Today(Screen.PLAY, day_number=4, **flags)


@pytest.mark.parametrize(
    ("state", "kind", "day_number", "video", "expected"),
    [
        (playing(), Kind.STORY, 4, False, None),
        (playing(started=True), Kind.STORY, 4, False, Refusal.DONE),
        (playing(), Kind.STORY, 3, False, Refusal.DAY_OVER),
        (playing(), Kind.STORY, None, False, Refusal.DAY_OVER),
        (playing(), Kind.CLIP, 4, True, Refusal.STORY_FIRST),
        (playing(), Kind.QUIZ, 4, False, Refusal.STORY_FIRST),
        (playing(started=True), Kind.CLIP, 4, False, Refusal.NO_VIDEO),
        (playing(started=True), Kind.CLIP, 4, True, None),
        (playing(started=True, clip_done=True), Kind.CLIP, 4, True, Refusal.DONE),
        (playing(started=True), Kind.QUIZ, 4, False, None),
        (playing(started=True, quiz_done=True), Kind.QUIZ, 4, False, Refusal.DONE),
        (Today(Screen.WAITING), Kind.STORY, 4, False, Refusal.NOT_PLAYING),
        (Today(Screen.SEASON_OVER), Kind.QUIZ, 30, False, Refusal.NOT_PLAYING),
        (playing(), Kind.HABITS, None, False, None),
        (Today(Screen.WAITING), Kind.HABITS, None, False, None),
        (playing(habits_done=True), Kind.HABITS, None, False, Refusal.DONE),
        (Today(Screen.SEASON_OVER), Kind.HABITS, None, False, Refusal.NOT_PLAYING),
    ],
)
def test_what_the_child_may_do(state, kind, day_number, video, expected) -> None:
    assert rules.refusal(state, kind, day_number, video_available=video) is expected


def test_nobody_asks_for_a_streak_bonus() -> None:
    with pytest.raises(ValueError, match="never asked for"):
        rules.refusal(playing(), Kind.STREAK_BONUS, 4)


# --- XP and the card (behaviours 7, 9, 10, 11, 19-21) -----------------------------


@pytest.mark.parametrize(
    ("kind", "correct", "xp"),
    [
        (Kind.STORY, True, 10),
        (Kind.CLIP, True, 15),
        (Kind.QUIZ, True, 25),
        (Kind.QUIZ, False, 12),
        (Kind.HABITS, True, 10),
    ],
)
def test_xp_of_each_action(kind: Kind, correct: bool, xp: int) -> None:
    assert rules.action_xp(kind, XP, 2, correct) == xp


def test_a_streak_bonus_has_no_action_xp() -> None:
    with pytest.raises(ValueError, match="streak_bonus"):
        rules.action_xp(Kind.STREAK_BONUS, XP, 2)


@pytest.mark.parametrize(
    ("kind", "correct", "skill", "stat"),
    [
        (Kind.CLIP, True, "shooting", "shooting"),
        (Kind.QUIZ, True, None, "game_iq"),
        (Kind.QUIZ, False, None, None),
        (Kind.HABITS, True, None, "discipline"),
        (Kind.STORY, True, None, None),
    ],
)
def test_which_stat_an_action_feeds(kind, correct, skill, stat) -> None:
    assert rules.action_stat(kind, correct, skill) == stat


def test_total_xp_is_the_sum_of_the_history() -> None:
    assert rules.total_xp([read(1, D1), Record(Kind.STREAK_BONUS, D1, xp=10)]) == 20
    assert rules.total_xp([]) == 0


@pytest.mark.parametrize(
    ("xp", "number", "floor", "next_at"),
    [
        (0, 1, 0, 30),
        (29, 1, 0, 30),
        (30, 2, 30, 100),
        (1429, 9, 1150, 1430),
        (1430, 10, 1430, 1740),
        (3280, 15, 3280, None),
        (9999, 15, 3280, None),
    ],
)
def test_the_level_of_an_amount_of_xp(xp: int, number: int, floor: int, next_at) -> None:
    reached = rules.level(xp, THRESHOLDS)
    assert (reached.number, reached.floor, reached.next_at) == (number, floor, next_at)
    assert reached.to_next == (None if next_at is None else next_at - xp)


def test_a_big_award_shows_the_highest_level_reached() -> None:
    assert rules.level(250, THRESHOLDS).number == 4


def test_the_card_starts_at_40_grows_by_one_and_stops_at_100() -> None:
    history = [
        Record(Kind.CLIP, D1, 1, stat="dribble"),
        Record(Kind.CLIP, day(2), 2, stat="dribble"),
        Record(Kind.QUIZ, D1, 1, correct=False),
        *[Record(Kind.HABITS, day(n), stat="discipline") for n in range(1, 80)],
    ]
    card = rules.stats(history, NAMES, 40, 100, 1)
    assert card == {
        "dribble": 42,
        "shooting": 40,
        "passing": 40,
        "speed": 40,
        "discipline": 100,
        "game_iq": 40,
    }


# --- The streak (behaviours 15-18) -----------------------------------------------


def test_no_started_day_no_streak() -> None:
    assert streak_on([], 1) == 0
    assert streak_on([Record(Kind.HABITS, D1)], 1) == 0


def test_the_streak_counts_started_days_in_a_row() -> None:
    assert streak_on(reading(1, 2, 3), 3) == 3


def test_today_is_never_missed_yet() -> None:
    assert streak_on(reading(1, 2), 3) == 2


def test_one_missed_day_neither_counts_nor_breaks() -> None:
    history = reading(1, 2, 4)
    assert streak_on(history, 3) == 2
    assert streak_on(history, 4) == 3


def test_two_missed_days_in_a_row_break_the_streak() -> None:
    assert streak_on(reading(1, 2), 5) == 0
    assert streak_on(reading(1, 2, 5), 5) == 1


def test_two_single_misses_apart_do_not_add_up() -> None:
    assert streak_on(reading(1, 3, 5, 7), 7) == 4


def test_the_tolerance_comes_from_the_balance() -> None:
    history = reading(1, 2, 5)
    assert rules.streak(history, day(5), ALL, SEASON, missed_allowed=2) == 3
    assert rules.streak(reading(1, 3), day(3), ALL, SEASON, missed_allowed=0) == 1


def test_days_waiting_for_review_do_not_break_the_streak() -> None:
    available = {1: dt.date.min, 2: dt.date.min, 3: day(6)}
    history = [*reading(1, 2), read(3, day(6))]
    assert streak_on(history, 5, available) == 2
    assert streak_on(history, 6, available) == 3


def test_the_streak_freezes_when_the_season_is_over() -> None:
    history = reading(1, 2, 3)
    assert streak_on(history, 20, season=3) == 3


def test_habits_alone_do_not_keep_the_streak() -> None:
    history = [*reading(1, 2), *[Record(Kind.HABITS, day(n)) for n in (3, 4)]]
    assert streak_on(history, 5) == 0


def test_a_story_after_today_is_not_counted() -> None:
    assert streak_on([read(1, day(3))], 1) == 0


@pytest.mark.parametrize(
    ("count", "bonus"),
    [
        (0, 0),
        (1, 0),
        (3, 10),
        (4, 0),
        (5, 20),
        (7, 40),
        (8, 0),
        (10, 10),
        (12, 20),
        (14, 40),
        (17, 10),
    ],
)
def test_the_bonus_repeats_every_seven_days_and_the_count_keeps_growing(
    count: int, bonus: int
) -> None:
    assert rules.streak_bonus(count, BONUS) == bonus


# --- The stories the child has reached (decisions.md, "Истории") -------------------


def test_nothing_is_reached_before_the_first_day() -> None:
    state = rules.today([], D1, {}, SEASON)
    assert state.screen is Screen.WAITING
    assert rules.reached_day([], state) == 0


def test_the_day_open_today_is_reached_before_its_story_is_read() -> None:
    assert rules.reached_day([], rules.today([], D1, ALL, SEASON)) == 1
    history = reading(1, 2, 3)
    assert rules.reached_day(history, rules.today(history, day(4), ALL, SEASON)) == 4


def test_a_week_away_only_postpones_the_next_day() -> None:
    history = reading(1, 2, 3, 4, 5)
    assert rules.reached_day(history, rules.today(history, day(12), ALL, SEASON)) == 6


def test_while_waiting_the_last_started_day_is_reached() -> None:
    history = reading(1, 2)
    only_two = {1: dt.date.min, 2: dt.date.min}
    state = rules.today(history, day(3), only_two, SEASON)
    assert state.screen is Screen.WAITING
    assert rules.reached_day(history, state) == 2


def test_after_the_season_every_day_stays_reached() -> None:
    history = reading(*range(1, SEASON + 1))
    state = rules.today(history, day(SEASON + 10), ALL, SEASON)
    assert state.screen is Screen.SEASON_OVER
    assert rules.reached_day(history, state) == SEASON


def test_only_stories_reach_a_day() -> None:
    history = [
        Record(Kind.HABITS, D1, xp=10),
        Record(Kind.STREAK_BONUS, D1, xp=10),
        Record(Kind.STORY, D1, None),
    ]
    assert rules.reached_day(history, Today(Screen.WAITING)) == 0
