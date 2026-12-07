"""Filters for the data page, which shows the download's own values in words."""

from __future__ import annotations

import datetime as dt

from django import template

register = template.Library()


@register.filter
def moment(value: str | None) -> str:
    """`2026-12-07T10:53:56+02:00` (as in the download) -> `07.12.2026 10:53`."""
    if not value:
        return "-"
    try:
        parsed = dt.datetime.fromisoformat(value)
    except ValueError:
        return value
    return parsed.strftime("%d.%m.%Y %H:%M")


@register.filter
def day(value: str | None) -> str:
    """`2026-12-07` -> `07.12.2026`."""
    if not value:
        return "-"
    try:
        return dt.date.fromisoformat(value).strftime("%d.%m.%Y")
    except ValueError:
        return value
