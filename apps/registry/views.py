from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count
from django.http import HttpResponseForbidden
from django.shortcuts import redirect, render

from apps.control.perms import has_perm
from apps.core.rules import arabic_normalize
from .models import ReferenceEntry
from .reference_import import SPECS, read_reference


@login_required
def reference_directory(request):
    profile = getattr(request.user, "profile", None)
    if not profile or not profile.is_staff_role or not has_perm(request.user, "registry", "view"):
        return HttpResponseForbidden("هذه الصفحة ليست ضمن صلاحياتك.")
    can_import = bool(request.user.is_superuser or (profile.role == "admin" and has_perm(request.user, "registry", "edit")))
    if request.method == "POST":
        if not can_import:
            return HttpResponseForbidden("استيراد الدليل لمسؤول النظام فقط.")
        upload = request.FILES.get("file")
        if not upload or upload.size > 20 * 1024 * 1024 or not upload.name.lower().endswith(".xlsx"):
            messages.error(request, "اختر ملف Excel صالحًا لا يتجاوز 20 ميجابايت.")
            return redirect("portal:reference_directory")
        try:
            dataset = read_reference(upload)
            entries = [
                ReferenceEntry(category=category, source_code=code, label=label, values=values,
                               search_text=arabic_normalize(" ".join(values)))
                for category, rows in dataset.items() for code, label, values in rows
            ]
            with transaction.atomic():
                ReferenceEntry.objects.all().delete()
                ReferenceEntry.objects.bulk_create(entries, batch_size=500)
            messages.success(request, "تم استيراد الدليل المرجعي دون تعديل السجل الرسمي.")
        except (ValueError, KeyError, IndexError, OSError, TypeError):
            messages.error(request, "تعذر قراءة الملف أو التحقق من الروابط. لم يُستبدل الدليل السابق.")
        except Exception:
            messages.error(request, "تعذر استيراد الملف. لم يُستبدل الدليل السابق.")
        return redirect("portal:reference_directory")
    category = request.GET.get("category", "products")
    if category not in SPECS:
        category = "products"
    q = request.GET.get("q", "").strip()[:200]
    records = ReferenceEntry.objects.filter(category=category)
    if q:
        records = records.filter(search_text__contains=arabic_normalize(q))
    counts = {r["category"]: r["n"] for r in ReferenceEntry.objects.values("category").annotate(n=Count("id"))}
    tabs = [(key, spec[0], counts.get(key, 0)) for key, spec in SPECS.items()]
    page = Paginator(records, 40).get_page(request.GET.get("page"))
    return render(request, "portal/reference_directory.html", {
        "tabs": tabs, "category": category, "q": q, "headers": SPECS[category][1],
        "page": page, "can_import": can_import,
    })
