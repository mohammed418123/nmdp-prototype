import base64, io
from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.http import HttpResponse, Http404
from django.shortcuts import get_object_or_404, render, redirect
from django.utils.timezone import localdate
from django.views.decorators.http import require_POST
from apps.core.models import audit, AuditLog, Establishment
from apps.supply.models import Batch
from .models import Office, Branch, Permit
from .service import grants, available, allowed, step, validate, applicant_company, company_can_submit, can_edit_draft, can_delete_draft, validate_draft, full_training_access, declared_quantity, eligible_batches, suggested_expiry, expiry_limit, COMPANY_KINDS
from .demo_setup import local_training


class Identity(forms.ModelForm):
    image = forms.FileField(label="شعار PNG أو JPEG حتى 1 ميغابايت", required=False)
    remove = forms.BooleanField(label="إزالة الشعار", required=False)

    class Meta:
        model = Office
        exclude = []

    def clean_image(self):
        f = self.cleaned_data["image"]
        if not f:
            return ""
        if f.size > 1048576:
            raise ValidationError("حجم الشعار كبير")
        b = f.read()
        if b.startswith(b"\x89PNG\r\n\x1a\n"):
            mime = "png"
        elif b.startswith(b"\xff\xd8\xff"):
            mime = "jpeg"
        else:
            raise ValidationError("صيغة الشعار غير مدعومة")
        return "data:image/" + mime + ";base64," + base64.b64encode(b).decode()


@login_required
def settings(request):
    if not request.user.is_superuser:
        raise PermissionDenied
    item = Office.objects.filter(pk=1).first() or Office(pk=1)
    f = Identity(request.POST or None, request.FILES or None, instance=item)
    if request.method == "POST" and f.is_valid():
        if f.cleaned_data["remove"]:
            item.logo = ""
        elif f.cleaned_data["image"]:
            item.logo = f.cleaned_data["image"]
        with transaction.atomic():
            item.save()
            audit(request.user, "تعديل هوية الهيئة", item, ", ".join(f.changed_data))
        messages.success(request, "حُفظت بيانات الهيئة")
        return redirect("identity")
    from .pdf_output import android_available
    return render(
        request, "controls/form.html", dict(form=f, title="هوية الهيئة وإعدادات النظام",
            launcher_icon_available=android_available())
    )


@login_required
@require_POST
def launcher_icon(request):
    if not request.user.is_superuser:
        raise PermissionDenied
    from .pdf_output import android_available
    from .launcher_icon import refresh_home_icon
    if not android_available():
        messages.error(request, "هذا الخيار متاح في تطبيق أندرويد فقط.")
        return redirect("identity")
    item = Office.objects.filter(pk=1).first() or Office(pk=1)
    try:
        result = refresh_home_icon(item.logo)
    except Exception:
        result = "unavailable"
    if result == "updated":
        messages.success(request, "تم تحديث اختصار الشاشة الرئيسية.")
    elif result == "requested":
        messages.info(request, "وافق على إضافة الاختصار في نافذة أندرويد. سيظهر باسم الهيئة - تجريبي.")
    else:
        messages.error(request, "تعذر تحديث الاختصار الآن. تأكد من دعم الشاشة الرئيسية للاختصارات وأعد المحاولة.")
    return redirect("identity")


class Application(forms.ModelForm):
    kind = forms.ChoiceField(label="نوع الطلب", choices=Permit.Kind.choices, required=False, initial=Permit.Kind.SALE)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name, field in self.fields.items():
            field.error_messages["required"] = "هذا الحقل مطلوب"
        for name in ("source", "target"):
            self.fields[name].queryset = Establishment.objects.select_related("governorate").order_by("name")
            self.fields[name].empty_label = "اختر المنشأة"
        self.fields["branch"].empty_label = "اختر الفرع المختص"
        self.fields["date"].widget.attrs["max"] = localdate().isoformat()
        self.fields["cartons"].required = False
        self.fields["remarks"].widget.attrs["rows"] = 2
        self.fields["return_reason"].widget.attrs["rows"] = 2
        self.fields["invoice"].label = "رقم المستند المرفق"
        self.fields["date"].label = "تاريخ المستند"

    def clean_cartons(self):
        return self.cleaned_data["cartons"] or 0

    def clean(self):
        data = super().clean()
        source, target, branch = (data.get(k) for k in ("source", "target", "branch"))
        company = target if data.get("kind") == Permit.Kind.RETURN else source
        if source and target and source.pk == target.pk:
            self.add_error("target", "اختر منشأة مختلفة عن المرسل")
        if company and company.kind not in COMPANY_KINDS:
            self.add_error("target" if data.get("kind") == Permit.Kind.RETURN else "source", "اختر شركة أو وكيلًا أو مستوردًا أو مصنعًا")
        if company and branch and company.governorate_id != branch.area_id:
            self.add_error("branch", f"الفرع المختص بمحافظة {company.governorate}")
        if data.get("date") and data["date"] > localdate():
            self.add_error("date", "لا يمكن أن يكون تاريخ المستند بعد اليوم")
        return data

    def clean_loose(self):
        return self.cleaned_data["loose"] or 0

    def clean_kind(self):
        return self.cleaned_data["kind"] or Permit.Kind.SALE

    class Meta:
        model = Permit
        fields = [
            "kind",
            "branch",
            "source",
            "target",
            "invoice",
            "original_invoice",
            "return_reason",
            "date",
            "driver",
            "vehicle",
            "plate",
            "cartons", "loose", "memo", "remarks",
        ]
        widgets = {"date": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"})}


class Line(forms.Form):
    batch = forms.ModelChoiceField(
        label="الصنف والتشغيلة",
        queryset=Batch.objects.filter(status="released").select_related("product"),
    )
    qty = forms.IntegerField(label="الكمية المصرح بها (عبوة)", min_value=1, error_messages={"required": "أدخل الكمية", "min_value": "الكمية يجب أن تكون أكبر من صفر"})

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["batch"].queryset = eligible_batches()
        self.fields["batch"].empty_label = "اختر الصنف والتشغيلة"
        self.fields["batch"].error_messages["required"] = "اختر الصنف والتشغيلة"


Lines = forms.formset_factory(
    Line, extra=1, can_delete=True, max_num=200, validate_max=True
)


@login_required
def home(request):
    g = grants(request.user)
    from .network import posted_center
    if not g.exists() and not request.user.is_superuser and not applicant_company(request.user) and not posted_center(request.user):
        raise PermissionDenied
    from django.db.models import Q, Count
    from django.core.paginator import Paginator
    from urllib.parse import urlencode
    items = available(request.user).select_related("branch", "source", "target").order_by("-id")
    permitted_branches = Branch.objects.filter(Q(pk__in=g.values("branch_id")) | Q(pk__in=items.order_by().values("branch_id"))).select_related("area").order_by("area__name", "name", "pk")
    branch_filter = request.GET.get("branch", "")
    selected_branch = permitted_branches.filter(pk=int(branch_filter)).first() if branch_filter.isascii() and branch_filter.isdecimal() and len(branch_filter) <= 10 else None
    if selected_branch:
        items = items.filter(branch=selected_branch)
    counts = dict(items.order_by().values("state").annotate(n=Count("pk")).values_list("state", "n"))
    states = ["مسودة", "مقدم", "معاد للاستكمال", "تمت المراجعة", "صادر", "قيد التنفيذ", "مكتمل التنفيذ", "مرفوض", "ملغى"]
    status = request.GET.get("state", "")
    query = request.GET.get("q", "").strip()[:100]
    if status in states:
        items = items.filter(state=status)
    if query:
        items = items.filter(Q(number__icontains=query) | Q(invoice__icontains=query) | Q(source__name__icontains=query) | Q(target__name__icontains=query))
    page = Paginator(items, 25).get_page(request.GET.get("page"))
    filter_query = urlencode({k: v for k, v in {"q": query, "state": status if status in states else "", "branch": selected_branch.pk if selected_branch else ""}.items() if v})
    return render(
        request,
        "controls/home.html",
        dict(
            items=page, page=page, filter_query=filter_query, branches=permitted_branches,
            selected_branch=selected_branch, counts=counts, total_count=sum(counts.values()),
            summary=[(label, counts.get(label, 0)) for label in ("مسودة", "مقدم", "تمت المراجعة", "صادر", "قيد التنفيذ")],
            states=states, selected_state=status, query=query, training=local_training(request.user), full_admin=full_training_access(request.user),
            rights=g,
            create=g.filter(create=True, branch__is_closed=False).exists() or (company_can_submit(request.user) and Branch.objects.filter(area=applicant_company(request.user).governorate, is_closed=False).exists()),
        ),
    )


@login_required
@transaction.atomic
def edit(request, pk=None):
    g = grants(request.user).filter(create=True)
    company = applicant_company(request.user)
    if not g.exists() and not company_can_submit(request.user):
        raise PermissionDenied
    p = (
        get_object_or_404(
            available(request.user).select_for_update(),
            pk=pk,
            state__in=["مسودة", "معاد للاستكمال"],
        )
        if pk
        else Permit(author=request.user)
    )
    if pk and not can_edit_draft(p, request.user):
        raise PermissionDenied
    data = request.POST.copy() if request.method == "POST" else None
    if company and data is not None:
        side = "target" if data.get("kind") == Permit.Kind.RETURN else "source"
        data.setdefault(side, str(company.pk))
    initial = {"date": localdate(), "cartons": 0, "loose": 0} if not pk else {}
    example_lines = []
    training = local_training(request.user)
    if not pk and data is None and training and request.GET.get("example") == "1":
        from uuid import uuid4
        from django.contrib.auth.models import User
        source = User.objects.filter(username="noor", profile__establishment__isnull=False).first()
        target = User.objects.filter(username="salam", profile__establishment__isnull=False).first()
        batch = Batch.objects.filter(number="B2405", status="released").first()
        if source and target and batch:
            source, target = source.profile.establishment, target.profile.establishment
            branch = Branch.objects.filter(area=source.governorate, pk__in=g.values("branch_id"), is_closed=False).first()
            if branch:
                initial.update(branch=branch.pk, source=source.pk, target=target.pk, invoice="DEMO-" + uuid4().hex[:10].upper(),
                               driver="سائق تجريبي", vehicle="شاحنة مبردة", plate="DEMO-12", cartons=1, loose=0)
                example_lines = [dict(batch=batch.pk, qty=10)]
    f = Application(data, instance=p, initial=initial)
    if company:
        f.initial["target" if p.kind == Permit.Kind.RETURN else "source"] = company.pk
        f.fields.pop("memo")
    if data is not None and data.get("kind") != Permit.Kind.RETURN:
        p.original_invoice = p.return_reason = ""
        for key in ("original_invoice","return_reason"):
            data[key] = ""
    f.fields["branch"].queryset = (Branch.objects.filter(area=company.governorate, is_closed=False) if company else Branch.objects.filter(pk__in=g.values("branch_id"), is_closed=False)).select_related("area").order_by("area__name", "name", "pk")
    # Bound formsets must use the submitted line values, not compare extras against stale initial values.
    lines = Lines(request.POST or None, initial=([dict(batch=r["batch"], qty=declared_quantity(r)) for r in (p.lines or [])] or example_lines) if request.method != "POST" else None)
    if "preview" in request.POST:
        from .imports import parse

        try:
            if not request.FILES.get("sheet"):
                raise ValidationError("اختر ملف الأصناف")
            lines = Lines(initial=parse(request.FILES["sheet"]))
            messages.success(
                request, "تم تحميل الأصناف للمعاينة. راجعها قبل تقديم الطلب."
            )
        except ValidationError as e:
            messages.error(request, " • ".join(e.messages))
    elif request.method == "POST" and all([f.is_valid(), lines.is_valid()]):
        p.lines = [
            dict(batch=r["batch"].pk, qty=r["qty"])
            for r in lines.cleaned_data
            if r and not r.get("DELETE")
        ]
        try:
            with transaction.atomic():
                if company and p.company.pk != company.pk:
                    raise ValidationError("لا يمكنك تقديم طلب باسم شركة أخرى")
                intent = request.POST.get("intent", "submit")
                if intent == "issue" and not full_training_access(request.user, p.branch):
                    raise PermissionDenied
                save_only = intent == "save"
                if save_only:
                    validate_draft(p)
                    p.state = p.state if pk else "مسودة"
                else:
                    validate(p)
                    p.state = "مقدم"
                    p.reviewer = None
                    p.note = ""
                p.save()
                audit(request.user, ("حفظ مسودة " if save_only else "تقديم طلب ") + p.get_kind_display(), p, p.invoice)
                if intent == "issue":
                    step(request.user, p.pk, "مراجعة")
                    expiry = forms.DateField(required=False, error_messages={"invalid":"أدخل تاريخ صلاحية صحيحًا"}).clean(request.POST.get("expiry"))
                    step(request.user, p.pk, "إصدار", expires=expiry or suggested_expiry(p))
                messages.success(request, "تم إصدار التصريح التجريبي" if intent == "issue" else "تم الحفظ" if save_only else "تم تقديم الطلب للمراجعة")
            return redirect("permit", pk=p.pk)
        except ValidationError as e:
            if not pk:
                p.pk = None
                p.state = "مسودة"
            f.add_error(None, e)
        except IntegrityError:
            if not pk:
                p.pk = None
                p.state = "مسودة"
            f.add_error(None, "توجد معاملة نشطة للفاتورة نفسها")
    branch_data = {str(b.pk): str(b.area_id) for b in f.fields["branch"].queryset}
    establishment_data = {str(e.pk): {"area": str(e.governorate_id), "company": e.kind in COMPANY_KINDS, "valid": e.license_valid}
                          for e in f.fields["source"].queryset}
    return render(request, "controls/permit_edit.html", dict(form=f, lines=lines, applicant=company, p=p,
        training=training, full_admin=full_training_access(request.user), branch_data=branch_data,
        establishment_data=establishment_data, today=localdate(), expiry=request.POST.get("expiry", ""),
        title="تعديل طلب التصريح" if pk else "تصريح نقل جديد"))


@login_required
@transaction.atomic
def detail(request, pk):
    p = get_object_or_404(available(request.user).select_for_update(), pk=pk)
    if request.method == "POST":
        if request.POST.get("action") == "حذف المسودة":
            if not can_delete_draft(p, request.user):
                raise PermissionDenied
            if request.POST.get("confirmed") != "1":
                return render(request, "controls/delete_draft.html", {"p": p})
            audit(request.user, "حذف مسودة طلب نقل", p, p.invoice)
            p.delete()
            messages.success(request, "حُذفت المسودة")
            return redirect("transport")
        try:
            expires = forms.DateField(required=False).clean(request.POST.get("expires"))
            step(
                request.user,
                pk,
                request.POST.get("action"),
                request.POST.get("note", ""),
                expires,
            )
            return redirect("permit", pk=pk)
        except ValidationError as e:
            messages.error(request, " • ".join(e.messages))
    batches = Batch.objects.in_bulk([r["batch"] for r in (p.lines or [])])
    data = [(batches.get(r["batch"]) or "تشغيلة غير متاحة", declared_quantity(r)) for r in (p.lines or [])]
    flow = ["مسودة", "مقدم", "تمت المراجعة", "صادر", "قيد التنفيذ", "مكتمل التنفيذ"]
    idx = flow.index(p.state) if p.state in flow else 1 if p.state == "معاد للاستكمال" else -1
    stages = [(label, "current" if label == p.state else "done" if i < idx else "") for i,label in enumerate(flow)]
    create = grants(request.user).filter(create=True, branch__is_closed=False).exists() or company_can_submit(request.user)
    return render(
        request,
        "controls/detail.html",
        dict(
            p=p,
            rows=data, stages=stages, create=create, edit=can_edit_draft(p, request.user), delete=can_delete_draft(p, request.user),
            training=local_training(request.user), full_admin=full_training_access(request.user, p.branch),
            suggested_expiry=suggested_expiry(p), expiry_limit=expiry_limit(p), today=localdate(),
            history=AuditLog.objects.filter(
                object_type="Permit", object_id=str(p.pk)
            ).order_by("at"),
            actions=allowed(p, request.user),
            export=bool(applicant_company(request.user)) or grants(request.user).filter(branch=p.branch, export=True).exists(),
        ),
    )


def verify(request, token):
    p = get_object_or_404(Permit, token=token, number__isnull=False)
    return render(
        request,
        "controls/verify.html",
        dict(
            number=p.number,
            issuer=p.snapshot["branch"],
            expires=p.expires,
            status=(
                "منتهي"
                if p.state in ("صادر", "قيد التنفيذ") and p.expires < localdate()
                else p.state
            ),
        ),
    )


@login_required
def download(request, pk, fmt):
    p = get_object_or_404(
        available(request.user),
        pk=pk,
        state__in=["صادر", "قيد التنفيذ"],
        expires__gte=localdate(),
    )
    if not applicant_company(request.user) and not grants(request.user).filter(branch=p.branch, export=True).exists():
        raise PermissionDenied
    from .documents import generate

    if fmt == "print":
        html, mime = generate(p, fmt, request=request)
        audit(request.user, "معاينة طباعة تصريح نقل", p, p.number)
        return HttpResponse(
            html, content_type=mime, headers={"Cache-Control": "private, no-store"}
        )
    if fmt not in ("docx", "pdf"):
        raise Http404
    from .models import Copy
    from hashlib import sha256

    mime = (
        "application/pdf"
        if fmt == "pdf"
        else "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    )
    # Keep the first immutable export as an archive. Use a separate cache key
    # for the current PDF design so an old cached PDF cannot shadow it.
    from .permit_layout import LAYOUT_REVISION
    cache_format = "pd" + LAYOUT_REVISION if fmt == "pdf" else fmt
    cached = Copy.objects.filter(permit=p, fmt=cache_format).first()
    if not cached:
        try:
            content, mime = generate(p, fmt)
        except (ImportError, OSError):
            return HttpResponse(
                "مكتبات تصدير المستندات غير متاحة على هذا الجهاز. استخدم نسخة خادم الويب.",
                status=503,
            )
        cached, _ = Copy.objects.get_or_create(
            permit=p,
            fmt=cache_format,
            defaults=dict(payload=content, digest=sha256(content).hexdigest()),
        )
    content = bytes(cached.payload)
    if sha256(content).hexdigest() != cached.digest:
        return HttpResponse("تعذّر التحقق من سلامة المستند المحفوظ", status=409)
    audit(request.user, "تنزيل تصريح نقل", p, fmt)
    if fmt == "pdf":
        from .pdf_output import pdf_response, permit_filename
        from django.urls import reverse
        return pdf_response(request, content, permit_filename(p), reverse("permit", args=[pk]))
    result = HttpResponse(content, content_type=mime)
    from .pdf_output import permit_filename
    from django.utils.http import content_disposition_header
    result["Content-Disposition"] = content_disposition_header(True, permit_filename(p, fmt))
    result["Cache-Control"] = "private, no-store"
    return result
