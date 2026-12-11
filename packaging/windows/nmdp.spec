# بناء نسخة ويندوز بـ PyInstaller (يُشغّل على ويندوز):  pyinstaller packaging/windows/nmdp.spec
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = SPECPATH + "/../.."
datas = [(ROOT + "/templates", "templates"), (ROOT + "/static", "static")]
for app in ("core", "registry", "workflow", "supply", "portal", "api"):
    datas.append((f"{ROOT}/apps/{app}/migrations", f"apps/{app}/migrations"))
datas += collect_data_files("django") + collect_data_files("rest_framework")
hidden = (collect_submodules("django") + collect_submodules("rest_framework") + collect_submodules("apps")
          + collect_submodules("config") + ["waitress", "qrcode", "qrcode.image.svg"])

a = Analysis([ROOT + "/standalone/windows_main.py"], pathex=[ROOT], datas=datas, hiddenimports=hidden)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="NMDP", console=False)
coll = COLLECT(exe, a.binaries, a.datas, name="NMDP")
