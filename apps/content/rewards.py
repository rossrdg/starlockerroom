"""Reading and validating data/rewards.toml: the heroes, the avatar items, the stickers.

Like the days, the file is the source of truth and is refused whole when
anything in it is wrong; every problem is collected, not just the first.
Writing to the database is in :mod:`apps.content.services`, in the same
transaction as the days.

The shape (decisions.md, slice 7)::

    [[hero]]      id, name, art, art_checked_by, art_checked_on, art_hash
    [[item]]      id, slot, name, unlock = { kind, n }, art, art_checked_*
    [[sticker]]   id, name, description, unlock = { kind, n }, art, art_checked_*
    [[figure]]    id, item, hero, art, art_checked_*
    [[default]]   id, slot, name, art, art_checked_*

A hero has no condition - every hero is open from the first day. Items and
stickers have exactly one. A kit and an accessory have no picture of their own:
each has one [[figure]] for every hero. A kit's figure is the whole hero in the
kit, shown in the hero's place (decisions.md, slice 7 - the seams of a single
kit layer); an accessory's figure is a layer drawn on that one hero, on top
(decisions.md, accessories - a captain's armband lies on the sleeve, and the
sleeves of the heroes differ). scripts/art.py writes kits, accessories and
their figures.
The ``art_checked_*`` keys are there from the start, empty, so that
``manage.py check_art`` has a place to write.
"""

from __future__ import annotations

import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from apps.content.loading import EMOJI, Collector

ID = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
FILE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*\.webp$")

ART_KEYS = ("art_checked_by", "art_checked_on", "art_hash")
KEYS = {
    "hero": {"id", "name", "art", *ART_KEYS},
    "item": {"id", "slot", "name", "unlock", "art", *ART_KEYS},
    "sticker": {"id", "name", "description", "unlock", "art", *ART_KEYS},
    "figure": {"id", "item", "hero", "art", *ART_KEYS},
    "default": {"id", "slot", "name", "art", *ART_KEYS},
}
#: Slots with a default layer, shown while the slot is empty. Only the boots:
#: the heroes and the kit figures are drawn in socks, so that every pair of
#: boots lies on socks and nothing peeks out under it (decisions.md, slice 7).
DEFAULT_SLOTS = ("boots",)
FIGURE_ITEM_KEYS = KEYS["item"] - {"art", *ART_KEYS}

#: The folder under static/ each kind of picture lives in. A background is the
#: one avatar layer without transparency, so it has its own folder.
AVATAR_FOLDER = "avatar/"
BACKGROUND_FOLDER = "avatar/backgrounds/"
STICKER_FOLDER = "stickers/"
FIGURE_FOLDER = "avatar/figures/"
ACCESSORY_FOLDER = "avatar/accessories/"

#: The slots whose items are pictured per hero, with the folder of their figures.
FIGURE_SLOTS = {"kit": FIGURE_FOLDER, "accessory": ACCESSORY_FOLDER}

#: Conditions bounded by the length of the season: none can be more than one
#: a day. Habits are once per calendar day, and those go on while a child waits.
SEASON_BOUND = ("days", "streak", "quiz_correct", "clips")


@dataclass(frozen=True)
class ParsedArt:
    art: str = ""
    art_checked_by: str = ""
    art_checked_on: date | None = None
    art_hash: str = ""


@dataclass(frozen=True)
class ParsedHero:
    content_id: str
    name: str
    position: int
    art: ParsedArt


@dataclass(frozen=True)
class ParsedReward:
    content_id: str
    kind: str  # "item" or "sticker"
    slot: str
    name: str
    description: str
    unlock_kind: str
    unlock_n: int
    position: int
    art: ParsedArt


@dataclass(frozen=True)
class ParsedFigure:
    """One hero's picture of a kit (the whole figure) or an accessory (a layer)."""

    content_id: str
    item: str
    hero: str
    art: ParsedArt


@dataclass(frozen=True)
class ParsedDefault:
    """What a slot shows while the child has chosen nothing there. Not a reward."""

    content_id: str
    slot: str
    name: str
    art: ParsedArt


@dataclass
class ParsedRewards:
    heroes: list[ParsedHero] = field(default_factory=list)
    rewards: list[ParsedReward] = field(default_factory=list)
    figures: list[ParsedFigure] = field(default_factory=list)
    defaults: list[ParsedDefault] = field(default_factory=list)

    @property
    def items(self) -> list[ParsedReward]:
        return [reward for reward in self.rewards if reward.kind == "item"]

    @property
    def stickers(self) -> list[ParsedReward]:
        return [reward for reward in self.rewards if reward.kind == "sticker"]

    def all_art(self) -> list[tuple[str, ParsedArt]]:
        return (
            [(hero.content_id, hero.art) for hero in self.heroes]
            + [(r.content_id, r.art) for r in self.rewards if not has_figures(r.kind, r.slot)]
            + [(figure.content_id, figure.art) for figure in self.figures]
            + [(default.content_id, default.art) for default in self.defaults]
        )


def has_figures(kind: str, slot: str) -> bool:
    """A kit or an accessory: no picture of its own, one [[figure]] per hero."""
    return kind == "item" and slot in FIGURE_SLOTS


def expected_folder(kind: str, slot: str = "") -> str:
    """The folder of a picture; for a figure, ``slot`` is the slot of its item."""
    if kind == "figure":
        return FIGURE_SLOTS.get(slot, FIGURE_FOLDER)
    if kind == "sticker":
        return STICKER_FOLDER
    if kind == "item" and slot == "background":
        return BACKGROUND_FOLDER
    return AVATAR_FOLDER


def _art(where: str, raw: dict[str, Any], kind: str, slot: str, c: Collector) -> ParsedArt:
    art = str(raw.get("art", "") or "").strip()
    folder = expected_folder(kind, slot)
    if not art:
        c.add(where, "missing art")
    elif not art.startswith(folder) or not FILE.match(art[len(folder) :]):
        c.add(where, f"art must be {folder}<name>.webp (lowercase, digits, dashes), got {art}")

    for key in ART_KEYS:
        if key not in raw:
            c.add(where, f"missing {key} (empty until manage.py check_art)")
    by = str(raw.get("art_checked_by", "") or "").strip()
    digest = str(raw.get("art_hash", "") or "").strip()
    raw_on = raw.get("art_checked_on", "")
    on: date | None = None
    if isinstance(raw_on, date):
        on = raw_on
    elif isinstance(raw_on, str) and raw_on.strip():
        try:
            on = date.fromisoformat(raw_on.strip())
        except ValueError:
            c.add(where, "art_checked_on must be a date like 2026-12-07")
    if digest and not re.fullmatch(r"[0-9a-f]{64}", digest):
        c.add(where, "art_hash is not a sha256 digest")
    return ParsedArt(art=art, art_checked_by=by, art_checked_on=on, art_hash=digest)


def _text(where: str, raw: dict[str, Any], key: str, c: Collector, *, required: bool) -> str:
    value = raw.get(key, "")
    if not isinstance(value, str):
        c.add(where, f"{key} must be text")
        return ""
    value = value.strip()
    if required and not value:
        c.add(where, f"{key} is empty")
    if EMOJI.search(value):
        c.add(where, f"{key} contains an emoji")
    return value


def _unlock(
    where: str, raw: dict[str, Any], game: Mapping[str, Any], c: Collector
) -> tuple[str, int]:
    from apps.content.models import Reward

    block = raw.get("unlock")
    if not isinstance(block, dict):
        c.add(where, "missing unlock = { kind = ..., n = ... }")
        return "", 0
    if set(block) != {"kind", "n"}:
        c.add(where, "unlock has exactly two keys: kind and n")
    kind = block.get("kind")
    n = block.get("n")
    if kind not in Reward.UNLOCKS:
        c.add(where, f"unlock.kind must be one of {', '.join(Reward.UNLOCKS)}, got {kind!r}")
        kind = ""
    if not isinstance(n, int) or isinstance(n, bool) or n < 1:
        c.add(where, f"unlock.n must be a whole number from 1, got {n!r}")
        return str(kind or ""), 0
    season_days = game["season"]["days"]
    levels = len(game["levels"]["xp_thresholds"])
    if kind in SEASON_BOUND and n > season_days:
        c.add(where, f"unlock {kind} {n} is more than the {season_days} days of the season")
    if kind == "level" and n > levels:
        c.add(where, f"unlock level {n} is above the last level ({levels})")
    if kind == "level" and n == 1:
        c.add(where, "unlock level 1 is no condition - every child starts at level 1")
    return str(kind or ""), n


def _entries(where: str, data: dict[str, Any], key: str, c: Collector) -> list[dict[str, Any]]:
    raw = data.get(key, [])
    if not isinstance(raw, list) or any(not isinstance(entry, dict) for entry in raw):
        c.add(where, f"[[{key}]] must be a list of tables")
        return []
    return raw


def read_rewards(path: Path, game: Mapping[str, Any]) -> ParsedRewards:
    """Read and validate ``path``. Raises ContentError with every problem found."""
    from apps.content.loading import ContentError
    from apps.content.models import Reward

    c = Collector()
    parsed = ParsedRewards()
    if not path.is_file():
        raise ContentError([f"{path}: file with the rewards is missing"])
    try:
        with path.open("rb") as handle:
            data = tomllib.load(handle)
    except tomllib.TOMLDecodeError as error:
        raise ContentError([f"{path}: not valid TOML: {error}"]) from error

    for stray in sorted(set(data) - set(KEYS)):
        c.add(
            path,
            f"unknown section {stray} "
            "(only [[hero]], [[item]], [[sticker]], [[figure]], [[default]])",
        )

    seen: dict[str, str] = {}
    for kind in ("hero", "item", "sticker"):
        for position, raw in enumerate(_entries(str(path), data, kind, c), start=1):
            content_id = str(raw.get("id", "") or "").strip()
            where = f"{path} [[{kind}]] {content_id or position}"
            if not ID.match(content_id) or len(content_id) > 40:
                c.add(where, "id must be lowercase letters, digits and dashes, up to 40")
            elif content_id in seen:
                c.add(where, f"id {content_id} is already used by a {seen[content_id]}")
            seen.setdefault(content_id, kind)
            allowed = KEYS[kind]
            raw_slot = str(raw.get("slot", "")).strip()
            if kind == "item" and raw_slot in FIGURE_SLOTS:
                allowed = FIGURE_ITEM_KEYS
            for stray in sorted(set(raw) - allowed):
                if allowed is FIGURE_ITEM_KEYS and stray == "art":
                    c.add(where, f"the {raw_slot} has no art of its own - one [[figure]] per hero")
                elif kind == "hero" and stray == "unlock":
                    c.add(where, "a hero has no unlock - every hero is open from the first day")
                else:
                    c.add(where, f"unknown key {stray}")

            name = _text(where, raw, "name", c, required=True)
            if kind == "hero":
                parsed.heroes.append(
                    ParsedHero(content_id, name, position, _art(where, raw, kind, "", c))
                )
                continue

            slot = ""
            if kind == "item":
                slot = str(raw.get("slot", "") or "").strip()
                if slot not in Reward.SLOTS:
                    c.add(where, f"slot must be one of {', '.join(Reward.SLOTS)}, got {slot!r}")
            description = (
                _text(where, raw, "description", c, required=False) if kind == "sticker" else ""
            )
            unlock_kind, unlock_n = _unlock(where, raw, game, c)
            parsed.rewards.append(
                ParsedReward(
                    content_id=content_id,
                    kind=kind,
                    slot=slot,
                    name=name,
                    description=description,
                    unlock_kind=unlock_kind,
                    unlock_n=unlock_n,
                    position=position,
                    art=(
                        ParsedArt() if has_figures(kind, slot) else _art(where, raw, kind, slot, c)
                    ),
                )
            )

    _figures(path, data, parsed, seen, c)
    _defaults(path, data, parsed, seen, c)

    if not parsed.heroes:
        c.add(path, "at least one [[hero]] is required")

    if c.problems:
        raise ContentError(c.problems)
    return parsed


def _figures(
    path: Path, data: dict[str, Any], parsed: ParsedRewards, seen: dict[str, str], c: Collector
) -> None:
    """Every kit and accessory has exactly one figure for every hero; nothing else has any."""
    heroes = [hero.content_id for hero in parsed.heroes]
    items = {r.content_id: r for r in parsed.rewards if r.kind == "item"}
    pairs: set[tuple[str, str]] = set()
    for position, raw in enumerate(_entries(str(path), data, "figure", c), start=1):
        content_id = str(raw.get("id", "") or "").strip()
        where = f"{path} [[figure]] {content_id or position}"
        if not ID.match(content_id) or len(content_id) > 40:
            c.add(where, "id must be lowercase letters, digits and dashes, up to 40")
        elif content_id in seen:
            c.add(where, f"id {content_id} is already used by a {seen[content_id]}")
        seen.setdefault(content_id, "figure")
        for stray in sorted(set(raw) - KEYS["figure"]):
            c.add(where, f"unknown key {stray}")
        item = str(raw.get("item", "") or "").strip()
        hero = str(raw.get("hero", "") or "").strip()
        slot = ""
        if item not in items:
            c.add(where, f"item {item!r} is not an item of the catalogue")
        elif items[item].slot not in FIGURE_SLOTS:
            c.add(where, f"{item} is not a kit or an accessory - only those have figures")
        else:
            slot = items[item].slot
        if hero not in heroes:
            c.add(where, f"hero {hero!r} is not a hero of the catalogue")
        if (item, hero) in pairs:
            c.add(where, f"a second figure of {item} for {hero}")
        pairs.add((item, hero))
        parsed.figures.append(
            ParsedFigure(content_id, item, hero, _art(where, raw, "figure", slot, c))
        )
    for item in (r for r in items.values() if r.slot in FIGURE_SLOTS):
        for hero in heroes:
            if (item.content_id, hero) not in pairs:
                c.add(path, f"{item.slot} {item.content_id} has no [[figure]] for {hero}")


def _defaults(
    path: Path, data: dict[str, Any], parsed: ParsedRewards, seen: dict[str, str], c: Collector
) -> None:
    taken: set[str] = set()
    for position, raw in enumerate(_entries(str(path), data, "default", c), start=1):
        content_id = str(raw.get("id", "") or "").strip()
        where = f"{path} [[default]] {content_id or position}"
        if not ID.match(content_id) or len(content_id) > 40:
            c.add(where, "id must be lowercase letters, digits and dashes, up to 40")
        elif content_id in seen:
            c.add(where, f"id {content_id} is already used by a {seen[content_id]}")
        seen.setdefault(content_id, "default")
        for stray in sorted(set(raw) - KEYS["default"]):
            if stray == "unlock":
                c.add(where, "a default has no unlock - it is there from the start")
            else:
                c.add(where, f"unknown key {stray}")
        slot = str(raw.get("slot", "") or "").strip()
        if slot not in DEFAULT_SLOTS:
            c.add(where, f"slot must be one of {', '.join(DEFAULT_SLOTS)}, got {slot!r}")
        elif slot in taken:
            c.add(where, f"a second default for {slot}")
        taken.add(slot)
        name = _text(where, raw, "name", c, required=True)
        parsed.defaults.append(
            ParsedDefault(content_id, slot, name, _art(where, raw, "default", slot, c))
        )


@dataclass
class RewardWarnings:
    """What --check reports without failing: CI has no pictures and no videos."""

    clips_without_videos: list[str] = field(default_factory=list)
    missing_art: list[str] = field(default_factory=list)
    unchecked_art: list[str] = field(default_factory=list)


def warnings_for(parsed: ParsedRewards, any_video: bool) -> RewardWarnings:
    from apps.content import art

    found = RewardWarnings()
    if not any_video:
        found.clips_without_videos = [
            reward.content_id for reward in parsed.rewards if reward.unlock_kind == "clips"
        ]
    for content_id, picture in parsed.all_art():
        digest = art.file_hash(picture.art)
        if digest is None:
            found.missing_art.append(content_id)
        elif not (picture.art_checked_by and picture.art_checked_on and picture.art_hash == digest):
            found.unchecked_art.append(content_id)
    return found
