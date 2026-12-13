"""اختبارات إدارة النظام: الموظفون، الإيقاف، كلمة المرور المؤقتة، الصلاحيات الفعلية، التفويض، الترقيم، المنع في الواجهة البرمجية."""
import datetime
import threading

from django.contrib.auth.models import User
from django.test import Client
from django.utils import timezone

from apps.core.tests import DemoData

from .models import AuthorityProfile, Delegation, IssuedNumber, Sequence, next_number
from .perms import has_perm


def U(n):
    return User.objects.get(username=n)


def login(username, password=None):
    c = Client()
    if password:
        assert c.post("/login/", {"username": username, "password": password}).status_code in (200, 302)
    else:
        c.force_login(U(username))
    return c


class Users(DemoData):
    def test_create_employee_gets_one_time_password_and_must_change_it(self):
        admin = login("admin")
        r = admin.post("/system/users/new/", {"username": "new.emp", "full_name": "موظف اختبار", "role": "reception",
                                               "appointment_no": "ق-1"})
        self.assertEqual(r.status_code, 302)
        u = U("new.emp")
        page = admin.get(r.url).content.decode()
        self.assertIn("كلمة المرور المؤقتة", page)
        self.assertTrue(u.employee.must_change_password)
        # تظهر مرة واحدة فقط
        self.assertNotIn("كلمة المرور المؤقتة", admin.get(r.url).content.decode())
        c = login("new.emp")
        r = c.get("/staff/complaints/")
        self.assertEqual(r.status_code, 302)
        self.assertIn("/system/password/", r.url)

    def test_suspended_account_is_logged_out_and_cannot_open_screens(self):
        c = login("reception")
        self.assertEqual(c.get("/staff/complaints/").status_code, 200)
        admin = login("admin")
        u = U("reception")
        r = admin.post(f"/system/users/{u.pk}/suspend/", {"reason": "اختبار"})
        self.assertEqual(r.status_code, 302)
        r = c.get("/staff/complaints/")
        self.assertEqual(r.status_code, 302)
        self.assertIn("/login", r.url)
        admin.post(f"/system/users/{u.pk}/activate/", {"reason": "انتهى"})
        self.assertEqual(login("reception").get("/staff/complaints/").status_code, 200)

    def test_reason_required_for_suspension(self):
        admin = login("admin")
        u = U("reception")
        admin.post(f"/system/users/{u.pk}/suspend/", {})
        u.refresh_from_db()
        self.assertIsNone(u.employee.suspended_at)

    def test_deny_overrides_role_everywhere_including_api(self):
        admin = login("admin")
        u = U("reception")
        self.assertTrue(has_perm(u, "complaints", "view"))
        admin.post(f"/system/users/{u.pk}/deny/", {"perm": "complaints.view", "reason": "اختبار"})
        u = U("reception")
        self.assertFalse(has_perm(u, "complaints", "view"))
        c = login("reception")
        self.assertEqual(c.get("/staff/complaints/").status_code, 403)

    def test_sensitive_permission_needs_a_decision(self):
        dg = U("dg")
        self.assertTrue(has_perm(dg, "complaints", "approve"))
        dg.employee.appointment_no = ""
        dg.employee.assignment_no = ""
        dg.employee.save()
        self.assertFalse(has_perm(U("dg"), "complaints", "approve"))

    def test_delegation_grants_until_it_ends(self):
        today = timezone.localdate()
        d = Delegation.objects.create(from_user=U("dg"), to_user=U("head"), modules=["complaints"], decision_no="تف-1",
                                      decision_date=today, starts=today, ends=today + datetime.timedelta(days=2))
        self.assertTrue(has_perm(U("head"), "complaints", "approve"))
        d.ends = today - datetime.timedelta(days=1)
        d.starts = today - datetime.timedelta(days=5)
        d.save()
        self.assertFalse(has_perm(U("head"), "complaints", "approve"))

    def test_screen_blocked_by_direct_url(self):
        c = login("lab1")
        self.assertEqual(c.get("/system/users/").status_code, 403)
        self.assertEqual(c.get("/staff/complaints/").status_code, 403)

    def test_every_staff_role_opens_admin_screens_only_if_granted(self):
        for name in ["reception", "reviewer1", "head", "dg", "port", "lab1", "finance", "auditor", "admin"]:
            c = login(name)
            r = c.get("/system/users/")
            self.assertEqual(r.status_code == 200, has_perm(U(name), "users", "view"), name)


class Numbering(DemoData):
    def test_numbers_unique_and_never_reused(self):
        seen = {next_number("LTR") for _ in range(30)}
        self.assertEqual(len(seen), 30)
        self.assertEqual(IssuedNumber.objects.filter(sequence__code="LTR").count(), 30)
        seq = Sequence.objects.get(code="LTR")
        from .models import SequenceCounter
        SequenceCounter.objects.filter(sequence=seq).update(last=0)  # حتى لو أعيد العداد للخلف
        n = next_number("LTR")
        self.assertNotIn(n, seen)

    def test_authority_change_applies_to_new_documents_only(self):
        from apps.docs.models import DocType, IssuedDocument
        doc = IssuedDocument.objects.create(doc_type=DocType.objects.get(code="LTR"), number="LTR/1", title="خطاب",
                                            object_type="test", object_id="1",
                                            context={"authority": {"name": AuthorityProfile.current().name}})
        old = doc.context["authority"]["name"]
        a = AuthorityProfile.current()
        a.name = "اسم جديد للاختبار"
        a.save()
        doc.refresh_from_db()
        self.assertEqual(doc.context["authority"]["name"], old)
        self.assertEqual(AuthorityProfile.current().name, "اسم جديد للاختبار")
