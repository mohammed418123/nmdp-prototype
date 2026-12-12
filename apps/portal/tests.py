"""اختبارات القوائم والتنقل: كل دور يرى شاشاته فقط، وكل شاشة في قائمته تفتح، والشاشة الحالية مميزة."""
import re

from django.contrib.auth.models import User
from django.test import Client, TestCase

from apps.core.tests import DemoData
from apps.supply.models import Sample, Shipment
from apps.workflow.models import Application


def nav(html):
    side = re.search(r'<aside class="side".*?</aside>', html, re.S)
    return re.findall(r'<a class="nl[^"]*" href="([^"]+)"[^>]*>.*?<span>([^<]+)</span>', side.group(0) if side else "", re.S)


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

    def test_mobile_navigation_without_bottom_bar(self):
        for name in ("head","port","noor","inspector","dg","finance"):
            html=self.client_for(name).get("/home/",follow=True).content.decode()
            self.assertNotIn('<nav class="tabs"',html)
            self.assertIn('class="burger"',html)
        page=Client().get("/").content.decode()
        self.assertNotIn('<nav class="tabs"',page)
        self.assertIn('href="/login/"',page)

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


from django.test import override_settings

@override_settings(APP_BUILD="31")
class AppUpdateBannerTests(TestCase):
    """تنبيه التحديث في تطبيق الهاتف وزر إغلاق التطبيق."""

    def setUp(self):
        import os
        self._env = os.environ.pop("NMDP_UPDATE", None)
        self.admin = User.objects.create_superuser("admin", password="test-only")
        self.client.force_login(self.admin)

    def tearDown(self):
        import os
        os.environ.pop("NMDP_UPDATE", None)
        if self._env is not None:
            os.environ["NMDP_UPDATE"] = self._env

    def test_banner_and_restart(self):
        import json
        import os
        from django.test import Client
        from standalone import server
        r = self.client.get("/")
        self.assertNotContains(r, 'class="upd"')
        os.environ["NMDP_UPDATE"] = json.dumps({"kind": "small", "build": 19, "kb": 156})
        r = self.client.get("/")
        self.assertContains(r, "تم التحقق من التحديث 19")
        self.assertContains(r, "إغلاق للتفعيل")
        calls = []
        server.ACTIONS = {"restart": lambda: calls.append(1)}
        try:
            c = Client(enforce_csrf_checks=False)
            c.force_login(self.admin)
            self.assertEqual(c.get("/app/restart/").status_code, 405)
            c.post("/app/restart/", REMOTE_ADDR="10.0.0.5")
            self.assertEqual(calls, [])  # من خارج الهاتف: لا شيء
            r = c.post("/app/restart/")
            self.assertEqual(calls, [1])
            self.assertContains(r, "جارٍ إغلاق التطبيق")
        finally:
            del server.ACTIONS
        os.environ["NMDP_UPDATE"] = json.dumps({"kind": "available", "build": 30})
        self.assertContains(self.client.get("/"), "تحديث الآن")

    def test_status_fragment(self):
        import json
        import os
        self.assertEqual(self.client.get("/app/status/").content.strip(), b"")
        os.environ["NMDP_UPDATE"] = json.dumps({"kind": "small", "build": 21})
        r = self.client.get("/app/status/")
        self.assertContains(r, "تم التحقق من التحديث 21")
        self.assertNotContains(r, "<html")

    def test_pull_without_redirect(self):
        from standalone import server
        calls=[]
        server.ACTIONS={"download":lambda:calls.append(1)}
        try:
            r=self.client.post("/app/download/",HTTP_X_REQUESTED_WITH="XMLHttpRequest")
            self.assertEqual(r.status_code,202)
            self.assertNotIn("Location",r)
            self.assertEqual(calls,[1])
        finally:
            del server.ACTIONS

    def test_update_is_restricted_to_active_superuser(self):
        import os
        from standalone import server
        os.environ["NMDP_UPDATE"] = '{"kind":"available","build":33}'
        calls = []
        previous = getattr(server, "ACTIONS", None)
        server.ACTIONS = {action: lambda: calls.append(1) for action in ("check", "download", "restart")}
        try:
            for user in (None, User.objects.create_superuser("secondary", password="test-only"), User.objects.create_user("ordinary"), User.objects.create_user("staff-only", is_staff=True)):
                self.client.logout()
                if user:
                    self.client.force_login(user)
                response = self.client.get("/")
                self.assertNotContains(response, 'class="sync"')
                self.assertNotContains(response, 'id="update-panel"')
                self.assertEqual(self.client.get("/app/status/").status_code, 403)
                for action in ("check", "download", "restart"):
                    self.assertEqual(self.client.post(f"/app/{action}/").status_code, 403)
            self.assertEqual(calls, [])
            self.client.force_login(self.admin)
            self.assertContains(self.client.get("/"), 'class="sync"')
            self.assertContains(self.client.get("/app/status/"), "تحديث الآن")
        finally:
            if previous is None:
                del server.ACTIONS
            else:
                server.ACTIONS = previous


@override_settings(APP_BUILD="37")
class RememberDeviceTests(DemoData):
    def test_reopen_and_logout(self):
        self.assertContains(self.client.get("/login/"), 'name="remember" value="1" checked')
        response = self.client.post("/login/", dict(username="admin", password="demo1234", remember="1"))
        self.assertEqual(response.status_code, 302)
        cookie = response.cookies["sessionid"]
        self.assertEqual(int(cookie["max-age"]), 30 * 86400)
        reopened = Client()
        reopened.cookies["sessionid"] = cookie.value
        self.assertRedirects(reopened.get("/"), "/home/", fetch_redirect_response=False)
        self.assertEqual(reopened.get("/?public=1").status_code, 200)
        reopened.post("/logout/")
        self.assertEqual(self.client.get("/").status_code, 200)
        self.assertEqual(self.client.get("/login/").status_code, 200)

    def test_opt_out_and_failed_attempt(self):
        failed = self.client.post("/login/", dict(username="noor", password="never-display"))
        self.assertContains(failed, 'value="noor"')
        self.assertNotContains(failed, "never-display")
        self.assertNotContains(failed, 'name="remember" value="1" checked')
        response = self.client.post("/login/", dict(username="noor", password="demo1234"))
        self.assertEqual(response.status_code, 302)
        self.assertFalse(response.cookies["sessionid"]["expires"])
        self.assertTrue(self.client.session.get_expire_at_browser_close())
