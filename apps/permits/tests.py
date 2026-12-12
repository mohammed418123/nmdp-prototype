"""اختبارات تصاريح النقل: الدورة الكاملة، الصلاحيات في الشاشات والواجهة البرمجية، الكميات، الاستيراد، الباركود، التحقق والإلغاء."""
import io
import zipfile

from django.contrib.auth.models import User
from django.test import Client

from apps.core.tests import DemoData
from apps.docs.models import IssuedDocument
from apps.supply.models import Batch

from . import services as svc
from .models import PermitItem, TransportPermit as T


def U(n):
    return User.objects.get(username=n)


def login(n):
    c = Client()
    c.force_login(U(n))
    return c


class PermitFlow(DemoData):
    def new_request(self, user="noor", items=(("B2405", 20, 2),)):
        c = login(user)
        est = U(user).profile.establishment
        from apps.core.models import Establishment
        salam = Establishment.objects.get(name="مخزن السلام للأدوية")
        from .models import Driver, Vehicle
        r = c.post("/permits/new/", {"use": "single", "subject": "نقل أدوية", "receiver": salam.pk, "from_place": "أمانة العاصمة",
                                     "to_place": "أمانة العاصمة", "goods_type": "أدوية", "cartons": 3, "valid_days": 5,
                                     "vehicle": Vehicle.objects.filter(owner=est).first().pk,
                                     "driver": Driver.objects.filter(establishment=est).first().pk, "invoice_no": "INV-T1"})
        self.assertEqual(r.status_code, 302, r.content.decode()[:2000])
        p = T.objects.order_by("-pk").first()
        data = {}
        for i, (num, q, b) in enumerate(items, 1):
            bt = Batch.objects.get(number=num)
            data.update({f"f-{i}-trade_name": bt.product.trade_name, f"f-{i}-batch_no": num, f"f-{i}-qty": q, f"f-{i}-bonus": b})
        c.post(f"/permits/{p.pk}/items/", data)
        return c, p

    def test_full_cycle_issue_verify_cancel(self):
        c, p = self.new_request()
        it = p.items.get()
        self.assertTrue(it.product_id and it.batch_id, "يكمل النظام الصنف والتشغيلة من السجل")
        self.assertEqual(it.total, 22)
        c.post(f"/permits/{p.pk}/", {"op": "submit"})
        p.refresh_from_db()
        self.assertEqual(p.status, T.Status.SUBMITTED)
        self.assertTrue(p.request_no)
        login("reception").post(f"/permits/{p.pk}/", {"op": "receive"})
        login("reviewer1").post(f"/permits/{p.pk}/", {"op": "refer"})
        p.refresh_from_db()
        self.assertEqual(p.status, T.Status.AWAITING_APPROVAL)
        # المقيّم لا يعتمد
        login("reviewer1").post(f"/permits/{p.pk}/", {"op": "approve"})
        p.refresh_from_db()
        self.assertEqual(p.status, T.Status.AWAITING_APPROVAL)
        login("dg").post(f"/permits/{p.pk}/", {"op": "approve"})
        p.refresh_from_db()
        self.assertEqual(p.status, T.Status.ISSUED)
        self.assertTrue(p.number.startswith("TRN/"))
        d = p.document
        self.assertTrue(bytes(d.pdf).startswith(b"%PDF"))
        self.assertTrue(zipfile.is_zipfile(io.BytesIO(bytes(d.docx))))
        # التحقق العام: بيانات محدودة
        pub = Client().get(f"/v/{d.token}").content.decode()
        self.assertIn("المستند صحيح وساري", pub)
        self.assertNotIn("INV-T1", pub)
        # المنشأة تنزل PDF ولا تنزل Word
        from unittest.mock import patch
        with patch.dict("os.environ", {"NMDP_ANDROID": "1"}):
            download = c.get(f"/permits/{p.pk}/file.pdf")
        self.assertEqual(download.status_code, 200)
        self.assertEqual(download["Content-Type"], "application/pdf")
        self.assertTrue(download["Content-Disposition"].startswith("attachment;"))
        self.assertEqual(int(download["Content-Length"]), len(download.content))
        self.assertEqual(download.content, bytes(d.pdf))
        self.assertEqual(c.get(f"/permits/{p.pk}/file.docx").status_code, 403)
        # المستند لا يعدل ولا يحذف
        d.pdf = b"x"
        with self.assertRaises(ValueError):
            d.save()
        with self.assertRaises(ValueError):
            IssuedDocument.objects.get(pk=d.pk).delete()
        # الإلغاء بسبب يظهر في صفحة التحقق
        login("dg").post(f"/permits/{p.pk}/", {"op": "cancel", "reason": "اختبار"})
        p.refresh_from_db()
        self.assertEqual(p.status, T.Status.CANCELLED)
        self.assertIn("المستند ملغى", Client().get(f"/v/{d.token}").content.decode())

    def test_suspended_permit_shows_in_verification(self):
        p = T.objects.get(status=T.Status.IN_EXECUTION)
        login("dg").post(f"/permits/{p.pk}/", {"op": "suspend", "reason": "تحقيق"})
        html = Client().get(f"/v/{p.document.token}").content.decode()
        self.assertIn("موقوف", html)
        self.assertNotIn("المستند صحيح وساري", html)

    def test_extend_reissues_and_cancels_previous(self):
        p = T.objects.get(status=T.Status.IN_EXECUTION)
        old = p.document
        until = p.valid_until
        login("dg").post(f"/permits/{p.pk}/", {"op": "extend", "days": 3, "reason": "تأخر الشحن"})
        p.refresh_from_db()
        old.refresh_from_db()
        self.assertNotEqual(p.document_id, old.pk)
        self.assertTrue(old.cancelled_at)
        self.assertEqual((p.valid_until - until).days, 3)

    def test_quantity_above_sender_balance_blocks_approval(self):
        c, p = self.new_request(items=(("B2405", 999999, 0),))
        svc.transition(U("noor"), p, "submit")
        svc.transition(U("reception"), p, "receive")
        with self.assertRaises(svc.PermitError):
            svc.transition(U("reviewer1"), p, "refer")

    def test_duplicate_invoice_blocked(self):
        c, p = self.new_request()
        p.invoice_no = "F-9101"  # مستخدمة في التصريح الساري
        p.save()
        self.assertTrue(any("الفاتورة" in x for x in svc.check_items(p)))

    def test_facility_staff_saves_draft_but_cannot_submit(self):
        c, p = self.new_request(user="noor_staff")
        c.post(f"/permits/{p.pk}/", {"op": "submit"})
        p.refresh_from_db()
        self.assertEqual(p.status, T.Status.DRAFT)

    def test_other_facility_cannot_see(self):
        p = T.objects.filter(sender__name="شركة النور للأدوية").first()
        self.assertEqual(login("wadi").get(f"/permits/{p.pk}/").status_code, 404)

    def test_api_enforces_same_rules(self):
        p = T.objects.get(status=T.Status.AWAITING_APPROVAL)
        r = login("reviewer1").post(f"/permits/api/{p.pk}/approve/")
        self.assertEqual(r.status_code, 403)
        r = login("dg").post(f"/permits/api/{p.pk}/approve/")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["status"], "issued")
        self.assertEqual(Client().get("/permits/api/").status_code, 401)

    def test_excel_csv_import_with_arabic_headers_and_large_permit(self):
        c, p = self.new_request()
        rows = ["الاسم التجاري,رقم التشغيلة,تاريخ الانتهاء,الكمية,الكمية المجانية,الوحدة"]
        rows += [f"صنف تجريبي {i},LOT{i},2028-01-31,{i},1,علبة" for i in range(1, 251)]
        f = io.BytesIO(("\n".join(rows)).encode("utf-8-sig"))
        f.name = "items.csv"
        c.post(f"/permits/{p.pk}/items/", {"op": "import", "file": f, "replace": "on"})
        self.assertEqual(p.items.count(), 250)
        n, total = p.totals()
        self.assertEqual(total, sum(range(1, 251)) + 250)
        it = p.items.get(trade_name="صنف تجريبي 7")
        self.assertEqual(str(it.exp_date), "2028-01-31")
        self.assertEqual(it.unit, "علبة")
        # كل صنف غير مسجل يُعلَّم للمراجعة
        svc.check_items(p)
        self.assertFalse(PermitItem.objects.get(pk=it.pk).verified)
        # الكشف الكبير يصدر في ملحق بعدة صفحات
        ctx_doc = svc.permit_context(p, {})
        self.assertEqual(len(ctx_doc["items"]), 250)

    def test_gs1_barcode(self):
        g = svc.parse_gs1("(01)06291100000123(17)290131(10)AB12")
        self.assertEqual(g, {"gtin": "06291100000123", "exp_date": "2029-01-31", "batch": "AB12"})
        g = svc.parse_gs1("0106291100000123172901311OAB")
        self.assertEqual(g.get("gtin"), "06291100000123")

    def test_field_verification_and_execution(self):
        p = T.objects.get(status=T.Status.IN_EXECUTION)
        c = login("inspector")
        html = c.get("/permits/verify/", {"q": p.number}).content.decode()
        self.assertIn("التصريح ساري", html)
        self.assertIn(p.driver.id_no, html)
        c.post(f"/permits/{p.pk}/", {"op": "execute", "place": "نقطة اختبار", "final": "1"})
        p.refresh_from_db()
        self.assertEqual(p.status, T.Status.EXECUTED)

    def test_every_role_menu_has_no_forbidden_links(self):
        import re
        for u in User.objects.filter(profile__isnull=False):
            c = Client()
            c.force_login(u)
            html = c.get("/home/", follow=True).content.decode()
            for url in set(re.findall(r'href="(/(?:permits|system|documents)/[^"#?]*)"', html)):
                self.assertNotEqual(c.get(url).status_code, 403, (u.username, url))
