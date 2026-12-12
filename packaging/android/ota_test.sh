#!/usr/bin/env bash
# تجربة التحديث الصغير على محاكي (تُستدعى من android-ota.yml). NAV: threebutton أو gestural
set -u
P=ye.gov.nmdp.nmdp_app
mkdir -p out
adb shell cmd overlay enable-exclusive --category "com.android.internal.systemui.navbar.$NAV" || true
sleep 5
adb install -r NMDP.apk 2>&1 | tee out/install.txt
adb shell monkey -p $P -c android.intent.category.LAUNCHER 1 >/dev/null 2>&1 || true
sleep 150
adb exec-out screencap -p > out/first.png
adb logcat -d > out/logcat1.txt
# نضغط زر «أغلق التطبيق الآن» في تنبيه التحديث كما يفعل المستخدم
adb shell uiautomator dump /sdcard/u.xml >/dev/null 2>&1; adb pull /sdcard/u.xml out/u.xml >/dev/null 2>&1
XY=$(python3 - <<'PY'
import re
try:
    x = open("out/u.xml", encoding="utf-8").read()
except OSError:
    x = ""
for m in re.finditer(r'<node [^>]*>', x):
    n = m.group(0)
    if "أغلق التطبيق" in n:
        b = re.search(r'bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"', n)
        if b:
            a, c, d, e = map(int, b.groups()); print((a + d) // 2, (c + e) // 2); break
PY
)
if [ -n "$XY" ]; then
  echo "banner button at $XY" | tee out/tap.txt
  adb shell input tap $XY; sleep 6
  echo "app process after tap: [$(adb shell pidof $P)]" | tee -a out/tap.txt
else
  echo "banner button not found; closing the app by force" | tee out/tap.txt
fi
adb shell am force-stop $P; sleep 3
adb logcat -c
adb shell monkey -p $P -c android.intent.category.LAUNCHER 1 >/dev/null 2>&1 || true
sleep 90
adb exec-out screencap -p > out/second.png
adb logcat -d > out/logcat2.txt
true
