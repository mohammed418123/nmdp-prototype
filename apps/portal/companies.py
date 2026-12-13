"""الشركات المصنعة والأصناف التابعة لكل شركة: عرض وبحث وإضافة شركة وموقع تصنيع وصنف.

الصنف الجديد يدخل السجل «قيد التسجيل»؛ اعتماده ورقم تسجيله يبقيان عبر مسار التسجيل المعتاد.
"""

from datetime import date

from django import forms
from django.contrib import messages
from django.db.models import Count, Q
from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render

from apps.control.perms import has_perm
from apps.core.models import Establishment
from apps.core.rules import arabic_normalize
from apps.registry.models import ActiveSubstance, Manufacturer, ManufacturingSite, Product

from .views import staff_only


class CompanyForm(forms.ModelForm):
    class Meta:
        model = Manufacturer
        fields = ["name", "country", "agent", "registered_on", "registration_expiry"]
        widgets = {"registered_on": forms.DateInput(attrs={"type": "date"}),
                   "registration_expiry": forms.DateInput(attrs={"type": "date"})}

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.fields["agent"].queryset = Establishment.objects.order_by("name")
        self.fields["agent"].help_text = "المنشأة المحلية الوكيلة لهذه الشركة"

    def clean(self):
        d = super().clean()
        a, b = d.get("registered_on"), d.get("registration_expiry")
        if a and b and b <= a:
            self.add_error("registration_expiry", "تاريخ الانتهاء يجب أن يكون بعد تاريخ التسجيل.")
        name = (d.get("name") or "").strip()
        if name:
            same = Manufacturer.objects.filter(name__iexact=name, country=d.get("country") or "")
            if self.instance.pk:
                same = same.exclude(pk=self.instance.pk)
            if same.exists():
                self.add_error("name", "هذه الشركة مسجلة من قبل بنفس البلد.")
        return d


class SiteForm(forms.ModelForm):
    class Meta:
        model = ManufacturingSite
        fields = ["name", "city", "gmp_expiry"]
        widgets = {"gmp_expiry": forms.DateInput(attrs={"type": "date"})}


class ItemForm(forms.ModelForm):
    substance_name = forms.CharField(label="المادة الفعالة", max_length=120,
                                     help_text="اكتب الاسم العلمي؛ تُضاف للمواد الفعالة إن لم تكن موجودة")

    class Meta:
        model = Product
        fields = ["trade_name", "strength", "form", "pack", "site", "gtin", "dispense", "shelf_life_months", "storage"]

    def __init__(self, company, *a, **kw):
        super().__init__(*a, **kw)
        self.company = company
        self.fields["site"].queryset = company.sites.order_by("name")
        self.fields["site"].empty_label = None
        self.fields["gtin"].required = False
        self.fields["gtin"].help_text = "الباركود (اختياري)"
        order = ["trade_name", "substance_name", "strength", "form", "pack", "site", "gtin", "dispense",
                 "shelf_life_months", "storage"]
        self.order_fields(order)

    def clean_gtin(self):
        g = (self.cleaned_data.get("gtin") or "").strip()
        if not g:
            return None
        if not g.isdigit() or len(g) not in (8, 12, 13, 14):
            raise forms.ValidationError("الباركود أرقام فقط بطول 8 أو 12 أو 13 أو 14.")
        if Product.objects.filter(gtin=g).exists():
            raise forms.ValidationError("هذا الباركود مسجل لصنف آخر.")
        return g

    def clean(self):
        d = super().clean()
        name, strength, form = d.get("trade_name"), d.get("strength"), d.get("form")
        if name and strength and form and Product.objects.filter(
                site__manufacturer=self.company, trade_name__iexact=name.strip(), strength__iexact=strength.strip(),
                form__iexact=form.strip()).exists():
            self.add_error("trade_name", "هذا الصنف بنفس التركيز والشكل موجود لدى الشركة.")
        return d

    def save(self, commit=True):
        p = super().save(commit=False)
        sname = self.cleaned_data["substance_name"].strip()
        sub = ActiveSubstance.objects.filter(name__iexact=sname).first() or ActiveSubstance.objects.create(name=sname)
        p.substance = sub
        p.agent = self.company.agent
        p.status = Product.Status.UNDER_REVIEW
        if commit:
            p.save()
        return p


def _may(request, action):
    return has_perm(request.user, "registry", action)


def _expiry(m):
    if not m.registration_expiry:
        return "", "بلا تاريخ انتهاء"
    days = (m.registration_expiry - date.today()).days
    if days < 0:
        return "bad", f"منتهٍ منذ {m.registration_expiry:%Y/%m/%d}"
    if days <= 60:  # لائحة 333 م16: يُجدد خلال ستين يومًا من انتهائه
        return "warn", f"ينتهي {m.registration_expiry:%Y/%m/%d}"
    return "ok", f"ساري حتى {m.registration_expiry:%Y/%m/%d}"


@staff_only()
def companies(request):
    q = request.GET.get("q", "").strip()
    qs = Manufacturer.objects.select_related("agent").annotate(
        items=Count("sites__product", distinct=True),
        registered=Count("sites__product", filter=Q(sites__product__status=Product.Status.REGISTERED), distinct=True),
        site_count=Count("sites", distinct=True)).order_by("name")
    if q:
        nq = arabic_normalize(q)
        ids = set(Product.objects.filter(search_text__contains=nq).values_list("site__manufacturer", flat=True))
        qs = qs.filter(Q(name__icontains=q) | Q(country__icontains=q) | Q(agent__name__icontains=q) | Q(pk__in=ids))
    rows = []
    for m in qs:
        tone, text = _expiry(m)
        rows.append({"m": m, "tone": tone, "text": text})
    return render(request, "portal/companies.html", {"rows": rows, "q": q, "can_add": _may(request, "create")})


@staff_only()
def company(request, pk):
    m = get_object_or_404(Manufacturer.objects.select_related("agent"), pk=pk)
    items = Product.objects.filter(site__manufacturer=m).select_related("substance", "site").prefetch_related("prices")
    status = request.GET.get("status", "")
    if status in Product.Status.values:
        items = items.filter(status=status)
    q = request.GET.get("q", "").strip()
    if q:
        items = items.filter(search_text__contains=arabic_normalize(q))
    can_add, can_edit = _may(request, "create"), _may(request, "edit")
    item_form = site_form = None
    if request.method == "POST":
        if not can_add:
            return HttpResponseForbidden("إضافة الأصناف ومواقع التصنيع ليست من صلاحياتك.")
        if request.POST.get("action") == "site":
            site_form = SiteForm(request.POST)
            if site_form.is_valid():
                s = site_form.save(commit=False)
                s.manufacturer = m
                s.save()
                messages.success(request, f"أُضيف موقع التصنيع «{s.name}».")
                return redirect("portal:company", m.pk)
        else:
            item_form = ItemForm(m, request.POST)
            if not m.sites.exists():
                messages.error(request, "أضف موقع تصنيع للشركة أولًا، فكل صنف يُسجَّل على موقع.")
            elif item_form.is_valid():
                p = item_form.save()
                messages.success(request, f"أُضيف الصنف «{p}» قيد التسجيل.")
                return redirect("portal:company", m.pk)
    counts = dict(Product.objects.filter(site__manufacturer=m).values_list("status").annotate(n=Count("id")))
    tone, text = _expiry(m)
    return render(request, "portal/company.html", {
        "m": m, "items": items.order_by("trade_name"), "sites": m.sites.order_by("name"), "tone": tone, "text": text,
        "statuses": [(v, lbl, counts.get(v, 0)) for v, lbl in Product.Status.choices], "status": status, "q": q,
        "total": sum(counts.values()), "can_add": can_add, "can_edit": can_edit,
        "item_form": item_form or (ItemForm(m) if can_add else None),
        "site_form": site_form or (SiteForm() if can_add else None),
        "open_form": request.method == "POST",
    })


@staff_only()
def company_edit(request, pk=None):
    m = get_object_or_404(Manufacturer, pk=pk) if pk else None
    if not _may(request, "edit" if m else "create"):
        return HttpResponseForbidden("تعديل بيانات الشركات ليس من صلاحياتك." if m else "إضافة الشركات ليست من صلاحياتك.")
    form = CompanyForm(request.POST or None, instance=m)
    if request.method == "POST" and form.is_valid():
        m = form.save()
        messages.success(request, f"حُفظت بيانات الشركة «{m.name}».")
        return redirect("portal:company", m.pk)
    return render(request, "portal/company_form.html", {"form": form, "m": m})
