"""What happens to a parent account: register, confirm, reset, change, clean up.

The login itself, with the attempt limit, is in apps.accounts.login.
"""

from __future__ import annotations

import datetime as dt

from django.conf import settings
from django.core.mail import EmailMessage
from django.db import IntegrityError, transaction
from django.http import HttpRequest
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode

from apps.accounts import limits, tokens
from apps.accounts.legal import LegalTexts
from apps.accounts.models import ConsentRecord, User, normalize_email
from config import clock

SUBJECTS = {
    "verify": "Потвърдете имейла си - StarLockerRoom",
    "already_registered": "Опит за регистрация с вашия имейл - StarLockerRoom",
    "reset": "Смяна на паролата - StarLockerRoom",
    "password_changed": "Паролата ви беше сменена - StarLockerRoom",
}


def send_account_email(request: HttpRequest, to: str, template: str, **context: object) -> bool:
    """Sends one account email, unless the address already had its share this hour.

    The caller shows the same screen either way: whether an email went out
    must not be visible to whoever filled in the form.
    """
    if not limits.may_send_email(to, clock.now()):
        return False
    context = {
        **context,
        "login_url": request.build_absolute_uri(reverse("accounts:login")),
        "forgot_url": request.build_absolute_uri(reverse("accounts:forgot")),
    }
    body = render_to_string(f"accounts/email/{template}.txt", context)
    EmailMessage(SUBJECTS[template], body, None, [to]).send()
    return True


def send_verification(request: HttpRequest, user: User) -> bool:
    url = reverse("accounts:verify", args=[tokens.make_verification_token(user)])
    return send_account_email(
        request,
        user.email,
        "verify",
        verify_url=request.build_absolute_uri(url),
        hours=int(settings.EMAIL_VERIFICATION_MAX_AGE.total_seconds() // 3600),
    )


def find_user(email: str) -> User | None:
    # Stored lower-case (normalize_email), so the exact match uses the unique index.
    return User.objects.filter(email=normalize_email(email)).first()


def register_parent(request: HttpRequest, email: str, password: str, texts: LegalTexts) -> None:
    """Creates an inactive account with both consents, or warns the address owner.

    Returns nothing on purpose: the screen after registration is the same
    whether the address was new or already taken.
    """
    email = normalize_email(email)
    if find_user(email) is not None:
        send_account_email(request, email, "already_registered")
        return
    now = clock.now()
    try:
        with transaction.atomic():
            user = User.objects.create_user(email, password, date_joined=now)
            for kind in ConsentRecord.Kind:
                ConsentRecord.objects.create(
                    user=user,
                    kind=kind,
                    consent_version=texts.consent.version,
                    consent_sha256=texts.consent.label_hash(kind),
                    policy_version=texts.policy.version,
                    policy_sha256=texts.policy.sha256,
                    email=email,
                    accepted_at=now,
                )
    except IntegrityError:
        # Two registrations with one address at the same moment: the other won.
        send_account_email(request, email, "already_registered")
        return
    send_verification(request, user)


def confirm_email(user: User) -> None:
    user.email_verified_at = clock.now()
    user.is_active = True
    user.save(update_fields=["email_verified_at", "is_active"])


def verify_email(token: str) -> bool:
    user = tokens.user_from_verification_token(token)
    if user is None:
        return False
    confirm_email(user)
    return True


def request_password_reset(request: HttpRequest, email: str) -> None:
    """Sends a reset link if the account exists. Silent otherwise, by design."""
    user = find_user(email)
    if user is None:
        return
    uid = urlsafe_base64_encode(force_bytes(user.pk))
    url = reverse("accounts:reset", args=[uid, tokens.password_reset_token.make_token(user)])
    send_account_email(
        request,
        user.email,
        "reset",
        reset_url=request.build_absolute_uri(url),
        minutes=settings.PASSWORD_RESET_TIMEOUT // 60,
    )


def after_password_change(request: HttpRequest, user: User) -> None:
    """A link from the inbox proves the address: an unconfirmed account becomes confirmed.

    Other sessions end by themselves: Django checks each session against the
    password hash, which just changed.
    """
    if not user.is_verified:
        confirm_email(user)
    send_account_email(request, user.email, "password_changed")


def cleanup(now: dt.datetime) -> tuple[int, int]:
    """Deletes unconfirmed accounts past their time and old attempt records."""
    stale = User.objects.filter(
        email_verified_at__isnull=True,
        is_staff=False,
        date_joined__lt=now - settings.UNVERIFIED_ACCOUNT_MAX_AGE,
    )
    accounts = stale.count()
    stale.delete()  # consent records go with them (on_delete=CASCADE)
    return accounts, limits.delete_old(now)
