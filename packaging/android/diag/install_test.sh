#!/usr/bin/env bash
# يجرّب تثبيت ملف APK كما يحدث على هاتف حقيقي، ويسجّل رمز الخطأ الدقيق إن فشل.
set -u
mkdir -p out
log(){ echo "== $*" | tee -a out/report.txt; }
log "abilist: $(adb shell getprop ro.product.cpu.abilist) sdk: $(adb shell getprop ro.build.version.sdk)"
adb logcat -c
log "1) clean install, arm64 libs (as on S23)"
adb install --abi arm64-v8a new.apk 2>&1 | tee -a out/report.txt
log "launch"
adb shell monkey -p ye.gov.nmdp.nmdp_app -c android.intent.category.LAUNCHER 1 >/dev/null 2>&1; sleep 90
adb exec-out screencap -p > out/arm64-run.png
adb shell pidof ye.gov.nmdp.nmdp_app | tee -a out/report.txt
log "2) install via file on phone storage (like opening it from Downloads)"
adb shell pm uninstall ye.gov.nmdp.nmdp_app >/dev/null 2>&1
adb push new.apk /data/local/tmp/n.apk >/dev/null
adb shell pm install --abi arm64-v8a /data/local/tmp/n.apk 2>&1 | tee -a out/report.txt
log "3) older build already on the phone, then the new one over it"
adb shell pm uninstall ye.gov.nmdp.nmdp_app >/dev/null 2>&1
adb install --abi arm64-v8a old.apk 2>&1 | tee -a out/report.txt
adb install -r --abi arm64-v8a new.apk 2>&1 | tee -a out/report.txt
log "4) same, after removing the old one"
adb shell pm uninstall ye.gov.nmdp.nmdp_app 2>&1 | tee -a out/report.txt
adb install --abi arm64-v8a new.apk 2>&1 | tee -a out/report.txt
adb logcat -d > out/logcat.txt
grep -E "PackageManager|PackageInstaller|INSTALL_FAILED|signatures" out/logcat.txt | tail -40 >> out/report.txt
true
