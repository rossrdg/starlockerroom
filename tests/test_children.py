"""Slice 4b, behaviours 1-8 and 31-42: the parent and the children."""

from __future__ import annotations

import re
import secrets
import types
from urllib.parse import parse_qs, urlsplit

import pytest
from django.conf import settings
from django.contrib.auth.hashers import check_password
from django.test import Client
from django.urls import reverse

from apps.accounts import nicknames, reauth, services
from apps.accounts.models import Attempt, Child
from tests.conftest import GOOD_PASSWORD

pytestmark = pytest.mark.django_db

WRONG = "това не е паролата ми"
NICKNAME = re.compile(r"(\S+) (\S+) (\d\d)")


def login(client: Client, email: str = "parent@example.com") -> None:
    response = client.post(reverse("accounts:login"), {"email": email, "password": GOOD_PASSWORD})
    assert response.status_code == 302


def add_child(client: Client):
    """Creates a child and follows the redirect to the page that shows the code once."""
    return client.post(reverse("accounts:child-add"), follow=True)


def shown_code(response) -> str:
    return response.context["code"].replace(" ", "")


def enter(client: Client, child: Child, code: str):
    return client.post(reverse("accounts:child-enter", args=[child.link_token]), {"code": code})


def child_in(client: Client) -> bool:
    page = client.get(reverse("progress:play"))
    return page.status_code == 200 and "child" in page.context


# --- 1-4: a new child ---------------------------------------------------------


def test_a_new_child_gets_an_agreeing_nickname_and_a_number(client: Client, parent) -> None:
    login(client)
    response = add_child(client)
    assert response.status_code == 200
    child = Child.objects.get(parent=parent)
    adjective, noun, number = NICKNAME.fullmatch(child.nickname).groups()
    words = nicknames.words()
    gender = next(g for g, nouns in words.nouns.items() if noun in nouns)
    assert any(forms[nicknames.GENDERS.index(gender)] == adjective for forms in words.adjectives)
    assert 10 <= int(number) <= 99


def test_the_link_and_code_are_shown_right_after_creating_without_a_password(
    client: Client, parent, clock
) -> None:
    login(client)
    clock.advance(hours=2)  # long past the fresh-password window: creating does not need it
    response = add_child(client)
    child = Child.objects.get(parent=parent)
    page = response.content.decode()
    assert child.link_token in page
    code = shown_code(response)
    assert re.fullmatch(r"\d{3} \d{3}", response.context["code"])
    assert re.fullmatch(r"[0-9]{6}", code)
    assert enter(Client(), child, code).status_code == 302


def test_the_code_is_never_shown_again_and_only_its_hash_is_stored(client: Client, parent) -> None:
    login(client)
    response = add_child(client)
    code = shown_code(response)
    child = Child.objects.get(parent=parent)
    assert code not in child.code_hash
    assert child.code_hash.startswith("pbkdf2_sha256$")
    assert check_password(code, child.code_hash)
    for url in (reverse("accounts:dashboard"), reverse("accounts:child-link", args=[child.pk])):
        page = client.get(url).content.decode()
        assert code not in page
        assert services.format_code(code) not in page


def test_screens_with_the_link_or_code_are_not_cached(client: Client, parent) -> None:
    login(client)
    response = add_child(client)
    child = Child.objects.get(parent=parent)
    for page in (
        response,
        client.get(reverse("accounts:child-link", args=[child.pk])),
        client.post(reverse("accounts:child-new-code", args=[child.pk]), follow=True),
        client.post(reverse("accounts:child-new-link", args=[child.pk]), follow=True),
    ):
        assert "no-store" in page["Cache-Control"]


def test_a_reload_neither_repeats_the_action_nor_shows_the_code_again(
    client: Client, parent
) -> None:
    login(client)
    response = client.post(reverse("accounts:child-add"))
    child = Child.objects.get(parent=parent)
    page_url = reverse("accounts:child-credentials", args=[child.pk])
    assert response.status_code == 302
    assert response["Location"] == page_url
    first = client.get(page_url)
    code = shown_code(first)
    reload = client.get(page_url)  # the browser's reload is a GET of the same page
    assert reload["Location"] == reverse("accounts:child-link", args=[child.pk])
    assert code not in client.get(reload["Location"]).content.decode()
    assert Child.objects.filter(parent=parent).count() == 1
    assert check_password(code, Child.objects.get().code_hash)


def test_a_waiting_code_is_shown_only_for_its_own_child(client: Client, parent) -> None:
    login(client)
    client.post(reverse("accounts:child-add"))
    first = Child.objects.get(parent=parent)
    second, _ = services.create_child(parent)
    response = client.get(reverse("accounts:child-credentials", args=[second.pk]))
    assert response["Location"] == reverse("accounts:child-link", args=[second.pk])
    assert client.get(reverse("accounts:child-credentials", args=[first.pk])).status_code == 200


def test_creating_a_child_works_only_with_post(client: Client, parent) -> None:
    login(client)
    assert client.get(reverse("accounts:child-add")).status_code == 405
    assert not Child.objects.exists()


# --- 5, 6: the cap and the nicknames --------------------------------------------


def test_a_parent_with_three_children_cannot_add_a_fourth(client: Client, parent) -> None:
    assert settings.MAX_CHILDREN_PER_PARENT == 3
    login(client)
    for _ in range(3):
        add_child(client)
    dashboard = client.get(reverse("accounts:dashboard"))
    assert reverse("accounts:child-add") not in dashboard.content.decode()
    response = client.post(reverse("accounts:child-add"))
    assert response["Location"] == reverse("accounts:dashboard")
    assert Child.objects.filter(parent=parent).count() == 3
    assert "най-много 3 деца" in client.get(reverse("accounts:dashboard")).content.decode()


def test_siblings_never_share_a_nickname(parent, monkeypatch) -> None:
    tiny = nicknames.Words(
        adjectives=(("Смел", "Смела", "Смело"),), nouns={"masculine": ("Сокол",)}
    )
    monkeypatch.setattr(nicknames, "words", lambda: tiny)
    numbers = iter([47, 47, 47, 12, 12, 12, 12, 33])
    fake = types.SimpleNamespace(choice=secrets.choice, randbelow=lambda n: next(numbers) - 10)
    monkeypatch.setattr(nicknames, "secrets", fake)
    names = {services.create_child(parent)[0].nickname for _ in range(3)}
    assert names == {"Смел Сокол 47", "Смел Сокол 12", "Смел Сокол 33"}


def test_children_of_different_parents_may_share_a_nickname(
    parent, make_parent, monkeypatch
) -> None:
    monkeypatch.setattr(nicknames, "generate", lambda taken=(), source=None: "Смел Сокол 47")
    first, _ = services.create_child(parent)
    second, _ = services.create_child(make_parent("other@example.com"))
    assert first.nickname == second.nickname


# --- 7, 8: another nickname --------------------------------------------------


def test_another_nickname_needs_no_password_and_keeps_the_child_in(
    client: Client, parent, child_and_code, clock
) -> None:
    child, code = child_and_code
    kid = Client()
    enter(kid, child, code)
    login(client)
    clock.advance(hours=1)
    before = child.nickname
    response = client.post(reverse("accounts:child-nickname", args=[child.pk]))
    assert response["Location"] == reverse("accounts:dashboard")
    child.refresh_from_db()
    assert child.nickname != before
    assert NICKNAME.fullmatch(child.nickname)
    assert child_in(kid)


def test_no_form_lets_a_person_type_a_nickname(client: Client, parent, child_and_code) -> None:
    child, _ = child_and_code
    login(client)
    client.post(reverse("accounts:child-nickname", args=[child.pk]), {"nickname": "Иван Петров"})
    child.refresh_from_db()
    assert "Иван" not in child.nickname
    page = client.get(reverse("accounts:dashboard")).content.decode()
    assert 'name="nickname"' not in page


# --- 31-35: managing a child --------------------------------------------------


def test_new_code_stops_the_old_one_keeps_the_link_and_signs_out_everywhere(
    client: Client, parent, child_and_code
) -> None:
    child, old_code = child_and_code
    kid = Client()
    enter(kid, child, old_code)
    login(client)
    assert client.get(reverse("accounts:child-new-code", args=[child.pk])).status_code == 200
    response = client.post(reverse("accounts:child-new-code", args=[child.pk]), follow=True)
    new_code = shown_code(response)
    assert not child_in(kid)
    child.refresh_from_db()
    assert enter(Client(), child, old_code).status_code == 200  # wrong code now
    assert enter(Client(), child, new_code).status_code == 302


def test_new_link_and_code_stop_the_old_link_and_sign_out_everywhere(
    client: Client, parent, child_and_code
) -> None:
    child, _ = child_and_code
    old_token = child.link_token
    kid = Client()
    enter(kid, child, child_and_code[1])
    login(client)
    confirm = client.get(reverse("accounts:child-new-link", args=[child.pk]))
    assert "Старият линк спира да работи веднага" in confirm.content.decode()
    response = client.post(reverse("accounts:child-new-link", args=[child.pk]), follow=True)
    new_code = shown_code(response)
    child.refresh_from_db()
    assert child.link_token != old_token
    assert child.link_token in response.content.decode()
    assert Client().get(reverse("accounts:child-enter", args=[old_token])).status_code == 404
    assert not child_in(kid)
    assert enter(Client(), child, new_code).status_code == 302


def test_sign_out_everywhere_needs_no_password_and_keeps_link_and_code(
    client: Client, parent, child_and_code, clock
) -> None:
    child, code = child_and_code
    phone, tablet = Client(), Client()
    enter(phone, child, code)
    enter(tablet, child, code)
    login(client)
    clock.advance(hours=1)
    response = client.post(reverse("accounts:child-logout-everywhere", args=[child.pk]))
    assert response["Location"] == reverse("accounts:dashboard")
    assert not child_in(phone)
    assert not child_in(tablet)
    assert enter(phone, child, code).status_code == 302
    assert child_in(phone)


def test_show_link_shows_the_current_link(client: Client, parent, child_and_code) -> None:
    child, _ = child_and_code
    login(client)
    response = client.get(reverse("accounts:child-link", args=[child.pk]))
    assert response.status_code == 200
    assert response.context["link"].endswith(f"/k/{child.link_token}/")
    assert response.context["code"] is None


def test_delete_confirms_then_removes_the_child_its_cookie_and_its_link(
    client: Client, parent, child_and_code
) -> None:
    child, code = child_and_code
    kid = Client()
    enter(kid, child, code)
    login(client)
    confirm = client.get(reverse("accounts:child-delete", args=[child.pk]))
    assert "не може да се върне" in confirm.content.decode()
    assert Child.objects.filter(pk=child.pk).exists()
    response = client.post(reverse("accounts:child-delete", args=[child.pk]))
    assert response["Location"] == reverse("accounts:dashboard")
    assert not Child.objects.filter(pk=child.pk).exists()
    assert not child_in(kid)
    assert kid.get(reverse("accounts:child-enter", args=[child.link_token])).status_code == 404


def test_deleting_the_parent_deletes_the_children(parent, child_and_code) -> None:
    parent.delete()
    assert not Child.objects.exists()


# --- 36, 37: only your own children ---------------------------------------------

OWN_CHILD_URLS = [
    ("get", "accounts:child-credentials"),
    ("get", "accounts:child-link"),
    ("get", "accounts:child-new-code"),
    ("post", "accounts:child-new-code"),
    ("get", "accounts:child-new-link"),
    ("post", "accounts:child-new-link"),
    ("get", "accounts:child-delete"),
    ("post", "accounts:child-delete"),
    ("post", "accounts:child-nickname"),
    ("post", "accounts:child-logout-everywhere"),
]


@pytest.mark.parametrize(("method", "name"), OWN_CHILD_URLS)
def test_another_parents_child_is_a_404(
    client: Client, parent, make_parent, method: str, name: str
) -> None:
    stranger_child, _ = services.create_child(make_parent("other@example.com"))
    before = (stranger_child.nickname, stranger_child.link_token, stranger_child.code_hash)
    login(client)
    response = getattr(client, method)(reverse(name, args=[stranger_child.pk]))
    assert response.status_code == 404
    stranger_child.refresh_from_db()
    assert (stranger_child.nickname, stranger_child.link_token, stranger_child.code_hash) == before
    assert stranger_child.login_version == 1


@pytest.mark.parametrize(("method", "name"), OWN_CHILD_URLS)
def test_a_child_that_does_not_exist_is_the_same_404(
    client: Client, parent, method: str, name: str
) -> None:
    login(client)
    assert getattr(client, method)(reverse(name, args=[999999])).status_code == 404


@pytest.mark.parametrize(("method", "name"), [*OWN_CHILD_URLS, ("post", "accounts:child-add")])
def test_without_a_parent_every_child_action_leads_to_login(
    client: Client, parent, child_and_code, method: str, name: str
) -> None:
    child, _ = child_and_code
    args = [] if name == "accounts:child-add" else [child.pk]
    response = getattr(client, method)(reverse(name, args=args))
    assert response.status_code == 302
    assert response["Location"].startswith(reverse("accounts:login"))
    assert Child.objects.filter(pk=child.pk, login_version=1).exists()


# --- 38-42: the password again --------------------------------------------------

SENSITIVE = [
    ("get", "accounts:child-link"),
    ("get", "accounts:child-new-code"),
    ("post", "accounts:child-new-code"),
    ("get", "accounts:child-new-link"),
    ("post", "accounts:child-new-link"),
    ("get", "accounts:child-delete"),
    ("post", "accounts:child-delete"),
]


@pytest.mark.parametrize(("method", "name"), SENSITIVE)
def test_sensitive_actions_ask_for_the_password_after_10_minutes(
    client: Client, parent, child_and_code, clock, method: str, name: str
) -> None:
    child, _ = child_and_code
    before = (child.link_token, child.code_hash, child.login_version)
    login(client)
    clock.advance(minutes=10, seconds=1)
    url = reverse(name, args=[child.pk])
    response = getattr(client, method)(url)
    assert response.status_code == 302
    target = urlsplit(response["Location"])
    assert target.path == reverse("accounts:confirm-password")
    assert parse_qs(target.query)["next"] == [url]
    child.refresh_from_db()
    assert (child.link_token, child.code_hash, child.login_version) == before


def test_right_after_login_no_password_is_asked_until_exactly_10_minutes(
    client: Client, parent, child_and_code, clock
) -> None:
    child, _ = child_and_code
    login(client)
    url = reverse("accounts:child-link", args=[child.pk])
    clock.advance(minutes=10)
    assert client.get(url).status_code == 200
    clock.advance(seconds=1)
    assert client.get(url).status_code == 302


def test_the_password_leads_back_to_the_action(
    client: Client, parent, child_and_code, clock
) -> None:
    child, _ = child_and_code
    login(client)
    clock.advance(minutes=30)
    url = reverse("accounts:child-new-code", args=[child.pk])
    confirm_url = client.get(url)["Location"]
    page = client.get(confirm_url)
    assert page.context["next"] == url
    response = client.post(confirm_url, {"password": GOOD_PASSWORD, "next": url})
    assert response["Location"] == url
    assert client.get(url).status_code == 200
    # The window does not move with activity: 10 minutes after the password, it is gone.
    clock.advance(minutes=9)
    client.get(reverse("accounts:dashboard"))
    clock.advance(minutes=1, seconds=1)
    assert client.get(url).status_code == 302


def test_a_post_without_a_fresh_password_returns_to_its_confirmation_page(
    client: Client, parent, child_and_code, clock
) -> None:
    child, _ = child_and_code
    login(client)
    clock.advance(minutes=30)
    url = reverse("accounts:child-delete", args=[child.pk])
    response = client.post(url)
    assert "next=" in response["Location"]
    client.post(response["Location"], {"password": GOOD_PASSWORD, "next": url})
    assert Child.objects.filter(pk=child.pk).exists()  # nothing was replayed


def test_a_foreign_next_after_the_password_is_ignored(client: Client, parent, clock) -> None:
    login(client)
    clock.advance(minutes=30)
    response = client.post(
        reverse("accounts:confirm-password"),
        {"password": GOOD_PASSWORD, "next": "https://evil.example/"},
    )
    assert response["Location"] == reverse("accounts:dashboard")


def test_a_wrong_password_again_says_so_and_counts_in_the_login_limit(
    client: Client, parent, clock
) -> None:
    login(client)
    clock.advance(minutes=30)
    url = reverse("accounts:confirm-password")
    response = client.post(url, {"password": WRONG})
    assert response.context["form"].errors["password"] == ["Паролата не е вярна."]
    for _ in range(4):
        client.post(url, {"password": WRONG})
    assert Attempt.objects.filter(kind=Attempt.Kind.LOGIN_EMAIL).count() == 5
    locked = client.post(url, {"password": GOOD_PASSWORD})
    assert "Твърде много опити" in locked.content.decode()
    assert not reauth.is_fresh(client_request(client), clock.now())
    other = Client()
    response = other.post(
        reverse("accounts:login"), {"email": "parent@example.com", "password": GOOD_PASSWORD}
    )
    assert "Твърде много опити" in response.content.decode()


def client_request(client: Client):
    class Request:
        session = client.session

    return Request()


@pytest.mark.parametrize(
    ("method", "name"),
    [
        ("post", "accounts:child-add"),
        ("post", "accounts:child-nickname"),
        ("post", "accounts:child-logout-everywhere"),
    ],
)
def test_these_never_ask_for_the_password(
    client: Client, parent, child_and_code, clock, method: str, name: str
) -> None:
    child, _ = child_and_code
    login(client)
    clock.advance(days=3)
    args = [] if name == "accounts:child-add" else [child.pk]
    response = getattr(client, method)(reverse(name, args=args))
    assert not response.get("Location", "").startswith(reverse("accounts:confirm-password"))


def test_the_password_page_needs_a_parent(client: Client) -> None:
    response = client.get(reverse("accounts:confirm-password"))
    assert response["Location"].startswith(reverse("accounts:login"))


def test_a_session_from_before_this_slice_has_no_stamp_and_asks_for_the_password(
    client: Client, parent, child_and_code
) -> None:
    child, _ = child_and_code
    client.force_login(parent)  # no login form, so no stamp in the session
    response = client.get(reverse("accounts:child-link", args=[child.pk]))
    assert response["Location"].startswith(reverse("accounts:confirm-password"))


def test_staff_see_the_children_of_a_parent_but_not_their_link_or_code(
    client: Client, django_user_model, parent, child_and_code
) -> None:
    child, _ = child_and_code
    staff = django_user_model.objects.create_superuser("owner@example.com", GOOD_PASSWORD)
    client.force_login(staff)
    page = client.get(reverse("admin:accounts_user_change", args=[parent.pk])).content.decode()
    assert child.nickname in page
    assert child.link_token not in page
    assert child.code_hash not in page
