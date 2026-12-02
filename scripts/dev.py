#!/usr/bin/env python
"""Един скрипт за локалната среда.

    python scripts/dev.py setup      # .env (с генериран ключ), база, миграции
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
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = ROOT / ".env"
ENV_EXAMPLE = ROOT / ".env.example"
COMPOSE_FILE = ROOT / "compose.dev.yaml"


def run(command: list[str], **kwargs: object) -> None:
    print(f"$ {' '.join(command)}")
    subprocess.run(command, cwd=ROOT, check=True, **kwargs)


def uv() -> str:
    found = shutil.which("uv")
    if not found:
        sys.exit("uv не е намерен. Инсталирай го: https://docs.astral.sh/uv/")
    return found


def compose() -> list[str]:
    if shutil.which("docker"):
        return ["docker", "compose", "-f", str(COMPOSE_FILE)]
    if shutil.which("podman-compose"):
        return ["podman-compose", "-f", str(COMPOSE_FILE)]
    sys.exit("Няма docker или podman-compose. Вдигни PostgreSQL 18 сам и попълни DB_* в .env.")


def manage(args: list[str]) -> None:
    run([uv(), "run", "--env-file", str(ENV_FILE), "python", "manage.py", *args])


def write_env_file() -> None:
    if ENV_FILE.exists():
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


def cmd_setup() -> None:
    write_env_file()
    run([uv(), "sync"])
    run([*compose(), "up", "-d", "--wait"])
    manage(["migrate"])
    print("\nГотово. Пусни: python scripts/dev.py start")


def cmd_start() -> None:
    run([*compose(), "up", "-d", "--wait"])
    manage(["runserver"])


def cmd_test() -> None:
    run([uv(), "run", "--env-file", str(ENV_FILE), "pytest"])


def cmd_reset_db() -> None:
    answer = input("Това трие локалната база напълно. Пиши 'да' за продължение: ")
    if answer.strip().lower() != "да":
        sys.exit("Отказано.")
    run([*compose(), "down", "-v"])
    run([*compose(), "up", "-d", "--wait"])
    manage(["migrate"])


def cmd_seed() -> None:
    print("Зареждането на съдържание идва с парче 1 (manage.py load_content).")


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
