import subprocess as sp, time,re,xml.etree.ElementTree as ET
from pathlib import Path
folder=Path("evidence")
def adb(*args):
    return sp.check_output(["adb",*args],timeout=25)
def open_app():
    adb("shell","monkey","-p","org.nmdptrial.mobile.nmdp_app","-c","android.intent.category.LAUNCHER","1")
def pic(tag):
    (folder/(tag+".png")).write_bytes(adb("exec-out","screencap","-p"))
def find(label):
    for _ in range(24):
        time.sleep(4)
        try:
            adb("shell","uiautomator","dump","/sdcard/w.xml")
            tree=ET.fromstring(adb("exec-out","cat","/sdcard/w.xml"))
            for n in tree.iter("node"):
                if label in (n.get("text"),n.get("content-desc")):
                    x,y,X,Y=map(int,re.findall(r'\d+',n.get("bounds")))
                    return str((x+X)//2),str((y+Y)//2)
        except (sp.SubprocessError,ET.ParseError):pass
    pic("failure")
    raise RuntimeError(label)
open_app()
xy=find("تحديث الآن")
pic("before")
adb("shell","input","tap",*xy)
xy=find("إغلاق للتفعيل")
pic("verified")
adb("shell","input","tap",*xy)
time.sleep(5)
open_app()
find("32")
pic("after")
(folder/"success.txt").write_text("31 -> 32")
