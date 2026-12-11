"""نسخة أندرويد: يعمل النظام كاملًا داخل الهاتف، ويُعرض في نافذة التطبيق."""

import asyncio
import os
import threading
import sys
from pathlib import Path

import toga
from toga.style import Pack

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "nmdp"))  # كود النظام يُنسخ هنا عند البناء

from standalone import server  # noqa: E402

from . import updater  # noqa: E402

try:  # يُكتب عند البناء: رقم هذه النسخة
    from .buildinfo import BUILD
except ImportError:
    BUILD = 0
os.environ["NMDP_BUILD"] = str(BUILD or "")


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


def fit_screen():
    """يجعل صفحة النظام تملأ الشاشة دون أن يغطيها شريط الحالة أو شريط التنقل في أندرويد.

    للنظام شريطه الأخضر وقائمته، فنخفي شريط العنوان المكرر. وفي أندرويد 15 وما بعده تمتد
    الصفحة تحت أشرطة النظام، فنقيس ارتفاعها ونمررها للصفحة لتترك لها مكانًا (في رأس
    الصفحة والشريط السفلي). أي خطأ هنا لا يوقف التطبيق.
    """
    try:
        from java import dynamic_proxy, jclass
        act = jclass("org.beeware.android.MainActivity").singletonThis
        bar = act.getSupportActionBar()
        if bar is not None:
            bar.hide()
        Build = jclass("android.os.Build$VERSION")
        if Build.SDK_INT < 35:
            return  # قبلها يترك أندرويد مكان أشرطته بنفسه
        View = jclass("android.view.View")
        density = act.getResources().getDisplayMetrics().density
        try:  # أيقونات شريط الحالة بيضاء فوق الرأس الأخضر
            act.getWindow().getInsetsController().setSystemBarsAppearance(0, 8)  # APPEARANCE_LIGHT_STATUS_BARS
        except Exception:
            pass

        class Insets(dynamic_proxy(View.OnApplyWindowInsetsListener)):
            def onApplyWindowInsets(self, v, insets):
                try:
                    T = jclass("android.view.WindowInsets$Type")
                    i = insets.getInsets(T.systemBars() | T.displayCutout())
                    os.environ["NMDP_INSETS"] = f"{round(i.top / density)},{round(i.bottom / density)}"
                except Exception:
                    pass
                return v.onApplyWindowInsets(insets)

        root = act.getWindow().getDecorView()
        root.setOnApplyWindowInsetsListener(Insets())
        root.requestApplyInsets()
    except Exception:
        pass


_STATE = {"url": None, "booting": False}
_STATE_LOCK = threading.Lock()


class NMDP(toga.App):
    def startup(self):
        self.main_window = toga.MainWindow(title="منصة الدواء الوطنية")
        self.view = toga.WebView(style=Pack(flex=1))
        self.main_window.content = self.view
        self.main_window.show()
        fit_screen()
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
        try:
            site = Path(self.paths.data) / "site"
            write_data_files(site)
            os.environ["NMDP_TEMPLATES_DIR"] = str(site / "templates")
            os.environ["NMDP_STATIC_DIR"] = str(site / "static")
            server.prepare(self.paths.data)
            port = server.free_port()
            server.start(port)
            server.wait_ready(port)
            url = f"http://127.0.0.1:{port}/"
            _STATE["url"] = url
            loop.call_soon_threadsafe(setattr, self.view, "url", url)
            try:
                self.check_update(loop)
            except Exception:
                pass  # التحقق من التحديث لا يوقف التطبيق أبدًا
        except Exception as e:  # يظهر الخطأ في الشاشة بدل أن يُغلق التطبيق بصمت
            import html
            import traceback
            msg = html.escape(traceback.format_exc())
            loop.call_soon_threadsafe(self.view.set_content, "http://127.0.0.1/",
                                      f"<pre dir='ltr' style='white-space:pre-wrap'>تعذّر التشغيل: {html.escape(str(e))}\n{msg}</pre>")

    def check_update(self, loop):
        """يسأل عن آخر نسخة بعد أن يعمل النظام. بلا إنترنت أو عند أي خطأ لا يظهر شيء."""
        try:
            found = updater.latest()
        except Exception:
            return
        if not updater.newer_than(BUILD, found):
            return
        seen = Path(self.paths.data) / "update_offered.txt"
        if seen.exists() and seen.read_text().strip() == str(found[0]):
            return  # عُرضت هذه النسخة من قبل، فلا نكرر السؤال
        seen.write_text(str(found[0]))
        asyncio.run_coroutine_threadsafe(self.offer_update(*found), loop)

    async def offer_update(self, build, url):
        ok = await self.main_window.dialog(toga.ConfirmDialog(
            "يتوفر تحديث للتطبيق",
            f"النسخة {build} متاحة (نسختك الحالية {BUILD}).\n"
            "نزّلها ثم افتح الملف واختر «تحديث»، فتُثبَّت فوق النسخة الحالية دون حذف بياناتك.\n\n"
            "هل تريد تنزيل التحديث الآن؟"))
        if ok:
            try:
                updater.open_in_browser(url)
            except Exception as e:
                await self.main_window.dialog(toga.InfoDialog("تعذّر فتح المتصفح", f"نزّل التحديث من هذا الرابط:\n{url}\n\n{e}"))


def main():
    return NMDP("منصة الدواء الوطنية", "ye.gov.nmdp.prototype")
