"""Loading and validating data/game.toml.

The whole game balance lives in ``data/game.toml`` so that it can be tuned
without touching code. A missing or malformed key stops the application at
startup: a game with no XP table is not a game.

This module only checks shape and bounds. Whether the numbers make a good
game is answered by the 30-day simulation test, not here.
"""

from __future__ import annotations

import itertools
import tomllib
from pathlib import Path
from typing import Any

from django.core.exceptions import ImproperlyConfigured

ACTIONS = ("story", "quiz", "habits", "training")
STATS = ("dribble", "shooting", "passing", "speed", "discipline", "game_iq")


def load_game_config(path: Path) -> dict[str, Any]:
    """Read ``path`` and return the validated game configuration."""
    if not path.is_file():
        raise ImproperlyConfigured(f"Game configuration not found: {path}")
    try:
        with path.open("rb") as handle:
            config = tomllib.load(handle)
    except tomllib.TOMLDecodeError as error:
        raise ImproperlyConfigured(f"{path} is not valid TOML: {error}") from error

    _validate(config, path)
    return config


def _require(config: dict[str, Any], dotted: str, path: Path) -> Any:
    node: Any = config
    for part in dotted.split("."):
        if not isinstance(node, dict) or part not in node:
            raise ImproperlyConfigured(f"{path} is missing required key: {dotted}")
        node = node[part]
    return node


def _positive_int(value: Any, dotted: str, path: Path) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
        raise ImproperlyConfigured(
            f"{path}: {dotted} must be a positive whole number, got {value!r}"
        )
    return value


def _validate(config: dict[str, Any], path: Path) -> None:
    for action in ACTIONS:
        dotted = f"xp.action.{action}"
        _positive_int(_require(config, dotted, path), dotted, path)
    # An action the game does not know is a leftover, not a setting: the weekly
    # clip's XP stayed in the file once - better a refusal than a number that
    # silently does nothing.
    unknown = sorted(set(config["xp"]["action"]) - set(ACTIONS))
    if unknown:
        names = ", ".join(f"xp.action.{name}" for name in unknown)
        raise ImproperlyConfigured(f"{path}: unknown action {names}")

    wrong = _require(config, "xp.quiz_wrong_answer_divisor", path)
    _positive_int(wrong, "xp.quiz_wrong_answer_divisor", path)

    streak = _require(config, "xp.streak_bonus", path)
    if not isinstance(streak, dict) or not streak:
        raise ImproperlyConfigured(f"{path}: xp.streak_bonus must be a table of day -> bonus")
    for day, bonus in streak.items():
        if not day.isdigit() or int(day) == 0:
            raise ImproperlyConfigured(
                f"{path}: xp.streak_bonus keys must be day numbers from 1, got {day!r}"
            )
        _positive_int(bonus, f"xp.streak_bonus.{day}", path)

    missed = _require(config, "streak.missed_days_allowed", path)
    if not isinstance(missed, int) or isinstance(missed, bool) or missed < 0:
        raise ImproperlyConfigured(
            f"{path}: streak.missed_days_allowed must be a whole number from 0, got {missed!r}"
        )

    thresholds = _require(config, "levels.xp_thresholds", path)
    if not isinstance(thresholds, list) or len(thresholds) < 2:
        raise ImproperlyConfigured(
            f"{path}: levels.xp_thresholds must be a list of at least 2 numbers"
        )
    if any(not isinstance(value, int) or isinstance(value, bool) for value in thresholds):
        raise ImproperlyConfigured(f"{path}: levels.xp_thresholds must be whole numbers")
    if thresholds[0] != 0:
        raise ImproperlyConfigured(f"{path}: levels.xp_thresholds must start at 0 (level 1)")
    if any(later <= earlier for earlier, later in itertools.pairwise(thresholds)):
        raise ImproperlyConfigured(f"{path}: levels.xp_thresholds must increase strictly")

    start = _positive_int(_require(config, "stats.start_value", path), "stats.start_value", path)
    maximum = _positive_int(_require(config, "stats.max_value", path), "stats.max_value", path)
    _positive_int(
        _require(config, "stats.points_per_action", path), "stats.points_per_action", path
    )
    if start >= maximum:
        raise ImproperlyConfigured(f"{path}: stats.start_value must be below stats.max_value")

    names = _require(config, "stats.names", path)
    if not isinstance(names, list) or sorted(names) != sorted(STATS):
        raise ImproperlyConfigured(f"{path}: stats.names must list exactly {', '.join(STATS)}")

    _positive_int(_require(config, "training.pool", path), "training.pool", path)
    skills = _require(config, "training.skills", path)
    if (
        not isinstance(skills, list)
        or not skills
        or len(set(skills)) != len(skills)
        or not set(skills) <= set(names)
    ):
        raise ImproperlyConfigured(
            f"{path}: training.skills must be distinct names from stats.names, at least one"
        )

    _positive_int(_require(config, "season.number", path), "season.number", path)
    _positive_int(_require(config, "season.days", path), "season.days", path)
