"""Slice 4b, behaviour 46: Cyrillic data files work whatever the system encoding is.

On Windows the default encoding for files is the ANSI code page (cp1251 for a
Bulgarian system), not UTF-8. Every text file is therefore opened with an
explicit encoding; this test checks the code for it, and loads the Cyrillic
files in a process whose default encoding is not UTF-8.
"""

from __future__ import annotations

import ast
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CHECKED = ["apps", "config", "scripts", "tests", "manage.py"]


def _python_files() -> list[Path]:
    files: list[Path] = []
    for entry in CHECKED:
        path = ROOT / entry
        files.extend([path] if path.is_file() else sorted(path.rglob("*.py")))
    return files


def _text_mode_without_encoding(call: ast.Call) -> bool:
    keywords = {keyword.arg for keyword in call.keywords}
    if "encoding" in keywords:
        return False
    func = call.func
    if isinstance(func, ast.Attribute) and func.attr in {"read_text", "write_text"}:
        return True
    is_builtin_open = isinstance(func, ast.Name) and func.id == "open"
    is_path_open = isinstance(func, ast.Attribute) and func.attr == "open"
    if not (is_builtin_open or is_path_open):
        return False
    position = 1 if is_builtin_open else 0
    mode = call.args[position] if len(call.args) > position else None
    for keyword in call.keywords:
        if keyword.arg == "mode":
            mode = keyword.value
    if mode is None:
        # Path.open() with no arguments is text mode; Image.open(path) is not ours to judge.
        return (is_path_open and not call.args) or is_builtin_open
    return isinstance(mode, ast.Constant) and "b" not in str(mode.value)


def test_every_text_file_is_opened_with_an_explicit_encoding() -> None:
    offenders = [
        f"{path.relative_to(ROOT)}:{node.lineno}"
        for path in _python_files()
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        if isinstance(node, ast.Call) and _text_mode_without_encoding(node)
    ]
    assert offenders == []


def test_the_cyrillic_files_load_when_the_system_encoding_is_not_utf8() -> None:
    code = (
        "import locale, django; django.setup();"
        "from django.conf import settings;"
        "from apps.accounts import legal, nicknames;"
        "words = nicknames.load(settings.NICKNAMES_PATH);"
        "texts = legal.load(settings.LEGAL_DIR);"
        "print(locale.getpreferredencoding(False));"
        "print(words.adjectives[0][0].encode('unicode_escape').decode('ascii'));"
        "print(texts.consent.version)"
    )
    environment = {
        **os.environ,
        "DJANGO_SETTINGS_MODULE": "config.settings",
        "PYTHONUTF8": "0",
        "PYTHONCOERCECLOCALE": "0",
        "LC_ALL": "C",
        "LANG": "C",
        "PYTHONIOENCODING": "ascii",
    }
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=ROOT,
        env=environment,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    encoding, first_word, version = result.stdout.split()
    if sys.platform != "win32":
        assert encoding.lower().replace("-", "") not in {"utf8"}  # the test really bites
    assert first_word.encode("ascii").decode("unicode_escape") == "Смел"
    assert version == "2"
