"""A preview of one day. Not the game - just a window on the content.

The daily cycle, the phases and the XP arrive with the progress slice. This
page exists so that a day can be read in a browser exactly as a child would
read it.

Staff only, deliberately: the preview shows the correct answer of every quiz,
the review state and the sources. None of that may ever reach a child, and the
page stays reachable on a server, where it is needed for reviewing content.
"""

from __future__ import annotations

from django.conf import settings
from django.contrib.admin.views.decorators import staff_member_required
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import render
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.views.decorators.http import require_safe

from apps.content import animations
from apps.content.models import Habit
from apps.content.services import days_for_child, rules_for_child


@staff_member_required
@require_safe
def day_list(request: HttpRequest) -> HttpResponse:
    days = days_for_child()
    return render(
        request,
        "content/day_list.html",
        {
            "days": days,
            "rules": rules_for_child(),
            "serving_unverified": settings.SERVE_UNVERIFIED_CONTENT,
        },
    )


@staff_member_required
@require_safe
def day_detail(request: HttpRequest, number: int) -> HttpResponse:
    day = next((candidate for candidate in days_for_child() if candidate.number == number), None)
    if day is None:
        raise Http404("Няма такъв ден или още не е проверен.")
    return render(
        request,
        "content/day_detail.html",
        {"day": day, "habits": Habit.objects.all()},
    )


@staff_member_required
@require_safe
def rule_detail(request: HttpRequest, number: int) -> HttpResponse:
    """One rule of the week as the child sees it, with the answers and the sign-off state."""
    rule = next((candidate for candidate in rules_for_child() if candidate.number == number), None)
    if rule is None:
        raise Http404("Няма такова правило или още не е проверено.")
    return render(request, "content/rule_detail.html", {"rule": rule})


@staff_member_required
@require_safe
@xframe_options_sameorigin
def rule_animation(request: HttpRequest, number: int) -> HttpResponse:
    """The animation of the rule, for the frame on :func:`rule_detail`."""
    return animations.frame(next((r for r in rules_for_child() if r.number == number), None))
