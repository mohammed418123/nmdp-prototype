from datetime import timedelta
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
                "form-0-bonus": 2,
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

    def test_duplicate_and_balance(self):
        self.submit()
        self.client.post("/controls/new/", self.data)
        self.assertEqual(Permit.objects.count(), 1)
        self.data.update({"invoice": "TEST-2", "form-0-bonus": 50000})
        self.client.post("/controls/new/", self.data)
        self.assertEqual(Permit.objects.count(), 1)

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
        wb.active.append(["التشغيلة", "الكمية", "البونص"])
        wb.active.append(["B2405", 25, 2])
        f = BytesIO()
        wb.save(f)
        for name, data in [
            ("a.xlsx", f.getvalue()),
            ("a.csv", "التشغيلة,الكمية,البونص\nB2405,25,2".encode()),
        ]:
            response = self.client.post(
                "/controls/new/",
                dict(self.data, preview="1", sheet=SimpleUploadedFile(name, data)),
            )
            self.assertEqual(
                response.context["lines"].initial,
                [dict(batch=self.b.pk, qty=25, bonus=2)],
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
