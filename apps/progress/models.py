"""What a child did in the daily cycle - and nothing that can be computed from it.

One table. XP total, level, streak, the day of content and the card are all
computed from these rows by apps.progress.rules; there is no counter that could
drift from the history after a bug.

What is deliberately *not* kept (docs/data-inventory.md, slices 5 and 8b): the
answers to the habits (only that they were reported), which option of the
question was chosen (only right or wrong) and which activities of "Днес
тренирах" were ticked (only the skill and its parts).
"""

from __future__ import annotations

from django.db import models
from django.db.models import Q

from apps.accounts.models import Child
from apps.progress.rules import DATE_KINDS, DAY_KINDS, STAT_KINDS, Kind


class Action(models.Model):
    child = models.ForeignKey(Child, on_delete=models.CASCADE, related_name="actions")
    kind = models.CharField(max_length=20, choices=[(kind.value, kind.value) for kind in Kind])
    #: The day of content; empty for what belongs to a date (habits, bonus, training).
    day_number = models.PositiveSmallIntegerField(null=True, blank=True)
    #: Calendar date in Europe/Sofia.
    on_date = models.DateField()
    #: XP given at the moment, frozen: a later change in game.toml does not rewrite it.
    xp = models.PositiveIntegerField()
    #: Right or wrong - for the question only.
    correct = models.BooleanField(null=True, blank=True)
    #: Which stat of the card this fed, if any.
    stat = models.CharField(max_length=20, blank=True)
    #: Parts of a point of the card, frozen like xp - for a trained skill only (slice 8b).
    parts = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField()

    class Meta:
        ordering = ["created_at", "pk"]
        constraints = [
            # Twice the same thing never gives twice the XP: a double click, a
            # repeated POST or two requests at once hit these, not the code.
            models.UniqueConstraint(
                fields=["child", "kind", "day_number"],
                condition=Q(kind__in=[kind.value for kind in DAY_KINDS]),
                name="progress_once_per_day_of_content",
            ),
            models.UniqueConstraint(
                fields=["child", "kind", "on_date"],
                condition=Q(kind__in=[kind.value for kind in DATE_KINDS]),
                name="progress_once_per_date",
            ),
            # One report of the afternoon gives each skill its share once.
            models.UniqueConstraint(
                fields=["child", "on_date", "stat"],
                condition=Q(kind__in=[kind.value for kind in STAT_KINDS]),
                name="progress_trained_skill_once_per_date",
            ),
            # At most one new day of content per calendar day.
            models.UniqueConstraint(
                fields=["child", "on_date"],
                condition=Q(kind=Kind.STORY.value),
                name="progress_one_story_per_date",
            ),
            models.CheckConstraint(
                condition=(
                    Q(kind__in=[kind.value for kind in DAY_KINDS], day_number__isnull=False)
                    | Q(
                        kind__in=[kind.value for kind in (*DATE_KINDS, *STAT_KINDS)],
                        day_number__isnull=True,
                    )
                ),
                name="progress_day_number_matches_kind",
            ),
            models.CheckConstraint(
                condition=Q(kind=Kind.QUIZ.value, correct__isnull=False)
                | (~Q(kind=Kind.QUIZ.value) & Q(correct__isnull=True)),
                name="progress_correct_only_for_the_question",
            ),
            models.CheckConstraint(
                condition=Q(kind=Kind.TRAINING_STAT.value, parts__gt=0, xp=0) & ~Q(stat="")
                | (~Q(kind=Kind.TRAINING_STAT.value) & Q(parts=0)),
                name="progress_parts_only_for_a_trained_skill",
            ),
        ]

    def __str__(self) -> str:
        where = f"ден {self.day_number}" if self.day_number else str(self.on_date)
        return f"{self.child} - {self.kind} ({where}), {self.xp} XP"
