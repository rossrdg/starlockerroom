"""Generated nicknames for children: adjective + noun + number, "Смел Сокол 47".

The words come only from data/nicknames.toml, so no name typed by a person can
ever end up in a nickname. The adjective agrees with the grammatical gender of
the noun. Randomness comes from `secrets`, not `random`.
"""

from __future__ import annotations

import re
import secrets
import tomllib
from collections.abc import Collection
from dataclasses import dataclass
from functools import cache
from pathlib import Path

from django.conf import settings

GENDERS = ("masculine", "feminine", "neuter")
MAX_WORD_LENGTH = 12
NUMBER_RANGE = range(10, 100)
#: Cyrillic letters only, capital first. Also keeps out emoji, digits and spaces.
_WORD = re.compile(r"[А-Я][а-я]*")


class NicknameError(Exception):
    def __init__(self, problems: list[str]) -> None:
        super().__init__("; ".join(problems))
        self.problems = problems


@dataclass(frozen=True)
class Words:
    #: One (masculine, feminine, neuter) triple per adjective.
    adjectives: tuple[tuple[str, str, str], ...]
    #: Nouns per gender, keyed by the names in GENDERS.
    nouns: dict[str, tuple[str, ...]]

    @property
    def combinations(self) -> int:
        nouns = sum(len(words) for words in self.nouns.values())
        return len(self.adjectives) * nouns * len(NUMBER_RANGE)


def _check_word(word: object, where: str, problems: list[str]) -> str | None:
    if not isinstance(word, str):
        problems.append(f"{where}: {word!r} is not a string")
        return None
    if len(word) > MAX_WORD_LENGTH:
        problems.append(f"{where}: {word!r} is longer than {MAX_WORD_LENGTH} characters")
    if not _WORD.fullmatch(word):
        problems.append(f"{where}: {word!r} must be Cyrillic letters only, with a capital first")
    return word


def parse(data: dict) -> Words:
    """Validates the parsed file; every problem is reported, not just the first."""
    problems: list[str] = []
    seen: set[str] = set()

    def unique(word: str | None, where: str) -> None:
        if word is None:
            return
        if word in seen:
            problems.append(f"{where}: {word!r} appears more than once")
        seen.add(word)

    adjectives: list[tuple[str, str, str]] = []
    raw_adjectives = data.get("adjectives")
    if not isinstance(raw_adjectives, list) or not raw_adjectives:
        problems.append("adjectives: a non-empty list is required")
        raw_adjectives = []
    for position, forms in enumerate(raw_adjectives, start=1):
        where = f"adjectives[{position}]"
        if not isinstance(forms, list) or len(forms) != len(GENDERS):
            problems.append(f"{where}: needs exactly three forms - masculine, feminine, neuter")
            continue
        checked = [_check_word(form, where, problems) for form in forms]
        for form in checked:
            unique(form, where)
        if all(isinstance(form, str) for form in checked):
            adjectives.append((checked[0], checked[1], checked[2]))  # type: ignore[arg-type]

    nouns: dict[str, tuple[str, ...]] = {}
    raw_nouns = data.get("nouns")
    if not isinstance(raw_nouns, dict):
        problems.append("nouns: a table with masculine, feminine and neuter is required")
        raw_nouns = {}
    for unknown in sorted(set(raw_nouns) - set(GENDERS)):
        problems.append(f"nouns.{unknown}: unknown gender, use one of {', '.join(GENDERS)}")
    for gender in GENDERS:
        words = raw_nouns.get(gender, [])
        if not isinstance(words, list):
            problems.append(f"nouns.{gender}: must be a list")
            continue
        checked = [_check_word(word, f"nouns.{gender}", problems) for word in words]
        for word in checked:
            unique(word, f"nouns.{gender}")
        nouns[gender] = tuple(word for word in checked if word is not None)
    if raw_nouns and not any(nouns.values()):
        problems.append("nouns: at least one noun is required")

    if problems:
        raise NicknameError(problems)
    return Words(adjectives=tuple(adjectives), nouns=nouns)


def load(path: Path) -> Words:
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as error:
        raise NicknameError([f"{path.name}: file is missing"]) from error
    except tomllib.TOMLDecodeError as error:
        raise NicknameError([f"{path.name}: not valid TOML ({error})"]) from error
    return parse(data)


@cache
def _cached(path: str) -> Words:
    return load(Path(path))


def words() -> Words:
    return _cached(str(settings.NICKNAMES_PATH))


def generate(taken: Collection[str] = (), source: Words | None = None) -> str:
    """A fresh nickname that is not in `taken` (the other children of the parent)."""
    source = source or words()
    pairs = [
        (adjective[GENDERS.index(gender)], noun)
        for adjective in source.adjectives
        for gender, nouns in source.nouns.items()
        for noun in nouns
    ]
    # With ~140 000 combinations and at most a few taken, this ends at once;
    # the bound only keeps a broken word list from looping for ever.
    for _ in range(1000):
        adjective, noun = secrets.choice(pairs)
        number = NUMBER_RANGE[secrets.randbelow(len(NUMBER_RANGE))]
        nickname = f"{adjective} {noun} {number}"
        if nickname not in taken:
            return nickname
    raise NicknameError(["no free nickname found - the word list is too short"])
