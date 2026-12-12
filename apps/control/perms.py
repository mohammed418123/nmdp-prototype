"""حساب الصلاحيات الفعلية لكل موظف: من دوره الأساسي، ومن الأدوار الإضافية المسندة بقرارات،
ومن التفويضات السارية، مع حذف ما يمنعه القانون أو ما مُنع عن الموظف تحديدًا."""

from django.utils import timezone

from . import catalog

# الأدوار الأساسية وما لكل منها (الوحدة: العمليات). "*" = كل عمليات الوحدة.
_R = ["view", "print", "export"]
SYSTEM_ROLES = {
    "admin": ("مسؤول النظام", "*"),
    "reception": ("موظف الاستقبال", {
        "inbox": _R + ["create", "receive", "submit", "refer", "return", "delete_draft"], "registry": _R,
        "complaints": ["view", "receive", "refer", "export"], "renewals": _R, "pricing": _R,
        "permits": _R + ["create", "edit", "receive", "submit", "return", "refer", "delete_draft", "import"],
        "documents": ["view", "print"]}),
    "reviewer": ("المقيّم الفني", {
        "inbox": _R + ["review", "return", "refer", "check"], "registry": _R, "pricing": _R + ["create", "edit"],
        "committee": ["view", "review"], "reports": ["view", "review"],
        "permits": _R + ["review", "check", "return", "refer"], "documents": ["view", "print"]}),
    "head": ("رئيس القسم", {
        "inbox": _R + ["review", "refer", "return", "check", "receive"], "committee": ["view", "create", "review", "print", "export"],
        "registry": _R + ["edit"], "renewals": _R + ["review"], "pricing": _R, "port": _R + ["review"], "lab": _R + ["review"],
        "recalls": _R + ["create"], "reports": _R + ["review", "refer"], "penalties": _R + ["create", "review"],
        "seizures": _R, "complaints": ["view", "refer", "review", "export"], "dashboard": _R, "audit": _R,
        "permits": _R + ["review", "check", "return", "refer", "receive"], "inspection": _R + ["review"],
        "documents": ["view", "print", "export"]}),
    "committee": ("عضو لجنة", {"committee": ["view", "review", "print"], "registry": _R, "pricing": _R}),
    "dg": ("المدير التنفيذي", {
        "dashboard": _R, "inbox": _R + ["review", "approve", "reject", "sign", "refer", "return"],
        "complaints": ["view", "review", "approve", "reject", "export"], "recalls": _R + ["create", "approve", "cancel"],
        "committee": _R + ["approve", "reject", "sign"], "registry": _R + ["approve", "cancel", "confidential"],
        "renewals": _R + ["review", "approve", "cancel"], "pricing": _R + ["approve", "fees"], "port": _R + ["approve", "reject"],
        "lab": _R + ["approve"], "reports": _R + ["confidential"], "penalties": _R + ["approve", "cancel", "legislation"],
        "seizures": _R + ["approve"], "audit": _R,
        "permits": _R + ["review", "approve", "reject", "sign", "cancel", "reopen", "archive", "return", "confidential"],
        "inspection": _R + ["approve"], "documents": ["view", "approve", "print", "export", "templates"]}),
    "inspector": ("مفتش", {
        "inspection": ["view", "create", "edit", "submit", "sign", "print"], "seizures": ["view", "create", "sign", "print"],
        "registry": ["view"], "permits": ["view", "check"], "recalls": ["view"]}),
    "port": ("موظف المنفذ", {"port": _R + ["create", "edit", "receive", "review", "approve", "reject"], "lab": _R,
                             "recalls": _R, "registry": _R, "permits": _R + ["receive", "check"]}),
    "lab": ("محلل مختبر", {"lab": _R + ["create", "edit", "review", "approve", "reject"], "seizures": _R, "registry": _R, "recalls": _R}),
    "pv": ("مقيّم اليقظة الدوائية", {"reports": _R + ["review", "refer", "archive", "confidential"], "recalls": _R + ["create"],
                                     "registry": _R, "lab": _R, "dashboard": _R}),
    "finance": ("الموظف المالي", {"inbox": _R + ["fees"], "penalties": _R + ["fees"], "pricing": _R, "dashboard": _R, "registry": _R}),
    "auditor": ("مدقق", "audit"),
}


def role_perms(code):
    _, spec = SYSTEM_ROLES[code]
    out = set()
    for module, _n, _g, _s, actions in catalog.MODULES:
        if spec == "*":
            out |= {(module, a) for a in actions if (module, a) not in catalog.JUDICIAL}
        elif spec == "audit":
            out |= {(module, a) for a in actions if a in ("view", "print", "export", "check")}
        elif module in spec:
            out |= {(module, a) for a in spec[module] if a in actions}
    return out


def _primary_basis(user, emp, module, action):
    today = timezone.localdate()
    if (module, action) in catalog.JUDICIAL:
        if emp and emp.judicial_no and (emp.judicial_until is None or emp.judicial_until >= today):
            return "judicial"
        if emp and emp.assignment_no:
            return "assignment"
        return "none"
    if emp and (emp.appointment_no or emp.assignment_no):
        return "appointment"
    return "none"


def grants(user, with_delegations=True):
    """كل مصادر الصلاحية للموظف: قائمة عناصر (module, action, scope, source, expires, ok, why)."""
    from .models import Delegation, Role, UserRole
    if not user or not user.is_authenticated:
        return []
    cache = getattr(user, "_nmdp_grants", None) if with_delegations else None
    if cache is not None:
        return cache
    out = []
    p = getattr(user, "profile", None)
    try:
        emp = user.employee
    except Exception:
        emp = None
    if emp and (emp.suspended_at or emp.expired):
        if with_delegations:
            user._nmdp_grants = []
        return []
    primary_code = "admin" if user.is_superuser else (p.role if p else None)
    if primary_code:
        role = Role.objects.filter(code=primary_code, active=True).prefetch_related("perms").first()
        if role:
            for rp in role.perms.all():
                basis = "appointment" if user.is_superuser and (rp.module, rp.action) not in catalog.JUDICIAL \
                    else _primary_basis(user, emp, rp.module, rp.action)
                ok, why = catalog.basis_ok(rp.module, rp.action, basis)
                src = f"الدور الأساسي: {role.name}"
                if emp and emp.appointment_no:
                    src += f" (قرار {emp.appointment_no})"
                out.append({"module": rp.module, "action": rp.action, "scope": role.default_scope, "source": src,
                            "expires": emp.account_expires if emp else None, "ok": ok, "why": why, "kind": "role"})
    for ur in UserRole.objects.filter(user=user, revoked_at=None).select_related("role").prefetch_related("role__perms"):
        if not ur.active or not ur.role.active:
            continue
        src = f"{'مجموعة' if ur.role.is_group else 'دور'}: {ur.role.name}"
        if ur.basis_no:
            src += f" ({ur.get_basis_type_display()} {ur.basis_no})"
        for rp in ur.role.perms.all():
            ok, why = catalog.basis_ok(rp.module, rp.action, ur.basis_type)
            if ok and ur.basis_type != "none" and not (ur.basis_no and ur.basis_date):
                ok, why = False, "القرار بلا رقم أو تاريخ"
            out.append({"module": rp.module, "action": rp.action, "scope": ur.scope, "source": src,
                        "expires": ur.ends, "ok": ok, "why": why, "kind": "grant", "grant": ur})
    today = timezone.localdate()
    for d in (Delegation.objects.none() if not with_delegations else Delegation.objects).filter(to_user=user, revoked_at=None, starts__lte=today, ends__gte=today).select_related("from_user"):
        own = [g for g in grants_own(d.from_user) if g["ok"]]
        name = getattr(getattr(d.from_user, "profile", None), "full_name", d.from_user.username)
        for g in own:
            if d.modules and g["module"] not in d.modules:
                continue
            if (g["module"], g["action"]) in catalog.NOT_DELEGABLE:
                continue
            out.append({"module": g["module"], "action": g["action"], "scope": g["scope"],
                        "source": f"{d.get_kind_display()} من {name} (قرار {d.decision_no})", "expires": d.ends,
                        "ok": True, "why": "", "kind": "delegation"})
    denied = set(emp.denied if emp else [])
    for g in out:
        if f"{g['module']}.{g['action']}" in denied:
            g["ok"], g["why"] = False, "ممنوعة عن هذا الموظف تحديدًا"
    if with_delegations:
        user._nmdp_grants = out
    return out


def grants_own(user):
    """صلاحيات الموظف دون ما جاءه بالتفويض (حتى لا يُفوَّض ما فُوِّض)."""
    from django.contrib.auth import get_user_model
    fresh = get_user_model().objects.get(pk=user.pk)
    return grants(fresh, with_delegations=False)


def has_perm(user, module, action="view"):
    if not user or not user.is_authenticated:
        return False
    return any(g["ok"] and g["module"] == module and g["action"] == action for g in grants(user))


def scope_of(user, module):
    best = None
    for g in grants(user):
        if g["ok"] and g["module"] == module and g["action"] == "view":
            if best is None or catalog.SCOPE_RANK[g["scope"]] > catalog.SCOPE_RANK[best]:
                best = g["scope"]
    return best


def modules_visible(user):
    return {g["module"] for g in grants(user) if g["ok"] and g["action"] == "view"}


def effective_table(user):
    """للشاشة: صلاحية واحدة في كل صف، مع مصادرها كلها."""
    rows = {}
    for g in grants(user):
        key = (g["module"], g["action"])
        r = rows.setdefault(key, {"module": g["module"], "module_name": catalog.MODULE_NAMES.get(g["module"], g["module"]),
                                  "action": g["action"], "action_name": catalog.ACTION_NAMES.get(g["action"], g["action"]),
                                  "ok": False, "sources": [], "blocked": [], "expires": None, "scope": None})
        if g["ok"]:
            r["ok"] = True
            r["sources"].append(g["source"])
            if g["expires"] and (r["expires"] is None or g["expires"] > r["expires"]):
                r["expires"] = g["expires"]
            if r["scope"] is None or catalog.SCOPE_RANK[g["scope"]] > catalog.SCOPE_RANK[r["scope"]]:
                r["scope"] = g["scope"]
        else:
            r["blocked"].append(f"{g['source']}: {g['why']}")
    order = {m[0]: i for i, m in enumerate(catalog.MODULES)}
    aorder = {a: i for i, (a, _) in enumerate(catalog.ACTIONS)}
    out = sorted(rows.values(), key=lambda r: (order.get(r["module"], 99), aorder.get(r["action"], 99)))
    scopes = dict(catalog.SCOPES)
    for r in out:
        r["scope_name"] = scopes.get(r["scope"], "") if r["scope"] else ""
    return out


def visible_q(user, module, *, branch_field="branch", dept_field="department", owner_field="created_by",
              assignee_field="assigned_to", gov_field=None):
    """شرط تصفية السجلات حسب نطاق رؤية الموظف في الوحدة."""
    from django.db.models import Q
    scope = scope_of(user, module)
    emp = getattr(user, "employee", None)
    if scope is None:
        return Q(pk__in=[])
    if scope == "all":
        return Q()
    if scope == "own":
        return Q(**{owner_field: user})
    if scope == "assigned":
        return Q(**{owner_field: user}) | Q(**{assignee_field: user})
    if scope in ("section", "department"):
        if not emp or not emp.department:
            return Q(**{owner_field: user})
        dept = emp.department if scope == "section" else emp.department.department
        ids = [dept.pk] + list(dept.sections.values_list("pk", flat=True))
        return Q(**{f"{dept_field}__in": ids}) | Q(**{owner_field: user})
    if scope == "branch":
        return Q(**{branch_field: emp.branch}) if emp and emp.branch else Q(**{owner_field: user})
    if scope == "governorate":
        gov = emp.branch.governorate if emp and emp.branch else None
        return Q(**{f"{branch_field}__governorate": gov}) if gov else Q(**{owner_field: user})
    if scope == "branches":
        from .models import UserRole
        ids = UserRole.objects.filter(user=user, scope="branches").values_list("branches", flat=True)
        return Q(**{f"{branch_field}__in": list(ids)})
    return Q(pk__in=[])
