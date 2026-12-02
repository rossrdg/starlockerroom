"""The custom user model is in place from the first migration on.

Swapping it in later means recreating the database, so this is checked before
anything is built on top of it. It also proves the application really talks to
PostgreSQL.
"""

from __future__ import annotations

import pytest
from django.contrib.auth import get_user_model

pytestmark = pytest.mark.django_db


def test_the_project_uses_its_own_user_model() -> None:
    assert get_user_model()._meta.label == "accounts.User"


def test_a_parent_account_can_be_created() -> None:
    user = get_user_model().objects.create_user(username="parent", password="not-a-real-password")
    assert user.pk is not None
    assert user.check_password("not-a-real-password")


def test_the_database_is_postgresql(django_db_setup, django_db_blocker) -> None:
    from django.db import connection

    with django_db_blocker.unblock():
        assert connection.vendor == "postgresql"
