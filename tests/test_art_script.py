"""Slice 7 (kits as figures), behaviours 13-22: scripts/art.py.

No database and no Django: the script works on a copy of the repository layout
in a temporary folder. The final checks (check_images and load_content --check)
are replaced where a test is about something else, and tested on their own.
"""

from __future__ import annotations

import hashlib
import shutil
import sys
import tomllib
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import art  # noqa: E402
import check_images  # noqa: E402

REAL_FINAL_CHECKS = art.final_checks
MAGENTA = (255, 0, 255)
SKIN = (230, 160, 140)
RED_KIT = (200, 30, 40)
CHEEK = (240, 150, 160)


def figure(size=(768, 1024), *, shift=0, background=MAGENTA, colour=(40, 150, 70)) -> Image.Image:
    """A stand-in for a hero: head, body and two legs, on ``background``."""
    w, _h = size
    k = w / 768
    image = Image.new("RGBA", size, (*background, 255) if background else (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)

    def box(x0, y0, x1, y1, fill):
        draw.rectangle([(x0 + shift) * k, y0 * k, (x1 + shift) * k, y1 * k], fill=(*fill, 255))

    box(330, 80, 450, 380, SKIN)  # head
    box(300, 390, 480, 700, colour)  # body
    box(320, 700, 380, 960, colour)  # left leg
    box(400, 700, 460, 960, colour)  # right leg
    return image


@pytest.fixture
def repo(tmp_path: Path, monkeypatch) -> Path:
    """static/ with both heroes as models, data/rewards.toml from the real one."""
    (tmp_path / "data").mkdir()
    shutil.copy(ROOT / "data" / "rewards.toml", tmp_path / "data" / "rewards.toml")
    for hero in ("hero-1", "hero-2"):
        path = tmp_path / "static" / "avatar" / f"{hero}.webp"
        path.parent.mkdir(parents=True, exist_ok=True)
        figure(background=None).save(path, "WEBP")
    monkeypatch.setattr(art, "final_checks", lambda root: [])
    return tmp_path


def source(tmp_path: Path, name: str, image: Image.Image) -> str:
    path = tmp_path / name
    image.convert("RGB").save(path)
    return str(path)


def catalogue(repo: Path) -> dict:
    return tomllib.loads((repo / "data" / "rewards.toml").read_text(encoding="utf-8"))


# --- 13: magenta out, everything else in -------------------------------------------


def test_magenta_goes_and_skin_red_and_cheeks_stay() -> None:
    image = Image.new("RGB", (5, 1))
    for x, colour in enumerate([MAGENTA, SKIN, RED_KIT, CHEEK, (255, 255, 255)]):
        image.putpixel((x, 0), colour)
    keyed = art.key_out_magenta(image)
    assert keyed.getpixel((0, 0))[3] == 0
    for x, colour in enumerate([SKIN, RED_KIT, CHEEK, (255, 255, 255)], start=1):
        assert keyed.getpixel((x, 0)) == (*colour, 255)


def test_an_edge_pixel_loses_its_magenta() -> None:
    green = (40, 150, 70)
    half = tuple(round((a + b) / 2) for a, b in zip(green, MAGENTA, strict=True))
    image = Image.new("RGB", (1, 1), half)
    r, _g, b, a = art.key_out_magenta(image).getpixel((0, 0))
    assert 0 < a < 255
    assert r < 120 and b < 140  # no pink halo


def test_a_transparent_picture_is_kept_as_it_is() -> None:
    image = figure(background=None)
    assert art.key_out_magenta(image).tobytes() == image.tobytes()


# --- 14: size, ratio, budget -------------------------------------------------------


def test_a_bigger_picture_of_the_same_ratio_is_scaled(tmp_path: Path) -> None:
    path = source(tmp_path, "big.png", figure((864, 1152)))
    prepared = art.prepare(Path(path), art.LAYER)
    assert prepared.size == (768, 1024)
    assert prepared.getpixel((5, 5))[3] == 0


@pytest.mark.parametrize(
    ("size", "target"), [((1024, 1024), (768, 1024)), ((600, 800), (512, 512))]
)
def test_a_wrong_ratio_is_refused(tmp_path: Path, size, target) -> None:
    path = source(tmp_path, "wrong.png", Image.new("RGB", size, MAGENTA))
    with pytest.raises(art.ArtError, match="ще се изкриви"):
        art.prepare(Path(path), target)


def test_the_file_fits_the_budget() -> None:
    data = art.encode(figure(background=None), art.BUDGET["avatar"])
    assert len(data) <= art.BUDGET["avatar"]


# --- 15: the figure stands where the model stands ------------------------------------


def test_a_figure_that_stands_like_the_model_passes(tmp_path: Path, repo: Path) -> None:
    model = repo / "static" / "avatar" / "hero-1.webp"
    assert art.check_stance(figure(shift=5, background=None), model, "x") is None


def test_a_moved_figure_is_refused_with_how_far(repo: Path) -> None:
    model = repo / "static" / "avatar" / "hero-1.webp"
    problem = art.check_stance(figure(shift=30, background=None), model, "kit-x за hero-1")
    assert problem is not None
    assert "средата с +30 px" in problem


def test_without_a_model_there_is_nothing_to_compare(tmp_path: Path) -> None:
    assert art.check_stance(figure(background=None), tmp_path / "none.webp", "x") is None


# --- 16-17: kit ------------------------------------------------------------------------


def test_a_new_kit_is_two_files_and_three_blocks(tmp_path: Path, repo: Path, capsys) -> None:
    before = (repo / "data" / "rewards.toml").read_text(encoding="utf-8")
    one = source(tmp_path, "blue1.png", figure((864, 1152)))
    two = source(tmp_path, "blue2.png", figure((864, 1152), shift=4))
    code = art.main(
        ["kit", "kit-blue", "--name", "Син екип", "--level", "6", f"hero-1={one}", f"hero-2={two}"],
        root=repo,
    )
    assert code == 0, capsys.readouterr().err
    for hero in ("hero-1", "hero-2"):
        path = repo / "static" / "avatar" / "figures" / f"kit-blue-{hero}.webp"
        with Image.open(path) as written:
            assert (written.size, written.format) == ((768, 1024), "WEBP")

    after = (repo / "data" / "rewards.toml").read_text(encoding="utf-8")
    assert after.startswith(before)
    assert b"\r\n" not in (repo / "data" / "rewards.toml").read_bytes()
    data = catalogue(repo)
    kit = next(item for item in data["item"] if item["id"] == "kit-blue")
    assert kit == {
        "id": "kit-blue",
        "slot": "kit",
        "name": "Син екип",
        "unlock": {"kind": "level", "n": 6},
    }
    figures = [f for f in data["figure"] if f["item"] == "kit-blue"]
    assert [(f["id"], f["hero"]) for f in figures] == [
        ("kit-blue-hero-1", "hero-1"),
        ("kit-blue-hero-2", "hero-2"),
    ]
    assert {f["art_checked_by"] for f in figures} == {""}  # 19: never checked
    assert {f["art_hash"] for f in figures} == {""}
    assert check_images.check_static(repo / "static") == []


def test_a_kit_needs_a_figure_for_every_hero(tmp_path: Path, repo: Path) -> None:
    one = source(tmp_path, "blue1.png", figure())
    code = art.main(
        ["kit", "kit-blue", "--name", "Син", "--level", "6", f"hero-1={one}"], root=repo
    )
    assert code == 1
    assert not (repo / "static" / "avatar" / "figures").exists()


@pytest.mark.parametrize(
    ("extra", "message"),
    [
        (["--level", "6"], "нужни са --name и --level"),
        (["--name", "Син"], "нужни са --name и --level"),
        (["--name", "Син екип 2", "--level", "6"], "без цифри"),
        (["--name", 'Син "екип"', "--level", "6"], "без кавички"),
    ],
)
def test_a_new_kit_needs_a_good_name_and_a_level(
    tmp_path: Path, repo: Path, capsys, extra, message
) -> None:
    one = source(tmp_path, "a.png", figure())
    two = source(tmp_path, "b.png", figure())
    code = art.main(["kit", "kit-blue", *extra, f"hero-1={one}", f"hero-2={two}"], root=repo)
    assert code == 1
    assert message in capsys.readouterr().err


def test_a_kit_already_in_the_catalogue_only_gets_its_files(tmp_path: Path, repo: Path) -> None:
    before = (repo / "data" / "rewards.toml").read_text(encoding="utf-8")
    one = source(tmp_path, "a.png", figure())
    two = source(tmp_path, "b.png", figure())
    assert art.main(["kit", "kit-green", f"hero-1={one}", f"hero-2={two}"], root=repo) == 0
    assert (repo / "data" / "rewards.toml").read_text(encoding="utf-8") == before
    assert (repo / "static" / "avatar" / "figures" / "kit-green-hero-2.webp").is_file()
    # Its name and level are changed in rewards.toml, not here.
    code = art.main(
        ["kit", "kit-green", "--name", "Друг", f"hero-1={one}", f"hero-2={two}", "--replace"],
        root=repo,
    )
    assert code == 1


def test_an_existing_file_is_replaced_only_when_asked(tmp_path: Path, repo: Path, capsys) -> None:
    one = source(tmp_path, "a.png", figure())
    two = source(tmp_path, "b.png", figure())
    args = ["kit", "kit-green", f"hero-1={one}", f"hero-2={two}"]
    assert art.main(args, root=repo) == 0
    path = repo / "static" / "avatar" / "figures" / "kit-green-hero-1.webp"
    first = path.read_bytes()
    redder = source(tmp_path, "c.png", figure(colour=RED_KIT))
    other = ["kit", "kit-green", f"hero-1={redder}", f"hero-2={two}"]
    assert art.main(other, root=repo) == 1
    assert "--replace" in capsys.readouterr().err
    assert path.read_bytes() == first
    assert art.main([*other, "--replace"], root=repo) == 0
    assert path.read_bytes() != first


def test_a_figure_out_of_place_stops_the_whole_kit(tmp_path: Path, repo: Path, capsys) -> None:
    one = source(tmp_path, "a.png", figure())
    moved = source(tmp_path, "b.png", figure(shift=40))
    code = art.main(
        ["kit", "kit-blue", "--name", "Син", "--level", "6", f"hero-1={one}", f"hero-2={moved}"],
        root=repo,
    )
    assert code == 1
    assert "не стои като образеца" in capsys.readouterr().err
    assert not list((repo / "static" / "avatar").glob("figures/*.webp"))
    assert 'id = "kit-blue"' not in (repo / "data" / "rewards.toml").read_text(encoding="utf-8")


# --- 18: hero, layer, sticker ----------------------------------------------------------


def test_a_layer_goes_where_the_catalogue_says(tmp_path: Path, repo: Path) -> None:
    background = Image.new("RGB", (768, 1024), (30, 90, 50))
    pitch = source(tmp_path, "pitch.png", background)
    assert art.main(["layer", "bg-training", pitch], root=repo) == 0
    with Image.open(repo / "static" / "avatar" / "backgrounds" / "bg-training.webp") as written:
        assert written.mode == "RGBA" or written.getextrema()
    assert check_images.check_static(repo / "static") == []


def test_a_sticker_is_square(tmp_path: Path, repo: Path) -> None:
    square = Image.new("RGB", (1024, 1024), MAGENTA)
    ImageDraw.Draw(square).ellipse([200, 200, 800, 800], fill=(250, 200, 40))
    path = source(tmp_path, "spark.png", square)
    assert art.main(["sticker", "sticker-spark", path], root=repo) == 0
    with Image.open(repo / "static" / "stickers" / "sticker-spark.webp") as written:
        assert written.size == (512, 512)


def test_a_hero_is_compared_with_the_other_hero(tmp_path: Path, repo: Path, capsys) -> None:
    moved = source(tmp_path, "h.png", figure(shift=40))
    assert art.main(["hero", "hero-2", moved, "--replace"], root=repo) == 1
    assert "образеца hero-1.webp" in capsys.readouterr().err
    good = source(tmp_path, "g.png", figure(shift=3))
    assert art.main(["hero", "hero-2", good, "--replace"], root=repo) == 0


@pytest.mark.parametrize(
    "args",
    [
        ["layer", "kit-green", "x.png"],  # a kit is figures
        ["layer", "sticker-spark", "x.png"],
        ["sticker", "accessory-gloves", "x.png"],
        ["hero", "hero-9", "x.png"],
    ],
)
def test_the_wrong_kind_is_refused(repo: Path, capsys, args) -> None:
    assert art.main(args, root=repo) == 1
    assert "не е" in capsys.readouterr().err


# --- 20: the final checks undo the run -----------------------------------------------


def test_failing_checks_take_everything_back(
    tmp_path: Path, repo: Path, monkeypatch, capsys
) -> None:
    before = (repo / "data" / "rewards.toml").read_text(encoding="utf-8")
    monkeypatch.setattr(art, "final_checks", lambda root: ["load_content --check: нещо"])
    one = source(tmp_path, "a.png", figure())
    two = source(tmp_path, "b.png", figure())
    code = art.main(
        ["kit", "kit-blue", "--name", "Син", "--level", "6", f"hero-1={one}", f"hero-2={two}"],
        root=repo,
    )
    assert code == 1
    assert "Нищо от това пускане не остана." in capsys.readouterr().err
    assert (repo / "data" / "rewards.toml").read_text(encoding="utf-8") == before
    assert not list((repo / "static").rglob("kit-blue-*"))


def test_the_final_checks_find_a_bad_file(repo: Path, monkeypatch) -> None:
    import subprocess

    calls = []

    class Done:
        returncode = 1
        stderr = "1 problem(s)"
        stdout = ""

    def fake_run(command, **kwargs):
        calls.append((command, kwargs))
        return Done()

    monkeypatch.setattr(subprocess, "run", fake_run)
    Image.new("RGB", (10, 10)).save(repo / "static" / "avatar" / "small.webp", "WEBP")
    problems = REAL_FINAL_CHECKS(repo)
    assert any("768x1024" in p for p in problems)
    assert any(p.startswith("load_content --check") for p in problems)
    command, kwargs = calls[0]
    assert command[1:] == ["manage.py", "load_content", "--check"]
    assert kwargs["encoding"] == "utf-8"  # 21: explicit, also on Windows
    # ...and the child writes UTF-8 too: on Windows, to a pipe, it would write cp1252.
    assert kwargs["env"]["PYTHONUTF8"] == "1"
    assert kwargs["env"]["PYTHONIOENCODING"] == "utf-8"


def test_the_real_check_runs_with_cyrillic_output_in_a_cp1252_world(repo: Path) -> None:
    """The bug as it happened on Windows: the child's stdout encoding was cp1252.

    PYTHONIOENCODING in the parent's environment stands for the Windows default;
    the fix must win over it.
    """
    import os
    import subprocess

    shutil.copy(ROOT / "manage.py", repo / "manage.py")
    env = {**os.environ, "PYTHONIOENCODING": "cp1252"}
    probe = subprocess.run(
        [sys.executable, "-c", "print('проба')"],
        capture_output=True,
        env=env,
        check=False,
    )
    assert probe.returncode != 0  # the trap is real: cp1252 cannot print Cyrillic

    os.environ["PYTHONIOENCODING"] = "cp1252"
    try:
        problems = REAL_FINAL_CHECKS(ROOT)
    finally:
        del os.environ["PYTHONIOENCODING"]
    assert not [p for p in problems if "UnicodeEncodeError" in p]


# --- boots: what is new at the feet of hero-1 in socks -------------------------------


def with_boots(image: Image.Image, colour=(220, 180, 40)) -> Image.Image:
    """The same figure with a pair of boots drawn at the feet (an edit, not a new picture)."""
    dressed = image.copy()
    draw = ImageDraw.Draw(dressed)
    draw.rectangle([300, 905, 392, 975], fill=(*colour, 255))
    draw.rectangle([388, 905, 480, 975], fill=(*colour, 255))
    return dressed


def test_boots_are_what_is_new_at_the_feet(tmp_path: Path, repo: Path) -> None:
    dressed = source(tmp_path, "gold.png", with_boots(figure()))
    assert art.main(["boots", "boots-gold", dressed], root=repo) == 0
    with Image.open(repo / "static" / "avatar" / "boots-gold.webp") as written:
        layer = written.convert("RGBA")
    assert layer.size == (768, 1024)
    assert layer.getpixel((340, 950))[3] > 200  # a boot
    assert layer.getpixel((350, 760))[3] == 0  # the leg above stays the hero's
    assert layer.getpixel((390, 300))[3] == 0  # the head
    assert check_images.check_static(repo / "static") == []


def test_default_boots_are_made_the_same_way(tmp_path: Path, repo: Path) -> None:
    dressed = source(tmp_path, "white.png", with_boots(figure(), colour=(245, 245, 245)))
    assert art.main(["boots", "boots-default", dressed], root=repo) == 0
    assert (repo / "static" / "avatar" / "boots-default.webp").is_file()


def test_boots_on_a_different_figure_are_refused(tmp_path: Path, repo: Path, capsys) -> None:
    other = source(tmp_path, "other.png", with_boots(figure(shift=40)))
    assert art.main(["boots", "boots-gold", other], root=repo) == 1
    assert "не е наредена с героя" in capsys.readouterr().err
    assert not (repo / "static" / "avatar" / "boots-gold.webp").exists()


def test_a_picture_without_boots_is_refused(tmp_path: Path, repo: Path, capsys) -> None:
    same = source(tmp_path, "same.png", figure())
    assert art.main(["boots", "boots-gold", same], root=repo) == 1
    assert "няма обувки" in capsys.readouterr().err


def test_boots_need_the_hero_in_socks_first(tmp_path: Path, repo: Path, capsys) -> None:
    (repo / "static" / "avatar" / "hero-1.webp").unlink()
    dressed = source(tmp_path, "gold.png", with_boots(figure()))
    assert art.main(["boots", "boots-gold", dressed], root=repo) == 1
    assert "героят по чорапи" in capsys.readouterr().err


def test_boots_on_the_second_hero(tmp_path: Path, repo: Path) -> None:
    dressed = source(tmp_path, "gold.png", with_boots(figure()))
    assert art.main(["boots", "boots-gold", dressed, "--hero", "hero-2"], root=repo) == 0


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (["boots", "kit-green", "x.png"], "не е обувки"),
        (["boots", "accessory-gloves", "x.png"], "не е обувки"),
        (["layer", "boots-gold", "x.png"], "art.py boots"),
        (["layer", "boots-default", "x.png"], "art.py boots"),
    ],
)
def test_boots_only_through_the_boots_command(repo: Path, capsys, args, message) -> None:
    assert art.main(args, root=repo) == 1
    assert message in capsys.readouterr().err


def test_white_boots_on_white_socks_have_no_holes(tmp_path: Path, repo: Path) -> None:
    """The bug on the phone: a white boot as white as the sock let the sock of
    another figure show through. The boot is filled from its top edge down."""
    white = (245, 245, 245)
    socks = figure(background=None, colour=white)
    socks.save(repo / "static" / "avatar" / "hero-1.webp", "WEBP", lossless=True)
    dressed = with_boots(figure(colour=white), colour=white)
    draw = ImageDraw.Draw(dressed)
    draw.rectangle([300, 905, 480, 910], fill=(30, 30, 40, 255))  # only the edge differs
    draw.rectangle([300, 970, 480, 975], fill=(30, 30, 40, 255))  # and the sole
    path = source(tmp_path, "white.png", dressed)
    assert art.main(["boots", "boots-default", path], root=repo) == 0
    with Image.open(repo / "static" / "avatar" / "boots-default.webp") as written:
        layer = written.convert("RGBA")
    for x in (310, 340, 370, 420, 450):
        for y in (920, 940, 960):
            assert layer.getpixel((x, y))[3] > 200, (x, y)  # the white middle is boot too
    assert layer.getpixel((390, 880))[3] == 0  # the sock above stays the hero's


# --- boots --socks: compare with the hero in blue socks ---------------------------------

BLUE = (30, 80, 230)


def socks_figure(colour) -> Image.Image:
    """The hero on magenta with feet (socks) of ``colour`` where the boots will be."""
    image = figure(colour=(245, 245, 245))
    draw = ImageDraw.Draw(image)
    draw.rectangle([320, 760, 380, 960], fill=(*colour, 255))
    draw.rectangle([400, 760, 460, 960], fill=(*colour, 255))
    return image


def test_white_boots_against_blue_socks_come_out_whole(tmp_path: Path, repo: Path) -> None:
    white = (245, 245, 245)
    # static/avatar/hero-1.webp is in white socks: alone it would leave holes.
    hero = art.key_out_magenta(socks_figure(white))
    hero.save(repo / "static" / "avatar" / "hero-1.webp", "WEBP")
    blue = source(tmp_path, "blue.png", socks_figure(BLUE))
    dressed = with_boots(socks_figure(BLUE), colour=white)
    path = source(tmp_path, "white.png", dressed)
    assert art.main(["boots", "boots-default", path, "--socks", blue], root=repo) == 0
    with Image.open(repo / "static" / "avatar" / "boots-default.webp") as written:
        layer = written.convert("RGBA")
    for x in (310, 340, 370, 420, 450, 470):
        for y in (915, 940, 965):
            assert layer.getpixel((x, y))[3] > 200, (x, y)
    assert layer.getpixel((350, 870))[3] == 0  # the blue sock above is not in the layer


def test_socks_that_do_not_stand_like_the_model_are_refused(
    tmp_path: Path, repo: Path, capsys
) -> None:
    moved = Image.new("RGBA", (768, 1024), (*MAGENTA, 255))
    moved.alpha_composite(art.key_out_magenta(socks_figure(BLUE)), (40, 0))
    blue = source(tmp_path, "blue.png", moved)
    path = source(tmp_path, "gold.png", with_boots(socks_figure(BLUE)))
    assert art.main(["boots", "boots-gold", path, "--socks", blue], root=repo) == 1
    assert "--socks blue.png: не стои като образеца" in capsys.readouterr().err
    assert not (repo / "static" / "avatar" / "boots-gold.webp").exists()


def test_boots_on_a_picture_other_than_the_blue_one_are_refused(
    tmp_path: Path, repo: Path, capsys
) -> None:
    blue = source(tmp_path, "blue.png", socks_figure(BLUE))
    path = source(tmp_path, "other.png", with_boots(figure(shift=40)))
    assert art.main(["boots", "boots-gold", path, "--socks", blue], root=repo) == 1
    assert "не е наредена с героя" in capsys.readouterr().err


def test_boots_put_on_the_white_hero_are_refused_against_blue_socks(
    tmp_path: Path, repo: Path, capsys
) -> None:
    """The mistake on Windows: boots made as an edit of the hero in white socks,
    given with --socks blue. Above the knees the two are the same; the socks differ."""
    white = (245, 245, 245)
    blue = source(tmp_path, "blue.png", socks_figure(BLUE))
    on_white = with_boots(socks_figure(white), colour=white)
    path = source(tmp_path, "white.png", on_white)
    assert art.main(["boots", "boots-default", path, "--socks", blue], root=repo) == 1
    assert "Чорапите над обувките не са като в отправната картинка" in capsys.readouterr().err


# --- Accessories: one layer per hero, the difference with the hero -----------------

BAND = (250, 225, 20)


def with_band(image: Image.Image, *, colour=BAND, hollow=False) -> Image.Image:
    """The same figure with a band across the body (an edit, not a new picture)."""
    dressed = image.copy()
    draw = ImageDraw.Draw(dressed)
    draw.rectangle([290, 420, 380, 470], fill=(*colour, 255))  # stands 10 px off the body
    if hollow:  # a middle as green as the kit: no difference there, still the band
        draw.rectangle([310, 432, 360, 458], fill=(40, 150, 70, 255))
    return dressed


def layer_of(repo: Path, item: str, hero: str) -> Image.Image:
    with Image.open(repo / "static" / "avatar" / "accessories" / f"{item}-{hero}.webp") as f:
        return f.convert("RGBA")


def test_an_accessory_is_a_layer_for_each_hero(tmp_path: Path, repo: Path, capsys) -> None:
    before = (repo / "data" / "rewards.toml").read_text(encoding="utf-8")
    one = source(tmp_path, "a1.png", with_band(figure()))
    two = source(tmp_path, "a2.png", with_band(figure()))
    args = ["accessory", "accessory-armband", f"hero-1={one}", f"hero-2={two}"]
    assert art.main(args, root=repo) == 0
    out = capsys.readouterr().out
    assert "static/avatar/accessories/accessory-armband-hero-1.webp" in out
    assert "static/avatar/accessories/accessory-armband-hero-2.webp" in out
    layer = layer_of(repo, "accessory-armband", "hero-1")
    assert layer.size == (768, 1024)
    assert layer.getpixel((340, 445))[3] > 200  # the band
    assert layer.getpixel((340, 600))[3] == 0  # the body below stays the hero's
    assert layer.getpixel((390, 200))[3] == 0  # the head
    assert check_images.check_static(repo / "static") == []
    # The catalogue is not touched, and the new pictures are never "checked":
    # whatever the owner signed was another file. Works whether or not the
    # real catalogue has already been checked (the lesson in the state notes).
    assert (repo / "data" / "rewards.toml").read_text(encoding="utf-8") == before
    figures = {f["id"]: f for f in catalogue(repo)["figure"]}
    for hero in ("hero-1", "hero-2"):
        entry = figures[f"accessory-armband-{hero}"]
        written = repo / "static" / entry["art"]
        digest = hashlib.sha256(written.read_bytes()).hexdigest()
        assert not (entry.get("art_checked_by") and entry.get("art_hash") == digest)


def test_one_hero_at_a_time(tmp_path: Path, repo: Path) -> None:
    two = source(tmp_path, "a2.png", with_band(figure()))
    assert art.main(["accessory", "accessory-armband", f"hero-2={two}"], root=repo) == 0
    folder = repo / "static" / "avatar" / "accessories"
    assert sorted(p.name for p in folder.iterdir()) == ["accessory-armband-hero-2.webp"]


def test_all_heroes_takes_one_picture_for_every_hero(tmp_path: Path, repo: Path) -> None:
    gloves = source(tmp_path, "g.png", with_band(figure(), colour=(240, 110, 30)))
    args = ["accessory", "accessory-gloves", f"hero-1={gloves}", "--all-heroes"]
    assert art.main(args, root=repo) == 0
    folder = repo / "static" / "avatar" / "accessories"
    first, second = (folder / f"accessory-gloves-{h}.webp" for h in ("hero-1", "hero-2"))
    assert first.read_bytes() == second.read_bytes()


def test_small_spots_elsewhere_stay_out_and_closed_in_parts_stay_in(
    tmp_path: Path, repo: Path
) -> None:
    dressed = with_band(figure(), hollow=True)
    ImageDraw.Draw(dressed).rectangle([420, 600, 429, 609], fill=(250, 250, 250, 255))  # 100 px
    path = source(tmp_path, "a.png", dressed)
    assert art.main(["accessory", "accessory-armband", f"hero-1={path}"], root=repo) == 0
    layer = layer_of(repo, "accessory-armband", "hero-1")
    assert layer.getpixel((424, 604))[3] == 0  # the spot the tool redrew
    assert layer.getpixel((335, 445))[3] > 200  # the middle of the band, as green as the kit


def test_no_magenta_is_left_on_the_edge() -> None:
    hero = figure(background=None)
    dressed = with_band(figure(background=None))
    draw = ImageDraw.Draw(dressed)
    # A pink fringe along the band - what keying leaves where it met magenta.
    draw.rectangle([290, 418, 380, 419], fill=(250, 120, 140, 160))
    draw.rectangle([300, 471, 380, 471], fill=(250, 120, 140, 255))
    layer = art.accessory_layer(dressed, hero)
    pixels = layer.load()
    pink = [
        (x, y)
        for y in range(layer.height)
        for x in range(layer.width)
        if pixels[x, y][3] and min(pixels[x, y][0], pixels[x, y][2]) > pixels[x, y][1]
    ]
    assert pink == []
    assert pixels[340, 445][:3] == BAND  # the band keeps its colour
    assert pixels[290, 445][3] < 10  # off the body, the outermost pixels are left out
    assert pixels[295, 445][3] > 200


@pytest.mark.parametrize(
    ("make", "message"),
    [
        (lambda: with_band(figure(shift=40)), "не стои като образеца"),
        (lambda: with_band(figure(colour=(200, 30, 40))), "не е наредена с героя"),
        (figure, "няма аксесоар"),
    ],
)
def test_a_wrong_accessory_picture_is_refused(
    tmp_path: Path, repo: Path, capsys, make, message
) -> None:
    good = source(tmp_path, "good.png", with_band(figure()))
    bad = source(tmp_path, "bad.png", make())
    args = ["accessory", "accessory-armband", f"hero-1={good}", f"hero-2={bad}"]
    assert art.main(args, root=repo) == 1
    err = capsys.readouterr().err
    assert message in err
    assert not (repo / "static" / "avatar" / "accessories").exists()


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (["accessory", "kit-green", "hero-1=x.png"], "не е аксесоар"),
        (["accessory", "boots-gold", "hero-1=x.png"], "не е аксесоар"),
        (["accessory", "accessory-nothing", "hero-1=x.png"], "не е аксесоар"),
        (["accessory", "accessory-gloves", "hero-9=x.png"], "hero-9 не е герой"),
        (["accessory", "accessory-gloves", "x.png"], "герой=файл"),
        (
            ["accessory", "accessory-gloves", "hero-1=a.png", "hero-2=b.png", "--all-heroes"],
            "една картинка",
        ),
        (["layer", "accessory-gloves", "x.png"], "art.py accessory"),
    ],
)
def test_the_accessory_command_refuses_what_is_not_its(repo: Path, capsys, args, message) -> None:
    assert art.main(args, root=repo) == 1
    assert message in capsys.readouterr().err


def test_an_accessory_needs_its_hero_first(tmp_path: Path, repo: Path, capsys) -> None:
    (repo / "static" / "avatar" / "hero-2.webp").unlink()
    path = source(tmp_path, "a.png", with_band(figure()))
    assert art.main(["accessory", "accessory-armband", f"hero-2={path}"], root=repo) == 1
    assert "static/avatar/hero-2.webp" in capsys.readouterr().err


def test_an_accessory_is_replaced_only_when_asked(tmp_path: Path, repo: Path, capsys) -> None:
    path = source(tmp_path, "a.png", with_band(figure()))
    args = ["accessory", "accessory-armband", f"hero-1={path}"]
    assert art.main(args, root=repo) == 0
    assert art.main(args, root=repo) == 1
    assert "--replace" in capsys.readouterr().err
    assert art.main([*args, "--replace"], root=repo) == 0


def test_failing_checks_take_the_accessory_back(tmp_path: Path, repo: Path, monkeypatch) -> None:
    monkeypatch.setattr(art, "final_checks", lambda root: ["счупено"])
    path = source(tmp_path, "a.png", with_band(figure()))
    args = ["accessory", "accessory-gloves", f"hero-1={path}", "--all-heroes"]
    assert art.main(args, root=repo) == 1
    assert list((repo / "static" / "avatar" / "accessories").iterdir()) == []


# --- Slice 8c: the picture of a rule of the week ----------------------------------


def rule_text(repo: Path, rule: str = "rule-1") -> None:
    path = repo / "data" / "content" / "rules" / f"{rule}.toml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('id = "rule-1"\n', encoding="utf-8")


def test_a_rule_picture_is_800_wide_in_proportion(repo: Path, tmp_path: Path, capsys) -> None:
    rule_text(repo)
    picture = source(tmp_path, "pitch.png", Image.new("RGB", (1600, 2288), (30, 140, 80)))
    assert art.main(["rule", "rule-1", picture], root=repo) == 0
    written = repo / "static" / "rules" / "rule-1.webp"
    with Image.open(written) as image:
        assert (image.format, image.size) == ("WEBP", (800, 1144))
    assert written.stat().st_size <= check_images.CATEGORIES["rules"].max_bytes
    out = capsys.readouterr().out
    assert "verify_content --rule 1" in out
    assert "check_art" not in out


@pytest.mark.parametrize("rule", ["rules-1", "rule-0", "pitch"])
def test_a_rule_picture_needs_a_rule_id(repo: Path, tmp_path: Path, rule: str) -> None:
    picture = source(tmp_path, "pitch.png", Image.new("RGB", (800, 900)))
    assert art.main(["rule", rule, picture], root=repo) == 1
    assert not (repo / "static" / "rules").exists()


def test_a_rule_picture_needs_its_text_first(repo: Path, tmp_path: Path) -> None:
    picture = source(tmp_path, "pitch.png", Image.new("RGB", (800, 900)))
    assert art.main(["rule", "rule-2", picture], root=repo) == 1
    assert not (repo / "static" / "rules" / "rule-2.webp").exists()


def test_a_rule_picture_that_is_not_a_picture_is_refused(repo: Path, tmp_path: Path) -> None:
    rule_text(repo)
    broken = tmp_path / "pitch.png"
    broken.write_text("not a picture", encoding="utf-8")
    assert art.main(["rule", "rule-1", str(broken)], root=repo) == 1


def test_a_rule_picture_is_not_replaced_without_asking(repo: Path, tmp_path: Path) -> None:
    rule_text(repo)
    picture = source(tmp_path, "pitch.png", Image.new("RGB", (800, 900)))
    assert art.main(["rule", "rule-1", picture], root=repo) == 0
    assert art.main(["rule", "rule-1", picture], root=repo) == 1
    assert art.main(["rule", "rule-1", picture, "--replace"], root=repo) == 0
