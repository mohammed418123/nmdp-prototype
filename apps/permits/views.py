"""شاشات تصاريح نقل الأدوية: الطلب، الأصناف، المراجعة والاعتماد، الإصدار، التحقق الميداني."""

import csv
import datetime
import io
from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Q
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.control.middleware import forbidden
from apps.control.perms import has_perm
from apps.core.models import audit
from apps.docs.engine import read_table
from apps.docs.models import IssuedDocument

from . import services as svc
from .forms import AttachForm, ImportForm, PermitForm
from .models import Driver, PermitAttachment, PermitItem, TransportPermit, Vehicle

S = TransportPermit.Status
ITEM_FIELDS = ["trade_name", "generic_name", "dosage_form", "strength", "pack", "manufacturer", "country", "reg_no", "batch_no",
               "mfg_date", "exp_date", "unit", "qty", "bonus", "note"]
MAX_ATTACH = 10 * 1024 * 1024


def facility_of(user):
    p = getattr(user, "profile", None)
    return p.establishment if p and p.is_facility_role else None


def access(view):
    """موظف لديه عرض «تصاريح النقل»، أو مستخدم منشأة (يرى طلبات منشأته فقط)."""
    @wraps(view)
    @login_required
    def inner(request, *a, **kw):
        if facility_of(request.user) is None and not has_perm(request.user, "permits", "view"):
            return forbidden(request, "permits")
        return view(request, *a, **kw)
    return inner


def get_permit(request, pk):
    p = get_object_or_404(TransportPermit.objects.select_related("sender", "receiver", "vehicle", "driver", "branch", "document"), pk=pk)
    fac = facility_of(request.user)
    if fac is not None and p.sender_id != fac.pk:
        raise Http404
    return p


def can_edit(request, p):
    if not p.editable:
        return False
    if facility_of(request.user) is not None:
        return p.status in (S.DRAFT, S.NEEDS_COMPLETION)
    return has_perm(request.user, "permits", "edit")


def base_url(request):
    from apps.docs.views import _base_url
    return _base_url(request)


@access
def permits(request):
    svc.refresh_expiry()
    fac = facility_of(request.user)
    qs = TransportPermit.objects.select_related("sender", "receiver").annotate(n=Count("items")).order_by("-created_at", "-pk")
    if fac is not None:
        qs = qs.filter(sender=fac)
    q = request.GET.get("q", "").strip()
    st = request.GET.get("st", "")
    if q:
        qs = qs.filter(Q(number__icontains=q) | Q(request_no__icontains=q) | Q(sender__name__icontains=q) |
                       Q(receiver_name__icontains=q) | Q(receiver__name__icontains=q) | Q(invoice_no__icontains=q) |
                       Q(vehicle__plate__icontains=q) | Q(driver__name__icontains=q))
    if st == "mine":
        qs = qs.filter(assigned_to=request.user)
    elif st == "todo":
        qs = qs.filter(status__in=[S.SUBMITTED, S.UNDER_REVIEW, S.AWAITING_APPROVAL])
    elif st:
        qs = qs.filter(status=st)
    counts = dict(TransportPermit.objects.filter(**({"sender": fac} if fac else {})).values_list("status").annotate(c=Count("pk")))
    if request.GET.get("export") == "csv" and (fac or has_perm(request.user, "permits", "export")):
        out = io.StringIO()
        out.write("﻿")
        w = csv.writer(out)
        w.writerow(["رقم التصريح", "رقم الطلب", "الحالة", "المرسل", "المستلم", "من", "إلى", "عدد الأصناف", "صالح حتى"])
        for p in qs:
            w.writerow([p.number, p.request_no, p.get_status_display(), p.sender.name, p.receiver_label, p.from_place, p.to_place, p.n,
                        p.valid_until or ""])
        r = HttpResponse(out.getvalue(), content_type="text/csv; charset=utf-8")
        r["Content-Disposition"] = 'attachment; filename="permits.csv"'
        return r
    page = Paginator(qs, 30).get_page(request.GET.get("page"))
    return render(request, "permits/list.html", {
        "page": page, "q": q, "st": st, "statuses": S.choices, "counts": counts, "facility": fac,
        "can_create": fac is not None or has_perm(request.user, "permits", "create")})


@access
def permit_new(request):
    fac = facility_of(request.user)
    if fac is None and not has_perm(request.user, "permits", "create"):
        return forbidden(request, "permits", "create")
    src = None
    if request.GET.get("copy"):
        src = get_permit(request, request.GET["copy"])
    if request.method == "POST":
        form = PermitForm(request.POST, facility=fac)
        if form.is_valid():
            with transaction.atomic():
                p = form.save(commit=False)
                p.created_by = request.user
                if src and request.POST.get("source"):
                    p.source = src
                p.save()
                if src and request.POST.get("copy_items"):
                    for it in src.items.all():
                        it.pk = None
                        it.permit = p
                        it.source = "copy"
                        it.save()
                svc.PermitEvent.objects.create(permit=p, user=request.user, action="create", to_status=p.status,
                                               note=f"نسخ من {src}" if src else "")
                audit(request.user, "permits.create", p, "إنشاء طلب تصريح نقل")
            messages.success(request, "حُفظ الطلب مسودة. أضف الأصناف ثم قدّمه.")
            return redirect("permits:permit_items", p.pk)
    else:
        initial = {}
        if src:
            initial = {f: getattr(src, f) for f in ["kind", "transport_mode", "use", "branch", "subject", "receiver", "receiver_name",
                                                    "receiver_address", "from_place", "to_place", "goods_type", "vehicle", "driver",
                                                    "valid_days", "sender"]}
            initial = {k: (v.pk if hasattr(v, "pk") else v) for k, v in initial.items()}
        elif fac:
            initial = {"from_place": str(fac.governorate or "")}
        form = PermitForm(initial=initial, facility=fac)
    return render(request, "permits/form.html", {"form": form, "src": src})


@access
def permit(request, pk):
    p = get_permit(request, pk)
    svc.refresh_expiry(TransportPermit.objects.filter(pk=p.pk))
    p.refresh_from_db()
    fac = facility_of(request.user)
    if request.method == "POST":
        op = request.POST.get("op", "")
        if op == "edit" and can_edit(request, p):
            form = PermitForm(request.POST, instance=p, facility=fac)
            if form.is_valid():
                form.save()
                svc.PermitEvent.objects.create(permit=p, user=request.user, action="edit", from_status=p.status, to_status=p.status,
                                               note="تعديل بيانات الطلب")
                messages.success(request, "حُفظت البيانات.")
                return redirect("permits:permit", p.pk)
            messages.error(request, "راجع الحقول المظللة.")
            return _detail(request, p, form)
        if op in svc.TRANSITIONS:
            try:
                svc.transition(request.user, p, op, note=request.POST.get("reason", ""), base_url=base_url(request),
                               days=request.POST.get("days"), place=request.POST.get("place"), final=request.POST.get("final"),
                               force=request.POST.get("force"))
                messages.success(request, f"تم: {svc.TRANSITIONS[op][3]}.")
            except svc.PermitError as e:
                messages.error(request, str(e))
            return redirect("permits:permit", p.pk)
        if op == "amend" and has_perm(request.user, "permits", "create") and p.status in p.LIVE:
            n = _copy(request, p, amendment=True)
            messages.success(request, "أُنشئ طلب تعديل رسمي. عدّل البيانات ثم قدّمه؛ يُلغى التصريح الحالي عند اعتماد التعديل.")
            return redirect("permits:permit", n.pk)
        if op == "attach":
            if not (can_edit(request, p) or (fac is None and has_perm(request.user, "permits", "edit"))):
                return forbidden(request, "permits", "edit")
            f = AttachForm(request.POST, request.FILES)
            if f.is_valid():
                up = f.cleaned_data["file"]
                if up.size > MAX_ATTACH:
                    messages.error(request, "الحد الأعلى للمرفق 10 ميجابايت.")
                else:
                    PermitAttachment.objects.create(permit=p, kind=f.cleaned_data["kind"], name=up.name[:200], data=up.read(),
                                                    mime=up.content_type or "application/octet-stream", size=up.size,
                                                    uploaded_by=request.user)
                    messages.success(request, "أُضيف المرفق.")
            return redirect("permits:permit", p.pk)
        messages.error(request, "هذا الإجراء ليس ضمن صلاحياتك.")
        return redirect("permits:permit", p.pk)
    return _detail(request, p)


def _copy(request, p, amendment=False):
    with transaction.atomic():
        n = TransportPermit.objects.get(pk=p.pk)
        n.pk = None
        n.number = n.request_no = ""
        n.status, n.status_reason = S.DRAFT, ""
        n.document = None
        n.approved_by = n.reviewed_by = None
        n.approved_at = None
        n.valid_until = None
        n.source, n.is_amendment = p, amendment
        n.created_by = request.user
        n.created_at = timezone.now()
        n.save()
        for it in p.items.all():
            it.pk = None
            it.permit = n
            it.save()
        svc.PermitEvent.objects.create(permit=n, user=request.user, action="amend" if amendment else "copy", to_status=n.status,
                                       note=f"{'تعديل رسمي' if amendment else 'نسخة'} من {p}")
        audit(request.user, "permits.amend" if amendment else "permits.copy", n, f"من {p}")
    return n


def _detail(request, p, form=None):
    fac = facility_of(request.user)
    staff = fac is None
    problems = svc.check_items(p) if staff and p.status in (S.UNDER_REVIEW, S.AWAITING_APPROVAL, S.SUBMITTED) else []
    n, total = p.totals()
    ops = svc.available_ops(request.user, p)
    return render(request, "permits/detail.html", {
        "p": p, "items": p.items.all(), "n": n, "total": total, "events": p.events.select_related("user"),
        "executions": p.executions.select_related("by"), "attachments": p.attachments.select_related("kind"),
        "ops": ops, "reason_ops": svc.NEEDS_REASON, "problems": problems, "staff": staff,
        "form": form or (PermitForm(instance=p, facility=fac) if can_edit(request, p) else None),
        "can_edit": can_edit(request, p), "attach_form": AttachForm(),
        "can_amend": staff and has_perm(request.user, "permits", "create") and p.status in p.LIVE,
        "can_pdf": bool(p.document) and (not staff or has_perm(request.user, "permits", "print")),
        "can_docx": bool(p.document) and staff and has_perm(request.user, "permits", "export"),
        "versions": IssuedDocument.objects.filter(object_type="TransportPermit", object_id=str(p.pk)),
        "copies": p.copies.all()})


@access
def permit_items(request, pk):
    p = get_permit(request, pk)
    editable = can_edit(request, p)
    if request.method == "POST":
        if not editable:
            messages.error(request, "لا يمكن تعديل أصناف طلب في هذه الحالة.")
            return redirect("permits:permit", p.pk)
        if request.POST.get("op") == "import":
            f = ImportForm(request.POST, request.FILES)
            if f.is_valid():
                try:
                    rows = read_table(f.cleaned_data["file"].read(), f.cleaned_data["file"].name)
                except Exception:  # noqa: BLE001
                    messages.error(request, "تعذرت قراءة الملف. احفظه بصيغة xlsx أو csv وحاول مجددًا.")
                    return redirect("permits:permit_items", p.pk)
                added, skipped = import_rows(p, rows, replace=f.cleaned_data["replace"])
                msg = f"أُضيف {added} صنفًا من الملف."
                if skipped:
                    msg += f" تُرك {skipped} صفًا بلا اسم صنف."
                messages.success(request, msg)
                audit(request.user, "permits.import", p, msg)
            return redirect("permits:permit_items", p.pk)
        save_items(p, request.POST)
        problems = svc.check_items(p) if facility_of(request.user) is None else []
        n, total = p.totals()
        messages.success(request, f"حُفظت الأصناف: {n} صنفًا، إجمالي الكمية {total}.")
        for pr in problems[:5]:
            messages.warning(request, pr)
        return redirect("permits:permit_items" if request.POST.get("stay") else "permits:permit", p.pk)
    return render(request, "permits/items.html", {"p": p, "items": p.items.all(), "editable": editable, "import_form": ImportForm(),
                                                  "fields": ITEM_FIELDS})


def save_items(p, post):
    """الجدول يُرسل صفوفًا مرقمة: f-<i>-<field>. الصف الذي بلا اسم تجاري يُحذف."""
    idx = sorted({k.split("-")[1] for k in post if k.startswith("f-") and k.count("-") >= 2}, key=lambda x: int(x) if x.isdigit() else 0)
    with transaction.atomic():
        p.items.all().delete()
        line = 0
        for i in idx:
            g = lambda f: post.get(f"f-{i}-{f}", "").strip()  # noqa: E731
            if not g("trade_name"):
                continue
            line += 1
            d = {f: g(f) for f in ITEM_FIELDS}
            d["product"] = int(g("product")) if g("product").isdigit() else None
            d["batch"] = int(g("batch")) if g("batch").isdigit() else None
            d["mfg_date"] = svc.parse_date(d["mfg_date"])
            d["exp_date"] = svc.parse_date(d["exp_date"])
            d["qty"], d["bonus"] = svc.to_int(d["qty"]), svc.to_int(d["bonus"])
            src = g("source") or "manual"
            d = svc.enrich_item(d)
            PermitItem.objects.create(permit=p, line=line, product_id=d.pop("product", None), batch_id=d.pop("batch", None),
                                      source=src[:12], **{k: v for k, v in d.items() if k in ITEM_FIELDS})


def import_rows(p, rows, replace=False):
    if not rows:
        return 0, 0
    idx = svc.map_headers(rows[0])
    if "trade_name" not in idx:
        idx = {f: i for i, f in enumerate(ITEM_FIELDS)}  # بلا عناوين: نفس ترتيب أعمدة الكشف
        body = rows
    else:
        body = rows[1:]
    added = skipped = 0
    with transaction.atomic():
        if replace:
            p.items.all().delete()
        line = p.items.count()
        for r in body:
            cell = lambda k: (str(r[idx[k]]).strip() if k in idx and idx[k] < len(r) and r[idx[k]] is not None else "")  # noqa: E731
            if not cell("trade_name"):
                skipped += 1 if any(str(x).strip() for x in r) else 0
                continue
            d = {f: cell(f) for f in ITEM_FIELDS}
            d["mfg_date"], d["exp_date"] = svc.parse_date(d["mfg_date"]), svc.parse_date(d["exp_date"])
            d["qty"], d["bonus"] = svc.to_int(d["qty"]), svc.to_int(d["bonus"])
            d = svc.enrich_item(d)
            line += 1
            PermitItem.objects.create(permit=p, line=line, product_id=d.pop("product", None), batch_id=d.pop("batch", None),
                                      source="import", **{k: v for k, v in d.items() if k in ITEM_FIELDS})
            added += 1
    return added, skipped


@access
def permit_lookup(request):
    """للإكمال التلقائي في جدول الأصناف وبيانات الطلب."""
    from apps.registry.models import Product
    from apps.supply.models import Batch
    kind = request.GET.get("k", "")
    q = request.GET.get("q", "").strip()
    if kind == "product":
        qs = Product.objects.select_related("substance", "site__manufacturer").filter(
            Q(trade_name__icontains=q) | Q(reg_no__icontains=q) | Q(gtin__icontains=q) | Q(substance__name__icontains=q))[:12]
        return JsonResponse({"results": [svc.product_info(x) for x in qs]})
    if kind == "batch":
        qs = Batch.objects.filter(product_id=request.GET.get("product") or 0, number__icontains=q)[:12]
        return JsonResponse({"results": [{"batch": b.pk, "batch_no": b.number, "mfg_date": b.mfg_date.isoformat() if b.mfg_date else "",
                                          "exp_date": b.exp_date.isoformat() if b.exp_date else "", "status": b.get_status_display()}
                                         for b in qs]})
    if kind == "gs1":
        g = svc.parse_gs1(q)
        out = {"parsed": g}
        prod = Product.objects.select_related("substance", "site__manufacturer").filter(gtin=g.get("gtin")).first() if g.get("gtin") else None
        if prod:
            out["item"] = svc.product_info(prod)
            b = Batch.objects.filter(product=prod, number=g.get("batch", "")).first() if g.get("batch") else None
            out["item"].update({"batch_no": g.get("batch", ""), "exp_date": g.get("exp_date", "")})
            if b:
                out["item"].update({"batch": b.pk, "mfg_date": b.mfg_date.isoformat() if b.mfg_date else "",
                                    "exp_date": b.exp_date.isoformat() if b.exp_date else out["item"]["exp_date"]})
        return JsonResponse(out)
    if kind == "vehicle":
        v = Vehicle.objects.filter(plate__iexact=q).first()
        return JsonResponse({"vehicle": v and {"pk": v.pk, "kind": str(v.kind or ""), "color": v.color}})
    if kind == "driver":
        d = Driver.objects.filter(id_no=q).first()
        return JsonResponse({"driver": d and {"pk": d.pk, "name": d.name, "phone": d.phone}})
    return JsonResponse({"results": []})


@access
def permit_doc(request, pk, fmt):
    p = get_permit(request, pk)
    d = p.document
    if request.GET.get("v"):
        d = get_object_or_404(IssuedDocument, pk=request.GET["v"], object_type="TransportPermit", object_id=str(p.pk))
    if not d:
        raise Http404
    staff = facility_of(request.user) is None
    if fmt == "pdf":
        if staff and not has_perm(request.user, "permits", "print"):
            return forbidden(request, "permits", "print")
        data, ctype = bytes(d.pdf), "application/pdf"
    elif fmt == "docx":
        if not staff or not has_perm(request.user, "permits", "export"):
            return forbidden(request, "permits", "export")
        data, ctype = bytes(d.docx), "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    else:
        raise Http404
    audit(request.user, f"permits.download.{fmt}", p, f"تنزيل {d.number}")
    r = HttpResponse(data, content_type=ctype)
    safe = d.number.replace("/", "-")
    import os
    from django.utils.http import content_disposition_header
    r["Content-Disposition"] = content_disposition_header(fmt != "pdf" or os.environ.get("NMDP_ANDROID") == "1", f"permit-{safe}.{fmt}")
    r["Content-Length"] = str(len(data))
    r["Cache-Control"] = "private, no-store"
    return r


@access
def permit_attachment(request, pk, att):
    p = get_permit(request, pk)
    a = get_object_or_404(PermitAttachment, pk=att, permit=p)
    if request.method == "POST":
        if not can_edit(request, p):
            return forbidden(request, "permits", "edit")
        a.delete()
        messages.success(request, "حُذف المرفق.")
        return redirect("permits:permit", p.pk)
    r = HttpResponse(bytes(a.data), content_type=a.mime)
    r["Content-Disposition"] = f'attachment; filename="{a.name}"'
    return r


@login_required
def permit_verify_staff(request):
    """للمفتش ونقاط التفتيش: البحث برقم التصريح أو رمز QR، ورؤية التفاصيل كاملة، وتسجيل المرور."""
    if not has_perm(request.user, "permits", "view"):
        return forbidden(request, "permits")
    q = request.GET.get("q", "").strip()
    p = None
    if q:
        token = q.rstrip("/").split("/v/")[-1]
        doc = IssuedDocument.objects.filter(Q(token=token) | Q(number=q), object_type="TransportPermit").first()
        if doc:
            p = TransportPermit.objects.filter(pk=doc.object_id).first()
        p = p or TransportPermit.objects.filter(Q(number=q) | Q(request_no=q)).first()
        if p:
            svc.refresh_expiry(TransportPermit.objects.filter(pk=p.pk))
            p.refresh_from_db()
            audit(request.user, "permits.verify", p, "تحقق ميداني")
    live = svc.public_status(p.pk) if p else None
    return render(request, "permits/verify_staff.html", {
        "q": q, "p": p, "live": live, "items": p.items.all() if p else [],
        "can_check": p is not None and svc.can_do(request.user, p, "execute")})


@login_required
def vehicles(request):
    fac = facility_of(request.user)
    if fac is None and not has_perm(request.user, "permits", "view"):
        return forbidden(request, "permits")
    can_manage = fac is not None or has_perm(request.user, "permits", "edit")
    if request.method == "POST" and can_manage:
        obj = request.POST.get("obj")
        pk = request.POST.get("pk")
        model = Vehicle if obj == "vehicle" else Driver
        qs = model.objects.all()
        if fac is not None:
            qs = qs.filter(owner=fac) if model is Vehicle else qs.filter(establishment=fac)
        x = get_object_or_404(qs, pk=pk)
        x.active = not x.active
        x.save(update_fields=["active"])
        audit(request.user, "permits.vehicles", x, "تفعيل" if x.active else "إيقاف")
        return redirect("permits:vehicles")
    vs, ds = Vehicle.objects.select_related("kind", "owner"), Driver.objects.select_related("establishment")
    if fac is not None:
        vs, ds = vs.filter(owner=fac), ds.filter(establishment=fac)
    return render(request, "permits/vehicles.html", {"vehicles": vs, "drivers": ds, "can_manage": can_manage})


# ---------------- واجهة برمجية بنفس قيود الشاشات ----------------

def api_auth(view):
    @wraps(view)
    def inner(request, *a, **kw):
        if not request.user.is_authenticated:
            return JsonResponse({"error": "سجّل الدخول أولًا."}, status=401)
        if facility_of(request.user) is None and not has_perm(request.user, "permits", "view"):
            return JsonResponse({"error": "عرض تصاريح النقل ليس من صلاحياتك."}, status=403)
        return view(request, *a, **kw)
    return inner


def _api_permit(p):
    n, total = p.totals()
    return {"id": p.pk, "number": p.number, "request_no": p.request_no, "status": p.status, "status_name": p.get_status_display(),
            "sender": p.sender.name, "receiver": p.receiver_label, "from": p.from_place, "to": p.to_place, "items": n, "total_qty": total,
            "valid_until": p.valid_until.isoformat() if p.valid_until else None}


@api_auth
def api_list(request):
    fac = facility_of(request.user)
    qs = TransportPermit.objects.select_related("sender", "receiver")
    if fac is not None:
        qs = qs.filter(sender=fac)
    return JsonResponse({"results": [_api_permit(p) for p in qs[:200]]})


@api_auth
@require_POST
def api_action(request, pk, op):
    try:
        p = get_permit(request, pk)
    except Http404:
        return JsonResponse({"error": "غير موجود."}, status=404)
    if op not in svc.TRANSITIONS:
        return JsonResponse({"error": "إجراء غير معروف."}, status=400)
    try:
        p = svc.transition(request.user, p, op, note=request.POST.get("reason", ""), base_url=base_url(request),
                           days=request.POST.get("days"), place=request.POST.get("place"), final=request.POST.get("final"))
    except svc.PermitError as e:
        return JsonResponse({"error": str(e)}, status=403)
    return JsonResponse(_api_permit(p))
