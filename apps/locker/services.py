"""The locker against the database: the catalogue, the child's choices, what to show.

What is unlocked comes from apps.locker.rules over the child's history from
apps.progress - never from the client and never from a stored list. A choice
is saved only if the item exists, sits in that slot and is unlocked right now.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from django.conf import settings
from django.templatetags.static import static
from django.utils.translation import gettext as _

from apps.accounts.models import Child
from apps.content.models import DefaultLayer, Figure, Hero, Reward
from apps.locker import rules
from apps.locker.models import Locker
from apps.locker.rules import Condition, Tally, Unlock
from apps.progress import services as progress
from apps.progress.extensions import News
from apps.progress.rules import Record

SLOTS = tuple(Reward.SLOTS)


def unlock_of(reward: Reward) -> Unlock:
    return Unlock(Condition(reward.unlock_kind), reward.unlock_n)


def catalogue() -> list[Reward]:
    return list(Reward.objects.order_by("kind", "position"))


def _pairs(rewards: Sequence[Reward]) -> list[tuple[str, Unlock]]:
    return [(reward.content_id, unlock_of(reward)) for reward in rewards]


def tally_of(records: Sequence[Record], on: dt.date, available: Mapping[int, dt.date]) -> Tally:
    game = settings.GAME
    return rules.tally(
        records,
        on,
        available,
        game["season"]["days"],
        game["streak"]["missed_days_allowed"],
        game["levels"]["xp_thresholds"],
    )


def tally_for(child: Child, now: dt.datetime) -> Tally:
    return tally_of(progress.history(child), progress.game_date(now), progress.available_from())


# --- News after an action (registered with apps.progress.extensions) --------------


def phrase(reward: Reward) -> str:
    if reward.kind == Reward.STICKER:
        return _("стикер „%(name)s“") % {"name": reward.name}
    return _("предмет „%(name)s“") % {"name": reward.name}


def news(
    before: Sequence[Record],
    after: Sequence[Record],
    on: dt.date,
    available: Mapping[int, dt.date],
) -> list[News]:
    rewards = catalogue()
    new = set(
        rules.newly_unlocked(
            _pairs(rewards), tally_of(before, on, available), tally_of(after, on, available)
        )
    )
    return [News(r.content_id, phrase(r)) for r in rewards if r.content_id in new]


# --- Pictures ---------------------------------------------------------------------


@dataclass(frozen=True)
class Picture:
    name: str
    #: None: a tile with the name instead of a picture.
    url: str | None
    #: Shown while not checked - only ever with DEBUG on.
    unchecked: bool = False


def picture(entry: Hero | Reward | Figure | DefaultLayer) -> Picture:
    """The picture of a hero or a reward, if it may be shown.

    No file: a tile. A file not checked (or changed since the check): a tile in
    production, the picture with a note when unverified content is served.
    """
    if not entry.art_present:
        return Picture(entry.name, None)
    if entry.art_is_checked:
        return Picture(entry.name, static(entry.art))
    if settings.SERVE_UNVERIFIED_CONTENT:
        return Picture(entry.name, static(entry.art), unchecked=True)
    return Picture(entry.name, None)


# --- The child's choices ----------------------------------------------------------


class Outcome(StrEnum):
    SAVED = "saved"
    LOCKED = "locked"  # a real item of that slot, not unlocked yet
    INVALID = "invalid"  # unknown id, wrong slot, unknown slot: a forged form


def _save(child: Child, field: str, value: str) -> None:
    locker, _created = Locker.objects.get_or_create(child=child)
    Locker.objects.filter(pk=locker.pk).update(**{field: value})


def offered_heroes() -> list[Hero]:
    """The heroes a child may choose: only those whose picture can be shown.

    The child chooses by the picture alone - a hero's name is never shown to a
    child (decisions.md, slice 7 - two heroes). So a hero without a picture
    that may be shown here is not offered: there would be nothing to choose by.
    """
    return [hero for hero in Hero.objects.order_by("position") if picture(hero).url]


def choose_hero(child: Child, hero_id: str) -> Outcome:
    if hero_id not in {hero.content_id for hero in offered_heroes()}:
        return Outcome.INVALID
    _save(child, "hero", hero_id)
    return Outcome.SAVED


def wear(child: Child, slot: str, item_id: str, now: dt.datetime) -> Outcome:
    """Put an item into a slot; an empty ``item_id`` empties the slot."""
    if slot not in SLOTS:
        return Outcome.INVALID
    if item_id == "":
        _save(child, slot, "")
        return Outcome.SAVED
    item = Reward.objects.filter(content_id=item_id, kind=Reward.ITEM, slot=slot).first()
    if item is None:
        return Outcome.INVALID
    if not rules.is_unlocked(unlock_of(item), tally_for(child, now)):
        return Outcome.LOCKED
    _save(child, slot, item_id)
    return Outcome.SAVED


# --- What the pages show ----------------------------------------------------------


def condition_text(unlock: Unlock, counts: Tally | None = None) -> str:
    label = Reward.UNLOCKS[unlock.condition.value]
    if counts is None:
        return f"{label}: {unlock.n}"
    return _("%(label)s: %(have)s от %(n)s") % {
        "label": label,
        "have": rules.towards(unlock, counts),
        "n": unlock.n,
    }


@dataclass(frozen=True)
class Standing:
    """The locker of one child, as both the child's and the parent's pages need it."""

    counts: Tally
    rewards: list[Reward]
    unlocked: set[str]
    heroes: list[Hero]
    hero: Hero | None
    #: slot -> the item worn there, if it still exists and is still unlocked.
    worn: dict[str, Reward]

    def of_kind(self, kind: str) -> list[Reward]:
        return [reward for reward in self.rewards if reward.kind == kind]

    def count(self, kind: str) -> tuple[int, int]:
        everything = self.of_kind(kind)
        return sum(1 for r in everything if r.content_id in self.unlocked), len(everything)


def standing(child: Child, now: dt.datetime) -> Standing:
    counts = tally_for(child, now)
    rewards = catalogue()
    unlocked = set(rules.unlocked(_pairs(rewards), counts))
    heroes = list(Hero.objects.order_by("position"))
    choice = Locker.objects.filter(child=child).first()
    hero = None
    worn: dict[str, Reward] = {}
    if choice is not None:
        hero = next((h for h in heroes if h.content_id == choice.hero), None)
        by_id = {reward.content_id: reward for reward in rewards}
        for slot in SLOTS:
            item = by_id.get(getattr(choice, slot))
            if item is not None and item.slot == slot and item.content_id in unlocked:
                worn[slot] = item
    return Standing(counts, rewards, unlocked, heroes, hero, worn)


def figure_of(item: Reward, hero: Hero | None) -> Figure | None:
    """The picture of a kit or an accessory for this hero."""
    if hero is None:
        return None
    return Figure.objects.filter(item=item, hero=hero).first()


def default_for(slot: str) -> DefaultLayer | None:
    return DefaultLayer.objects.filter(slot=slot).first()


def layers(hero: Hero | None, worn: Mapping[str, Reward]) -> list[Picture]:
    """The avatar bottom to top: background, the hero (or the hero in the kit),
    boots, accessory.

    The hero and the kit figures are in socks: the boots are the chosen ones,
    or the default boots while the slot is empty - shown only if their picture
    can be shown, never as a tile (they would be a tile on every avatar).

    A worn kit is the whole figure of the hero in it, in the hero's place. If
    that figure cannot be shown, the hero is shown (if it can be) and the kit
    is a tile with its name. A hero whose picture cannot be shown is left out -
    never a tile with its name. Other items without a picture are tiles.

    An accessory is drawn for each hero: the layer of *this* hero, on top -
    never another hero's (the sleeves differ). No such layer that can be shown:
    a tile with its name, and the rest of the avatar as it is.
    """
    stack: list[Picture] = []
    if "background" in worn:
        stack.append(picture(worn["background"]))
    kit = worn.get("kit")
    dressed = picture(figure) if kit and (figure := figure_of(kit, hero)) else None
    if dressed is not None and dressed.url:
        stack.append(dressed)
    else:
        if hero is not None and picture(hero).url:
            stack.append(picture(hero))
        if kit is not None:
            stack.append(Picture(kit.name, None))
    if "boots" in worn:
        stack.append(picture(worn["boots"]))
    elif (boots := default_for("boots")) is not None and picture(boots).url:
        stack.append(picture(boots))
    if (accessory := worn.get("accessory")) is not None:
        drawn = figure_of(accessory, hero)
        stack.append(picture(drawn) if drawn is not None else Picture(accessory.name, None))
    return stack


def play_context(child: Child, now: dt.datetime) -> dict[str, Any]:
    """The big hero on the card of /play/ and the line about the locker.

    The background is apart from the rest: the hero "breathes", the pitch does not.
    """
    state = standing(child, now)
    have, total = state.count(Reward.STICKER)
    whole = layers(state.hero, state.worn)
    behind = 1 if "background" in state.worn else 0
    return {
        "hero": state.hero,
        "heroes_offered": bool(offered_heroes()),
        "background": whole[:behind],
        "figure": whole[behind:],
        "layers": whole,
        "stickers": have,
        "stickers_total": total,
    }


def reward_context(child: Child, now: dt.datetime, refs: Sequence[str]) -> dict[str, Any]:
    """The new rewards in the window on /play/: the items on the hero, then the stickers.

    Without a hero an item is shown alone - no boots standing on their own.
    """
    state = standing(child, now)
    new = [reward for reward in state.rewards if reward.content_id in refs]
    return {
        "items_new": [
            {
                "item": reward,
                "preview": try_on(state, reward.slot, reward)
                if state.hero is not None
                else [picture(reward)],
            }
            for reward in new
            if reward.kind == Reward.ITEM
        ],
        "stickers": [
            {"sticker": reward, "picture": picture(reward)}
            for reward in new
            if reward.kind == Reward.STICKER
        ],
    }


def empty_choice(slot: str) -> str:
    """The first choice of a slot, the one that takes the item off."""
    return {
        "background": _("Без фон"),
        "kit": _("Без екип"),
        "accessory": _("Без аксесоар"),
    }[slot]


def try_on(state: Standing, slot: str, item: Reward) -> list[Picture]:
    """The avatar as it is, with ``item`` in ``slot`` - what choosing it would show.

    Without a hero there is nothing to dress: the item alone, as a tile or picture.
    """
    if state.hero is None:
        return layers(None, {slot: item})
    return layers(state.hero, {**state.worn, slot: item})


def page(child: Child, now: dt.datetime) -> dict[str, Any]:
    """Everything /play/locker/ shows.

    Every preview is the avatar as it is now with one thing changed - the item
    of that choice, nothing in its place, or another hero - so a choice never
    seems to take off what is worn (decisions.md, the previews).
    """
    state = standing(child, now)
    slots = []
    for slot, label in Reward.SLOTS.items():
        options = []
        for item in state.of_kind(Reward.ITEM):
            if item.slot != slot:
                continue
            is_open = item.content_id in state.unlocked
            options.append(
                {
                    "item": item,
                    "unlocked": is_open,
                    "worn": state.worn.get(slot) == item,
                    "preview": try_on(state, slot, item),
                    "picture": picture(item),
                    "condition": condition_text(unlock_of(item)),
                }
            )
        default = default_for(slot)
        if default is not None:
            # The boots: the first choice is the default boots, not "nothing".
            empty_label = default.name
            without = {k: v for k, v in state.worn.items() if k != slot}
            empty_preview = layers(state.hero, without)
        else:
            # The avatar as it is, without this slot's item. Without a hero
            # there is nothing to show but tiles: the words alone.
            empty_label = empty_choice(slot)
            without = {k: v for k, v in state.worn.items() if k != slot}
            empty_preview = layers(state.hero, without) if state.hero is not None else []
        slots.append(
            {
                "slot": slot,
                "label": label,
                "options": options,
                "empty": slot not in state.worn,
                "empty_label": empty_label,
                "empty_preview": empty_preview,
            }
        )
    album = [
        {
            "sticker": sticker,
            "unlocked": sticker.content_id in state.unlocked,
            "picture": picture(sticker),
            "condition": condition_text(unlock_of(sticker), state.counts),
        }
        for sticker in state.of_kind(Reward.STICKER)
    ]
    # The gallery: open stickers whose picture can be shown, each with the one
    # before and after it (round), so the arrows need no script.
    gallery = [entry for entry in album if entry["unlocked"] and entry["picture"].url]
    for entry in gallery:
        entry["anchor"] = f"sticker-{entry['sticker'].content_id}"
    many = len(gallery) > 1
    for index, entry in enumerate(gallery):
        entry["previous"] = gallery[index - 1]["anchor"] if many else None
        entry["next"] = gallery[(index + 1) % len(gallery)]["anchor"] if many else None
    have, total = state.count(Reward.STICKER)
    return {
        "heroes": [
            {"hero": hero, "picture": picture(hero), "preview": layers(hero, state.worn)}
            for hero in offered_heroes()
        ],
        "hero": state.hero,
        "avatar": layers(state.hero, state.worn),
        "slots": slots,
        "album": album,
        "gallery": gallery,
        "stickers": have,
        "stickers_total": total,
    }
