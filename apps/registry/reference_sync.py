"""Offline-first, read-mostly reference catalogue synchronization."""
import hashlib
import json
import os
import re
import threading
import urllib.error
import urllib.request
from pathlib import Path

from django.db import close_old_connections, transaction
from django.utils import timezone

from apps.core.rules import arabic_normalize
from .models import ReferenceEntry, ReferenceSyncState
from .reference_import import SPECS

ENDPOINT = "https://br-sparkling-pine-bhbn947a-catalogsync.compute.c-10.eu-central-1.aws.neon.tech/"
MAX_BYTES = 24_000_000
LOCK = threading.RLock()
START_LOCK = threading.Lock()
_started = False


class SyncError(ValueError):
    pass


def state():
    return ReferenceSyncState.objects.get_or_create(
        pk=1, defaults={"dirty": ReferenceEntry.objects.exists()}
    )[0]


def _key_path():
    # Do not put credentials in SQLite or normal application database backups.
    db = os.environ.get("NMDP_DB")
    if not db or not os.environ.get("NMDP_STANDALONE"):
        raise SyncError("تهيئة المزامنة المحلية متاحة في النسخة المستقلة فقط.")
    return Path(db).parent / "reference-sync.key"


def read_key():
    try:
        return _key_path().read_text(encoding="ascii").strip()
    except (OSError, UnicodeError, SyncError):
        return ""


def set_read_key(key):
    key = key.strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", key):
        raise SyncError("مفتاح القراءة غير صالح.")
    path = _key_path()
    tmp = path.with_suffix(".tmp")
    with LOCK:
        try:
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="ascii") as f:
                f.write(key)
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


def clear_read_key():
    with LOCK:
        _key_path().unlink(missing_ok=True)


def validate_records(records):
    if not isinstance(records, dict) or set(records) != set(SPECS):
        raise SyncError("بنية الدليل غير متطابقة.")
    result = {}
    for category, (_, headers, keys, label_idx) in SPECS.items():
        rows = records[category]
        if not isinstance(rows, list) or len(rows) > 100000:
            raise SyncError("عدد السجلات غير صالح.")
        seen = set()
        result[category] = []
        for row in rows:
            if not isinstance(row, list) or len(row) != len(headers) or any(not isinstance(v, str) for v in row):
                raise SyncError("بنية أحد السجلات غير صالحة.")
            if any(len(v) > 10000 for v in row) or any(not row[i] for i in keys) or not row[label_idx]:
                raise SyncError("قيمة مرجعية ناقصة أو طويلة.")
            code = "|".join(row[i] for i in keys)
            if code in seen or len(code) > 160 or len(row[label_idx]) > 500:
                raise SyncError("كود مكرر أو غير صالح.")
            seen.add(code)
            result[category].append((code, row[label_idx], row))
    ids = {c: {r[0] for r in rows} for c, rows in result.items()}
    if not result["products"]:
        raise SyncError("لا يجوز استبدال الدليل بملف فارغ.")
    for _, _, row in result["products"]:
        if row[3] not in ids["factories"]:
            raise SyncError("مرجع مصدر تصنيع غير موجود.")
    for _, _, row in result["company_factories"]:
        if row[0] not in ids["companies"] or row[2] not in ids["factories"]:
            raise SyncError("رابط شركة ومصدر غير صالح.")
    for _, _, row in result["supplier_products"]:
        if row[0] not in ids["products"] or row[2] not in ids["suppliers"]:
            raise SyncError("رابط مورد وصنف غير صالح.")
    return result


def _entries(dataset):
    return [
        ReferenceEntry(category=c, source_code=code, label=label, values=values,
                       search_text=arabic_normalize(" ".join(values)))
        for c, rows in dataset.items() for code, label, values in rows
    ]


def replace_local(dataset, digest=None):
    entries = _entries(dataset)
    if not entries:
        raise SyncError("الدليل فارغ.")
    with LOCK, transaction.atomic():
        s = state()
        s = ReferenceSyncState.objects.select_for_update().get(pk=s.pk)
        ReferenceEntry.objects.all().delete()
        ReferenceEntry.objects.bulk_create(entries, batch_size=500)
        s.dirty = digest is None
        if digest:
            s.remote_digest = digest
            s.last_synced = timezone.now()
            s.last_checked = s.last_synced
        s.last_error = ""
        s.save()


def snapshot():
    records = {c: [] for c in SPECS}
    for category, values in ReferenceEntry.objects.order_by("category", "source_code").values_list("category", "values").iterator():
        if category not in records:
            raise SyncError("فئة غير معروفة في الدليل المحلي.")
        records[category].append(values)
    validate_records(records)
    data = json.dumps({"version": 1, "records": records}, ensure_ascii=False,
                      sort_keys=True, separators=(",", ":")).encode("utf-8")
    if len(data) > MAX_BYTES:
        raise SyncError("حجم الدليل يتجاوز الحد.")
    return data


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _request(method, key, body=None, headers=None):
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", key or ""):
        raise SyncError("مفتاح المزامنة غير صالح.")
    request = urllib.request.Request(
        ENDPOINT, data=body, method=method,
        headers={"Authorization": "Bearer " + key, "Content-Type": "application/json",
                 "Accept": "application/json", **(headers or {})},
    )
    try:
        with urllib.request.build_opener(NoRedirect()).open(request, timeout=30) as res:
            data = res.read(MAX_BYTES + 1)
            if len(data) > MAX_BYTES:
                raise SyncError("حجم الاستجابة غير صالح.")
            return res.status, data, res.headers.get("ETag", "").strip('"')
    except urllib.error.HTTPError as exc:
        try:
            if exc.code in (304, 404, 409):
                return exc.code, b"", ""
            if exc.code in (401, 403):
                raise SyncError("مفتاح المزامنة غير معتمد.")
            raise SyncError("تعذر الاتصال بخدمة المزامنة.")
        finally:
            exc.close()
    except (OSError, TimeoutError):
        raise SyncError("لا يوجد اتصال بالخدمة؛ البيانات المحلية محفوظة.") from None


def pull(force=False):
    """Pull only a complete and verified snapshot; never replace unsynced edits silently."""
    with LOCK:
        s = state()
        key = read_key()
        if not key:
            raise SyncError("لم تتم تهيئة مفتاح القراءة.")
        if s.dirty and not force:
            raise SyncError("توجد نسخة محلية غير منشورة. انشرها أو اختر الاستبدال صراحة.")
        headers = {"If-None-Match": '"' + s.remote_digest + '"'} if s.remote_digest and not force else {}
        try:
            status, body, digest = _request("GET", key, headers=headers)
            if status == 404:
                raise SyncError("الدليل المركزي لم يُنشر بعد.")
            if status == 304:
                s.last_checked = timezone.now()
                s.last_error = ""
                s.save(update_fields=["last_checked", "last_error"])
                return False
            if status != 200 or not re.fullmatch(r"[0-9a-f]{64}", digest) or hashlib.sha256(body).hexdigest() != digest:
                raise SyncError("فشل التحقق من سلامة النسخة.")
            payload = json.loads(body)
            if not isinstance(payload, dict) or payload.get("version") != 1:
                raise SyncError("نسخة غير متوافقة.")
            dataset = validate_records(payload.get("records"))
            replace_local(dataset, digest)
            return True
        except (SyncError, ValueError, TypeError):
            s = state()
            s.last_checked = timezone.now()
            s.last_error = "لم تكتمل المزامنة؛ النسخة المحلية محفوظة."
            s.save(update_fields=["last_checked", "last_error"])
            raise


def publish(write_key):
    """Compare-and-swap on the cloud revision; no overwrite of a concurrent update."""
    with LOCK:
        s = state()
        data = snapshot()
        digest = hashlib.sha256(data).hexdigest()
        # Read the current cloud revision, including on a first-time publisher.
        status, _, remote = _request("GET", write_key)
        if status == 200 and remote == digest:
            pass
        else:
            expected = s.remote_digest or "new"
            if status == 200 and remote != expected:
                raise SyncError("توجد نسخة أحدث في المركز. لم يُستبدل الدليل.")
            if status == 404 and expected != "new":
                raise SyncError("النسخة المركزية السابقة غير متاحة. لم يُنشر الدليل.")
            if status not in (200, 404):
                raise SyncError("تعذر التحقق من النسخة المركزية.")
            status, _, result = _request("PUT", write_key, data, {"If-Match": expected})
            if status == 409:
                raise SyncError("تعارض في النسخة المركزية. لم يُستبدل الدليل.")
            if status != 200 or result != digest:
                raise SyncError("تعذر تأكيد نشر النسخة.")
        s.remote_digest = digest
        s.dirty = False
        s.last_synced = timezone.now()
        s.last_checked = s.last_synced
        s.last_error = ""
        s.save()
        return digest


def start_auto_sync():
    """Run only while the standalone application is open."""
    global _started
    with START_LOCK:
        if _started:
            return
        _started = True

    def worker():
        import time
        while True:
            close_old_connections()
            try:
                if read_key() and not state().dirty:
                    pull()
            except Exception:
                # Never prevent opening the offline application.
                pass
            finally:
                close_old_connections()
            time.sleep(15 * 60)

    threading.Thread(target=worker, daemon=True, name="reference-sync").start()
