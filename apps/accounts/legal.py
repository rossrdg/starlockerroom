"""The texts a parent agrees to: data/legal/consent.toml and privacy-policy.toml.

Each file carries a version and a status. Only "approved" texts open
registration in production; "approved" is written by the owner, after a lawyer
- never by Claude. The consent record stores the version and a hash of the
exact text the parent saw.
"""

from __future__ import annotations

import hashlib
import tomllib
from dataclasses import dataclass
from functools import cache
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

STATUSES = frozenset({"draft", "approved"})


@dataclass(frozen=True)
class Policy:
    version: str
    status: str
    title: str
    body: str

    @property
    def sha256(self) -> str:
        return text_hash(self.body)


@dataclass(frozen=True)
class Consent:
    version: str
    status: str
    age_label: str
    processing_label: str

    def label_hash(self, kind: str) -> str:
        label = self.age_label if kind == "age_10_14" else self.processing_label
        return text_hash(label)


@dataclass(frozen=True)
class LegalTexts:
    policy: Policy
    consent: Consent

    @property
    def approved(self) -> bool:
        return self.policy.status == "approved" and self.consent.status == "approved"


def text_hash(text: str) -> str:
    """SHA-256 of the text with runs of whitespace collapsed, like reviewed_hash."""
    normalized = " ".join(text.split())
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def _read(path: Path) -> dict:
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as error:
        raise ImproperlyConfigured(f"Missing legal text {path}.") from error


def _field(data: dict, name: str, path: Path) -> str:
    value = data.get(name)
    if not isinstance(value, str) or not value.strip():
        raise ImproperlyConfigured(f"{path.name}: '{name}' must be a non-empty string.")
    return value.strip()


def _status(data: dict, path: Path) -> str:
    status = _field(data, "status", path)
    if status not in STATUSES:
        raise ImproperlyConfigured(
            f"{path.name}: status must be draft or approved, got {status!r}."
        )
    return status


def load(directory: Path) -> LegalTexts:
    policy_path = directory / "privacy-policy.toml"
    consent_path = directory / "consent.toml"
    policy_data = _read(policy_path)
    consent_data = _read(consent_path)
    return LegalTexts(
        policy=Policy(
            version=_field(policy_data, "version", policy_path),
            status=_status(policy_data, policy_path),
            title=_field(policy_data, "title", policy_path),
            body=_field(policy_data, "body", policy_path),
        ),
        consent=Consent(
            version=_field(consent_data, "version", consent_path),
            status=_status(consent_data, consent_path),
            age_label=_field(consent_data, "age_label", consent_path),
            processing_label=_field(consent_data, "processing_label", consent_path),
        ),
    )


@cache
def _cached(directory: str) -> LegalTexts:
    return load(Path(directory))


def texts() -> LegalTexts:
    return _cached(str(settings.LEGAL_DIR))


def registration_open() -> bool:
    """Drafts may only be agreed to while developing, never by a real parent."""
    return settings.SERVE_DRAFT_LEGAL_TEXTS or texts().approved
