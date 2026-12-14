#!/usr/bin/env bash
# يبني ملف APK لأندرويد. يحتاج Java 17 ووصولًا إلى الإنترنت لتنزيل Android SDK.
set -euo pipefail
cd "$(dirname "$0")"
if [[ "${1:-}" != "--sign-only" ]]; then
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
# رقم النسخة يزيد مع كل بناء، فيقبل أندرويد النسخة الجديدة تحديثًا فوق القديمة (رقم أقل أو مساوٍ يُرفض)
BUILD="${NMDP_BUILD:?missing build number}"
[[ "$BUILD" =~ ^[1-9][0-9]*$ ]]
BASE=$(python3 codebundle.py base)
printf 'BUILD = %s\nBASE = "%s"\nPUBKEY = None\n' "$BUILD" "$BASE" > src/nmdp_app/buildinfo.py
sed -i -E "s/^version = \".*\"/version = \"1.${BUILD}.0\"/" pyproject.toml
grep '^version' pyproject.toml
pip install "briefcase>=0.3.20" "Pillow>=10,<13"
# Launcher artwork is cosmetic; generate after computing the OTA compatibility fingerprint.
python3 prepare_authority_icon.py
python3 - <<'PYICON'
from pathlib import Path
path = Path("pyproject.toml")
config = path.read_text()
section = "[tool.briefcase.app.nmdp_app.android]"
settings = """
icon.round = "resources/authority-icon/round"
icon.square = "resources/authority-icon/square"
icon.adaptive = "resources/authority-icon/adaptive"
splash_background_color = "#f7f4eb"
primary_color = "#455c25"
primary_color_dark = "#35471c"
accent_color = "#b98b43"
"""
if section not in config:
    raise SystemExit("Missing Android configuration")
path.write_text(config.replace(section, section + "\n" + settings, 1))
PYICON
briefcase create android --no-input
# Native device authentication is compiled into the Android wrapper, not the OTA bundle.
LOCK_SRC=build/nmdp_app/android/gradle/app/src/main/java/org/nmdp/security
mkdir -p "$LOCK_SRC"
cp native/AppLock.java "$LOCK_SRC/AppLock.java"
# Only share verified update files from the private update-cache directory.
python3 - <<'PYPROVIDER'
from pathlib import Path
import xml.etree.ElementTree as ET
root = Path("build/nmdp_app/android/gradle/app/src/main")
ns = "http://schemas.android.com/apk/res/android"
ET.register_namespace("android", ns)
a = lambda key: "{"+ns+"}"+key
manifest = root / "AndroidManifest.xml"
tree = ET.parse(manifest)
app = tree.getroot().find("application")
provider = ET.SubElement(app, "provider", {a("name"): "androidx.core.content.FileProvider", a("authorities"): "${applicationId}.updates", a("exported"): "false", a("grantUriPermissions"): "true"})
ET.SubElement(provider, "meta-data", {a("name"): "android.support.FILE_PROVIDER_PATHS", a("resource"): "@xml/nmdp_update_paths"})
tree.write(manifest, encoding="utf-8", xml_declaration=True)
xml = root / "res/xml/nmdp_update_paths.xml"
xml.parent.mkdir(parents=True, exist_ok=True)
xml.write_text('<paths xmlns:android="http://schemas.android.com/apk/res/android"><cache-path name="verified_updates" path="nmdp-apk/" /></paths>')
PYPROVIDER
# نسخة إصدار (غير قابلة للتصحيح) بدل نسخة التطوير
briefcase package android -p apk --no-input
ls -la dist/
# تحقق من أن التطبيق يسمح بالاتصال بالخادم المحلي داخل الهاتف
M=build/nmdp_app/android/gradle/app/src/main/AndroidManifest.xml
grep -q 'usesCleartextTraffic="true"' "$M" && grep -q 'android.permission.INTERNET' "$M" && grep -q 'android.permission.USE_BIOMETRIC' "$M" || { cat "$M"; echo "manifest check failed"; exit 1; }
if [[ "${1:-}" == "--compile-only" ]]; then
  test "$(find dist -name '*.apk' | wc -l)" -eq 1
  echo "Compiled for validation only. No publication."
  exit 0
fi
fi
BUILD="${NMDP_BUILD:?missing build number}"
KSDIR="${NMDP_SIGNING_DIR:-$HOME/.nmdp-signing}"
KS="$KSDIR/sign.keystore"
mkdir -p "$KSDIR" && chmod 700 "$KSDIR"
if [ ! -s "$KS" ] || [ ! -s "$KSDIR/pass" ]; then
  echo "Original Transport signing keystore is required; refusing to generate a replacement." >&2
  exit 1
fi

EXPECTED_CERT="48f53db1cc0706e5ebd0cc1d00664fbd50c70aba291eef973ed46f9400b1b318"
ACTUAL_CERT=$(keytool -exportcert -keystore "$KS" -alias nmdp -storepass:file "$KSDIR/pass" | sha256sum | cut -d' ' -f1)
test "$ACTUAL_CERT" = "$EXPECTED_CERT" || { echo "Original Transport APK certificate mismatch; update stopped." >&2; exit 1; }
echo "Original Transport signing certificate verified"
SIGNER=$( { find "$HOME/.cache" -path '*build-tools*' -name apksigner -type f 2>/dev/null; ls "${ANDROID_HOME:-/nonexistent}"/build-tools/*/apksigner 2>/dev/null; } | sort -V | tail -1 || true)
[ -n "$SIGNER" ] || { echo "apksigner not found"; exit 1; }
echo "apksigner: $SIGNER"
UNSIGNED=$(ls dist/*.apk | head -1)
ALIGNER=$(dirname "$SIGNER")/zipalign
IN="$RUNNER_TEMP/aligned.apk"
"$ALIGNER" -f -P 16 4 "$UNSIGNED" "$IN"
rm -f dist/*.apk
"$SIGNER" sign --ks "$KS" --ks-key-alias nmdp --ks-pass "file:$KSDIR/pass" --key-pass "file:$KSDIR/pass" \
  --v1-signing-enabled true --v2-signing-enabled true --v3-signing-enabled true --min-sdk-version 24 \
  --out dist/NMDP.apk "$IN"
"$SIGNER" verify --verbose --print-certs dist/NMDP.apk | tee "$RUNNER_TEMP/nmdp-apk-verification.txt"
grep -qi "certificate SHA-256 digest: $EXPECTED_CERT" "$RUNNER_TEMP/nmdp-apk-verification.txt"
# تأكيد رقم النسخة داخل الملف
AAPT2=$(ls "$(dirname "$SIGNER")"/aapt2 2>/dev/null || true)
test -x "$AAPT2"
"$AAPT2" dump badging dist/NMDP.apk > "$RUNNER_TEMP/badging.txt"
grep -F "package: name='org.nmdptrial.mobile.stable.nmdp_app'" "$RUNNER_TEMP/badging.txt" | grep -F "versionName='1.$BUILD.0'"
