"""Prepare a reviewed release from a clean checkout. Keep the PEM outside git."""
import argparse,json,subprocess,sys,tempfile,zipfile
from pathlib import Path
import codebundle
sys.path.insert(0,str(codebundle.HERE/'src'))
from nmdp_app import ota,updater
from nmdp_app.channel_key import CHANNEL_KEY

def prepare(build,key):
    root=codebundle.ROOT
    channel=root/'transport-channel'
    path=channel/'current.json'
    state=json.loads(path.read_text())
    if state["channel"]!=updater.CHANNEL or codebundle.base()!=state["base"]:
        raise SystemExit("Native base changed; a full signed APK is required")
    if build < state["build"] or (build==state["build"] and "size" in state):
        raise SystemExit("Build number must increase")
    if key.resolve().is_relative_to(root):
        raise SystemExit("Private key must remain outside the checkout")
    tracked=set(subprocess.check_output(['git','ls-files'],cwd=root,text=True).splitlines())
    for f,rel in codebundle.files():
        if rel not in tracked or f.is_symlink():
            raise SystemExit("Unexpected bundle file: "+rel)
    with tempfile.TemporaryDirectory(dir=channel) as temp:
        folder=Path(temp)
        z=folder/'nmdp-code.zip'
        sig=folder/'nmdp-code.sig'
        codebundle.make(build,state["base"],z)
        subprocess.run(['openssl','dgst','-sha256','-sign',str(key),'-out',str(sig),str(z)],check=True)
        if z.stat().st_size>ota.MAX_DOWNLOAD or not ota.verify(z.read_bytes(),sig.read_bytes(),*CHANNEL_KEY):
            raise SystemExit("Incorrect key or package size")
        state.update(build=build,size=z.stat().st_size)
        folder.rename(channel/str(build))
    path.write_text(json.dumps(state)+'\n')

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('build',type=int)
    parser.add_argument('key',type=Path)
    args=parser.parse_args()
    prepare(args.build,args.key)
