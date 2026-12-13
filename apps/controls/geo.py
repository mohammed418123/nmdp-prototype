"""خريطة اليمن للمتابعة: مواقع الفروع، وما ينتظر في كل فرع، وتنبيهات كل فرع.

الخريطة مرسومة داخل التطبيق (دون إنترنت): حدود تقريبية لليمن ومواقع مراكز المحافظات بالإحداثيات.
"""
from datetime import timedelta

from django.db.models import Count, Q
from django.utils import timezone

# مراكز المحافظات (خط العرض، خط الطول) تقريبيًا
GOV_COORDS = {
    "أمانة العاصمة": (15.35, 44.21), "صنعاء": (15.62, 44.45), "عدن": (12.80, 45.03), "تعز": (13.58, 44.02),
    "الحديدة": (14.80, 42.95), "إب": (13.97, 44.18), "ذمار": (14.55, 44.40), "حجة": (15.69, 43.60),
    "صعدة": (16.94, 43.76), "عمران": (15.86, 43.94), "المحويت": (15.47, 43.55), "ريمة": (14.68, 43.62),
    "البيضاء": (13.99, 45.57), "الضالع": (13.70, 44.73), "لحج": (13.05, 44.88), "أبين": (13.13, 45.38),
    "شبوة": (14.55, 46.83), "مأرب": (15.46, 45.32), "الجوف": (16.16, 44.78), "حضرموت": (15.20, 48.70),
    "المهرة": (16.21, 52.17), "أرخبيل سقطرى": (12.65, 54.02),
}
ALIASES = {"سقطرى": "أرخبيل سقطرى", "مارب": "مأرب", "اب": "إب", "ابين": "أبين", "امانة العاصمة": "أمانة العاصمة",
           "أمانة العاصمة صنعاء": "أمانة العاصمة"}
DEMO_OFFICE_COORDS = {"OFADPORT": (12.79, 44.97), "OFADAIR": (12.83, 45.03), "OFWADIAH": (17.05, 47.12),
                      "OFMUKALA": (14.53, 49.13)}

# حدود تقريبية لليمن (خط الطول، خط العرض)
OUTLINE = [
    (42.78, 16.40), (42.85, 15.95), (42.70, 15.55), (42.88, 15.20), (42.95, 14.80), (43.10, 14.40),
    (43.25, 13.90), (43.30, 13.50), (43.48, 12.68), (43.95, 12.60), (44.55, 12.70), (45.05, 12.75),
    (45.60, 13.30), (46.40, 13.42), (47.40, 13.65), (48.30, 13.95), (48.90, 14.05), (49.50, 14.60),
    (50.30, 15.00), (51.20, 15.20), (52.20, 15.60), (52.75, 16.30), (53.10, 16.65), (52.75, 17.30),
    (52.00, 19.00), (51.00, 18.85), (49.10, 18.60), (48.20, 18.15), (47.50, 17.50), (46.40, 17.20),
    (45.30, 17.40), (44.40, 17.40), (43.60, 17.45), (43.30, 17.20), (43.10, 16.70), (42.78, 16.40),
]
SOCOTRA = [(53.30, 12.55), (53.75, 12.72), (54.30, 12.70), (54.55, 12.55), (54.20, 12.30), (53.60, 12.32), (53.30, 12.55)]
WEST, EAST, NORTH, SOUTH = 41.9, 54.8, 19.3, 12.0


def _xy(lng, lat):
    """إلى نسبة مئوية من عرض الخريطة وارتفاعها."""
    return round((lng - WEST) / (EAST - WEST) * 100, 2), round((NORTH - lat) / (NORTH - SOUTH) * 100, 2)


def outline_points():
    w, h = EAST - WEST, NORTH - SOUTH
    def pts(poly):
        return " ".join(f"{(x - WEST) / w * 1000:.1f},{(NORTH - y) / h * 1000 * h / w:.1f}" for x, y in poly)
    return {"yemen": pts(OUTLINE), "socotra": pts(SOCOTRA), "width": 1000, "height": round(1000 * h / w)}


def where(unit):
    if unit.lat is not None and unit.lng is not None:
        return unit.lat, unit.lng
    if unit.code in DEMO_OFFICE_COORDS:
        return DEMO_OFFICE_COORDS[unit.code]
    name = ALIASES.get(unit.area.name, unit.area.name)
    lat, lng = GOV_COORDS.get(name, (15.0, 47.0))
    if unit.level == "office":  # المكتب قرب فرعه حتى لا يغطيه
        return lat - 0.18, lng + 0.25
    if unit.level == "center":
        return lat + 0.22, lng - 0.25
    return lat, lng


OPEN_PERMIT_STATES = ("مقدم", "تمت المراجعة", "معاد للاستكمال")


def unit_stats(units):
    """أعداد ما ينتظر في كل وحدة. أعداد المنشآت والتفتيش والغرامات والشكاوى تُنسب لفرع المحافظة."""
    from apps.compliance.models import Complaint
    from apps.core.models import Establishment, Fine
    from apps.supply.models import InspectionVisit
    from .models import Circular, Escalation, Permit, Receipt

    units = list(units)
    ids = [u.pk for u in units]
    today, now = timezone.localdate(), timezone.now()
    by = lambda qs, key: dict(qs.order_by().values_list(key).annotate(n=Count("id")))  # noqa: E731
    permits = by(Permit.objects.filter(branch_id__in=ids, state__in=OPEN_PERMIT_STATES), "branch_id")
    issued = by(Permit.objects.filter(branch_id__in=ids, state__in=("صادر", "قيد التنفيذ")), "branch_id")
    pending = Escalation.objects.filter(state="pending", branch_id__in=ids)
    esc = by(pending, "branch_id")
    late = by(pending.filter(created__lt=now - timedelta(days=3)), "branch_id")
    returned = by(Escalation.objects.filter(state="returned", branch_id__in=ids), "branch_id")
    circs = list(Circular.objects.prefetch_related("targets").order_by("-created")[:60])
    got = set(Receipt.objects.filter(circular__in=circs).values_list("circular_id", "unit_id"))
    from .models import Posting
    staff = by(Posting.objects.filter(unit_id__in=ids), "unit_id")
    area = "establishment__governorate_id"
    sites = by(Establishment.objects.all(), "governorate_id")
    expiring = by(Establishment.objects.filter(license_expiry__gte=today, license_expiry__lte=today + timedelta(days=30)),
                  "governorate_id")
    expired = by(Establishment.objects.filter(license_expiry__lt=today), "governorate_id")
    visits = by(InspectionVisit.objects.filter(done_at=None), area)
    fines = by(Fine.objects.filter(paid_at=None, waived_at=None), area)
    complaints = by(Complaint.objects.filter(status__in=("received", "referred")), area)
    seen_area = set()
    out = {}
    for u in sorted(units, key=lambda x: {"branch": 0, "center": 1, "office": 2}.get(x.level, 3)):
        due = [c for c in circs if (c.everyone or any(t.pk == u.pk for t in c.targets.all())) and (c.pk, u.pk) not in got]
        s = {"permits": permits.get(u.pk, 0), "issued": issued.get(u.pk, 0), "escalations": esc.get(u.pk, 0),
             "late": late.get(u.pk, 0), "returned": returned.get(u.pk, 0), "unread": len(due),
             "recall_unread": sum(1 for c in due if c.kind == "recall"), "staff": staff.get(u.pk, 0)}
        owner = u.level == "branch" and u.area_id not in seen_area
        if owner:
            seen_area.add(u.area_id)
        g = u.area_id
        for key, src in (("sites", sites), ("expiring", expiring), ("expired", expired), ("visits", visits),
                         ("fines", fines), ("complaints", complaints)):
            s[key] = src.get(g, 0) if owner else 0
        s["alerts"] = branch_alerts(u, s)
        s["load"] = s["permits"] + 2 * s["escalations"] + s["unread"] + 2 * len([a for a in s["alerts"] if a[0] == "bad"])
        s["level"] = "closed" if u.is_closed else ("hot" if s["load"] >= 6 else "warm" if s["load"] >= 2 else "calm")
        out[u.pk] = s
    return out


def branch_alerts(u, s):
    """تنبيهات الفرع التي يتابعها المركز، الأخطر أولًا."""
    a = []
    if u.is_closed:
        a.append(("bad", "الوحدة مغلقة إداريًا"))
    if s["recall_unread"]:
        a.append(("bad", f"لم تؤكد استلام {s['recall_unread']} قرار سحب"))
    if s["late"]:
        a.append(("bad", f"{s['late']} طلب للمركز ينتظر أكثر من ثلاثة أيام"))
    if s["expired"]:
        a.append(("warn", f"{s['expired']} منشأة ترخيصها منتهٍ في المحافظة"))
    if s["expiring"]:
        a.append(("warn", f"{s['expiring']} منشأة ينتهي ترخيصها خلال 30 يومًا"))
    if s["unread"] - s["recall_unread"] > 0:
        a.append(("warn", f"{s['unread'] - s['recall_unread']} تعميم لم يُؤكَّد استلامه"))
    if s["returned"]:
        a.append(("info", f"{s['returned']} طلب أعاده المركز للاستكمال"))
    if u.level != "center" and not s["staff"]:
        a.append(("info", "لا موظفين معيّنين في الوحدة"))
    return a


BADGES = [("escalations", "up", "طلبات للمركز"), ("permits", "truck", "تصاريح قيد المعالجة"),
          ("unread", "bell", "تعاميم لم تُستلم"), ("complaints", "chat", "شكاوى مفتوحة"),
          ("visits", "clip", "زيارات تفتيش مفتوحة")]


def pins(units, stats):
    from apps.portal.menus import icon
    from django.urls import reverse
    out = []
    for u in units:
        lat, lng = where(u)
        x, y = _xy(lng, lat)
        s = stats[u.pk]
        out.append({"u": u, "x": x, "y": y, "s": s, "url": reverse("unit", args=[u.pk]),
                    "badges": [{"icon": icon(ic), "n": s[k], "label": lbl} for k, ic, lbl in BADGES if s.get(k)],
                    "total": s["escalations"] + s["permits"] + s["unread"] + s["complaints"]})
    return out
