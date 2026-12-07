"""The single settings module of StarLockerRoom.

Three sources of configuration, deliberately separated:

* **environment** - secrets and everything that differs between machines
  (see ``config.env`` and ``.env.example``);
* **data/game.toml** - the whole game balance (see ``config.game``);
* **this file** - constants that are part of the product, not of a machine:
  security limits, the length of the child session, the timezone.
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from zoneinfo import ZoneInfo

from django.core.exceptions import ImproperlyConfigured

from config import env
from config.game import load_game_config

BASE_DIR = Path(__file__).resolve().parent.parent

# --------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------

SECRET_KEY = env.required("DJANGO_SECRET_KEY")
DEBUG = env.required_bool("DJANGO_DEBUG")
ALLOWED_HOSTS = env.required_list("DJANGO_ALLOWED_HOSTS")

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": env.required("DB_NAME"),
        "USER": env.required("DB_USER"),
        "PASSWORD": env.required("DB_PASSWORD"),
        "HOST": env.required("DB_HOST"),
        "PORT": env.required("DB_PORT"),
    }
}

#: Folder with the weekly exercise clips. Deliberately outside the repository:
#: the clips are large binaries and never belong in git. The folder may be
#: empty or missing - the application starts anyway; the child sees no clip
#: (and loses nothing) until its video is there.
CONTENT_VIDEO_DIR = Path(env.required("CONTENT_VIDEO_DIR"))

_FAKE_NOW_RAW = env.optional("FAKE_NOW")

#: Request header that carries the visitor's real address when the app runs
#: behind a reverse proxy (for example HTTP_X_FORWARDED_FOR). Empty means
#: REMOTE_ADDR is the visitor. Which header to trust depends on the hosting, so
#: it stays off until the hosting is chosen. The address is used only for the
#: attempt limit, and only as a keyed hash.
CLIENT_IP_HEADER = env.optional("CLIENT_IP_HEADER")

#: The address of the application as a parent opens it, without a trailing
#: slash, e.g. https://starlockerroom.example. Links in the emails that
#: `manage.py cleanup` sends are built from it: a command has no request to take
#: the address from. `check --deploy` requires https (apps.accounts.checks).
SITE_URL = env.required("SITE_URL").rstrip("/")
_SITE_SCHEME, _, _SITE_HOST = SITE_URL.partition("://")
if _SITE_SCHEME not in {"http", "https"} or not _SITE_HOST or "/" in _SITE_HOST:
    raise ImproperlyConfigured(
        "SITE_URL must be a scheme and a host, e.g. https://starlockerroom.example, "
        f"got {SITE_URL!r}."
    )

# --------------------------------------------------------------------------
# Time
# --------------------------------------------------------------------------

TIME_ZONE = "Europe/Sofia"
USE_TZ = True

FAKE_NOW: dt.datetime | None = None
if _FAKE_NOW_RAW:
    if not DEBUG:
        raise ImproperlyConfigured(
            "FAKE_NOW is set while DEBUG is off. The clock may only be faked in development; "
            "unset FAKE_NOW."
        )
    try:
        _parsed = dt.datetime.fromisoformat(_FAKE_NOW_RAW)
    except ValueError as error:
        raise ImproperlyConfigured(
            f"FAKE_NOW must be an ISO 8601 moment, e.g. 2026-12-02T07:30:00, got {_FAKE_NOW_RAW!r}"
        ) from error
    if _parsed.tzinfo is None:
        _parsed = _parsed.replace(tzinfo=ZoneInfo(TIME_ZONE))
    FAKE_NOW = _parsed

# --------------------------------------------------------------------------
# Game balance
# --------------------------------------------------------------------------

GAME_CONFIG_PATH = BASE_DIR / "data" / "game.toml"
GAME = load_game_config(GAME_CONFIG_PATH)

# --------------------------------------------------------------------------
# Legal texts
# --------------------------------------------------------------------------

LEGAL_DIR = BASE_DIR / "data" / "legal"

#: A legal text with status "draft" never reaches a real parent: with DEBUG off
#: registration is closed until both texts are "approved" (by the owner, after
#: a lawyer). With DEBUG on drafts are served, so that the flow can be built.
SERVE_DRAFT_LEGAL_TEXTS = DEBUG

# --------------------------------------------------------------------------
# Content
# --------------------------------------------------------------------------

CONTENT_DIR = BASE_DIR / "data" / "content"
CONTENT_DAYS_DIR = CONTENT_DIR / "days"
CONTENT_CLIPS_DIR = CONTENT_DIR / "clips"
REWARDS_PATH = BASE_DIR / "data" / "rewards.toml"
#: Where the pictures of the rewards are (the same folder as STATICFILES_DIRS).
ART_DIR = BASE_DIR / "static"

#: Unverified content never reaches a child in production. With DEBUG on it is
#: loaded and shown, so that it can be reviewed.
SERVE_UNVERIFIED_CONTENT = DEBUG

# --------------------------------------------------------------------------
# Product constants - not configurable per environment
# --------------------------------------------------------------------------

#: The child stays logged in while the app is in use; the session expires after
#: this long without activity.
CHILD_SESSION_MAX_AGE = dt.timedelta(days=60)

#: Attempt limits, enforced in the database (apps.accounts.limits), not in the
#: cache. Per address: failed logins for one email, whether or not an account
#: with it exists. Per IP: failed logins from one address across all emails,
#: against one common password tried on many accounts.
LOGIN_MAX_ATTEMPTS = 5
LOGIN_WINDOW = dt.timedelta(minutes=15)
LOGIN_LOCKOUT = dt.timedelta(minutes=15)
IP_MAX_ATTEMPTS = 30
IP_WINDOW = dt.timedelta(hours=1)
IP_LOCKOUT = dt.timedelta(hours=1)

#: At most this many account emails (confirmation, password reset, "someone
#: tried to register") to one address per hour. Otherwise the forms become a
#: way to flood someone else's inbox.
EMAILS_PER_ADDRESS_PER_HOUR = 3

#: Records of attempts and sent emails are kept this long, then `cleanup`
#: removes them.
ATTEMPT_RECORD_MAX_AGE = dt.timedelta(hours=24)

#: The confirmation link in the registration email works this long, once.
EMAIL_VERIFICATION_MAX_AGE = dt.timedelta(hours=24)

#: An account whose email was never confirmed is deleted by `cleanup` after
#: this long, together with its consent records.
UNVERIFIED_ACCOUNT_MAX_AGE = dt.timedelta(days=7)

#: The parent stays logged in this long without activity; every request moves
#: the deadline (SESSION_SAVE_EVERY_REQUEST). The child's session is longer.
PARENT_SESSION_MAX_AGE = dt.timedelta(days=14)

#: Length of the code the child types after opening the personal link.
CHILD_ENTRY_CODE_LENGTH = 6

#: A parent may add up to this many children (slice 4b: several from the start).
MAX_CHILDREN_PER_PARENT = 3

#: Wrong codes for one child: this many in the window lock that child's link for
#: the lockout, counted from the failure that reached the limit. There is no
#: limit per IP for the child on purpose: a whole academy shares one wifi, and
#: without the 128-bit link there is nothing to guess (decisions.md, slice 4b).
CHILD_CODE_MAX_ATTEMPTS = 5
CHILD_CODE_WINDOW = dt.timedelta(minutes=15)
CHILD_CODE_LOCKOUT = dt.timedelta(minutes=15)

#: The child's cookie (signed, no server state) is reissued at most this often,
#: which is what moves the CHILD_SESSION_MAX_AGE deadline with activity.
CHILD_COOKIE_NAME = "slr_child"
CHILD_COOKIE_RENEW_AFTER = dt.timedelta(days=1)

#: Sensitive actions on a child (show the link, new code, new link, delete) need
#: the parent's password within this long - the login itself counts.
REAUTH_MAX_AGE = dt.timedelta(minutes=10)

#: An account in which neither the parent nor any child has been seen for this
#: long is deleted by `cleanup` - but only after the warnings below (slice 6).
INACTIVE_ACCOUNT_MAX_AGE = dt.timedelta(days=365)

#: Warnings by email, this long before the deletion. The last (shortest) one
#: must have gone out at least that long before anything is deleted: if
#: `cleanup` did not run or the mail did not go, the deletion waits.
INACTIVITY_WARNINGS_BEFORE = (dt.timedelta(days=30), dt.timedelta(days=7))

#: What is left of the consent after an account is deleted (accounts.ConsentProof:
#: a keyed hash of the email, versions, dates) is kept this long, then `cleanup`
#: removes it. 5 years = the general limitation period (ЗЗД, чл. 110); to be
#: confirmed by a lawyer (decisions.md, slice 6).
CONSENT_PROOF_MAX_AGE = dt.timedelta(days=5 * 365)

#: Words for the generated nicknames of children.
NICKNAMES_PATH = BASE_DIR / "data" / "nicknames.toml"

# --------------------------------------------------------------------------
# Django
# --------------------------------------------------------------------------

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "apps.accounts",
    "apps.content",
    "apps.progress",
    "apps.locker",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.locale.LocaleMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "apps.accounts.child_session.ChildMiddleware",
    "apps.accounts.activity.ActivityMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ]
        },
    }
]

AUTH_USER_MODEL = "accounts.User"

LOGIN_URL = "accounts:login"
LOGIN_REDIRECT_URL = "accounts:dashboard"
#: Where a child lands after the code and after signing out. A name, not an
#: import: accounts does not depend on the game (apps.progress) - only on this.
CHILD_HOME_URL = "progress:play"

# NIST SP 800-63B rev. 4: a password that is the only factor is at least 15
# characters. No composition rules, no forced rotation; spaces and Cyrillic are
# welcome, so a phrase of a few words is the intended shape.
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": 15},
    },
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

#: The password reset link works for one hour, once (the token includes the
#: password hash, which the reset changes).
PASSWORD_RESET_TIMEOUT = 60 * 60

SESSION_COOKIE_AGE = int(PARENT_SESSION_MAX_AGE.total_seconds())
SESSION_SAVE_EVERY_REQUEST = True

LANGUAGE_CODE = "bg"
LANGUAGES = [("bg", "Български"), ("en", "English")]
LOCALE_PATHS = [BASE_DIR / "locale"]
USE_I18N = True

STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"

# No uploads from children anywhere in the product, therefore no MEDIA_ROOT.

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Sender of every account email. Must be a real address of the operator before
# the pilot; the default only makes local work and CI possible.
DEFAULT_FROM_EMAIL = env.optional("EMAIL_FROM", "StarLockerRoom <no-reply@localhost>")

# Django 6.1 replaced EMAIL_BACKEND and the EMAIL_* settings with MAILERS.
# Locally email goes to the console (readable: config.mail); with DEBUG off it
# goes through SMTP, so
# that `check --deploy` is honest about it. The variables are read in both
# cases, so that what the code reads does not depend on DEBUG - only their
# values are empty locally.
_EMAIL_HOST = env.optional("EMAIL_HOST", "localhost")
_EMAIL_PORT = env.optional("EMAIL_PORT", "587")
_EMAIL_USER = env.optional("EMAIL_USER")
_EMAIL_PASSWORD = env.optional("EMAIL_PASSWORD")

MAILERS = {
    "default": (
        {"BACKEND": "config.mail.ReadableConsoleBackend"}
        if DEBUG
        else {
            "BACKEND": "django.core.mail.backends.smtp.EmailBackend",
            "OPTIONS": {
                "host": _EMAIL_HOST,
                "port": int(_EMAIL_PORT),
                "use_tls": True,
                "username": _EMAIL_USER,
                "password": _EMAIL_PASSWORD,
            },
        }
    )
}

# --------------------------------------------------------------------------
# Security
# --------------------------------------------------------------------------

#: What this module actually read from the environment, frozen once settings are
#: loaded. Tests compare this with .env.example; the live lists in config.env
#: keep growing as other code (and the tests themselves) read variables.
ENV_VARIABLES_READ = tuple(env.READ_VARIABLES)
ENV_VARIABLES_REQUIRED = tuple(env.REQUIRED_VARIABLES)

SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
X_FRAME_OPTIONS = "DENY"
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"

if not DEBUG:
    SECURE_SSL_REDIRECT = True
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = 31536000
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    SECURE_HSTS_PRELOAD = True
    CSRF_TRUSTED_ORIGINS = [f"https://{host}" for host in ALLOWED_HOSTS if host != "*"]
