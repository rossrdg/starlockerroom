"""Accounts.

The custom user model exists from the first migration on purpose: swapping it
in later means recreating the database. It is deliberately empty for now - the
parent registration, the consent proof and the child's entry link arrive with
the login slice, which is where those fields get designed.

In this product the *parent* is the user. The child is a separate model with no
password, reached through a personal link and a code.
"""

from django.contrib.auth.models import AbstractUser


class User(AbstractUser):
    """A parent account. Fields are added by the login slice."""
