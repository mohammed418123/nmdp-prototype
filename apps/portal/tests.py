"""اختبارات القوائم والتنقل: كل دور يرى شاشاته فقط، وكل شاشة في قائمته تفتح، والشاشة الحالية مميزة."""
import re

from django.contrib.auth.models import User
from django.test import Client

from apps.core.tests import DemoData
from apps.supply.models import Sample, Shipment
from apps.workflow.models import Application


def nav(html):
    side = re.search(r'<aside class="side".*?</aside>', html, re.S)
    return re.findall(r'<a class="nl[^"]*" href="([^"]+)"[^>]*>.*?<span>([^<]+)</span>', side.group(0) if side else "", re.S)


def tabs(html):
    t = re.search(r'<nav class="tabs".*?</nav>', html, re.S).group(0)
    return re.findall(r"<span>([^<]+)</span>", t)


def active(html):
    m = re.search(r'<a class="nl on" href="[^"]+" aria-current="page">.*?<span>([^<]+)</span>', html, re.S)
    return m.group(1) if m else None


class Navigation(DemoData):
    def client_for(self, username):
        c = Client()
        c.force_login(User.objects.get(username=username))
        return c

    def test_every_menu_screen_opens_for_every_role(self):
        for u in User.objects.filter(profile__isnull=False):
            c = self.client_for(u.username)
            html = c.get("/home/", follow=True).content.decode()
            items = nav(html)
            self.assertTrue(items, u.username)
            for url, label in items:
                r = c.get(url.split("#")[0])
                self.assertEqual(r.status_code, 200, f"{u.username}: {label}")

    def test_each_role_sees_only_its_screens(self):
        port = [lbl for _, lbl in nav(self.client_for("port").get("/home/").content.decode())]
        self.assertIn("المنفذ", port)
        self.assertNotIn("المخالفات والغرامات", port)
        self.assertNotIn("سجل التدقيق", port)
        lab = [lbl for _, lbl in nav(self.client_for("lab1").get("/home/").content.decode())]
        self.assertEqual(lab[:2], ["الرئيسية", "المختبر"])  # الشاشة الأساسية للدور تأتي بعد الرئيسية مباشرة
        fac = [lbl for _, lbl in nav(self.client_for("noor").get("/facility/").content.decode())]
        self.assertIn("حركة الأدوية", fac)
        self.assertNotIn("صندوق المهام", fac)
        insp = [lbl for _, lbl in nav(self.client_for("inspector").get("/inspector/").content.decode())]
        self.assertEqual(insp[0], "زياراتي")
        self.assertNotIn("المنفذ", insp)

    def test_phone_bar_has_at_most_five_entries_and_ends_with_menu(self):
        for name in ("head", "port", "noor", "inspector", "dg", "finance"):
            c = self.client_for(name)
            t = tabs(c.get("/home/", follow=True).content.decode())
            self.assertLessEqual(len(t), 5, name)
            self.assertEqual(t[-1], "القائمة", name)
            self.assertTrue(all(len(x) <= 12 for x in t), t)  # تتسع في سطر واحد
        t = tabs(Client().get("/").content.decode())
        self.assertEqual(t, ["تحقق", "السحب", "أبلغ", "دخول"])

    def test_staff_home_shows_waiting_work_and_shortcuts(self):
        html = self.client_for("head").get("/home/").content.decode()
        self.assertIn("ما ينتظرك الآن", html)
        self.assertIn('class="tiles"', html)
        self.assertIn("الرقابة والإنفاذ", html)

    def test_detail_screens_highlight_their_menu_item(self):
        c = self.client_for("head")
        self.assertEqual(active(c.get(f"/staff/app/{Application.objects.exclude(status='draft').first().pk}/").content.decode()), "صندوق المهام")
        self.assertEqual(active(c.get(f"/staff/shipment/{Shipment.objects.first().pk}/").content.decode()), "المنفذ")
        self.assertEqual(active(c.get(f"/staff/sample/{Sample.objects.first().pk}/").content.decode()), "المختبر")
        html = c.get(f"/staff/shipment/{Shipment.objects.first().pk}/").content.decode()
        self.assertIn('class="crumb"', html)
        self.assertIn("الاستيراد والجودة", html)

    def test_screens_load_the_phone_script(self):
        self.assertIn("js/app.js", Client().get("/").content.decode())
