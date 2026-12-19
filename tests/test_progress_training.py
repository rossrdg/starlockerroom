"""Slice 8b, behaviours 65-70: "Днес тренирах" through the real pages and database.

The rules on their own (the split of the pool, the parts on the card, once per
date) are in test_progress_rules.py; the curve in test_progress_simulation.py.
"""

from __future__ import annotations

import json
import threading

import pytest
from django.db import IntegrityError, connection, transaction
from django.test import Client
from django.urls import reverse

from apps.accounts import services as accounts_services
from apps.accounts.models import Child
from apps.content.models import TrainingActivity
from apps.content.services import load_content
from apps.progress import parent, services
from apps.progress.models import Action
from apps.progress.rules import Kind, Refusal
from tests.test_account_rights import consent, login

pytestmark = pytest.mark.django_db


@pytest.fixture
def content(settings) -> None:
    settings.SERVE_UNVERIFIED_CONTENT = True
    load_content()


@pytest.fixture
def child(child_and_code) -> Child:
    return child_and_code[0]


@pytest.fixture
def kid(child_and_code, clock) -> Client:
    child, code = child_and_code
    browser = Client()
    browser.post(reverse("accounts:child-enter", args=[child.link_token]), {"code": code})
    return browser


def train(kid: Client, **data) -> str:
    response = kid.post(reverse("progress:training"), data)
    assert response.status_code == 302, response.status_code
    return kid.get(reverse("progress:play")).content.decode()


def rows(child: Child) -> list[tuple[str, int, str, int]]:
    return [
        (a.kind, a.xp, a.stat, a.parts)
        for a in Action.objects.filter(child=child).order_by("kind", "stat")
    ]


def card(kid: Client) -> dict[str, int]:
    return kid.get(reverse("progress:play")).context["progress"].stats


def activity_of(stat: str) -> str:
    return TrainingActivity.objects.filter(stat=stat).order_by("position")[0].content_id


# --- 65: a day of training ---------------------------------------------------------


def test_65_training_gives_16_xp_and_parts(content, kid, child) -> None:
    html = train(kid, activities=[activity_of("dribble"), activity_of("passing")])
    assert rows(child) == [
        ("training", 16, "", 0),
        ("training_stat", 0, "dribble", 12),
        ("training_stat", 0, "passing", 12),
    ]
    assert card(kid)["dribble"] == card(kid)["passing"] == 41
    assert "+16 XP." in html
    assert "Отчетено за днес" in html


def test_65_two_activities_of_one_skill_are_one_skill(content, kid, child) -> None:
    both = TrainingActivity.objects.filter(stat="dribble").values_list("content_id", flat=True)
    assert len(both) >= 2
    train(kid, activities=list(both))
    assert rows(child)[1:] == [("training_stat", 0, "dribble", 24)]
    assert card(kid)["dribble"] == 42


def test_65_the_afternoon_is_there_before_the_story(content, kid, child) -> None:
    """Like the habits: any time of the day - the story has not been read yet."""
    html = kid.get(reverse("progress:play")).content.decode()
    assert "Следобед · Днес тренирах" in html
    for activity in TrainingActivity.objects.all():
        assert activity.text in html
    train(kid, activities=[activity_of("speed")])
    assert rows(child)[0][0] == "training"


# --- 66: a rest day ----------------------------------------------------------------


def test_66_a_rest_day_gives_16_xp_and_nothing_on_the_card(content, kid, child) -> None:
    train(kid, rest="on")
    assert rows(child) == [("training", 16, "", 0)]
    assert set(card(kid).values()) == {40}


# --- 67: the server does not trust the client -------------------------------------


@pytest.mark.parametrize(
    "data",
    [
        {"rest": "on", "activities": ["dribbling"]},
        {"activities": ["heading"]},
        {"activities": ["dribbling", "heading"]},
    ],
)
def test_67_a_forged_form_is_refused(content, kid, child, data) -> None:
    assert kid.post(reverse("progress:training"), data).status_code == 400
    assert rows(child) == []


def test_67_nothing_ticked_asks_again(content, kid, child) -> None:
    """Not a forged form: the child pressed "Отчети" with nothing ticked."""
    html = train(kid)
    assert "Отметни какво си тренирал" in html
    assert rows(child) == []


def test_67_points_from_the_client_are_ignored(content, kid, child) -> None:
    train(kid, activities=[activity_of("shooting")], xp=1000, parts=999, stat="game_iq")
    assert rows(child) == [("training", 16, "", 0), ("training_stat", 0, "shooting", 24)]


def test_67_the_rest_button_is_its_own_form(content, kid) -> None:
    """From the page itself a tick and a rest day never travel together."""
    html = kid.get(reverse("progress:play")).content.decode()
    start = html.index('name="rest"')
    form = html[html.rindex("<form", 0, start) : html.index("</form>", start)]
    assert 'name="activities"' not in form


def test_67_an_activity_gone_meanwhile_is_refused(content, child, clock) -> None:
    with pytest.raises(services.UnknownActivity):
        services.act(child, Kind.TRAINING, clock.now(), activities=["heading"])
    assert rows(child) == []


def test_67_only_a_signed_in_child_trains(content, child) -> None:
    response = Client().post(reverse("progress:training"), {"rest": "on"})
    assert response.status_code == 302
    assert rows(child) == []
    assert Client().get(reverse("progress:training")).status_code == 405


# --- 68: twice is once ------------------------------------------------------------


def test_68_a_second_report_on_the_same_day_gives_nothing(content, kid, child, clock) -> None:
    train(kid, activities=[activity_of("dribble")])
    html = train(kid, rest="on")
    assert "Това вече е отбелязано." in html
    assert len(rows(child)) == 2
    clock.advance(days=1)
    train(kid, rest="on")
    assert len(rows(child)) == 3


def test_68_the_season_over_gives_nothing(settings, content, kid, child, clock) -> None:
    settings.GAME = {**settings.GAME, "season": {**settings.GAME["season"], "days": 1}}
    kid.post(reverse("progress:story"), {"day": 1})
    clock.advance(days=1)
    html = train(kid, rest="on")
    assert "Следобед" not in html
    assert rows(child)[-1][0] == "story"


@pytest.mark.parametrize(
    ("first", "second"),
    [
        ({"kind": "training", "xp": 16}, {"kind": "training", "xp": 16}),
        (
            {"kind": "training_stat", "xp": 0, "stat": "dribble", "parts": 12},
            {"kind": "training_stat", "xp": 0, "stat": "dribble", "parts": 12},
        ),
    ],
)
def test_68_the_database_refuses_a_second_row(child, clock, first, second) -> None:
    on = clock.now().date()
    Action.objects.create(child=child, on_date=on, created_at=clock.now(), **first)
    with pytest.raises(IntegrityError), transaction.atomic():
        Action.objects.create(child=child, on_date=on, created_at=clock.now(), **second)


@pytest.mark.parametrize(
    "fields",
    [
        {"kind": "training_stat", "xp": 0, "stat": "dribble", "parts": 0},
        {"kind": "training_stat", "xp": 16, "stat": "dribble", "parts": 12},
        {"kind": "training_stat", "xp": 0, "stat": "", "parts": 12},
        {"kind": "training_stat", "xp": 0, "stat": "dribble", "parts": 12, "day_number": 1},
        {"kind": "training", "xp": 16, "parts": 12},
        {"kind": "habits", "xp": 10, "stat": "discipline", "parts": 1},
        {"kind": "training", "xp": 16, "day_number": 1},
    ],
)
def test_68_the_database_refuses_a_row_that_makes_no_sense(child, clock, fields) -> None:
    with pytest.raises(IntegrityError), transaction.atomic():
        Action.objects.create(
            child=child, on_date=clock.now().date(), created_at=clock.now(), **fields
        )


def test_68_rows_that_make_sense_are_kept(child, clock) -> None:
    on = clock.now().date()
    for skill in ("dribble", "passing"):
        Action.objects.create(
            child=child,
            kind="training_stat",
            on_date=on,
            xp=0,
            stat=skill,
            parts=12,
            created_at=clock.now(),
        )
    Action.objects.create(child=child, kind="training", on_date=on, xp=16, created_at=clock.now())
    assert Action.objects.count() == 3


@pytest.mark.django_db(transaction=True)
def test_68_requests_at_the_same_moment_give_xp_once(settings, child, clock) -> None:
    settings.SERVE_UNVERIFIED_CONTENT = True
    load_content()
    now = clock.now()
    results = []
    start = threading.Barrier(5)

    def tap() -> None:
        try:
            start.wait()
            award = services.act(child, Kind.TRAINING, now, activities=["dribbling"])
            results.append(award.refused)
        finally:
            connection.close()

    threads = [threading.Thread(target=tap) for _ in range(5)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert results.count(None) == 1
    assert results.count(Refusal.DONE) == 4
    assert Action.objects.filter(child=child, kind="training").count() == 1
    assert Action.objects.filter(child=child, kind="training_stat").count() == 1


# --- 69: the news shows only what moved ---------------------------------------------


def test_69_a_split_that_moves_no_whole_point_names_no_stat(content, kid) -> None:
    three = [activity_of(stat) for stat in ("dribble", "passing", "speed")]
    html = train(kid, activities=three)
    assert "+16 XP." in html
    for label in ("Дрибъл.", "Пас.", "Бързина."):
        assert f"+1 {label}" not in html


def test_69_a_whole_point_is_named(content, kid, clock) -> None:
    html = train(kid, activities=[activity_of("passing")])
    assert "+2 Пас." in html
    clock.advance(days=1)
    html = train(kid, activities=[activity_of("dribble"), activity_of("speed")])
    assert "+1 Дрибъл." in html
    assert "+1 Бързина." in html


# --- 70: the parent sees the training, never the activities -------------------------


def test_70_the_parent_sees_the_days_and_the_points(content, kid, child, clock, client) -> None:
    train(kid, activities=[activity_of("dribble")])
    clock.advance(days=1)
    train(kid, rest="on")
    now = clock.now()

    assert parent.summary(child, now)["training_days"] == 2
    exported = parent.export(child, now)
    trained = [a for a in exported["actions"] if a["kind"].startswith("training")]
    assert [(a["kind"], a["stat"], a["parts"]) for a in trained] == [
        ("training", None, 0),
        ("training_stat", "dribble", 24),
        ("training", None, 0),
    ]
    assert exported["computed"]["training_days"] == 2
    assert exported["computed"]["parts_per_point"] == 12
    counts = {row["kind"]: row["count"] for row in exported["computed"]["actions_by_kind"]}
    assert counts["training"] == 2

    raw = json.dumps(exported, ensure_ascii=False)
    for activity in TrainingActivity.objects.all():
        assert activity.content_id not in raw
        assert activity.text not in raw

    consent(child.parent)
    login(client)
    assert (
        "Отчетена тренировка: 2 дни" in client.get(reverse("accounts:dashboard")).content.decode()
    )
    assert "Дни с отчетена тренировка" in client.get(reverse("accounts:data")).content.decode()


def test_70_deleting_the_child_deletes_its_training(content, kid, child) -> None:
    train(kid, activities=[activity_of("dribble")])
    accounts_services.delete_child(child)
    assert Action.objects.count() == 0
