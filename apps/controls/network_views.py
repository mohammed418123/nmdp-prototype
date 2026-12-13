"""شاشات الهيكل الإداري: هيكل الهيئة، لوحة الفروع، مهامي، التصعيد للمركز، التعاميم، ودليل الخدمات."""
from datetime import timedelta

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone

from apps.core.models import Establishment, Fine, audit
from .models import Branch, Circular, Escalation, Permit, Receipt
from . import network as net


def _page(request, qs, size=20):
    """تقسيم القوائم إلى صفحات مع الإبقاء على الفلاتر في روابط الصفحات."""
    query = request.GET.copy()
    query.pop("page", None)
    return Paginator(qs, size).get_page(request.GET.get("page")), query.urlencode()


def _member(request):
    if not net.is_member(request.user):
        raise PermissionDenied("هذه الشاشة لموظفي الهيئة المعيّنين في وحدة.")


# ---------- هيكل الهيئة ----------

@login_required
def structure(request):
    _member(request)
    units = net.units_for(request.user).select_related("area", "parent").annotate(
        people=Count("staff", distinct=True),
        waiting=Count("escalations", filter=Q(escalations__state=Escalation.State.PENDING), distinct=True),
    )
    by_parent = {}
    for u in units.order_by("area__name", "name"):
        by_parent.setdefault(u.parent_id, []).append(u)
    ids = {u.pk for u in units}
    roots = [u for u in units if u.parent_id is None or u.parent_id not in ids]
    order = {Branch.Level.CENTER: 0, Branch.Level.BRANCH: 1, Branch.Level.OFFICE: 2}
    roots.sort(key=lambda u: (order.get(u.level, 3), u.area.name, u.name))

    def tree(unit):
        return {"u": unit, "kids": [tree(k) for k in by_parent.get(unit.pk, [])]}

    return render(request, "controls/network/structure.html", {
        "tree": [tree(r) for r in roots],
        "counts": {lvl: units.filter(level=lvl).count() for lvl in Branch.Level.values},
        "post": net.posting(request.user), "center": net.is_center(request.user),
    })


# ---------- لوحة المدير العام ----------

# خريطة تخطيطية لمحافظات اليمن: (الصف، العمود، عدد الأعمدة) والغرب يسار والشمال أعلى.
YEMEN_TILES = {
    "صعدة": (1, 2, 1), "الجوف": (1, 3, 2),
    "حجة": (2, 1, 1), "عمران": (2, 2, 1), "مأرب": (2, 3, 1), "حضرموت": (2, 5, 2), "المهرة": (2, 7, 1),
    "المحويت": (3, 1, 1), "أمانة العاصمة": (3, 2, 1), "صنعاء": (3, 3, 1), "شبوة": (3, 4, 2),
    "الحديدة": (4, 1, 1), "ريمة": (4, 2, 1), "ذمار": (4, 3, 1), "البيضاء": (4, 4, 1),
    "إب": (5, 2, 1), "الضالع": (5, 3, 1), "أبين": (5, 4, 2),
    "تعز": (6, 1, 1), "لحج": (6, 2, 1), "عدن": (6, 3, 1), "أرخبيل سقطرى": (6, 7, 2),
}
OPEN_PERMIT_STATES = ("مقدم", "تمت المراجعة", "معاد للاستكمال")


@login_required
def board(request):
    if not net.is_center(request.user):
        raise PermissionDenied("لوحة الفروع لقيادة المركز الرئيسي.")
    from apps.supply.models import InspectionVisit
    units = Branch.objects.select_related("area", "parent")
    pending = Escalation.objects.filter(state=Escalation.State.PENDING)
    circs = list(Circular.objects.prefetch_related("targets").all()[:50])
    acked = set(Receipt.objects.filter(circular__in=circs).values_list("circular_id", "unit_id"))
    rows, areas = [], {}
    for u in units.order_by("area__name", "level", "name"):
        due = [c for c in circs if (c.everyone or u in c.targets.all()) and (c.pk, u.pk) not in acked]
        row = {
            "u": u,
            "permits": Permit.objects.filter(branch=u, state__in=OPEN_PERMIT_STATES).count(),
            "issued": Permit.objects.filter(branch=u, state__in=("صادر", "قيد التنفيذ")).count(),
            "escalations": pending.filter(branch=u).count(),
            "unread": len(due),
            "staff": u.staff.count(),
        }
        rows.append(row)
        a = areas.setdefault(u.area.name, {"units": 0, "permits": 0, "escalations": 0, "unread": 0, "closed": 0})
        a["units"] += 1
        a["closed"] += int(u.is_closed)
        for k in ("permits", "escalations", "unread"):
            a[k] += row[k]
    tiles = governorate_tiles(areas)
    return render(request, "controls/network/board.html", {
        "tiles": tiles, "rows": rows, **follow_map(request.user),
        "kpi": {"units": units.count(), "closed": units.filter(is_closed=True).count(),
                "pending": pending.count(), "permits": sum(r["permits"] for r in rows),
                "unread": sum(r["unread"] for r in rows),
                "late": pending.filter(created__lt=timezone.now() - timedelta(days=3)).count()},
    })


def governorate_areas():
    """ما ينتظر في كل محافظة: الوحدات، تصاريح النقل قيد المعالجة، وطلبات الفروع للمركز."""
    areas = {}
    pending = Escalation.objects.filter(state=Escalation.State.PENDING)
    for u in Branch.objects.select_related("area"):
        a = areas.setdefault(u.area.name, {"units": 0, "permits": 0, "escalations": 0, "unread": 0, "closed": 0})
        a["units"] += 1
        a["closed"] += int(u.is_closed)
        a["permits"] += Permit.objects.filter(branch=u, state__in=OPEN_PERMIT_STATES).count()
        a["escalations"] += pending.filter(branch=u).count()
    return areas


def governorate_tiles(areas):
    from apps.supply.models import InspectionVisit
    gov = {g["governorate__name"]: g for g in Establishment.objects.values("governorate__name").annotate(
        sites=Count("id"), expired=Count("id", filter=Q(license_expiry__lt=timezone.localdate())))}
    visits = dict(InspectionVisit.objects.filter(done_at=None).values_list("establishment__governorate__name")
                  .annotate(n=Count("id")))
    fines = dict(Fine.objects.filter(paid_at=None, waived_at=None).values_list("establishment__governorate__name")
                 .annotate(n=Count("id")))
    tiles = []
    for name, (r, c, span) in YEMEN_TILES.items():
        a = areas.get(name, {})
        load = a.get("permits", 0) + a.get("escalations", 0) * 2 + a.get("unread", 0)
        tiles.append({"name": name, "row": r, "col": c, "span": span, "units": a.get("units", 0),
                      "closed": a.get("closed", 0), "load": load,
                      "level": "none" if not a.get("units") else ("hot" if load >= 6 else "warm" if load >= 2 else "calm"),
                      "sites": gov.get(name, {}).get("sites", 0), "visits": visits.get(name, 0),
                      "fines": fines.get(name, 0), "escalations": a.get("escalations", 0)})
    return tiles


# ---------- مهامي ----------

@login_required
def my_tasks(request):
    user = request.user
    if getattr(getattr(user, "profile", None), "is_facility_role", False):
        return redirect("portal:facility")
    from .service import allowed, available
    permits = []
    for p in available(user).exclude(state__in=("ملغى", "مرفوض", "مكتمل التنفيذ")).select_related(
            "branch", "source", "target").order_by("-pk")[:200]:
        acts = [a for a in allowed(p, user) if a not in ("بدء النقل",)]
        if acts:
            permits.append((p, acts))
    center = net.is_center(user)
    units = net.units_for(user)
    if net.decider(user):
        decide = Escalation.objects.filter(state=Escalation.State.PENDING).exclude(author=user)
    else:
        decide = Escalation.objects.none()
    mine = Escalation.objects.filter(author=user, state=Escalation.State.RETURNED)
    post = net.posting(user)
    unread = []
    if post:
        done = Receipt.objects.filter(unit=post.unit).values("circular_id")
        unread = net.circulars_for(Branch.objects.filter(pk=post.unit_id)).exclude(pk__in=done)[:30]
    now = timezone.now()
    return render(request, "controls/network/tasks.html", {
        "permits": permits[:40], "decide": decide.select_related("branch", "site")[:40],
        "mine": mine.select_related("branch"), "unread": unread, "post": post, "center": center,
        "units": units, "now": now,
        "total": len(permits) + decide.count() + mine.count() + len(unread),
    })


# ---------- التصعيد للمركز ----------

class EscalationForm(forms.ModelForm):
    class Meta:
        model = Escalation
        fields = ["branch", "kind", "site", "subject", "body"]
        widgets = {"body": forms.Textarea(attrs={"rows": 5})}

    def __init__(self, *a, units, **kw):
        super().__init__(*a, **kw)
        self.fields["branch"].queryset = units.order_by("level", "name")
        self.fields["site"].queryset = Establishment.objects.filter(
            governorate__in=units.values("area")).order_by("name")
        self.fields["site"].empty_label = "لا تخص منشأة بعينها"


@login_required
def escalations(request):
    _member(request)
    user = request.user
    center = net.is_center(user)
    units = net.units_for(user)
    qs = Escalation.objects.select_related("branch", "site", "author__profile")
    if not center:
        qs = qs.filter(branch__in=units)
    state, kind, q = request.GET.get("state", ""), request.GET.get("kind", ""), request.GET.get("q", "").strip()
    if state in Escalation.State.values:
        qs = qs.filter(state=state)
    if kind in Escalation.Kind.values:
        qs = qs.filter(kind=kind)
    if q:
        qs = qs.filter(Q(number__icontains=q) | Q(subject__icontains=q) | Q(site__name__icontains=q) | Q(branch__name__icontains=q))
    post = net.posting(user)
    form = EscalationForm(request.POST or None, units=units,
                          initial={"branch": post.unit_id if post else None})
    if request.method == "POST":
        if form.is_valid():
            d = form.cleaned_data
            with transaction.atomic():
                e = net.raise_escalation(user, d["branch"], d["kind"], d["subject"], d["body"], d["site"])
                audit(user, "رفع طلب إلى المركز", e, f"{e.get_kind_display()}: {e.subject}")
            messages.success(request, f"رُفع الطلب {e.number} إلى المركز الرئيسي")
            return redirect("escalation", e.pk)
        messages.error(request, "راجع الحقول المظللة")
    page, query = _page(request, qs)
    return render(request, "controls/network/escalations.html", {
        "page": page, "query": query, "form": form, "center": center, "state": state, "kind": kind, "q": q,
        "states": Escalation.State.choices, "kinds": Escalation.Kind.choices, "open_form": request.method == "POST",
    })


@login_required
def escalation(request, pk):
    _member(request)
    user = request.user
    center = net.is_center(user)
    qs = Escalation.objects.select_related("branch__parent", "site", "author__profile", "decided_by__profile")
    e = get_object_or_404(qs if center else qs.filter(branch__in=net.units_for(user)), pk=pk)
    can_decide = net.decider(user) and e.state == Escalation.State.PENDING and e.author_id != user.pk
    can_resubmit = e.state == Escalation.State.RETURNED and e.author_id == user.pk
    if request.method == "POST":
        action, note = request.POST.get("action"), request.POST.get("note", "").strip()
        with transaction.atomic():
            e = Escalation.objects.select_for_update().get(pk=e.pk)
            if action in ("approve", "reject", "return"):
                if not (net.decider(user) and e.state == Escalation.State.PENDING and e.author_id != user.pk):
                    raise PermissionDenied
                if not note or len(note) > 5000:
                    messages.error(request, "اكتب نص القرار أو سبب الإرجاع")
                    return redirect("escalation", e.pk)
                e.state = {"approve": "approved", "reject": "rejected", "return": "returned"}[action]
                e.decision, e.decided_by, e.decided_at = note, user, timezone.now()
                e.save(update_fields=["state", "decision", "decided_by", "decided_at"])
                audit(user, f"قرار المركز: {e.get_state_display()}", e, note)
                messages.success(request, f"حُفظ القرار: {e.get_state_display()}")
            elif action == "resubmit":
                if not (e.state == Escalation.State.RETURNED and e.author_id == user.pk):
                    raise PermissionDenied
                body = request.POST.get("body", "").strip()
                if not body or len(body) > 5000:
                    messages.error(request, "أكمل المبررات قبل إعادة الرفع")
                    return redirect("escalation", e.pk)
                e.body, e.state = body, Escalation.State.PENDING
                e.save(update_fields=["body", "state"])
                audit(user, "إعادة رفع طلب للمركز بعد الاستكمال", e, e.subject)
                messages.success(request, "أُعيد الطلب إلى المركز")
            else:
                raise PermissionDenied
        return redirect("escalation", e.pk)
    return render(request, "controls/network/escalation.html", {
        "e": e, "can_decide": can_decide, "can_resubmit": can_resubmit,
        "age": (timezone.now() - e.created).days,
    })


# ---------- التعاميم ----------

class CircularForm(forms.Form):
    kind = forms.ChoiceField(label="النوع", choices=Circular.Kind.choices)
    title = forms.CharField(label="العنوان", max_length=150)
    body = forms.CharField(label="النص", max_length=5000, widget=forms.Textarea(attrs={"rows": 5}))
    targets = forms.ModelMultipleChoiceField(
        label="الوحدات المستهدفة (اتركها فارغة لتصل للجميع)", required=False,
        queryset=Branch.objects.order_by("level", "area__name", "name"),
        widget=forms.SelectMultiple(attrs={"size": 8}))


@login_required
def circulars(request):
    _member(request)
    user = request.user
    center = net.is_center(user)
    post = net.posting(user)
    units = net.units_for(user)
    qs = Circular.objects.select_related("author__profile") if center else net.circulars_for(units)
    kind, q = request.GET.get("kind", ""), request.GET.get("q", "").strip()
    if kind in Circular.Kind.values:
        qs = qs.filter(kind=kind)
    if q:
        qs = qs.filter(Q(number__icontains=q) | Q(title__icontains=q) | Q(source__icontains=q))
    form = CircularForm(request.POST or None) if net.decider(user) else None
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "publish":
            if not net.decider(user):
                raise PermissionDenied
            if form.is_valid():
                d = form.cleaned_data
                c = net.publish_circular(user, d["kind"], d["title"], d["body"], list(d["targets"]))
                audit(user, "إصدار تعميم للفروع", c, c.title)
                messages.success(request, f"صدر التعميم {c.number}")
                return redirect("circular", c.pk)
            messages.error(request, "راجع حقول التعميم")
        elif action == "ack":
            c = get_object_or_404(net.circulars_for(units), pk=request.POST.get("circular"))
            unit = get_object_or_404(units, pk=request.POST.get("unit") or (post.unit_id if post else None))
            if not (c.everyone or c.targets.filter(pk=unit.pk).exists()):
                raise PermissionDenied
            _, made = Receipt.objects.get_or_create(circular=c, unit=unit, defaults={"user": user})
            if made:
                audit(user, "تأكيد استلام تعميم", c, unit.name)
            messages.success(request, f"سُجل استلام {unit.name} للتعميم {c.number}")
            return redirect(request.POST.get("next") or reverse("circulars"))
        else:
            raise PermissionDenied
    page, query = _page(request, qs)
    got = set()
    if post:
        got = set(Receipt.objects.filter(unit=post.unit, circular__in=list(page.object_list)).values_list("circular_id", flat=True))
    return render(request, "controls/network/circulars.html", {
        "page": page, "query": query, "form": form, "center": center, "post": post, "got": got,
        "kind": kind, "q": q, "kinds": Circular.Kind.choices, "open_form": request.method == "POST",
    })


@login_required
def circular(request, pk):
    _member(request)
    user = request.user
    center = net.is_center(user)
    units = net.units_for(user)
    c = get_object_or_404(Circular.objects.all() if center else net.circulars_for(units), pk=pk)
    receipts = {r.unit_id: r for r in c.receipts.select_related("user__profile")}
    scope = c.units() if center else c.units().filter(pk__in=units)
    rows = [(u, receipts.get(u.pk)) for u in scope.select_related("area").order_by("level", "area__name", "name")]
    return render(request, "controls/network/circular.html", {
        "c": c, "rows": rows, "done": sum(1 for _, r in rows if r), "post": net.posting(user),
        "ackable": {u.pk for u in units},
    })


# ---------- دليل الخدمات ----------

SERVICE_INFO = {
    "IMP": {
        "summary": "إذن مسبق لاستيراد شحنة من دواء مسجل وله سعر معتمد، يُقدَّم قبل الشحن.",
        "who": "الوكلاء والمستوردون المرخصون",
        "conditions": ["أن يكون الصنف مسجلًا وساري التسجيل", "أن يكون للصنف سعر معتمد",
                       "أن يكون ترخيص المنشأة ساريًا وبلا غرامات غير مسددة"],
    },
    "REG": {
        "summary": "تسجيل مستحضر دوائي جديد في السجل الوطني بعد التقييم الفني وقرار لجنة التسجيل.",
        "who": "الوكلاء المعتمدون للمصانع والمصانع المحلية",
        "conditions": ["أن تكون المنشأة وكيلًا معتمدًا للمصنع", "شهادة ممارسة التصنيع الجيد (GMP) سارية لموقع التصنيع",
                       "استيفاء ملف التسجيل بأقسامه الإدارية والجودة والفعالية والنشرة"],
    },
    "PRC": {
        "summary": "تحديد سعر بيع الصنف للجمهور بناءً على سعر الاستيراد وأسعار الدول المرجعية.",
        "who": "الوكلاء والمستوردون",
        "conditions": ["أن يكون الصنف مسجلًا", "تقديم سعر الاستيراد وسعر بلد المنشأ والأسعار المرجعية"],
    },
    "EST": {
        "summary": "تجديد ترخيص مزاولة النشاط للمنشأة الصيدلانية لسنة.",
        "who": "الصيدليات والمخازن والشركات المرخصة",
        "conditions": ["أن يكون الصيدلي المسؤول مسجلًا ومرتبطًا بالمنشأة", "عدم وجود مخالفات مفتوحة تمنع التجديد"],
    },
}
EXTRA_SERVICES = [
    {"code": "TRN", "label": "تصريح نقل أدوية بين المحافظات", "days": None,
     "summary": "تصريح يصدره فرع الهيئة لنقل شحنة أدوية مباعة بين منشأتين أو لإرجاعها إلى الشركة.",
     "who": "الشركات والوكلاء، ويُقدَّم عبر فرع المحافظة", "conditions": [
         "فاتورة بيع أو مرجع فاتورة أصلية للمرتجع", "تشغيلات مفرج عنها وصالحة", "بيانات السائق والمركبة"],
     "docs": ["الفاتورة", "كشف الأصناف والتشغيلات", "بيانات السائق والمركبة"], "start": "/controls/new/"},
]


def _services():
    from apps.workflow.models import (COMMITTEE_SERVICES, REQUIRED_DOCS, SERVICE_SLA_DAYS, SERVICE_STAGES,
                                      FeeSchedule, Service)
    items = []
    for s in Service:
        info = SERVICE_INFO.get(s.value, {})
        items.append({"code": s.value, "label": s.label, "days": SERVICE_SLA_DAYS.get(s),
                      "fee": FeeSchedule.fee_for(s), "docs": list(REQUIRED_DOCS.get(s, [])),
                      "stages": [lbl for _, lbl in SERVICE_STAGES.get(s, [])],
                      "committee": s in COMMITTEE_SERVICES, **info})
    return items + EXTRA_SERVICES


def services(request):
    return render(request, "controls/network/services.html", {"items": _services()})


def service(request, code):
    item = next((s for s in _services() if s["code"] == code), None)
    if item is None:
        from django.http import Http404
        raise Http404
    p = getattr(request.user, "profile", None) if request.user.is_authenticated else None
    if item.get("start"):
        start = item["start"]
    elif p and p.is_facility_role:
        start = reverse("portal:facility_apply", args=[code])
    elif p:
        start = None  # موظف الهيئة لا يقدّم الطلب، يعالجه من صندوق المهام
    else:
        start = reverse("portal:login") + "?next=" + reverse("portal:facility_apply", args=[code])
    return render(request, "controls/network/service.html", {"s": item, "start": start})


# ---------- صلاحيات الوحدات (المركز يمنح، والفرع يعمل في حدود ما مُنح) ----------

RIGHTS = [("create", "تقديم"), ("review", "مراجعة وإرجاع"), ("approve", "إصدار ورفض"), ("revoke", "إلغاء"),
          ("dispatch", "مباشرة النقل وتأكيد الوصول"), ("export", "تنزيل وطباعة")]


def _staff_users():
    from django.contrib.auth.models import User
    return (User.objects.filter(is_active=True, profile__establishment__isnull=True)
            .select_related("profile").order_by("profile__full_name"))


class PostingForm(forms.Form):
    user = forms.ModelChoiceField(label="الموظف", queryset=None)
    unit = forms.ModelChoiceField(label="جهة العمل", queryset=Branch.objects.order_by("level", "area__name", "name"))
    scope = forms.ChoiceField(label="نطاق البيانات", choices=[])
    title = forms.CharField(label="المسمى الوظيفي", max_length=120, required=False)
    reference = forms.CharField(label="مرجع قرار التعيين", max_length=150)

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        from .models import Posting
        self.fields["user"].queryset = _staff_users()
        self.fields["scope"].choices = Posting.Scope.choices

    def clean(self):
        d = super().clean()
        unit, scope = d.get("unit"), d.get("scope")
        if unit and scope == "national" and unit.level != Branch.Level.CENTER:
            self.add_error("scope", "النطاق الوطني لموظفي المركز الرئيسي فقط؛ الفرع يتبع المركز")
        return d


class GrantForm(forms.Form):
    user = forms.ModelChoiceField(label="الموظف", queryset=None)
    unit = forms.ModelChoiceField(label="الوحدة", queryset=Branch.objects.order_by("level", "area__name", "name"))
    start = forms.DateField(label="من", widget=forms.DateInput(attrs={"type": "date"}))
    end = forms.DateField(label="إلى", widget=forms.DateInput(attrs={"type": "date"}))
    reference = forms.CharField(label="مرجع قرار التفويض", max_length=150)

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.fields["user"].queryset = _staff_users()
        for key, label in RIGHTS:
            self.fields[key] = forms.BooleanField(label=label, required=False)

    def clean(self):
        d = super().clean()
        user, unit = d.get("user"), d.get("unit")
        if d.get("start") and d.get("end") and d["start"] > d["end"]:
            self.add_error("end", "نهاية التفويض تسبق بدايته")
        if not any(d.get(k) for k, _ in RIGHTS):
            raise forms.ValidationError("اختر صلاحية واحدة على الأقل")
        if user and unit and net.restricted(user) and not net.units_for(user).filter(pk=unit.pk).exists():
            self.add_error("unit", "الوحدة خارج جهة عمل الموظف؛ موظف الفرع يُفوَّض في فرعه ومكاتبه فقط")
        return d


@login_required
def permissions(request):
    from .models import Grant, Posting
    user = request.user
    if not net.is_center(user):
        raise PermissionDenied("صلاحيات الوحدات يديرها المركز الرئيسي.")
    role = getattr(getattr(user, "profile", None), "role", "")
    can_edit = user.is_superuser or role in ("dg", "admin")
    post_form, grant_form = PostingForm(prefix="p"), GrantForm(prefix="g")
    if request.method == "POST":
        if not can_edit:
            raise PermissionDenied
        action = request.POST.get("action")
        with transaction.atomic():
            if action == "posting":
                post_form = PostingForm(request.POST, prefix="p")
                if post_form.is_valid():
                    d = post_form.cleaned_data
                    obj, made = Posting.objects.update_or_create(user=d["user"], defaults=dict(
                        unit=d["unit"], scope=d["scope"], title=d["title"], reference=d["reference"]))
                    audit(user, "تعيين موظف في وحدة" if made else "نقل موظف أو تعديل نطاقه", obj,
                          f"{d['user']} ← {d['unit']} ({obj.get_scope_display()}) · {d['reference']}")
                    messages.success(request, f"حُفظ تعيين {d['user']} في {d['unit']}")
                    return redirect("permissions")
            elif action == "grant":
                grant_form = GrantForm(request.POST, prefix="g")
                if grant_form.is_valid():
                    d = grant_form.cleaned_data
                    g = Grant.objects.create(user=d["user"], branch=d["unit"], start=d["start"], end=d["end"],
                                             reference=d["reference"], **{k: d[k] for k, _ in RIGHTS})
                    audit(user, "منح تفويض نقل لوحدة", g, f"{d['user']} · {d['unit']} · {d['reference']}")
                    messages.success(request, "حُفظ التفويض")
                    return redirect("permissions")
            elif action == "stop":
                g = get_object_or_404(Grant.objects.select_for_update(), pk=request.POST.get("grant"), active=True)
                g.active = False
                g.save(update_fields=["active"])
                audit(user, "إيقاف تفويض نقل", g, f"{g.user} · {g.branch}")
                messages.success(request, "أُوقف التفويض")
                return redirect("permissions")
            else:
                raise PermissionDenied
        messages.error(request, "راجع الحقول المظللة")
    today = timezone.localdate()
    units = Branch.objects.select_related("area", "parent").order_by("level", "area__name", "name")
    postings = {}
    for p in Posting.objects.select_related("user__profile", "unit"):
        postings.setdefault(p.unit_id, []).append(p)
    grants = {}
    for g in Grant.objects.filter(active=True, end__gte=today).select_related("user__profile"):
        grants.setdefault(g.branch_id, []).append(g)
    unq = request.GET.get("q", "").strip()
    rows = [{"u": u, "staff": postings.get(u.pk, []), "grants": grants.get(u.pk, [])} for u in units
            if not unq or unq in u.name or unq in u.area.name or unq in u.code]
    return render(request, "controls/network/permissions.html", {
        "rows": rows, "q": unq, "can_edit": can_edit, "post_form": post_form, "grant_form": grant_form,
        "rights": RIGHTS, "unposted": _staff_users().filter(posting__isnull=True),
        "levels": [("المركز الرئيسي", ["كل الشاشات وكل بيانات الجمهورية", "يعتمد طلبات الفروع ويصدر التعاميم وقرارات السحب",
                                       "التسجيل واللجان والتسعير والمؤشرات الوطنية وسجل التدقيق", "يعيّن الموظفين ويمنح التفويضات"]),
                   ("فرع المحافظة", ["بيانات منشآت محافظته ومكاتبه فقط", "التراخيص والتفتيش والضبط والشكاوى وتصاريح النقل",
                                     "يرفع القرار الحساس للمركز ويؤكد استلام التعاميم", "يعمل بالتفويض الممنوح له من المركز"]),
                   ("المكتب أو المنفذ", ["بيانات وحدته فقط", "المهام الميدانية والمنافذ", "يتبع فرع محافظته"])],
    })


# ---------- صفحة الوحدة: كل ما يخص الفرع في مكان واحد ----------

@login_required
def unit(request, pk):
    from apps.compliance.models import Complaint, Seizure
    from apps.core.models import Establishment
    from apps.supply.models import InspectionVisit
    from .models import BranchMessage, Posting
    from . import geo
    _member(request)
    user = request.user
    u = get_object_or_404(net.units_for(user).select_related("area", "parent"), pk=pk)
    if request.method == "POST":
        action, reason = request.POST.get("action"), request.POST.get("reason", "").strip()
        if action not in ("stop", "start") or not net.can_stop(user):
            raise PermissionDenied
        if not reason or len(reason) > 5000:
            messages.error(request, "اكتب سبب القرار")
            return redirect(reverse("unit", args=[u.pk]) + "#stop")
        with transaction.atomic():
            u = Branch.objects.select_for_update().get(pk=u.pk)
            stop = action == "stop"
            if u.is_closed == stop:
                messages.error(request, "لم تتغير حالة الوحدة")
            else:
                u.is_closed, u.closure_reason = stop, reason if stop else ""
                u.closed_at, u.closed_by = (timezone.now(), user) if stop else (None, None)
                u.save(update_fields=["is_closed", "closure_reason", "closed_at", "closed_by"])
                audit(user, "إيقاف وحدة" if stop else "إعادة تشغيل وحدة", u, reason)
                messages.success(request, f"أُوقف {u.name}، واختفى من الخريطة" if stop else f"أُعيد تشغيل {u.name}")
        return redirect("unit", u.pk)
    stats = geo.unit_stats([u])[u.pk]
    area = u.area
    staff = Posting.objects.filter(unit=u).select_related("user__profile").order_by("user__profile__full_name")
    sites = Establishment.objects.filter(governorate=area)
    today = timezone.localdate()
    from .service import available
    permits = available(user).filter(branch=u).select_related("source", "target").order_by("-pk")[:10]
    done = Receipt.objects.filter(unit=u).values("circular_id")
    return render(request, "controls/network/unit.html", {
        "u": u, "s": stats, "staff": staff,
        "children": u.children.select_related("area").order_by("name"),
        "escalations": Escalation.objects.filter(branch=u).select_related("site")[:10],
        "permits": permits,
        "unread": net.circulars_for(Branch.objects.filter(pk=u.pk)).exclude(pk__in=done)[:10],
        "sites": sites.order_by("license_expiry")[:15], "site_count": sites.count(),
        "expired": sites.filter(license_expiry__lt=today).count(),
        "visits": InspectionVisit.objects.filter(establishment__governorate=area, done_at=None)
                  .select_related("establishment", "inspector__profile")[:10],
        "complaints": Complaint.objects.filter(establishment__governorate=area, status__in=("received", "referred"))[:10],
        "seizures": Seizure.objects.filter(establishment__governorate=area).select_related("establishment")[:5],
        "letters": BranchMessage.objects.filter(Q(sender=u) | Q(recipient=u)).select_related("sender", "recipient")[:5],
        "center": net.is_center(user), "decider": net.decider(user), "can_stop": net.can_stop(user),
        "pin": geo.pins([u], {u.pk: stats})[0],
    })


def follow_map(user):
    """دبابيس الوحدات التي في نطاق الموظف مع ما ينتظر في كل منها، وتنبيهاتها مرتبة بالأخطر."""
    from . import geo
    # الوحدة الموقوفة (المغلقة إداريًا) لا تظهر في الخريطة ولا في تنبيهاتها؛ تبقى في جدول لوحة الفروع.
    # ومكاتب الفرع الموقوف تختفي معه، فلا يبقى في مكانه أي دبوس.
    parent = dict(Branch.objects.values_list("pk", "parent_id"))
    closed = set(Branch.objects.filter(is_closed=True).values_list("pk", flat=True))

    def stopped(pk):
        seen = set()
        while pk and pk not in seen:
            if pk in closed:
                return True
            seen.add(pk)
            pk = parent.get(pk)
        return False
    units = [u for u in net.units_for(user).select_related("area", "parent") if not stopped(u.pk)]
    stats = geo.unit_stats(units)
    pins = geo.pins(units, stats)
    rank = {"bad": 0, "warn": 1, "info": 2}
    alerts = sorted(((lvl, p["u"], text, p["url"]) for p in pins for lvl, text in p["s"]["alerts"]),
                    key=lambda a: (rank[a[0]], a[1].name))
    return {"pins": pins, "outline": geo.outline_points(), "branch_alerts": alerts, "can_stop": net.can_stop(user)}
