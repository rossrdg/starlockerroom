"""pip-audit over the exact versions in uv.lock, with exceptions that expire.

    uv run python scripts/audit.py

Exceptions live in scripts/audit-exceptions.toml. Each one names the
vulnerability, says why it is accepted and until when - at most 90 days ahead.
An expired exception fails the run, so nothing is accepted forever by silence.
"""

from __future__ import annotations

import datetime as dt
import json
import shutil
import subprocess
import sys
import tempfile
import tomllib
from dataclasses import dataclass
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
EXCEPTIONS_FILE = ROOT / "scripts" / "audit-exceptions.toml"
MAX_DAYS = 90
KEYS = frozenset({"id", "reason", "until"})


@dataclass(frozen=True)
class Waiver:
    id: str
    reason: str
    until: dt.date


@dataclass(frozen=True)
class Vulnerability:
    package: str
    version: str
    id: str
    aliases: frozenset[str]
    fix_versions: tuple[str, ...]

    def names(self) -> frozenset[str]:
        return self.aliases | {self.id}


@dataclass
class Outcome:
    blocking: list[Vulnerability]
    accepted: list[tuple[Vulnerability, Waiver]]
    unused: list[Waiver]


def today_in_sofia() -> dt.date:
    return dt.datetime.now(tz=ZoneInfo("Europe/Sofia")).date()


def load_exceptions(text: str, today: dt.date) -> tuple[list[Waiver], list[str]]:
    """Parses and validates the exceptions file. Returns the exceptions and the errors."""
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        return [], [f"audit-exceptions.toml не е валиден TOML: {error}"]

    errors: list[str] = []
    unknown_tables = set(data) - {"exception"}
    if unknown_tables:
        errors.append(
            f"Непознати ключове: {', '.join(sorted(unknown_tables))}. "
            "Позволено е само [[exception]]."
        )

    exceptions: list[Waiver] = []
    seen: set[str] = set()
    for number, entry in enumerate(data.get("exception", []), start=1):
        where = f"Изключение №{number}"
        if not isinstance(entry, dict):
            errors.append(f"{where}: трябва да е таблица [[exception]].")
            continue
        missing = KEYS - entry.keys()
        extra = entry.keys() - KEYS
        if missing:
            errors.append(f"{where}: липсва {', '.join(sorted(missing))}.")
        if extra:
            errors.append(f"{where}: непознато поле {', '.join(sorted(extra))}.")
        if missing or extra:
            continue

        vuln_id, reason, until = entry["id"], entry["reason"], entry["until"]
        where = f"Изключение {vuln_id}"
        if not isinstance(vuln_id, str) or not vuln_id.strip():
            errors.append(f"Изключение №{number}: id трябва да е непразен текст.")
            continue
        if not isinstance(reason, str) or not reason.strip():
            errors.append(f"{where}: причината е празна.")
            continue
        if not isinstance(until, dt.date) or isinstance(until, dt.datetime):
            errors.append(f"{where}: until трябва да е дата без час, например 2027-01-15.")
            continue
        if until < today:
            errors.append(
                f"{where}: изтекло на {until}. Обнови пакета или поднови изключението с причина."
            )
            continue
        if (until - today).days > MAX_DAYS:
            errors.append(f"{where}: срокът {until} е над {MAX_DAYS} дни напред.")
            continue
        if vuln_id in seen:
            errors.append(f"{where}: записано два пъти.")
            continue
        seen.add(vuln_id)
        exceptions.append(Waiver(vuln_id, reason.strip(), until))
    return exceptions, errors


def parse_report(report: dict) -> list[Vulnerability]:
    """Reads pip-audit's JSON (`--format json`), one entry per package, version and id."""
    found: dict[tuple[str, str, str], Vulnerability] = {}
    for dependency in report.get("dependencies", []):
        for vuln in dependency.get("vulns", []):
            key = (dependency["name"], dependency.get("version", "?"), vuln["id"])
            found[key] = Vulnerability(
                package=dependency["name"],
                version=dependency.get("version", "?"),
                id=vuln["id"],
                aliases=frozenset(vuln.get("aliases", [])),
                fix_versions=tuple(vuln.get("fix_versions", [])),
            )
    return list(found.values())


def evaluate(vulnerabilities: list[Vulnerability], exceptions: list[Waiver]) -> Outcome:
    outcome = Outcome(blocking=[], accepted=[], unused=[])
    used: set[str] = set()
    for vuln in vulnerabilities:
        match = next((e for e in exceptions if e.id in vuln.names()), None)
        if match is None:
            outcome.blocking.append(vuln)
        else:
            used.add(match.id)
            outcome.accepted.append((vuln, match))
    outcome.unused = [e for e in exceptions if e.id not in used]
    return outcome


def run_pip_audit() -> dict:
    """Exports uv.lock with hashes and audits exactly that, without resolving anything."""
    uv = shutil.which("uv")
    if uv is None:
        sys.exit("uv не е намерен в PATH.")
    with tempfile.TemporaryDirectory() as tmp:
        requirements = Path(tmp) / "requirements.txt"
        subprocess.run(
            [uv, "export", "--frozen", "--all-groups", "--no-emit-project", "--no-header",
             "--format", "requirements-txt", "--output-file", str(requirements)],
            cwd=ROOT, check=True, capture_output=True,
        )  # fmt: skip
        result = subprocess.run(
            [sys.executable, "-m", "pip_audit", "--requirement", str(requirements),
             "--require-hashes", "--disable-pip", "--format", "json", "--progress-spinner", "off"],
            cwd=ROOT, check=False, capture_output=True, text=True, encoding="utf-8",
        )  # fmt: skip
    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError:
        sys.exit(f"pip-audit не върна отчет (код {result.returncode}):\n{result.stderr}")


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]

    today = today_in_sofia()
    text = EXCEPTIONS_FILE.read_text(encoding="utf-8") if EXCEPTIONS_FILE.exists() else ""
    exceptions, errors = load_exceptions(text, today)
    if errors:
        print("\n".join(errors))
        return 1

    outcome = evaluate(parse_report(run_pip_audit()), exceptions)

    for vuln, exception in outcome.accepted:
        days = (exception.until - today).days
        print(
            f"Пропуснато: {vuln.package} {vuln.version} {vuln.id} - "
            f"още {days} дни ({exception.reason})"
        )
    for exception in outcome.unused:
        print(f"Предупреждение: {exception.id} вече не се среща. Изтрий изключението.")
    for vuln in outcome.blocking:
        fix = ", ".join(vuln.fix_versions) or "още няма"
        print(f"УЯЗВИМОСТ: {vuln.package} {vuln.version} {vuln.id} - поправка: {fix}")

    if outcome.blocking:
        print("\nОбнови пакета (uv lock --upgrade-package <име>) или запиши изключение със срок.")
        return 1
    print("pip-audit: няма непокрити уязвимости.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
