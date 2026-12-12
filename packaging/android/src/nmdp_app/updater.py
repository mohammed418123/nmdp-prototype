"""التحقق من وجود تحديث للتطبيق.

كل نسخة تُبنى تحمل رقمًا يزيد على سابقتها وتُوقَّع بالمفتاح نفسه، فيثبّتها أندرويد فوق
النسخة الموجودة كتحديث وتبقى البيانات. هنا يسأل التطبيق عند فتحه عن آخر نسخة منشورة،
ويعرض على المستخدم تنزيلها إن كانت أحدث، مرة واحدة لكل نسخة.
"""
import json
import re
import urllib.request

RELEASES = "https://api.github.com/repos/mohammed418123/nmdp-prototype/releases?per_page=20"


def releases(timeout=15):
    """النسخ المنشورة، الأحدث أولًا: [{"build": رقم، "assets": {اسم الملف: رابط التنزيل}}]."""
    req = urllib.request.Request(RELEASES, headers={"Accept": "application/vnd.github+json", "User-Agent": "nmdp-app"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = json.load(r)
    out = []
    for rel in data:
        m = re.fullmatch(r"build-(\d+)", rel.get("tag_name", ""))
        if not m or rel.get("draft"):
            continue
        out.append({"build": int(m.group(1)),
                    "assets": {a["name"]: a["browser_download_url"] for a in rel.get("assets", [])}})
    return sorted(out, key=lambda r: -r["build"])


def latest(timeout=15, rels=None):
    """يعيد (رقم النسخة، رابط التنزيل) لآخر نسخة فيها ملف التطبيق الكامل، أو None."""
    for rel in rels if rels is not None else releases(timeout):
        if "NMDP.apk" in rel["assets"]:
            return rel["build"], rel["assets"]["NMDP.apk"]
    return None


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
