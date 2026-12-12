from datetime import timedelta
from unittest.mock import patch
from .demo_setup import configure_permit_training
from io import BytesIO
from zipfile import ZipFile
from django.utils.timezone import localdate
from django.test import override_settings
from django.core.exceptions import PermissionDenied, ValidationError
from apps.core.tests import DemoData, U
from apps.core.models import Establishment
from apps.supply.models import Batch
from apps.compliance.services import open_seizure
from .models import Office, Branch, Grant, Permit, Mandate
from .service import step


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class Transport(DemoData):
    def setUp(self):
        self.day = localdate()
        self.end = self.day + timedelta(days=1)
        self.src = U("noor").profile.establishment
        self.dst = U("salam").profile.establishment
        self.b = Batch.objects.get(number="B2405")
        Grant.objects.all().delete()
        Office.objects.all().delete()
        self.office = Office.objects.create(
            pk=1, name="هيئة تجريبية", verify_base="https://example.org"
        )
        self.branch = Branch.objects.create(
            name="فرع العرض",
            area=self.src.governorate,
            code="DEMO",
            address="عنوان افتراضي",
        )
        for username, flag in [
            ("reception", "create"),
            ("head", "review"),
            ("dg", "approve"),
        ]:
            Grant.objects.create(
                user=U(username),
                branch=self.branch,
                reference="عرض",
                start=self.day,
                end=self.end,
                export=username == "dg",
                revoke=username == "dg",
                **{flag: True},
            )
        self.data = dict(
            branch=self.branch.pk,
            source=self.src.pk,
            target=self.dst.pk,
            plate="123",
            vehicle="مبردة",
            driver="سائق تجريبي",
            invoice="TEST-1",
            date=str(self.day),
            cartons=2,
        )
        self.data.update(
            {
                "form-TOTAL_FORMS": 1,
                "form-INITIAL_FORMS": 0,
                "form-0-batch": self.b.pk,
                "form-0-qty": 10,
            }
        )

    def submit(self):
        self.client.force_login(U("reception"))
        r = self.client.post("/controls/new/", self.data)
        self.assertEqual(r.status_code, 302, r.content[:200])
        return Permit.objects.get()

    def issue(self):
        p = self.submit()
        step(U("head"), p.pk, "مراجعة")
        return step(U("dg"), p.pk, "إصدار", expires=self.end)

    def test_permit_workspace_scoped_filters_and_pagination(self):
        p = self.submit()
        result = self.client.get("/controls/", {"branch": self.branch.pk, "state": "مقدم", "q": p.invoice})
        self.assertContains(result, p.invoice)
        self.assertEqual(result.context["page"].paginator.count, 1)
        self.assertEqual(result.context["selected_branch"], self.branch)
        self.assertEqual(result.context["counts"]["مقدم"], 1)
        filtered = self.client.get("/controls/", {"state": "ملغى"})
        self.assertEqual(filtered.context["page"].paginator.count, 0)
        self.assertContains(self.client.get("/controls/new/"), "entry-parties")
        self.assertContains(self.client.get("/controls/new/"), "choice-search")

    def test_save_edit_submit_and_review(self):
        self.client.force_login(U("reception"))
        self.assertEqual(self.client.post("/controls/new/", dict(self.data, intent="save")).status_code, 302)
        p = Permit.objects.get()
        self.assertEqual(p.state, "مسودة")
        self.assertIsNone(p.number)
        self.client.force_login(U("head"))
        self.assertEqual(self.client.get(f"/controls/{p.pk}/").status_code, 404)
        self.client.force_login(U("reception"))
        edited = dict(self.data, intent="save", invoice="EDIT-1")
        self.assertEqual(self.client.post(f"/controls/{p.pk}/edit/", edited).status_code, 302)
        p.refresh_from_db()
        self.assertEqual(p.invoice, "EDIT-1")
        self.assertEqual(self.client.post(f"/controls/{p.pk}/", {"action":"تقديم"}).status_code, 302)
        p.refresh_from_db()
        self.assertEqual(p.state, "مقدم")
        self.assertEqual(self.client.post(f"/controls/{p.pk}/", {"action":"حذف المسودة", "confirmed":"1"}).status_code, 403)
        self.client.force_login(U("head"))
        self.assertEqual(self.client.post(f"/controls/{p.pk}/", {"action":"مراجعة"}).status_code, 302)
        self.client.force_login(U("dg"))
        self.assertEqual(self.client.post(f"/controls/{p.pk}/", {"action":"إصدار", "expires":self.end}).status_code, 302)
        p.refresh_from_db()
        self.assertEqual(p.state, "صادر")
        self.assertTrue(p.number)

    def test_draft_delete_confirmation(self):
        self.client.force_login(U("reception"))
        self.client.post("/controls/new/", dict(self.data, intent="save"))
        p = Permit.objects.get()
        url = f"/controls/{p.pk}/"
        self.assertContains(self.client.post(url, {"action":"حذف المسودة"}), "تأكيد حذف المسودة")
        self.assertTrue(Permit.objects.filter(pk=p.pk).exists())
        self.assertEqual(self.client.post(url, {"action":"حذف المسودة", "confirmed":"1"}).status_code, 302)
        self.assertFalse(Permit.objects.filter(pk=p.pk).exists())

    def test_training_admin_grant_only_local(self):
        Grant.objects.filter(branch=self.branch).update(reference="محاكاة للتجربة")
        from unittest.mock import patch
        from .demo_setup import configure_permit_training
        with patch.dict("os.environ", {"NMDP_STANDALONE":"0"}):
            configure_permit_training()
        self.assertFalse(Grant.objects.filter(user=U("admin"), branch=self.branch).exists())
        with patch.dict("os.environ", {"NMDP_STANDALONE":"1"}):
            configure_permit_training()
            self.client.force_login(U("admin"))
            self.assertContains(self.client.get("/controls/"), "＋ جديد")
            self.assertContains(self.client.get("/controls/new/?example=1"), "حفظ")
        grant = Grant.objects.get(user=U("admin"), branch=self.branch)
        self.assertTrue(grant.create)
        self.assertTrue(grant.approve)
        self.assertTrue(grant.review)
        self.assertTrue(grant.dispatch)
        self.assertTrue(grant.revoke)
        self.assertTrue(grant.export)
        with patch.dict("os.environ", {"NMDP_STANDALONE":"0"}):
            from .service import grants
            self.assertFalse(grants(U("admin")).exists())

    def test_admin_full_local_workflow(self):
        Grant.objects.filter(branch=self.branch).update(reference="محاكاة للتجربة")
        with patch.dict("os.environ", {"NMDP_STANDALONE":"1"}):
            configure_permit_training()
            self.client.force_login(U("admin"))
            self.assertEqual(self.client.post("/controls/new/", dict(self.data, intent="save")).status_code, 302)
            p = Permit.objects.get()
            url = f"/controls/{p.pk}/"
            self.assertEqual(self.client.post(url, {"action":"تقديم"}).status_code, 302)
            self.assertEqual(self.client.post(url, {"action":"مراجعة"}).status_code, 302)
            self.assertEqual(self.client.post(url, {"action":"إصدار","expires":self.end}).status_code, 302)
            p.refresh_from_db()
            self.assertEqual(p.state, "صادر")
            self.assertEqual(p.reviewer, U("admin"))
            self.assertTrue(p.number)
            self.assertEqual(self.client.post(url, {"action":"إلغاء","note":"اختبار محلي"}).status_code, 302)
            p.refresh_from_db()
            self.assertEqual(p.state, "ملغى")

    def test_authority_entry_and_direct_issue(self):
        Grant.objects.filter(branch=self.branch).update(reference="محاكاة للتجربة")
        with patch.dict("os.environ", {"NMDP_STANDALONE":"1"}):
            configure_permit_training()
            self.client.force_login(U("admin"))
            r = self.client.get("/controls/new/")
            self.assertContains(r, "الكمية المصرح بها")
            self.assertNotContains(r, "البونص")
            self.assertNotContains(r, "form-0-bonus")
            data = dict(self.data, intent="issue", cartons=0, **{"form-0-qty": 50000})
            bad = self.client.post("/controls/new/", dict(data, expiry=str(self.day-timedelta(days=1))))
            self.assertEqual(bad.status_code, 200)
            self.assertFalse(Permit.objects.exists())
            self.assertContains(bad, "حدد صلاحية")
            response = self.client.post("/controls/new/", dict(data, expiry=str(self.end)))
            self.assertEqual(response.status_code, 302)
            p = Permit.objects.get()
            self.assertEqual(p.state, "صادر")
            self.assertEqual(p.expires, self.end)
            self.assertEqual(p.snapshot["rows"][0][3], "50000")
            self.assertEqual(len(p.snapshot["rows"][0]), 4)
            self.assertNotContains(self.client.get(f"/controls/{p.pk}/file/print/"), "بونص")
            self.assertTrue(self.client.get(f"/controls/{p.pk}/file/pdf/").content.startswith(b"%PDF"))

    def test_legacy_permit_reexports_current_pdf_without_touching_archive(self):
        from hashlib import sha256
        from .models import Copy
        p = self.issue()
        original_number = p.number
        # Exercise both conditions that used to select the old template.
        p.snapshot["rows"] = [[r[0], r[1], r[2], r[3], "0", r[3]] for r in p.snapshot["rows"]]
        p.snapshot["layout"]["version"] = 999
        p.save(update_fields=["snapshot"])
        original_snapshot = p.snapshot.copy()
        old = b"%PDF-1.4\nold archived document\n%%EOF"
        archive = Copy.objects.create(permit=p, fmt="pdf", payload=old, digest=sha256(old).hexdigest())
        self.client.force_login(U("dg"))
        url = f"/controls/{p.pk}/file/"
        preview = self.client.get(url + "print/")
        self.assertContains(preview, "REPUBLIC OF YEMEN")
        self.assertContains(preview, "بدون توقيع أو ختم رسمي")
        self.assertNotContains(preview, "بونص")
        response = self.client.get(url + "pdf/")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.content.startswith(b"%PDF-"))
        self.assertNotEqual(response.content, old)
        from urllib.parse import unquote
        self.assertIn("تصريح نقل تجريبي", unquote(response["Content-Disposition"]))
        self.assertIn(p.number.replace("/", "-"), unquote(response["Content-Disposition"]))
        self.assertIn(p.snapshot["company"], unquote(response["Content-Disposition"]))
        self.assertEqual(response.content, self.client.get(url + "pdf/").content)
        archive.refresh_from_db()
        self.assertEqual(bytes(archive.payload), old)
        self.assertTrue(Copy.objects.filter(permit=p, fmt="pd49").exists())
        p.refresh_from_db()
        self.assertEqual(p.number, original_number)
        self.assertEqual(p.snapshot, original_snapshot)

    def test_export(self):
        p = self.issue()
        self.office.name = "اسم آخر"
        self.office.save()
        self.client.force_login(U("dg"))
        url = f"/controls/{p.pk}/file/"
        self.assertTrue(self.client.get(url + "pdf/").content.startswith(b"%PDF"))
        xml = (
            ZipFile(BytesIO(self.client.get(url + "docx/").content))
            .read("word/document.xml")
            .decode()
        )
        self.assertIn("هيئة تجريبية", xml)
        self.assertIn("B2405", xml)
        step(U("dg"), p.pk, "إلغاء", "خطأ في الفاتورة")
        self.assertEqual(self.client.get(url + "docx/").status_code, 404)
        self.client.logout()
        v = self.client.get(f"/controls/verify/{p.token}/")
        self.assertContains(v, "ملغى")
        self.assertNotContains(v, p.driver)

    def test_no_access(self):
        p = self.submit()
        self.assertEqual(self.client.get("/controls/settings/").status_code, 403)
        self.assertEqual(self.client.get(f"/controls/{p.pk}/").status_code, 200)
        self.client.force_login(U("admin"))
        self.assertEqual(self.client.get("/controls/settings/").status_code, 200)
        self.assertEqual(self.client.get(f"/controls/{p.pk}/").status_code, 404)
        Grant.objects.update(active=False)
        self.client.force_login(U("dg"))
        self.assertEqual(self.client.get("/controls/").status_code, 403)

    def test_same_person(self):
        p = self.submit()
        Grant.objects.update(review=True, approve=True)
        with self.assertRaises(PermissionDenied):
            step(p.author, p.pk, "مراجعة")
        step(U("head"), p.pk, "مراجعة")
        with self.assertRaises(PermissionDenied):
            step(U("head"), p.pk, "إصدار", expires=self.end)
        with self.assertRaises(ValidationError):
            step(U("dg"), p.pk, "إصدار", expires=self.day - timedelta(days=1))

    def test_duplicate_and_declared_quantity(self):
        self.submit()
        self.client.post("/controls/new/", self.data)
        self.assertEqual(Permit.objects.count(), 1)
        self.data.update({"invoice": "TEST-2", "form-0-qty": 50000})
        self.assertEqual(self.client.post("/controls/new/", self.data).status_code, 302)
        self.assertEqual(Permit.objects.count(), 2)
        self.assertEqual(Permit.objects.get(invoice="TEST-2").lines, [dict(batch=self.b.pk, qty=50000)])

    def test_mandate(self):
        m = Mandate.objects.get()
        Mandate.objects.update(active=False)
        self.assertRule(
            "I-18",
            open_seizure,
            m.officer,
            m.site,
            [(self.b, 1)],
            "تجربة",
            violator_signed=True,
        )

    def test_import(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        from openpyxl import Workbook

        self.client.force_login(U("reception"))
        wb = Workbook()
        wb.active.append(["التشغيلة", "الكمية"])
        wb.active.append(["B2405", 27])
        f = BytesIO()
        wb.save(f)
        for name, data in [
            ("a.xlsx", f.getvalue()),
            ("a.csv", "التشغيلة,الكمية\nB2405,27".encode()),
        ]:
            response = self.client.post(
                "/controls/new/",
                dict(self.data, preview="1", sheet=SimpleUploadedFile(name, data)),
            )
            self.assertEqual(
                response.context["lines"].initial,
                [dict(batch=self.b.pk, qty=27)],
            )
            self.assertFalse(Permit.objects.exists())

    def test_edited_identity(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        import qrcode

        img = BytesIO()
        qrcode.make("test").save(img, format="PNG")
        self.client.force_login(U("admin"))
        r = self.client.post(
            "/controls/settings/",
            dict(
                app="تطبيق تجريبي",
                name="هوية العرض",
                ministry="الوزارة",
                address="تعز",
                image=SimpleUploadedFile("logo.png", img.getvalue()),
            ),
            follow=True,
        )
        self.assertContains(r, "data:image/png;base64,")
        self.assertContains(r, "تطبيق تجريبي")
        self.assertEqual(Office.objects.get().address, "تعز")

    def test_checklist(self):
        from .models import Checklist

        v = Mandate.objects.get().visit
        c = Checklist.objects.create(
            site_kind=v.establishment.kind,
            visit_kind=v.kind,
            version="1",
            reference="عرض",
            questions="بند أول\nبند ثان",
            active=True,
        )
        self.client.force_login(v.inspector)
        url = f"/inspector/visit/{v.pk}/"
        self.assertContains(self.client.get(url), "بند أول")
        self.client.post(url, dict(schema=c.pk, c0="مطابق", c1="يحتاج مراجعة"))
        v.refresh_from_db()
        self.assertEqual(v.checklist["بند ثان"], "يحتاج مراجعة")
        self.assertIsNone(v.violation)

    def test_revise(self):
        p = self.submit()
        step(U("head"), p.pk, "إرجاع", "تصحيح اللوحة")
        self.data["plate"] = "555"
        self.data["form-INITIAL_FORMS"] = 1
        self.client.post(f"/controls/{p.pk}/edit/", self.data)
        p.refresh_from_db()
        self.assertEqual(p.plate, "555")
        self.assertEqual(p.state, "مقدم")

    def test_access_api_and_portal(self):
        from .models import Access
        from rest_framework.authtoken.models import Token

        u = U("noor")
        row = Access.objects.create(
            user=u, reason="اختبار", limits={"applications": "off"}
        )
        token, _ = Token.objects.get_or_create(user=u)
        headers = {"HTTP_AUTHORIZATION": "Token " + token.key}
        self.assertEqual(
            self.client.get("/api/v1/applications", **headers).status_code, 403
        )
        row.limits = {"applications": "read"}
        row.save()
        self.assertEqual(
            self.client.get("/api/v1/applications", **headers).status_code, 200
        )
        self.assertEqual(
            self.client.post("/api/v1/applications", {}, **headers).status_code, 403
        )
        self.client.force_login(U("reception"))
        Access.objects.create(
            user=U("reception"), reason="اختبار", limits={"transport": "off"}
        )
        self.assertEqual(self.client.get("/controls/").status_code, 403)
        self.assertEqual(self.client.post("/controls/new/", self.data).status_code, 403)

    def test_designer(self):
        self.client.force_login(U("admin"))
        self.assertContains(self.client.get("/controls/studio/"), "تصميم تصريح النقل")
        data = dict(
            task="layout",
            title="طلب تجريبي",
            intro="للاختبار",
            field=list(reversed(range(15))),
            version=0,
        )
        self.client.post("/controls/studio/", data)
        p = self.issue()
        self.assertEqual(p.snapshot["layout"]["title"], "طلب تجريبي")
        self.client.force_login(U("dg"))
        xml = (
            ZipFile(BytesIO(self.client.get(f"/controls/{p.pk}/file/docx/").content))
            .read("word/document.xml")
            .decode()
        )
        self.assertLess(xml.index("اعتماد تجريبي"), xml.index("رقم التصريح"))
        self.assertTrue(
            self.client.get(f"/controls/{p.pk}/file/pdf/").content.startswith(b"%PDF")
        )

    def test_dispatch(self):
        from apps.supply.models import Movement
        p = self.issue()
        u = U("reception")
        Grant.objects.filter(user=u).update(dispatch=True)
        count = Movement.objects.count()
        step(u, p.pk, "بدء النقل", "مرجع التحرك")
        with self.assertRaises(ValidationError):
            step(u, p.pk, "تأكيد الوصول", "")
        p = step(u, p.pk, "تأكيد الوصول", "سند استلام")
        self.assertEqual(p.state, "مكتمل التنفيذ")
        self.assertEqual(p.snapshot["received_reference"], "سند استلام")
        self.assertEqual(Movement.objects.count(), count)
        with self.assertRaises(PermissionDenied):
            step(u, p.pk, "بدء النقل", "تكرار")

    def test_print_and_studio_policy(self):
        from .policy import AREAS

        self.client.force_login(U("admin"))
        who = U("inspector")
        data = {k: "role" for k in AREAS}
        data.update(
            task="access", uid=who.pk, reason="مراجعة نطاق الفرع", inspect="off"
        )
        self.assertEqual(
            self.client.post(f"/controls/studio/?user={who.pk}", data).status_code, 302
        )
        self.client.force_login(who)
        self.assertEqual(self.client.get("/inspector/").status_code, 403)
        p = self.issue()
        self.client.force_login(U("dg"))
        result = self.client.get(f"/controls/{p.pk}/file/print/")
        self.assertContains(result, "data:image/svg+xml;base64,")
        self.assertContains(result, p.number)

    def test_company_return_and_scope(self):
        from apps.supply.models import Movement
        self.client.force_login(U("salam"))
        self.assertEqual(self.client.get("/controls/new/").status_code, 403)
        self.client.force_login(U("noor"))
        data = dict(self.data, kind="return", source=self.dst.pk, target=self.src.pk,
                    invoice="RET-1", original_invoice="TEST-ORIGINAL", return_reason="رجوع تجريبي")
        self.assertEqual(self.client.post("/controls/new/", dict(data, original_invoice="")).status_code, 200)
        self.assertEqual(Permit.objects.count(), 0)
        self.assertEqual(self.client.post("/controls/new/", data).status_code, 302)
        p = Permit.objects.get()
        self.assertEqual(p.company, self.src)
        self.assertEqual(p.author, U("noor"))
        self.assertEqual(p.kind, "return")
        self.client.force_login(U("salam"))
        self.assertEqual(self.client.get(f"/controls/{p.pk}/").status_code, 404)
        step(U("head"), p.pk, "مراجعة")
        p = step(U("dg"), p.pk, "إصدار", expires=self.end)
        self.client.force_login(U("noor"))
        self.assertContains(self.client.get(f"/controls/{p.pk}/file/print/"), "تصريح رجوع بضاعة إلى الشركة")
        Grant.objects.filter(user=U("reception")).update(dispatch=True)
        step(U("reception"), p.pk, "بدء النقل", "مرجع")
        with self.assertRaises(ValidationError):
            step(U("reception"), p.pk, "تأكيد الوصول", "")
        self.assertEqual(step(U("reception"), p.pk, "تأكيد الوصول", "استلام").state, "مكتمل التنفيذ")

    def test_branch_closure_and_internal_correspondence(self):
        from .models import BranchMessage
        other = Branch.objects.create(name="فرع آخر", code="OTHER", area=self.branch.area, address="عنوان")
        p = self.submit()
        self.assertEqual(self.client.post("/controls/branches/", dict(action="close", branch=self.branch.pk, reason="اختبار")).status_code, 403)
        self.client.force_login(U("admin"))
        self.assertEqual(self.client.post("/controls/branches/", dict(action="close", branch=self.branch.pk, reason="صيانة")).status_code, 302)
        self.branch.refresh_from_db()
        self.assertTrue(self.branch.is_closed)
        self.client.force_login(U("reception"))
        self.assertEqual(self.client.get(f"/controls/{p.pk}/").status_code, 200)
        self.assertEqual(self.client.post("/controls/new/", dict(self.data, invoice="CLOSED")).status_code, 200)
        self.assertEqual(Permit.objects.count(), 1)
        with self.assertRaises(PermissionDenied):
            step(U("head"), p.pk, "مراجعة")
        self.assertEqual(self.client.post("/controls/branches/", dict(action="send", sender=self.branch.pk, recipient=other.pk, subject="مراسلة", body="رسالة داخلية")).status_code, 302)
        self.assertEqual(self.client.post("/controls/branches/", dict(action="send", sender=self.branch.pk, subject="ملاحظة خاصة", body="نص خاص")).status_code, 302)
        self.assertEqual(BranchMessage.objects.count(), 2)
        Grant.objects.create(user=U("reviewer1"), branch=other, reference="عرض", start=self.day, end=self.end, review=True)
        self.client.force_login(U("reviewer1"))
        r = self.client.get("/controls/branches/")
        self.assertContains(r, "مراسلة")
        self.assertNotContains(r, "ملاحظة خاصة")
        self.assertEqual(self.client.post("/controls/branches/", dict(action="send", sender=self.branch.pk, recipient=other.pk, subject="محاولة", body="غير مصرح")).status_code, 200)
        self.assertEqual(BranchMessage.objects.count(), 2)
        self.client.force_login(U("admin"))
        self.assertEqual(self.client.post("/controls/branches/", dict(action="open", branch=self.branch.pk, reason="انتهت الصيانة")).status_code, 302)
        self.branch.refresh_from_db()
        self.assertFalse(self.branch.is_closed)
        self.assertEqual(step(U("head"), p.pk, "مراجعة").state, "تمت المراجعة")

    def test_auto_company_and_loose_units(self):
        self.client.force_login(U("noor"))
        data = dict(self.data, kind="return", source=self.dst.pk, cartons=0, loose=2,
                    invoice="RET-2", original_invoice="ORIGINAL", return_reason="استرجاع")
        data.pop("target")
        self.assertEqual(self.client.post("/controls/new/", data).status_code, 302)
        self.assertEqual(Permit.objects.get().target, self.src)

    def test_receipt_and_private_memo(self):
        from .models import BranchMessage
        url = "/controls/branches/"
        other = Branch.objects.create(name="مستلم", code="MAIL", area=self.branch.area, address="عنوان")
        Grant.objects.create(user=U("reviewer1"), branch=other, reference="عرض", start=self.day, end=self.end, review=True)
        self.client.force_login(U("reception"))
        self.client.post(url, dict(action="send", sender=self.branch.pk, recipient=other.pk, subject="اختبار", body="تفاصيل"))
        item = BranchMessage.objects.get()
        self.assertEqual(self.client.post(url, dict(action="receive", item=item.pk)).status_code, 404)
        self.client.force_login(U("reviewer1"))
        self.assertContains(self.client.get(url, dict(letter=item.pk)), "تفاصيل")
        self.assertEqual(self.client.post(url, dict(action="reply", item=item.pk, body="استلمنا")).status_code, 302)
        item.refresh_from_db()
        self.assertEqual(item.receiver, U("reviewer1"))
        self.assertEqual(BranchMessage.objects.get(reply_to=item).recipient, self.branch)


class BranchDefaults(DemoData):
    def test_upgrade_and_preview(self):
        from .demo_setup import configure_demo
        from .models import Checklist, BranchMessage, Serial
        from .previews import TITLES
        custom = Branch.objects.get(code="ADENTEST")
        custom.phone = "12345"
        custom.save()
        configure_demo()
        configure_demo()
        custom.refresh_from_db()
        self.assertEqual(custom.phone, "12345")
        self.assertEqual(Branch.objects.count(), 22)
        self.assertEqual(Branch.objects.values("area").distinct().count(), 22)
        self.assertEqual(Grant.objects.filter(approve=True).count(), 22)
        self.assertEqual(Checklist.objects.filter(active=True).count(), 15)
        self.client.force_login(U("reception"))
        url = "/controls/preview/"
        self.assertEqual(self.client.get(url).status_code, 403)
        self.client.force_login(U("admin"))
        self.assertContains(self.client.get(url), "أرخبيل سقطرى")
        for kind in TITLES:
            with self.subTest(kind=kind):
                response = self.client.get(url, dict(form=kind,branch=custom.pk))
                self.assertContains(response, "فرع عدن")
        for model in (Permit, Serial, BranchMessage):
            self.assertFalse(model.objects.exists())

    def test_all_previews_export_valid_pdf(self):
        from .previews import TITLES
        from .demo_setup import configure_demo
        configure_demo()
        self.client.force_login(U("admin"))
        branch = Branch.objects.first()
        for kind in TITLES:
            with self.subTest(kind=kind):
                response = self.client.get("/controls/preview/", dict(branch=branch.pk, form=kind, format="pdf"))
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response["Content-Type"], "application/pdf")
                self.assertTrue(response.content.startswith(b"%PDF-"))
                self.assertTrue(response.content.rstrip().endswith(b"%%EOF"))
                self.assertEqual(int(response["Content-Length"]), len(response.content))

    def test_permit_uses_configured_identity_and_branch_contact(self):
        from io import BytesIO
        import base64
        import qrcode
        from .permit_layout import permit_sheet, pdf, header_logo
        from .models import Office, Branch
        from .demo_setup import configure_demo
        configure_demo()
        office, _ = Office.objects.get_or_create(pk=1)
        image = BytesIO()
        qrcode.make("DEMO LOGO TEST").save(image, format="PNG")
        office.logo = "data:image/png;base64," + base64.b64encode(image.getvalue()).decode()
        office.email = "demo@example.invalid"
        office.save()
        branch = Branch.objects.first()
        branch.phone = "DEMO-123"
        branch.address = "عنوان الفرع التجريبي"
        branch.save()
        self.client.force_login(U("admin"))
        url = f"/controls/preview/?branch={branch.pk}&form=sale"
        result = self.client.get(url)
        from .identity import republic_symbol
        self.assertTrue(republic_symbol())
        self.assertContains(result, republic_symbol())
        self.assertNotContains(result, office.logo)
        authority = self.client.get(url.replace("form=sale", "form=inspection"))
        self.assertContains(authority, office.logo)
        self.assertNotContains(authority, republic_symbol())
        self.assertContains(result, branch.name)
        self.assertContains(result, branch.phone)
        self.assertContains(result, office.email)
        self.assertContains(result, "غير صالح للاستخدام الرسمي")
        pdf_result = self.client.get(url + "&format=pdf")
        self.assertTrue(pdf_result.content.startswith(b"%PDF-"))
        self.assertGreaterEqual(pdf_result.content.count(b"/Subtype /Image"), 2)
        self.assertEqual(header_logo("data:image/png;base64,invalid"), ("", None, None))

    def test_document_header_profiles(self):
        from .header_profiles import profile
        from .previews import TITLES
        self.assertEqual(profile("sale")["profile_identity"], "republic")
        self.assertEqual(profile("inspection")["profile_identity"], "authority")
        self.assertEqual(len({profile(kind)["profile_label"] for kind in TITLES}), len(TITLES))
        self.client.force_login(U("admin"))
        branch = Branch.objects.first()
        for kind in ("inspection", "license", "sale", "return", "letter"):
            with self.subTest(kind=kind):
                result = self.client.get("/controls/preview/", dict(branch=branch.pk, form=kind))
                self.assertContains(result, profile(kind)["profile_label"])
    
    def test_reference_permit_preview_matches_grouped_layout(self):
        from .demo_setup import configure_demo
        configure_demo()
        self.client.force_login(U("admin"))
        branch = Branch.objects.filter(area__name="مأرب").first() or Branch.objects.first()
        url = f"/controls/preview/?branch={branch.pk}&form=sale"
        response = self.client.get(url)
        for label in ("REPUBLIC OF YEMEN", "اسم الشركة:", "نوع البضاعة:", "تبدأ بالصنف:", "رقم الفاتورة:", "نوع السيارة:", "بدون توقيع أو ختم رسمي", "غير صالح للاستخدام الرسمي"):
            self.assertContains(response, label)
        self.assertNotContains(response, "البونص")
        self.assertContains(response, "background:#FBE7B0")
        self.assertContains(response, "DEMO - NOT VALID")
        response = self.client.get(url + "&format=pdf")
        self.assertTrue(response.content.startswith(b"%PDF-"))
        self.assertEqual(response.content.count(b"/Type /Page /Parent "), 1)
        import re, zlib
        streams = re.findall(rb"stream\n(.*?)\nendstream", response.content, re.S)
        expected = b"0.984 0.906 0.69 rg"
        found = False
        for stream in streams:
            try:
                if expected in zlib.decompress(stream):
                    found = True
            except zlib.error:
                pass
        self.assertTrue(found, "PDF must contain the warm paper background")
        self.assertTrue(response.content.rstrip().endswith(b"%%EOF"))

    def test_android_pdf_save_is_explicit_and_authorized(self):
        from unittest.mock import patch
        self.client.force_login(U("admin"))
        branch = Branch.objects.first()
        url = f"/controls/preview/?branch={branch.pk}&form=sale&format=pdf"
        with patch("apps.controls.pdf_output.android_available", return_value=True), patch("apps.controls.pdf_output.save_to_downloads") as save:
            self.assertContains(self.client.get(url), "حفظ ملف PDF")
            save.assert_not_called()
            result = self.client.post(url)
            self.assertContains(result, "تم حفظ ملف PDF")
            self.assertContains(result, f"/controls/preview/?branch={branch.pk}&amp;form=sale")
            save.assert_called_once()
            data, name = save.call_args.args
            self.assertTrue(data.startswith(b"%PDF-"))
            self.assertTrue(name.endswith(".pdf"))
            self.client.force_login(U("reception"))
            self.assertEqual(self.client.post(url).status_code, 403)
            self.assertEqual(save.call_count, 1)

    def test_android_save_error_explains_stage_and_retry(self):
        from unittest.mock import patch
        from .pdf_output import AndroidSaveError
        self.client.force_login(U("admin"))
        branch = Branch.objects.first()
        url = f"/controls/preview/?branch={branch.pk}&form=sale&format=pdf"
        with patch("apps.controls.pdf_output.android_available", return_value=True), patch("apps.controls.pdf_output.save_to_downloads", side_effect=AndroidSaveError("كتابة بيانات PDF", OSError("test"))):
            response = self.client.post(url)
            self.assertContains(response, "كتابة بيانات PDF", status_code=503)
            self.assertContains(response, "إعادة محاولة الحفظ", status_code=503)
            self.assertNotContains(response, "تأكد من توفر مساحة", status_code=503)
            self.assertEqual(response["Cache-Control"], "private, no-store")
