"""The child's progress on the parent's pages: the dashboard, the data page, the download.

Registered with apps.accounts.child_data from ProgressConfig.ready(), so that
accounts can show it without importing the game.

The dashboard shows how it is going - level, streak, how far in the season,
the card - and nothing more: no answers, no wrong questions, no times of day
(decisions.md, slice 6). The download has the raw rows, because those are what
is kept; next to them the computed summary, marked as computed.
"""

from __future__ import annotations

import datetime as dt
from collections import Counter
from typing import Any

from django.conf import settings

from apps.accounts.child_data import Section
from apps.accounts.models import Child
from apps.progress import rules, services
from apps.progress.models import Action
from apps.progress.rules import Kind
from config import clock

#: Kinds in the order the day goes; also the order of the counts in the download.
KIND_ORDER = (Kind.STORY, Kind.QUIZ, Kind.TRAINING, Kind.HABITS, Kind.STREAK_BONUS)


def _days_started(child: Child) -> int:
    numbers = child.actions.filter(kind=Kind.STORY).values_list("day_number", flat=True)
    return max((number for number in numbers if number is not None), default=0)


def _training_days(child: Child) -> int:
    """Dates with "Днес тренирах" reported - a rest day included."""
    return child.actions.filter(kind=Kind.TRAINING).count()


def summary(child: Child, now: dt.datetime) -> dict[str, Any]:
    progress = services.standing(child, now)
    return {
        "level": progress.level,
        "max_level": progress.max_level,
        "streak": progress.streak,
        "days_started": _days_started(child),
        "season_days": settings.GAME["season"]["days"],
        "training_days": _training_days(child),
        "season": progress.season,
        "season_over": progress.today.screen == "season_over",
        "card": services.card(progress),
    }


def _moment(value: dt.datetime) -> str:
    return clock.game_day(value).isoformat(timespec="seconds")


def export(child: Child, now: dt.datetime) -> dict[str, Any]:
    actions = list(Action.objects.filter(child=child).order_by("created_at", "pk"))
    progress = services.standing(child, now)
    counts = Counter(action.kind for action in actions)
    return {
        "actions": [
            {
                "kind": action.kind,
                "day_number": action.day_number,
                "on_date": action.on_date.isoformat(),
                "xp": action.xp,
                "correct": action.correct,
                "stat": action.stat or None,
                "parts": action.parts,
                "created_at": _moment(action.created_at),
            }
            for action in actions
        ],
        "computed": {
            "note": "Изчислено от редовете горе в момента на изтеглянето; не се пази отделно.",
            "level": progress.level.number,
            "xp": progress.level.xp,
            "xp_to_next_level": progress.level.to_next,
            "streak": progress.streak,
            "days_started": _days_started(child),
            "training_days": _training_days(child),
            "parts_per_point": rules.parts_per_point(len(settings.GAME["training"]["skills"])),
            "stats": dict(progress.stats),
            "actions_by_kind": [
                {"kind": kind.value, "count": counts.get(kind.value, 0)} for kind in KIND_ORDER
            ],
        },
    }


SECTION = Section(
    name="progress",
    summary=summary,
    summary_template="progress/parent_summary.html",
    export=export,
    export_template="progress/parent_data.html",
    not_exported={
        "progress.Action.child": "Файлът е подреден по деца: всеки ред е под своето дете.",
    },
    position=10,
)
