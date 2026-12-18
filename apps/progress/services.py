"""The daily cycle against the database: read the history, ask the rules, write one row.

Every action of the child goes through :func:`act`. It locks the child's row,
so two requests of the same child (a double click, two tabs) run one after the
other and the second sees what the first wrote; the unique constraints on
progress.Action are the last line behind that. The client sends only *what* was
done ("read", "watched", option "b", "reported"); how much it is worth is
decided here and in apps.progress.rules - never by the client.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

from django.conf import settings
from django.db import IntegrityError, transaction

from apps.accounts.models import Child
from apps.content.models import Clip, Day
from apps.content.services import video_is_available
from apps.progress import extensions, rules
from apps.progress.labels import STAT_LABELS, TECHNICAL_STATS
from apps.progress.models import Action
from apps.progress.rules import Kind, Record, Refusal
from config import clock


def game_date(now: dt.datetime) -> dt.date:
    """The calendar date of ``now`` in Europe/Sofia: the day changes at local midnight."""
    return clock.game_day(now).date()


def history(child: Child) -> list[Record]:
    return [
        Record(
            kind=Kind(action.kind),
            on_date=action.on_date,
            day_number=action.day_number,
            xp=action.xp,
            correct=action.correct,
            stat=action.stat or None,
        )
        for action in child.actions.all()
    ]


def available_from() -> dict[int, dt.date]:
    """Day of content -> first date a child may get it.

    With unverified content served (DEBUG), every loaded day is available from
    the start. Otherwise only verified days, from the date of their review: a
    day reviewed today was not there to be missed yesterday.
    """
    days = Day.objects.prefetch_related("options").order_by("number")
    if settings.SERVE_UNVERIFIED_CONTENT:
        return {day.number: dt.date.min for day in days}
    return {day.number: day.reviewed_on for day in days if day.is_verified and day.reviewed_on}


def _clip_for(day_number: int | None) -> Clip | None:
    if day_number is None:
        return None
    clip = Clip.objects.filter(first_day__lte=day_number, last_day__gte=day_number).first()
    if clip is None or not (settings.SERVE_UNVERIFIED_CONTENT or clip.is_verified):
        return None
    return clip


def playable_clip(day_number: int | None) -> Clip | None:
    """The clip of a day, if a child may watch it now: served, and its video on disk."""
    clip = _clip_for(day_number)
    return clip if clip is not None and video_is_available(clip) else None


def any_video() -> bool:
    """Whether at least one clip has its video - otherwise the skills say "unlocked by clips"."""
    return any(
        video_is_available(clip)
        for clip in Clip.objects.all()
        if settings.SERVE_UNVERIFIED_CONTENT or clip.is_verified
    )


def _game() -> dict:
    return settings.GAME


def state_of(records: list[Record], on: dt.date, available: dict[int, dt.date]) -> rules.Today:
    return rules.today(records, on, available, _game()["season"]["days"])


def streak_of(records: list[Record], on: dt.date, available: dict[int, dt.date]) -> int:
    game = _game()
    return rules.streak(
        records,
        on,
        available,
        game["season"]["days"],
        game["streak"]["missed_days_allowed"],
    )


def today_for(child: Child, now: dt.datetime) -> rules.Today:
    return state_of(history(child), game_date(now), available_from())


@dataclass(frozen=True)
class Standing:
    """How the child stands - what the parent's pages show. No content is read."""

    today: rules.Today
    level: rules.Level
    max_level: int
    streak: int
    stats: dict[str, int]
    any_video: bool
    season: int


def standing(child: Child, now: dt.datetime) -> Standing:
    game = _game()
    records = history(child)
    on = game_date(now)
    available = available_from()
    stats_config = game["stats"]
    return Standing(
        today=state_of(records, on, available),
        level=rules.level(rules.total_xp(records), game["levels"]["xp_thresholds"]),
        max_level=len(game["levels"]["xp_thresholds"]),
        streak=streak_of(records, on, available),
        stats=rules.stats(
            records,
            stats_config["names"],
            stats_config["start_value"],
            stats_config["max_value"],
            stats_config["points_per_action"],
        ),
        any_video=any_video(),
        season=game["season"]["number"],
    )


@dataclass(frozen=True)
class Progress(Standing):
    """Everything /play/ shows: the standing, and today's day of content and clip."""

    day: Day | None = None
    clip: Clip | None = None


def progress(child: Child, now: dt.datetime) -> Progress:
    base = standing(child, now)
    day = None
    if base.today.day_number is not None:
        day = Day.objects.prefetch_related("options").get(number=base.today.day_number)
    return Progress(
        **{name: getattr(base, name) for name in Standing.__dataclass_fields__},
        day=day,
        clip=playable_clip(base.today.day_number),
    )


def card(progress: Standing) -> list[dict]:
    """The six stats as the child and the parent see them, locked ones marked."""
    return [
        {
            "name": name,
            "label": STAT_LABELS[name],
            "value": value,
            "locked": name in TECHNICAL_STATS and not progress.any_video,
        }
        for name, value in progress.stats.items()
    ]


@dataclass(frozen=True)
class StoryEntry:
    """One day of the season on the stories page."""

    number: int
    #: Reached by the child: day 1 to the day open today (or the last one started).
    reached: bool
    #: The day, if the child may read it now: reached and served. A reached day
    #: whose text was edited after review is not served until it is verified again.
    day: Day | None


@dataclass(frozen=True)
class Shelf:
    """The stories page: every day of the season, the reached ones open."""

    entries: list[StoryEntry]
    total: int

    @property
    def opened(self) -> int:
        return sum(1 for entry in self.entries if entry.day is not None)


def stories(child: Child, now: dt.datetime) -> Shelf:
    """Days 1 to the day reached, to read again. Reading them gives nothing."""
    records = history(child)
    reached = rules.reached_day(records, state_of(records, game_date(now), available_from()))
    served = {
        day.number: day
        for day in Day.objects.prefetch_related("options").for_child(
            serve_unverified=settings.SERVE_UNVERIFIED_CONTENT
        )
    }
    total = _game()["season"]["days"]
    return Shelf(
        entries=[
            StoryEntry(
                number=number,
                reached=number <= reached,
                day=served.get(number) if number <= reached else None,
            )
            for number in range(1, total + 1)
        ],
        total=total,
    )


def story(child: Child, now: dt.datetime, number: int) -> Day | None:
    """One reached and served day, or None - never a day ahead of the child."""
    return next(
        (entry.day for entry in stories(child, now).entries if entry.number == number), None
    )


@dataclass
class Award:
    """What one action gave - or why it gave nothing."""

    refused: Refusal | None = None
    xp: int = 0
    stat: str | None = None
    correct: bool | None = None
    level_up: int | None = None
    streak: int | None = None
    bonus: int = 0
    rows: list[Action] = field(default_factory=list)
    #: What became new elsewhere because of this action - the locker (slice 7).
    news: list[str] = field(default_factory=list)


class UnknownOption(ValueError):
    """The answer is not one of the day's options - a forged form, not a wrong answer."""


def act(
    child: Child,
    kind: Kind,
    now: dt.datetime,
    *,
    day_number: int | None = None,
    option_id: str | None = None,
) -> Award:
    """Do one thing of the daily cycle for ``child`` at ``now``."""
    game = _game()
    with transaction.atomic():
        Child.objects.select_for_update().only("pk").get(pk=child.pk)
        records = history(child)
        on = game_date(now)
        available = available_from()
        state = state_of(records, on, available)

        clip = playable_clip(state.day_number) if kind is Kind.CLIP else None
        refused = rules.refusal(state, kind, day_number, video_available=clip is not None)
        if refused is not None:
            return Award(refused=refused)

        correct = True
        if kind is Kind.QUIZ:
            day = Day.objects.prefetch_related("options").get(number=day_number)
            options = {option.option_id: option.is_correct for option in day.options.all()}
            if option_id not in options:
                raise UnknownOption(option_id)
            correct = options[option_id]

        xp = rules.action_xp(
            kind, game["xp"]["action"], game["xp"]["quiz_wrong_answer_divisor"], correct
        )
        stat = rules.action_stat(kind, correct, clip.skill if clip is not None else None)
        rows = [
            Action(
                child=child,
                kind=kind.value,
                day_number=day_number if kind in rules.DAY_KINDS else None,
                on_date=on,
                xp=xp,
                correct=correct if kind is Kind.QUIZ else None,
                stat=stat or "",
                created_at=now,
            )
        ]

        award = Award(xp=xp, stat=stat, correct=correct if kind is Kind.QUIZ else None)
        if kind is Kind.STORY:
            started = [*records, Record(Kind.STORY, on, day_number)]
            award.streak = streak_of(started, on, available)
            award.bonus = rules.streak_bonus(award.streak, game["xp"]["streak_bonus"])
            if award.bonus:
                rows.append(
                    Action(
                        child=child,
                        kind=Kind.STREAK_BONUS.value,
                        on_date=on,
                        xp=award.bonus,
                        created_at=now,
                    )
                )

        try:
            with transaction.atomic():
                Action.objects.bulk_create(rows)
        except IntegrityError:
            return Award(refused=Refusal.DONE)

        thresholds = game["levels"]["xp_thresholds"]
        before = rules.total_xp(records)
        after = before + sum(row.xp for row in rows)
        if rules.level(after, thresholds).number > rules.level(before, thresholds).number:
            award.level_up = rules.level(after, thresholds).number
        award.rows = rows
        written = [
            Record(
                kind=Kind(row.kind),
                on_date=row.on_date,
                day_number=row.day_number,
                xp=row.xp,
                correct=row.correct,
                stat=row.stat or None,
            )
            for row in rows
        ]
        award.news = extensions.news(records, [*records, *written], on, available)
        return award
