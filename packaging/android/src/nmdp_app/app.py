"""نسخة أندرويد: يعمل النظام كاملًا داخل الهاتف، ويُعرض في نافذة التطبيق.

كود النظام إما المضمَّن في التطبيق، وإما تحديث صغير نزل بعده (انظر ota.py).
"""

import asyncio
import os
import threading
import sys
from pathlib import Path

import toga
from toga.style import Pack

from . import ota, updater

HERE = Path(__file__).resolve().parent
BUNDLED_CODE = HERE / "nmdp"  # كود النظام يُنسخ هنا عند البناء

try:  # يُكتب عند البناء: رقم هذه النسخة، وبصمة أساس التطبيق، والمفتاح العام للتحقق من التحديثات
    from .buildinfo import BASE, BUILD, PUBKEY
except ImportError:
    BUILD, BASE, PUBKEY = 0, "dev", None


def write_data_files(target):
    """يكتب القوالب والتنسيق المضمّنة إلى مجلد بيانات التطبيق."""
    import base64
    from .datafiles import FILES
    for rel, data in FILES.items():
        path = target / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(base64.b64decode(data))


LOADING = """<html dir="rtl"><body style="font-family:sans-serif;text-align:center;padding-top:40%;color:#0b6e4f">
<h2>منصة الدواء الوطنية</h2><p>جارٍ تجهيز النظام… قد يستغرق التشغيل الأول دقيقة.</p></body></html>"""


def fit_screen(webview):
    """يجعل صفحة النظام تملأ الشاشة دون أن يغطيها شريط الحالة أو شريط التنقل في أندرويد.

    للنظام رأسه الأخضر وقائمته، فنخفي شريط العنوان المكرر. ثم نقيس كم تغطي أشرطة أندرويد
    من نافذة الصفحة فعلًا: بعض الهواتف تترك لها مكانًا بنفسها (فلا نضيف شيئًا)، وبعضها
    يمد الصفحة تحتها (فنترك لها مكانًا في رأس الصفحة وشريطها السفلي). أي خطأ هنا لا يوقف التطبيق.
    """
    try:
        from java import dynamic_proxy, jarray, jclass, jint
        act = jclass("org.beeware.android.MainActivity").singletonThis
        bar = act.getSupportActionBar()
        if bar is not None:
            bar.hide()
        sdk = jclass("android.os.Build$VERSION").SDK_INT
        if sdk >= 30:
            try:  # أيقونات شريط الحالة بيضاء فوق الرأس الأخضر
                act.getWindow().getInsetsController().setSystemBarsAppearance(0, 8)  # APPEARANCE_LIGHT_STATUS_BARS
            except Exception:
                pass
        density = act.getResources().getDisplayMetrics().density
        decor = act.getWindow().getDecorView()
        target = webview or act.findViewById(jclass("android.R$id").content)
        Listener = jclass("android.view.ViewTreeObserver$OnGlobalLayoutListener")

        def measure():
            ins = decor.getRootWindowInsets()
            if ins is None or target.getHeight() == 0:
                return
            if sdk >= 30:
                T = jclass("android.view.WindowInsets$Type")
                i = ins.getInsets(T.systemBars() | T.displayCutout())
                top, bottom = i.top, i.bottom
            else:
                top, bottom = ins.getSystemWindowInsetTop(), ins.getSystemWindowInsetBottom()
            d, v = jarray(jint)(2), jarray(jint)(2)
            decor.getLocationOnScreen(d)
            target.getLocationOnScreen(v)
            over_top = max(0, (d[1] + top) - v[1])
            over_bottom = max(0, (v[1] + target.getHeight()) - (d[1] + decor.getHeight() - bottom))
            value = f"{round(over_top / density)},{round(over_bottom / density)}"
            if os.environ.get("NMDP_INSETS") != value:
                os.environ["NMDP_INSETS"] = value
                print("NMDP screen: bars cover", value, "(top,bottom dp); insets", top, bottom, flush=True)

        class OnLayout(dynamic_proxy(Listener)):
            def onGlobalLayout(self):
                try:
                    measure()
                except Exception:
                    pass

        target.getViewTreeObserver().addOnGlobalLayoutListener(OnLayout())
    except Exception as e:
        print("NMDP screen: fit failed", e, flush=True)


_STATE = {"url": None, "booting": False}
_STATE_LOCK = threading.Lock()


class NMDP(toga.App):
    def startup(self):
        self.main_window = toga.MainWindow(title="منصة الدواء الوطنية")
        self.view = toga.WebView(style=Pack(flex=1))
        self.main_window.content = self.view
        self.main_window.show()
        try:
            native = self.view._impl.native
        except Exception:
            native = None
        fit_screen(native)
        self.view.set_content("http://127.0.0.1/", LOADING)
        loop = asyncio.get_event_loop()
        # قد يعيد أندرويد إنشاء الواجهة والخادم يعمل؛ نشغّله مرة واحدة فقط في العملية
        with _STATE_LOCK:
            if _STATE["url"]:
                self.view.url = _STATE["url"]
                return
            if _STATE["booting"]:
                threading.Thread(target=self.wait_for_url, args=(loop,), daemon=True).start()
                return
            _STATE["booting"] = True
        # Django لا يعمل مع قاعدة البيانات داخل حلقة asyncio الخاصة بالواجهة، فنشغّله في خيط مستقل
        threading.Thread(target=self.boot, args=(loop,), daemon=True).start()

    def wait_for_url(self, loop):
        import time
        for _ in range(600):
            if _STATE["url"]:
                loop.call_soon_threadsafe(setattr, self.view, "url", _STATE["url"])
                return
            time.sleep(0.5)

    def boot(self, loop):
        data = Path(self.paths.data)
        code_dir, build = None, BUILD
        try:
            code_dir, build = ota.select(data, BUILD, BASE)
            self.running_build = build
            os.environ["NMDP_BUILD"] = str(build or "")
            if code_dir:  # تحديث صغير نزل بعد تثبيت التطبيق: الكود والقوالب والتنسيق كلها منه
                sys.path.insert(0, str(code_dir))
                os.environ["NMDP_TEMPLATES_DIR"] = str(code_dir / "templates")
                os.environ["NMDP_STATIC_DIR"] = str(code_dir / "static")
            else:
                sys.path.insert(0, str(BUNDLED_CODE))
                site = data / "site"
                write_data_files(site)
                os.environ["NMDP_TEMPLATES_DIR"] = str(site / "templates")
                os.environ["NMDP_STATIC_DIR"] = str(site / "static")
            from standalone import server
            server.prepare(self.paths.data)
            port = server.free_port()
            server.start(port)
            server.wait_ready(port)
            ota.started(data)
            url = f"http://127.0.0.1:{port}/"
            _STATE["url"] = url
            loop.call_soon_threadsafe(setattr, self.view, "url", url)
            try:
                self.check_update(loop)
            except Exception as e:
                print("NMDP update check failed:", repr(e), flush=True)  # لا يوقف التطبيق أبدًا
        except Exception as e:  # يظهر الخطأ في الشاشة بدل أن يُغلق التطبيق بصمت
            import html
            import traceback
            note = ""
            if code_dir:
                ota.failed(data, build)
                note = "\n\nتعذّر التشغيل بآخر تحديث. أغلق التطبيق وافتحه من جديد ليعمل بالنسخة السابقة."
            msg = html.escape(traceback.format_exc())
            loop.call_soon_threadsafe(self.view.set_content, "http://127.0.0.1/",
                                      f"<pre dir='ltr' style='white-space:pre-wrap'>تعذّر التشغيل: {html.escape(str(e))}{note}\n{msg}</pre>")

    def check_update(self, loop):
        """يسأل عن آخر نسخة بعد أن يعمل النظام. بلا إنترنت أو عند أي خطأ لا يظهر شيء.

        إن كانت النسخة الأحدث على الأساس نفسه، تُنزَّل حزمة النظام الصغيرة وحدها.
        وإن تغيّر الأساس، يُعرض تنزيل التطبيق كاملًا.
        """
        data = Path(self.paths.data)
        rels = updater.releases()
        newest = rels[0] if rels else None
        if not newest or newest["build"] <= self.running_build:
            print("NMDP update: up to date at", self.running_build, flush=True)
            return
        if PUBKEY:
            status, size = ota.install(data, newest, self.running_build, BASE, PUBKEY)
            print("NMDP update:", status, newest["build"], size, flush=True)
            if status == "installed":
                asyncio.run_coroutine_threadsafe(self.offer_restart(newest["build"], size), loop)
            if status != "nofit":
                return  # تحديث صغير نزل أو ينتظر إعادة الفتح، فلا حاجة للتطبيق كاملًا
        found = updater.latest(rels=rels)
        if not updater.newer_than(BUILD, found):
            return
        seen = data / "update_offered.txt"
        if seen.exists() and seen.read_text().strip() == str(found[0]):
            return  # عُرضت هذه النسخة من قبل، فلا نكرر السؤال
        seen.write_text(str(found[0]))
        asyncio.run_coroutine_threadsafe(self.offer_update(*found), loop)

    async def offer_restart(self, build, size):
        kb = max(1, round(size / 1024))
        ok = await self.main_window.dialog(toga.ConfirmDialog(
            "وصل تحديث جديد",
            f"نزلت النسخة {build} (حجمها {kb} كيلوبايت فقط) وهي جاهزة.\n"
            "تعمل عند فتح التطبيق من جديد، وبياناتك كما هي.\n\n"
            "هل تريد إغلاق التطبيق الآن لتفتحه بالنسخة الجديدة؟"))
        if ok:
            try:
                from java import jclass
                jclass("org.beeware.android.MainActivity").singletonThis.finishAndRemoveTask()
            except Exception:
                pass
            threading.Timer(0.6, os._exit, (0,)).start()

    async def offer_update(self, build, url):
        ok = await self.main_window.dialog(toga.ConfirmDialog(
            "يتوفر تحديث للتطبيق",
            f"النسخة {build} متاحة (نسختك الحالية {self.running_build}).\n"
            "هذه المرة يلزم تنزيل التطبيق كاملًا. نزّله ثم افتح الملف واختر «تحديث»، "
            "فيُثبَّت فوق النسخة الحالية دون حذف بياناتك.\n\n"
            "هل تريد تنزيل التحديث الآن؟"))
        if ok:
            try:
                updater.open_in_browser(url)
            except Exception as e:
                await self.main_window.dialog(toga.InfoDialog("تعذّر فتح المتصفح", f"نزّل التحديث من هذا الرابط:\n{url}\n\n{e}"))


def main():
    return NMDP("منصة الدواء الوطنية", "ye.gov.nmdp.prototype")
