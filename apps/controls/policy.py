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
    "registry": ("السجل والمنشآت", "registry product establishment renewals appoint"),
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
    "branches": ("إدارة الفروع والمراسلات", "branch_operations network network_board escalations escalation circulars circular"),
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


class ApiPolicy(BasePermission):
    def has_permission(self, request, view):
        return not denied(
            request.user,
            request.resolver_match.url_name.removeprefix("api_"),
            request.method,
        )
