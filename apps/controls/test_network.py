"""اختبارات الهيكل: المركز ← الفروع ← المكاتب، نطاق البيانات، التصعيد، التعاميم، اللوحة، والتنقل."""
from django.core.exceptions import ValidationError
from django.test import Client

from apps.core.models import AuditLog
from apps.core.tests import DemoData, U
from . import network as net
from .models import Branch, Circular, Escalation, Posting, Receipt


class Network(DemoData):
    def setUp(self):
        net.configure_network()
        self.center = Branch.objects.get(level="center")
        self.aden = Branch.objects.get(code="ADENTEST")
        self.sample = Branch.objects.get(code="SAMPLE")
        self.port = Branch.objects.get(code="OFADPORT")

    def login(self, name):
        c = Client()
        c.force_login(U(name))
        return c

    def test_structure_is_built_once_and_scopes_follow_it(self):
        net.configure_network()
        self.assertEqual(Branch.objects.filter(level="center").count(), 1)
        self.assertEqual(self.sample.parent, self.center)
        self.assertEqual(self.aden.parent, self.center)
        self.assertEqual(self.port.parent, self.aden)
        self.assertEqual(Posting.objects.filter(user=U("reception")).count(), 1)
        airport = Branch.objects.get(code="OFADAIR")
        self.assertEqual(set(net.units_for(U("reception"))), {self.aden, self.port, airport})
        self.assertEqual(set(net.units_for(U("port"))), {self.port})
        self.assertEqual(net.units_for(U("dg")).count(), Branch.objects.count())
        self.assertFalse(net.units_for(U("noor")).exists())
        self.assertTrue(net.is_center(U("dg")))
        self.assertFalse(net.is_center(U("reception")))
        html = self.login("reception").get("/controls/network/").content.decode()
        self.assertIn(self.aden.name, html)
        self.assertNotIn(self.sample.name, html)

    def test_unit_levels_are_validated(self):
        with self.assertRaises(ValidationError):
            Branch(name="مكتب بلا فرع", code="LOOSE", level="office", area=self.aden.area, address="x").full_clean()
        with self.assertRaises(ValidationError):
            Branch(name="مركز ثان", code="HQ2", level="center", area=self.aden.area, address="x").full_clean()
        with self.assertRaises(ValidationError):
            Branch(name="فرع تحت مكتب", code="BAD", level="branch", parent=self.port, area=self.aden.area,
                   address="x").full_clean()

    def test_branch_escalates_and_center_decides(self):
        c = self.login("reception")
        r = c.post("/controls/escalations/", dict(branch=self.aden.pk, kind="closure", subject="إغلاق صيدلية مخالفة",
                                                  body="محضر تفتيش يثبت بيع أدوية مهربة"))
        self.assertEqual(r.status_code, 302)
        e = Escalation.objects.get()
        self.assertTrue(e.number.startswith("ESC-"))
        self.assertEqual(e.state, "pending")
        self.assertEqual(c.post(f"/controls/escalations/{e.pk}/", dict(action="approve", note="x")).status_code, 403)
        boss = self.login("dg")
        self.assertContains(boss.get("/controls/tasks/"), "إغلاق صيدلية مخالفة")
        boss.post(f"/controls/escalations/{e.pk}/", dict(action="return", note="أرفق صورة المحضر"))
        e.refresh_from_db()
        self.assertEqual(e.state, "returned")
        self.assertContains(c.get("/controls/tasks/"), "أُعيدت إليك")
        c.post(f"/controls/escalations/{e.pk}/", dict(action="resubmit", body="المحضر رقم 12 مرفق"))
        e.refresh_from_db()
        self.assertEqual(e.state, "pending")
        boss.post(f"/controls/escalations/{e.pk}/", dict(action="approve", note="يعتمد الإغلاق المؤقت"))
        e.refresh_from_db()
        self.assertEqual((e.state, e.decided_by), ("approved", U("dg")))
        self.assertTrue(AuditLog.objects.filter(action__startswith="قرار المركز", object_id=str(e.pk)).exists())

    def test_branch_staff_only_see_their_units(self):
        other = net.raise_escalation(U("head"), self.sample, "other", "موضوع فرع آخر", "تفاصيل")
        c = self.login("reception")
        self.assertEqual(c.get(f"/controls/escalations/{other.pk}/").status_code, 404)
        self.assertNotContains(c.get("/controls/escalations/"), "موضوع فرع آخر")
        self.assertContains(self.login("dg").get("/controls/escalations/"), "موضوع فرع آخر")
        self.assertEqual(self.login("noor").get("/controls/escalations/").status_code, 403)

    def test_recall_reaches_branches_and_each_unit_confirms(self):
        recall = Circular.objects.get(kind="recall")
        self.assertTrue(recall.source.startswith("RCL-"))
        c = self.login("reception")
        self.assertContains(c.get("/controls/tasks/"), recall.title)
        r = c.post("/controls/circulars/", dict(action="ack", circular=recall.pk, unit=self.aden.pk,
                                                next="/controls/tasks/"))
        self.assertRedirects(r, "/controls/tasks/", fetch_redirect_response=False)
        self.assertTrue(Receipt.objects.filter(circular=recall, unit=self.aden).exists())
        self.assertNotContains(c.get("/controls/tasks/"), recall.title)
        self.assertEqual(c.post("/controls/circulars/", dict(action="ack", circular=recall.pk,
                                                             unit=self.sample.pk)).status_code, 404)
        self.assertContains(self.login("dg").get(f"/controls/circulars/{recall.pk}/"), "استلم")

    def test_center_targets_circulars(self):
        boss = self.login("dg")
        boss.post("/controls/circulars/", dict(action="publish", kind="urgent", title="تعميم لفرع العاصمة فقط",
                                               body="نص", targets=[self.sample.pk]))
        c = Circular.objects.get(title="تعميم لفرع العاصمة فقط")
        self.assertFalse(c.everyone)
        reception = self.login("reception")
        self.assertNotContains(reception.get("/controls/circulars/"), c.title)
        self.assertEqual(reception.get(f"/controls/circulars/{c.pk}/").status_code, 404)
        self.assertEqual(reception.post("/controls/circulars/", dict(action="publish", kind="notice", title="t",
                                                                     body="b")).status_code, 403)

    def test_board_for_center_leadership(self):
        r = self.login("dg").get("/controls/network/board/")
        self.assertContains(r, "خريطة المحافظات")
        self.assertContains(r, "أرخبيل سقطرى")
        self.assertContains(r, self.port.name)
        self.assertEqual(self.login("reception").get("/controls/network/board/").status_code, 403)

    def test_menus_back_button_and_tasks(self):
        dg = self.login("dg").get("/home/").content.decode()
        self.assertIn("لوحة الفروع", dg)
        self.assertIn("مهامي", dg)
        reception = self.login("reception")
        home = reception.get("/home/").content.decode()
        self.assertIn("مهامي", home)
        self.assertNotIn("لوحة الفروع", home)
        self.assertNotIn("data-back", home)
        self.assertIn("data-back", reception.get("/controls/escalations/").content.decode())
        self.assertRedirects(self.login("noor").get("/controls/tasks/"), "/facility/", fetch_redirect_response=False)
        self.assertNotIn("التصعيد للمركز", self.login("c1").get("/home/").content.decode())


class Services(DemoData):
    def test_public_service_guide(self):
        c = Client()
        self.assertContains(c.get("/controls/services/"), "إذن استيراد")
        page = c.get("/controls/services/IMP/")
        self.assertContains(page, "طلب كتابي ببيانات الشحنة")
        self.assertContains(page, "/login/?next=/facility/apply/IMP/")
        self.assertContains(c.get("/controls/services/TRN/"), "تصريح نقل")
        self.assertEqual(c.get("/controls/services/XYZ/").status_code, 404)
        noor = Client()
        noor.force_login(U("noor"))
        self.assertContains(noor.get("/controls/services/IMP/"), 'href="/facility/apply/IMP/"')
        form = noor.get("/facility/apply/IMP/").content.decode()
        self.assertIn('class="card wizard"', form)
        self.assertIn('data-step="المراجعة والحفظ"', form)
