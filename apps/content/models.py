"""The content of the game: days, their quizzes, the weekly clips and the habits.

Everything here is written by ``manage.py load_content`` from the TOML files in
``data/content/`` and is read-only everywhere else, the admin included. The
files are the source of truth; the database is a copy that the game can query.

"Verified" means a human read the text and signed it off: ``reviewed_by``,
``reviewed_on`` and a ``reviewed_hash`` of the exact text that was read. Edit
one letter and the hash no longer matches, so the day silently stops being
verified - which is the point.
"""

from __future__ import annotations

from django.db import models

from apps.content.hashing import content_hash


class Reviewable(models.Model):
    """Shared sign-off fields. Only manage.py verify_content ever fills them."""

    reviewed_by = models.CharField(max_length=100, blank=True)
    reviewed_on = models.DateField(null=True, blank=True)
    reviewed_hash = models.CharField(max_length=64, blank=True)

    class Meta:
        abstract = True

    def reviewable_text(self) -> str:
        raise NotImplementedError

    @property
    def current_hash(self) -> str:
        return content_hash(self.reviewable_text())

    @property
    def is_verified(self) -> bool:
        return bool(
            self.reviewed_by
            and self.reviewed_on
            and self.reviewed_hash
            and self.reviewed_hash == self.current_hash
        )


class DayQuerySet(models.QuerySet):
    def verified(self) -> DayQuerySet:
        return self.exclude(reviewed_hash="")

    def for_child(self, *, serve_unverified: bool) -> list[Day]:
        """Days a child may actually see.

        The hash has to be recomputed from the text, so this returns a list and
        not a queryset. Content is tens of rows, not millions.
        """
        days = self.order_by("number")
        if serve_unverified:
            return list(days)
        return [day for day in days if day.is_verified]


class Day(Reviewable):
    content_id = models.CharField(max_length=32, unique=True)
    number = models.PositiveSmallIntegerField(unique=True)

    hero = models.CharField(max_length=120)
    title = models.CharField(max_length=200)
    teaser = models.CharField(max_length=300)
    body = models.TextField()

    quiz_question = models.TextField()
    quiz_feedback_correct = models.TextField()
    quiz_feedback_wrong = models.TextField()

    sources = models.JSONField(default=list, blank=True)

    objects = DayQuerySet.as_manager()

    class Meta:
        ordering = ["number"]
        verbose_name = "ден"
        verbose_name_plural = "дни"

    def __str__(self) -> str:
        return f"Ден {self.number}: {self.title}"

    def reviewable_text(self) -> str:
        parts = [
            self.hero,
            self.title,
            self.teaser,
            self.body,
            self.quiz_question,
            self.quiz_feedback_correct,
            self.quiz_feedback_wrong,
            *(f"{option.option_id}:{option.text}" for option in self.options.all()),
        ]
        return "\n".join(parts)

    @property
    def correct_option(self) -> QuizOption | None:
        return self.options.filter(is_correct=True).first()


class QuizOption(models.Model):
    day = models.ForeignKey(Day, on_delete=models.CASCADE, related_name="options")
    option_id = models.CharField(max_length=4)
    text = models.TextField()
    position = models.PositiveSmallIntegerField()
    is_correct = models.BooleanField(default=False)

    class Meta:
        ordering = ["position"]
        constraints = [
            models.UniqueConstraint(fields=["day", "option_id"], name="unique_option_per_day"),
        ]

    def __str__(self) -> str:
        return f"{self.option_id}) {self.text}"


class Clip(Reviewable):
    """One weekly exercise clip. The video file itself lives outside the repo."""

    SKILLS = {
        "dribble": "Дрибъл",
        "shooting": "Стрелба",
        "passing": "Пас",
        "speed": "Бързина",
    }

    content_id = models.CharField(max_length=32, unique=True)
    skill = models.CharField(max_length=20, choices=SKILLS)
    title = models.CharField(max_length=200)
    filename = models.CharField(max_length=200)
    duration_seconds = models.PositiveSmallIntegerField()
    coach_tip = models.TextField()
    first_day = models.PositiveSmallIntegerField()
    last_day = models.PositiveSmallIntegerField()
    sources = models.JSONField(default=list, blank=True)

    class Meta:
        ordering = ["first_day"]
        verbose_name = "клип"
        verbose_name_plural = "клипове"

    def __str__(self) -> str:
        return (
            f"{self.content_id} ({self.get_skill_display()}, дни {self.first_day}-{self.last_day})"
        )

    def reviewable_text(self) -> str:
        return "\n".join([self.title, self.coach_tip])

    def covers(self, day_number: int) -> bool:
        return self.first_day <= day_number <= self.last_day


class Habit(models.Model):
    content_id = models.CharField(max_length=32, unique=True)
    title = models.CharField(max_length=100)
    prompt = models.CharField(max_length=200)
    position = models.PositiveSmallIntegerField()

    class Meta:
        ordering = ["position"]
        verbose_name = "навик"
        verbose_name_plural = "навици"

    def __str__(self) -> str:
        return self.title


# ---------------------------------------------------------------------------
# The rewards of the locker (slice 7): heroes, avatar items and stickers
# ---------------------------------------------------------------------------


class ArtCheckable(models.Model):
    """A picture signed off against docs/art-checklist.md.

    Only ``manage.py check_art`` fills these fields, and only when the owner runs
    it. ``art_hash`` is the SHA-256 of the file as it was checked: a new file
    under the same name is unchecked until it is checked again.
    """

    #: Path under static/ ("avatar/boots-gold.webp"); the file may not exist yet.
    #: Empty for a kit and an accessory: their pictures are their figures.
    art = models.CharField(max_length=120, blank=True)
    art_checked_by = models.CharField(max_length=100, blank=True)
    art_checked_on = models.DateField(null=True, blank=True)
    art_hash = models.CharField(max_length=64, blank=True)

    class Meta:
        abstract = True

    @property
    def art_present(self) -> bool:
        from apps.content import art

        return art.file_hash(self.art) is not None

    @property
    def art_is_checked(self) -> bool:
        from apps.content import art

        digest = art.file_hash(self.art)
        return bool(
            self.art_checked_by and self.art_checked_on and digest and self.art_hash == digest
        )


class Hero(ArtCheckable):
    """A figure the child plays as. Every hero is open from the first day."""

    content_id = models.CharField(max_length=40, unique=True)
    name = models.CharField(max_length=60)
    position = models.PositiveSmallIntegerField()

    class Meta:
        ordering = ["position"]
        verbose_name = "герой"
        verbose_name_plural = "герои"

    def __str__(self) -> str:
        return self.name


class Reward(ArtCheckable):
    """An avatar item or a sticker, unlocked by one condition on the child's actions."""

    ITEM = "item"
    STICKER = "sticker"
    KINDS = {ITEM: "предмет", STICKER: "стикер"}

    #: The slots of the avatar, bottom to top; the hero sits between the
    #: background and the kit. locker.Locker has one field per slot (a test holds it).
    SLOTS = {
        "background": "Фон",
        "kit": "Екип",
        "boots": "Обувки",
        "accessory": "Аксесоар",
    }

    #: What a reward may be unlocked by. One condition per reward, never a
    #: combination (decisions.md, slice 7). apps.locker.rules counts them.
    UNLOCKS = {
        "days": "Започнати дни",
        "streak": "Най-добър стрийк",
        "quiz_correct": "Верни отговори",
        "habits": "Дни с отчетени навици",
        "clips": "Гледани клипове",
        "level": "Ниво",
    }

    content_id = models.CharField(max_length=40, unique=True)
    kind = models.CharField(max_length=10, choices=KINDS)
    #: Items only.
    slot = models.CharField(max_length=20, choices=SLOTS, blank=True)
    name = models.CharField(max_length=60)
    description = models.CharField(max_length=200, blank=True)
    unlock_kind = models.CharField(max_length=20, choices=UNLOCKS)
    unlock_n = models.PositiveSmallIntegerField()
    position = models.PositiveSmallIntegerField()

    class Meta:
        ordering = ["kind", "position"]
        verbose_name = "награда"
        verbose_name_plural = "награди"

    def __str__(self) -> str:
        return f"{self.get_kind_display()} {self.name}"


class Figure(ArtCheckable):
    """One hero's picture of a kit or an accessory. One per item and hero.

    A kit: the hero wearing it, the whole figure, shown in the hero's place. A
    single kit layer over the heroes left seams (collar, cuffs, sock tops, a few
    pixels of the base kit), so a kit is drawn whole on each hero (decisions.md,
    slice 7).

    An accessory: a layer drawn on that hero, shown on top. A captain's armband
    lies on the sleeve, and the sleeves of the two heroes differ by a few pixels
    - one layer for both stood off the arm (decisions.md, accessories).
    """

    content_id = models.CharField(max_length=40, unique=True)
    item = models.ForeignKey(Reward, on_delete=models.CASCADE, related_name="figures")
    hero = models.ForeignKey(Hero, on_delete=models.CASCADE, related_name="figures")

    class Meta:
        ordering = ["item", "hero"]
        constraints = [
            models.UniqueConstraint(fields=["item", "hero"], name="one_figure_per_kit_and_hero")
        ]
        verbose_name = "фигура"
        verbose_name_plural = "фигури"

    def __str__(self) -> str:
        return self.content_id

    @property
    def name(self) -> str:
        return self.item.name


class DefaultLayer(ArtCheckable):
    """What a slot shows while the child has chosen nothing there (the boots).

    Not a reward: no condition, not counted, not in the album. The heroes and
    kit figures are drawn in socks, so boots are always a layer - these, or
    the ones the child chose (decisions.md, slice 7).
    """

    content_id = models.CharField(max_length=40, unique=True)
    slot = models.CharField(max_length=20, unique=True)
    name = models.CharField(max_length=60)

    class Meta:
        verbose_name = "предмет по подразбиране"
        verbose_name_plural = "предмети по подразбиране"

    def __str__(self) -> str:
        return self.name
