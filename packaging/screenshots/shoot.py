"""يصوّر الشاشات الرئيسية للنظام بالبيانات الوهمية.

الاستخدام: python packaging/screenshots/shoot.py <base_url> <out_dir>   (يحتاج playwright)
          python packaging/screenshots/shoot.py --check                 (يتحقق من الصفحات فقط)
"""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
import django  # noqa: E402

django.setup()
from apps.supply.models import Batch, Recall, Sample, Shipment  # noqa: E402
from apps.workflow.models import Application, Certificate  # noqa: E402
from apps.registry.models import Product  # noqa: E402

app_reg = Application.objects.filter(service="REG").order_by("-pk").first() or Application.objects.first()
recall = Recall.objects.first()
cert = Certificate.objects.first()
noor_app = Application.objects.filter(establishment__name__contains="النور").first() or app_reg
product = Product.objects.first()
shipment = Shipment.objects.first()
sample = Sample.objects.first()
recalled_batch = recall.batch if recall else Batch.objects.first()
good_batch = Batch.objects.exclude(pk=recalled_batch.pk).first()

# (اسم الملف, المستخدم أو None, الرابط, عرض الجوال؟)
SHOTS = [
    ("01-البوابة-العامة", None, "/", False),
    ("02-التحقق-من-دواء-سليم", None, f"/?q={good_batch.number}", False),
    ("03-التحقق-من-دواء-مسحوب", None, f"/?q={recalled_batch.number}", False),
    ("05-الدخول", None, "/login/", False),
    ("06-بوابة-المنشأة", "noor", "/facility/", False),
    ("07-طلب-المنشأة", "noor", f"/facility/app/{noor_app.pk}/", False),
    ("08-حركة-الأدوية-للمخزن", "salam", "/facility/movements/", False),
    ("09-صندوق-المهام", "head", "/staff/", False),
    ("10-تفاصيل-طلب-عند-الهيئة", "head", f"/staff/app/{app_reg.pk}/", False),
    ("11-لجنة-التسجيل", "c1", "/staff/committee/", False),
    ("12-لوحة-المدير-التنفيذي", "dg", "/staff/dashboard/", False),
    ("13-سجل-الأدوية", "head", "/staff/registry/", False),
    ("14-بطاقة-صنف", "head", f"/staff/product/{product.pk}/", False),
    ("15-التسعير", "head", "/staff/pricing/", False),
    ("16-المنفذ", "port", "/staff/port/", False),
    ("17-شحنة", "port", f"/staff/shipment/{shipment.pk}/", False),
    ("18-المختبر", "lab1", "/staff/lab/", False),
    ("19-عينة", "lab1", f"/staff/sample/{sample.pk}/", False),
    ("20-تشغيلة-مسحوبة", "head", f"/staff/batch/{recalled_batch.pk}/", False),
    ("21-قرار-السحب", "head", f"/staff/recall/{recall.pk}/" if recall else "/staff/recalls/", False),
    ("22-اليقظة-الدوائية", "pv", "/staff/reports/", False),
    ("23-سجل-التدقيق", "auditor", "/staff/audit/", False),
    ("24-المفتش-على-الجوال", "inspector", "/inspector/", True),
    ("25-البوابة-على-الجوال", None, f"/?q={recalled_batch.number}", True),
]
if cert:
    SHOTS.insert(5, ("05b-شهادة-تسجيل", None, f"/certificate/{cert.code}/", False))


def check():
    from django.test import Client
    bad = 0
    for name, user, url, _ in SHOTS:
        c = Client()
        if user:
            c.login(username=user, password="demo1234")
        r = c.get(url, HTTP_HOST="127.0.0.1")
        print(r.status_code, name, url)
        bad += r.status_code != 200
    sys.exit(1 if bad else 0)


def shoot(base, out):
    from playwright.sync_api import sync_playwright
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for name, user, url, mobile in SHOTS:
            size = {"width": 412, "height": 915} if mobile else {"width": 1366, "height": 900}
            ctx = browser.new_context(viewport=size, device_scale_factor=2 if mobile else 1, is_mobile=mobile, has_touch=mobile, locale="ar")
            page = ctx.new_page()
            if user:
                page.goto(base + "/login/")
                page.fill("input[name=username]", user)
                page.fill("input[name=password]", "demo1234")
                with page.expect_navigation():
                    page.press("input[name=password]", "Enter")
            page.goto(base + url)
            page.wait_for_load_state("networkidle")
            page.screenshot(path=str(out / f"{name}.png"), full_page=True)
            print("shot", name)
            ctx.close()
        browser.close()


if __name__ == "__main__":
    if sys.argv[1] == "--check":
        check()
    else:
        shoot(sys.argv[1].rstrip("/"), sys.argv[2])
