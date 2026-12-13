from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "يبني هيكل العرض: المركز الرئيسي والمكاتب وتعيين موظفي العرض (آمن للتكرار)"

    def handle(self, **kwargs):
        from apps.controls.demo_setup import configure_demo
        from apps.controls.network import configure_network
        configure_demo()
        center = configure_network()
        self.stdout.write("تم بناء الهيكل." if center else "لا توجد فروع محافظات بعد.")
