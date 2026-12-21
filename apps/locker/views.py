"""The child's locker: one page (/play/locker/) and two POSTs.

Plain forms, POST -> redirect -> GET, no JavaScript, like /play/. Only a
signed-in child: ``request.child`` comes from the child's own cookie; a parent
signed in on the same browser is not a child and changes nothing here. The
request names only *what* was chosen; whether it may be worn is decided in
apps.locker.services - any other field (``unlocked``, ``xp``) is ignored.
"""

from __future__ import annotations

from django.contrib import messages
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseBadRequest
from django.shortcuts import redirect, render
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.views.decorators.http import require_POST, require_safe

from apps.locker import games, services
from apps.locker.services import Outcome
from apps.progress.views import child_required
from config import clock


@require_safe
@never_cache
@child_required
def locker(request: HttpRequest) -> HttpResponse:
    context = services.page(request.child, clock.now())
    return render(request, "locker/locker.html", {"child": request.child, **context})


@require_POST
@child_required
def hero(request: HttpRequest) -> HttpResponse:
    outcome = services.choose_hero(request.child, request.POST.get("hero", ""))
    if outcome is Outcome.INVALID:
        return HttpResponseBadRequest()
    messages.success(request, _("Героят е избран."))
    return redirect("locker:locker")


@require_POST
@child_required
def wear(request: HttpRequest) -> HttpResponse:
    outcome = services.wear(
        request.child, request.POST.get("slot", ""), request.POST.get("item", ""), clock.now()
    )
    if outcome is Outcome.INVALID:
        return HttpResponseBadRequest()
    if outcome is Outcome.LOCKED:
        messages.info(request, _("Това още е заключено."))
    else:
        messages.success(request, _("Запазено."))
    return redirect("locker:locker")


# --- Football games (slice 9) ----------------------------------------------------------


@require_safe
@never_cache
@child_required
def games_list(request: HttpRequest) -> HttpResponse:
    """Every game the child may see: the open ones to play, the rest with their day."""
    return render(request, "locker/games.html", {"shelf": games.shelf(request.child, clock.now())})


def _open_game(request: HttpRequest, content_id: str):
    game = games.open_game(request.child, clock.now(), content_id)
    if game is None:
        raise Http404
    return game


@require_safe
@never_cache
@child_required
def game(request: HttpRequest, content_id: str) -> HttpResponse:
    """One game on the whole screen, with "Затвори". Locked or unknown: 404."""
    response = render(request, "locker/game.html", {"game": _open_game(request, content_id)})
    response["Content-Security-Policy"] = games.PAGE_CSP
    return response


@require_safe
@never_cache
@xframe_options_sameorigin
@child_required
def game_frame(request: HttpRequest, content_id: str) -> HttpResponse:
    """The game's own HTML, for the sandboxed frame of :func:`game` only."""
    body = _open_game(request, content_id).file_bytes()
    if body is None:
        raise Http404
    response = HttpResponse(body, content_type="text/html; charset=utf-8")
    response["Content-Security-Policy"] = games.FRAME_CSP
    response["Referrer-Policy"] = "no-referrer"
    return response
