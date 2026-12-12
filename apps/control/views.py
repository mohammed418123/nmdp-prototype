"""شاشات «الإعدادات وإدارة النظام»."""

import csv
import io
import secrets
import shutil
import sqlite3
from functools import wraps
from pathlib import Path

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.sessions.models import Session
from django.db import transaction
from django.db.models import Count, ProtectedError, Q
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.core.models import AuditLog, Governorate, Profile, audit

from . import catalog
from .forms import (AuthorityForm, BranchForm, DelegationForm, DepartmentForm, GrantForm, RefForm, RoleForm,
                    SequenceForm, UserForm)
from .middleware import forbidden
from .models import (AuthorityProfile, Backup, Branch, Delegation, Department, Employee, ErrorLog, GeneralSettings,
                     Holiday, Logo, RefItem, Role, RolePerm, Sequence, UserRole, UserSession, sha256)
from .perms import effective_table, grants, has_perm

User = get_user_model()


def need(module, action="view"):
    def deco(view):
        @wraps(view)
        @login_required
        def inner(request, *a, **kw):
            if not has_perm(request.user, module, action):
                return forbidden(request, module, action)
            return view(request, *a, **kw)
        return inner
    return deco


def can(request, module, action):
    return has_perm(request.user, module, action)


def log_change(user, action, obj, before, after, reason=""):
    """يسجل في سجل التدقيق: ما الذي تغير، وقيمته قبل وبعد، والسبب."""
    lines = []
    for k in sorted(set(before) | set(after)):
        if before.get(k) != after.get(k):
            lines.append(f"{k}: «{before.get(k, '')}» ← «{after.get(k, '')}»")
    detail = "؛ ".join(lines) or "بلا تغيير في القيم"
    if reason:
        detail += f" — السبب: {reason}"
    audit(user, action, obj, detail[:4000])


def _name(u):
    return getattr(getattr(u, "profile", None), "full_name", None) or (u.username if u else "")


# ---------------- لوحة المسؤول العام ----------------

@need("settings")
def admin_home(request):
    from apps.workflow.models import FINAL_STATUSES, Application
    now = timezone.now()
    today = timezone.localdate()
    emps = {e.user_id: e for e in Employee.objects.all()}
    staff = User.objects.filter(profile__isnull=False).exclude(profile__role__in=Profile.FACILITY_ROLES)
    suspended = sum(1 for u in staff if (e := emps.get(u.pk)) and e.suspended_at)
    active_sessions = UserSession.objects.filter(ended_at=None, last_seen__gte=now - timezone.timedelta(minutes=30))
    expiring = Delegation.objects.filter(revoked_at=None, ends__gte=today, ends__lte=today + timezone.timedelta(days=7))
    expiring_grants = UserRole.objects.filter(revoked_at=None, ends__gte=today, ends__lte=today + timezone.timedelta(days=7))
    db_path = Path(settings.DATABASES["default"]["NAME"]) if "sqlite" in settings.DATABASES["default"]["ENGINE"] else None
    disk = shutil.disk_usage(db_path.parent if db_path else settings.BASE_DIR)
    g = GeneralSettings.get()
    last_backup = Backup.objects.filter(ok=True).first()
    backup_late = not last_backup or (now - last_backup.at).total_seconds() > g["backup_every_hours"] * 3600 * 1.5
    try:
        from apps.docs.models import DocTemplate
        tpl_pending = DocTemplate.objects.filter(status="draft").count()
    except Exception:
        tpl_pending = 0
    from apps.compliance.models import PenaltyRule
    rules_review = PenaltyRule.objects.filter(Q(amount_min=None) | Q(note__icontains="غير واضح")).count() \
        if hasattr(PenaltyRule, "amount_min") else 0
    stalled = Application.objects.exclude(status__in=list(FINAL_STATUSES) + ["draft"]) \
        .filter(updated_at__lt=now - timezone.timedelta(days=14)).count() if hasattr(Application, "updated_at") else 0
    integrations = [("البريد الإلكتروني", bool(g["email_host"]) and g["notify_email"]),
                    ("الرسائل النصية", bool(g["sms_gateway"]) and g["notify_sms"]),
                    ("الأنظمة الخارجية", bool(g["integrations"]))]
    alerts = []
    if not g["setup_done"]:
        alerts.append(("لم يكتمل الإعداد الأولي للنظام.", "control:setup"))
    if backup_late:
        alerts.append(("لا توجد نسخة احتياطية حديثة.", "control:backups"))
    no_basis = [u for u in staff.filter(profile__role="inspector") if not (emps.get(u.pk) and (emps[u.pk].judicial_no or emps[u.pk].assignment_no))]
    if no_basis:
        alerts.append((f"{len(no_basis)} مفتش بلا قرار ضبطية أو تكليف مسجل، فلا يستطيعون فتح محاضر.", "control:users"))
    ctx = {
        "users_total": staff.count(), "users_active": staff.filter(is_active=True).count() - suspended,
        "users_suspended": suspended, "sessions": active_sessions.count(),
        "branches": Branch.objects.filter(active=True).count(), "departments": Department.objects.filter(active=True).count(),
        "roles": Role.objects.filter(active=True).count(), "expiring": list(expiring.select_related("from_user__profile", "to_user__profile")),
        "expiring_grants": list(expiring_grants.select_related("user__profile", "role")),
        "db_size": db_path.stat().st_size if db_path and db_path.exists() else None, "disk": disk,
        "last_backup": last_backup, "backup_late": backup_late, "integrations": integrations,
        "changes": AuditLog.objects.filter(action__startswith="settings").select_related("user__profile")[:8],
        "tpl_pending": tpl_pending, "rules_review": rules_review, "stalled": stalled, "alerts": alerts,
        "errors": ErrorLog.objects.all()[:6], "errors_7d": ErrorLog.objects.filter(at__gte=now - timezone.timedelta(days=7)).count(),
        "g": g, "auth": AuthorityProfile.current(),
    }
    return render(request, "control/admin_home.html", ctx)


# ---------------- بيانات الهيئة والشعارات ----------------

def _snapshot(obj, fields):
    return {f: str(getattr(obj, f, "") or "") for f in fields}


@need("settings")
def authority(request):
    cur = AuthorityProfile.current()
    fields = [f.name for f in AuthorityProfile._meta.fields if f.name not in ("id", "version", "saved_by", "saved_at", "note")]
    if request.method == "POST":
        if not can(request, "settings", "settings"):
            return forbidden(request, "settings", "settings")
        form = AuthorityForm(request.POST)
        if form.is_valid():
            new = form.save(commit=False)
            new.version = cur.version + 1
            new.saved_by = request.user
            new.saved_at = timezone.now()
            new.save()
            log_change(request.user, "settings.authority", new, _snapshot(cur, fields), _snapshot(new, fields), new.note)
            messages.success(request, f"حُفظت بيانات الهيئة (النسخة {new.version}). تظهر في الشاشات والمستندات الجديدة، "
                                      "والمستندات الصادرة قبل الآن تبقى كما صدرت.")
            return redirect("control:authority")
    else:
        form = AuthorityForm(instance=cur, initial={"note": ""})
    logos = [(k, n, Logo.objects.filter(kind=k).first()) for k, n in AuthorityProfile.LOGO_KINDS]
    history = AuthorityProfile.objects.select_related("saved_by__profile")[:10]
    return render(request, "control/authority.html", {"form": form, "cur": cur, "logos": logos, "history": history})


@need("settings", "settings")
@require_POST
def logo_upload(request, kind):
    if kind not in dict(AuthorityProfile.LOGO_KINDS):
        raise Http404
    f = request.FILES.get("file")
    if not f or f.size > 2 * 1024 * 1024:
        messages.error(request, "اختر صورة PNG أو JPEG لا تزيد على 2 ميغابايت.")
        return redirect("control:authority")
    data = f.read()
    mime = "image/png" if data.startswith(b"\x89PNG") else "image/jpeg" if data.startswith(b"\xff\xd8") else None
    if not mime:
        messages.error(request, "الملف ليس صورة PNG أو JPEG.")
        return redirect("control:authority")
    logo = Logo.objects.create(kind=kind, data=data, mime=mime, sha=sha256(data), created_by=request.user)
    audit(request.user, "settings.logo", logo, f"رفع {dict(AuthorityProfile.LOGO_KINDS)[kind]} ({len(data)//1024} ك.ب)")
    messages.success(request, f"رُفع {dict(AuthorityProfile.LOGO_KINDS)[kind]}. يظهر في الشاشات والمستندات الجديدة.")
    return redirect("control:authority")


def logo(request, kind, pk=None):
    """الشعار يظهر في الصفحات العامة وصفحة الدخول أيضًا، فلا يحتاج دخولًا."""
    obj = Logo.objects.filter(pk=pk, kind=kind).first() if pk else Logo.objects.filter(kind=kind).first()
    if not obj:
        raise Http404
    resp = HttpResponse(bytes(obj.data), content_type=obj.mime)
    resp["Cache-Control"] = "max-age=86400"
    return resp


# ---------------- الفروع والإدارات ----------------

@need("settings")
def branches(request):
    form = BranchForm(request.POST or None)
    if request.method == "POST":
        if not can(request, "settings", "settings"):
            return forbidden(request, "settings", "settings")
        if form.is_valid():
            b = form.save()
            audit(request.user, "settings.branch.add", b, f"إضافة {b.get_kind_display()}: {b.name} ({b.code})")
            messages.success(request, f"أُضيف {b.get_kind_display()} «{b.name}».")
            return redirect("control:branches")
    rows = Branch.objects.select_related("governorate", "manager__profile", "parent").annotate(n=Count("departments"))
    return render(request, "control/branches.html", {"form": form, "rows": rows})


@need("settings")
def branch(request, pk):
    b = get_object_or_404(Branch, pk=pk)
    fields = ["code", "name", "kind", "governorate", "address", "phones", "manager", "header_line", "signatory_name",
              "signatory_title", "footer", "services", "own_sequence", "active"]
    before = _snapshot(b, fields)
    form = BranchForm(request.POST or None, instance=b)
    if request.method == "POST":
        if not can(request, "settings", "settings"):
            return forbidden(request, "settings", "settings")
        if form.is_valid():
            b = form.save()
            log_change(request.user, "settings.branch", b, before, _snapshot(b, fields))
            messages.success(request, "حُفظت بيانات الفرع.")
            return redirect("control:branches")
    return render(request, "control/branch.html", {"form": form, "b": b,
                                                   "depts": b.departments.all(), "staff": Employee.objects.filter(branch=b).select_related("user__profile")})


@need("settings")
def departments(request):
    edit = Department.objects.filter(pk=request.GET.get("edit")).first()
    form = DepartmentForm(request.POST or None, instance=edit)
    if request.method == "POST":
        if not can(request, "settings", "settings"):
            return forbidden(request, "settings", "settings")
        if form.is_valid():
            d = form.save()
            audit(request.user, "settings.department", d, f"{'تعديل' if edit else 'إضافة'} {d.get_level_display()}: {d.name}")
            messages.success(request, "حُفظت الإدارة.")
            return redirect("control:departments")
    rows = Department.objects.select_related("branch", "parent").annotate(n=Count("employee"))
    return render(request, "control/departments.html", {"form": form, "rows": rows, "edit": edit})


# ---------------- الإعدادات العامة والعطل ----------------

GENERAL_FIELDS = [
    ("النظام", [("language", "اللغة الافتراضية", [("ar", "العربية"), ("en", "الإنجليزية")]),
                ("timezone", "المنطقة الزمنية", [("Asia/Aden", "اليمن (عدن، صنعاء) UTC+3")]),
                ("calendar", "التقويم", [("gregorian", "ميلادي"), ("hijri", "هجري"), ("both", "ميلادي وهجري معًا")]),
                ("date_format", "تنسيق التاريخ", [("d/m/Y", "31/12/2026"), ("Y-m-d", "2026-12-31"), ("d-m-Y", "31-12-2026")]),
                ("time_format", "تنسيق الوقت", [("H:i", "24 ساعة"), ("h:i A", "12 ساعة")]),
                ("number_digits", "تنسيق الأرقام", [("western", "0123456789"), ("arabic", "٠١٢٣٤٥٦٧٨٩")]),
                ("mode", "وضع التشغيل", [("trial", "تجريبي"), ("live", "تشغيلي")])]),
    ("المال", [("currency", "العملة الأساسية", None), ("currencies", "العملات المستخدمة", None), ("fx_source", "مصدر أسعار الصرف", None)]),
    ("الدوام", [("work_days", "أيام الدوام", None), ("work_hours", "ساعات الدوام", None)]),
    ("الطباعة والمرفقات والأرشفة", [("paper", "حجم الورق", [("A4", "A4"), ("A5", "A5"), ("Letter", "Letter")]),
                                    ("print_margin_mm", "هوامش الطباعة (مم)", None),
                                    ("attach_max_mb", "أكبر حجم للمرفق (ميغابايت)", None), ("attach_types", "أنواع المرفقات المقبولة", None),
                                    ("archive_years", "مدة حفظ الأرشيف (سنوات)", None)]),
    ("النسخ الاحتياطي", [("backup_every_hours", "كل كم ساعة", None), ("backup_keep", "عدد النسخ المحفوظة", None)]),
    ("الإشعارات والتكامل", [("notify_inapp", "إشعارات داخل النظام", "bool"), ("notify_email", "البريد الإلكتروني", "bool"),
                            ("notify_sms", "الرسائل النصية", "bool"), ("email_host", "خادم البريد", None),
                            ("email_sender", "عنوان المرسل", None), ("sms_gateway", "بوابة الرسائل النصية", None),
                            ("integrations", "الأنظمة الخارجية المرتبطة (سطر لكل نظام)", "text")]),
    ("تصاريح النقل", [("permit_valid_days", "مدة صلاحية التصريح (أيام)", None),
                      ("permit_addressees", "الجهات الموجه إليها التصريح (سطر لكل جهة: الاسم|المحترم)", "text"),
                      ("permit_conditions", "نص الموافقة والشروط", "text"), ("permit_notes", "الملاحظات أسفل التصريح", "text")]),
]


@need("settings")
def general(request):
    g = GeneralSettings.get()
    if request.method == "POST" and request.POST.get("holiday_date"):
        if not can(request, "settings", "settings"):
            return forbidden(request, "settings", "settings")
        h, _ = Holiday.objects.update_or_create(date=request.POST["holiday_date"], defaults={"name": request.POST.get("holiday_name") or "إجازة"})
        audit(request.user, "settings.holiday", h, f"{h.date}: {h.name}")
        return redirect("control:general")
    if request.method == "POST" and request.POST.get("del_holiday"):
        if can(request, "settings", "settings"):
            Holiday.objects.filter(pk=request.POST["del_holiday"]).delete()
        return redirect("control:general")
    if request.method == "POST":
        if not can(request, "settings", "settings"):
            return forbidden(request, "settings", "settings")
        new = {}
        for _, fields in GENERAL_FIELDS:
            for key, _label, kind in fields:
                if kind == "bool":
                    new[key] = key in request.POST
                elif isinstance(g[key], int) and not isinstance(g[key], bool):
                    try:
                        new[key] = int(request.POST.get(key, g[key]))
                    except ValueError:
                        messages.error(request, f"القيمة في «{_label}» يجب أن تكون رقمًا.")
                        return redirect("control:general")
                else:
                    new[key] = request.POST.get(key, g[key]).strip()
        before = GeneralSettings.put(new)
        log_change(request.user, "settings.general", GeneralSettings.objects.first(),
                   {k: before.get(k, g[k]) for k in new}, new, request.POST.get("note", ""))
        messages.success(request, "حُفظت الإعدادات العامة.")
        return redirect("control:general")
    groups = [(title, [(k, label, kind, g[k]) for k, label, kind in fields]) for title, fields in GENERAL_FIELDS]
    return render(request, "control/general.html", {"groups": groups, "holidays": Holiday.objects.all()})


# ---------------- المستخدمون ----------------

def _emp(u):
    emp, _ = Employee.objects.get_or_create(user=u)
    return emp


@need("users")
def users(request):
    q = request.GET.get("q", "").strip()
    st = request.GET.get("st", "")
    qs = User.objects.filter(profile__isnull=False).exclude(profile__role__in=Profile.FACILITY_ROLES) \
        .select_related("profile", "employee__branch", "employee__department").order_by("profile__full_name")
    if q:
        qs = qs.filter(Q(profile__full_name__icontains=q) | Q(username__icontains=q) | Q(employee__employee_no__icontains=q))
    if request.GET.get("branch"):
        qs = qs.filter(employee__branch_id=request.GET["branch"])
    if request.GET.get("role"):
        qs = qs.filter(profile__role=request.GET["role"])
    rows = []
    for u in qs:
        e = getattr(u, "employee", None) if Employee.objects.filter(user=u).exists() else None
        state = "suspended" if e and e.suspended_at else "expired" if e and e.expired else "active"
        if st and st != state:
            continue
        rows.append((u, e, state))
    if request.GET.get("export") == "csv" and can(request, "users", "export"):
        out = io.StringIO()
        w = csv.writer(out)
        w.writerow(["اسم الدخول", "الاسم", "الدور", "الفرع", "الإدارة", "الحالة"])
        for u, e, state in rows:
            w.writerow([u.username, u.profile.full_name, u.profile.get_role_display(), e.branch if e and e.branch else "",
                        e.department if e and e.department else "", {"active": "نشط", "suspended": "موقوف", "expired": "منتهٍ"}[state]])
        resp = HttpResponse("﻿" + out.getvalue(), content_type="text/csv; charset=utf-8")
        resp["Content-Disposition"] = 'attachment; filename="users.csv"'
        return resp
    return render(request, "control/users.html", {"rows": rows, "q": q, "st": st, "branches": Branch.objects.all(),
                                                  "roles": [(c, n) for c, n in Profile.Role.choices if c not in Profile.FACILITY_ROLES],
                                                  "can_create": can(request, "users", "create")})


def _save_employee(form, u, request):
    d = form.cleaned_data
    p = u.profile
    p.full_name, p.role, p.governorate = d["full_name"], d["role"], d["governorate"]
    p.save()
    e = _emp(u)
    for f in ("branch", "department", "job_title", "employee_no", "phone", "email", "appointment_no", "appointment_date",
              "assignment_no", "assignment_date", "judicial_no", "judicial_until", "account_expires"):
        setattr(e, f, d.get(f) if d.get(f) not in (None, "") else (None if f.endswith(("date", "until", "expires")) or f in ("branch", "department", "job_title") else ""))
    e.manager = User.objects.filter(pk=d.get("manager")).first() if d.get("manager") else None
    if d.get("photo"):
        data = d["photo"].read()
        e.photo, e.photo_mime = data, ("image/png" if data.startswith(b"\x89PNG") else "image/jpeg")
    e.save()
    return e


def _emp_snapshot(u):
    e = getattr(u, "employee", None) if Employee.objects.filter(user=u).exists() else None
    snap = {"الاسم": u.profile.full_name, "الدور": u.profile.get_role_display(), "المحافظة": str(u.profile.governorate or "")}
    if e:
        snap.update({"الفرع": str(e.branch or ""), "الإدارة": str(e.department or ""), "المسؤول": _name(e.manager) if e.manager else "",
                     "قرار التعيين": e.appointment_no, "قرار التكليف": e.assignment_no, "قرار الضبطية": e.judicial_no,
                     "انتهاء الحساب": str(e.account_expires or "")})
    return snap


def _temp_password():
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnpqrstuvwxyz23456789"
    return "".join(secrets.choice(alphabet) for _ in range(10))


@need("users", "create")
def user_new(request):
    form = UserForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        if not can(request, "users", "users"):
            return forbidden(request, "users", "users")
        d = form.cleaned_data
        temp = _temp_password()
        with transaction.atomic():
            u = User.objects.create_user(d["username"], password=temp)
            Profile.objects.create(user=u, full_name=d["full_name"], role=d["role"], governorate=d["governorate"])
            e = _save_employee(form, u, request)
            e.must_change_password = True
            e.save(update_fields=["must_change_password"])
        audit(request.user, "users.create", u, f"إنشاء حساب {d['full_name']} ({u.username}) بدور {u.profile.get_role_display()}")
        request.session["temp_pw"] = {"user": u.pk, "pw": temp}
        return redirect("control:user", pk=u.pk)
    return render(request, "control/user_form.html", {"form": form, "new": True})


@need("users")
def user(request, pk):
    u = get_object_or_404(User.objects.select_related("profile"), pk=pk, profile__isnull=False)
    if u.profile.is_facility_role:
        raise Http404
    e = _emp(u)
    temp = request.session.pop("temp_pw", None)
    temp = temp["pw"] if temp and temp.get("user") == u.pk else None
    edit_form = UserForm(request.POST or None, request.FILES or None, user=u, initial={
        "username": u.username, "full_name": u.profile.full_name, "role": u.profile.role, "governorate": u.profile.governorate,
        "branch": e.branch, "department": e.department, "manager": e.manager_id, "job_title": e.job_title,
        "employee_no": e.employee_no, "phone": e.phone, "email": e.email, "appointment_no": e.appointment_no,
        "appointment_date": e.appointment_date, "assignment_no": e.assignment_no, "assignment_date": e.assignment_date,
        "judicial_no": e.judicial_no, "judicial_until": e.judicial_until, "account_expires": e.account_expires})
    grant_form = GrantForm(prefix="g")
    if request.method == "POST" and request.POST.get("op") == "edit":
        if not can(request, "users", "edit"):
            return forbidden(request, "users", "edit")
        if edit_form.is_valid():
            if edit_form.cleaned_data["role"] != u.profile.role and not can(request, "users", "users"):
                return forbidden(request, "users", "users")
            before = _emp_snapshot(u)
            _save_employee(edit_form, u, request)
            u.refresh_from_db()
            log_change(request.user, "users.edit", u, before, _emp_snapshot(u), request.POST.get("reason", ""))
            messages.success(request, "حُفظت بيانات الموظف.")
            return redirect("control:user", pk=u.pk)
    tab = request.GET.get("tab", "info")
    sessions = UserSession.objects.filter(user=u)[:20]
    activity = AuditLog.objects.filter(user=u)[:30]
    changes = AuditLog.objects.filter(object_type="User", object_id=str(u.pk)).select_related("user__profile")[:30]
    return render(request, "control/user.html", {
        "u": u, "e": e, "temp": temp, "form": edit_form, "grant_form": grant_form, "tab": tab,
        "grants": UserRole.objects.filter(user=u).select_related("role", "granted_by__profile"),
        "effective": effective_table(u), "sessions": sessions, "activity": activity, "changes": changes,
        "delegations_in": Delegation.objects.filter(to_user=u).select_related("from_user__profile"),
        "delegations_out": Delegation.objects.filter(from_user=u).select_related("to_user__profile"),
        "modules": [(m[0], m[1], m[4]) for m in catalog.MODULES], "actions": catalog.ACTIONS,
        "can_manage": can(request, "users", "users"), "can_edit": can(request, "users", "edit"),
        "suspend_reasons": RefItem.of("suspend_reason"),
    })


@need("users", "users")
@require_POST
def user_action(request, pk, op):
    u = get_object_or_404(User, pk=pk, profile__isnull=False)
    e = _emp(u)
    reason = (request.POST.get("reason", "") or request.POST.get("g-reason", "")).strip()
    if op in ("suspend", "reset", "grant", "revoke", "deny", "allow") and not reason:
        messages.error(request, "اكتب السبب؛ يُحفظ في سجل التدقيق.")
        return redirect("control:user", pk=pk)
    if op == "suspend":
        if u == request.user:
            messages.error(request, "لا توقف حسابك أنت.")
            return redirect("control:user", pk=pk)
        e.suspended_at, e.suspend_reason = timezone.now(), reason
        e.save()
        _end_sessions(u, request.user)
        audit(request.user, "users.suspend", u, f"إيقاف الحساب — السبب: {reason}")
        messages.success(request, f"أُوقف حساب {u.profile.full_name} وأُنهيت جلساته.")
    elif op == "activate":
        e.suspended_at, e.suspend_reason = None, ""
        e.save()
        u.is_active = True
        u.save(update_fields=["is_active"])
        audit(request.user, "users.activate", u, f"إعادة تفعيل الحساب {('— ' + reason) if reason else ''}")
        messages.success(request, f"أُعيد تفعيل حساب {u.profile.full_name}.")
    elif op == "reset":
        temp = _temp_password()
        u.set_password(temp)
        u.save()
        e.must_change_password = True
        e.save()
        _end_sessions(u, request.user)
        audit(request.user, "users.password_reset", u, f"إعادة تعيين كلمة المرور — السبب: {reason}")
        request.session["temp_pw"] = {"user": u.pk, "pw": temp}
        if u == request.user:
            update_session_auth_hash(request, u)
    elif op == "end_sessions":
        n = _end_sessions(u, request.user)
        audit(request.user, "users.end_sessions", u, f"إنهاء {n} جلسة")
        messages.success(request, f"أُنهيت {n} جلسة.")
    elif op == "grant":
        form = GrantForm(request.POST, prefix="g")
        if form.is_valid():
            ur = form.save(commit=False)
            ur.user, ur.granted_by = u, request.user
            ur.save()
            form.save_m2m()
            audit(request.user, "users.grant", u, f"إسناد {ur.role.name} بنطاق «{ur.get_scope_display()}» "
                  f"({ur.get_basis_type_display()} {ur.basis_no}) من {ur.starts} إلى {ur.ends or 'غير محدد'} — السبب: {reason}")
            messages.success(request, f"أُسند «{ur.role.name}».")
        else:
            for err in form.non_field_errors():
                messages.error(request, err)
            for f, errs in form.errors.items():
                if f != "__all__":
                    messages.error(request, f"{form.fields[f].label}: {' '.join(errs)}")
        return redirect(f"/system/users/{pk}/?tab=roles")
    elif op == "revoke":
        ur = get_object_or_404(UserRole, pk=request.POST.get("grant"), user=u)
        ur.revoked_at = timezone.now()
        ur.save()
        audit(request.user, "users.revoke", u, f"سحب {ur.role.name} — السبب: {reason}")
        messages.success(request, f"سُحب «{ur.role.name}».")
        return redirect(f"/system/users/{pk}/?tab=roles")
    elif op in ("deny", "allow"):
        key = request.POST.get("perm", "")
        denied = set(e.denied or [])
        (denied.add if op == "deny" else denied.discard)(key)
        e.denied = sorted(denied)
        e.save()
        m, _, a = key.partition(".")
        audit(request.user, f"users.{op}", u, f"{'منع' if op == 'deny' else 'رفع المنع عن'} «{catalog.ACTION_NAMES.get(a, a)}» في "
              f"{catalog.MODULE_NAMES.get(m, m)} — السبب: {reason}")
        messages.success(request, "حُفظ.")
        return redirect(f"/system/users/{pk}/?tab=effective")
    return redirect("control:user", pk=pk)


def _end_sessions(u, by):
    n = 0
    for s in UserSession.objects.filter(user=u, ended_at=None):
        Session.objects.filter(session_key=s.session_key).delete()
        s.ended_at, s.ended_by = timezone.now(), by
        s.save()
        n += 1
    return n


def photo(request, pk):
    if not request.user.is_authenticated:
        raise Http404
    e = get_object_or_404(Employee, user_id=pk)
    if not e.photo:
        raise Http404
    return HttpResponse(bytes(e.photo), content_type=e.photo_mime or "image/jpeg")


@need("users")
def sessions(request):
    if request.method == "POST":
        if not can(request, "users", "users"):
            return forbidden(request, "users", "users")
        s = get_object_or_404(UserSession, pk=request.POST.get("session"))
        Session.objects.filter(session_key=s.session_key).delete()
        s.ended_at, s.ended_by = timezone.now(), request.user
        s.save()
        audit(request.user, "users.end_session", s.user, f"إنهاء جلسة {s.device_label} ({s.ip})")
        messages.success(request, "أُنهيت الجلسة.")
        return redirect("control:sessions")
    rows = UserSession.objects.filter(ended_at=None).select_related("user__profile")[:200]
    return render(request, "control/sessions.html", {"rows": rows})


@login_required
def password(request):
    from django.contrib.auth.password_validation import validate_password
    e = Employee.objects.filter(user=request.user).first()
    err = None
    if request.method == "POST":
        old, new, again = request.POST.get("old", ""), request.POST.get("new", ""), request.POST.get("again", "")
        if not request.user.check_password(old):
            err = "كلمة المرور الحالية غير صحيحة."
        elif len(new) < 8 or new.isdigit() or new.isalpha():
            err = "كلمة المرور الجديدة 8 أحرف على الأقل، وفيها حروف وأرقام."
        elif new != again:
            err = "كلمتا المرور الجديدتان غير متطابقتين."
        elif new == old:
            err = "اختر كلمة مرور مختلفة عن الحالية."
        else:
            request.user.set_password(new)
            request.user.save()
            update_session_auth_hash(request, request.user)
            if e:
                e.must_change_password = False
                e.save(update_fields=["must_change_password"])
            audit(request.user, "users.password_change", request.user, "غيّر الموظف كلمة مروره")
            messages.success(request, "تغيرت كلمة المرور.")
            return redirect("portal:home")
    return render(request, "control/password.html", {"err": err, "forced": bool(e and e.must_change_password)})


# ---------------- الأدوار ومصفوفة الصلاحيات ----------------

@need("roles")
def roles(request):
    if request.method == "POST":
        if not can(request, "roles", "create"):
            return forbidden(request, "roles", "create")
        src = Role.objects.filter(pk=request.POST.get("copy")).first()
        form = RoleForm(request.POST)
        if form.is_valid():
            r = form.save(commit=False)
            r.system = False
            r.copied_from = src
            r.save()
            if src:
                RolePerm.objects.bulk_create([RolePerm(role=r, module=p.module, action=p.action) for p in src.perms.all()])
            audit(request.user, "roles.create", r, f"إنشاء {'مجموعة' if r.is_group else 'دور'} {r.name}" + (f" منسوخًا من {src.name}" if src else ""))
            messages.success(request, f"أُنشئ «{r.name}». حدّد صلاحياته الآن.")
            return redirect("control:role", pk=r.pk)
        messages.error(request, "؛ ".join(f"{form.fields[k].label}: {' '.join(v)}" for k, v in form.errors.items()))
    rows = Role.objects.annotate(n_perms=Count("perms", distinct=True), n_users=Count("grants", filter=Q(grants__revoked_at=None), distinct=True))
    primary = dict(Profile.objects.values_list("role").annotate(n=Count("id")))
    return render(request, "control/roles.html", {"rows": rows, "primary": primary, "form": RoleForm()})


@need("roles")
def role(request, pk):
    r = get_object_or_404(Role, pk=pk)
    current = r.perm_set()
    if request.method == "POST":
        if not can(request, "roles", "edit"):
            return forbidden(request, "roles", "edit")
        reason = request.POST.get("reason", "").strip()
        if not reason:
            messages.error(request, "اكتب سبب التعديل؛ يُحفظ في سجل التدقيق.")
            return redirect("control:role", pk=pk)
        wanted = set()
        for m, _n, _g, _s, actions in catalog.MODULES:
            for a in actions:
                if request.POST.get(f"p_{m}_{a}"):
                    wanted.add((m, a))
        # لا تُمنح صلاحية الضبطية عبر دور يُسند لموظفين بلا قرار ضبطية
        holders = UserRole.objects.filter(role=r, revoked_at=None)
        blocked = []
        for m, a in sorted(wanted - current):
            for ur in holders:
                ok, why = catalog.basis_ok(m, a, ur.basis_type)
                if not ok:
                    blocked.append(f"{why} — الموظف {_name(ur.user)} مسند إليه هذا الدور بـ«{ur.get_basis_type_display()}»")
        if blocked:
            for b in sorted(set(blocked))[:6]:
                messages.error(request, b)
            messages.error(request, "لم يُحفظ شيء. أسند الدور بقرار مناسب أولًا، أو أنشئ دورًا مستقلًا لهذه الصلاحية.")
            return redirect("control:role", pk=pk)
        added, removed = wanted - current, current - wanted
        RolePerm.objects.filter(role=r, module__in=[m for m, _ in removed]).filter(
            Q(*[Q(module=m, action=a) for m, a in removed], _connector=Q.OR) if removed else Q(pk__in=[])).delete()
        RolePerm.objects.bulk_create([RolePerm(role=r, module=m, action=a) for m, a in added])
        r.name = request.POST.get("name", r.name).strip() or r.name
        r.description = request.POST.get("description", r.description)
        r.default_scope = request.POST.get("default_scope", r.default_scope)
        r.active = bool(request.POST.get("active")) if not r.system else True
        r.save()
        fmt = lambda s: "، ".join(f"{catalog.MODULE_NAMES[m]}/{catalog.ACTION_NAMES[a]}" for m, a in sorted(s)) or "لا شيء"
        audit(request.user, "roles.perms", r, f"الدور {r.name}: أُضيف {fmt(added)}؛ أُزيل {fmt(removed)} — السبب: {reason}")
        messages.success(request, f"حُفظت صلاحيات «{r.name}»: أُضيفت {len(added)} وأُزيلت {len(removed)}.")
        return redirect("control:role", pk=pk)
    groups = []
    for m, name, grp, _s, actions in catalog.MODULES:
        groups.append({"code": m, "name": name, "group": grp,
                       "cells": [(a, a in actions, (m, a) in current, catalog.is_sensitive(m, a), (m, a) in catalog.JUDICIAL)
                                 for a, _ in catalog.ACTIONS]})
    holders = UserRole.objects.filter(role=r, revoked_at=None).select_related("user__profile")
    primary_holders = Profile.objects.filter(role=r.code) if r.system else []
    return render(request, "control/role.html", {"r": r, "rows": groups, "actions": catalog.ACTIONS, "holders": holders,
                                                 "primary_holders": primary_holders, "scopes": catalog.SCOPES,
                                                 "can_edit": can(request, "roles", "edit"), "roles_all": Role.objects.all()})


# ---------------- التفويضات ----------------

@need("delegations")
def delegations(request):
    form = DelegationForm(request.POST or None)
    if request.method == "POST" and request.POST.get("revoke"):
        if not can(request, "delegations", "cancel"):
            return forbidden(request, "delegations", "cancel")
        d = get_object_or_404(Delegation, pk=request.POST["revoke"])
        d.revoked_at = timezone.now()
        d.save()
        audit(request.user, "delegations.revoke", d, f"إلغاء تفويض {_name(d.from_user)} ← {_name(d.to_user)}")
        messages.success(request, "أُلغي التفويض.")
        return redirect("control:delegations")
    if request.method == "POST":
        if not can(request, "delegations", "create"):
            return forbidden(request, "delegations", "create")
        if form.is_valid():
            d = form.save(commit=False)
            d.created_by = request.user
            d.modules = form.cleaned_data["modules"]
            try:
                d.full_clean()
            except Exception as ex:
                messages.error(request, "؛ ".join(getattr(ex, "messages", [str(ex)])))
                return redirect("control:delegations")
            from .perms import grants_own
            own = [g for g in grants_own(d.from_user) if g["ok"]]
            if not own:
                messages.error(request, "المفوِّض لا يملك صلاحيات سارية ليفوّضها.")
                return redirect("control:delegations")
            d.save()
            excluded = {catalog.MODULE_NAMES[m] for m, a in catalog.NOT_DELEGABLE if any(g["module"] == m and g["action"] == a for g in own)}
            audit(request.user, "delegations.create", d, f"{d.get_kind_display()}: {_name(d.from_user)} ← {_name(d.to_user)} "
                  f"من {d.starts} إلى {d.ends} (قرار {d.decision_no})")
            msg = f"سُجّل {d.get_kind_display()}، وينتهي تلقائيًا في {d.ends}."
            if excluded:
                msg += " لا تنتقل بالتفويض صلاحيات الضبطية القضائية وإدارة المستخدمين: " + "، ".join(sorted(excluded)) + "."
            messages.success(request, msg)
            return redirect("control:delegations")
    rows = Delegation.objects.select_related("from_user__profile", "to_user__profile", "created_by__profile")
    return render(request, "control/delegations.html", {"form": form, "rows": rows, "mod_names": catalog.MODULE_NAMES})


# ---------------- البيانات المرجعية ----------------

@need("refdata")
def refdata(request):
    counts = dict(RefItem.objects.values_list("category").annotate(n=Count("id")))
    cats = [(c, n, counts.get(c, 0)) for c, n in catalog.REF_CATEGORIES]
    extra = [("governorates", "المحافظات", Governorate.objects.count(), "control:governorates"),
             ("branches", "الفروع والمكاتب والمنافذ", Branch.objects.count(), "control:branches"),
             ("departments", "الإدارات والأقسام", Department.objects.count(), "control:departments")]
    return render(request, "control/refdata.html", {"cats": cats, "extra": extra})


@need("refdata")
def refcat(request, cat):
    if cat not in catalog.REF_NAMES:
        raise Http404
    edit = RefItem.objects.filter(pk=request.GET.get("edit"), category=cat).first()
    form = RefForm(request.POST or None, instance=edit)
    form.fields["parent"].queryset = RefItem.objects.filter(category=cat)
    if request.GET.get("export") == "csv":
        if not can(request, "refdata", "export"):
            return forbidden(request, "refdata", "export")
        out = io.StringIO()
        w = csv.writer(out)
        w.writerow(["code", "name", "name_en", "order", "active"])
        for r in RefItem.objects.filter(category=cat):
            w.writerow([r.code, r.name, r.name_en, r.order, int(r.active)])
        resp = HttpResponse("﻿" + out.getvalue(), content_type="text/csv; charset=utf-8")
        resp["Content-Disposition"] = f'attachment; filename="{cat}.csv"'
        return resp
    if request.method == "POST":
        op = request.POST.get("op")
        if op == "import":
            if not can(request, "refdata", "import"):
                return forbidden(request, "refdata", "import")
            from apps.docs.engine import read_table
            f = request.FILES.get("file")
            try:
                rows = read_table(f.read(), f.name) if f else []
            except Exception:
                rows = []
                messages.error(request, "تعذرت قراءة الملف. ارفع ملف Excel أو CSV فيه الأعمدة: code, name.")
            head = [h.lower() for h in rows[0]] if rows else []
            n = 0
            if "code" in head and "name" in head:
                ci, ni = head.index("code"), head.index("name")
                ei = head.index("name_en") if "name_en" in head else None
                for row in rows[1:]:
                    if len(row) > max(ci, ni) and row[ci] and row[ni]:
                        RefItem.objects.update_or_create(category=cat, code=row[ci], defaults={
                            "name": row[ni], "name_en": row[ei] if ei is not None and len(row) > ei else ""})
                        n += 1
                audit(request.user, "refdata.import", RefItem(category=cat), f"استيراد {n} بندًا إلى {catalog.REF_NAMES[cat]}")
                messages.success(request, f"استُورد {n} بندًا.")
            elif rows:
                messages.error(request, "الصف الأول يجب أن يحتوي الأعمدة code و name.")
            return redirect("control:refcat", cat=cat)
        if op == "delete":
            if not can(request, "refdata", "edit"):
                return forbidden(request, "refdata", "edit")
            item = get_object_or_404(RefItem, pk=request.POST.get("item"), category=cat)
            try:
                item.delete()
                audit(request.user, "refdata.delete", item, f"حذف {item.name} من {catalog.REF_NAMES[cat]}")
                messages.success(request, "حُذف البند.")
            except ProtectedError:
                messages.error(request, f"«{item.name}» مستخدم في معاملات أو بيانات سابقة فلا يُحذف. يمكن تعطيله بدل حذفه.")
            return redirect("control:refcat", cat=cat)
        if not can(request, "refdata", "edit" if edit else "create"):
            return forbidden(request, "refdata", "edit" if edit else "create")
        if form.is_valid():
            item = form.save(commit=False)
            item.category = cat
            item.save()
            audit(request.user, "refdata.save", item, f"{'تعديل' if edit else 'إضافة'} {item.name} في {catalog.REF_NAMES[cat]}"
                  + ("" if item.active else " (معطل)"))
            messages.success(request, "حُفظ.")
            return redirect("control:refcat", cat=cat)
    return render(request, "control/refcat.html", {"cat": cat, "cat_name": catalog.REF_NAMES[cat], "form": form, "edit": edit,
                                                   "rows": RefItem.objects.filter(category=cat).select_related("parent", "governorate")})


@need("refdata")
def governorates(request):
    if request.method == "POST":
        if not can(request, "refdata", "create"):
            return forbidden(request, "refdata", "create")
        name = request.POST.get("name", "").strip()
        if name:
            g, made = Governorate.objects.get_or_create(name=name)
            if made:
                audit(request.user, "refdata.save", g, f"إضافة محافظة {name}")
            messages.success(request, "حُفظت المحافظة." if made else "المحافظة موجودة من قبل.")
        return redirect("control:governorates")
    rows = Governorate.objects.annotate(n=Count("establishment"))
    return render(request, "control/governorates.html", {"rows": rows})


# ---------------- تسلسل الأرقام ----------------

@need("sequences")
def sequences(request):
    edit = Sequence.objects.filter(pk=request.GET.get("edit")).first()
    form = SequenceForm(request.POST or None, instance=edit)
    if request.method == "POST" and edit:
        if not can(request, "sequences", "edit"):
            return forbidden(request, "sequences", "edit")
        before = _snapshot(edit, ["prefix", "pattern", "digits", "start", "reset", "per_branch"])
        if form.is_valid():
            s = form.save()
            log_change(request.user, "settings.sequence", s, before, _snapshot(s, ["prefix", "pattern", "digits", "start", "reset", "per_branch"]))
            messages.success(request, f"حُفظ تسلسل {s.name}. الرقم التالي: {s.preview()}")
            return redirect("control:sequences")
    rows = [(s, s.preview(), s.issued.count(), s.issued.exclude(cancelled_at=None).count()) for s in Sequence.objects.all()]
    return render(request, "control/sequences.html", {"rows": rows, "form": form if edit else None, "edit": edit})


# ---------------- النسخ الاحتياطي ----------------

def _db_path():
    db = settings.DATABASES["default"]
    return Path(db["NAME"]) if "sqlite" in db["ENGINE"] else None


def make_backup(by=None):
    src = _db_path()
    if not src:
        return Backup.objects.create(name="—", ok=False, by=by, note="قاعدة PostgreSQL: النسخ الاحتياطي من الخادم (pg_dump).")
    folder = src.parent / "backups"
    folder.mkdir(exist_ok=True)
    name = f"nmdp-{timezone.localtime():%Y%m%d-%H%M%S}.sqlite3"
    try:
        with sqlite3.connect(str(src)) as a, sqlite3.connect(str(folder / name)) as b:
            a.backup(b)
        keep = GeneralSettings.get()["backup_keep"]
        files = sorted(folder.glob("nmdp-*.sqlite3"))
        for old in files[:-keep] if keep else []:
            old.unlink()
        return Backup.objects.create(name=name, size=(folder / name).stat().st_size, by=by)
    except Exception as ex:
        return Backup.objects.create(name=name, ok=False, by=by, note=str(ex)[:250])


@need("settings")
def backups(request):
    if request.method == "POST":
        if not can(request, "settings", "settings"):
            return forbidden(request, "settings", "settings")
        b = make_backup(request.user)
        audit(request.user, "settings.backup", b, f"نسخة احتياطية {b.name} {'ناجحة' if b.ok else 'فشلت: ' + b.note}")
        (messages.success if b.ok else messages.error)(request, f"تمت النسخة الاحتياطية ({b.size // 1024} ك.ب)." if b.ok else b.note)
        return redirect("control:backups")
    return render(request, "control/backups.html", {"rows": Backup.objects.select_related("by__profile")[:30],
                                                    "folder": (_db_path().parent / "backups") if _db_path() else None})


# ---------------- معالج التشغيل الأول ----------------

SETUP_STEPS = ["اسم الهيئة", "اسم الوزارة", "العنوان ووسائل الاتصال", "الشعارات", "اللغة", "العملة", "المنطقة الزمنية",
               "الفروع", "الإدارات", "حساب المسؤول الأول", "الأدوار والصلاحيات", "القوالب الرسمية", "تسلسل المستندات",
               "النسخ الاحتياطي", "وضع التشغيل"]


@need("settings", "settings")
def setup(request):
    a = AuthorityProfile.current()
    g = GeneralSettings.get()
    if request.method == "POST":
        step = request.POST.get("step")
        if step == "identity":
            fields = ["name", "short_name", "name_en", "ministry", "republic", "address", "governorate", "phones", "email", "website"]
            before = _snapshot(a, fields)
            new = AuthorityProfile.objects.get(pk=a.pk)
            new.pk = None
            for f in fields:
                setattr(new, f, request.POST.get(f, getattr(a, f)).strip())
            new.version, new.saved_by, new.saved_at, new.note = a.version + 1, request.user, timezone.now(), "معالج التشغيل الأول"
            new.save()
            log_change(request.user, "settings.authority", new, before, _snapshot(new, fields), "معالج التشغيل الأول")
        elif step == "general":
            vals = {k: request.POST.get(k, g[k]) for k in ("language", "currency", "timezone", "mode")}
            before = GeneralSettings.put(vals)
            log_change(request.user, "settings.general", GeneralSettings.objects.first(), {k: before.get(k, g[k]) for k in vals}, vals, "معالج التشغيل الأول")
        elif step == "done":
            GeneralSettings.put({"setup_done": True})
            audit(request.user, "settings.setup", GeneralSettings.objects.first(), "اكتمل معالج التشغيل الأول")
            messages.success(request, "اكتمل الإعداد الأولي. يمكنك العودة لأي إعداد من «الإعدادات وإدارة النظام».")
            return redirect("control:admin_home")
        messages.success(request, "حُفظ.")
        return redirect(request.path + "#" + (request.POST.get("next") or ""))
    from apps.docs.models import DocTemplate
    status = {
        "اسم الهيئة": bool(a.name), "اسم الوزارة": bool(a.ministry), "العنوان ووسائل الاتصال": bool(a.address and a.phones),
        "الشعارات": Logo.objects.filter(kind="authority").exists(), "اللغة": True, "العملة": True, "المنطقة الزمنية": True,
        "الفروع": Branch.objects.filter(active=True).exists(), "الإدارات": Department.objects.filter(active=True).exists(),
        "حساب المسؤول الأول": User.objects.filter(is_superuser=True, is_active=True).exists(),
        "الأدوار والصلاحيات": Role.objects.filter(active=True).exists(),
        "القوالب الرسمية": DocTemplate.objects.filter(status="approved").exists(),
        "تسلسل المستندات": Sequence.objects.exists(), "النسخ الاحتياطي": Backup.objects.filter(ok=True).exists(),
        "وضع التشغيل": True,
    }
    return render(request, "control/setup.html", {"a": a, "g": g, "steps": [(i + 1, s, status[s]) for i, s in enumerate(SETUP_STEPS)]})
