"""الواجهات البرمجية /api/v1 (القسم 10 من وثيقة المتطلبات).

نسخة مبسطة: مصادقة برمز ثابت لكل منشأة بدل OAuth2 عبر Keycloak، وبلا بوابة APISIX.
كل خطأ يرجع {"code", "message"}، وقواعد العمل تُطبق من الخدمات نفسها التي تستخدمها الواجهة.
"""

from django.shortcuts import get_object_or_404
from django.utils.dateparse import parse_datetime
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import NotAuthenticated, PermissionDenied, ValidationError
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response

from apps.core.models import Establishment
from apps.controls.policy import ApiPolicy
from apps.core.rules import arabic_normalize
from apps.registry.models import Product
from apps.supply import services as sup
from apps.supply.models import Batch, Recall, RecallNotice
from apps.workflow import services as wf
from apps.workflow.models import Application, Certificate, Service


def _est(request):
    p = getattr(request.user, "profile", None)
    if not p or not p.establishment:
        raise PermissionDenied("هذه الواجهة لحسابات المنشآت.")
    return p.establishment


def product_json(p):
    price = p.current_price
    return {"reg_no": p.reg_no, "trade_name": p.trade_name, "substance": p.substance.name, "strength": p.strength,
            "form": p.form, "pack": p.pack, "gtin": p.gtin, "status": p.status, "status_label": p.get_status_display(),
            "dispense": p.dispense, "agent": p.agent.name, "manufacturer": p.site.manufacturer.name,
            "price": {"pharmacist": price.pharmacist_price, "public": price.public_price, "decision_no": price.decision_no} if price else None}


@api_view(["GET"])
@permission_classes([AllowAny])
def products(request):
    qs = Product.objects.select_related("substance", "agent", "site__manufacturer")
    if q := request.GET.get("q"):
        qs = qs.filter(search_text__contains=arabic_normalize(q))
    if s := request.GET.get("status"):
        qs = qs.filter(status=s)
    return Response({"count": qs.count(), "results": [product_json(p) for p in qs[:200]]})


@api_view(["GET"])
@permission_classes([AllowAny])
def verify(request, gtin, batch):
    r = sup.verify(gtin=gtin, batch_no=batch)
    out = {"result": r["result"], "label": r["label"]}
    if r.get("product"):
        out["product"] = product_json(r["product"])
    if r.get("batch"):
        b = r["batch"]
        out["batch"] = {"number": b.number, "exp_date": b.exp_date, "status": b.status}
    if r.get("recall"):
        out["recall"] = {"number": r["recall"].number, "reason": r["recall"].reason}
    return Response(out)


@api_view(["GET"])
@permission_classes([AllowAny])
def certificate(request, code):
    c = Certificate.objects.filter(code=code.upper()).first()
    if not c:
        return Response({"code": "NOT_FOUND", "message": "لا توجد وثيقة بهذا الرمز."}, status=404)
    return Response({"code": c.code, "kind": c.kind, "title": c.title, "valid": c.is_valid, "revoked": c.revoked,
                     "issued_on": c.issued_on, "valid_until": c.valid_until,
                     "establishment": c.establishment.name if c.establishment else None})


def app_json(a):
    return {"number": a.number, "service": a.service, "status": a.status, "status_label": a.get_status_display(),
            "title": a.title, "due_date": a.due_date, "reply_deadline": a.reply_deadline,
            "invoice": {"reference": a.invoice.reference, "amount": a.invoice.amount, "paid": bool(a.invoice.paid_at)}
            if hasattr(a, "invoice") else None}


@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated, ApiPolicy])
def applications(request):
    est = _est(request)
    if request.method == "GET":
        return Response({"results": [app_json(a) for a in est.applications.all()]})
    d = request.data
    try:
        service = Service(d.get("service"))
    except ValueError:
        raise ValidationError("service يجب أن يكون EST أو REG أو PRC أو IMP.")
    product = None
    if d.get("gtin"):
        product = get_object_or_404(Product, gtin=d["gtin"], agent=est)
    app = wf.create_application(request.user, est, service, product, d.get("data") or {})
    for att in app.attachments.all():  # المرفقات عبر الواجهة: أسماء ملفات تُرسل مع الطلب
        name = (d.get("attachments") or {}).get(att.name)
        if name:
            wf.attach(app, att, name, request.user)
    if d.get("submit"):
        wf.submit(app, request.user)
    return Response(app_json(app), status=status.HTTP_201_CREATED)


@api_view(["POST"])
@permission_classes([IsAuthenticated, ApiPolicy])
def movements(request):
    """TRK-03: الأنظمة المخزنية ترسل الحركات. Idempotency-Key يمنع تكرار الحركة عند إعادة الإرسال."""
    est = _est(request)
    key = request.headers.get("Idempotency-Key")
    if not key:
        raise ValidationError("ترويسة Idempotency-Key مطلوبة.")
    d = request.data
    batch = Batch.objects.filter(number__iexact=d.get("batch", ""), product__gtin=d.get("gtin", "")).first()
    if not batch:
        return Response({"code": "NOT_FOUND", "message": "لا توجد تشغيلة بهذا الباركود ورقم التشغيلة."}, status=404)
    to = Establishment.objects.filter(uid=d["to"]).first() if d.get("to") else None
    m, created = sup.record_movement(batch, d.get("kind", "sale"), est, to, d.get("quantity", 0), d.get("unit_price"), key,
                                     invoice_no=str(d.get("invoice_no", "")))
    return Response({"id": m.pk, "duplicate": not created, "batch": batch.number, "kind": m.kind, "quantity": m.quantity},
                    status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)


@api_view(["GET"])
@permission_classes([IsAuthenticated, ApiPolicy])
def recalls(request):
    """RCL-02: الأنظمة الخارجية تسحب القرارات الجديدة منذ وقت معين."""
    est = _est(request)
    qs = RecallNotice.objects.filter(establishment=est).select_related("recall__batch__product")
    if since := request.GET.get("since"):
        dt = parse_datetime(since)
        if not dt:
            raise ValidationError("since بصيغة ISO 8601.")
        qs = qs.filter(notified_at__gte=dt)
    return Response({"results": [{"id": n.pk, "recall": n.recall.number, "grade": n.recall.grade, "reason": n.recall.reason,
                                  "gtin": n.recall.batch.product.gtin, "batch": n.recall.batch.number,
                                  "quantity_held": n.quantity_held, "acknowledged": bool(n.acknowledged_at)} for n in qs]})


@api_view(["POST"])
@permission_classes([IsAuthenticated, ApiPolicy])
def recall_ack(request, pk):
    n = get_object_or_404(RecallNotice, pk=pk, establishment=_est(request))
    sup.acknowledge_recall(n, request.data.get("quantity_stopped", n.quantity_held))
    return Response({"id": n.pk, "acknowledged_at": n.acknowledged_at, "quantity_stopped": n.quantity_stopped})


@api_view(["POST"])
@permission_classes([AllowAny])
def adverse(request):
    d = request.data
    if not d.get("product") or not d.get("description"):
        raise ValidationError("product وdescription مطلوبان.")
    r = sup.create_report(d.get("kind", "adverse"), d["product"], d["description"], d.get("batch", ""),
                          d.get("outcome", ""), d.get("reporter_type", "صيدلي"), d.get("governorate", ""))
    return Response({"number": r.number, "severity": r.severity}, status=201)
