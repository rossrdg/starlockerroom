"""What other apps add to the daily cycle - without progress importing them.

apps.locker depends on apps.progress, never the other way (CLAUDE.md). Yet an
action in the daily cycle has to say "new in the locker", and /play/ has to show
the hero on the card. So an app registers an :class:`Extension` here from its
AppConfig.ready(), like the parent's sections in apps.accounts.child_data, and
progress asks the registry without naming the app. Decision: docs/decisions.md,
slice 7.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from apps.accounts.models import Child
from apps.progress.rules import Record


@dataclass(frozen=True)
class News:
    """One thing that became new because of an action."""

    #: The id its extension knows it by - carried to the next page (no spaces).
    ref: str
    #: A short phrase for the message.
    text: str


@dataclass(frozen=True)
class Extension:
    name: str
    #: (history before an action, history after it, the date, available_from)
    #: -> what is new because of it.
    news: Callable[[Sequence[Record], Sequence[Record], dt.date, Mapping[int, dt.date]], list[News]]
    #: The top of the card on /play/ (the hero), and its context.
    play_template: str
    play_context: Callable[[Child, dt.datetime], Mapping[str, Any]]
    #: The first line of the last panel on /play/, with the same context.
    line_template: str
    #: The window with the rewards: the refs of the news -> what it shows of them.
    reward_template: str
    reward_context: Callable[[Child, dt.datetime, Sequence[str]], Mapping[str, Any]]
    #: A line in the panel with "Истории" and "Правила" on /play/ (slice 9:
    #: "Футболни игри"), and its context. Empty: no line.
    shelf_template: str = ""
    shelf_context: Callable[[Child, dt.datetime], Mapping[str, Any]] | None = None


_extensions: dict[str, Extension] = {}


def register(extension: Extension) -> None:
    """Called from AppConfig.ready(). Registering a name twice replaces it."""
    _extensions[extension.name] = extension


def extensions() -> list[Extension]:
    return [_extensions[name] for name in sorted(_extensions)]


def news(
    before: Sequence[Record],
    after: Sequence[Record],
    on: dt.date,
    available_from: Mapping[int, dt.date],
) -> list[News]:
    found: list[News] = []
    for extension in extensions():
        found.extend(extension.news(before, after, on, available_from))
    return found
