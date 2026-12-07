"""What the child has unlocked in the locker: pure functions, no database.

Nothing unlocked is ever stored (decisions.md, slice 7): a reward is unlocked
when the child's actions meet its one condition, and that is counted from the
same history as the level and the card, every time. The server decides; the
client never says what it has.

The counts, one per kind of condition:

* ``days`` - days of content started (stories read);
* ``streak`` - the best streak ever, so that a sticker stays after the streak
  breaks; counted by apps.progress.rules, the one reading of a missed day;
* ``quiz_correct`` - right answers; wrong ones count for nothing;
* ``habits`` - days with the habits reported;
* ``clips`` - clips watched;
* ``level`` - from the whole XP, streak bonuses included. Bonuses count for
  nothing else.

The CI gate is 100 % of branches for this file, like apps/progress/rules.py.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum

from apps.progress import rules as progress
from apps.progress.rules import Kind, Record


class Condition(StrEnum):
    DAYS = "days"
    STREAK = "streak"
    QUIZ_CORRECT = "quiz_correct"
    HABITS = "habits"
    CLIPS = "clips"
    LEVEL = "level"


@dataclass(frozen=True)
class Unlock:
    condition: Condition
    n: int


@dataclass(frozen=True)
class Tally:
    """How far the child is, in each of the counts a condition can use."""

    days: int = 0
    streak: int = 0
    quiz_correct: int = 0
    habits: int = 0
    clips: int = 0
    level: int = 1

    def value(self, condition: Condition) -> int:
        return getattr(self, condition.value)


def tally(
    history: Sequence[Record],
    on: dt.date,
    available_from: Mapping[int, dt.date],
    season_days: int,
    missed_allowed: int,
    thresholds: Sequence[int],
) -> Tally:
    return Tally(
        days=len(
            {r.day_number for r in history if r.kind is Kind.STORY and r.day_number is not None}
        ),
        streak=progress.best_streak(history, on, available_from, season_days, missed_allowed),
        quiz_correct=sum(1 for r in history if r.kind is Kind.QUIZ and r.correct),
        habits=sum(1 for r in history if r.kind is Kind.HABITS),
        clips=sum(1 for r in history if r.kind is Kind.CLIP),
        level=progress.level(progress.total_xp(history), thresholds).number,
    )


def is_unlocked(unlock: Unlock, counts: Tally) -> bool:
    return counts.value(unlock.condition) >= unlock.n


def towards(unlock: Unlock, counts: Tally) -> int:
    """How much of ``n`` the child has - for "Верни отговори: 3 от 5". Never above ``n``."""
    return min(counts.value(unlock.condition), unlock.n)


def unlocked(catalogue: Sequence[tuple[str, Unlock]], counts: Tally) -> list[str]:
    """The ids that are unlocked, in the order of the catalogue."""
    return [content_id for content_id, unlock in catalogue if is_unlocked(unlock, counts)]


def newly_unlocked(
    catalogue: Sequence[tuple[str, Unlock]], before: Tally, after: Tally
) -> list[str]:
    """What one action unlocked: unlocked after it and not before, in catalogue order."""
    return [
        content_id
        for content_id, unlock in catalogue
        if is_unlocked(unlock, after) and not is_unlocked(unlock, before)
    ]
