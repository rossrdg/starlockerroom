"""Accounts.

In this product the *parent* is the user: email and password, nothing else.
The child is a separate model with no password, reached through a personal
link and a code (slice 4b). A parent may have several children.

What is stored and why is listed in docs/data-inventory.md. A new field with
personal data needs a row there in the same slice.
"""

from __future__ import annotations

from typing import Any, ClassVar

from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.contrib.auth.models import PermissionsMixin
from django.db import models
from django.db.models.functions import Lower

from config import clock


def normalize_email(email: str) -> str:
    """One spelling per address: `Ivan@Mail.BG ` and `ivan@mail.bg` are the same parent.

    Strictly the part before @ may be case-sensitive; no mail provider a parent
    uses treats it so, and two accounts that differ only in case would be a
    support problem, not a feature.
    """
    return email.strip().lower()


class UserManager(BaseUserManager["User"]):
    use_in_migrations = True

    def create_user(self, email: str, password: str | None = None, **extra: Any) -> User:
        if not email:
            raise ValueError("An email address is required.")
        user = self.model(email=normalize_email(email), **extra)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, email: str, password: str | None = None, **extra: Any) -> User:
        """For `createsuperuser`: staff are active and confirmed from the start."""
        extra.setdefault("is_staff", True)
        extra.setdefault("is_superuser", True)
        extra.setdefault("is_active", True)
        extra.setdefault("email_verified_at", clock.now())
        return self.create_user(email, password, **extra)


class User(AbstractBaseUser, PermissionsMixin):
    """A parent account (or staff). Logs in with email; no username, no names."""

    email = models.EmailField("имейл", max_length=254, unique=True)
    #: Set when the address is confirmed. Until then the account cannot log in
    #: and its consent does not count.
    email_verified_at = models.DateTimeField("имейлът е потвърден", null=True, blank=True)
    is_active = models.BooleanField("активна", default=False)
    is_staff = models.BooleanField("персонал", default=False)
    date_joined = models.DateTimeField("регистрирана", default=clock.now)
    #: Calendar date (Europe/Sofia) of the parent's last request, written at most
    #: once a day (apps.accounts.activity). With the children's, it decides
    #: when the account is inactive. A date, not a moment: that is all 12
    #: months need.
    last_seen_on = models.DateField("последно влизане", null=True, blank=True)
    #: Date of the last inactivity warning that went out. It counts only while
    #: newer than the last activity (apps.accounts.retention).
    inactivity_warned_on = models.DateField("предупреден за неактивност", null=True, blank=True)

    objects: ClassVar[UserManager] = UserManager()

    USERNAME_FIELD = "email"
    EMAIL_FIELD = "email"
    REQUIRED_FIELDS: ClassVar[list[str]] = []

    class Meta:
        verbose_name = "родител"
        verbose_name_plural = "родители"
        constraints: ClassVar = [
            models.UniqueConstraint(Lower("email"), name="accounts_user_email_ci_unique"),
        ]

    def __str__(self) -> str:
        return self.email

    def clean(self) -> None:
        super().clean()
        self.email = normalize_email(self.email)

    @property
    def is_verified(self) -> bool:
        return self.email_verified_at is not None


class ConsentRecord(models.Model):
    """Proof of one ticked checkbox at registration. Written once, never edited.

    Deleted together with the account (decision of slice 4a, to be confirmed
    with a lawyer - see docs/decisions.md).
    """

    class Kind(models.TextChoices):
        AGE = "age_10_14", "детето е на 10-14 години"
        PROCESSING = "data_processing", "обработка на данните на детето"

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="consents")
    kind = models.CharField("съгласие", max_length=32, choices=Kind.choices)
    #: The exact checkbox text the parent saw, by version and hash.
    consent_version = models.CharField("версия на текста", max_length=32)
    consent_sha256 = models.CharField("hash на текста", max_length=64)
    #: The privacy policy the checkbox pointed to.
    policy_version = models.CharField("версия на политиката", max_length=32)
    policy_sha256 = models.CharField("hash на политиката", max_length=64)
    #: The address at the moment of consent, in case it is changed later.
    email = models.EmailField("имейл към момента", max_length=254)
    accepted_at = models.DateTimeField("прието", default=clock.now)

    class Meta:
        verbose_name = "съгласие"
        verbose_name_plural = "съгласия"
        constraints: ClassVar = [
            models.UniqueConstraint(fields=["user", "kind"], name="accounts_consent_once_per_kind"),
        ]

    def __str__(self) -> str:
        return f"{self.email}: {self.kind} v{self.consent_version}"


class Attempt(models.Model):
    """One event the attempt limit counts: a failed login or a sent email.

    The key is never stored in clear - only a keyed hash (HMAC with a key
    derived from SECRET_KEY) of the email or the IP address. Removed by
    `cleanup` after ATTEMPT_RECORD_MAX_AGE.
    """

    class Kind(models.TextChoices):
        LOGIN_EMAIL = "login_email", "грешен вход за имейл"
        LOGIN_IP = "login_ip", "грешен вход от IP"
        EMAIL_SENT = "email_sent", "изпратено писмо"
        CHILD_CODE = "child_code", "грешен код на дете"

    kind = models.CharField(max_length=16, choices=Kind.choices)
    key = models.CharField(max_length=64)
    created_at = models.DateTimeField(default=clock.now)

    class Meta:
        indexes: ClassVar = [
            models.Index(fields=["kind", "key", "created_at"], name="accounts_attempt_lookup"),
        ]

    def __str__(self) -> str:
        return f"{self.kind} {self.created_at:%Y-%m-%d %H:%M}"


class Child(models.Model):
    """The game profile of one child. No name, no age, no password.

    The child gets in with the personal link (`link_token`, kept in clear so the
    parent can copy it again - it plays the part of a user name) and a 6-digit
    code (only its hash). Raising `login_version` signs the child out on every
    device: the signed cookie carries the version it was issued with.
    Every field is listed in docs/data-inventory.md (a test checks it).
    """

    parent = models.ForeignKey(User, on_delete=models.CASCADE, related_name="children")
    #: Generated from data/nicknames.toml, never typed by a person.
    nickname = models.CharField("псевдоним", max_length=32)
    link_token = models.CharField("линк за вход", max_length=32, unique=True)
    code_hash = models.CharField("hash на кода", max_length=128)
    login_version = models.PositiveIntegerField("версия на входа", default=1)
    created_at = models.DateTimeField("създаден", default=clock.now)
    #: Calendar date (Europe/Sofia) of the child's last request; empty until the
    #: child first gets in. Written at most once a day (apps.accounts.activity).
    last_seen_on = models.DateField("последно влизане", null=True, blank=True)

    class Meta:
        verbose_name = "дете"
        verbose_name_plural = "деца"
        ordering = ("created_at", "pk")
        constraints = [
            models.UniqueConstraint(
                fields=["parent", "nickname"], name="accounts_child_nickname_per_parent"
            ),
        ]

    def __str__(self) -> str:
        return self.nickname


class ConsentProof(models.Model):
    """What is left of one consent after its account is deleted (slice 6).

    No link to any account and no email in clear: only a keyed hash (HMAC) of
    the address, so a record can be found when someone gives the address -
    in a complaint, say - and leads to no one otherwise. Written by
    services.delete_account for confirmed accounts only (the consent of an
    unconfirmed one never counted). Removed by `cleanup` after
    CONSENT_PROOF_MAX_AGE. Why it exists at all: docs/decisions.md, slice 6.
    """

    class Reason(models.TextChoices):
        REQUEST = "request", "по желание на родителя"
        INACTIVITY = "inactivity", "неактивност"

    email_key = models.CharField("ключов hash на имейла", max_length=64, db_index=True)
    kind = models.CharField("съгласие", max_length=32, choices=ConsentRecord.Kind.choices)
    consent_version = models.CharField("версия на текста", max_length=32)
    consent_sha256 = models.CharField("hash на текста", max_length=64)
    policy_version = models.CharField("версия на политиката", max_length=32)
    policy_sha256 = models.CharField("hash на политиката", max_length=64)
    accepted_at = models.DateTimeField("прието")
    email_verified_at = models.DateTimeField("имейлът е потвърден")
    account_deleted_at = models.DateTimeField("акаунтът е изтрит")
    reason = models.CharField("причина", max_length=16, choices=Reason.choices)

    class Meta:
        verbose_name = "доказателство за съгласие"
        verbose_name_plural = "доказателства за съгласие"

    def __str__(self) -> str:
        return f"{self.kind} v{self.consent_version}, изтрит {self.account_deleted_at:%Y-%m-%d}"
