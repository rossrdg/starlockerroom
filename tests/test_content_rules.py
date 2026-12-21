"""Slice 8c, behaviours 73-75: the rules of the week as content.

Every test that edits or signs works on a copy of data/content and static/rules,
never on the real files (lesson of chat 8: a test that runs verify_content on
the real folder signs the real file).
"""

from __future__ import annotations

import re
import shutil
import tomllib
from io import StringIO
from pathlib import Path

import pytest
from django.conf import settings
from django.core.management import CommandError, call_command
from PIL import Image

from apps.content.loading import ContentError, read_content, rule_question_days
from apps.content.models import Rule
from apps.content.services import load_content, rules_for_child
from scripts import check_images

pytestmark = pytest.mark.django_db

REAL_CONTENT = Path(settings.CONTENT_DIR)
REAL_STATIC = Path(settings.ART_DIR)
SKILLS = settings.GAME["training"]["skills"]
SEASON = settings.GAME["season"]["days"]
REVIEW_BLOCK = re.compile(r"^\[review\]\n.*\Z", re.M | re.S)
UNSIGNED = '[review]\nreviewed_by = ""\nreviewed_on = ""\nreviewed_hash = ""\n'


@pytest.fixture
def copy(tmp_path: Path, settings) -> Path:
    """A copy of the content and of the rule pictures, every rule unsigned."""
    content = tmp_path / "content"
    shutil.copytree(REAL_CONTENT, content)
    shutil.copytree(REAL_STATIC / "rules", tmp_path / "static" / "rules")
    for path in (content / "rules").glob("rule-*.toml"):
        text = path.read_text(encoding="utf-8")
        path.write_text(REVIEW_BLOCK.sub(UNSIGNED, text, count=1), encoding="utf-8")
    settings.CONTENT_DIR = content
    settings.CONTENT_DAYS_DIR = content / "days"
    settings.ART_DIR = tmp_path / "static"
    return content


def rule_file(content: Path, number: int = 1) -> Path:
    return content / "rules" / f"rule-{number}.toml"


def edit(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text, old
    path.write_text(text.replace(old, new, 1), encoding="utf-8")


def problems_of(content: Path) -> list[str]:
    with pytest.raises(ContentError) as error:
        read_content(content, SKILLS, SEASON)
    return error.value.problems


def a_second_rule(content: Path, *, first: int = 8, last: int = 14) -> Path:
    """Rule 2 made from rule 1, with its days and question days moved."""
    text = rule_file(content).read_text(encoding="utf-8")
    text = text.replace('id = "rule-1"', 'id = "rule-2"').replace("number = 1\n", "number = 2\n", 1)
    text = text.replace("first_day = 1", f"first_day = {first}")
    text = text.replace("last_day = 7", f"last_day = {last}")
    days = sorted(rule_question_days(first, last))
    for old, new in zip((3, 5, 7), [*days, *days[-1:] * 3], strict=False):
        text = text.replace(f"day = {old}\n", f"day = {new}\n", 1)
    path = rule_file(content, 2)
    path.write_text(text, encoding="utf-8")
    return path


# --- 73: loading and checking --------------------------------------------------------


def test_73_the_real_rules_load_and_loading_twice_changes_nothing(copy: Path) -> None:
    first = load_content(copy)
    counts = (Rule.objects.count(), *(Rule.objects.first().questions.count(),))
    second = load_content(copy)
    assert first.rules == second.rules == Rule.objects.count() >= 1
    assert counts == (Rule.objects.count(), Rule.objects.first().questions.count())
    for rule in Rule.objects.all():
        assert {q.day for q in rule.questions.all()} == rule_question_days(
            rule.first_day, rule.last_day
        )
        assert [p.number for p in rule.points.all()] == list(range(1, rule.points.count() + 1))


@pytest.mark.parametrize(
    ("first", "last", "days"),
    [(1, 7, {3, 5, 7}), (8, 14, {10, 12, 14}), (29, 30, {30}), (22, 26, {24, 26}), (5, 5, {5})],
)
def test_73_the_question_days_of_a_week(first: int, last: int, days: set[int]) -> None:
    assert rule_question_days(first, last) == days


def test_73_no_rule_at_all_is_fine(copy: Path) -> None:
    shutil.rmtree(copy / "rules")
    # The games name their rule (slice 9); without the rules they go too.
    (copy / "games.toml").unlink()
    shutil.rmtree(copy / "games")
    assert read_content(copy, SKILLS, SEASON).rules == []


def test_73_a_second_rule_follows_the_first(copy: Path) -> None:
    a_second_rule(copy)
    numbers = [rule.number for rule in read_content(copy, SKILLS, SEASON).rules]
    assert numbers[:2] == [1, 2]
    assert numbers == list(range(1, len(numbers) + 1))


@pytest.mark.parametrize(
    ("first", "last", "named"),
    [
        (9, 15, "must start on day 8"),
        (7, 13, "must start on day 8"),
        (8, 15, "covers 1 to 7 days"),
    ],
)
def test_73_rules_go_in_order_without_gaps(copy: Path, first: int, last: int, named: str) -> None:
    a_second_rule(copy, first=first, last=last)
    assert any(named in problem for problem in problems_of(copy))


def test_73_a_rule_ends_within_the_season(copy: Path) -> None:
    with pytest.raises(ContentError) as error:
        read_content(copy, SKILLS, 5)
    assert any("ends after day 5" in problem for problem in error.value.problems)


def test_73_the_first_rule_starts_on_day_1(copy: Path) -> None:
    path = rule_file(copy)
    path.rename(copy / "rules" / "rule-2.toml")
    edit(copy / "rules" / "rule-2.toml", 'id = "rule-1"', 'id = "rule-2"')
    edit(copy / "rules" / "rule-2.toml", "number = 1\n", "number = 2\n")
    assert any("comes where rule 1 should" in problem for problem in problems_of(copy))


@pytest.mark.parametrize(
    ("old", "new", "named"),
    [
        ('id = "rule-1"', 'id = "rule-one"', "id must be rule-1"),
        ("number = 4\n", "number = 5\n", "point 4 has number 5"),
        ("day = 5\n", "day = 4\n", "the questions must be for days 3, 5, 7"),
        ("day = 5\n", "day = 3\n", "the questions must be for days 3, 5, 7"),
        ('correct = "a"', 'correct = "z"', "which is not one of the options"),
        ('title = "Футболно игрище"', 'title = ""', "rule.title is empty"),
        ("Разделя терена", "Разделя \U0001f600 терена", "contains an emoji"),
        (
            '\n[[question.options]]\nid = "d"\ntext = "Топката е ударила гредата"\n',
            "\n",
            "needs exactly 4 options",
        ),
    ],
)
def test_73_a_broken_rule_is_named(copy: Path, old: str, new: str, named: str) -> None:
    edit(rule_file(copy), old, new)
    assert any(named in problem for problem in problems_of(copy))


def test_73_a_rule_needs_a_source(copy: Path) -> None:
    path = rule_file(copy)
    text = path.read_text(encoding="utf-8")
    text = re.sub(r"^sources = \[.*?\]$", "sources = []", text, count=1, flags=re.M | re.S)
    path.write_text(text, encoding="utf-8")
    assert any("needs at least one source" in problem for problem in problems_of(copy))


def test_73_a_rule_needs_its_legend(copy: Path) -> None:
    path = rule_file(copy)
    text = path.read_text(encoding="utf-8")
    path.write_text(text.replace("[[point]]", "[[spot]]"), encoding="utf-8")
    assert any("[[point]]" in problem for problem in problems_of(copy))


def test_73_the_report_counts_the_rules() -> None:
    out = StringIO()
    call_command("load_content", "--check", stdout=out)
    real = len(list((REAL_CONTENT / "rules").glob("rule-*.toml")))
    assert f"{real} правила" in out.getvalue()


# --- 74: one sign-off for text, legend, questions and picture -------------------------


def sign(copy: Path, number: int = 1) -> None:
    call_command("verify_content", "--rule", str(number), "--by", "Rosen", stdout=StringIO())


def test_74_the_owner_signs_a_rule_whole(copy: Path) -> None:
    load_content(copy)
    assert not Rule.objects.get(number=1).is_verified
    sign(copy)
    rule = Rule.objects.get(number=1)
    assert rule.is_verified
    assert rule.reviewed_by == "Rosen"
    assert 'reviewed_by = "Rosen"' in rule_file(copy).read_text(encoding="utf-8")


@pytest.mark.parametrize(
    "change",
    [
        ("text", "Разделя терена на две равни половини.", "Разделя терена на две половини."),
        ("text", "Кога топката е гол?", "Кога има гол?"),
        ("text", 'text = "Топката е ударила гредата"', 'text = "Топката е ударила напречната"'),
        ("text", 'correct = "a"', 'correct = "b"'),
        ("image", None, None),
    ],
)
def test_74_any_change_unverifies_the_rule(copy: Path, change) -> None:
    load_content(copy)
    sign(copy)
    kind, old, new = change
    if kind == "text":
        edit(rule_file(copy), old, new)
    else:
        picture = Path(settings.ART_DIR) / "rules" / "rule-1.webp"
        with Image.open(picture) as image:
            image.convert("RGBA").transpose(Image.Transpose.FLIP_LEFT_RIGHT).save(
                picture, "WEBP", quality=80
            )
    load_content(copy)
    assert not Rule.objects.get(number=1).is_verified


def test_74_a_rule_without_its_picture_cannot_be_signed(copy: Path) -> None:
    (Path(settings.ART_DIR) / "rules" / "rule-1.webp").unlink()
    with pytest.raises(CommandError, match="няма картинка"):
        sign(copy)
    assert 'reviewed_by = ""' in rule_file(copy).read_text(encoding="utf-8")


def test_74_a_signed_rule_whose_picture_goes_is_not_verified(copy: Path) -> None:
    load_content(copy)
    sign(copy)
    (Path(settings.ART_DIR) / "rules" / "rule-1.webp").unlink()
    assert not Rule.objects.get(number=1).is_verified


def test_74_an_unknown_rule_is_refused(copy: Path) -> None:
    with pytest.raises(CommandError, match="Няма правило 9"):
        sign(copy, 9)


def test_74_day_or_rule_but_one_of_them() -> None:
    with pytest.raises(CommandError):
        call_command("verify_content", "--by", "Rosen")
    with pytest.raises(CommandError):
        call_command("verify_content", "--day", "1", "--rule", "1", "--by", "Rosen")


def test_74_the_rule_pictures_keep_their_budget(tmp_path: Path) -> None:
    static = tmp_path / "static"
    (static / "rules").mkdir(parents=True)
    Image.new("RGBA", (640, 900), (0, 128, 0, 255)).save(static / "rules" / "rule-1.webp")
    Image.new("RGBA", (800, 900), (0, 128, 0, 255)).save(static / "rules" / "rule-2.png")
    problems = check_images.check_static(static)
    assert any("rule-1.webp" in p and "800" in p for p in problems)
    assert any("rule-2.png" in p for p in problems)


def test_74_the_real_rule_pictures_pass() -> None:
    real = [p for p in check_images.check_static(REAL_STATIC) if p.startswith("rules/")]
    assert real == []


# --- 75: rule 1 is in the repository -------------------------------------------------


def test_75_rule_1_is_there_with_its_picture_and_nine_points() -> None:
    data = tomllib.loads(rule_file(REAL_CONTENT).read_text(encoding="utf-8"))
    assert data["rule"]["title"] == "Футболно игрище"
    assert len(data["point"]) == 9
    assert (REAL_STATIC / "rules" / "rule-1.webp").is_file()
    assert any("theifab.com" in source for source in data["sources"])


def test_75_an_unverified_rule_is_not_served_in_production(copy: Path, settings) -> None:
    load_content(copy)
    settings.SERVE_UNVERIFIED_CONTENT = False
    assert rules_for_child() == []
    sign(copy)
    assert [rule.number for rule in rules_for_child()] == [1]
    settings.SERVE_UNVERIFIED_CONTENT = True
    (Path(settings.ART_DIR) / "rules" / "rule-1.webp").unlink()
    # While unverified content is served (DEBUG), every rule shows - even without a picture.
    assert [rule.number for rule in rules_for_child()] == sorted(
        Rule.objects.values_list("number", flat=True)
    )


# --- Slice 8d, behaviours 83-84 and 90: where the points sit ---------------------------


@pytest.mark.parametrize(
    ("value", "ok"),
    [("0", True), ("100", True), ("42.5", True), ("-1", False), ("100.5", False),
     ('"50"', False), ("true", False)],
)  # fmt: skip
def test_83_a_point_sits_from_0_to_100_per_cent(copy: Path, value: str, ok: bool) -> None:
    edit(rule_file(copy), "x = 75\n", f"x = {value}\n")
    if ok:
        read_content(copy, SKILLS, SEASON)
    else:
        assert any("point 2: x must be a number from 0 to 100" in p for p in problems_of(copy))


@pytest.mark.parametrize("key", ["x", "y"])
def test_83_a_point_without_its_place_is_named(copy: Path, key: str) -> None:
    path = rule_file(copy)
    text = path.read_text(encoding="utf-8")
    start = text.index("[[point]]\nnumber = 4")
    line = text.index(f"\n{key} = ", start)
    end = text.index("\n", line + 1)
    path.write_text(text[:line] + text[end:], encoding="utf-8")
    assert any(f"point 4: {key} must be a number" in p for p in problems_of(copy))


def test_83_the_places_are_loaded(copy: Path) -> None:
    load_content(copy)
    point = Rule.objects.get(number=1).points.get(number=2)
    assert (float(point.x), float(point.y)) == (75.0, 50.0)


def test_84_a_point_moved_unverifies_the_rule(copy: Path) -> None:
    load_content(copy)
    sign(copy)
    edit(rule_file(copy), "x = 75\n", "x = 76\n")
    load_content(copy)
    assert not Rule.objects.get(number=1).is_verified


def test_84_the_same_place_written_otherwise_is_the_same_rule(copy: Path) -> None:
    load_content(copy)
    sign(copy)
    edit(rule_file(copy), "x = 75\n", "x = 75.0\n")
    load_content(copy)
    assert Rule.objects.get(number=1).is_verified


def test_90_every_point_of_every_rule_has_its_place_and_picture() -> None:
    for path in sorted((REAL_CONTENT / "rules").glob("rule-*.toml")):
        data = tomllib.loads(path.read_text(encoding="utf-8"))
        assert (REAL_STATIC / "rules" / f"{data['id']}.webp").is_file(), path.name
        for point in data["point"]:
            assert 0 <= point["x"] <= 100, (path.name, point["number"])
            assert 0 <= point["y"] <= 100, (path.name, point["number"])
