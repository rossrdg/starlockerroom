"""Slice 7, behaviours 1-12: the catalogue in data/rewards.toml and check_art.

The catalogue is loaded by load_content with the days, all or nothing. A picture
is checked only by `manage.py check_art`, run by the owner; the hash of the file
keeps the check honest.
"""

from __future__ import annotations

import re
import shutil
import sys
from io import StringIO
from pathlib import Path

import pytest
from django.conf import settings as django_settings
from django.contrib import admin
from django.core.management import call_command
from django.core.management.base import CommandError
from PIL import Image, ImageDraw

from apps.accounts import services as accounts_services
from apps.content.loading import EMOJI, ContentError
from apps.content.models import DefaultLayer, Figure, Hero, Reward
from apps.content.rewards import read_rewards
from apps.content.services import check_content, load_content
from apps.locker.models import Locker

pytestmark = pytest.mark.django_db

ROOT = Path(__file__).resolve().parent.parent
REAL = ROOT / "data" / "rewards.toml"

ART = 'art_checked_by = ""\nart_checked_on = ""\nart_hash = ""\n'

HERO = '[[hero]]\nid = "hero-a"\nname = "Първи"\nart = "avatar/hero-a.webp"\n' + ART
ITEM = (
    '[[item]]\nid = "boots-a"\nslot = "boots"\nname = "Екип"\n'
    'unlock = { kind = "level", n = 2 }\nart = "avatar/boots-a.webp"\n' + ART
)
BACKGROUND = (
    '[[item]]\nid = "bg-a"\nslot = "background"\nname = "Фон"\n'
    'unlock = { kind = "level", n = 3 }\nart = "avatar/backgrounds/bg-a.webp"\n' + ART
)
KIT = '[[item]]\nid = "kit-a"\nslot = "kit"\nname = "Екип"\nunlock = { kind = "level", n = 4 }\n'
FIGURE = (
    '[[figure]]\nid = "kit-a-hero-a"\nitem = "kit-a"\nhero = "hero-a"\n'
    'art = "avatar/figures/kit-a-hero-a.webp"\n' + ART
)
ACCESSORY = (
    '[[item]]\nid = "acc-a"\nslot = "accessory"\nname = "Лента"\n'
    'unlock = { kind = "level", n = 5 }\n'
)
ACCESSORY_FIGURE = (
    '[[figure]]\nid = "acc-a-hero-a"\nitem = "acc-a"\nhero = "hero-a"\n'
    'art = "avatar/accessories/acc-a-hero-a.webp"\n' + ART
)
DEFAULT = (
    '[[default]]\nid = "boots-base"\nslot = "boots"\nname = "Основни"\n'
    'art = "avatar/boots-base.webp"\n' + ART
)
STICKER = (
    '[[sticker]]\nid = "sticker-a"\nname = "Стикер"\ndescription = "Описание."\n'
    'unlock = { kind = "days", n = 1 }\nart = "stickers/sticker-a.webp"\n' + ART
)


def webp(path: Path, size: tuple[int, int], *, colour=(200, 30, 30, 255)) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGBA", size, colour).save(path, "WEBP")


@pytest.fixture
def catalogue(settings, tmp_path: Path):
    """A small catalogue in a temporary file, pictures in a temporary static/."""
    settings.ART_DIR = tmp_path / "static"
    settings.ART_DIR.mkdir()
    settings.CONTENT_VIDEO_DIR = tmp_path / "clips"
    settings.REWARDS_PATH = tmp_path / "rewards.toml"

    def write(*parts: str) -> Path:
        settings.REWARDS_PATH.write_text("\n".join(parts), encoding="utf-8")
        return settings.REWARDS_PATH

    write(HERO, ITEM, BACKGROUND, STICKER)
    return write


def rows() -> list[tuple]:
    return [
        *Hero.objects.values_list("content_id", "name", "position", "art", "art_hash"),
        *Reward.objects.values_list("content_id", "kind", "slot", "unlock_kind", "unlock_n"),
    ]


# --- 1: idempotent, and --check writes nothing ---------------------------------------


def test_loading_twice_changes_nothing(catalogue) -> None:
    load_content()
    first = rows()
    load_content()
    assert rows() == first
    assert (Hero.objects.count(), Reward.objects.count()) == (1, 3)


def test_the_check_touches_no_database(catalogue) -> None:
    report = check_content()
    assert (report.heroes, report.items, report.stickers) == (1, 2, 1)
    assert Reward.objects.count() == 0


def test_the_command_counts_the_rewards(catalogue) -> None:
    out = StringIO()
    call_command("load_content", "--check", stdout=out)
    assert "1 героя, 2 предмета, 1 стикера" in out.getvalue()


# --- 2: errors stop everything -------------------------------------------------------


@pytest.mark.parametrize(
    ("parts", "message"),
    [
        ((HERO, HERO.replace("Първи", "Втори")), "already used"),
        ((HERO, ITEM, STICKER.replace('"sticker-a"', '"boots-a"')), "already used"),
        ((HERO, ITEM.replace('slot = "boots"', 'slot = "hat"')), "slot must be one of"),
        ((HERO, ITEM.replace('kind = "level"', 'kind = "goals"')), "unlock.kind must be"),
        ((HERO, ITEM.replace("n = 2", "n = 0")), "unlock.n must be"),
        ((HERO, ITEM.replace("n = 2", "n = 16")), "above the last level"),
        ((HERO, ITEM.replace("n = 2", "n = 1")), "level 1 is no condition"),
        ((HERO, STICKER.replace("n = 1", "n = 31")), "more than the 30 days"),
        ((HERO.replace("name =", 'unlock = { kind = "days", n = 1 }\nname ='),), "a hero has no"),
        ((HERO, ITEM.replace('unlock = { kind = "level", n = 2 }\n', "")), "missing unlock"),
        ((HERO, STICKER.replace('unlock = { kind = "days", n = 1 }\n', "")), "missing unlock"),
        ((HERO, BACKGROUND.replace("avatar/backgrounds/", "avatar/")), "art must be"),
        (
            (HERO, ITEM.replace('"avatar/boots-a.webp"', '"avatar/backgrounds/boots-a.webp"')),
            "art must be",
        ),
        ((HERO, STICKER.replace("stickers/", "avatar/")), "art must be"),
        ((HERO, ITEM.replace("boots-a.webp", "boots-a.png")), "art must be"),
        ((HERO, ITEM.replace("boots-a.webp", "../boots-a.webp")), "art must be"),
        ((HERO, ITEM.replace('id = "boots-a"', 'id = "Kit A"')), "id must be"),
        ((HERO, ITEM.replace("Екип", "Екип \U0001f525")), "emoji"),
        ((HERO, ITEM.replace('art_hash = ""\n', "")), "missing art_hash"),
        ((HERO, ITEM.replace('name = "Екип"', 'name = "Екип"\nprice = 3')), "unknown key"),
        ((HERO, '[[shop]]\nid = "x"\n'), "unknown section"),
        ((ITEM,), "at least one [[hero]]"),
    ],
)
def test_a_broken_catalogue_loads_nothing(catalogue, parts, message) -> None:
    load_content()
    before = rows()
    catalogue(*parts)
    with pytest.raises(ContentError) as error:
        load_content()
    assert any(message in problem for problem in error.value.problems), error.value.problems
    assert rows() == before


def test_every_problem_is_reported_at_once(catalogue) -> None:
    catalogue(HERO, ITEM.replace('slot = "boots"', 'slot = "hat"').replace("n = 2", "n = 0"))
    with pytest.raises(ContentError) as error:
        check_content()
    assert len(error.value.problems) >= 2


def test_a_missing_file_is_an_error(catalogue, settings) -> None:
    settings.REWARDS_PATH.unlink()
    with pytest.raises(ContentError, match="1 problem"):
        check_content()


# --- 3: a reward taken out of the file -----------------------------------------------


def test_a_removed_reward_goes_and_the_childs_choice_stays(catalogue, parent) -> None:
    load_content()
    child, _code = accounts_services.create_child(parent)
    Locker.objects.create(child=child, kit="boots-a")
    catalogue(HERO, BACKGROUND, STICKER)
    load_content()
    assert not Reward.objects.filter(content_id="boots-a").exists()
    assert Locker.objects.get(child=child).kit == "boots-a"


# --- 4: warnings, not errors ---------------------------------------------------------


def test_clips_without_any_video_are_a_warning(catalogue, settings) -> None:
    catalogue(HERO, STICKER.replace('kind = "days"', 'kind = "clips"'))
    report = check_content()
    assert report.rewards.clips_without_videos == ["sticker-a"]
    out = StringIO()
    call_command("load_content", "--check", stdout=out)
    assert "никое дете не може" in out.getvalue()

    settings.CONTENT_VIDEO_DIR.mkdir()  # one video of the real clips is enough
    (settings.CONTENT_VIDEO_DIR / "clip-01-dribble.mp4").write_bytes(b"x")
    assert check_content().rewards.clips_without_videos == []


def test_missing_and_unchecked_pictures_are_warnings(catalogue, settings) -> None:
    webp(settings.ART_DIR / "avatar" / "hero-a.webp", (768, 1024))
    report = check_content()
    assert report.rewards.unchecked_art == ["hero-a"]
    assert set(report.rewards.missing_art) == {"boots-a", "bg-a", "sticker-a"}


# --- 5-7: the admin and the real catalogue -------------------------------------------


def test_the_catalogue_is_read_only_in_the_admin(rf) -> None:
    request = rf.get("/")
    for model in (Hero, Reward):
        model_admin = admin.site._registry[model]
        assert not model_admin.has_add_permission(request)
        assert not model_admin.has_change_permission(request)
        assert not model_admin.has_delete_permission(request)


def test_the_names_have_no_emoji_and_no_digits() -> None:
    # The names a child sees; a hero's name is never shown to a child (code only).
    parsed = read_rewards(REAL, django_settings.GAME)
    names = [r.name for r in parsed.rewards]
    texts = names + [r.description for r in parsed.rewards] + [h.name for h in parsed.heroes]
    assert not [text for text in texts if EMOJI.search(text)]
    assert not [name for name in names if re.search(r"\d", name)]


def test_the_real_catalogue_follows_the_rules() -> None:
    """Rules, not counts: a new colour of kit on any level 2-12 passes unchanged."""
    parsed = read_rewards(REAL, django_settings.GAME)
    items = parsed.items
    assert {item.unlock_kind for item in items} == {"level"}
    assert {item.unlock_n for item in items} == set(range(2, 13))
    pictured = [item.content_id for item in items if item.slot in ("kit", "accessory")]
    heroes = [hero.content_id for hero in parsed.heroes]
    assert sorted((f.item, f.hero) for f in parsed.figures) == sorted(
        (item, hero) for item in pictured for hero in heroes
    )
    assert all(f.content_id == f"{f.item}-{f.hero}" for f in parsed.figures)


def test_the_first_catalogue_is_the_one_decided() -> None:
    parsed = read_rewards(REAL, django_settings.GAME)
    assert [(h.content_id, h.art.art) for h in parsed.heroes] == [
        ("hero-1", "avatar/hero-1.webp"),
        ("hero-2", "avatar/hero-2.webp"),
    ]
    # Kits and accessories come and go through scripts/art.py: their number is
    # whatever rewards.toml says, each with a figure for every hero (below).
    pictured = [i for i in parsed.items if i.slot in ("kit", "accessory")]
    assert len(parsed.figures) == len(pictured) * len(parsed.heroes)
    stickers = {(s.unlock_kind, s.unlock_n) for s in parsed.stickers}
    assert len(parsed.stickers) == 16
    assert stickers == {
        *(("days", n) for n in (1, 3, 7, 14, 21, 30)),
        *(("streak", n) for n in (3, 7, 14, 21)),
        *(("quiz_correct", n) for n in (1, 5, 10, 20)),
        *(("habits", n) for n in (5, 15)),
    }


def test_the_real_catalogue_loads() -> None:
    parsed = read_rewards(REAL, django_settings.GAME)
    load_content()
    assert (Hero.objects.count(), Reward.objects.count(), Figure.objects.count()) == (
        len(parsed.heroes),
        len(parsed.items) + len(parsed.stickers),
        len(parsed.figures),
    )
    assert Hero.objects.count() == 2
    assert Reward.objects.filter(kind=Reward.STICKER).count() == 16


def test_a_kit_added_by_the_art_script_loads_and_breaks_nothing(
    tmp_path, settings, monkeypatch
) -> None:
    """What Rosen does for a new kit (art-checklist), on a copy of the catalogue."""
    sys.path.insert(0, str(ROOT / "scripts"))
    import art

    (tmp_path / "data").mkdir()
    shutil.copy(REAL, tmp_path / "data" / "rewards.toml")
    pictures = []
    for hero in ("hero-1", "hero-2"):
        stand_in = Image.new("RGBA", (768, 1024), (0, 0, 0, 0))
        draw = ImageDraw.Draw(stand_in)
        for box in (
            (330, 80, 450, 380),
            (300, 390, 480, 700),
            (320, 700, 380, 960),
            (400, 700, 460, 960),
        ):
            draw.rectangle(box, fill=(230, 160, 140, 255))
        model = tmp_path / "static" / "avatar" / f"{hero}.webp"
        model.parent.mkdir(parents=True, exist_ok=True)
        stand_in.save(model, "WEBP")
        dressed = Image.new("RGB", (768, 1024), (255, 0, 255))
        dressed.paste(stand_in, (0, 0), stand_in)
        ImageDraw.Draw(dressed).rectangle((300, 390, 480, 700), fill=(30, 60, 200))
        path = tmp_path / f"{hero}.png"
        dressed.save(path)
        pictures.append(f"{hero}={path}")
    monkeypatch.setattr(art, "final_checks", lambda root: [])
    args = ["kit", "kit-test-blue", "--name", "Пробен екип", "--level", "9", *pictures]
    assert art.main(args, root=tmp_path) == 0

    settings.REWARDS_PATH = tmp_path / "data" / "rewards.toml"
    before = read_rewards(REAL, django_settings.GAME)
    load_content()
    assert Reward.objects.filter(kind=Reward.ITEM).count() == len(before.items) + 1
    assert Figure.objects.count() == len(before.figures) + 2
    kit = Reward.objects.get(content_id="kit-test-blue")
    assert (kit.slot, kit.unlock_n) == ("kit", 9)
    assert not Figure.objects.filter(item=kit).exclude(art_checked_by="").exists()


# --- 8-12: check_art -------------------------------------------------------------------


def test_check_art_signs_the_picture_and_touches_nothing_else(catalogue, settings, clock) -> None:
    text = HERO.replace('name = "Първи"', 'name = "Първи"  # ИМЕ: чернова')
    catalogue(text, ITEM, BACKGROUND, STICKER)
    before = settings.REWARDS_PATH.read_text(encoding="utf-8")
    webp(settings.ART_DIR / "avatar" / "boots-a.webp", (768, 1024))
    call_command("check_art", "boots-a", "--by", "Росен", stdout=StringIO())

    after = settings.REWARDS_PATH.read_text(encoding="utf-8")
    changed = [
        (old, new)
        for old, new in zip(before.splitlines(), after.splitlines(), strict=True)
        if old != new
    ]
    assert [new.split(" = ")[0] for _old, new in changed] == [
        "art_checked_by",
        "art_checked_on",
        "art_hash",
    ]
    assert 'art_checked_by = "Росен"' in after
    assert "# ИМЕ: чернова" in after
    assert b"\r\n" not in settings.REWARDS_PATH.read_bytes()
    item = Reward.objects.get(content_id="boots-a")
    assert item.art_is_checked
    assert not Hero.objects.get(content_id="hero-a").art_is_checked


def test_check_art_refuses_a_picture_that_is_not_there(catalogue) -> None:
    with pytest.raises(CommandError, match="Липсва файл"):
        call_command("check_art", "boots-a", "--by", "Росен")
    with pytest.raises(CommandError, match="Няма герой"):
        call_command("check_art", "nobody", "--by", "Росен")
    with pytest.raises(CommandError, match="Нужни са"):
        call_command("check_art", "boots-a")


def test_a_changed_file_is_unchecked_again(catalogue, settings, clock) -> None:
    path = settings.ART_DIR / "avatar" / "boots-a.webp"
    webp(path, (768, 1024))
    call_command("check_art", "boots-a", "--by", "Росен", stdout=StringIO())
    assert Reward.objects.get(content_id="boots-a").art_is_checked
    webp(path, (768, 1024), colour=(30, 200, 30, 255))
    assert not Reward.objects.get(content_id="boots-a").art_is_checked
    assert check_content().rewards.unchecked_art == ["boots-a"]


def test_check_art_missing_is_the_artists_worklist(catalogue, settings, clock) -> None:
    webp(settings.ART_DIR / "avatar" / "boots-a.webp", (768, 1024))
    call_command("check_art", "boots-a", "--by", "Росен", stdout=StringIO())
    webp(settings.ART_DIR / "avatar" / "hero-a.webp", (768, 1024))
    out = StringIO()
    call_command("check_art", "--missing", stdout=out)
    text = out.getvalue()
    assert "hero-a: static/avatar/hero-a.webp - не е проверена (768x1024, прозрачен фон" in text
    assert "bg-a: static/avatar/backgrounds/bg-a.webp - липсва (768x1024, без прозрачност)" in text
    assert "sticker-a: static/stickers/sticker-a.webp - липсва (512x512" in text
    assert "boots-a" not in text
    assert "Общо 3 от 4 картинки чакат." in text


def test_check_art_stops_on_a_broken_catalogue(catalogue) -> None:
    catalogue(ITEM)
    with pytest.raises(CommandError, match="Поправи файловете"):
        call_command("check_art", "--missing", stderr=StringIO())


#: A call, not a mention: call_command("check_art", ...) or ["manage.py", "check_art"].
CALL = re.compile(r"""["']check_art["']""")


def test_nothing_but_the_owner_calls_check_art() -> None:
    """CLAUDE.md: only the owner marks a picture checked. No code, script or hook runs it.

    Mentions in help texts are fine; a call from code is not. Claude Code is
    denied the command in .claude/settings.json, like verify_content.
    """
    deny = (ROOT / ".claude" / "settings.json").read_text(encoding="utf-8")
    assert "Bash(*check_art*)" in deny
    assert "Bash(*verify_content*)" in deny
    offenders = []
    for folder in ("apps", "config", "scripts", ".github", ".claude"):
        for path in sorted((ROOT / folder).rglob("*")):
            if not path.is_file() or path.suffix not in {".py", ".yml", ".yaml", ".json", ".toml"}:
                continue
            if path.name == "check_art.py":
                continue
            if CALL.search(path.read_text(encoding="utf-8", errors="replace")):
                offenders.append(str(path.relative_to(ROOT)))
    assert offenders == []


# --- Kits as figures -----------------------------------------------------------------


def test_a_kit_is_its_figures(catalogue) -> None:
    catalogue(HERO, KIT, FIGURE)
    load_content()
    figure = Figure.objects.get()
    assert (figure.item.content_id, figure.hero.content_id) == ("kit-a", "hero-a")
    assert figure.name == "Екип"
    assert Reward.objects.get(content_id="kit-a").art == ""
    assert check_content().figures == 1


@pytest.mark.parametrize(
    ("parts", "message"),
    [
        ((HERO, KIT), "kit kit-a has no [[figure]] for hero-a"),
        (
            (HERO, KIT.replace("n = 4 }\n", 'n = 4 }\nart = "avatar/kit-a.webp"\n'), FIGURE),
            "no art of its own",
        ),
        (
            (HERO, KIT, FIGURE, FIGURE.replace('id = "kit-a-hero-a"', 'id = "kit-a-again"')),
            "a second figure",
        ),
        (
            (HERO, ITEM, FIGURE.replace('item = "kit-a"', 'item = "boots-a"')),
            "only those have figures",
        ),
        ((HERO, KIT, FIGURE.replace('item = "kit-a"', 'item = "kit-z"')), "is not an item"),
        ((HERO, KIT, FIGURE.replace('hero = "hero-a"', 'hero = "hero-z"')), "is not a hero"),
        ((HERO, KIT, FIGURE.replace("avatar/figures/", "avatar/")), "art must be avatar/figures/"),
        (
            (HERO, KIT, FIGURE.replace('hero = "hero-a"', 'hero = "hero-a"\nname = "x"')),
            "unknown key name",
        ),
        ((HERO, KIT, FIGURE.replace('id = "kit-a-hero-a"', 'id = "hero-a"')), "already used"),
    ],
)
def test_a_broken_figure_loads_nothing(catalogue, parts, message) -> None:
    catalogue(*parts)
    with pytest.raises(ContentError) as error:
        load_content()
    assert any(message in problem for problem in error.value.problems), error.value.problems
    assert not Reward.objects.exists()


def test_a_figure_is_checked_like_any_picture(catalogue, settings, clock) -> None:
    catalogue(HERO, KIT, FIGURE)
    webp(settings.ART_DIR / "avatar" / "figures" / "kit-a-hero-a.webp", (768, 1024))
    out = StringIO()
    call_command("check_art", "--missing", stdout=out)
    text = out.getvalue()
    assert "kit-a-hero-a: static/avatar/figures/kit-a-hero-a.webp - не е проверена" in text
    assert "героят облечен" in text
    assert "kit-a:" not in text  # the kit itself has no picture
    with pytest.raises(CommandError, match="по фигурите си"):
        call_command("check_art", "kit-a", "--by", "Росен")
    call_command("check_art", "kit-a-hero-a", "--by", "Росен", stdout=StringIO())
    assert Figure.objects.get().art_is_checked
    assert check_content().rewards.unchecked_art == []


# --- Defaults (the boots while the slot is empty) ------------------------------------


def test_a_default_loads_and_is_not_a_reward(catalogue) -> None:
    catalogue(HERO, DEFAULT)
    load_content()
    default = DefaultLayer.objects.get()
    assert (default.content_id, default.slot, default.name) == ("boots-base", "boots", "Основни")
    assert not Reward.objects.exists()


@pytest.mark.parametrize(
    ("parts", "message"),
    [
        ((HERO, DEFAULT.replace('slot = "boots"', 'slot = "kit"')), "slot must be one of boots"),
        ((HERO, DEFAULT, DEFAULT.replace('"boots-base"', '"boots-other"')), "a second default"),
        (
            (HERO, DEFAULT.replace("name =", 'unlock = { kind = "level", n = 2 }\nname =')),
            "no unlock",
        ),
        (
            (HERO, DEFAULT.replace("avatar/boots-base", "stickers/boots-base")),
            "art must be avatar/",
        ),
        ((HERO, DEFAULT.replace('id = "boots-base"', 'id = "hero-a"')), "already used"),
    ],
)
def test_a_broken_default_loads_nothing(catalogue, parts, message) -> None:
    catalogue(*parts)
    with pytest.raises(ContentError) as error:
        load_content()
    assert any(message in problem for problem in error.value.problems), error.value.problems


def test_a_default_is_checked_like_any_picture(catalogue, settings, clock) -> None:
    catalogue(HERO, DEFAULT)
    out = StringIO()
    call_command("check_art", "--missing", stdout=out)
    assert "boots-base: static/avatar/boots-base.webp - липсва" in out.getvalue()
    webp(settings.ART_DIR / "avatar" / "boots-base.webp", (768, 1024))
    call_command("check_art", "boots-base", "--by", "Росен", stdout=StringIO())
    assert DefaultLayer.objects.get().art_is_checked


def test_the_real_catalogue_has_default_boots_and_no_white_reward() -> None:
    parsed = read_rewards(REAL, django_settings.GAME)
    assert [(d.content_id, d.slot) for d in parsed.defaults] == [("boots-default", "boots")]
    boots = [r.content_id for r in parsed.items if r.slot == "boots"]
    assert "boots-white" not in boots
    assert "boots-black" in boots


# --- Accessories: one [[figure]] per hero, in avatar/accessories/ --------------------


def test_an_accessory_is_its_figures(catalogue) -> None:
    catalogue(HERO, ACCESSORY, ACCESSORY_FIGURE)
    load_content()
    figure = Figure.objects.get()
    assert (figure.item.content_id, figure.hero.content_id) == ("acc-a", "hero-a")
    assert figure.art == "avatar/accessories/acc-a-hero-a.webp"
    assert Reward.objects.get(content_id="acc-a").art == ""


@pytest.mark.parametrize(
    ("parts", "message"),
    [
        (
            (HERO, ACCESSORY.replace("n = 5 }\n", 'n = 5 }\nart = "avatar/acc-a.webp"\n' + ART)),
            "the accessory has no art of its own",
        ),
        ((HERO, ACCESSORY), "accessory acc-a has no [[figure]] for hero-a"),
        (
            (HERO, ACCESSORY, ACCESSORY_FIGURE.replace("avatar/accessories/", "avatar/figures/")),
            "art must be avatar/accessories/",
        ),
        ((HERO, KIT, FIGURE.replace("avatar/figures/", "avatar/accessories/")), "art must be"),
        (
            (HERO, BACKGROUND, ACCESSORY_FIGURE.replace('item = "acc-a"', 'item = "bg-a"')),
            "only those have figures",
        ),
        (
            (HERO, STICKER, ACCESSORY_FIGURE.replace('item = "acc-a"', 'item = "sticker-a"')),
            "is not an item",
        ),
    ],
)
def test_a_broken_accessory_loads_nothing(catalogue, parts, message) -> None:
    catalogue(*parts)
    with pytest.raises(ContentError) as error:
        load_content()
    assert any(message in problem for problem in error.value.problems), error.value.problems
    assert not Reward.objects.exists()


def test_an_accessory_is_checked_by_its_figures(catalogue, settings, clock) -> None:
    catalogue(HERO, ACCESSORY, ACCESSORY_FIGURE)
    webp(settings.ART_DIR / "avatar" / "accessories" / "acc-a-hero-a.webp", (768, 1024))
    out = StringIO()
    call_command("check_art", "--missing", stdout=out)
    text = out.getvalue()
    assert "acc-a-hero-a: static/avatar/accessories/acc-a-hero-a.webp - не е проверена" in text
    assert "само аксесоарът, на мястото си върху този герой" in text
    assert "acc-a:" not in text
    with pytest.raises(CommandError, match="аксесоарът се проверяват по фигурите си"):
        call_command("check_art", "acc-a", "--by", "Росен")
    call_command("check_art", "acc-a-hero-a", "--by", "Росен", stdout=StringIO())
    assert Figure.objects.get().art_is_checked


def test_the_real_accessories_are_drawn_per_hero() -> None:
    parsed = read_rewards(REAL, django_settings.GAME)
    accessories = [i.content_id for i in parsed.items if i.slot == "accessory"]
    assert accessories == ["accessory-armband", "accessory-gloves"]
    assert all(not i.art.art for i in parsed.items if i.slot == "accessory")
    assert sorted(f.art.art for f in parsed.figures if f.item in accessories) == [
        f"avatar/accessories/{item}-{hero}.webp"
        for item in accessories
        for hero in ("hero-1", "hero-2")
    ]  # checked or not is Rosen's call (check_art), never the catalogue test's


def test_the_missing_list_has_the_four_accessory_pictures(settings, tmp_path) -> None:
    settings.ART_DIR = tmp_path / "static"  # the real catalogue, no pictures yet
    load_content()
    out = StringIO()
    call_command("check_art", "--missing", stdout=out)
    lines = [line for line in out.getvalue().splitlines() if line.startswith("accessory-")]
    assert [line.split(":")[0] for line in lines] == [
        "accessory-armband-hero-1",
        "accessory-armband-hero-2",
        "accessory-gloves-hero-1",
        "accessory-gloves-hero-2",
    ]
    assert all("(768x1024, прозрачен фон, само аксесоарът" in line for line in lines)
