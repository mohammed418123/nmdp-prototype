from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.forms.models import model_to_dict
from django.utils.timezone import localdate
from datetime import timedelta
from apps.core.models import audit, Establishment
from apps.supply.models import Batch
from .models import Grant, Office, Permit, Serial
from .demo_setup import training_admin, TRAINING_REF, OLD_TRAINING_REF


def grants(user):
    if (
        not user.is_authenticated
        or not user.is_active
        or getattr(getattr(user, "profile", None), "establishment_id", None)
    ):
        return Grant.objects.none()
    result = Grant.current().filter(user=user)
    from .network import restricted, units_for
    if restricted(user):  # موظف الفرع: تفويضاته داخل وحداته فقط مهما مُنح خارجها
        result = result.filter(branch__in=units_for(user))
    if not training_admin(user):
        result = result.exclude(reference__in=[TRAINING_REF, OLD_TRAINING_REF])
    return result


def full_training_access(user, branch=None):
    if not training_admin(user):
        return False
    qs = grants(user).filter(reference=TRAINING_REF, create=True, review=True, approve=True)
    return qs.filter(branch=branch).exists() if branch is not None else qs.exists()


COMPANY_KINDS = (Establishment.Kind.AGENT, Establishment.Kind.IMPORTER, Establishment.Kind.MANUFACTURER)


def applicant_company(user):
    if not user.is_authenticated or not user.is_active:
        return None
    profile = getattr(user, "profile", None)
    if profile and profile.establishment_id and profile.establishment.kind in COMPANY_KINDS:
        return profile.establishment
    return None


def company_can_submit(user):
    return bool(applicant_company(user) and user.profile.can_submit)


def available(user):
    from django.db.models import Q
    company = applicant_company(user)
    visible = Permit.objects.all()
    if not full_training_access(user):
        visible = visible.exclude(Q(state="مسودة") & ~Q(author=user))
    else:
        scope = grants(user).filter(reference=TRAINING_REF).values("branch_id")
        visible = visible.exclude(Q(state="مسودة") & ~Q(author=user) & ~Q(branch_id__in=scope))
    if company:
        return visible.filter(Q(kind=Permit.Kind.SALE, source=company) | Q(kind=Permit.Kind.RETURN, target=company))
    from .network import posted_center
    if posted_center(user):  # موظف المركز يرى تصاريح كل الفروع، والإجراء عليها بتفويض
        return visible
    return visible.filter(branch_id__in=grants(user).values("branch_id"))


def can_edit_draft(p, user):
    return ((p.author_id == user.pk or full_training_access(user, p.branch)) and p.state in ("مسودة", "معاد للاستكمال")
            and not p.branch.is_closed and
            (grants(user).filter(branch=p.branch, create=True).exists() or company_can_submit(user)))


def can_delete_draft(p, user):
    return (p.state == "مسودة" and p.number is None and (p.author_id == user.pk or full_training_access(user, p.branch)) and
            (grants(user).filter(branch=p.branch, create=True).exists() or company_can_submit(user)))


def declared_quantity(row):
    """Preserve the total on legacy records; new records have one quantity."""
    return int(row["qty"]) + int(row.get("bonus", 0))


def eligible_batches():
    return Batch.objects.filter(status="released", exp_date__gt=localdate(), product__status="registered").select_related("product").order_by("product__trade_name", "number")


def expiry_limit(p):
    dates = Batch.objects.filter(pk__in=[r["batch"] for r in p.lines]).values_list("exp_date", flat=True)
    return min([p.source.license_expiry, p.target.license_expiry] + [d-timedelta(days=1) for d in dates])


def suggested_expiry(p):
    return min(localdate()+timedelta(days=3), expiry_limit(p))


def validate_draft(p):
    if p.branch.is_closed or p.source_id == p.target_id or p.branch.area_id != p.company.governorate_id:
        raise ValidationError("تحقق من الفرع المختص واختلاف المرسل والمستلم")
    if p.company.kind not in COMPANY_KINDS:
        raise ValidationError("الشركة هي مقدمة الطلب")
    ids = [r["batch"] for r in p.lines]
    if len(ids) != len(set(ids)):
        raise ValidationError("لا تكرر التشغيلة في المسودة")


def allowed(p, user):
    g = grants(user).filter(branch=p.branch)
    result = []
    demo_admin = full_training_access(user, p.branch)
    if p.state == "مسودة" and can_edit_draft(p, user):
        result.append("تقديم")
    if p.state == "مقدم" and (demo_admin or p.author_id != user.pk) and g.filter(review=True).exists():
        result += ["مراجعة", "إرجاع"]
    if (
        p.state == "تمت المراجعة"
        and (demo_admin or user.pk not in (p.author_id, p.reviewer_id))
        and g.filter(approve=True).exists()
    ):
        result += ["إصدار", "رفض"]
    if p.state == "صادر" and (demo_admin or user.pk != p.author_id) and g.filter(revoke=True).exists():
        result += ["إلغاء"]
    if g.filter(dispatch=True).exists():
        if p.state == "صادر" and p.expires >= localdate():
            result.append("بدء النقل")
        if p.state == "قيد التنفيذ":
            result.append("تأكيد الوصول")
    if (
        p.state == "معاد للاستكمال"
        and (demo_admin or user.pk == p.author_id)
        and (g.filter(create=True).exists() or company_can_submit(user))
    ):
        result += ["استكمال"]
    if p.branch.is_closed:
        result = [action for action in result if action in ("إلغاء", "تأكيد الوصول")]
    return result


def validate(p):
    day = localdate()
    if p.branch.is_closed:
        raise ValidationError("الفرع مغلق إداريًا ولا يستقبل معاملات جديدة")
    if p.kind not in Permit.Kind.values:
        raise ValidationError("نوع الطلب غير معروف")
    if p.source_id == p.target_id:
        raise ValidationError("اختر منشأتين مختلفتين للمرسل والمستلم")
    if p.branch.area_id != p.company.governorate_id:
        raise ValidationError(f"اختر فرع محافظة {p.company.governorate} المختص بالمنشأة")
    if p.company.kind not in COMPANY_KINDS:
        raise ValidationError("اختر شركة أو وكيلًا أو مستوردًا أو مصنعًا في جهة تقديم الطلب")
    if p.kind == Permit.Kind.RETURN and (not p.original_invoice.strip() or not p.return_reason.strip()):
        raise ValidationError("أدخل مرجع مستند البيع الأصلي وسبب الرجوع")
    if not p.source.license_valid:
        raise ValidationError(f"ترخيص المرسل «{p.source.name}» غير سارٍ")
    if not p.target.license_valid:
        raise ValidationError(f"ترخيص المستلم «{p.target.name}» غير سارٍ")
    if p.date > day:
        raise ValidationError("تاريخ المستند لا يمكن أن يكون بعد اليوم")
    ids = [r["batch"] for r in p.lines]
    if not ids:
        raise ValidationError("أضف صنفًا وتشغيلة واحدة على الأقل")
    if len(ids) != len(set(ids)):
        raise ValidationError("التشغيلة مكررة؛ اجمع الكمية المصرح بها في سطر واحد")
    if any(declared_quantity(r) <= 0 for r in p.lines):
        raise ValidationError("الكمية المصرح بها يجب أن تكون أكبر من صفر")
    if p.loose > sum(declared_quantity(r) for r in p.lines):
        raise ValidationError("عدد العبوات المفردة أكبر من إجمالي الكمية المصرح بها")
    batches = {b.pk: b for b in eligible_batches().filter(pk__in=ids)}
    rows = []
    for r in p.lines:
        b = batches.get(r["batch"])
        if not b:
            raise ValidationError("تحقق من تسجيل الصنف وحالة التشغيلة وتاريخ انتهائها")
        rows.append([b.product.trade_name, b.number, str(b.exp_date), str(declared_quantity(r))])
    return rows


@transaction.atomic
def step(user, pk, action, note="", expires=None):
    p = available(user).select_for_update().get(pk=pk)
    if action == "استكمال" or action not in allowed(p, user):
        raise PermissionDenied
    if action == "تقديم":
        validate(p)
    if action in ("إرجاع", "رفض", "إلغاء") and not note.strip():
        raise ValidationError("اكتب السبب")
    if action in ("بدء النقل", "تأكيد الوصول"):
        if not note.strip():
            raise ValidationError("أدخل مرجع إثبات التحرك أو الاستلام")
        if action == "بدء النقل":
            validate(p)
        from django.utils.timezone import now

        key = "started" if action == "بدء النقل" else "received"
        p.snapshot[key] = now().isoformat()
        p.snapshot[key + "_reference"] = note.strip()
    if action == "مراجعة":
        validate(p)
        p.reviewer = user
    if action == "إصدار":
        rows = validate(p)
        day = localdate()
        if (
            not expires
            or expires < day
            or expires > min(p.source.license_expiry, p.target.license_expiry)
            or any(str(expires) >= r[2] for r in rows)
        ):
            raise ValidationError("حدد صلاحية ضمن سريان التراخيص وقبل انتهاء التشغيلات")
        o = Office.objects.filter(pk=1).first()
        if not o or not o.verify_base:
            raise ValidationError("اضبط هوية الهيئة ورابط التحقق أولًا")
        key = f"{p.branch.prefix}/{p.branch.code}/{day.year}"
        seq, _ = Serial.objects.select_for_update().get_or_create(key=key)
        seq.counter += 1
        seq.save()
        p.number = f"{key}/{seq.counter:06d}"
        p.expires = expires
        from .studio import current

        p.snapshot = dict(
            layout=current(),
            kind=p.kind,
            company=p.company.name,
            original_invoice=p.original_invoice,
            return_reason=p.return_reason,
            office=model_to_dict(o),
            logo=o.logo,
            branch=p.branch.name,
            branch_area=str(p.branch.area),
            address=p.branch.address,
            phone=p.branch.phone,
            issued=str(day),
            issuer=user.get_full_name() or user.username,
            rows=rows,
            sender=p.source.name,
            recipient=p.target.name,
            origin=str(p.source.governorate),
            destination=str(p.target.governorate),
            url=o.verify_base.rstrip("/") + "/controls/verify/" + str(p.token) + "/",
        )
    p.state = {
        "تقديم": "مقدم",
        "بدء النقل": "قيد التنفيذ",
        "تأكيد الوصول": "مكتمل التنفيذ",
        "إصدار": "صادر",
        "مراجعة": "تمت المراجعة",
        "إرجاع": "معاد للاستكمال",
        "رفض": "مرفوض",
        "إلغاء": "ملغى",
    }[action]
    p.note = note
    p.save()
    audit(user, action + " طلب نقل", p, f"{p} | {note}" + (" | صلاحية مسؤول النظام في التجربة المحلية" if full_training_access(user, p.branch) else ""))
    return p
