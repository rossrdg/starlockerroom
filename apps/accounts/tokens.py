"""Links that arrive by email: confirming the address and resetting the password.

Neither is stored in the database. Both are signed with SECRET_KEY and both
read the time from `config.clock`, so tests can age them.
"""

from __future__ import annotations

import datetime as dt

from django.conf import settings
from django.contrib.auth.tokens import PasswordResetTokenGenerator
from django.core import signing
from django.utils.crypto import constant_time_compare, salted_hmac

from apps.accounts.models import User
from config import clock

_VERIFY_SALT = "starlockerroom.accounts.verify-email"


def _utc_naive(moment: dt.datetime) -> dt.datetime:
    return moment.astimezone(dt.UTC).replace(tzinfo=None)


def _email_tag(email: str) -> str:
    """A keyed fingerprint of the address, so the link breaks if the address changes.

    The token is signed, not encrypted: anything in it can be read by whoever
    sees the URL - including the server's access log. So the address itself
    never goes in, only this HMAC.
    """
    return salted_hmac(_VERIFY_SALT, email, algorithm="sha256").hexdigest()[:16]


def make_verification_token(user: User) -> str:
    """Signed user id, address fingerprint and moment. Dies after 24 hours or once used."""
    payload = {"u": user.pk, "h": _email_tag(user.email), "t": int(clock.now().timestamp())}
    return signing.dumps(payload, salt=_VERIFY_SALT, compress=True)


def user_from_verification_token(token: str) -> User | None:
    """The unconfirmed account the token is for, or None for any invalid token.

    Invalid: forged or damaged, older than EMAIL_VERIFICATION_MAX_AGE, issued
    for a different address, or already used (the account is confirmed).
    `user_id` may be any value from a valid signature; the lookup copes.
    """
    try:
        payload = signing.loads(token, salt=_VERIFY_SALT)
        issued = dt.datetime.fromtimestamp(int(payload["t"]), tz=dt.UTC)
        user_id, tag = payload["u"], payload["h"]
    except (signing.BadSignature, KeyError, TypeError, ValueError):
        return None
    if clock.now() - issued > settings.EMAIL_VERIFICATION_MAX_AGE:
        return None
    user = User.objects.filter(pk=user_id, email_verified_at__isnull=True).first()
    if user is None or not constant_time_compare(tag, _email_tag(user.email)):
        return None
    return user


class ClockTokenGenerator(PasswordResetTokenGenerator):
    """Django's password reset token, reading the time from our clock.

    The token includes the password hash and the last login, so it stops
    working once the password changes: one use. It lives PASSWORD_RESET_TIMEOUT.
    """

    def _now(self) -> dt.datetime:
        # Naive UTC, like the naive datetime Django compares it with.
        return _utc_naive(clock.now())


password_reset_token = ClockTokenGenerator()
