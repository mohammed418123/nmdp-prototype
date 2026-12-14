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

from . import ota, updater, full_update
from .channel_key import CHANNEL_KEY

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
<h2>منصة الدواء الوطنية • تجريبي</h2><p>جارٍ تجهيز النظام… قد يستغرق التشغيل الأول دقيقة.</p></body></html>"""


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
        act.getWindow().setSoftInputMode(16)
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
            if sdk >= 30 and webview is not None:
                ime = ins.getInsets(T.ime()).bottom
                overlap = max(0, v[1]+target.getHeight()-d[1]-decor.getHeight()+ime) if ime else 0
                pixels=round(overlap/density)
                if getattr(measure,"last",None)!=pixels:
                    measure.last=pixels
                    webview.evaluateJavascript(f"window.nmdpIme && window.nmdpIme({pixels})",None)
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
        try:
            from java import jclass
            act = jclass("org.beeware.android.MainActivity").singletonThis
            self.device_lock = jclass("org.nmdp.security.AppLock").install(act)
            os.environ["NMDP_DEVICE_LOCK"] = "1"
        except Exception:
            # Never expose a remembered session if the native lock failed to initialize.
            self.view.set_content("http://127.0.0.1/", "<html dir='rtl'><body><h2>تعذر تهيئة قفل التطبيق</h2><p>أغلق التطبيق وأعد فتحه.</p></body></html>")
            return
        loop = asyncio.get_event_loop()
        self.ui_loop = loop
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
            self.ui_loop = loop
            self.update_lock=threading.Lock()
            server.ACTIONS={"restart":self.close_app,"check":self.request_update,"download":lambda:self.request_update(True),"lock":self.lock_app,"install_full":self.install_full}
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

    def check_update(self, loop=None, pull=False, manual=False):
        if not self.update_lock.acquire(blocking=False):
            return
        try:
            if manual:self.announce(kind="busy")
            newest=updater.releases()[0]
            full=full_update.latest(CHANNEL_KEY)
            if full_update.needs_full(full, newest, self.running_build, BASE):
                self.full_apk = None
                self.full_meta = full
                if not pull:
                    self.announce(kind="full_available", build=full["build"])
                    return
                from java import jclass
                act = jclass("org.beeware.android.MainActivity").singletonThis
                installed = str(act.getApplicationInfo().sourceDir)
                cache = str(act.getCacheDir().getAbsolutePath())
                self.full_apk = full_update.prepare(full, installed, cache,
                    lambda percent: self.announce(kind="pulling", build=full["build"], percent=percent))
                self.announce(kind="full_ready", build=full["build"])
                return
            build=newest["build"]
            if build<=self.running_build:
                if manual:self.announce(kind="current",build=self.running_build)
                return
            if newest["base"]!=BASE:
                self.announce(kind="incompatible",build=build)
                return
            st=ota._load(Path(self.paths.data))
            if st.get("active")==build and st.get("base")==BASE:
                self.announce(kind="small",build=build)
                return
            if not pull:
                self.announce(kind="available",build=build)
                return
            def report(percent):
                self.announce(kind="pulling",build=build,percent=percent)
            report(0)
            status,size=ota.install(Path(self.paths.data),newest,self.running_build,BASE,CHANNEL_KEY,progress=report)
            if status in ("installed","pending"):
                self.announce(kind="small",build=build,kb=round(size/1024))
            else:
                self.announce(kind="invalid")
        except Exception as exc:
            print("Update failed:",type(exc).__name__,flush=True)
            if manual:self.announce(kind="error")
        finally:
            self.update_lock.release()

    def request_update(self,pull=False):
        threading.Thread(target=self.check_update,kwargs=dict(pull=pull,manual=True),daemon=True).start()

    def announce(self, **info):
        import json
        os.environ["NMDP_UPDATE"] = json.dumps(info)

    def install_full(self):
        apk = getattr(self, "full_apk", None)
        if apk is None or not apk.is_file():
            self.announce(kind="error")
            return
        def install():
            try:
                from java import jclass
                act = jclass("org.beeware.android.MainActivity").singletonThis
                Intent = jclass("android.content.Intent")
                Uri = jclass("android.net.Uri")
                if jclass("android.os.Build$VERSION").SDK_INT >= 26 and not act.getPackageManager().canRequestPackageInstalls():
                    intent = Intent("android.settings.MANAGE_UNKNOWN_APP_SOURCES", Uri.parse("package:" + str(act.getPackageName())))
                    act.startActivity(intent)
                    self.announce(kind="full_permission", build=self.full_meta["build"])
                    return
                uri = jclass("androidx.core.content.FileProvider").getUriForFile(act, str(act.getPackageName()) + ".updates", jclass("java.io.File")(str(apk)))
                intent = Intent(Intent.ACTION_VIEW)
                intent.setDataAndType(uri, "application/vnd.android.package-archive")
                intent.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                act.startActivity(intent)
                self.announce(kind="installer", build=self.full_meta["build"])
            except Exception:
                self.announce(kind="error")
        self.ui_loop.call_soon_threadsafe(install)

    def lock_app(self):
        self.ui_loop.call_soon_threadsafe(self.device_lock.lockNow)

    def close_app(self):
        """زر «أغلق التطبيق الآن» في تنبيه التحديث: يُغلق التطبيق كله، فيعمل بالنسخة الجديدة عند فتحه."""
        def finish():
            try:
                from java import jclass
                jclass("org.beeware.android.MainActivity").singletonThis.finishAndRemoveTask()
            except Exception:
                pass
        self.ui_loop.call_soon_threadsafe(finish)
        threading.Timer(0.8, os._exit, (0,)).start()

def main():
    return NMDP("منصة الدواء الوطنية", "org.nmdptrial.mobile.stable.nmdp_app")
