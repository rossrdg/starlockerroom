"""Pages of the parent account. Server-rendered, no JavaScript needed."""

from __future__ import annotations

import datetime as dt
import math

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import PasswordChangeForm, SetPasswordForm
from django.http import HttpRequest, HttpResponse, HttpResponseRedirect
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.encoding import force_str
from django.utils.http import url_has_allowed_host_and_scheme, urlencode, urlsafe_base64_decode
from django.utils.translation import gettext as _
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from apps.accounts import activity, child_data, legal, services
from apps.accounts.forms import ForgotPasswordForm, LoginForm, RegistrationForm
from apps.accounts.login import Outcome, attempt_login
from apps.accounts.models import Child, User
from apps.accounts.tokens import password_reset_token
from config import clock


def _next_url(request: HttpRequest) -> str | None:
    target = request.POST.get("next") or request.GET.get("next")
    if target and url_has_allowed_host_and_scheme(
        target, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return target
    return None


@require_safe
def home(request: HttpRequest) -> HttpResponse:
    return redirect("accounts:dashboard" if request.user.is_authenticated else "accounts:login")


@require_http_methods(["GET", "HEAD", "POST"])
def register(request: HttpRequest) -> HttpResponse:
    if not legal.registration_open():
        return render(request, "accounts/registration_closed.html", status=503)
    texts = legal.texts()
    form = RegistrationForm(request.POST or None, texts=texts)
    if request.method == "POST" and form.is_valid():
        services.register_parent(
            request, form.cleaned_data["email"], form.cleaned_data["password1"], texts
        )
        return redirect("accounts:register-sent")
    return render(request, "accounts/register.html", {"form": form, "policy": texts.policy})


@require_safe
def register_sent(request: HttpRequest) -> HttpResponse:
    return render(request, "accounts/register_sent.html")


@require_safe
def verify(request: HttpRequest, token: str) -> HttpResponse:
    if services.verify_email(token):
        messages.success(request, _("Имейлът е потвърден. Вече можете да влезете."))
        return redirect("accounts:login")
    return render(request, "accounts/verify_invalid.html", status=400)


@require_http_methods(["GET", "HEAD", "POST"])
def login_view(request: HttpRequest) -> HttpResponse:
    if request.user.is_authenticated:
        return redirect(_next_url(request) or settings.LOGIN_REDIRECT_URL)
    form = LoginForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        result = attempt_login(
            request, form.cleaned_data["email"], form.cleaned_data["password"], clock.now()
        )
        if result.outcome is Outcome.SUCCESS:
            return redirect(_next_url(request) or settings.LOGIN_REDIRECT_URL)
        if result.outcome is Outcome.LOCKED:
            minutes = math.ceil(result.retry_after.total_seconds() / 60)
            form.add_error(
                None, _("Твърде много опити. Опитайте пак след %(m)s мин.") % {"m": minutes}
            )
        elif result.outcome is Outcome.UNVERIFIED:
            form.add_error(
                None,
                _(
                    "Имейлът още не е потвърден. Изпратихме ново писмо с линк - "
                    "проверете и папката за спам."
                ),
            )
        else:
            form.add_error(None, _("Грешен имейл или парола."))
    return render(request, "accounts/login.html", {"form": form, "next": _next_url(request)})


@require_POST
def logout_view(request: HttpRequest) -> HttpResponse:
    logout(request)
    return redirect("accounts:login")


@require_safe
def admin_login(request: HttpRequest) -> HttpResponse:
    """The admin's own login form would skip the attempt limit: send staff to ours."""
    target = request.GET.get("next") or reverse("admin:index")
    return HttpResponseRedirect(f"{reverse('accounts:login')}?{urlencode({'next': target})}")


@require_http_methods(["GET", "HEAD", "POST"])
def forgot(request: HttpRequest) -> HttpResponse:
    form = ForgotPasswordForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        services.request_password_reset(request, form.cleaned_data["email"])
        return redirect("accounts:forgot-sent")
    return render(request, "accounts/forgot.html", {"form": form})


@require_safe
def forgot_sent(request: HttpRequest) -> HttpResponse:
    return render(request, "accounts/forgot_sent.html")


def _user_from_uid(uidb64: str) -> User | None:
    try:
        return User.objects.filter(pk=int(force_str(urlsafe_base64_decode(uidb64)))).first()
    except (TypeError, ValueError, OverflowError):
        return None


@require_http_methods(["GET", "HEAD", "POST"])
def reset(request: HttpRequest, uidb64: str, token: str) -> HttpResponse:
    user = _user_from_uid(uidb64)
    if user is None or not password_reset_token.check_token(user, token):
        return render(request, "accounts/reset_invalid.html", status=400)
    form = SetPasswordForm(user, request.POST or None)
    if request.method == "POST" and form.is_valid():
        form.save()
        services.after_password_change(request, user)
        messages.success(request, _("Паролата е сменена. Влезте с новата."))
        return redirect("accounts:login")
    return render(request, "accounts/reset.html", {"form": form})


@login_required
@require_http_methods(["GET", "HEAD", "POST"])
def change_password(request: HttpRequest) -> HttpResponse:
    form = PasswordChangeForm(request.user, request.POST or None)
    if request.method == "POST" and form.is_valid():
        form.save()
        update_session_auth_hash(request, form.user)  # this device stays in, the others leave
        services.after_password_change(request, form.user)
        messages.success(request, _("Паролата е сменена. Другите устройства са изписани."))
        return redirect("accounts:dashboard")
    return render(request, "accounts/change_password.html", {"form": form})


def _last_seen(child: Child, today: dt.date) -> str:
    if child.last_seen_on is None:
        return _("още не е влизало")
    if child.last_seen_on == today:
        return _("днес")
    if child.last_seen_on == today - dt.timedelta(days=1):
        return _("вчера")
    return child.last_seen_on.strftime("%d.%m.%Y")


@login_required
@require_safe
def dashboard(request: HttpRequest) -> HttpResponse:
    """How each child is doing (slice 6), and what can be done with the profile.

    The progress comes from the apps registered in apps.accounts.child_data;
    accounts does not import them.
    """
    now = clock.now()
    today = activity.today(now)
    sections = child_data.sections()
    children = [
        {
            "child": child,
            "last_seen": _last_seen(child, today),
            "summaries": [
                {"template": section.summary_template, "summary": section.summary(child, now)}
                for section in sections
            ],
        }
        for child in request.user.children.all()
    ]
    return render(
        request,
        "accounts/dashboard.html",
        {
            "children": children,
            "can_add": len(children) < settings.MAX_CHILDREN_PER_PARENT,
            "can_delete_account": not (request.user.is_staff or request.user.is_superuser),
        },
    )


@require_safe
def privacy(request: HttpRequest) -> HttpResponse:
    return render(request, "accounts/privacy.html", {"policy": legal.texts().policy})
