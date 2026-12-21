"""Football games (slice 9): which ones a child sees, which are open, the frame.

A game opens like a sticker: when the child has started its day (the ``days``
condition of apps.locker.rules), computed from the history every time and
never stored. A game gives nothing - no XP, no points, no stats - and nothing
it does is sent or kept (decisions.md, "Футболни игри").

The game runs in an ``<iframe sandbox="allow-scripts">`` without
``allow-same-origin``: it gets an origin of its own, so it cannot read the
child's cookie or the page around it. The frame is served by the app, not from
static/, so that a game is only ever served under the CSP below and only to a
child who has it open.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Any

from apps.accounts.models import Child
from apps.content.models import Game
from apps.content.services import games_for_child
from apps.locker import rules, services
from apps.locker.rules import Condition, Unlock

#: The game's own document: scripts and styles from the file itself, pictures
#: and fonts only as data: or blob:, no connection of any kind, framed only by
#: this app. ``sandbox`` makes the browser treat the document as sandboxed even
#: when the frame address is opened on its own.
FRAME_CSP = (
    "sandbox allow-scripts; "
    "default-src 'none'; "
    "script-src 'unsafe-inline'; "
    "style-src 'unsafe-inline'; "
    "img-src data: blob:; "
    "font-src data:; "
    "media-src data: blob:; "
    "connect-src 'none'; "
    "form-action 'none'; "
    "base-uri 'none'; "
    "frame-ancestors 'self'"
)

#: The page around the game: its own styles and the frame, nothing else.
PAGE_CSP = (
    "default-src 'none'; "
    "style-src 'unsafe-inline'; "
    "frame-src 'self'; "
    "form-action 'none'; "
    "base-uri 'none'; "
    "frame-ancestors 'none'"
)


def unlock_of(game: Game) -> Unlock:
    return Unlock(Condition.DAYS, game.day)


@dataclass(frozen=True)
class GameEntry:
    game: Game
    unlocked: bool


@dataclass(frozen=True)
class GameShelf:
    entries: list[GameEntry]

    @property
    def total(self) -> int:
        return len(self.entries)

    @property
    def opened(self) -> int:
        return sum(1 for entry in self.entries if entry.unlocked)


def shelf(child: Child, now: dt.datetime) -> GameShelf:
    """Every game the child may see, in the order of their days; the reached ones open."""
    counts = services.tally_for(child, now)
    return GameShelf(
        [GameEntry(game, rules.is_unlocked(unlock_of(game), counts)) for game in games_for_child()]
    )


def open_game(child: Child, now: dt.datetime, content_id: str) -> Game | None:
    """The game, if it exists, may be shown and is open for this child; else None.

    A locked game is None like one that does not exist: the address tells nothing.
    """
    return next(
        (
            e.game
            for e in shelf(child, now).entries
            if e.unlocked and e.game.content_id == content_id
        ),
        None,
    )


def line_context(child: Child, now: dt.datetime) -> dict[str, Any]:
    """The line "Футболни игри · N от M" on /play/, under the rules."""
    found = shelf(child, now)
    return {"opened": found.opened, "total": found.total}


def summary(child: Child, now: dt.datetime) -> dict[str, int]:
    """For the parent's dashboard: how many are open."""
    found = shelf(child, now)
    return {"games": found.opened, "games_total": found.total}
