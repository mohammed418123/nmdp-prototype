from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Count
from django.http import HttpResponseForbidden
from django.shortcuts import redirect, render

from apps.control.perms import has_perm
from apps.core.rules import arabic_normalize
from .models import ReferenceEntry
from .reference_import import SPECS, read_reference
from . import reference_sync as sync


@login_required
def reference_directory(request, sync_only=False):
    profile = getattr(request.user, "profile", None)
    if not profile or not profile.is_staff_role or not has_perm(request.user, "registry", "view"):
        return HttpResponseForbidden("هذه الصفحة ليست ضمن صلاحياتك.")
    can_import = bool(request.user.is_superuser or (profile.role == "admin" and has_perm(request.user, "registry", "edit")))
    if sync_only and not can_import:
        return HttpResponseForbidden("المزامنة وتحديث البيانات لمسؤول النظام فقط.")
    if request.method == "POST":
        if not can_import:
            return HttpResponseForbidden("استيراد الدليل لمسؤول النظام فقط.")
        action = request.POST.get("action", "import")
        try:
            if action == "save_read_key":
                sync.set_read_key(request.POST.get("read_key", ""))
                messages.success(request, "تم حفظ إعداد المزامنة لهذا الجهاز.")
            elif action == "clear_read_key":
                sync.clear_read_key()
                messages.success(request, "أوقفت المزامنة لهذا الجهاز دون حذف الدليل.")
            elif action in ("pull", "force_pull"):
                force = action == "force_pull" and request.POST.get("confirm_replace") == "1"
                if action == "force_pull" and not force:
                    raise sync.SyncError("يلزم تأكيد استبدال النسخة المحلية.")
                changed = sync.pull(force=force)
                messages.success(request, "تم تنزيل الدليل المركزي." if changed else "الدليل المحلي محدث.")
            elif action == "publish":
                sync.publish(request.POST.get("write_key", "").strip())
                messages.success(request, "تم نشر الدليل المرجعي المركزي.")
            elif action == "import":
                upload = request.FILES.get("file")
                if not upload or upload.size > 20 * 1024 * 1024 or not upload.name.lower().endswith(".xlsx"):
                    raise sync.SyncError("اختر ملف Excel صالحًا لا يتجاوز 20 ميجابايت.")
                sync.replace_local(read_reference(upload))
                messages.success(request, "تم استيراد الدليل المحلي. لا يتم نشره تلقائيًا.")
            else:
                raise sync.SyncError("إجراء غير معروف.")
        except sync.SyncError as exc:
            messages.error(request, str(exc))
        except Exception:
            messages.error(request, "تعذر إتمام العملية. لم تُستبدل البيانات المحلية بملف ناقص.")
        return redirect("portal:reference_sync" if sync_only else "portal:reference_directory")
    if sync_only:
        return render(request, "portal/reference_directory.html", {
            "sync_only": True, "can_import": can_import,
            "sync_state": sync.state(), "sync_configured": bool(sync.read_key()),
        })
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
        "sync_state": sync.state(), "sync_configured": bool(sync.read_key()),
    })
