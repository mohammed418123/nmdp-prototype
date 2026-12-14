"""قناة التجربة مستقلة عن إصدارات التطبيق الرئيسي."""
import json
import urllib.request

ROOT="https://raw.githubusercontent.com/mohammed418123/nmdp-prototype/refs/heads/feature/yemen-controls-20261212/transport-channel/"
CHANNEL="transport-stable"

def releases(timeout=15):
    req=urllib.request.Request(ROOT+"current.json",headers={"User-Agent":"NMDP-Mobile","Cache-Control":"no-cache"})
    with urllib.request.urlopen(req,timeout=timeout) as r:
        data=json.loads(r.read(4096))
    version=data.get("build")
    if data.get("channel")!=CHANNEL or type(version) is not int or version<1:
        raise ValueError("Unexpected update channel")
    return [{"build":version,"base":data["base"],"size":data.get("size"),"delta":data.get("delta"),"assets":{n:ROOT+str(version)+"/"+n for n in ("nmdp-code.zip","nmdp-code.sig","code.delta","code.delta.sig")}}]
