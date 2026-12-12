import re, subprocess, time, xml.etree.ElementTree as ET
from pathlib import Path
def adb(*args):
    return subprocess.check_output(['adb',*args],timeout=35)
def find(label,wait=6):
    for _ in range(wait):
        time.sleep(2)
        try:
            adb('shell','uiautomator','dump','/sdcard/u.xml')
            xml=adb('exec-out','cat','/sdcard/u.xml')
            Path('screen/status.xml').write_bytes(xml)
            for node in ET.fromstring(xml).iter('node'):
                if any(label in node.get(key,'') for key in ('text','content-desc')):
                    x,y,X,Y=map(int,re.findall(r'\d+',node.get('bounds')))
                    return str((x+X)//2),str((y+Y)//2)
        except (ET.ParseError,subprocess.SubprocessError):
            continue
    raise RuntimeError(label)
def tap(label):
    adb('shell','input','tap',*find(label))
try:
    tap('دخول')
    find('اسم المستخدم')
    adb('shell','input','text','admin')
    adb('shell','input','keyevent','KEYCODE_ENTER')
    time.sleep(4)
    tap('فحص التحديثات')
    find('أحدث إصدار',10)
finally:
    Path('screen/status.png').write_bytes(adb('exec-out','screencap','-p'))
