"""Slice 11, behaviours 144-154: the animation in the rule of the week.

The files are the real ones or copies under tmp_path; nothing here signs or
changes a file of data/content.
"""

from __future__ import annotations

import re
import shutil
from pathlib import Path

import pytest
from django.conf import settings as django_settings
from django.test import Client
from django.urls import reverse

from apps.content.loading import ANIMATION_MAX_BYTES, ContentError, animation_file_problems
from apps.content.models import Rule
from apps.content.services import load_content

REAL_CONTENT = Path(django_settings.CONTENT_DIR)
ANIMATIONS = sorted((REAL_CONTENT / "rules").glob("*.html"))
SAMPLE = "<!doctype html><title>x</title><style>p{color:red}</style><p>Гол</p>"
SLOT = 'class="rule-animation"'


@pytest.fixture
def content(settings, tmp_path) -> Path:
    """A copy with an animation for rule 1 only, whatever the real folder holds."""
    target = tmp_path / "content"
    shutil.copytree(REAL_CONTENT, target)
    for file in (target / "rules").glob("*.html"):
        file.unlink()
    (target / "rules" / "rule-1.html").write_text(SAMPLE, encoding="utf-8")
    settings.CONTENT_DIR = target
    settings.SERVE_UNVERIFIED_CONTENT = True
    load_content(target)
    return target


@pytest.fixture
def kid(child_and_code, clock) -> Client:
    child, code = child_and_code
    browser = Client()
    browser.post(reverse("accounts:child-enter", args=[child.link_token]), {"code": code})
    return browser


def rule(number: int) -> Rule:
    return Rule.objects.get(number=number)


def sign_in_database(signed: Rule, on) -> None:
    signed.reviewed_by, signed.reviewed_on = "test", on
    signed.reviewed_hash = signed.current_hash
    signed.save()


# --- 144-148: on the page ---------------------------------------------------------------


@pytest.mark.django_db
def test_144_145_after_the_text_before_the_points_wherever_the_rule_is(
    content, kid, admin_client
) -> None:
    pages = [
        (kid, reverse("progress:play"), "progress:rules-animation"),
        (kid, reverse("progress:rules-rule", args=[1]), "progress:rules-animation"),
        (admin_client, reverse("content:rule-detail", args=[1]), "content:rule-animation"),
    ]
    last_words = rule(1).body.strip().split()[-1]
    for browser, address, frame in pages:
        html = browser.get(address).content.decode()
        assert html.count(SLOT + ">") == 1, address
        slot = html.index(SLOT + ">")
        assert html.rindex(last_words, 0, slot) < slot < html.index("Всички точки")
        source = reverse(frame, args=[1])
        assert f'src="{source}" sandbox=""' in html
        response = browser.get(source)
        assert response.status_code == 200
        assert response.content.decode() == SAMPLE


@pytest.mark.django_db
def test_146_a_rule_without_an_animation_shows_nothing_of_it(content, kid) -> None:
    (content / "rules" / "rule-1.html").unlink()
    html = kid.get(reverse("progress:play")).content.decode()
    assert "Всички точки" in html
    assert SLOT + ">" not in html
    assert "<iframe" not in html
    assert kid.get(reverse("progress:rules-animation", args=[1])).status_code == 404


@pytest.mark.parametrize("path", ANIMATIONS, ids=lambda p: p.stem)
def test_147_it_starts_only_when_the_child_asks(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    assert re.search(r'<input type="checkbox" id="play" autocomplete="off"', text)
    assert "checked>" not in text
    assert text.count('for="play"') == 2
    assert "Пусни" in text
    assert "Отначало" in text
    without_frames = text[: text.index("@keyframes")]
    for line in without_frames.splitlines():
        if re.search(r"\banimation:", line):
            assert line.startswith("#play:checked~"), line


@pytest.mark.django_db
def test_148_the_animation_of_a_rule_ahead_is_404(content, kid, clock) -> None:
    (content / "rules" / "rule-2.html").write_text(SAMPLE, encoding="utf-8")
    assert kid.get(reverse("progress:rules-animation", args=[1])).status_code == 200
    for number in (2, 99):
        assert kid.get(reverse("progress:rules-animation", args=[number])).status_code == 404
    # Neither a stranger nor a child gets the frame of the staff.
    for browser in (Client(), kid):
        assert browser.get(reverse("content:rule-animation", args=[1])).status_code == 302
    assert Client().get(reverse("progress:rules-animation", args=[1])).status_code == 302


# --- 149-151: the file ------------------------------------------------------------------


@pytest.mark.django_db
def test_149_the_frame_is_closed_off(content, kid) -> None:
    response = kid.get(reverse("progress:rules-animation", args=[1]))
    policy = response["Content-Security-Policy"]
    assert policy.startswith("sandbox; default-src 'none'")
    assert "script-src" not in policy
    assert "allow-" not in policy
    assert "frame-ancestors 'self'" in policy
    assert response["X-Frame-Options"] == "SAMEORIGIN"


@pytest.mark.parametrize("path", ANIMATIONS, ids=lambda p: p.stem)
def test_149_150_the_real_files_are_small_and_clean(path: Path) -> None:
    body = path.read_bytes()
    assert len(body) <= ANIMATION_MAX_BYTES == 60 * 1024
    assert animation_file_problems(body.decode("utf-8"), len(body)) == []


@pytest.mark.parametrize(
    "bad",
    [
        "<script>1</script>",
        '<svg onload="x()"></svg>',
        '<a href="javascript:x()">x</a>',
        '<img src="https://example.com/a.png">',
        "<style>@import 'a.css';</style>",
        '<iframe src="a"></iframe>',
        "<p>\u26bd</p>",
        "x" * (ANIMATION_MAX_BYTES + 1),
    ],
    ids=["script", "handler", "javascript", "address", "import", "iframe", "emoji", "size"],
)
@pytest.mark.django_db
def test_150_a_bad_file_stops_the_loading(content, bad: str) -> None:
    (content / "rules" / "rule-1.html").write_text(SAMPLE + bad, encoding="utf-8")
    with pytest.raises(ContentError) as error:
        load_content(content)
    assert any("rule-1.html" in problem for problem in error.value.problems)


@pytest.mark.parametrize("path", ANIMATIONS, ids=lambda p: p.stem)
def test_151_with_less_movement_it_steps(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    calm = text[text.index("prefers-reduced-motion") :]
    assert "animation-timing-function:step-end!important" in calm


# --- 152-154: the sign-off --------------------------------------------------------------


@pytest.mark.django_db
def test_152_a_changed_animation_makes_the_rule_unverified(content, clock) -> None:
    signed = rule(1)
    sign_in_database(signed, clock.now().date())
    assert signed.is_verified
    file = content / "rules" / "rule-1.html"
    file.write_text(SAMPLE + "<p>2</p>", encoding="utf-8")
    assert not signed.is_verified
    file.unlink()
    assert not signed.is_verified  # taking it away is a change too
    file.write_text(SAMPLE, encoding="utf-8")
    assert signed.is_verified


@pytest.mark.django_db
def test_153_without_an_animation_the_hash_is_the_one_of_before(content) -> None:
    for number in range(2, 6):
        text = rule(number).reviewable_text()
        assert "animation:" not in text
        assert text.splitlines()[-1].startswith("image:")
    assert rule(1).reviewable_text().splitlines()[-1].startswith("animation:")


@pytest.mark.django_db
def test_154_an_animation_without_a_rule_is_an_error(content) -> None:
    (content / "rules" / "rule-9.html").write_text(SAMPLE, encoding="utf-8")
    with pytest.raises(ContentError) as error:
        load_content(content)
    assert any("rule-9.html" in problem for problem in error.value.problems)
