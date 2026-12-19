"""Slice 6, behaviours 1-47: the parent's rights and deleting the account.

The registry, activity dates, inactivity through `cleanup`, deleting the
account, the consent proof, the data page and the download, the dashboard,
SITE_URL and the word "акаунт". The rules for inactivity on their own are in
test_retention_rules.py; the inventory checks in test_data_inventory.py.
Tests run with DEBUG off, like production.
"""

from __future__ import annotations

import ast
import datetime as dt
import json
import re
import smtplib
from io import StringIO
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from django.apps import apps as django_apps
from django.conf import settings
from django.core import mail
from django.core.management import call_command
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from apps.accounts import child_data, limits, services
from apps.accounts.models import Attempt, Child, ConsentProof, ConsentRecord, User
from apps.content.services import load_content
from apps.progress.models import Action
from tests.conftest import GOOD_PASSWORD

pytestmark = pytest.mark.django_db

ROOT = Path(__file__).resolve().parent.parent
SOFIA = ZoneInfo("Europe/Sofia")
EMAIL = "parent@example.com"


# --- Helpers -------------------------------------------------------------------


def login(client: Client, email: str = EMAIL) -> None:
    response = client.post(reverse("accounts:login"), {"email": email, "password": GOOD_PASSWORD})
    assert response.status_code == 302


def today(clock) -> dt.date:
    return clock.now().astimezone(SOFIA).date()


def enter(child: Child, code: str) -> Client:
    browser = Client()
    response = browser.post(
        reverse("accounts:child-enter", args=[child.link_token]), {"code": code}
    )
    assert response.status_code == 302
    return browser


def consent(user: User, kind: str = "age_10_14") -> ConsentRecord:
    return ConsentRecord.objects.create(
        user=user,
        kind=kind,
        consent_version="2",
        consent_sha256="c" * 64,
        policy_version="2",
        policy_sha256="p" * 64,
        email=user.email,
        accepted_at=user.date_joined,
    )


def quiet(make_parent, clock, email: str, days: int) -> User:
    """A confirmed parent with both consents, last seen ``days`` ago."""
    user = make_parent(email)
    seen = today(clock) - dt.timedelta(days=days)
    User.objects.filter(pk=user.pk).update(
        date_joined=clock.now() - dt.timedelta(days=days + 30), last_seen_on=seen
    )
    user.refresh_from_db()
    consent(user, "age_10_14")
    consent(user, "data_processing")
    return user


def cleanup(*args: str) -> tuple[str, str]:
    out, err = StringIO(), StringIO()
    call_command("cleanup", *args, stdout=out, stderr=err)
    return out.getvalue(), err.getvalue()


def warnings_to(email: str) -> list:
    return [m for m in mail.outbox if m.to == [email] and "неактивност" in m.subject]


def updates_of(queries, table: str) -> list[str]:
    return [q["sql"] for q in queries if q["sql"].startswith(f'UPDATE "{table}"')]


@pytest.fixture
def content(settings) -> None:
    settings.SERVE_UNVERIFIED_CONTENT = True
    load_content()


@pytest.fixture
def child(child_and_code) -> Child:
    return child_and_code[0]


@pytest.fixture
def played(child, clock) -> Child:
    """A child with a story, a wrong answer and habits on day 1, rows made directly."""
    on = today(clock)
    Action.objects.create(
        child=child, kind="story", day_number=1, on_date=on, xp=10, created_at=clock.now()
    )
    Action.objects.create(
        child=child,
        kind="quiz",
        day_number=1,
        on_date=on,
        xp=12,
        correct=False,
        created_at=clock.now(),
    )
    Action.objects.create(
        child=child,
        kind="habits",
        on_date=on,
        xp=10,
        stat="discipline",
        created_at=clock.now(),
    )
    return child


# --- 1-2: the registry -----------------------------------------------------------


def test_progress_is_registered_and_accounts_never_imports_it() -> None:
    assert [section.name for section in child_data.sections()] == ["progress", "locker"]
    offenders = []
    for path in sorted((ROOT / "apps" / "accounts").rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names = []
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            if any(name.startswith(("apps.progress", "apps.locker")) for name in names):
                offenders.append(f"{path.relative_to(ROOT)}:{node.lineno}")
    assert offenders == []


def test_the_pages_work_with_an_empty_registry(client, parent, child, monkeypatch) -> None:
    monkeypatch.setattr(child_data, "_sections", {})
    login(client)
    assert client.get(reverse("accounts:dashboard")).status_code == 200
    assert client.get(reverse("accounts:data")).status_code == 200
    exported = json.loads(client.get(reverse("accounts:data-download")).content)
    assert "progress" not in exported["children"][0]
    assert "locker" not in exported["children"][0]
    assert exported["children"][0]["nickname"] == child.nickname


# --- 3-7: activity -----------------------------------------------------------------


def test_a_login_records_the_day(client, parent, clock) -> None:
    assert parent.last_seen_on is None
    login(client)
    parent.refresh_from_db()
    assert parent.last_seen_on == today(clock)


def test_an_open_session_records_the_day_at_most_once(client, parent, clock) -> None:
    login(client)
    clock.advance(days=3)
    with CaptureQueriesContext(connection) as first:
        client.get(reverse("accounts:dashboard"))
    with CaptureQueriesContext(connection) as second:
        client.get(reverse("accounts:dashboard"))
    parent.refresh_from_db()
    assert parent.last_seen_on == today(clock)
    assert len(updates_of(first.captured_queries, "accounts_user")) == 1
    assert updates_of(second.captured_queries, "accounts_user") == []


def test_a_child_records_the_day_at_most_once(child_and_code, clock) -> None:
    child, code = child_and_code
    assert child.last_seen_on is None
    browser = enter(child, code)
    child.refresh_from_db()
    assert child.last_seen_on == today(clock)
    clock.advance(days=1)
    with CaptureQueriesContext(connection) as first:
        browser.get(reverse("progress:play"))
    with CaptureQueriesContext(connection) as second:
        browser.get(reverse("progress:play"))
    child.refresh_from_db()
    assert child.last_seen_on == today(clock)
    assert len(updates_of(first.captured_queries, "accounts_child")) == 1
    assert updates_of(second.captured_queries, "accounts_child") == []


def test_the_day_changes_at_midnight_in_sofia_not_in_utc(client, parent, clock) -> None:
    clock.moment = dt.datetime(2026, 12, 4, 23, 30, tzinfo=SOFIA)
    login(client)
    parent.refresh_from_db()
    assert parent.last_seen_on == dt.date(2026, 12, 4)
    clock.advance(hours=1)  # 00:30 in Sofia, still 22:30 on the 4th in UTC
    client.get(reverse("accounts:dashboard"))
    parent.refresh_from_db()
    assert parent.last_seen_on == dt.date(2026, 12, 5)


@pytest.mark.django_db(transaction=True)
def test_the_migration_marks_existing_rows_as_seen_on_its_day(clock) -> None:
    from django.db.migrations.executor import MigrationExecutor

    executor = MigrationExecutor(connection)
    executor.migrate([("accounts", "0003_children")])
    old = executor.loader.project_state([("accounts", "0003_children")]).apps
    parent = old.get_model("accounts", "User").objects.create(
        email="before@example.com", password="x", date_joined=clock.now()
    )
    old.get_model("accounts", "Child").objects.create(
        parent=parent, nickname="Смел Сокол 10", link_token="t" * 22, code_hash="h"
    )
    executor = MigrationExecutor(connection)
    executor.loader.build_graph()
    executor.migrate(executor.loader.graph.leaf_nodes())
    assert User.objects.get(email="before@example.com").last_seen_on == today(clock)
    assert Child.objects.get(link_token="t" * 22).last_seen_on == today(clock)


# --- 8-19: inactivity through cleanup --------------------------------------------


def test_a_child_who_plays_keeps_the_account(make_parent, clock) -> None:
    user = quiet(make_parent, clock, "kid-plays@example.com", 400)
    child, _ = services.create_child(user)
    Child.objects.filter(pk=child.pk).update(last_seen_on=today(clock) - dt.timedelta(days=1))
    cleanup()
    assert warnings_to(user.email) == []
    assert User.objects.filter(pk=user.pk).exists()


def test_the_first_warning_goes_30_days_before_and_only_once(make_parent, clock) -> None:
    user = quiet(make_parent, clock, "quiet@example.com", 365 - 30)
    cleanup()
    assert len(warnings_to(user.email)) == 1
    user.refresh_from_db()
    assert user.inactivity_warned_on == today(clock)
    cleanup()
    clock.advance(days=1)
    cleanup()
    assert len(warnings_to(user.email)) == 1


def test_nothing_happens_before_the_first_warning_is_due(make_parent, clock) -> None:
    user = quiet(make_parent, clock, "early@example.com", 365 - 31)
    cleanup()
    assert warnings_to(user.email) == []


def test_the_full_road_two_warnings_then_deletion_on_the_deadline(make_parent, clock) -> None:
    user = quiet(make_parent, clock, "road@example.com", 365 - 30)
    cleanup()  # 30 days before
    clock.advance(days=23)
    cleanup()  # 7 days before
    assert len(warnings_to(user.email)) == 2
    clock.advance(days=6)
    cleanup()  # 1 day before
    assert User.objects.filter(pk=user.pk).exists()
    clock.advance(days=1)
    out, _ = cleanup()  # the deadline
    assert not User.objects.filter(pk=user.pk).exists()
    assert "deleted 1." in out
    [goodbye] = [m for m in mail.outbox if "беше изтрит" in m.subject]
    assert goodbye.to == [user.email]
    assert "не е използван повече от година" in goodbye.body


def test_a_late_run_warns_first_and_deletes_7_days_later(make_parent, clock) -> None:
    user = quiet(make_parent, clock, "late@example.com", 400)
    cleanup()
    assert len(warnings_to(user.email)) == 1  # only one, not both at once
    assert f"{(today(clock) + dt.timedelta(days=7)):%d.%m.%Y}" in warnings_to(user.email)[0].body
    clock.advance(days=6)
    cleanup()
    assert User.objects.filter(pk=user.pk).exists()
    clock.advance(days=1)
    cleanup()
    assert not User.objects.filter(pk=user.pk).exists()


def test_coming_back_after_a_warning_starts_the_year_again(client, make_parent, clock) -> None:
    user = quiet(make_parent, clock, "back@example.com", 365 - 7)
    cleanup()
    assert len(warnings_to(user.email)) == 1
    login(client, user.email)
    clock.advance(days=8)  # past the old deadline
    cleanup()
    assert User.objects.filter(pk=user.pk).exists()
    assert len(warnings_to(user.email)) == 1
    clock.advance(days=365 - 8 - 30)  # 30 days before the new deadline
    cleanup()
    assert len(warnings_to(user.email)) == 2


def test_a_failed_email_is_not_recorded_and_nothing_is_deleted(
    make_parent, clock, monkeypatch
) -> None:
    user = quiet(make_parent, clock, "nomail@example.com", 400)
    down = True
    real_send = mail.EmailMessage.send

    def flaky(self, fail_silently=False):
        if down:
            raise smtplib.SMTPException("down")
        return real_send(self, fail_silently)

    monkeypatch.setattr(mail.EmailMessage, "send", flaky)
    for _ in range(10):
        _, err = cleanup()
        clock.advance(days=1)
    assert "could not be sent" in err
    user.refresh_from_db()
    assert user.inactivity_warned_on is None
    assert User.objects.filter(pk=user.pk).exists()
    down = False
    cleanup()
    user.refresh_from_db()
    assert user.inactivity_warned_on == today(clock)


def test_the_warning_says_when_and_links_to_login_and_data(make_parent, clock) -> None:
    user = quiet(make_parent, clock, "links@example.com", 365 - 30)
    child, _ = services.create_child(user)
    Child.objects.filter(pk=child.pk).update(last_seen_on=user.last_seen_on)
    cleanup()
    [warning] = warnings_to(user.email)
    deadline = user.last_seen_on + dt.timedelta(days=365)
    assert f"{deadline:%d.%m.%Y}" in warning.body
    assert f"{settings.SITE_URL}{reverse('accounts:login')}" in warning.body
    assert f"{settings.SITE_URL}{reverse('accounts:data')}" in warning.body
    assert child.nickname not in warning.body


def test_the_hourly_email_limit_does_not_stop_the_warning(make_parent, clock) -> None:
    user = quiet(make_parent, clock, "busy@example.com", 365 - 30)
    for _ in range(settings.EMAILS_PER_ADDRESS_PER_HOUR):
        assert limits.may_send_email(user.email, clock.now())
    cleanup()
    assert len(warnings_to(user.email)) == 1


def test_staff_are_never_warned_or_deleted(django_user_model, clock) -> None:
    staff = django_user_model.objects.create_superuser("boss@example.com", GOOD_PASSWORD)
    User.objects.filter(pk=staff.pk).update(
        date_joined=clock.now() - dt.timedelta(days=1000),
        last_seen_on=today(clock) - dt.timedelta(days=900),
    )
    for _ in range(3):
        cleanup()
        clock.advance(days=10)
    assert warnings_to(staff.email) == []
    assert User.objects.filter(pk=staff.pk).exists()


def test_dry_run_counts_and_changes_nothing(make_parent, clock) -> None:
    warn = quiet(make_parent, clock, "warn@example.com", 365 - 30)
    gone = quiet(make_parent, clock, "gone@example.com", 400)
    User.objects.filter(pk=gone.pk).update(inactivity_warned_on=today(clock) - dt.timedelta(days=8))
    out, _ = cleanup("--dry-run")
    assert out.startswith("Dry run")
    assert "warned 1 inactive account(s), deleted 1." in out
    assert mail.outbox == []
    assert User.objects.filter(pk__in=[warn.pk, gone.pk]).count() == 2
    assert ConsentProof.objects.count() == 0
    warn.refresh_from_db()
    assert warn.inactivity_warned_on is None


def test_unconfirmed_accounts_and_old_attempts_still_go(django_user_model, clock) -> None:
    django_user_model.objects.create_user("new@example.com", GOOD_PASSWORD, date_joined=clock.now())
    limits.record(limits.email_rule(), "a" * 64, clock.now())
    clock.advance(days=8)
    out, _ = cleanup()
    assert not User.objects.filter(email="new@example.com").exists()
    assert not Attempt.objects.exists()
    assert "deleted 1 unconfirmed account(s), 1 attempt record(s)" in out
    assert ConsentProof.objects.count() == 0  # an unconfirmed consent leaves nothing


def test_consent_proofs_go_after_five_years(make_parent, clock) -> None:
    for email in ("old@example.com", "recent@example.com"):
        services.delete_account(quiet(make_parent, clock, email, 1), "request", clock.now())
        clock.advance(days=30)
    ConsentProof.objects.filter(email_key=services.proof_key("old@example.com")).update(
        account_deleted_at=clock.now() - settings.CONSENT_PROOF_MAX_AGE - dt.timedelta(days=1)
    )
    cleanup()
    assert not services.consent_proofs_for("old@example.com").exists()
    assert services.consent_proofs_for("recent@example.com").count() == 2


# --- 20-26: deleting the account -------------------------------------------------


def test_deleting_needs_the_password_again_then_comes_back(client, parent, clock) -> None:
    login(client)
    clock.advance(minutes=11)
    url = reverse("accounts:account-delete")
    response = client.get(url)
    assert response.status_code == 302
    assert response["Location"].startswith(reverse("accounts:confirm-password"))
    back = client.post(response["Location"], {"password": GOOD_PASSWORD})
    assert back["Location"] == url
    assert client.get(url).status_code == 200


def test_without_the_tick_nothing_is_deleted(client, parent, child) -> None:
    login(client)
    response = client.post(reverse("accounts:account-delete"), {})
    assert response.status_code == 200
    assert "Отметнете" in response.content.decode()
    assert User.objects.filter(pk=parent.pk).exists()
    assert Child.objects.filter(pk=child.pk).exists()


def test_deleting_removes_everything_and_signs_out(client, parent, played) -> None:
    consent(parent)
    login(client)
    page = client.get(reverse("accounts:account-delete")).content.decode()
    assert played.nickname in page
    response = client.post(reverse("accounts:account-delete"), {"understood": "on"})
    assert response["Location"] == reverse("accounts:account-deleted")
    assert not User.objects.filter(pk=parent.pk).exists()
    assert not Child.objects.exists()
    assert not Action.objects.exists()
    assert not ConsentRecord.objects.exists()
    assert client.get(reverse("accounts:account-deleted")).status_code == 200
    dashboard = client.get(reverse("accounts:dashboard"))
    assert dashboard["Location"].startswith(reverse("accounts:login"))


def test_the_childs_cookie_of_a_deleted_account_signs_it_out(client, parent, child_and_code):
    child, code = child_and_code
    browser = enter(child, code)
    login(client)
    client.post(reverse("accounts:account-delete"), {"understood": "on"})
    response = browser.get(reverse("progress:play"))
    assert response.status_code == 200
    assert "child" not in response.context
    assert response.cookies[settings.CHILD_COOKIE_NAME].value == ""


def test_an_email_goes_to_the_old_address_after_deletion(client, parent) -> None:
    login(client)
    client.post(reverse("accounts:account-delete"), {"understood": "on"})
    [goodbye] = [m for m in mail.outbox if "беше изтрит" in m.subject]
    assert goodbye.to == [EMAIL]
    assert "по ваше желание" in goodbye.body


def test_a_failed_goodbye_email_does_not_stop_the_deletion(client, parent, monkeypatch) -> None:
    login(client)

    def broken(self, fail_silently=False):
        raise OSError("no route")

    monkeypatch.setattr("django.core.mail.EmailMessage.send", broken)
    response = client.post(reverse("accounts:account-delete"), {"understood": "on"})
    assert response.status_code == 302
    assert not User.objects.filter(pk=parent.pk).exists()


def test_staff_cannot_delete_their_account_here(client, django_user_model) -> None:
    django_user_model.objects.create_superuser("boss@example.com", GOOD_PASSWORD)
    login(client, "boss@example.com")
    dashboard = client.get(reverse("accounts:dashboard")).content.decode()
    assert reverse("accounts:account-delete") not in dashboard
    assert client.get(reverse("accounts:account-delete")).status_code == 404
    assert client.post(reverse("accounts:account-delete"), {"understood": "on"}).status_code == 404
    assert User.objects.filter(email="boss@example.com").exists()


def test_another_account_is_not_touched(client, parent, child, make_parent) -> None:
    other = make_parent("other@example.com")
    other_child, _ = services.create_child(other)
    login(client)
    client.post(reverse("accounts:account-delete"), {"understood": "on"})
    assert User.objects.filter(pk=other.pk).exists()
    assert Child.objects.filter(pk=other_child.pk).exists()


# --- 27-30: the consent proof ----------------------------------------------------


def test_deleting_a_confirmed_account_leaves_a_proof_without_the_email(client, parent) -> None:
    consent(parent, "age_10_14")
    consent(parent, "data_processing")
    login(client)
    client.post(reverse("accounts:account-delete"), {"understood": "on"})
    proofs = list(ConsentProof.objects.order_by("kind"))
    assert [p.kind for p in proofs] == ["age_10_14", "data_processing"]
    assert {p.reason for p in proofs} == {"request"}
    assert all(p.consent_version == "2" and p.policy_sha256 == "p" * 64 for p in proofs)
    assert all(p.email_verified_at and p.accepted_at and p.account_deleted_at for p in proofs)
    # The address is nowhere in the database any more.
    with connection.cursor() as cursor:
        for model in django_apps.get_models():
            table = model._meta.db_table
            text_columns = [
                f.column
                for f in model._meta.concrete_fields
                if f.get_internal_type() in {"CharField", "TextField", "EmailField"}
            ]
            for column in text_columns:
                cursor.execute(
                    f'SELECT count(*) FROM "{table}" WHERE "{column}" ILIKE %s',  # noqa: S608
                    [f"%{EMAIL}%"],
                )
                assert cursor.fetchone()[0] == 0, f"{table}.{column}"


def test_a_proof_is_found_by_its_address_only(client, parent) -> None:
    consent(parent)
    login(client)
    client.post(reverse("accounts:account-delete"), {"understood": "on"})
    assert services.consent_proofs_for(EMAIL).count() == 1
    assert services.consent_proofs_for("  Parent@Example.com ").count() == 1
    assert services.consent_proofs_for("someone@example.com").count() == 0


def test_an_unconfirmed_account_leaves_no_proof(django_user_model, clock) -> None:
    user = django_user_model.objects.create_user(
        "unconfirmed@example.com", GOOD_PASSWORD, date_joined=clock.now()
    )
    consent(user)
    services.delete_account(user, "request", clock.now())
    clock.advance(days=8)
    assert ConsentProof.objects.count() == 0


def test_deleting_one_child_leaves_no_proof(client, parent, child) -> None:
    consent(parent)
    login(client)
    client.post(reverse("accounts:child-delete", args=[child.pk]))
    assert not Child.objects.exists()
    assert ConsentProof.objects.count() == 0


# --- 31-37: the data page and the download ----------------------------------------


@pytest.mark.parametrize("name", ["accounts:data", "accounts:data-download"])
def test_data_needs_the_password_again_and_is_not_cached(client, parent, clock, name) -> None:
    login(client)
    response = client.get(reverse(name))
    assert response.status_code == 200
    assert "no-store" in response["Cache-Control"]
    clock.advance(minutes=11)
    assert client.get(reverse(name))["Location"].startswith(reverse("accounts:confirm-password"))


def test_the_download_is_utf8_json_with_an_ascii_name(client, parent, played, clock) -> None:
    login(client)
    response = client.get(reverse("accounts:data-download"))
    assert response["Content-Type"] == "application/json; charset=utf-8"
    disposition = response["Content-Disposition"]
    assert disposition == (f'attachment; filename="starlockerroom-data-{today(clock)}.json"')
    assert disposition.isascii()
    raw = response.content.decode("utf-8")
    assert played.nickname in raw  # Cyrillic in clear, not \u escapes
    exported = json.loads(raw)
    assert exported["format"] == "starlockerroom-export"
    assert exported["version"] == 1
    assert exported["generated_at"].startswith(str(today(clock)))


def test_the_download_has_the_parent_the_consents_and_the_raw_progress(
    client, parent, played
) -> None:
    consent(parent)
    login(client)
    exported = json.loads(client.get(reverse("accounts:data-download")).content)
    assert exported["parent"]["email"] == EMAIL
    assert [c["kind"] for c in exported["consents"]] == ["age_10_14"]
    [entry] = exported["children"]
    progress = entry["progress"]
    assert [a["kind"] for a in progress["actions"]] == ["story", "quiz", "habits"]
    assert progress["actions"][1]["correct"] is False
    computed = progress["computed"]
    assert computed["note"].startswith("Изчислено")
    assert computed["xp"] == 32
    assert computed["days_started"] == 1
    assert {row["kind"]: row["count"] for row in computed["actions_by_kind"]}["habits"] == 1


def test_secrets_are_not_in_the_download_but_said_to_exist(client, parent, child) -> None:
    login(client)
    raw = client.get(reverse("accounts:data-download")).content.decode()
    parent.refresh_from_db()
    child.refresh_from_db()
    assert child.link_token not in raw
    assert child.code_hash not in raw
    assert parent.password not in raw
    exported = json.loads(raw)
    named = {row["field"] for row in exported["not_exported"]}
    assert {
        "accounts.User.password",
        "accounts.Child.link_token",
        "accounts.Child.code_hash",
    } <= named
    assert all(row["why"] for row in exported["not_exported"])


def test_the_attempt_counts_of_the_last_day_are_right(client, parent, child, clock) -> None:
    other_child, _ = services.create_child(parent)
    for _ in range(2):
        limits.record(limits.email_rule(), limits.email_key(EMAIL), clock.now())
    limits.record(limits.child_rule(), limits.child_key(child.pk), clock.now())
    limits.record(
        limits.child_rule(), limits.child_key(child.pk), clock.now() - dt.timedelta(days=2)
    )
    login(client)  # a good login clears the failed ones for the address
    limits.record(limits.email_rule(), limits.email_key(EMAIL), clock.now())
    exported = json.loads(client.get(reverse("accounts:data-download")).content)
    assert exported["parent"]["failed_logins_last_24h"] == 1
    codes = {c["nickname"]: c["wrong_codes_last_24h"] for c in exported["children"]}
    assert codes == {child.nickname: 1, other_child.nickname: 0}


def test_only_ones_own_children_are_in_the_data(client, parent, child, make_parent) -> None:
    other = make_parent("other@example.com")
    stranger, _ = services.create_child(other)
    login(client)
    raw = client.get(reverse("accounts:data-download")).content.decode()
    assert stranger.nickname not in raw
    page = client.get(reverse("accounts:data")).content.decode()
    assert child.nickname in page
    assert stranger.nickname not in page
    assert client.get(reverse("accounts:child-delete", args=[stranger.pk])).status_code == 404


def test_the_data_page_shows_the_same_in_words(client, parent, played) -> None:
    consent(parent)
    login(client)
    page = client.get(reverse("accounts:data")).content.decode()
    assert EMAIL in page
    assert played.nickname in page
    assert "Прочетени истории" in page
    assert reverse("accounts:data-download") in page
    assert "Линкът за вход съществува" in page


# --- 38-41: the dashboard ----------------------------------------------------------


def test_the_dashboard_shows_how_each_child_is_doing(client, parent, played, content) -> None:
    Child.objects.filter(pk=played.pk).update(last_seen_on=None)
    login(client)
    page = client.get(reverse("accounts:dashboard")).content.decode()
    assert "Ниво 2" in page  # 32 XP is past the threshold of 30
    assert "Стрийк 1 ден" in page
    assert "Ден 1 от 30" in page
    assert "още не е влизало" in page
    assert "Дисциплина" in page
    # Slice 8a, behaviour 53: six numbers, nothing locked.
    assert "Отключва се" not in page
    assert page.count("<strong>40</strong>") >= 4  # the four skills, fed by nothing yet


@pytest.mark.parametrize(("days_ago", "words"), [(0, "днес"), (1, "вчера"), (5, "29.11.2026")])
def test_the_dashboard_says_when_the_child_last_played(
    client, parent, child, clock, days_ago, words
) -> None:
    seen = today(clock) - dt.timedelta(days=days_ago)
    Child.objects.filter(pk=child.pk).update(last_seen_on=seen)
    login(client)
    page = client.get(reverse("accounts:dashboard")).content.decode()
    assert f"Последно в играта: {words}" in page


def test_a_child_without_any_action_is_level_one(client, parent, child) -> None:
    login(client)
    page = client.get(reverse("accounts:dashboard")).content.decode()
    assert "Ниво 1" in page
    assert "0 XP" in page
    assert "Стрийк 0 дни" in page
    assert "Още не е започнал първия ден" in page


def test_the_season_over_shows_on_the_dashboard(client, parent, child, clock, content) -> None:
    start = today(clock) - dt.timedelta(days=40)
    Action.objects.bulk_create(
        Action(
            child=child,
            kind="story",
            day_number=n,
            on_date=start + dt.timedelta(days=n),
            xp=10,
            created_at=clock.now(),
        )
        for n in range(1, settings.GAME["season"]["days"] + 1)
    )
    login(client)
    page = client.get(reverse("accounts:dashboard")).content.decode()
    assert "Сезон 1 завърши" in page


def test_one_action_in_sight_five_folded_and_old_addresses_work(client, parent, child) -> None:
    login(client)
    page = client.get(reverse("accounts:dashboard")).content.decode()
    before, folded = page.split('<details class="manage">', 1)
    folded = folded.split("</details>", 1)[0]
    assert reverse("accounts:child-link", args=[child.pk]) in before
    for name in ("child-new-code", "child-new-link", "child-logout-everywhere", "child-nickname"):
        assert reverse(f"accounts:{name}", args=[child.pk]) in folded
    assert reverse("accounts:child-delete", args=[child.pk]) in folded
    assert client.get(reverse("accounts:child-link", args=[child.pk])).status_code == 200
    assert client.get(reverse("accounts:child-new-code", args=[child.pk])).status_code == 200
    response = client.post(reverse("accounts:child-logout-everywhere", args=[child.pk]))
    assert response.status_code == 302


def test_the_dashboard_shows_no_answers_and_no_times(client, parent, played, content) -> None:
    login(client)
    page = client.get(reverse("accounts:dashboard")).content.decode()
    assert "Не точно" not in page
    assert "Грешен" not in page
    assert not re.search(r"\b\d{1,2}:\d{2}\b", page)


# --- 42-46: configuration, texts, Windows -----------------------------------------


def test_without_site_url_the_app_does_not_start(start_app) -> None:
    result = start_app(SITE_URL=None)
    assert result.returncode != 0
    assert "SITE_URL" in result.stderr


@pytest.mark.parametrize("value", ["starlockerroom.example", "https://", "https://x.bg/path"])
def test_a_malformed_site_url_does_not_start(start_app, value) -> None:
    result = start_app(SITE_URL=value)
    assert result.returncode != 0
    assert "SITE_URL" in result.stderr


def test_the_deploy_check_wants_site_url_on_https(settings) -> None:
    from apps.accounts.checks import site_url_is_https

    settings.SITE_URL = "http://starlockerroom.example"
    assert [message.id for message in site_url_is_https()] == ["accounts.W001"]
    settings.SITE_URL = "https://starlockerroom.example"
    assert site_url_is_https() == []


def test_setup_adds_missing_variables_to_an_existing_env(tmp_path) -> None:
    from scripts import dev

    example = tmp_path / ".env.example"
    example.write_text(
        "# comment\nDJANGO_DEBUG=true\nSITE_URL=http://127.0.0.1:8000\n", encoding="utf-8"
    )
    env_file = tmp_path / ".env"
    env_file.write_text("DJANGO_DEBUG=false\n", encoding="utf-8")
    assert dev.add_missing_variables(env_file, example) == ["SITE_URL"]
    text = env_file.read_text(encoding="utf-8")
    assert "DJANGO_DEBUG=false" in text
    assert "DJANGO_DEBUG=true" not in text
    assert text.rstrip().endswith("SITE_URL=http://127.0.0.1:8000")
    assert dev.add_missing_variables(env_file, example) == []


def test_the_word_is_account_everywhere() -> None:
    """„Сметка“ only inside quotes, where decisions.md says it was replaced."""
    places = [ROOT / "templates", ROOT / "data" / "legal", ROOT / "docs", ROOT / "apps"]
    files = [ROOT / "CLAUDE.md", ROOT / "README.md", ROOT / ".env.example"]
    for place in places:
        files.extend(
            p for p in place.rglob("*") if p.suffix in {".html", ".txt", ".toml", ".md", ".py"}
        )
    offenders = []
    for path in files:
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if re.search(r"(?<!„)[Сс]метк", line):
                offenders.append(f"{path.relative_to(ROOT)}:{number}")
    assert offenders == []


def test_the_policy_is_version_3_and_says_what_stays_after_deletion() -> None:
    from apps.accounts import legal

    texts = legal.load(settings.LEGAL_DIR)
    assert texts.policy.version == "3"  # slice 7: the locker
    assert "Какво остава след изтриване" in texts.policy.body
    assert "30 и 7 дни" in texts.policy.body
