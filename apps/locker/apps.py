from django.apps import AppConfig


class LockerConfig(AppConfig):
    """Съблекалнята: герой, аватар, стикери; и футболните игри (парче 9)."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.locker"

    def ready(self) -> None:
        # The parent's pages (apps.accounts) and the daily cycle (apps.progress)
        # show the locker through their registries; neither imports apps.locker.
        from apps.accounts import child_data
        from apps.locker import games, services
        from apps.locker.parent import SECTION
        from apps.progress import extensions

        child_data.register(SECTION)
        extensions.register(
            extensions.Extension(
                name="locker",
                news=services.news,
                play_template="locker/play_hero.html",
                play_context=services.play_context,
                line_template="locker/play_line.html",
                reward_template="locker/reward.html",
                reward_context=services.reward_context,
                shelf_template="locker/games_line.html",
                shelf_context=games.line_context,
            )
        )
