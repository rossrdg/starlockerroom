"""The attempt limit: failed logins per email and per IP, emails per address.

Everything is counted in the database (`Attempt`), keyed by an HMAC of the
email or the IP - never the value in clear. The clock is handed in, so the
tests can walk through the windows without sleeping.

A lock works like this: when a failure brings the count inside the window to
the maximum, the key is locked for the lockout period, counted from that
failure. While locked, nothing more is recorded, so the newest failure is the
one that triggered the lock.
"""

from __future__ import annotations

import datetime as dt
import enum
import ipaddress
from dataclasses import dataclass

from django.conf import settings
from django.http import HttpRequest
from django.utils.crypto import salted_hmac

from apps.accounts.models import Attempt, normalize_email

_HMAC_SALT = "starlockerroom.accounts.limits"


class Outcome(enum.Enum):
    """How a limited check ended: parent login, password again, child code."""

    SUCCESS = "success"
    INVALID = "invalid"  # wrong email or password (or code) - one message for both
    LOCKED = "locked"
    UNVERIFIED = "unverified"


@dataclass(frozen=True)
class Result:
    outcome: Outcome
    retry_after: dt.timedelta | None = None


@dataclass(frozen=True)
class Rule:
    kind: str
    max_attempts: int
    window: dt.timedelta
    lockout: dt.timedelta


def email_rule() -> Rule:
    return Rule(
        Attempt.Kind.LOGIN_EMAIL,
        settings.LOGIN_MAX_ATTEMPTS,
        settings.LOGIN_WINDOW,
        settings.LOGIN_LOCKOUT,
    )


def ip_rule() -> Rule:
    return Rule(
        Attempt.Kind.LOGIN_IP, settings.IP_MAX_ATTEMPTS, settings.IP_WINDOW, settings.IP_LOCKOUT
    )


def child_rule() -> Rule:
    return Rule(
        Attempt.Kind.CHILD_CODE,
        settings.CHILD_CODE_MAX_ATTEMPTS,
        settings.CHILD_CODE_WINDOW,
        settings.CHILD_CODE_LOCKOUT,
    )


def hash_key(value: str) -> str:
    return salted_hmac(_HMAC_SALT, value, algorithm="sha256").hexdigest()


def email_key(email: str) -> str:
    return hash_key(f"email:{normalize_email(email)}")


def ip_key(ip: str) -> str:
    return hash_key(f"ip:{ip}")


def child_key(child_id: int) -> str:
    return hash_key(f"child:{child_id}")


def client_ip(request: HttpRequest) -> str:
    """The visitor's address: REMOTE_ADDR, or the last hop of CLIENT_IP_HEADER.

    Behind a proxy the last entry of X-Forwarded-For is the one the proxy
    itself added; earlier entries come from the client and can be forged.
    Anything that is not an IP address counts as "unknown", which still shares
    one limit.
    """
    raw = request.META.get("REMOTE_ADDR", "")
    header = settings.CLIENT_IP_HEADER
    if header and request.META.get(header):
        raw = request.META[header].split(",")[-1]
    try:
        return str(ipaddress.ip_address(raw.strip()))
    except ValueError:
        return "unknown"


def locked_until(rule: Rule, key: str, now: dt.datetime) -> dt.datetime | None:
    """When the key unlocks, or None if it is not locked."""
    newest = (
        Attempt.objects.filter(kind=rule.kind, key=key, created_at__lte=now)
        .order_by("-created_at")
        .values_list("created_at", flat=True)
        .first()
    )
    if newest is None or now >= newest + rule.lockout:
        return None
    in_window = Attempt.objects.filter(
        kind=rule.kind, key=key, created_at__gt=newest - rule.window, created_at__lte=newest
    ).count()
    if in_window < rule.max_attempts:
        return None
    return newest + rule.lockout


def record(rule: Rule, key: str, now: dt.datetime) -> None:
    Attempt.objects.create(kind=rule.kind, key=key, created_at=now)


def clear(rule: Rule, key: str) -> None:
    Attempt.objects.filter(kind=rule.kind, key=key).delete()


def may_send_email(email: str, now: dt.datetime) -> bool:
    """At most EMAILS_PER_ADDRESS_PER_HOUR account emails to one address.

    Records the send when it is allowed, so the caller only sends on True.
    """
    key = email_key(email)
    sent = Attempt.objects.filter(
        kind=Attempt.Kind.EMAIL_SENT,
        key=key,
        created_at__gt=now - dt.timedelta(hours=1),
        created_at__lte=now,
    ).count()
    if sent >= settings.EMAILS_PER_ADDRESS_PER_HOUR:
        return False
    Attempt.objects.create(kind=Attempt.Kind.EMAIL_SENT, key=key, created_at=now)
    return True


def delete_old(now: dt.datetime) -> int:
    deleted, _ = Attempt.objects.filter(
        created_at__lt=now - settings.ATTEMPT_RECORD_MAX_AGE
    ).delete()
    return deleted
