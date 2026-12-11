"""نقطة دخول نسخة ويندوز: نافذة صغيرة بالعربية، والنظام يُفتح في المتصفح."""

import os
import sys
import webbrowser
from pathlib import Path

for _name in ("stdout", "stderr"):  # النافذة بلا طرفية، فنوجّه المخرجات إلى لا شيء
    if getattr(sys, _name) is None:
        setattr(sys, _name, open(os.devnull, "w", encoding="utf-8"))

if getattr(sys, "frozen", False):  # داخل حزمة PyInstaller
    ROOT = Path(sys._MEIPASS)
else:
    ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

from standalone import server  # noqa: E402

DATA = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "NMDP"


def main():
    import tkinter as tk
    from tkinter import messagebox

    root = tk.Tk()
    root.title("منصة الدواء الوطنية")
    root.geometry("460x250")
    status = tk.StringVar(value="جارٍ تجهيز النظام… قد يستغرق التشغيل الأول دقيقة.")
    tk.Label(root, text="منصة الدواء الوطنية — نموذج تجريبي", font=("Segoe UI", 14, "bold")).pack(pady=12)
    tk.Label(root, textvariable=status, wraplength=420, justify="right").pack(pady=4)
    url = {"v": None}

    def open_browser():
        if url["v"]:
            webbrowser.open(url["v"])

    def do_reset():
        if messagebox.askyesno("إعادة البيانات", "ستعود كل البيانات الوهمية إلى بدايتها، ويُحذف ما أدخلته. متابعة؟"):
            server.reset(DATA)
            messagebox.showinfo("تم", "أُعيدت البيانات الوهمية إلى بدايتها.")

    btns = tk.Frame(root)
    btns.pack(pady=10)
    tk.Button(btns, text="افتح النظام في المتصفح", command=open_browser, width=22).pack(side="right", padx=4)
    tk.Button(btns, text="أعد البيانات الوهمية", command=do_reset, width=18).pack(side="right", padx=4)
    tk.Label(root, text="كلمة مرور كل الحسابات: demo1234 · أغلق هذه النافذة لإيقاف النظام", fg="#555").pack(side="bottom", pady=8)

    def boot():
        try:
            server.prepare(DATA)
            port = server.free_port()
            server.start(port)
            server.wait_ready(port)
            url["v"] = f"http://127.0.0.1:{port}/"
            status.set(f"النظام يعمل على {url['v']}")
            webbrowser.open(url["v"])
        except Exception as e:  # يظهر الخطأ للمستخدم بدل أن تُغلق النافذة بصمت
            status.set(f"تعذّر التشغيل: {e}")

    root.after(200, boot)
    root.mainloop()


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--selftest":  # للتحقق أثناء البناء
        out = Path(sys.argv[2])
        try:
            server.prepare(out)
            port = server.free_port()
            server.start(port)
            server.wait_ready(port)
            import urllib.request
            codes = [urllib.request.urlopen(f"http://127.0.0.1:{port}{u}").status
                     for u in ("/?q=A1101", "/login/", "/static/css/app.css", "/api/v1/products")]
            (out / "selftest.txt").write_text(" ".join(map(str, codes)))
            os._exit(0 if all(c == 200 for c in codes) else 1)
        except Exception as e:
            import traceback
            out.mkdir(parents=True, exist_ok=True)
            (out / "selftest.txt").write_text(traceback.format_exc())
            os._exit(2)
    else:
        main()
