"""Slice 7, behaviours 48-50: the catalogue against the 30-day simulation.

The same seasons as test_progress_simulation.py, the real data/rewards.toml and
the real data/game.toml. Change a threshold in either file so that the locker
stops making sense, and this fails - like the curve of the levels does.

Measured when written (200 children each): a perfect child gets all 16
stickers and 9 items (11 with the weekly clips, dropped in slice 8a; the items of
levels 11 and 12 wait for slice 8b); a typical child 13-16 stickers
(median 15) and 8-9 items; a weak child 11-14 stickers and 7-8 items. The album
is generous - decisions.md, slice 7, says so and leaves the tuning to after the
pilot.
"""

from __future__ import annotations

import datetime as dt

from django.conf import settings

from apps.content.rewards import read_rewards
from apps.locker import rules
from apps.locker.rules import Condition, Unlock
from apps.progress.rules import Record
from tests.test_progress_simulation import (
    PERFECT,
    TYPICAL,
    WEAK,
    Profile,
    seasons,
)


def catalogue() -> dict[str, list[tuple[str, Unlock]]]:
    parsed = read_rewards(settings.REWARDS_PATH, settings.GAME)
    return {
        kind: [
            (r.content_id, Unlock(Condition(r.unlock_kind), r.unlock_n))
            for r in parsed.rewards
            if r.kind == kind
        ]
        for kind in ("sticker", "item")
    }


def unlocked(history: list[Record], on: dt.date, kind: str) -> list[str]:
    game = settings.GAME
    days = game["season"]["days"]
    counts = rules.tally(
        history,
        on,
        dict.fromkeys(range(1, days + 1), dt.date.min),
        days,
        game["streak"]["missed_days_allowed"],
        game["levels"]["xp_thresholds"],
    )
    return rules.unlocked(catalogue()[kind], counts)


def at_the_end(profile: Profile, kind: str) -> list[int]:
    found = []
    for season in seasons(profile):
        last = max(record.on_date for record in season.history)
        found.append(len(unlocked(season.history, last, kind)))
    return found


def test_every_sticker_is_reachable() -> None:
    total = len(catalogue()["sticker"])
    assert set(at_the_end(PERFECT, "sticker")) == {total}


#: Slice 8a, behaviour 58: the items above level 10 wait for slice 8b, whose
#: afternoon XP brings a perfect child past level 10 again.
WAITING_FOR_8B = 10


def test_every_item_up_to_level_10_is_reachable() -> None:
    items = catalogue()["item"]
    up_to_10 = sum(1 for _id, unlock in items if unlock.n <= WAITING_FOR_8B)
    assert set(at_the_end(PERFECT, "item")) == {up_to_10}
    waiting = [content_id for content_id, unlock in items if unlock.n > WAITING_FOR_8B]
    assert waiting, "nothing waits for 8b any more - give the full catalogue back its test"


def test_a_weak_child_still_fills_part_of_the_locker() -> None:
    assert min(at_the_end(WEAK, "sticker")) >= 6
    assert min(at_the_end(WEAK, "item")) >= 5


def test_a_typical_child_has_not_the_whole_album_before_day_25() -> None:
    total = len(catalogue()["sticker"])
    for season in seasons(TYPICAL):
        if 25 not in season.started_on:
            continue
        cut = season.started_on[25]
        before = [record for record in season.history if record.on_date < cut]
        assert len(unlocked(before, cut - dt.timedelta(days=1), "sticker")) < total
