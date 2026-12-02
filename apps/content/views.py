"""A preview of one day. Not the game - just a window on the content.

The daily cycle, the phases and the XP arrive with the progress slice. This
page exists so that a day can be read in a browser exactly as a child would
read it, and so that a missing clip is visible at a glance.

Staff only, deliberately: the preview shows the correct answer of every quiz,
the review state and the sources. None of that may ever reach a child, and the
page stays reachable on a server, where it is needed for reviewing content.
"""

from __future__ import annotations

from django.conf import settings
from django.contrib.admin.views.decorators import staff_member_required
from django.http import FileResponse, Http404, HttpRequest, HttpResponse, HttpResponseNotFound
from django.shortcuts import render
from django.views.decorators.http import require_safe

from apps.content.models import Clip, Habit
from apps.content.services import clip_for_day, days_for_child, video_is_available, video_path


@staff_member_required
@require_safe
def day_list(request: HttpRequest) -> HttpResponse:
    days = days_for_child()
    return render(
        request,
        "content/day_list.html",
        {"days": days, "serving_unverified": settings.SERVE_UNVERIFIED_CONTENT},
    )


@staff_member_required
@require_safe
def day_detail(request: HttpRequest, number: int) -> HttpResponse:
    day = next((candidate for candidate in days_for_child() if candidate.number == number), None)
    if day is None:
        raise Http404("Няма такъв ден или още не е проверен.")
    clip = clip_for_day(day)
    return render(
        request,
        "content/day_detail.html",
        {
            "day": day,
            "clip": clip,
            "clip_available": bool(clip) and video_is_available(clip),
            "habits": Habit.objects.all(),
        },
    )


@staff_member_required
@require_safe
def clip_video(request: HttpRequest, content_id: str) -> HttpResponse:
    """Serve a clip from CONTENT_VIDEO_DIR.

    The file name comes from the database, never from the URL, so there is no
    path to traverse. In production the web server takes this over with an
    alias to the same folder; the templates do not change.
    """
    clip = Clip.objects.filter(content_id=content_id).first()
    if clip is None:
        raise Http404("Няма такъв клип.")
    path = video_path(clip)
    if not path.is_file():
        return HttpResponseNotFound("Видеото още не е качено.")
    return FileResponse(path.open("rb"), content_type="video/mp4")
