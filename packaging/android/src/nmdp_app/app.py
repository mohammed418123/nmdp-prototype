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


class NMDP(toga.App):
    def startup(self):
        self.main_window = toga.MainWindow(title="منصة الدواء الوطنية")
        self.view = toga.WebView(style=Pack(flex=1))
        self.main_window.content = self.view
        self.main_window.show()
        self.view.set_content("http://127.0.0.1/", LOADING)
        # Django لا يعمل مع قاعدة البيانات داخل حلقة asyncio الخاصة بالواجهة، فنشغّله في خيط مستقل
        threading.Thread(target=self.boot, args=(asyncio.get_event_loop(),), daemon=True).start()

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
            loop.call_soon_threadsafe(setattr, self.view, "url", url)
        except Exception as e:  # يظهر الخطأ في الشاشة بدل أن يُغلق التطبيق بصمت
            import html
            import traceback
            msg = html.escape(traceback.format_exc())
            loop.call_soon_threadsafe(self.view.set_content, "http://127.0.0.1/",
                                      f"<pre dir='ltr' style='white-space:pre-wrap'>تعذّر التشغيل: {html.escape(str(e))}\n{msg}</pre>")


def main():
    return NMDP("منصة الدواء الوطنية", "ye.gov.nmdp.prototype")
