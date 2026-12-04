"""Links that arrive by email: confirming the address and resetting the password.

Neither is stored in the database. Both are signed with SECRET_KEY and both
read the time from `config.clock`, so tests can age them.
"""

from __future__ import annotations

import datetime as dt

from django.conf import settings
from django.contrib.auth.tokens import PasswordResetTokenGenerator
from django.core import signing

from apps.accounts.models import User
from config import clock

_VERIFY_SALT = "starlockerroom.accounts.verify-email"


def _utc_naive(moment: dt.datetime) -> dt.datetime:
    return moment.astimezone(dt.UTC).replace(tzinfo=None)


def make_verification_token(user: User) -> str:
    """Signed user id, address and moment. Dies after 24 hours or once used."""
    payload = {"u": user.pk, "e": user.email, "t": int(clock.now().timestamp())}
    return signing.dumps(payload, salt=_VERIFY_SALT, compress=True)


def user_from_verification_token(token: str) -> User | None:
    """The unconfirmed account the token is for, or None for any invalid token.

    Invalid: forged or damaged, older than EMAIL_VERIFICATION_MAX_AGE, issued
    for a different address, or already used (the account is confirmed).
    """
    try:
        payload = signing.loads(token, salt=_VERIFY_SALT)
        issued = dt.datetime.fromtimestamp(int(payload["t"]), tz=dt.UTC)
        user_id, email = payload["u"], payload["e"]
    except (signing.BadSignature, KeyError, TypeError, ValueError):
        return None
    if clock.now() - issued > settings.EMAIL_VERIFICATION_MAX_AGE:
        return None
    return User.objects.filter(pk=user_id, email=email, email_verified_at__isnull=True).first()


class ClockTokenGenerator(PasswordResetTokenGenerator):
    """Django's password reset token, reading the time from our clock.

    The token includes the password hash and the last login, so it stops
    working once the password changes: one use. It lives PASSWORD_RESET_TIMEOUT.
    """

    def _now(self) -> dt.datetime:
        # Naive UTC, like the naive datetime Django compares it with.
        return _utc_naive(clock.now())


password_reset_token = ClockTokenGenerator()
