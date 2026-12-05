"""The parent's password again, before sensitive actions on a child.

After the login, or after the password is typed again, the moment goes into the
parent's session. For REAUTH_MAX_AGE from then the sensitive actions are open;
the window does not move with activity. A wrong password here counts in the
same attempt limit as the login, so this page is no way around it.
Full branch coverage is enforced in CI.
"""

from __future__ import annotations

import datetime as dt
import functools
from collections.abc import Callable
from typing import Any

from django.conf import settings
from django.http import HttpRequest, HttpResponse, HttpResponseRedirect
from django.urls import reverse
from django.utils.http import urlencode

from apps.accounts import limits
from apps.accounts.limits import Outcome, Result
from apps.accounts.models import User
from config import clock

SESSION_KEY = "_reauth_at"


def mark(request: HttpRequest, now: dt.datetime) -> None:
    request.session[SESSION_KEY] = now.timestamp()


def is_fresh(request: HttpRequest, now: dt.datetime) -> bool:
    stamp = request.session.get(SESSION_KEY)
    if not isinstance(stamp, int | float):
        return False
    age = now - dt.datetime.fromtimestamp(stamp, tz=dt.UTC)
    return dt.timedelta(0) <= age <= settings.REAUTH_MAX_AGE


def confirm_password(request: HttpRequest, user: User, password: str, now: dt.datetime) -> Result:
    """Checks the password of the logged-in parent, through the login's limit."""
    ip_key = limits.ip_key(limits.client_ip(request))
    email_key = limits.email_key(user.email)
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
    if not user.check_password(password):
        limits.record(limits.email_rule(), email_key, now)
        limits.record(limits.ip_rule(), ip_key, now)
        return Result(Outcome.INVALID)
    limits.clear(limits.email_rule(), email_key)
    mark(request, now)
    return Result(Outcome.SUCCESS)


def recent_password_required(view: Callable[..., HttpResponse]) -> Callable[..., HttpResponse]:
    """Sends the parent to type the password again, then back to this page.

    Back means a GET of the same address: every sensitive POST in this app has
    a confirmation page at the same address, so nothing is replayed blindly.
    Use under login_required.
    """

    @functools.wraps(view)
    def wrapper(request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponse:
        if is_fresh(request, clock.now()):
            return view(request, *args, **kwargs)
        target = request.get_full_path() if request.method == "GET" else request.path
        return HttpResponseRedirect(
            f"{reverse('accounts:confirm-password')}?{urlencode({'next': target})}"
        )

    return wrapper
