"""المهام اليومية المجدولة (في التشغيل الفعلي عبر Celery Beat):
- BR-10: إغلاق الطلبات التي تجاوزت مهلة رد المنشأة.
- EST-07: تنبيهات انتهاء التراخيص قبل 90 و30 و7 أيام.
"""

from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.core.models import Establishment
from apps.supply.models import Alert
from apps.workflow.services import close_overdue_replies


class Command(BaseCommand):
    help = "تشغيل المهام اليومية: إغلاق الطلبات المتأخرة وتنبيهات التراخيص"

    def handle(self, *args, **opts):
        closed = close_overdue_replies()
        self.stdout.write(f"أُغلق {len(closed)} طلبًا لعدم رد المنشأة خلال المهلة.")
        today = timezone.localdate()
        n = 0
        for days in settings.NMDP["LICENSE_ALERT_DAYS"]:
            for e in Establishment.objects.filter(license_expiry=today + timedelta(days=days)):
                Alert.objects.create(kind=Alert.Kind.LICENSE, establishment=e,
                                     message=f"ترخيص {e.name} ينتهي بعد {days} يومًا ({e.license_expiry:%Y/%m/%d}).")
                n += 1
        self.stdout.write(f"صدر {n} تنبيه انتهاء ترخيص.")
