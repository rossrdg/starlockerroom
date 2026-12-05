"""Slice 4b, behaviour 48: every field of the child is listed in data-inventory.md.

The rule in CLAUDE.md ("a new field with personal data = a row in the
inventory") was paper only. For the child it is now a test: the section
"Дете" names each field as `accounts.Child.<field>`, and the model has no other.
"""

from __future__ import annotations

import re
from pathlib import Path

from apps.accounts.models import Child

INVENTORY = Path(__file__).resolve().parent.parent / "docs" / "data-inventory.md"


def _section(title: str) -> str:
    text = INVENTORY.read_text(encoding="utf-8")
    start = text.index(f"## {title}")
    end = text.find("\n## ", start + 1)
    return text[start : end if end != -1 else None]


def test_every_field_of_the_child_has_a_row_in_the_inventory() -> None:
    listed = set(re.findall(r"`accounts\.Child\.(\w+)`", _section("Дете")))
    fields = {field.name for field in Child._meta.concrete_fields} - {"id"}
    assert listed == fields
