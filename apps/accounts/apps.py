from django.apps import AppConfig


class AccountsConfig(AppConfig):
    """Родители, деца и вход."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.accounts"

    def ready(self) -> None:
        from apps.accounts import checks  # noqa: F401 - registers the system checks
