"""اختبارات قواعد العمل وسيناريوهات القبول في القسم 13 من وثيقة المتطلبات.

تُشغّل على البيانات الوهمية نفسها التي يراها العارض:  python manage.py test
"""

from datetime import timedelta

from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import Client, TestCase
from django.utils import timezone

from apps.core.models import AuditLog, Establishment
from apps.core.rules import RuleViolation, arabic_normalize
from apps.registry.models import Product
from apps.supply import services as sup
from apps.supply.models import Alert, Batch, InspectionVisit, RecallNotice
from apps.workflow import services as wf
from apps.workflow.models import Application, Certificate, CommitteeSession, Decision, Service, Status


def U(name):
    return User.objects.get(username=name)


class DemoData(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo", verbosity=0)

    def assertRule(self, code, fn, *a, **kw):
        with self.assertRaises(RuleViolation) as ctx:
            fn(*a, **kw)
        self.assertEqual(ctx.exception.code, code, ctx.exception.message)
        return ctx.exception


class AcceptanceScenarios(DemoData):
    """القسم 13: السيناريوهات التي تُقبل بها المرحلة."""

    def test_br01_import_of_suspended_product_is_rejected(self):
        noor = U("noor")
        salb = Product.objects.get(trade_name="سالبوتين")
        app = wf.create_application(noor, noor.profile.establishment, Service.IMPORT, salb, {"quantity": 1000})
        for a in app.attachments.all():
            wf.attach(app, a, "x.pdf", noor)
        self.assertRule("BR-01", wf.submit, app, noor)

    def test_br02_release_blocked_without_conforming_result(self):
        port, lab1, lab2 = U("port"), U("lab1"), U("lab2")
        b = Batch.objects.get(number="OM302")
        sup.inspect_shipment(b.shipment, port, True, True)
        s = sup.take_sample(b, port, "new")
        self.assertRule("BR-02", sup.release_batch, b, port)
        res = sup.enter_result(s, lab1, [100, 60, 5, 0.3])  # ذوبان 60% خارج الحد
        self.assertRule("LAB-03", sup.approve_result, res, lab1)  # المحلل نفسه لا يعتمد
        sup.approve_result(res, lab2)
        b.refresh_from_db()
        self.assertEqual(b.status, Batch.Status.HELD)
        self.assertRule("BR-09", sup.release_batch, b, port)

    def test_conforming_batch_is_released_with_certificate(self):
        port, lab1, lab2 = U("port"), U("lab1"), U("lab2")
        b = Batch.objects.get(number="OM302")
        sup.inspect_shipment(b.shipment, port, True, True)
        s = sup.take_sample(b, port, "new")
        sup.approve_result(sup.enter_result(s, lab1, [99, 90, 5, 0.3]), lab2)
        sup.release_batch(b, port)
        b.refresh_from_db()
        self.assertEqual(b.status, Batch.Status.RELEASED)
        self.assertTrue(Certificate.objects.filter(kind="release", title__contains="OM302").exists())
        self.assertEqual(dict((e.pk, q) for e, q in sup.holdings(b))[b.shipment.permit.establishment_id], b.quantity)

    def test_recall_notifies_every_holder_immediately(self):
        b = Batch.objects.get(number="B2405")
        holders = sup.holdings(b)
        self.assertGreater(len(holders), 2)
        start = timezone.now()
        r = sup.issue_recall(b, U("dg"), 1, "تلوث ميكروبي")
        self.assertEqual(r.notices.count(), len(holders))
        self.assertTrue(all((n.notified_at - start) < timedelta(minutes=15) for n in r.notices.all()))
        self.assertRule("BR-09", sup.record_movement, b, "sale", holders[0][0], None, 1)

    def test_citizen_scanning_recalled_batch_sees_recalled(self):
        p = Product.objects.get(trade_name="أموكسال")
        r = Client().get(f"/api/v1/verify/{p.gtin}/A1101").json()
        self.assertEqual(r["result"], "recalled")
        page = Client().get("/?q=A1101").content.decode()
        self.assertIn("مسحوبة", page)

    def test_br07_conflicted_committee_member_cannot_vote(self):
        app = Application.objects.get(number="REG-2026-0002")
        session = CommitteeSession.objects.first()
        ok, why = wf.can_vote(app, U("c3"))
        self.assertFalse(ok)
        self.assertRule("BR-07", wf.vote, session, app, U("c3"), "yes", True)
        self.assertRule("BR-07", wf.vote, session, app, U("c2"), "yes", False)  # بلا إقرار
        wf.vote(session, app, U("c2"), "yes", True)
        self.assertTrue(wf.committee_result(app)["passed"])

    def test_br12_unpaid_fine_blocks_license_renewal(self):
        hikma = U("hikma")
        app = wf.create_application(hikma, hikma.profile.establishment, Service.EST_RENEW)
        for a in app.attachments.all():
            wf.attach(app, a, "x.pdf", hikma)
        self.assertRule("BR-12", wf.submit, app, hikma)

    def test_inspection_visit_records_violation_and_fine(self):
        v = InspectionVisit.objects.filter(done_at=None).first()
        sup.complete_visit(v, U("inspector"), {"الصيدلي المسؤول حاضر": False}, "غياب الصيدلي", "م 20", False, 30000)
        v.refresh_from_db()
        self.assertIsNotNone(v.done_at)
        self.assertEqual(v.establishment.fines.filter(amount=30000).count(), 1)
        self.assertRule("ROLE", sup.complete_visit, InspectionVisit.objects.filter(done_at=None).first(), U("pv"), {})


class RegistrationFlow(DemoData):
    def test_full_registration_ends_with_product_and_certificate(self):
        noor, head, rev, dg = U("noor"), U("head"), U("reviewer2"), U("dg")
        est = noor.profile.establishment
        site = est.principals.first().sites.filter(gmp_expiry__gt=timezone.localdate()).first()
        data = {"trade_name": "باراسيت", "strength": "500 ملغ", "form": "أقراص", "pack": "علبة 20", "dispense": "otc",
                "substance_id": Product.objects.first().substance_id, "site_id": site.pk, "shelf_life_months": 36}
        app = wf.create_application(noor, est, Service.REG_NEW, None, data)
        for a in app.attachments.all():
            wf.attach(app, a, "x.pdf", noor)
        wf.submit(app, noor)
        wf.confirm_payment(app, app.invoice.reference)
        wf.check_completeness(app, U("reception"), rev)
        for _ in app.stages[:-1]:
            wf.review_stage(app, rev, "approve")
        wf.review_stage(app, head, "approve")  # رئيس القسم قيّم المرحلة الأخيرة
        app.refresh_from_db()
        self.assertEqual(app.status, Status.AWAITING_DECISION)
        self.assertRule("REG-05", wf.decide, app, dg, True)  # قبل إقرار اللجنة
        s = CommitteeSession.objects.first()
        s.agenda.add(app)
        wf.vote(s, app, U("c1"), "yes", True)
        wf.vote(s, app, U("c2"), "yes", True)
        self.assertRule("ROLE", wf.decide, app, rev, True)  # المقيّم لا يعتمد
        self.assertRule("BR-07", wf.decide, app, head, True)  # من قيّم مرحلة لا يعتمد الملف
        d = wf.decide(app, dg, True, "اعتماد التسجيل")
        p = Product.objects.get(trade_name="باراسيت")
        self.assertTrue(p.reg_no and p.gtin and p.status == "registered")
        cert = Certificate.objects.get(application=app)
        self.assertTrue(Client().get(f"/verify/{cert.code}/").content.decode().count("وثيقة صحيحة"))
        # BR-08: القرار لا يُعدّل، والإلغاء بقرار لاحق
        d.note = "تعديل"
        with self.assertRaises(Exception):
            d.save()
        wf.revoke(Decision.objects.get(pk=d.pk), dg, "سحب التسجيل")
        cert.refresh_from_db()
        self.assertFalse(cert.is_valid)

    def test_br05_expired_gmp_site_blocks_submission(self):
        noor = U("noor")
        est = noor.profile.establishment
        bad = [s for m in est.principals.all() for s in m.sites.all() if not s.gmp_valid][0]
        app = wf.create_application(noor, est, Service.REG_NEW, None, {"trade_name": "س", "substance_id": 1, "site_id": bad.pk})
        for a in app.attachments.all():
            wf.attach(app, a, "x.pdf", noor)
        self.assertRule("BR-05", wf.submit, app, noor)

    def test_staff_user_cannot_submit(self):
        u = U("noor_staff")
        app = Application.objects.get(number="IMP-2026-0005")
        for a in app.attachments.all():
            wf.attach(app, a, "x.pdf", u)
        self.assertRule("ROLE", wf.submit, app, u)

    def test_clarification_pauses_clock_and_br10_closes_unanswered(self):
        app = Application.objects.get(number="EST-2026-0001")
        self.assertEqual(app.status, Status.AWAITING_APPLICANT)
        app.reply_deadline = timezone.localdate() - timedelta(days=1)
        app.save()
        closed = wf.close_overdue_replies()
        app.refresh_from_db()
        self.assertIn(app, closed)
        self.assertEqual(app.status, Status.CLOSED)

    def test_answer_resumes_and_extends_due_date(self):
        app = Application.objects.get(number="REG-2026-0001")
        due = app.due_date
        wf.ask_clarification(app, U("reviewer1"), "أرفق دراسة الثبات")
        app.paused_since = timezone.localdate() - timedelta(days=5)
        app.save()
        wf.answer_clarification(app, U("noor"), "أُرفقت")
        app.refresh_from_db()
        self.assertEqual(app.status, Status.UNDER_REVIEW)
        self.assertEqual(app.due_date, due + timedelta(days=5))


class TrackingAndApi(DemoData):
    def setUp(self):
        self.salam = Client(HTTP_AUTHORIZATION="Token demo-token-salam-000000000000000000000")

    def test_movement_api_is_idempotent(self):
        b = Batch.objects.get(number="B2409")
        body = {"gtin": b.product.gtin, "batch": "B2409", "kind": "sale", "quantity": 5,
                "to": Establishment.objects.get(name="صيدلية الأمل").uid, "unit_price": 500}
        r1 = self.salam.post("/api/v1/movements", body, content_type="application/json", HTTP_IDEMPOTENCY_KEY="k-1")
        r2 = self.salam.post("/api/v1/movements", body, content_type="application/json", HTTP_IDEMPOTENCY_KEY="k-1")
        self.assertEqual(r1.status_code, 201)
        self.assertEqual(r2.status_code, 200)
        self.assertTrue(r2.json()["duplicate"])
        self.assertEqual(self.salam.post("/api/v1/movements", body, content_type="application/json").status_code, 400)

    def test_selling_more_than_held_is_rejected_with_arabic_error(self):
        b = Batch.objects.get(number="B2409")
        r = self.salam.post("/api/v1/movements", {"gtin": b.product.gtin, "batch": "B2409", "kind": "sale", "quantity": 10 ** 7},
                            content_type="application/json", HTTP_IDEMPOTENCY_KEY="k-2")
        self.assertEqual(r.status_code, 422)
        self.assertEqual(r.json()["code"], "TRK-04")
        self.assertTrue(Alert.objects.filter(kind="tracking", message__contains="رصيدها").exists())

    def test_br14_price_above_ceiling_raises_alert(self):
        before = Alert.objects.filter(kind="price").count()
        b = Batch.objects.get(number="B2409")
        sup.record_movement(b, "sale", Establishment.objects.get(name="مخزن السلام للأدوية"), Establishment.objects.get(name="صيدلية الأمل"), 1, 99999)
        self.assertEqual(Alert.objects.filter(kind="price").count(), before + 1)

    def test_recall_feed_and_acknowledge_via_api(self):
        sup.issue_recall(Batch.objects.get(number="B2409"), U("dg"), 2, "تغير لون")
        feed = self.salam.get("/api/v1/recalls?since=2000-01-01T00:00:00Z").json()["results"]
        n = [x for x in feed if x["batch"] == "B2409"][0]
        r = self.salam.post(f"/api/v1/recalls/{n['id']}/acknowledge", {"quantity_stopped": n["quantity_held"]}, content_type="application/json")
        self.assertEqual(r.status_code, 200)
        self.assertIsNotNone(RecallNotice.objects.get(pk=n["id"]).acknowledged_at)

    def test_api_requires_token_for_facility_endpoints(self):
        self.assertIn(Client().get("/api/v1/recalls").status_code, (401, 403))
        self.assertEqual(Client().get("/api/v1/products?q=سيتافين").json()["count"], 1)

    def test_adverse_report_three_in_30_days_raises_signal(self):
        for _ in range(3):
            Client().post("/api/v1/reports/adverse", {"product": "اموكسال", "description": "طفح جلدي"}, content_type="application/json")
        self.assertTrue(Alert.objects.filter(kind="signal").exists())


class Basics(DemoData):
    def test_arabic_normalization(self):
        self.assertEqual(arabic_normalize("أموكسال"), arabic_normalize("اموكسال"))
        self.assertEqual(arabic_normalize("حبّة"), arabic_normalize("حبه"))
        self.assertEqual(sup.verify(query="اموكسال")["product"].trade_name, "أموكسال")

    def test_audit_log_is_append_only(self):
        log = AuditLog.objects.first()
        log.action = "x"
        with self.assertRaises(PermissionError):
            log.save()
        with self.assertRaises(PermissionError):
            log.delete()

    def test_suspended_product_shows_not_registered(self):
        self.assertEqual(sup.verify(query="سالبوتين")["result"], "not_registered")
