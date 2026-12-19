"""Slice 5, behaviour 32 and slice 8b, behaviour 71: thirty days of play, real game.toml.

Two simulations:

* **Many children, the rules only.** Hundreds of seeded children of four kinds
  play a season through apps.progress.rules. The asserts are the goals of the
  curve (docs/decisions.md, slice 5). A change in game.toml that breaks a goal
  breaks this test instead of passing silently.
* **One child, the real pages.** A child who does everything plays all 30 days
  through /play/ and the database, and sees the season end.

Seeded and deterministic: the same game.toml always gives the same numbers.
"""

from __future__ import annotations

import datetime as dt
import random
import statistics
from dataclasses import dataclass, field

import pytest
from django.conf import settings
from django.test import Client
from django.urls import reverse

from apps.content.services import load_content
from apps.progress import rules
from apps.progress.rules import Kind, Record, Screen

START = dt.date(2027, 1, 4)
CHILDREN = 200


@dataclass(frozen=True)
class Profile:
    plays: float  # chance to open the app on a calendar day
    right: float  # chance of a right answer
    habits: float  # chance to report habits on a day of play
    #: Chance to report the afternoon on a day of play - like the habits (slice 8b).
    afternoon: float
    #: Of the afternoons reported, the share with training (the rest are rest days).
    trains: float


PERFECT = Profile(1.0, 1.0, 1.0, 1.0, 5 / 7)
TYPICAL = Profile(5 / 7, 0.75, 0.8, 0.8, 4 / 7)
WEAK = Profile(3 / 7, 0.6, 0.5, 0.5, 3 / 7)


@dataclass
class Season:
    xp: int
    level: int
    #: Content day on which each level was reached.
    reached: dict[int, int]
    stats: dict[str, int]
    streak_max: int
    #: Everything the child did, for the locker's balance (test_locker_balance.py).
    history: list[Record] = field(default_factory=list)
    #: Calendar date on which each day of content was started.
    started_on: dict[int, dt.date] = field(default_factory=dict)


def play_season(
    profile: Profile, seed: int, game: dict, *, no_afternoon_on: int | None = None
) -> Season:
    """One child's season. ``no_afternoon_on``: a day of content without the afternoon."""
    chance = random.Random(seed)  # noqa: S311 - a seeded simulation, not a secret
    skills = game["training"]["skills"]
    season_days = game["season"]["days"]
    available = dict.fromkeys(range(1, season_days + 1), dt.date.min)
    thresholds = game["levels"]["xp_thresholds"]
    history: list[Record] = []
    reached: dict[int, int] = {1: 0}
    started_on: dict[int, dt.date] = {}
    streak_max = 0
    on = START

    def add(kind: Kind, number: int | None, correct: bool = True) -> None:
        stat = rules.action_stat(kind, correct)
        xp = rules.action_xp(
            kind, game["xp"]["action"], game["xp"]["quiz_wrong_answer_divisor"], correct
        )
        history.append(Record(kind, on, number, xp, correct if kind is Kind.QUIZ else None, stat))

    for _ in range(season_days * 4):
        state = rules.today(history, on, available, season_days)
        if state.screen is Screen.SEASON_OVER:
            break
        if chance.random() < profile.plays:
            number = state.day_number
            before = rules.level(rules.total_xp(history), thresholds).number
            add(Kind.STORY, number)
            started_on[number] = on
            count = rules.streak(
                history, on, available, season_days, game["streak"]["missed_days_allowed"]
            )
            streak_max = max(streak_max, count)
            bonus = rules.streak_bonus(count, game["xp"]["streak_bonus"])
            if bonus:
                history.append(Record(Kind.STREAK_BONUS, on, xp=bonus))
            add(Kind.QUIZ, number, correct=chance.random() < profile.right)
            if chance.random() < profile.habits:
                add(Kind.HABITS, None)
            if number != no_afternoon_on and chance.random() < profile.afternoon:
                add(Kind.TRAINING, None)
                if chance.random() < profile.trains:
                    ticked = chance.sample(skills, chance.randint(1, len(skills)))
                    for skill, parts in rules.training_parts(
                        ticked, skills, game["training"]["pool"]
                    ).items():
                        history.append(Record(Kind.TRAINING_STAT, on, stat=skill, parts=parts))
            after = rules.level(rules.total_xp(history), thresholds).number
            for level in range(before + 1, after + 1):
                reached[level] = number
        on += dt.timedelta(days=1)

    total = rules.total_xp(history)
    stats = game["stats"]
    return Season(
        xp=total,
        level=rules.level(total, thresholds).number,
        reached=reached,
        stats=rules.stats(
            history,
            stats["names"],
            stats["start_value"],
            stats["max_value"],
            stats["points_per_action"],
            rules.parts_per_point(len(skills)),
        ),
        streak_max=streak_max,
        history=history,
        started_on=started_on,
    )


def seasons(profile: Profile) -> list[Season]:
    return [play_season(profile, seed, settings.GAME) for seed in range(CHILDREN)]


# --- The goals of the curve ------------------------------------------------------


def test_the_first_session_reaches_level_2() -> None:
    """Read and answered - even wrong - and reported the habits; or read and answered right."""
    game = settings.GAME
    xp = game["xp"]["action"]
    wrong = xp["quiz"] // game["xp"]["quiz_wrong_answer_divisor"]
    thresholds = game["levels"]["xp_thresholds"]
    assert rules.level(xp["story"] + wrong + xp["habits"], thresholds).number >= 2
    assert rules.level(xp["story"] + xp["quiz"], thresholds).number >= 2


def test_a_perfect_child_does_not_reach_level_10_before_day_18() -> None:
    days = [season.reached[10] for season in seasons(PERFECT)]
    assert min(days) >= 18


def test_a_perfect_child_has_levels_after_10() -> None:
    """Slice 8b, behaviour 71 (replaces 58): the afternoon brings back level 12."""
    assert {season.level for season in seasons(PERFECT)} == {12}


@pytest.mark.parametrize("day", [1, 15, 30])
def test_a_perfect_child_may_miss_one_afternoon(day: int) -> None:
    season = play_season(PERFECT, 0, settings.GAME, no_afternoon_on=day)
    assert season.level == 12


def test_a_typical_child_reaches_level_10_in_the_last_third_of_the_season() -> None:
    """Slice 8b, behaviour 71: updated by the owner's choice (decisions.md, 8b).

    The old goals (25-90 % reach level 10, not before day 25, median exactly 10)
    were measured without any afternoon - there never was a video file.
    """
    played = seasons(TYPICAL)
    reached = [season.reached[10] for season in played if 10 in season.reached]
    share = len(reached) / len(played)
    assert share >= 0.9, share
    assert min(reached) >= 20
    assert {season.level for season in played} <= {10, 11}


def test_a_weak_child_still_sees_levels_go_up() -> None:
    played = seasons(WEAK)
    assert all(season.level >= 6 for season in played)
    assert statistics.median(season.level for season in played) < 10


def test_no_season_breaks_the_bounds_of_the_card() -> None:
    maximum = settings.GAME["stats"]["max_value"]
    for profile in (PERFECT, TYPICAL, WEAK):
        for season in seasons(profile):
            assert season.xp > 0
            assert all(40 <= value <= maximum for value in season.stats.values())


def test_the_simulation_is_deterministic() -> None:
    assert play_season(TYPICAL, 7, settings.GAME) == play_season(TYPICAL, 7, settings.GAME)


# --- One child, thirty days, the real pages ---------------------------------------


@pytest.mark.django_db
def test_a_whole_season_through_the_pages(settings, child_and_code, clock) -> None:
    settings.SERVE_UNVERIFIED_CONTENT = True
    load_content()
    child, code = child_and_code
    kid = Client()
    kid.post(reverse("accounts:child-enter", args=[child.link_token]), {"code": code})

    for number in range(1, 31):
        play = kid.get(reverse("progress:play")).context["progress"]
        assert play.today.day_number == number
        kid.post(reverse("progress:story"), {"day": number})
        # The question shown that evening: the story's, or the rule's (slice 8c).
        asked = kid.get(reverse("progress:play")).context["progress"].question
        option = next(o.option_id for o in asked.options if o.is_correct)
        kid.post(reverse("progress:quiz"), {"day": number, "option": option})
        kid.post(reverse("progress:habits"), {"habit_water": "yes", "habit_sleep": "no"})
        kid.post(reverse("progress:training"), {"activities": ["dribbling", "passes"]})
        clock.advance(days=1)

    end = kid.get(reverse("progress:play"))
    progress = end.context["progress"]
    assert progress.today.screen is Screen.SEASON_OVER
    assert "Сезон 1 завърши" in end.content.decode()
    # 30 x (10 + 25 + 10 + 16) and four full cycles of bonuses (3, 5, 7 four times).
    assert progress.level.xp == 30 * 61 + 4 * 70 == 2110
    assert progress.level.number == 12
    assert progress.streak == 30
    # The pool of 2 split between two skills: one point each, every day.
    assert progress.stats == {
        "dribble": 70,
        "shooting": 40,
        "passing": 70,
        "speed": 40,
        "discipline": 70,
        "game_iq": 70,
    }
    # The season is over: nothing more to earn, the streak stays.
    clock.advance(days=5)
    kid.post(reverse("progress:habits"), {"habit_water": "yes", "habit_sleep": "yes"})
    kid.post(reverse("progress:training"), {"rest": "on"})
    after = kid.get(reverse("progress:play")).context["progress"]
    assert (after.level.xp, after.streak) == (2110, 30)
