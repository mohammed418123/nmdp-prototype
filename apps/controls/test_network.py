"""اختبارات الهيكل: المركز ← الفروع ← المكاتب، نطاق البيانات، التصعيد، التعاميم، اللوحة، والتنقل."""
from django.core.exceptions import ValidationError
from django.test import Client

from apps.core.models import AuditLog
from apps.core.tests import DemoData, U
from . import network as net
from .models import Branch, Circular, Escalation, Posting, Receipt


class NetworkBase(DemoData):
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


class Network(NetworkBase):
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
        self.assertContains(r, "خريطة الفروع")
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


class CenterAndBranches(NetworkBase):
    """المركز له كل الصلاحيات، والفرع يتبعه ويعمل في حدود وحداته وما يمنحه المركز."""

    def test_center_screens_are_closed_to_branch_staff(self):
        reception, dg = self.login("reception"), self.login("dg")
        for url in ("/staff/dashboard/", "/staff/audit/", "/controls/network/permissions/", "/controls/network/board/"):
            with self.subTest(url=url):
                self.assertEqual(reception.get(url).status_code, 403)
        self.assertEqual(dg.get("/staff/dashboard/").status_code, 200)
        self.assertEqual(dg.get("/controls/network/permissions/").status_code, 200)

    def test_menus_follow_the_hierarchy(self):
        branch = self.login("reception").get("/controls/tasks/").content.decode()
        self.assertIn("التواصل مع المركز", branch)
        self.assertIn("الرفع إلى المركز", branch)
        self.assertNotIn("اللوحات والمؤشرات", branch)
        self.assertNotIn("صلاحيات الوحدات", branch)
        center = self.login("dg").get("/controls/tasks/").content.decode()
        for label in ("قيادة الهيئة", "طلبات الفروع للمركز", "صلاحيات الوحدات", "لوحة الفروع", "اللوحات والمؤشرات"):
            self.assertIn(label, center)

    def test_each_position_has_its_own_ordered_menu(self):
        import re

        def menu(name):
            html = self.login(name).get("/controls/tasks/").content.decode()
            side = re.search(r'<aside class="side".*?</aside>', html, re.S).group(0)
            groups = re.findall(r'<div class="glabel">([^<]+)</div>', side)
            items = re.findall(r'<a class="nl[^"]*" href="[^"]+"[^>]*>.*?<span>([^<]+)</span>', side, re.S)
            return groups, items

        groups, items = menu("dg")
        self.assertEqual(groups[:3], ["قيادة الهيئة", "التسجيل والتسعير", "الاستيراد والجودة"])
        self.assertEqual(items[:6], ["الرئيسية", "مهامي", "لوحة الفروع", "اللوحات والمؤشرات", "طلبات الفروع للمركز", "التعاميم"])
        self.assertEqual(groups[-1], "إدارة النظام")
        branch_groups, branch_items = menu("reception")
        self.assertEqual(branch_groups[0], "الاستقبال")
        self.assertIn("التواصل مع المركز", branch_groups)
        self.assertNotEqual(items, branch_items)
        from .models import Posting
        Posting.objects.filter(user=U("head")).update(unit=self.aden, scope="unit")
        manager_groups, manager_items = menu("head")
        self.assertEqual(manager_groups[0], "أعمال الفرع")
        self.assertNotIn("لجنة التسجيل", manager_items)
        self.assertIn("الرفع إلى المركز", manager_items)

    def test_branch_sees_only_its_governorate(self):
        from apps.core.models import Establishment
        outside = Establishment.objects.exclude(governorate=self.aden.area).first()
        self.assertEqual(self.login("reception").get(f"/staff/establishment/{outside.pk}/").status_code, 404)
        self.assertEqual(self.login("dg").get(f"/staff/establishment/{outside.pk}/").status_code, 200)
        from .service import grants
        self.assertFalse(grants(U("reception")).filter(branch=self.sample).exists())

    def test_center_assigns_staff_and_grants_within_their_unit(self):
        from .service import grants
        dg = self.login("dg")
        base = dict(action="grant", **{"g-user": U("reception").pk, "g-start": "2026-01-01", "g-end": "2099-01-01",
                                       "g-reference": "قرار تفويض 5", "g-create": "on"})
        r = dg.post("/controls/network/permissions/", {**base, "g-unit": self.sample.pk})
        self.assertContains(r, "خارج جهة عمل الموظف")
        dg.post("/controls/network/permissions/", {**base, "g-unit": self.aden.pk})
        self.assertTrue(grants(U("reception")).filter(branch=self.aden, create=True).exists())
        r = dg.post("/controls/network/permissions/", {"action": "posting", "p-user": U("reception").pk,
                                                        "p-unit": self.aden.pk, "p-scope": "national",
                                                        "p-reference": "قرار"})
        self.assertContains(r, "النطاق الوطني لموظفي المركز الرئيسي فقط")
        self.assertEqual(self.login("head").post("/controls/network/permissions/", {**base, "g-unit": self.aden.pk}).status_code, 403)

    def test_only_center_leadership_decides(self):
        e = net.raise_escalation(U("reception"), self.aden, "destruction", "إتلاف كمية منتهية", "تفاصيل")
        self.assertEqual(self.login("lab1").post(f"/controls/escalations/{e.pk}/", dict(action="approve", note="x")).status_code, 403)
        self.login("head").post(f"/controls/escalations/{e.pk}/", dict(action="approve", note="يعتمد"))
        e.refresh_from_db()
        self.assertEqual(e.state, "approved")


class ExecutiveHome(NetworkBase):
    def test_director_home_shows_decisions_map_and_follow_up_only(self):
        html = self.login("dg").get("/home/").content.decode()
        for text in ("يحتاج قرارك", 'class="pinmap"', "مؤشرات الهيئة", "متابعة الفروع", f"/controls/network/unit/{self.aden.pk}/"):
            self.assertIn(text, html)
        for text in ("شحنات لم يُبت فيها", "عينات ونتائج تنتظر", "معاينة النماذج", "مركز التحكم"):
            self.assertNotIn(text, html)
        side = html.split('<aside class="side"')[1].split("</aside>")[0]
        self.assertNotIn("شحنات لم يُبت فيها", side)
        head = self.login("head").get("/home/").content.decode()
        self.assertIn("ما ينتظرك الآن", head)
        self.assertNotIn("يحتاج قرارك", head)


class UnitPage(NetworkBase):
    def test_center_opens_any_branch_and_branch_only_its_own(self):
        from datetime import timedelta
        from django.utils import timezone
        e = net.raise_escalation(U("reception"), self.aden, "closure", "إغلاق مخزن", "تفاصيل")
        Escalation.objects.filter(pk=e.pk).update(created=timezone.now() - timedelta(days=5))
        dg = self.login("dg")
        page = dg.get(f"/controls/network/unit/{self.aden.pk}/")
        for text in ("موظف استقبال فرع عدن", "إغلاق مخزن", "مكتب ميناء عدن", "ينتظر أكثر من ثلاثة أيام"):
            self.assertContains(page, text)
        board = dg.get("/controls/network/board/").content.decode()
        self.assertIn('class="pinmap"', board)
        import re
        spots = re.findall(r'style="left:([^%]*)%;top:([^%]*)%"', board)
        self.assertTrue(spots)
        for x, y in spots:  # أرقام بنقطة عشرية يفهمها المتصفح، وليست بالفاصلة العربية
            self.assertTrue(0 < float(x) < 100 and 0 < float(y) < 100, (x, y))
        self.assertIn("ينتظر أكثر من ثلاثة أيام", board)
        home = dg.get("/home/").content.decode()
        self.assertIn("تنبيهات الفروع", home)
        Branch.objects.filter(pk=self.sample.pk).update(is_closed=True)
        board = dg.get("/controls/network/board/").content.decode()
        pins = board.split('class="pinmap"')[1].split('class="pinpop')[0]
        self.assertNotIn(f"/controls/network/unit/{self.sample.pk}/", pins)
        self.assertIn(f"/controls/network/unit/{self.aden.pk}/", pins)
        reception = self.login("reception")
        self.assertEqual(reception.get(f"/controls/network/unit/{self.aden.pk}/").status_code, 200)
        self.assertEqual(reception.get(f"/controls/network/unit/{self.sample.pk}/").status_code, 404)


class StopUnit(NetworkBase):
    def test_director_stops_and_restarts_a_branch_from_its_page(self):
        url = f"/controls/network/unit/{self.aden.pk}/"
        dg = self.login("dg")
        self.assertContains(dg.get(url), "إيقاف الوحدة")
        self.assertContains(dg.get("/home/"), "إيقاف الفرع")
        self.assertEqual(self.login("reception").post(url, dict(action="stop", reason="x")).status_code, 403)
        dg.post(url, dict(action="stop", reason="نقص الكادر"))
        self.aden.refresh_from_db()
        self.assertTrue(self.aden.is_closed)
        self.assertEqual(self.aden.closed_by, U("dg"))
        self.assertTrue(AuditLog.objects.filter(action="إيقاف وحدة", object_id=str(self.aden.pk)).exists())
        self.assertContains(dg.get(url), "إعادة تشغيل الوحدة")
        home = dg.get("/home/")
        self.assertEqual(home["Cache-Control"], "no-store")
        pins = home.content.decode().split('class="pinmap"')[1].split('class="pinpop')[0]
        for unit in (self.aden, self.port):  # الفرع الموقوف ومكاتبه لا تظهر في الخريطة
            self.assertNotIn(f"/controls/network/unit/{unit.pk}/", pins)
        self.assertIn(f"/controls/network/unit/{self.sample.pk}/", pins)
        dg.post(url, dict(action="start", reason="اكتمل الكادر"))
        self.aden.refresh_from_db()
        self.assertFalse(self.aden.is_closed)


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
