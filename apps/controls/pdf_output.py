"""Offline Arabic PDFs and authenticated Android Downloads export.

The Android shell and signing base remain untouched. The local Django
process saves only documents that the existing views have authorized.
"""
import base64
import logging
import os
import re
import unicodedata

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
    return render_pdf({"page": {"size": "A4", "rtl": True, "font_size": 11, "color": "455c25",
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
    return layout_pdf([h.get("ministry"), h.get("name"), h.get("branch"), h.get("profile_label"), h.get("profile_mark")],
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


def safe_filename(value, extension="pdf"):
    # Keep Arabic and spaces, replace path separators/control characters.
    stem = unicodedata.normalize("NFC", str(value or "مستند"))
    suffix = "." + extension
    if stem.lower().endswith(suffix):
        stem = stem[:-len(suffix)]
    stem = "".join(ch if unicodedata.category(ch)[0] in ("L", "N", "M") or ch in " -_()." else "-" for ch in stem)
    stem = re.sub(r"\s+", " ", stem).strip(" .-") or "مستند"
    # Android filesystem components are limited in bytes, not characters.
    return stem.encode("utf-8")[:220].decode("utf-8", "ignore").rstrip(" .-") + suffix


def document_filename(title, company, number, extension="pdf"):
    # Put the identifier first, so long company names cannot truncate it.
    return safe_filename(" - ".join(str(v) for v in (title, number, company) if v), extension)


def permit_filename(p, extension="pdf"):
    from .permit_layout import LAYOUT_REVISION
    snapshot = p.snapshot or {}
    title = "تصريح رجوع تجريبي" if p.kind == "return" else "تصريح نقل تجريبي"
    company = snapshot.get("company") or snapshot.get("sender") or "منشأة"
    return document_filename(title, company, p.number or ("مسودة-" + str(p.pk)), extension)


def android_available():
    if not os.environ.get("NMDP_STANDALONE"):
        return False
    try:
        from java import jclass
        return jclass("android.os.Build$VERSION").SDK_INT >= 29
    except Exception:
        return False


class AndroidSaveError(OSError):
    def __init__(self, stage, cause):
        self.stage = stage
        self.error_kind = type(cause).__name__
        super().__init__(stage)


def _download_name(resolver, uri, fallback):
    cursor = None
    try:
        cursor = resolver.query(uri, None, None, None, None)
        if cursor is not None and cursor.moveToFirst():
            index = cursor.getColumnIndex("_display_name")
            if index >= 0:
                return str(cursor.getString(index)) or fallback
    except Exception:
        log.warning("Could not read actual Android download name")
    finally:
        if cursor is not None:
            try:
                cursor.close()
            except Exception:
                pass
    return fallback


def save_to_downloads(data, filename):
    """Write authenticated PDF bytes to the Android MediaStore via its owned fd.

    String ContentValues avoid ambiguous Java numeric overloads in Chaquopy.
    A duplicated descriptor lets Python write bytes directly, without a Java
    temporary file, boxed integers, or FileUtils.copy overload resolution.
    """
    from java import jclass
    uri = resolver = None
    stage = "اتصال بنظام حفظ أندرويد"
    try:
        activity = jclass("org.beeware.android.MainActivity").singletonThis
        if activity is None:
            raise OSError("Activity unavailable")
        context = activity.getApplicationContext()
        resolver = context.getContentResolver()
        stage = "تهيئة بيانات الملف"
        values = jclass("android.content.ContentValues")()
        # MediaStore converts string values for numeric columns via getAsInteger.
        values.put("_display_name", str(filename))
        values.put("mime_type", "application/pdf")
        values.put("relative_path", "Download/NMDP/")
        values.put("is_pending", "1")
        stage = "إنشاء ملف في التنزيلات"
        collection = jclass("android.provider.MediaStore$Downloads").getContentUri("external_primary")
        uri = resolver.insert(collection, values)
        if uri is None:
            raise OSError("Unable to create download")
        stage = "فتح ملف التنزيل للكتابة"
        descriptor = resolver.openFileDescriptor(uri, "w")
        if descriptor is None:
            raise OSError("Unable to open download")
        try:
            stage = "كتابة بيانات PDF"
            # Android retains ownership of the original descriptor.
            with os.fdopen(os.dup(int(descriptor.getFd())), "wb") as target:
                if target.write(data) != len(data):
                    raise OSError("Incomplete write")
                target.flush()
                if os.fstat(target.fileno()).st_size != len(data):
                    raise OSError("Unexpected file size")
        finally:
            descriptor.close()
        stage = "إظهار الملف في التنزيلات"
        published = jclass("android.content.ContentValues")()
        published.put("is_pending", "0")
        if resolver.update(uri, published, None, None) != 1:
            raise OSError("Unable to finalize download")
        result = {"uri": str(uri.toString()), "filename": _download_name(resolver, uri, filename)}
        uri = None
        return result
    except Exception as exc:
        raise AndroidSaveError(stage, exc) from exc
    finally:
        if uri is not None and resolver is not None:
            try:
                resolver.delete(uri, None, None)
            except Exception:
                log.warning("Could not remove incomplete Android download", exc_info=True)


def _android_context():
    from java import jclass
    activity = jclass("org.beeware.android.MainActivity").singletonThis
    if activity is None:
        raise OSError("Activity unavailable")
    return activity, activity.getApplicationContext()


def _view_intent(uri):
    from java import jclass
    Intent = jclass("android.content.Intent")
    intent = Intent(Intent.ACTION_VIEW)
    intent.setDataAndType(jclass("android.net.Uri").parse(uri), "application/pdf")
    intent.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_ACTIVITY_NEW_TASK)
    return intent


def open_saved_pdf(uri):
    activity, _ = _android_context()
    activity.startActivity(_view_intent(uri))


def notify_saved_pdf(uri, filename):
    """Best effort, without granting permissions or changing OS settings."""
    try:
        from java import jclass
        import zlib
        _, context = _android_context()
        manager = context.getSystemService("notification")
        if manager is None or not manager.areNotificationsEnabled():
            return False
        channel_id = "nmdp_downloads"
        Manager = jclass("android.app.NotificationManager")
        channel = jclass("android.app.NotificationChannel")(channel_id, "الملفات المحفوظة", Manager.IMPORTANCE_DEFAULT)
        manager.createNotificationChannel(channel)
        if manager.getNotificationChannel(channel_id).getImportance() == Manager.IMPORTANCE_NONE:
            return False
        ident = zlib.crc32(uri.encode("utf-8")) & 0x7fffffff
        PendingIntent = jclass("android.app.PendingIntent")
        pending = PendingIntent.getActivity(context, ident, _view_intent(uri),
            PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT)
        builder = jclass("android.app.Notification$Builder")(context, channel_id)
        builder.setSmallIcon(jclass("android.R$drawable").stat_sys_download_done)
        builder.setContentTitle("تم حفظ ملف PDF")
        builder.setContentText(filename)
        builder.setContentIntent(pending)
        builder.setAutoCancel(True)
        builder.setVisibility(jclass("android.app.Notification").VISIBILITY_PRIVATE)
        manager.notify(ident, builder.build())
        return True
    except Exception:
        log.warning("Android download notification unavailable", exc_info=True)
        return False


def _saved_token(request, uri):
    from django.core import signing
    return signing.dumps({"uri": uri, "user": request.user.pk, "path": request.get_full_path()},
                         salt="nmdp.pdf.saved")


def _saved_uri(request, token):
    from django.core import signing
    try:
        data = signing.loads(token, salt="nmdp.pdf.saved", max_age=86400)
        uri = data["uri"]
        if data["user"] == request.user.pk and data["path"] == request.get_full_path() and re.fullmatch(r"content://media/[A-Za-z0-9_]+/downloads/[0-9]+", uri):
            return uri
    except (signing.BadSignature, KeyError, TypeError, ValueError):
        pass
    return None


def pdf_response(request, data, filename, back):
    from django.utils.http import content_disposition_header
    data = bytes(data)
    if not data.startswith(b"%PDF-") or not data.rstrip().endswith(b"%%EOF"):
        return HttpResponse("تعذّر التحقق من سلامة ملف PDF.", status=500)
    filename = safe_filename(filename)
    if android_available():
        if request.method == "POST" and request.POST.get("pdf_action") == "open":
            token = request.POST.get("saved_token", "")
            uri = _saved_uri(request, token)
            if not uri:
                return HttpResponse("انتهت صلاحية رابط الملف، افتحه من التنزيلات.", status=403)
            opened = True
            try:
                open_saved_pdf(uri)
            except Exception:
                opened = False
                log.warning("Could not open saved PDF", exc_info=True)
            response = render(request, "controls/pdf_saved.html", dict(back=back, filename=filename, saved=True,
                saved_token=token, open_failed=not opened, opened=opened))
            response["Cache-Control"] = "private, no-store"
            return response
        if request.method != "POST":
            return render(request, "controls/pdf_saved.html", dict(back=back, filename=filename, confirm=True))
        try:
            saved = save_to_downloads(data, filename)
        except Exception as exc:
            log.exception("Android PDF save failed")
            response = render(request, "controls/pdf_saved.html", dict(
                back=back, filename=filename, failed=True,
                error_stage=getattr(exc, "stage", "الاتصال بخدمة حفظ الملفات"),
                error_kind=getattr(exc, "error_kind", type(exc).__name__)), status=503)
            response["Cache-Control"] = "private, no-store"
            return response
        actual_name = saved.get("filename", filename) if isinstance(saved, dict) else filename
        uri = saved.get("uri") if isinstance(saved, dict) else None
        token = _saved_token(request, uri) if uri and re.fullmatch(r"content://media/[A-Za-z0-9_]+/downloads/[0-9]+", uri) else ""
        notified = notify_saved_pdf(uri, actual_name) if token else False
        response = render(request, "controls/pdf_saved.html", dict(back=back, filename=actual_name,
            saved=True, saved_token=token, notified=notified))
    else:
        response = HttpResponse(data, content_type="application/pdf")
        response["Content-Disposition"] = content_disposition_header(True, filename)
        response["Content-Length"] = str(len(data))
    response["Cache-Control"] = "private, no-store"
    return response
