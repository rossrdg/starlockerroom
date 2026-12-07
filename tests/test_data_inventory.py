"""Every field of the models with personal data is listed in data-inventory.md.

Slice 4b, behaviour 48 (the child); slice 5, behaviour 30 (its progress);
slice 6, behaviour 45 (the parent, the consent and the proof left after deletion);
slice 7, behaviour 43 (the locker).

The rule in CLAUDE.md ("a new field with personal data = a row in the
inventory") was paper only. For the child it is now a test: the section
"Дете" names each field as `accounts.Child.<field>`, and the model has no other.
"""

from __future__ import annotations

import re
from pathlib import Path

from apps.accounts.models import Child, ConsentProof, ConsentRecord, User
from apps.locker.models import Locker
from apps.progress.models import Action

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


def test_every_field_of_the_progress_has_a_row_in_the_inventory() -> None:
    listed = set(re.findall(r"`progress\.Action\.(\w+)`", _section("Прогрес на детето")))
    fields = {field.name for field in Action._meta.concrete_fields} - {"id"}
    assert listed == fields


def test_every_field_of_the_parent_has_a_row_in_the_inventory() -> None:
    listed = set(re.findall(r"`accounts\.User\.(\w+)`", _section("Родител")))
    fields = {field.name for field in User._meta.concrete_fields} - {"id"}
    assert listed == fields


def test_every_field_of_the_consent_has_a_row_in_the_inventory() -> None:
    section = _section("Доказателство за съгласие")
    listed = set(re.findall(r"`accounts\.ConsentRecord\.(\w+)`", section))
    fields = {field.name for field in ConsentRecord._meta.concrete_fields} - {"id"}
    assert listed == fields


def test_every_field_of_the_proof_after_deletion_has_a_row_in_the_inventory() -> None:
    section = _section("След изтриване на акаунта")
    listed = set(re.findall(r"`accounts\.ConsentProof\.(\w+)`", section))
    fields = {field.name for field in ConsentProof._meta.concrete_fields} - {"id"}
    assert listed == fields


def test_every_field_of_the_locker_has_a_row_in_the_inventory() -> None:
    listed = set(re.findall(r"`locker\.Locker\.(\w+)`", _section("Съблекалня")))
    fields = {field.name for field in Locker._meta.concrete_fields} - {"id"}
    assert listed == fields
