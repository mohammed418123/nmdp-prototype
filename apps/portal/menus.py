"""قوائم التنقل حسب الدور.

كل مستخدم يرى ما يخص دوره فقط، مرتبًا في مجموعات ثابتة. الشريط الجانبي في الكمبيوتر
والقائمة المنزلقة في الهاتف يبنيان من المجموعات نفسها، والشريط السفلي في الهاتف يأخذ
أهم أربع شاشات للدور. الأعداد الصغيرة بجانب كل شاشة هي ما ينتظر المستخدم فيها.
"""
from django.db.models import Q
from django.urls import reverse
from django.utils.safestring import mark_safe

# أيقونات خطية بسيطة (24×24) حتى لا نعتمد على خطوط أو مكتبات خارجية.
ICONS = {
    "home": "M3 11l9-7 9 7v9a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1z",
    "inbox": "M3 13l3-8h12l3 8v6a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1zM3 13h5l1 3h6l1-3h5",
    "team": "M9 11a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM3 20c0-3 3-5 6-5s6 2 6 5M16 5a3 3 0 0 1 0 6M18 15c2 .5 3 2.5 3 5",
    "book": "M5 4h11a3 3 0 0 1 3 3v13H8a3 3 0 0 1-3-3zM5 17a3 3 0 0 1 3-3h11",
    "price": "M3 12l9-9h8v8l-9 9zM15.5 8.5h.01",
    "renew": "M20 11a8 8 0 0 0-14-5l-2 2M4 4v4h4M4 13a8 8 0 0 0 14 5l2-2M20 20v-4h-4",
    "ship": "M3 17l2 3h14l2-3M5 17V9h14v8M9 9V5h6v4",
    "lab": "M9 3h6M10 3v6l-5 9a2 2 0 0 0 2 3h10a2 2 0 0 0 2-3l-5-9V3M7.5 15h9",
    "recall": "M12 3l10 17H2zM12 10v4M12 17h.01",
    "pulse": "M3 12h4l2-5 4 10 2-5h6",
    "gavel": "M14 4l6 6M11 7l6 6M8 10l5-5 6 6-5 5zM10 12l-7 7",
    "lock": "M6 11h12v9H6zM8 11V7a4 4 0 0 1 8 0v4",
    "chat": "M4 5h16v11H9l-5 4z",
    "chart": "M4 20V10M10 20V4M16 20v-7M3 20h18",
    "shield": "M12 3l8 3v6c0 5-4 8-8 9-4-1-8-4-8-9V6z",
    "clip": "M9 4h6v3H9zM7 5H5v16h14V5h-2M8 12h8M8 16h5",
    "truck": "M3 6h11v10H3zM14 10h4l3 3v3h-7M7 18a2 2 0 1 0 0-.01M17 18a2 2 0 1 0 0-.01",
    "doc": "M6 3h8l4 4v14H6zM14 3v4h4M9 12h6M9 16h6",
    "search": "M11 18a7 7 0 1 0 0-14 7 7 0 0 0 0 14zM21 21l-5-5",
    "plus": "M12 5v14M5 12h14",
    "box": "M3 7l9-4 9 4v10l-9 4-9-4zM3 7l9 4 9-4M12 11v10",
    "menu": "M4 6h16M4 12h16M4 18h16",
    "out": "M15 4h4v16h-4M10 8l-4 4 4 4M6 12h10",
    "user": "M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM4 21c0-4 4-6 8-6s8 2 8 6",
    "gear": "M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM19 12l2-1-1-3-2 .3-1.5-1.5L17 5l-3-1-1 2h-2L10 4 7 5l.5 1.8L6 8.3 4 8l-1 3 2 1v0l-2 1 1 3 2-.3 1.5 1.5L7 19l3 1 1-2h2l1 2 3-1-.5-1.8 1.5-1.5 2 .3 1-3z",
    "key": "M15 9a4 4 0 1 1-4 4M11 13l-8 8M6 18l2 2M8 16l2 2",
    "qr": "M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4zM14 14h2v2h-2zM18 18h2v2h-2zM14 18h2M18 14h2",
}


def icon(name, cls="ic"):
    return mark_safe(f'<svg class="{cls}" viewBox="0 0 24 24" aria-hidden="true"><path d="{ICONS[name]}"/></svg>')


# ---------- عدّادات ما ينتظر المستخدم ----------

def _queue(user, role):
    from apps.workflow.models import FINAL_STATUSES, Application, Status
    qs = Application.objects.exclude(status=Status.DRAFT)
    return {
        "reception": qs.filter(status=Status.COMPLETENESS),
        "reviewer": qs.filter(status=Status.UNDER_REVIEW, assigned_to=user),
        "head": qs.filter(Q(status=Status.AWAITING_DECISION) | Q(status=Status.UNDER_REVIEW, assigned_to=None)),
        "dg": qs.filter(status=Status.AWAITING_DECISION),
        "finance": qs.filter(status=Status.AWAITING_PAYMENT),
    }.get(role, qs.exclude(status__in=FINAL_STATUSES).exclude(status=Status.AWAITING_APPLICANT)).count()


def _port(user, role):
    from apps.supply.models import Shipment
    return Shipment.objects.filter(status__in=["arrived", "inspected", "sampled"]).count()


def _lab(user, role):
    from apps.supply.models import LabResult, Sample
    return Sample.objects.filter(result__isnull=True).count() + LabResult.objects.filter(approved_at=None).count()


def _recalls(user, role):
    from apps.supply.models import RecallNotice
    return RecallNotice.objects.filter(acknowledged_at=None).count()


def _reports(user, role):
    from apps.supply.models import Report
    return Report.objects.filter(closed=False).count()


def _penalties(user, role):
    from apps.core.models import Fine
    return Fine.objects.filter(paid_at=None, waived_at=None).count()


def _seizures(user, role):
    from apps.compliance.models import Seizure
    return Seizure.objects.filter(status__in=["at_lab", "confiscated", "reanalysis"]).count()


def _complaints(user, role):
    from apps.compliance.models import Complaint
    return Complaint.objects.filter(status__in=["received", "referred"]).count()


def _visits(user, role):
    from apps.supply.models import InspectionVisit
    return InspectionVisit.objects.filter(inspector=user, done_at=None).count()


def _fac_need(user, role):
    from apps.workflow.models import Application, Status
    est = user.profile.establishment
    return Application.objects.filter(establishment=est, status__in=[Status.AWAITING_APPLICANT, Status.AWAITING_PAYMENT]).count()


def _permits(user, role):
    from apps.permits.models import TransportPermit as T
    return T.objects.filter(status__in=[T.Status.SUBMITTED, T.Status.UNDER_REVIEW, T.Status.AWAITING_APPROVAL]).count()


def _fac_permits(user, role):
    from apps.permits.models import TransportPermit as T
    return T.objects.filter(sender=user.profile.establishment, status=T.Status.NEEDS_COMPLETION).count()


def _fac_recalls(user, role):
    from apps.supply.models import RecallNotice
    return RecallNotice.objects.filter(establishment=user.profile.establishment, acknowledged_at=None).count()


# ---------- الشاشات ----------
# المفتاح: (الاسم، مسار الشاشة، الأيقونة، الشاشات الفرعية التي تتبعها، العدّاد، وصف ما ينتظر)
ITEMS = {
    "home": ("الرئيسية", "portal:home", "home", ("home",), None, ""),
    "inbox": ("صندوق المهام", "portal:inbox", "inbox", ("inbox", "staff_app"), _queue, "طلبات تنتظر إجراءك"),
    "committee": ("لجنة التسجيل", "portal:committee", "team", ("committee", "committee_add"), None, ""),
    "registry": ("السجل الوطني", "portal:registry", "book",
                 ("registry", "product", "batch", "establishment", "statement", "appoint"), None, ""),
    "pricing": ("التسعير", "portal:pricing", "price", ("pricing",), None, ""),
    "renewals": ("التجديد والإلغاء", "portal:renewals", "renew", ("renewals",), None, ""),
    "port": ("المنفذ", "portal:port", "ship", ("port", "shipment", "shipment_new"), _port, "شحنات لم يُبت فيها"),
    "lab": ("المختبر", "portal:lab", "lab", ("lab", "sample"), _lab, "عينات ونتائج تنتظر"),
    "recalls": ("قرارات السحب", "portal:recalls", "recall", ("recalls", "recall"), _recalls, "إخطارات سحب لم تُؤكد"),
    "reports": ("اليقظة الدوائية", "portal:reports", "pulse", ("reports",), _reports, "بلاغات مفتوحة"),
    "penalties": ("المخالفات والغرامات", "portal:penalties", "gavel", ("penalties",), _penalties, "غرامات غير مسددة"),
    "seizures": ("الضبط والإتلاف", "portal:seizures", "lock", ("seizures", "seizure", "destruction"), _seizures, "محاضر ضبط مفتوحة"),
    "complaints": ("الشكاوى والتظلمات", "portal:complaints", "chat", ("complaints",), _complaints, "شكاوى وتظلمات قيد الدراسة"),
    "dashboard": ("اللوحات والمؤشرات", "portal:dashboard", "chart", ("dashboard",), None, ""),
    "audit": ("سجل التدقيق", "portal:audit", "shield", ("audit",), None, ""),
    "permits": ("تصاريح نقل الأدوية", "permits:permits", "truck",
                ("permits", "permit", "permit_new", "permit_items", "permit_doc", "vehicles"), _permits, "طلبات تصاريح تنتظر"),
    "permit_check": ("التحقق الميداني", "permits:permit_verify_staff", "qr", ("permit_verify_staff",), None, ""),
    "insp_visits": ("زيارات التفتيش", "inspection:visits", "clip", ("visits",), None, ""),
    "insp_forms": ("نماذج التفتيش", "inspection:checklists", "doc", ("checklists", "checklist"), None, ""),
    "documents": ("النماذج والمستندات", "docs:templates", "doc", ("templates", "doc_type", "preview", "issued", "issued_doc"), None, ""),
    "sys_home": ("لوحة الإدارة", "control:admin_home", "gear",
                 ("admin_home", "authority", "branches", "branch", "departments", "general", "setup", "backups"), None, ""),
    "sys_users": ("المستخدمون", "control:users", "user", ("users", "user", "user_new", "sessions"), None, ""),
    "sys_roles": ("الأدوار والصلاحيات", "control:roles", "key", ("roles", "role", "delegations"), None, ""),
    "sys_ref": ("البيانات المرجعية", "control:refdata", "book", ("refdata", "refcat", "governorates", "sequences"), None, ""),
    # المفتش
    "visits": ("زياراتي", "portal:inspector", "clip", ("inspector", "visit", "seize"), _visits, "زيارات لم تُنجز"),
    "check": ("افحص عبوة", "portal:inspector", "search", (), None, "", "#check"),
    # المنشأة
    "fac_home": ("لوحة المنشأة", "portal:facility", "home", ("facility", "facility_app", "facility_ack"), _fac_need, "طلبات تنتظر منك ردًا أو سدادًا"),
    "fac_new": ("طلب خدمة جديدة", "portal:facility", "plus", ("facility_apply",), None, "", "#services"),
    "fac_apps": ("طلباتي", "portal:facility", "inbox", (), None, "", "#apps"),
    "fac_recalls": ("قرارات سحب تخصني", "portal:facility", "recall", (), _fac_recalls, "قرارات سحب لم تؤكد استلامها", "#recalls"),
    "fac_move": ("حركة الأدوية", "portal:facility_movement", "truck", ("facility_movement",), None, ""),
    "fac_stmt": ("البيان الدوري", "portal:facility_statement", "doc", ("facility_statement",), None, ""),
    "fac_stock": ("رصيدي من التشغيلات", "portal:facility", "box", (), None, "", "#stock"),
    "fac_permits": ("تصاريح نقل الأدوية", "permits:permits", "truck",
                    ("permits", "permit", "permit_new", "permit_items", "permit_doc", "vehicles"), _fac_permits, "طلبات تصاريح تحتاج استكمالًا"),
    # عام
    "verify": ("تحقق من دواء", "portal:public", "search", ("public",), None, ""),
}

STAFF_GROUPS = [
    ("", ["home"]),
    ("الطلبات والتسجيل", ["inbox", "committee", "registry", "pricing", "renewals"]),
    ("الاستيراد والجودة", ["port", "lab", "recalls", "reports"]),
    ("الرقابة والإنفاذ", ["penalties", "seizures", "complaints"]),
    ("التقارير والإدارة", ["dashboard", "audit", "documents"]),
    ("إدارة النظام", ["sys_home", "sys_users", "sys_roles", "sys_ref"]),
]

# شاشات تظهر لمن يملك صلاحية عرض وحدتها، أيًا كان دوره (تُمنح من «الأدوار والصلاحيات»)
PERM_ITEMS = {"permits": "permits", "permit_check": "permits", "insp_visits": "inspection", "insp_forms": "inspection", "documents": "documents", "sys_home": "settings",
              "sys_users": "users", "sys_roles": "roles", "sys_ref": "refdata"}
PERM_GROUP = {"permits": "الاستيراد والجودة", "permit_check": "الاستيراد والجودة", "insp_visits": "الرقابة والإنفاذ",
              "insp_forms": "الرقابة والإنفاذ"}

# ما يظهر لكل دور، بترتيب الأهمية. أول أربع شاشات منها تذهب للشريط السفلي في الهاتف.
ROLE_ITEMS = {
    "reception": ["inbox", "registry", "complaints", "renewals", "pricing"],
    "reviewer": ["inbox", "registry", "pricing", "committee", "reports"],
    "head": ["inbox", "committee", "registry", "renewals", "pricing", "port", "lab", "recalls", "reports",
             "penalties", "seizures", "complaints", "dashboard", "audit"],
    "committee": ["committee", "registry", "pricing"],
    "dg": ["dashboard", "inbox", "complaints", "recalls", "committee", "registry", "renewals", "pricing", "port", "lab",
           "reports", "penalties", "seizures", "audit"],
    "port": ["port", "lab", "recalls", "registry"],
    "lab": ["lab", "seizures", "registry", "recalls"],
    "pv": ["reports", "recalls", "registry", "lab", "dashboard"],
    "finance": ["inbox", "penalties", "pricing", "dashboard", "registry"],
    "auditor": ["audit", "dashboard", "inbox", "registry", "committee", "renewals", "pricing", "port", "lab", "recalls",
                "reports", "penalties", "seizures", "complaints"],
    "admin": ["inbox", "dashboard", "committee", "registry", "renewals", "pricing", "port", "lab", "recalls", "reports",
              "penalties", "seizures", "complaints", "audit"],
}

FACILITY_GROUPS = [
    ("", ["fac_home"]),
    ("الطلبات", ["fac_new", "fac_apps", "fac_recalls"]),
    ("الأدوية والتتبع", ["fac_move", "fac_permits", "fac_stmt", "fac_stock"]),
    ("عام", ["verify"]),
]
FACILITY_TABS = ["fac_home", "fac_new", "fac_move", "fac_stmt"]

INSPECTOR_GROUPS = [("", ["visits"]), ("في الميدان", ["check", "permit_check", "verify"])]
INSPECTOR_TABS = ["visits", "check", "verify"]

PUBLIC_TABS = [("تحقق", "portal:public", "", "search"), ("السحب", "portal:public", "#recalls", "recall"),
               ("أبلغ", "portal:public", "#report", "chat")]


# أسماء قصيرة للشريط السفلي في الهاتف حتى لا ينكسر الاسم على سطرين
TAB_SHORT = {"inbox": "المهام", "committee": "اللجنة", "registry": "السجل", "renewals": "التجديد",
             "recalls": "السحب", "reports": "اليقظة", "penalties": "المخالفات", "seizures": "الضبط",
             "complaints": "الشكاوى", "dashboard": "اللوحات", "audit": "التدقيق", "fac_home": "الرئيسية",
             "fac_new": "طلب جديد", "fac_move": "الحركة", "fac_stmt": "البيان", "check": "افحص عبوة", "verify": "تحقق",
             "permits": "التصاريح", "permit_check": "تحقق تصريح", "documents": "النماذج", "sys_home": "الإدارة",
             "sys_users": "المستخدمون", "fac_permits": "التصاريح", "insp_visits": "الزيارات", "insp_forms": "نماذج التفتيش"}


def _item(key, user, role, current, with_count=True):
    label, url, ic, match, counter, hint, *frag = ITEMS[key]
    n = counter(user, role) if (counter and with_count) else 0
    return {"key": key, "label": label, "url": reverse(url) + (frag[0] if frag else ""), "icon": icon(ic),
            "on": current in match, "count": n, "hint": hint}


def build(request):
    """يبني القائمة ومسار الصفحة للمستخدم الحالي."""
    p = getattr(request.user, "profile", None) if request.user.is_authenticated else None
    rm = getattr(request, "resolver_match", None)
    current = rm.url_name if rm else ""
    if p is None:
        tabs = [{"label": lbl, "url": reverse(u) + f, "icon": icon(ic), "on": False} for lbl, u, f, ic in PUBLIC_TABS]
        tabs[0]["on"] = current == "public"
        return {"nav_groups": [], "nav_tabs": tabs, "crumb": None, "nav_home": reverse("portal:public")}
    u, role = request.user, p.role
    if p.is_facility_role:
        groups, tabs = FACILITY_GROUPS, FACILITY_TABS
    elif role == "inspector":
        groups, tabs = INSPECTOR_GROUPS, INSPECTOR_TABS
    else:
        from apps.control.perms import modules_visible
        visible = modules_visible(u)
        allowed = list(ROLE_ITEMS.get(role, ROLE_ITEMS["admin"]))
        allowed += [k for k, m in PERM_ITEMS.items() if m in visible and k not in allowed]
        if role == "port" and "permits" in allowed:
            allowed.remove("permits")
            allowed.insert(1, "permits")
        staff_groups = [(g, keys + [k for k, pg in PERM_GROUP.items() if pg == g]) for g, keys in STAFF_GROUPS]
        groups = [(g, [k for k in keys if k == "home" or k in allowed]) for g, keys in staff_groups]
        groups = [(g, ks) for g, ks in groups if ks]
        # الشاشات مرتبة داخل كل مجموعة بترتيب أهميتها لهذا الدور
        groups = [(g, sorted(ks, key=lambda k: -1 if k == "home" else allowed.index(k))) for g, ks in groups]
        # والمجموعة التي فيها شاشة الدور الأساسية تأتي أولًا
        groups.sort(key=lambda gk: -1 if gk[1][0] == "home" else allowed.index(gk[1][0]))
        tabs = ["home"] + allowed[:3]
    built, crumb, seen = [], None, {}
    for g, keys in groups:
        items = []
        for k in keys:
            it = seen.get(k) or _item(k, u, role, current)
            seen[k] = it
            items.append(it)
            if it["on"] and crumb is None:
                crumb = {"group": g, "label": it["label"], "url": it["url"]}
        built.append({"label": g, "items": items})
    tab_items = [dict(seen[k]) if k in seen else _item(k, u, role, current) for k in tabs]
    for t in tab_items:
        t["label"] = TAB_SHORT.get(t["key"], t["label"])
    return {"nav_groups": built, "nav_tabs": tab_items, "crumb": crumb, "nav_home": tab_items[0]["url"],
            "nav_waiting": [it for it in seen.values() if it["count"]]}
