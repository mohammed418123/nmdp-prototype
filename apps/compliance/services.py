"""منطق ما تطلبه اللوائح. كل قاعدة ترفع RuleViolation برمز يشير إلى اللائحة والمادة."""

from collections import defaultdict
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.conf import settings
from django.db import transaction
from django.db.models import Max, Sum
from django.utils import timezone

from apps.core.models import Establishment, Fine, Violation, audit
from apps.core.rules import RuleViolation
from apps.registry.models import Manufacturer, Product

from .models import Complaint, Destruction, DistributorAppointment, PenaltyRule, Seizure, SeizureLine


def _role(user):
    return getattr(getattr(user, "profile", None), "role", None)


def _need(user, *roles):
    if _role(user) not in roles:
        raise RuleViolation("ROLE", "هذا الإجراء ليس من صلاحيات دورك.")


def _today():
    return timezone.localdate()


# ---------- جدول الجزاءات ----------

def assess(rule, establishment, value=None, items=1):
    """يحسب الغرامة لبند من الجدول: الأساس، وعدد الأصناف أو قيمة البضاعة، والتكرار."""
    repeat_no = establishment.violations.filter(rule=rule).count() + 1
    if rule.basis == PenaltyRule.Basis.FIXED:
        amount = rule.amount
    elif rule.basis == PenaltyRule.Basis.PER_ITEM:
        amount = rule.amount * max(1, int(items or 1))
    elif rule.basis == PenaltyRule.Basis.PERCENT:
        if not value:
            raise RuleViolation("PEN-VALUE", f"البند «{rule.title}» يحسب غرامته نسبة من قيمة البضاعة، فأدخل القيمة.")
        amount = int((Decimal(str(value)) * rule.percent / 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    else:
        amount = 0
    doubled = repeat_no > 1 and rule.doubles_on_repeat
    if doubled:
        amount *= 2
    return {"amount": amount, "repeat_no": repeat_no, "doubled": doubled,
            "repeat_action": rule.repeat_action if repeat_no > 1 else "",
            "fix_by": _today() + timedelta(days=rule.grace_days) if rule.grace_days else None}


@transaction.atomic
def record_violation(establishment, user, rule, description="", value=None, items=1):
    """يسجّل المخالفة من الجدول. ما له مهلة تصحيح لا تصدر غرامته إلا بعد المتابعة."""
    a = assess(rule, establishment, value, items)
    v = Violation.objects.create(
        establishment=establishment, rule=rule, repeat_no=a["repeat_no"], fix_by=a["fix_by"], critical=rule.critical,
        article=f"{rule.reference}: {rule.title}", description=description or rule.title,
        assessed_amount=a["amount"])
    if a["amount"] and not a["fix_by"]:
        Fine.objects.create(establishment=establishment, violation=v, amount=a["amount"], reason=v.article)
    note = f"التكرار رقم {a['repeat_no']}" + (" والغرامة مضاعفة" if a["doubled"] else "")
    if a["repeat_action"]:
        note += f"، والإجراء عند التكرار: {a['repeat_action']}"
    audit(user, f"سُجّلت مخالفة: {rule.title}", v, note)
    return v, a


@transaction.atomic
def follow_up(violation, user, fixed):
    """متابعة مخالفة لها مهلة: إن صُححت تُغلق دون غرامة، وإلا تصدر الغرامة بعد انتهاء المهلة."""
    _need(user, "inspector", "head", "dg")
    if not violation.is_open:
        raise RuleViolation("PEN-CLOSED", "المخالفة مغلقة.")
    if fixed:
        violation.is_open = False
        violation.save()
        audit(user, "صُححت المخالفة خلال المهلة وأُغلقت دون غرامة", violation)
        return None
    if violation.fix_by and violation.fix_by > _today():
        raise RuleViolation("PEN-GRACE", f"مهلة التصحيح تنتهي في {violation.fix_by:%Y/%m/%d}، ولا تصدر الغرامة قبلها.")
    amount = violation.assessed_amount or 0
    if violation.rule and violation.rule.doubles_on_repeat:
        amount *= 2  # لم يصحح بعد المهلة: تضاعف (البند 5 من المادة 28)
    fine = Fine.objects.create(establishment=violation.establishment, violation=violation, amount=amount,
                               reason=violation.article + " (لم تُصحح خلال المهلة)")
    audit(user, f"لم تُصحح المخالفة خلال المهلة فصدرت غرامة {amount:,} ريال", violation)
    return fine


# ---------- محاضر الضبط والإتلاف ----------

def seized_quantity(batch, establishment):
    """الكمية المحجوزة بمحاضر ضبط مفتوحة، فلا تُباع قبل الإفراج (لائحة التفتيش م28 بند 23)."""
    return SeizureLine.objects.filter(batch=batch, seizure__establishment=establishment,
                                      seizure__status__in=[Seizure.Status.AT_LAB, Seizure.Status.CONFISCATED,
                                                           Seizure.Status.REANALYSIS]).aggregate(s=Sum("quantity"))["s"] or 0


@transaction.atomic
def open_seizure(user, establishment, lines, reason, rule=None, closure_days=0, violator_signed=False, refusal_note="", visit=None):
    """م18 وم19: المفتش يحجز ويسحب عينة من كل تشغيلة ويحرر المحضر."""
    from apps.supply.models import Sample
    from apps.supply.services import holdings

    _need(user, "inspector")
    from apps.controls.models import Mandate
    permits = Mandate.current().filter(officer=user, site=establishment, visit__inspector=user,
        visit__establishment=establishment, visit__done_at=None).exclude(judicial="").exclude(reference="")
    if visit is not None:
        permits = permits.filter(visit=visit)
    if permits.count() != 1:
        raise RuleViolation("I-18", "يلزم تكليف كتابي ساري ومحدد للزيارة مع توثيق صفة الضبطية القضائية.")
    if not lines:
        raise RuleViolation("SEZ-LINES", "حدد التشغيلات المحجوزة وكمياتها.")
    if int(closure_days or 0) > settings.NMDP["MAX_CLOSURE_DAYS"]:
        raise RuleViolation("I-19", f"الإغلاق في محضر الضبط لا يتجاوز {settings.NMDP['MAX_CLOSURE_DAYS']} أيام.")
    if not violator_signed and not refusal_note.strip():
        raise RuleViolation("I-20", "يوقّع المخالف على المحضر، وإن رفض يُكتب ذلك في المحضر.")
    s = Seizure.objects.create(number=f"SEZ-{_today().year}-{Seizure.objects.count() + 1:04d}", establishment=establishment,
                               inspector=user, rule=rule, reason=reason, closure_days=int(closure_days or 0),
                               violator_signed=violator_signed, refusal_note=refusal_note)
    for batch, qty in lines:
        held = dict((e.pk, q) for e, q in holdings(batch)).get(establishment.pk, 0) - seized_quantity(batch, establishment)
        if int(qty) <= 0 or int(qty) > held:
            raise RuleViolation("SEZ-QTY", f"الكمية المحجوزة من {batch.number} يجب أن تكون بين 1 ورصيد المنشأة ({held:,}).")
        sample = Sample.objects.create(code=f"SMP-{Sample.objects.count() + 1:05d}", batch=batch, reason=Sample.Reason.SEIZURE,
                                       taken_by=user)
        SeizureLine.objects.create(seizure=s, batch=batch, quantity=int(qty), sample=sample)
    audit(user, f"حُرر محضر الضبط {s.number} وأُرسلت العينات للمختبر", s, reason)
    return s


def lab_state(seizure):
    """نتيجة المختبر لعينات المحضر: pending أو pass أو fail."""
    results = [getattr(l.sample, "result", None) for l in seizure.lines.select_related("sample")]
    if any(r is None or not r.approved for r in results):
        return "pending"
    return "pass" if all(r.conforming for r in results) else "fail"


@transaction.atomic
def settle_seizure(seizure, user):
    """م21: إن طابق التحليل يُفرج فورًا، وإلا تُصادر الكمية وتُحال للإتلاف على نفقة المنشأة."""
    _need(user, "head", "dg", "inspector")
    if seizure.status not in (Seizure.Status.AT_LAB, Seizure.Status.REANALYSIS):
        raise RuleViolation("SEZ-STATE", "المحضر محسوم مسبقًا.")
    state = lab_state(seizure)
    if state == "pending":
        raise RuleViolation("I-21", "لم تُعتمد نتائج كل عينات المحضر بعد.")
    seizure.settled_by, seizure.settled_at = user, timezone.now()
    if state == "pass":
        seizure.status = Seizure.Status.RELEASED
        seizure.save()
        audit(user, f"أُفرج عن المحجوز في المحضر {seizure.number} لمطابقة التحليل", seizure)
        return seizure
    seizure.status = Seizure.Status.CONFISCATED
    seizure.save()
    Destruction.objects.get_or_create(seizure=seizure, defaults={
        "number": f"DST-{_today().year}-{Destruction.objects.count() + 1:04d}", "source": Destruction.Source.SEIZURE,
        "establishment": seizure.establishment,
        "lines": [{"batch_id": l.batch_id, "quantity": l.quantity} for l in seizure.lines.all()]})
    audit(user, f"صودر المحجوز في المحضر {seizure.number} لعدم مطابقة التحليل، وأُحيل للإتلاف", seizure)
    return seizure


@transaction.atomic
def request_reanalysis(seizure, user, requested_by, lab_name):
    """م22: لصاحب الشأن طلب إعادة التحليل في مختبر إقليمي معتمد على نفقته، قبل الإتلاف."""
    _need(user, "head", "dg")
    if seizure.status != Seizure.Status.CONFISCATED or (getattr(seizure, "destruction", None) and seizure.destruction.done_at):
        raise RuleViolation("I-22", "إعادة التحليل تُطلب بعد المصادرة وقبل الإتلاف فقط.")
    if not requested_by.strip() or not lab_name.strip():
        raise RuleViolation("I-22", "اذكر اسم طالب إعادة التحليل والمختبر المعتمد.")
    seizure.status = Seizure.Status.REANALYSIS
    seizure.reanalysis_requested_by, seizure.reanalysis_lab = requested_by, lab_name
    seizure.save()
    audit(user, f"طُلبت إعادة تحليل المحجوز في {seizure.number} في {lab_name} على نفقة الطالب", seizure)
    return seizure


@transaction.atomic
def reanalysis_result(seizure, user, conforming):
    _need(user, "head", "dg")
    if seizure.status != Seizure.Status.REANALYSIS:
        raise RuleViolation("SEZ-STATE", "لا يوجد طلب إعادة تحليل مفتوح لهذا المحضر.")
    seizure.status = Seizure.Status.RELEASED if conforming else Seizure.Status.CONFISCATED
    seizure.save()
    if conforming and getattr(seizure, "destruction", None):
        seizure.destruction.delete()
    audit(user, "نتيجة إعادة التحليل: " + ("مطابقة وأُفرج عن المحجوز" if conforming else "غير مطابقة وتبقى المصادرة"), seizure)
    return seizure


@transaction.atomic
def request_destruction(establishment, user, lines):
    """م42: المنشأة تبلّغ عن أصنافها المنتهية أو قريبة الانتهاء بكشف وطلب إتلاف."""
    from apps.supply.services import holdings

    p = getattr(user, "profile", None)
    if not p or p.establishment_id != establishment.pk or not p.can_submit:
        raise RuleViolation("ROLE", "طلب الإتلاف لمدير المنشأة أو الصيدلي المسؤول.")
    clean = []
    for batch, qty in lines:
        held = dict((e.pk, q) for e, q in holdings(batch)).get(establishment.pk, 0)
        if int(qty) <= 0 or int(qty) > held:
            raise RuleViolation("TRK-03", f"الكمية من {batch.number} أكبر من رصيد المنشأة ({held:,}).")
        clean.append({"batch_id": batch.pk, "quantity": int(qty)})
    d = Destruction.objects.create(number=f"DST-{_today().year}-{Destruction.objects.count() + 1:04d}",
                                   source=Destruction.Source.NEAR_EXPIRY, establishment=establishment, lines=clean)
    audit(user, f"طلبت المنشأة إتلاف أصناف منتهية أو قريبة الانتهاء ({d.number})", d)
    return d


@transaction.atomic
def execute_destruction(destruction, user, prosecution_rep, env_health_rep, trade_rep, trader_present, cost=0):
    """م43: الإتلاف بحضور النيابة والصحة البيئية والتجارة، وعلى نفقة المنشأة."""
    from apps.supply.models import Batch, Movement
    from apps.supply.services import holdings

    _need(user, "head", "dg", "inspector")
    if destruction.done_at:
        raise RuleViolation("DST-DONE", "نُفذ الإتلاف مسبقًا.")
    if destruction.seizure and destruction.seizure.status != Seizure.Status.CONFISCATED:
        raise RuleViolation("I-22", "لا إتلاف قبل حسم المحضر بالمصادرة، ولا أثناء إعادة التحليل.")
    if not all(x.strip() for x in (prosecution_rep, env_health_rep, trade_rep)):
        raise RuleViolation("I-43", "يلزم حضور مندوبي النيابة وصحة البيئة ووزارة التجارة وتسجيل أسمائهم.")
    destruction.prosecution_rep, destruction.env_health_rep, destruction.trade_rep = prosecution_rep, env_health_rep, trade_rep
    destruction.trader_present, destruction.cost = bool(trader_present), int(cost or 0)
    destruction.done_at, destruction.done_by = timezone.now(), user
    destruction.save()
    est = destruction.establishment
    for line in destruction.lines:
        batch = Batch.objects.get(pk=line["batch_id"])
        Movement.objects.create(batch=batch, kind=Movement.Kind.DESTRUCTION, from_est=est, quantity=line["quantity"])
        if not holdings(batch):
            batch.status = Batch.Status.DESTROYED
            batch.save()
    if destruction.seizure:
        destruction.seizure.status = Seizure.Status.DESTROYED
        destruction.seizure.save()
    audit(user, f"نُفذ الإتلاف {destruction.number} بحضور اللجنة، والتكلفة على المنشأة {destruction.cost:,} ريال", destruction)
    return destruction


# ---------- الشكاوى والتظلمات ----------

@transaction.atomic
def receive_complaint(user, kind, name, phone, address, subject, details, establishment=None, violation=None):
    """م15: الشكوى تشمل بيانات مقدمها والمشكو منه وموضوعها."""
    if not all(x and str(x).strip() for x in (name, phone, address, subject, details)):
        raise RuleViolation("I-15", "تُستكمل بيانات مقدم الشكوى (الاسم والهاتف والعنوان) والموضوع والتفاصيل.")
    if kind == Complaint.Kind.COMPLAINT and establishment is None:
        raise RuleViolation("I-15", "حدد المنشأة المشكو منها.")
    if kind == Complaint.Kind.GRIEVANCE:
        if violation is None:
            raise RuleViolation("I-8", "التظلم يكون من محضر مخالفة محدد.")
        establishment = violation.establishment
    c = Complaint.objects.create(number=f"CMP-{_today().year}-{Complaint.objects.count() + 1:04d}", kind=kind,
                                 complainant_name=name, complainant_phone=phone, complainant_address=address,
                                 establishment=establishment, violation=violation, subject=subject, details=details)
    audit(user, f"استُلمت {c.get_kind_display()} {c.number}", c)
    return c


@transaction.atomic
def refer_complaint(complaint, user, study_note):
    """م16: الإدارة المختصة تدرس الشكوى وترفعها برأيها، فتبدأ مهلة البت (خمسة أيام)."""
    _need(user, "head", "inspector")
    if complaint.status != Complaint.Status.RECEIVED:
        raise RuleViolation("CMP-STATE", "رُفعت الشكوى مسبقًا.")
    if not study_note.strip():
        raise RuleViolation("I-16", "اكتب رأي الإدارة المختصة قبل الرفع.")
    complaint.study_note, complaint.referred_at = study_note, timezone.now()
    complaint.decision_due = _today() + timedelta(days=settings.NMDP["COMPLAINT_DECISION_DAYS"])
    complaint.status = Complaint.Status.REFERRED
    complaint.save()
    audit(user, f"رُفعت {complaint.number} لرئيس الهيئة، والبت قبل {complaint.decision_due:%Y/%m/%d}", complaint)
    return complaint


@transaction.atomic
def decide_complaint(complaint, user, accepted, reason):
    """م17: رئيس الهيئة يبت بقرار مسبب. الأثر المالي يحتاج قرارًا مستقلًا."""
    _need(user, "dg")
    if complaint.status != Complaint.Status.REFERRED:
        raise RuleViolation("CMP-STATE", "لا يُبت إلا في شكوى رفعتها الإدارة المختصة.")
    if not reason.strip():
        raise RuleViolation("I-17", "القرار مسبب: اكتب الأسباب.")
    complaint.status = Complaint.Status.ACCEPTED if accepted else Complaint.Status.REJECTED
    complaint.decision_reason, complaint.decided_by, complaint.decided_at = reason, user, timezone.now()
    complaint.save()
    audit(user, f"بُت في {complaint.number}: {complaint.get_status_display()}", complaint, reason)
    return complaint


# ---------- الموزعون ----------

@transaction.atomic
def appoint_distributor(user, principal, distributor, governorate):
    """م51: خمسة موزعين على الأكثر للمستورد في المحافظة. م52: للموزع موقع واحد في المحافظة."""
    _need(user, "head", "dg", "reviewer")
    if principal.kind not in (Establishment.Kind.AGENT, Establishment.Kind.IMPORTER, Establishment.Kind.MANUFACTURER):
        raise RuleViolation("T-27", "تعيين الموزعين للمستورد أو الوكيل أو المصنع المحلي.")
    if distributor.kind != Establishment.Kind.WAREHOUSE or not distributor.license_valid:
        raise RuleViolation("T-27", "الموزع يجب أن يكون مخزن أدوية بترخيص ساري.")
    limit = settings.NMDP["MAX_DISTRIBUTORS_PER_GOVERNORATE"]
    current = DistributorAppointment.objects.filter(principal=principal, governorate=governorate, active=True)
    if current.filter(distributor=distributor).exists():
        raise RuleViolation("T-51", "الموزع معيّن مسبقًا لهذه الجهة في هذه المحافظة.")
    if current.count() >= limit:
        raise RuleViolation("T-51", f"لـ{principal.name} {limit} موزعين في {governorate}، وهو الحد الأعلى في اللائحة.")
    if distributor.cr_number and Establishment.objects.filter(cr_number=distributor.cr_number, kind=Establishment.Kind.WAREHOUSE,
                                    governorate=governorate).exclude(pk=distributor.pk).exists():
        raise RuleViolation("T-52", f"لـ{distributor.name} أكثر من موقع في {governorate}، واللائحة تسمح بموقع واحد.")
    a = DistributorAppointment.objects.create(principal=principal, distributor=distributor, governorate=governorate)
    audit(user, f"عُيّن {distributor.name} موزعًا لـ{principal.name} في {governorate}", a)
    return a


# ---------- دورات التسجيل والتجديد ----------

def registry_review(today=None):
    """ما تستحقه السجلات اليوم حسب اللائحة 333: نوافذ التجديد، والتسجيلات المنتهية، والأصناف غير المسوقة."""
    from apps.supply.models import Batch

    today = today or _today()
    window = timedelta(days=settings.NMDP["RENEWAL_WINDOW_DAYS"])
    rows = []
    last_batch = dict(Batch.objects.values_list("product").annotate(m=Max("mfg_date")))
    for p in Product.objects.filter(status=Product.Status.REGISTERED).select_related("agent", "site__manufacturer"):
        if p.renewal_date and p.renewal_date < today:
            rows.append(("expired", p, f"انتهى التسجيل في {p.renewal_date:%Y/%m/%d} دون تجديد، فيُعد ملغى", "T-25", "cancel"))
        elif p.renewal_date and p.renewal_date <= today + window:
            rows.append(("window", p, f"نافذة التجديد مفتوحة، وينتهي التسجيل في {p.renewal_date:%Y/%m/%d}", "T-23", ""))
        years = settings.NMDP["NOT_MARKETED_CANCEL_YEARS"]
        if p.pk not in last_batch and p.registered_on and p.registered_on <= today - timedelta(days=365 * years):
            rows.append(("not_marketed", p, f"لم يُستورد أو يُسوَّق خلال {years} سنتين من تسجيله في {p.registered_on:%Y/%m/%d}",
                         "T-25", "cancel"))
        elif p.pk in last_batch and last_batch[p.pk] <= today - timedelta(days=365):
            rows.append(("not_imported", p, f"آخر تشغيلة أُنتجت في {last_batch[p.pk]:%Y/%m/%d}، ولم يُستورد منذ أكثر من سنة",
                         "I-28-9", "fine"))
    for m in Manufacturer.objects.exclude(registration_expiry=None).select_related("agent"):
        if m.registration_expiry < today:
            rows.append(("company_expired", m, f"انتهى تسجيل الشركة في {m.registration_expiry:%Y/%m/%d}، فلا أذونات استيراد جديدة",
                         "T-16", ""))
        elif m.registration_expiry <= today + window:
            rows.append(("company_window", m, f"نافذة تجديد تسجيل الشركة مفتوحة، وينتهي في {m.registration_expiry:%Y/%m/%d}",
                         "T-16", ""))
    return rows


@transaction.atomic
def cancel_registration(product, user, reason):
    _need(user, "dg", "head")
    if product.status == Product.Status.CANCELLED:
        raise RuleViolation("REG-STATE", "التسجيل ملغى مسبقًا.")
    product.status = Product.Status.CANCELLED
    product.save()
    product.certificates.filter(kind="product").update(revoked=True)
    audit(user, f"أُلغي تسجيل {product} ({product.reg_no})", product, reason)
    return product


# ---------- البيان الدوري والمخزون الاستراتيجي ----------

def periodic_statement(establishment, start, end):
    """لائحة التفتيش م5: بيان دوري بالكميات الواردة والمباعة، والمشتري والسعر، والرصيد."""
    from apps.supply.models import Movement
    from apps.supply.services import holdings

    moves = (Movement.objects.filter(at__date__gte=start, at__date__lte=end)
             .filter(models_q_from_or_to(establishment)).select_related("batch__product", "from_est__governorate", "to_est"))
    per = defaultdict(lambda: {"in": 0, "out": 0, "sales": [], "balance": 0})
    for m in moves:
        row = per[m.batch.product]
        if m.to_est_id == establishment.pk:
            row["in"] += m.quantity
        if m.from_est_id == establishment.pk:
            row["out"] += m.quantity
            if m.kind == m.Kind.SALE:
                row["sales"].append(m)
    batches = {m.batch for m in moves}
    for b in batches:
        q = dict((e.pk, q) for e, q in holdings(b)).get(establishment.pk, 0)
        per[b.product]["balance"] += q
    missing_invoices = sum(1 for r in per.values() for m in r["sales"] if not m.invoice_no)
    return sorted(per.items(), key=lambda x: x[0].trade_name), missing_invoices


def models_q_from_or_to(est):
    from django.db.models import Q

    return Q(from_est=est) | Q(to_est=est)


def stock_cover(product):
    """أشهر التغطية = الرصيد الوطني ÷ متوسط الاستهلاك الشهري (البيع للصيدليات والصرف) خلال 90 يومًا."""
    from apps.supply.models import Movement
    from apps.supply.services import holdings

    stock = sum(q for b in product.batches.filter(status="released") for _, q in holdings(b))
    since = timezone.now() - timedelta(days=90)
    used = (Movement.objects.filter(batch__product=product, at__gte=since, kind=Movement.Kind.DISPENSE).aggregate(s=Sum("quantity"))["s"] or 0) + \
           (Movement.objects.filter(batch__product=product, at__gte=since, kind=Movement.Kind.SALE,
                                    to_est__kind=Establishment.Kind.PHARMACY).aggregate(s=Sum("quantity"))["s"] or 0)
    monthly = used / 3
    months = round(stock / monthly, 1) if monthly else None
    need = settings.NMDP["STRATEGIC_STOCK_MONTHS"]
    return {"stock": stock, "monthly": round(monthly), "months": months,
            "short": product.strategic and months is not None and months < need}
