"""Offline Arabic PDFs and authenticated Android Downloads export.

The Android shell and signing base remain untouched. The local Django
process saves only documents that the existing views have authorized.
"""
import base64
import logging
import os
import re
import tempfile
from pathlib import Path

from django.http import HttpResponse
from django.shortcuts import render
from .pdf_engine.pdf import render_pdf
from .pdf_engine.png import qr_png

log = logging.getLogger(__name__)
WARNING = "نموذج تجريبي • غير صالح للاستخدام الرسمي"


def para(text, **options):
    return dict(type="para", text=str(text or ""), **options)


def table(headers, rows, widths=None):
    block = dict(type="table", headers=list(headers), rows=[[str(v if v is not None else "") for v in r] for r in rows],
                 repeat_header=True, font_size=9)
    if widths:
        block["widths"] = widths
    return block


def layout_pdf(heading, title, fields, footer="", extra=(), qr=None, logo=None):
    header = [para("الجمهورية اليمنية", align="center", bold=True),
              *[para(line, align="center", bold=True, size=11) for line in heading if line],
              para(WARNING, align="center", size=9), {"type": "rule"}]
    if logo:
        try:
            data = base64.b64decode(logo.split(",", 1)[1], validate=True)
            if data.startswith((b"\x89PNG\r\n\x1a\n", b"\xff\xd8")):
                header.insert(0, {"type": "image", "data": data, "width_mm": 18, "height_mm": 18, "align": "center"})
        except (ValueError, IndexError):
            log.warning("Invalid optional document logo")
    body = [{"type": "heading", "text": str(title), "align": "center", "size": 15},
            table(["البيان", "التفاصيل"], fields, [1, 2])]
    if qr:
        body += [{"type": "image", "data": qr_png(qr, scale=5, border=4), "width_mm": 24, "height_mm": 24, "align": "center"},
                 para("رمز التحقق", align="center", size=8)]
    body.extend(extra)
    return render_pdf({"page": {"size": "A4", "rtl": True, "font_size": 11, "color": "155440",
                                "margins_mm": [14, 14, 14, 14], "page_numbers": True},
                       "header": header, "body": body,
                       "footer": [{"type": "rule"}, para(footer, align="center", size=8)]})


def permit_pdf(s, o, title, info, head, rows, footer, number):
    appendix = [{"type": "pagebreak"},
                {"type": "heading", "text": "كشف التشغيلات • " + str(number), "align": "center", "size": 13},
                table(head, rows, [3, 1.5, 1.5, 2] if len(head) == 4 else [3, 1.5, 1.5, 1, 1, 1])]
    return layout_pdf([o["ministry"], o["name"], s["branch"]], title, info, footer,
                      appendix, s["url"], s.get("logo"))


def example_pdf(h, title, fields, extra=()):
    footer = " • ".join(str(h.get(k) or "") for k in ("location", "direct", "address", "phone", "email", "footer"))
    return layout_pdf([h.get("ministry"), h.get("name"), h.get("branch")],
                      title, fields, footer, extra, logo=h.get("logo"))


def memo_pdf(item, h):
    def get(key, default=""):
        return item.get(key, default) if isinstance(item, dict) else getattr(item, key, default)
    recipient = get("recipient")
    author = get("author")
    fields = [("رقم المذكرة", get("pk")), ("التاريخ", get("created")),
              ("الجهة المستلمة", getattr(recipient, "name", "") if recipient else "ملاحظة داخلية للفرع"),
              ("حررها", (author.get_full_name() or author.username) if author else ""),
              ("الموضوع", get("subject"))]
    if get("reply_to_id"):
        fields.append(("إشارة إلى المذكرة", get("reply_to_id")))
    return example_pdf(h, get("subject"), fields, [para(get("body"))])


def android_available():
    if not os.environ.get("NMDP_STANDALONE"):
        return False
    try:
        from java import jclass
        return jclass("android.os.Build$VERSION").SDK_INT >= 29
    except Exception:
        return False


def save_to_downloads(data, filename):
    """Atomic public Download/NMDP entry via scoped storage; no broad permissions."""
    from java import jclass
    from java import jint
    from django.conf import settings

    # Use the application context, not a new Activity or unauthenticated URL.
    context = jclass("org.beeware.android.MainActivity").singletonThis.getApplicationContext()
    resolver = context.getContentResolver()
    values = jclass("android.content.ContentValues")()
    values.put("_display_name", filename)
    values.put("mime_type", "application/pdf")
    values.put("relative_path", "Download/NMDP")
    values.put("is_pending", jclass("java.lang.Integer").valueOf(jint(1)))
    collection = jclass("android.provider.MediaStore$Downloads").getContentUri("external_primary")
    uri = None
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=Path(settings.DATABASES["default"]["NAME"]).parent, delete=False) as f:
            temporary = f.name
            f.write(data)
        uri = resolver.insert(collection, values)
        if uri is None:
            raise OSError("Unable to create download")
        source = jclass("java.io.FileInputStream")(temporary)
        try:
            output = resolver.openOutputStream(uri, "w")
            if output is None:
                raise OSError("Unable to write download")
            try:
                count = jclass("android.os.FileUtils").copy(source, output)
                if int(count) != len(data):
                    raise OSError("Incomplete write")
            finally:
                output.close()
        finally:
            source.close()
        values.clear()
        values.put("is_pending", jclass("java.lang.Integer").valueOf(jint(0)))
        if resolver.update(uri, values, None, None) != 1:
            raise OSError("Unable to finalize download")
        saved_uri = uri
        uri = None
        return str(saved_uri.toString())
    finally:
        if uri is not None:
            resolver.delete(uri, None, None)
        if temporary:
            Path(temporary).unlink(missing_ok=True)


def pdf_response(request, data, filename, back):
    from django.utils.http import content_disposition_header
    data = bytes(data)
    if not data.startswith(b"%PDF-") or not data.rstrip().endswith(b"%%EOF"):
        return HttpResponse("تعذّر التحقق من سلامة ملف PDF.", status=500)
    filename = re.sub(r'[^\w.-]+', '-', filename, flags=re.UNICODE).strip(".-") or "document.pdf"
    if not filename.lower().endswith(".pdf"):
        filename += ".pdf"
    if android_available():
        if request.method != "POST":
            return render(request, "controls/pdf_saved.html", dict(back=back, filename=filename, confirm=True))
        try:
            save_to_downloads(data, filename)
        except Exception:
            log.exception("Android PDF save failed")
            return render(request, "controls/pdf_saved.html", dict(back=back, filename=filename, failed=True), status=503)
        response = render(request, "controls/pdf_saved.html", dict(back=back, filename=filename, saved=True))
    else:
        response = HttpResponse(data, content_type="application/pdf")
        response["Content-Disposition"] = content_disposition_header(True, filename)
        response["Content-Length"] = str(len(data))
    response["Cache-Control"] = "private, no-store"
    return response
