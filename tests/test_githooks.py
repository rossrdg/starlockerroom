"""pre-commit and pre-push hooks (scripts/githooks.py), against a real git repository."""

from __future__ import annotations

import secrets
import shutil
import subprocess
from collections.abc import Sequence
from pathlib import Path

import pytest

from scripts import dev, githooks

REPO_ROOT = Path(__file__).resolve().parent.parent


def git(root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=root, check=True, capture_output=True, text=True, encoding="utf-8"
    ).stdout.strip()


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    # Local settings only: no global identity, signing, hooks or line-ending magic leak in.
    for key, value in {
        "user.name": "Test",
        "user.email": "test@example.invalid",
        "commit.gpgsign": "false",
        "core.hooksPath": "no-hooks",
        "core.autocrlf": "false",
    }.items():
        git(root, "config", key, value)
    return root


def write(root: Path, path: str, content: str | bytes) -> None:
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(content, bytes):
        target.write_bytes(content)
    else:
        target.write_text(content, encoding="utf-8", newline="\n")


def stage(root: Path, path: str, content: str | bytes) -> None:
    write(root, path, content)
    git(root, "add", path)


def commit(root: Path, path: str, content: str, message: str) -> str:
    stage(root, path, content)
    git(root, "commit", "-q", "--no-verify", "-m", message)
    return git(root, "rev-parse", "HEAD")


class FakeRunner:
    """Records commands; fails those whose text contains any of `failing`."""

    def __init__(self, *failing: str) -> None:
        self.failing = failing
        self.commands: list[list[str]] = []

    def __call__(self, command: Sequence[str], cwd: Path) -> int:
        self.commands.append(list(command))
        text = " ".join(command)
        return 1 if any(marker in text for marker in self.failing) else 0

    def ran(self, marker: str) -> bool:
        return any(marker in " ".join(command) for command in self.commands)


def which_all(name: str) -> str | None:
    return f"/fake/{name}"


def which_none(name: str) -> str | None:
    return None


# --- pre-commit --------------------------------------------------------------


def test_nothing_staged_passes(repo: Path) -> None:
    assert githooks.run_pre_commit(repo) == 0


def test_ruff_error_stops_the_commit(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    stage(repo, "app.py", "import os\n")
    assert githooks.run_pre_commit(repo) == 1
    assert "ruff" in capsys.readouterr().out


def test_unformatted_file_stops_the_commit(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    stage(repo, "app.py", "x=1\n")
    assert githooks.run_pre_commit(repo) == 1
    assert "ruff format" in capsys.readouterr().out


def test_clean_commit_passes(repo: Path) -> None:
    stage(repo, "app.py", "x = 1\n")
    stage(repo, "notes.md", "# Бележки\n")
    assert githooks.run_pre_commit(repo) == 0


def test_content_check_runs_only_when_data_is_touched(repo: Path) -> None:
    write(repo, ".env", "DJANGO_DEBUG=true\n")
    stage(repo, "notes.md", "text\n")
    runner = FakeRunner()
    assert githooks.run_pre_commit(repo, runner=runner, which=which_all) == 0
    assert not runner.ran("load_content")

    stage(repo, "data/content/days/day-01.toml", 'title = "x"\n')
    runner = FakeRunner("load_content")
    assert githooks.run_pre_commit(repo, runner=runner, which=which_all) == 1
    assert runner.ran("manage.py load_content --check")


def test_content_check_without_env_file_stops(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    stage(repo, "data/game.toml", "x = 1\n")
    assert githooks.run_pre_commit(repo, runner=FakeRunner(), which=which_all) == 1
    assert "dev.py setup" in capsys.readouterr().out


def test_image_check_runs_only_when_static_is_touched(repo: Path) -> None:
    stage(repo, "notes.md", "text\n")
    runner = FakeRunner()
    githooks.run_pre_commit(repo, runner=runner, which=which_all)
    assert not runner.ran("check_images")

    stage(repo, "static/img/photo.jpg", b"not really a jpeg")
    runner = FakeRunner("check_images")
    assert githooks.run_pre_commit(repo, runner=runner, which=which_all) == 1
    assert runner.ran("check_images")


@pytest.mark.parametrize("name", [".env", ".env.local", "config/.env.production"])
def test_env_files_stop_the_commit(repo: Path, name: str) -> None:
    stage(repo, name, "SECRET=x\n")
    assert githooks.run_pre_commit(repo, runner=FakeRunner(), which=which_all) == 1


def test_env_example_is_allowed(repo: Path) -> None:
    stage(repo, ".env.example", "DJANGO_SECRET_KEY=change-me-locally\n")
    assert githooks.run_pre_commit(repo, runner=FakeRunner(), which=which_all) == 0


def test_file_over_one_megabyte_stops_the_commit(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    stage(repo, "clip.bin", b"\0" * (githooks.MAX_FILE_BYTES + 1))
    stage(repo, "small.bin", b"\0" * githooks.MAX_FILE_BYTES)
    assert githooks.run_pre_commit(repo, runner=FakeRunner(), which=which_all) == 1
    out = capsys.readouterr().out
    assert "clip.bin" in out
    assert "small.bin" not in out


# --- pre-push ----------------------------------------------------------------

ZERO = "0" * 40


def push_line(local_ref: str, local_sha: str, remote_ref: str, remote_sha: str = ZERO) -> str:
    return f"{local_ref} {local_sha} {remote_ref} {remote_sha}"


@pytest.fixture
def pushed_main(repo: Path) -> str:
    """A repository whose main is already on the remote (origin/main)."""
    sha = commit(repo, "README.md", "# repo\n", "initial")
    git(repo, "update-ref", "refs/remotes/origin/main", sha)
    return sha


@pytest.mark.parametrize(
    ("local_ref", "remote_sha"),
    [
        ("refs/heads/main", "old"),  # ordinary push to main
        ("refs/heads/feat/x", "old"),  # git push origin feat/x:main
        ("refs/heads/main", "unrelated"),  # force push to main
        ("(delete)", "old"),  # git push origin :main
    ],
)
def test_push_to_main_is_refused(
    repo: Path, pushed_main: str, local_ref: str, remote_sha: str
) -> None:
    local_sha = ZERO if local_ref == "(delete)" else commit(repo, "a.txt", "a\n", "change")
    remote = {"old": pushed_main, "unrelated": "1" * 40}[remote_sha]
    runner = FakeRunner()
    line = push_line(local_ref, local_sha, "refs/heads/main", remote)
    assert githooks.run_pre_push(repo, "origin", [line], runner=runner, which=which_all) == 1
    assert runner.commands == []


def test_new_branch_is_compared_with_what_the_remote_has(repo: Path, pushed_main: str) -> None:
    git(repo, "switch", "-q", "-c", "feat/x")
    first = commit(repo, "a.txt", "a\n", "first")
    second = commit(repo, "b.txt", "b\n", "second")
    update = githooks.RefUpdate("refs/heads/feat/x", second, "refs/heads/feat/x", ZERO)
    revisions = githooks.outgoing_range(repo, update, "origin")
    assert git(repo, "rev-list", *revisions).split() == [second, first]


def test_existing_branch_scans_only_the_new_commits(repo: Path, pushed_main: str) -> None:
    git(repo, "switch", "-q", "-c", "feat/x")
    already_pushed = commit(repo, "a.txt", "a\n", "first")
    new = commit(repo, "b.txt", "b\n", "second")
    update = githooks.RefUpdate("refs/heads/feat/x", new, "refs/heads/feat/x", already_pushed)
    revisions = githooks.outgoing_range(repo, update, "origin")
    assert git(repo, "rev-list", *revisions).split() == [new]


def test_secret_in_a_new_commit_stops_the_push(
    repo: Path, pushed_main: str, capsys: pytest.CaptureFixture[str]
) -> None:
    git(repo, "switch", "-q", "-c", "feat/x")
    sha = commit(repo, "a.txt", "a\n", "change")
    runner = FakeRunner("gitleaks")
    line = push_line("refs/heads/feat/x", sha, "refs/heads/feat/x")
    assert githooks.run_pre_push(repo, "origin", [line], runner=runner, which=which_all) == 1
    command = runner.commands[0]
    assert "--redact" in command
    assert f"--log-opts={sha} --not --remotes=origin" in command
    assert "ротирай" in capsys.readouterr().out


@pytest.mark.skipif(shutil.which("gitleaks") is None, reason="gitleaks is not installed")
def test_real_gitleaks_finds_a_token_and_hides_it(
    repo: Path, pushed_main: str, capfd: pytest.CaptureFixture[str]
) -> None:
    # Built at run time, so this file never contains anything that looks like a token.
    token = "ghp_" + secrets.token_hex(18)
    git(repo, "switch", "-q", "-c", "feat/x")
    sha = commit(repo, "settings.py", f'GITHUB_TOKEN = "{token}"\n', "oops")
    line = push_line("refs/heads/feat/x", sha, "refs/heads/feat/x")
    assert githooks.run_pre_push(repo, "origin", [line]) == 1
    captured = capfd.readouterr()
    assert token not in captured.out + captured.err


@pytest.mark.skipif(shutil.which("gitleaks") is None, reason="gitleaks is not installed")
def test_real_gitleaks_passes_a_clean_branch(repo: Path, pushed_main: str) -> None:
    git(repo, "switch", "-q", "-c", "feat/x")
    sha = commit(repo, "app.py", "x = 1\n", "clean")
    line = push_line("refs/heads/feat/x", sha, "refs/heads/feat/x")
    assert githooks.run_pre_push(repo, "origin", [line]) == 0


def test_missing_gitleaks_stops_the_push(
    repo: Path, pushed_main: str, capsys: pytest.CaptureFixture[str]
) -> None:
    git(repo, "switch", "-q", "-c", "feat/x")
    sha = commit(repo, "a.txt", "a\n", "change")
    line = push_line("refs/heads/feat/x", sha, "refs/heads/feat/x")
    assert githooks.run_pre_push(repo, "origin", [line], runner=FakeRunner(), which=which_none) == 1
    assert "winget install --id Gitleaks.Gitleaks" in capsys.readouterr().out


def test_force_push_of_own_branch_is_allowed(repo: Path, pushed_main: str) -> None:
    git(repo, "switch", "-q", "-c", "feat/x")
    old = commit(repo, "a.txt", "a\n", "first")
    git(repo, "reset", "-q", "--hard", pushed_main)
    rewritten = commit(repo, "a.txt", "a, but better\n", "first, rewritten")
    runner = FakeRunner()
    line = push_line("refs/heads/feat/x", rewritten, "refs/heads/feat/x", old)
    assert githooks.run_pre_push(repo, "origin", [line], runner=runner, which=which_all) == 0
    assert runner.ran("gitleaks")


def test_clean_push_passes(repo: Path, pushed_main: str) -> None:
    git(repo, "switch", "-q", "-c", "feat/x")
    sha = commit(repo, "a.txt", "a\n", "change")
    line = push_line("refs/heads/feat/x", sha, "refs/heads/feat/x")
    assert githooks.run_pre_push(repo, "origin", [line], runner=FakeRunner(), which=which_all) == 0


def test_deleting_a_feature_branch_needs_no_scan(repo: Path, pushed_main: str) -> None:
    runner = FakeRunner()
    line = push_line("(delete)", ZERO, "refs/heads/feat/old", pushed_main)
    assert githooks.run_pre_push(repo, "origin", [line], runner=runner, which=which_none) == 0
    assert runner.commands == []


def test_nothing_new_to_send_needs_no_scan(repo: Path, pushed_main: str) -> None:
    # A branch pointing at a commit the remote already has.
    line = push_line("refs/heads/feat/x", pushed_main, "refs/heads/feat/x")
    runner = FakeRunner()
    assert githooks.run_pre_push(repo, "origin", [line], runner=runner, which=which_none) == 0
    assert runner.commands == []


# --- setup and the hook files ------------------------------------------------


def test_setup_switches_the_hooks_on_and_can_run_again(repo: Path) -> None:
    dev.install_hooks(repo, which=which_all)
    dev.install_hooks(repo, which=which_all)
    assert git(repo, "config", "--get", "core.hooksPath") == "scripts/hooks"


def test_setup_says_when_gitleaks_is_missing(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    dev.install_hooks(repo, which=which_none)
    assert "gitleaks липсва" in capsys.readouterr().out


@pytest.mark.parametrize("hook", ["pre-commit", "pre-push"])
def test_hook_files_have_lf_and_a_shebang(hook: str) -> None:
    content = (REPO_ROOT / "scripts" / "hooks" / hook).read_bytes()
    assert content.startswith(b"#!/bin/sh\n")
    assert b"\r" not in content
    assert f"githooks.py {hook}".encode() in content


@pytest.mark.parametrize("hook", ["pre-commit", "pre-push"])
def test_hook_files_are_executable_in_git(hook: str) -> None:
    mode = git(REPO_ROOT, "ls-files", "--stage", f"scripts/hooks/{hook}").split()[0]
    assert mode == "100755"


def test_gitattributes_forces_lf_for_hooks() -> None:
    assert "scripts/hooks/* text eol=lf" in (REPO_ROOT / ".gitattributes").read_text(
        encoding="utf-8"
    )


def test_ci_builds_the_same_gitleaks_version_as_the_hook() -> None:
    ci = (REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert f'GITLEAKS_VERSION: "{githooks.GITLEAKS_VERSION}"' in ci
