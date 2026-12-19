"""Behaviours 6, 7, 8, 13, 18, 19: loading and validating the content files."""

from __future__ import annotations

import shutil
import tomllib
from io import StringIO
from pathlib import Path

import pytest
from django.conf import settings
from django.core.management import CommandError, call_command

from apps.content.loading import ContentError, read_content
from apps.content.models import Day, Habit, QuizOption, TrainingActivity
from apps.content.services import load_content

pytestmark = pytest.mark.django_db

REAL_CONTENT = Path(settings.CONTENT_DIR)
#: The stats "Днес тренирах" may feed (game.toml, training.skills).
SKILLS = settings.GAME["training"]["skills"]


@pytest.fixture
def content_copy(tmp_path: Path) -> Path:
    """A writable copy of the real content, so a test can break one file."""
    target = tmp_path / "content"
    shutil.copytree(REAL_CONTENT, target)
    return target


def day_file(root: Path, number: int) -> Path:
    return root / "days" / f"day-{number:02d}.toml"


def problems_of(root: Path) -> list[str]:
    with pytest.raises(ContentError) as error:
        read_content(root, SKILLS)
    return error.value.problems


# --- 6: loading twice changes nothing -------------------------------------


def test_loading_twice_changes_nothing(content_copy: Path) -> None:
    first = load_content(content_copy)
    counts = (Day.objects.count(), QuizOption.objects.count())
    second = load_content(content_copy)

    assert (first.days, first.habits) == (second.days, second.habits)
    assert counts == (Day.objects.count(), QuizOption.objects.count())
    assert Day.objects.count() == len(list((content_copy / "days").glob("*.toml")))
    assert Habit.objects.count() == 2


def test_removing_a_day_from_the_files_removes_it_from_the_game(content_copy: Path) -> None:
    load_content(content_copy)
    day_file(content_copy, 3).unlink()
    load_content(content_copy)
    assert not Day.objects.filter(number=3).exists()


# --- 7: all or nothing ----------------------------------------------------


def test_one_broken_file_loads_nothing(content_copy: Path) -> None:
    load_content(content_copy)
    before = Day.objects.get(number=1).title

    path = day_file(content_copy, 2)
    path.write_text(path.read_text(encoding="utf-8").replace("[story]", "[story"), encoding="utf-8")
    broken = day_file(content_copy, 1)
    broken.write_text(
        broken.read_text(encoding="utf-8").replace(
            "Погледни, преди да получиш топката", "Нов, непоискан текст"
        ),
        encoding="utf-8",
    )

    with pytest.raises(ContentError):
        load_content(content_copy)

    assert Day.objects.get(number=1).title == before
    assert Day.objects.filter(number=2).exists()


# --- 8: the quiz has to make sense ----------------------------------------


def test_correct_answer_must_point_at_an_existing_option(content_copy: Path) -> None:
    path = day_file(content_copy, 1)
    path.write_text(
        path.read_text(encoding="utf-8").replace('correct = "b"', 'correct = "z"'), encoding="utf-8"
    )
    assert any("not one of the options" in problem for problem in problems_of(content_copy))


def test_a_quiz_needs_four_options(content_copy: Path) -> None:
    path = day_file(content_copy, 1)
    text = path.read_text(encoding="utf-8")
    text = text.replace('[[quiz.options]]\nid = "d"\ntext = "Да подаваш зад гърба си"\n', "")
    path.write_text(text, encoding="utf-8")
    assert any("exactly 4 options" in problem for problem in problems_of(content_copy))


def test_two_options_cannot_share_an_id(content_copy: Path) -> None:
    path = day_file(content_copy, 1)
    path.write_text(
        path.read_text(encoding="utf-8").replace('id = "c"', 'id = "b"', 1), encoding="utf-8"
    )
    assert any("used twice" in problem for problem in problems_of(content_copy))


def test_sources_must_sit_above_the_story(content_copy: Path) -> None:
    """A sources line below [quiz] silently becomes part of an option in TOML."""
    path = day_file(content_copy, 2)
    text = path.read_text(encoding="utf-8")
    sources_line = '  "https://www.inside.fifa.com/news/zidane-heads-france-the-heavens-2134354",\n'
    text = text.replace(f"sources = [\n{sources_line}]\n\n", "")
    text = text.rstrip() + f"\n\nsources = [\n{sources_line}]\n"
    path.write_text(text, encoding="utf-8")
    assert any("missing sources" in problem for problem in problems_of(content_copy))


# --- 13: ids never change -------------------------------------------------


def test_changing_the_id_of_a_loaded_day_is_refused(content_copy: Path) -> None:
    load_content(content_copy)
    path = day_file(content_copy, 1)
    path.write_text(
        path.read_text(encoding="utf-8").replace('id = "day-01"', 'id = "day-1"'), encoding="utf-8"
    )
    assert any("id must be day-01" in problem for problem in problems_of(content_copy))


def test_the_file_name_must_match_the_day_number(content_copy: Path) -> None:
    path = day_file(content_copy, 3)
    path.write_text(
        path.read_text(encoding="utf-8").replace("day = 3", "day = 4"), encoding="utf-8"
    )
    assert any("file name does not match" in problem for problem in problems_of(content_copy))


# --- 18: no emoji in the content ------------------------------------------


@pytest.mark.parametrize(
    "needle, replacement",
    [
        ("Шави Ернандес не е висок.", "Шави Ернандес не е висок. 👁"),
        ('text = "Да гледаш само топката"', 'text = "Да гледаш само топката ⚽"'),
    ],
)
def test_an_emoji_anywhere_in_a_day_is_refused(
    content_copy: Path, needle: str, replacement: str
) -> None:
    path = day_file(content_copy, 1)
    path.write_text(path.read_text(encoding="utf-8").replace(needle, replacement), encoding="utf-8")
    assert any("emoji" in problem for problem in problems_of(content_copy))


def test_an_emoji_in_a_habit_is_refused(content_copy: Path) -> None:
    path = content_copy / "habits.toml"
    path.write_text(
        path.read_text(encoding="utf-8").replace('title = "Вода"', 'title = "Вода 💧"'),
        encoding="utf-8",
    )
    assert any("emoji" in problem for problem in problems_of(content_copy))


# --- 19: the two habits -----------------------------------------------------


def test_the_two_habits_keep_their_ids(content_copy: Path) -> None:
    load_content(content_copy)
    first = {habit.content_id: habit.pk for habit in Habit.objects.all()}
    load_content(content_copy)
    assert {habit.content_id: habit.pk for habit in Habit.objects.all()} == first
    assert set(first) == {"water", "sleep"}


def test_habits_file_is_required(content_copy: Path) -> None:
    (content_copy / "habits.toml").unlink()
    assert any("habits" in problem for problem in problems_of(content_copy))


# --- the command itself -----------------------------------------------------


def test_check_does_not_touch_the_database() -> None:
    call_command("load_content", "--check")
    assert Day.objects.count() == 0


def test_check_fails_on_broken_toml(content_copy: Path, settings_factory=None) -> None:
    path = day_file(content_copy, 1)
    path.write_text("[story\nhero = 1", encoding="utf-8")
    with pytest.raises(ContentError):
        read_content(content_copy, SKILLS)


def test_command_reports_every_problem_at_once(content_copy: Path) -> None:
    path = day_file(content_copy, 1)
    text = path.read_text(encoding="utf-8").replace('correct = "b"', 'correct = "z"')
    text = text.replace('id = "c"', 'id = "b"', 1)
    path.write_text(text, encoding="utf-8")
    assert len(problems_of(content_copy)) >= 2


def test_the_real_content_loads(settings) -> None:
    call_command("load_content")
    assert Day.objects.count() >= 3


# --- Slice 8a, behaviour 54: content without clips --------------------------------


def test_there_is_no_clips_folder() -> None:
    assert not (REAL_CONTENT / "clips").exists()


@pytest.mark.parametrize("check", [True, False])
def test_the_report_does_not_mention_clips(check: bool) -> None:
    out = StringIO()
    call_command("load_content", *(["--check"] if check else []), stdout=out)
    assert "дни" in out.getvalue()
    assert "клип" not in out.getvalue().lower()


def test_require_media_is_gone() -> None:
    with pytest.raises(CommandError, match="unrecognized arguments"):
        call_command("load_content", "--check", "--require-media")


# --- Slice 8b, behaviours 59-60: the activities of "Днес тренирах" ---------------


def training_file(root: Path) -> Path:
    return root / "training.toml"


def replace_in(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, new, 1), encoding="utf-8")


def test_the_activities_load_once_and_feed_the_skills(content_copy: Path) -> None:
    first = load_content(content_copy)
    second = load_content(content_copy)
    assert first.activities == second.activities == TrainingActivity.objects.count() > 0
    fed = set(TrainingActivity.objects.values_list("stat", flat=True))
    assert fed == set(SKILLS)


def test_the_real_skills_are_the_four_with_no_other_action() -> None:
    """The question feeds game_iq, the habits discipline; the afternoon the rest."""
    from apps.progress.rules import HABITS_STAT, QUIZ_STAT

    assert QUIZ_STAT not in SKILLS
    assert HABITS_STAT not in SKILLS
    names = settings.GAME["stats"]["names"]
    assert set(SKILLS) == set(names) - {QUIZ_STAT, HABITS_STAT}


@pytest.mark.parametrize(
    ("old", "new", "named"),
    [
        ('stat = "speed"\ntext = "Бягах', 'stat = "game_iq"\ntext = "Бягах', "feeds game_iq"),
        ('stat = "speed"\ntext = "Бягах', 'stat = "heading"\ntext = "Бягах', "feeds heading"),
        ('id = "juggling"', 'id = "dribbling"', "dribbling is used twice"),
        ('id = "juggling"', 'id = ""', "has no id"),
        ("Жонглирах с топката", "", "juggling has no text"),
        ("Жонглирах с топката", "Жонглирах \U0001f600", "juggling text contains an emoji"),
    ],
)
def test_a_broken_activity_is_named(content_copy: Path, old: str, new: str, named: str) -> None:
    replace_in(training_file(content_copy), old, new)
    assert any(named in problem for problem in problems_of(content_copy))


def test_every_skill_needs_an_activity(content_copy: Path) -> None:
    path = training_file(content_copy)
    path.write_text(
        path.read_text(encoding="utf-8").replace('stat = "speed"', 'stat = "passing"'),
        encoding="utf-8",
    )
    assert any("no activity feeds speed" in problem for problem in problems_of(content_copy))


@pytest.mark.parametrize(
    "text",
    ["", "[[activity]]\n", 'activity = "dribbling"\n', "activity = [1]\n"],
)
def test_the_file_needs_activities(content_copy: Path, text: str) -> None:
    training_file(content_copy).write_text(text, encoding="utf-8")
    assert problems_of(content_copy)


def test_the_training_file_is_required(content_copy: Path) -> None:
    training_file(content_copy).unlink()
    assert any("training activities" in problem for problem in problems_of(content_copy))


def test_a_loaded_activity_never_changes_its_stat(content_copy: Path) -> None:
    """Behaviour 60: the history keeps the stat, so an id keeps its stat for good."""
    load_content(content_copy)
    replace_in(
        training_file(content_copy),
        'stat = "dribble"\ntext = "Жонглирах',
        'stat = "passing"\ntext = "Жонглирах',
    )
    with pytest.raises(ContentError) as error:
        load_content(content_copy)
    assert any("juggling" in problem and "dribble" in problem for problem in error.value.problems)
    assert TrainingActivity.objects.get(content_id="juggling").stat == "dribble"


def test_an_activity_may_go_and_its_text_may_change(content_copy: Path) -> None:
    """Behaviour 60: nothing in a child's history names the activity."""
    load_content(content_copy)
    path = training_file(content_copy)
    text = path.read_text(encoding="utf-8")
    start = text.index('[[activity]]\nid = "juggling"')
    end = text.index("[[activity]]", start + 1)
    path.write_text(
        text[:start] + text[end:].replace("Бягах спринтове", "Бягах кратки спринтове"),
        encoding="utf-8",
    )
    load_content(content_copy)
    assert not TrainingActivity.objects.filter(content_id="juggling").exists()
    assert TrainingActivity.objects.get(content_id="sprints").text == "Бягах кратки спринтове"


def test_the_report_counts_the_activities() -> None:
    out = StringIO()
    call_command("load_content", "--check", stdout=out)
    real = tomllib.loads(training_file(REAL_CONTENT).read_text(encoding="utf-8"))
    assert f"{len(real['activity'])} дейности" in out.getvalue()
