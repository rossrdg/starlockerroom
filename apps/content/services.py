"""Putting validated content into the database, and taking it back out.

Loading is idempotent: running it twice changes nothing. It is also all or
nothing - everything happens in one transaction, so a file that fails halfway
through leaves the previous content untouched.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from django.conf import settings
from django.db import transaction

from apps.content.loading import ContentError, ParsedContent, read_content
from apps.content.models import Clip, Day, Habit, QuizOption


@dataclass
class LoadReport:
    days: int = 0
    clips: int = 0
    habits: int = 0
    missing_videos: list[str] = None  # type: ignore[assignment]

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


@transaction.atomic
def load_content(content_dir: Path | None = None) -> LoadReport:
    """Read the files and make the database match them."""
    directory = Path(content_dir or settings.CONTENT_DIR)
    parsed = read_content(directory)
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

    return report


def check_content(content_dir: Path | None = None) -> LoadReport:
    """Validate the files without touching the database."""
    directory = Path(content_dir or settings.CONTENT_DIR)
    parsed = read_content(directory)
    report = LoadReport(days=len(parsed.days), clips=len(parsed.clips), habits=len(parsed.habits))
    report.missing_videos = [
        clip.filename for clip in parsed.clips if not video_path(clip.filename).is_file()
    ]
    return report


def clip_for_day(day: Day) -> Clip | None:
    return Clip.objects.filter(first_day__lte=day.number, last_day__gte=day.number).first()


def days_for_child() -> list[Day]:
    return Day.objects.for_child(serve_unverified=settings.SERVE_UNVERIFIED_CONTENT)
