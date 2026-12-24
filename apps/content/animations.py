"""The animation of a rule (slice 11), as a document of its own.

It runs in an ``<iframe sandbox>`` with nothing allowed - no script, no origin -
and is served by the app, not from static/, so it only ever appears under the
CSP below and only to somebody who may see the rule.
"""

from __future__ import annotations

from django.http import Http404, HttpResponse

from apps.content.models import Rule

FRAME_CSP = (
    "sandbox; "
    "default-src 'none'; "
    "style-src 'unsafe-inline'; "
    "form-action 'none'; "
    "base-uri 'none'; "
    "frame-ancestors 'self'"
)


def frame(rule: Rule | None) -> HttpResponse:
    """The rule's animation; no such rule for this reader or no animation: 404."""
    if rule is None or not rule.has_animation:
        raise Http404
    response = HttpResponse(
        rule.animation_path.read_bytes(), content_type="text/html; charset=utf-8"
    )
    response["Content-Security-Policy"] = FRAME_CSP
    response["Referrer-Policy"] = "no-referrer"
    return response
