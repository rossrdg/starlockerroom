"""Behaviour 4: game.toml is validated at startup and names the offending key."""

from __future__ import annotations

from pathlib import Path

import pytest
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

from config.game import ACTIONS, STATS, load_game_config

REAL_GAME_TOML = Path(settings.GAME_CONFIG_PATH).read_text(encoding="utf-8")
#: The line with the level thresholds, whatever its numbers are today.
THRESHOLDS = next(line for line in REAL_GAME_TOML.splitlines() if line.startswith("xp_thresholds"))


#: The line with the skills of "Днес тренирах", whatever they are today.
SKILLS = next(line for line in REAL_GAME_TOML.splitlines() if line.startswith("skills"))


def write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "game.toml"
    path.write_text(text, encoding="utf-8")
    return path


def test_the_real_file_is_valid() -> None:
    config = load_game_config(Path(settings.GAME_CONFIG_PATH))
    assert set(config["xp"]["action"]) == set(ACTIONS)
    assert sorted(config["stats"]["names"]) == sorted(STATS)


def test_missing_file(tmp_path: Path) -> None:
    with pytest.raises(ImproperlyConfigured, match="not found"):
        load_game_config(tmp_path / "nope.toml")


def test_broken_toml(tmp_path: Path) -> None:
    with pytest.raises(ImproperlyConfigured, match="not valid TOML"):
        load_game_config(write(tmp_path, "[xp\nmorning = 10"))


def test_missing_key_is_named(tmp_path: Path) -> None:
    without_quiz = REAL_GAME_TOML.replace("quiz = 25", "")
    with pytest.raises(ImproperlyConfigured, match=r"xp\.action\.quiz"):
        load_game_config(write(tmp_path, without_quiz))


def test_negative_xp_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ImproperlyConfigured, match=r"xp\.action\.story"):
        load_game_config(write(tmp_path, REAL_GAME_TOML.replace("story = 10", "story = -10")))


def test_level_thresholds_must_increase(tmp_path: Path) -> None:
    broken = REAL_GAME_TOML.replace(
        THRESHOLDS,
        "xp_thresholds = [0, 60, 60, 240]",
    )
    with pytest.raises(ImproperlyConfigured, match="increase strictly"):
        load_game_config(write(tmp_path, broken))


def test_level_thresholds_must_start_at_zero(tmp_path: Path) -> None:
    broken = REAL_GAME_TOML.replace(
        THRESHOLDS,
        "xp_thresholds = [10, 60, 140]",
    )
    with pytest.raises(ImproperlyConfigured, match="start at 0"):
        load_game_config(write(tmp_path, broken))


def test_stat_names_must_match_the_card(tmp_path: Path) -> None:
    broken = REAL_GAME_TOML.replace('"game_iq"', '"flair"')
    with pytest.raises(ImproperlyConfigured, match=r"stats\.names"):
        load_game_config(write(tmp_path, broken))


def test_start_value_below_maximum(tmp_path: Path) -> None:
    broken = REAL_GAME_TOML.replace("start_value = 40", "start_value = 120")
    with pytest.raises(ImproperlyConfigured, match=r"below stats\.max_value"):
        load_game_config(write(tmp_path, broken))


def test_application_refuses_to_start_without_game_toml(start_app, tmp_path: Path) -> None:
    """A renamed file is not an option: a game with no XP table is not a game."""
    real = Path(settings.GAME_CONFIG_PATH)
    moved = real.with_suffix(".toml.moved")
    real.rename(moved)
    try:
        finished = start_app()
    finally:
        moved.rename(real)
    assert finished.returncode != 0
    assert "game.toml" in finished.stderr


# --- Slice 5, behaviour 31: the keys of the daily cycle --------------------------


@pytest.mark.parametrize(
    ("old", "new", "named"),
    [
        ("habits = 10", "", r"xp\.action\.habits"),
        ("story = 10", "story = 0", r"xp\.action\.story"),
        ("quiz_wrong_answer_divisor = 2", "quiz_wrong_answer_divisor = 0", "divisor"),
        ("3 = 10", '"0" = 10', r"xp\.streak_bonus"),
        ("3 = 10", '"three" = 10', r"xp\.streak_bonus"),
        ("7 = 40", "7 = -40", r"xp\.streak_bonus\.7"),
        ("missed_days_allowed = 1", "missed_days_allowed = -1", "missed_days_allowed"),
        ("missed_days_allowed = 1", "missed_days_allowed = true", "missed_days_allowed"),
        ("missed_days_allowed = 1", "", r"streak\.missed_days_allowed"),
        ("points_per_action = 1", "", r"stats\.points_per_action"),
        ("points_per_action = 1", "points_per_action = 0", r"stats\.points_per_action"),
        ("number = 1", "", r"season\.number"),
        ("days = 30", "days = 0", r"season\.days"),
        (THRESHOLDS, "xp_thresholds = [0, 30.5, 100]", "whole numbers"),
        (THRESHOLDS, "xp_thresholds = [0]", "at least 2"),
        # Slice 8b, behaviour 61: the afternoon's XP and its pool of points.
        ("training = 16", "", r"xp\.action\.training"),
        ("training = 16", "training = 0", r"xp\.action\.training"),
        ("pool = 2", "", r"training\.pool"),
        ("pool = 2", "pool = 0", r"training\.pool"),
        ("pool = 2", "pool = 1.5", r"training\.pool"),
        (SKILLS, "", r"training\.skills"),
        (SKILLS, "skills = []", r"training\.skills"),
        (SKILLS, 'skills = ["dribble", "dribble"]', r"training\.skills"),
        (SKILLS, 'skills = ["dribble", "heading"]', r"training\.skills"),
    ],
)
def test_a_broken_key_of_the_daily_cycle_is_named(
    tmp_path: Path, old: str, new: str, named: str
) -> None:
    assert old in REAL_GAME_TOML
    with pytest.raises(ImproperlyConfigured, match=named):
        load_game_config(write(tmp_path, REAL_GAME_TOML.replace(old, new, 1)))


def test_an_unknown_action_is_refused(tmp_path: Path) -> None:
    """Slice 8a, behaviour 52: the clip's XP left in the file stops the start."""
    text = REAL_GAME_TOML.replace("story = 10", "story = 10\nclip = 15", 1)
    with pytest.raises(ImproperlyConfigured, match=r"unknown action xp\.action\.clip"):
        load_game_config(write(tmp_path, text))


def test_an_empty_streak_bonus_table_is_refused(tmp_path: Path) -> None:
    text = REAL_GAME_TOML
    for line in ("3 = 10", "5 = 20", "7 = 40"):
        text = text.replace(line, "")
    with pytest.raises(ImproperlyConfigured, match="table of day"):
        load_game_config(write(tmp_path, text))


def test_the_season_has_content_for_every_day() -> None:
    """A season longer than the written days would end in "the day is not ready"."""
    days = len(list(Path(settings.CONTENT_DAYS_DIR).glob("day-*.toml")))
    assert settings.GAME["season"]["days"] <= days
