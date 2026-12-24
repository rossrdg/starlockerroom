"""Slice 4b, behaviours 11-30: the child gets in and stays in."""

from __future__ import annotations

import datetime as dt
import hashlib
import os
import subprocess
import sys

import pytest
from django.conf import settings
from django.core import signing
from django.test import Client, RequestFactory
from django.urls import reverse

from apps.accounts import child_login, child_session, limits, services
from apps.accounts.limits import Outcome
from apps.accounts.models import Attempt, Child
from tests.conftest import GOOD_PASSWORD

pytestmark = pytest.mark.django_db

COOKIE = "slr_child"


def entry_url(child: Child) -> str:
    return reverse("accounts:child-enter", args=[child.link_token])


def enter(client: Client, child: Child, code: str, **extra):
    return client.post(entry_url(child), {"code": code}, **extra)


def wrong(code: str) -> str:
    return f"{(int(code) + 1) % 1_000_000:06d}"


def child_in(client: Client) -> bool:
    page = client.get(reverse("progress:play"))
    return "child" in page.context


def errors(response) -> list[str]:
    return response.context["form"].non_field_errors()


# --- 11, 12: the right code ---------------------------------------------------


def test_link_and_right_code_let_the_child_in(child_and_code) -> None:
    child, code = child_and_code
    kid = Client()
    form = kid.get(entry_url(child))
    assert form.status_code == 200
    response = enter(kid, child, code)
    assert response["Location"] == reverse("progress:play")
    page = kid.get(reverse("progress:play"))
    assert f"<h1>{child.nickname}</h1>" in page.content.decode()  # the card, behaviour 130


@pytest.mark.parametrize("shape", ["{a} {b}", "{a}{b}", "  {a} {b} "])
def test_the_code_is_accepted_with_or_without_a_space(child_and_code, shape: str) -> None:
    child, code = child_and_code
    assert enter(Client(), child, shape.format(a=code[:3], b=code[3:])).status_code == 302


def test_a_leading_zero_is_not_lost(parent, monkeypatch) -> None:
    monkeypatch.setattr(services, "new_code", lambda: "004213")
    child, code = services.create_child(parent)
    assert services.format_code(code) == "004 213"
    assert enter(Client(), child, "004 213").status_code == 302
    assert enter(Client(), child, "4213").status_code == 200


# --- 13-18: wrong codes and the limit -----------------------------------------


def test_a_wrong_code_says_so_and_stays_on_the_screen(child_and_code) -> None:
    child, code = child_and_code
    kid = Client()
    response = enter(kid, child, wrong(code))
    assert response.status_code == 200
    assert errors(response) == ["Кодът не е верен. Опитай пак."]
    assert COOKIE not in response.cookies
    assert not child_in(kid)


@pytest.mark.parametrize("junk", ["12345", "1234567", "abcdef", "١٢٣٤٥٦", ""])
def test_malformed_codes_are_wrong_codes(child_and_code, junk: str) -> None:
    child, _ = child_and_code
    response = enter(Client(), child, junk)
    assert response.status_code == 200
    assert not response.cookies.get(COOKIE)


def test_the_fifth_wrong_code_locks_for_15_minutes(child_and_code, clock) -> None:
    child, code = child_and_code
    kid = Client()
    for _ in range(4):
        assert errors(enter(kid, child, wrong(code))) == ["Кодът не е верен. Опитай пак."]
    locked = ["Много опити. Почакай 15 минути или помоли родителя си за нов код."]
    assert errors(enter(kid, child, wrong(code))) == locked
    assert errors(enter(kid, child, code)) == locked  # the right code does not help now
    assert not child_in(kid)
    clock.advance(minutes=14, seconds=59)
    assert enter(kid, child, code).status_code == 200


def test_after_15_minutes_the_child_may_try_again(child_and_code, clock) -> None:
    child, code = child_and_code
    kid = Client()
    for _ in range(5):
        enter(kid, child, wrong(code))
    clock.advance(minutes=15)
    assert enter(kid, child, code).status_code == 302


def test_the_right_code_resets_the_count(child_and_code) -> None:
    child, code = child_and_code
    for _ in range(4):
        enter(Client(), child, wrong(code))
    assert enter(Client(), child, code).status_code == 302
    kid = Client()
    for _ in range(4):
        enter(kid, child, wrong(code))
    assert enter(kid, child, code).status_code == 302


def test_wrong_codes_during_a_lock_are_not_recorded(child_and_code) -> None:
    child, code = child_and_code
    for _ in range(8):
        enter(Client(), child, wrong(code))
    assert Attempt.objects.filter(kind=Attempt.Kind.CHILD_CODE).count() == 5


def test_a_locked_child_does_not_lock_a_sibling(parent, child_and_code) -> None:
    child, code = child_and_code
    sibling, sibling_code = services.create_child(parent)
    for _ in range(5):
        enter(Client(), child, wrong(code))
    assert enter(Client(), sibling, sibling_code).status_code == 302


def test_many_wrong_codes_from_one_wifi_lock_neither_the_ip_nor_the_parents(
    make_parent, parent
) -> None:
    """The academy: forty failures from one address, across many children."""
    academy = {"REMOTE_ADDR": "203.0.113.7"}
    children = []
    for number in range(10):
        children.extend(
            services.create_child(make_parent(f"p{number}@example.com")) for _ in range(1)
        )
    for child, code in children:
        for _ in range(4):
            enter(Client(), child, wrong(code), **academy)
    assert Attempt.objects.filter(kind=Attempt.Kind.CHILD_CODE).count() == 40
    assert not Attempt.objects.filter(kind=Attempt.Kind.LOGIN_IP).exists()
    child, code = children[0]
    assert enter(Client(), child, code, **academy).status_code == 302
    response = Client().post(
        reverse("accounts:login"),
        {"email": "parent@example.com", "password": GOOD_PASSWORD},
        **academy,
    )
    assert response.status_code == 302


# --- 19, 20: unknown links, already in -----------------------------------------


@pytest.mark.parametrize("method", ["get", "post"])
def test_an_unknown_link_is_a_friendly_404_and_records_nothing(method: str) -> None:
    response = getattr(Client(), method)(
        reverse("accounts:child-enter", args=["no-such-link-0123456789"]), {"code": "123456"}
    )
    assert response.status_code == 404
    assert "Този линк не работи. Помоли родителя си за нов." in response.content.decode()
    assert not Attempt.objects.exists()


def test_the_link_of_a_child_whose_parent_was_switched_off_does_not_work(
    parent, child_and_code
) -> None:
    child, code = child_and_code
    parent.is_active = False
    parent.save()
    assert enter(Client(), child, code).status_code == 404


def test_a_child_already_in_goes_straight_to_the_game(child_and_code) -> None:
    child, code = child_and_code
    kid = Client()
    enter(kid, child, code)
    response = kid.get(entry_url(child))
    assert response["Location"] == reverse("progress:play")


def test_a_sibling_on_the_same_device_still_needs_a_code(parent, child_and_code) -> None:
    child, code = child_and_code
    sibling, sibling_code = services.create_child(parent)
    device = Client()
    enter(device, child, code)
    assert device.get(entry_url(sibling)).status_code == 200
    enter(device, sibling, sibling_code)
    assert device.get(reverse("progress:play")).context["child"] == sibling


# --- 21, 22: the form and what is stored ----------------------------------------


def test_the_code_goes_only_by_post_with_csrf_and_is_not_remembered(child_and_code) -> None:
    child, code = child_and_code
    strict = Client(enforce_csrf_checks=True)
    assert strict.post(entry_url(child), {"code": code}).status_code == 403
    assert Client().put(entry_url(child)).status_code == 405
    form = Client().get(entry_url(child)).content.decode()
    assert 'autocomplete="off"' in form
    assert 'inputmode="numeric"' in form
    assert code not in form


def test_a_wrong_code_stores_only_a_keyed_hash_of_the_child_and_the_time(
    child_and_code,
) -> None:
    child, code = child_and_code
    enter(Client(), child, wrong(code))
    attempt = Attempt.objects.get()
    assert attempt.kind == Attempt.Kind.CHILD_CODE
    assert attempt.key == limits.child_key(child.pk)
    # Keyed: without SECRET_KEY the hash does not lead back to the child.
    assert attempt.key != hashlib.sha256(f"child:{child.pk}".encode()).hexdigest()
    assert {field.name for field in Attempt._meta.concrete_fields} == {
        "id",
        "kind",
        "key",
        "created_at",
    }


# --- 23-30: staying in ---------------------------------------------------------


def test_the_childs_cookie_is_its_own_and_hidden_from_javascript(child_and_code) -> None:
    child, code = child_and_code
    cookie = enter(Client(), child, code).cookies[COOKIE]
    assert cookie["httponly"] is True
    assert cookie["samesite"] == "Lax"
    assert cookie["path"] == "/"
    assert int(cookie["max-age"]) == 60 * 24 * 60 * 60
    assert settings.CHILD_COOKIE_NAME != settings.SESSION_COOKIE_NAME


def test_the_childs_cookie_is_https_only_in_production() -> None:
    """With DEBUG off SESSION_COOKIE_SECURE is on, and the child's cookie follows it."""
    code = (
        "import django; django.setup(); from django.conf import settings as s; "
        "print(s.SESSION_COOKIE_SECURE)"
    )
    environment = {
        **os.environ,
        "DJANGO_DEBUG": "false",
        "DJANGO_SETTINGS_MODULE": "config.settings",
    }
    result = subprocess.run(
        [sys.executable, "-c", code], env=environment, capture_output=True, text=True, check=True
    )
    assert result.stdout.split() == ["True"]


def test_secure_flag_on_the_childs_cookie(child_and_code, settings) -> None:
    settings.SESSION_COOKIE_SECURE = True
    child, code = child_and_code
    assert enter(Client(), child, code).cookies[COOKIE]["secure"] is True


def test_a_child_who_plays_every_day_is_still_in_after_90_days(child_and_code, clock) -> None:
    child, code = child_and_code
    kid = Client()
    enter(kid, child, code)
    for _ in range(90):
        clock.advance(days=1)
        assert child_in(kid)


def test_60_days_away_signs_the_child_out_59_does_not(child_and_code, clock) -> None:
    child, code = child_and_code
    kid = Client()
    enter(kid, child, code)
    clock.advance(days=59, hours=23)
    assert child_in(kid)
    away = Client()
    enter(away, child, code)
    # In real time, not on the wall clock: summer time starts inside these 60 days.
    clock.moment = clock.moment.astimezone(dt.UTC) + dt.timedelta(days=60, seconds=1)
    response = away.get(reverse("progress:play"))
    assert "child" not in response.context
    assert response.cookies[COOKIE].value == ""  # the dead cookie is removed


def test_the_cookie_is_reissued_at_most_once_a_day(child_and_code, clock) -> None:
    child, code = child_and_code
    kid = Client()
    enter(kid, child, code)
    clock.advance(hours=23)
    assert COOKIE not in kid.get(reverse("progress:play")).cookies
    clock.advance(hours=1)
    assert COOKIE in kid.get(reverse("progress:play")).cookies
    assert COOKIE not in kid.get(reverse("progress:play")).cookies


def sign(payload: object) -> str:
    return signing.Signer(salt="starlockerroom.accounts.child-session").sign_object(payload)


@pytest.mark.parametrize(
    "forge",
    [
        lambda child, value: value[:-2] + ("A" if value[-1] != "A" else "B") + value[-1],
        lambda child, value: sign({"c": child.pk, "v": child.login_version + 1, "t": 0}),
        lambda child, value: sign({"c": child.pk + 1000, "v": 1, "t": 0}),
        lambda child, value: sign({"c": child.pk}),
        lambda child, value: sign(["not", "a", "dict"]),
        lambda child, value: "garbage",
        lambda child, value: signing.Signer(salt="other").sign_object(
            {"c": child.pk, "v": child.login_version, "t": 1}
        ),
    ],
)
def test_a_forged_cookie_counts_as_none(child_and_code, clock, forge) -> None:
    child, code = child_and_code
    kid = Client()
    value = enter(kid, child, code).cookies[COOKIE].value
    kid.cookies[COOKIE] = forge(child, value)
    response = kid.get(reverse("progress:play"))
    assert "child" not in response.context
    assert response.cookies[COOKIE].value == ""


def test_logging_out_on_one_device_keeps_the_others(child_and_code) -> None:
    child, code = child_and_code
    phone, tablet = Client(), Client()
    enter(phone, child, code)
    enter(tablet, child, code)
    assert phone.get(reverse("accounts:child-logout")).status_code == 405
    response = phone.post(reverse("accounts:child-logout"))
    assert response.cookies[COOKIE].value == ""
    assert not child_in(phone)
    assert child_in(tablet)


def test_parent_and_child_logouts_do_not_touch_each_other(parent, child_and_code) -> None:
    child, code = child_and_code
    shared = Client()
    shared.post(reverse("accounts:login"), {"email": parent.email, "password": GOOD_PASSWORD})
    enter(shared, child, code)
    shared.post(reverse("accounts:logout"))
    assert child_in(shared)
    shared.post(reverse("accounts:login"), {"email": parent.email, "password": GOOD_PASSWORD})
    shared.post(reverse("accounts:child-logout"))
    assert shared.get(reverse("accounts:dashboard")).status_code == 200


def test_the_childs_cookie_opens_nothing_of_the_parent(child_and_code) -> None:
    child, code = child_and_code
    kid = Client()
    enter(kid, child, code)
    for url in (
        reverse("accounts:dashboard"),
        reverse("accounts:child-link", args=[child.pk]),
        reverse("accounts:confirm-password"),
        reverse("accounts:change-password"),
        "/admin/",
    ):
        response = kid.get(url)
        assert response.status_code == 302, url
        assert "login" in response["Location"], url


def test_play_without_a_child_asks_for_the_link(client: Client) -> None:
    page = client.get(reverse("progress:play"))
    assert page.status_code == 200
    assert "Отвори линка" in page.content.decode()
    assert COOKIE not in page.cookies


# --- the units (full branch coverage is a CI gate) -------------------------------


def test_child_login_outcomes(child_and_code, clock) -> None:
    child, code = child_and_code
    now = clock.now()
    assert child_login.attempt(child, code, now).outcome is Outcome.SUCCESS
    assert child_login.attempt(child, "x", now).outcome is Outcome.INVALID
    for _ in range(3):
        child_login.attempt(child, "x", now)
    result = child_login.attempt(child, "x", now)
    assert result.outcome is Outcome.LOCKED
    assert result.retry_after.total_seconds() == 15 * 60


def test_reading_without_a_cookie(rf: RequestFactory, clock) -> None:
    assert child_session.read(rf.get("/"), clock.now()) == child_session.Reading(None)
