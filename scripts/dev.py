#!/usr/bin/env python
"""Един скрипт за локалната среда.

    python scripts/dev.py setup      # .env (и липсващите в него), git hooks, база, миграции
    python scripts/dev.py start      # вдига базата и пуска сървъра
    python scripts/dev.py test       # пълните тестове
    python scripts/dev.py reset-db   # трие базата и я вдига наново
    python scripts/dev.py seed       # зарежда съдържанието (идва с парче 1)

Скриптът е нарочно без зависимости: пуска се с какъвто и да е Python 3.13,
преди да има виртуална среда.
"""

from __future__ import annotations

import argparse
import secrets
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = ROOT / ".env"
ENV_EXAMPLE = ROOT / ".env.example"
COMPOSE_FILE = ROOT / "compose.dev.yaml"
HOOKS_DIR = "scripts/hooks"

GITLEAKS_MISSING = """\
ВНИМАНИЕ: gitleaks липсва. Без него pre-push hook спира всеки push.
  Windows:  winget install --id Gitleaks.Gitleaks -e
            (или gitleaks.exe от https://github.com/gitleaks/gitleaks/releases в PATH)
  Версията е в scripts/githooks.py (GITLEAKS_VERSION) - същата като в CI.
  След инсталацията рестартирай терминала и PyCharm."""


def run(command: list[str], **kwargs: object) -> None:
    print(f"$ {' '.join(command)}")
    subprocess.run(command, cwd=ROOT, check=True, **kwargs)


def uv() -> str:
    found = shutil.which("uv")
    if not found:
        sys.exit("uv не е намерен. Инсталирай го: https://docs.astral.sh/uv/")
    return found


def compose(*, required: bool) -> list[str] | None:
    """The compose command, or None when there is none and the DB is external.

    Docker is one way to get PostgreSQL, not the only one: a natively installed
    server with the same DB_* values works just as well. Only reset-db truly
    needs compose, because only it owns the volume.
    """
    if shutil.which("docker"):
        return ["docker", "compose", "-f", COMPOSE_FILE.name]
    if shutil.which("podman-compose"):
        return ["podman-compose", "-f", COMPOSE_FILE.name]
    message = "Няма docker или podman-compose."
    if required:
        sys.exit(f"{message} Тази команда работи само с контейнер.")
    print(f"{message} Разчитам на PostgreSQL 18, вдигнат от теб, с DB_* от .env.")
    return None


def database_up(*, required: bool = False) -> None:
    tool = compose(required=required)
    if tool is not None:
        run([*tool, "up", "-d", "--wait"])


def manage(args: list[str]) -> None:
    # Relative on purpose: on Windows, uv --env-file eats the backslashes of an
    # absolute path. run() sets cwd=ROOT anyway.
    run([uv(), "run", "--env-file", ENV_FILE.name, "python", "manage.py", *args])


def _names(text: str) -> list[str]:
    names = []
    for raw in text.splitlines():
        line = raw.strip()
        if line and not line.startswith("#") and "=" in line:
            names.append(line.split("=", 1)[0].strip())
    return names


def add_missing_variables(env_file: Path = ENV_FILE, example: Path = ENV_EXAMPLE) -> list[str]:
    """Appends to an existing .env each variable of .env.example it lacks.

    With the example's value - a new variable comes with a working local
    default (SITE_URL in slice 6). Nothing already in .env is touched.
    """
    template = example.read_text(encoding="utf-8")
    current = env_file.read_text(encoding="utf-8")
    have = set(_names(current))
    lines = [
        raw.strip()
        for raw in template.splitlines()
        if raw.strip() and not raw.strip().startswith("#") and "=" in raw
    ]
    missing = [line for line in lines if line.split("=", 1)[0].strip() not in have]
    if missing:
        separator = "" if current.endswith("\n") or not current else "\n"
        addition = "\n# Добавено от scripts/dev.py setup (ново в .env.example)\n"
        env_file.write_text(
            current + separator + addition + "\n".join(missing) + "\n", encoding="utf-8"
        )
    return [line.split("=", 1)[0].strip() for line in missing]


def write_env_file() -> None:
    if ENV_FILE.exists():
        added = add_missing_variables()
        if added:
            print(f".env съществува - добавих липсващите: {', '.join(added)}.")
        else:
            print(".env вече съществува - не го пипам.")
        return
    template = ENV_EXAMPLE.read_text(encoding="utf-8")
    template = template.replace(
        "DJANGO_SECRET_KEY=change-me-locally", f"DJANGO_SECRET_KEY={secrets.token_urlsafe(64)}"
    )
    template = template.replace(
        "DB_PASSWORD=change-me-locally", f"DB_PASSWORD={secrets.token_urlsafe(24)}"
    )
    ENV_FILE.write_text(template, encoding="utf-8")
    print(f"Създадох {ENV_FILE.name} с генериран SECRET_KEY и парола за базата.")
    print("Попълни CONTENT_VIDEO_DIR с абсолютен път до папката с клиповете.")


def install_hooks(root: Path = ROOT, which: Callable[[str], str | None] = shutil.which) -> None:
    """Points git at the hooks kept in the repository. Safe to run again."""
    subprocess.run(["git", "config", "core.hooksPath", HOOKS_DIR], cwd=root, check=True)
    print(f"Git hooks: включени ({HOOKS_DIR}/pre-commit, {HOOKS_DIR}/pre-push).")
    if which("gitleaks") is None:
        print(GITLEAKS_MISSING)


def cmd_setup() -> None:
    write_env_file()
    install_hooks()
    run([uv(), "sync"])
    database_up()
    manage(["migrate"])
    print("\nГотово. Пусни: python scripts/dev.py start")


def cmd_start() -> None:
    database_up()
    manage(["runserver"])


def cmd_test() -> None:
    database_up()
    run([uv(), "run", "--env-file", ENV_FILE.name, "pytest"])


def cmd_reset_db() -> None:
    tool = compose(required=True)
    if tool is None:  # pragma: no cover - compose(required=True) has already exited
        return
    answer = input("Това трие локалната база напълно. Пиши 'да' за продължение: ")
    if answer.strip().lower() != "да":
        sys.exit("Отказано.")
    run([*tool, "down", "-v"])
    run([*tool, "up", "-d", "--wait"])
    manage(["migrate"])


def cmd_seed() -> None:
    database_up()
    manage(["load_content"])


COMMANDS = {
    "setup": cmd_setup,
    "start": cmd_start,
    "test": cmd_test,
    "reset-db": cmd_reset_db,
    "seed": cmd_seed,
}


def main() -> None:
    parser = argparse.ArgumentParser(description="Локална среда на StarLockerRoom")
    parser.add_argument("command", choices=sorted(COMMANDS))
    args = parser.parse_args()
    COMMANDS[args.command]()


if __name__ == "__main__":
    main()
