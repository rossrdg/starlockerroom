"""Pages about children: the parent manages them, the child gets in and plays.

Every lookup of a child on the parent's side goes through the parent's own
children, so someone else's child is a 404 - the same as one that does not
exist. Sensitive actions need the password again (apps.accounts.reauth); each
of them has a confirmation page at the same address, which is where the
password page sends the parent back to.

A new code is shown once, after a redirect: the POST puts it in the parent's
session, the next GET takes it out. A reload therefore neither repeats the
action (a second child, another code) nor shows the code again.
"""

from __future__ import annotations

import math

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from apps.accounts import child_login, child_session, reauth, services
from apps.accounts.forms import ChildCodeForm, ConfirmPasswordForm
from apps.accounts.limits import Outcome
from apps.accounts.models import Child
from apps.accounts.views import _next_url
from config import clock

# --- The parent ---------------------------------------------------------------


def _own_child(request: HttpRequest, child_id: int) -> Child:
    return get_object_or_404(request.user.children, pk=child_id)


_PENDING_CODE = "_child_code"


def _headings() -> dict[str, str]:
    return {
        "created": _("Профилът е готов"),
        "code": _("Нов код"),
        "link": _("Нов линк и код"),
    }


def _show_once(request: HttpRequest, child: Child, code: str, heading: str) -> HttpResponse:
    request.session[_PENDING_CODE] = {"child": child.pk, "code": code, "heading": heading}
    return redirect("accounts:child-credentials", child.pk)


def _credentials(
    request: HttpRequest, child: Child, code: str | None, heading: str
) -> HttpResponse:
    return render(
        request,
        "accounts/children/credentials.html",
        {
            "child": child,
            "link": services.child_link(request, child),
            "code": services.format_code(code) if code else None,
            "heading": heading,
        },
    )


@login_required
@require_http_methods(["GET", "HEAD", "POST"])
def confirm_password(request: HttpRequest) -> HttpResponse:
    form = ConfirmPasswordForm(request.POST or None)
    target = _next_url(request)
    if request.method == "POST" and form.is_valid():
        result = reauth.confirm_password(
            request, request.user, form.cleaned_data["password"], clock.now()
        )
        if result.outcome is Outcome.SUCCESS:
            return redirect(target or "accounts:dashboard")
        if result.outcome is Outcome.LOCKED:
            minutes = math.ceil(result.retry_after.total_seconds() / 60)
            form.add_error(
                None, _("Твърде много опити. Опитайте пак след %(m)s мин.") % {"m": minutes}
            )
        else:
            form.add_error("password", _("Паролата не е вярна."))
    return render(request, "accounts/confirm_password.html", {"form": form, "next": target})


@login_required
@require_POST
@never_cache
def child_add(request: HttpRequest) -> HttpResponse:
    try:
        child, code = services.create_child(request.user)
    except services.TooManyChildren:
        messages.error(
            request,
            _("Може да добавите най-много %(n)s деца.") % {"n": settings.MAX_CHILDREN_PER_PARENT},
        )
        return redirect("accounts:dashboard")
    return _show_once(request, child, code, "created")


@login_required
@require_safe
@never_cache
def child_credentials(request: HttpRequest, child_id: int) -> HttpResponse:
    """The new code, once. Without one waiting, this is the (protected) link page."""
    child = _own_child(request, child_id)
    pending = request.session.get(_PENDING_CODE)
    if not pending or pending.get("child") != child.pk:
        return redirect("accounts:child-link", child.pk)
    del request.session[_PENDING_CODE]
    return _credentials(request, child, pending["code"], _headings()[pending["heading"]])


@login_required
@require_POST
def child_nickname(request: HttpRequest, child_id: int) -> HttpResponse:
    child = _own_child(request, child_id)
    services.change_nickname(child)
    messages.success(request, _("Новият псевдоним е %(name)s.") % {"name": child.nickname})
    return redirect("accounts:dashboard")


@login_required
@require_POST
def child_logout_everywhere(request: HttpRequest, child_id: int) -> HttpResponse:
    child = _own_child(request, child_id)
    services.log_out_everywhere(child)
    messages.success(
        request, _("Готово: %(name)s - изход от всички устройства.") % {"name": child.nickname}
    )
    return redirect("accounts:dashboard")


@login_required
@reauth.recent_password_required
@require_safe
@never_cache
def child_link(request: HttpRequest, child_id: int) -> HttpResponse:
    child = _own_child(request, child_id)
    return _credentials(request, child, None, _("Линк за вход"))


def _confirm(request: HttpRequest, child: Child, kind: str) -> HttpResponse:
    return render(request, "accounts/children/confirm.html", {"child": child, "kind": kind})


@login_required
@reauth.recent_password_required
@require_http_methods(["GET", "HEAD", "POST"])
@never_cache
def child_new_code(request: HttpRequest, child_id: int) -> HttpResponse:
    child = _own_child(request, child_id)
    if request.method != "POST":
        return _confirm(request, child, "code")
    code = services.change_code(child)
    return _show_once(request, child, code, "code")


@login_required
@reauth.recent_password_required
@require_http_methods(["GET", "HEAD", "POST"])
@never_cache
def child_new_link(request: HttpRequest, child_id: int) -> HttpResponse:
    child = _own_child(request, child_id)
    if request.method != "POST":
        return _confirm(request, child, "link")
    code = services.change_link_and_code(child)
    return _show_once(request, child, code, "link")


@login_required
@reauth.recent_password_required
@require_http_methods(["GET", "HEAD", "POST"])
def child_delete(request: HttpRequest, child_id: int) -> HttpResponse:
    child = _own_child(request, child_id)
    if request.method != "POST":
        return _confirm(request, child, "delete")
    nickname = child.nickname
    services.delete_child(child)
    messages.success(request, _("Профилът %(name)s е изтрит.") % {"name": nickname})
    return redirect("accounts:dashboard")


# --- The child ----------------------------------------------------------------


def _link_invalid(request: HttpRequest) -> HttpResponse:
    return render(request, "accounts/child/link_invalid.html", status=404)


@require_http_methods(["GET", "HEAD", "POST"])
@never_cache
def child_enter(request: HttpRequest, token: str) -> HttpResponse:
    child = Child.objects.filter(link_token=token, parent__is_active=True).first()
    if child is None:
        return _link_invalid(request)
    if request.child is not None and request.child.pk == child.pk:
        return redirect("accounts:play")
    form = ChildCodeForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        now = clock.now()
        result = child_login.attempt(child, form.cleaned_data["code"], now)
        if result.outcome is Outcome.SUCCESS:
            response = redirect("accounts:play")
            child_session.issue(response, child, now)
            return response
        if result.outcome is Outcome.LOCKED:
            minutes = math.ceil(result.retry_after.total_seconds() / 60)
            form.add_error(
                None,
                _("Много опити. Почакай %(m)s минути или помоли родителя си за нов код.")
                % {"m": minutes},
            )
        else:
            form.add_error(None, _("Кодът не е верен. Опитай пак."))
    return render(request, "accounts/child/enter.html", {"form": form})


@require_safe
@never_cache
def play(request: HttpRequest) -> HttpResponse:
    if request.child is None:
        return render(request, "accounts/child/signed_out.html")
    return render(request, "accounts/child/play.html", {"child": request.child})


@require_POST
def child_logout(request: HttpRequest) -> HttpResponse:
    response = redirect("accounts:play")
    child_session.clear(response)
    return response
