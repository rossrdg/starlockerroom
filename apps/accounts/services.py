"""What happens to a parent account and to the children under it.

Parent: register, confirm, reset, change, clean up. Children: create, nickname,
code, link, sign out everywhere, delete. Rights (slice 6): the download of
everything kept, deleting the account, deleting it after a year of
inactivity, and the consent proof left behind. The logins themselves, with the
attempt limit, are in apps.accounts.login and apps.accounts.child_login.
"""

from __future__ import annotations

import datetime as dt
import logging
import secrets
import smtplib
from dataclasses import dataclass
from typing import Any

from django.conf import settings
from django.contrib.auth.hashers import make_password
from django.core.mail import EmailMessage
from django.db import IntegrityError, transaction
from django.db.models import F, Max
from django.db.models.functions import Coalesce, Greatest, TruncDate
from django.http import HttpRequest
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils.crypto import salted_hmac
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode

from apps.accounts import activity, child_data, limits, nicknames, retention, tokens
from apps.accounts.legal import LegalTexts
from apps.accounts.models import Attempt, Child, ConsentProof, ConsentRecord, User, normalize_email
from config import clock

logger = logging.getLogger(__name__)

SUBJECTS = {
    "verify": "Потвърдете имейла си - StarLockerRoom",
    "already_registered": "Опит за регистрация с вашия имейл - StarLockerRoom",
    "reset": "Смяна на паролата - StarLockerRoom",
    "password_changed": "Паролата ви беше сменена - StarLockerRoom",
    "inactivity_warning": "Акаунтът ви ще бъде изтрит поради неактивност - StarLockerRoom",
    "account_deleted": "Акаунтът ви беше изтрит - StarLockerRoom",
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


# --- Emails without a request (slice 6) ------------------------------------------


def site_url(name: str, *args: object) -> str:
    """An absolute link from SITE_URL - for emails sent where there is no request."""
    return f"{settings.SITE_URL}{reverse(name, args=args)}"


def send_notice(to: str, template: str, **context: object) -> bool:
    """An email from `cleanup` or after a deletion. True if it went out.

    Not counted in the hourly limit: that limit is against the public forms
    being used to flood an inbox, and nobody outside can trigger these. A
    failure is logged and reported, never raised - the caller decides what a
    missing email means (an inactivity warning that did not go is sent again
    the next day, and nothing is deleted meanwhile).
    """
    context = {
        **context,
        "login_url": site_url("accounts:login"),
        "data_url": site_url("accounts:data"),
    }
    body = render_to_string(f"accounts/email/{template}.txt", context)
    try:
        EmailMessage(SUBJECTS[template], body, None, [to]).send()
    except (smtplib.SMTPException, OSError):
        logger.exception("Could not send the %s email.", template)
        return False
    return True


# --- Deleting the account and the proof left behind (slice 6) -------------------

_PROOF_SALT = "starlockerroom.accounts.consent-proof"


def proof_key(email: str) -> str:
    """Keyed hash of an address, as kept in ConsentProof. Derived from SECRET_KEY."""
    return salted_hmac(
        _PROOF_SALT, f"email:{normalize_email(email)}", algorithm="sha256"
    ).hexdigest()


def consent_proofs_for(email: str):
    """The proof left by a deleted account with this address, if any."""
    return ConsentProof.objects.filter(email_key=proof_key(email)).order_by("account_deleted_at")


def delete_account(user: User, reason: str, now: dt.datetime) -> str:
    """Deletes the parent, the children and everything under them. Returns the address.

    For good: no archive, no soft delete. If the email was confirmed, a
    minimal proof of each consent stays behind (ConsentProof); the consent of
    an unconfirmed account never counted, so nothing stays of it.
    """
    with transaction.atomic():
        user = User.objects.select_for_update().get(pk=user.pk)
        if user.is_verified:
            key = proof_key(user.email)
            ConsentProof.objects.bulk_create(
                ConsentProof(
                    email_key=key,
                    kind=consent.kind,
                    consent_version=consent.consent_version,
                    consent_sha256=consent.consent_sha256,
                    policy_version=consent.policy_version,
                    policy_sha256=consent.policy_sha256,
                    accepted_at=consent.accepted_at,
                    email_verified_at=user.email_verified_at,
                    account_deleted_at=now,
                    reason=reason,
                )
                for consent in user.consents.order_by("kind")
            )
        email = user.email
        user.delete()  # children, their progress and the consents go with it (CASCADE)
    return email


def notify_deleted(email: str, reason: str) -> bool:
    return send_notice(email, "account_deleted", by_request=reason == ConsentProof.Reason.REQUEST)


# --- Inactivity (slice 6) --------------------------------------------------------


def _inactive_candidates(today: dt.date):
    """Accounts that may need a warning or a deletion: one query.

    The rules themselves are in apps.accounts.retention; this only narrows
    the field to accounts quiet for longer than the year minus the earliest
    warning, which is what they could act on.
    """
    earliest = max(settings.INACTIVITY_WARNINGS_BEFORE)
    quiet_since = today - (settings.INACTIVE_ACCOUNT_MAX_AGE - earliest)
    return (
        User.objects.filter(is_staff=False, is_superuser=False, email_verified_at__isnull=False)
        .annotate(
            joined_on=TruncDate("date_joined", tzinfo=clock.TIMEZONE),
            children_seen=Max("children__last_seen_on"),
        )
        .annotate(
            active_on=Greatest(
                "joined_on",
                Coalesce("last_seen_on", "joined_on"),
                Coalesce("children_seen", "joined_on"),
            )
        )
        .filter(active_on__lte=quiet_since)
        .order_by("pk")
    )


def _decision(user: User, today: dt.date) -> retention.Decision:
    active = retention.last_active(user.joined_on, user.last_seen_on, [user.children_seen])
    return retention.decide(
        today,
        active,
        user.inactivity_warned_on,
        settings.INACTIVE_ACCOUNT_MAX_AGE,
        settings.INACTIVITY_WARNINGS_BEFORE,
    )


@dataclass
class CleanupReport:
    unverified: int = 0
    attempts: int = 0
    warned: int = 0
    deleted: int = 0
    #: Warnings that should have gone but did not (the mail failed).
    failed: int = 0
    proofs: int = 0


def cleanup(now: dt.datetime, *, dry_run: bool = False) -> CleanupReport:
    """Everything that has outlived its purpose. Meant to run daily.

    With ``dry_run`` it only counts: nothing is sent and nothing is deleted.
    """
    report = CleanupReport()
    stale = User.objects.filter(
        email_verified_at__isnull=True,
        is_staff=False,
        date_joined__lt=now - settings.UNVERIFIED_ACCOUNT_MAX_AGE,
    )
    old_attempts = Attempt.objects.filter(created_at__lt=now - settings.ATTEMPT_RECORD_MAX_AGE)
    old_proofs = ConsentProof.objects.filter(
        account_deleted_at__lt=now - settings.CONSENT_PROOF_MAX_AGE
    )
    report.unverified = stale.count()
    report.attempts = old_attempts.count()
    report.proofs = old_proofs.count()
    if not dry_run:
        stale.delete()  # consent records go with them (on_delete=CASCADE); no proof
        limits.delete_old(now)
        old_proofs.delete()

    today = activity.today(now)
    for user in _inactive_candidates(today):
        decision = _decision(user, today)
        if decision.step is retention.Step.WARN:
            if dry_run:
                report.warned += 1
            elif send_notice(
                user.email,
                "inactivity_warning",
                deletes_on=decision.deletes_on,
                days=(decision.deletes_on - today).days,
            ):
                User.objects.filter(pk=user.pk).update(inactivity_warned_on=today)
                report.warned += 1
            else:
                report.failed += 1
        elif decision.step is retention.Step.DELETE:
            report.deleted += 1
            if not dry_run:
                email = delete_account(user, ConsentProof.Reason.INACTIVITY, now)
                notify_deleted(email, ConsentProof.Reason.INACTIVITY)
    return report


# --- The download (slice 6) ------------------------------------------------------

EXPORT_FORMAT = "starlockerroom-export"
EXPORT_VERSION = 1

#: Fields of the account that stay out of the download, and why. Every field in
#: docs/data-inventory.md is either in the file or here (tests/test_data_inventory.py).
NOT_EXPORTED = {
    "accounts.User.password": (
        "Пазим само криптографски отпечатък на паролата, не самата парола; "
        "отпечатъкът не се изнася."
    ),
    "accounts.User.is_staff": "Служебен флаг за персонала; за родител винаги „не“.",
    "accounts.User.is_superuser": "Служебен флаг за персонала; за родител винаги „не“.",
    "accounts.ConsentRecord.user": "Съгласията са под родителя, чиито са.",
    "accounts.Child.parent": "Децата са под родителя, чиито са.",
    "accounts.Child.link_token": (
        "Линкът за вход съществува, но не се изнася: той е половината от входа на "
        "детето и файлът не бива да е ключ. Сменя се от таблото."
    ),
    "accounts.Child.code_hash": (
        "Пазим само криптографски отпечатък на кода за вход; отпечатъкът не се изнася."
    ),
}


def _moment(value: dt.datetime | None) -> str | None:
    return None if value is None else clock.game_day(value).isoformat(timespec="seconds")


def _day(value: dt.date | None) -> str | None:
    return None if value is None else value.isoformat()


def _recent(kind: str, key: str, now: dt.datetime) -> int:
    return Attempt.objects.filter(
        kind=kind, key=key, created_at__gt=now - settings.ATTEMPT_RECORD_MAX_AGE
    ).count()


def export_account(user: User, now: dt.datetime) -> dict[str, Any]:
    """Everything kept about the parent and the children, as plain JSON values."""
    email_key = limits.email_key(user.email)
    children = []
    for child in user.children.all():
        entry: dict[str, Any] = {
            "nickname": child.nickname,
            "created_at": _moment(child.created_at),
            "last_seen_on": _day(child.last_seen_on),
            "login_version": child.login_version,
            "wrong_codes_last_24h": _recent(
                Attempt.Kind.CHILD_CODE, limits.child_key(child.pk), now
            ),
        }
        for section in child_data.sections():
            entry[section.name] = dict(section.export(child, now))
        children.append(entry)
    not_exported = dict(NOT_EXPORTED)
    for section in child_data.sections():
        not_exported.update(section.not_exported)
    return {
        "format": EXPORT_FORMAT,
        "version": EXPORT_VERSION,
        "generated_at": _moment(now),
        "parent": {
            "email": user.email,
            "email_verified_at": _moment(user.email_verified_at),
            "is_active": user.is_active,
            "date_joined": _moment(user.date_joined),
            "last_login": _moment(user.last_login),
            "last_seen_on": _day(user.last_seen_on),
            "inactivity_warned_on": _day(user.inactivity_warned_on),
            "failed_logins_last_24h": _recent(Attempt.Kind.LOGIN_EMAIL, email_key, now),
            "account_emails_last_24h": _recent(Attempt.Kind.EMAIL_SENT, email_key, now),
        },
        "consents": [
            {
                "kind": consent.kind,
                "consent_version": consent.consent_version,
                "consent_sha256": consent.consent_sha256,
                "policy_version": consent.policy_version,
                "policy_sha256": consent.policy_sha256,
                "email": consent.email,
                "accepted_at": _moment(consent.accepted_at),
            }
            for consent in user.consents.order_by("kind")
        ],
        "children": children,
        "not_exported": [{"field": name, "why": why} for name, why in sorted(not_exported.items())],
    }
