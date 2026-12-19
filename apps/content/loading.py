"""Reading and validating the content files.

The TOML files in ``data/content/`` are the source of truth. This module turns
them into plain dataclasses and refuses anything malformed, collecting every
problem it finds instead of stopping at the first one - a content editor wants
the whole list, not a treasure hunt.

Writing to the database happens in :mod:`apps.content.services`, and only after
everything here has passed. One broken file means nothing is loaded.
"""

from __future__ import annotations

import re
import tomllib
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

REQUIRED_OPTION_COUNT = 4

#: Emoji and friends. Decision from the content step: none of these in content
#: or in the interface - they look different on every phone and clutter the
#: screen. Icons are SVG, drawn by us.
EMOJI = re.compile(
    "["
    "\U0001f000-\U0001faff"  # pictographs, emoticons, symbols
    "←-⇿"  # arrows
    "⌀-➿"  # technical, dingbats
    "︎️"  # variation selectors
    "⃣"  # combining keycap
    "]"
)


class ContentError(Exception):
    """One or more content files are not fit to load."""

    def __init__(self, problems: list[str]) -> None:
        self.problems = problems
        super().__init__(f"{len(problems)} problem(s) in the content files")


@dataclass(frozen=True)
class ParsedOption:
    option_id: str
    text: str
    position: int
    is_correct: bool


@dataclass(frozen=True)
class ParsedReview:
    reviewed_by: str = ""
    reviewed_on: date | None = None
    reviewed_hash: str = ""

    @property
    def is_signed(self) -> bool:
        return bool(self.reviewed_by or self.reviewed_on or self.reviewed_hash)


@dataclass(frozen=True)
class ParsedDay:
    path: Path
    content_id: str
    number: int
    hero: str
    title: str
    teaser: str
    body: str
    quiz_question: str
    quiz_feedback_correct: str
    quiz_feedback_wrong: str
    options: tuple[ParsedOption, ...]
    sources: tuple[str, ...]
    review: ParsedReview


@dataclass(frozen=True)
class ParsedHabit:
    content_id: str
    title: str
    prompt: str
    position: int


@dataclass(frozen=True)
class ParsedActivity:
    content_id: str
    stat: str
    text: str
    position: int


@dataclass
class ParsedContent:
    days: list[ParsedDay] = field(default_factory=list)
    habits: list[ParsedHabit] = field(default_factory=list)
    activities: list[ParsedActivity] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Small helpers that collect problems instead of raising
# ---------------------------------------------------------------------------


class Collector:
    def __init__(self) -> None:
        self.problems: list[str] = []

    def add(self, where: Path | str, message: str) -> None:
        self.problems.append(f"{where}: {message}")

    def text(self, where: Path, data: dict[str, Any], dotted: str, *, required: bool = True) -> str:
        node: Any = data
        for part in dotted.split("."):
            if not isinstance(node, dict) or part not in node:
                if required:
                    self.add(where, f"missing {dotted}")
                return ""
            node = node[part]
        if not isinstance(node, str):
            self.add(where, f"{dotted} must be text")
            return ""
        value = node.strip()
        if required and not value:
            self.add(where, f"{dotted} is empty")
        if EMOJI.search(value):
            self.add(where, f"{dotted} contains an emoji")
        return value

    def whole_number(self, where: Path, data: dict[str, Any], key: str) -> int:
        value = data.get(key)
        if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
            self.add(where, f"{key} must be a positive whole number")
            return 0
        return value

    def string_list(self, where: Path, data: dict[str, Any], key: str) -> tuple[str, ...]:
        value = data.get(key, [])
        if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
            self.add(where, f"{key} must be a list of text values")
            return ()
        return tuple(item.strip() for item in value if item.strip())

    def review(self, where: Path, data: dict[str, Any]) -> ParsedReview:
        block = data.get("review", {})
        if not isinstance(block, dict):
            self.add(where, "review must be a table")
            return ParsedReview()
        by = str(block.get("reviewed_by", "") or "").strip()
        digest = str(block.get("reviewed_hash", "") or "").strip()
        raw_on = block.get("reviewed_on", "")
        on: date | None = None
        if isinstance(raw_on, date):
            on = raw_on
        elif isinstance(raw_on, str) and raw_on.strip():
            try:
                on = date.fromisoformat(raw_on.strip())
            except ValueError:
                self.add(where, "review.reviewed_on must be a date like 2026-12-02")
        if digest and len(digest) != 64:
            self.add(where, "review.reviewed_hash is not a sha256 digest")
        return ParsedReview(reviewed_by=by, reviewed_on=on, reviewed_hash=digest)


def _load_toml(path: Path, collector: Collector) -> dict[str, Any] | None:
    try:
        with path.open("rb") as handle:
            return tomllib.load(handle)
    except tomllib.TOMLDecodeError as error:
        collector.add(path, f"not valid TOML: {error}")
        return None


# ---------------------------------------------------------------------------
# Days
# ---------------------------------------------------------------------------


def _parse_day(path: Path, collector: Collector) -> ParsedDay | None:
    data = _load_toml(path, collector)
    if data is None:
        return None

    content_id = collector.text(path, data, "id")
    number = collector.whole_number(path, data, "day")

    expected = f"day-{number:02d}"
    if number and path.stem != expected:
        collector.add(path, f"file name does not match day {number} (expected {expected}.toml)")
    if number and content_id and content_id != expected:
        collector.add(path, f"id must be {expected}, got {content_id}")

    raw_options = data.get("quiz", {}).get("options", [])
    options: list[ParsedOption] = []
    correct = collector.text(path, data, "quiz.correct")
    if not isinstance(raw_options, list) or len(raw_options) != REQUIRED_OPTION_COUNT:
        collector.add(path, f"quiz needs exactly {REQUIRED_OPTION_COUNT} options")
    else:
        seen: set[str] = set()
        for position, raw in enumerate(raw_options, start=1):
            if not isinstance(raw, dict):
                collector.add(path, f"option {position} must be a table")
                continue
            option_id = str(raw.get("id", "") or "").strip()
            text = str(raw.get("text", "") or "").strip()
            if not option_id:
                collector.add(path, f"option {position} has no id")
            if not text:
                collector.add(path, f"option {option_id or position} has no text")
            if EMOJI.search(text):
                collector.add(path, f"option {option_id or position} contains an emoji")
            if option_id in seen:
                collector.add(path, f"option id {option_id} is used twice")
            seen.add(option_id)
            options.append(
                ParsedOption(
                    option_id=option_id,
                    text=text,
                    position=position,
                    is_correct=option_id == correct,
                )
            )
        if correct and correct not in seen:
            collector.add(path, f"quiz.correct is {correct}, which is not one of the options")

    # The key has to be there, even as an empty list. In TOML a key written
    # after a table header belongs to that table, so a `sources` line that has
    # slipped below [quiz] silently becomes part of the last option instead of
    # the day. Requiring the key turns that into a loud error.
    if "sources" not in data:
        collector.add(path, "missing sources (it belongs above [story], not after [quiz])")
    sources = collector.string_list(path, data, "sources")
    for position, raw in enumerate(raw_options if isinstance(raw_options, list) else [], start=1):
        if isinstance(raw, dict) and set(raw) - {"id", "text"}:
            stray = ", ".join(sorted(set(raw) - {"id", "text"}))
            collector.add(path, f"option {position} has keys that do not belong to it: {stray}")

    review = collector.review(path, data)
    if review.is_signed and not sources:
        collector.add(path, "a verified day needs at least one source")

    return ParsedDay(
        path=path,
        content_id=content_id,
        number=number,
        hero=collector.text(path, data, "story.hero"),
        title=collector.text(path, data, "story.title"),
        teaser=collector.text(path, data, "story.teaser"),
        body=collector.text(path, data, "story.body"),
        quiz_question=collector.text(path, data, "quiz.question"),
        quiz_feedback_correct=collector.text(path, data, "quiz.feedback_correct"),
        quiz_feedback_wrong=collector.text(path, data, "quiz.feedback_wrong"),
        options=tuple(options),
        sources=sources,
        review=review,
    )


# ---------------------------------------------------------------------------
# Habits
# ---------------------------------------------------------------------------


def _parse_habits(path: Path, collector: Collector) -> list[ParsedHabit]:
    data = _load_toml(path, collector)
    if data is None:
        return []
    raw_habits = data.get("habit", [])
    if not isinstance(raw_habits, list) or not raw_habits:
        collector.add(path, "at least one [[habit]] is required")
        return []

    habits: list[ParsedHabit] = []
    seen: set[str] = set()
    for position, raw in enumerate(raw_habits, start=1):
        if not isinstance(raw, dict):
            collector.add(path, f"habit {position} must be a table")
            continue
        content_id = str(raw.get("id", "") or "").strip()
        if not content_id:
            collector.add(path, f"habit {position} has no id")
        if content_id in seen:
            collector.add(path, f"habit id {content_id} is used twice")
        seen.add(content_id)
        for key in ("title", "prompt"):
            value = str(raw.get(key, "") or "")
            if not value.strip():
                collector.add(path, f"habit {content_id or position} has no {key}")
            if EMOJI.search(value):
                collector.add(path, f"habit {content_id or position} {key} contains an emoji")
        habits.append(
            ParsedHabit(
                content_id=content_id,
                title=str(raw.get("title", "") or "").strip(),
                prompt=str(raw.get("prompt", "") or "").strip(),
                position=int(raw.get("position", position) or position),
            )
        )
    return habits


# ---------------------------------------------------------------------------
# "Днес тренирах" (slice 8b)
# ---------------------------------------------------------------------------


def _parse_activities(
    path: Path, skills: Sequence[str], collector: Collector
) -> list[ParsedActivity]:
    """The activities of the afternoon; each feeds exactly one of ``skills``."""
    data = _load_toml(path, collector)
    if data is None:
        return []
    raw_activities = data.get("activity", [])
    if not isinstance(raw_activities, list) or not raw_activities:
        collector.add(path, "at least one [[activity]] is required")
        return []

    activities: list[ParsedActivity] = []
    seen: set[str] = set()
    for position, raw in enumerate(raw_activities, start=1):
        if not isinstance(raw, dict):
            collector.add(path, f"activity {position} must be a table")
            continue
        content_id = str(raw.get("id", "") or "").strip()
        name = content_id or position
        if not content_id:
            collector.add(path, f"activity {position} has no id")
        if content_id in seen:
            collector.add(path, f"activity id {content_id} is used twice")
        seen.add(content_id)
        stat = str(raw.get("stat", "") or "").strip()
        if stat not in skills:
            collector.add(
                path,
                f"activity {name} feeds {stat or 'nothing'}; "
                f"it must be one of training.skills in game.toml: {', '.join(skills)}",
            )
        text = str(raw.get("text", "") or "")
        if not text.strip():
            collector.add(path, f"activity {name} has no text")
        if EMOJI.search(text):
            collector.add(path, f"activity {name} text contains an emoji")
        activities.append(
            ParsedActivity(
                content_id=content_id,
                stat=stat,
                text=text.strip(),
                position=int(raw.get("position", position) or position),
            )
        )

    fed = {activity.stat for activity in activities}
    for skill in skills:
        if skill not in fed:
            collector.add(path, f"no activity feeds {skill}")
    return activities


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def read_content(content_dir: Path, skills: Sequence[str]) -> ParsedContent:
    """Read and validate everything under ``content_dir``.

    ``skills`` are the stats the afternoon may feed (``training.skills`` in
    game.toml); every activity names one of them, and each has an activity.

    Raises :class:`ContentError` with every problem found, so that nothing is
    half-loaded and the editor sees the full list at once.
    """
    collector = Collector()
    parsed = ParsedContent()

    days_dir = content_dir / "days"
    habits_path = content_dir / "habits.toml"
    training_path = content_dir / "training.toml"

    if not days_dir.is_dir():
        collector.add(days_dir, "folder with the days is missing")
    if not habits_path.is_file():
        collector.add(habits_path, "file with the habits is missing")
    if not training_path.is_file():
        collector.add(training_path, "file with the training activities is missing")

    for path in sorted(days_dir.glob("*.toml")) if days_dir.is_dir() else []:
        day = _parse_day(path, collector)
        if day is not None:
            parsed.days.append(day)

    if habits_path.is_file():
        parsed.habits = _parse_habits(habits_path, collector)
    if training_path.is_file():
        parsed.activities = _parse_activities(training_path, skills, collector)

    _check_across_files(parsed, collector)

    if collector.problems:
        raise ContentError(collector.problems)
    return parsed


def _check_across_files(parsed: ParsedContent, collector: Collector) -> None:
    numbers = [day.number for day in parsed.days]
    for number in sorted({n for n in numbers if numbers.count(n) > 1}):
        collector.add("data/content/days", f"day {number} is described in more than one file")
