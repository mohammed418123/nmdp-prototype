import os
from django.contrib.auth.models import User
from django.core.management.base import BaseCommand
from django.db import transaction
from .seed_demo import Command as Demo


class Command(BaseCommand):
    help = "تهيئة عرض جديد فقط من دون مسح البيانات"

    @transaction.atomic
    def handle(self, **kwargs):
        if os.environ.get("NMDP_INIT_DEMO") == "1" and not User.objects.exists():
            Demo().build()
