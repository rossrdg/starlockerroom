"""Exceptions with an expiry date for pip-audit (scripts/audit.py)."""

from __future__ import annotations

import datetime as dt

import pytest

from scripts import audit

TODAY = dt.date(2026, 12, 3)


def report(*vulns: tuple[str, str, list[str]]) -> dict:
    """pip-audit's JSON with one package per vulnerability: (package, id, aliases)."""
    return {
        "dependencies": [
            {
                "name": package,
                "version": "1.0",
                "vulns": [{"id": vid, "aliases": aliases, "fix_versions": ["1.1"]}],
            }
            for package, vid, aliases in vulns
        ]
        + [{"name": "clean", "version": "2.0", "vulns": []}],
        "fixes": [],
    }


def exception(
    vid: str = "GHSA-aaaa", reason: str = "Not used here.", until: str = "2027-01-15"
) -> str:
    return f'[[exception]]\nid = "{vid}"\nreason = "{reason}"\nuntil = {until}\n'


def test_vulnerability_without_exception_blocks() -> None:
    outcome = audit.evaluate(audit.parse_report(report(("django", "GHSA-aaaa", []))), [])
    assert [v.id for v in outcome.blocking] == ["GHSA-aaaa"]


def test_exception_with_future_date_lets_it_through() -> None:
    waivers, errors = audit.load_exceptions(exception(until="2027-01-15"), TODAY)
    assert errors == []
    outcome = audit.evaluate(audit.parse_report(report(("django", "GHSA-aaaa", []))), waivers)
    assert outcome.blocking == []
    [(_, waiver)] = outcome.accepted
    assert (waiver.until - TODAY).days == 43


def test_exception_matches_an_alias_too() -> None:
    waivers, _ = audit.load_exceptions(exception(vid="CVE-2026-1"), TODAY)
    outcome = audit.evaluate(
        audit.parse_report(report(("django", "PYSEC-1", ["CVE-2026-1"]))), waivers
    )
    assert outcome.blocking == []


def test_expired_exception_fails_and_names_the_id() -> None:
    _, errors = audit.load_exceptions(exception(vid="GHSA-old", until="2026-12-02"), TODAY)
    assert len(errors) == 1
    assert "GHSA-old" in errors[0] and "изтекло" in errors[0]


def test_exception_ending_today_is_still_valid() -> None:
    _, errors = audit.load_exceptions(exception(until="2026-12-03"), TODAY)
    assert errors == []


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ('[[exception]]\nid = "GHSA-a"\nuntil = 2027-01-01\n', "липсва reason"),
        ('[[exception]]\nid = "GHSA-a"\nreason = "x"\n', "липсва until"),
        ('[[exception]]\nid = "GHSA-a"\nreason = "  "\nuntil = 2027-01-01\n', "причината е празна"),
        (exception(until="2027-03-04"), "над 90 дни"),
        (exception(until="2027-01-01T10:00:00"), "дата без час"),
        (exception(until='"2027-01-01"'), "дата без час"),
        (exception() + exception(), "два пъти"),
        (
            '[[exception]]\nid = "GHSA-a"\nreason = "x"\nuntil = 2027-01-01\nowner = "me"\n',
            "непознато поле",
        ),
        ("[other]\nx = 1\n", "Непознати ключове"),
        ("[[exception]\n", "не е валиден TOML"),
    ],
)
def test_invalid_exception_file_fails(text: str, expected: str) -> None:
    _, errors = audit.load_exceptions(text, TODAY)
    assert any(expected in error for error in errors), errors


def test_exactly_ninety_days_is_allowed() -> None:
    _, errors = audit.load_exceptions(exception(until="2027-03-03"), TODAY)
    assert errors == []


def test_exception_for_a_vulnerability_that_is_gone_is_reported_as_unused() -> None:
    waivers, _ = audit.load_exceptions(exception(vid="GHSA-gone"), TODAY)
    outcome = audit.evaluate(audit.parse_report(report()), waivers)
    assert [w.id for w in outcome.unused] == ["GHSA-gone"]
    assert outcome.blocking == []


def test_main_fails_on_a_blocking_vulnerability(
    monkeypatch: pytest.MonkeyPatch, tmp_path, capsys: pytest.CaptureFixture[str]
) -> None:
    exceptions_file = tmp_path / "audit-exceptions.toml"
    exceptions_file.write_text(exception(vid="GHSA-gone"), encoding="utf-8")
    monkeypatch.setattr(audit, "EXCEPTIONS_FILE", exceptions_file)
    monkeypatch.setattr(audit, "today_in_sofia", lambda: TODAY)
    monkeypatch.setattr(audit, "run_pip_audit", lambda: report(("django", "GHSA-new", [])))
    assert audit.main() == 1
    out = capsys.readouterr().out
    assert "УЯЗВИМОСТ: django 1.0 GHSA-new" in out
    assert "GHSA-gone вече не се среща" in out


def test_main_passes_when_everything_is_covered(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    exceptions_file = tmp_path / "audit-exceptions.toml"
    exceptions_file.write_text(exception(vid="GHSA-aaaa"), encoding="utf-8")
    monkeypatch.setattr(audit, "EXCEPTIONS_FILE", exceptions_file)
    monkeypatch.setattr(audit, "today_in_sofia", lambda: TODAY)
    monkeypatch.setattr(audit, "run_pip_audit", lambda: report(("django", "GHSA-aaaa", [])))
    assert audit.main() == 0


def test_the_repository_exception_file_is_valid() -> None:
    text = audit.EXCEPTIONS_FILE.read_text(encoding="utf-8")
    _, errors = audit.load_exceptions(text, audit.today_in_sofia())
    assert errors == []
