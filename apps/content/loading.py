"""Reading and validating the content files.

The TOML files in ``data/content/`` are the source of truth. This module turns
them into plain dataclasses and refuses anything malformed, collecting every
problem it finds instead of stopping at the first one - a content editor wants
the whole list, not a treasure hunt.

Writing to the database happens in :mod:`apps.content.services`, and only after
everything here has passed. One broken file means nothing is loaded.
"""

from __future__ import annotations

import hashlib
import re
import tomllib
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

REQUIRED_OPTION_COUNT = 4

#: A rule of the week covers at most this many days of content (slice 8c).
WEEK_DAYS = 7
#: The days of a week, counted from its first, whose evening question is about
#: the rule. A week shorter than that (the last one, 29-30) asks on its last day.
RULE_QUESTION_DAYS = (3, 5, 7)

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


@dataclass(frozen=True)
class ParsedPoint:
    number: int
    title: str
    text: str
    #: Where the page puts its button: per cent of the picture's width and height.
    x: Decimal
    y: Decimal


@dataclass(frozen=True)
class ParsedQuestion:
    day: int
    question: str
    feedback_correct: str
    feedback_wrong: str
    options: tuple[ParsedOption, ...]


@dataclass(frozen=True)
class ParsedRule:
    path: Path
    content_id: str
    number: int
    first_day: int
    last_day: int
    title: str
    body: str
    points: tuple[ParsedPoint, ...]
    questions: tuple[ParsedQuestion, ...]
    sources: tuple[str, ...]
    review: ParsedReview


@dataclass(frozen=True)
class ParsedGame:
    """One football game (slice 9): its card in games.toml and its one HTML file."""

    content_id: str
    name: str
    description: str
    #: Unlocked when the child has started this many days, like a sticker.
    day: int
    #: The rule of the week it goes with; None: a game of its own.
    rule: int | None
    position: int
    #: SHA-256 of the HTML file, as it stands now.
    file_hash: str
    checked_by: str = ""
    checked_on: date | None = None
    checked_hash: str = ""


@dataclass
class ParsedContent:
    days: list[ParsedDay] = field(default_factory=list)
    habits: list[ParsedHabit] = field(default_factory=list)
    activities: list[ParsedActivity] = field(default_factory=list)
    rules: list[ParsedRule] = field(default_factory=list)
    games: list[ParsedGame] = field(default_factory=list)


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

    def percent(self, where: Path, data: dict[str, Any], key: str, name: str) -> Decimal:
        """A number from 0 to 100 - a place on a picture, in per cent."""
        value = data.get(key)
        if not isinstance(value, int | float) or isinstance(value, bool) or not 0 <= value <= 100:
            self.add(where, f"{name}: {key} must be a number from 0 to 100 (per cent)")
            return Decimal(0)
        return Decimal(str(value)).quantize(Decimal("0.01"))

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
    correct = collector.text(path, data, "quiz.correct")
    options = _parse_options(path, raw_options, correct, "quiz", collector)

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
        options=options,
        sources=sources,
        review=review,
    )


def _parse_options(
    path: Path, raw_options: Any, correct: str, where: str, collector: Collector
) -> tuple[ParsedOption, ...]:
    """Exactly four options with ids; ``correct`` names one of them."""
    options: list[ParsedOption] = []
    if not isinstance(raw_options, list) or len(raw_options) != REQUIRED_OPTION_COUNT:
        collector.add(path, f"{where} needs exactly {REQUIRED_OPTION_COUNT} options")
        return ()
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
        collector.add(path, f"{where}.correct is {correct}, which is not one of the options")
    return tuple(options)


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
# The rule of the week (slice 8c)
# ---------------------------------------------------------------------------


def _parse_rule(path: Path, collector: Collector) -> ParsedRule | None:
    data = _load_toml(path, collector)
    if data is None:
        return None

    content_id = collector.text(path, data, "id")
    number = collector.whole_number(path, data, "number")
    expected = f"rule-{number}"
    if number and path.stem != expected:
        collector.add(path, f"file name does not match rule {number} (expected {expected}.toml)")
    if number and content_id and content_id != expected:
        collector.add(path, f"id must be {expected}, got {content_id}")
    first_day = collector.whole_number(path, data, "first_day")
    last_day = collector.whole_number(path, data, "last_day")
    if first_day and last_day and not 0 <= last_day - first_day < WEEK_DAYS:
        collector.add(path, f"a rule covers 1 to {WEEK_DAYS} days: {first_day}-{last_day}")

    raw_points = data.get("point", [])
    points: list[ParsedPoint] = []
    if not isinstance(raw_points, list) or not raw_points:
        collector.add(path, "at least one [[point]] of the legend is required")
        raw_points = []
    for position, raw in enumerate(raw_points, start=1):
        if not isinstance(raw, dict):
            collector.add(path, f"point {position} must be a table")
            continue
        point = collector.whole_number(path, raw, "number")
        if point and point != position:
            collector.add(path, f"point {position} has number {point}; the legend counts 1, 2, 3")
        name = f"point {point or position}"
        points.append(
            ParsedPoint(
                number=point,
                title=collector.text(path, raw, "title"),
                text=collector.text(path, raw, "text"),
                x=collector.percent(path, raw, "x", name),
                y=collector.percent(path, raw, "y", name),
            )
        )

    raw_questions = data.get("question", [])
    questions: list[ParsedQuestion] = []
    if not isinstance(raw_questions, list):
        collector.add(path, "question must be a list of [[question]]")
        raw_questions = []
    for raw in raw_questions:
        if not isinstance(raw, dict):
            collector.add(path, "a [[question]] must be a table")
            continue
        day = collector.whole_number(path, raw, "day")
        where = f"question of day {day}"
        questions.append(
            ParsedQuestion(
                day=day,
                question=collector.text(path, raw, "question"),
                feedback_correct=collector.text(path, raw, "feedback_correct"),
                feedback_wrong=collector.text(path, raw, "feedback_wrong"),
                options=_parse_options(
                    path, raw.get("options"), collector.text(path, raw, "correct"), where, collector
                ),
            )
        )
    if first_day and last_day:
        expected_days = sorted(rule_question_days(first_day, last_day))
        asked = sorted(question.day for question in questions)
        if asked != expected_days:
            listed = ", ".join(map(str, expected_days))
            collector.add(path, f"the questions must be for days {listed} (got {asked})")

    if "sources" not in data:
        collector.add(path, "missing sources")
    sources = collector.string_list(path, data, "sources")
    if not sources:
        collector.add(path, "a rule needs at least one source (IFAB)")

    return ParsedRule(
        path=path,
        content_id=content_id,
        number=number,
        first_day=first_day,
        last_day=last_day,
        title=collector.text(path, data, "rule.title"),
        body=collector.text(path, data, "rule.body"),
        points=tuple(points),
        questions=tuple(questions),
        sources=sources,
        review=collector.review(path, data),
    )


def rule_question_days(first_day: int, last_day: int) -> set[int]:
    """The days of a week whose evening question is about its rule."""
    days = {first_day + offset - 1 for offset in RULE_QUESTION_DAYS}
    inside = {day for day in days if day <= last_day}
    return inside or {last_day}


def _check_rules(rules: list[ParsedRule], season_days: int | None, collector: Collector) -> None:
    """In order from day 1, one after another, within the season. None is fine."""
    expected_first = 1
    for position, rule in enumerate(sorted(rules, key=lambda r: r.number), start=1):
        if rule.number != position:
            collector.add(rule.path, f"rule {rule.number} comes where rule {position} should")
        if rule.first_day != expected_first:
            collector.add(
                rule.path,
                f"rule {rule.number} must start on day {expected_first}, not {rule.first_day}",
            )
        if season_days is not None and rule.last_day > season_days:
            collector.add(rule.path, f"rule {rule.number} ends after day {season_days}")
        expected_first = rule.last_day + 1


# ---------------------------------------------------------------------------
# Football games (slice 9)
# ---------------------------------------------------------------------------

GAME_ID = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
GAME_KEYS = {"id", "name", "description", "day", "rule", "checked_by", "checked_on", "checked_hash"}

#: A game is one self-contained HTML file, at most this big (decisions.md, slice 9).
GAME_MAX_BYTES = 400 * 1024

#: The one address a game may hold: the SVG namespace, which is a name, not a
#: place - nothing is ever fetched from it.
SVG_NAMESPACE = "http://www.w3.org/2000/svg"

#: What a game file must not contain, with the reason shown to the editor. A
#: game is AI-written code that runs next to a child's session, so it reaches
#: nothing outside its own file: no address, no network, no storage, no
#: cookies, no other document. The page's CSP and the sandbox stop the same
#: things in the browser; this stops them before they are merged.
GAME_FORBIDDEN = (
    (re.compile(r"(?i)\bhttps?://"), "an address (http/https) - everything must be in the file"),
    (re.compile(r"""(?i)(?:src|href|action)\s*=\s*["']?//"""), "an address starting with //"),
    (re.compile(r"""(?i)url\(\s*["']?//"""), "an address starting with // in CSS"),
    (re.compile(r"(?i)@import"), "@import - the CSS must be in the file"),
    (re.compile(r"(?i)<script[^>]*\bsrc\s*="), "a script loaded from another file"),
    (
        re.compile(r"(?i)<(?:link|iframe|frame|object|embed|base|form)\b"),
        "a tag that loads or sends",
    ),
    (re.compile(r"(?i)http-equiv"), "a meta http-equiv"),
    (re.compile(r"\bfetch\s*\("), "fetch() - a game sends and loads nothing"),
    (re.compile(r"\bXMLHttpRequest\b"), "XMLHttpRequest - a game sends and loads nothing"),
    (re.compile(r"\bWebSocket\b"), "WebSocket - a game sends and loads nothing"),
    (re.compile(r"\bEventSource\b"), "EventSource - a game sends and loads nothing"),
    (re.compile(r"\bsendBeacon\b"), "sendBeacon - a game sends nothing"),
    (re.compile(r"\bRTCPeerConnection\b"), "RTCPeerConnection - a game sends nothing"),
    (
        re.compile(r"\b(?:localStorage|sessionStorage|indexedDB)\b"),
        "storage - a game keeps nothing",
    ),
    (re.compile(r"(?i)\bcookie"), "cookies - a game keeps nothing"),
    (re.compile(r"\b(?:importScripts|Worker|SharedWorker|serviceWorker)\b"), "a worker"),
    (re.compile(r"\bwindow\.open\b|\b(?:top|parent|opener)\s*\."), "another window"),
)


#: The animation of a rule (slice 11) is drawn with SVG and CSS: no script at all,
#: on top of everything a game may not have.
ANIMATION_MAX_BYTES = 60 * 1024
ANIMATION_FORBIDDEN = (
    (re.compile(r"(?i)<script\b"), "a script - an animation is SVG and CSS only"),
    (re.compile(r"(?i)<[^>]*\son\w+\s*="), "an event handler - an animation has no script"),
    (re.compile(r"(?i)javascript:"), "a javascript: address"),
)


def game_file_problems(text: str, size: int) -> list[str]:
    """Why a game file may not be served - empty when it may."""
    return _file_problems(text, size, "a game", GAME_MAX_BYTES, GAME_FORBIDDEN)


def animation_file_problems(text: str, size: int) -> list[str]:
    """Why the animation of a rule may not be served - empty when it may."""
    return _file_problems(
        text, size, "an animation", ANIMATION_MAX_BYTES, ANIMATION_FORBIDDEN + GAME_FORBIDDEN
    )


def _file_problems(text: str, size: int, what: str, limit: int, forbidden) -> list[str]:
    problems: list[str] = []
    if size > limit:
        problems.append(f"is {size // 1024} KB; {what} is at most {limit // 1024} KB")
    plain = text.replace(SVG_NAMESPACE, "")
    for pattern, why in forbidden:
        found = pattern.search(plain)
        if found:
            line = plain.count("\n", 0, found.start()) + 1
            problems.append(f"line {line}: {why}")
    if EMOJI.search(text):
        line = text.count("\n", 0, EMOJI.search(text).start()) + 1
        problems.append(f"line {line}: an emoji - pictures are drawn, not typed")
    return problems


def _check_animations(rules_dir: Path, rule_ids: set[str], collector: Collector) -> None:
    """rules/rule-N.html beside rules/rule-N.toml. No file: a rule without an animation."""
    for file in sorted(rules_dir.glob("*.html")) if rules_dir.is_dir() else []:
        if file.stem not in rule_ids:
            collector.add(file, "an animation without a rule beside it")
        body = file.read_bytes()
        for problem in animation_file_problems(body.decode("utf-8", errors="replace"), len(body)):
            collector.add(file, problem)


def _parse_games(
    path: Path,
    games_dir: Path,
    rule_numbers: set[int],
    season_days: int | None,
    collector: Collector,
) -> list[ParsedGame]:
    """games.toml and the files beside it. No games.toml: no games."""
    if not path.is_file():
        return []
    data = _load_toml(path, collector)
    if data is None:
        return []
    raw_games = data.get("game", [])
    if not isinstance(raw_games, list):
        collector.add(path, "game must be a list of [[game]]")
        return []

    games: list[ParsedGame] = []
    seen_ids: set[str] = set()
    seen_days: dict[int, str] = {}
    for position, raw in enumerate(raw_games, start=1):
        if not isinstance(raw, dict):
            collector.add(path, f"game {position} must be a table")
            continue
        content_id = collector.text(path, raw, "id")
        name = content_id or f"game {position}"
        if content_id and not GAME_ID.match(content_id):
            collector.add(path, f"{name}: id is lower-case words joined by -, like penalties")
        if content_id in seen_ids:
            collector.add(path, f"game id {content_id} is used twice")
        seen_ids.add(content_id)
        stray = set(raw) - GAME_KEYS
        if stray:
            collector.add(path, f"{name}: keys that do not belong: {', '.join(sorted(stray))}")

        day = collector.whole_number(path, raw, "day")
        if day and season_days is not None and day > season_days:
            collector.add(path, f"{name}: day {day} is after the season ({season_days} days)")
        if day in seen_days:
            collector.add(path, f"{name}: day {day} already unlocks {seen_days[day]}")
        elif day:
            seen_days[day] = name

        rule: int | None = None
        if "rule" in raw:
            rule = collector.whole_number(path, raw, "rule") or None
            if rule is not None and rule not in rule_numbers:
                collector.add(path, f"{name}: there is no rule {rule}")

        file_hash = ""
        file = games_dir / f"{content_id}.html"
        if content_id and not file.is_file():
            collector.add(
                path, f"{name}: the game file {file.name} is missing in {games_dir.name}/"
            )
        elif content_id:
            body = file.read_bytes()
            for problem in game_file_problems(body.decode("utf-8", errors="replace"), len(body)):
                collector.add(file, problem)
            file_hash = hashlib.sha256(body).hexdigest()

        checked_by = str(raw.get("checked_by", "") or "").strip()
        checked_hash = str(raw.get("checked_hash", "") or "").strip()
        raw_on = raw.get("checked_on", "")
        checked_on: date | None = raw_on if isinstance(raw_on, date) else None
        if isinstance(raw_on, str) and raw_on.strip():
            try:
                checked_on = date.fromisoformat(raw_on.strip())
            except ValueError:
                collector.add(path, f"{name}: checked_on must be a date like 2026-12-21")
        if checked_hash and len(checked_hash) != 64:
            collector.add(path, f"{name}: checked_hash is not a sha256 digest")

        games.append(
            ParsedGame(
                content_id=content_id,
                name=collector.text(path, raw, "name"),
                description=collector.text(path, raw, "description"),
                day=day,
                rule=rule,
                position=position,
                file_hash=file_hash,
                checked_by=checked_by,
                checked_on=checked_on,
                checked_hash=checked_hash,
            )
        )
    for file in sorted(games_dir.glob("*.html")) if games_dir.is_dir() else []:
        if file.stem not in seen_ids:
            collector.add(file, "a game file without a [[game]] in games.toml")
    return games


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def read_content(
    content_dir: Path, skills: Sequence[str], season_days: int | None = None
) -> ParsedContent:
    """Read and validate everything under ``content_dir``.

    ``skills`` are the stats the afternoon may feed (``training.skills`` in
    game.toml); every activity names one of them, and each has an activity.
    ``season_days`` bounds the rules of the week (``season.days``; None: no bound).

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

    rules_dir = content_dir / "rules"
    for path in sorted(rules_dir.glob("*.toml")) if rules_dir.is_dir() else []:
        rule = _parse_rule(path, collector)
        if rule is not None:
            parsed.rules.append(rule)
    _check_rules(parsed.rules, season_days, collector)
    _check_animations(rules_dir, {rule.content_id for rule in parsed.rules}, collector)

    parsed.games = _parse_games(
        content_dir / "games.toml",
        content_dir / "games",
        {rule.number for rule in parsed.rules},
        season_days,
        collector,
    )

    _check_across_files(parsed, collector)

    if collector.problems:
        raise ContentError(collector.problems)
    return parsed


def _check_across_files(parsed: ParsedContent, collector: Collector) -> None:
    numbers = [day.number for day in parsed.days]
    for number in sorted({n for n in numbers if numbers.count(n) > 1}):
        collector.add("data/content/days", f"day {number} is described in more than one file")
