"""التحقق من وجود تحديث للتطبيق.

كل نسخة تُبنى تحمل رقمًا يزيد على سابقتها وتُوقَّع بالمفتاح نفسه، فيثبّتها أندرويد فوق
النسخة الموجودة كتحديث وتبقى البيانات. هنا يسأل التطبيق عند فتحه عن آخر نسخة منشورة،
ويعرض على المستخدم تنزيلها إن كانت أحدث، مرة واحدة لكل نسخة.
"""
import json
import re
import urllib.request

RELEASES = "https://api.github.com/repos/mohammed418123/nmdp-prototype/releases?per_page=20"


def latest(timeout=15):
    """يعيد (رقم النسخة، رابط التنزيل) لآخر نسخة فيها ملف التطبيق، أو None."""
    req = urllib.request.Request(RELEASES, headers={"Accept": "application/vnd.github+json", "User-Agent": "nmdp-app"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        releases = json.load(r)
    best = None
    for rel in releases:
        m = re.fullmatch(r"build-(\d+)", rel.get("tag_name", ""))
        if not m or rel.get("draft"):
            continue
        apk = next((a for a in rel.get("assets", []) if a.get("name") == "NMDP.apk"), None)
        if apk and (best is None or int(m.group(1)) > best[0]):
            best = (int(m.group(1)), apk["browser_download_url"])
    return best


def newer_than(current, found):
    try:
        return found is not None and int(found[0]) > int(current)
    except (TypeError, ValueError):
        return False


def open_in_browser(url):
    """يفتح رابط التنزيل في متصفح الهاتف، فيُنزَّل الملف ويُثبَّت فوق النسخة الحالية."""
    from java import jclass
    Intent = jclass("android.content.Intent")
    Uri = jclass("android.net.Uri")
    intent = Intent(Intent.ACTION_VIEW, Uri.parse(url))
    intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
    jclass("org.beeware.android.MainActivity").singletonThis.startActivity(intent)
