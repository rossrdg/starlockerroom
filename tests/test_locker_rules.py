"""Slice 7, behaviours 13-19: what unlocks what, as pure functions.

No database. The CI gate is 100 % of branches for apps/locker/rules.py, like
apps/progress/rules.py; best_streak lives in the latter and is covered here too.
"""

from __future__ import annotations

import datetime as dt

import pytest

from apps.locker import rules
from apps.locker.rules import Condition, Tally, Unlock
from apps.progress import rules as progress
from apps.progress.rules import Kind, Record

START = dt.date(2027, 1, 4)
SEASON = 30
OPEN = dict.fromkeys(range(1, SEASON + 1), dt.date.min)
THRESHOLDS = [0, 30, 100, 200, 330]


def day(offset: int) -> dt.date:
    return START + dt.timedelta(days=offset)


def stories(*offsets: int) -> list[Record]:
    """A story read on each of the given day offsets, days of content 1, 2, 3..."""
    return [Record(Kind.STORY, day(o), number, xp=10) for number, o in enumerate(offsets, 1)]


def count(history: list[Record], on: dt.date | None = None, available=None) -> Tally:
    return rules.tally(
        history, on or day(60), available if available is not None else OPEN, SEASON, 1, THRESHOLDS
    )


# --- 13: each condition on its threshold ---------------------------------------------


@pytest.mark.parametrize(
    ("condition", "n", "counts"),
    [
        (Condition.DAYS, 3, Tally(days=3)),
        (Condition.STREAK, 7, Tally(streak=7)),
        (Condition.QUIZ_CORRECT, 5, Tally(quiz_correct=5)),
        (Condition.HABITS, 5, Tally(habits=5)),
        (Condition.CLIPS, 5, Tally(clips=5)),
        (Condition.LEVEL, 4, Tally(level=4)),
    ],
)
def test_each_condition_opens_on_its_threshold_and_not_one_below(condition, n, counts) -> None:
    unlock = Unlock(condition, n)
    assert rules.is_unlocked(unlock, counts)
    below = Tally(**{**counts.__dict__, condition.value: counts.value(condition) - 1})
    assert not rules.is_unlocked(unlock, below)


def test_the_conditions_are_exactly_those_of_the_catalogue() -> None:
    from apps.content.models import Reward

    assert [c.value for c in Condition] == list(Reward.UNLOCKS)


# --- 14-15: the best streak ----------------------------------------------------------


def test_the_best_streak_stays_after_the_streak_breaks() -> None:
    history = stories(0, 1, 2, 3, 4, 5, 6, 10, 11)  # seven in a row, a gap of three, two
    assert progress.streak(history, day(11), OPEN, SEASON, 1) == 2
    assert progress.best_streak(history, day(11), OPEN, SEASON, 1) == 7
    assert rules.is_unlocked(Unlock(Condition.STREAK, 7), count(history, day(11)))


def test_one_missed_day_neither_counts_nor_breaks_two_break() -> None:
    one_gap = stories(0, 1, 3, 4)  # day 2 missed
    assert progress.best_streak(one_gap, day(4), OPEN, SEASON, 1) == 4
    two_gaps = stories(0, 1, 4, 5)  # days 2 and 3 missed
    assert progress.best_streak(two_gaps, day(5), OPEN, SEASON, 1) == 2


def test_a_day_with_nothing_to_start_is_not_missed() -> None:
    # Day 3 of content is available only from day(5): days 2-4 were waiting.
    available = {1: dt.date.min, 2: dt.date.min, 3: day(5), 4: day(5)}
    history = stories(0, 1, 5, 6)
    assert progress.best_streak(history, day(6), available, SEASON, 1) == 4


def test_no_history_means_no_streak_and_a_start_after_the_date_counts_nothing() -> None:
    assert progress.best_streak([], day(3), OPEN, SEASON, 1) == 0
    assert progress.streak([], day(3), OPEN, SEASON, 1) == 0
    assert progress.best_streak(stories(5), day(3), OPEN, SEASON, 1) == 0


def test_streak_and_best_streak_agree_while_the_streak_only_grows() -> None:
    history = stories(0, 1, 2)
    assert progress.streak(history, day(2), OPEN, SEASON, 1) == 3
    assert progress.best_streak(history, day(2), OPEN, SEASON, 1) == 3


# --- 16-18: what each count counts ---------------------------------------------------


def test_each_count_counts_only_its_own_actions() -> None:
    history = [
        *stories(0, 1),
        Record(Kind.STORY, day(1), 2, xp=10),  # the same day of content again: one day
        Record(Kind.QUIZ, day(0), 1, xp=25, correct=True),
        Record(Kind.QUIZ, day(1), 2, xp=12, correct=False),
        Record(Kind.HABITS, day(0), xp=10, stat="discipline"),
        Record(Kind.HABITS, day(1), xp=10, stat="discipline"),
        Record(Kind.HABITS, day(2), xp=10, stat="discipline"),
        Record(Kind.CLIP, day(0), 1, xp=15, stat="dribble"),
        Record(Kind.STREAK_BONUS, day(1), xp=200),
    ]
    counts = count(history, day(2))
    assert counts.days == 2
    assert counts.quiz_correct == 1
    assert counts.habits == 3
    assert counts.clips == 1
    assert counts.streak == 2


def test_the_level_counts_the_streak_bonus_too() -> None:
    without = [Record(Kind.QUIZ, day(0), 1, xp=25, correct=True)]
    assert count(without).level == 1
    with_bonus = [*without, Record(Kind.STREAK_BONUS, day(0), xp=10)]
    assert count(with_bonus).level == 2  # 35 XP: past the threshold of 30


def test_an_empty_history_unlocks_nothing() -> None:
    counts = count([])
    assert counts == Tally(level=1)
    catalogue = [("a", Unlock(Condition.DAYS, 1)), ("b", Unlock(Condition.LEVEL, 2))]
    assert rules.unlocked(catalogue, counts) == []


def test_towards_shows_how_far_and_never_more_than_n() -> None:
    unlock = Unlock(Condition.QUIZ_CORRECT, 5)
    assert rules.towards(unlock, Tally(quiz_correct=3)) == 3
    assert rules.towards(unlock, Tally(quiz_correct=9)) == 5


# --- 19: what one action unlocked ----------------------------------------------------


def test_newly_unlocked_is_the_difference_in_catalogue_order() -> None:
    catalogue = [
        ("days-1", Unlock(Condition.DAYS, 1)),
        ("level-2", Unlock(Condition.LEVEL, 2)),
        ("days-2", Unlock(Condition.DAYS, 2)),
        ("days-3", Unlock(Condition.DAYS, 3)),
    ]
    before = Tally(days=1, level=1)
    after = Tally(days=2, level=2)
    assert rules.unlocked(catalogue, after) == ["days-1", "level-2", "days-2"]
    assert rules.newly_unlocked(catalogue, before, after) == ["level-2", "days-2"]
    assert rules.newly_unlocked(catalogue, after, after) == []
