"""الشركات المحلية ومصانعها في الخارج أو الداخل، وأصناف كل مصنع."""
from django.contrib.auth.models import User
from django.test import Client

from apps.core.models import Establishment
from apps.core.tests import DemoData
from apps.registry.models import Manufacturer, Product


def login(name):
    c = Client()
    c.force_login(User.objects.get(username=name))
    return c


class Companies(DemoData):
    def test_list_shows_local_companies_not_factories(self):
        html = login("reception").get("/staff/companies/").content.decode()
        for e in Establishment.objects.filter(principals__isnull=False).distinct():
            self.assertIn(e.name, html)
        self.assertNotIn("صيدلية الحكمة", html)

    def test_company_page_groups_items_under_each_factory(self):
        m = Manufacturer.objects.exclude(country="اليمن").first()
        e = m.agent
        page = login("reception").get(f"/staff/company/{e.pk}/").content.decode()
        for f in Manufacturer.objects.filter(agent=e):
            self.assertIn(f.name, page)
        self.assertIn("مصنع في الخارج", page)
        for p in Product.objects.filter(agent=e):
            self.assertIn(p.trade_name, page)
        fpage = login("reception").get(f"/staff/factory/{m.pk}/").content.decode()
        self.assertIn(e.name, fpage)

    def test_search_finds_company_by_item_or_factory(self):
        p = Product.objects.select_related("site__manufacturer", "agent").first()
        html = login("reception").get("/staff/companies/", {"q": p.trade_name}).content.decode()
        self.assertIn(p.agent.name, html)
        html = login("reception").get("/staff/companies/", {"q": p.site.manufacturer.name}).content.decode()
        self.assertIn(p.site.manufacturer.agent.name, html)

    def test_admin_adds_factory_site_and_item_under_company(self):
        c = login("admin")
        e = Manufacturer.objects.first().agent
        r = c.post(f"/staff/company/{e.pk}/", {"name": "مصنع اختبار", "country": "الهند",
                                               "registered_on": "2026-01-01", "registration_expiry": "2031-01-01"})
        self.assertEqual(r.status_code, 302)
        m = Manufacturer.objects.get(name="مصنع اختبار")
        self.assertEqual(m.agent, e)
        c.post(f"/staff/factory/{m.pk}/", {"action": "site", "name": "المصنع 1", "city": "مومباي", "gmp_expiry": "2028-01-01"})
        site = m.sites.get()
        item = {"action": "item", "trade_name": "دواء اختبار", "substance_name": "مادة اختبار جديدة", "strength": "500 ملغ",
                "form": "أقراص", "pack": "20 قرص", "site": site.pk, "gtin": "", "dispense": "rx", "shelf_life_months": 24,
                "storage": "أقل من 25"}
        self.assertEqual(c.post(f"/staff/factory/{m.pk}/", item).status_code, 302)
        p = Product.objects.get(trade_name="دواء اختبار")
        self.assertEqual((p.status, p.agent, p.reg_no), (Product.Status.UNDER_REVIEW, e, None))
        self.assertEqual(c.post(f"/staff/factory/{m.pk}/", item).status_code, 200)  # التكرار يُرفض
        self.assertEqual(Product.objects.filter(trade_name="دواء اختبار").count(), 1)
        self.assertIn("دواء اختبار", c.get(f"/staff/company/{e.pk}/").content.decode())

    def test_only_permitted_staff_can_add(self):
        m = Manufacturer.objects.first()
        c = login("lab1")
        self.assertEqual(c.post(f"/staff/company/{m.agent.pk}/", {"name": "x", "country": "y"}).status_code, 403)
        self.assertEqual(c.post(f"/staff/factory/{m.pk}/", {"action": "site", "name": "x", "city": "y",
                                                             "gmp_expiry": "2030-01-01"}).status_code, 403)
        self.assertNotIn("إضافة مصنع", c.get(f"/staff/company/{m.agent.pk}/").content.decode())
