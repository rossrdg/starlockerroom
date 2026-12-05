"""Slice 4a, behaviours 1-11: registration, consent and email confirmation."""

from __future__ import annotations

import re

import pytest
from django.conf import settings
from django.core import mail
from django.test import Client
from django.urls import reverse

from apps.accounts import legal, tokens
from apps.accounts.models import ConsentRecord, User
from tests.conftest import GOOD_PASSWORD

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("open_registration", "clock")]


def form(**overrides: object) -> dict[str, object]:
    data: dict[str, object] = {
        "email": "Ivan@Mail.BG",
        "password1": GOOD_PASSWORD,
        "password2": GOOD_PASSWORD,
        "age_confirmed": "on",
        "consent": "on",
    }
    data.update(overrides)
    return {key: value for key, value in data.items() if value is not None}


def register(client: Client, **overrides: object):
    return client.post(reverse("accounts:register"), form(**overrides))


def link_from(message: mail.EmailMessage) -> str:
    match = re.search(r"https?://\S+", message.body)
    assert match, message.body
    return match.group(0).removeprefix("http://testserver")


# --- 1: an inactive account and a confirmation email -----------------------


def test_registration_creates_an_inactive_account_and_sends_a_link(client: Client) -> None:
    response = register(client)
    assert response.status_code == 302
    assert response["Location"] == reverse("accounts:register-sent")
    user = User.objects.get()
    assert user.email == "ivan@mail.bg"
    assert not user.is_active
    assert not user.is_verified
    assert user.check_password(GOOD_PASSWORD)
    [message] = mail.outbox
    assert message.to == ["ivan@mail.bg"]
    assert "/verify/" in message.body


# --- 2: both checkboxes are required ---------------------------------------


@pytest.mark.parametrize("missing", ["age_confirmed", "consent"])
def test_without_a_checkbox_nothing_is_created(client: Client, missing: str) -> None:
    response = register(client, **{missing: None})
    assert response.status_code == 200
    assert "Без тази отметка" in response.content.decode()
    assert not User.objects.exists()
    assert not ConsentRecord.objects.exists()
    assert mail.outbox == []


# --- 3: password rules -----------------------------------------------------


@pytest.mark.parametrize(
    "password",
    [
        "кратка фраза",  # under 15
        "1q2w3e4r5t6y7u8i9o0p",  # on the common-passwords list
        "123456789012345678",  # only digits
        "ivan@mail.bg1",  # like the email (and short)
        "ivan@mail.bg.ivan",  # like the email
    ],
)
def test_weak_passwords_are_refused_with_a_reason(client: Client, password: str) -> None:
    response = register(client, password1=password, password2=password)
    assert response.status_code == 200
    assert response.context["form"].errors["password1"]
    assert not User.objects.exists()


@pytest.mark.parametrize(
    "password",
    [GOOD_PASSWORD, "много дълга фраза " * 5],  # the second one is 90 characters
)
def test_long_phrases_with_spaces_and_cyrillic_are_accepted(client: Client, password: str) -> None:
    assert register(client, password1=password, password2=password).status_code == 302
    assert User.objects.get().check_password(password)


# --- 4: the two passwords must match ---------------------------------------


def test_different_passwords_are_refused(client: Client) -> None:
    response = register(client, password2=GOOD_PASSWORD + "!")
    assert "не съвпадат" in response.content.decode()
    assert not User.objects.exists()


# --- 5: one address, one account, and nothing is revealed ------------------


def test_registering_a_taken_address_looks_the_same_and_warns_the_owner(client: Client) -> None:
    register(client)
    mail.outbox.clear()
    response = register(client, email="IVAN@mail.bg")
    assert response.status_code == 302
    assert response["Location"] == reverse("accounts:register-sent")
    assert User.objects.count() == 1
    [message] = mail.outbox
    assert message.to == ["ivan@mail.bg"]
    assert "вече имате" in message.body
    assert "/verify/" not in message.body


# --- 6: the consent proof --------------------------------------------------


def test_two_consent_records_with_version_hash_time_and_email(client: Client, clock) -> None:
    register(client)
    texts = legal.texts()
    records = {record.kind: record for record in ConsentRecord.objects.all()}
    assert set(records) == {"age_10_14", "data_processing"}
    age = records["age_10_14"]
    assert age.consent_version == texts.consent.version
    assert age.consent_sha256 == legal.text_hash(texts.consent.age_label)
    assert records["data_processing"].consent_sha256 == legal.text_hash(
        texts.consent.processing_label
    )
    assert age.policy_version == texts.policy.version
    assert age.policy_sha256 == texts.policy.sha256
    assert age.email == "ivan@mail.bg"
    assert age.accepted_at == clock.now()


def test_consent_records_are_read_only_in_the_admin(django_user_model, client: Client) -> None:
    register(client)
    staff = django_user_model.objects.create_superuser("owner@example.com", GOOD_PASSWORD)
    client.force_login(staff)
    record = ConsentRecord.objects.first()
    change_url = reverse("admin:accounts_consentrecord_change", args=[record.pk])
    page = client.get(change_url)
    assert page.status_code == 200
    assert 'name="consent_version"' not in page.content.decode()
    assert client.post(change_url, {"consent_version": "9"}).status_code == 403
    assert client.get(reverse("admin:accounts_consentrecord_add")).status_code == 403
    delete_url = reverse("admin:accounts_consentrecord_delete", args=[record.pk])
    assert client.post(delete_url, {"post": "yes"}).status_code == 403
    assert ConsentRecord.objects.filter(
        pk=record.pk, consent_version=legal.texts().consent.version
    ).exists()


# --- 7: drafts never reach a real parent -----------------------------------


def test_registration_is_closed_while_the_texts_are_drafts_in_production(
    client: Client, settings
) -> None:
    settings.SERVE_DRAFT_LEGAL_TEXTS = False
    assert not legal.texts().approved
    page = client.get(reverse("accounts:register"))
    assert page.status_code == 503
    assert register(client).status_code == 503
    assert not User.objects.exists()


def test_approved_texts_open_registration_in_production(settings, tmp_path) -> None:
    for name in ("consent.toml", "privacy-policy.toml"):
        text = (settings.LEGAL_DIR / name).read_text(encoding="utf-8")
        (tmp_path / name).write_text(
            text.replace('status = "draft"', 'status = "approved"'), encoding="utf-8"
        )
    settings.SERVE_DRAFT_LEGAL_TEXTS = False
    settings.LEGAL_DIR = tmp_path
    assert legal.registration_open()


def test_the_repository_texts_are_drafts() -> None:
    """Only the owner, after a lawyer, writes "approved" (behaviour 33)."""
    texts = legal.load(settings.LEGAL_DIR)
    assert texts.policy.status == "draft"
    assert texts.consent.status == "draft"


# --- 8, 9: the confirmation link -------------------------------------------


def test_the_link_confirms_and_leads_to_login(client: Client, clock) -> None:
    register(client)
    response = client.get(link_from(mail.outbox[0]))
    assert response.status_code == 302
    assert response["Location"] == reverse("accounts:login")
    user = User.objects.get()
    assert user.is_active
    assert user.email_verified_at == clock.now()


def test_a_used_link_does_not_work_again(client: Client) -> None:
    register(client)
    link = link_from(mail.outbox[0])
    client.get(link)
    assert client.get(link).status_code == 400


def test_a_link_older_than_24_hours_does_not_work(client: Client, clock) -> None:
    register(client)
    link = link_from(mail.outbox[0])
    clock.advance(hours=24, seconds=1)
    response = client.get(link)
    assert response.status_code == 400
    assert "Влезте с имейла и паролата си" in response.content.decode()
    assert not User.objects.get().is_verified


def test_a_link_just_under_24_hours_works(client: Client, clock) -> None:
    register(client)
    clock.advance(hours=23, minutes=59)
    assert client.get(link_from(mail.outbox[0])).status_code == 302


@pytest.mark.parametrize("damage", [lambda t: t[:-2] + "xx", lambda t: "x" + t, lambda t: "junk"])
def test_a_damaged_or_forged_link_does_not_work(client: Client, damage) -> None:
    register(client)
    token = tokens.make_verification_token(User.objects.get())
    assert client.get(reverse("accounts:verify", args=[damage(token)])).status_code == 400
    assert not User.objects.get().is_verified


# --- 10, 11: logging in before confirming ----------------------------------


def test_right_password_on_an_unconfirmed_account_sends_a_new_link(client: Client) -> None:
    register(client)
    mail.outbox.clear()
    response = client.post(
        reverse("accounts:login"), {"email": "ivan@mail.bg", "password": GOOD_PASSWORD}
    )
    assert response.status_code == 200
    assert "още не е потвърден" in response.content.decode()
    assert "_auth_user_id" not in client.session
    [message] = mail.outbox
    assert "/verify/" in message.body


def test_wrong_password_on_an_unconfirmed_account_says_only_wrong(client: Client) -> None:
    register(client)
    mail.outbox.clear()
    response = client.post(
        reverse("accounts:login"), {"email": "ivan@mail.bg", "password": "грешна парола за вход"}
    )
    content = response.content.decode()
    assert "Грешен имейл или парола" in content
    assert "потвърден" not in content
    assert mail.outbox == []


def test_the_privacy_policy_page_shows_the_draft(client: Client) -> None:
    page = client.get(reverse("accounts:privacy"))
    assert page.status_code == 200
    assert "чернова" in page.content.decode()


# --- the link carries no address (fix after 4a) -------------------------------


def test_the_link_does_not_carry_the_email_in_readable_form(client: Client) -> None:
    import base64
    import zlib

    register(client)
    token = link_from(mail.outbox[0]).split("/")[2]
    payload = token.split(":")[0]
    compressed = payload.startswith(".")
    raw = base64.urlsafe_b64decode(payload.lstrip(".") + "=" * (-len(payload) % 4))
    text = (zlib.decompress(raw) if compressed else raw).decode()
    assert "ivan" not in text
    assert "mail.bg" not in text


def test_the_link_stops_working_if_the_email_changes(client: Client) -> None:
    register(client)
    link = link_from(mail.outbox[0])
    User.objects.update(email="other@mail.bg")
    assert client.get(link).status_code == 400


# --- Slice 4b, behaviour 43: one pair of checkboxes for all the children -------


def test_the_consent_texts_speak_of_all_the_children_in_version_2(
    client: Client, open_registration
) -> None:
    texts = legal.texts()
    assert texts.consent.version == "2"
    assert "децата, които добавям" in texts.consent.age_label
    assert "всяко от тях" in texts.consent.age_label
    assert "тези деца" in texts.consent.processing_label
    page = client.get(reverse("accounts:register")).content.decode()
    assert "децата, които добавям" in page
