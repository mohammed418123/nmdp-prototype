"""Prepare a full release manifest and the matching small-update channel baseline."""
import json
import subprocess
import sys
from pathlib import Path

import codebundle
sys.path.insert(0, str(codebundle.HERE / "src"))
from nmdp_app import apk_delta, ota
from nmdp_app.channel_key import CHANNEL_KEY


def sign(path, sig, key):
    subprocess.run(["openssl", "dgst", "-sha256", "-sign", str(key),
                    "-out", str(sig), str(path)], check=True)
    if not ota.verify(path.read_bytes(), sig.read_bytes(), *CHANNEL_KEY):
        raise ValueError("wrong original Transport channel key")


def artifact(path):
    return {"size": path.stat().st_size, "sha256": apk_delta.sha(path)}


def main(build, key, previous):
    root = codebundle.ROOT
    key = key.resolve()
    if key.is_relative_to(root):
        raise ValueError("private signing key must be outside repository")
    channel = root / "transport-channel"
    current = json.loads((channel / "current.json").read_text())
    if current["channel"] != "transport-stable" or build <= current["build"]:
        raise ValueError("full version must increase")
    dest = codebundle.HERE / "dist"
    apk = dest / "NMDP.apk"
    base = codebundle.base()
    namespace = {}
    exec((codebundle.HERE / "src/nmdp_app/buildinfo.py").read_text(), namespace)
    if namespace["BASE"] != base or int(namespace["BUILD"]) != build:
        raise ValueError("APK build metadata mismatch")
    manifest = {"channel":"transport-stable","package":"org.nmdptrial.mobile.stable.nmdp_app",
                "build":build,"base":base,"apk":artifact(apk)}
    patch = dest / "delta.bin"
    patch.unlink(missing_ok=True)
    if previous.is_file():
        apk_delta.make(previous, apk, patch)
        if patch.stat().st_size < apk.stat().st_size * 0.9:
            reconstructed = dest / "verify.apk"
            try:
                apk_delta.apply(previous, patch, reconstructed, manifest["apk"]["sha256"], manifest["apk"]["size"])
                manifest["patch"] = dict(artifact(patch), old=apk_delta.sha(previous))
            finally:
                reconstructed.unlink(missing_ok=True)
        else:
            patch.unlink()
    (dest / "full.json").write_text(json.dumps(manifest, separators=(",",":"))+"\n")
    sign(dest / "full.json", dest / "full.sig", key)
    # Publish the signed small-code baseline with the new native base so subsequent
    # code-only releases can use the same original channel signing key.
    folder = channel / str(build)
    folder.mkdir()
    z = folder / "nmdp-code.zip"
    codebundle.make(build, base, z)
    if z.stat().st_size > ota.MAX_DOWNLOAD:
        raise ValueError("code bundle too large")
    sign(z, folder / "nmdp-code.sig", key)
    (channel / "current.json").write_text(json.dumps({"channel":"transport-stable","base":base,
        "build":build,"size":z.stat().st_size})+"\n")
    pointer = root / "transport-full" / "latest.txt"
    pointer.parent.mkdir(exist_ok=True)
    pointer.write_text(str(build)+"\n")


if __name__ == "__main__":
    main(int(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]))
