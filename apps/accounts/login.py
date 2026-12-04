"""The parent login, with the attempt limit. Full branch coverage is enforced in CI."""

from __future__ import annotations

import datetime as dt
import enum
from dataclasses import dataclass

from django.contrib.auth import login
from django.http import HttpRequest

from apps.accounts import limits, services
from apps.accounts.models import User

_BACKEND = "django.contrib.auth.backends.ModelBackend"


class Outcome(enum.Enum):
    SUCCESS = "success"
    INVALID = "invalid"  # wrong email or password - one message for both
    LOCKED = "locked"
    UNVERIFIED = "unverified"


@dataclass(frozen=True)
class Result:
    outcome: Outcome
    retry_after: dt.timedelta | None = None


def attempt_login(request: HttpRequest, email: str, password: str, now: dt.datetime) -> Result:
    ip_key = limits.ip_key(limits.client_ip(request))
    email_key = limits.email_key(email)

    unlocks = [
        until
        for until in (
            limits.locked_until(limits.ip_rule(), ip_key, now),
            limits.locked_until(limits.email_rule(), email_key, now),
        )
        if until is not None
    ]
    if unlocks:
        return Result(Outcome.LOCKED, retry_after=max(unlocks) - now)

    user = services.find_user(email)
    if user is None:
        User().set_password(password)  # spend the same time as a real check
    if user is None or not user.check_password(password):
        limits.record(limits.email_rule(), email_key, now)
        limits.record(limits.ip_rule(), ip_key, now)
        return Result(Outcome.INVALID)

    if not user.is_verified:
        services.send_verification(request, user)
        return Result(Outcome.UNVERIFIED)
    if not user.is_active:  # confirmed, then switched off by staff
        return Result(Outcome.INVALID)

    limits.clear(limits.email_rule(), email_key)
    login(request, user, backend=_BACKEND)
    return Result(Outcome.SUCCESS)
