import base64
from io import BytesIO
import qrcode
from django.template.loader import render_to_string


def generate(p, fmt, request=None):
    s = p.snapshot
    o = s["office"]
    rows = s["rows"]
    # Legacy signed snapshots keep their original six-column layout.
    modern = bool(rows and len(rows[0]) == 4)
    # The current training print design is used for every permit, including old snapshots.
    # Historical signed data and custom Word layouts are not modified.
    if fmt in ("pdf", "print"):
        from .permit_layout import permit_sheet, pdf
        sheet = permit_sheet(p)
        if fmt == "pdf":
            return pdf(p, sheet), "application/pdf"
        from qrcode.image.svg import SvgPathImage
        qr = BytesIO()
        qrcode.make("DEMO ONLY | " + str(p.number), image_factory=SvgPathImage).save(qr)
        return render_to_string("controls/permit_reference.html", dict(s=s, o=o, sheet=sheet,
            qr=base64.b64encode(qr.getvalue()).decode()), request=request), "text/html; charset=utf-8"
    qr = BytesIO()
    if fmt == "print":
        from qrcode.image.svg import SvgPathImage

        qrcode.make(s["url"], image_factory=SvgPathImage).save(qr)
    elif fmt == "docx":
        qrcode.make(s["url"]).save(qr, format="PNG")
    is_return = s.get("kind", "sale") == "return"
    title = "تصريح رجوع بضاعة إلى الشركة" if is_return else "تصريح نقل الأدوية والمستلزمات الطبية"
    warning = "نموذج تجريبي • غير صالح للاستخدام الرسمي"
    head = ["الصنف", "التشغيلة", "الانتهاء", "الكمية المصرح بها"] if modern else ["الصنف", "التشغيلة", "الانتهاء", "عبوات", "بونص", "الإجمالي"]
    info = [
        ["رقم التصريح", p.number],
        ["الإصدار", s["issued"]],
        ["صالح حتى", str(p.expires)],
        ["الجهة المرسلة", s["sender"]],
        ["الجهة المستلمة", s["recipient"]],
        ["من", s["origin"]],
        ["إلى", s["destination"]],
        ["عدد الكراتين", str(p.cartons)],
        ["عدد الأصناف", str(len(set(r[0] for r in rows)))],
        ["يبدأ بصنف", rows[0][0]],
        ["ينتهي بصنف", rows[-1][0]],
        ["الفاتورة", p.invoice + " • " + str(p.date)],
        ["السائق", p.driver],
        ["نوع السيارة ورقمها", p.vehicle + " • " + p.plate],
        ["اعتماد تجريبي", s["issuer"]],
    ]
    layout = s.get("layout")
    if layout:
        title = layout["title"]
        info = [info[i] for i in layout["fields"]]
        if layout["intro"]:
            title += "\n" + layout["intro"]
    if p.loose:
        info.append(["عبوات خارج الكراتين", str(p.loose)])
    if p.memo:
        info.append(["مرجع المذكرة", p.memo])
    if is_return:
        info.extend([["الشركة مقدمة الطلب", s["company"]], ["فاتورة البيع الأصلية", s["original_invoice"]], ["سبب الرجوع", s["return_reason"]]])
        if layout:
            title = "تصريح رجوع بضاعة إلى الشركة" + ("\n" + layout["intro"] if layout["intro"] else "")
    footer = " • ".join(
        x
        for x in [
            s["address"],
            s["phone"],
            o["address"],
            o["phone"],
            o["email"],
            o["footer"],
        ]
        if x
    )
    if fmt == "pdf":
        from .pdf_output import permit_pdf
        return permit_pdf(s, o, title, info, head, rows, footer, p.number), "application/pdf"
    if fmt == "print":

        html = render_to_string(
            "controls/print.html",
            dict(
                s=s,
                number=p.number,
                o=o,
                title=title,
                warning=warning,
                head=head,
                info=info,
                rows=rows,
                footer=footer,
                qr=base64.b64encode(qr.getvalue()).decode(),
                interactive=fmt == "print",
            ),
            request=request,
        )
        return html, "text/html; charset=utf-8"
    from docx import Document
    from docx.shared import Cm, Pt
    from docx.oxml import OxmlElement

    doc = Document()
    sec = doc.sections[0]
    sec.page_width = Cm(21)
    sec.page_height = Cm(29.7)
    sec.left_margin = sec.right_margin = Cm(1.8)
    doc.styles["Normal"].font.size = Pt(10)

    def rtl(par, t):
        par._p.get_or_add_pPr().append(OxmlElement("w:bidi"))
        par.paragraph_format.space_after = Pt(3)
        par.add_run(t)

    rtl(sec.header.paragraphs[0], warning)
    rtl(sec.footer.paragraphs[0], footer)
    if s["logo"]:
        doc.add_picture(
            BytesIO(base64.b64decode(s["logo"].split(",")[1])),
            width=Cm(1.8),
            height=Cm(1.8),
        )
    for t in ["الجمهورية اليمنية", o["ministry"], o["name"], s["branch"], title]:
        rtl(doc.add_paragraph(), t)

    def table(data):
        tb = doc.add_table(rows=0, cols=len(data[0]))
        tb.style = "Table Grid"
        tb._tbl.tblPr.append(OxmlElement("w:bidiVisual"))
        for values in data:
            row = tb.add_row()
            row._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
            for cell, t in zip(row.cells, values):
                rtl(cell.paragraphs[0], str(t))
        return tb

    table(info)
    doc.add_picture(BytesIO(qr.getvalue()), width=Cm(2.3))
    doc.add_page_break()
    rtl(doc.add_paragraph(), "كشف التشغيلات • " + p.number)
    table([head] + rows).rows[0]._tr.get_or_add_trPr().append(
        OxmlElement("w:tblHeader")
    )
    result = BytesIO()
    doc.save(result)
    return (
        result.getvalue(),
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )
