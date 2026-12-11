"""نسخة أندرويد: يعمل النظام كاملًا داخل الهاتف، ويُعرض في نافذة التطبيق."""

import os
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


class NMDP(toga.App):
    def startup(self):
        self.main_window = toga.MainWindow(title="منصة الدواء الوطنية")
        self.view = toga.WebView(style=Pack(flex=1))
        self.main_window.content = self.view
        self.main_window.show()
        site = Path(self.paths.data) / "site"
        write_data_files(site)
        os.environ["NMDP_TEMPLATES_DIR"] = str(site / "templates")
        os.environ["NMDP_STATIC_DIR"] = str(site / "static")
        server.prepare(self.paths.data)
        port = server.free_port()
        server.start(port)
        server.wait_ready(port)
        self.view.url = f"http://127.0.0.1:{port}/"


def main():
    return NMDP("منصة الدواء الوطنية", "ye.gov.nmdp.prototype")
