"""The locker on the parent's pages: the dashboard, the data page, the download.

Registered with apps.accounts.child_data from LockerConfig.ready(). The parent
sees, and does not change, what the child chose: the locker is the child's.
The download has what is kept (the choices) and, marked as computed, what is
unlocked at the moment of the download (decisions.md, slice 7).
"""

from __future__ import annotations

import datetime as dt
from typing import Any

from apps.accounts.child_data import Section
from apps.accounts.models import Child
from apps.content.models import Reward
from apps.locker import games, services
from apps.locker.models import Locker

CHOICES = ("hero", *services.SLOTS)


def summary(child: Child, now: dt.datetime) -> dict[str, Any]:
    state = services.standing(child, now)
    stickers, stickers_total = state.count(Reward.STICKER)
    items, items_total = state.count(Reward.ITEM)
    return {
        "hero": state.hero,
        "stickers": stickers,
        "stickers_total": stickers_total,
        "items": items,
        "items_total": items_total,
        **games.summary(child, now),
    }


def _named(entries: dict[str, Any], content_id: str) -> dict[str, str] | None:
    if not content_id:
        return None
    entry = entries.get(content_id)
    return {"id": content_id, "name": entry.name if entry is not None else ""}


def export(child: Child, now: dt.datetime) -> dict[str, Any]:
    from apps.content.models import Hero

    state = services.standing(child, now)
    choice = Locker.objects.filter(child=child).first()
    heroes = {hero.content_id: hero for hero in Hero.objects.all()}
    rewards = {reward.content_id: reward for reward in state.rewards}
    chosen = {
        name: _named(heroes if name == "hero" else rewards, getattr(choice, name, ""))
        for name in CHOICES
    }

    def unlocked(kind: str) -> list[dict[str, str]]:
        return [
            {"id": r.content_id, "name": r.name}
            for r in state.of_kind(kind)
            if r.content_id in state.unlocked
        ]

    return {
        "chosen": chosen,
        "computed": {
            "note": "Изчислено от действията в момента на изтеглянето; не се пази отделно.",
            "stickers": unlocked(Reward.STICKER),
            "items": unlocked(Reward.ITEM),
        },
    }


SECTION = Section(
    name="locker",
    summary=summary,
    summary_template="locker/parent_summary.html",
    export=export,
    export_template="locker/parent_data.html",
    not_exported={
        "locker.Locker.child": "Файлът е подреден по деца: съблекалнята е под своето дете.",
    },
    position=20,
)
