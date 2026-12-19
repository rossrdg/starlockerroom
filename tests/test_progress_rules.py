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
XP = {"story": 10, "quiz": 25, "habits": 10, "training": 16}
BONUS = {"3": 10, "5": 20, "7": 40}
THRESHOLDS = [0, 30, 100, 200, 330, 490, 680, 900, 1150, 1430, 1740, 2080, 2450, 2850, 3280]
NAMES = ["dribble", "shooting", "passing", "speed", "discipline", "game_iq"]
SKILLS = ["dribble", "shooting", "passing", "speed"]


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


def test_the_done_flags_belong_to_the_open_day() -> None:
    history = [
        read(1, day(1)),
        Record(Kind.QUIZ, day(1), 1, xp=12, correct=False),
        Record(Kind.HABITS, day(1), xp=10, stat="discipline"),
    ]
    state = rules.today(history, day(1), ALL, SEASON)
    assert (state.quiz_done, state.quiz_correct, state.habits_done) == (True, False, True)
    next_day = rules.today(history, day(2), ALL, SEASON)
    assert (next_day.quiz_done, next_day.habits_done) == (False, False)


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
    ("state", "kind", "day_number", "expected"),
    [
        (playing(), Kind.STORY, 4, None),
        (playing(started=True), Kind.STORY, 4, Refusal.DONE),
        (playing(), Kind.STORY, 3, Refusal.DAY_OVER),
        (playing(), Kind.STORY, None, Refusal.DAY_OVER),
        (playing(), Kind.QUIZ, 4, Refusal.STORY_FIRST),
        (playing(started=True), Kind.QUIZ, 4, None),
        (playing(started=True, quiz_done=True), Kind.QUIZ, 4, Refusal.DONE),
        (Today(Screen.WAITING), Kind.STORY, 4, Refusal.NOT_PLAYING),
        (Today(Screen.SEASON_OVER), Kind.QUIZ, 30, Refusal.NOT_PLAYING),
        (playing(), Kind.HABITS, None, None),
        (Today(Screen.WAITING), Kind.HABITS, None, None),
        (playing(habits_done=True), Kind.HABITS, None, Refusal.DONE),
        (Today(Screen.SEASON_OVER), Kind.HABITS, None, Refusal.NOT_PLAYING),
        # Slice 8b, behaviour 64: the afternoon is like the habits.
        (playing(), Kind.TRAINING, None, None),
        (Today(Screen.WAITING), Kind.TRAINING, None, None),
        (playing(habits_done=True), Kind.TRAINING, None, None),
        (playing(training_done=True), Kind.TRAINING, None, Refusal.DONE),
        (playing(training_done=True), Kind.HABITS, None, None),
        (Today(Screen.SEASON_OVER), Kind.TRAINING, None, Refusal.NOT_PLAYING),
    ],
)
def test_what_the_child_may_do(state, kind, day_number, expected) -> None:
    assert rules.refusal(state, kind, day_number) is expected


@pytest.mark.parametrize("kind", [Kind.STREAK_BONUS, Kind.TRAINING_STAT])
def test_nobody_asks_for_what_the_rules_give(kind: Kind) -> None:
    with pytest.raises(ValueError, match="never asked for"):
        rules.refusal(playing(), kind, 4)


# --- XP and the card (behaviours 7, 9, 10, 11, 19-21) -----------------------------


@pytest.mark.parametrize(
    ("kind", "correct", "xp"),
    [
        (Kind.STORY, True, 10),
        (Kind.QUIZ, True, 25),
        (Kind.QUIZ, False, 12),
        (Kind.HABITS, True, 10),
        (Kind.TRAINING, True, 16),
    ],
)
def test_xp_of_each_action(kind: Kind, correct: bool, xp: int) -> None:
    assert rules.action_xp(kind, XP, 2, correct) == xp


def test_a_streak_bonus_has_no_action_xp() -> None:
    with pytest.raises(ValueError, match="streak_bonus"):
        rules.action_xp(Kind.STREAK_BONUS, XP, 2)


def test_a_trained_skill_has_no_action_xp() -> None:
    with pytest.raises(ValueError, match="training_parts"):
        rules.action_xp(Kind.TRAINING_STAT, XP, 2)


@pytest.mark.parametrize(
    ("kind", "correct", "stat"),
    [
        (Kind.QUIZ, True, "game_iq"),
        (Kind.QUIZ, False, None),
        (Kind.HABITS, True, "discipline"),
        (Kind.STORY, True, None),
        (Kind.TRAINING, True, None),
    ],
)
def test_which_stat_an_action_feeds(kind, correct, stat) -> None:
    assert rules.action_stat(kind, correct) == stat


def test_only_the_afternoon_feeds_the_four_skills() -> None:
    """Slice 8b (replaces 53): an action feeds game_iq or discipline, never a skill."""
    fed = {
        rules.action_stat(kind, correct)
        for kind in Kind
        if kind not in (Kind.STREAK_BONUS, Kind.TRAINING_STAT)
        for correct in (True, False)
    }
    assert fed.isdisjoint(SKILLS)


def test_there_is_no_clip_any_more() -> None:
    """Slice 8a, behaviour 51; slice 8b adds the afternoon - never a clip."""
    assert {kind.value for kind in Kind} == {
        "story",
        "quiz",
        "habits",
        "streak_bonus",
        "training",
        "training_stat",
    }
    assert {kind.value for kind in rules.DAY_KINDS} == {"story", "quiz"}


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
        Record(Kind.QUIZ, D1, 1, correct=True, stat="game_iq"),
        Record(Kind.QUIZ, day(2), 2, correct=True, stat="game_iq"),
        Record(Kind.QUIZ, day(3), 3, correct=False),
        *[Record(Kind.HABITS, day(n), stat="discipline") for n in range(1, 80)],
    ]
    card = rules.stats(history, NAMES, 40, 100, 1, 12)
    assert card == {
        "dribble": 40,
        "shooting": 40,
        "passing": 40,
        "speed": 40,
        "discipline": 100,
        "game_iq": 42,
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


# --- "Днес тренирах" (slice 8b, behaviours 62-64) ---------------------------------


@pytest.mark.parametrize(("count", "parts"), [(1, 1), (2, 2), (3, 6), (4, 12), (5, 60)])
def test_parts_make_any_split_exact(count: int, parts: int) -> None:
    assert rules.parts_per_point(count) == parts


@pytest.mark.parametrize(
    ("ticked", "shares"),
    [
        (["dribble"], {"dribble": 24}),
        (["dribble", "passing"], {"dribble": 12, "passing": 12}),
        (["speed", "dribble", "passing"], {"dribble": 8, "passing": 8, "speed": 8}),
        (SKILLS, dict.fromkeys(SKILLS, 6)),
        # Two activities of one skill are one skill: ticking more gives nothing more.
        (["dribble", "dribble"], {"dribble": 24}),
        (["dribble", "dribble", "passing"], {"dribble": 12, "passing": 12}),
        ([], {}),
    ],
)
def test_the_pool_is_split_evenly(ticked: list[str], shares: dict[str, int]) -> None:
    """Behaviour 62: a pool of 2 points is 24 parts, whatever the number of skills."""
    split = rules.training_parts(ticked, SKILLS, 2)
    assert split == shares
    assert not split or sum(split.values()) == 2 * 12


def test_only_a_skill_of_the_afternoon_takes_a_share() -> None:
    with pytest.raises(ValueError, match="game_iq"):
        rules.training_parts(["dribble", "game_iq"], SKILLS, 2)


def trained(on: dt.date, **parts: int) -> list[Record]:
    return [
        Record(Kind.TRAINING, on, xp=16),
        *[Record(Kind.TRAINING_STAT, on, stat=skill, parts=n) for skill, n in parts.items()],
    ]


def test_the_card_shows_the_whole_points_of_the_parts() -> None:
    """Behaviour 63: 8 + 8 parts is one point; the 4 left wait for the next time."""
    history = [*trained(D1, dribble=8, passing=8, speed=8), *trained(day(2), dribble=8)]
    card = rules.stats(history, NAMES, 40, 100, 1, 12)
    assert (card["dribble"], card["passing"], card["shooting"]) == (41, 40, 40)
    history += trained(day(3), dribble=8)
    assert rules.stats(history, NAMES, 40, 100, 1, 12)["dribble"] == 42


def test_the_parts_stop_at_100_and_mix_with_the_other_actions() -> None:
    history = [
        *[r for n in range(1, 40) for r in trained(day(n), shooting=24)],
        Record(Kind.QUIZ, D1, 1, correct=True, stat="game_iq"),
    ]
    card = rules.stats(history, NAMES, 40, 100, 1, 12)
    assert (card["shooting"], card["game_iq"], card["dribble"]) == (100, 41, 40)


def test_a_rest_day_is_reported_and_feeds_nothing() -> None:
    history = trained(D1)
    assert rules.today(history, D1, ALL, SEASON).training_done
    assert not rules.today(history, day(2), ALL, SEASON).training_done
    assert rules.stats(history, NAMES, 40, 100, 1, 12) == dict.fromkeys(NAMES, 40)


@pytest.mark.parametrize(
    ("history", "on", "screen"),
    [
        ([], D1, Screen.PLAY),
        ([read(1, D1)], D1, Screen.PLAY),
        ([], D1, Screen.WAITING),
        ([read(n, day(n)) for n in range(1, SEASON + 1)], day(SEASON + 1), Screen.SEASON_OVER),
    ],
)
def test_training_today_is_seen_on_every_screen(history, on, screen) -> None:
    """Behaviour 64: reported once per calendar date, before the story, while waiting."""
    available = {} if screen is Screen.WAITING else ALL
    state = rules.today([*history, *trained(on)], on, available, SEASON)
    assert (state.screen, state.training_done) == (screen, True)


def test_the_afternoon_does_not_keep_the_streak() -> None:
    history = [read(1, D1), *trained(day(2)), *trained(day(3)), *trained(day(4))]
    assert rules.streak(history, day(4), ALL, SEASON, 1) == 0


# --- The rule of the week (slice 8c, behaviour 76) ---------------------------------

WEEKS = [rules.Week(1, 1, 7), rules.Week(2, 8, 14), rules.Week(5, 29, 30)]


@pytest.mark.parametrize(
    ("day_number", "rule"),
    [(1, 1), (7, 1), (8, 2), (14, 2), (15, None), (29, 5), (30, 5), (None, None)],
)
def test_the_rule_follows_the_day_of_content(day_number, rule) -> None:
    assert rules.rule_of_day(day_number, WEEKS) == rule


def test_no_rules_no_rule() -> None:
    assert rules.rule_of_day(3, []) is None
    assert rules.reached_rules(30, []) == set()


@pytest.mark.parametrize(
    ("reached", "opened"),
    [(0, set()), (1, {1}), (7, {1}), (8, {1, 2}), (28, {1, 2}), (29, {1, 2, 5})],
)
def test_the_rules_reached_are_those_whose_week_began(reached, opened) -> None:
    assert rules.reached_rules(reached, WEEKS) == opened
