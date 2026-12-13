"""شاشة الشركات والأصناف التابعة لكل شركة."""
from django.contrib.auth.models import User
from django.test import Client

from apps.core.tests import DemoData
from apps.registry.models import Manufacturer, Product


def login(name):
    c = Client()
    c.force_login(User.objects.get(username=name))
    return c


class Companies(DemoData):
    def test_list_shows_each_company_with_its_item_count(self):
        html = login("reception").get("/staff/companies/").content.decode()
        for m in Manufacturer.objects.all():
            self.assertIn(m.name, html)
        m = Manufacturer.objects.first()
        page = login("reception").get(f"/staff/company/{m.pk}/").content.decode()
        for p in Product.objects.filter(site__manufacturer=m):
            self.assertIn(p.trade_name, page)
        other = Product.objects.exclude(site__manufacturer=m).first()
        if other and other.trade_name not in {p.trade_name for p in Product.objects.filter(site__manufacturer=m)}:
            self.assertNotIn(other.trade_name, page)

    def test_search_finds_company_by_item_name(self):
        p = Product.objects.select_related("site__manufacturer").first()
        html = login("reception").get("/staff/companies/", {"q": p.trade_name}).content.decode()
        self.assertIn(p.site.manufacturer.name, html)

    def test_admin_adds_company_site_and_item_under_review(self):
        c = login("admin")
        agent = Manufacturer.objects.first().agent
        r = c.post("/staff/companies/new/", {"name": "شركة اختبار", "country": "مصر", "agent": agent.pk,
                                             "registered_on": "2026-01-01", "registration_expiry": "2031-01-01"})
        self.assertEqual(r.status_code, 302)
        m = Manufacturer.objects.get(name="شركة اختبار")
        c.post(f"/staff/company/{m.pk}/", {"action": "site", "name": "المصنع 1", "city": "القاهرة", "gmp_expiry": "2028-01-01"})
        site = m.sites.get()
        r = c.post(f"/staff/company/{m.pk}/", {"action": "item", "trade_name": "دواء اختبار", "substance_name": "مادة اختبار جديدة",
                                               "strength": "500 ملغ", "form": "أقراص", "pack": "20 قرص", "site": site.pk,
                                               "gtin": "", "dispense": "rx", "shelf_life_months": 24, "storage": "أقل من 25"})
        self.assertEqual(r.status_code, 302)
        p = Product.objects.get(trade_name="دواء اختبار")
        self.assertEqual(p.status, Product.Status.UNDER_REVIEW)
        self.assertEqual(p.agent, agent)
        self.assertIsNone(p.reg_no)
        # التكرار يُرفض
        r = c.post(f"/staff/company/{m.pk}/", {"action": "item", "trade_name": "دواء اختبار", "substance_name": "مادة اختبار جديدة",
                                               "strength": "500 ملغ", "form": "أقراص", "pack": "20 قرص", "site": site.pk,
                                               "gtin": "", "dispense": "rx", "shelf_life_months": 24, "storage": "أقل من 25"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(Product.objects.filter(trade_name="دواء اختبار").count(), 1)

    def test_only_permitted_staff_can_add(self):
        m = Manufacturer.objects.first()
        c = login("lab1")
        self.assertEqual(c.get("/staff/companies/new/").status_code, 403)
        self.assertEqual(c.post(f"/staff/company/{m.pk}/", {"action": "site", "name": "x", "city": "y",
                                                             "gmp_expiry": "2030-01-01"}).status_code, 403)
        self.assertNotIn("إضافة شركة", c.get("/staff/companies/").content.decode())
