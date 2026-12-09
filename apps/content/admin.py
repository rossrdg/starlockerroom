"""Content in the admin is read-only, on purpose.

The TOML files are the source of truth. An edit made here would be silently
overwritten by the next load_content, and worse, it would carry no review trail.
The admin is a window, not a desk.
"""

from __future__ import annotations

from typing import Any

from django.contrib import admin

from apps.content.models import Clip, Day, DefaultLayer, Figure, Habit, Hero, QuizOption, Reward
from apps.content.services import video_is_available


class ReadOnlyAdmin(admin.ModelAdmin):
    def has_add_permission(self, request: Any, obj: Any = None) -> bool:
        return False

    def has_change_permission(self, request: Any, obj: Any = None) -> bool:
        return False

    def has_delete_permission(self, request: Any, obj: Any = None) -> bool:
        return False

    def get_readonly_fields(self, request: Any, obj: Any = None) -> list[str]:
        return [field.name for field in self.model._meta.fields]


class QuizOptionInline(admin.TabularInline):
    model = QuizOption
    extra = 0
    can_delete = False
    readonly_fields = ("option_id", "text", "position", "is_correct")

    def has_add_permission(self, request: Any, obj: Any = None) -> bool:
        return False


@admin.register(Day)
class DayAdmin(ReadOnlyAdmin):
    list_display = ("number", "title", "hero", "verified")
    inlines = [QuizOptionInline]

    @admin.display(boolean=True, description="проверен")
    def verified(self, obj: Day) -> bool:
        return obj.is_verified


@admin.register(Clip)
class ClipAdmin(ReadOnlyAdmin):
    list_display = ("content_id", "skill", "first_day", "last_day", "video_present")

    @admin.display(boolean=True, description="видеото е качено")
    def video_present(self, obj: Clip) -> bool:
        return video_is_available(obj)


@admin.register(Habit)
class HabitAdmin(ReadOnlyAdmin):
    list_display = ("content_id", "title", "position")


@admin.register(Hero)
class HeroAdmin(ReadOnlyAdmin):
    list_display = ("content_id", "name", "art", "art_checked")

    @admin.display(boolean=True, description="картинката е проверена")
    def art_checked(self, obj: Hero) -> bool:
        return obj.art_is_checked


@admin.register(Reward)
class RewardAdmin(ReadOnlyAdmin):
    list_display = ("content_id", "kind", "slot", "name", "unlock_kind", "unlock_n", "art_checked")
    list_filter = ("kind", "slot", "unlock_kind")

    @admin.display(boolean=True, description="картинката е проверена")
    def art_checked(self, obj: Reward) -> bool:
        return obj.art_is_checked


@admin.register(Figure)
class FigureAdmin(ReadOnlyAdmin):
    list_display = ("content_id", "item", "hero", "art", "art_checked")

    @admin.display(boolean=True, description="картинката е проверена")
    def art_checked(self, obj: Figure) -> bool:
        return obj.art_is_checked


@admin.register(DefaultLayer)
class DefaultLayerAdmin(ReadOnlyAdmin):
    list_display = ("content_id", "slot", "name", "art", "art_checked")

    @admin.display(boolean=True, description="картинката е проверена")
    def art_checked(self, obj: DefaultLayer) -> bool:
        return obj.art_is_checked
