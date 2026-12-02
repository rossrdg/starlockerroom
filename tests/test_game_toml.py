"""Behaviour 4: game.toml is validated at startup and names the offending key."""

from __future__ import annotations

from pathlib import Path

import pytest
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

from config.game import PHASES, STATS, load_game_config

REAL_GAME_TOML = Path(settings.GAME_CONFIG_PATH).read_text(encoding="utf-8")


def write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "game.toml"
    path.write_text(text, encoding="utf-8")
    return path


def test_the_real_file_is_valid() -> None:
    config = load_game_config(Path(settings.GAME_CONFIG_PATH))
    assert set(config["xp"]["phase"]) == set(PHASES)
    assert sorted(config["stats"]["names"]) == sorted(STATS)


def test_missing_file(tmp_path: Path) -> None:
    with pytest.raises(ImproperlyConfigured, match="not found"):
        load_game_config(tmp_path / "nope.toml")


def test_broken_toml(tmp_path: Path) -> None:
    with pytest.raises(ImproperlyConfigured, match="not valid TOML"):
        load_game_config(write(tmp_path, "[xp\nmorning = 10"))


def test_missing_key_is_named(tmp_path: Path) -> None:
    without_evening = REAL_GAME_TOML.replace("evening = 25", "")
    with pytest.raises(ImproperlyConfigured, match=r"xp\.phase\.evening"):
        load_game_config(write(tmp_path, without_evening))


def test_negative_xp_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ImproperlyConfigured, match=r"xp\.phase\.morning"):
        load_game_config(write(tmp_path, REAL_GAME_TOML.replace("morning = 10", "morning = -10")))


def test_level_thresholds_must_increase(tmp_path: Path) -> None:
    broken = REAL_GAME_TOML.replace(
        "xp_thresholds = [0, 60, 140, 240, 360, 500, 660, 840, 1040, 1260]",
        "xp_thresholds = [0, 60, 60, 240]",
    )
    with pytest.raises(ImproperlyConfigured, match="increase strictly"):
        load_game_config(write(tmp_path, broken))


def test_level_thresholds_must_start_at_zero(tmp_path: Path) -> None:
    broken = REAL_GAME_TOML.replace(
        "xp_thresholds = [0, 60, 140, 240, 360, 500, 660, 840, 1040, 1260]",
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
