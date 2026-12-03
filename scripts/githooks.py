"""Git hooks of StarLockerRoom: pre-commit and pre-push.

Git runs the thin sh wrappers in scripts/hooks/ (switched on by
`python scripts/dev.py setup` through core.hooksPath). They start this module
inside the project's uv environment, so ruff and Pillow come from uv.lock.

The hooks are a convenience, not the wall: `git commit --no-verify` skips them.
CI runs the same checks and is the real gate.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parent.parent

MAX_FILE_BYTES = 1024 * 1024
PROTECTED_REF = "refs/heads/main"
GITLEAKS_VERSION = "8.30.1"

GITLEAKS_MISSING = f"""\
gitleaks не е намерен в PATH, затова push-ът е спрян.
Без него тайна може да стигне до GitHub, преди CI да я види.

  Windows:  winget install --id Gitleaks.Gitleaks -e
            или gitleaks_{GITLEAKS_VERSION}_windows_x64.zip от
            https://github.com/gitleaks/gitleaks/releases - gitleaks.exe в PATH
  Версия:   {GITLEAKS_VERSION}, същата като в CI.

След инсталацията рестартирай терминала (и PyCharm), за да види новия PATH."""

# Runs a command in a directory and returns its exit code.
Runner = Callable[[Sequence[str], Path], int]
# Finds an executable in PATH, like shutil.which.
Which = Callable[[str], str | None]


def run(command: Sequence[str], cwd: Path) -> int:
    return subprocess.run(list(command), cwd=cwd, check=False).returncode


def git(root: Path, *args: str, stdin: str | None = None) -> str:
    result = subprocess.run(
        ["git", *args],
        cwd=root,
        input=stdin,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    return result.stdout


# --- pre-commit --------------------------------------------------------------


def staged_files(root: Path) -> list[str]:
    """Added, copied, modified or renamed paths in the index (deletions are fine)."""
    out = git(root, "diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z")
    return [path for path in out.split("\0") if path]


def forbidden_env_files(paths: Iterable[str]) -> list[str]:
    """`.env` and `.env.*` hold secrets; only `.env.example` belongs in git."""
    found = []
    for path in paths:
        name = PurePosixPath(path).name
        if name == ".env" or (name.startswith(".env.") and name != ".env.example"):
            found.append(path)
    return found


def oversized(
    root: Path, paths: Sequence[str], limit: int = MAX_FILE_BYTES
) -> list[tuple[str, int]]:
    """Staged blobs bigger than the limit, measured in the index, not on disk."""
    if not paths:
        return []
    query = "".join(f":{path}\n" for path in paths)
    sizes = git(root, "cat-file", "--batch-check=%(objectsize)", stdin=query).splitlines()
    return [
        (path, int(size))
        for path, size in zip(paths, sizes, strict=True)
        if size.isdigit() and int(size) > limit
    ]


def touches(paths: Iterable[str], folder: str) -> bool:
    return any(path.startswith(f"{folder}/") for path in paths)


def run_pre_commit(root: Path, runner: Runner = run, which: Which = shutil.which) -> int:
    paths = staged_files(root)
    if not paths:
        return 0
    failed = False

    for path in forbidden_env_files(paths):
        failed = True
        print(f"{path}: файл с тайни не влиза в git. Махни го: git restore --staged {path}")

    for path, size in oversized(root, paths):
        failed = True
        print(
            f"{path}: {size / 1024 / 1024:.1f} MB, таванът е {MAX_FILE_BYTES // 1024 // 1024} MB. "
            "Видеата и оригиналите на картинките живеят извън репото."
        )

    python_files = [path for path in paths if path.endswith(".py")]
    if python_files:
        ruff = [sys.executable, "-m", "ruff"]
        if runner([*ruff, "check", "--force-exclude", *python_files], root):
            failed = True
            print("ruff намери грешки (горе). Част от тях оправя: uv run ruff check --fix .")
        if runner([*ruff, "format", "--check", "--force-exclude", *python_files], root):
            failed = True
            print("Файлове без формат (горе). Оправи ги: uv run ruff format .")

    if touches(paths, "data"):
        uv = which("uv")
        if not (root / ".env").exists() or uv is None:
            failed = True
            print("Пипаш data/, но няма .env или uv. Пусни: python scripts/dev.py setup")
        elif runner(
            [uv, "run", "--env-file", ".env", "python", "manage.py", "load_content", "--check"],
            root,
        ):
            failed = True
            print("Съдържанието в data/ не минава проверката (горе).")

    if touches(paths, "static"):
        if runner([sys.executable, str(Path("scripts") / "check_images.py")], root):
            failed = True
            print("Картинките в static/ не минават проверката (горе). Виж docs/art-checklist.md.")

    return 1 if failed else 0


# --- pre-push ----------------------------------------------------------------


@dataclass(frozen=True)
class RefUpdate:
    local_ref: str
    local_sha: str
    remote_ref: str
    remote_sha: str


def is_zero(sha: str) -> bool:
    return set(sha) == {"0"}


def parse_updates(lines: Iterable[str]) -> list[RefUpdate]:
    """Git feeds pre-push one line per ref: <local ref> <local sha> <remote ref> <remote sha>."""
    updates = []
    for line in lines:
        parts = line.split()
        if len(parts) == 4:
            updates.append(RefUpdate(*parts))
    return updates


def commit_exists(root: Path, sha: str) -> bool:
    result = subprocess.run(
        ["git", "cat-file", "-e", f"{sha}^{{commit}}"], cwd=root, capture_output=True, check=False
    )
    return result.returncode == 0


def outgoing_range(root: Path, update: RefUpdate, remote: str) -> list[str]:
    """Revisions that leave the machine: the new tip, minus what the remote already has.

    For a new branch that is everything not yet on any branch of the remote
    (normally: the commits since origin/main). For an existing branch the old
    remote tip is excluded as well, so only the new commits are scanned.
    """
    revisions = [update.local_sha, "--not", f"--remotes={remote}"]
    if not is_zero(update.remote_sha) and commit_exists(root, update.remote_sha):
        revisions.append(update.remote_sha)
    return revisions


def has_commits(root: Path, revisions: Sequence[str]) -> bool:
    return int(git(root, "rev-list", "--count", *revisions).strip() or "0") > 0


def run_pre_push(
    root: Path,
    remote: str,
    lines: Iterable[str],
    runner: Runner = run,
    which: Which = shutil.which,
) -> int:
    updates = parse_updates(lines)

    if any(update.remote_ref == PROTECTED_REF for update in updates):
        print(
            "Push към main е забранен - нови commit-и, force push и изтриване.\n"
            "main се променя само със squash merge на PR в GitHub."
        )
        return 1

    # A zero local sha is a deletion of a remote branch: nothing leaves the machine.
    ranges = [outgoing_range(root, u, remote) for u in updates if not is_zero(u.local_sha)]
    ranges = [revisions for revisions in ranges if has_commits(root, revisions)]
    if not ranges:
        return 0

    gitleaks = which("gitleaks")
    if gitleaks is None:
        print(GITLEAKS_MISSING)
        return 1

    for revisions in ranges:
        command = [
            gitleaks,
            "git",
            "--no-banner",
            "--redact",
            "--exit-code",
            "1",
            f"--log-opts={' '.join(revisions)}",
            ".",
        ]
        if runner(command, root):
            print(
                "\ngitleaks намери нещо, което прилича на тайна (горе, със скрита стойност).\n"
                "Ако е истинска: махни я от commit-а и я смени (ротирай) - смятай я за изтекла.\n"
                "Ако е фалшива тревога: отпечатъкът отива в .gitleaksignore,\n"
                "с ред за причината в docs/dependencies.md."
            )
            return 1
    return 0


# --- entry point -------------------------------------------------------------


def main(argv: Sequence[str] | None = None) -> int:
    # Git for Windows hands hooks a pipe with a legacy code page; the messages are Bulgarian.
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]

    args = list(sys.argv[1:] if argv is None else argv)
    hook = args[0] if args else ""
    if hook == "pre-commit":
        return run_pre_commit(ROOT)
    if hook == "pre-push":
        remote = args[1] if len(args) > 1 else "origin"
        return run_pre_push(ROOT, remote, sys.stdin.read().splitlines())
    print("Употреба: githooks.py pre-commit | pre-push <remote> <url>")
    return 2


if __name__ == "__main__":
    sys.exit(main())
