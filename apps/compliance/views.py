"""شاشات الامتثال للوائح: جدول الجزاءات، الضبط والإتلاف، الشكاوى، دورات التسجيل، والبيان الدوري."""

from datetime import timedelta

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from apps.core.models import Establishment, Governorate, Violation
from apps.portal.views import facility_only, rule_guard, scoped, staff_only
from apps.registry.models import Product
from apps.supply.models import Batch, InspectionVisit

from . import services as comp
from .models import Complaint, Destruction, DistributorAppointment, PenaltyRule, Seizure


def _role(request):
    return getattr(getattr(request.user, "profile", None), "role", None)


@staff_only()
def penalties(request):
    if request.method == "POST":
        v = get_object_or_404(scoped(request.user, Violation.objects.all()), pk=request.POST.get("violation"))
        fixed = request.POST.get("action") == "fixed"
        rule_guard(request, comp.follow_up, v, request.user, fixed,
                   ok="أُغلقت المخالفة دون غرامة." if fixed else "صدرت الغرامة بعد انتهاء المهلة.")
        return redirect("portal:penalties")
    rules = PenaltyRule.objects.all()
    return render(request, "portal/penalties.html", {
        "groups": [(label, rules.filter(regulation=code)) for code, label in PenaltyRule._meta.get_field("regulation").choices],
        "pending": scoped(request.user, Violation.objects.filter(is_open=True).exclude(fix_by=None)).select_related("establishment", "rule"),
        "unconfirmed": rules.filter(amount_confirmed=False).count(), "today": timezone.localdate()})


@staff_only()
def seizures(request):
    return render(request, "portal/seizures.html", {
        "seizures": scoped(request.user, Seizure.objects.select_related("establishment", "rule").prefetch_related("lines__batch__product")),
        "destructions": scoped(request.user, Destruction.objects.select_related("establishment", "seizure"))})


@staff_only()
def seizure(request, pk):
    s = get_object_or_404(scoped(request.user, Seizure.objects.all()), pk=pk)
    if request.method == "POST":
        a, f = request.POST.get("action"), request.POST
        if a == "settle":
            rule_guard(request, comp.settle_seizure, s, request.user, ok="حُسم المحضر حسب نتيجة المختبر.")
        elif a == "reanalysis":
            rule_guard(request, comp.request_reanalysis, s, request.user, f.get("by", ""), f.get("lab", ""),
                       ok="سُجل طلب إعادة التحليل، والتكلفة على الطالب.")
        elif a == "reanalysis_result":
            rule_guard(request, comp.reanalysis_result, s, request.user, f.get("conforming") == "1", ok="سُجلت نتيجة إعادة التحليل.")
        return redirect("portal:seizure", s.pk)
    lines = [{"l": l, "res": getattr(l.sample, "result", None)} for l in s.lines.select_related("batch__product", "sample")]
    return render(request, "portal/seizure.html", {"s": s, "lines": lines, "state": comp.lab_state(s),
                                                    "d": getattr(s, "destruction", None)})


@staff_only()
def destruction(request, pk):
    d = get_object_or_404(scoped(request.user, Destruction.objects.all()), pk=pk)
    if request.method == "POST":
        f = request.POST
        rule_guard(request, comp.execute_destruction, d, request.user, f.get("prosecution", ""), f.get("env", ""),
                   f.get("trade", ""), f.get("trader") == "1", int(f.get("cost") or 0), ok="نُفذ الإتلاف وسُجل في سجل التتبع.")
        return redirect("portal:destruction", d.pk)
    batches = Batch.objects.in_bulk([x["batch_id"] for x in d.lines])
    return render(request, "portal/destruction.html", {"d": d, "rows": [(batches[x["batch_id"]], x["quantity"]) for x in d.lines]})


@staff_only()
def complaints(request):
    if request.method == "POST":
        a, f = request.POST.get("action"), request.POST
        if a == "new":
            est = Establishment.objects.filter(pk=f.get("est")).first() if f.get("est") else None
            vio = Violation.objects.filter(pk=f.get("violation")).first() if f.get("violation") else None
            rule_guard(request, comp.receive_complaint, request.user, f.get("kind"), f.get("name", ""), f.get("phone", ""),
                       f.get("address", ""), f.get("subject", ""), f.get("details", ""), est, vio, ok="استُلمت وأُحيلت للإدارة المختصة.")
        else:
            c = get_object_or_404(_complaints(request.user), pk=f.get("complaint"))
            if a == "refer":
                rule_guard(request, comp.refer_complaint, c, request.user, f.get("note", ""), ok="رُفعت لرئيس الهيئة.")
            elif a in ("accept", "reject"):
                rule_guard(request, comp.decide_complaint, c, request.user, a == "accept", f.get("reason", ""), ok="صدر القرار.")
        return redirect("portal:complaints")
    return render(request, "portal/complaints.html", {
        "items": _complaints(request.user).select_related("establishment", "violation", "decided_by__profile"),
        "ests": scoped(request.user, Establishment.objects.all(), "governorate"),
        "violations": scoped(request.user, Violation.objects.select_related("establishment")).order_by("-created_at")[:50],
        "kinds": Complaint.Kind.choices, "days": settings.NMDP["COMPLAINT_DECISION_DAYS"]})


@staff_only()
def renewals(request):
    if request.method == "POST":
        p = get_object_or_404(Product, pk=request.POST.get("product"))
        rule_guard(request, comp.cancel_registration, p, request.user, request.POST.get("reason", ""), ok=f"أُلغي تسجيل {p}.")
        return redirect("portal:renewals")
    rows = comp.registry_review()
    return render(request, "portal/renewals.html", {"rows": rows, "cfg": settings.NMDP})


def _period(request):
    today = timezone.localdate()
    try:
        start = timezone.datetime.strptime(request.GET.get("from", ""), "%Y-%m-%d").date()
    except ValueError:
        start = today - timedelta(days=90)
    try:
        end = timezone.datetime.strptime(request.GET.get("to", ""), "%Y-%m-%d").date()
    except ValueError:
        end = today
    return start, end


@staff_only()
def statement(request, pk):
    e = get_object_or_404(Establishment, pk=pk)
    start, end = _period(request)
    rows, missing = comp.periodic_statement(e, start, end)
    return render(request, "portal/statement.html", {"e": e, "rows": rows, "missing": missing, "start": start, "end": end})


@facility_only
def facility_statement(request):
    e = request.est
    if request.method == "POST":
        b = Batch.objects.filter(number__iexact=request.POST.get("batch", "").strip()).first()
        if not b:
            messages.error(request, "رقم التشغيلة غير موجود في السجل.")
        else:
            rule_guard(request, comp.request_destruction, e, request.user, [(b, request.POST.get("qty") or 0)],
                       ok="أُرسل طلب الإتلاف للهيئة، ويُنفذ بحضور اللجنة.")
        return redirect("portal:facility_statement")
    start, end = _period(request)
    rows, missing = comp.periodic_statement(e, start, end)
    return render(request, "portal/statement.html", {"e": e, "rows": rows, "missing": missing, "start": start, "end": end,
                                                     "facility": True, "destructions": e.destructions.all()[:10]})


@staff_only()
def appoint(request, pk):
    e = get_object_or_404(Establishment, pk=pk)
    if request.method == "POST":
        dist = get_object_or_404(Establishment, pk=request.POST.get("distributor"))
        gov = get_object_or_404(Governorate, pk=request.POST.get("gov"))
        rule_guard(request, comp.appoint_distributor, request.user, e, dist, gov, ok=f"عُيّن {dist.name} موزعًا في {gov}.")
    return redirect("portal:establishment", e.pk)


@login_required
def seize(request, pk):
    """شاشة المفتش على الجوال لتحرير محضر ضبط أثناء الزيارة."""
    if _role(request) != "inspector":
        return HttpResponseForbidden("هذه الشاشة للمفتشين.")
    v = get_object_or_404(InspectionVisit, pk=pk, inspector=request.user)
    if request.method == "POST":
        f = request.POST
        b = Batch.objects.filter(number__iexact=f.get("batch", "").strip()).first()
        if not b:
            messages.error(request, "رقم التشغيلة غير موجود في السجل.")
            return redirect("portal:seize", v.pk)
        rule = PenaltyRule.objects.filter(pk=f.get("rule")).first() if f.get("rule") else None
        s = rule_guard(request, comp.open_seizure, request.user, v.establishment, [(b, f.get("qty") or 0)], f.get("reason", ""),
                       rule, int(f.get("closure") or 0), f.get("signed") == "1", f.get("refusal", ""),
                       visit=v, ok="حُرر محضر الضبط وسُحبت العينة للمختبر.")
        if s:
            return redirect("portal:visit", v.pk)
        return redirect("portal:seize", v.pk)
    return render(request, "portal/seize.html", {"v": v, "rules": PenaltyRule.objects.all(),
                                                 "max_closure": settings.NMDP["MAX_CLOSURE_DAYS"]})


def _complaints(user):
    """شكاوى منشآت محافظات الفرع، والشكاوى العامة التي لا تخص منشأة تبقى للجميع."""
    from django.db.models import Q
    from apps.controls.network import areas_for
    areas = areas_for(user)
    qs = Complaint.objects.all()
    return qs if areas is None else qs.filter(Q(establishment__isnull=True) | Q(establishment__governorate__in=areas))
