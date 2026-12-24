"""The daily cycle against the database: read the history, ask the rules, write one row.

Every action of the child goes through :func:`act`. It locks the child's row,
so two requests of the same child (a double click, two tabs) run one after the
other and the second sees what the first wrote; the unique constraints on
progress.Action are the last line behind that. The client sends only *what* was
done ("read", option "b", "reported", the ids of the ticked activities); how much
it is worth is
decided here and in apps.progress.rules - never by the client.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Sequence
from dataclasses import dataclass, field

from django.conf import settings
from django.db import IntegrityError, transaction

from apps.accounts.models import Child
from apps.content.models import Day, Rule, TrainingActivity
from apps.content.services import rules_for_child
from apps.progress import extensions, rules
from apps.progress.labels import STAT_LABELS, STAT_SOURCES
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
            parts=action.parts,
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


def card_of(records: list[Record]) -> dict[str, int]:
    """The six stats computed from ``records`` with the balance of game.toml."""
    game = _game()
    stats_config = game["stats"]
    return rules.stats(
        records,
        stats_config["names"],
        stats_config["start_value"],
        stats_config["max_value"],
        stats_config["points_per_action"],
        rules.parts_per_point(len(game["training"]["skills"])),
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
    season: int


def standing(child: Child, now: dt.datetime) -> Standing:
    game = _game()
    records = history(child)
    on = game_date(now)
    available = available_from()
    return Standing(
        today=state_of(records, on, available),
        level=rules.level(rules.total_xp(records), game["levels"]["xp_thresholds"]),
        max_level=len(game["levels"]["xp_thresholds"]),
        streak=streak_of(records, on, available),
        stats=card_of(records),
        season=game["season"]["number"],
    )


@dataclass(frozen=True)
class Option:
    option_id: str
    text: str
    is_correct: bool


@dataclass(frozen=True)
class Question:
    """The evening question of a day: about its story, or about the rule of the week."""

    question: str
    options: list[Option]
    feedback_correct: str
    feedback_wrong: str
    #: The rule it asks about; None for the story's own question.
    rule: Rule | None = None


def _weeks(served: list[Rule]) -> list[rules.Week]:
    return [rules.Week(rule.number, rule.first_day, rule.last_day) for rule in served]


def evening_question(day: Day, served: list[Rule]) -> Question:
    """The rule's question on its days (3, 5, 7 of the week) if the rule is served.

    An unverified rule is not served: its days ask the story's question, so a
    rule waiting for review never holds a child up (decisions.md, slice 8c).
    """
    number = rules.rule_of_day(day.number, _weeks(served))
    rule = next((r for r in served if r.number == number), None)
    asked = next((q for q in rule.questions.all() if q.day == day.number), None) if rule else None
    if asked is not None:
        return Question(
            question=asked.question,
            options=[Option(o.option_id, o.text, o.is_correct) for o in asked.options.all()],
            feedback_correct=asked.feedback_correct,
            feedback_wrong=asked.feedback_wrong,
            rule=rule,
        )
    return Question(
        question=day.quiz_question,
        options=[Option(o.option_id, o.text, o.is_correct) for o in day.options.all()],
        feedback_correct=day.quiz_feedback_correct,
        feedback_wrong=day.quiz_feedback_wrong,
    )


@dataclass(frozen=True)
class Progress(Standing):
    """Everything /play/ shows: the standing, today's day of content and its rule."""

    day: Day | None = None
    question: Question | None = None
    rule: Rule | None = None


def progress(child: Child, now: dt.datetime) -> Progress:
    base = standing(child, now)
    day = question = rule = None
    if base.today.day_number is not None:
        day = Day.objects.prefetch_related("options").get(number=base.today.day_number)
        served = rules_for_child()
        question = evening_question(day, served)
        number = rules.rule_of_day(day.number, _weeks(served))
        rule = next((r for r in served if r.number == number), None)
    return Progress(
        **{name: getattr(base, name) for name in Standing.__dataclass_fields__},
        day=day,
        question=question,
        rule=rule,
    )


def card(progress: Standing) -> list[dict]:
    """The six stats as the child and the parent see them: always six numbers."""
    return [
        {
            "name": name,
            "label": STAT_LABELS[name],
            "value": value,
            "source": STAT_SOURCES[name],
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


@dataclass(frozen=True)
class RuleEntry:
    number: int
    #: The rule, if the child's week has reached it; otherwise only its number.
    rule: Rule | None


@dataclass(frozen=True)
class RuleShelf:
    """The rules page: every served rule, the reached ones open."""

    entries: list[RuleEntry]

    @property
    def total(self) -> int:
        return len(self.entries)

    @property
    def opened(self) -> int:
        return sum(1 for entry in self.entries if entry.rule is not None)


def rules_shelf(child: Child, now: dt.datetime) -> RuleShelf:
    """The rules of the weeks begun, to read again; the rest only as a number."""
    records = history(child)
    reached = rules.reached_day(records, state_of(records, game_date(now), available_from()))
    served = rules_for_child()
    opened = rules.reached_rules(reached, _weeks(served))
    return RuleShelf(
        entries=[RuleEntry(rule.number, rule if rule.number in opened else None) for rule in served]
    )


def rule_page(child: Child, now: dt.datetime, number: int) -> Rule | None:
    """One reached and served rule, or None - never a rule ahead of the child."""
    return next((e.rule for e in rules_shelf(child, now).entries if e.number == number), None)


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
    #: "Днес тренирах": the stats whose whole points went up, by how much.
    grown: dict[str, int] = field(default_factory=dict)
    rows: list[Action] = field(default_factory=list)
    #: What became new elsewhere because of this action - the locker (slice 7).
    news: list[extensions.News] = field(default_factory=list)


class UnknownOption(ValueError):
    """The answer is not one of the day's options - a forged form, not a wrong answer."""


class UnknownActivity(ValueError):
    """A ticked activity that is not in the list - a forged form."""


def _trained(child: Child, on: dt.date, now: dt.datetime, ticked: Sequence[str]) -> list[Action]:
    """One row per trained skill: its share of the pool, in parts. A rest day: none.

    Only the skills are kept, never which activities were ticked.
    """
    game = _game()
    feeds = dict(
        TrainingActivity.objects.filter(content_id__in=ticked).values_list("content_id", "stat")
    )
    unknown = set(ticked) - set(feeds)
    if unknown:
        raise UnknownActivity(", ".join(sorted(unknown)))
    shares = rules.training_parts(
        feeds.values(), game["training"]["skills"], game["training"]["pool"]
    )
    return [
        Action(
            child=child,
            kind=Kind.TRAINING_STAT.value,
            on_date=on,
            xp=0,
            stat=skill,
            parts=parts,
            created_at=now,
        )
        for skill, parts in shares.items()
    ]


def act(
    child: Child,
    kind: Kind,
    now: dt.datetime,
    *,
    day_number: int | None = None,
    option_id: str | None = None,
    activities: Sequence[str] = (),
) -> Award:
    """Do one thing of the daily cycle for ``child`` at ``now``.

    For "Днес тренирах" ``activities`` are the ids of the ticked activities;
    none means "Днес почивах" - the same XP, nothing on the card.
    """
    game = _game()
    with transaction.atomic():
        Child.objects.select_for_update().only("pk").get(pk=child.pk)
        records = history(child)
        on = game_date(now)
        available = available_from()
        state = state_of(records, on, available)

        refused = rules.refusal(state, kind, day_number)
        if refused is not None:
            return Award(refused=refused)

        correct = True
        if kind is Kind.QUIZ:
            day = Day.objects.prefetch_related("options").get(number=day_number)
            # The question shown that evening - the story's, or the rule's (slice 8c).
            asked = evening_question(day, rules_for_child())
            options = {option.option_id: option.is_correct for option in asked.options}
            if option_id not in options:
                raise UnknownOption(option_id)
            correct = options[option_id]

        xp = rules.action_xp(
            kind, game["xp"]["action"], game["xp"]["quiz_wrong_answer_divisor"], correct
        )
        stat = rules.action_stat(kind, correct)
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

        if kind is Kind.TRAINING:
            rows.extend(_trained(child, on, now, activities))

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
                parts=row.parts,
            )
            for row in rows
        ]
        if kind is Kind.TRAINING:
            before_card, after_card = card_of(records), card_of([*records, *written])
            award.grown = {
                name: after_card[name] - before_card[name]
                for name in after_card
                if after_card[name] > before_card[name]
            }
        award.news = extensions.news(records, [*records, *written], on, available)
        return award
