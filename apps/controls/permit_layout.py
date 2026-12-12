"""A4 reference-inspired training layout. Never reuse an official seal or signature."""
from .pdf_engine.pdf import render_pdf
from .pdf_engine.png import qr_png

WARNING = "نموذج تجريبي - غير صالح للاستخدام الرسمي"
PAPER_COLOR = "FBE7B0"
INK_COLOR = "171717"
WATERMARK_COLOR = "D9C393"
LAYOUT_REVISION = "45"
ENGLISH_AREAS = {
    "أمانة العاصمة": "Capital Secretariat", "صنعاء": "Sana'a", "عدن": "Aden",
    "أبين": "Abyan", "إب": "Ibb", "البيضاء": "Al Bayda", "الجوف": "Al Jawf",
    "الحديدة": "Al Hudaydah", "الضالع": "Al Dhale'e", "المحويت": "Al Mahwit",
    "المهرة": "Al Mahrah", "تعز": "Taiz", "حجة": "Hajjah", "حضرموت": "Hadramawt",
    "ذمار": "Dhamar", "ريمة": "Raymah", "شبوة": "Shabwah", "صعدة": "Saada",
    "عمران": "Amran", "لحج": "Lahj", "مأرب": "Marib", "مارب": "Marib",
    "أرخبيل سقطرى": "Socotra", "سقطرى": "Socotra",
}


def permit_sheet(p):
    s = p.snapshot
    o = s["office"]
    rows = s["rows"]
    is_return = s.get("kind") == "return"
    branch_area = s.get("branch_area") or s["branch"].removeprefix("فرع ").replace(" التجريبي", "")
    branch_en = ENGLISH_AREAS.get(branch_area, branch_area) + " Branch"
    return dict(
        warning=WARNING, branch_en=branch_en, branch_area=branch_area,
        city_en=ENGLISH_AREAS.get(branch_area, branch_area), paper_color=PAPER_COLOR, layout_revision=LAYOUT_REVISION,
        title="الموضوع / تصريح رجوع بضاعة إلى الشركة" if is_return else "الموضوع / نقل الأدوية والمستلزمات الطبية",
        addressees=[f"الأخ / مدير عام شرطة محافظة {branch_area} المحترم",
                    "الأخ / قائد قوات الأمن الخاص المحترم",
                    "الإخوة / مسؤولو النقاط الأمنية والعسكرية المحترمون"],
        number="DEMO / " + str(p.number), date=str(s["issued"]), expires=str(p.expires),
        intro="إشارة إلى الموضوع أعلاه، تم تسجيل طلب النقل التجريبي بحسب البيانات التالية:",
        company=s.get("company") or s.get("sender", ""),
        recipient=s.get("recipient", ""), origin=s.get("origin", ""), destination=s.get("destination", ""),
        cargo="أدوية ومستلزمات طبية بحسب كشف الأصناف",
        cartons=str(p.cartons), loose=str(p.loose), count=str(len(set(r[0] for r in rows))),
        first=rows[0][0] if rows else "—", last=rows[-1][0] if rows else "—",
        invoice=p.invoice, invoice_date=str(p.date), driver=p.driver,
        vehicle=p.vehicle, plate=p.plate or "غير مدخل",
        extra=[v for v in [
            "عبوات مفردة: " + str(p.loose) if p.loose else "",
            "مرجع المذكرة: " + str(p.memo) if p.memo else "",
            "مرجع مستند البيع: " + str(s.get("original_invoice", "")) if is_return else "",
            "سبب الرجوع: " + str(s.get("return_reason", "")) if is_return else "",
            "ملاحظات: " + str(p.remarks) if getattr(p, "remarks", "") else "",
        ] if v],
        conclusion="لأغراض المحاكاة فقط، تُراجع بيانات النقل والوثائق المرفقة وظروف الحفظ قبل الاعتماد.",
        notes=[f"مدة الصلاحية حسب المعاملة حتى: {p.expires}.", "أي تعديل أو شطب أو إضافة يستوجب مراجعة المعاملة.",
               "لا يعتمد هذا النموذج كتصريح رسمي."],
        address=s.get("address", ""), phone=s.get("phone", ""),
        issuer=s.get("issuer", ""), office=o, branch=s["branch"],
    )


def para(text, size=11, bold=False, align="right", color="171717"):
    return dict(type="para", text=str(text), size=size, bold=bold, align=align, color=color)


def row(cells, widths=None, border=False, valign="top"):
    return dict(type="row", cells=cells, widths=widths, border=border, valign=valign,
                border_color=INK_COLOR, flush=border)


def pdf(p, sheet):
    d=sheet
    o=d["office"]
    # Three-column letterhead and double rules; large demo marker replaces any official emblem.
    header=[row([
        [para("الجمهورية اليمنية", 12, True, "center"),
         para(o["ministry"], 10, True, "center"), para(o["name"], 10, True, "center"),
         para(d["branch"], 11, True, "center")],
        [para("DEMO", 20, True, "center", INK_COLOR), para("نموذج تجريبي", 10, True, "center", INK_COLOR)],
        [para("REPUBLIC OF YEMEN", 10, True, "center"),
         para("Ministry of Health & Population", 9, True, "center"),
         para("Supreme Board of Drugs & Medical Appliances", 9, True, "center"),
         para(d["branch_en"], 10, True, "center")],
    ], [3,1.5,3]),
    dict(type="rule", color=INK_COLOR, thickness=0.7, double=True)]
    body=[para(d["warning"], 11, True, "center", INK_COLOR),
        row([[para("رقم التصريح: "+d["number"],10,True)], [para("تاريخ التصريح: "+d["date"],10,True,"left")]], [1.5,1]),
        row([[para("\n".join(d["addressees"]),11,True)]], [1]),
        para("بعد التحية",10,False,"center"),
        dict(type="heading",text=d["title"],size=14,align="center",color="171717"),
        para(d["intro"],11,True)]
    def band(text):
        return row([[para(text,11,True)]], [1], True)
    body += [
        band("اسم الشركة: "+d["company"]),
        band("الجهة: "+d["recipient"]+"\nمن: "+d["origin"]+"\nإلى: "+d["destination"]),
        row([[para("نوع البضاعة: "+d["cargo"],10,True),para("تبدأ بالصنف: "+d["first"],10),para("وتنتهي بالصنف: "+d["last"],10)],
             [para("عدد: ("+d["cartons"]+") كرتون",10,True,"center")],
             [para("عدد الأصناف: ("+d["count"]+") صنف",10,True,"center")]], [3,1,1], True),
        band("رقم الفاتورة: "+d["invoice"]+"\nتاريخ: "+d["invoice_date"]),
        band("الاسم: "+d["driver"]),
        band("نوع السيارة: "+d["vehicle"]+"\nرقم السيارة: "+d["plate"]),
    ]
    if d["extra"]:
        body.append(band("\n".join(d["extra"])))
    body += [para(d["conclusion"],11,True), para("مع جزيل الشكر والتقدير",10,False,"center"),
        row([[para("ملاحظات:",10,True),para("\n".join(d["notes"]),9)],
             [para("موضع اعتماد تجريبي",11,True,"center",INK_COLOR),para("بدون توقيع أو ختم رسمي",10,False,"center",INK_COLOR)]], [1.6,1]),
    ]
    footer=[dict(type="rule",color=INK_COLOR,thickness=0.7,double=True),
        row([[para(d["branch"],10,True),para(d["address"],9),para("هاتف: "+d["phone"] if d["phone"] else "",9)],
             [dict(type="image",data=qr_png("DEMO ONLY | "+str(p.number),scale=4,border=2),width_mm=13,align="center"),
              para("رمز تجريبي فقط",8,True,"center",INK_COLOR)],
             [para(d["city_en"],10,True,"left"),para("Phone: "+d["phone"] if d["phone"] else "",9,False,"left"),para("DEMO - NOT VALID",9,True,"left",INK_COLOR)]], [2,1,2])]
    return render_pdf(dict(page=dict(size="A4",rtl=True,margins_mm=[9,13,9,13],font_size=10,
        page_numbers=False,color=INK_COLOR,background=PAPER_COLOR,watermark_color=WATERMARK_COLOR,watermark="نموذج تجريبي غير صالح"),header=header,body=body,footer=footer))
