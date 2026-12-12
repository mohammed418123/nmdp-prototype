"""إدارة النماذج والمستندات الرسمية، والمستندات الصادرة، وصفحة التحقق العامة."""

import os

from django.contrib import messages
from django.db.models import Count, Q
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.control.models import GeneralSettings
from apps.control.views import can, need
from apps.control.middleware import forbidden
from apps.core.models import audit

from . import engine
from .models import DocTemplate, DocType, IssuedDocument
from .render import base_context, parse_spec, render as render_doc, word_template

SAMPLE_ITEMS = [
    {"trade_name": "باراسيتامول 500", "generic_name": "Paracetamol", "dosage_form": "أقراص", "strength": "500 mg", "pack": "20 قرص",
     "manufacturer": "شركة تجريبية للأدوية", "country": "الأردن", "reg_no": "REG-TEST-001", "batch": "B2401", "mfg_date": "2026/01/10",
     "exp_date": "2028/01/09", "unit": "علبة", "qty": 500, "bonus": 50, "total": 550, "note": ""},
    {"trade_name": "أموكسيسيلين 250", "generic_name": "Amoxicillin", "dosage_form": "معلق", "strength": "250 mg/5 ml", "pack": "100 مل",
     "manufacturer": "مصنع تجريبي", "country": "مصر", "reg_no": "REG-TEST-002", "batch": "A1187", "mfg_date": "2026/03/01",
     "exp_date": "2027/08/31", "unit": "عبوة", "qty": 300, "bonus": 0, "total": 300, "note": "يحفظ دون 25°"},
]


def sample_context(dt, base_url):
    """بيانات تجريبية لمعاينة القالب (لا أسماء أو أختام حقيقية)."""
    from apps.control.models import Branch
    g = GeneralSettings.get()
    ctx = base_context(doc_type=dt, number="SAMPLE/2026/000001", token="sample", base_url=base_url, branch=Branch.objects.first())
    items = SAMPLE_ITEMS * 3
    addressees = [tuple((x.split("|") + ["المحترم"])[:2]) for x in g["permit_addressees"].splitlines() if x.strip()]
    ctx.update({
        "permit": {"subject": "نقل أدوية", "goods_type": "أدوية", "from_place": "صنعاء", "to_place": "عدن", "cartons": 40,
                   "items_count": len(items), "total_qty": sum(i["total"] for i in items), "first_item": items[0]["trade_name"],
                   "last_item": items[-1]["trade_name"], "invoice_no": "INV-TEST-55", "invoice_date": "2026/12/10",
                   "valid_days": g["permit_valid_days"], "valid_until": "2026/12/17", "conditions": g["permit_conditions"],
                   "notes_text": g["permit_notes"], "addressees": addressees},
        "sender": {"name": "شركة تجريبية لتوزيع الأدوية", "license_no": "LIC-TEST-1"}, "receiver": {"name": "صيدلية تجريبية"},
        "driver": {"name": "سائق تجريبي", "id_no": "0000000"}, "vehicle": {"kind": "شاحنة صغيرة", "plate": "تجريبي 1234"},
        "items": items, "establishment": {"name": "منشأة تجريبية"}, "product": {"trade_name": "صنف تجريبي"},
    })
    return ctx


def _base_url(request):
    return GeneralSettings.get().get("public_url") or request.build_absolute_uri("/")


@need("documents")
def templates(request):
    rows = DocType.objects.annotate(n_tpl=Count("templates"), n_issued=Count("issued", distinct=True),
                                    n_draft=Count("templates", filter=Q(templates__status="draft"), distinct=True))
    return render(request, "docs/templates.html", {"rows": rows})


@need("documents")
def doc_type(request, pk):
    dt = get_object_or_404(DocType, pk=pk)
    if request.method == "POST":
        op = request.POST.get("op")
        if op == "spec":
            if not can(request, "documents", "templates"):
                return forbidden(request, "documents", "templates")
            before = dt.fields_hint
            dt.fields_hint = request.POST.get("fields_hint", "")
            dt.landscape = bool(request.POST.get("landscape"))
            dt.save()
            audit(request.user, "documents.spec", dt, f"تعديل حقول {dt.name}: قبل «{before[:300]}» بعد «{dt.fields_hint[:300]}»")
            messages.success(request, "حُفظت حقول المستند. المعاينة بالأسفل.")
        elif op == "upload":
            if not can(request, "documents", "templates"):
                return forbidden(request, "documents", "templates")
            f = request.FILES.get("file")
            if not f or f.size > 10 * 1024 * 1024:
                messages.error(request, "اختر ملفًا لا يزيد على 10 ميغابايت.")
                return redirect("docs:doc_type", pk=pk)
            data = f.read()
            name = f.name.lower()
            if name.endswith(".docx") and data[:2] == b"PK":
                kind = DocTemplate.Kind.DOCX
                try:
                    found = engine.docx_placeholders(data)
                except Exception:
                    messages.error(request, "تعذرت قراءة ملف Word.")
                    return redirect("docs:doc_type", pk=pk)
            elif name.endswith((".pdf", ".png", ".jpg", ".jpeg")):
                kind, found = DocTemplate.Kind.REFERENCE, []
            else:
                messages.error(request, "الملفات المقبولة: Word (.docx) للقالب، أو PDF وصور للمرجعية.")
                return redirect("docs:doc_type", pk=pk)
            last = dt.templates.order_by("-version").first()
            t = DocTemplate.objects.create(doc_type=dt, name=request.POST.get("name") or f"{dt.name} — {f.name}",
                                           version=(last.version + 1) if last else 1, kind=kind, file=data, file_name=f.name,
                                           note=request.POST.get("note", ""), created_by=request.user)
            audit(request.user, "documents.upload", t, f"رفع {t.get_kind_display()} «{f.name}» إصدار {t.version} لـ {dt.name}")
            if kind == DocTemplate.Kind.DOCX:
                known = _known_paths(dt)
                unknown = [p for p in found if p.split(".")[0] not in known]
                msg = f"رُفع القالب مسودةً (الإصدار {t.version}). الحقول الموجودة فيه: {len(found)}."
                if unknown:
                    msg += " حقول غير معروفة ستظهر فارغة: " + "، ".join(unknown[:10])
                messages.success(request, msg)
            else:
                messages.success(request, "رُفع الملف للمرجعية. ملفات PDF والصور لا تُملأ بالبيانات؛ للإصدار استخدم Word أو تصميم النظام.")
        elif op == "new":
            if not can(request, "documents", "templates"):
                return forbidden(request, "documents", "templates")
            last = dt.templates.order_by("-version").first()
            t = DocTemplate.objects.create(doc_type=dt, name=request.POST.get("name") or dt.name, version=(last.version + 1) if last else 1,
                                           kind=DocTemplate.Kind.BUILTIN, paper=request.POST.get("paper", "A4"),
                                           landscape=bool(request.POST.get("landscape")), margins_mm=request.POST.get("margins_mm") or "18,16,18,16",
                                           show_qr=bool(request.POST.get("show_qr")), watermark=request.POST.get("watermark", ""),
                                           note=request.POST.get("note", ""), created_by=request.user)
            audit(request.user, "documents.new", t, f"إصدار قالب جديد {t.version} لـ {dt.name}")
            messages.success(request, f"أُنشئ الإصدار {t.version} مسودةً.")
        elif op in ("approve", "stop"):
            if not can(request, "documents", "approve"):
                return forbidden(request, "documents", "approve")
            t = get_object_or_404(DocTemplate, pk=request.POST.get("tpl"), doc_type=dt)
            if op == "approve":
                if t.kind == DocTemplate.Kind.REFERENCE:
                    messages.error(request, "ملف المرجعية لا يُعتمد للإصدار.")
                    return redirect("docs:doc_type", pk=pk)
                t.status, t.approved_by, t.approved_at = "approved", request.user, timezone.now()
                if request.POST.get("effective_from"):
                    t.effective_from = request.POST["effective_from"]
            else:
                t.status = "stopped"
            t.save()
            audit(request.user, f"documents.{op}", t, f"{'اعتماد' if op == 'approve' else 'إيقاف'} {t}")
            messages.success(request, "حُفظ.")
        return redirect("docs:doc_type", pk=pk)
    spec = parse_spec(dt.fields_hint)
    return render(request, "docs/doc_type.html", {
        "dt": dt, "tpls": dt.templates.select_related("created_by__profile", "approved_by__profile"),
        "current": dt.current_template(), "spec": spec, "paths": sorted(_known_paths(dt)),
        "issued": dt.issued.all()[:10], "can_tpl": can(request, "documents", "templates"), "can_approve": can(request, "documents", "approve")})


def _known_paths(dt):
    return {"authority", "branch", "document", "verification", "logo", "permit", "sender", "receiver", "driver", "vehicle", "item",
            "items", "establishment", "product", "application", "visit", "violation", "seizure", "recall", "shipment", "sample", "decision"}


@need("documents")
def preview(request, pk, fmt="pdf"):
    dt = get_object_or_404(DocType, pk=pk)
    tpl = DocTemplate.objects.filter(pk=request.GET.get("tpl"), doc_type=dt).first() or dt.current_template()
    if fmt == "word-template":
        data = word_template(dt, tpl)
        return _file(data, f"{dt.code}-template.docx")
    ctx = sample_context(dt, _base_url(request))
    docx, pdf = render_doc(dt, tpl, ctx)
    return _file(pdf, f"{dt.code}-preview.pdf", inline=True) if fmt == "pdf" else _file(docx, f"{dt.code}-preview.docx")


def _file(data, name, inline=False):
    ctype = "application/pdf" if name.endswith(".pdf") else \
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    resp = HttpResponse(bytes(data), content_type=ctype)
    from django.utils.http import content_disposition_header
    resp["Content-Disposition"] = content_disposition_header(not inline or os.environ.get("NMDP_ANDROID") == "1", name)
    resp["Content-Length"] = str(len(resp.content))
    resp["Cache-Control"] = "private, no-store"
    return resp


@need("documents")
def issued(request):
    qs = IssuedDocument.objects.select_related("doc_type", "issued_by__profile")
    if request.GET.get("q"):
        qs = qs.filter(Q(number__icontains=request.GET["q"]) | Q(title__icontains=request.GET["q"]))
    if request.GET.get("type"):
        qs = qs.filter(doc_type_id=request.GET["type"])
    return render(request, "docs/issued.html", {"rows": qs[:200], "types": DocType.objects.all()})


@need("documents")
def issued_doc(request, pk):
    d = get_object_or_404(IssuedDocument, pk=pk)
    if request.method == "POST":
        if not can(request, "documents", "cancel"):
            return forbidden(request, "documents", "cancel")
        reason = request.POST.get("reason", "").strip()
        if not reason:
            messages.error(request, "اكتب سبب الإلغاء.")
        elif not d.cancelled_at:
            d.cancelled_at, d.cancelled_by, d.cancel_reason = timezone.now(), request.user, reason
            d.save()
            audit(request.user, "documents.cancel", d, f"إلغاء {d.title} {d.number} — السبب: {reason}")
            messages.success(request, "أُلغي المستند. يظهر ملغى في صفحة التحقق، ولا يُعاد رقمه.")
        return redirect("docs:issued_doc", pk=pk)
    return render(request, "docs/issued_doc.html", {"d": d, "can_print": can(request, d.doc_type.module, "print") or can(request, "documents", "print"),
                                                    "can_word": can(request, d.doc_type.module, "export") or can(request, "documents", "export"),
                                                    "can_cancel": can(request, "documents", "cancel")})


@need("documents")
def issued_file(request, pk, fmt):
    d = get_object_or_404(IssuedDocument, pk=pk)
    if fmt == "pdf":
        if not (can(request, d.doc_type.module, "print") or can(request, "documents", "print")):
            return forbidden(request, d.doc_type.module, "print")
        audit(request.user, "documents.print", d, f"تنزيل PDF {d.number}")
        return _file(d.pdf, f"{d.number.replace('/', '-')}.pdf", inline=True)
    if fmt == "docx":
        if not (can(request, d.doc_type.module, "export") or can(request, "documents", "export")):
            return forbidden(request, d.doc_type.module, "export")
        audit(request.user, "documents.word", d, f"تنزيل Word {d.number}")
        return _file(d.docx, f"{d.number.replace('/', '-')}.docx")
    raise Http404


def _permit_status(object_id):
    from apps.permits.services import public_status
    return public_status(object_id)


# كل وحدة تصدر مستندات يمكنها أن تخبر صفحة التحقق بحالة المعاملة الآن (موقوف، منفذ...)
LIVE_STATUS = {"TransportPermit": _permit_status}


def verify(request, token):
    """صفحة التحقق العامة: بيانات محدودة غير حساسة. الموظف المسجل يرى رابطًا لصفحة التفاصيل الداخلية."""
    d = IssuedDocument.objects.select_related("doc_type").filter(token=token).first()
    status, detail, status_name = "unknown", None, ""
    if d:
        detail = d.context.get("_public", {})
        status = "cancelled" if d.cancelled_at else detail.get("_status", "valid")
        if status == "valid" and detail.get("_valid_until") and detail["_valid_until"] < timezone.localdate().isoformat():
            status = "expired"
        live = LIVE_STATUS.get(d.object_type)
        if live and not d.cancelled_at:
            try:
                got = live(d.object_id)
            except Exception:  # noqa: BLE001 — صفحة التحقق لا تتعطل بسبب وحدة أخرى
                got = None
            if got:
                status, status_name = got
    staff_url = None
    if d and request.user.is_authenticated and hasattr(request.user, "profile") and not request.user.profile.is_facility_role:
        staff_url = d.context.get("_staff_url")
    return render(request, "docs/verify.html", {"d": d, "status": status, "detail": detail, "staff_url": staff_url,
                                                 "status_name": status_name})
