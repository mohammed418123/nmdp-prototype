from django.apps import AppConfig


class ControlsConfig(AppConfig):
    name = "apps.controls"
    verbose_name = "الإعدادات وإدارة النظام"

    def ready(self):
        from . import network  # noqa: F401  يربط قرارات السحب بتعاميم الفروع
