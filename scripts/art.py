"""From a picture out of the AI tool to a file in static/ - and a new kit colour in one go.

    uv run --env-file .env python scripts/art.py kit kit-blue --name "Син екип" --level 6 \\
        hero-1=син1.png hero-2=син2.png
    uv run --env-file .env python scripts/art.py kit kit-green hero-1=a.png hero-2=b.png
    uv run --env-file .env python scripts/art.py hero hero-1 hero.png
    uv run --env-file .env python scripts/art.py layer bg-training pitch.png
    uv run --env-file .env python scripts/art.py sticker sticker-spark spark.png
    uv run --env-file .env python scripts/art.py boots boots-gold gold.png --socks socks-blue.png
    uv run --env-file .env python scripts/art.py accessory accessory-armband \\
        hero-1=lenta1.png hero-2=lenta2.png
    uv run --env-file .env python scripts/art.py accessory accessory-gloves \\
        hero-1=gloves.png --all-heroes
    uv run --env-file .env python scripts/art.py rule rule-1 igrishte.png

The picture comes either on a flat magenta background (#FF00FF, no shadow -
docs/art-checklist.md) or already transparent (a PNG with an alpha channel,
e.g. from Photopea "Remove Background"). The script removes the magenta, scales
to the exact size (768x1024 for the avatar, 512x512 for stickers), checks that
a figure stands where the model of its hero stands, and writes a WebP under the
budget of scripts/check_images.py.

``boots`` takes hero-1 with boots put on by the AI tool (an edit of the same
picture) and keeps as the layer only what is new at the feet: the difference
with the hero in socks. With --socks the comparison is against hero-1 in
brightly coloured socks (blue) - the boots are then an edit of *that* picture.
Use it always: a white boot on the white sock of static/avatar/hero-1.webp
has whole areas that do not differ, and they were holes in the layer. A
picture that is not the same figure (above the knees too different) is
refused, and so is a --socks picture that does not stand like the model.

``accessory`` takes each hero with the accessory put on by the AI tool (an
edit of the same picture as static/avatar/<hero>.webp) and keeps as that hero's
layer only what is new: the difference with the hero, without the small spots
the tool changes elsewhere, and without magenta left at the edge. A captain's
armband lies on the sleeve, and the sleeves of the heroes differ - so every
hero has a layer of its own (decisions.md, accessories). With --all-heroes the
layer of the one hero given is written for every hero (gloves: bigger than the
hand, they fit both). A picture that is not an edit of the hero (too much of
the figure differs) or with nothing new on it is refused.

``rule`` takes the picture of a rule of the week (slice 8c) as it is - only the
numbers of the points on it, no magenta to remove - scales it to 800 px wide
and writes static/rules/<id>.webp. Its check is not check_art: the rule is
signed off whole, picture included, with ``manage.py verify_content --rule N``.

``kit`` with a new id and --name/--level also adds the kit and one [[figure]]
per hero at the end of data/rewards.toml. With an id already in the catalogue
it only writes the files. Nothing is ever marked checked: that is
``manage.py check_art``, run by the owner after looking.

At the end it runs check_images and ``manage.py load_content --check``; if
either fails, everything this run wrote is taken back. Pillow only (a
development dependency); the originals stay outside the repository.

Limitation: magenta itself and strong purple/pink are keyed out - they are not
used in the art (docs/art-checklist.md).
"""

from __future__ import annotations

import argparse
import io
import os
import re
import subprocess
import sys
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

import check_images
from PIL import Image, ImageChops, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parent.parent
LAYER = check_images.LAYER_SIZE
STICKER = check_images.STICKER_SIZE
BUDGET = {"avatar": check_images.CATEGORIES["avatar"].max_bytes,
          "stickers": check_images.CATEGORIES["stickers"].max_bytes,
          "rules": check_images.CATEGORIES["rules"].max_bytes}  # fmt: skip
RULE_ID = re.compile(r"^rule-[1-9][0-9]*$")

#: How far a figure may stand from the model of its hero, in pixels (decisions.md,
#: slice 7). The top is looser: hair differs from figure to figure.
FEET_AND_CENTRE = 12
TOP = 40

#: Boots by difference (decisions.md, slice 7). Measured on real pictures: the
#: same picture moved by 1 px differs in about 2 % above the knees, the same
#: hero drawn again about 6 %, the other hero about 22 %.
KNEES = 0.80  # of the figure's height from the top: above it must match
FEET = 0.86  # below it the boots are taken
SAME_FIGURE = 0.10  # at most this share of the figure above the knees may differ
DIFFERENT = 48  # a pixel differs when a channel differs by more than this
MIN_BOOTS = 800  # pixels; fewer and nothing new was found at the feet
MIN_ACCESSORY = 800  # pixels; fewer and there is no accessory on the picture
#: A spot that differs and is smaller than this is the AI tool redrawing a
#: fold or an edge somewhere, not the accessory: it is left out of the layer.
MIN_PATCH = 200
#: Pixels of an accessory's outer edge left out where it stands off the hero.
EDGE = 2

ID = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
MAGENTA = (255, 0, 255)
# How magenta a pixel is: min(r, b) - g. Pure magenta is 255; skin, red kits,
# white and pink cheeks stay at or below about 10, under KEY_LOW. An edge mixed
# half-and-half with a green kit is only about 70, so the ramp starts low.
KEY_LOW, KEY_HIGH = 20, 200
#: After un-mixing, an edge pixel may still lean to magenta; it is pulled back.
SPILL = 20


class ArtError(Exception):
    """A refusal with a reason the owner can act on."""


# --- The picture ---------------------------------------------------------------------


def _ratio_ok(size: tuple[int, int], target: tuple[int, int]) -> bool:
    w, h = size
    tw, th = target
    return abs(w / h - tw / th) <= 0.01 * (tw / th)


def key_out_magenta(image: Image.Image) -> Image.Image:
    """Magenta -> transparent, with a soft edge and the magenta taken out of it.

    A picture that already has transparency is returned as it is.
    """
    if image.mode in ("RGBA", "LA", "PA") and image.getchannel("A").getextrema()[0] < 255:
        return image.convert("RGBA")
    rgb = image.convert("RGB")
    out = Image.new("RGBA", rgb.size)
    source = rgb.load()
    target = out.load()
    span = KEY_HIGH - KEY_LOW
    for y in range(rgb.height):
        for x in range(rgb.width):
            r, g, b = source[x, y]
            m = min(r, b) - g
            if m <= KEY_LOW:
                target[x, y] = (r, g, b, 255)
                continue
            alpha = max(0.0, 1.0 - (m - KEY_LOW) / span)
            if alpha == 0.0:
                target[x, y] = (0, 0, 0, 0)
                continue
            # Un-mix the magenta from an edge pixel: I = a*C + (1-a)*M.
            c = [
                min(255, max(0, round((v - (1 - alpha) * mv) / alpha)))
                for v, mv in zip((r, g, b), MAGENTA, strict=True)
            ]
            # Spill: red and blue both above green is magenta left on the edge.
            # Lower both by the same amount, so a red or a blue edge keeps its hue.
            spill = min(c[0], c[2]) - (c[1] + SPILL)
            if spill > 0:
                c[0] -= spill
                c[2] -= spill
            target[x, y] = (c[0], c[1], c[2], round(alpha * 255))
    return out


def prepare(path: Path, target: tuple[int, int]) -> Image.Image:
    try:
        image = Image.open(path)
        image.load()
    except (OSError, ValueError) as error:
        raise ArtError(f"{path}: не е картинка ({error}).") from error
    if not _ratio_ok(image.size, target):
        raise ArtError(
            f"{path}: {image.width}x{image.height} не е {target[0]}:{target[1]} - "
            "картинката ще се изкриви. Поискай кадъра в това съотношение."
        )
    if image.size != target:
        image = image.convert("RGBA").resize(target, Image.Resampling.LANCZOS)
    return key_out_magenta(image)


def encode(image: Image.Image, budget: int) -> bytes:
    for quality in (85, 78, 70, 62):
        buffer = io.BytesIO()
        image.save(buffer, "WEBP", quality=quality, method=6)
        if buffer.tell() <= budget:
            return buffer.getvalue()
    raise ArtError(f"Не се побира в {budget // 1024} KB дори с по-ниско качество.")


@dataclass(frozen=True)
class Stance:
    top: int
    feet: int
    centre: int  # centre of the legs: hair and arms do not move it


def stance(image: Image.Image) -> Stance | None:
    alpha = image.convert("RGBA").getchannel("A").point(lambda a: 255 if a > 128 else 0)
    box = alpha.getbbox()
    if box is None:
        return None
    _left, top, _right, bottom = box
    legs_from = top + round((bottom - top) * 0.75)
    legs = alpha.crop((0, legs_from, alpha.width, bottom)).getbbox() or box
    return Stance(top=top, feet=bottom, centre=(legs[0] + legs[2]) // 2)


def check_stance(image: Image.Image, model: Path, label: str) -> str | None:
    """None if the figure stands like the model; else why not. No model, no check."""
    if not model.is_file():
        return None
    here, there = stance(image), stance(Image.open(model))
    if here is None or there is None:
        return f"{label}: празна картинка."
    problems = []
    if abs(here.feet - there.feet) > FEET_AND_CENTRE:
        problems.append(f"краката с {here.feet - there.feet:+d} px")
    if abs(here.centre - there.centre) > FEET_AND_CENTRE:
        problems.append(f"средата с {here.centre - there.centre:+d} px")
    if abs(here.top - there.top) > TOP:
        problems.append(f"главата с {here.top - there.top:+d} px")
    if problems:
        return (
            f"{label}: не стои като образеца {model.name} - "
            + ", ".join(problems)
            + ". Поискай същата поза, размер и кадър."
        )
    return None


def _on_grey(image: Image.Image) -> Image.Image:
    grey = Image.new("RGBA", image.size, (128, 128, 128, 255))
    grey.alpha_composite(image.convert("RGBA"))
    return grey.convert("RGB")


def _count(mask: Image.Image) -> int:
    return mask.histogram()[255]


def _band(size: tuple[int, int], top: int, bottom: int) -> Image.Image:
    band = Image.new("L", size, 0)
    band.paste(255, (0, top, size[0], bottom))
    return band


def _down_from_the_top(found: Image.Image, opaque: Image.Image, feet: int) -> Image.Image:
    """In every column, everything opaque from the first difference down.

    Below the top edge of a boot there is no sock, only boot. Taking only the
    pixels that differ left holes where a white boot is as white as the sock
    of hero-1 - and through them the sock of another figure showed (a green
    foot under a white boot, on the green kit). So the boot is filled down.
    """
    width, height = found.size
    seen = found.load()
    solid = opaque.load()
    out = Image.new("L", found.size, 0)
    filled = out.load()
    for x in range(width):
        top = next((y for y in range(feet, height) if seen[x, y]), None)
        if top is None:
            continue
        for y in range(top, height):
            if solid[x, y]:
                filled[x, y] = 255
    return out


def boots_layer(dressed: Image.Image, socks: Image.Image) -> Image.Image:
    """The boots, as what is new at the feet of ``dressed`` against ``socks``."""
    there = stance(socks)
    if there is None:
        raise ArtError("Героят по чорапи е празна картинка.")
    height = there.feet - there.top
    knees = there.top + round(height * KNEES)
    feet = there.top + round(height * FEET)

    r, g, b = ImageChops.difference(_on_grey(dressed), _on_grey(socks)).split()
    differs = ImageChops.lighter(ImageChops.lighter(r, g), b).point(
        lambda v: 255 if v > DIFFERENT else 0
    )
    figure = ImageChops.lighter(dressed.getchannel("A"), socks.getchannel("A")).point(
        lambda a: 255 if a > 128 else 0
    )
    above = ImageChops.multiply(figure, _band(dressed.size, 0, knees))
    changed = _count(ImageChops.multiply(differs, above))
    share = changed / max(1, _count(above))
    if share > SAME_FIGURE:
        raise ArtError(
            f"Картинката не е наредена с героя: {share:.0%} от фигурата над коленете е "
            "различна. Обувките се слагат върху същата картинка на героя по чорапи "
            "(редакция в Gemini), не върху нова."
        )
    # Between the knees and the boots are the socks: in an edit of the reference
    # they stay as they were. Different socks (white where the reference has blue)
    # mean the boots were put on another picture - and the socks would come into
    # the layer as a band over every other figure.
    calves = ImageChops.multiply(figure, _band(dressed.size, knees, feet))
    share = _count(ImageChops.multiply(differs, calves)) / max(1, _count(calves))
    if share > SAME_FIGURE:
        raise ArtError(
            f"Чорапите над обувките не са като в отправната картинка ({share:.0%} различни). "
            "Обувките се слагат като редакция точно на нея (с --socks - на синята)."
        )

    opaque = dressed.getchannel("A").point(lambda a: 255 if a > 128 else 0)
    mask = ImageChops.multiply(differs, _band(dressed.size, feet, dressed.height))
    mask = ImageChops.multiply(mask, opaque)
    mask = mask.filter(ImageFilter.MinFilter(3)).filter(ImageFilter.MaxFilter(3))
    mask = _down_from_the_top(mask, opaque, feet)
    if _count(mask) < MIN_BOOTS:
        raise ArtError("Под прасците няма нищо ново - на картинката няма обувки.")
    soft = mask.filter(ImageFilter.GaussianBlur(0.7))
    layer = dressed.copy()
    layer.putalpha(ImageChops.multiply(dressed.getchannel("A"), soft))
    return layer


def _without_small_spots(mask: Image.Image, smallest: int) -> Image.Image:
    """The mask without its connected spots of fewer than ``smallest`` pixels."""
    width, height = mask.size
    seen = mask.load()
    out = mask.copy()
    kept = out.load()
    visited = bytearray(width * height)
    for start_y in range(height):
        for start_x in range(width):
            index = start_y * width + start_x
            if visited[index] or not seen[start_x, start_y]:
                continue
            visited[index] = 1
            spot = [(start_x, start_y)]
            todo = [(start_x, start_y)]
            while todo:
                x, y = todo.pop()
                for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                    if 0 <= nx < width and 0 <= ny < height:
                        n = ny * width + nx
                        if not visited[n] and seen[nx, ny]:
                            visited[n] = 1
                            spot.append((nx, ny))
                            todo.append((nx, ny))
            if len(spot) < smallest:
                for x, y in spot:
                    kept[x, y] = 0
    return out


def _holes_filled(mask: Image.Image) -> Image.Image:
    """Fill what the mask closes in: a part of the accessory as light as the skin."""
    framed = Image.new("L", (mask.width + 2, mask.height + 2), 0)
    framed.paste(mask, (1, 1))
    ImageDraw.floodfill(framed, (0, 0), 128)
    outside = framed.crop((1, 1, mask.width + 1, mask.height + 1)).point(
        lambda v: 255 if v == 128 else 0
    )
    return ImageChops.invert(outside)


def _without_magenta(layer: Image.Image) -> Image.Image:
    """No pink on the edge: red and blue both above green is magenta left over.

    Both are lowered by the same amount, so the hue of the accessory stays.
    Magenta, purple and strong pink are not used in the art (art-checklist).
    """
    out = layer.copy()
    pixels = out.load()
    for y in range(out.height):
        for x in range(out.width):
            r, g, b, a = pixels[x, y]
            if a == 0:
                continue
            spill = min(r, b) - g
            if spill > 0:
                pixels[x, y] = (r - spill, g, b - spill, a)
    return out


def accessory_layer(dressed: Image.Image, hero: Image.Image) -> Image.Image:
    """The accessory, as what is new on ``dressed`` against the hero it was put on."""
    r, g, b = ImageChops.difference(_on_grey(dressed), _on_grey(hero)).split()
    differs = ImageChops.lighter(ImageChops.lighter(r, g), b).point(
        lambda v: 255 if v > DIFFERENT else 0
    )
    figure = ImageChops.lighter(dressed.getchannel("A"), hero.getchannel("A")).point(
        lambda a: 255 if a > 128 else 0
    )
    share = _count(ImageChops.multiply(differs, figure)) / max(1, _count(figure))
    if share > SAME_FIGURE:
        raise ArtError(
            f"Картинката не е наредена с героя: {share:.0%} от фигурата е различна. "
            "Аксесоарът се слага върху същата картинка на героя (редакция в Gemini), "
            "не върху нова."
        )
    opaque = dressed.getchannel("A").point(lambda a: 255 if a > 128 else 0)
    # Where the accessory stands out of the hero (a band thicker than the sleeve),
    # its outer edge was drawn on magenta and keeps a salmon tint whatever the
    # keying does: off the hero, the outermost pixels are left out.
    on_hero = hero.getchannel("A").point(lambda a: 255 if a > 128 else 0)
    inner = opaque.filter(ImageFilter.MinFilter(EDGE * 2 + 1))
    allowed = ImageChops.lighter(ImageChops.multiply(on_hero, opaque), inner)
    mask = ImageChops.multiply(differs, opaque)
    mask = mask.filter(ImageFilter.MinFilter(3)).filter(ImageFilter.MaxFilter(3))
    mask = _without_small_spots(mask, MIN_PATCH)
    mask = ImageChops.multiply(_holes_filled(mask), allowed)
    if _count(mask) < MIN_ACCESSORY:
        raise ArtError("На картинката няма нищо ново спрямо героя - няма аксесоар.")
    soft = mask.filter(ImageFilter.GaussianBlur(0.7))
    layer = dressed.copy()
    layer.putalpha(ImageChops.multiply(dressed.getchannel("A"), soft))
    return _without_magenta(layer)


# --- The catalogue -------------------------------------------------------------------


@dataclass
class Catalogue:
    path: Path
    heroes: list[str]
    art: dict[str, str]  # id -> art path, for heroes, items with art, stickers, figures
    kinds: dict[str, str]  # id -> hero / item / sticker / figure / default
    kits: set[str]
    boots: set[str] = field(default_factory=set)  # boots items and default boots
    accessories: set[str] = field(default_factory=set)
    #: (item, hero) -> the art path of its [[figure]]
    figures: dict[tuple[str, str], str] = field(default_factory=dict)


def read_catalogue(root: Path) -> Catalogue:
    path = root / "data" / "rewards.toml"
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    art: dict[str, str] = {}
    kinds: dict[str, str] = {}
    kits: set[str] = set()
    boots: set[str] = set()
    accessories: set[str] = set()
    figures: dict[tuple[str, str], str] = {}
    for kind in ("hero", "item", "sticker", "figure", "default"):
        for entry in data.get(kind, []):
            kinds[entry["id"]] = kind
            if entry.get("art"):
                art[entry["id"]] = entry["art"]
            if kind == "item" and entry.get("slot") == "kit":
                kits.add(entry["id"])
            if kind in ("item", "default") and entry.get("slot") == "boots":
                boots.add(entry["id"])
            if kind == "item" and entry.get("slot") == "accessory":
                accessories.add(entry["id"])
            if kind == "figure" and entry.get("art"):
                figures[(entry.get("item", ""), entry.get("hero", ""))] = entry["art"]
    heroes = [entry["id"] for entry in data.get("hero", [])]
    return Catalogue(path, heroes, art, kinds, kits, boots, accessories, figures)


def kit_blocks(kit: str, name: str, level: int, heroes: list[str]) -> str:
    lines = [
        "",
        f"# Добавено със scripts/art.py: {kit}",
        "[[item]]",
        f'id = "{kit}"',
        'slot = "kit"',
        f'name = "{name}"',
        f'unlock = {{ kind = "level", n = {level} }}',
    ]
    for hero in heroes:
        lines += [
            "",
            "[[figure]]",
            f'id = "{kit}-{hero}"',
            f'item = "{kit}"',
            f'hero = "{hero}"',
            f'art = "avatar/figures/{kit}-{hero}.webp"',
            'art_checked_by = ""',
            'art_checked_on = ""',
            'art_hash = ""',
        ]
    return "\n".join(lines) + "\n"


# --- One run -------------------------------------------------------------------------


@dataclass
class Run:
    """Everything one run writes, so that it can be taken back."""

    root: Path
    replace: bool = False
    written: list[tuple[Path, bytes | None]] = field(default_factory=list)  # (path, before)
    toml_before: str | None = None

    def write(self, art: str, data: bytes) -> Path:
        path = self.root / "static" / art
        if path.exists() and not self.replace:
            raise ArtError(
                f"static/{art} вече го има. С --replace се сменя - проверката му отпада."
            )
        before = path.read_bytes() if path.exists() else None
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        self.written.append((path, before))
        return path

    def append_toml(self, path: Path, text: str) -> None:
        self.toml_before = path.read_text(encoding="utf-8")
        with path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(text)

    def undo(self, catalogue: Path) -> None:
        for path, before in reversed(self.written):
            if before is None:
                path.unlink(missing_ok=True)
            else:
                path.write_bytes(before)
        if self.toml_before is not None:
            catalogue.write_text(self.toml_before, encoding="utf-8", newline="\n")


def make(path: Path, art: str, root: Path, model: Path | None, label: str) -> bytes:
    sticker = art.startswith("stickers/")
    image = prepare(path, STICKER if sticker else LAYER)
    if model is not None:
        problem = check_stance(image, model, label)
        if problem:
            raise ArtError(problem)
    return encode(image, BUDGET["stickers" if sticker else "avatar"])


def do_kit(args: argparse.Namespace, run: Run, catalogue: Catalogue) -> list[str]:
    kit = args.id
    pairs = dict(_pair(text) for text in args.figures)
    if sorted(pairs) != sorted(catalogue.heroes):
        raise ArtError(
            f"Нужна е фигура за всеки герой: {', '.join(catalogue.heroes)} "
            f"(дадени: {', '.join(pairs) or 'нищо'})."
        )
    new = kit not in catalogue.kinds
    if new:
        if not ID.match(kit):
            raise ArtError(f"{kit}: id е с малки латински букви, цифри и тирета.")
        if not args.name or args.level is None:
            raise ArtError(f"{kit} е нов екип: нужни са --name и --level.")
        if re.search(r"\d", args.name):
            raise ArtError("Името на екипа е без цифри.")
        if '"' in args.name or "\\" in args.name:
            raise ArtError("Името е без кавички и обратни наклонени черти.")
    else:
        if kit not in catalogue.kits:
            raise ArtError(f"{kit} вече е в каталога, но не е екип.")
        if args.name or args.level is not None:
            raise ArtError(f"{kit} вече е в каталога - името и нивото се сменят в rewards.toml.")
    done = []
    for hero, source in pairs.items():
        art = f"avatar/figures/{kit}-{hero}.webp"
        model = run.root / "static" / "avatar" / f"{hero}.webp"
        data = make(Path(source), art, run.root, model, f"{kit} за {hero}")
        run.write(art, data)
        done.append(f"static/{art}")
    if new:
        run.append_toml(catalogue.path, kit_blocks(kit, args.name, args.level, catalogue.heroes))
        done.append(f"data/rewards.toml: {kit} и {len(pairs)} фигури")
    return done


def do_boots(args: argparse.Namespace, run: Run, catalogue: Catalogue) -> list[str]:
    if args.id not in catalogue.boots or args.id not in catalogue.art:
        raise ArtError(f"{args.id} не е обувки от каталога (награда или основните).")
    hero = args.hero or (catalogue.heroes[0] if catalogue.heroes else "")
    model = run.root / "static" / "avatar" / f"{hero}.webp"
    if hero not in catalogue.heroes or not model.is_file():
        raise ArtError(f"Нужен е героят по чорапи static/avatar/{hero}.webp - първо 'art.py hero'.")
    if args.socks:
        # The hero in coloured socks: every boot, white ones too, differs from it.
        socks = prepare(Path(args.socks), LAYER)
        problem = check_stance(socks, model, f"--socks {Path(args.socks).name}")
        if problem:
            raise ArtError(problem)
    else:
        socks = Image.open(model).convert("RGBA")
    dressed = prepare(Path(args.source), LAYER)
    layer = boots_layer(dressed, socks)
    art = catalogue.art[args.id]
    run.write(art, encode(layer, BUDGET["avatar"]))
    return [f"static/{art}"]


def do_accessory(args: argparse.Namespace, run: Run, catalogue: Catalogue) -> list[str]:
    item = args.id
    if item not in catalogue.accessories:
        raise ArtError(f"{item} не е аксесоар от каталога.")
    pairs = dict(_pair(text) for text in args.pictures)
    for hero in pairs:
        if hero not in catalogue.heroes:
            raise ArtError(f"{hero} не е герой от каталога ({', '.join(catalogue.heroes)}).")
    if args.all_heroes and len(pairs) != 1:
        raise ArtError(
            "С --all-heroes се дава една картинка - на героя, върху когото е сложен "
            "аксесоарът (например hero-1=ръкавици.png)."
        )
    targets = catalogue.heroes if args.all_heroes else list(pairs)
    for hero in targets:
        if (item, hero) not in catalogue.figures:
            raise ArtError(f"В rewards.toml няма [[figure]] {item}-{hero}.")
    layers: dict[str, bytes] = {}
    for hero, source in pairs.items():
        model = run.root / "static" / "avatar" / f"{hero}.webp"
        if not model.is_file():
            raise ArtError(f"Нужен е героят static/avatar/{hero}.webp - първо 'art.py hero'.")
        dressed = prepare(Path(source), LAYER)
        problem = check_stance(dressed, model, f"{item} за {hero}")
        if problem:
            raise ArtError(problem)
        layer = accessory_layer(dressed, Image.open(model).convert("RGBA"))
        layers[hero] = encode(layer, BUDGET["avatar"])
    done = []
    for hero in targets:
        art = catalogue.figures[(item, hero)]
        run.write(art, layers[hero] if hero in layers else next(iter(layers.values())))
        done.append(f"static/{art}")
    return done


def do_single(args: argparse.Namespace, run: Run, catalogue: Catalogue) -> list[str]:
    kind = catalogue.kinds.get(args.id)
    expected = {"hero": "hero", "layer": "item", "sticker": "sticker"}[args.command]
    if args.command == "layer" and args.id in catalogue.boots:
        raise ArtError(f"{args.id} е обувки - те се правят с 'art.py boots'.")
    if args.command == "layer" and args.id in catalogue.accessories:
        raise ArtError(f"{args.id} е аксесоар - прави се с 'art.py accessory', по герой.")
    if kind != expected or args.id in catalogue.kits or args.id not in catalogue.art:
        raise ArtError(
            f"{args.id} не е {args.command} от каталога. "
            "Екипите се правят с 'art.py kit'; нови записи - в rewards.toml."
        )
    art = catalogue.art[args.id]
    model = None
    if args.command == "hero":
        others = [h for h in catalogue.heroes if h != args.id]
        model = run.root / "static" / "avatar" / f"{others[0]}.webp" if others else None
    data = make(Path(args.source), art, run.root, model, args.id)
    run.write(art, data)
    return [f"static/{art}"]


def do_rule(args: argparse.Namespace, run: Run, catalogue: Catalogue) -> list[str]:
    """The picture of a rule of the week: 800 px wide, the height in proportion."""
    if not RULE_ID.match(args.id):
        raise ArtError(f"{args.id}: правилото е rule-<номер>, например rule-1.")
    if not (run.root / "data" / "content" / "rules" / f"{args.id}.toml").is_file():
        raise ArtError(f"Няма data/content/rules/{args.id}.toml - първо текстът на правилото.")
    try:
        image = Image.open(args.source)
        image.load()
    except (OSError, ValueError) as error:
        raise ArtError(f"{args.source}: не е картинка ({error}).") from error
    width = check_images.RULE_WIDTH
    height = round(image.height * width / image.width)
    image = image.convert("RGBA").resize((width, height), Image.Resampling.LANCZOS)
    art = f"rules/{args.id}.webp"
    run.write(art, encode(image, BUDGET["rules"]))
    return [f"static/{art}"]


def _pair(text: str) -> tuple[str, str]:
    hero, sep, source = text.partition("=")
    if not sep or not hero or not source:
        raise ArtError(f"{text}: очаква се герой=файл, например hero-1=син1.png.")
    return hero, source


def final_checks(root: Path) -> list[str]:
    """check_images and load_content --check; the problems, if any."""
    problems = check_images.check_static(root / "static")
    # The child process must also *write* UTF-8: on Windows a Python whose
    # output goes to a pipe writes cp1252, which has no Cyrillic, and fails.
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    result = subprocess.run(
        [sys.executable, "manage.py", "load_content", "--check"],
        cwd=root,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if result.returncode != 0:
        problems.append("load_content --check:\n" + (result.stderr or result.stdout).strip())
    return problems


def parser() -> argparse.ArgumentParser:
    top = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    commands = top.add_subparsers(dest="command", required=True)
    kit = commands.add_parser("kit", help="фигурите на екип (и нов екип в каталога)")
    kit.add_argument("id")
    kit.add_argument("figures", nargs="+", help="герой=файл за всеки герой")
    kit.add_argument("--name")
    kit.add_argument("--level", type=int)
    kit.add_argument("--replace", action="store_true")
    for name in ("hero", "layer", "sticker"):
        one = commands.add_parser(name)
        one.add_argument("id")
        one.add_argument("source")
        one.add_argument("--replace", action="store_true")
    boots = commands.add_parser("boots", help="обувките - разлика с героя по чорапи")
    boots.add_argument("id")
    boots.add_argument("source", help="героят по чорапи с обувките, редакция на същата картинка")
    boots.add_argument("--hero", help="кой герой е на картинката (по подразбиране първият)")
    boots.add_argument(
        "--socks", help="героят с ярки цветни чорапи (син) - обувките са редакция на нея"
    )
    boots.add_argument("--replace", action="store_true")
    accessory = commands.add_parser(
        "accessory", help="аксесоар - разлика с героя, по слой за всеки герой"
    )
    accessory.add_argument("id")
    accessory.add_argument(
        "pictures", nargs="+", help="герой=файл: героят с аксесоара, редакция на същата картинка"
    )
    accessory.add_argument(
        "--all-heroes",
        action="store_true",
        help="слоят от единствената картинка - за всеки герой (ръкавиците)",
    )
    accessory.add_argument("--replace", action="store_true")
    rule = commands.add_parser("rule", help="картинката на правило на седмицата")
    rule.add_argument("id", help="rule-<номер>")
    rule.add_argument("source")
    rule.add_argument("--replace", action="store_true")
    return top


def main(argv: list[str] | None = None, root: Path = ROOT) -> int:
    args = parser().parse_args(argv)
    run = Run(root, replace=args.replace)
    catalogue = read_catalogue(root)
    try:
        handler = {
            "kit": do_kit,
            "boots": do_boots,
            "accessory": do_accessory,
            "rule": do_rule,
        }.get(args.command, do_single)
        done = handler(args, run, catalogue)
        problems = final_checks(root)
        if problems:
            raise ArtError("Проверките не минаха:\n" + "\n".join(problems))
    except ArtError as error:
        run.undo(catalogue.path)
        print(f"Отказано. {error}", file=sys.stderr)
        if run.written or run.toml_before is not None:
            print("Нищо от това пускане не остана.", file=sys.stderr)
        return 1
    for line in done:
        print(f"Записано: {line}")
    if args.command == "rule":
        print(
            "Погледни правилото при DEBUG=true и чак тогава пусни "
            f"manage.py verify_content --rule {args.id.removeprefix('rule-')} - "
            "той проверява текста заедно с картинката."
        )
        return 0
    print(
        "Погледни на телефона при DEBUG=true, мини docs/art-checklist.md и чак тогава "
        "пусни check_art за всяка картинка."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
