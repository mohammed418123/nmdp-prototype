"""منطق تصاريح النقل: الانتقالات بين الحالات وصلاحية كل انتقال، التحقق من الأصناف والكميات، والإصدار."""

import datetime
import re

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from apps.control.models import GeneralSettings, next_number
from apps.control.perms import has_perm
from apps.core.models import audit
from apps.docs.models import DocType, IssuedDocument
from apps.docs.render import base_context, render as render_doc

from .models import PermitEvent, PermitExecution, PermitItem, TransportPermit

S = TransportPermit.Status

# الانتقال: (من الحالات، إلى الحالة، الصلاحية المطلوبة في وحدة التصاريح، الاسم)
TRANSITIONS = {
    "submit": ({S.DRAFT, S.NEEDS_COMPLETION}, S.SUBMITTED, "submit", "تقديم الطلب"),
    "receive": ({S.SUBMITTED}, S.UNDER_REVIEW, "receive", "استلام الطلب للمراجعة"),
    "return": ({S.SUBMITTED, S.UNDER_REVIEW, S.AWAITING_APPROVAL}, S.NEEDS_COMPLETION, "return", "إعادته لاستكمال البيانات"),
    "refer": ({S.UNDER_REVIEW}, S.AWAITING_APPROVAL, "review", "رفعه للاعتماد"),
    "approve": ({S.AWAITING_APPROVAL}, S.APPROVED, "approve", "اعتماد وإصدار التصريح"),
    "issue": ({S.APPROVED}, S.ISSUED, "approve", "إصدار التصريح"),
    "reject": ({S.SUBMITTED, S.UNDER_REVIEW, S.AWAITING_APPROVAL}, S.REJECTED, "reject", "رفض الطلب"),
    "execute": ({S.ISSUED, S.IN_EXECUTION}, S.IN_EXECUTION, "check", "تسجيل مرور أو تنفيذ"),
    "suspend": ({S.ISSUED, S.IN_EXECUTION}, S.SUSPENDED, "cancel", "إيقاف التصريح"),
    "resume": ({S.SUSPENDED}, S.ISSUED, "reopen", "رفع الإيقاف"),
    "cancel": ({S.DRAFT, S.SUBMITTED, S.UNDER_REVIEW, S.NEEDS_COMPLETION, S.AWAITING_APPROVAL, S.APPROVED, S.ISSUED,
                S.IN_EXECUTION, S.SUSPENDED}, S.CANCELLED, "cancel", "إلغاء"),
    "extend": ({S.ISSUED, S.IN_EXECUTION}, S.ISSUED, "approve", "تمديد الصلاحية"),
}
NEEDS_REASON = {"return", "reject", "suspend", "cancel", "extend", "resume"}


class PermitError(Exception):
    pass


def is_requester(user, p):
    prof = getattr(user, "profile", None)
    return bool(prof and prof.is_facility_role and prof.establishment_id == p.sender_id)


def can_do(user, p, op):
    if op not in TRANSITIONS:
        return False
    states, _to, action, _n = TRANSITIONS[op]
    if p.status not in states:
        return False
    if is_requester(user, p):
        return (op == "submit" and user.profile.can_submit) or (op == "cancel" and p.status in (S.DRAFT, S.SUBMITTED, S.NEEDS_COMPLETION))
    return has_perm(user, "permits", action)


def available_ops(user, p):
    return [(op, TRANSITIONS[op][3]) for op in TRANSITIONS if op != "issue" and can_do(user, p, op)] + \
        ([("issue", TRANSITIONS["issue"][3])] if can_do(user, p, "issue") else [])


def log(p, user, action, frm, to, note=""):
    PermitEvent.objects.create(permit=p, user=user, action=action, from_status=frm, to_status=to, note=note)
    audit(user, f"permits.{action}", p, f"{TRANSITIONS.get(action, (0, 0, 0, action))[3]}: {frm} ← {to}. {note}".strip())


def refresh_expiry(qs=None):
    """التصاريح السارية التي تجاوزت تاريخ صلاحيتها تصبح منتهية."""
    today = timezone.localdate()
    qs = qs if qs is not None else TransportPermit.objects.all()
    n = 0
    for p in qs.filter(status__in=[S.ISSUED, S.IN_EXECUTION], valid_until__lt=today):
        frm = p.status
        p.status = S.EXPIRED
        p.save(update_fields=["status", "updated_at"])
        PermitEvent.objects.create(permit=p, action="expire", from_status=frm, to_status=S.EXPIRED, note="انتهت مدة الصلاحية")
        n += 1
    return n


# ---------------- التحقق من البيانات ----------------

def check_items(p):
    """يعيد قائمة مشاكل تمنع الاعتماد، ويحدّث تنبيهات كل صنف للمراجعة."""
    from apps.supply.services import holdings
    problems = []
    today = timezone.localdate()
    items = list(p.items.select_related("product", "batch"))
    if not items:
        problems.append("لا توجد أصناف في الطلب.")
    seen = {}
    for it in items:
        flags = []
        if not it.qty and not it.bonus:
            flags.append("الكمية صفر")
        if it.exp_date and it.exp_date < today:
            flags.append("منتهي الصلاحية")
            problems.append(f"الصنف {it.trade_name} ({it.batch_no}) منتهي الصلاحية.")
        if it.product_id is None:
            flags.append("غير مربوط بصنف مسجل")
        elif it.product.status != "registered":
            flags.append(f"حالة الصنف في السجل: {it.product.get_status_display()}")
        if it.batch_id:
            if it.batch.status in ("recalled", "held", "destroyed"):
                flags.append(f"التشغيلة {it.batch.get_status_display()}")
                problems.append(f"التشغيلة {it.batch_no} للصنف {it.trade_name} {it.batch.get_status_display()}، لا تُنقل.")
            held = dict((e.pk, q) for e, q in holdings(it.batch))
            have = held.get(p.sender_id)
            if have is not None:
                used = PermitItem.objects.filter(batch=it.batch, permit__sender=p.sender,
                                                 permit__status__in=[S.APPROVED, S.ISSUED, S.IN_EXECUTION]) \
                    .exclude(permit=p).aggregate(q=Sum("qty"), b=Sum("bonus"))
                already = (used["q"] or 0) + (used["b"] or 0)
                want = seen.get(it.batch_id, 0) + it.total
                if want + already > have:
                    flags.append(f"الكمية تتجاوز رصيد المرسل ({have}، منها {already} في تصاريح سارية)")
                    problems.append(f"كمية {it.trade_name} ({it.batch_no}) تتجاوز رصيد المرسل المسجل.")
            else:
                flags.append("لا رصيد مسجل للمرسل من هذه التشغيلة")
            seen[it.batch_id] = seen.get(it.batch_id, 0) + it.total
        elif it.batch_no:
            flags.append("التشغيلة غير مسجلة في النظام")
        txt = "؛ ".join(flags)
        if txt != it.flags or it.verified != (not flags):
            it.flags, it.verified = txt, not flags
            it.save(update_fields=["flags", "verified"])
    if p.invoice_no:
        dup = TransportPermit.objects.filter(sender=p.sender, invoice_no=p.invoice_no,
                                             status__in=[S.APPROVED, S.ISSUED, S.IN_EXECUTION, S.EXECUTED]).exclude(pk=p.pk)
        if p.source_id:
            dup = dup.exclude(pk=p.source_id)
        if dup.exists():
            problems.append(f"الفاتورة {p.invoice_no} استُخدمت في التصريح {dup.first()}.")
    if not p.sender.license_valid:
        problems.append(f"ترخيص {p.sender.name} غير ساري.")
    if not p.driver_id or not p.vehicle_id:
        problems.append("بيانات السائق والسيارة ناقصة.")
    return problems


# ---------------- تنفيذ الانتقالات ----------------

@transaction.atomic
def transition(user, p, op, note="", base_url="", **extra):
    p = TransportPermit.objects.select_for_update().get(pk=p.pk)
    if not can_do(user, p, op):
        raise PermitError("هذا الإجراء ليس ضمن صلاحياتك أو لا يناسب حالة الطلب الآن.")
    if op in NEEDS_REASON and not note.strip():
        raise PermitError("اكتب السبب.")
    frm = p.status
    to = TRANSITIONS[op][1]
    if op == "submit":
        if not p.items.exists():
            raise PermitError("أضف الأصناف قبل تقديم الطلب.")
        if not p.request_no:
            p.request_no = next_number("TRQ", branch=p.branch, obj=p)
    elif op == "receive":
        p.assigned_to = p.assigned_to or user
    elif op == "refer":
        problems = check_items(p)
        if problems and not extra.get("force"):
            raise PermitError("لا يمكن رفعه للاعتماد قبل معالجة: " + " ".join(problems))
        p.reviewed_by = user
    elif op == "approve":
        problems = check_items(p)
        if problems:
            raise PermitError("لا يمكن الاعتماد: " + " ".join(problems))
        p.approved_by, p.approved_at = user, timezone.now()
    elif op == "execute":
        PermitExecution.objects.create(permit=p, by=user, place=extra.get("place") or "—", note=note, final=bool(extra.get("final")))
        if p.use == p.Use.SINGLE or extra.get("final"):
            to = S.EXECUTED
    elif op == "extend":
        days = int(extra.get("days") or 0)
        if days <= 0 or days > 60:
            raise PermitError("اكتب عدد أيام التمديد (من 1 إلى 60).")
        p.valid_until = (p.valid_until or timezone.localdate()) + datetime.timedelta(days=days)
    elif op in ("reject", "return", "suspend", "cancel"):
        p.status_reason = note
        if op == "cancel" and p.document_id and not p.document.cancelled_at:
            d = p.document
            d.cancelled_at, d.cancelled_by, d.cancel_reason = timezone.now(), user, f"إلغاء التصريح: {note}"
            d.save()
    p.status = to
    p.save()
    log(p, user, op, frm, to, note)
    if op == "approve" or op == "extend":
        issue(user, p, base_url, reason=note if op == "extend" else "")
    if op == "approve" and p.source_id and p.is_amendment:
        old = p.source
        if old.status in (S.ISSUED, S.IN_EXECUTION, S.SUSPENDED):
            transition_system(old, S.CANCELLED, user, f"عُدّل بالتصريح {p.number}")
    return p


def transition_system(p, to, user, note):
    frm = p.status
    p.status, p.status_reason = to, note
    p.save()
    if to == S.CANCELLED and p.document_id and not p.document.cancelled_at:
        d = p.document
        d.cancelled_at, d.cancelled_by, d.cancel_reason = timezone.now(), user, note
        d.save()
    PermitEvent.objects.create(permit=p, user=user, action="system", from_status=frm, to_status=to, note=note)


def permit_context(p, base_ctx):
    g = GeneralSettings.get()
    n, total = p.totals()
    items = [it.as_doc() for it in p.items.all()]
    addressees = [tuple((x.split("|") + ["المحترم"])[:2]) for x in g["permit_addressees"].splitlines() if x.strip()]
    f = lambda d: d.strftime("%Y/%m/%d") if d else ""  # noqa: E731
    base_ctx.update({
        "permit": {"number": p.number, "request_no": p.request_no, "subject": p.subject, "goods_type": p.goods_type,
                   "from_place": p.from_place, "to_place": p.to_place, "cartons": p.cartons, "items_count": n, "total_qty": total,
                   "first_item": items[0]["trade_name"] if items else "", "last_item": items[-1]["trade_name"] if items else "",
                   "invoice_no": p.invoice_no, "invoice_date": f(p.invoice_date), "valid_days": p.valid_days,
                   "valid_until": f(p.valid_until), "use": p.get_use_display(), "kind": str(p.kind or ""),
                   "transport_mode": str(p.transport_mode or ""), "conditions": g["permit_conditions"], "notes_text": g["permit_notes"],
                   "addressees": addressees, "addressee_1": addressees[0][0] if addressees else "",
                   "addressee_2": addressees[1][0] if len(addressees) > 1 else "", "addressee_3": addressees[2][0] if len(addressees) > 2 else "",
                   "notes": p.notes, "travel_date": f(p.travel_date)},
        "sender": {"name": p.sender.name, "uid": p.sender.uid, "address": p.sender.address, "governorate": str(p.sender.governorate),
                   "license_expiry": f(p.sender.license_expiry)},
        "receiver": {"name": p.receiver_label, "address": p.receiver_address or (p.receiver.address if p.receiver else "")},
        "driver": {"name": p.driver.name if p.driver else "", "id_no": p.driver.id_no if p.driver else "",
                   "phone": p.driver.phone if p.driver else "", "license_no": p.driver.license_no if p.driver else ""},
        "vehicle": {"kind": str(p.vehicle.kind or "") if p.vehicle else "", "plate": p.vehicle.plate if p.vehicle else "",
                    "color": p.vehicle.color if p.vehicle else ""},
        "items": items,
    })
    return base_ctx


def issue(user, p, base_url, reason=""):
    """يصدر مستند التصريح: رقم رسمي، Word وPDF، رمز تحقق، أرشفة ثابتة. التمديد يصدر نسخة جديدة ويلغي السابقة."""
    from apps.control.models import AuthorityProfile
    dt = DocType.objects.get(code="TRN")
    base_url = base_url or GeneralSettings.get()["public_url"] or "http://127.0.0.1:8000"
    tpl = dt.current_template()
    old = p.document
    number = next_number(dt.sequence or "TRN", branch=p.branch, obj=p)
    today = timezone.localdate()
    if not p.valid_until or not old:
        p.valid_until = today + datetime.timedelta(days=max(p.valid_days, 1) - 1)
    import secrets
    token = secrets.token_urlsafe(18)
    auth = AuthorityProfile.current()
    ctx = base_context(doc_type=dt, number=number, token=token, base_url=base_url, branch=p.branch, auth=auth,
                       title=dt.name, when=today)
    p.number = number
    ctx = permit_context(p, ctx)
    docx, pdf = render_doc(dt, tpl, ctx)
    n, total = p.totals()
    public = {"الجهة المرسلة": p.sender.name, "من": p.from_place, "إلى": p.to_place, "عدد الأصناف": n,
              "صالح حتى": p.valid_until.strftime("%Y/%m/%d"), "_valid_until": p.valid_until.isoformat()}
    stored = {k: v for k, v in ctx.items() if k not in ("verification", "logo", "_image_mm")}
    stored["_public"] = public
    stored["_staff_url"] = f"/permits/{p.pk}/"
    doc = IssuedDocument.objects.create(doc_type=dt, template=tpl, number=number, title=f"{dt.name} {number}", object_type="TransportPermit",
                                        object_id=str(p.pk), authority_version=auth.version, branch=p.branch, docx=docx, pdf=pdf,
                                        context=stored, token=token, issued_by=user)
    if old and not old.cancelled_at:
        old.cancelled_at, old.cancelled_by, old.cancel_reason, old.superseded_by = timezone.now(), user, f"استُبدل بالإصدار {number}. {reason}", doc
        old.save()
    frm = p.status
    p.document = doc
    p.status = S.ISSUED
    p.save()
    PermitEvent.objects.create(permit=p, user=user, action="issue", from_status=frm, to_status=S.ISSUED, note=f"صدر برقم {number}")
    audit(user, "permits.issue", p, f"إصدار التصريح {number}")
    return doc


def public_status(object_id):
    """تستدعيها صفحة التحقق العامة لمعرفة حالة التصريح الآن."""
    p = TransportPermit.objects.filter(pk=object_id).first()
    if not p:
        return None
    if p.status in (S.ISSUED, S.IN_EXECUTION) and p.valid_until and p.valid_until < timezone.localdate():
        return "expired", "منتهي الصلاحية"
    ok = {S.ISSUED: "valid", S.IN_EXECUTION: "valid"}
    label = p.get_status_display()
    if p.status == S.EXECUTED:
        label += " (استُخدم ولا يصلح لنقل آخر)" if p.use == p.Use.SINGLE else ""
    return ok.get(p.status, p.status), label


# ---------------- الإكمال التلقائي ----------------

GS1 = re.compile(r"\(?01\)?(\d{14})|\(?17\)?(\d{6})|\(?10\)?([\w\-]{1,20})")


def parse_gs1(code):
    """يقرأ نص الماسح لرمز GS1: (01) GTIN، (17) تاريخ الانتهاء YYMMDD، (10) التشغيلة."""
    code = (code or "").strip().replace("\x1d", "|")
    out = {}
    m = re.search(r"\(01\)(\d{14})|^01(\d{14})", code)
    if m:
        out["gtin"] = m.group(1) or m.group(2)
    m = re.search(r"\(17\)(\d{6})|(?:^01\d{14}|\|)17(\d{6})", code) or re.search(r"17(\d{6})(?=10|\||$)", code)
    if m:
        v = next(g for g in m.groups() if g)
        try:
            out["exp_date"] = datetime.date(2000 + int(v[:2]), int(v[2:4]), max(1, int(v[4:6]) or 28)).isoformat()
        except ValueError:
            pass
    m = re.search(r"\(10\)([^\(\|]{1,20})", code) or re.search(r"(?:\||\d{6})10([^\|]{1,20})$", code)
    if m:
        out["batch"] = m.group(1).strip()
    if not out and code.isdigit() and len(code) in (8, 12, 13, 14):
        out["gtin"] = code.zfill(14)
    return out


def product_info(product):
    site = product.site
    return {"product": product.pk, "trade_name": product.trade_name, "generic_name": product.substance.name,
            "dosage_form": product.form, "strength": product.strength, "pack": product.pack,
            "manufacturer": site.manufacturer.name, "country": site.manufacturer.country, "reg_no": product.reg_no or "",
            "status": product.get_status_display(), "registered": product.status == "registered"}


HEADER_MAP = {
    "trade_name": ["الاسم التجاري", "اسم الصنف", "الصنف", "trade name", "trade_name", "item", "product", "name"],
    "generic_name": ["الاسم العلمي", "المادة الفعالة", "generic", "generic_name", "scientific name"],
    "dosage_form": ["الشكل الصيدلاني", "الشكل", "form", "dosage form"],
    "strength": ["التركيز", "strength"], "pack": ["العبوة", "pack", "packing"],
    "manufacturer": ["الشركة المصنعة", "المصنع", "manufacturer"], "country": ["بلد المنشأ", "المنشأ", "country", "origin"],
    "reg_no": ["رقم التسجيل", "reg no", "reg_no", "registration"], "batch_no": ["رقم التشغيلة", "التشغيلة", "batch", "lot", "batch no"],
    "mfg_date": ["تاريخ الإنتاج", "الإنتاج", "mfg", "mfg date", "production date"],
    "exp_date": ["تاريخ الانتهاء", "الانتهاء", "exp", "expiry", "exp date", "expiry date"],
    "unit": ["الوحدة", "unit"], "qty": ["الكمية", "qty", "quantity"], "bonus": ["الكمية المجانية", "المجاني", "بونص", "bonus", "free"],
    "note": ["ملاحظات", "ملاحظة", "note", "notes"],
}


def map_headers(header):
    idx = {}
    norm = [str(h).strip().lower() for h in header]
    for key, names in HEADER_MAP.items():
        for i, h in enumerate(norm):
            if h in [n.lower() for n in names] and i not in idx.values():
                idx[key] = i
                break
    return idx


def parse_date(v):
    v = str(v or "").strip()
    if not v:
        return None
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%d/%m/%Y", "%d-%m-%Y", "%m/%Y", "%Y-%m", "%Y/%m"):
        try:
            d = datetime.datetime.strptime(v[:10], fmt).date()
            return d
        except ValueError:
            continue
    try:  # رقم تاريخ من Excel
        n = float(v)
        if 20000 < n < 80000:
            return datetime.date(1899, 12, 30) + datetime.timedelta(days=int(n))
    except ValueError:
        pass
    return None


def to_int(v):
    try:
        return max(0, int(float(str(v).replace(",", "").strip() or 0)))
    except ValueError:
        return 0


def enrich_item(it, sender=None):
    """يربط الصنف بالسجل الوطني والتشغيلة إن وجدهما، ويكمل الحقول الناقصة دون تغيير ما أدخله المستخدم."""
    from apps.registry.models import Product
    from apps.supply.models import Batch
    prod = None
    if it.get("product"):
        prod = Product.objects.filter(pk=it["product"]).first()
    if not prod and it.get("reg_no"):
        prod = Product.objects.filter(reg_no=it["reg_no"]).first()
    if not prod and it.get("gtin"):
        prod = Product.objects.filter(gtin=it["gtin"]).first()
    if not prod and it.get("trade_name"):
        prod = Product.objects.filter(trade_name__iexact=it["trade_name"].strip()).first()
    if prod:
        for k, v in product_info(prod).items():
            if k in ("status", "registered"):
                continue
            if not it.get(k):
                it[k] = v
        it["product"] = prod.pk
        if it.get("batch_no"):
            b = Batch.objects.filter(product=prod, number=it["batch_no"]).first()
            if b:
                it["batch"] = b.pk
                it.setdefault("mfg_date", b.mfg_date)
                it["mfg_date"] = it.get("mfg_date") or b.mfg_date
                it["exp_date"] = it.get("exp_date") or b.exp_date
    return it
