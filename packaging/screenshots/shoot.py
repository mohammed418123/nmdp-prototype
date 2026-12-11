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

# (اسم الملف, المستخدم أو None, الرابط, إجراء قبل التصوير)  — كل شاشة تُصوَّر بمقاسي الهاتف والكمبيوتر
SHOTS = [
    ("01-البوابة-العامة", None, "/", None),
    ("02-تحقق-دواء-سليم", None, f"/?q={good_batch.number}", None),
    ("03-تحقق-دواء-مسحوب", None, f"/?q={recalled_batch.number}", None),
    ("04-الدخول", None, "/login/", None),
    ("05-رئيسية-رئيس-القسم", "head", "/home/", None),
    ("06-قائمة-رئيس-القسم-مفتوحة", "head", "/home/", "menu"),
    ("07-رئيسية-المنفذ", "port", "/home/", None),
    ("08-قائمة-المنفذ-مفتوحة", "port", "/home/", "menu"),
    ("09-رئيسية-المالية", "finance", "/home/", None),
    ("10-لوحة-المنشأة", "noor", "/facility/", None),
    ("11-قائمة-المنشأة-مفتوحة", "noor", "/facility/", "menu"),
    ("12-طلب-المنشأة", "noor", f"/facility/app/{noor_app.pk}/", None),
    ("13-حركة-الأدوية", "salam", "/facility/movements/", None),
    ("14-صندوق-المهام", "head", "/staff/", None),
    ("15-تفاصيل-طلب", "head", f"/staff/app/{app_reg.pk}/", None),
    ("16-لجنة-التسجيل", "c1", "/staff/committee/", None),
    ("17-اللوحات-والمؤشرات", "dg", "/staff/dashboard/", None),
    ("18-السجل-الوطني", "head", "/staff/registry/", None),
    ("19-بطاقة-صنف", "head", f"/staff/product/{product.pk}/", None),
    ("20-المنفذ", "port", "/staff/port/", None),
    ("21-شحنة", "port", f"/staff/shipment/{shipment.pk}/", None),
    ("22-المختبر", "lab1", "/staff/lab/", None),
    ("23-عينة", "lab1", f"/staff/sample/{sample.pk}/", None),
    ("24-قرار-سحب", "head", f"/staff/recall/{recall.pk}/" if recall else "/staff/recalls/", None),
    ("25-اليقظة-الدوائية", "pv", "/staff/reports/", None),
    ("26-المخالفات-والغرامات", "head", "/staff/penalties/", None),
    ("27-الضبط-والإتلاف", "head", "/staff/seizures/", None),
    ("28-الشكاوى", "head", "/staff/complaints/", None),
    ("29-سجل-التدقيق", "auditor", "/staff/audit/", None),
    ("30-زيارات-المفتش", "inspector", "/inspector/", None),
]
if cert:
    SHOTS.insert(4, ("04b-شهادة-تسجيل", None, f"/certificate/{cert.code}/", None))
SIZES = {"هاتف": ({"width": 412, "height": 915}, True), "كمبيوتر": ({"width": 1366, "height": 900}, False)}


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
        for size_name, (size, mobile) in SIZES.items():
            for name, user, url, action in SHOTS:
                if action == "menu" and not mobile:
                    continue  # القائمة في الكمبيوتر ظاهرة دائمًا
                ctx = browser.new_context(viewport=size, device_scale_factor=2 if mobile else 1, is_mobile=mobile,
                                          has_touch=mobile, locale="ar")
                page = ctx.new_page()
                if user:
                    page.goto(base + "/login/")
                    page.fill("input[name=username]", user)
                    page.fill("input[name=password]", "demo1234")
                    with page.expect_navigation():
                        page.press("input[name=password]", "Enter")
                page.goto(base + url)
                page.wait_for_load_state("networkidle")
                if action == "menu":
                    page.click("label.burger")
                    page.wait_for_timeout(400)
                    page.screenshot(path=str(out / f"{name}-{size_name}.png"))
                else:
                    page.screenshot(path=str(out / f"{name}-{size_name}.png"), full_page=True)
                # فحص آلي: لا شيء في الصفحة أعرض من الشاشة
                wide = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
                print("shot", name, size_name, "overflow" if wide > 2 else "ok", wide)
                ctx.close()
        # هاتف صغير (عرض 320): فحص فقط، بلا صور — هل يخرج شيء عن عرض الشاشة؟
        for name, user, url, action in SHOTS:
            if action:
                continue
            ctx = browser.new_context(viewport={"width": 320, "height": 640}, is_mobile=True, has_touch=True, locale="ar")
            page = ctx.new_page()
            if user:
                page.goto(base + "/login/")
                page.fill("input[name=username]", user)
                page.fill("input[name=password]", "demo1234")
                with page.expect_navigation():
                    page.press("input[name=password]", "Enter")
            page.goto(base + url)
            page.wait_for_load_state("networkidle")
            wide = page.evaluate("""() => { const W = window.innerWidth; const out = [];
                document.querySelectorAll('body *').forEach(e => { const r = e.getBoundingClientRect();
                  if (r.width && (r.right > W + 2 || r.left < -2) && !e.closest('.side') && getComputedStyle(e).position !== 'fixed')
                    out.push(e.tagName + '.' + e.className + ' ' + Math.round(r.left) + '..' + Math.round(r.right)); });
                return out.slice(0, 5); }""")
            print("small", name, "overflow " + " | ".join(wide) if wide else "ok")
            ctx.close()
        browser.close()


if __name__ == "__main__":
    if sys.argv[1] == "--check":
        check()
    else:
        shoot(sys.argv[1].rstrip("/"), sys.argv[2])
