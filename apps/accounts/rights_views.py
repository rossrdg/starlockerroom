"""The parent's rights: see and download everything kept, delete the account.

The data page, the download and the deletion need the password again
(apps.accounts.reauth), like the sensitive actions on a child; each answers
with no-store, so nothing stays in a shared browser's cache. The progress
comes in through apps.accounts.child_data - accounts never imports the game.
Decisions: docs/decisions.md, slice 6.
"""

from __future__ import annotations

import json

from django.contrib.auth import logout
from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_safe

from apps.accounts import activity, child_data, reauth, services
from apps.accounts.forms import AccountDeleteForm
from apps.accounts.models import ConsentProof
from config import clock


@login_required
@reauth.recent_password_required
@require_safe
@never_cache
def data(request: HttpRequest) -> HttpResponse:
    """What the download contains, in words, and the button for it."""
    now = clock.now()
    exported = services.export_account(request.user, now)
    sections = child_data.sections()
    children = [
        {
            "entry": entry,
            "sections": [
                {"template": section.export_template, "data": entry[section.name]}
                for section in sections
            ],
        }
        for entry in exported["children"]
    ]
    return render(
        request,
        "accounts/data.html",
        {"exported": exported, "children": children},
    )


@login_required
@reauth.recent_password_required
@require_safe
@never_cache
def data_download(request: HttpRequest) -> HttpResponse:
    now = clock.now()
    body = json.dumps(services.export_account(request.user, now), ensure_ascii=False, indent=2)
    response = HttpResponse(body.encode("utf-8"), content_type="application/json; charset=utf-8")
    # ASCII only: no browser and no Windows folder trips over it.
    filename = f"starlockerroom-data-{activity.today(now).isoformat()}.json"
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


@login_required
@reauth.recent_password_required
@require_http_methods(["GET", "HEAD", "POST"])
@never_cache
def account_delete(request: HttpRequest) -> HttpResponse:
    if request.user.is_staff or request.user.is_superuser:
        raise Http404  # staff are removed in the admin, so nobody locks themselves out
    # Not `request.POST or None`: the form has one checkbox, and an empty POST
    # (nothing ticked) must be a bound, invalid form, not a fresh one.
    form = AccountDeleteForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        email = services.delete_account(request.user, ConsentProof.Reason.REQUEST, clock.now())
        logout(request)
        services.notify_deleted(email, ConsentProof.Reason.REQUEST)
        return redirect("accounts:account-deleted")
    children = list(request.user.children.all())
    return render(request, "accounts/account_delete.html", {"form": form, "children": children})


@require_safe
def account_deleted(request: HttpRequest) -> HttpResponse:
    return render(request, "accounts/account_deleted.html")
