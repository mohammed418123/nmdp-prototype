"""الشركات المحلية ومصانعها (في الخارج أو الداخل) والأصناف التابعة لكل مصنع.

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
        self.fields["agent"].help_text = "الشركة المحلية الوكيلة أو المستوردة"
        self.fields["name"].label = "اسم المصنع أو الشركة المصنعة"
        self.fields["registered_on"].label = "تاريخ تسجيل المصنع لدى الهيئة"
        self.fields["registration_expiry"].label = "انتهاء تسجيل المصنع"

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
                self.add_error("name", "هذا المصنع مسجل من قبل بنفس البلد.")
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
            self.add_error("trade_name", "هذا الصنف بنفس التركيز والشكل موجود لدى المصنع.")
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


LOCAL_KINDS = ("agent", "importer", "manufacturer")
HOME_COUNTRY = "اليمن"


def _local_companies():
    return Establishment.objects.filter(Q(kind__in=LOCAL_KINDS) | Q(principals__isnull=False)).distinct()


@staff_only()
def companies(request):
    """الشركات المحلية (وكيل أو مستورد أو مصنع محلي)، ولكل منها مصانعها في الخارج أو الداخل وأصنافها."""
    q = request.GET.get("q", "").strip()
    qs = _local_companies().select_related("governorate").annotate(
        factories=Count("principals", distinct=True),
        abroad=Count("principals", filter=~Q(principals__country=HOME_COUNTRY), distinct=True),
        items=Count("products", distinct=True),
        registered=Count("products", filter=Q(products__status=Product.Status.REGISTERED), distinct=True),
    ).order_by("name")
    if q:
        nq = arabic_normalize(q)
        by_item = set(Product.objects.filter(search_text__contains=nq).values_list("agent", flat=True))
        by_factory = set(Manufacturer.objects.filter(Q(name__icontains=q) | Q(country__icontains=q)).values_list("agent", flat=True))
        qs = qs.filter(Q(name__icontains=q) | Q(pk__in=by_item | by_factory))
    return render(request, "portal/companies.html", {"rows": qs, "q": q})


@staff_only()
def company(request, pk):
    """شركة محلية: مصانعها (خارجية أو محلية)، وتحت كل مصنع أصنافه التي تستوردها أو تمثلها الشركة."""
    e = get_object_or_404(_local_companies().select_related("governorate"), pk=pk)
    q = request.GET.get("q", "").strip()
    items = Product.objects.filter(agent=e).select_related("substance", "site__manufacturer").prefetch_related("prices")
    if q:
        items = items.filter(search_text__contains=arabic_normalize(q))
    by_factory = {}
    for p in items.order_by("trade_name"):
        by_factory.setdefault(p.site.manufacturer_id, []).append(p)
    factories = list(Manufacturer.objects.filter(Q(agent=e) | Q(pk__in=by_factory.keys())).distinct().order_by("name"))
    groups = []
    for m in factories:
        tone, text = _expiry(m)
        groups.append({"m": m, "items": by_factory.get(m.pk, []), "tone": tone, "text": text,
                       "abroad": m.country != HOME_COUNTRY, "sites": m.sites.count()})
    if q:
        groups = [g for g in groups if g["items"] or q in g["m"].name]
    can_add = _may(request, "create")
    form = None
    if request.method == "POST":
        if not can_add:
            return HttpResponseForbidden("إضافة المصانع ليست من صلاحياتك.")
        data = request.POST.copy()
        data["agent"] = str(e.pk)  # المصنع يُضاف تحت هذه الشركة دائمًا
        form = CompanyForm(data)
        if form.is_valid():
            m = form.save()
            messages.success(request, f"أُضيف المصنع «{m.name}» إلى {e.name}. أضف موقع التصنيع ثم الأصناف.")
            return redirect("portal:factory", m.pk)
    if can_add and form is None:
        form = CompanyForm(initial={"agent": e.pk, "country": ""})
    if form is not None:
        form.fields["agent"].widget = forms.HiddenInput()
    return render(request, "portal/company.html", {
        "e": e, "groups": groups, "q": q, "can_add": can_add, "form": form, "open_form": request.method == "POST",
        "abroad": sum(1 for g in groups if g["abroad"]), "local": sum(1 for g in groups if not g["abroad"]),
        "total": sum(len(g["items"]) for g in groups)})


@staff_only()
def factory(request, pk):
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
                return redirect("portal:factory", m.pk)
        else:
            item_form = ItemForm(m, request.POST)
            if not m.sites.exists():
                messages.error(request, "أضف موقع تصنيع للشركة أولًا، فكل صنف يُسجَّل على موقع.")
            elif item_form.is_valid():
                p = item_form.save()
                messages.success(request, f"أُضيف الصنف «{p}» قيد التسجيل.")
                return redirect("portal:factory", m.pk)
    counts = dict(Product.objects.filter(site__manufacturer=m).values_list("status").annotate(n=Count("id")))
    tone, text = _expiry(m)
    return render(request, "portal/factory.html", {
        "m": m, "items": items.order_by("trade_name"), "sites": m.sites.order_by("name"), "tone": tone, "text": text,
        "statuses": [(v, lbl, counts.get(v, 0)) for v, lbl in Product.Status.choices], "status": status, "q": q,
        "total": sum(counts.values()), "can_add": can_add, "can_edit": can_edit,
        "item_form": item_form or (ItemForm(m) if can_add else None),
        "site_form": site_form or (SiteForm() if can_add else None),
        "open_form": request.method == "POST",
    })


@staff_only()
def factory_edit(request, pk):
    m = get_object_or_404(Manufacturer, pk=pk)
    if not _may(request, "edit"):
        return HttpResponseForbidden("تعديل بيانات المصانع ليس من صلاحياتك.")
    form = CompanyForm(request.POST or None, instance=m)
    if request.method == "POST" and form.is_valid():
        m = form.save()
        messages.success(request, f"حُفظت بيانات المصنع «{m.name}».")
        return redirect("portal:factory", m.pk)
    return render(request, "portal/factory_form.html", {"form": form, "m": m})
