"""What the child chose in the locker - and nothing that can be computed.

One row per child, created at the first choice. What is unlocked is not here:
it is counted from progress.Action every time (apps.locker.rules). No time of
change either: when a child changed boots is a trail about a child that nothing
needs (docs/data-inventory.md, slice 7).

The choices are the ids of the catalogue as text, not foreign keys: a reward
taken out of data/rewards.toml must neither delete children's rows (CASCADE)
nor stop load_content (PROTECT). An id that is gone, or an item that is no
longer unlocked, is simply not shown.
"""

from __future__ import annotations

from django.db import models

from apps.accounts.models import Child


class Locker(models.Model):
    child = models.OneToOneField(Child, on_delete=models.CASCADE, related_name="locker")
    hero = models.CharField(max_length=40, blank=True)
    #: One field per slot of content.Reward.SLOTS (a test holds them equal).
    background = models.CharField(max_length=40, blank=True)
    kit = models.CharField(max_length=40, blank=True)
    boots = models.CharField(max_length=40, blank=True)
    accessory = models.CharField(max_length=40, blank=True)

    class Meta:
        verbose_name = "съблекалня"
        verbose_name_plural = "съблекални"

    def __str__(self) -> str:
        return f"Съблекалня на {self.child}"
