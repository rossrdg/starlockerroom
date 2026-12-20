"""Slice 8c, behaviours 77-81: the rule of the week through the real pages.

The rule is read from the real data/content/rules and static/rules. Tests that
need it unverified or verified sign a copy in the test database only - the
files are never touched.
"""

from __future__ import annotations

import datetime as dt
import re

import pytest
from django.test import Client
from django.urls import reverse

from apps.content.models import Day, Rule
from apps.content.services import load_content
from apps.progress.models import Action

pytestmark = pytest.mark.django_db


@pytest.fixture
def content(settings) -> None:
    settings.SERVE_UNVERIFIED_CONTENT = True
    load_content()


@pytest.fixture
def child(child_and_code):
    return child_and_code[0]


@pytest.fixture
def kid(child_and_code, clock) -> Client:
    child, code = child_and_code
    browser = Client()
    browser.post(reverse("accounts:child-enter", args=[child.link_token]), {"code": code})
    return browser


def page(kid: Client) -> str:
    return kid.get(reverse("progress:play")).content.decode()


def progress(kid: Client):
    return kid.get(reverse("progress:play")).context["progress"]


def play_to(kid: Client, clock, number: int) -> None:
    """Read the story of every day up to ``number``, one calendar day each."""
    for day in range(1, number + 1):
        assert progress(kid).today.day_number == day
        kid.post(reverse("progress:story"), {"day": day})
        if day < number:
            clock.advance(days=1)


def rule_one() -> Rule:
    return Rule.objects.get(number=1)


def sign_in_database(rule: Rule, on) -> None:
    """Sign off in the test database only - the files are never touched."""
    rule.reviewed_by = "test"
    rule.reviewed_on = on
    rule.reviewed_hash = rule.current_hash
    rule.save()


def dt_min() -> dt.date:
    return dt.date(2000, 1, 1)


def correct(options) -> str:
    return next(o.option_id for o in options if o.is_correct)


# --- 77: the card stays on /play/ all week ---------------------------------------------


def test_77_the_rule_is_on_play_before_the_story(content, kid, child) -> None:
    html = page(kid)
    rule = rule_one()
    assert "Следобед · Правило на седмицата" in html
    assert rule.title in html
    assert f'src="/static/{rule.art}"' in html
    for point in rule.points.all():
        assert point.text in html
    assert Action.objects.filter(child=child).count() == 0


def test_77_the_rule_stays_all_week_and_the_next_week_has_none_yet(content, kid, clock) -> None:
    play_to(kid, clock, 7)
    assert progress(kid).rule == rule_one()
    clock.advance(days=1)
    kid.post(reverse("progress:story"), {"day": 8})
    assert progress(kid).today.day_number == 8
    if not Rule.objects.filter(first_day__lte=8, last_day__gte=8).exists():
        assert progress(kid).rule is None
        assert "Правило на седмицата" not in page(kid)


def test_77_reading_the_rule_has_no_button_and_no_xp(content, kid, child) -> None:
    html = page(kid)
    start = html.index("Правило на седмицата")
    card = html[start : html.index("</section>", start)]
    assert "<form" not in card
    assert "<button" not in card


# --- 78: the evening of days 3, 5, 7 is the rule's question -------------------------------


def test_78_day_3_asks_about_the_rule(content, kid, child, clock) -> None:
    play_to(kid, clock, 3)
    asked = progress(kid).question
    rule_question = rule_one().questions.get(day=3)
    assert asked.rule == rule_one()
    assert asked.question == rule_question.question
    html = page(kid)
    assert rule_question.question in html
    assert Day.objects.get(number=3).quiz_question not in html

    kid.post(reverse("progress:quiz"), {"day": 3, "option": correct(asked.options)})
    quiz = Action.objects.get(child=child, kind="quiz")
    assert (quiz.day_number, quiz.xp, quiz.correct, quiz.stat) == (3, 25, True, "game_iq")


def test_78_a_wrong_answer_about_the_rule_gives_12(content, kid, child, clock) -> None:
    play_to(kid, clock, 5)
    wrong = next(o.option_id for o in progress(kid).question.options if not o.is_correct)
    kid.post(reverse("progress:quiz"), {"day": 5, "option": wrong})
    quiz = Action.objects.get(child=child, kind="quiz")
    assert (quiz.xp, quiz.correct, quiz.stat) == (12, False, "")
    assert rule_one().questions.get(day=5).feedback_wrong in page(kid)


def test_78_the_other_days_ask_about_the_story(content, kid, clock) -> None:
    play_to(kid, clock, 2)
    asked = progress(kid).question
    assert asked.rule is None
    assert asked.question == Day.objects.get(number=2).quiz_question


def test_78_an_option_of_the_story_question_is_refused_on_a_rule_day(
    content, kid, child, clock
) -> None:
    play_to(kid, clock, 3)
    rule_ids = {o.option_id for o in progress(kid).question.options}
    story_ids = set(Day.objects.get(number=3).options.values_list("option_id", flat=True))
    forged = next(iter(story_ids - rule_ids), "zz")
    response = kid.post(reverse("progress:quiz"), {"day": 3, "option": forged})
    assert response.status_code == 400
    assert not Action.objects.filter(child=child, kind="quiz").exists()


# --- 79: an unverified rule holds nobody up ------------------------------------------------


def test_79_an_unverified_rule_is_nowhere_and_its_days_ask_the_story(
    settings, content, kid, child, clock
) -> None:
    settings.SERVE_UNVERIFIED_CONTENT = False
    for day in Day.objects.prefetch_related("options"):
        day.reviewed_by, day.reviewed_on, day.reviewed_hash = "test", dt_min(), day.current_hash
        day.save()
    # Every rule unverified: the real files may hold signed ones (rule 2 was
    # signed on 19 December 2026, which broke the first version of this test).
    Rule.objects.update(reviewed_hash="")

    html = page(kid)
    assert "Правило на седмицата" not in html
    assert reverse("progress:rules") not in html
    assert kid.get(reverse("progress:rules-rule", args=[1])).status_code == 404

    play_to(kid, clock, 3)
    asked = progress(kid).question
    assert asked.rule is None
    assert asked.question == Day.objects.get(number=3).quiz_question
    kid.post(reverse("progress:quiz"), {"day": 3, "option": correct(asked.options)})
    assert Action.objects.get(child=child, kind="quiz").correct is True


def test_79_a_verified_rule_is_served(settings, content, kid, clock) -> None:
    settings.SERVE_UNVERIFIED_CONTENT = False
    for day in Day.objects.prefetch_related("options"):
        day.reviewed_by, day.reviewed_on, day.reviewed_hash = "test", dt_min(), day.current_hash
        day.save()
    sign_in_database(rule_one(), dt_min())
    assert rule_one().title in page(kid)
    play_to(kid, clock, 3)
    assert progress(kid).question.rule == rule_one()


# --- 80: the rules page ----------------------------------------------------------------


def test_80_the_rules_reached_are_open_to_read_again(content, kid, clock) -> None:
    html = page(kid)
    total = Rule.objects.count()
    assert reverse("progress:rules") in html
    assert f"1 от {total}" in html

    shelf = kid.get(reverse("progress:rules")).content.decode()
    assert rule_one().title in shelf
    assert reverse("progress:rules-rule", args=[1]) in shelf

    one = kid.get(reverse("progress:rules-rule", args=[1])).content.decode()
    assert rule_one().title in one
    for point in rule_one().points.all():
        assert point.text in one
    for source in rule_one().sources:
        assert source not in one
    for action in ("story", "quiz", "habits", "training"):
        assert reverse(f"progress:{action}") not in one


def test_80_a_rule_ahead_is_404_like_one_that_does_not_exist(content, kid, clock) -> None:
    for rule in Rule.objects.filter(first_day__gt=1):
        assert kid.get(reverse("progress:rules-rule", args=[rule.number])).status_code == 404
    assert kid.get(reverse("progress:rules-rule", args=[99])).status_code == 404


def test_80_only_get_and_only_a_signed_in_child(content, kid, child) -> None:
    assert kid.post(reverse("progress:rules")).status_code == 405
    assert kid.post(reverse("progress:rules-rule", args=[1])).status_code == 405
    stranger = Client()
    assert stranger.get(reverse("progress:rules")).status_code == 302
    assert stranger.get(reverse("progress:rules-rule", args=[1])).status_code == 302


def test_80_without_rules_there_is_no_line(content, kid) -> None:
    Rule.objects.all().delete()
    html = page(kid)
    assert reverse("progress:rules") not in html
    assert progress(kid).rule is None


def test_80_the_staff_preview_shows_the_answers(content, admin_client) -> None:
    html = admin_client.get(reverse("content:rule-detail", args=[1])).content.decode()
    for question in rule_one().questions.all():
        assert question.question in html
    assert "верен" in html
    assert admin_client.get(reverse("content:rule-detail", args=[99])).status_code == 404


# --- 81: the balance and the data stay ---------------------------------------------------


def test_81_no_new_field_or_kind_for_the_rule() -> None:
    from apps.progress.rules import Kind

    fields = {field.name for field in Action._meta.concrete_fields}
    assert "rule" not in " ".join(fields)
    assert not any("rule" in kind.value for kind in Kind)


# --- Slice 8d, behaviours 85-89: the points open on the picture -------------------------


def rule_card(html: str) -> str:
    start = html.index("<h2>Футболно игрище</h2>")
    return html[start : html.index("</details>\n\n", html.index('class="legend"', start))]


def test_85_every_point_is_a_button_on_the_picture(content, kid) -> None:
    for url in (reverse("progress:play"), reverse("progress:rules-rule", args=[1])):
        html = kid.get(url).content.decode()
        for point in rule_one().points.all():
            assert f'style="left: {point.x}%; top: {point.y}%"' in html, point.number
            assert (
                f'<summary aria-label="{point.number}. {point.title}">{point.number}</summary>'
                in html
            )
            assert f"<strong>{point.title}.</strong> {point.text}</div>" in html


def test_85_the_staff_preview_has_the_buttons_too(content, admin_client) -> None:
    html = admin_client.get(reverse("content:rule-detail", args=[1])).content.decode()
    assert html.count('<details class="point') == rule_one().points.count()


def test_85_every_bubble_is_closed_until_tapped(content, kid) -> None:
    html = page(kid)
    assert '<details class="point' in html
    assert "<details open" not in html
    assert 'class="legend" open' not in html


@pytest.mark.parametrize(
    ("x", "y", "classes"),
    [(50, 50, "point"), (50.01, 50, "point left"), (20, 70, "point"), (20, 70.5, "point up"),
     (90, 90, "point left up")],
)  # fmt: skip
def test_86_the_bubble_turns_towards_the_middle(content, kid, x, y, classes) -> None:
    rule_one().points.filter(number=1).update(x=x, y=y)
    assert f'<details class="{classes}" style="left: ' in page(kid)


def test_87_all_points_stay_as_a_list(content, kid) -> None:
    html = page(kid)
    start = html.index('<details class="legend">')
    legend = html[start : html.index("</details>", start)]
    assert "<summary>Всички точки</summary>" in legend
    numbers = [int(n) for n in re.findall(r'<li value="(\d+)">', legend)]
    assert numbers == sorted(numbers) == list(range(1, rule_one().points.count() + 1))


def test_88_no_javascript(content, kid) -> None:
    for url in (reverse("progress:play"), reverse("progress:rules-rule", args=[1])):
        html = kid.get(url).content.decode().lower()
        assert "<script" not in html
        assert "onclick" not in html


def test_89_without_its_picture_there_are_no_buttons(content, kid, settings, tmp_path) -> None:
    settings.ART_DIR = tmp_path
    html = page(kid)
    assert '<details class="point' not in html
    assert '<details class="legend" open>' in html
    assert rule_one().points.get(number=1).text in html


def test_79_an_unverified_rule_is_not_counted_while_a_later_one_is(settings, content, kid) -> None:
    settings.SERVE_UNVERIFIED_CONTENT = False
    for day in Day.objects.prefetch_related("options"):
        day.reviewed_by, day.reviewed_on, day.reviewed_hash = "test", dt_min(), day.current_hash
        day.save()
    Rule.objects.update(reviewed_hash="")
    later = Rule.objects.exclude(number=1).order_by("number").first()
    sign_in_database(later, dt_min())

    html = page(kid)
    assert "Правило на седмицата" not in html
    assert "0 от 1" in html
    assert kid.get(reverse("progress:rules-rule", args=[1])).status_code == 404
