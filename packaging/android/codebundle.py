"""أدوات البناء للتحديث الصغير (يُستدعى من build_apk.sh).

  python3 codebundle.py base                → بصمة أساس التطبيق
  python3 codebundle.py make BUILD BASE OUT → حزمة كود النظام (zip)

الأساس: كل ما لا يتغيّر بحزمة صغيرة (مكتبات بايثون المطلوبة وكود تشغيل التطبيق على أندرويد).
إذا تغيّر أي منها تتغيّر البصمة، فلا تُطبَّق الحزم الصغيرة الجديدة إلا على تطبيق كامل جديد.
"""
import hashlib
import json
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
CODE = ["apps", "config", "standalone", "templates", "static", "manage.py"]
# ملفات تطبيق أندرويد التي تُكتب عند كل بناء ولا تدخل في البصمة
GENERATED = {"buildinfo.py", "datafiles.py"}


def base():
    h = hashlib.sha256()
    for line in (HERE / "pyproject.toml").read_text().splitlines():
        if not line.startswith("version ="):  # رقم النسخة يتغيّر مع كل بناء
            h.update(line.encode() + b"\n")
    for f in sorted((HERE / "src" / "nmdp_app").glob("*.py")):
        if f.name not in GENERATED:
            h.update(f.name.encode() + b"\0" + f.read_bytes())
    for f in sorted((HERE / "native").rglob("*.java")):
        h.update(f.relative_to(HERE).as_posix().encode() + b"\0" + f.read_bytes())
    # A code-only rollback must never cross a database schema migration.
    for f in sorted((ROOT / "apps").glob("*/migrations/*.py")):
        h.update(f.relative_to(ROOT).as_posix().encode() + b"\0" + f.read_bytes())
    return h.hexdigest()[:16]


def files():
    for name in CODE:
        p = ROOT / name
        items = [p] if p.is_file() else sorted(x for x in p.rglob("*") if x.is_file())
        for f in items:
            if "__pycache__" in f.parts or f.suffix in (".pyc", ".sqlite3"):
                continue
            yield f, f.relative_to(ROOT).as_posix()


def make(build, base_id, out):
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        info = zipfile.ZipInfo("manifest.json", (2020, 1, 1, 0, 0, 0))
        z.writestr(info, json.dumps({"build": int(build), "base": base_id}))
        n = 0
        for f, arc in files():
            zi = zipfile.ZipInfo(arc, (2020, 1, 1, 0, 0, 0))
            zi.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(zi, f.read_bytes())
            n += 1
    print(f"code bundle: {n} files, {Path(out).stat().st_size} bytes, build {build}, base {base_id}")


if __name__ == "__main__":
    if sys.argv[1] == "base":
        print(base())
    elif sys.argv[1] == "make":
        make(sys.argv[2], sys.argv[3], sys.argv[4])
