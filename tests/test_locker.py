"""Slice 7, behaviours 20-43: the locker through the real pages and database.

The rules on their own are in test_locker_rules.py, the catalogue in
test_rewards_catalogue.py. Tests run with DEBUG off, like production; the
content fixture serves the unverified days explicitly (all 30 are unverified),
and the tests of the pictures switch it as each case needs.
"""

from __future__ import annotations

import ast
import datetime as dt
import json
import re
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from django.test import Client
from django.urls import reverse
from PIL import Image

from apps.accounts import child_data
from apps.accounts import services as accounts_services
from apps.accounts.models import Child
from apps.content.loading import EMOJI
from apps.content.models import Reward
from apps.content.services import load_content
from apps.locker import services
from apps.locker.models import Locker
from apps.progress import extensions
from apps.progress.models import Action
from tests.conftest import GOOD_PASSWORD

pytestmark = pytest.mark.django_db

ROOT = Path(__file__).resolve().parent.parent
SOFIA = ZoneInfo("Europe/Sofia")


# --- Fixtures and helpers --------------------------------------------------------------


@pytest.fixture
def art_dir(settings, tmp_path: Path) -> Path:
    settings.ART_DIR = tmp_path / "static"
    settings.ART_DIR.mkdir()
    return settings.ART_DIR


HEROES = ("hero-1", "hero-2")


def hero_file(art_dir: Path, hero: str) -> Path:
    return art_dir / "avatar" / f"{hero}.webp"


@pytest.fixture
def content(settings, tmp_path: Path, art_dir: Path) -> None:
    """The real days and the real catalogue; days served although unverified.

    Both heroes have a picture (unchecked), so with unverified content served
    both are offered - a hero is chosen by its picture alone.
    """
    folder = tmp_path / "clips"
    folder.mkdir()
    settings.CONTENT_VIDEO_DIR = folder
    settings.SERVE_UNVERIFIED_CONTENT = True
    for hero in HEROES:
        webp(hero_file(art_dir, hero), (768, 1024))
    load_content()


@pytest.fixture
def kid(content, child_and_code) -> tuple[Child, Client]:
    child, code = child_and_code
    browser = Client()
    response = browser.post(
        reverse("accounts:child-enter", args=[child.link_token]), {"code": code}
    )
    assert response.status_code == 302
    return child, browser


def today(clock) -> dt.date:
    return clock.now().astimezone(SOFIA).date()


def give_xp(child: Child, clock, xp: int, days_back: int = 100) -> None:
    """XP without any other count: a streak bonus row on a past date."""
    Action.objects.create(
        child=child,
        kind="streak_bonus",
        on_date=today(clock) - dt.timedelta(days=days_back),
        xp=xp,
        created_at=clock.now(),
    )


def messages_after(response) -> list[str]:
    return [str(m) for m in response.context["messages"]]


def play(browser: Client, url: str, data: dict) -> list[str]:
    response = browser.post(reverse(url), data, follow=True)
    assert response.status_code == 200
    return messages_after(response)


def news(messages: list[str]) -> list[str]:
    return [m for m in messages if m.startswith("Ново в съблекалнята")]


def parent_login(client: Client) -> None:
    response = client.post(
        reverse("accounts:login"), {"email": "parent@example.com", "password": GOOD_PASSWORD}
    )
    assert response.status_code == 302


def webp(path: Path, size: tuple[int, int]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGBA", size, (200, 30, 30, 255)).save(path, "WEBP")


# --- 20-22: news after an action -------------------------------------------------------


def test_an_action_that_unlocks_says_so_once(kid, clock) -> None:
    _child, browser = kid
    said = play(browser, "progress:story", {"day": 1})
    assert news(said) == ["Ново в съблекалнята: стикер „Първа стъпка“."]

    said = play(browser, "progress:quiz", {"day": 1, "option": "b"})  # right: 35 XP, level 2
    assert news(said) == [
        "Ново в съблекалнята: предмет „Тренировъчно игрище“, стикер „Пръв верен отговор“."
    ]
    again = browser.get(reverse("progress:play"))
    assert "Ново в съблекалнята" not in again.content.decode()


def test_an_action_that_unlocks_nothing_says_what_it_always_said(kid, clock) -> None:
    _child, browser = kid
    play(browser, "progress:story", {"day": 1})
    said = play(browser, "progress:habits", {"habit_water": "yes", "habit_sleep": "no"})
    assert news(said) == []
    assert said[0].startswith("+10 XP.")


def test_a_refused_action_announces_nothing(kid, clock) -> None:
    _child, browser = kid
    play(browser, "progress:story", {"day": 1})
    said = play(browser, "progress:story", {"day": 1})
    assert said == ["Това вече е отбелязано."]


def test_progress_never_imports_the_locker() -> None:
    offenders = []
    for path in sorted((ROOT / "apps" / "progress").rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names = []
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            if any(name.startswith("apps.locker") for name in names):
                offenders.append(f"{path.relative_to(ROOT)}:{node.lineno}")
    assert offenders == []
    assert [extension.name for extension in extensions.extensions()] == ["locker"]


def test_the_daily_cycle_works_without_the_locker(kid, clock, monkeypatch) -> None:
    _child, browser = kid
    monkeypatch.setattr(extensions, "_extensions", {})
    said = play(browser, "progress:story", {"day": 1})
    assert news(said) == []
    page = browser.get(reverse("progress:play")).content.decode()
    assert "Съблекалня" not in page


# --- 25-29: /play/locker/ and the choices ----------------------------------------------


def test_without_a_child_the_locker_sends_to_play(client, content) -> None:
    for name in ("locker:locker", "locker:hero", "locker:wear"):
        method = client.get if name == "locker:locker" else client.post
        response = method(reverse(name))
        assert response.status_code == 302
        assert response["Location"] == reverse("progress:play")


def test_a_hero_is_chosen_and_changed_and_a_wrong_one_is_refused(kid) -> None:
    child, browser = kid
    response = browser.post(reverse("locker:hero"), {"hero": "hero-1"})
    assert response.status_code == 302
    assert response["Location"] == reverse("locker:locker")
    assert Locker.objects.get(child=child).hero == "hero-1"
    browser.post(reverse("locker:hero"), {"hero": "hero-2"})
    assert Locker.objects.get(child=child).hero == "hero-2"
    assert browser.post(reverse("locker:hero"), {"hero": "hero-nobody"}).status_code == 400
    assert browser.post(reverse("locker:hero"), {}).status_code == 400
    assert Locker.objects.get(child=child).hero == "hero-2"


def test_an_unlocked_item_is_worn_and_nothing_empties_the_slot(kid, clock) -> None:
    child, browser = kid
    give_xp(child, clock, 30)  # level 2: the first background
    said = play(browser, "locker:wear", {"slot": "background", "item": "bg-training"})
    assert said == ["Запазено."]
    assert Locker.objects.get(child=child).background == "bg-training"
    play(browser, "locker:wear", {"slot": "background", "item": ""})
    assert Locker.objects.get(child=child).background == ""


def test_a_locked_item_is_not_worn(kid, clock) -> None:
    child, browser = kid
    said = play(browser, "locker:wear", {"slot": "kit", "item": "kit-green"})
    assert said == ["Това още е заключено."]
    assert not Locker.objects.filter(child=child).exclude(kit="").exists()


@pytest.mark.parametrize(
    "data",
    [
        {"slot": "kit", "item": "bg-training"},  # an item of another slot
        {"slot": "kit", "item": "kit-nothing"},  # no such item
        {"slot": "kit", "item": "sticker-first-step"},  # a sticker is not worn
        {"slot": "hat", "item": ""},  # no such slot
        {"item": "kit-green"},
    ],
)
def test_a_forged_choice_is_400(kid, clock, data) -> None:
    child, browser = kid
    give_xp(child, clock, 3280)
    assert browser.post(reverse("locker:wear"), data).status_code == 400


def test_the_client_cannot_say_what_is_unlocked(kid) -> None:
    _child, browser = kid
    said = play(
        browser,
        "locker:wear",
        {"slot": "kit", "item": "kit-green", "unlocked": "1", "xp": "9999", "level": "15"},
    )
    assert said == ["Това още е заключено."]


def test_a_worn_item_that_is_no_longer_unlocked_or_gone_is_not_shown(kid, clock) -> None:
    child, browser = kid
    Locker.objects.create(child=child, hero="hero-gone", kit="kit-green", boots="boots-gone")
    page = browser.get(reverse("locker:locker"))
    assert page.status_code == 200
    state = services.standing(child, clock.now())
    assert state.worn == {}
    assert state.hero is None
    assert page.context["avatar"] == []


# --- 30-35: what the page shows --------------------------------------------------------


def test_the_album_shows_every_sticker_with_its_condition(kid, clock) -> None:
    _child, browser = kid
    play(browser, "progress:story", {"day": 1})
    play(browser, "progress:quiz", {"day": 1, "option": "b"})
    page = browser.get(reverse("locker:locker"))
    album = page.context["album"]
    assert len(album) == 16
    opened = [entry["sticker"].content_id for entry in album if entry["unlocked"]]
    assert opened == ["sticker-first-step", "sticker-first-right"]
    text = page.content.decode()
    assert "Албум · 2 от 16" in text
    assert "Верни отговори: 1 от 5" in text
    assert "Започнати дни: 1 от 3" in text
    assert "Най-добър стрийк: 1 от 3" in text


def album_entry(html: str, name: str) -> str:
    """The <li> of the album that holds this sticker's name or picture."""
    album = html[html.index('<ul class="album">') :]
    album = album[: album.index("</ul>")]
    return next(li for li in album.split("<li ")[1:] if name in li)


def sticker_picture(art_dir: Path, sticker: str) -> None:
    webp(art_dir / "stickers" / f"{sticker}.webp", (512, 512))


def test_an_open_sticker_with_a_picture_carries_its_name_on_the_picture(
    kid, clock, art_dir, settings
) -> None:
    _child, browser = kid
    play(browser, "progress:story", {"day": 1})  # Първа стъпка
    sticker_picture(art_dir, "sticker-first-step")
    settings.SERVE_UNVERIFIED_CONTENT = True
    entry = album_entry(browser.get(reverse("locker:locker")).content.decode(), "Първа стъпка")
    assert 'alt="Първа стъпка"' in entry
    assert "<strong>" not in entry
    assert re.sub(r'alt="[^"]*"', "", entry).count("Първа стъпка") == 0  # not shown twice
    assert "непроверена картинка" in entry
    description = Reward.objects.get(content_id="sticker-first-step").description
    assert description in entry


def test_an_open_sticker_without_a_picture_keeps_its_name(kid, clock, settings, art_dir) -> None:
    _child, browser = kid
    play(browser, "progress:story", {"day": 1})
    sticker_picture(art_dir, "sticker-first-step")  # unchecked
    for serve_unverified, picture in ((False, True), (True, False)):
        settings.SERVE_UNVERIFIED_CONTENT = serve_unverified
        if not picture:
            (art_dir / "stickers" / "sticker-first-step.webp").unlink()
        entry = album_entry(browser.get(reverse("locker:locker")).content.decode(), "Първа стъпка")
        assert '<span class="tile">Първа стъпка</span>' in entry
        assert "<strong>Първа стъпка</strong>" in entry
        assert "<img" not in entry


def test_a_locked_sticker_is_a_tile_with_its_name_and_condition(kid, art_dir, settings) -> None:
    _child, browser = kid
    sticker_picture(art_dir, "sticker-whole-season")
    settings.SERVE_UNVERIFIED_CONTENT = True
    entry = album_entry(browser.get(reverse("locker:locker")).content.decode(), "Цял сезон")
    assert '<span class="tile">Цял сезон</span>' in entry
    assert "<strong>Цял сезон</strong>" in entry
    assert "Започнати дни: 0 от 30" in entry
    assert "<img" not in entry


def test_locked_items_show_their_level(kid) -> None:
    _child, browser = kid
    text = browser.get(reverse("locker:locker")).content.decode()
    assert "Ниво: 6" in text
    assert "заключено" in text


def without_screen_reader_labels(html: str) -> str:
    """The page as a child sees it: aria-label is read out, not shown."""
    return re.sub(r'aria-label="[^"]*"', "", html)


def test_a_missing_item_picture_is_a_tile_in_both_modes(kid, clock, settings) -> None:
    child, browser = kid
    give_xp(child, clock, 30)
    browser.post(reverse("locker:wear"), {"slot": "background", "item": "bg-training"})
    for serve_unverified in (False, True):
        settings.SERVE_UNVERIFIED_CONTENT = serve_unverified
        page = browser.get(reverse("locker:locker"))
        assert page.context["avatar"][0].url is None
        assert page.context["avatar"][0].name == "Тренировъчно игрище"


@pytest.mark.parametrize("serve_unverified", [False, True])
def test_a_hero_without_a_picture_is_not_offered(kid, settings, art_dir, serve_unverified) -> None:
    child, browser = kid
    settings.SERVE_UNVERIFIED_CONTENT = serve_unverified
    for hero in HEROES:
        hero_file(art_dir, hero).unlink()
    page = browser.get(reverse("locker:locker"))
    text = page.content.decode()
    assert page.context["heroes"] == []
    assert "Героите още се подготвят." in text
    assert reverse("locker:hero") not in text
    assert browser.post(reverse("locker:hero"), {"hero": "hero-1"}).status_code == 400
    assert not Locker.objects.filter(child=child).exists()
    assert "Избери герой" not in browser.get(reverse("progress:play")).content.decode()


def test_an_unchecked_picture_never_reaches_a_child_in_production(kid, settings) -> None:
    _child, browser = kid
    browser.post(reverse("locker:hero"), {"hero": "hero-1"})

    settings.SERVE_UNVERIFIED_CONTENT = False
    for url in ("locker:locker", "progress:play"):
        text = browser.get(reverse(url)).content.decode()
        assert "/static/avatar/hero-1.webp" not in text
        assert "непроверена картинка" not in text
        assert "Герой 1" not in text
    assert "Героите още се подготвят." in browser.get(reverse("locker:locker")).content.decode()
    assert browser.post(reverse("locker:hero"), {"hero": "hero-2"}).status_code == 400

    settings.SERVE_UNVERIFIED_CONTENT = True
    text = browser.get(reverse("locker:locker")).content.decode()
    assert "/static/avatar/hero-1.webp" in text
    assert "непроверена картинка" in text


def test_the_child_never_sees_a_heros_name(kid, settings) -> None:
    _child, browser = kid
    page = browser.get(reverse("locker:locker"))
    html = page.content.decode()
    assert [entry["hero"].content_id for entry in page.context["heroes"]] == list(HEROES)
    assert 'aria-label="Герой 1"' in html  # for screen readers only
    assert 'type="radio" name="hero"' in html
    browser.post(reverse("locker:hero"), {"hero": "hero-2"})
    for url in ("locker:locker", "progress:play"):
        shown = without_screen_reader_labels(browser.get(reverse(url)).content.decode())
        assert "Герой 1" not in shown
        assert "Герой 2" not in shown


def test_a_chosen_hero_without_a_picture_leaves_no_tile(kid, settings, art_dir) -> None:
    _child, browser = kid
    browser.post(reverse("locker:hero"), {"hero": "hero-2"})
    hero_file(art_dir, "hero-2").unlink()
    for url in ("locker:locker", "progress:play"):
        shown = without_screen_reader_labels(browser.get(reverse(url)).content.decode())
        assert "Герой 2" not in shown
        assert "/static/avatar/hero-2.webp" not in shown
    assert browser.get(reverse("locker:locker")).context["avatar"] == []


def test_a_checked_picture_is_shown_without_a_note(kid, settings, art_dir, clock) -> None:
    from io import StringIO

    from django.core.management import call_command

    _child, browser = kid
    original = settings.REWARDS_PATH.read_bytes()
    copy = art_dir.parent / "rewards.toml"
    copy.write_bytes(original)
    settings.REWARDS_PATH = copy
    call_command("check_art", "hero-1", "--by", "Росен", stdout=StringIO())
    settings.SERVE_UNVERIFIED_CONTENT = False
    page = browser.get(reverse("locker:locker"))
    assert [entry["hero"].content_id for entry in page.context["heroes"]] == ["hero-1"]
    browser.post(reverse("locker:hero"), {"hero": "hero-1"})
    text = browser.get(reverse("locker:locker")).content.decode()
    assert "/static/avatar/hero-1.webp" in text
    assert "непроверена картинка" not in text


def test_every_post_redirects_and_a_reload_repeats_nothing(kid, clock) -> None:
    child, browser = kid
    give_xp(child, clock, 30)
    response = browser.post(reverse("locker:wear"), {"slot": "background", "item": "bg-training"})
    assert response.status_code == 302
    page = browser.get(response["Location"])
    assert page.status_code == 200
    assert browser.get(response["Location"]).status_code == 200
    assert Locker.objects.count() == 1


def test_the_locker_needs_no_javascript_and_no_new_static_file(kid) -> None:
    _child, browser = kid
    text = browser.get(reverse("locker:locker")).content.decode()
    assert "<script" not in text
    # The pictures of the catalogue live in static/avatar/ and static/stickers/;
    # nothing else - no script, no stylesheet - is shipped for the locker.
    static = ROOT / "static"
    shipped = [
        p.relative_to(static).as_posix()
        for p in static.rglob("*")
        if p.is_file() and p.relative_to(static).parts[0] not in ("avatar", "stickers")
    ]
    assert shipped == [".gitkeep"]
    pictures = {p.suffix for p in (static / "avatar").rglob("*") if p.is_file()}
    assert pictures <= {".webp"}


def test_a_post_without_the_csrf_token_is_refused(kid) -> None:
    child, browser = kid
    strict = Client(enforce_csrf_checks=True)
    strict.cookies = browser.cookies
    response = strict.post(reverse("locker:hero"), {"hero": "hero-1"})
    assert response.status_code == 403
    assert not Locker.objects.filter(child=child).exists()


def test_the_locker_templates_have_no_emoji() -> None:
    for path in sorted((ROOT / "templates" / "locker").glob("*.html")):
        assert not EMOJI.search(path.read_text(encoding="utf-8")), path.name


# --- 36-37: /play/ ---------------------------------------------------------------------


def test_play_has_one_line_for_the_locker(kid, clock) -> None:
    _child, browser = kid
    text = browser.get(reverse("progress:play")).content.decode()
    assert "Избери герой" in text
    assert "Стикери 0 от 16" in text
    assert reverse("locker:locker") in text

    browser.post(reverse("locker:hero"), {"hero": "hero-2"})
    play(browser, "progress:story", {"day": 1})
    page = browser.get(reverse("progress:play"))
    text = page.content.decode()
    assert "Стикери 1 от 16" in text
    assert "/static/avatar/hero-2.webp" in text
    assert "Избери герой" not in text
    assert "Ден 1" in text  # the daily cycle is still the main thing


# --- 38-42: the parent -----------------------------------------------------------------


def items_in_catalogue() -> int:
    """From rewards.toml as loaded - a kit added by art.py changes it, no test."""
    return Reward.objects.filter(kind=Reward.ITEM).count()


def test_the_dashboard_has_one_line_about_the_locker(client, kid, clock) -> None:
    child, browser = kid
    parent_login(client)
    text = client.get(reverse("accounts:dashboard")).content.decode()
    assert "герой не е избран" in text
    assert "стикери 0 от 16" in text
    assert f"предмети 0 от {items_in_catalogue()}" in text
    assert text.index("Ниво 1") < text.index("Съблекалня:")

    browser.post(reverse("locker:hero"), {"hero": "hero-2"})
    give_xp(child, clock, 30)
    text = client.get(reverse("accounts:dashboard")).content.decode()
    assert "герой избран" in text
    assert "Герой 2" not in text
    assert f"предмети 1 от {items_in_catalogue()}" in text


def test_a_parent_changes_nothing_in_the_locker(client, kid) -> None:
    child, _browser = kid
    parent_login(client)
    response = client.post(reverse("locker:hero"), {"hero": "hero-1"})
    assert response.status_code == 302
    assert response["Location"] == reverse("progress:play")
    assert not Locker.objects.filter(child=child).exists()


def test_the_download_has_the_choices_and_the_computed_unlocks(client, kid, clock) -> None:
    child, browser = kid
    browser.post(reverse("locker:hero"), {"hero": "hero-2"})
    give_xp(child, clock, 30)
    browser.post(reverse("locker:wear"), {"slot": "background", "item": "bg-training"})
    play(browser, "progress:story", {"day": 1})
    parent_login(client)
    exported = json.loads(client.get(reverse("accounts:data-download")).content)
    section = exported["children"][0]["locker"]
    assert section["chosen"] == {
        "hero": {"id": "hero-2", "name": "Герой 2"},
        "background": {"id": "bg-training", "name": "Тренировъчно игрище"},
        "kit": None,
        "boots": None,
        "accessory": None,
    }
    assert section["computed"]["note"].startswith("Изчислено")
    assert section["computed"]["stickers"] == [{"id": "sticker-first-step", "name": "Първа стъпка"}]
    assert section["computed"]["items"] == [{"id": "bg-training", "name": "Тренировъчно игрище"}]
    named = {row["field"]: row["why"] for row in exported["not_exported"]}
    assert named["locker.Locker.child"]


def test_a_child_with_no_choices_downloads_nulls(client, kid) -> None:
    parent_login(client)
    exported = json.loads(client.get(reverse("accounts:data-download")).content)
    chosen = exported["children"][0]["locker"]["chosen"]
    assert chosen == dict.fromkeys(["hero", "background", "kit", "boots", "accessory"])


def test_a_choice_gone_from_the_catalogue_is_downloaded_by_id(client, kid) -> None:
    child, _browser = kid
    Locker.objects.create(child=child, hero="hero-gone")
    parent_login(client)
    exported = json.loads(client.get(reverse("accounts:data-download")).content)
    assert exported["children"][0]["locker"]["chosen"]["hero"] == {"id": "hero-gone", "name": ""}


def test_the_data_page_says_the_same_in_words(client, kid) -> None:
    _child, browser = kid
    browser.post(reverse("locker:hero"), {"hero": "hero-2"})
    parent_login(client)
    text = client.get(reverse("accounts:data")).content.decode()
    assert "Съблекалня" in text
    assert "Герой: <strong>избран</strong>" in text
    assert "Герой 2" not in text
    assert "Без дати и часове на смените" in text
    assert text.index("Прогрес") < text.index("Съблекалня")


def test_deleting_the_child_or_the_account_deletes_the_locker(parent, content) -> None:
    child, _code = accounts_services.create_child(parent)
    Locker.objects.create(child=child, hero="hero-1")
    child.delete()
    assert not Locker.objects.exists()

    other, _code = accounts_services.create_child(parent)
    Locker.objects.create(child=other, hero="hero-1")
    parent.delete()
    assert not Locker.objects.exists()


# --- 43: the model and the inventory ---------------------------------------------------


def test_the_locker_has_one_field_per_slot_and_nothing_else() -> None:
    fields = [field.name for field in Locker._meta.concrete_fields]
    assert fields == ["id", "child", "hero", *Reward.SLOTS]


def test_every_kept_field_is_downloaded_or_listed_with_a_reason(client, kid) -> None:
    parent_login(client)
    exported = json.loads(client.get(reverse("accounts:data-download")).content)
    downloaded = set(exported["children"][0]["locker"]["chosen"])
    listed = {
        row["field"].rsplit(".", 1)[1]
        for row in exported["not_exported"]
        if row["field"].startswith("locker.Locker.")
    }
    fields = {field.name for field in Locker._meta.concrete_fields} - {"id"}
    assert downloaded | listed == fields
    assert not downloaded & listed


def test_both_sections_are_registered_in_order() -> None:
    assert [section.name for section in child_data.sections()] == ["progress", "locker"]


def test_nothing_says_boy_or_girl() -> None:
    """Decisions.md, slice 7: the heroes are not described - not in the code, not in the docs."""
    words = re.compile(r"момч|момич|\bboy\b|\bgirl\b|Вихър|Искра", re.IGNORECASE)
    places = [ROOT / "data" / "rewards.toml", ROOT / "CLAUDE.md"]
    for folder in ("apps", "config", "templates", "docs"):
        places += [p for p in (ROOT / folder).rglob("*") if p.suffix in {".py", ".html", ".md"}]
    found = [
        str(path.relative_to(ROOT))
        for path in places
        if words.search(path.read_text(encoding="utf-8"))
    ]
    assert found == []


# --- Kits as figures (a worn kit is the hero in it) -----------------------------------


def figure_file(art_dir: Path, kit: str, hero: str) -> Path:
    return art_dir / "avatar" / "figures" / f"{kit}-{hero}.webp"


def test_a_worn_kit_shows_the_hero_in_it_instead_of_the_hero(kid, clock, art_dir) -> None:
    child, browser = kid
    give_xp(child, clock, 100)  # level 3: the green kit
    for hero in HEROES:
        webp(figure_file(art_dir, "kit-green", hero), (768, 1024))
    browser.post(reverse("locker:hero"), {"hero": "hero-1"})
    said = play(browser, "locker:wear", {"slot": "kit", "item": "kit-green"})
    assert said[-1] == "Запазено."
    avatar = browser.get(reverse("locker:locker")).context["avatar"]
    assert [layer.url for layer in avatar] == ["/static/avatar/figures/kit-green-hero-1.webp"]

    browser.post(reverse("locker:hero"), {"hero": "hero-2"})  # the figure follows the hero
    avatar = browser.get(reverse("locker:locker")).context["avatar"]
    assert [layer.url for layer in avatar] == ["/static/avatar/figures/kit-green-hero-2.webp"]


def test_the_layers_are_background_figure_boots(kid, clock, art_dir) -> None:
    child, browser = kid
    give_xp(child, clock, 200)  # level 4: background, kit, boots
    webp(figure_file(art_dir, "kit-green", "hero-1"), (768, 1024))
    browser.post(reverse("locker:hero"), {"hero": "hero-1"})
    for slot, item in (
        ("background", "bg-training"),
        ("kit", "kit-green"),
        ("boots", "boots-black"),
    ):
        browser.post(reverse("locker:wear"), {"slot": slot, "item": item})
    avatar = browser.get(reverse("locker:locker")).context["avatar"]
    assert [(layer.name, bool(layer.url)) for layer in avatar] == [
        ("Тренировъчно игрище", False),
        ("Зелен тренировъчен екип", True),
        ("Черни бутонки", False),
    ]


def test_a_kit_whose_figure_cannot_be_shown_is_the_hero_and_a_tile(kid, clock, settings) -> None:
    child, browser = kid
    give_xp(child, clock, 100)
    browser.post(reverse("locker:hero"), {"hero": "hero-1"})
    browser.post(reverse("locker:wear"), {"slot": "kit", "item": "kit-green"})
    avatar = browser.get(reverse("locker:locker")).context["avatar"]  # no figure file
    assert [(layer.url, layer.name) for layer in avatar] == [
        ("/static/avatar/hero-1.webp", "Герой 1"),
        (None, "Зелен тренировъчен екип"),
    ]
    shown = without_screen_reader_labels(browser.get(reverse("locker:locker")).content.decode())
    assert "Зелен тренировъчен екип" in shown
    assert "Герой 1" not in shown


def test_an_unchecked_figure_never_reaches_a_child_in_production(
    kid, clock, settings, art_dir
) -> None:
    child, browser = kid
    give_xp(child, clock, 100)
    webp(figure_file(art_dir, "kit-green", "hero-1"), (768, 1024))
    browser.post(reverse("locker:hero"), {"hero": "hero-1"})
    browser.post(reverse("locker:wear"), {"slot": "kit", "item": "kit-green"})
    settings.SERVE_UNVERIFIED_CONTENT = False
    for url in ("locker:locker", "progress:play"):
        text = browser.get(reverse(url)).content.decode()
        assert "kit-green-hero-1.webp" not in text
    settings.SERVE_UNVERIFIED_CONTENT = True
    text = browser.get(reverse("locker:locker")).content.decode()
    assert "kit-green-hero-1.webp" in text
    assert "непроверена картинка" in text


def test_the_kit_options_show_the_current_hero_in_each_kit(kid, clock, art_dir) -> None:
    child, browser = kid
    give_xp(child, clock, 100)
    webp(figure_file(art_dir, "kit-green", "hero-2"), (768, 1024))
    browser.post(reverse("locker:hero"), {"hero": "hero-2"})
    page = browser.get(reverse("locker:locker"))
    kits = next(slot for slot in page.context["slots"] if slot["slot"] == "kit")
    green = next(o for o in kits["options"] if o["item"].content_id == "kit-green")
    assert [layer.url for layer in green["preview"]] == [
        "/static/avatar/figures/kit-green-hero-2.webp"
    ]


def test_without_a_hero_a_kit_is_a_tile(kid, clock) -> None:
    child, browser = kid
    give_xp(child, clock, 100)
    browser.post(reverse("locker:wear"), {"slot": "kit", "item": "kit-green"})
    avatar = browser.get(reverse("locker:locker")).context["avatar"]
    assert [(layer.url, layer.name) for layer in avatar] == [(None, "Зелен тренировъчен екип")]


# --- Default boots: the heroes are in socks, boots are always a layer ----------------


def boots_file(art_dir: Path, name: str) -> Path:
    return art_dir / "avatar" / f"{name}.webp"


def test_an_empty_boots_slot_shows_the_default_boots(kid, art_dir) -> None:
    _child, browser = kid
    webp(boots_file(art_dir, "boots-default"), (768, 1024))
    browser.post(reverse("locker:hero"), {"hero": "hero-1"})
    avatar = browser.get(reverse("locker:locker")).context["avatar"]
    assert [layer.url for layer in avatar] == [
        "/static/avatar/hero-1.webp",
        "/static/avatar/boots-default.webp",
    ]


def test_default_boots_without_a_picture_are_no_tile(kid) -> None:
    _child, browser = kid
    browser.post(reverse("locker:hero"), {"hero": "hero-1"})
    page = browser.get(reverse("locker:locker"))
    assert [layer.name for layer in page.context["avatar"]] == ["Герой 1"]


def test_chosen_boots_replace_the_default_ones(kid, clock, art_dir) -> None:
    child, browser = kid
    give_xp(child, clock, 200)  # level 4: the black boots
    webp(boots_file(art_dir, "boots-default"), (768, 1024))
    webp(boots_file(art_dir, "boots-black"), (768, 1024))
    browser.post(reverse("locker:hero"), {"hero": "hero-1"})
    browser.post(reverse("locker:wear"), {"slot": "boots", "item": "boots-black"})
    avatar = browser.get(reverse("locker:locker")).context["avatar"]
    urls = [layer.url for layer in avatar]
    assert urls == ["/static/avatar/hero-1.webp", "/static/avatar/boots-black.webp"]


def test_the_first_boots_choice_is_the_default_not_nothing(kid, art_dir) -> None:
    _child, browser = kid
    webp(boots_file(art_dir, "boots-default"), (768, 1024))
    page = browser.get(reverse("locker:locker"))
    boots = next(slot for slot in page.context["slots"] if slot["slot"] == "boots")
    assert boots["empty_label"] == "Основни бутонки"
    kit = next(slot for slot in page.context["slots"] if slot["slot"] == "kit")
    assert kit["empty_label"] == "Без екип"
    html = page.content.decode()
    section = html[html.index("<h2>Обувки</h2>") : html.index("<h2>Аксесоар</h2>")]
    assert "Основни бутонки" in section
    assert "Нищо" not in section
    assert 'value=""' in section


def test_the_default_boots_are_not_a_reward(client, kid, clock) -> None:
    child, _browser = kid
    give_xp(child, clock, 30)
    parent_login(client)
    text = client.get(reverse("accounts:dashboard")).content.decode()
    assert f"предмети 1 от {items_in_catalogue()}" in text
    exported = json.loads(client.get(reverse("accounts:data-download")).content)
    section = exported["children"][0]["locker"]
    assert section["chosen"]["boots"] is None
    names = {item["id"] for item in section["computed"]["items"]}
    assert "boots-default" not in names
    data = client.get(reverse("accounts:data")).content.decode()
    assert "Обувки: <strong>основните</strong>" in data


# --- Accessories: one layer per hero, on top (decisions.md, accessories) -------------


def accessory_file(art_dir: Path, item: str, hero: str) -> Path:
    return art_dir / "avatar" / "accessories" / f"{item}-{hero}.webp"


def test_a_worn_accessory_is_this_heros_layer_on_top(kid, clock, art_dir) -> None:
    child, browser = kid
    give_xp(child, clock, 330)  # level 5: the armband
    webp(figure_file(art_dir, "kit-green", "hero-1"), (768, 1024))
    webp(boots_file(art_dir, "boots-black"), (768, 1024))
    webp(accessory_file(art_dir, "accessory-armband", "hero-1"), (768, 1024))
    browser.post(reverse("locker:hero"), {"hero": "hero-1"})
    for slot, item in (
        ("background", "bg-training"),
        ("kit", "kit-green"),
        ("boots", "boots-black"),
        ("accessory", "accessory-armband"),
    ):
        assert play(browser, "locker:wear", {"slot": slot, "item": item})[-1] == "Запазено."
    avatar = browser.get(reverse("locker:locker")).context["avatar"]
    assert [(layer.name, layer.url) for layer in avatar] == [
        ("Тренировъчно игрище", None),
        ("Зелен тренировъчен екип", "/static/avatar/figures/kit-green-hero-1.webp"),
        ("Черни бутонки", "/static/avatar/boots-black.webp"),
        ("Капитанска лента", "/static/avatar/accessories/accessory-armband-hero-1.webp"),
    ]


def test_one_heros_accessory_never_shows_on_the_other(kid, clock, art_dir) -> None:
    child, browser = kid
    give_xp(child, clock, 330)
    webp(accessory_file(art_dir, "accessory-armband", "hero-1"), (768, 1024))
    browser.post(reverse("locker:hero"), {"hero": "hero-2"})
    browser.post(reverse("locker:wear"), {"slot": "accessory", "item": "accessory-armband"})
    page = browser.get(reverse("locker:locker"))
    assert [(layer.url, layer.name) for layer in page.context["avatar"]] == [
        ("/static/avatar/hero-2.webp", "Герой 2"),
        (None, "Капитанска лента"),
    ]
    other = "/static/avatar/accessories/accessory-armband-hero-1.webp"
    for slot in page.context["slots"]:
        for option in slot["options"]:
            assert other not in [layer.url for layer in option["preview"]]
        assert other not in [layer.url for layer in slot["empty_preview"]]
    # Only the choice of hero 1 shows hero 1 with hero 1's armband.
    heroes = {
        e["hero"].content_id: [lay.url for lay in e["preview"]] for e in page.context["heroes"]
    }
    assert other in heroes["hero-1"]
    assert other not in heroes["hero-2"]
    assert page.content.decode().count("accessory-armband-hero-1") == 1


def test_changing_the_hero_keeps_the_accessory_and_draws_it_for_the_new_one(
    kid, clock, art_dir
) -> None:
    child, browser = kid
    give_xp(child, clock, 330)
    for hero in HEROES:
        webp(accessory_file(art_dir, "accessory-armband", hero), (768, 1024))
    browser.post(reverse("locker:hero"), {"hero": "hero-1"})
    browser.post(reverse("locker:wear"), {"slot": "accessory", "item": "accessory-armband"})
    browser.post(reverse("locker:hero"), {"hero": "hero-2"})
    assert Locker.objects.get(child=child).accessory == "accessory-armband"
    avatar = browser.get(reverse("locker:locker")).context["avatar"]
    assert [layer.url for layer in avatar] == [
        "/static/avatar/hero-2.webp",
        "/static/avatar/accessories/accessory-armband-hero-2.webp",
    ]


def test_an_accessory_without_a_picture_is_a_tile_in_both_modes(kid, clock, settings) -> None:
    child, browser = kid
    give_xp(child, clock, 330)
    browser.post(reverse("locker:hero"), {"hero": "hero-1"})
    browser.post(reverse("locker:wear"), {"slot": "accessory", "item": "accessory-armband"})
    for serve_unverified in (False, True):
        settings.SERVE_UNVERIFIED_CONTENT = serve_unverified
        avatar = browser.get(reverse("locker:locker")).context["avatar"]
        assert avatar[-1] == services.Picture("Капитанска лента", None)


def test_without_a_hero_an_accessory_is_a_tile(kid, clock, art_dir) -> None:
    child, browser = kid
    give_xp(child, clock, 330)
    for hero in HEROES:
        webp(accessory_file(art_dir, "accessory-armband", hero), (768, 1024))
    browser.post(reverse("locker:wear"), {"slot": "accessory", "item": "accessory-armband"})
    avatar = browser.get(reverse("locker:locker")).context["avatar"]
    assert [(layer.url, layer.name) for layer in avatar] == [(None, "Капитанска лента")]


def test_an_unchecked_accessory_never_reaches_a_child_in_production(
    kid, clock, settings, art_dir
) -> None:
    child, browser = kid
    give_xp(child, clock, 330)
    webp(accessory_file(art_dir, "accessory-armband", "hero-1"), (768, 1024))
    browser.post(reverse("locker:hero"), {"hero": "hero-1"})
    browser.post(reverse("locker:wear"), {"slot": "accessory", "item": "accessory-armband"})
    settings.SERVE_UNVERIFIED_CONTENT = False
    for url in ("locker:locker", "progress:play"):
        assert "accessory-armband-hero-1.webp" not in browser.get(reverse(url)).content.decode()
    settings.SERVE_UNVERIFIED_CONTENT = True
    text = browser.get(reverse("locker:locker")).content.decode()
    assert "accessory-armband-hero-1.webp" in text
    assert "непроверена картинка" in text


def test_the_accessory_options_show_the_current_hero_with_each(kid, clock, art_dir) -> None:
    child, browser = kid
    give_xp(child, clock, 1150)  # level 9: the armband and the gloves
    for item in ("accessory-armband", "accessory-gloves"):
        webp(accessory_file(art_dir, item, "hero-2"), (768, 1024))
    browser.post(reverse("locker:hero"), {"hero": "hero-2"})
    page = browser.get(reverse("locker:locker"))
    slot = next(slot for slot in page.context["slots"] if slot["slot"] == "accessory")
    previews = {
        o["item"].content_id: [layer.url for layer in o["preview"]] for o in slot["options"]
    }
    assert previews == {
        item: ["/static/avatar/hero-2.webp", f"/static/avatar/accessories/{item}-hero-2.webp"]
        for item in ("accessory-armband", "accessory-gloves")
    }


def test_wearing_an_accessory_is_checked_like_any_item(kid, clock) -> None:
    child, browser = kid
    give_xp(child, clock, 330)  # the armband, not yet the gloves
    said = play(browser, "locker:wear", {"slot": "accessory", "item": "accessory-gloves"})
    assert said == ["Това още е заключено."]
    for item in ("accessory-armband-hero-1", "kit-green", "accessory-nothing"):
        data = {"slot": "accessory", "item": item}
        assert browser.post(reverse("locker:wear"), data).status_code == 400
    assert not Locker.objects.filter(child=child).exclude(accessory="").exists()


# --- The empty choice of each slot: words, and the avatar without that item ----------


def slot_of(page, name: str) -> dict:
    return next(slot for slot in page.context["slots"] if slot["slot"] == name)


def dressed(kid, clock, art_dir):
    """Hero 1 in the green kit, black boots, the armband and the training pitch."""
    child, browser = kid
    give_xp(child, clock, 330)  # level 5
    webp(art_dir / "avatar" / "hero-1.webp", (768, 1024))
    webp(figure_file(art_dir, "kit-green", "hero-1"), (768, 1024))
    webp(boots_file(art_dir, "boots-black"), (768, 1024))
    webp(art_dir / "avatar" / "accessories" / "accessory-armband-hero-1.webp", (768, 1024))
    browser.post(reverse("locker:hero"), {"hero": "hero-1"})
    for slot, item in (
        ("background", "bg-training"),
        ("kit", "kit-green"),
        ("boots", "boots-black"),
        ("accessory", "accessory-armband"),
    ):
        assert play(browser, "locker:wear", {"slot": slot, "item": item})[-1] == "Запазено."
    return child, browser


FIGURE = "/static/avatar/figures/kit-green-hero-1.webp"
BOOTS = "/static/avatar/boots-black.webp"
ARMBAND = "/static/avatar/accessories/accessory-armband-hero-1.webp"


def test_no_background_is_the_avatar_as_it_is_without_one(kid, clock, art_dir) -> None:
    _child, browser = dressed(kid, clock, art_dir)
    background = slot_of(browser.get(reverse("locker:locker")), "background")
    assert background["empty_label"] == "Без фон"
    assert [layer.url for layer in background["empty_preview"]] == [FIGURE, BOOTS, ARMBAND]


def test_no_accessory_is_the_avatar_without_it(kid, clock, art_dir) -> None:
    _child, browser = dressed(kid, clock, art_dir)
    accessory = slot_of(browser.get(reverse("locker:locker")), "accessory")
    assert accessory["empty_label"] == "Без аксесоар"
    assert [layer.url for layer in accessory["empty_preview"]] == [None, FIGURE, BOOTS]
    assert accessory["empty_preview"][0].name == "Тренировъчно игрище"  # no picture yet


def test_no_kit_is_the_hero_in_the_base_kit(kid, clock, art_dir) -> None:
    _child, browser = dressed(kid, clock, art_dir)
    kit = slot_of(browser.get(reverse("locker:locker")), "kit")
    assert kit["empty_label"] == "Без екип"
    urls = [layer.url for layer in kit["empty_preview"]]
    assert urls == [None, "/static/avatar/hero-1.webp", BOOTS, ARMBAND]


def test_the_empty_choice_is_checked_while_nothing_is_worn(kid, clock, art_dir) -> None:
    _child, browser = kid
    page = browser.get(reverse("locker:locker"))
    for name in ("background", "kit", "accessory"):
        assert slot_of(page, name)["empty"]
    html = page.content.decode()
    section = html[html.index("<h2>Фон</h2>") : html.index("<h2>Екип</h2>")]
    assert re.search(r'value=""\s+checked', section)
    assert "Без фон" in section


def test_without_a_hero_the_empty_choice_is_words_alone(kid, clock) -> None:
    child, browser = kid
    give_xp(child, clock, 330)
    browser.post(reverse("locker:wear"), {"slot": "accessory", "item": "accessory-armband"})
    page = browser.get(reverse("locker:locker"))
    for name, words in (
        ("background", "Без фон"),
        ("kit", "Без екип"),
        ("accessory", "Без аксесоар"),
    ):
        slot = slot_of(page, name)
        assert (slot["empty_label"], slot["empty_preview"]) == (words, [])


def test_the_word_nothing_is_gone_from_the_locker(kid, clock, art_dir, settings) -> None:
    _child, browser = dressed(kid, clock, art_dir)
    for serve_unverified in (False, True):
        settings.SERVE_UNVERIFIED_CONTENT = serve_unverified
        html = browser.get(reverse("locker:locker")).content.decode()
        assert "Нищо" not in html
        for words in ("Без фон", "Без екип", "Без аксесоар"):
            assert words in html


def test_the_empty_choice_takes_the_item_off(kid, clock, art_dir) -> None:
    child, browser = dressed(kid, clock, art_dir)
    for slot in ("background", "accessory"):
        assert play(browser, "locker:wear", {"slot": slot, "item": ""})[-1] == "Запазено."
    locker = Locker.objects.get(child=child)
    assert (locker.background, locker.accessory, locker.kit) == ("", "", "kit-green")
    avatar = browser.get(reverse("locker:locker")).context["avatar"]
    assert [layer.url for layer in avatar] == [FIGURE, BOOTS]


# --- Previews: the avatar as it is, with one thing changed (decisions.md) ------------


def previews_of(page, name: str) -> dict[str, list]:
    slot = slot_of(page, name)
    return {o["item"].content_id: [layer.url for layer in o["preview"]] for o in slot["options"]}


def dressed_with_pictures(kid, clock, art_dir, xp=490):  # level 6: the night stadium
    child, browser = kid
    give_xp(child, clock, xp)
    for path in (
        art_dir / "avatar" / "hero-1.webp",
        art_dir / "avatar" / "hero-2.webp",
        figure_file(art_dir, "kit-green", "hero-1"),
        figure_file(art_dir, "kit-green", "hero-2"),
        boots_file(art_dir, "boots-default"),
        boots_file(art_dir, "boots-black"),
        art_dir / "avatar" / "backgrounds" / "bg-training.webp",
        art_dir / "avatar" / "backgrounds" / "bg-stadium-night.webp",
        art_dir / "avatar" / "accessories" / "accessory-armband-hero-1.webp",
        art_dir / "avatar" / "accessories" / "accessory-armband-hero-2.webp",
    ):
        webp(path, (768, 1024))
    browser.post(reverse("locker:hero"), {"hero": "hero-1"})
    for slot, item in (
        ("background", "bg-training"),
        ("kit", "kit-green"),
        ("boots", "boots-black"),
        ("accessory", "accessory-armband"),
    ):
        assert play(browser, "locker:wear", {"slot": slot, "item": item})[-1] == "Запазено."
    return child, browser


TRAINING = "/static/avatar/backgrounds/bg-training.webp"
NIGHT = "/static/avatar/backgrounds/bg-stadium-night.webp"
HERO_1 = "/static/avatar/hero-1.webp"
DEFAULT_BOOTS = "/static/avatar/boots-default.webp"


def test_each_choice_shows_the_avatar_with_only_that_changed(kid, clock, art_dir) -> None:
    _child, browser = dressed_with_pictures(kid, clock, art_dir)
    page = browser.get(reverse("locker:locker"))
    backgrounds = previews_of(page, "background")
    assert backgrounds["bg-training"] == [TRAINING, FIGURE, BOOTS, ARMBAND]
    assert backgrounds["bg-stadium-night"] == [NIGHT, FIGURE, BOOTS, ARMBAND]
    assert previews_of(page, "kit")["kit-green"] == [TRAINING, FIGURE, BOOTS, ARMBAND]
    assert previews_of(page, "boots")["boots-black"] == [TRAINING, FIGURE, BOOTS, ARMBAND]
    assert previews_of(page, "accessory")["accessory-armband"] == [
        TRAINING,
        FIGURE,
        BOOTS,
        ARMBAND,
    ]


def test_the_worn_choice_looks_like_the_avatar(kid, clock, art_dir) -> None:
    _child, browser = dressed_with_pictures(kid, clock, art_dir)
    page = browser.get(reverse("locker:locker"))
    avatar = page.context["avatar"]
    for slot in page.context["slots"]:
        worn = [o for o in slot["options"] if o["worn"]]
        assert len(worn) == 1
        assert worn[0]["preview"] == avatar


def test_the_empty_choices_take_off_only_their_own(kid, clock, art_dir) -> None:
    _child, browser = dressed_with_pictures(kid, clock, art_dir)
    page = browser.get(reverse("locker:locker"))
    empty = {
        slot["slot"]: [layer.url for layer in slot["empty_preview"]]
        for slot in page.context["slots"]
    }
    assert empty == {
        "background": [FIGURE, BOOTS, ARMBAND],
        "kit": [TRAINING, HERO_1, BOOTS, ARMBAND],
        "boots": [TRAINING, FIGURE, DEFAULT_BOOTS, ARMBAND],
        "accessory": [TRAINING, FIGURE, BOOTS],
    }


def test_the_heroes_are_shown_dressed_as_now(kid, clock, art_dir) -> None:
    _child, browser = dressed_with_pictures(kid, clock, art_dir)
    page = browser.get(reverse("locker:locker"))
    heroes = {
        e["hero"].content_id: [lay.url for lay in e["preview"]] for e in page.context["heroes"]
    }
    assert heroes == {
        "hero-1": [TRAINING, FIGURE, BOOTS, ARMBAND],
        "hero-2": [
            TRAINING,
            "/static/avatar/figures/kit-green-hero-2.webp",
            BOOTS,
            "/static/avatar/accessories/accessory-armband-hero-2.webp",
        ],
    }


def test_a_choice_without_a_picture_is_a_tile_on_the_avatar(kid, clock, art_dir) -> None:
    _child, browser = dressed_with_pictures(kid, clock, art_dir, xp=680)  # level 7
    page = browser.get(reverse("locker:locker"))
    red = next(
        o for o in slot_of(page, "kit")["options"] if o["item"].content_id == "kit-red-white"
    )
    assert red["unlocked"]
    # No figure of the red-white kit yet: the hero, and the kit named on top.
    assert [(lay.url, lay.name) for lay in red["preview"]] == [
        (TRAINING, "Тренировъчно игрище"),
        (HERO_1, "Герой 1"),
        (None, "Червено-бял екип"),
        (BOOTS, "Черни бутонки"),
        (ARMBAND, "Капитанска лента"),
    ]


def test_without_a_hero_a_choice_is_the_item_alone(kid, clock, art_dir) -> None:
    child, browser = kid
    give_xp(child, clock, 330)
    webp(art_dir / "avatar" / "backgrounds" / "bg-training.webp", (768, 1024))
    browser.post(reverse("locker:wear"), {"slot": "accessory", "item": "accessory-armband"})
    page = browser.get(reverse("locker:locker"))
    assert previews_of(page, "background")["bg-training"] == [TRAINING]


def test_no_unchecked_picture_reaches_a_preview_in_production(
    kid, clock, art_dir, settings
) -> None:
    _child, browser = dressed_with_pictures(kid, clock, art_dir)
    settings.SERVE_UNVERIFIED_CONTENT = False
    html = browser.get(reverse("locker:locker")).content.decode()
    assert "/static/avatar/" not in html
    settings.SERVE_UNVERIFIED_CONTENT = True
    html = browser.get(reverse("locker:locker")).content.decode()
    for url in (TRAINING, NIGHT, FIGURE, BOOTS, ARMBAND, HERO_1):
        assert url in html


# --- The sticker gallery: a layer per open sticker, by :target, no script ------------


def open_three(kid, art_dir, settings):
    """Day 1 and the right answer open two stickers; a third day opens a third."""
    child, browser = kid
    play(browser, "progress:story", {"day": 1})  # Първа стъпка
    play(browser, "progress:quiz", {"day": 1, "option": "b"})  # Пръв верен отговор
    for sticker in ("sticker-first-step", "sticker-first-right", "sticker-whole-season"):
        sticker_picture(art_dir, sticker)
    settings.SERVE_UNVERIFIED_CONTENT = True
    return child, browser


def lightbox(html: str, anchor: str) -> str:
    start = html.index(f'<div id="{anchor}" class="lightbox"')
    return html[start : html.index("</nav>", start)]


def test_an_open_sticker_opens_in_a_layer_with_its_description(
    kid, clock, art_dir, settings
) -> None:
    _child, browser = open_three(kid, art_dir, settings)
    html = browser.get(reverse("locker:locker")).content.decode()
    assert '<a href="#sticker-sticker-first-step" class="sticker">' in html
    layer = lightbox(html, "sticker-sticker-first-step")
    assert 'role="dialog" aria-label="Първа стъпка"' in layer
    assert 'alt="Първа стъпка"' in layer
    description = Reward.objects.get(content_id="sticker-first-step").description
    assert f"<p>{description}</p>" in layer
    # Closing goes back to the album, not to the top of the page.
    assert '<a href="#album" class="button">Затвори</a>' in layer
    assert '<section class="panel" id="album">' in html
    assert "непроверена картинка" in layer  # DEBUG: unchecked, shown with the sign


def test_the_arrows_go_round_the_open_stickers(kid, clock, art_dir, settings) -> None:
    _child, browser = open_three(kid, art_dir, settings)
    page = browser.get(reverse("locker:locker"))
    gallery = [(e["anchor"], e["previous"], e["next"]) for e in page.context["gallery"]]
    first, right = "sticker-sticker-first-step", "sticker-sticker-first-right"
    assert gallery == [(first, right, right), (right, first, first)]
    layer = lightbox(page.content.decode(), first)
    assert f'<a href="#{right}" class="arrow" aria-label="Следващ стикер">' in layer
    assert f'<a href="#{right}" class="arrow" aria-label="Предишен стикер">' in layer


def test_one_open_sticker_has_no_arrows(kid, clock, art_dir, settings) -> None:
    _child, browser = kid
    play(browser, "progress:story", {"day": 1})
    sticker_picture(art_dir, "sticker-first-step")
    settings.SERVE_UNVERIFIED_CONTENT = True
    html = browser.get(reverse("locker:locker")).content.decode()
    layer = lightbox(html, "sticker-sticker-first-step")
    assert 'class="arrow"' not in layer
    assert "Затвори" in layer


def test_locked_and_pictureless_stickers_do_not_open(kid, clock, art_dir, settings) -> None:
    _child, browser = open_three(kid, art_dir, settings)
    (art_dir / "stickers" / "sticker-first-right.webp").unlink()
    html = browser.get(reverse("locker:locker")).content.decode()
    assert 'id="sticker-sticker-whole-season"' not in html  # locked, though pictured
    assert 'id="sticker-sticker-first-right"' not in html  # open, no picture
    assert 'href="#sticker-sticker-first-right"' not in html
    assert html.count('class="lightbox"') == 1


def test_in_production_an_unchecked_sticker_does_not_open(kid, clock, art_dir, settings) -> None:
    _child, browser = open_three(kid, art_dir, settings)
    settings.SERVE_UNVERIFIED_CONTENT = False
    page = browser.get(reverse("locker:locker"))
    assert page.context["gallery"] == []
    assert 'class="lightbox"' not in page.content.decode()
