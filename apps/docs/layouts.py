"""التصاميم المدمجة. تصريح نقل الأدوية مبني على تخطيط نموذج الهيئة المرجعي (ترويسة ثلاثية، جهات موجه إليها،
موضوع في إطار، بيانات النقل في جدول، نص الموافقة، التوقيع، الملاحظات، والتذييل مع رمز التحقق)،
وكشف الأصناف ملحق بأعمدته السبعة عشر مع تكرار رأس الجدول في كل صفحة."""

from apps.control.models import AuthorityProfile

from .render import Values, builtin, footer_blocks, header_blocks, lookup, page

PERMIT_COLUMNS = [
    ("م", "item.n", 0.55), ("الاسم التجاري", "item.trade_name", 2.1), ("الاسم العلمي", "item.generic_name", 1.9),
    ("الشكل", "item.dosage_form", 1.15), ("التركيز", "item.strength", 1.1), ("العبوة", "item.pack", 1.25),
    ("المصنّع", "item.manufacturer", 1.6), ("المنشأ", "item.country", 1.0), ("رقم التسجيل", "item.reg_no", 1.75),
    ("التشغيلة", "item.batch", 1.3), ("الإنتاج", "item.mfg_date", 1.85), ("الانتهاء", "item.exp_date", 1.85),
    ("الوحدة", "item.unit", 0.9), ("الكمية", "item.qty", 1.05), ("المجاني", "item.bonus", 1.15), ("الإجمالي", "item.total", 1.2),
    ("ملاحظات", "item.note", 1.25),
]


@builtin("transport_permit")
def transport_permit(doc_type, tpl, ctx, placeholders=False):
    auth = AuthorityProfile.current()
    v = Values(ctx, placeholders)
    addressees = lookup(ctx, "permit.addressees") or []
    body = [
        {"type": "row", "widths": [1, 1], "cells": [
            [{"type": "para", "text": v.text("الرقم: {{document.number}}"), "bold": True, "align": "right"}],
            [{"type": "para", "text": v.text("التاريخ: {{document.date}}  الموافق: {{document.date_hijri}}"), "bold": True, "align": "left"}]]},
        {"type": "spacer", "mm": 3},
    ]
    if placeholders:
        addressees = [("{{permit.addressee_1}}", "المحترم"), ("{{permit.addressee_2}}", "المحترم"), ("{{permit.addressee_3}}", "المحترم")]
    for name, title in addressees:
        body.append({"type": "row", "widths": [4, 1], "cells": [
            [{"type": "para", "text": name, "bold": True, "align": "right"}],
            [{"type": "para", "text": title, "bold": True, "align": "left"}]]})
    body += [
        {"type": "para", "text": "بعد التحية،،،", "bold": True, "align": "center"},
        {"type": "row", "widths": [1, 2, 1], "cells": [[], [{"type": "para", "text": v.text("الموضوع / {{permit.subject}}"), "bold": True,
                                                            "align": "center", "size": 13}], []], "border": False},
        {"type": "rule"},
        {"type": "para", "text": v.text("إشارة إلى الموضوع أعلاه.. تقدمت {{sender.name}} بطلب نقل {{permit.goods_type}} حسب المعلومات التالية: -"),
         "align": "justify"},
        {"type": "kv", "cols": 2, "rows": [
            ["اسم المنشأة", v("sender.name")], ["المرسل إليه", v("receiver.name")],
            ["من", v("permit.from_place")], ["إلى", v("permit.to_place")],
            ["نوع البضاعة", v("permit.goods_type")], ["عدد الكراتين", v("permit.cartons")],
            ["عدد الأصناف", v("permit.items_count")], ["إجمالي الكمية", v("permit.total_qty")],
            ["من الصنف", v("permit.first_item")], ["إلى الصنف", v("permit.last_item")],
            ["رقم الفاتورة", v("permit.invoice_no")], ["تاريخ الفاتورة", v("permit.invoice_date")],
            ["اسم السائق", v("driver.name")], ["هوية السائق", v("driver.id_no")],
            ["نوع السيارة", v("vehicle.kind")], ["رقم السيارة", v("vehicle.plate")],
        ]},
        {"type": "spacer", "mm": 2},
        {"type": "para", "text": v("permit.conditions"), "align": "justify"},
        {"type": "para", "text": "وتقبلوا خالص التحية والتقدير،،،", "bold": True, "align": "center"},
        {"type": "spacer", "mm": 2},
        {"type": "row", "widths": [3, 2], "cells": [
            [v.image("verification.qr_code", 24, 24, "right"),
             {"type": "para", "text": "امسح الرمز للتحقق من صحة التصريح وحالته", "size": 8, "align": "right"}],
            [{"type": "para", "text": v("branch.signatory_title", "المدير المختص"), "bold": True, "align": "center"},
             {"type": "spacer", "mm": 14},
             {"type": "para", "text": v("branch.signatory_name"), "bold": True, "align": "center"}]]},
        {"type": "spacer", "mm": 2},
        {"type": "para", "text": v.text("ملاحظة: صلاحية هذا التصريح {{permit.valid_days}} أيام من تاريخه، حتى {{permit.valid_until}}."),
         "bold": True, "size": 9},
        {"type": "para", "text": v("permit.notes_text"), "size": 9},
    ]
    if placeholders or lookup(ctx, "items"):
        body += [{"type": "pagebreak"},
                 {"type": "heading", "text": v.text("كشف الأصناف المرفق بالتصريح رقم {{document.number}}"), "size": 13, "align": "center"},
                 {"type": "para", "text": v.text("المرسل: {{sender.name}} · المرسل إليه: {{receiver.name}} · التاريخ: {{document.date}}"),
                  "size": 9, "align": "center"}]
        items = [{}] if placeholders else lookup(ctx, "items")
        rows = []
        for i, it in enumerate(items, 1):
            iv = Values({"item": {"n": i, **it}}, placeholders)
            rows.append([iv(p) for _h, p, _w in PERMIT_COLUMNS])
        body.append({"type": "table", "headers": [h for h, _p, _w in PERMIT_COLUMNS], "rows": rows, "widths": [w for *_x, w in PERMIT_COLUMNS],
                     "repeat_header": True, "font_size": 7, "align": ["center"] * len(PERMIT_COLUMNS)})
        body.append({"type": "para", "text": v.text("عدد الأصناف {{permit.items_count}} · إجمالي الكمية {{permit.total_qty}}"),
                     "bold": True, "size": 9})
    pg = page(tpl, auth)
    pg["margins_mm"] = [14, 12, 14, 12]
    return {"page": pg, "header": header_blocks(v), "footer": footer_blocks(v, qr=False), "body": body}
