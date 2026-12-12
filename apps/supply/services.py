"""المنفذ والمختبر والإفراج والتتبع والسحب والبلاغات والتفتيش، مع قواعد العمل المرتبطة بها."""

from collections import defaultdict
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.core.models import Establishment, Fine, Violation, audit
from apps.core.rules import RuleViolation, arabic_normalize
from apps.registry.models import Product
from apps.workflow.models import Certificate
from apps.workflow.services import check_import_allowed, role

from .models import (Alert, Batch, ImportPermit, InspectionVisit, LabResult, Movement, Recall, RecallNotice, Report,
                     Sample, Shipment)


def _need(user, *roles):
    if role(user) not in roles:
        raise RuleViolation("ROLE", "هذا الإجراء ليس من صلاحيات دورك.")


# ---------- المنفذ ----------

@transaction.atomic
def register_shipment(permit, user, bill_of_lading, port, lines):
    """IMP-03/IMP-04: تسجيل وصول الشحنة بتشغيلاتها، وخصم الكمية من رصيد الإذن."""
    _need(user, "port")
    if not permit.is_valid:
        raise RuleViolation("IMP-03", "إذن الاستيراد منتهي الصلاحية أو مستنفد الرصيد.")
    check_import_allowed(permit.product, permit.exceptional)  # REG-10: التعليق يوقف أي شحنة جديدة
    total = sum(int(l["quantity"]) for l in lines)
    if total > permit.remaining:
        raise RuleViolation("IMP-03", f"الكمية الواصلة ({total:,}) تتجاوز رصيد الإذن المتبقي ({permit.remaining:,}).")
    sh = Shipment.objects.create(number=f"SHP-{timezone.localdate().year}-{Shipment.objects.count() + 1:04d}",
                                 permit=permit, bill_of_lading=bill_of_lading, port=port)
    for l in lines:
        Batch.objects.create(product=permit.product, number=l["number"], mfg_date=l["mfg_date"], exp_date=l["exp_date"],
                             quantity=int(l["quantity"]), shipment=sh)
    permit.remaining -= total
    permit.save()
    audit(user, f"سُجّل وصول الشحنة {sh.number}", sh)
    return sh


def sampling_advice(batch):
    """IMP-06: قرار سحب العينة حسب المخاطر."""
    prior = Batch.objects.filter(product=batch.product, status=Batch.Status.RELEASED).exclude(pk=batch.pk).exists()
    if not prior:
        return Sample.Reason.NEW, "أول تشغيلة من هذا المنتج: سحب عينة إلزامي."
    bad = LabResult.objects.filter(sample__batch__product__site=batch.product.site, conforming=False).exists()
    if bad:
        return Sample.Reason.SUPPLIER, "لموقع التصنيع نتائج غير مطابقة سابقة: يوصى بسحب عينة."
    return Sample.Reason.RANDOM, "منتج بسجل جيد: العينة اختيارية (اختيار عشوائي)."


# لائحة 333 م22: البيانات الإلزامية على العبوة والنشرة
LABEL_ITEMS = ["الاسم التجاري والمادة الفعالة وتركيزها", "الشكل الصيدلاني والمواد غير الفعالة", "رقم التشغيلة",
               "شهر وسنة الإنتاج والانتهاء", "ظروف التخزين", "اسم الشركة المالكة وبلد المنشأ",
               "تحذير: يحفظ بعيدًا عن متناول الأطفال", "النشرة الداخلية", "ختم المستورد واسم الوكيل وسعر الهيئة"]
# لائحة 333 م6: مستندات الفسح لكل شحنة
RELEASE_DOCS = ["الفاتورة الأصلية", "شهادة المنشأ مصدقة من الجهة الصحية والسفارة اليمنية", "قائمة التعبئة",
                "شهادة تحليل لكل تشغيلة", "بوليصة الشحن"]


@transaction.atomic
def inspect_shipment(shipment, user, label_ok, temperature_ok, note="", label_checks=None, docs=None):
    """المطابقة في المنفذ. إن أُرسلت قائمة بيانات العبوة فمطابقة العبوة نتيجتها، وتُحفظ مستندات الفسح المقدمة."""
    _need(user, "port")
    if label_checks is not None:
        shipment.label_checks = {i: bool(label_checks.get(i)) for i in LABEL_ITEMS}
        label_ok = all(shipment.label_checks.values())
    shipment.release_docs = {d: bool((docs if docs is not None else {}).get(d, docs is None)) for d in RELEASE_DOCS}
    shipment.label_ok, shipment.temperature_ok, shipment.inspection_note = label_ok, temperature_ok, note
    shipment.status = Shipment.Status.INSPECTED
    shipment.save()
    if not (label_ok and temperature_ok):
        for b in shipment.batches.all():
            hold_batch(b, user, "عدم مطابقة في المنفذ: " + (note or "العبوة أو ظروف النقل"))
    audit(user, f"مطابقة الشحنة {shipment.number}", shipment, note)


@transaction.atomic
def take_sample(batch, user, reason):
    _need(user, "port")
    s = Sample.objects.create(code=f"SMP-{Sample.objects.count() + 1:05d}", batch=batch, reason=reason, taken_by=user)
    if batch.shipment:
        batch.shipment.status = Shipment.Status.SAMPLED
        batch.shipment.save()
    audit(user, f"سُحبت العينة {s.code}", batch)
    return s


# ---------- المختبر ----------

def default_tests(product):
    """LAB-02: خطة فحوصات من مواصفة المنتج المسجلة. في النموذج: خطة قياسية للأشكال الصلبة."""
    return [
        {"name": "المحتوى من المادة الفعالة", "min": 95, "max": 105, "unit": "%"},
        {"name": "الذوبان خلال 30 دقيقة", "min": 80, "max": 100, "unit": "%"},
        {"name": "تجانس الوحدات (الانحراف)", "min": 0, "max": 15, "unit": "AV"},
        {"name": "الشوائب الكلية", "min": 0, "max": 2, "unit": "%"},
    ]


@transaction.atomic
def enter_result(sample, user, values):
    _need(user, "lab")
    tests = []
    for t, v in zip(default_tests(sample.batch.product), values):
        v = float(v)
        tests.append({**t, "value": v, "pass": t["min"] <= v <= t["max"]})
    res, _ = LabResult.objects.update_or_create(
        sample=sample, defaults={"tests": tests, "conforming": all(t["pass"] for t in tests), "analyst": user,
                                 "entered_at": timezone.now(), "reviewer": None, "approved_at": None})
    if not sample.received_at_lab:
        sample.received_at_lab = timezone.now()
        sample.save()
    audit(user, f"أُدخلت نتائج العينة {sample.code}", sample)
    return res


@transaction.atomic
def approve_result(result, user):
    """LAB-03/LAB-04: مراجعة محلل ثانٍ، ثم تحديث حالة التشغيلة مباشرة."""
    _need(user, "lab")
    if result.analyst_id == user.id:
        raise RuleViolation("LAB-03", "يعتمد النتيجة محلل ثانٍ غير من أدخلها.")
    result.reviewer, result.approved_at = user, timezone.now()
    result.certificate_no = f"COA-{timezone.localdate().year}-{LabResult.objects.exclude(certificate_no='').count() + 1:05d}"
    result.save()
    batch = result.sample.batch
    if not result.conforming and batch.status == Batch.Status.AWAITING:
        batch.status = Batch.Status.HELD
        batch.save()
    audit(user, f"اعتُمدت شهادة التحليل {result.certificate_no}: {'مطابقة' if result.conforming else 'غير مطابقة'}", batch)
    return result


# ---------- الإفراج والحجز ----------

def release_blockers(batch):
    """ما يمنع الإفراج عن التشغيلة، بصيغة جاهزة للعرض."""
    reasons = []
    if batch.status != Batch.Status.AWAITING:
        reasons.append(("BR-09", f"التشغيلة حالتها «{batch.get_status_display()}»."))
    for s in batch.samples.all():
        r = getattr(s, "result", None)
        if r is None or not r.approved:
            reasons.append(("BR-02", f"العينة {s.code} بلا نتيجة معتمدة بعد."))
        elif not r.conforming:
            reasons.append(("BR-02", f"نتيجة العينة {s.code} غير مطابقة؛ المتاح حجز أو إتلاف."))
    frac = settings.NMDP["MIN_SHELF_LIFE_FRACTION"]
    if batch.remaining_fraction < frac:
        reasons.append(("BR-03", f"المتبقي من صلاحية التشغيلة {batch.remaining_fraction:.0%} أقل من الحد الأدنى {frac:.0%}."))
    if batch.shipment and batch.shipment.label_ok is None:
        reasons.append(("IMP-05", "لم تُسجَّل مطابقة الشحنة في المنفذ بعد."))
    elif batch.shipment:
        missing = [d for d, ok in batch.shipment.release_docs.items() if not ok]
        if missing:
            reasons.append(("T-6", "ينقص من مستندات الفسح: " + "، ".join(missing) + "."))
    return reasons


@transaction.atomic
def release_batch(batch, user):
    _need(user, "port")
    blockers = release_blockers(batch)
    if blockers:
        code, msg = blockers[0]
        raise RuleViolation(code, msg)
    batch.status = Batch.Status.RELEASED
    batch.save()
    importer = batch.shipment.permit.establishment if batch.shipment else batch.product.agent
    Movement.objects.create(batch=batch, kind=Movement.Kind.RELEASE, to_est=importer, quantity=batch.quantity)
    Certificate.objects.create(code=Certificate.new_code(), kind=Certificate.Kind.RELEASE, product=batch.product,
                               establishment=importer, title=f"إذن فسح التشغيلة {batch.number} من {batch.product}")
    sh = batch.shipment
    if sh and not sh.batches.filter(status=Batch.Status.AWAITING).exists():
        sh.status = Shipment.Status.RELEASED if sh.batches.filter(status=Batch.Status.RELEASED).exists() else Shipment.Status.HELD
        sh.save()
    audit(user, f"أُفرج عن التشغيلة {batch.number}", batch)


@transaction.atomic
def hold_batch(batch, user, reason):
    batch.status = Batch.Status.HELD
    batch.save()
    audit(user, f"حُجزت التشغيلة {batch.number}", batch, reason)


# ---------- التتبع ----------

def holdings(batch):
    """TRK-05: من يملك التشغيلة الآن، محسوبًا من سجل الحركات."""
    h = defaultdict(int)
    for m in batch.movements.all():
        if m.to_est_id:
            h[m.to_est_id] += m.quantity
        if m.from_est_id:
            h[m.from_est_id] -= m.quantity
    ests = Establishment.objects.in_bulk([k for k, v in h.items() if v > 0])
    return sorted(((ests[k], v) for k, v in h.items() if v > 0), key=lambda x: -x[1])


def record_movement(batch, kind, from_est, to_est, quantity, unit_price=None, idempotency_key=None, invoice_no=""):
    """TRK-02/TRK-03/TRK-04 وBR-09 وBR-14، وقيود البيع في لائحة 333 ولائحة التفتيش."""
    if idempotency_key:
        prev = Movement.objects.filter(idempotency_key=idempotency_key).first()
        if prev:
            return prev, False
    quantity = int(quantity)
    if quantity <= 0:
        raise RuleViolation("TRK-03", "الكمية يجب أن تكون أكبر من صفر.")
    outgoing = kind in (Movement.Kind.SALE, Movement.Kind.DISPENSE)
    if kind == Movement.Kind.DISPENSE and from_est is not None and from_est.kind != Establishment.Kind.PHARMACY:
        raise RuleViolation("T-30", "البيع للجمهور للصيدليات فقط؛ المستورد والوكيل ومخزن الأدوية يبيعون للمنشآت المرخصة.")
    if kind == Movement.Kind.SALE and to_est is not None and not to_est.license_valid:
        raise RuleViolation("T-27", f"لا يُباع إلا لمنشأة مرخصة، وترخيص «{to_est.name}» غير ساري.")
    if (kind == Movement.Kind.SALE and to_est is not None and to_est.kind == Establishment.Kind.WAREHOUSE
            and batch.product.substance.control != "normal"):
        raise RuleViolation("I-11", "الأدوية النفسية والمخدرة لا تُباع لتجار الجملة.")
    if outgoing and batch.status in (Batch.Status.RECALLED, Batch.Status.HELD, Batch.Status.DESTROYED):
        raise RuleViolation("BR-09", f"حالة التشغيلة {batch.number} «{batch.get_status_display()}»، فلا تقبل البيع أو الصرف، بل الإرجاع أو الإتلاف فقط.")
    if outgoing and batch.status != Batch.Status.RELEASED:
        Alert.objects.create(kind=Alert.Kind.TRACKING, batch=batch, establishment=from_est,
                             message=f"محاولة بيع تشغيلة لم يُفرج عنها: {batch}")
        raise RuleViolation("TRK-04", "التشغيلة لم يُفرج عنها من المنفذ.")
    if outgoing and batch.is_expired:
        Alert.objects.create(kind=Alert.Kind.TRACKING, batch=batch, establishment=from_est,
                             message=f"محاولة بيع تشغيلة منتهية الصلاحية: {batch}")
        raise RuleViolation("TRK-04", "التشغيلة منتهية الصلاحية.")
    if from_est is not None:
        held = dict((e.pk, q) for e, q in holdings(batch)).get(from_est.pk, 0)
        if quantity > held:
            Alert.objects.create(kind=Alert.Kind.TRACKING, batch=batch, establishment=from_est,
                                 message=f"{from_est} سجّلت خروج {quantity:,} عبوة ورصيدها {held:,} من {batch}")
            raise RuleViolation("TRK-04", f"الكمية ({quantity:,}) أكبر من رصيد المنشأة من هذه التشغيلة ({held:,}).")
        if outgoing:
            from apps.compliance.services import seized_quantity

            seized = seized_quantity(batch, from_est)
            if seized and quantity > held - seized:
                raise RuleViolation("I-28-23", f"{seized:,} عبوة من هذه التشغيلة محجوزة بمحضر ضبط، ولا تُباع قبل الإفراج عنها.")
    with transaction.atomic():  # التنبيهات أعلاه تُحفظ حتى إن رُفضت الحركة
        m = Movement.objects.create(batch=batch, kind=kind, from_est=from_est, to_est=to_est, quantity=quantity,
                                    unit_price=unit_price, idempotency_key=idempotency_key or None, invoice_no=invoice_no or "")
    price = batch.product.current_price
    if unit_price and price:
        ceiling = price.public_price if kind == Movement.Kind.DISPENSE else price.pharmacist_price
        if unit_price > ceiling:  # BR-14
            Alert.objects.create(kind=Alert.Kind.PRICE, batch=batch, establishment=from_est,
                                 message=f"{from_est} باعت {batch.product} بسعر {unit_price:,} والمعتمد {ceiling:,} ريال")
    return m, True


# ---------- السحب ----------

@transaction.atomic
def issue_recall(batch, user, grade, reason):
    """RCL-01/RCL-02: قرار سحب بدرجة، وإشعار فوري لكل منشأة تملك التشغيلة."""
    _need(user, "dg", "head")
    if batch.status == Batch.Status.RECALLED:
        raise RuleViolation("RCL-01", "التشغيلة مسحوبة مسبقًا.")
    holders = holdings(batch)
    batch.status = Batch.Status.RECALLED
    batch.save()
    r = Recall.objects.create(number=f"RCL-{timezone.localdate().year}-{Recall.objects.count() + 1:03d}", batch=batch,
                              grade=grade, reason=reason, decided_by=user)
    for est, qty in holders:
        RecallNotice.objects.create(recall=r, establishment=est, quantity_held=qty)
    audit(user, f"صدر قرار السحب {r.number} وأُشعرت {len(holders)} منشأة", batch, reason)
    return r


@transaction.atomic
def acknowledge_recall(notice, quantity_stopped):
    """RCL-03: تأكيد المنشأة للاستلام والكمية الموقوفة."""
    if notice.acknowledged_at:
        return notice
    notice.acknowledged_at = timezone.now()
    notice.quantity_stopped = int(quantity_stopped)
    notice.save()
    return notice


# ---------- التحقق العام ----------

def verify(gtin=None, batch_no=None, query=None):
    """PUB-01/INS-05: مسجل؟ مفرج عنه؟ مسحوب؟ سعره؟"""
    product, batch = None, None
    if batch_no:
        qs = Batch.objects.filter(number__iexact=batch_no.strip())
        if gtin:
            qs = qs.filter(product__gtin=gtin)
        batch = qs.select_related("product").first()
        product = batch.product if batch else None
    if not product and gtin:
        product = Product.objects.filter(gtin=gtin.strip()).first()
    if not product and query:
        q = arabic_normalize(query)
        product = Product.objects.filter(Q(search_text__contains=q) | Q(gtin=query.strip()) | Q(reg_no__iexact=query.strip())).first()
        if not product:
            batch = Batch.objects.filter(number__iexact=query.strip()).select_related("product").first()
            product = batch.product if batch else None
    if not product:
        return {"result": "unknown", "label": "غير موجود في سجل الأدوية المسجلة"}
    price = product.current_price
    recall = batch.recalls.first() if batch else None
    if batch and batch.status == Batch.Status.RECALLED:
        result, label = "recalled", "هذه التشغيلة مسحوبة من السوق"
    elif not product.is_registered:
        result, label = "not_registered", f"تسجيل هذا الدواء {product.get_status_display()}"
    elif batch and batch.status != Batch.Status.RELEASED:
        result, label = "not_released", f"هذه التشغيلة {batch.get_status_display()} ولم يُفرج عنها للبيع"
    elif batch and batch.is_expired:
        result, label = "expired", "هذه التشغيلة منتهية الصلاحية"
    else:
        result, label = "ok", "دواء مسجل لدى الهيئة"
    return {"result": result, "label": label, "product": product, "batch": batch, "price": price, "recall": recall,
            "recalls": Recall.objects.filter(batch__product=product).select_related("batch")}


# ---------- البلاغات ----------

SERIOUS_OUTCOMES = {"وفاة", "تنويم", "إعاقة"}


@transaction.atomic
def create_report(kind, product_text, description, batch_text="", serious_outcome="", reporter_type="مواطن",
                  governorate="", photo_name=""):
    product = verify(query=product_text).get("product")
    r = Report.objects.create(
        number=f"RPT-{Report.objects.count() + 1001}", kind=kind, product_text=product_text, product=product,
        batch_text=batch_text, description=description, serious_outcome=serious_outcome, reporter_type=reporter_type,
        severity=Report.Severity.SERIOUS if serious_outcome in SERIOUS_OUTCOMES else Report.Severity.NON_SERIOUS,
        governorate=governorate, photo_name=photo_name)
    if product:  # PV-04: كشف الإشارات
        recent = Report.objects.filter(product=product, at__gte=timezone.now() - timedelta(days=30)).count()
        if recent >= 3 and not Alert.objects.filter(kind=Alert.Kind.SIGNAL, message__contains=product.trade_name, resolved=False).exists():
            Alert.objects.create(kind=Alert.Kind.SIGNAL, message=f"إشارة سلامة: {recent} بلاغات عن {product} خلال 30 يومًا")
    return r


# ---------- التفتيش ----------

# قوائم الزيارة، ومنها شروط المقر في لائحة 333 (م5 وم27) ومهام التفتيش في لائحة 3/2014 (م4 وم5)
_SUPPLIER = ["الصيدلي المسؤول حاضر", "مساحة المخزن لا تقل عن 36 مترًا مربعًا", "الحرارة لا تتجاوز 24 درجة ومقياس حرارة ثابت",
             "خزائن مقفلة للأدوية الخطرة والمخدرة", "ثلاجة للقاحات والأصناف المبردة", "مكان منفصل للمواد القابلة للاشتعال",
             "أدوات إطفاء الحريق", "أرفف وطبليات مناسبة", "وسيلة نقل مناسبة للأدوية", "عزل المنتهي والمحجوز في مكان مستقل",
             "سجلات الوارد والمنصرف محدثة", "فواتير رسمية مكتملة البيانات", "ختم المستورد واسم الوكيل وسعر الهيئة على العبوات",
             "لا عينات مجانية ولا أدوية حكومية أو معونات معروضة للبيع"]
INSPECTION_CHECKLIST = {
    "agent": _SUPPLIER + ["مكتب علمي ومكان للإدارة والعرض", "مخزون استراتيجي يكفي ثلاثة أشهر للأصناف الأساسية"],
    "importer": _SUPPLIER + ["مكتب علمي ومكان للإدارة والعرض", "مخزون استراتيجي يكفي ثلاثة أشهر للأصناف الأساسية"],
    "manufacturer": ["الصيدلي المسؤول حاضر", "سجلات الإنتاج مرقمة ومختومة من الهيئة ومحدثة يوميًا",
                     "شهادة تحليل لكل تشغيلة", "تطبيق أسس التصنيع الجيد", "عزل المرفوض والمرتجع"],
    "pharmacy": ["الصيدلي المسؤول حاضر", "الترخيص معلّق في مكان ظاهر", "ثلاجة الأدوية بين 2 و8 درجات", "لا أدوية منتهية على الرفوف",
                 "الأسعار المعروضة مطابقة", "دفتر الأدوية الخاضعة للرقابة محدث"],
    "warehouse": ["الصيدلي المسؤول حاضر", "مكان عرض لا يقل عن 12 مترًا مربعًا", "مساحة المخزن لا تقل عن 36 مترًا مربعًا",
                  "تسجيل الحرارة والرطوبة يومي", "فصل المرتجعات والمحجوز", "لا أدوية منتهية في المخزون",
                  "مطابقة الرصيد مع سجل التتبع", "فواتير رسمية مكتملة البيانات", "وسيلة نقل مناسبة للأدوية"],
}


@transaction.atomic
def complete_visit(visit, user, checks, findings="", violation_article="", critical=False, fine_amount=0,
                   rule=None, value=None, items=1):
    """INS-04/INS-06: تنفيذ الزيارة وتحرير المحضر. المخالفة تُختار من جدول اللائحة فتُحسب الغرامة آليًا."""
    visit = type(visit).objects.select_for_update().get(pk=visit.pk)
    if visit.done_at:
        raise RuleViolation("VISIT-DONE", "هذه الزيارة مكتملة.")
    if visit.inspector_id != user.id or getattr(getattr(user, "profile", None), "role", None) != "inspector":
        raise RuleViolation("ROLE", "الزيارة مسندة لمفتش آخر.")
    visit.checklist, visit.findings, visit.done_at = checks, findings, timezone.now()
    if rule is not None:
        from apps.compliance.services import record_violation

        visit.violation, _ = record_violation(visit.establishment, user, rule, findings, value, items)
    elif violation_article:
        v = Violation.objects.create(establishment=visit.establishment, article=violation_article,
                                     description=findings or "مخالفة من زيارة تفتيش", critical=critical)
        visit.violation = v
        if fine_amount:
            Fine.objects.create(establishment=visit.establishment, violation=v, amount=int(fine_amount), reason=violation_article)
    visit.save()
    audit(user, "أُنجزت زيارة تفتيش", visit, findings)
    return visit
