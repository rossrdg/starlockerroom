"""Slice 9a, behaviours 92-102: "Футболни игри" - the frame, the checks, the penalties.

The games are read from the real data/content. Tests that sign a game off or
break a file work on a copy of data/content in a temporary folder - the real
files are never touched.
"""

from __future__ import annotations

import datetime as dt
import re
import shutil
from io import StringIO
from pathlib import Path

import pytest
from django.core.management import call_command
from django.test import Client
from django.urls import reverse

from apps.content.loading import (
    EMOJI,
    GAME_MAX_BYTES,
    ContentError,
    game_file_problems,
    read_content,
)
from apps.content.models import Game
from apps.content.services import load_content
from apps.locker import games
from apps.progress.models import Action
from tests.conftest import GOOD_PASSWORD

pytestmark = pytest.mark.django_db

ROOT = Path(__file__).resolve().parent.parent
REAL_CONTENT = ROOT / "data" / "content"
PENALTIES = REAL_CONTENT / "games" / "penalties.html"
PUZZLE = REAL_CONTENT / "games" / "ball-puzzle.html"
LINE_UP = REAL_CONTENT / "games" / "line-up.html"
MATCH_READY = REAL_CONTENT / "games" / "match-ready.html"


# --- Fixtures and helpers --------------------------------------------------------------


@pytest.fixture
def content(settings) -> None:
    settings.SERVE_UNVERIFIED_CONTENT = True
    load_content()


@pytest.fixture
def kid(child_and_code, clock) -> Client:
    child, code = child_and_code
    browser = Client()
    browser.post(reverse("accounts:child-enter", args=[child.link_token]), {"code": code})
    return browser


@pytest.fixture
def copy(settings, tmp_path: Path) -> Path:
    """A copy of data/content to sign and break; the app reads the copy."""
    target = tmp_path / "content"
    shutil.copytree(REAL_CONTENT, target)
    settings.CONTENT_DIR = target
    settings.CONTENT_DAYS_DIR = target / "days"
    return target


def play_page(kid: Client) -> str:
    return kid.get(reverse("progress:play")).content.decode()


def line(kid: Client) -> str:
    found = re.search(r"Футболни игри</a>\s*·\s*(\d+ от \d+)", play_page(kid))
    return found[1] if found else ""


def read_story(kid: Client, clock, day: int) -> None:
    progress = kid.get(reverse("progress:play")).context["progress"]
    assert progress.today.day_number == day
    kid.post(reverse("progress:story"), {"day": day})


def play_to(kid: Client, clock, number: int) -> None:
    """Read the story of every day up to ``number``, one calendar day each."""
    for day in range(1, number + 1):
        read_story(kid, clock, day)
        if day < number:
            clock.advance(days=1)


def frame_url() -> str:
    return reverse("locker:game-frame", args=["penalties"])


def game_url() -> str:
    return reverse("locker:game", args=["penalties"])


def sign_in_database(game: Game) -> None:
    """Sign off in the test database only - the files are never touched."""
    game.checked_by = "test"
    game.checked_on = dt.date(2026, 12, 21)
    game.checked_hash = game.current_hash
    game.save()


GAMES_TOML = """
[[game]]
id = "{id}"
name = "Игра"
description = "Описание."
day = {day}
checked_by = ""
checked_on = ""
checked_hash = ""
"""


def write_game(folder: Path, content_id: str, html: str) -> None:
    (folder / "games").mkdir(exist_ok=True)
    (folder / "games" / f"{content_id}.html").write_text(html, encoding="utf-8")


def problems_of(folder: Path) -> list[str]:
    from django.conf import settings

    game = settings.GAME
    with pytest.raises(ContentError) as caught:
        read_content(folder, game["training"]["skills"], game["season"]["days"])
    return caught.value.problems


# --- 92-93: the line on /play/ follows the days started ---------------------------------


def test_92_the_game_opens_with_the_story_of_its_day(content, kid, clock) -> None:
    play_to(kid, clock, 5)
    assert line(kid) == "0 от 4"
    clock.advance(days=1)
    assert line(kid) == "0 от 4"  # day 6 is open, its story not read yet
    read_story(kid, clock, 6)
    assert line(kid) == "1 от 4"


def test_93_a_week_away_only_puts_the_game_off(content, kid, clock) -> None:
    play_to(kid, clock, 5)
    clock.advance(days=8)
    assert line(kid) == "0 от 4"
    read_story(kid, clock, 6)
    assert line(kid) == "1 от 4"


def test_92_no_games_no_line(settings, kid, clock, copy) -> None:
    (copy / "games.toml").unlink()
    shutil.rmtree(copy / "games")
    settings.SERVE_UNVERIFIED_CONTENT = True
    load_content()
    assert "Футболни игри" not in play_page(kid)


# --- 94: a locked game shows its name and day; its pages are 404 -----------------------


def test_94_a_locked_game_is_named_with_its_day_and_cannot_be_opened(content, kid, clock) -> None:
    page = kid.get(reverse("locker:games")).content.decode()
    assert "Дузпи · отключва се на ден 6" in page
    assert game_url() not in page
    assert kid.get(game_url()).status_code == 404
    assert kid.get(frame_url()).status_code == 404
    for unknown in ("nobody", "penalties-2"):
        assert kid.get(reverse("locker:game", args=[unknown])).status_code == 404
        assert kid.get(reverse("locker:game-frame", args=[unknown])).status_code == 404


def test_94_without_a_child_every_game_page_sends_to_play(client, content) -> None:
    for url in (reverse("locker:games"), game_url(), frame_url()):
        response = client.get(url)
        assert response.status_code == 302
        assert response["Location"] == reverse("progress:play")


# --- 95: the open game: the whole screen, "Затвори", a sandboxed frame ------------------


def test_95_an_open_game_fills_the_screen_in_a_sandbox(content, kid, clock) -> None:
    play_to(kid, clock, 6)
    listing = kid.get(reverse("locker:games")).content.decode()
    assert f'href="{game_url()}"' in listing

    response = kid.get(game_url())
    assert response.status_code == 200
    page = response.content.decode()
    frame = re.search(r"<iframe[^>]*>", page, re.S)[0]
    assert 'sandbox="allow-scripts"' in frame
    assert "allow-same-origin" not in page
    assert f'src="{frame_url()}"' in frame
    assert re.search(rf'<a href="{reverse("progress:play")}">Затвори</a>', page)
    assert response["Content-Security-Policy"] == games.PAGE_CSP
    assert "<script" not in page  # the page around the game runs nothing


def test_95_the_frame_is_the_file_under_its_own_csp(content, kid, clock) -> None:
    play_to(kid, clock, 6)
    response = kid.get(frame_url())
    assert response.status_code == 200
    assert response.content == PENALTIES.read_bytes()
    assert response["Content-Type"] == "text/html; charset=utf-8"
    csp = response["Content-Security-Policy"]
    assert csp.startswith("sandbox allow-scripts;")
    assert "allow-same-origin" not in csp
    for directive in ("default-src 'none'", "connect-src 'none'", "frame-ancestors 'self'"):
        assert directive in csp
    assert response["X-Frame-Options"] == "SAMEORIGIN"
    assert response["Referrer-Policy"] == "no-referrer"
    # Every other page still may not be framed at all.
    assert kid.get(reverse("progress:play"))["X-Frame-Options"] == "DENY"


def test_95_a_game_whose_file_is_gone_is_404(copy, settings, kid, clock) -> None:
    settings.SERVE_UNVERIFIED_CONTENT = True
    load_content()
    play_to(kid, clock, 6)
    (copy / "games" / "penalties.html").unlink()
    assert kid.get(frame_url()).status_code == 404


def test_95_the_game_is_not_in_static(content) -> None:
    """Served only by the app, under the CSP, to a child who has it open."""
    assert not list((ROOT / "static").rglob("*.html"))


# --- 96: a game gives nothing and keeps nothing -----------------------------------------


def test_96_playing_gives_nothing_and_stores_nothing(content, kid, clock, child_and_code) -> None:
    child = child_and_code[0]
    play_to(kid, clock, 6)
    before = list(Action.objects.filter(child=child).values_list("kind", "xp"))
    for _ in range(3):
        kid.get(game_url())
        kid.get(frame_url())
    assert list(Action.objects.filter(child=child).values_list("kind", "xp")) == before
    assert kid.post(game_url()).status_code == 405
    assert kid.post(frame_url()).status_code == 405


# --- 97: what a game file may not hold --------------------------------------------------


@pytest.mark.parametrize(
    "snippet",
    [
        '<script src="game.js"></script>',
        '<img src="https://example.com/a.png">',
        '<img src="//example.com/a.png">',
        "<style>@import 'x.css';</style>",
        "<style>body { background: url(//example.com/a.png); }</style>",
        '<link rel="stylesheet" href="a.css">',
        '<iframe src="a.html"></iframe>',
        '<meta http-equiv="refresh" content="0">',
        "<script>fetch('/play/');</script>",
        "<script>new XMLHttpRequest();</script>",
        "<script>new WebSocket('wss://x');</script>",
        "<script>localStorage.setItem('a', 1);</script>",
        "<script>sessionStorage.a = 1;</script>",
        "<script>indexedDB.open('a');</script>",
        "<script>document.cookie = 'a=1';</script>",
        "<script>navigator.sendBeacon('/a');</script>",
        "<script>window.open('/a');</script>",
        "<script>parent.postMessage('a', '*');</script>",
        "<p>Гол \u26bd</p>",
    ],
)
def test_97_a_game_may_not_reach_out_or_keep_anything(snippet: str) -> None:
    html = f"<!doctype html><html><body>{snippet}</body></html>"
    assert game_file_problems(html, len(html.encode())) != []


def test_97_a_game_has_a_size_limit_and_may_name_the_svg_namespace() -> None:
    svg = '<script>document.createElementNS("http://www.w3.org/2000/svg", "svg");</script>'
    assert game_file_problems(svg, len(svg)) == []
    assert game_file_problems(svg, GAME_MAX_BYTES + 1) != []


def test_97_load_content_refuses_a_bad_game_file(copy) -> None:
    write_game(copy, "penalties", "<script>fetch('/x')</script>")
    problems = problems_of(copy)
    assert any("penalties.html" in p and "fetch()" in p for p in problems)


# --- 98: only the owner's check shows a game; any change undoes it ----------------------


def unsign(folder: Path) -> None:
    """Every game of the copy unchecked - whatever the owner has signed in the real file.

    A test must not depend on which games are signed: the owner's check would break it.
    """
    path = folder / "games.toml"
    text = re.sub(
        r'^(checked_by|checked_on|checked_hash) = ".*"$',
        r'\1 = ""',
        path.read_text(encoding="utf-8"),
        flags=re.M,
    )
    path.write_text(text, encoding="utf-8")


def test_98_an_unchecked_game_is_nowhere(settings, kid, clock, copy) -> None:
    unsign(copy)
    settings.SERVE_UNVERIFIED_CONTENT = True
    load_content()
    play_to(kid, clock, 6)
    settings.SERVE_UNVERIFIED_CONTENT = False
    assert not Game.objects.get(content_id="penalties").is_checked
    assert "Футболни игри" not in play_page(kid)
    assert kid.get(game_url()).status_code == 404
    assert kid.get(frame_url()).status_code == 404
    sign_in_database(Game.objects.get(content_id="penalties"))
    assert line(kid) == "1 от 1"  # the unchecked puzzle is not counted either
    assert kid.get(frame_url()).status_code == 200


def test_98_check_game_signs_the_card_and_the_file(copy, settings, clock) -> None:
    unsign(copy)
    load_content()
    before = (copy / "games.toml").read_text(encoding="utf-8")
    call_command("check_game", "penalties", "--by", "Росен", stdout=StringIO())
    after = (copy / "games.toml").read_text(encoding="utf-8")
    changed = [
        (a, b) for a, b in zip(before.splitlines(), after.splitlines(), strict=True) if a != b
    ]
    assert [b.split(" = ")[0] for _a, b in changed] == ["checked_by", "checked_on", "checked_hash"]
    game = Game.objects.get(content_id="penalties")
    assert game.checked_by == "Росен"
    assert game.is_checked

    file = copy / "games" / "penalties.html"
    file.write_bytes(file.read_bytes() + b" ")
    assert not Game.objects.get(content_id="penalties").is_checked

    file.write_bytes(file.read_bytes()[:-1])
    assert Game.objects.get(content_id="penalties").is_checked
    text = after.replace('name = "Дузпи"', 'name = "Дузпи!"')
    (copy / "games.toml").write_text(text, encoding="utf-8")
    load_content()
    assert not Game.objects.get(content_id="penalties").is_checked


def test_98_check_game_refuses_what_is_not_there(copy) -> None:
    from django.core.management.base import CommandError

    with pytest.raises(CommandError):
        call_command("check_game", "nobody", "--by", "Росен")
    with pytest.raises(CommandError):
        call_command("check_game", "penalties", "--by", " ")


def test_98_check_game_stops_on_broken_files_and_touches_only_its_lines(copy) -> None:
    from django.core.management.base import CommandError

    from apps.content.management.commands.check_game import write_check

    values = {"checked_by": "Р", "checked_on": "2026-12-21", "checked_hash": "a" * 64}
    with pytest.raises(CommandError, match="Не намирам"):
        write_check('[[game]]\nid = "a"\n', "b", values)
    with pytest.raises(CommandError, match="липсват"):
        write_check('[[game]]\nid = "a"\nchecked_by = ""\n[[game]]\nid = "b"\n', "a", values)
    write_game(copy, "penalties", "<script>fetch('/x')</script>")
    with pytest.raises(CommandError, match="Поправи"):
        call_command("check_game", "penalties", "--by", "Росен", stderr=StringIO())


def test_98_nothing_but_the_owner_calls_check_game() -> None:
    deny = (ROOT / ".claude" / "settings.json").read_text(encoding="utf-8")
    assert "Bash(*check_game*)" in deny
    call = re.compile(r"""["']check_game["']""")
    offenders = []
    for folder in ("apps", "config", "scripts", ".github", ".claude"):
        for path in sorted((ROOT / folder).rglob("*")):
            if not path.is_file() or path.suffix not in {".py", ".yml", ".yaml", ".json", ".toml"}:
                continue
            if path.name == "check_game.py":
                continue
            if call.search(path.read_text(encoding="utf-8", errors="replace")):
                offenders.append(str(path.relative_to(ROOT)))
    assert offenders == []


# --- 99: games.toml is refused whole when anything in it is wrong -----------------------


def test_99_games_toml_is_checked(copy) -> None:
    write_game(copy, "second", "<p>игра</p>")
    write_game(copy, "Bad_Id", "<p>игра</p>")
    write_game(copy, "stray", "<p>без запис</p>")
    (copy / "games.toml").write_text(
        GAMES_TOML.format(id="penalties", day=6)
        + GAMES_TOML.format(id="second", day=6)
        + GAMES_TOML.format(id="penalties", day=7)
        + GAMES_TOML.format(id="Bad_Id", day=8)
        + GAMES_TOML.format(id="missing", day=9)
        + GAMES_TOML.format(id="late", day=31).replace('id = "late"', 'id = "late"\nrule = 9')
        + '\n[[game]]\nid = "extra"\nname = "Игра"\ndescription = "Д."\nday = 12\nxp = 5\n',
        encoding="utf-8",
    )
    text = "\n".join(problems_of(copy))
    assert "second: day 6 already unlocks penalties" in text
    assert "game id penalties is used twice" in text
    assert "Bad_Id: id is lower-case words" in text
    assert "missing: the game file missing.html is missing" in text
    assert "late: day 31 is after the season" in text
    assert "late: there is no rule 9" in text
    assert "extra: keys that do not belong: xp" in text
    assert "stray.html: a game file without a [[game]]" in text


def test_99_the_real_games_load(content) -> None:
    game = Game.objects.get(content_id="penalties")
    assert (game.day, game.rule, game.name) == (6, 1, "Дузпи")


# --- 100: the parent sees how many are open ---------------------------------------------


def test_100_the_parent_sees_the_games_on_the_dashboard(content, kid, clock) -> None:
    play_to(kid, clock, 6)
    parent = Client()
    parent.post(
        reverse("accounts:login"), {"email": "parent@example.com", "password": GOOD_PASSWORD}
    )
    page = parent.get(reverse("accounts:dashboard")).content.decode()
    assert "Футболни игри: 1 от 4" in page


# --- 101: the penalties, rewritten for the app ------------------------------------------


def test_101_the_penalties_carry_nothing_of_the_old_prototype() -> None:
    text = PENALTIES.read_text(encoding="utf-8")
    assert game_file_problems(text, len(text.encode())) == []
    assert not EMOJI.search(text)
    for gone in ("XP", "FIN", "PlayerFootage", "PLAYERFOOTAGE", "U14", "стикер", "user-scalable"):
        assert gone not in text
    assert re.search(r"const sound = \{\s*on: false,", text)  # silent until switched on


def test_101_the_penalties_wait_for_the_whistle() -> None:
    text = PENALTIES.read_text(encoding="utf-8")
    assert "Без сигнал на съдията дузпата се бие отново." in text
    assert "Знаеше ли?" in text


def test_101_the_end_screen_is_drawn_once() -> None:
    """A bug of 9a: finish() ran on every frame - a new fact each time, the screen shook."""
    text = PENALTIES.read_text(encoding="utf-8")
    finish = text[text.index("function finish()") :]
    assert 'game.phase = "over"' in finish[: finish.index("}")]


# --- 103-111: "Липсващи парчета" (slice 9b) ---------------------------------------------


def test_103_the_puzzle_opens_on_day_13(content, kid, clock) -> None:
    game = Game.objects.get(content_id="ball-puzzle")
    assert (game.day, game.rule, game.name) == (13, 2, "Липсващи парчета")
    play_to(kid, clock, 12)
    assert line(kid) == "1 от 4"
    clock.advance(days=1)
    read_story(kid, clock, 13)
    assert line(kid) == "2 от 4"
    assert (
        kid.get(reverse("locker:game-frame", args=["ball-puzzle"])).content == PUZZLE.read_bytes()
    )


def test_104_the_ball_of_rule_2_is_inside_the_file() -> None:
    import base64
    from io import BytesIO

    from PIL import Image

    text = PUZZLE.read_text(encoding="utf-8")
    assert game_file_problems(text, len(text.encode())) == []
    assert len(text.encode()) < GAME_MAX_BYTES
    encoded = re.search(r'"data:image/webp;base64,([A-Za-z0-9+/=]+)"', text)[1]
    ball = Image.open(BytesIO(base64.b64decode(encoded)))
    assert ball.format == "WEBP"
    assert ball.size[0] == ball.size[1]  # a square around the ball


def test_105_to_109_the_rules_of_the_puzzle() -> None:
    text = PUZZLE.read_text(encoding="utf-8")
    assert "const N = 6;" in text
    assert "const ROUNDS = [4, 5, 6];" in text
    assert "const TAP = 8;" in text
    # Twice as many pieces as holes: the right one and a decoy of the same outline.
    assert "pieces.push({ src: cell, shape: cell });" in text
    assert "pieces.push({ src: far, shape: cell });" in text
    # It lies only if it is the right piece and upright; otherwise it goes back.
    assert "p.src === hole.cell && p.rot % 4 === 0" in text
    assert "p.back = { x: p.x, y: p.y, t: 0 };" in text


def test_110_the_facts_are_the_legend_of_rule_2() -> None:
    import tomllib

    text = PUZZLE.read_text(encoding="utf-8")
    facts = re.search(r"const FACTS = \[(.*?)\];", text, re.S)[1]
    legend = tomllib.loads((REAL_CONTENT / "rules" / "rule-2.toml").read_text(encoding="utf-8"))
    for point in legend["point"]:
        core = point["text"].rstrip(".").split(" - ")[0].replace("Прави се", "се прави")
        assert core.lower() in facts.lower(), point["title"]
    assert "Знаеше ли?" in text
    assert "setInterval" not in text
    finish = text[text.index("function finish()") :]
    assert "function frame" not in finish[: finish.index("\n}\n")]


def test_111_silent_and_big_enough_for_a_finger() -> None:
    text = PUZZLE.read_text(encoding="utf-8")
    assert re.search(r"const sound = \{\s*on: false,", text)
    assert "Math.max(44," in text
    assert not EMOJI.search(text)


# --- 112-119: "Подреди отбора" (slice 9c) -----------------------------------------------


def test_112_the_line_up_opens_on_day_20(content, kid, clock) -> None:
    game = Game.objects.get(content_id="line-up")
    assert (game.day, game.rule, game.name) == (20, 3, "Подреди отбора")
    play_to(kid, clock, 19)
    assert line(kid) == "2 от 4"
    clock.advance(days=1)
    read_story(kid, clock, 20)
    assert line(kid) == "3 от 4"
    assert kid.get(reverse("locker:game-frame", args=["line-up"])).content == LINE_UP.read_bytes()


def test_113_three_rounds() -> None:
    text = LINE_UP.read_text(encoding="utf-8")
    assert 'const NAMES = ["Излез на терена", "Смяна", "Без повече смени"];' in text
    assert '"Кръг " + (index + 1) + " от 3 · "' in text


def test_114_a_bench_of_fourteen_with_two_keepers() -> None:
    text = LINE_UP.read_text(encoding="utf-8")
    assert "const KEEPERS = [1, 12];" in text
    assert "[...Array(14).keys()]" in text


def test_115_the_referee_speaks_the_legend_of_rule_3() -> None:
    import tomllib

    text = LINE_UP.read_text(encoding="utf-8")
    legend = tomllib.loads((REAL_CONTENT / "rules" / "rule-3.toml").read_text(encoding="utf-8"))
    for point in legend["point"]:
        assert f'"{point["text"]}"' in text, point["title"]
    check = text[text.index("function checkLineUp()") : text.index("// Round 2:")]
    order = [check.index(f"LAW.{key}") for key in ("most", "keeper", "least", "captain")]
    assert order == sorted(order)
    # Two keepers: the words of the evening question of day 17, signed off with rule 3.
    day_17 = next(q for q in legend["question"] if q["day"] == 17)
    assert day_17["feedback_wrong"] in text


def test_116_the_substitution_is_exactly_the_one_asked() -> None:
    text = LINE_UP.read_text(encoding="utf-8")
    check = text[text.index("function checkSub()") : text.index("// Round 3:")]
    for words in (
        "още е на терена",
        "още е на пейката",
        "не трябваше да излиза",
        "не трябваше да влиза",
        "Капитанът излезе",
    ):
        assert words in check
    assert "game.subs = [[order[0], 13], [order[1], 14]];" in text  # one of the two is the captain


def test_117_the_match_stops_under_seven() -> None:
    text = LINE_UP.read_text(encoding="utf-8")
    assert "const right = count >= 7;" in text
    assert "while (left >= 7)" in text


def test_118_the_end_screen_tells_one_point_of_the_legend() -> None:
    text = LINE_UP.read_text(encoding="utf-8")
    assert "const FACTS = Object.values(LAW);" in text
    assert "Знаеше ли?" in text
    finish = text[text.index("function finish()") :]
    assert "function frame" not in finish[: finish.index("\n}\n")]


def test_119_silent_big_enough_and_clean() -> None:
    text = LINE_UP.read_text(encoding="utf-8")
    assert re.search(r"const sound = \{\s*on: false,", text)
    assert "Math.max(44," in text
    assert game_file_problems(text, len(text.encode())) == []
    assert len(text.encode()) < GAME_MAX_BYTES


# --- 120-127: "Готов за мача" (slice 9d) ------------------------------------------------


def legend(number: int) -> dict:
    import tomllib

    path = REAL_CONTENT / "rules" / f"rule-{number}.toml"
    return tomllib.loads(path.read_text(encoding="utf-8"))


def test_120_match_ready_opens_on_day_27(content, kid, clock) -> None:
    game = Game.objects.get(content_id="match-ready")
    assert (game.day, game.rule, game.name) == (27, 4, "Готов за мача")
    play_to(kid, clock, 26)
    assert line(kid) == "3 от 4"
    clock.advance(days=1)
    read_story(kid, clock, 27)
    assert line(kid) == "4 от 4"
    frame = kid.get(reverse("locker:game-frame", args=["match-ready"]))
    assert frame.content == MATCH_READY.read_bytes()


def test_121_three_rounds_and_a_clock_that_only_shows() -> None:
    text = MATCH_READY.read_text(encoding="utf-8")
    assert 'const NAMES = ["Облечи играча", "Обецата", "Вратарят"];' in text
    assert '"Кръг " + (index + 1) + " от 3 · "' in text
    assert 'getElementById("clock").textContent = clock(' in text


def test_122_guards_go_under_the_socks() -> None:
    text = MATCH_READY.read_text(encoding="utf-8")
    drop = text[text.index("function onUp()") :]
    drop = drop[: drop.index("\n}\n")]
    assert 'slot === "guards" && game.wearing.socks' in drop
    assert "LAW.socks" in drop
    assert "game.tray.push(game.wearing[slot])" in drop  # a second item sends the first back


def test_123_the_referee_checks_in_the_order_of_the_legend() -> None:
    text = MATCH_READY.read_text(encoding="utf-8")
    for point in legend(4)["point"]:
        assert f'"{point["text"]}"' in text, point["title"]
    check = text[text.index("function check()") :]
    check = check[: check.index("\n}\n")]
    order = [
        check.index(f"LAW.{key}")
        for key in ("shirt", "shorts", "guards", "socks", "boots", "safety")
    ]
    assert order == sorted(order)


def test_124_the_earring_comes_off() -> None:
    text = MATCH_READY.read_text(encoding="utf-8")
    assert (
        'const REMOVE = "Опасните предмети се свалят, не се залепват с лента и не се покриват.";'
        in text
    )
    assert remove_in(legend(4))
    earring = text[text.index("function earring(choice)") :]
    assert 'if (choice !== "off") return referee(REMOVE);' in earring
    assert '["shirt"]' in earring[: earring.index("\n}\n")]  # then a player in a vest


def remove_in(rule: dict) -> bool:
    safety = next(p for p in rule["point"] if p["title"] == "Безопасност")
    return safety["text"].endswith(
        "Опасните предмети се свалят, не се залепват с лента и не се покриват."
    )


def test_125_the_keeper_wears_a_colour_of_his_own() -> None:
    text = MATCH_READY.read_text(encoding="utf-8")
    keeper = next(p for p in legend(3)["point"] if p["title"] == "Вратар")
    assert f'const KEEPER = "{keeper["text"]}";' in text
    colour = text[text.index("function keeperColour(choice)") :]
    colour = colour[: colour.index("\n}\n")]
    assert colour.count("return referee(") == 2  # the team's colour and the referee's: no


def test_126_the_end_screen_tells_one_point_of_rule_4() -> None:
    text = MATCH_READY.read_text(encoding="utf-8")
    assert "const FACTS = Object.values(LAW);" in text
    assert "Знаеше ли?" in text
    finish = text[text.index("function finish()") :]
    assert "function frame" not in finish[: finish.index("\n}\n")]


def test_127_silent_big_enough_and_clean() -> None:
    text = MATCH_READY.read_text(encoding="utf-8")
    assert re.search(r"const sound = \{\s*on: false,", text)
    assert "Math.max(56," in text  # the cards of the items
    assert game_file_problems(text, len(text.encode())) == []
    assert len(text.encode()) < GAME_MAX_BYTES
