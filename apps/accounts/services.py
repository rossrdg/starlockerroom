"""What happens to a parent account and to the children under it.

Parent: register, confirm, reset, change, clean up. Children: create, nickname,
code, link, sign out everywhere, delete. The logins themselves, with the
attempt limit, are in apps.accounts.login and apps.accounts.child_login.
"""

from __future__ import annotations

import datetime as dt
import secrets

from django.conf import settings
from django.contrib.auth.hashers import make_password
from django.core.mail import EmailMessage
from django.db import IntegrityError, transaction
from django.db.models import F
from django.http import HttpRequest
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode

from apps.accounts import limits, nicknames, tokens
from apps.accounts.legal import LegalTexts
from apps.accounts.models import Child, ConsentRecord, User, normalize_email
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


# --- Children (slice 4b) --------------------------------------------------------


class TooManyChildren(Exception):
    """The parent already has MAX_CHILDREN_PER_PARENT children."""


def new_link_token() -> str:
    """128 random bits, 22 URL-safe characters."""
    return secrets.token_urlsafe(16)


def new_code() -> str:
    length = settings.CHILD_ENTRY_CODE_LENGTH
    return f"{secrets.randbelow(10**length):0{length}d}"


def format_code(code: str) -> str:
    """`048213` -> `048 213`, easier to read out to a child."""
    half = len(code) // 2
    return f"{code[:half]} {code[half:]}"


def _locked_parent(parent: User) -> User:
    """Serialises changes to one parent's children (the cap, unique nicknames)."""
    return User.objects.select_for_update().get(pk=parent.pk)


def create_child(parent: User) -> tuple[Child, str]:
    """Creates a child with a nickname, a link and a code. Returns the code in clear.

    The code exists in clear only in this return value: the caller shows it
    once and it is gone.
    """
    with transaction.atomic():
        parent = _locked_parent(parent)
        taken = set(parent.children.values_list("nickname", flat=True))
        if len(taken) >= settings.MAX_CHILDREN_PER_PARENT:
            raise TooManyChildren
        code = new_code()
        child = Child.objects.create(
            parent=parent,
            nickname=nicknames.generate(taken),
            link_token=new_link_token(),
            code_hash=make_password(code),
            created_at=clock.now(),
        )
    return child, code


def change_nickname(child: Child) -> None:
    with transaction.atomic():
        parent = _locked_parent(child.parent)
        taken = set(parent.children.values_list("nickname", flat=True))
        child.nickname = nicknames.generate(taken)
        child.save(update_fields=["nickname"])


def log_out_everywhere(child: Child) -> None:
    """Every cookie issued so far stops at the next request."""
    Child.objects.filter(pk=child.pk).update(login_version=F("login_version") + 1)
    child.refresh_from_db(fields=["login_version"])


def change_code(child: Child) -> str:
    """A new code (returned in clear, shown once); the child is signed out everywhere."""
    code = new_code()
    child.code_hash = make_password(code)
    child.save(update_fields=["code_hash"])
    log_out_everywhere(child)
    return code


def change_link_and_code(child: Child) -> str:
    """A new link and a new code; the old link stops at once."""
    child.link_token = new_link_token()
    child.save(update_fields=["link_token"])
    return change_code(child)


def delete_child(child: Child) -> None:
    """For good: no archive, no soft delete. Everything under the child goes with it."""
    child.delete()


def child_link(request: HttpRequest, child: Child) -> str:
    return request.build_absolute_uri(reverse("accounts:child-enter", args=[child.link_token]))
