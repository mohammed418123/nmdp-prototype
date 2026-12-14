"""التحديث الصغير: ينزّل التطبيق ملفات النظام التي تغيّرت فقط بدل التطبيق كاملًا.

التطبيق جزآن:
- الأساس: بايثون ومكتباته وواجهة أندرويد. لا يتغيّر إلا نادرًا، وتغييره يحتاج نسخة كاملة.
- كود النظام: الشاشات والقوائم والتنسيق وقواعد العمل. صغير (مئات الكيلوبايتات) ويتغيّر كثيرًا.

كل بناء ينشر مع ملف التطبيق حزمة لكود النظام (nmdp-code.zip) وتوقيعها (nmdp-code.sig).
التوقيع بمفتاح توقيع التطبيق نفسه، والتطبيق يحمل مفتاحه العام، فلا يقبل إلا حزمة وقّعناها.
والحزمة تحمل بصمة الأساس الذي بُنيت عليه، فلا تُطبَّق على تطبيق أساسه مختلف.

تُنزَّل الحزمة في الخلفية وتُفحص وتُفك في مجلد بيانات التطبيق، وتعمل عند فتح التطبيق
التالي. وإن تعطّل التشغيل بها يعود التطبيق تلقائيًا إلى الكود الذي جاء معه.
"""
import hashlib
import io
import json
import shutil
import urllib.request
import zipfile
from pathlib import Path

MAX_DOWNLOAD = 20 * 1024 * 1024
UA = {"User-Agent": "nmdp-app"}

# بداية DigestInfo لـ SHA-256 في توقيع RSA (PKCS#1 v1.5)
_SHA256_PREFIX = bytes.fromhex("3031300d060960864801650304020105000420")


def log(*a):
    print("NMDP OTA:", *a, flush=True)


def verify(data, sig, n_hex, e):
    """يتحقق من توقيع RSA-SHA256 (PKCS#1 v1.5) بلا مكتبات خارجية."""
    n = int(n_hex, 16)
    k = (n.bit_length() + 7) // 8
    if len(sig) != k:
        return False
    em = pow(int.from_bytes(sig, "big"), int(e), n).to_bytes(k, "big")
    t = _SHA256_PREFIX + hashlib.sha256(data).digest()
    expected = b"\x00\x01" + b"\xff" * (k - len(t) - 3) + b"\x00" + t
    return em == expected


# ---------------------------------------------------------------- الحالة على الهاتف

def _state_path(data_dir):
    return Path(data_dir) / "code" / "state.json"


def _load(data_dir):
    try:
        return json.loads(_state_path(data_dir).read_text())
    except Exception:
        return {}


def _save(data_dir, st):
    p = _state_path(data_dir)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(st))
    tmp.replace(p)


def select(data_dir, bundled_build, base):
    """يختار الكود الذي يعمل به التطبيق الآن: (مجلد التحديث أو None، رقم النسخة).

    يُستعمل التحديث فقط إن كان أحدث من الكود المضمّن وعلى الأساس نفسه، ولم يتعطّل من قبل.
    إن بدأ تشغيل سابق بالتحديث ولم يكتمل، يُعدّ التحديث معطّلًا ويعود التطبيق للكود المضمّن.
    """
    st = _load(data_dir)
    active, bad = st.get("active"), set(st.get("bad", []))
    if st.get("trying") and st.get("tries", 0) >= 2:
        # بدأ التشغيل بالتحديث مرتين ولم يكتمل: نعدّه معطّلًا (مرة واحدة قد تكون إغلاقًا عاديًا)
        log("update", st["trying"], "did not start twice; going back")
        bad.add(st["trying"])
        st.update(bad=sorted(bad), trying=None, tries=0)
        _save(data_dir, st)
        active = None if active in bad else active
    if st.get("active") in bad and st.get("base") == base:
        active = st.get("previous")
        st.update(active=active, previous=None, trying=None, tries=0)
        _save(data_dir, st)
    folder = Path(data_dir) / "code" / str(active) if active else None
    if (active and active > int(bundled_build or 0) and active not in bad and st.get("base") == base
            and folder and (folder / "manifest.json").exists()):
        st["tries"] = st.get("tries", 0) + 1 if st.get("trying") == active else 1
        st["trying"] = active
        _save(data_dir, st)
        log("running update", active)
        return folder, active
    return None, int(bundled_build or 0)


def started(data_dir):
    """يُستدعى بعد أن يعمل النظام: التشغيل بالتحديث نجح."""
    st = _load(data_dir)
    if st.get("trying"):
        st.update(trying=None, tries=0)
        _save(data_dir, st)


def failed(data_dir, build):
    st = _load(data_dir)
    st["bad"] = sorted(set(st.get("bad", [])) | {build})
    st.update(trying=None, tries=0)
    _save(data_dir, st)


# ---------------------------------------------------------------- التنزيل والتثبيت

def _get(url, timeout=30, progress=None, size=None):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        total = size or int(r.headers.get("Content-Length") or 0)
        if type(total) is not int or not 0 <= total <= MAX_DOWNLOAD:
            raise ValueError("invalid size")
        data = bytearray()
        previous = -1
        while True:
            chunk = r.read(16384)
            if not chunk:
                break
            data.extend(chunk)
            if len(data) > (total or MAX_DOWNLOAD):
                raise ValueError("unexpected size")
            percent = min(99, len(data) * 100 // total) if total else None
            if progress and percent != previous:
                progress(percent)
                previous = percent
        if total and len(data) != total:
            raise ValueError("incomplete download")
        data = bytes(data)
    if len(data) > MAX_DOWNLOAD:
        raise ValueError("too large")
    return data


def _try_delta(cache, release, running, pubkey, archive, progress):
    from . import apk_delta, full_update
    info = release.get("delta")
    old = cache / f"{running}.zip"
    if not isinstance(info, dict) or info.get("previous") != running or not old.is_file():
        return False
    patch = archive.with_suffix(".delta")
    try:
        full_update._artifact(info)
        if info["size"] >= release["size"]:
            return False
        assets = release["assets"]
        proof = _get(assets["code.delta.sig"])
        full_update.download(assets["code.delta"], patch, info, progress)
        if not verify(patch.read_bytes(), proof, *pubkey):
            return False
        apk_delta.apply(old, patch, archive, info["target"], release["size"])
        return True
    except (ValueError, KeyError, TypeError, OSError):
        return False
    finally:
        patch.unlink(missing_ok=True)


def install(data_dir, release, running_build, base, pubkey, progress=None):
    """ينزّل حزمة النظام من الإصدار ويثبّتها إن كانت أحدث وموقّعة ومن الأساس نفسه.

    يعيد (الحالة، الحجم بالبايت). الحالة واحدة من:
    installed: نزلت وتعمل عند فتح التطبيق التالي.
    pending: نزلت من قبل وتنتظر إعادة الفتح.
    nofit: لا حزمة صغيرة تناسب هذا التطبيق (تغيّر أساسه)، فيلزم التطبيق كاملًا.
    skip: لا شيء أحدث، أو هذه النسخة تعطّلت من قبل.
    """
    build, assets = release["build"], release["assets"]
    if build <= running_build:
        return "skip", 0
    if "nmdp-code.zip" not in assets or "nmdp-code.sig" not in assets:
        return "nofit", 0
    st = _load(data_dir)
    if build in st.get("bad", []):
        return "skip", 0
    if st.get("active") == build and st.get("base") == base:
        return "pending", 0
    sig = _get(assets["nmdp-code.sig"])
    size = release.get("size")
    if size is not None:
        if type(size) is not int or not 0 < size <= MAX_DOWNLOAD:
            raise ValueError("invalid code size")
        from .full_update import download
        cache = Path(data_dir) / "code"
        cache.mkdir(parents=True, exist_ok=True)
        archive = cache / f"{build}.zip"
        # Code archives use a detached RSA-SHA256 signature, checked before extraction.
        report = lambda n: progress(min(n, 99)) if progress else None
        if not _try_delta(cache, release, running_build, pubkey, archive, report):
            download(assets["nmdp-code.zip"], archive, {"size": size}, report)
        data = archive.read_bytes()
    else:
        data = _get(assets["nmdp-code.zip"], progress=progress)
    if not verify(data, sig, *pubkey):
        log("signature check failed for", build)
        return "nofit", 0  # موقّعة بمفتاح آخر: لا تُستعمل أبدًا، والتطبيق الكامل هو الطريق
    zf = zipfile.ZipFile(io.BytesIO(data))
    man = json.loads(zf.read("manifest.json"))
    if man.get("build") != build or man.get("base") != base:
        log("bundle", man, "does not fit this app (base", base, ")")
        return "nofit", 0
    root = Path(data_dir) / "code"
    root.mkdir(parents=True, exist_ok=True)
    for name in zf.namelist():
        p = Path(name)
        if p.is_absolute() or ".." in p.parts:
            raise ValueError("bad path in bundle")
    tmp = root / f"{build}.tmp"
    shutil.rmtree(tmp, ignore_errors=True)
    zf.extractall(tmp)
    final = root / str(build)
    shutil.rmtree(final, ignore_errors=True)
    tmp.replace(final)
    # نبقي مجلد النسخة الجديدة والعاملة الآن، ونحذف الأقدم
    keep = {str(build), str(running_build)}
    for d in root.iterdir():
        if d.suffix == ".zip" and d.stem.isdecimal() and d.stem not in keep:
            d.unlink(missing_ok=True)
        if d.is_dir() and d.name not in keep:
            shutil.rmtree(d, ignore_errors=True)
    st.update(active=build, previous=running_build, base=base, trying=None, tries=0)
    _save(data_dir, st)
    log("installed update", build, len(data), "bytes")
    if progress:
        progress(100)
    return "installed", len(data)
