"""The content of the game: days, their quizzes, the habits, the rules and the rewards.

Everything here is written by ``manage.py load_content`` from the TOML files in
``data/content/`` and is read-only everywhere else, the admin included. The
files are the source of truth; the database is a copy that the game can query.

"Verified" means a human read the text and signed it off: ``reviewed_by``,
``reviewed_on`` and a ``reviewed_hash`` of the exact text that was read. Edit
one letter and the hash no longer matches, so the day silently stops being
verified - which is the point.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from django.conf import settings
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


class TrainingActivity(models.Model):
    """One thing a child may tick in "Днес тренирах" (slice 8b).

    The child's history keeps the stat and the points, never the activity: an
    activity may go, but a loaded one never changes its stat.
    """

    content_id = models.CharField(max_length=32, unique=True)
    #: One of training.skills in data/game.toml.
    stat = models.CharField(max_length=20)
    text = models.CharField(max_length=200)
    position = models.PositiveSmallIntegerField()

    class Meta:
        ordering = ["position"]
        verbose_name = "дейност за „Днес тренирах“"
        verbose_name_plural = "дейности за „Днес тренирах“"

    def __str__(self) -> str:
        return self.text


class Rule(Reviewable):
    """The rule of the week (slice 8c): a text, a numbered picture and its legend.

    The sign-off covers the text, the legend, the questions and the bytes of the
    picture: a new picture is a new rule to check. No picture, no sign-off.

    It may have an animation (slice 11): one HTML file beside its TOML. The
    sign-off covers its bytes too - but only when there is one, so a rule without
    an animation keeps the sign-off it has.
    """

    content_id = models.CharField(max_length=32, unique=True)
    number = models.PositiveSmallIntegerField(unique=True)
    first_day = models.PositiveSmallIntegerField()
    last_day = models.PositiveSmallIntegerField()
    title = models.CharField(max_length=200)
    body = models.TextField()
    sources = models.JSONField(default=list, blank=True)

    class Meta:
        ordering = ["number"]
        verbose_name = "правило на седмицата"
        verbose_name_plural = "правила на седмицата"

    def __str__(self) -> str:
        return f"Правило {self.number}: {self.title}"

    @property
    def art(self) -> str:
        """The picture's path under static/ - by convention, not in the file."""
        return f"rules/{self.content_id}.webp"

    @property
    def image_path(self) -> Path:
        return Path(settings.ART_DIR) / self.art

    @property
    def has_image(self) -> bool:
        return self.image_path.is_file()

    def image_hash(self) -> str:
        if not self.has_image:
            return ""
        return hashlib.sha256(self.image_path.read_bytes()).hexdigest()

    @property
    def animation_path(self) -> Path:
        """By convention, like the picture - not in the file."""
        return Path(settings.CONTENT_DIR) / "rules" / f"{self.content_id}.html"

    @property
    def has_animation(self) -> bool:
        return self.animation_path.is_file()

    def reviewable_text(self) -> str:
        parts = [
            self.title,
            self.body,
            *(f"{p.number}:{p.title}:{p.text}:{p.x},{p.y}" for p in self.points.all()),
        ]
        for question in self.questions.all():
            parts += [
                f"day {question.day}",
                question.question,
                question.feedback_correct,
                question.feedback_wrong,
                *(
                    f"{o.option_id}:{o.text}:{'correct' if o.is_correct else ''}"
                    for o in question.options.all()
                ),
            ]
        parts.append(f"image:{self.image_hash() or 'none'}")
        if self.has_animation:
            digest = hashlib.sha256(self.animation_path.read_bytes()).hexdigest()
            parts.append(f"animation:{digest}")
        return "\n".join(parts)

    @property
    def is_verified(self) -> bool:
        return self.has_image and super().is_verified


#: Where a point's bubble turns towards the middle of the picture (per cent).
HALF = 50
LOW = 70


class RulePoint(models.Model):
    """One numbered point of the legend; the number is on the picture."""

    rule = models.ForeignKey(Rule, on_delete=models.CASCADE, related_name="points")
    number = models.PositiveSmallIntegerField()
    title = models.CharField(max_length=200)
    text = models.TextField()
    #: The centre of its button on the picture, in per cent (slice 8d).
    x = models.DecimalField(max_digits=5, decimal_places=2)
    y = models.DecimalField(max_digits=5, decimal_places=2)

    class Meta:
        ordering = ["number"]
        constraints = [
            models.UniqueConstraint(fields=["rule", "number"], name="unique_point_per_rule"),
        ]

    def __str__(self) -> str:
        return f"{self.number}. {self.title}"

    @property
    def opens_left(self) -> bool:
        """Its bubble opens towards the middle: left on the right half."""
        return self.x > HALF

    @property
    def opens_up(self) -> bool:
        """Up near the bottom, so it never runs off the picture."""
        return self.y > LOW


class RuleQuestion(models.Model):
    """The evening question of one day of content, about the rule of its week."""

    rule = models.ForeignKey(Rule, on_delete=models.CASCADE, related_name="questions")
    day = models.PositiveSmallIntegerField(unique=True)
    question = models.TextField()
    feedback_correct = models.TextField()
    feedback_wrong = models.TextField()

    class Meta:
        ordering = ["day"]

    def __str__(self) -> str:
        return f"Ден {self.day}: {self.question}"


class RuleOption(models.Model):
    question = models.ForeignKey(RuleQuestion, on_delete=models.CASCADE, related_name="options")
    option_id = models.CharField(max_length=4)
    text = models.TextField()
    position = models.PositiveSmallIntegerField()
    is_correct = models.BooleanField(default=False)

    class Meta:
        ordering = ["position"]
        constraints = [
            models.UniqueConstraint(
                fields=["question", "option_id"], name="unique_option_per_rule_question"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.option_id}) {self.text}"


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


# ---------------------------------------------------------------------------
# Football games (slice 9)
# ---------------------------------------------------------------------------


class Game(models.Model):
    """A football game: one self-contained HTML file, unlocked on a day of content.

    No XP, no points, no stats: nothing in it is sent or kept (decisions.md,
    "Футболни игри"). The owner signs a game off with ``manage.py check_game``
    after playing it; ``checked_hash`` covers the card (name, description, day,
    rule) and every byte of the file, so any change makes it unchecked.
    """

    content_id = models.CharField(max_length=40, unique=True)
    name = models.CharField(max_length=60)
    description = models.CharField(max_length=200)
    #: Unlocked when the child has started this many days (the "days" condition).
    day = models.PositiveSmallIntegerField(unique=True)
    #: The rule of the week it goes with, if any.
    rule = models.PositiveSmallIntegerField(null=True, blank=True)
    position = models.PositiveSmallIntegerField()
    checked_by = models.CharField(max_length=100, blank=True)
    checked_on = models.DateField(null=True, blank=True)
    checked_hash = models.CharField(max_length=64, blank=True)

    class Meta:
        ordering = ["day"]
        verbose_name = "футболна игра"
        verbose_name_plural = "футболни игри"

    def __str__(self) -> str:
        return self.name

    @property
    def file_path(self) -> Path:
        return Path(settings.CONTENT_DIR) / "games" / f"{self.content_id}.html"

    def file_bytes(self) -> bytes | None:
        try:
            return self.file_path.read_bytes()
        except OSError:
            return None

    def file_hash(self) -> str:
        body = self.file_bytes()
        return hashlib.sha256(body).hexdigest() if body is not None else ""

    @property
    def current_hash(self) -> str:
        return game_hash(self.name, self.description, self.day, self.rule, self.file_hash())

    @property
    def is_checked(self) -> bool:
        return bool(
            self.checked_by
            and self.checked_on
            and self.checked_hash
            and self.file_hash()
            and self.checked_hash == self.current_hash
        )


def game_hash(name: str, description: str, day: int, rule: int | None, file_hash: str) -> str:
    """What the owner signs: the card the child reads and the bytes of the game."""
    return content_hash(
        "\n".join([name, description, f"day {day}", f"rule {rule or ''}", f"file:{file_hash}"])
    )
