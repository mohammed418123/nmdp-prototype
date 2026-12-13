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
    "tasks": "M9 6h11M9 12h11M9 18h11M4 6l1 1 2-2M4 12l1 1 2-2M4 18l1 1 2-2",
    "map": "M9 4l-6 2v14l6-2 6 2 6-2V4l-6 2zM9 4v14M15 6v14",
    "org": "M10 3h4v4h-4zM4 17h4v4H4zM16 17h4v4h-4zM12 7v5M6 17v-3h12v3",
    "up": "M12 20V5M6 11l6-6 6 6",
    "bell": "M6 16V11a6 6 0 0 1 12 0v5l2 2H4zM10 20a2 2 0 0 0 4 0",
    "list": "M5 4h14v16H5zM8 8h8M8 12h8M8 16h5",
    "mail": "M3 6h18v12H3zM3 7l9 6 9-6",
    "gear": "M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM19 12l2-1-1-3-2 .3-1.5-1.5L17 5l-3-1-1 2h-2L10 4 7 5l.5 1.8L6 8.3 4 8l-1 3 2 1v0l-2 1 1 3 2-.3 1.5 1.5L7 19l3 1 1-2h2l1 2 3-1-.5-1.8 1.5-1.5 2 .3 1-3z",
    "key": "M14 10a4 4 0 1 0-3.5 4L9 16H7v2H5v2H3v-3l7.5-7.5M15.5 7.5h.01",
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


def _my_tasks(user, role):
    from apps.controls.models import Escalation
    from apps.controls import network
    n = Escalation.objects.filter(author=user, state="returned").count()
    if network.decider(user):
        n += Escalation.objects.filter(state="pending").exclude(author=user).count()
    return n


def _unread(user, role):
    from apps.controls.models import Branch, Receipt
    from apps.controls import network
    post = network.posting(user)
    if not post:
        return 0
    done = Receipt.objects.filter(unit=post.unit).values("circular_id")
    return network.circulars_for(Branch.objects.filter(pk=post.unit_id)).exclude(pk__in=done).count()


def _visits(user, role):
    from apps.supply.models import InspectionVisit
    return InspectionVisit.objects.filter(inspector=user, done_at=None).count()


def _fac_need(user, role):
    from apps.workflow.models import Application, Status
    est = user.profile.establishment
    return Application.objects.filter(establishment=est, status__in=[Status.AWAITING_APPLICANT, Status.AWAITING_PAYMENT]).count()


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
    "companies": ("الشركات ومصانعها", "portal:companies", "org", ("companies", "company", "factory", "factory_edit"), None, ""),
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
    # الهيكل: المركز والفروع
    "tasks": ("مهامي", "my_tasks", "tasks", ("my_tasks",), _my_tasks, "قرارات تنتظرك أو طلبات أُعيدت إليك"),
    "board": ("لوحة الفروع", "network_board", "map", ("network_board",), None, ""),
    "network": ("هيكل الهيئة", "network", "org", ("network",), None, ""),
    "escalations": ("التصعيد للمركز", "escalations", "up", ("escalations", "escalation"), None, ""),
    "circulars": ("التعاميم", "circulars", "bell", ("circulars", "circular"), _unread, "تعاميم لم تؤكد وحدتك استلامها"),
    "services": ("دليل الخدمات", "services", "list", ("services", "service"), None, ""),
    "permissions": ("صلاحيات الوحدات", "permissions", "key", ("permissions",), None, ""),
    "transport": ("تصاريح النقل", "transport", "truck", ("transport", "new_permit", "edit_permit", "permit"), None, ""),
    "branch_ops": ("المراسلات بين الفروع", "branch_operations", "mail", ("branch_operations",), None, ""),
    # إدارة الموظفين والنماذج الرسمية (تظهر لمن يملك صلاحية عرض وحدتها)
    "documents": ("النماذج والمستندات", "docs:templates", "doc", ("templates", "doc_type", "preview", "issued", "issued_doc"), None, ""),
    "sys_home": ("لوحة الإدارة", "control:admin_home", "gear",
                 ("admin_home", "authority", "branches", "branch", "departments", "general", "setup", "backups"), None, ""),
    "sys_users": ("الموظفون وكلمات المرور", "control:users", "user", ("users", "user", "user_new", "sessions"), None, ""),
    "sys_roles": ("الأدوار والصلاحيات", "control:roles", "key", ("roles", "role", "delegations"), None, ""),
    "sys_ref": ("البيانات المرجعية", "control:refdata", "book", ("refdata", "refcat", "governorates", "sequences"), None, ""),
    "reference_sync": ("المزامنة وتحديث البيانات", "portal:reference_sync", "renew", ("reference_sync",), None, ""),
    # عام
    "verify": ("تحقق من دواء", "portal:public", "search", ("public",), None, ""),
}

# شاشات تظهر لمن يملك صلاحية عرض وحدتها، أيًا كان دوره (تُمنح من «الأدوار والصلاحيات»)
PERM_ITEMS = {"sys_users": "users", "sys_roles": "roles", "sys_home": "settings", "sys_ref": "refdata",
              "documents": "documents"}
PERM_GROUP = "الموظفون والصلاحيات"

# ---------- القوائم حسب موقع الموظف ودوره ----------
# كل قائمة مرتبة يدويًا لما يحتاجه صاحبها أولًا. «@net» اسم مجموعة يتغير حسب الموقع:
# «إدارة الفروع» لموظف المركز، و«التواصل مع المركز» لموظف الفرع.
NET = "@net"
LEAD = [  # مدير الهيئة والمركز الرئيسي
    ("", ["home", "tasks"]),
    ("قيادة الهيئة", ["board", "dashboard", "escalations", "circulars"]),
    ("التسجيل والتسعير", ["inbox", "committee", "registry", "companies", "pricing", "renewals"]),
    ("الاستيراد والجودة", ["port", "lab", "recalls", "reports"]),
    ("الرقابة والإنفاذ", ["penalties", "seizures", "complaints"]),
    ("النقل بين المحافظات", ["transport", "branch_ops"]),
    ("إدارة النظام", ["network", "permissions", "audit", "services"]),
]
LAYOUTS = {
    "dg": LEAD,
    "admin": LEAD,
    "head": [
        ("", ["home", "tasks"]),
        ("التسجيل والتسعير", ["inbox", "committee", "registry", "companies", "renewals", "pricing"]),
        ("الاستيراد والجودة", ["port", "lab", "recalls", "reports"]),
        ("الرقابة والإنفاذ", ["penalties", "seizures", "complaints"]),
        (NET, ["board", "escalations", "circulars", "transport", "branch_ops"]),
        ("التقارير والمراجع", ["dashboard", "audit", "network", "services"]),
    ],
    "auditor": [
        ("", ["home"]),
        ("التدقيق والمؤشرات", ["audit", "dashboard", "board"]),
        ("الاطلاع على المعاملات", ["inbox", "committee", "registry", "companies", "renewals", "pricing", "port", "lab", "recalls",
                                   "reports", "penalties", "seizures", "complaints", "transport"]),
        (NET, ["tasks", "escalations", "circulars", "network", "services"]),
    ],
    "reception": [
        ("", ["home"]),
        ("الاستقبال", ["inbox", "complaints", "transport"]),
        (NET, ["tasks", "escalations", "circulars", "branch_ops"]),
        ("مراجع", ["registry", "companies", "renewals", "pricing", "services"]),
    ],
    "reviewer": [
        ("", ["home"]),
        ("التقييم الفني", ["inbox", "committee", "pricing"]),
        ("مراجع", ["registry", "companies", "reports", "services"]),
        (NET, ["tasks", "escalations", "circulars"]),
    ],
    "committee": [
        ("", ["home"]),
        ("لجنة التسجيل", ["committee", "registry", "companies", "pricing"]),
        (NET, ["tasks", "circulars", "services"]),
    ],
    "port": [
        ("", ["home"]),
        ("المنفذ", ["port", "lab", "recalls"]),
        (NET, ["tasks", "escalations", "circulars"]),
        ("مراجع", ["registry", "companies", "services"]),
    ],
    "lab": [
        ("", ["home"]),
        ("المختبر", ["lab", "seizures", "recalls"]),
        (NET, ["tasks", "escalations", "circulars"]),
        ("مراجع", ["registry", "companies", "services"]),
    ],
    "pv": [
        ("", ["home"]),
        ("اليقظة الدوائية", ["reports", "recalls", "lab"]),
        ("التقارير", ["dashboard"]),
        (NET, ["tasks", "escalations", "circulars"]),
        ("مراجع", ["registry", "companies", "services"]),
    ],
    "finance": [
        ("", ["home"]),
        ("المالية", ["inbox", "penalties", "pricing"]),
        ("التقارير", ["dashboard"]),
        (NET, ["tasks", "escalations", "circulars"]),
        ("مراجع", ["registry", "companies", "services"]),
    ],
}
# مدير فرع أو قيادي معيّن في فرع: أعمال الفرع أولًا، ثم ما يرفعه للمركز.
BRANCH_MANAGER = [
    ("", ["home", "tasks"]),
    ("أعمال الفرع", ["inbox", "complaints", "penalties", "seizures", "transport"]),
    (NET, ["escalations", "circulars", "branch_ops"]),
    ("مراجع", ["registry", "companies", "recalls", "reports", "network", "services"]),
]
# ما لا يظهر لموظف معيّن في فرع أو مكتب: شاشات المركز الرئيسي.
CENTER_KEYS = {"committee", "pricing", "renewals", "dashboard", "audit", "board", "permissions"}

FACILITY_GROUPS = [
    ("", ["fac_home"]),
    ("الطلبات", ["fac_new", "fac_apps", "fac_recalls"]),
    ("الأدوية والتتبع", ["fac_move", "fac_stmt", "fac_stock"]),
    ("عام", ["verify", "services"]),
]
FACILITY_TABS = ["fac_home", "fac_new", "fac_move", "fac_stmt"]

INSPECTOR_GROUPS = [("", ["visits"]), ("في الميدان", ["check", "verify"]),
                    ("المركز والفروع", ["tasks", "escalations", "circulars"])]
INSPECTOR_TABS = ["visits", "check", "verify"]

PUBLIC_TABS = [("تحقق", "portal:public", "", "search"), ("السحب", "portal:public", "#recalls", "recall"),
               ("أبلغ", "portal:public", "#report", "chat")]


# أسماء قصيرة للشريط السفلي في الهاتف حتى لا ينكسر الاسم على سطرين
TAB_SHORT = {"companies": "الشركات", "inbox": "المهام", "committee": "اللجنة", "registry": "السجل", "renewals": "التجديد",
             "recalls": "السحب", "reports": "اليقظة", "penalties": "المخالفات", "seizures": "الضبط",
             "complaints": "الشكاوى", "dashboard": "اللوحات", "audit": "التدقيق", "fac_home": "الرئيسية",
             "fac_new": "طلب جديد", "fac_move": "الحركة", "fac_stmt": "البيان", "check": "افحص عبوة", "verify": "تحقق"}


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
    from apps.controls import network as structure
    member, center, branch = structure.is_member(u), structure.is_center(u), structure.restricted(u)
    if p.is_facility_role:
        groups, tabs = FACILITY_GROUPS, FACILITY_TABS
    elif role == "inspector":
        groups, tabs = INSPECTOR_GROUPS, INSPECTOR_TABS
    else:
        layout = LAYOUTS.get(role, LEAD)
        if branch and role in ("head", "dg", "admin"):
            layout = BRANCH_MANAGER
        groups = []
        for g, keys in layout:
            keys = [k for k in keys if not (branch and k in CENTER_KEYS)]  # الفرع يتبع المركز
            if keys:
                groups.append((("إدارة الفروع" if center else "التواصل مع المركز") if g == NET else g, keys))
        from apps.control.perms import modules_visible
        shown = modules_visible(u)
        extra = [k for k, m in PERM_ITEMS.items() if m in shown]
        from apps.control.perms import has_perm
        if p.is_staff_role and "registry" in shown and (u.is_superuser or (role == "admin" and has_perm(u, "registry", "edit"))):
            if "sys_ref" in extra:
                extra.insert(extra.index("sys_ref") + 1, "reference_sync")
            else:
                extra.append("reference_sync")
        if extra:
            sysg = next((i for i, (g, _) in enumerate(groups) if g == "إدارة النظام"), None)
            if sysg is None:
                groups.append((PERM_GROUP, extra))
            else:  # شاشات الموظفين والأدوار أول مجموعة إدارة النظام
                groups[sysg] = (groups[sysg][0], extra + list(groups[sysg][1]))
        tabs = ["home"] + [k for _, ks in groups for k in ks if k != "home"][:3]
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
    from apps.controls.policy import denied
    from django.urls import resolve
    gate = {}

    def opens(key):
        if key not in gate:
            from apps.controls.service import grants
            has = grants(u).exists()
            gate["transport"] = u.is_superuser or has or structure.posted_center(u)
            gate["branch_ops"] = u.is_superuser or has
        return gate[key]

    def visible(it):
        k = it["key"]
        if k in ("escalations", "circulars", "network") and not member:
            return False
        if k in ("board", "permissions") and not center:
            return False
        if k in ("transport", "branch_ops") and not opens(k):
            return False
        return not denied(u,resolve(it["url"].split("#")[0]).url_name,"GET")
    for group in built:
        group["items"]=[it for it in group["items"] if visible(it)]
    built=[g for g in built if g["items"]]
    tab_items=[it for it in tab_items if visible(it)] or [_item("home",u,role,current)]
    seen={k:v for k,v in seen.items() if visible(v)}
    # رئيس الهيئة لا تُشغله أعداد الأعمال التشغيلية (الشحنات، العينات، الغرامات)؛ تبقى أعداد ما يحتاج قراره فقط.
    if role in ("dg", "admin") and not branch:
        for it in seen.values():
            if it["key"] not in ("inbox", "tasks", "escalations", "complaints"):
                it["count"] = 0
    # الأسماء تتبع موقع الموظف: المركز يستقبل طلبات الفروع، والفرع يرفع إلى المركز.
    for group in built:
        for it in group["items"]:
            if it["key"] == "escalations":
                it["label"] = "طلبات الفروع للمركز" if center else "الرفع إلى المركز"
    for t in tab_items:
        t["label"] = TAB_SHORT.get(t["key"], t["label"])
    return {"nav_groups": built, "nav_tabs": tab_items, "crumb": crumb, "nav_home": tab_items[0]["url"],
            "nav_waiting": [it for it in seen.values() if it["count"]]}
