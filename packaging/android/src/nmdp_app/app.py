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
        try:
            self.install_downloads(native)
        except Exception as e:
            print("NMDP download setup failed:", repr(e), flush=True)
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


    def install_downloads(self, native):
        """احفظ الملفات من الخادم المحلي باستخدام جلسة عارض الويب نفسها."""
        if native is None:
            raise RuntimeError("Android WebView is unavailable")
        from java import dynamic_proxy, jclass
        app = self
        Listener = jclass("android.webkit.DownloadListener")

        class Downloads(dynamic_proxy(Listener)):
            def onDownloadStart(self, url, agent, disposition, mime, length):
                try:
                    app.start_file_download(str(url), str(agent or ""),
                                            str(disposition or ""), str(mime or ""))
                except Exception as exc:
                    print("NMDP download:", repr(exc), flush=True)
                    app.download_notice("تعذّر بدء تنزيل الملف.")

        self._downloads_listener = Downloads()
        native.setDownloadListener(self._downloads_listener)

    def download_notice(self, message):
        from java import jclass
        act = jclass("org.beeware.android.MainActivity").singletonThis
        toast = jclass("android.widget.Toast")
        toast.makeText(act, message, toast.LENGTH_LONG).show()

    def start_file_download(self, url, agent, disposition, mime):
        from urllib.parse import urlsplit
        from java import jclass
        target, local = urlsplit(url), urlsplit(_STATE["url"] or "")
        # لا نرسل جلسة الدخول إلى أي عنوان خارجي.
        if (target.scheme, target.netloc) != (local.scheme, local.netloc) or target.hostname != "127.0.0.1":
            self.download_notice("لا يمكن تنزيل ملف من عنوان خارج النظام.")
            return
        cookie = jclass("android.webkit.CookieManager").getInstance().getCookie(url)
        loop = self.ui_loop
        self.download_notice("جارٍ تنزيل الملف…")
        threading.Thread(target=self.save_file_download,
                         args=(loop, url, str(cookie or ""), agent, disposition, mime),
                         daemon=True).start()

    def save_file_download(self, loop, url, cookie, agent, disposition, mime):
        import http.client
        import shutil
        import tempfile
        import re
        from email.message import Message
        from urllib.parse import urlsplit
        from java import jclass, jint
        conn = None
        temp = None
        uri = None
        resolver = None
        try:
            target = urlsplit(url)
            path = target.path or "/"
            if target.query:
                path += "?" + target.query
            conn = http.client.HTTPConnection(target.hostname, target.port, timeout=90)
            conn.request("GET", path, headers={"Cookie": cookie, "User-Agent": agent,
                                               "Accept-Encoding": "identity"})
            response = conn.getresponse()
            # لا نتبع التحويلات، ولا نحفظ صفحة تسجيل الدخول على أنها مستند.
            if response.status != 200:
                raise RuntimeError("HTTP %s" % response.status)
            mime = (response.getheader("Content-Type") or mime).split(";")[0].strip().lower()
            if mime in ("text/html", "application/xhtml+xml") or not mime:
                raise RuntimeError("Not a downloadable file")
            msg = Message()
            msg["Content-Disposition"] = response.getheader("Content-Disposition") or disposition or "attachment"
            name = msg.get_filename() or target.path.rsplit("/", 1)[-1] or "document"
            name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "-", name).strip(" .") or "document"
            extensions = {"application/pdf": ".pdf",
                          "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx"}
            ext = extensions.get(mime, "")
            if ext and not name.lower().endswith(ext):
                name += ext
            with tempfile.NamedTemporaryFile(dir=self.paths.data, delete=False) as out:
                temp = out.name
                first = response.read(8192)
                if not first or (mime == "application/pdf" and not first.startswith(b"%PDF-")):
                    raise RuntimeError("Invalid file")
                out.write(first)
                shutil.copyfileobj(response, out, length=65536)
            if response.length not in (None, 0):
                raise RuntimeError("Incomplete download")
            if mime == "application/pdf":
                with open(temp, "rb") as check:
                    check.seek(max(0, os.path.getsize(temp) - 2048))
                    if b"%%EOF" not in check.read():
                        raise RuntimeError("Incomplete PDF")
            act = jclass("org.beeware.android.MainActivity").singletonThis
            sdk = jclass("android.os.Build$VERSION").SDK_INT
            if sdk >= 29:
                resolver = act.getContentResolver()
                values = jclass("android.content.ContentValues")()
                values.put("_display_name", name)
                values.put("mime_type", mime)
                values.put("relative_path", "Download/NMDP")
                values.put("is_pending", jint(1))
                collection = jclass("android.provider.MediaStore$Downloads").EXTERNAL_CONTENT_URI
                uri = resolver.insert(collection, values)
                if uri is None:
                    raise RuntimeError("Cannot create download")
                source = jclass("java.io.FileInputStream")(temp)
                try:
                    dest = resolver.openOutputStream(uri, "w")
                    if dest is None:
                        raise RuntimeError("Cannot open download")
                    try:
                        jclass("android.os.FileUtils").copy(source, dest)
                    finally:
                        dest.close()
                finally:
                    source.close()
                values.clear()
                values.put("is_pending", jint(0))
                if resolver.update(uri, values, None, None) != 1:
                    raise RuntimeError("Cannot finish download")
                uri = None
                loop.call_soon_threadsafe(self.download_notice, "تم الحفظ في التنزيلات / NMDP: " + name)
            else:
                # الأجهزة القديمة: مجلد التنزيلات الخاص بالتطبيق دون صلاحيات عامة.
                folder = act.getExternalFilesDir("Download")
                if folder is None:
                    raise RuntimeError("Storage unavailable")
                directory = Path(str(folder.getAbsolutePath())) / "NMDP"
                directory.mkdir(parents=True, exist_ok=True)
                target_file = directory / name
                i = 1
                while target_file.exists():
                    target_file = directory / (Path(name).stem + "-" + str(i) + Path(name).suffix)
                    i += 1
                shutil.copyfile(temp, target_file)
                loop.call_soon_threadsafe(self.download_notice, "تم حفظ الملف في مجلد تنزيلات التطبيق.")
        except Exception as exc:
            print("NMDP download failed:", repr(exc), flush=True)
            if resolver is not None and uri is not None:
                try:
                    resolver.delete(uri, None, None)
                except Exception:
                    pass
            loop.call_soon_threadsafe(self.download_notice, "تعذّر تنزيل الملف. تحقق من تسجيل الدخول وأعد المحاولة.")
        finally:
            if conn is not None:
                conn.close()
            if temp is not None:
                Path(temp).unlink(missing_ok=True)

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
            os.environ["NMDP_ANDROID"] = "1"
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
                os.environ["NMDP_DOC_FONTS_DIR"] = str(site / "apps/docs/engine/fonts")
            from standalone import server
            self.ui_loop = loop
            server.ACTIONS = {"restart": self.close_app, "download": self.download_full}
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
        وإن تغيّر الأساس، يُعرض تنزيل التطبيق كاملًا. يظهر الخبر تنبيهًا أعلى صفحات النظام.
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
            if status in ("installed", "pending"):
                self.announce(kind="small", build=newest["build"], kb=round(size / 1024) if size else None)
            if status != "nofit":
                return  # تحديث صغير نزل أو ينتظر إعادة الفتح، فلا حاجة للتطبيق كاملًا
        found = updater.latest(rels=rels)
        if updater.newer_than(BUILD, found):
            self.full_url = found[1]
            self.announce(kind="full", build=found[0])

    def announce(self, **info):
        import json
        os.environ["NMDP_UPDATE"] = json.dumps(info)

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

    def download_full(self):
        """زر «نزّل التحديث»: يفتح رابط التطبيق الكامل في متصفح الهاتف."""
        url = getattr(self, "full_url", None)
        if url:
            self.ui_loop.call_soon_threadsafe(updater.open_in_browser, url)


def main():
    return NMDP("منصة الدواء الوطنية", "ye.gov.nmdp.prototype")
