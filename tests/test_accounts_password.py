"""Slice 4a, behaviours 24-30: forgotten password, changing it, cleanup."""

from __future__ import annotations

import re

import pytest
from django.core import mail
from django.core.management import call_command
from django.test import Client
from django.urls import reverse

from apps.accounts import limits
from apps.accounts.models import Attempt, ConsentRecord, User
from tests.conftest import GOOD_PASSWORD

pytestmark = pytest.mark.django_db

NEW_PASSWORD = "синя врата към двора на школата"


def reset_link(client: Client, email: str = "parent@example.com") -> str:
    client.post(reverse("accounts:forgot"), {"email": email})
    match = re.search(r"http://testserver(\S+)", mail.outbox[-1].body)
    assert match, mail.outbox[-1].body
    return match.group(1)


def set_password(client: Client, link: str, password: str = NEW_PASSWORD):
    return client.post(link, {"new_password1": password, "new_password2": password})


# --- 24: the same answer either way ------------------------------------------


def test_forgot_password_answers_the_same_for_any_address(client: Client, parent) -> None:
    known = client.post(reverse("accounts:forgot"), {"email": "parent@example.com"})
    unknown = client.post(reverse("accounts:forgot"), {"email": "nobody@example.com"})
    assert known.status_code == unknown.status_code == 302
    assert known["Location"] == unknown["Location"] == reverse("accounts:forgot-sent")
    assert [message.to for message in mail.outbox] == [["parent@example.com"]]


# --- 25: one hour, once ---------------------------------------------------


def test_the_reset_link_works_once(client: Client, parent) -> None:
    link = reset_link(client)
    assert client.get(link).status_code == 200
    assert set_password(client, link)["Location"] == reverse("accounts:login")
    assert client.get(link).status_code == 400


def test_the_reset_link_dies_after_an_hour(client: Client, parent, clock) -> None:
    link = reset_link(client)
    clock.advance(minutes=61)
    assert client.get(link).status_code == 400
    assert set_password(client, link).status_code == 400
    parent.refresh_from_db()
    assert parent.check_password(GOOD_PASSWORD)


@pytest.mark.parametrize("uid", ["MTIzNDU2", "not-base64!", ""])
def test_a_broken_reset_link_does_not_work(client: Client, parent, uid: str) -> None:
    link = reset_link(client)
    _, _, _, _, token, _ = link.split("/")
    url = f"/password/reset/{uid or 'x'}/{token}/"
    assert client.get(url).status_code == 400


# --- 26: after the reset ------------------------------------------------------


def test_after_a_reset_the_other_devices_are_out_and_an_email_is_sent(
    client: Client, parent
) -> None:
    phone = Client()
    phone.force_login(parent)
    assert phone.get(reverse("accounts:dashboard")).status_code == 200

    set_password(client, reset_link(client))
    assert phone.get(reverse("accounts:dashboard")).status_code == 302
    assert "сменена" in mail.outbox[-1].body
    assert not client.session.get("_auth_user_id")  # no automatic login

    assert (
        client.post(
            reverse("accounts:login"), {"email": "parent@example.com", "password": NEW_PASSWORD}
        ).status_code
        == 302
    )


# --- 27: a link from the inbox proves the address ------------------------------


def test_a_reset_confirms_an_unconfirmed_account(client: Client, clock) -> None:
    user = User.objects.create_user("new@example.com", GOOD_PASSWORD)
    set_password(client, reset_link(client, "new@example.com"))
    user.refresh_from_db()
    assert user.is_verified
    assert user.is_active
    assert user.email_verified_at == clock.now()


# --- 28: the same password rules ---------------------------------------------


def test_the_new_password_follows_the_same_rules(client: Client, parent) -> None:
    link = reset_link(client)
    response = set_password(client, link, "кратка")
    assert response.status_code == 200
    assert response.context["form"].errors
    parent.refresh_from_db()
    assert parent.check_password(GOOD_PASSWORD)


# --- 29: changing the password from inside -------------------------------------


def test_change_needs_the_old_password(client: Client, parent) -> None:
    client.force_login(parent)
    response = client.post(
        reverse("accounts:change-password"),
        {
            "old_password": "грешна стара парола",
            "new_password1": NEW_PASSWORD,
            "new_password2": NEW_PASSWORD,
        },
    )
    assert response.status_code == 200
    parent.refresh_from_db()
    assert parent.check_password(GOOD_PASSWORD)


def test_change_keeps_this_device_logs_out_the_others_and_emails(client: Client, parent) -> None:
    client.force_login(parent)
    phone = Client()
    phone.force_login(parent)
    response = client.post(
        reverse("accounts:change-password"),
        {
            "old_password": GOOD_PASSWORD,
            "new_password1": NEW_PASSWORD,
            "new_password2": NEW_PASSWORD,
        },
    )
    assert response["Location"] == reverse("accounts:dashboard")
    assert client.get(reverse("accounts:dashboard")).status_code == 200
    assert phone.get(reverse("accounts:dashboard")).status_code == 302
    [message] = mail.outbox
    assert "сменена" in message.body


def test_change_password_needs_login(client: Client) -> None:
    response = client.get(reverse("accounts:change-password"))
    assert response["Location"].startswith(reverse("accounts:login"))


# --- 30: cleanup ---------------------------------------------------------------


def test_cleanup_removes_old_unconfirmed_accounts_and_old_attempts(
    client: Client, clock, parent
) -> None:
    old = User.objects.create_user("old@example.com", GOOD_PASSWORD, date_joined=clock.now())
    ConsentRecord.objects.create(
        user=old, kind="age_10_14", consent_version="1", consent_sha256="x" * 64,
        policy_version="1", policy_sha256="y" * 64, email=old.email,
    )  # fmt: skip
    limits.record(limits.email_rule(), "a" * 64, clock.now())
    clock.advance(days=6, hours=23)
    fresh = User.objects.create_user("fresh@example.com", GOOD_PASSWORD, date_joined=clock.now())
    limits.record(limits.email_rule(), "b" * 64, clock.now())
    staff = User.objects.create_user("staff@example.com", GOOD_PASSWORD, is_staff=True)
    staff.date_joined = clock.now().replace(year=2020)
    staff.save()

    clock.advance(hours=2)  # `old` is now 7 days and 1 hour old
    call_command("cleanup")

    assert set(User.objects.values_list("email", flat=True)) == {
        "parent@example.com",
        "fresh@example.com",
        "staff@example.com",
    }
    assert not ConsentRecord.objects.filter(email="old@example.com").exists()
    assert list(Attempt.objects.values_list("key", flat=True)) == ["b" * 64]
    assert fresh.pk
