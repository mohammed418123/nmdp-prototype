"""يطبّق على كل طلب: إيقاف الحساب وانتهاؤه، إنهاء الجلسات من الإدارة، تغيير كلمة المرور الإلزامي،
ومنع فتح أي شاشة لا يملك الموظف صلاحية عرض وحدتها (حتى بكتابة الرابط مباشرة)."""

import traceback

from django.contrib import messages
from django.contrib.auth import logout
from django.http import HttpResponseForbidden
from django.shortcuts import redirect
from django.template.loader import render_to_string
from django.utils import timezone

from . import catalog
from .perms import has_perm

FREE = {"logout", "login", "password", "app_status", "app_action", "public", "report", "verify_cert", "certificate",
        "permit_verify", "home", "doc_verify", "logo"}


def forbidden(request, module, action="view", why=""):
    text = why or (f"صلاحية «{catalog.ACTION_NAMES.get(action, action)}» في {catalog.MODULE_NAMES.get(module, module)} "
                   "ليست من صلاحياتك. يمكن لمسؤول النظام منحك إياها من «المستخدمون».")
    html = render_to_string("control/forbidden.html", {"text": text}, request=request)
    return HttpResponseForbidden(html)


class AccessMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        u = request.user
        if u.is_authenticated:
            from .models import UserSession
            emp = getattr(u, "employee", None) if _has_emp(u) else None
            key = request.session.session_key
            sess = UserSession.objects.filter(session_key=key).order_by("-started_at").first() if key else None
            reason = None
            if emp and emp.suspended_at:
                reason = "حسابك موقوف. راجع مسؤول النظام."
            elif emp and emp.expired:
                reason = "انتهت مدة صلاحية حسابك. راجع مسؤول النظام."
            elif sess and sess.ended_at:
                reason = "أُنهيت جلستك من الإدارة. سجّل الدخول من جديد."
            if reason:
                logout(request)
                messages.error(request, reason)
                return redirect("portal:login")
            if sess and (timezone.now() - sess.last_seen).total_seconds() > 60:
                UserSession.objects.filter(pk=sess.pk).update(last_seen=timezone.now())
            if emp and emp.must_change_password:
                rm = getattr(request, "resolver_match", None)
                path = request.path
                if not (path.startswith("/static") or "/password/" in path or "/logout" in path or "/app/" in path):
                    return redirect("control:password")
        return self.get_response(request)

    def process_view(self, request, view_func, args, kwargs):
        rm = request.resolver_match
        name = rm.url_name if rm else None
        if not name or name in FREE or not request.user.is_authenticated:
            return None
        if rm.namespace not in ("portal", "control", "docs"):
            return None  # شاشات النقل والفروع لها صلاحياتها الخاصة (صلاحيات الوحدات)
        module = catalog.SCREEN_MODULE.get(name)
        if module is None:
            return None
        p = getattr(request.user, "profile", None)
        if p is not None and p.is_facility_role:
            return None  # شاشات المنشآت تحميها facility_only
        if not has_perm(request.user, module, "view"):
            return forbidden(request, module)
        return None

    def process_exception(self, request, exc):
        try:
            from .models import ErrorLog
            ErrorLog.objects.create(path=request.path[:250], error="".join(traceback.format_exception(exc))[-4000:],
                                    user=request.user if request.user.is_authenticated else None)
        except Exception:
            pass
        return None


def _has_emp(u):
    try:
        u.employee
        return True
    except Exception:
        return False
