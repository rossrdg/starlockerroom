"""Slice 4a, behaviours 12-23: login, logout, session, attempt limit."""

from __future__ import annotations

import datetime as dt
import os
import subprocess
import sys

import pytest
from django.conf import settings
from django.contrib.sessions.models import Session
from django.core import mail
from django.test import Client, RequestFactory
from django.urls import reverse

from apps.accounts import limits, services
from apps.accounts.login import Outcome, attempt_login
from apps.accounts.models import Attempt, User
from tests.conftest import GOOD_PASSWORD

pytestmark = pytest.mark.django_db

WRONG = "това не е паролата ми"


def login(
    client: Client, email: str = "parent@example.com", password: str = GOOD_PASSWORD, **extra
):
    return client.post(reverse("accounts:login"), {"email": email, "password": password}, **extra)


def logged_in(client: Client) -> bool:
    return "_auth_user_id" in client.session


# --- 12, 13: in, or one message for every failure --------------------------


def test_right_password_logs_in_and_opens_the_dashboard(client: Client, parent) -> None:
    response = login(client, email="  PARENT@Example.com ")
    assert response.status_code == 302
    assert response["Location"] == reverse("accounts:dashboard")
    assert logged_in(client)
    assert client.get(reverse("accounts:dashboard")).status_code == 200


@pytest.mark.parametrize(
    ("email", "password"), [("parent@example.com", WRONG), ("nobody@example.com", GOOD_PASSWORD)]
)
def test_wrong_password_and_unknown_email_get_the_same_message(
    client: Client, parent, email: str, password: str
) -> None:
    response = login(client, email=email, password=password)
    assert response.status_code == 200
    assert response.context["form"].non_field_errors() == ["Грешен имейл или парола."]
    assert not logged_in(client)


def test_an_account_switched_off_by_staff_cannot_log_in(client: Client, parent) -> None:
    parent.is_active = False
    parent.save()
    assert login(client).context["form"].non_field_errors() == ["Грешен имейл или парола."]
    assert not logged_in(client)


def test_a_safe_next_is_followed_and_a_foreign_one_is_not(client: Client, parent) -> None:
    response = client.post(
        reverse("accounts:login") + "?next=/password/change/",
        {"email": "parent@example.com", "password": GOOD_PASSWORD},
    )
    assert response["Location"] == "/password/change/"
    client.post(reverse("accounts:logout"))
    response = client.post(
        reverse("accounts:login") + "?next=https://evil.example/",
        {"email": "parent@example.com", "password": GOOD_PASSWORD},
    )
    assert response["Location"] == reverse("accounts:dashboard")


def test_a_logged_in_parent_is_sent_on_from_the_login_page(client: Client, parent) -> None:
    client.force_login(parent)
    assert client.get(reverse("accounts:login"))["Location"] == reverse("accounts:dashboard")


def test_home_leads_to_login_or_dashboard(client: Client, parent) -> None:
    assert client.get("/")["Location"] == reverse("accounts:login")
    client.force_login(parent)
    assert client.get("/")["Location"] == reverse("accounts:dashboard")


# --- 14: logout -------------------------------------------------------------


def test_logout_works_only_with_post(client: Client, parent) -> None:
    client.force_login(parent)
    assert client.get(reverse("accounts:logout")).status_code == 405
    assert logged_in(client)
    assert client.post(reverse("accounts:logout"))["Location"] == reverse("accounts:login")
    assert not logged_in(client)
    response = client.get(reverse("accounts:dashboard"))
    assert response.status_code == 302
    assert response["Location"].startswith(reverse("accounts:login"))


# --- 15, 16: the session ----------------------------------------------------


def test_the_parent_session_lasts_14_days_and_moves_with_activity(client: Client, parent) -> None:
    assert settings.SESSION_COOKIE_AGE == 14 * 24 * 60 * 60
    assert settings.SESSION_SAVE_EVERY_REQUEST
    login(client)
    assert client.session.get_expiry_age() == 14 * 24 * 60 * 60


def test_after_14_days_without_activity_the_parent_is_out(client: Client, parent) -> None:
    login(client)
    # The session store keeps its own time; age the stored session directly.
    Session.objects.update(expire_date=dt.datetime(2000, 1, 1, tzinfo=dt.UTC))
    response = client.get(reverse("accounts:dashboard"))
    assert response.status_code == 302
    assert response["Location"].startswith(reverse("accounts:login"))


def test_session_cookie_is_https_only_and_hidden_from_javascript_in_production() -> None:
    """Settings are fixed at import, so ask a fresh process started with DEBUG off."""
    code = (
        "import django; django.setup(); from django.conf import settings as s; "
        "print(s.SESSION_COOKIE_SECURE, s.SESSION_COOKIE_HTTPONLY, s.CSRF_COOKIE_SECURE)"
    )
    environment = {
        **os.environ,
        "DJANGO_DEBUG": "false",
        "DJANGO_SETTINGS_MODULE": "config.settings",
    }
    result = subprocess.run(
        [sys.executable, "-c", code], env=environment, capture_output=True, text=True, check=True
    )
    assert result.stdout.split() == ["True", "True", "True"]


# --- 17: staff log in with email, through the same limit ---------------------


def test_admin_login_goes_through_the_parent_login(client: Client, django_user_model) -> None:
    django_user_model.objects.create_superuser("owner@example.com", GOOD_PASSWORD)
    response = client.get("/admin/")
    assert response.status_code == 302
    response = client.get(response["Location"])
    assert response.status_code == 302
    assert response["Location"].startswith(reverse("accounts:login"))
    response = client.post(
        response["Location"], {"email": "owner@example.com", "password": GOOD_PASSWORD}
    )
    assert response["Location"] == "/admin/"
    assert client.get("/admin/").status_code == 200


# --- 18-20: the limit per email ----------------------------------------------


def fail(client: Client, times: int, email: str = "parent@example.com", **extra) -> None:
    for _ in range(times):
        login(client, email=email, password=WRONG, **extra)


def test_five_failures_lock_the_email_for_15_minutes(client: Client, parent, clock) -> None:
    fail(client, 5)
    response = login(client)  # the right password does not help now
    assert not logged_in(client)
    assert response.context["form"].non_field_errors() == [
        "Твърде много опити. Опитайте пак след 15 мин."
    ]
    clock.advance(minutes=3, seconds=30)
    assert "след 12 мин" in login(client).content.decode()
    clock.advance(minutes=11, seconds=30)
    assert login(client).status_code == 302
    assert logged_in(client)


def test_four_failures_do_not_lock(client: Client, parent) -> None:
    fail(client, 4)
    assert login(client).status_code == 302


def test_failures_spread_over_more_than_15_minutes_do_not_lock(
    client: Client, parent, clock
) -> None:
    for _ in range(5):
        fail(client, 1)
        clock.advance(minutes=4)
    assert login(client).status_code == 302


def test_the_lock_applies_to_an_unknown_email_with_the_same_message(client: Client) -> None:
    fail(client, 5, email="nobody@example.com")
    response = login(client, email="nobody@example.com")
    assert "Твърде много опити" in response.content.decode()


def test_a_successful_login_resets_the_count(client: Client, parent) -> None:
    fail(client, 4)
    login(client)
    client.post(reverse("accounts:logout"))
    fail(client, 4)
    assert login(client).status_code == 302


def test_attempts_during_a_lock_are_not_recorded(client: Client, parent) -> None:
    fail(client, 5)
    before = Attempt.objects.count()
    fail(client, 3)
    assert Attempt.objects.count() == before


# --- 21, 22: the limit per IP --------------------------------------------------


def test_thirty_failures_from_one_ip_across_emails_stop_that_ip_for_an_hour(
    client: Client, parent, clock
) -> None:
    for number in range(30):
        fail(client, 1, email=f"someone{number}@example.com", REMOTE_ADDR="203.0.113.7")
    response = login(client, REMOTE_ADDR="203.0.113.7")
    assert "след 60 мин" in response.content.decode()
    assert login(client, REMOTE_ADDR="198.51.100.1").status_code == 302  # another address
    client.post(reverse("accounts:logout"))
    clock.advance(hours=1)
    assert login(client, REMOTE_ADDR="203.0.113.7").status_code == 302


def test_no_ip_address_or_email_is_stored_in_clear(client: Client, parent) -> None:
    fail(client, 2, REMOTE_ADDR="203.0.113.7")
    keys = list(Attempt.objects.values_list("key", flat=True))
    assert keys
    assert all(len(key) == 64 and "203.0.113.7" not in key and "@" not in key for key in keys)
    assert limits.ip_key("203.0.113.7") in keys
    assert limits.email_key("PARENT@example.com") in keys


@pytest.mark.parametrize(
    ("header", "meta", "expected"),
    [
        ("", {"REMOTE_ADDR": "203.0.113.7"}, "203.0.113.7"),
        ("", {"REMOTE_ADDR": "203.0.113.7", "HTTP_X_FORWARDED_FOR": "1.2.3.4"}, "203.0.113.7"),
        (
            "HTTP_X_FORWARDED_FOR",
            {"REMOTE_ADDR": "10.0.0.1", "HTTP_X_FORWARDED_FOR": "1.2.3.4, 198.51.100.9"},
            "198.51.100.9",
        ),
        ("HTTP_X_FORWARDED_FOR", {"REMOTE_ADDR": "10.0.0.1"}, "10.0.0.1"),
        ("", {"REMOTE_ADDR": "not an address"}, "unknown"),
        ("", {}, "unknown"),
    ],
)
def test_client_ip(settings, header: str, meta: dict[str, str], expected: str) -> None:
    settings.CLIENT_IP_HEADER = header
    request = RequestFactory().get("/")
    request.META.pop("REMOTE_ADDR", None)
    request.META.update(meta)
    assert limits.client_ip(request) == expected


# --- 23: at most three emails per address per hour ---------------------------


def test_a_fourth_email_in_an_hour_is_not_sent_but_the_screen_is_the_same(
    client: Client, parent, clock
) -> None:
    for _ in range(4):
        response = client.post(reverse("accounts:forgot"), {"email": "parent@example.com"})
        assert response["Location"] == reverse("accounts:forgot-sent")
    assert len(mail.outbox) == 3
    clock.advance(hours=1)
    client.post(reverse("accounts:forgot"), {"email": "parent@example.com"})
    assert len(mail.outbox) == 4


@pytest.mark.usefixtures("open_registration")
def test_the_email_limit_is_shared_by_all_account_emails(client: Client, parent) -> None:
    client.post(reverse("accounts:forgot"), {"email": "parent@example.com"})
    for _ in range(3):
        client.post(
            reverse("accounts:register"),
            {
                "email": "parent@example.com",
                "password1": GOOD_PASSWORD,
                "password2": GOOD_PASSWORD,
                "age_confirmed": "on",
                "consent": "on",
            },
        )
    assert len(mail.outbox) == 3


# --- the login service directly, for full branch coverage ----------------------


def test_attempt_login_outcomes(rf: RequestFactory, parent, clock) -> None:
    def attempt(email: str, password: str) -> Outcome:
        request = rf.post("/login/")
        request.session = Client().session
        return attempt_login(request, email, password, clock.now()).outcome

    assert attempt("parent@example.com", WRONG) is Outcome.INVALID
    assert attempt("nobody@example.com", WRONG) is Outcome.INVALID
    User.objects.create_user("new@example.com", GOOD_PASSWORD)
    assert services.find_user("NEW@example.com") is not None
    assert attempt("new@example.com", GOOD_PASSWORD) is Outcome.UNVERIFIED
    assert attempt("parent@example.com", GOOD_PASSWORD) is Outcome.SUCCESS


def test_locked_until_ignores_an_expired_lock_and_a_thin_window(clock) -> None:
    rule = limits.email_rule()
    key = limits.email_key("x@example.com")
    assert limits.locked_until(rule, key, clock.now()) is None
    for _ in range(5):
        limits.record(rule, key, clock.now())
    assert limits.locked_until(rule, key, clock.now()) == clock.now() + rule.lockout
    clock.advance(minutes=15)
    assert limits.locked_until(rule, key, clock.now()) is None
