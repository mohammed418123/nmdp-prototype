# بناء نسخة ويندوز بـ PyInstaller (يُشغّل على ويندوز):  pyinstaller packaging/windows/nmdp.spec
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = SPECPATH + "/../.."
datas = [(ROOT + "/templates", "templates"), (ROOT + "/static", "static")]
for app in ("core", "registry", "workflow", "supply", "compliance", "portal", "api", "control", "docs", "permits", "inspection"):
    datas.append((f"{ROOT}/apps/{app}/migrations", f"apps/{app}/migrations"))
datas.append((ROOT + "/apps/docs/engine/fonts", "apps/docs/engine/fonts"))  # خطوط المستندات العربية
datas += collect_data_files("django") + collect_data_files("rest_framework")
import os, sys
sys.path.insert(0, ROOT)
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
# وحدات النظام نفسه تُستورد بأسمائها نصًّا في الإعدادات، فنجمعها من الملفات مباشرة
own = []
for pkg in ("apps", "config", "standalone"):
    for f in __import__("pathlib").Path(ROOT, pkg).rglob("*.py"):
        mod = f.relative_to(ROOT).with_suffix("").as_posix().replace("/", ".")
        own.append(mod[: -len(".__init__")] if mod.endswith(".__init__") else mod)
hidden = (collect_submodules("django") + collect_submodules("rest_framework") + own
          + ["waitress", "qrcode", "qrcode.image.svg"])

a = Analysis([ROOT + "/standalone/windows_main.py"], pathex=[ROOT], datas=datas, hiddenimports=hidden)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="NMDP", console=False)
coll = COLLECT(exe, a.binaries, a.datas, name="NMDP")
