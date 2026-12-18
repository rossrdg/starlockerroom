"""Behaviours 14, 15, 17 and the staff gate on the preview pages."""

from __future__ import annotations

from pathlib import Path

import pytest
from django.core.management import call_command
from django.test import Client
from django.urls import reverse

from apps.content.models import Clip, Day
from apps.content.services import clip_for_day, video_is_available

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def loaded_content(settings, tmp_path: Path) -> None:
    settings.CONTENT_VIDEO_DIR = tmp_path / "clips"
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


# --- 15: the same clip for seven days -------------------------------------


@pytest.mark.parametrize(
    "number, expected",
    [
        (1, "clip-01"),
        (3, "clip-01"),
        (7, "clip-01"),
        (8, "clip-02"),
        (14, "clip-02"),
        (15, "clip-03"),
        (21, "clip-03"),
        (22, "clip-04"),
        (28, "clip-04"),
        (29, "clip-05"),
        (30, "clip-05"),
    ],
)
def test_each_day_gets_the_clip_of_its_week(number: int, expected: str) -> None:
    clip = Clip.objects.filter(first_day__lte=number, last_day__gte=number).first()
    assert clip is not None
    assert clip.content_id == expected


def test_a_day_is_covered_by_exactly_one_clip() -> None:
    for number in range(1, 31):
        covering = Clip.objects.filter(first_day__lte=number, last_day__gte=number)
        assert covering.count() == 1, f"ден {number}"


def test_the_loaded_days_know_their_clip() -> None:
    for day in Day.objects.all():
        assert clip_for_day(day) is not None


# --- 14: a missing video shows a placeholder, not a broken player ----------


def test_a_missing_video_is_reported_as_unavailable() -> None:
    assert not video_is_available(Clip.objects.get(content_id="clip-01"))


def test_the_day_page_shows_a_placeholder_instead_of_a_player(staff_client: Client) -> None:
    response = staff_client.get(reverse("content:day-detail", args=[1]))
    body = response.content.decode()
    assert response.status_code == 200
    assert "още не е качен" in body
    assert "<video" not in body


def test_the_day_page_plays_the_clip_once_the_file_is_there(staff_client: Client, settings) -> None:
    folder = Path(settings.CONTENT_VIDEO_DIR)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "clip-01-dribble.mp4").write_bytes(b"not really a video")

    response = staff_client.get(reverse("content:day-detail", args=[1]))
    body = response.content.decode()
    assert "<video" in body
    assert "още не е качен" not in body


def test_the_video_view_refuses_a_file_that_is_not_there(staff_client: Client) -> None:
    response = staff_client.get(reverse("content:clip-video", args=["clip-01"]))
    assert response.status_code == 404


def test_the_video_view_serves_the_file_from_outside_the_repo(
    staff_client: Client, settings
) -> None:
    folder = Path(settings.CONTENT_VIDEO_DIR)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "clip-01-dribble.mp4").write_bytes(b"not really a video")

    response = staff_client.get(reverse("content:clip-video", args=["clip-01"]))
    assert response.status_code == 200
    assert b"".join(response.streaming_content) == b"not really a video"


# --- 10 again, through the page -------------------------------------------


def test_an_unverified_day_is_not_served_in_production(staff_client: Client, settings) -> None:
    # Day 1 is made unverified here, so the test holds after the owner signs it.
    Day.objects.filter(number=1).update(reviewed_by="", reviewed_hash="")
    settings.SERVE_UNVERIFIED_CONTENT = False
    assert staff_client.get(reverse("content:day-detail", args=[1])).status_code == 404


# --- 17: the admin is a window, not a desk --------------------------------


@pytest.mark.parametrize("model", ["day", "clip", "habit"])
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
        reverse("content:clip-video", args=["clip-01"]),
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
