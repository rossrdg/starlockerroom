"""Slice 6, behaviours 8-12 and 48: the rules for inactive accounts on their own.

Pure functions, no database: apps/accounts/retention.py. The same behaviours
through `cleanup`, the emails and the database are in test_account_rights.py.
CI requires 100 % of the branches of retention.py.
"""

from __future__ import annotations

import datetime as dt

from apps.accounts.retention import Decision, Step, decide, last_active

YEAR = dt.timedelta(days=365)
LEADS = (dt.timedelta(days=30), dt.timedelta(days=7))
ACTIVE = dt.date(2026, 1, 10)
DEADLINE = ACTIVE + YEAR


def on(days_before_deadline: int) -> dt.date:
    return DEADLINE - dt.timedelta(days=days_before_deadline)


def run(today: dt.date, warned: dt.date | None = None, active: dt.date = ACTIVE) -> Decision:
    return decide(today, active, warned, YEAR, LEADS)


# --- The last activity ---------------------------------------------------------


def test_the_last_activity_is_the_latest_of_parent_children_and_registration() -> None:
    joined = dt.date(2025, 1, 1)
    assert last_active(joined, None, []) == joined
    assert last_active(joined, None, [None, None]) == joined
    assert last_active(joined, dt.date(2025, 3, 1), [None]) == dt.date(2025, 3, 1)
    assert last_active(joined, dt.date(2025, 3, 1), [dt.date(2025, 6, 1), None]) == dt.date(
        2025, 6, 1
    )


# --- Warnings ------------------------------------------------------------------


def test_nothing_before_the_first_warning_is_due() -> None:
    assert run(on(31)).step is Step.NOTHING


def test_the_first_warning_is_due_30_days_before_the_deadline() -> None:
    assert run(on(30)) == Decision(Step.WARN, DEADLINE)


def test_the_first_warning_is_not_repeated() -> None:
    assert run(on(29), warned=on(30)).step is Step.NOTHING
    assert run(on(8), warned=on(30)).step is Step.NOTHING


def test_the_second_warning_is_due_7_days_before_the_deadline() -> None:
    assert run(on(7), warned=on(30)) == Decision(Step.WARN, DEADLINE)


def test_a_late_run_sends_only_the_warning_due_now_and_moves_the_deletion() -> None:
    late = DEADLINE + dt.timedelta(days=10)
    assert run(late) == Decision(Step.WARN, late + dt.timedelta(days=7))


def test_a_warning_older_than_the_last_activity_does_not_count() -> None:
    # Warned, then the parent came back: the year starts again.
    back = on(20)
    new_deadline = back + YEAR
    assert run(on(5), warned=on(30), active=back).step is Step.NOTHING
    assert run(new_deadline, warned=on(30), active=back).step is Step.WARN


def test_a_warning_on_the_day_of_the_last_activity_does_not_count() -> None:
    assert run(on(7), warned=ACTIVE).step is Step.WARN


# --- Deletion ------------------------------------------------------------------


def test_deleted_on_the_deadline_after_the_last_warning() -> None:
    assert run(DEADLINE, warned=on(7)) == Decision(Step.DELETE, DEADLINE)


def test_not_deleted_before_the_deadline_even_when_warned() -> None:
    assert run(on(1), warned=on(7)) == Decision(Step.NOTHING, DEADLINE)


def test_never_deleted_without_the_last_warning() -> None:
    later = DEADLINE + dt.timedelta(days=100)
    assert run(later, warned=on(30)).step is Step.WARN
    assert run(later).step is Step.WARN


def test_the_last_warning_must_be_at_least_7_days_old() -> None:
    late = DEADLINE + dt.timedelta(days=10)
    assert run(late + dt.timedelta(days=6), warned=late) == Decision(
        Step.NOTHING, late + dt.timedelta(days=7)
    )
    assert run(late + dt.timedelta(days=7), warned=late).step is Step.DELETE
