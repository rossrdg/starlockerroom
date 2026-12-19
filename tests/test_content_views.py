"""Behaviour 17, slice 8a behaviour 51 and the staff gate on the preview pages."""

from __future__ import annotations

import pytest
from django.core.management import call_command
from django.test import Client
from django.urls import reverse

from apps.content.models import Day

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def loaded_content(settings) -> None:
    settings.SERVE_UNVERIFIED_CONTENT = True
    call_command("load_content")


@pytest.fixture
def staff_client(django_user_model) -> Client:
    user = django_user_model.objects.create_superuser(
        email="owner@example.com", password="not-a-real-password"
    )
    client = Client()
    client.force_login(user)
    return client


# --- Slice 8a, behaviour 51: the preview has no clip ----------------------


def test_the_day_page_has_no_clip_and_no_player(staff_client: Client) -> None:
    response = staff_client.get(reverse("content:day-detail", args=[1]))
    body = response.content.decode()
    assert response.status_code == 200
    assert "<video" not in body
    assert "клип" not in body.lower()


def test_the_old_video_address_is_gone(staff_client: Client) -> None:
    assert staff_client.get("/content/clip/clip-01/video/").status_code == 404


# --- 10 again, through the page -------------------------------------------


def test_an_unverified_day_is_not_served_in_production(staff_client: Client, settings) -> None:
    # Day 1 is made unverified here, so the test holds after the owner signs it.
    Day.objects.filter(number=1).update(reviewed_by="", reviewed_hash="")
    settings.SERVE_UNVERIFIED_CONTENT = False
    assert staff_client.get(reverse("content:day-detail", args=[1])).status_code == 404


# --- 17: the admin is a window, not a desk --------------------------------


@pytest.mark.parametrize("model", ["day", "habit"])
def test_content_cannot_be_added_from_the_admin(staff_client: Client, model: str) -> None:
    response = staff_client.get(f"/admin/content/{model}/add/")
    assert response.status_code in {403, 302}


def test_content_cannot_be_edited_from_the_admin(staff_client: Client) -> None:
    day = Day.objects.get(number=1)
    response = staff_client.post(
        f"/admin/content/day/{day.pk}/change/", {"title": "Променено от админа"}
    )
    assert response.status_code in {403, 302}
    assert Day.objects.get(number=1).title == day.title


def test_content_can_be_read_in_the_admin(staff_client: Client) -> None:
    response = staff_client.get("/admin/content/day/")
    assert response.status_code == 200
    assert Day.objects.get(number=1).title in response.content.decode()


# --- the preview pages are staff only -------------------------------------


def test_the_preview_is_closed_to_anonymous_visitors() -> None:
    """Страницата показва верните отговори. Дете не я вижда."""
    for url in [
        reverse("content:day-list"),
        reverse("content:day-detail", args=[1]),
    ]:
        response = Client().get(url)
        assert response.status_code == 302
        assert "/admin/login/" in response["Location"]


def test_the_preview_is_closed_to_a_logged_in_non_staff_user(django_user_model) -> None:
    parent = django_user_model.objects.create_user(
        "parent@example.com", "not-a-real-password", is_active=True
    )
    client = Client()
    client.force_login(parent)
    response = client.get(reverse("content:day-list"))
    assert response.status_code == 302


def test_staff_can_open_the_preview(staff_client: Client) -> None:
    assert staff_client.get(reverse("content:day-list")).status_code == 200


def test_all_thirty_days_are_loaded() -> None:
    assert Day.objects.count() == 30
    assert [day.number for day in Day.objects.all()] == list(range(1, 31))
