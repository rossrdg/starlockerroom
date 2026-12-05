"""The child's way in: the personal link, then the 6-digit code.

The link is found by the view; here only the code is checked, through the
limit for this child (CHILD_CODE_*). There is no limit per IP for the child on
purpose (decisions.md, slice 4b). The fifth wrong code already answers LOCKED,
so the child sees at once why it should wait. Full branch coverage is enforced
in CI.
"""

from __future__ import annotations

import datetime as dt
import re

from django.conf import settings
from django.contrib.auth.hashers import check_password

from apps.accounts import limits
from apps.accounts.limits import Outcome, Result
from apps.accounts.models import Child


def normalize_code(raw: str) -> str:
    """`048 213`, `048213` and ` 048 213 ` are the same code."""
    return "".join(raw.split())


def attempt(child: Child, raw_code: str, now: dt.datetime) -> Result:
    rule = limits.child_rule()
    key = limits.child_key(child.pk)
    until = limits.locked_until(rule, key, now)
    if until is not None:
        return Result(Outcome.LOCKED, retry_after=until - now)

    code = normalize_code(raw_code)
    well_formed = re.fullmatch(f"[0-9]{{{settings.CHILD_ENTRY_CODE_LENGTH}}}", code)
    if not (well_formed and check_password(code, child.code_hash)):
        limits.record(rule, key, now)
        until = limits.locked_until(rule, key, now)
        if until is not None:
            return Result(Outcome.LOCKED, retry_after=until - now)
        return Result(Outcome.INVALID)

    limits.clear(rule, key)
    return Result(Outcome.SUCCESS)
