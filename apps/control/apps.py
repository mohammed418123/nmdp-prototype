from django.apps import AppConfig


class ControlConfig(AppConfig):
    name = "apps.control"
    verbose_name = "الإعدادات وإدارة النظام"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self):
        from . import signals  # noqa: F401
