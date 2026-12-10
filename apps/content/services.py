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

from apps.content.loading import ContentError, ParsedContent, read_content
from apps.content.models import Clip, Day, DefaultLayer, Figure, Habit, Hero, QuizOption, Reward
from apps.content.rewards import ParsedRewards, RewardWarnings, read_rewards, warnings_for


@dataclass
class LoadReport:
    days: int = 0
    clips: int = 0
    habits: int = 0
    missing_videos: list[str] = None  # type: ignore[assignment]
    heroes: int = 0
    items: int = 0
    stickers: int = 0
    figures: int = 0
    rewards: RewardWarnings = field(default_factory=RewardWarnings)

    def __post_init__(self) -> None:
        if self.missing_videos is None:
            self.missing_videos = []


def video_path(clip: Clip | str) -> Path:
    filename = clip if isinstance(clip, str) else clip.filename
    return Path(settings.CONTENT_VIDEO_DIR) / filename


def video_is_available(clip: Clip) -> bool:
    """Whether the actual video file is on disk right now.

    Deliberately checked at request time: the owner drops files into the folder
    without restarting anything.
    """
    try:
        return video_path(clip).is_file()
    except OSError:
        return False


def _check_immutable_ids(parsed: ParsedContent) -> None:
    problems: list[str] = []
    for day in parsed.days:
        existing = Day.objects.filter(number=day.number).first()
        if existing and existing.content_id != day.content_id:
            problems.append(
                f"{day.path}: day {day.number} is already loaded as {existing.content_id}; "
                f"ids never change"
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
        parsed = read_content(Path(content_dir or settings.CONTENT_DIR))
    except ContentError as error:
        problems += error.problems
    try:
        catalogue = read_rewards(Path(rewards_path or settings.REWARDS_PATH), settings.GAME)
    except ContentError as error:
        problems += error.problems
    if problems:
        raise ContentError(problems)
    return parsed, catalogue


def _reward_warnings(parsed: ParsedContent, catalogue: ParsedRewards) -> RewardWarnings:
    any_video = any(video_path(clip.filename).is_file() for clip in parsed.clips)
    return warnings_for(catalogue, any_video)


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

    seen_clips: list[str] = []
    for clip in parsed.clips:
        Clip.objects.update_or_create(
            content_id=clip.content_id,
            defaults={
                "skill": clip.skill,
                "title": clip.title,
                "filename": clip.filename,
                "duration_seconds": clip.duration_seconds,
                "coach_tip": clip.coach_tip,
                "first_day": clip.first_day,
                "last_day": clip.last_day,
                "sources": list(clip.sources),
                "reviewed_by": clip.review.reviewed_by,
                "reviewed_on": clip.review.reviewed_on,
                "reviewed_hash": clip.review.reviewed_hash,
            },
        )
        seen_clips.append(clip.content_id)
        if not video_path(clip.filename).is_file():
            report.missing_videos.append(clip.filename)
        report.clips += 1

    Clip.objects.exclude(content_id__in=seen_clips).delete()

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

    _load_rewards(catalogue, report)
    report.rewards = _reward_warnings(parsed, catalogue)
    return report


def check_content(content_dir: Path | None = None, rewards_path: Path | None = None) -> LoadReport:
    """Validate the files without touching the database."""
    parsed, catalogue = _read_all(content_dir, rewards_path)
    report = LoadReport(
        days=len(parsed.days),
        clips=len(parsed.clips),
        habits=len(parsed.habits),
        heroes=len(catalogue.heroes),
        items=len(catalogue.items),
        stickers=len(catalogue.stickers),
        figures=len(catalogue.figures),
    )
    report.missing_videos = [
        clip.filename for clip in parsed.clips if not video_path(clip.filename).is_file()
    ]
    report.rewards = _reward_warnings(parsed, catalogue)
    return report


def clip_for_day(day: Day) -> Clip | None:
    return Clip.objects.filter(first_day__lte=day.number, last_day__gte=day.number).first()


def days_for_child() -> list[Day]:
    return Day.objects.for_child(serve_unverified=settings.SERVE_UNVERIFIED_CONTENT)
