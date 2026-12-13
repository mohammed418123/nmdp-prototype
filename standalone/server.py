"""تشغيل النظام كاملًا على جهاز واحد دون خادم خارجي (نسختا ويندوز وأندرويد).

ينشئ قاعدة بيانات SQLite في مجلد بيانات المستخدم، ويحمّل البيانات الوهمية عند أول تشغيل،
ثم يشغّل الخادم على 127.0.0.1 فقط، فلا يصل إليه أحد من خارج الجهاز.
"""

import io
import os
import socket
import sys
import threading
from pathlib import Path


def prepare(data_dir):
    data_dir = Path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    os.environ["NMDP_DB"] = str(data_dir / "nmdp.sqlite3")
    os.environ["NMDP_STANDALONE"] = "1"
    os.environ["DJANGO_DEBUG"] = "0"
    secret = data_dir / "secret.key"
    if not secret.exists():
        secret.write_text(os.urandom(32).hex())
    os.environ["DJANGO_SECRET_KEY"] = secret.read_text()
    import django
    django.setup()
    with _LOCK:
        _migrate_and_seed(data_dir)
    from apps.registry.reference_sync import start_auto_sync
    start_auto_sync()


_LOCK = threading.Lock()


def _migrate_and_seed(data_dir):
    """لا تحذف قاعدة موجودة عند فشل الترحيل أو غياب علامة التهيئة."""
    from django.core.management import call_command
    from django.contrib.auth.models import User
    call_command("migrate", interactive=False, verbosity=0, stdout=io.StringIO())
    done = data_dir / "seeded.ok"
    if not done.exists():
        if not User.objects.exists():
            from apps.core.management.commands.seed_demo import Command
            from django.db import transaction
            with transaction.atomic():
                Command().build()
        done.write_text("1")
    # Upgrade the bundled demo without flushing existing records.
    marker = data_dir / "demo-branches-38.ok"
    if not marker.exists():
        from apps.controls.models import Branch
        if Branch.objects.filter(code__in=["SAMPLE","ADENTEST"]).exists():
            from apps.controls.demo_setup import configure_demo
            configure_demo()
            marker.write_text("1")
    from apps.controls.demo_setup import configure_permit_training
    configure_permit_training()
    _network()


def _network():
    """هيكل المركز والفروع للعرض. لا يمنع فشله تشغيل التطبيق."""
    try:
        from apps.controls.network import configure_network
        configure_network()
    except Exception:  # noqa: BLE001
        import logging
        logging.getLogger(__name__).exception("تعذر بناء هيكل المركز والفروع")


def reset(data_dir):
    """يعيد البيانات الوهمية إلى بدايتها."""
    from django.core.management import call_command
    call_command("seed_demo", verbosity=0, stdout=io.StringIO())
    from apps.controls.demo_setup import configure_demo, configure_permit_training
    configure_demo()
    configure_permit_training()
    _network()


def free_port(preferred=8765):
    for port in (preferred, 0):
        s = socket.socket()
        try:
            s.bind(("127.0.0.1", port))
            return s.getsockname()[1]
        except OSError:
            continue
        finally:
            s.close()
    raise RuntimeError("لا يوجد منفذ متاح")


def start(port, background=True):
    from waitress import serve
    from config.wsgi import application

    def run():
        serve(application, host="127.0.0.1", port=port, threads=6, _quiet=True)

    if background:
        t = threading.Thread(target=run, daemon=True)
        t.start()
        return t
    run()


def wait_ready(port, timeout=30):
    import time
    end = time.time() + timeout
    while time.time() < end:
        try:
            socket.create_connection(("127.0.0.1", port), timeout=1).close()
            return True
        except OSError:
            time.sleep(0.2)
    return False
