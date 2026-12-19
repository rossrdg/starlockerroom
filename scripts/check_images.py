"""Size budgets and format rules for everything under static/.

    uv run python scripts/check_images.py            # checks static/
    uv run python scripts/check_images.py some/dir   # checks another folder

Runs in CI and in pre-commit when static/ changes. The limits below are the
single source; docs/art-checklist.md points here instead of copying them.
A limit that proves too tight is raised here, with a line in docs/decisions.md.
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, UnidentifiedImageError

ROOT = Path(__file__).resolve().parent.parent
KB = 1024


@dataclass(frozen=True)
class Category:
    folder: str  # first folder under static/
    suffixes: frozenset[str]
    max_bytes: int
    pillow_format: str | None  # what Pillow must recognise the file as; None = not a raster


CATEGORIES = {
    c.folder: c
    for c in (
        Category("avatar", frozenset({".webp"}), 80 * KB, "WEBP"),
        Category("stickers", frozenset({".webp"}), 64 * KB, "WEBP"),
        Category("img", frozenset({".webp"}), 150 * KB, "WEBP"),
        Category("rules", frozenset({".webp"}), 120 * KB, "WEBP"),
        Category("pwa", frozenset({".png"}), 50 * KB, "PNG"),
        Category("icons", frozenset({".svg"}), 4 * KB, None),
        Category("fonts", frozenset({".woff2"}), 120 * KB, None),
    )
}
TOTAL_MAX_BYTES = 8 * KB * KB

# Exact sizes in pixels (decisions.md, slice 7). Every avatar layer - hero, kit,
# boots, accessory and background - is drawn on one canvas, in its place, so the
# layers stack without any positioning. A background fills the canvas and is the
# one layer without transparency; it lives in avatar/backgrounds/.
LAYER_SIZE = (768, 1024)
STICKER_SIZE = (512, 512)
BACKGROUNDS = "avatar/backgrounds/"
# The picture of a rule of the week (slice 8c): this wide, any height - the
# field is portrait, a later rule may be landscape.
RULE_WIDTH = 800

# Anything that is a picture or a font, wherever it sits. CSS and JS are not here:
# they count towards the total, but have no folder rules.
MEDIA_SUFFIXES = frozenset(
    {".webp", ".png", ".jpg", ".jpeg", ".gif", ".bmp", ".tif", ".tiff", ".avif", ".ico", ".heic",
     ".svg", ".woff2", ".woff", ".ttf", ".otf", ".eot"}
)  # fmt: skip
NEVER_ALLOWED = frozenset(
    {".jpg", ".jpeg", ".gif", ".bmp", ".tif", ".tiff", ".avif", ".ico", ".heic"}
)

# What an SVG from an AI tool or an icon site must not carry.
SVG_FORBIDDEN = (
    (re.compile(r"<\s*script", re.IGNORECASE), "съдържа <script>"),
    (re.compile(r"\son[a-z]+\s*=", re.IGNORECASE), "съдържа обработчик на събитие (on...=)"),
    (re.compile(r"<\s*foreignObject", re.IGNORECASE), "съдържа <foreignObject>"),
    (re.compile(r"<!\s*(DOCTYPE|ENTITY)", re.IGNORECASE), "съдържа DOCTYPE/ENTITY"),
    (re.compile(r"<\s*image\b", re.IGNORECASE), "съдържа вградено растерно изображение (<image>)"),
    (re.compile(r"data:image/", re.IGNORECASE), "съдържа вградено растерно изображение (data:)"),
    (
        re.compile(r"(?:xlink:)?href\s*=\s*[\"'](?!#)", re.IGNORECASE),
        "съдържа външна връзка (href, който не започва с #)",
    ),
    (re.compile(r"url\(\s*[\"']?(?!#)", re.IGNORECASE), "съдържа външна връзка (url(...))"),
)


def size_of(pixels: tuple[int, int]) -> str:
    return f"{pixels[0]}x{pixels[1]}"


def human(size: int) -> str:
    return f"{size / KB:.0f} KB" if size < KB * KB else f"{size / KB / KB:.1f} MB"


def files_under(static: Path) -> list[Path]:
    """Every file, skipping dotfiles such as .gitkeep."""
    return sorted(
        p
        for p in static.rglob("*")
        if p.is_file() and not any(part.startswith(".") for part in p.relative_to(static).parts)
    )


def check_svg(path: Path, rel: str) -> list[str]:
    text = path.read_text(encoding="utf-8", errors="replace")
    return [f"{rel}: {reason}" for pattern, reason in SVG_FORBIDDEN if pattern.search(text)]


def check_raster(
    path: Path, rel: str, expected_format: str
) -> tuple[list[str], tuple[int, int] | None, bool]:
    """Returns problems, the pixel size and whether there is an alpha channel."""
    try:
        with Image.open(path) as image:
            actual, size = image.format, image.size
            alpha = image.mode in {"RGBA", "LA", "PA"} or "transparency" in image.info
    except (UnidentifiedImageError, OSError):
        return [f"{rel}: не се чете като {expected_format}"], None, False
    if actual != expected_format:
        return [f"{rel}: разширението казва {expected_format}, а файлът е {actual}"], None, False
    return [], size, alpha


def check_static(static: Path) -> list[str]:
    if not static.is_dir():
        return []
    problems: list[str] = []
    total = 0

    for path in files_under(static):
        rel = path.relative_to(static).as_posix()
        size = path.stat().st_size
        total += size
        suffix = path.suffix.lower()
        folder = rel.split("/", 1)[0] if "/" in rel else ""
        category = CATEGORIES.get(folder)

        if suffix in NEVER_ALLOWED:
            problems.append(f"{rel}: формат {suffix} не се допуска. Растерни картинки - само WebP.")
            continue
        if category is None:
            if suffix in MEDIA_SUFFIXES:
                problems.append(
                    f"{rel}: непозната папка. Картинки и шрифтове живеят в static/"
                    f"{{{','.join(sorted(CATEGORIES))}}}/."
                )
            continue
        if suffix not in category.suffixes:
            allowed = ", ".join(sorted(category.suffixes))
            problems.append(f"{rel}: в static/{folder}/ се допуска само {allowed}.")
            continue
        if size > category.max_bytes:
            problems.append(
                f"{rel}: {human(size)}, лимитът за static/{folder}/ е {human(category.max_bytes)}."
            )

        if suffix == ".svg":
            problems.extend(check_svg(path, rel))
        elif category.pillow_format is not None:
            found, pixels, alpha = check_raster(path, rel, category.pillow_format)
            problems.extend(found)
            if folder == "avatar" and pixels is not None:
                if pixels != LAYER_SIZE:
                    problems.append(
                        f"{rel}: слой на аватара е {size_of(pixels)}, трябва {size_of(LAYER_SIZE)}."
                    )
                if not alpha and not rel.startswith(BACKGROUNDS):
                    problems.append(f"{rel}: слой на аватара без прозрачност.")
            if folder == "rules" and pixels is not None and pixels[0] != RULE_WIDTH:
                problems.append(
                    f"{rel}: картинката на правило е широка {pixels[0]} px, трябва {RULE_WIDTH}."
                )
            if folder == "stickers" and pixels is not None and pixels != STICKER_SIZE:
                problems.append(
                    f"{rel}: стикерът е {size_of(pixels)}, трябва {size_of(STICKER_SIZE)}."
                )

    if total > TOTAL_MAX_BYTES:
        problems.append(f"static/ е общо {human(total)}, лимитът е {human(TOTAL_MAX_BYTES)}.")
    return problems


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    args = sys.argv[1:] if argv is None else argv
    static = Path(args[0]) if args else ROOT / "static"
    problems = check_static(static)
    for problem in problems:
        print(problem)
    if problems:
        print(f"\n{len(problems)} проблема в {static}. Правилата: docs/art-checklist.md.")
        return 1
    print(f"Картинките в {static} са в бюджета.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
