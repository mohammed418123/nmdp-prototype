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
                if (node.get('resource-id') == 'u' if label == '@username' else any(label in node.get(key,'') for key in ('text','content-desc'))):
                    x,y,X,Y=map(int,re.findall(r'\d+',node.get('bounds')))
                    return str((x+X)//2),str((y+Y)//2)
        except (ET.ParseError,subprocess.SubprocessError):
            continue
    raise RuntimeError(label)
def tap(label):
    adb('shell','input','tap',*find(label))
app='org.nmdptrial.mobile.stable.nmdp_app'
def shot(name):
    Path('screen/'+name+'.png').write_bytes(adb('exec-out','screencap','-p'))
def launch():
    adb('shell','monkey','-p',app,'-c','android.intent.category.LAUNCHER','1')
def click(label,wait=10):
    adb('shell','input','tap',*find(label,wait))
try:
    tap('دخول')
    find('اسم المستخدم')
    time.sleep(3)
    click('@username')
    time.sleep(2)
    adb('shell','input','text','admin')
    find('admin')
    adb('shell','input','keyevent','KEYCODE_ENTER')
    time.sleep(4)
    click('فحص التحديثات')
    click('تحديث الآن',15)
    click('إغلاق للتفعيل',18)
    time.sleep(6)
    launch()
    find('فحص التحديثات',25)
    shot('updated')
    click('خروج')
    time.sleep(2)
    click('دخول')
    find('تذكّرني')
    shot('login')
    click('حسابات التجربة')
    time.sleep(1)
    adb('shell','input','swipe','160','530','160','170','500')
    click('admin')
    time.sleep(1)
    adb('shell','input','swipe','160','230','160','500','400')
    time.sleep(1)
    click('دخول')
    find('فحص التحديثات')
    time.sleep(8)
    adb('shell','am','force-stop',app)
    launch()
    find('مرحب',25)
    shot('remembered')
finally:
    shot('status')
