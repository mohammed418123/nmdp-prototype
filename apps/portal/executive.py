"""الشاشة الرئيسية لرئيس الهيئة: ما يحتاج قراره، ومؤشرات الهيئة، والتنبيهات، وحال الفروع.
لا تعرض الأعمال التشغيلية اليومية (الشحنات، العينات، الغرامات المفردة) لأنها ليست من عمله."""
from datetime import timedelta

from django.db.models import Count, Q, Sum
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone

EXECUTIVES = {"dg", "admin"}


def is_executive(user):
    from apps.controls.network import restricted
    p = getattr(user, "profile", None)
    return bool(p and p.role in EXECUTIVES and not restricted(user))


def home(request):
    from apps.compliance.models import Complaint
    from apps.compliance import services as comp
    from apps.controls.models import Branch, Circular, Escalation, Permit, Receipt
    from apps.core.models import Establishment, Fine
    from apps.registry.models import Product
    from apps.supply.models import RecallNotice, Report
    from apps.workflow.models import FINAL_STATUSES, Application, Status
    from .menus import icon
    from apps.controls.network_views import governorate_areas, governorate_tiles

    today = timezone.localdate()
    apps = Application.objects.exclude(status=Status.DRAFT)
    open_apps = list(apps.exclude(status__in=FINAL_STATUSES).only("due_date", "status"))
    late = sum(1 for a in open_apps if a.days_left is not None and a.days_left < 0 and a.status != Status.AWAITING_APPLICANT)
    pending = Escalation.objects.filter(state=Escalation.State.PENDING)

    decide = [
        ("اعتماد طلبات", "inbox", reverse("portal:inbox"), apps.filter(status=Status.AWAITING_DECISION).count(),
         "طلبات أنهت التقييم وتنتظر اعتمادك"),
        ("طلبات الفروع", "up", reverse("escalations") + "?state=pending", pending.count(),
         "قرارات رفعتها الفروع للمركز"),
        ("تظلمات مرفوعة", "chat", reverse("portal:complaints"), Complaint.objects.filter(status="referred").count(),
         "تظلمات وشكاوى رُفعت إليك للبت"),
    ]
    decide = [{"label": l, "icon": icon(i), "url": u, "count": n, "hint": h} for l, i, u, n, h in decide]

    notices = RecallNotice.objects.all()
    acked = notices.exclude(acknowledged_at=None).count()
    paid = sum(i.amount for a in apps.select_related("invoice") if (i := getattr(a, "invoice", None)) and i.paid_at)
    kpi = [
        ("أدوية مسجلة", Product.objects.filter(status="registered").count(), "", reverse("portal:registry")),
        ("طلبات مفتوحة", len(open_apps), f"{late} متأخرة" if late else "لا متأخر", reverse("portal:inbox")),
        ("منشآت مرخصة", Establishment.objects.filter(license_status="active", license_expiry__gte=today).count(),
         "ترخيص ساري", reverse("portal:dashboard")),
        ("استجابة قرارات السحب", f"{round(100 * acked / notices.count()) if notices.count() else 100}%",
         f"{notices.count() - acked} منشأة لم تؤكد", reverse("portal:recalls")),
        ("رسوم محصلة", f"{paid:,}", "ريال", reverse("portal:dashboard")),
        ("غرامات مستحقة", f"{Fine.objects.filter(paid_at=None, waived_at=None).aggregate(s=Sum('amount'))['s'] or 0:,}",
         "ريال", reverse("portal:penalties")),
    ]

    alerts = []
    serious = Report.objects.filter(severity="serious", closed=False).count()
    if serious:
        alerts.append(("bad", f"{serious} بلاغ يقظة دوائية خطير لم يُغلق", reverse("portal:reports")))
    short = [p for p in Product.objects.filter(strategic=True, status="registered") if comp.stock_cover(p)["short"]]
    if short:
        names = "، ".join(str(p) for p in short[:3])
        alerts.append(("bad", f"مخزون استراتيجي تحت الحد: {names}", reverse("portal:dashboard")))
    if late:
        alerts.append(("warn", f"{late} طلب تجاوز المدة النظامية", reverse("portal:inbox")))
    old = pending.filter(created__lt=timezone.now() - timedelta(days=3)).count()
    if old:
        alerts.append(("warn", f"{old} طلب من الفروع ينتظر قرار المركز أكثر من ثلاثة أيام",
                       reverse("escalations") + "?state=pending"))
    expiring = Establishment.objects.filter(license_expiry__gte=today, license_expiry__lte=today + timedelta(days=30)).count()
    if expiring:
        alerts.append(("info", f"{expiring} منشأة ينتهي ترخيصها خلال 30 يومًا", reverse("portal:dashboard")))

    units = Branch.objects.all()
    busy = (pending.values("branch__area__name").annotate(n=Count("id")).order_by("-n")[:3])
    recent = Circular.objects.order_by("-created").first()
    branches = {
        "units": units.count(), "open": units.filter(is_closed=False).count(),
        "permits": Permit.objects.filter(state__in=("مقدم", "تمت المراجعة")).count(),
        "busy": [(b["branch__area__name"], b["n"]) for b in busy],
        "circular": recent,
        "circular_done": Receipt.objects.filter(circular=recent).count() if recent else 0,
        "circular_total": recent.units().count() if recent else 0,
    }

    # متابعة العمل فقط؛ الإعدادات والصلاحيات والقوالب من اختصاص فنيي الهيئة وتبقى في القائمة الجانبية.
    links = [("لوحة الفروع", "map", "network_board"), ("المؤشرات", "chart", "portal:dashboard"),
             ("التعاميم", "bell", "circulars"), ("قرارات السحب", "recall", "portal:recalls"),
             ("لجنة التسجيل", "team", "portal:committee"), ("اليقظة الدوائية", "pulse", "portal:reports")]
    from apps.controls import network
    center, member = network.is_center(request.user), network.is_member(request.user)
    needs = {"network_board": center, "circulars": member}
    links = [x for x in links if needs.get(x[2], True)]
    if not member:
        decide = [d for d in decide if d["label"] != "طلبات الفروع"]
    hour = timezone.localtime().hour
    return render(request, "portal/executive.html", {
        "greet": "صباح الخير" if hour < 12 else "مساء الخير", "today": today,
        "decide": decide, "decide_total": sum(d["count"] for d in decide), "kpi": kpi, "alerts": alerts,
        "member": member, "branches": branches, "board": reverse("network_board") if center else "",
        "tiles": governorate_tiles(governorate_areas()) if units.exists() else [],
        "links": [{"label": l, "icon": icon(i), "url": reverse(n)} for l, i, n in links],
    })
