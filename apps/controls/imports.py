import csv, io, zipfile
from django.core.exceptions import ValidationError
from .service import eligible_batches


def parse(upload):
    if upload.size > 2 * 1024 * 1024:
        raise ValidationError("الملف أكبر من 2 ميغابايت")
    try:
        if upload.name.lower().endswith(".xlsx"):
            from openpyxl import load_workbook

            with zipfile.ZipFile(upload) as z:
                if sum(x.file_size for x in z.infolist()) > 12000000:
                    raise ValidationError("الملف بعد فك الضغط كبير")
            upload.seek(0)
            wb = load_workbook(upload, read_only=True, keep_links=False)
            try:
                rows = list(
                    wb.active.iter_rows(max_row=202, max_col=3, values_only=True)
                )
            finally:
                wb.close()
        else:
            rows = list(csv.reader(io.StringIO(upload.read().decode("utf-8-sig"))))
    except ImportError:
        raise ValidationError("تحتاج قراءة Excel إلى نسخة الخادم. استخدم CSV هنا.")
    except Exception as e:
        raise ValidationError(
            "تعذرت قراءة الملف. تحقق من صيغة Excel أو CSV UTF-8."
        ) from e
    if not rows:
        raise ValidationError("الملف فارغ")
    header = tuple(str(v or "").strip() for v in rows[0])
    legacy = header == ("التشغيلة", "الكمية", "البونص")
    if not legacy and header not in (("التشغيلة", "الكمية"), ("التشغيلة", "الكمية", "")):
        raise ValidationError("الأعمدة المطلوبة: التشغيلة، الكمية")
    result = []
    for n, row in enumerate(rows[1:], 2):
        if not any(row):
            continue
        if n > 201 or len(row) not in (2,3):
            raise ValidationError("المسموح 200 صف بعمودين")
        code, q = row[:2]
        extra = (row[2] or 0) if legacy and len(row) == 3 else 0
        matches = eligible_batches().filter(number__iexact=str(code).strip())
        if matches.count() != 1:
            raise ValidationError(f"سطر {n} • التشغيلة غير مسجلة أو غير صالحة أو غير فريدة")
        if not str(q).isdecimal() or not str(extra).isdecimal() or int(q) + int(extra) <= 0:
            raise ValidationError(f"سطر {n} • أدخل كمية صحيحة أكبر من صفر")
        result.append(dict(batch=matches.get().pk, qty=int(q)+int(extra)))
    if not result:
        raise ValidationError("لا توجد أصناف")
    return result
