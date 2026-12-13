"""البوابات الأربع: العامة، المنشآت، موظفي الهيئة، والمفتش (شاشة بعرض الجوال)."""

from datetime import timedelta
from functools import wraps

import qrcode
import qrcode.image.svg
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import views as auth_views
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.db.models import Count, Q, Sum
from django.http import HttpResponse, HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.safestring import mark_safe
from django.views.decorators.http import require_POST

from apps.compliance import services as comp
from apps.compliance.models import PenaltyRule
from apps.core.models import AuditLog, Establishment, Fine, Governorate, Profile
from apps.core.rules import RuleViolation
from apps.registry.models import ActiveSubstance, ManufacturingSite, PricingFormula, Product
from apps.supply import services as sup
from apps.supply.models import (Alert, Batch, ImportPermit, InspectionVisit, LabResult, Movement, Recall, RecallNotice,
                                Report, Sample, Shipment)
from apps.workflow import services as wf
from apps.workflow.models import (FINAL_STATUSES, Application, Certificate, CommitteeSession, Decision, FeeSchedule,
                                  Service, Status)


# ---------- أدوات ----------

def rule_guard(request, fn, *args, ok=None, **kw):
    try:
        res = fn(*args, **kw)
        if ok:
            messages.success(request, ok)
        return res
    except RuleViolation as e:
        messages.error(request, f"{e.message} ({e.code})")
    return None


def staff_only(*roles):
    def deco(view):
        @wraps(view)
        @login_required
        def inner(request, *a, **kw):
            p = getattr(request.user, "profile", None)
            if not p or not p.is_staff_role or (roles and p.role not in roles and p.role not in ("admin", "auditor")
                                                and not _granted(request)):
                return HttpResponseForbidden("هذه الصفحة ليست ضمن صلاحيات دورك.")
            return view(request, *a, **kw)
        return inner
    return deco


def _granted(request):
    """دور إضافي أو تفويض ساري يمنح عرض وحدة هذه الشاشة (من «الأدوار والصلاحيات»)."""
    from apps.control.catalog import SCREEN_MODULE
    from apps.control.perms import has_perm
    rm = getattr(request, "resolver_match", None)
    module = SCREEN_MODULE.get(rm.url_name) if rm else None
    return bool(module) and has_perm(request.user, module, "view")


def scoped(user, qs, field="establishment__governorate"):
    """موظف الفرع يرى بيانات محافظات وحداته فقط؛ المركز يرى الجميع."""
    from apps.controls.network import areas_for
    areas = areas_for(user)
    return qs if areas is None else qs.filter(**{field + "__in": areas})


def facility_only(view):
    @wraps(view)
    @login_required
    def inner(request, *a, **kw):
        p = getattr(request.user, "profile", None)
        if not p or not p.is_facility_role:
            return HttpResponseForbidden("هذه الصفحة لمستخدمي المنشآت.")
        request.est = p.establishment
        return view(request, *a, **kw)
    return inner


def qr_svg(text):
    img = qrcode.make(text, image_factory=qrcode.image.svg.SvgPathImage, box_size=8, border=1)
    return mark_safe(img.to_string(encoding="unicode"))


# ---------- البوابة العامة ----------

def public(request):
    if (request.method == "GET" and not request.GET and settings.APP_BUILD
            and request.user.is_authenticated and request.session.get("remember_device")
            and getattr(request.user, "profile", None)):
        return redirect("portal:home")
    q = request.GET.get("q", "").strip()
    result = sup.verify(query=q) if q else None
    recalls = Recall.objects.select_related("batch__product").all()[:6]
    return render(request, "portal/public.html", {"q": q, "r": result, "recalls": recalls,
                                                  "examples": ["سيتافين", "B2405", "B2409", "A1101", "سالبوتين", "اموكسال", "6291234500032", "بروفين"]})


def report(request):
    if request.method == "POST":
        f = request.POST
        photo = request.FILES.get("photo")
        r = sup.create_report(f.get("kind", "adverse"), f.get("product", ""), f.get("description", ""), f.get("batch", ""),
                              f.get("outcome", ""), f.get("reporter", "مواطن"), f.get("governorate", ""), photo.name if photo else "")
        messages.success(request, f"استلمنا بلاغك برقم {r.number}، ووصل لمقيّمي الهيئة." +
                         (" صُنّف خطيرًا فوصل للمقيّم فورًا." if r.severity == "serious" else ""))
    return redirect(reverse("portal:public") + "?public=1#report")


def verify_certificate(request, code):
    cert = Certificate.objects.filter(code=code.upper()).select_related("product", "establishment").first()
    return render(request, "portal/verify_cert.html", {"cert": cert, "code": code})


def certificate(request, code):
    cert = get_object_or_404(Certificate, code=code.upper())
    url = request.build_absolute_uri(reverse("portal:verify_cert", args=[cert.code]))
    return render(request, "portal/certificate.html", {"cert": cert, "qr": qr_svg(url), "url": url})


# ---------- الدخول ----------

class Login(auth_views.LoginView):
    template_name = "portal/login.html"
    redirect_authenticated_user = True

    def form_valid(self, form):
        response = super().form_valid(form)
        remember = self.request.POST.get("remember") == "1"
        self.request.session["remember_device"] = remember
        self.request.session.set_expiry(30 * 86400 if remember else 0)
        return response

    def get_context_data(self, **kw):
        ctx = super().get_context_data(**kw)
        ctx["remember"] = (self.request.POST.get("remember") == "1"
                           if self.request.method == "POST" else bool(settings.APP_BUILD))
        if settings.APP_BUILD or settings.DEBUG:
            ctx["accounts"] = Profile.objects.filter(user__is_active=True).select_related("user", "establishment").order_by("id")
        return ctx


@login_required
def home(request):
    """الصفحة الأولى بعد الدخول: المنشأة والمفتش لكل منهما لوحته، وموظف الهيئة يرى ما ينتظره واختصارات شاشاته."""
    p = getattr(request.user, "profile", None)
    if p is None:
        return redirect("portal:public")
    if p.is_facility_role:
        return redirect("portal:facility")
    if p.role == "inspector":
        return redirect("portal:inspector")
    from . import executive
    if executive.is_executive(request.user):
        return executive.home(request)
    return render(request, "portal/home.html")


# ---------- بوابة المنشآت ----------

@facility_only
def facility(request):
    est = request.est
    apps = est.applications.select_related("product").all()
    notices = RecallNotice.objects.filter(establishment=est).select_related("recall__batch__product")
    fines = est.fines.filter(paid_at=None, waived_at=None)
    stock = []
    for b in Batch.objects.filter(movements__in=Movement.objects.filter(Q(to_est=est) | Q(from_est=est))).distinct().select_related("product"):
        q = dict((e.pk, n) for e, n in sup.holdings(b)).get(est.pk, 0)
        if q:
            stock.append((b, q))
    return render(request, "portal/facility.html", {
        "est": est, "apps": apps, "open": [a for a in apps if a.status not in FINAL_STATUSES and a.status != Status.DRAFT],
        "need": [a for a in apps if a.status in (Status.AWAITING_APPLICANT, Status.AWAITING_PAYMENT, Status.DRAFT)],
        "products": est.products.all(), "notices": notices, "pending_notices": notices.filter(acknowledged_at=None),
        "fines": fines, "certs": Certificate.objects.filter(establishment=est)[:8], "stock": stock,
        "alerts": Alert.objects.filter(establishment=est, resolved=False)[:5], "services": Service.choices})


@facility_only
def facility_apply(request, service):
    est = request.est
    service = Service(service)
    ctx = {"service": service, "fee": FeeSchedule.fee_for(service), "est": est,
           "products": est.products.filter(status__in=["registered", "suspended"]),
           "sites": ManufacturingSite.objects.filter(manufacturer__agent=est).select_related("manufacturer"),
           "substances": ActiveSubstance.objects.all()}
    if request.method == "POST":
        f = request.POST
        product = Product.objects.filter(pk=f.get("product"), agent=est).first() if f.get("product") else None
        if service in (Service.IMPORT, Service.PRICING) and not product:
            messages.error(request, "اختر صنفًا مسجلًا باسم منشأتك.")
            return redirect("portal:facility_apply", service.value)
        data = {}
        if service == Service.IMPORT:
            data = {"quantity": int(f.get("quantity") or 0), "port": f.get("port", "ميناء عدن"), "supplier": f.get("supplier", "")}
        elif service == Service.PRICING:
            data = {"cif_usd": float(f.get("cif_usd") or 0), "origin_price": f.get("origin_price", ""), "reference_prices": f.get("reference_prices", "")}
        elif service == Service.REG_NEW:
            data = {k: f.get(k, "") for k in ("trade_name", "strength", "form", "pack", "dispense", "route")}
            data.update({"substance_id": int(f["substance"]), "site_id": int(f["site"]), "shelf_life_months": int(f.get("shelf_life_months") or 36)})
        app = wf.create_application(request.user, est, service, product, data)
        messages.success(request, f"حُفظت المسودة {app.number}. أرفق المستندات ثم قدّم الطلب.")
        return redirect("portal:facility_app", app.pk)
    return render(request, "portal/facility_apply.html", ctx)


@facility_only
def facility_app(request, pk):
    app = get_object_or_404(Application, pk=pk, establishment=request.est)
    if request.method == "POST":
        act = request.POST.get("action")
        if act == "attach":
            att = get_object_or_404(app.attachments, pk=request.POST["att"])
            up = request.FILES.get("file")
            rule_guard(request, wf.attach, app, att, up.name if up else f"{att.name}.pdf", request.user, ok="رُفع المرفق.")
        elif act == "attach_all":
            for att in app.attachments.filter(file_name=""):
                rule_guard(request, wf.attach, app, att, f"{att.name}.pdf", request.user)
            messages.success(request, "أُرفقت كل المستندات (محاكاة).")
        elif act == "submit":
            rule_guard(request, wf.submit, app, request.user, ok="قُدِّم الطلب وصدرت فاتورته.")
        elif act == "pay" and hasattr(app, "invoice"):
            rule_guard(request, wf.confirm_payment, app, app.invoice.reference, request.user, ok="تأكد السداد (محاكاة لبوابة الدفع).")
        elif act == "answer":
            rule_guard(request, wf.answer_clarification, app, request.user, request.POST.get("answer", ""), ok="أُرسل ردك، واستؤنفت مهلة الهيئة.")
        return redirect("portal:facility_app", app.pk)
    return render(request, "portal/app_detail.html", {"app": app, "side": "facility", **_app_ctx(app)})


@facility_only
def facility_ack(request, pk):
    n = get_object_or_404(RecallNotice, pk=pk, establishment=request.est)
    if request.method == "POST":
        sup.acknowledge_recall(n, request.POST.get("qty") or n.quantity_held)
        messages.success(request, f"أكدت استلام قرار السحب {n.recall.number} وإيقاف {n.quantity_stopped:,} عبوة.")
    return redirect("portal:facility")


@facility_only
def facility_movement(request):
    est = request.est
    if request.method == "POST":
        f = request.POST
        b = Batch.objects.filter(number__iexact=f.get("batch", "").strip()).first()
        if not b:
            messages.error(request, "رقم التشغيلة غير موجود في السجل.")
        else:
            to = Establishment.objects.filter(pk=f.get("to")).first() if f.get("to") else None
            res = rule_guard(request, sup.record_movement, b, f.get("kind", "sale"), est, to, f.get("qty") or 0,
                             int(f.get("price") or 0) or None, invoice_no=f.get("invoice", "").strip())
            if res:
                messages.success(request, "سُجّلت الحركة في سجل التتبع.")
        return redirect("portal:facility_movement")
    return render(request, "portal/facility_movement.html", {
        "est": est, "targets": Establishment.objects.exclude(pk=est.pk).filter(kind__in=["pharmacy", "warehouse", "agent", "importer", "manufacturer"]),
        "moves": Movement.objects.filter(Q(from_est=est) | Q(to_est=est)).select_related("batch__product", "from_est", "to_est")[:30]})


# ---------- بوابة الموظفين ----------

DATA_LABELS = {
    "trade_name": "الاسم التجاري", "strength": "التركيز", "form": "الشكل الصيدلاني", "pack": "العبوة",
    "dispense": "فئة الصرف", "route": "مسار التسجيل", "substance_id": "المادة الفعالة", "site_id": "موقع التصنيع",
    "shelf_life_months": "مدة الصلاحية (شهر)", "quantity": "الكمية المطلوبة", "port": "منفذ الدخول", "supplier": "المورّد",
    "cif_usd": "سعر الشراء شاملًا الشحن والتأمين (دولار)", "origin_price": "السعر في بلد المنشأ",
    "reference_prices": "الأسعار في الدول المرجعية", "exceptional": "طلب استثنائي",
}


def _data_rows(app):
    """بيانات الطلب بأسماء عربية، والمعرّفات تُعرض بأسمائها."""
    rows = []
    for k, v in (app.data or {}).items():
        if k.startswith("_"):
            continue
        if k == "substance_id":
            v = ActiveSubstance.objects.filter(pk=v).first() or v
        elif k == "site_id":
            v = ManufacturingSite.objects.filter(pk=v).select_related("manufacturer").first() or v
        elif k == "dispense":
            v = dict(Product.Dispense.choices).get(v, v)
        elif isinstance(v, bool):
            v = "نعم" if v else "لا"
        rows.append((DATA_LABELS.get(k, k), v))
    return rows


def _app_ctx(app):
    names = dict(app.stages)
    reviews = list(app.reviews.select_related("reviewer__profile"))
    for r in reviews:
        r.stage_label = names.get(r.stage, r.stage)
    return {"events": app.events.select_related("user__profile"), "reviews": reviews, "data_rows": _data_rows(app),
            "clars": app.clarifications.all(), "attachments": app.attachments.all(), "decisions": app.decisions.all(),
            "certs": app.certificates.all(), "steps": _steps(app), "invoice": getattr(app, "invoice", None)}


def _steps(app):
    order = [Status.SUBMITTED, Status.AWAITING_PAYMENT, Status.COMPLETENESS, Status.UNDER_REVIEW, Status.AWAITING_DECISION]
    labels = [Status(s).label for s in order] + ["القرار"]
    cur = {Status.DRAFT: -1, Status.AWAITING_APPLICANT: order.index(Status(app.data.get("_resume", Status.UNDER_REVIEW)))}.get(app.status)
    if cur is None:
        cur = order.index(app.status) if app.status in order else len(order)
    out = []
    for i, l in enumerate(labels):
        state = "done" if i < cur else "on" if i == cur else ""
        if i == len(order) and app.is_final:
            l, state = app.get_status_display(), "bad" if app.status != Status.APPROVED else "on"
        if i == cur and app.status == Status.AWAITING_APPLICANT:
            l, state = "بانتظار رد المنشأة", "wait"
        out.append((l, state))
    return out


@staff_only()
def inbox(request):
    p = request.user.profile
    qs = scoped(request.user, Application.objects.exclude(status=Status.DRAFT).select_related(
        "establishment", "assigned_to__profile", "product"))
    queues = {
        "reception": qs.filter(status=Status.COMPLETENESS),
        "reviewer": qs.filter(status=Status.UNDER_REVIEW, assigned_to=request.user),
        "head": qs.filter(Q(status=Status.AWAITING_DECISION) | Q(status=Status.UNDER_REVIEW, assigned_to=None)),
        "dg": qs.filter(status=Status.AWAITING_DECISION),
        "finance": qs.filter(status=Status.AWAITING_PAYMENT),
    }
    mine = queues.get(p.role, qs.exclude(status__in=FINAL_STATUSES))
    mine = sorted(mine, key=lambda a: (a.due_date is None, a.due_date or timezone.localdate()))
    open_all = qs.exclude(status__in=FINAL_STATUSES)
    return render(request, "portal/inbox.html", {
        "mine": mine, "all_open": open_all.order_by("due_date"),
        "late": [a for a in open_all if a.days_left is not None and a.days_left < 0 and a.status != Status.AWAITING_APPLICANT],
        "waiting": open_all.filter(status=Status.AWAITING_APPLICANT).count(),
        "closed": qs.filter(status__in=FINAL_STATUSES).count()})


@staff_only()
def staff_app(request, pk):
    app = get_object_or_404(scoped(request.user, Application.objects.all()), pk=pk)
    u = request.user
    if request.method == "POST":
        a, f = request.POST.get("action"), request.POST
        if a == "complete":
            rev = User.objects.filter(pk=f.get("reviewer")).first()
            rule_guard(request, wf.check_completeness, app, u, rev, ok="فُحص الاكتمال.")
        elif a == "assign":
            rule_guard(request, wf.assign, app, u, User.objects.get(pk=f["reviewer"]), ok="أُسند الطلب.")
        elif a == "review":
            rule_guard(request, wf.review_stage, app, u, f.get("rec", "approve"), f.get("note", ""), ok="سُجّلت توصية المرحلة.")
        elif a == "clarify":
            rule_guard(request, wf.ask_clarification, app, u, f.get("question", ""), ok="أُرسل الاستيضاح وتوقفت المهلة.")
        elif a == "approve":
            rule_guard(request, wf.decide, app, u, True, f.get("note", ""), ok="صدر قرار الاعتماد.")
        elif a == "reject":
            rule_guard(request, wf.decide, app, u, False, f.get("note", ""), ok="صدر قرار الرفض.")
        elif a == "revoke":
            d = get_object_or_404(Decision, pk=f["decision"], application=app)
            rule_guard(request, wf.revoke, d, u, f.get("note", "قرار إلغاء"), ok="صدر قرار لاحق بإلغاء القرار.")
        return redirect("portal:staff_app", app.pk)
    ctx = {"app": app, "side": "staff", **_app_ctx(app),
           "reviewers": User.objects.filter(profile__role="reviewer").select_related("profile"),
           "committee": wf.committee_result(app) if app.service == Service.REG_NEW else None,
           "stage_label": dict(app.stages).get(app.stage, {"committee": "لجنة التسجيل", "decision": "الاعتماد"}.get(app.stage, "")),
           "reviewed_by_me": app.reviews.filter(reviewer=u).exists()}
    if app.service == Service.PRICING and app.data.get("cif_usd"):
        ctx["pricing"] = PricingFormula.current().compute(app.data["cif_usd"])
        ctx["formula"] = PricingFormula.current()
        cur = app.product.current_price if app.product else None
        ctx["current_price"] = cur
    if app.service == Service.REG_NEW:
        ctx["site"] = ManufacturingSite.objects.filter(pk=app.data.get("site_id")).first()
        ctx["substance"] = ActiveSubstance.objects.filter(pk=app.data.get("substance_id")).first()
    return render(request, "portal/app_detail.html", ctx)


@staff_only()
def committee(request):
    session = CommitteeSession.objects.filter(closed=False).first()
    if request.method == "POST" and session:
        app = get_object_or_404(Application, pk=request.POST["app"])
        rule_guard(request, wf.vote, session, app, request.user, request.POST.get("choice"), request.POST.get("declare") == "1",
                   ok="سُجّل صوتك.")
        return redirect("portal:committee")
    rows = []
    if session:
        for app in session.agenda.all():
            ok, why = wf.can_vote(app, request.user)
            rows.append({"app": app, "can": ok, "why": why, "res": wf.committee_result(app),
                         "mine": app.votes.filter(member=request.user).first(), "votes": app.votes.select_related("member__profile")})
    return render(request, "portal/committee.html", {"session": session, "rows": rows,
                                                     "pending": Application.objects.filter(status=Status.AWAITING_DECISION, service=Service.REG_NEW)})


@staff_only("head", "dg", "reviewer")
def committee_add(request, pk):
    s = CommitteeSession.objects.filter(closed=False).first() or CommitteeSession.objects.create(
        title="جلسة لجنة التسجيل", date=timezone.localdate())
    s.agenda.add(get_object_or_404(Application, pk=pk))
    messages.success(request, f"أُدرج الملف في جدول أعمال «{s.title}».")
    return redirect("portal:committee")


@staff_only()
def pricing(request):
    f = PricingFormula.current()
    cif = request.GET.get("cif")
    res = f.compute(cif) if cif else None
    return render(request, "portal/pricing.html", {"f": f, "cif": cif, "res": res, "formulas": PricingFormula.objects.all()})


# ---------- المنفذ والمختبر ----------

@staff_only()
def port(request):
    return render(request, "portal/port.html", {
        "shipments": Shipment.objects.select_related("permit__product", "permit__establishment").prefetch_related("batches"),
        "permits": ImportPermit.objects.select_related("product", "establishment").filter(remaining__gt=0),
        "today_released": Movement.objects.filter(kind="release", at__date=timezone.localdate()).count()})


@staff_only()
def shipment(request, pk):
    sh = get_object_or_404(Shipment, pk=pk)
    if request.method == "POST":
        a, f = request.POST.get("action"), request.POST
        b = Batch.objects.filter(pk=f.get("batch"), shipment=sh).first()
        if a == "inspect":
            rule_guard(request, sup.inspect_shipment, sh, request.user, True, f.get("temp") == "1", f.get("note", ""),
                       label_checks={i: f.get(f"l{n}") == "1" for n, i in enumerate(sup.LABEL_ITEMS)},
                       docs={d: f.get(f"d{n}") == "1" for n, d in enumerate(sup.RELEASE_DOCS)},
                       ok="سُجّلت المطابقة في المنفذ.")
        elif a == "sample" and b:
            rule_guard(request, sup.take_sample, b, request.user, f.get("reason", "random"), ok="سُحبت العينة وأُحيلت للمختبر.")
        elif a == "release" and b:
            rule_guard(request, sup.release_batch, b, request.user, ok=f"أُفرج عن التشغيلة {b.number} وصدر إذن الفسح.")
        elif a == "hold" and b:
            rule_guard(request, sup.hold_batch, b, request.user, f.get("note", "قرار حجز"), ok=f"حُجزت التشغيلة {b.number}.")
        return redirect("portal:shipment", sh.pk)
    rows = [{"b": b, "advice": sup.sampling_advice(b), "blockers": sup.release_blockers(b), "samples": b.samples.all()}
            for b in sh.batches.all()]
    return render(request, "portal/shipment.html", {"sh": sh, "rows": rows, "reasons": Sample.Reason.choices,
                                                   "label_items": list(enumerate(sup.LABEL_ITEMS)),
                                                   "release_docs": list(enumerate(sup.RELEASE_DOCS)),
                                                   "missing_docs": [d for d, ok in (sh.release_docs or {}).items() if not ok]})


@staff_only("port")
def shipment_new(request, permit):
    p = get_object_or_404(ImportPermit, pk=permit)
    if request.method == "POST":
        f = request.POST
        lines = [{"number": f["number"], "mfg_date": f["mfg"], "exp_date": f["exp"], "quantity": f["qty"]}]
        sh = rule_guard(request, sup.register_shipment, p, request.user, f.get("bl", ""), p.port, lines, ok="سُجّل وصول الشحنة.")
        if sh:
            return redirect("portal:shipment", sh.pk)
    return render(request, "portal/shipment_new.html", {"p": p})


@staff_only()
def lab(request):
    return render(request, "portal/lab.html", {
        "waiting": Sample.objects.filter(result__isnull=True).select_related("batch__product"),
        "review": LabResult.objects.filter(approved_at=None).select_related("sample__batch__product", "analyst__profile"),
        "done": LabResult.objects.exclude(approved_at=None).select_related("sample__batch__product")[:15]})


@staff_only()
def sample(request, pk):
    s = get_object_or_404(Sample, pk=pk)
    res = getattr(s, "result", None)
    if request.method == "POST":
        if request.POST.get("action") == "enter":
            vals = [request.POST.get(f"t{i}") for i in range(4)]
            rule_guard(request, sup.enter_result, s, request.user, vals, ok="أُدخلت النتائج، وتنتظر مراجعة محلل ثانٍ.")
        elif request.POST.get("action") == "approve" and res:
            rule_guard(request, sup.approve_result, res, request.user, ok="اعتُمدت شهادة التحليل وحُدّثت حالة التشغيلة.")
        return redirect("portal:sample", s.pk)
    return render(request, "portal/sample.html", {"s": s, "res": res, "tests": sup.default_tests(s.batch.product)})


# ---------- السجل والتتبع والسحب ----------

@staff_only()
def registry(request):
    q = request.GET.get("q", "")
    from apps.core.rules import arabic_normalize
    products = Product.objects.select_related("agent", "site__manufacturer", "substance").prefetch_related("batches")
    if q:
        products = products.filter(search_text__contains=arabic_normalize(q))
    return render(request, "portal/registry.html", {"products": products, "q": q,
                                                    "establishments": Establishment.objects.select_related("governorate")})


@staff_only()
def product(request, pk):
    p = get_object_or_404(Product, pk=pk)
    return render(request, "portal/product.html", {
        "p": p, "prices": p.prices.all(), "batches": p.batches.all(), "apps": p.applications.all(),
        "reports": Report.objects.filter(product=p), "recalls": Recall.objects.filter(batch__product=p),
        "certs": p.certificates.all(), "results": LabResult.objects.filter(sample__batch__product=p).select_related("sample__batch")})


@staff_only()
def batch(request, pk):
    b = get_object_or_404(Batch, pk=pk)
    if request.method == "POST":
        r = rule_guard(request, sup.issue_recall, b, request.user, int(request.POST.get("grade", 2)), request.POST.get("reason", ""))
        if r:
            messages.success(request, f"صدر قرار السحب {r.number}، وأُشعرت فورًا كل المنشآت التي تملك التشغيلة ({r.notices.count()}).")
            return redirect("portal:recall", r.pk)
        return redirect("portal:batch", b.pk)
    return render(request, "portal/batch.html", {"b": b, "holders": sup.holdings(b), "moves": b.movements.select_related("from_est", "to_est"),
                                                 "grades": Recall.Grade.choices, "can_recall": request.user.profile.role in ("dg", "head")})


@staff_only()
def recall(request, pk):
    r = get_object_or_404(Recall, pk=pk)
    notices = r.notices.select_related("establishment__governorate")
    return render(request, "portal/recall.html", {"r": r, "notices": notices,
                                                  "pending": notices.filter(acknowledged_at=None),
                                                  "stopped": sum(n.quantity_stopped or 0 for n in notices),
                                                  "held": sum(n.quantity_held for n in notices)})


@staff_only()
def recalls(request):
    return render(request, "portal/recalls.html", {"recalls": Recall.objects.select_related("batch__product").prefetch_related("notices")})


@staff_only()
def establishment(request, pk):
    e = get_object_or_404(scoped(request.user, Establishment.objects.all(), "governorate"), pk=pk)
    return render(request, "portal/establishment.html", {
        "e": e, "apps": e.applications.all()[:20], "visits": e.visits.all(), "violations": e.violations.all(), "fines": e.fines.all(),
        "certs": e.certificates.all()[:10], "notices": e.recall_notices.select_related("recall")[:10],
        "products": e.products.all(), "alerts": e.alerts.all()[:10],
        "appointments": e.distributors.filter(active=True).select_related("distributor", "governorate"),
        "served": e.principals_served.filter(active=True).select_related("principal", "governorate"),
        "can_appoint": e.kind in ("agent", "importer", "manufacturer"),
        "warehouses": Establishment.objects.filter(kind="warehouse", license_status="active").order_by("name"),
        "governorates": Governorate.objects.order_by("name"),
        "seizures": e.seizures.all()[:10], "complaints": e.complaints.all()[:10]})


@staff_only()
def reports(request):
    if request.method == "POST":
        r = get_object_or_404(Report, pk=request.POST["report"])
        r.causality = request.POST.get("causality", "")
        r.closed = True
        r.save()
        messages.success(request, f"سُجّل تقييم السببية للبلاغ {r.number}.")
        return redirect("portal:reports")
    return render(request, "portal/reports.html", {
        "reports": Report.objects.select_related("product").order_by("closed", "-severity", "-at"),
        "alerts": Alert.objects.filter(resolved=False).select_related("establishment")[:30],
        "scale": ["مؤكدة", "محتملة", "ممكنة", "غير محتملة", "غير قابلة للتقييم"]})


@staff_only()
def dashboard(request):
    today = timezone.localdate()
    apps = Application.objects.exclude(status=Status.DRAFT)
    open_apps = apps.exclude(status__in=FINAL_STATUSES)
    by_service = [(Service(s).label, open_apps.filter(service=s).count(), apps.filter(service=s, status=Status.APPROVED).count())
                  for s in Service.values]
    released = Batch.objects.filter(status="released")
    notices = RecallNotice.objects.all()
    ack = notices.exclude(acknowledged_at=None).count()
    fees = sum(i.amount for a in apps if (i := getattr(a, "invoice", None)) and i.paid_at)
    return render(request, "portal/dashboard.html", {
        "kpi": {"open": open_apps.count(),
                "late": sum(1 for a in open_apps if a.days_left is not None and a.days_left < 0 and a.status != Status.AWAITING_APPLICANT),
                "registered": Product.objects.filter(status="registered").count(),
                "released": released.count(), "held": Batch.objects.filter(status="held").count(),
                "recall_ack": round(100 * ack / notices.count()) if notices.count() else 100,
                "fees": fees, "fines_due": Fine.objects.filter(paid_at=None, waived_at=None).aggregate(s=Sum("amount"))["s"] or 0,
                "reports": Report.objects.count(), "serious": Report.objects.filter(severity="serious").count(),
                "visits_today": InspectionVisit.objects.filter(planned_for=today).count(),
                "visits_done": InspectionVisit.objects.filter(planned_for=today).exclude(done_at=None).count(),
                "expiring": Establishment.objects.filter(license_expiry__lte=today + timedelta(days=90), license_expiry__gte=today).count(),
                "expired": Establishment.objects.filter(license_expiry__lt=today).count()},
        "by_service": by_service,
        "strategic": [(p, comp.stock_cover(p)) for p in Product.objects.filter(strategic=True, status="registered")],
        "incentive": round((Fine.objects.exclude(paid_at=None).aggregate(s=Sum("amount"))["s"] or 0)
                           * settings.NMDP["INSPECTOR_INCENTIVE_PCT"] / 100),
        "incentive_pct": settings.NMDP["INSPECTOR_INCENTIVE_PCT"],
        "by_gov": Establishment.objects.values("governorate__name").annotate(n=Count("id"),
                                                                             v=Count("violations", filter=Q(violations__is_open=True))),
        "security": [(p, sum(q for _, q in sum((sup.holdings(b) for b in p.batches.filter(status="released")), [])))
                     for p in Product.objects.filter(status="registered")]})


@staff_only("auditor", "admin", "dg", "head")
def audit(request):
    return render(request, "portal/audit.html", {"logs": AuditLog.objects.select_related("user__profile")[:200]})


# ---------- المفتش ----------

@login_required
def inspector(request):
    if getattr(request.user, "profile", None) is None or request.user.profile.role != "inspector":
        return HttpResponseForbidden("هذه الشاشة للمفتشين.")
    q = request.GET.get("q", "").strip()
    return render(request, "portal/inspector.html", {
        "visits": InspectionVisit.objects.filter(inspector=request.user).select_related("establishment__governorate"),
        "q": q, "r": sup.verify(query=q) if q else None})


@login_required
def visit(request, pk):
    v = get_object_or_404(InspectionVisit, pk=pk, inspector=request.user)
    from apps.controls.models import Checklist
    if getattr(getattr(request.user, 'profile', None), 'role', None) != 'inspector':
        return HttpResponseForbidden()
    schema = Checklist.objects.filter(active=True, site_kind=v.establishment.kind, visit_kind=v.kind).first()
    items = schema.questions.splitlines() if schema else sup.INSPECTION_CHECKLIST.get(v.establishment.kind, [])
    options = ["مطابق", "غير مطابق", "مطابق جزئيًا", "لا ينطبق", "يحتاج مراجعة"]
    if request.method == "POST":
        f = request.POST
        checks = {i: f.get(f"c{n}") for n, i in enumerate(items)}
        if not checks or any(x not in options for x in checks.values()) or f.get("schema") != str(schema.pk if schema else 0):
            messages.error(request,"تحقق من إصدار النموذج ومن الإجابة عن كل بند")
            return redirect("portal:visit", v.pk)
        if schema:
            checks["مرجع النموذج وإصداره"] = f"{schema.reference} • {schema.version}"
        rule = PenaltyRule.objects.filter(pk=f.get("rule") or 0).first()
        rule_guard(request, sup.complete_visit, v, request.user, checks, f.get("findings", ""), "", False, 0,
                   rule=rule, value=int(f.get("value") or 0) or None, items=max(1, int(f.get("items") or 1)),
                   ok="حُفظ المحضر ووصل للنظام المركزي.")
        return redirect("portal:inspector")
    return render(request, "portal/visit.html", {"v": v, "options": options, "schema": schema, "items": list(enumerate(items)),
                                                 "rules": PenaltyRule.objects.order_by("regulation", "code")})


def app_status(request):
    """تنبيه التحديث وحده، تطلبه الصفحة المفتوحة من حين لآخر فيظهر دون إعادة تحميلها."""
    from .context import can_manage_updates
    if not can_manage_updates(request.user):
        return HttpResponseForbidden()
    response=render(request,"portal/_update.html")
    response["Cache-Control"]="no-store"
    return response


@require_POST
def app_action(request, action):
    """زر في تنبيه التحديث داخل تطبيق الهاتف: إغلاق التطبيق ليفتح بالنسخة الجديدة، أو تنزيل التطبيق كاملًا.

    يعمل فقط داخل التطبيق نفسه (الخادم على الهاتف، والطلب من الهاتف نفسه).
    """
    from .context import can_manage_updates
    if action == "lock":
        import os
        if not request.user.is_authenticated or os.environ.get("NMDP_DEVICE_LOCK") != "1":
            return HttpResponseForbidden()
    elif not can_manage_updates(request.user):
        return HttpResponseForbidden()
    try:
        from standalone import server
        fn = getattr(server, "ACTIONS", {}).get(action)
    except ImportError:
        fn = None
    back = "portal:home" if request.user.is_authenticated else "portal:public"
    if not fn or request.META.get("REMOTE_ADDR") not in ("127.0.0.1", "::1"):
        messages.error(request, "هذا الإجراء متاح داخل تطبيق الهاتف فقط.")
        return redirect(back)
    from .context import _app_update
    if action == "restart" and (_app_update() or {}).get("kind") != "small":
        return HttpResponseForbidden()
    fn()
    if action == "restart":
        return HttpResponse('<html dir="rtl"><body style="font-family:sans-serif;text-align:center;padding-top:40%;color:#0b6e4f">'
                            "<h2>جارٍ إغلاق التطبيق…</h2><p>افتحه من جديد ليعمل بالنسخة الجديدة.</p></body></html>")
    if request.headers.get("X-Requested-With")=="XMLHttpRequest":
        return HttpResponse(status=202)
    return redirect(back)
