"""Slice 4b, behaviours 8-10: the words of the nicknames."""

from __future__ import annotations

from pathlib import Path

import pytest
from django.core.management import call_command
from django.core.management.base import SystemCheckError

from apps.accounts import nicknames

GOOD = """
adjectives = [["Смел", "Смела", "Смело"]]
[nouns]
masculine = ["Сокол"]
feminine = ["Лисица"]
neuter = ["Слънце"]
"""


def write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "nicknames.toml"
    path.write_text(text, encoding="utf-8")
    return path


def test_the_repository_word_list_is_valid_and_large_enough() -> None:
    words = nicknames.load(Path("data/nicknames.toml"))
    assert len(words.adjectives) >= 30
    assert sum(len(nouns) for nouns in words.nouns.values()) >= 30
    assert words.combinations > 100_000


def test_every_adjective_has_three_forms_and_every_noun_a_gender() -> None:
    words = nicknames.load(Path("data/nicknames.toml"))
    assert all(len(forms) == 3 for forms in words.adjectives)
    assert set(words.nouns) == set(nicknames.GENDERS)


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        (GOOD.replace('"Сокол"', '"Сокол", "Сокол"'), "appears more than once"),
        (GOOD.replace('"Лисица"', '"Смела"'), "appears more than once"),
        (GOOD.replace('"Сокол"', '"Сокол\U0001f985"'), "Cyrillic letters only"),
        (GOOD.replace('"Сокол"', '"Соколоооооооо"'), "longer than 12"),
        (GOOD.replace('"Сокол"', '"сокол"'), "capital first"),
        (GOOD.replace('"Сокол"', '"Sokol"'), "Cyrillic letters only"),
        (GOOD.replace('"Сокол"', '"Сокол 7"'), "Cyrillic letters only"),
        (GOOD.replace('"Сокол"', "7"), "is not a string"),
        (GOOD.replace('["Смел", "Смела", "Смело"]', '["Смел", "Смела"]'), "exactly three forms"),
        (GOOD.replace("masculine", "male"), "unknown gender"),
        (GOOD.replace('masculine = ["Сокол"]', 'masculine = "Сокол"'), "must be a list"),
        ("adjectives = []\n[nouns]\nmasculine = []\n", "non-empty list"),
        (
            'adjectives = [["Смел", "Смела", "Смело"]]\n[nouns]\nmasculine = []\n',
            "at least one noun",
        ),
        ('adjectives = [["Смел", "Смела", "Смело"]]\nnouns = 1\n', "a table"),
        ("not = = toml", "not valid TOML"),
    ],
)
def test_a_broken_word_list_is_refused_with_the_reason(
    tmp_path: Path, text: str, problem: str
) -> None:
    with pytest.raises(nicknames.NicknameError) as error:
        nicknames.load(write(tmp_path, text))
    assert any(problem in reason for reason in error.value.problems), error.value.problems


def test_a_missing_word_list_is_refused(tmp_path: Path) -> None:
    with pytest.raises(nicknames.NicknameError, match="missing"):
        nicknames.load(tmp_path / "nope.toml")


def test_manage_py_check_fails_on_a_broken_word_list(tmp_path: Path, settings) -> None:
    settings.NICKNAMES_PATH = write(tmp_path, GOOD.replace('"Сокол"', '"Сокол", "Сокол"'))
    with pytest.raises(SystemCheckError, match="appears more than once"):
        call_command("check")


def test_generate_agrees_in_gender_and_uses_only_the_words(tmp_path: Path) -> None:
    words = nicknames.load(write(tmp_path, GOOD))
    allowed = {"Смел Сокол", "Смела Лисица", "Смело Слънце"}
    for _ in range(200):
        adjective, noun, number = nicknames.generate(source=words).split(" ")
        assert f"{adjective} {noun}" in allowed
        assert 10 <= int(number) <= 99


def test_generate_gives_up_instead_of_looping_for_ever(tmp_path: Path) -> None:
    words = nicknames.load(
        write(
            tmp_path, 'adjectives = [["Смел", "Смела", "Смело"]]\n[nouns]\nmasculine = ["Сокол"]\n'
        )
    )
    every = {f"Смел Сокол {number}" for number in nicknames.NUMBER_RANGE}
    with pytest.raises(nicknames.NicknameError, match="too short"):
        nicknames.generate(every, source=words)
