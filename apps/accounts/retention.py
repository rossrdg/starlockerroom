"""When an inactive account is warned and when it is deleted. Pure functions.

No database, no settings, no clock: dates and periods come in as arguments,
a decision goes out. Full branch coverage is enforced in CI. The database
side (which accounts, the emails, the deletion) is in apps.accounts.services.

The rules (docs/decisions.md, slice 6):

* The account was last active on the latest of: the parent's last day seen,
  any child's last day seen, the day it was registered.
* It is deleted ``max_age`` after that - but never without warnings first.
  Warnings go ``warnings_before`` ahead of the deadline (30 and 7 days); a
  warning counts only if it is newer than the last activity, so any activity
  quietly starts the year again.
* The last (shortest) warning must have gone out, and at least that long ago,
  before anything is deleted. If `cleanup` did not run or the email failed,
  the deletion waits; it never comes as a surprise.
* A late run sends only the warning that is due now, not all of them at once.
"""

from __future__ import annotations

import datetime as dt
import enum
from collections.abc import Iterable, Sequence
from dataclasses import dataclass


class Step(enum.Enum):
    NOTHING = "nothing"
    WARN = "warn"
    DELETE = "delete"


@dataclass(frozen=True)
class Decision:
    step: Step
    #: The earliest date the account can be deleted on, as of this decision.
    #: For WARN this is the date the email gives.
    deletes_on: dt.date


def last_active(
    joined: dt.date, parent_seen: dt.date | None, children_seen: Iterable[dt.date | None]
) -> dt.date:
    return max([joined, *(day for day in (parent_seen, *children_seen) if day is not None)])


def decide(
    today: dt.date,
    active: dt.date,
    warned: dt.date | None,
    max_age: dt.timedelta,
    warnings_before: Sequence[dt.timedelta],
) -> Decision:
    """What to do with an account last active on ``active`` and last warned on ``warned``."""
    deadline = active + max_age
    last_notice = min(warnings_before)
    valid = warned if warned is not None and warned > active else None

    # The last warning went out in its window: the deletion may come, once the
    # deadline is here and the warning is old enough.
    if valid is not None and valid >= deadline - last_notice:
        deletes_on = max(deadline, valid + last_notice)
        return Decision(Step.DELETE if today >= deletes_on else Step.NOTHING, deletes_on)

    # The warning due now: the one with the shortest lead whose day has come.
    due = [deadline - lead for lead in warnings_before if today >= deadline - lead]
    if due and (valid is None or valid < max(due)):
        return Decision(Step.WARN, max(deadline, today + last_notice))
    return Decision(Step.NOTHING, max(deadline, today + last_notice))
