"""نسخة أندرويد: يعمل النظام كاملًا داخل الهاتف، ويُعرض في نافذة التطبيق."""

import sys
from pathlib import Path

import toga
from toga.style import Pack

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "nmdp"))  # كود النظام يُنسخ هنا عند البناء

from standalone import server  # noqa: E402


class NMDP(toga.App):
    def startup(self):
        self.main_window = toga.MainWindow(title="منصة الدواء الوطنية")
        self.view = toga.WebView(style=Pack(flex=1))
        self.main_window.content = self.view
        self.main_window.show()
        server.prepare(self.paths.data)
        port = server.free_port()
        server.start(port)
        server.wait_ready(port)
        self.view.url = f"http://127.0.0.1:{port}/"


def main():
    return NMDP("منصة الدواء الوطنية", "ye.gov.nmdp.prototype")
