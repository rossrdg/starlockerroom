"""What other apps keep about a child, for the parent's pages - without importing them.

accounts does not import the game (CLAUDE.md: the dependencies point the other
way). The parent's dashboard and the data page still have to show the
progress, and the download has to contain it. So each app that keeps data
about a child registers a :class:`Section` here from its AppConfig.ready(),
the way models register with the admin; accounts asks the registry and never
names the app. Decision: docs/decisions.md, slice 6.

A section knows its own data: what the dashboard shows, what goes into the
download, and which of its fields deliberately stay out of the download, with
the reason (a test holds every field of docs/data-inventory.md to that).
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from apps.accounts.models import Child


@dataclass(frozen=True)
class Section:
    #: Key of the section in the download, under each child ("progress").
    name: str
    #: Context for ``summary_template`` on the dashboard.
    summary: Callable[[Child, dt.datetime], Mapping[str, Any]]
    summary_template: str
    #: The section of the download: plain JSON values only.
    export: Callable[[Child, dt.datetime], Mapping[str, Any]]
    #: Shows ``export``'s output in words on the data page.
    export_template: str
    #: "app.Model.field" -> why it is not in the download.
    not_exported: Mapping[str, str] = field(default_factory=dict)
    #: Order on the dashboard and the data page, smaller first; ties by name.
    position: int = 100


_sections: dict[str, Section] = {}


def register(section: Section) -> None:
    """Called from AppConfig.ready(). Registering a name twice replaces it."""
    _sections[section.name] = section


def sections() -> list[Section]:
    return sorted(_sections.values(), key=lambda section: (section.position, section.name))
