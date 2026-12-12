from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.contrib import messages
from django.shortcuts import render, redirect, get_object_or_404
from apps.core.models import audit
from .models import Access, Layout, Office, Branch, Grant, Regulation, Checklist
from .policy import AREAS

FIELDS = [
    "رقم التصريح",
    "الإصدار",
    "صالح حتى",
    "الجهة المرسلة",
    "الجهة المستلمة",
    "من",
    "إلى",
    "عدد الكراتين",
    "عدد الأصناف",
    "يبدأ بصنف",
    "ينتهي بصنف",
    "الفاتورة",
    "السائق",
    "نوع السيارة ورقمها",
    "اعتماد تجريبي",
]
TITLE = "تصريح نقل الأدوية والمستلزمات الطبية"


def current():
    version = Layout.objects.order_by("-id").first()
    return (
        dict(
            title=version.title,
            intro=version.intro,
            fields=version.fields,
            version=version.pk,
        )
        if version
        else dict(title=TITLE, intro="", fields=list(range(len(FIELDS))), version=0)
    )


@login_required
@transaction.atomic
def studio(request):
    if not request.user.is_superuser:
        raise PermissionDenied
    layout = current()
    users = User.objects.filter(is_active=True).order_by("username")
    selected = request.GET.get("user", "")
    who = (
        get_object_or_404(users, pk=int(selected))
        if selected.isdecimal()
        else users.first()
    )
    record = Access.objects.filter(user=who).first()
    limits = record.limits if record else {}
    if request.method == "POST":
        f = request.POST
        try:
            if f.get("task") == "layout":
                title = f.get("title", "").strip()
                intro = f.get("intro", "").strip()
                order = [int(i) for i in f.getlist("field")]
                if (
                    not title
                    or len(title) > 120
                    or len(intro) > 400
                    or sorted(order) != list(range(len(FIELDS)))
                ):
                    raise ValidationError("تحقق من العنوان واكتمال الحقول")
                if f.get("version") != str(layout["version"]):
                    raise ValidationError("تغيّر الإصدار. أعد تحميل الصفحة.")
                row = Layout.objects.create(
                    title=title, intro=intro, fields=order, author=request.user
                )
                audit(request.user, "اعتماد إصدار قالب النقل", row, title)
            elif f.get("task") == "access":
                reason = f.get("reason", "").strip()
                if not reason or len(reason) > 250 or f.get("uid") != str(who.pk):
                    raise ValidationError("تحقق من الحساب وسبب التغيير")
                new = {k: f.get(k) for k in AREAS}
                if any(x not in ("read", "off", "role") for x in new.values()):
                    raise ValidationError("بيانات غير مكتملة")
                obj, _ = Access.objects.update_or_create(
                    user=who, defaults=dict(limits=new, reason=reason)
                )
                audit(
                    request.user,
                    "تقييد صلاحيات الحساب",
                    obj,
                    f"{who.username} | {limits} → {new} | {reason}",
                )
            else:
                raise PermissionDenied
            messages.success(request, "حُفظت التغييرات وسُجّلت في التدقيق")
            return redirect(request.get_full_path())
        except (ValueError, ValidationError) as e:
            messages.error(
                request,
                "تحقق من البيانات" if isinstance(e, ValueError) else e.messages[0],
            )
    return render(
        request,
        "controls/studio.html",
        dict(
            users=users,
            who=who,
            record=record,
            rights=[(k, v[0], limits.get(k, "role")) for k, v in AREAS.items()],
            layout=layout,
            fields=[(i, FIELDS[i]) for i in layout["fields"]],
            versions=Layout.objects.order_by("-id")[:6],
            totals=[
                ("الفروع", Branch.objects.count()),
                ("التفويضات السارية", Grant.current().count()),
                ("نماذج التفتيش", Checklist.objects.filter(active=True).count()),
                ("المواد المسجلة", Regulation.objects.count()),
            ],
            ready=Office.objects.exclude(verify_base="").exists(),
        ),
    )
