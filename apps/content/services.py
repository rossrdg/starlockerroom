"""Putting validated content into the database, and taking it back out.

Loading is idempotent: running it twice changes nothing. It is also all or
nothing - everything happens in one transaction, so a file that fails halfway
through leaves the previous content untouched.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from django.conf import settings
from django.db import transaction

from apps.content.loading import ContentError, ParsedContent, ParsedGame, read_content
from apps.content.models import (
    Day,
    DefaultLayer,
    Figure,
    Game,
    Habit,
    Hero,
    QuizOption,
    Reward,
    Rule,
    RuleOption,
    RulePoint,
    RuleQuestion,
    TrainingActivity,
    game_hash,
)
from apps.content.rewards import ParsedRewards, RewardWarnings, read_rewards, warnings_for


@dataclass
class LoadReport:
    days: int = 0
    habits: int = 0
    activities: int = 0
    rules: int = 0
    games: int = 0
    #: Games not signed off by check_game, or changed since.
    unchecked_games: int = 0
    heroes: int = 0
    items: int = 0
    stickers: int = 0
    figures: int = 0
    rewards: RewardWarnings = field(default_factory=RewardWarnings)


def _check_immutable_ids(parsed: ParsedContent) -> None:
    problems: list[str] = []
    for day in parsed.days:
        existing = Day.objects.filter(number=day.number).first()
        if existing and existing.content_id != day.content_id:
            problems.append(
                f"{day.path}: day {day.number} is already loaded as {existing.content_id}; "
                f"ids never change"
            )
    # The history keeps the stat an activity fed, not the activity: one that
    # starts feeding another stat would make the same tick mean two things.
    loaded = dict(TrainingActivity.objects.values_list("content_id", "stat"))
    for activity in parsed.activities:
        before = loaded.get(activity.content_id)
        if before is not None and before != activity.stat:
            problems.append(
                f"training.toml: activity {activity.content_id} is loaded as feeding {before}; "
                f"a loaded activity never changes its stat - give the new one a new id"
            )
    if problems:
        raise ContentError(problems)


def _read_all(
    content_dir: Path | None, rewards_path: Path | None
) -> tuple[ParsedContent, ParsedRewards]:
    """Both sources, every problem of both at once - one broken file loads nothing."""
    problems: list[str] = []
    parsed = ParsedContent()
    catalogue = ParsedRewards()
    try:
        parsed = read_content(
            Path(content_dir or settings.CONTENT_DIR),
            settings.GAME["training"]["skills"],
            settings.GAME["season"]["days"],
        )
    except ContentError as error:
        problems += error.problems
    try:
        catalogue = read_rewards(Path(rewards_path or settings.REWARDS_PATH), settings.GAME)
    except ContentError as error:
        problems += error.problems
    if problems:
        raise ContentError(problems)
    return parsed, catalogue


def _art_fields(picture) -> dict:
    return {
        "art": picture.art,
        "art_checked_by": picture.art_checked_by,
        "art_checked_on": picture.art_checked_on,
        "art_hash": picture.art_hash,
    }


def _load_rewards(catalogue: ParsedRewards, report: LoadReport) -> None:
    for hero in catalogue.heroes:
        Hero.objects.update_or_create(
            content_id=hero.content_id,
            defaults={"name": hero.name, "position": hero.position, **_art_fields(hero.art)},
        )
    Hero.objects.exclude(content_id__in=[hero.content_id for hero in catalogue.heroes]).delete()

    for reward in catalogue.rewards:
        Reward.objects.update_or_create(
            content_id=reward.content_id,
            defaults={
                "kind": reward.kind,
                "slot": reward.slot,
                "name": reward.name,
                "description": reward.description,
                "unlock_kind": reward.unlock_kind,
                "unlock_n": reward.unlock_n,
                "position": reward.position,
                **_art_fields(reward.art),
            },
        )
    # A reward taken out of the file goes. A child who wore it keeps the id in
    # locker.Locker (text, not a key), and the locker simply stops showing it.
    Reward.objects.exclude(content_id__in=[r.content_id for r in catalogue.rewards]).delete()

    heroes = {hero.content_id: hero for hero in Hero.objects.all()}
    items = {item.content_id: item for item in Reward.objects.filter(kind=Reward.ITEM)}
    for figure in catalogue.figures:
        Figure.objects.update_or_create(
            content_id=figure.content_id,
            defaults={
                "item": items[figure.item],
                "hero": heroes[figure.hero],
                **_art_fields(figure.art),
            },
        )
    Figure.objects.exclude(content_id__in=[f.content_id for f in catalogue.figures]).delete()

    DefaultLayer.objects.exclude(content_id__in=[d.content_id for d in catalogue.defaults]).delete()
    for default in catalogue.defaults:
        DefaultLayer.objects.filter(slot=default.slot).exclude(
            content_id=default.content_id
        ).delete()
        DefaultLayer.objects.update_or_create(
            content_id=default.content_id,
            defaults={"slot": default.slot, "name": default.name, **_art_fields(default.art)},
        )

    report.heroes = len(catalogue.heroes)
    report.items = len(catalogue.items)
    report.stickers = len(catalogue.stickers)
    report.figures = len(catalogue.figures)


def _load_rules(parsed: ParsedContent) -> None:
    """The rules of the week, their legend and their questions - rebuilt each load."""
    seen: list[str] = []
    for rule in parsed.rules:
        row, _ = Rule.objects.update_or_create(
            content_id=rule.content_id,
            defaults={
                "number": rule.number,
                "first_day": rule.first_day,
                "last_day": rule.last_day,
                "title": rule.title,
                "body": rule.body,
                "sources": list(rule.sources),
                "reviewed_by": rule.review.reviewed_by,
                "reviewed_on": rule.review.reviewed_on,
                "reviewed_hash": rule.review.reviewed_hash,
            },
        )
        row.points.all().delete()
        RulePoint.objects.bulk_create(
            RulePoint(rule=row, number=p.number, title=p.title, text=p.text, x=p.x, y=p.y)
            for p in rule.points
        )
        row.questions.all().delete()
        for question in rule.questions:
            saved = RuleQuestion.objects.create(
                rule=row,
                day=question.day,
                question=question.question,
                feedback_correct=question.feedback_correct,
                feedback_wrong=question.feedback_wrong,
            )
            RuleOption.objects.bulk_create(
                RuleOption(
                    question=saved,
                    option_id=option.option_id,
                    text=option.text,
                    position=option.position,
                    is_correct=option.is_correct,
                )
                for option in question.options
            )
        seen.append(rule.content_id)
    Rule.objects.exclude(content_id__in=seen).delete()


def _unchecked(games: list[ParsedGame]) -> int:
    return sum(
        1
        for g in games
        if not (g.checked_by and g.checked_on)
        or g.checked_hash != game_hash(g.name, g.description, g.day, g.rule, g.file_hash)
    )


def _load_games(parsed: ParsedContent) -> None:
    """The football games (slice 9). Nothing refers to a game, so one may go."""
    for game in parsed.games:
        Game.objects.update_or_create(
            content_id=game.content_id,
            defaults={
                "name": game.name,
                "description": game.description,
                "day": game.day,
                "rule": game.rule,
                "position": game.position,
                "checked_by": game.checked_by,
                "checked_on": game.checked_on,
                "checked_hash": game.checked_hash,
            },
        )
    Game.objects.exclude(content_id__in=[game.content_id for game in parsed.games]).delete()


@transaction.atomic
def load_content(content_dir: Path | None = None, rewards_path: Path | None = None) -> LoadReport:
    """Read the files and make the database match them."""
    parsed, catalogue = _read_all(content_dir, rewards_path)
    _check_immutable_ids(parsed)

    report = LoadReport()

    seen_days: list[int] = []
    for day in parsed.days:
        row, _ = Day.objects.update_or_create(
            content_id=day.content_id,
            defaults={
                "number": day.number,
                "hero": day.hero,
                "title": day.title,
                "teaser": day.teaser,
                "body": day.body,
                "quiz_question": day.quiz_question,
                "quiz_feedback_correct": day.quiz_feedback_correct,
                "quiz_feedback_wrong": day.quiz_feedback_wrong,
                "sources": list(day.sources),
                "reviewed_by": day.review.reviewed_by,
                "reviewed_on": day.review.reviewed_on,
                "reviewed_hash": day.review.reviewed_hash,
            },
        )
        row.options.all().delete()
        QuizOption.objects.bulk_create(
            QuizOption(
                day=row,
                option_id=option.option_id,
                text=option.text,
                position=option.position,
                is_correct=option.is_correct,
            )
            for option in day.options
        )
        seen_days.append(day.number)
        report.days += 1

    Day.objects.exclude(number__in=seen_days).delete()

    seen_habits: list[str] = []
    for habit in parsed.habits:
        Habit.objects.update_or_create(
            content_id=habit.content_id,
            defaults={
                "title": habit.title,
                "prompt": habit.prompt,
                "position": habit.position,
            },
        )
        seen_habits.append(habit.content_id)
        report.habits += 1

    Habit.objects.exclude(content_id__in=seen_habits).delete()

    for activity in parsed.activities:
        TrainingActivity.objects.update_or_create(
            content_id=activity.content_id,
            defaults={
                "stat": activity.stat,
                "text": activity.text,
                "position": activity.position,
            },
        )
    TrainingActivity.objects.exclude(
        content_id__in=[activity.content_id for activity in parsed.activities]
    ).delete()
    report.activities = len(parsed.activities)

    _load_rules(parsed)
    report.rules = len(parsed.rules)

    _load_games(parsed)
    report.games = len(parsed.games)
    report.unchecked_games = _unchecked(parsed.games)

    _load_rewards(catalogue, report)
    report.rewards = warnings_for(catalogue)
    return report


def check_content(content_dir: Path | None = None, rewards_path: Path | None = None) -> LoadReport:
    """Validate the files without touching the database."""
    parsed, catalogue = _read_all(content_dir, rewards_path)
    report = LoadReport(
        days=len(parsed.days),
        habits=len(parsed.habits),
        activities=len(parsed.activities),
        rules=len(parsed.rules),
        games=len(parsed.games),
        unchecked_games=_unchecked(parsed.games),
        heroes=len(catalogue.heroes),
        items=len(catalogue.items),
        stickers=len(catalogue.stickers),
        figures=len(catalogue.figures),
    )
    report.rewards = warnings_for(catalogue)
    return report


def days_for_child() -> list[Day]:
    return Day.objects.for_child(serve_unverified=settings.SERVE_UNVERIFIED_CONTENT)


def rules_for_child() -> list[Rule]:
    """Rules a child may see: verified ones, or all while unverified content is served."""
    rules = Rule.objects.prefetch_related("points", "questions__options").order_by("number")
    if settings.SERVE_UNVERIFIED_CONTENT:
        return list(rules)
    return [rule for rule in rules if rule.is_verified]


def games_for_child() -> list[Game]:
    """Games a child may see: checked ones, or all while unverified content is served."""
    games = list(Game.objects.order_by("day"))
    if settings.SERVE_UNVERIFIED_CONTENT:
        return games
    return [game for game in games if game.is_checked]
