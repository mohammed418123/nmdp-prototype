"""منطق دورة حياة الطلب. كل انتقال بين الحالات يمر من هنا، فتُطبَّق قواعد العمل آليًا لا يدويًا."""

from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.core.models import Establishment, audit
from apps.core.rules import RuleViolation
from apps.registry.models import ActiveSubstance, ManufacturingSite, Price, PricingFormula, Product

from .models import (COMMITTEE_SERVICES, REQUIRED_DOCS, SERVICE_SLA_DAYS, Application, Attachment, Certificate,
                     Clarification, Decision, Event, FeeSchedule, Invoice, Service, StageReview, Status, Vote)


def _today():
    return timezone.localdate()


def log(app, user, text):
    Event.objects.create(application=app, user=user if getattr(user, "is_authenticated", False) else None, text=text)
    audit(user, text, app)


def role(user):
    return getattr(getattr(user, "profile", None), "role", None)


# ---------- إنشاء الطلب وتقديمه ----------

def create_application(user, establishment, service, product=None, data=None):
    app = Application.objects.create(service=service, establishment=establishment, product=product,
                                     data=data or {}, created_by=user)
    for name in REQUIRED_DOCS[service]:
        Attachment.objects.create(application=app, name=name)
    log(app, user, "أُنشئت مسودة الطلب")
    return app


def attach(app, attachment, file_name, user=None):
    if app.status not in (Status.DRAFT, Status.AWAITING_APPLICANT, Status.COMPLETENESS):
        raise RuleViolation("APP-LOCKED", "لا يمكن تغيير المرفقات في هذه المرحلة")
    if attachment.provided:
        attachment.version += 1
    attachment.file_name = file_name
    attachment.uploaded_at = timezone.now()
    attachment.save()
    log(app, user, f"رُفع المرفق «{attachment.name}» (الإصدار {attachment.version})")


def _check_establishment_can_apply(est, service):
    # BR-04: لا تُقدَّم طلبات من منشأة ترخيصها منتهٍ أو موقوف، عدا طلب التجديد
    if service != Service.EST_RENEW and not est.license_valid:
        raise RuleViolation("BR-04", "ترخيص المنشأة منتهٍ أو موقوف، والمتاح فقط طلب تجديد الترخيص.")
    if service == Service.EST_RENEW:
        # BR-12: لا يُجدَّد ترخيص منشأة عليها غرامة غير مسددة أو مخالفة حرجة مفتوحة
        unpaid = est.fines.filter(paid_at=None, waived_at=None)
        if unpaid.exists():
            total = sum(f.amount for f in unpaid)
            raise RuleViolation("BR-12", f"على المنشأة غرامات غير مسددة بمبلغ {total:,} ريال، وتُسدَّد قبل طلب التجديد.")
        if est.violations.filter(is_open=True, critical=True).exists():
            raise RuleViolation("BR-12", "على المنشأة مخالفة حرجة مفتوحة، ولا يُقبَل التجديد قبل إغلاقها.")
        if est.license_status in (Establishment.License.SUSPENDED, Establishment.License.CANCELLED):
            raise RuleViolation("EST-08", "الترخيص موقوف أو ملغى بقرار، والتجديد يحتاج قرارًا برفع الإيقاف.")


def check_import_allowed(product, exceptional=False):
    """BR-01 وREG-10: لا إذن استيراد لمنتج غير مسجل أو معلق أو بلا سعر نافذ، إلا بالمسار الاستثنائي."""
    if exceptional:
        return
    if product is None or not product.is_registered:
        raise RuleViolation("BR-01", f"لا يمكن طلب إذن استيراد: تسجيل «{product}» {product.get_status_display() if product else 'غير موجود'}.")
    if product.current_price is None:
        raise RuleViolation("BR-01", f"لا يمكن طلب إذن استيراد: لا يوجد سعر نافذ لـ«{product}». قدّم طلب تسعير أولًا.")
    if not product.site.gmp_valid:
        raise RuleViolation("MFR-03", f"شهادة GMP لموقع التصنيع «{product.site}» منتهية، فلا تصدر أذونات استيراد جديدة.")
    m = product.site.manufacturer
    if m.registration_expiry and m.registration_expiry < _today():  # لائحة 333 م16
        raise RuleViolation("T-16", f"تسجيل الشركة «{m.name}» انتهى في {m.registration_expiry:%Y/%m/%d} ولم يُجدد، فلا تصدر أذونات استيراد لأصنافها.")


def _precheck(app):
    d = app.data
    if app.service == Service.IMPORT:
        check_import_allowed(app.product, d.get("exceptional"))
        if int(d.get("quantity") or 0) <= 0:
            raise RuleViolation("IMP-01", "حدد الكمية المطلوبة.")
    if app.service == Service.REG_NEW:
        site = ManufacturingSite.objects.get(pk=d["site_id"])
        if not site.gmp_valid:  # BR-05
            raise RuleViolation("BR-05", f"شهادة GMP لموقع التصنيع «{site}» منتهية، فلا يُسجَّل عليه منتج.")
        if site.manufacturer.agent_id != app.establishment_id:
            raise RuleViolation("MFR-01", "مقدم الطلب ليس الوكيل المعتمد لهذه الشركة.")
    if app.service == Service.PRICING:
        if app.product is None or app.product.status != Product.Status.REGISTERED:
            raise RuleViolation("PRC-01", "التسعير لمنتج مسجل فقط.")
        if float(d.get("cif_usd") or 0) <= 0:
            raise RuleViolation("PRC-01", "أدخل سعر المصنع CIF.")


@transaction.atomic
def submit(app, user):
    p = getattr(user, "profile", None)
    if p is None or not p.can_submit or p.establishment_id != app.establishment_id:
        raise RuleViolation("ROLE", "التقديم لمدير المنشأة أو الصيدلي المسؤول فقط؛ موظف المنشأة يحفظ المسودة.")
    if app.status != Status.DRAFT:
        raise RuleViolation("APP-STATE", "الطلب مقدَّم مسبقًا.")
    _check_establishment_can_apply(app.establishment, app.service)
    _precheck(app)
    app.status = Status.SUBMITTED
    app.submitted_at = timezone.now()
    app.save()
    log(app, user, "قُدِّم الطلب")
    # FIN-02: فاتورة تلقائية، ولا يبدأ التقييم قبل السداد
    amount = FeeSchedule.fee_for(app.service)
    Invoice.objects.create(application=app, amount=amount, reference=Invoice.new_reference())
    app.status = Status.AWAITING_PAYMENT
    app.save()
    log(app, user, f"صدرت فاتورة بمبلغ {amount:,} ريال")
    return app


@transaction.atomic
def confirm_payment(app, reference, user=None):
    """FIN-03: مطابقة السداد بالرقم المرجعي (من البنك أو بوابة الدفع)."""
    inv = app.invoice
    if inv.reference != reference:
        raise RuleViolation("FIN-03", "الرقم المرجعي لا يطابق الفاتورة.")
    if inv.paid_at:
        return app
    inv.paid_at = timezone.now()
    inv.save()
    app.status = Status.COMPLETENESS
    app.save()
    log(app, user, f"تأكد السداد بالرقم المرجعي {reference}")
    return app


# ---------- الاستقبال والتقييم ----------

@transaction.atomic
def check_completeness(app, user, assign_to=None):
    if role(user) not in ("reception", "head", "admin"):
        raise RuleViolation("ROLE", "فحص الاكتمال لموظف الاستقبال.")
    if app.status != Status.COMPLETENESS:
        raise RuleViolation("APP-STATE", "الطلب ليس في مرحلة فحص الاكتمال.")
    missing = [a.name for a in app.attachments.filter(required=True) if not a.provided]
    if missing:
        ask_clarification(app, user, "نواقص في المستندات الإلزامية: " + "، ".join(missing))
        return app
    start_review(app, user, assign_to)
    return app


def start_review(app, user, assign_to=None):
    # BR-06: لا يبدأ تقييم أي طلب قبل اكتمال مستنداته الإلزامية وسداد رسومه
    if not hasattr(app, "invoice") or not app.invoice.paid_at:
        raise RuleViolation("BR-06", "لا يبدأ التقييم قبل سداد الرسوم.")
    if app.attachments.filter(required=True, file_name="").exists():
        raise RuleViolation("BR-06", "لا يبدأ التقييم قبل اكتمال المستندات الإلزامية.")
    app.status = Status.UNDER_REVIEW
    app.stage = app.stages[0][0]
    app.review_started_at = timezone.now()
    app.due_date = _today() + timedelta(days=SERVICE_SLA_DAYS[app.service])
    if assign_to:
        app.assigned_to = assign_to
    app.save()
    log(app, user, "اكتمل الملف وبدأ التقييم" + (f"، وأُسند إلى {assign_to.profile.full_name}" if assign_to else ""))


def assign(app, user, reviewer):
    if role(user) not in ("head", "admin", "reception"):
        raise RuleViolation("ROLE", "التوزيع لرئيس القسم.")
    app.assigned_to = reviewer
    app.save()
    log(app, user, f"أُسند الطلب إلى {reviewer.profile.full_name}")


@transaction.atomic
def review_stage(app, user, recommendation, note=""):
    if role(user) not in ("reviewer", "head"):
        raise RuleViolation("ROLE", "التقييم للمقيّم الفني.")
    if app.status != Status.UNDER_REVIEW:
        raise RuleViolation("APP-STATE", "الطلب ليس قيد التقييم.")
    codes = [s[0] for s in app.stages]
    StageReview.objects.create(application=app, stage=app.stage, reviewer=user, recommendation=recommendation, note=note)
    label = dict(app.stages)[app.stage]
    log(app, user, f"أنهى تقييم مرحلة «{label}»: {StageReview.Rec(recommendation).label}")
    i = codes.index(app.stage)
    if i + 1 < len(codes):
        app.stage = codes[i + 1]
    else:
        app.stage = "committee" if app.service in COMMITTEE_SERVICES else "decision"
        app.status = Status.AWAITING_DECISION
    app.save()
    return app


@transaction.atomic
def ask_clarification(app, user, question):
    """REG-04 وBR-10: الاستيضاح يوقف عداد الهيئة حتى الرد، مع مهلة رد للمنشأة."""
    if app.is_final:
        raise RuleViolation("APP-STATE", "الطلب مغلق.")
    Clarification.objects.create(application=app, question=question, asked_by=user)
    app.data = {**app.data, "_resume": app.status}
    app.status = Status.AWAITING_APPLICANT
    app.paused_since = _today()
    app.reply_deadline = _today() + timedelta(days=settings.NMDP["REPLY_DEADLINE_DAYS"])
    app.save()
    log(app, user, "طُلب استيضاح من المنشأة وتوقفت المهلة")


@transaction.atomic
def answer_clarification(app, user, text):
    if app.status != Status.AWAITING_APPLICANT:
        raise RuleViolation("APP-STATE", "لا يوجد استيضاح مفتوح.")
    c = app.clarifications.filter(answered_at=None).last()
    c.answer, c.answered_at = text, timezone.now()
    c.save()
    paused = (_today() - app.paused_since).days if app.paused_since else 0
    app.paused_days += paused
    if app.due_date:
        app.due_date += timedelta(days=paused)
    app.status = app.data.pop("_resume", Status.UNDER_REVIEW)
    app.paused_since = None
    app.reply_deadline = None
    app.save()
    log(app, user, f"ردّت المنشأة على الاستيضاح، واستُؤنفت المهلة (أُضيف {paused} يوم)")


def close_overdue_replies():
    """BR-10: يُغلق الطلب بعد انقضاء مهلة الرد دون إجابة. تُشغَّل يوميًا (مهمة خلفية)."""
    closed = []
    for app in Application.objects.filter(status=Status.AWAITING_APPLICANT, reply_deadline__lt=_today()):
        Decision.objects.create(application=app, kind=Decision.Kind.CLOSE, note="انقضت مهلة الرد دون إجابة (BR-10)")
        app.status = Status.CLOSED
        app.save()
        log(app, None, "أُغلق الطلب لانقضاء مهلة الرد")
        closed.append(app)
    return closed


# ---------- اللجنة والقرار ----------

def can_vote(app, member):
    """BR-07: عضو اللجنة المرتبط بالشركة يُستبعد من التصويت آليًا."""
    p = member.profile
    if p.role != "committee":
        return False, "التصويت لأعضاء اللجنة فقط."
    if p.conflicts.filter(pk=app.establishment_id).exists():
        return False, "لك صلة بالجهة مقدمة الطلب، فاستُبعدت آليًا من التصويت على هذا الملف (BR-07)."
    return True, ""


@transaction.atomic
def vote(session, app, member, choice, declared_no_conflict):
    ok, msg = can_vote(app, member)
    if not ok:
        raise RuleViolation("BR-07", msg)
    if not declared_no_conflict:
        raise RuleViolation("BR-07", "أقرّ بعدم تضارب المصالح قبل التصويت.")
    if app.status != Status.AWAITING_DECISION:
        raise RuleViolation("APP-STATE", "الملف ليس بانتظار قرار اللجنة.")
    v, _ = Vote.objects.update_or_create(session=session, application=app, member=member,
                                         defaults={"choice": choice, "no_conflict_declared": True})
    log(app, member, f"صوّت عضو اللجنة: {v.get_choice_display()}")
    return v


def committee_result(app):
    votes = list(app.votes.all())
    yes = sum(v.choice == "yes" for v in votes)
    no = sum(v.choice == "no" for v in votes)
    return {"yes": yes, "no": no, "total": len(votes), "passed": yes > no and yes >= 2}


@transaction.atomic
def decide(app, user, approve, note=""):
    r = role(user)
    if r not in ("head", "dg"):
        raise RuleViolation("ROLE", "الاعتماد لرئيس القسم أو المدير التنفيذي.")
    if app.status != Status.AWAITING_DECISION:
        raise RuleViolation("APP-STATE", "الطلب ليس بانتظار القرار.")
    # BR-07: من قيّم الملف لا يعتمده
    if app.reviews.filter(reviewer=user).exists():
        raise RuleViolation("BR-07", "قيّمتَ هذا الملف، فلا يمكنك اعتماده. يعتمده مستوى آخر.")
    if app.service == Service.IMPORT and app.data.get("exceptional") and r != "dg":
        raise RuleViolation("IMP-02", "المسار الاستثنائي يعتمده المدير التنفيذي.")
    if approve and app.service in COMMITTEE_SERVICES:
        res = committee_result(app)
        if not res["passed"]:
            raise RuleViolation("REG-05", f"لم تُقرّ اللجنة الملف بعد ({res['yes']} موافق من {res['total']}). يلزم صوتان موافقان وأغلبية.")
    if not approve and not note.strip():
        raise RuleViolation("DEC", "القرار بالرفض يحتاج سببًا مكتوبًا.")
    d = Decision.objects.create(application=app, kind=Decision.Kind.APPROVE if approve else Decision.Kind.REJECT, by=user, note=note)
    app.status = Status.APPROVED if approve else Status.REJECTED
    app.stage = ""
    app.save()
    log(app, user, f"صدر القرار {d.number}: {'اعتماد' if approve else 'رفض'}" + (f" — {note}" if note else ""))
    if approve:
        _apply_effects(app, user)
    return d


def _new_gtin():
    base = "62900000" + f"{Product.objects.count() + 1:05d}"
    total = sum(int(c) * (3 if i % 2 == 0 else 1) for i, c in enumerate(reversed(base)))
    return base + str((10 - total % 10) % 10)


def _apply_effects(app, user):
    d = app.data
    today = _today()
    if app.service == Service.REG_NEW:
        n = Product.objects.exclude(reg_no=None).count() + 1
        product = Product.objects.create(
            reg_no=f"REG-{today.year}-{n:04d}", trade_name=d["trade_name"], strength=d["strength"], form=d["form"],
            pack=d["pack"], substance=ActiveSubstance.objects.get(pk=d["substance_id"]),
            site=ManufacturingSite.objects.get(pk=d["site_id"]), agent=app.establishment,
            dispense=d.get("dispense", Product.Dispense.RX), shelf_life_months=int(d.get("shelf_life_months", 36)),
            status=Product.Status.REGISTERED, gtin=_new_gtin(), registered_on=today,
            renewal_date=today.replace(year=today.year + settings.NMDP["PRODUCT_REGISTRATION_YEARS"]),  # لائحة 333 م23
        )
        app.product = product
        app.save()
        Certificate.objects.create(code=Certificate.new_code(), kind=Certificate.Kind.PRODUCT, application=app,
                                   product=product, establishment=app.establishment,
                                   title=f"شهادة تسجيل {product} رقم {product.reg_no}", valid_until=product.renewal_date)
        log(app, user, f"سُجّل المنتج برقم {product.reg_no} وصدرت شهادة التسجيل")
    elif app.service == Service.PRICING:
        f = PricingFormula.current()
        res = f.compute(d["cif_usd"])
        price = Price.objects.create(product=app.product, cif_usd=d["cif_usd"], pharmacist_price=res["pharmacist"],
                                     public_price=res["public"], decision_no=app.decisions.last().number, effective_from=today)
        Certificate.objects.create(code=Certificate.new_code(), kind=Certificate.Kind.PRICE, application=app, product=app.product,
                                   establishment=app.establishment, title=f"قرار سعر {app.product}: {price.public_price:,} ريال للجمهور")
        log(app, user, f"اعتُمد سعر الجمهور {price.public_price:,} ريال وسعر الصيدلي {price.pharmacist_price:,} ريال")
    elif app.service == Service.IMPORT:
        from apps.supply.models import ImportPermit

        qty = int(d["quantity"])
        permit = ImportPermit.objects.create(
            number=f"IMPP-{today.year}-{ImportPermit.objects.count() + 1:04d}", application=app, establishment=app.establishment,
            product=app.product, quantity=qty, remaining=qty, port=d.get("port", "ميناء عدن"),
            valid_until=today + timedelta(days=180), exceptional=bool(d.get("exceptional")))
        Certificate.objects.create(code=Certificate.new_code(), kind=Certificate.Kind.IMPORT, application=app, product=app.product,
                                   establishment=app.establishment, title=f"إذن استيراد {permit.number}: {app.product} — {qty:,} عبوة",
                                   valid_until=permit.valid_until)
        log(app, user, f"صدر إذن الاستيراد {permit.number} صالحًا حتى {permit.valid_until}")
    elif app.service == Service.EST_RENEW:
        est = app.establishment
        start = max(today, est.license_expiry)
        # لائحة 333 م44: قيد المستورد والوكيل يُجدد كل ثلاث سنوات؛ وبقية المنشآت سنويًا كما في التصميم
        years = settings.NMDP["IMPORTER_REGISTRATION_YEARS"] if est.kind in (Establishment.Kind.AGENT, Establishment.Kind.IMPORTER) else 1
        est.license_expiry = start.replace(year=start.year + years)
        est.license_status = Establishment.License.ACTIVE
        est.save()
        Certificate.objects.create(code=Certificate.new_code(), kind=Certificate.Kind.LICENSE, application=app,
                                   establishment=est, title=f"ترخيص {est.get_kind_display()} {est.name}", valid_until=est.license_expiry)
        log(app, user, f"جُدّد الترخيص حتى {est.license_expiry}")


@transaction.atomic
def revoke(decision, user, note):
    """BR-08: لا تعديل على قرار معتمد، بل قرار لاحق مرتبط به."""
    if role(user) not in ("head", "dg"):
        raise RuleViolation("ROLE", "إلغاء القرار لرئيس القسم أو المدير التنفيذي.")
    d = Decision.objects.create(application=decision.application, kind=Decision.Kind.REVOKE, by=user, note=note, supersedes=decision)
    decision.application.certificates.update(revoked=True)
    log(decision.application, user, f"صدر القرار {d.number} بإلغاء القرار {decision.number}: {note}")
    return d
