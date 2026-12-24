"""Slice 10, behaviours 128-143: the big hero, the order of /play/ and the rewards window.

Everything goes through the real page: a POST of a form and the page the child
lands on. The moving parts (the flip, the confetti) are looked at by a person;
here is what the page holds, in what order, and that it works without a script.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from django.conf import settings as django_settings
from django.test import Client
from django.urls import reverse

from apps.accounts.models import Child
from apps.content.models import Day
from apps.progress import rules
from apps.progress.labels import STAT_LABELS, STAT_SOURCES
from apps.progress.models import Action
from apps.progress.rules import Kind, Screen, Step, Today
from tests.test_locker import (  # noqa: F401 - fixtures
    art_dir,
    content,
    give_xp,
    kid,
    webp,
)

pytestmark = pytest.mark.django_db

ROOT = Path(__file__).resolve().parent.parent
WINDOW = 'class="rewards"'
NEXT = 'id="next"'


def page(browser: Client) -> str:
    return browser.get(reverse("progress:play")).content.decode()


def post(browser: Client, name: str, **data) -> str:
    response = browser.post(reverse(f"progress:{name}"), data)
    assert response.status_code == 302
    assert response["Location"] == reverse("progress:play") + "#next"
    return page(browser)


def read(browser: Client, day: int = 1) -> str:
    return post(browser, "story", day=day)


def answer(browser: Client, day: int = 1, *, right: bool = True) -> str:
    options = Day.objects.get(number=day).options.all()
    return post(
        browser, "quiz", day=day, option=next(o for o in options if o.is_correct is right).option_id
    )


def rest(browser: Client) -> str:
    return post(browser, "training", rest="on")


def habits(browser: Client) -> str:
    return post(browser, "habits", habit_water="yes", habit_sleep="yes")


def front(html: str) -> str:
    return html[html.index('class="face front"') : html.index('class="face back"')]


def back(html: str) -> str:
    return html[html.index('class="face back"') : html.index('class="muted hint"')]


def window(html: str) -> str:
    return html[html.index(WINDOW) : html.index('class="continue"')]


def in_order(html: str, *marks: str) -> None:
    places = [html.index(mark) for mark in marks]
    assert places == sorted(places), dict(zip(marks, places, strict=True))


def part(html: str, anchor: str) -> str:
    """One of the three parts of the day, as its link."""
    return re.search(rf'<a href="#{anchor}".*?</a>', html, re.S).group()


# --- 128-132: the card ------------------------------------------------------------------


def test_128_the_big_hero_wears_what_was_chosen(kid, clock, art_dir) -> None:  # noqa: F811
    child, browser = kid
    for name in (
        "backgrounds/bg-training",
        "figures/kit-green-hero-2",
        "boots-black",
        "accessories/accessory-armband-hero-2",
    ):
        webp(art_dir / "avatar" / f"{name}.webp", (768, 1024))
    give_xp(child, clock, 700)
    browser.post(reverse("locker:hero"), {"hero": "hero-2"})
    worn = {
        "background": "bg-training",
        "kit": "kit-green",
        "boots": "boots-black",
        "accessory": "accessory-armband",
    }
    for slot, item in worn.items():
        assert browser.post(reverse("locker:wear"), {"slot": slot, "item": item}).status_code == 302
    in_order(
        front(page(browser)),
        "/avatar/backgrounds/bg-training.webp",
        'class="figure"',
        "/avatar/figures/kit-green-hero-2.webp",
        "/avatar/boots-black.webp",
        "/avatar/accessories/accessory-armband-hero-2.webp",
    )


def test_129_without_a_hero_the_card_asks_for_one(kid, clock, art_dir) -> None:  # noqa: F811
    _child, browser = kid
    webp(art_dir / "avatar" / "boots-default.webp", (768, 1024))
    card = front(page(browser))
    assert "Избери герой" in card
    assert f'href="{reverse("locker:locker")}"' in card
    assert "boots-default" not in card  # no boots standing on their own
    browser.post(reverse("locker:hero"), {"hero": "hero-1"})
    card = front(page(browser))
    assert "Избери герой" not in card
    assert "/avatar/hero-1.webp" in card
    assert "/avatar/boots-default.webp" in card


def test_130_the_front_has_the_name_the_level_the_streak_and_six_numbers(kid, clock) -> None:  # noqa: F811
    child, browser = kid
    read(browser)
    card = front(page(browser))
    assert child.nickname in card
    assert "<span>Ниво</span> <strong>1</strong>" in card
    assert "Стрийк 1" in card
    for label in STAT_LABELS.values():
        assert f"<strong>40</strong> <span>{label}</span>" in card


def test_131_the_back_has_the_same_numbers_with_what_raises_them(kid, clock) -> None:  # noqa: F811
    _child, browser = kid
    read(browser)
    answer(browser)
    html = page(browser)
    assert "<strong>41</strong> <span>Игрови разум</span>" in front(html)
    for name, label in STAT_LABELS.items():
        value = 41 if name == "game_iq" else 40
        assert f"<strong>{value}</strong> <span><b>{label}</b> {STAT_SOURCES[name]}" in back(html)


def test_132_every_stat_says_what_raises_it() -> None:
    names = django_settings.GAME["stats"]["names"]
    assert list(STAT_SOURCES) == names
    assert all(str(STAT_SOURCES[name]).strip() for name in names)
    for name in django_settings.GAME["training"]["skills"]:
        assert "„Днес тренирах“" in str(STAT_SOURCES[name])


# --- 133-137: the order of the page and the next step -----------------------------------


def test_133_the_order_of_the_page(kid, clock) -> None:  # noqa: F811
    _child, browser = kid
    in_order(
        page(browser),
        'class="player"',
        'class="xp"',
        'class="parts"',
        'id="morning"',
        'id="afternoon"',
        "Следобед · Днес тренирах",
        'id="evening"',
        "Навици ·",
        ">Съблекалня</a>",
        ">Истории</a>",
        ">Правила</a>",
        ">Футболни игри</a>",
    )


def test_134_the_first_part_not_done_is_marked_and_the_done_ones_say_so(kid, clock) -> None:  # noqa: F811
    _child, browser = kid
    anchors = ("morning", "afternoon", "evening")
    steps = [
        (page, "morning", []),
        (read, "afternoon", ["morning"]),
        (rest, "evening", ["morning", "afternoon"]),
        (answer, None, ["morning", "afternoon", "evening"]),
    ]
    for act, now, done in steps:
        html = act(browser)
        assert [a for a in anchors if 'aria-current="step"' in part(html, a)] == [now] * bool(now)
        assert [a for a in anchors if 'class="now"' in part(html, a)] == [now] * bool(now)
        assert [a for a in anchors if "Готово" in part(html, a)] == done


def test_135_the_afternoon_does_not_lock_the_evening(kid, clock) -> None:  # noqa: F811
    child, browser = kid
    assert "Въпросът се отваря, след като прочетеш историята." in page(browser)
    html = read(browser)
    assert 'aria-current="step"' in part(html, "afternoon")
    assert f'action="{reverse("progress:quiz")}"' in html
    answer(browser)
    assert Action.objects.filter(child=child, kind=Kind.QUIZ.value).count() == 1


def test_136_no_parts_without_a_day(settings, kid, clock) -> None:  # noqa: F811
    child, browser = kid
    settings.SERVE_UNVERIFIED_CONTENT = False
    html = page(browser)
    assert "Денят още не е готов" in html
    assert 'class="parts"' not in html

    settings.SERVE_UNVERIFIED_CONTENT = True
    assert 'class="parts"' in page(browser)
    Action.objects.create(
        child=child,
        kind="story",
        day_number=30,
        on_date=clock.now().date(),
        xp=10,
        created_at=clock.now(),
    )
    clock.advance(days=1)
    html = page(browser)
    assert "завърши" in html
    assert 'class="parts"' not in html


def test_137_after_an_action_the_page_stands_at_the_first_thing_not_done(kid, clock) -> None:  # noqa: F811
    _child, browser = kid
    in_order(page(browser), 'class="parts"', NEXT, 'id="morning"')
    in_order(read(browser), 'id="morning"', NEXT, "+10 XP.", 'id="afternoon"')
    in_order(rest(browser), 'id="afternoon"', NEXT, "+16 XP.", 'id="evening"')
    in_order(answer(browser), 'id="evening"', NEXT, "+25 XP.", "Навици")
    html = habits(browser)  # everything is done: at the card
    in_order(html, NEXT, "+10 XP.", 'class="player"')
    assert html.count(NEXT) == 1


def test_137_an_empty_form_stays_at_its_own_place(kid, clock) -> None:  # noqa: F811
    _child, browser = kid
    html = post(browser, "training")
    in_order(html, 'id="morning"', NEXT, "Отметни какво си тренирал", 'id="afternoon"')
    html = post(browser, "habits", habit_water="yes")
    in_order(html, 'id="evening"', NEXT, "Отговори за всеки навик", "Навици")
    assert html.count(NEXT) == 1


@pytest.mark.parametrize(
    ("today", "step"),
    [
        (Today(Screen.PLAY, 1), Step.STORY),
        (Today(Screen.PLAY, 1, training_done=True, habits_done=True), Step.STORY),
        (Today(Screen.PLAY, 1, started=True), Step.TRAINING),
        (Today(Screen.PLAY, 1, started=True, quiz_done=True), Step.TRAINING),
        (Today(Screen.PLAY, 1, started=True, training_done=True), Step.QUIZ),
        (Today(Screen.PLAY, 1, started=True, training_done=True, quiz_done=True), Step.HABITS),
        (
            Today(
                Screen.PLAY, 1, started=True, training_done=True, quiz_done=True, habits_done=True
            ),
            None,
        ),
        (Today(Screen.WAITING), Step.TRAINING),
        (Today(Screen.WAITING, training_done=True), Step.HABITS),
        (Today(Screen.WAITING, training_done=True, habits_done=True), None),
        (Today(Screen.SEASON_OVER), None),
    ],
)
def test_137_the_next_step(today: Today, step: Step | None) -> None:
    assert rules.next_step(today) is step


# --- 138-142: the rewards ---------------------------------------------------------------


def test_138_140_a_new_level_and_what_it_opened_in_one_window(kid, clock, art_dir) -> None:  # noqa: F811
    _child, browser = kid
    webp(art_dir / "avatar" / "backgrounds" / "bg-training.webp", (768, 1024))
    webp(art_dir / "stickers" / "sticker-first-right.webp", (512, 512))
    browser.post(reverse("locker:hero"), {"hero": "hero-1"})
    page(browser)
    read(browser)
    html = answer(browser)  # 35 XP: level 2, its item and the sticker of the first right answer
    assert html.count(WINDOW) == 1
    shown = window(html)
    in_order(
        shown,
        '<p class="number">2</p>',
        "bg-training.webp",
        "/avatar/hero-1.webp",
        "Тренировъчно игрище",
        "Нов стикер",
        reverse("locker:locker"),
    )
    assert "Продължи" in html
    assert "+25 XP." in html[html.index(NEXT) :]


def test_138_without_a_hero_the_new_item_stands_alone(kid, clock, art_dir) -> None:  # noqa: F811
    _child, browser = kid
    webp(art_dir / "avatar" / "boots-default.webp", (768, 1024))
    read(browser)
    shown = window(answer(browser))
    assert "Тренировъчно игрище" in shown
    assert "boots-default" not in shown


def test_139_a_sticker_opens_the_window_without_a_level(kid, clock) -> None:  # noqa: F811
    _child, browser = kid
    shown = window(read(browser))
    assert "Нов стикер" in shown
    assert "Първа стъпка" in shown
    assert "Ново ниво" not in shown
    assert "Нов предмет" not in shown


def test_141_a_reload_shows_no_window(kid, clock) -> None:  # noqa: F811
    _child, browser = kid
    assert WINDOW in read(browser)
    html = page(browser)
    assert WINDOW not in html
    assert "+10 XP." not in html


def test_142_points_and_refusals_open_no_window(kid, clock) -> None:  # noqa: F811
    _child, browser = kid
    read(browser)
    html = habits(browser)
    assert "+10 XP." in html
    assert WINDOW not in html
    html = read(browser)
    assert "Това вече е отбелязано." in html
    assert WINDOW not in html
    html = post(browser, "training")
    assert "Отметни какво си тренирал" in html
    assert WINDOW not in html


def test_142_the_request_cannot_ask_for_a_window(kid, clock) -> None:  # noqa: F811
    child, browser = kid
    html = browser.get(reverse("progress:play"), {"level": 9, "reward": "kit-champion"})
    assert WINDOW not in html.content.decode()
    post(browser, "habits", habit_water="yes", habit_sleep="yes", level=9, reward="kit-champion")
    assert sum(a.xp for a in Action.objects.filter(child=Child.objects.get(pk=child.pk))) == 10


# --- 143: no script, and still without movement -----------------------------------------


def test_143_no_script_on_the_page(kid, clock) -> None:  # noqa: F811
    _child, browser = kid
    for html in (page(browser), read(browser)):
        assert "<script" not in html
        assert not re.search(r"\son\w+=", html)
        assert "javascript:" not in html
        for box in ("flip", "rewards-close"):
            if f'id="{box}"' in html:
                assert re.search(rf'id="{box}"[^>]*autocomplete="off"', html)


def test_143_with_less_movement_nothing_moves_and_everything_shows(kid, clock) -> None:  # noqa: F811
    style = (ROOT / "templates/progress/_play_style.html").read_text(encoding="utf-8")
    calm = style[style.index("prefers-reduced-motion") :]
    assert "animation: none !important" in calm
    assert "transition: none !important" in calm
    # What appears by an animation is visible without it: "from" frames only.
    for name in ("pop", "rise", "peel"):
        frames = re.search(rf"@keyframes {name} {{(.*?)}} }}", style).group(1)
        assert frames.strip().startswith("from")
        assert "to {" not in frames
