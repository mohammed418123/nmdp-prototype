set -euo pipefail
mkdir -p screen
app=org.nmdptrial.mobile.transport.nmdp_app
adb install packaging/android/dist/NMDP.apk
adb shell monkey -p "$app" -c android.intent.category.LAUNCHER 1
for i in {1..24}; do
  sleep 5
  adb shell uiautomator dump /sdcard/test.xml >/dev/null || continue
  adb pull /sdcard/test.xml screen/ui.xml
  if grep -q 'تحقق من دوائك\|B2405\|سيتافين' screen/ui.xml; then break; fi
done
adb exec-out screencap -p >screen/home.png
adb shell pidof "$app"
grep -q 'تحقق من دوائك\|B2405\|سيتافين' screen/ui.xml
