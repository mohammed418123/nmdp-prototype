"""Prepare one signed trial payload; never include the signing key in Git."""
import json,os,sys,subprocess,tempfile
from pathlib import Path
from codebundle import base, make, ROOT, HERE
sys.path.insert(0,str(HERE/'src'/'nmdp_app'))
from channel_key import CHANNEL_KEY
from ota import verify

def prepare(version):
    channel=ROOT/'mobile-channel'
    manifest=channel/'current.json'
    current=json.loads(manifest.read_text())
    if version<=current['build'] or current['base']!=base():
        raise ValueError('Require a newer version with the same Android base')
    key=Path(os.environ.get('NMDP_CHANNEL_KEY',Path.home()/'.local/share/nmdp-mobile/channel.pem'))
    if key.resolve().is_relative_to(ROOT.resolve()):raise ValueError('Key must be outside Git')
    with tempfile.TemporaryDirectory() as tmp:
        bundle=Path(tmp)/'nmdp-code.zip'
        make(version,base(),bundle)
        sig=subprocess.check_output(['openssl','dgst','-sha256','-sign',str(key),str(bundle)])
        data=bundle.read_bytes()
        if not verify(data,sig,*CHANNEL_KEY):raise ValueError('Wrong signing key')
        folder=channel/str(version)
        folder.mkdir()
        (folder/bundle.name).write_bytes(data)
        (folder/'nmdp-code.sig').write_bytes(sig)
        current['build']=version
        manifest.write_text(json.dumps(current)+'\n')

if __name__=='__main__':prepare(int(sys.argv[1]))
