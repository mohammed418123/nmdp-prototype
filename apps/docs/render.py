"""بناء المستندات الرسمية من بيانات الهيئة والمعاملة: Word وPDF ورمز التحقق.

كل نوع مستند يُعرّف حقوله وجدوله ونصوصه في «حقول المستند» (قابلة للتعديل من الإعدادات)، أو له تصميم مدمج
مثل تصريح النقل. وقالب Word المرفوع يُملأ بالحقول نفسها ({{permit.number}} …)."""

import datetime
import re

from django.utils import timezone

from apps.control.models import AuthorityProfile, GeneralSettings, Logo

from . import engine
from .hijri import hijri_str

PH = re.compile(r"\{\{\s*([^{}]*?)\s*\}\}")


def lookup(ctx, path):
    cur = ctx
    for part in path.split("."):
        if isinstance(cur, dict):
            cur = cur.get(part)
        else:
            cur = getattr(cur, part, None)
        if cur is None:
            return None
    return cur


class Values:
    """يعيد القيم الفعلية، أو في وضع «قالب Word» يعيد العلامة {{path}} نفسها ليعدلها الموظف في Word."""

    def __init__(self, ctx, placeholders=False):
        self.ctx, self.ph = ctx, placeholders

    def __call__(self, path, default=""):
        if self.ph:
            return "{{" + path + "}}"
        v = lookup(self.ctx, path)
        return default if v in (None, "") else (v if isinstance(v, bytes) else str(v))

    def text(self, s):
        """يستبدل العلامات داخل نص حر."""
        if self.ph:
            return s
        return PH.sub(lambda m: self(m.group(1)), s)

    def image(self, path, w, h, align="center"):
        if self.ph:
            return {"type": "para", "text": "{{" + path + "}}", "align": align}
        data = lookup(self.ctx, path)
        if not data:
            return {"type": "spacer", "mm": 1}
        return {"type": "image", "data": bytes(data), "width_mm": w, "height_mm": h, "align": align}


def fmt_date(d):
    if not d:
        return ""
    if isinstance(d, str):
        return d
    if isinstance(d, datetime.datetime):
        d = timezone.localtime(d).date()
    return d.strftime("%Y/%m/%d")


def base_context(*, doc_type, number, token, base_url, branch=None, title=None, when=None, auth=None):
    auth = auth or AuthorityProfile.current()
    g = GeneralSettings.get()
    when = when or timezone.localdate()
    verify = f"{base_url.rstrip('/')}/v/{token}" if token else ""
    logos = {k: (bytes(lg.data) if (lg := Logo.objects.filter(kind=k).first()) else b"") for k, _ in AuthorityProfile.LOGO_KINDS}
    b = {}
    if branch:
        b = {"name": branch.name, "name_en": branch.name_en, "code": branch.code, "header_line": branch.header_line or branch.name,
             "signatory_name": branch.signatory_name, "signatory_title": branch.signatory_title, "address": branch.address,
             "phones": branch.phones, "email": branch.email, "footer": branch.footer}
    a = auth.as_context()
    return {
        "authority": a, "branch": b, "logo": logos,
        "document": {"number": number, "date": fmt_date(when), "date_hijri": hijri_str(when) if g["calendar"] != "gregorian" else "",
                     "title": title or doc_type.name, "type": doc_type.name, "verify_url": verify},
        "verification": {"url": verify, "qr_code": engine.qr_png(verify, scale=4, border=1) if verify else b""},
        "_image_mm": {"verification.qr_code": (22, 22), "logo.authority": (24, 24), "logo.republic": (24, 24), "logo.ministry": (24, 24)},
    }


# ---------------- الأجزاء المشتركة ----------------

def page(tpl, auth, landscape=None):
    m = tpl.margins() if tpl else [18, 16, 18, 16]
    return {"size": tpl.paper if tpl else "A4", "landscape": tpl.landscape if (tpl and landscape is None) else bool(landscape),
            "margins_mm": m, "font": "Noto Naskh Arabic", "font_size": 11, "rtl": True,
            "color": (auth.color or "#0b6e4f").lstrip("#").upper(), "page_numbers": tpl.page_numbers if tpl else True,
            "watermark": (tpl.watermark if tpl and tpl.watermark else auth.watermark) or None}


def header_blocks(v):
    right = [{"type": "para", "text": v("authority.republic"), "bold": True, "align": "center", "size": 11},
             {"type": "para", "text": v("authority.ministry"), "bold": True, "align": "center", "size": 11},
             {"type": "para", "text": v("authority.name"), "bold": True, "align": "center", "size": 11}]
    if v.ph or v("branch.header_line"):
        right.append({"type": "para", "text": v("branch.header_line"), "bold": True, "align": "center", "size": 10})
    left = [{"type": "para", "text": v("authority.republic_en"), "bold": True, "align": "center", "size": 9},
            {"type": "para", "text": v("authority.ministry_en"), "bold": True, "align": "center", "size": 9},
            {"type": "para", "text": v("authority.name_en"), "bold": True, "align": "center", "size": 9}]
    if v.ph or v("branch.name_en"):
        left.append({"type": "para", "text": v("branch.name_en"), "bold": True, "align": "center", "size": 9})
    logo_path = "logo.authority" if (v.ph or v("logo.authority")) else "logo.republic"
    return [{"type": "row", "widths": [5, 3, 5], "cells": [right, [v.image(logo_path, 24, 24)], left]}, {"type": "rule"}]


def footer_blocks(v, qr=True):
    right = [{"type": "para", "text": v.text("{{authority.address}}"), "size": 8, "align": "center"}]
    if v.ph or v("authority.phones"):
        right.append({"type": "para", "text": v.text("هاتف: {{authority.phones}}"), "size": 8, "align": "center"})
    mid = [v.image("verification.qr_code", 16, 16)] if qr else []
    mid.append({"type": "para", "text": v("authority.email"), "size": 8, "align": "center"})
    left = [{"type": "para", "text": v("authority.website"), "size": 8, "align": "center"}]
    return [{"type": "rule"}, {"type": "row", "widths": [5, 3, 5], "cells": [right, mid, left]}]


def parse_spec(text):
    """«حقول المستند»: أسطر «التسمية|المسار»، ثم #جدول (العنوان|item.المفتاح|العرض)، ثم #نص (فقرات)، ثم #توقيع (الصفة|مسار الاسم)."""
    spec = {"fields": [], "table": [], "text": [], "sign": []}
    sec = "fields"
    names = {"#حقول": "fields", "#جدول": "table", "#نص": "text", "#توقيع": "sign"}
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        if line in names:
            sec = names[line]
            continue
        if sec == "text":
            spec["text"].append(line)
            continue
        parts = [p.strip() for p in line.split("|")]
        if sec == "table":
            spec["table"].append((parts[0], parts[1] if len(parts) > 1 else "", float(parts[2]) if len(parts) > 2 and parts[2] else 2))
        elif sec == "sign":
            spec["sign"].append((parts[0], parts[1] if len(parts) > 1 else ""))
        else:
            spec["fields"].append((parts[0], parts[1] if len(parts) > 1 else ""))
    return spec


def generic_layout(doc_type, tpl, ctx, placeholders=False):
    auth = AuthorityProfile.current()
    v = Values(ctx, placeholders)
    spec = parse_spec(doc_type.fields_hint)
    body = [{"type": "heading", "text": v("document.title"), "size": 15, "align": "center"},
            {"type": "kv", "cols": 2, "rows": [["الرقم", v("document.number")], ["التاريخ", v.text("{{document.date}} {{document.date_hijri}}")]]}]
    if spec["fields"]:
        body.append({"type": "spacer", "mm": 3})
        body.append({"type": "kv", "cols": 2, "rows": [[lbl, v(path) if path else ""] for lbl, path in spec["fields"]]})
    for para in spec["text"]:
        body.append({"type": "para", "text": v.text(para), "align": "justify"})
    if spec["table"]:
        items = [{}] if placeholders else (lookup(ctx, "items") or [])
        rows = []
        for i, it in enumerate(items, 1):
            iv = Values({"item": {"n": i, **(it if isinstance(it, dict) else {})}}, placeholders)
            rows.append([iv(p) for _h, p, _w in spec["table"]])
        body.append({"type": "spacer", "mm": 3})
        body.append({"type": "table", "headers": [h for h, _p, _w in spec["table"]], "rows": rows,
                     "widths": [w for _h, _p, w in spec["table"]], "repeat_header": True, "font_size": 9})
    signs = spec["sign"] or [("المختص", ""), (v("branch.signatory_title") or "المدير المختص", "branch.signatory_name")]
    body.append({"type": "spacer", "mm": 8})
    body.append({"type": "signatures", "items": [{"title": t, "name": v(p) if p else ""} for t, p in signs]})
    return {"page": page(tpl, auth, doc_type.landscape if not tpl else None), "header": header_blocks(v),
            "footer": footer_blocks(v, qr=tpl.show_qr if tpl else True), "body": body}


BUILTIN = {}


def builtin(name):
    def deco(fn):
        BUILTIN[name] = fn
        return fn
    return deco


def build_layout(doc_type, tpl, ctx, placeholders=False):
    if tpl and tpl.kind == "layout" and tpl.layout:
        return substitute(tpl.layout, Values(ctx, placeholders))
    fn = BUILTIN.get(doc_type.builtin)
    if fn:
        return fn(doc_type, tpl, ctx, placeholders)
    return generic_layout(doc_type, tpl, ctx, placeholders)


def substitute(layout, v):
    def walk(x):
        if isinstance(x, dict):
            if x.get("type") == "image" and x.get("ph"):
                return v.image(x["ph"], x.get("width_mm", 24), x.get("height_mm", 24), x.get("align", "center"))
            return {k: walk(val) for k, val in x.items()}
        if isinstance(x, list):
            return [walk(i) for i in x]
        if isinstance(x, str):
            return v.text(x)
        return x
    return walk(layout)


def render(doc_type, tpl, ctx):
    """يعيد (docx, pdf). قالب Word المرفوع يُملأ مباشرة؛ ونسخة PDF تُبنى من تصميم النظام للمستند نفسه."""
    layout = build_layout(doc_type, tpl if tpl and tpl.kind != "docx" else None, ctx)
    pdf = engine.render_pdf(layout)
    if tpl and tpl.kind == "docx" and tpl.file:
        docx = engine.fill_docx_template(bytes(tpl.file), ctx)
    else:
        docx = engine.render_docx(layout)
    return docx, pdf


def word_template(doc_type, tpl=None):
    """قالب Word قابل للتعديل: نفس التصميم لكن بالعلامات {{…}} بدل القيم، يعدّله الموظف في Word ثم يرفعه."""
    return engine.render_docx(build_layout(doc_type, tpl if tpl and tpl.kind != "docx" else None, {}, placeholders=True))


from . import layouts  # noqa: E402,F401  (تسجيل التصاميم المدمجة)
