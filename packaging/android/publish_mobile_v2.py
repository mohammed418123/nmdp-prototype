"""Stage a signed v2 code bundle and metadata. Never commit private signing material."""
import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from codebundle import base, make, ROOT, HERE

sys.path.insert(0, str(HERE / "src" / "nmdp_app"))

def publish(version, bootstrap):
    from channel_key import CHANNEL_KEY
    from ota import verify

    channel = ROOT / "mobile-channel-v2"
    manifest = channel / "current.json"
    fingerprint = base()
    if bootstrap:
        if version != 33 or manifest.exists():
            raise ValueError("Bootstrap is only allowed for the first v2 build 33")
    else:
        current = json.loads(manifest.read_text(encoding="utf-8"))
        if current["channel"] != "yemen-mobile-v2" or current["base"] != fingerprint:
            raise ValueError("Android base or signing key changed. A new full APK is required.")
        if version <= current["build"]:
            raise ValueError("Version must increase")
    key = Path(os.environ["NMDP_CHANNEL_KEY"]).resolve(strict=True)
    if key.is_relative_to(ROOT):
        raise ValueError("Private key must be outside the repository")
    folder = channel / str(version)
    folder.mkdir(parents=True, exist_ok=False)
    bundle = folder / "nmdp-code.zip"
    make(version, fingerprint, bundle)
    sig = subprocess.check_output(["openssl", "dgst", "-sha256", "-sign", str(key), str(bundle)])
    if not verify(bundle.read_bytes(), sig, *CHANNEL_KEY):
        raise ValueError("Signature verification failed")
    (folder / "nmdp-code.sig").write_bytes(sig)
    manifest.write_text(json.dumps({"channel": "yemen-mobile-v2", "build": version, "base": fingerprint}) + "\n")
    print("Verified v2 mobile bundle", version, fingerprint)

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("version", type=int)
    parser.add_argument("--bootstrap", action="store_true")
    args = parser.parse_args()
    publish(args.version, args.bootstrap)
