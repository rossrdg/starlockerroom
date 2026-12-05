"""The child's session: a signed cookie, no state on the server.

The cookie carries the child's id, the `login_version` it was issued with and
the moment it was issued, signed with SECRET_KEY. It is valid while the
signature holds, the version still matches the database, the parent's account
is active and it is younger than CHILD_SESSION_MAX_AGE. It is reissued at most
once per CHILD_COOKIE_RENEW_AFTER, which moves the deadline with activity.
Raising the version signs the child out on every device at the next request.

Separate from the parent's Django session on purpose (decisions.md, slice 4b):
different lifetimes, and neither logout touches the other.
Full branch coverage is enforced in CI.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable
from dataclasses import dataclass

from django.conf import settings
from django.core import signing
from django.http import HttpRequest, HttpResponse

from apps.accounts.models import Child
from config import clock

_SALT = "starlockerroom.accounts.child-session"


def _signer() -> signing.Signer:
    return signing.Signer(salt=_SALT)


def issue(response: HttpResponse, child: Child, now: dt.datetime) -> None:
    value = _signer().sign_object(
        {"c": child.pk, "v": child.login_version, "t": int(now.timestamp())}
    )
    response.set_cookie(
        settings.CHILD_COOKIE_NAME,
        value,
        max_age=int(settings.CHILD_SESSION_MAX_AGE.total_seconds()),
        path="/",
        secure=settings.SESSION_COOKIE_SECURE,
        httponly=True,
        samesite="Lax",
    )


def clear(response: HttpResponse) -> None:
    response.delete_cookie(settings.CHILD_COOKIE_NAME, path="/", samesite="Lax")


@dataclass(frozen=True)
class Reading:
    child: Child | None
    renew: bool = False  # valid, but old enough to be reissued
    drop: bool = False  # present, but no longer valid: delete it


def read(request: HttpRequest, now: dt.datetime) -> Reading:
    raw = request.COOKIES.get(settings.CHILD_COOKIE_NAME)
    if not raw:
        return Reading(None)
    try:
        data = _signer().unsign_object(raw)
        child_id, version = int(data["c"]), int(data["v"])
        issued = dt.datetime.fromtimestamp(int(data["t"]), tz=dt.UTC)
    except (signing.BadSignature, KeyError, TypeError, ValueError):
        return Reading(None, drop=True)
    age = now - issued
    if age > settings.CHILD_SESSION_MAX_AGE:
        return Reading(None, drop=True)
    child = (
        Child.objects.select_related("parent")
        .filter(pk=child_id, login_version=version, parent__is_active=True)
        .first()
    )
    if child is None:
        return Reading(None, drop=True)
    return Reading(child, renew=age >= settings.CHILD_COOKIE_RENEW_AFTER)


class ChildMiddleware:
    """Sets `request.child` (or None) and keeps the cookie fresh."""

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        reading = read(request, clock.now())
        request.child = reading.child  # type: ignore[attr-defined]
        response = self.get_response(request)
        if settings.CHILD_COOKIE_NAME in response.cookies:
            return response  # the view itself signed the child in or out
        if reading.drop:
            clear(response)
        elif reading.renew:
            issue(response, reading.child, clock.now())  # type: ignore[arg-type]
        return response
