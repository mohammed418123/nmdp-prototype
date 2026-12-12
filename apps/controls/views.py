import base64, io
from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.http import HttpResponse, Http404
from django.shortcuts import get_object_or_404, render, redirect
from django.utils.timezone import localdate
from apps.core.models import audit, AuditLog
from apps.supply.models import Batch
from .models import Office, Branch, Permit
from .service import grants, available, allowed, step, validate, applicant_company, company_can_submit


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
    return render(
        request, "controls/form.html", dict(form=f, title="هوية الهيئة وإعدادات النظام")
    )


class Application(forms.ModelForm):
    kind = forms.ChoiceField(label="نوع الطلب", choices=Permit.Kind.choices, required=False, initial=Permit.Kind.SALE)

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
    qty = forms.IntegerField(label="العبوات", min_value=1)
    bonus = forms.IntegerField(label="بونص", min_value=0, required=False)


Lines = forms.formset_factory(
    Line, extra=1, can_delete=True, max_num=200, validate_max=True
)


@login_required
def home(request):
    g = grants(request.user)
    if not g.exists() and not request.user.is_superuser and not applicant_company(request.user):
        raise PermissionDenied
    return render(
        request,
        "controls/home.html",
        dict(
            items=available(request.user).order_by("-id"),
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
            author=request.user,
            state="معاد للاستكمال",
        )
        if pk
        else Permit(author=request.user)
    )
    data = request.POST.copy() if request.method == "POST" else None
    if company and data is not None:
        side = "target" if data.get("kind") == Permit.Kind.RETURN else "source"
        data.setdefault(side, str(company.pk))
    f = Application(data, instance=p)
    if company:
        f.initial["target" if p.kind == Permit.Kind.RETURN else "source"] = company.pk
        f.fields.pop("memo")
    if data is not None and data.get("kind") != Permit.Kind.RETURN:
        p.original_invoice = p.return_reason = ""
        for key in ("original_invoice","return_reason"):
            data[key] = ""
    f.fields["branch"].queryset = (Branch.objects.filter(area=company.governorate, is_closed=False) if company else Branch.objects.filter(pk__in=g.values("branch_id"), is_closed=False))
    lines = Lines(request.POST or None, initial=p.lines or [])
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
    elif f.is_valid() and lines.is_valid():
        p.lines = [
            dict(batch=r["batch"].pk, qty=r["qty"], bonus=r["bonus"] or 0)
            for r in lines.cleaned_data
            if r and not r.get("DELETE")
        ]
        try:
            with transaction.atomic():
                if company and p.company.pk != company.pk:
                    raise ValidationError("لا يمكنك تقديم طلب باسم شركة أخرى")
                validate(p)
                p.state = "مقدم"
                p.note = ""
                p.save()
                audit(request.user, "تقديم طلب " + p.get_kind_display(), p, p.invoice)
            return redirect("permit", pk=p.pk)
        except ValidationError as e:
            f.add_error(None, e)
        except IntegrityError:
            f.add_error(None, "توجد معاملة نشطة للفاتورة نفسها")
    return render(
        request, "controls/form.html", dict(form=f, lines=lines, applicant=company, title="طلب تصريح نقل أو رجوع بضاعة")
    )


@login_required
def detail(request, pk):
    p = get_object_or_404(available(request.user), pk=pk)
    if request.method == "POST":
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
    data = [(Batch.objects.get(pk=r["batch"]), r["qty"], r["bonus"]) for r in p.lines]
    return render(
        request,
        "controls/detail.html",
        dict(
            p=p,
            rows=data,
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
    cached = Copy.objects.filter(permit=p, fmt=fmt).first()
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
            fmt=fmt,
            defaults=dict(payload=content, digest=sha256(content).hexdigest()),
        )
    content = bytes(cached.payload)
    if sha256(content).hexdigest() != cached.digest:
        return HttpResponse("تعذّر التحقق من سلامة المستند المحفوظ", status=409)
    audit(request.user, "تنزيل تصريح نقل", p, fmt)
    if fmt == "pdf":
        from .pdf_output import pdf_response
        from django.urls import reverse
        return pdf_response(request, content, f"transport-{pk}.pdf", reverse("permit", args=[pk]))
    result = HttpResponse(content, content_type=mime)
    result["Content-Disposition"] = f'attachment; filename="transport-{pk}.{fmt}"'
    result["Cache-Control"] = "private, no-store"
    return result
