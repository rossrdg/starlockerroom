from django.apps import AppConfig


class ProgressConfig(AppConfig):
    """XP, нива, стрийк и статистики на картата."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.progress"

    def ready(self) -> None:
        # The parent's pages in apps.accounts show the progress through this
        # registry; accounts itself never imports apps.progress.
        from apps.accounts import child_data
        from apps.progress.parent import SECTION

        child_data.register(SECTION)
