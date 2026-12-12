"""Read-only preview documents. No numbers or transactions are persisted."""
from datetime import timedelta
from urllib.parse import urlencode
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.forms.models import model_to_dict
from django.http import HttpResponse, Http404
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from apps.workflow.models import Certificate
from .branches import letterhead
from .header_profiles import with_profile
from .documents import generate
from .pdf_output import example_pdf, memo_pdf, pdf_response, table, document_filename, permit_filename
from .models import Branch, Checklist, Office, Permit
from .studio import current

GROUPS = (
    ("النقل والمرتجعات", (("request","مذكرة طلب نقل"),("sale","تصريح نقل"),("return","تصريح رجوع بضاعة"),("arrival","محضر استلام"))),
    ("الرقابة والتفتيش", (("inspection","محضر تفتيش"),("seizure","محضر ضبط"),("destruction","طلب إتلاف"),("recall","تعميم سحب"))),
    ("الفروع والمراسلات", (("letter","مراسلة بين فرعين"),("note","ملاحظة داخلية"),("close","قرار إغلاق فرع"),("open","قرار إعادة فتح فرع"))),
    ("الشهادات والأذونات", tuple(Certificate.Kind.choices)),
)
TITLES = {key:title for _,items in GROUPS for key,title in items}

@login_required
def preview(request):
    if not request.user.is_superuser:
        raise PermissionDenied
    branches = Branch.objects.select_related("area").order_by("area__name","name")
    chosen = request.GET.get("branch","")
    if chosen and not chosen.isdigit():
        raise Http404
    b = get_object_or_404(branches,pk=chosen) if chosen else branches.first()
    kind = request.GET.get("form","")
    if not kind:
        return render(request,"controls/gallery.html",dict(branches=branches,b=b,groups=GROUPS))
    if not b or kind not in TITLES:
        raise Http404
    pdf = request.GET.get("format") == "pdf"
    back = request.path + "?" + urlencode({"branch": b.pk, "form": kind})
    today = timezone.localdate()
    other = branches.exclude(area=b.area).first()
    area = b.area.name
    destination = other.area.name if other else "محافظة أخرى"
    company = "شركة النور للأدوية • تجريبي"
    client = "صيدلية الشفاء • تجريبي"
    number = f"{b.prefix}/{b.code}/{today.year}/DEMO"
    filename = document_filename(TITLES[kind] + " تجريبي", company if kind in ("request", "sale", "return", "arrival", "license", "import") else b.name, number)
    h = with_profile(letterhead(b), kind)
    if kind in ("sale","return"):
        is_return = kind=="return"
        o = Office.objects.filter(pk=1).first() or Office()
        snapshot = dict(office=model_to_dict(o),layout=current(),logo=o.logo,branch=b.name,address=b.address,
            phone=b.phone,branch_area=area,kind=kind,issued=str(today),issuer="المدير المفوّض • للعرض فقط",
            company=company,original_invoice="INV-120",return_reason="إعادة العبوات الزائدة",
            origin=destination if is_return else area,destination=area if is_return else destination,
            sender=client if is_return else company,recipient=company if is_return else client,
            url="DEMO-ONLY "+number,preview=True,branch_id=b.pk,
            rows=[["صنف تجريبي أ","A-01",str(today+timedelta(days=360)),60],
                  ["صنف تجريبي ب","B-02",str(today+timedelta(days=420)),42]])
        permit=Permit(number=number,branch=b,snapshot=snapshot,kind=kind,cartons=5,loose=2,
            driver="سائق تجريبي",plate="DEMO-12",vehicle="مركبة نقل",date=today,
            invoice="RET-48" if is_return else "INV-120",memo="M-08",expires=today+timedelta(days=3))
        if pdf:
            content, _ = generate(permit, "pdf")
            return pdf_response(request, content, permit_filename(permit), back)
        content,mime=generate(permit,"print",request=request)
        return HttpResponse(content,content_type=mime)
    if kind in ("letter","note"):
        item=dict(pk="DEMO",created=timezone.now(),recipient=other if kind=="letter" else None,
            subject=TITLES[kind],body="يرجى متابعة بيانات الشحنة وإرفاق نتيجة المراجعة بملف الطلب.",author=request.user)
        if pdf:
            return pdf_response(request, memo_pdf(item,h), filename, back)
        return render(request,"controls/memo.html",dict(item=item,h=h,preview=True,b=b))
    schema = Checklist.objects.filter(active=True,site_kind="agent",visit_kind="routine").first()
    product="صنف تجريبي أ"
    documents={
      "request":[("مقدم الطلب",company),("مسار النقل",f"من {area} إلى {destination}"),("المستلم",client),("الفاتورة","INV-120"),("الحمولة","٥ كراتين وعبوتان مفردتان")],
      "arrival":[("المرسل",company),("المستلم",client),("مكان الوصول",destination),("عدد العبوات","١٠٢"),("المطابقة","مطابق للفاتورة التجريبية")],
      "inspection":[("المنشأة",company),("نوع الزيارة","دورية"),("الفريق","فريق الرقابة والتفتيش"),("نتيجة الزيارة","متابعة استكمال السجلات")],
      "seizure":[("المنشأة",company),("الصنف",product),("التشغيلة","A-01"),("الكمية","١٢ عبوة"),("الملاحظة","نقص بيانات المستندات")],
      "destruction":[("مقدم الطلب",company),("الصنف",product),("الكمية","١٢ عبوة"),("السبب","انتهاء الصلاحية"),("الحالة","طلب بانتظار المراجعة")],
      "recall":[("الصنف",product),("التشغيلة","A-01"),("نطاق التعميم",area),("الإجراء","متابعة الكميات الواردة في السجل التجريبي")],
      "close":[("الفرع",b.name),("السبب","صيانة المقر"),("بدء الإغلاق",today),("الإجراء","إيقاف استقبال الطلبات الجديدة مؤقتًا")],
      "open":[("الفرع",b.name),("السبب","انتهاء الصيانة"),("تاريخ العودة",today),("الإجراء","استئناف استقبال الطلبات")],
      "product":[("الصنف",product),("صاحب التسجيل",company),("رقم التسجيل","DEMO-101")],
      "license":[("المنشأة",company),("نوع النشاط","وكيل أدوية"),("المحافظة",area),("رقم الترخيص","DEMO-202")],
      "price":[("الصنف",product),("العبوة","٢٠ قرصًا"),("سعر تجريبي","١٬٠٠٠ ريال يمني")],
      "import":[("المستورد",company),("الصنف",product),("الكمية","١٢٠ كرتونًا"),("الفاتورة","IMP-17")],
      "release":[("المستورد",company),("رقم الشحنة","DEMO-303"),("التشغيلة","A-01"),("مرجع الفحص","LAB-08")],
    }
    questions = schema.questions.splitlines() if schema and kind=="inspection" else []
    if pdf:
        fields = [("الرقم", f"{b.code}/{kind.upper()}/DEMO"), ("التاريخ", today)] + documents[kind]
        extra = [table(["البند", "النتيجة"], [(q, "للمتابعة" if i == len(questions)-1 else "مطابق") for i,q in enumerate(questions)])] if questions else []
        return pdf_response(request, example_pdf(h, TITLES[kind], fields, extra), filename, back)
    return render(request,"controls/example.html",dict(b=b,h=h,title=TITLES[kind],today=today,
        number=f"{b.code}/{kind.upper()}/DEMO",items=documents[kind],questions=questions))
