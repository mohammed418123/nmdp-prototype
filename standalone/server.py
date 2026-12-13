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
    """ينشئ الجداول ويحمّل البيانات الوهمية مرة واحدة.

    إذا انقطع تشغيل سابق في منتصفه (إغلاق التطبيق أثناء التجهيز) تبقى قاعدة بيانات ناقصة،
    فنحذفها ونبدأ من جديد بدل أن يتوقف التطبيق.
    """
    from django.core.management import call_command
    from django.db import connections
    db = Path(os.environ["NMDP_DB"])
    done = data_dir / "seeded.ok"
    for attempt in range(2):
        try:
            call_command("migrate", interactive=False, verbosity=0, stdout=io.StringIO())
            if not done.exists():
                call_command("seed_demo", verbosity=0, stdout=io.StringIO())
                done.write_text("1")
            return
        except Exception:
            if attempt or done.exists():
                # Existing databases must never be deleted on an update/migration failure.
                raise
            connections.close_all()
            done.unlink(missing_ok=True)
            for suffix in ("", "-journal", "-wal", "-shm"):
                Path(str(db) + suffix).unlink(missing_ok=True)


def reset(data_dir):
    """يعيد البيانات الوهمية إلى بدايتها."""
    from django.core.management import call_command
    call_command("seed_demo", verbosity=0, stdout=io.StringIO())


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
