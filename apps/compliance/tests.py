"""اختبارات ما تطلبه اللوائح: جدول الجزاءات، الضبط والإتلاف، الشكاوى والتظلمات، الموزعون، التجديد، والبيان الدوري.

تُشغّل على البيانات الوهمية:  python manage.py test
"""

from datetime import timedelta

from django.utils import timezone

from apps.compliance import services as comp
from apps.compliance.models import Complaint, PenaltyRule, Seizure
from apps.core.models import Establishment, Governorate
from apps.core.tests import U, DemoData
from apps.registry.models import Product
from apps.supply import services as sup
from apps.supply.models import Batch
from apps.workflow import services as wf


def E(name):
    return Establishment.objects.get(name=name)


def R(code):
    return PenaltyRule.objects.get(code=code)


class Catalogue(DemoData):
    def test_catalogue_loaded_with_unclear_amounts_flagged(self):
        self.assertEqual(PenaltyRule.objects.count(), 49)
        self.assertEqual(set(PenaltyRule.objects.filter(amount_confirmed=False).values_list("code", flat=True)),
                         {"I28-06", "I28-09", "I28-20"})


class Penalties(DemoData):
    def test_per_item_fine_and_doubling_on_repeat(self):
        hikma, insp = E("صيدلية الحكمة"), U("inspector")
        rule = R("I28-03")
        first = hikma.fines.filter(violation__rule=rule).first()
        self.assertEqual(first.amount, rule.amount * 2)  # صنفان في البيانات الوهمية
        v, a = comp.record_violation(hikma, insp, rule, "تكرار", items=1)
        self.assertEqual(a["repeat_no"], 2)
        self.assertEqual(a["amount"], rule.amount * (2 if rule.doubles_on_repeat else 1))

    def test_grace_period_blocks_fine_until_follow_up(self):
        salam, insp = E("مخزن السلام للأدوية"), U("inspector")
        v = salam.violations.get(rule__code="I28-05")
        self.assertFalse(v.fine_set.exists())
        self.assertRule("PEN-GRACE", comp.follow_up, v, insp, False)
        v.fix_by = timezone.localdate() - timedelta(days=1)
        v.save()
        fine = comp.follow_up(v, insp, False)
        self.assertEqual(fine.amount, v.assessed_amount * (2 if v.rule.doubles_on_repeat else 1))

    def test_fixed_within_grace_closes_without_fine(self):
        salam, insp = E("مخزن السلام للأدوية"), U("inspector")
        v = salam.violations.get(rule__code="I28-05")
        self.assertIsNone(comp.follow_up(v, insp, True))
        v.refresh_from_db()
        self.assertFalse(v.is_open)
        self.assertFalse(v.fine_set.exists())

    def test_percent_rule_needs_goods_value(self):
        rule = PenaltyRule.objects.filter(basis=PenaltyRule.Basis.PERCENT).first()
        self.assertRule("PEN-VALUE", comp.assess, rule, E("صيدلية الشفاء"))


class Seizures(DemoData):
    def setUp(self):
        self.hikma, self.insp, self.b = E("صيدلية الحكمة"), U("inspector"), Batch.objects.get(number="B2409")
        self.s = Seizure.objects.get(establishment=self.hikma)

    def test_seizure_rules(self):
        self.assertRule("I-19", comp.open_seizure, self.insp, self.hikma, [(self.b, 1)], "x", closure_days=5, violator_signed=True)
        self.assertRule("I-20", comp.open_seizure, self.insp, self.hikma, [(self.b, 1)], "x")
        self.assertRule("SEZ-QTY", comp.open_seizure, self.insp, self.hikma, [(self.b, 10 ** 6)], "x", violator_signed=True)

    def test_seized_quantity_cannot_be_sold(self):
        held = dict((e.pk, q) for e, q in sup.holdings(self.b)).get(self.hikma.pk, 0)
        self.assertRule("I-28-23", sup.record_movement, self.b, "dispense", self.hikma, None, held, None, None)

    def _result(self, conforming):
        line = self.s.lines.get()
        r = sup.enter_result(line.sample, U("lab1"), [99.1, 92, 6, 0.4] if conforming else [100, 60, 5, 0.3])
        sup.approve_result(r, U("lab2"))

    def test_settle_waits_for_lab_then_releases(self):
        self.assertRule("I-21", comp.settle_seizure, self.s, U("head"))
        self._result(True)
        comp.settle_seizure(self.s, U("head"))
        self.assertEqual(self.s.status, Seizure.Status.RELEASED)

    def test_failed_lab_confiscates_and_destruction_needs_committee(self):
        self._result(False)
        comp.settle_seizure(self.s, U("head"))
        self.assertEqual(self.s.status, Seizure.Status.CONFISCATED)
        d = self.s.destruction
        self.assertRule("I-43", comp.execute_destruction, d, U("head"), "النيابة", "", "التجارة", True)
        comp.request_reanalysis(self.s, U("head"), "مدير الصيدلية", "مختبر إقليمي معتمد")
        self.assertRule("I-22", comp.execute_destruction, d, U("head"), "أ", "ب", "ج", True)
        comp.reanalysis_result(self.s, U("head"), False)
        comp.execute_destruction(d, U("head"), "أ", "ب", "ج", True, 15000)
        self.s.refresh_from_db()
        self.assertEqual(self.s.status, Seizure.Status.DESTROYED)


class Complaints(DemoData):
    def test_complaint_needs_full_details(self):
        self.assertRule("I-15", comp.receive_complaint, U("reception"), Complaint.Kind.COMPLAINT, "س", "", "ع", "م", "ت",
                        E("صيدلية الشفاء"))

    def test_decision_due_in_five_days_and_only_dg_decides(self):
        c = Complaint.objects.get(kind=Complaint.Kind.GRIEVANCE)
        self.assertEqual(c.decision_due, timezone.localtime(c.referred_at).date() + timedelta(days=5))
        self.assertRule("ROLE", comp.decide_complaint, c, U("head"), True, "سبب")
        self.assertRule("I-17", comp.decide_complaint, c, U("dg"), True, " ")

    def test_accepted_grievance_closes_violation_and_waives_fine(self):
        c = Complaint.objects.get(kind=Complaint.Kind.GRIEVANCE)
        comp.decide_complaint(c, U("dg"), True, "ثبت أن المخالفة في صنف واحد")
        v = c.violation
        v.refresh_from_db()
        self.assertFalse(v.is_open)
        self.assertFalse(v.fine_set.filter(waived_at=None, paid_at=None).exists())


class Distributors(DemoData):
    def test_at_most_five_per_governorate(self):
        noor, gov = E("شركة النور للأدوية"), Governorate.objects.get(name="أمانة العاصمة")
        for n in range(4):
            w = Establishment.objects.create(name=f"مخزن تجريبي {n}", kind="warehouse", governorate=gov, cr_number=f"CR-T{n}",
                                             license_expiry=timezone.localdate() + timedelta(days=100))
            comp.appoint_distributor(U("head"), noor, w, gov)
        w = Establishment.objects.create(name="مخزن سادس", kind="warehouse", governorate=gov, cr_number="CR-T9",
                                         license_expiry=timezone.localdate() + timedelta(days=100))
        self.assertRule("T-51", comp.appoint_distributor, U("head"), noor, w, gov)

    def test_distributor_must_be_licensed_warehouse(self):
        self.assertRule("T-27", comp.appoint_distributor, U("head"), E("شركة النور للأدوية"), E("صيدلية الشفاء"),
                        Governorate.objects.get(name="تعز"))


class MovementRules(DemoData):
    def test_only_pharmacies_dispense_and_sales_go_to_licensed_buyers(self):
        b = Batch.objects.get(number="B2405")
        rayyan = E("مخزن الريان للأدوية")
        self.assertRule("T-30", sup.record_movement, b, "dispense", rayyan, None, 1, None, None)
        self.assertRule("T-27", sup.record_movement, b, "sale", rayyan, E("صيدلية ابن سينا"), 1, None, None)


class Registry(DemoData):
    def test_expired_company_cannot_import(self):
        p = next(p for p in Product.objects.all() if p.is_registered and p.current_price and p.site.gmp_valid)
        wf.check_import_allowed(p)
        m = p.site.manufacturer
        m.registration_expiry = timezone.localdate() - timedelta(days=1)
        m.save()
        self.assertRule("T-16", wf.check_import_allowed, p)

    def test_review_lists_unmarketed_product_for_cancellation(self):
        rows = comp.registry_review()
        kinds = {(k, getattr(o, "trade_name", getattr(o, "name", ""))) for k, o, *_ in rows}
        self.assertIn(("not_marketed", "ميلوكام"), kinds)

    def test_missing_release_document_blocks_release(self):
        b = Batch.objects.get(number="OM302")
        sup.inspect_shipment(b.shipment, U("port"), True, True, docs={d: d != "بوليصة الشحن" for d in sup.RELEASE_DOCS})
        self.assertIn("T-6", [c for c, _ in sup.release_blockers(b)])


class Statement(DemoData):
    def test_sale_without_invoice_is_listed(self):
        today = timezone.localdate()
        rows, missing = comp.periodic_statement(E("مخزن الريان للأدوية"), today - timedelta(days=365), today)
        self.assertTrue(rows)
        self.assertGreaterEqual(missing, 1)
        sales = [m for _, r in rows for m in r["sales"] if not m.invoice_no]
        self.assertTrue(any(m.batch.number == "B2409" for m in sales))
