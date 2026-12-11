#!/usr/bin/env bash
# يبني ملف APK لأندرويد. يحتاج Java 17 ووصولًا إلى الإنترنت لتنزيل Android SDK.
set -euo pipefail
cd "$(dirname "$0")"
rm -rf src/nmdp_app/nmdp && mkdir -p src/nmdp_app/nmdp
for d in apps config standalone static templates manage.py; do cp -r "../../$d" src/nmdp_app/nmdp/; done
find src/nmdp_app/nmdp -name __pycache__ -prune -exec rm -rf {} +
# القوالب والتنسيق تُضمَّن في وحدة بايثون، فتُكتب على الهاتف عند التشغيل مهما كانت طريقة تخزين التطبيق
python3 - <<'PY'
import base64, pathlib
root = pathlib.Path("../..")
files = {f.relative_to(root).as_posix(): base64.b64encode(f.read_bytes()).decode()
         for d in ("templates", "static") for f in sorted((root / d).rglob("*")) if f.is_file()}
pathlib.Path("src/nmdp_app/datafiles.py").write_text("FILES = " + repr(files) + "\n")
print(len(files), "data files embedded")
PY
pip install "briefcase>=0.3.20"
briefcase create android --no-input
briefcase build android --no-input
ls -la build/nmdp_app/android/gradle/app/build/outputs/apk/debug/
# تحقق من أن التطبيق يسمح بالاتصال بالخادم المحلي داخل الهاتف
M=build/nmdp_app/android/gradle/app/src/main/AndroidManifest.xml
grep -q 'usesCleartextTraffic="true"' "$M" && grep -q 'android.permission.INTERNET' "$M" || { cat "$M"; echo "manifest check failed"; exit 1; }
