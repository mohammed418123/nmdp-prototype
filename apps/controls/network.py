"""الهيكل الإداري للهيئة: المركز الرئيسي ← فروع المحافظات ← المكاتب والمنافذ.

كل موظف له جهة عمل ونطاق بيانات:
- وحدته وما يتبعها: موظف الفرع يرى فرعه ومكاتبه فقط.
- كل وحدات محافظته.
- كل الجمهورية: موظفو المركز ومن يملك نطاقًا وطنيًا.
مسؤول النظام يرى الجميع دائمًا.
"""
import uuid

from django.db import transaction
from django.db.models.signals import post_save
from django.dispatch import receiver
from django.utils import timezone

from .models import Branch, Circular, Escalation, Posting


def posting(user):
    if not getattr(user, "is_authenticated", False):
        return None
    return Posting.objects.select_related("unit__area", "unit__parent").filter(user=user).first()


def is_center(user):
    """من يملك قرار المركز: مسؤول النظام، أو موظف في المركز الرئيسي، أو صاحب نطاق وطني."""
    if not getattr(user, "is_authenticated", False) or not user.is_active:
        return False
    if user.is_superuser:
        return True
    p = posting(user)
    return bool(p and (p.scope == Posting.Scope.NATIONAL or p.unit.level == Branch.Level.CENTER))


def posted_center(user):
    """موظف معيّن فعلًا في المركز أو بنطاق وطني (لا يشمل مسؤول النظام لمجرد كونه مسؤولًا)."""
    p = posting(user) if getattr(user, "is_active", False) else None
    return bool(p and (p.scope == Posting.Scope.NATIONAL or p.unit.level == Branch.Level.CENTER))


def units_for(user):
    """الوحدات التي تقع ضمن نطاق بيانات الموظف."""
    if not getattr(user, "is_authenticated", False) or not user.is_active:
        return Branch.objects.none()
    if user.is_superuser:
        return Branch.objects.all()
    p = posting(user)
    if not p:
        return Branch.objects.none()
    if p.scope == Posting.Scope.NATIONAL or p.unit.level == Branch.Level.CENTER:
        return Branch.objects.all()
    if p.scope == Posting.Scope.AREA:
        return Branch.objects.filter(area=p.unit.area)
    return p.unit.descendants()


# شاشات المركز الرئيسي: لا يفتحها موظف معيّن في فرع أو مكتب.
CENTER_ONLY = {
    "committee", "committee_add",   # لجنة التسجيل
    "pricing",                      # التسعير
    "renewals",                     # مراجعة التسجيلات وإلغاؤها
    "dashboard", "audit",           # المؤشرات الوطنية وسجل التدقيق
    "network_board", "permissions", # لوحة الفروع وصلاحيات الوحدات
}


DECIDERS = {"dg", "head", "admin"}


def decider(user):
    """صاحب قرار المركز: قيادة المركز (المدير التنفيذي، رئيس القسم، مسؤول النظام)."""
    role = getattr(getattr(user, "profile", None), "role", "")
    return is_center(user) and (user.is_superuser or role in DECIDERS)


def can_stop(user):
    """إيقاف وحدة وإعادة تشغيلها: رئيس الهيئة ومسؤول النظام في المركز."""
    role = getattr(getattr(user, "profile", None), "role", "")
    return is_center(user) and (user.is_superuser or role in ("dg", "admin"))


def restricted(user):
    """موظف معيّن في فرع أو مكتب (ليس في المركز ولا بنطاق وطني): يرى بيانات وحداته فقط."""
    return bool(getattr(user, "is_authenticated", False) and not user.is_superuser
                and posting(user) and not is_center(user))


def areas_for(user):
    """معرّفات المحافظات التي يرى الموظف منشآتها، أو None لمن لا قيد عليه (المركز ومن لم يُعيَّن بعد)."""
    if not restricted(user):
        return None
    return list(units_for(user).values_list("area_id", flat=True).distinct())


def in_scope(user, governorate_id):
    areas = areas_for(user)
    return areas is None or governorate_id in areas


def is_member(user):
    """له مكان في الهيكل (موظف هيئة معيّن في وحدة، أو مسؤول النظام)."""
    return bool(getattr(user, "is_authenticated", False) and user.is_active and (user.is_superuser or posting(user)))


def _numbered(model, prefix, **fields):
    obj = model.objects.create(number="tmp-" + uuid.uuid4().hex[:24], **fields)
    obj.number = f"{prefix}-{timezone.localdate().year}-{obj.pk:05d}"
    obj.save(update_fields=["number"])
    return obj


def raise_escalation(user, branch, kind, subject, body, site=None):
    return _numbered(Escalation, "ESC", author=user, branch=branch, kind=kind, subject=subject, body=body, site=site)


def publish_circular(user, kind, title, body, targets=None, source=""):
    with transaction.atomic():
        c = _numbered(Circular, "CIR", author=user, kind=kind, title=title, body=body,
                      everyone=not targets, source=source)
        if targets:
            c.targets.set(targets)
    return c


def circulars_for(units):
    """التعاميم التي تخص أيًا من هذه الوحدات."""
    from django.db.models import Q
    return Circular.objects.filter(Q(everyone=True) | Q(targets__in=units)).distinct()


@receiver(post_save, sender="supply.Recall")
def recall_reaches_every_branch(sender, instance, created, **kwargs):
    """قرار السحب يصدر من المركز فيصل لكل الفروع والمكاتب فورًا كتعميم عليها تأكيد استلامه."""
    if not created:
        return
    batch = instance.batch
    publish_circular(
        instance.decided_by, Circular.Kind.RECALL,
        f"سحب التشغيلة {batch.number} من {batch.product}"[:150],
        f"{instance.get_grade_display()}. السبب: {instance.reason}\n"
        "على كل فرع متابعة المنشآت في نطاقه وتأكيد سحب الكميات.",
        source=instance.number,
    )


# ---------- تهيئة نسخة العرض ----------

CENTER_CODE = "HQ"
DEMO_OFFICES = [
    # (الاسم، الرمز، محافظة الفرع الذي يتبعه)
    ("مكتب ميناء عدن", "OFADPORT", "عدن"),
    ("منفذ الوديعة", "OFWADIAH", "حضرموت"),
    ("مكتب ميناء المكلا", "OFMUKALA", "حضرموت"),
    ("مكتب مطار عدن", "OFADAIR", "عدن"),
]
DEMO_POSTINGS = {
    # المستخدم: (جهة العمل: center أو اسم محافظة الفرع أو رمز المكتب، النطاق، المسمى)
    "admin": ("center", "national", "مسؤول النظام"),
    "dg": ("center", "national", "المدير التنفيذي"),
    "head": ("center", "national", "رئيس قسم التسجيل"),
    "auditor": ("center", "national", "المدقق الداخلي"),
    "pv": ("center", "national", "مقيّم اليقظة الدوائية"),
    "finance": ("center", "national", "الموظف المالي"),
    "reviewer1": ("center", "unit", "مقيّم فني"),
    "reviewer2": ("center", "unit", "مقيّم فني"),
    "lab1": ("center", "unit", "محلل المختبر المرجعي"),
    "lab2": ("center", "unit", "محلل المختبر المرجعي"),
    "reception": ("عدن", "unit", "موظف استقبال فرع عدن"),
    "inspector": ("عدن", "area", "مفتش فرع عدن"),
    "port": ("OFADPORT", "unit", "موظف مكتب ميناء عدن"),
}
REFERENCE = "تعيين تجريبي لنسخة العرض"


@transaction.atomic
def configure_network():
    """يبني الهيكل للعرض: مركز رئيسي في عدن، تتبعه فروع المحافظات، ومكاتب ومنافذ تتبع فروعها.

    آمنة للتكرار: لا تغيّر وحدة أو تعيينًا موجودًا إلا لتربط فرعًا بلا تبعية بالمركز.
    """
    from django.contrib.auth.models import User
    from apps.core.models import Governorate
    from .models import Office

    branches = Branch.objects.filter(level=Branch.Level.BRANCH).select_related("area")
    if not branches.exists():
        return None
    center = Branch.objects.filter(level=Branch.Level.CENTER).first()
    if center is None:
        aden = Governorate.objects.filter(name="عدن").first() or branches.first().area
        office = Office.objects.filter(pk=1).first() or Office()
        name, code = "المركز الرئيسي", CENTER_CODE
        if Branch.objects.filter(name=name).exists():
            name += " للهيئة"
        while Branch.objects.filter(code=code).exists():
            code += "X"
        center = Branch.objects.create(name=name, code=code, level=Branch.Level.CENTER, area=aden,
                                       address=office.address or "عدن • الجمهورية اليمنية", phone=office.phone)
    branches.filter(parent__isnull=True).update(parent=center)
    by_area = {}
    for b in branches.order_by("pk"):
        by_area.setdefault(b.area.name, b)
    for name, code, area in DEMO_OFFICES:
        parent = by_area.get(area)
        if parent and not Branch.objects.filter(code=code).exists() and not Branch.objects.filter(name=name).exists():
            Branch.objects.create(name=name, code=code, level=Branch.Level.OFFICE, parent=parent, area=parent.area,
                                  address=f"{name} • {parent.area.name}")
    for username, (where, scope, title) in DEMO_POSTINGS.items():
        user = User.objects.filter(username=username, is_active=True).first()
        if not user or Posting.objects.filter(user=user).exists():
            continue
        if getattr(getattr(user, "profile", None), "establishment_id", None):
            continue
        unit = center if where == "center" else (Branch.objects.filter(code=where).first() or by_area.get(where))
        if unit:
            Posting.objects.create(user=user, unit=unit, scope=scope, title=title, reference=REFERENCE)
    return center
