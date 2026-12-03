"""Image budgets and format rules for static/ (scripts/check_images.py)."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from PIL import Image

from scripts import check_images

REPO_ROOT = Path(__file__).resolve().parent.parent
KB = check_images.KB

TINY_SVG = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 4 4"><path d="M0 0h4v4z"/></svg>\n'


def save_image(
    path: Path, size: tuple[int, int] = (16, 16), mode: str = "RGBA", fmt: str = "WEBP"
) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new(mode, size, (10, 120, 60, 200)[: len(mode)]).save(path, fmt)
    return path


def save_noise(path: Path, side: int, fmt: str = "WEBP") -> Path:
    """Random pixels do not compress: a reliable way to produce a big file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    image = Image.frombytes("RGBA", (side, side), os.urandom(side * side * 4))
    image.save(path, fmt, lossless=True) if fmt == "WEBP" else image.save(path, fmt)
    return path


def write_file(path: Path, content: str | bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(content, bytes):
        path.write_bytes(content)
    else:
        path.write_text(content, encoding="utf-8")
    return path


@pytest.fixture
def static(tmp_path: Path) -> Path:
    return tmp_path / "static"


def test_no_static_folder_and_empty_folder_pass(static: Path) -> None:
    assert check_images.check_static(static) == []
    static.mkdir()
    write_file(static / "icons" / ".gitkeep", "")
    assert check_images.check_static(static) == []


def test_a_correct_set_passes(static: Path) -> None:
    save_image(static / "avatar" / "base.webp", (64, 96))
    save_image(static / "avatar" / "hats" / "cap.webp", (64, 96))
    save_image(static / "stickers" / "star.webp")
    save_image(static / "items" / "kit.webp")
    save_image(static / "img" / "pitch.webp", mode="RGB")
    save_image(static / "pwa" / "icon-192.png", (192, 192), fmt="PNG")
    write_file(static / "icons" / "home.svg", TINY_SVG)
    write_file(static / "fonts" / "font.woff2", b"wOF2" + b"\0" * 100)
    write_file(static / "css" / "site.css", "body { margin: 0; }\n")
    assert check_images.check_static(static) == []


@pytest.mark.parametrize("name", ["photo.jpg", "photo.jpeg", "anim.gif", "favicon.ico"])
def test_jpg_gif_and_friends_are_refused_anywhere(static: Path, name: str) -> None:
    write_file(static / "img" / name, b"whatever")
    [problem] = check_images.check_static(static)
    assert "не се допуска" in problem


def test_png_outside_pwa_is_refused(static: Path) -> None:
    save_image(static / "img" / "logo.png", fmt="PNG")
    [problem] = check_images.check_static(static)
    assert "static/img/" in problem and ".webp" in problem


def test_svg_outside_icons_is_refused(static: Path) -> None:
    write_file(static / "img" / "logo.svg", TINY_SVG)
    [problem] = check_images.check_static(static)
    assert "static/img/" in problem


@pytest.mark.parametrize(
    "svg",
    [
        '<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>',
        '<svg xmlns="http://www.w3.org/2000/svg" onload="alert(1)"></svg>',
        '<svg xmlns="http://www.w3.org/2000/svg"><a href="https://example.com"></a></svg>',
        '<svg xmlns="http://www.w3.org/2000/svg"><use xlink:href="other.svg#a"/></svg>',
        '<svg xmlns="http://www.w3.org/2000/svg"><image href="data:image/png;base64,AAAA"/></svg>',
        '<svg xmlns="http://www.w3.org/2000/svg" style="fill: url(https://x.example/a)"></svg>',
    ],
)
def test_unsafe_svg_is_refused(static: Path, svg: str) -> None:
    write_file(static / "icons" / "bad.svg", svg)
    assert check_images.check_static(static) != []


def test_svg_with_internal_references_passes(static: Path) -> None:
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink">'
        '<defs><linearGradient id="g"/></defs><use xlink:href="#g"/>'
        '<path fill="url(#g)" d="M0 0"/></svg>'
    )
    write_file(static / "icons" / "good.svg", svg)
    assert check_images.check_static(static) == []


def test_file_over_its_category_limit_is_refused(static: Path) -> None:
    path = save_noise(static / "stickers" / "huge.webp", 200)
    assert path.stat().st_size > 40 * KB
    problems = check_images.check_static(static)
    assert any("huge.webp" in p and "лимитът за static/stickers/ е 40 KB" in p for p in problems)


def test_image_in_an_unknown_folder_is_refused(static: Path) -> None:
    save_image(static / "logo.webp")
    save_image(static / "css" / "bg.webp")
    problems = check_images.check_static(static)
    assert len(problems) == 2
    assert all("непозната папка" in p for p in problems)


def test_css_and_js_are_not_images(static: Path) -> None:
    write_file(static / "js" / "htmx.min.js", "/* js */\n")
    write_file(static / "css" / "site.css", "body {}\n")
    assert check_images.check_static(static) == []


def test_avatar_layers_must_share_one_size(static: Path) -> None:
    save_image(static / "avatar" / "base.webp", (64, 96))
    save_image(static / "avatar" / "hats" / "cap.webp", (64, 64))
    [problem] = check_images.check_static(static)
    assert "различен размер" in problem


def test_avatar_layer_without_transparency_is_refused(static: Path) -> None:
    save_image(static / "avatar" / "base.webp", (64, 96), mode="RGB")
    [problem] = check_images.check_static(static)
    assert "без прозрачност" in problem


def test_file_that_is_not_what_its_name_says_is_refused(static: Path) -> None:
    save_image(static / "img" / "photo.webp", fmt="PNG")
    [problem] = check_images.check_static(static)
    assert "файлът е PNG" in problem


def test_total_over_budget_is_refused(static: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(check_images, "TOTAL_MAX_BYTES", 1024)
    write_file(static / "js" / "big.js", "x" * 2048)
    [problem] = check_images.check_static(static)
    assert "static/ е общо" in problem


def test_the_real_static_folder_is_within_budget() -> None:
    assert check_images.check_static(REPO_ROOT / "static") == []
