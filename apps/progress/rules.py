"""The rules of the daily cycle: XP, levels, streak, the day a child plays, the card.

Pure functions only: no database, no settings, no clock. Everything comes in as
arguments - the child's history as plain records, today's date, the balance
from data/game.toml - and goes out as plain values. That is what makes them
testable to the last branch (the CI gate is 100 % of branches for this file)
and what lets the 30-day simulation run thousands of children in a second.

Decisions behind the rules: docs/decisions.md, slice 5. In short:

* The child gets the next day of content on each new calendar day (Europe/Sofia),
  but only once the previous one was started, i.e. its story was read. No story
  is ever lost; at most one new day per calendar day.
* The story unlocks the question; habits are any time.
* The streak counts started days. One missed calendar day is tolerated (it
  neither counts nor breaks); days on which no new day could be had through no
  fault of the child (waiting for review, the season over) are not missed.
* Levels and the card are computed from the history, never stored.
* The stories a child may read again are days 1 to the day reached - also
  computed, never stored.
* "Днес тренирах" (slice 8b) is reported once per calendar date, like the
  habits. It gives the same XP for a rest day; a fixed pool of points is split
  evenly between the ticked skills and kept in exact parts.
* The rule of the week (slice 8c) follows the day of content; the rules a child
  may read again are those whose week has begun - computed, never stored.
"""

from __future__ import annotations

import bisect
import datetime as dt
import math
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum

#: The stats an action feeds. The afternoon feeds training.skills (slice 8b).
QUIZ_STAT = "game_iq"
HABITS_STAT = "discipline"


class Kind(StrEnum):
    STORY = "story"
    QUIZ = "quiz"
    HABITS = "habits"
    STREAK_BONUS = "streak_bonus"
    #: "Днес тренирах" or "Днес почивах" - the XP of the afternoon (slice 8b).
    TRAINING = "training"
    #: One ticked skill of that report: its parts of the pool, no XP.
    TRAINING_STAT = "training_stat"


#: What the child does with a day of content - at most once per day.
DAY_KINDS = (Kind.STORY, Kind.QUIZ)
#: What happens at most once per calendar day.
DATE_KINDS = (Kind.HABITS, Kind.STREAK_BONUS, Kind.TRAINING)
#: At most once per calendar day and stat.
STAT_KINDS = (Kind.TRAINING_STAT,)


@dataclass(frozen=True)
class Record:
    """One thing that happened, as kept in progress.Action."""

    kind: Kind
    on_date: dt.date
    day_number: int | None = None
    xp: int = 0
    correct: bool | None = None
    stat: str | None = None
    #: Parts of a point (see :func:`parts_per_point`) - for a trained skill only.
    parts: int = 0


class Screen(StrEnum):
    PLAY = "play"  # a day of content is open today
    WAITING = "waiting"  # the next day exists in the season but is not available yet
    SEASON_OVER = "season_over"


@dataclass(frozen=True)
class Today:
    screen: Screen
    #: The day of content open today (PLAY only).
    day_number: int | None = None
    #: Its story was read - today, by definition, since a started day closes at midnight.
    started: bool = False
    quiz_done: bool = False
    quiz_correct: bool | None = None
    habits_done: bool = False
    #: No day was ever started.
    first_time: bool = False
    #: "Днес тренирах" (or "почивах") reported today.
    training_done: bool = False


class Step(StrEnum):
    """What the child can still do today, in the order of the day."""

    STORY = "story"
    TRAINING = "training"
    QUIZ = "quiz"
    HABITS = "habits"


class Refusal(StrEnum):
    NOT_PLAYING = "not_playing"  # waiting or season over
    DAY_OVER = "day_over"  # the form was for another day - usually yesterday's, after midnight
    STORY_FIRST = "story_first"
    DONE = "done"


def next_step(today: Today) -> Step | None:
    """The first thing not done yet; None: everything is done, or the season is over.

    An order for the eye only. It locks nothing: the evening question is open as
    soon as the story is read, whatever this says (behaviour 135).
    """
    if today.screen is Screen.SEASON_OVER:
        return None
    playing = today.screen is Screen.PLAY
    if playing and not today.started:
        return Step.STORY
    if not today.training_done:
        return Step.TRAINING
    if playing and not today.quiz_done:
        return Step.QUIZ
    if not today.habits_done:
        return Step.HABITS
    return None


@dataclass(frozen=True)
class Level:
    number: int
    xp: int
    #: XP at which this level started and at which the next one starts (None: the last level).
    floor: int
    next_at: int | None

    @property
    def to_next(self) -> int | None:
        return None if self.next_at is None else self.next_at - self.xp


# --- The day of content ----------------------------------------------------------


def _starts(history: Iterable[Record]) -> dict[dt.date, int]:
    """Calendar date -> the day of content whose story was read on it."""
    return {
        record.on_date: record.day_number
        for record in history
        if record.kind is Kind.STORY and record.day_number is not None
    }


def _available(day_number: int, on: dt.date, available_from: Mapping[int, dt.date]) -> bool:
    first = available_from.get(day_number)
    return first is not None and first <= on


def today(
    history: Sequence[Record],
    on: dt.date,
    available_from: Mapping[int, dt.date],
    season_days: int,
) -> Today:
    """Which screen the child sees on the calendar date ``on``.

    ``available_from`` maps a day of content to the first date a child may get
    it; a day missing from it is not available at all (not loaded, or not
    verified while unverified content is not served).
    """
    stories = [r for r in history if r.kind is Kind.STORY and r.day_number is not None]
    last = max(stories, key=lambda record: record.day_number or 0, default=None)

    if last is not None and last.on_date >= on:
        number = last.day_number
        quiz = next((r for r in history if r.kind is Kind.QUIZ and r.day_number == number), None)
        return Today(
            screen=Screen.PLAY,
            day_number=number,
            started=True,
            quiz_done=quiz is not None,
            quiz_correct=None if quiz is None else quiz.correct,
            habits_done=_habits_done(history, on),
            training_done=_training_done(history, on),
        )

    candidate = (last.day_number if last is not None else 0) + 1
    first_time = last is None
    if candidate > season_days:
        return Today(
            Screen.SEASON_OVER,
            habits_done=_habits_done(history, on),
            training_done=_training_done(history, on),
        )
    if not _available(candidate, on, available_from):
        return Today(
            Screen.WAITING,
            habits_done=_habits_done(history, on),
            first_time=first_time,
            training_done=_training_done(history, on),
        )
    return Today(
        Screen.PLAY,
        day_number=candidate,
        habits_done=_habits_done(history, on),
        first_time=first_time,
        training_done=_training_done(history, on),
    )


def _done_on(history: Iterable[Record], on: dt.date, kind: Kind) -> bool:
    return any(r.kind is kind and r.on_date == on for r in history)


def _habits_done(history: Iterable[Record], on: dt.date) -> bool:
    return _done_on(history, on, Kind.HABITS)


def _training_done(history: Iterable[Record], on: dt.date) -> bool:
    return _done_on(history, on, Kind.TRAINING)


def refusal(
    state: Today,
    kind: Kind,
    day_number: int | None = None,
) -> Refusal | None:
    """Why the child may not do ``kind`` now, or None if it may."""
    if kind in (Kind.STREAK_BONUS, Kind.TRAINING_STAT):
        raise ValueError(f"{kind.value} is given by the rules, never asked for.")
    if kind in (Kind.HABITS, Kind.TRAINING):
        # Any time of the calendar day - before the story, while waiting - but
        # not after the season. Decision: docs/decisions.md, "Днес тренирах".
        if state.screen is Screen.SEASON_OVER:
            return Refusal.NOT_PLAYING
        done = state.habits_done if kind is Kind.HABITS else state.training_done
        return Refusal.DONE if done else None
    if state.screen is not Screen.PLAY:
        return Refusal.NOT_PLAYING
    if day_number != state.day_number:
        return Refusal.DAY_OVER
    if kind is Kind.STORY:
        return Refusal.DONE if state.started else None
    if not state.started:
        return Refusal.STORY_FIRST
    return Refusal.DONE if state.quiz_done else None


# --- The stories the child has reached ---------------------------------------------


def reached_day(history: Iterable[Record], state: Today) -> int:
    """The highest day of content the child has reached; 0 before the first.

    The day open today counts before its story is read: /play/ already shows
    it. While waiting and after the season it is the last day started. Days
    come one by one, so every day up to this one was on /play/ once - a week
    away only postpones the next. Decision: docs/decisions.md, "Истории".
    """
    started = max(
        (r.day_number for r in history if r.kind is Kind.STORY and r.day_number is not None),
        default=0,
    )
    return max(started, state.day_number or 0)


# --- The rule of the week (slice 8c) ------------------------------------------------


@dataclass(frozen=True)
class Week:
    """The days of content a rule of the week covers."""

    rule: int
    first_day: int
    last_day: int


def rule_of_day(day_number: int | None, weeks: Iterable[Week]) -> int | None:
    """The rule shown with a day of content; None without a day or without a rule."""
    if day_number is None:
        return None
    return next(
        (week.rule for week in weeks if week.first_day <= day_number <= week.last_day), None
    )


def reached_rules(reached: int, weeks: Iterable[Week]) -> set[int]:
    """The rules whose week the child has reached: day 1 of it was on /play/ once."""
    return {week.rule for week in weeks if week.first_day <= reached}


# --- XP and the card -------------------------------------------------------------


def action_xp(kind: Kind, xp_table: Mapping[str, int], divisor: int, correct: bool = True) -> int:
    """XP for one action. A wrong answer gets the right one's XP divided, rounded down."""
    if kind is Kind.STREAK_BONUS:
        raise ValueError("Streak bonuses come from streak_bonus().")
    if kind is Kind.TRAINING_STAT:
        raise ValueError("A trained skill gives parts of the pool, no XP: training_parts().")
    base = xp_table[kind.value]
    if kind is Kind.QUIZ and not correct:
        return base // divisor
    return base


def action_stat(kind: Kind, correct: bool = True) -> str | None:
    """Which stat of the card an action feeds, if any.

    A wrong answer feeds nothing: game_iq is the one stat a child cannot talk up.
    Habits feed discipline for being reported, whatever the answers were.
    """
    if kind is Kind.QUIZ:
        return QUIZ_STAT if correct else None
    if kind is Kind.HABITS:
        return HABITS_STAT
    return None


def parts_per_point(skill_count: int) -> int:
    """How many parts make one point of the card.

    The least common multiple of 1 .. ``skill_count``: a pool of whole points
    then splits evenly between any number of ticked skills, with nothing lost to
    rounding and no skill favoured. Four skills: 12.
    """
    return math.lcm(*range(1, skill_count + 1))


def training_parts(ticked: Iterable[str], skills: Sequence[str], pool: int) -> dict[str, int]:
    """The pool of the day, in parts, split evenly between the ticked skills.

    A skill ticked twice (two activities of the same skill) counts once, so
    ticking everything never gives more. Nothing ticked - a rest day - is nothing.
    """
    chosen = set(ticked)
    unknown = chosen - set(skills)
    if unknown:
        raise ValueError(f"Not a skill of the afternoon: {', '.join(sorted(unknown))}")
    if not chosen:
        return {}
    share = pool * parts_per_point(len(skills)) // len(chosen)
    return {skill: share for skill in skills if skill in chosen}


def total_xp(history: Iterable[Record]) -> int:
    return sum(record.xp for record in history)


def level(xp: int, thresholds: Sequence[int]) -> Level:
    """The level reached with ``xp``; thresholds are cumulative, index 0 is level 1."""
    number = bisect.bisect_right(thresholds, xp)
    next_at = thresholds[number] if number < len(thresholds) else None
    return Level(number=number, xp=xp, floor=thresholds[number - 1], next_at=next_at)


def stats(
    history: Iterable[Record],
    names: Sequence[str],
    start: int,
    maximum: int,
    per_action: int,
    parts_per_point: int,
) -> dict[str, int]:
    """The card: each stat is its start value plus points for its own actions, capped.

    An action of the question or the habits is ``per_action`` points; a trained
    skill brings its parts, and the card shows the whole points of them. No cap
    per level - only ``maximum`` (decisions.md, slices 5 and 8b).
    """
    actions: Counter[str] = Counter()
    parts: Counter[str] = Counter()
    for record in history:
        if not record.stat:
            continue
        if record.kind is Kind.TRAINING_STAT:
            parts[record.stat] += record.parts
        else:
            actions[record.stat] += 1
    return {
        name: min(start + per_action * actions[name] + parts[name] // parts_per_point, maximum)
        for name in names
    }


# --- The streak ------------------------------------------------------------------


def _streak_counts(
    history: Sequence[Record],
    on: dt.date,
    available_from: Mapping[int, dt.date],
    season_days: int,
    missed_allowed: int,
) -> list[int]:
    """The streak at the end of each calendar day from the first start to ``on``.

    One walk over the dates for both :func:`streak` (the last value) and
    :func:`best_streak` (the largest), so that there is a single reading of
    what a missed day is.
    """
    starts = _starts(history)
    counts: list[int] = []
    count = 0
    missed = 0
    last_started = 0
    day = min(starts, default=on + dt.timedelta(days=1))
    while day <= on:
        if day in starts:
            count += 1
            missed = 0
            last_started = starts[day]
        elif day < on and _could_start(last_started + 1, day, available_from, season_days):
            missed += 1
            if missed > missed_allowed:
                count = 0
        counts.append(count)
        day += dt.timedelta(days=1)
    return counts


def streak(
    history: Sequence[Record],
    on: dt.date,
    available_from: Mapping[int, dt.date],
    season_days: int,
    missed_allowed: int,
) -> int:
    """Started days in a row as of ``on`` (which itself is never counted as missed).

    A calendar day without a started day is *missed* only if the child could
    have started one: the next day of content was in the season and available
    on that date. Up to ``missed_allowed`` missed days in a row neither count
    nor break; one more and the streak is zero.
    """
    counts = _streak_counts(history, on, available_from, season_days, missed_allowed)
    return counts[-1] if counts else 0


def best_streak(
    history: Sequence[Record],
    on: dt.date,
    available_from: Mapping[int, dt.date],
    season_days: int,
    missed_allowed: int,
) -> int:
    """The longest streak the child ever had up to ``on`` - it never goes down.

    The rewards of the locker (slice 7) use this one: a sticker for a streak of
    7 stays after the streak breaks.
    """
    return max(_streak_counts(history, on, available_from, season_days, missed_allowed), default=0)


def _could_start(
    candidate: int, on: dt.date, available_from: Mapping[int, dt.date], season_days: int
) -> bool:
    return candidate <= season_days and _available(candidate, on, available_from)


def streak_bonus(count: int, table: Mapping[str, int]) -> int:
    """The bonus for reaching ``count``. The largest key is the length of the cycle."""
    if count <= 0:
        return 0
    bonuses = {int(day): xp for day, xp in table.items()}
    cycle = max(bonuses)
    return bonuses.get((count - 1) % cycle + 1, 0)
