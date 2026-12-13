from django.http import HttpResponseForbidden
from django.utils.deprecation import MiddlewareMixin
from rest_framework.permissions import BasePermission
from .models import Access

AREAS = {
    "applications": (
        "المعاملات واللجان",
        "inbox staff_app committee committee_add facility_apply facility_app applications",
    ),
    "stock": (
        "الحركة والتتبع والسحب",
        "facility_movement movements batch recalls recall recall_ack facility_ack",
    ),
    "prices": ("الأسعار", "pricing"),
    "port": ("المنافذ والشحن", "port shipment shipment_new"),
    "lab": ("المختبر", "lab sample"),
    "registry": ("السجل والمنشآت", "registry product establishment renewals appoint companies company factory factory_edit reference_directory reference_sync"),
    "inspect": (
        "التفتيش والضبط",
        "inspector visit seize seizure seizures destruction penalties",
    ),
    "complaints": ("الشكاوى", "complaints"),
    "reports": (
        "التقارير والتدقيق",
        "reports dashboard audit statement facility_statement",
    ),
    "transport": ("النقل", "transport new_permit edit_permit permit permit_file"),
    "branches": ("إدارة الفروع والمراسلات", "branch_operations network network_board permissions unit escalations escalation circulars circular"),
}
INDEX = {name: k for k, (_, names) in AREAS.items() for name in names.split()}


def limits(user):
    if not user.is_authenticated:
        return {}
    profile = getattr(user, "access", None)
    return profile.limits if profile else {}


def denied(user, name, method):
    mode = limits(user).get(INDEX.get(name))
    return (
        mode == "off"
        or mode == "read"
        and (method not in ("GET", "HEAD", "OPTIONS") or name == "permit_file")
    )


class PortalPolicy(MiddlewareMixin):
    def process_view(self, request, view, args, kwargs):
        rm = request.resolver_match
        if rm.namespace in ("portal", "") and denied(
            request.user, rm.url_name, request.method
        ):
            return HttpResponseForbidden("هذه العملية مقيّدة ضمن صلاحيات الحساب.")
        if rm.namespace in ("portal", "") and center_only(request.user, rm.url_name):
            return HttpResponseForbidden("هذه الشاشة من صلاحيات المركز الرئيسي. ارفع ما تحتاجه من شاشة التصعيد للمركز.")


def center_only(user, name):
    from .network import CENTER_ONLY, restricted
    return name in CENTER_ONLY and restricted(user)


class ApiPolicy(BasePermission):
    def has_permission(self, request, view):
        return not denied(
            request.user,
            request.resolver_match.url_name.removeprefix("api_"),
            request.method,
        )


class FreshPages(MiddlewareMixin):
    """صفحات الموظفين لا تُحفظ في ذاكرة المتصفح؛ الرجوع يعرض الحالة الحالية (مثل فرع أُوقف للتو)."""

    def process_response(self, request, response):
        user = getattr(request, "user", None)
        if (user is not None and user.is_authenticated and "Cache-Control" not in response
                and response.get("Content-Type", "").startswith("text/html")):
            response["Cache-Control"] = "no-store"
        return response
