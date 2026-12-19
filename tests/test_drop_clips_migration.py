"""Slice 8a, behaviour 57: the migration that drops the weekly clips.

The "watched" rows go first, then the constraints of progress.Action change:
with a clip row still there, the new progress_day_number_matches_kind could not
be created. Everything else of the child stays, XP included.
"""

from __future__ import annotations

import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

from apps.progress.models import Action

BEFORE = [("progress", "0001_initial"), ("content", "0004_default_layer")]


def migrate(targets) -> MigrationExecutor:
    executor = MigrationExecutor(connection)
    executor.loader.build_graph()
    executor.migrate(targets)
    return executor


def latest() -> None:
    executor = MigrationExecutor(connection)
    migrate(executor.loader.graph.leaf_nodes())


@pytest.mark.django_db(transaction=True)
def test_the_clip_rows_go_and_everything_else_stays(child_and_code, clock) -> None:
    child, _ = child_and_code
    executor = migrate(BEFORE)
    old = executor.loader.project_state(BEFORE).apps
    action = old.get_model("progress", "Action")
    on = clock.now().date()
    for kind, xp, correct in (("story", 10, None), ("clip", 15, None), ("quiz", 25, True)):
        action.objects.create(
            child_id=child.pk,
            kind=kind,
            day_number=1,
            on_date=on,
            xp=xp,
            correct=correct,
            stat="dribble" if kind == "clip" else "",
            created_at=clock.now(),
        )
    old.get_model("content", "Clip").objects.create(
        content_id="clip-01",
        skill="dribble",
        title="Old clip",
        filename="clip-01.mp4",
        duration_seconds=15,
        coach_tip="Old tip",
        first_day=1,
        last_day=7,
    )

    latest()

    rows = Action.objects.filter(child=child)
    assert sorted((row.kind, row.xp) for row in rows) == [("quiz", 25), ("story", 10)]
    with connection.cursor() as cursor:
        assert "content_clip" not in connection.introspection.table_names(cursor)


@pytest.mark.django_db(transaction=True)
def test_the_migration_goes_back_and_forth(child_and_code, clock) -> None:
    child, _ = child_and_code
    Action.objects.create(
        child=child,
        kind="story",
        day_number=1,
        on_date=clock.now().date(),
        xp=10,
        created_at=clock.now(),
    )
    migrate(BEFORE)
    with connection.cursor() as cursor:
        assert "content_clip" in connection.introspection.table_names(cursor)
    latest()
    assert Action.objects.filter(child=child).count() == 1
