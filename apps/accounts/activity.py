"""When the parent and the children were last seen - the dates the 12 months count from.

One date per parent and one per child (Europe/Sofia), written at most once a
day: the middleware compares with the value already loaded with the request
and writes only when the day has changed. Any request counts - a parent who
only looks at the dashboard, a child who only opens the card - not just a
login. Decisions: docs/decisions.md, slice 6.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable

from django.http import HttpRequest, HttpResponse

from apps.accounts.models import Child, User
from config import clock


def today(now: dt.datetime | None = None) -> dt.date:
    """The calendar date in Europe/Sofia - the day changes at local midnight."""
    return clock.game_day(now).date()


def seen(model: type[User] | type[Child], obj: User | Child, on: dt.date) -> None:
    """Records ``on`` as the last day ``obj`` was seen, unless it already is."""
    if obj.last_seen_on == on:
        return
    model.objects.filter(pk=obj.pk).update(last_seen_on=on)
    obj.last_seen_on = on


class ActivityMiddleware:
    """After the view: the parent (also right after logging in) and the child.

    Placed after AuthenticationMiddleware and ChildMiddleware; it reads the user
    and the child they have already loaded, so a day that is already recorded
    costs no query at all.
    """

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        response = self.get_response(request)
        on = today()
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated:
            seen(User, user, on)
        child = getattr(request, "child", None)
        if child is not None and child.pk is not None:
            seen(Child, child, on)
        return response
