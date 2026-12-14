"""Read-only release gate for the signed Android Transport channel."""
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import codebundle
sys.path.insert(0, str(codebundle.HERE / "src"))
from nmdp_app import ota, updater
from nmdp_app.channel_key import CHANNEL_KEY


def same_code(a, b):
    def payload(path):
        with ZipFile(path) as zip_file:
            names = [name for name in zip_file.namelist() if name != "manifest.json"]
            if len(names) != len(set(names)):
                raise ValueError("Duplicate bundle entries")
            return {name: zip_file.read(name) for name in names}
    return payload(a) == payload(b)


def next_build():
    channel = codebundle.ROOT / "transport-channel"
    current = json.loads((channel / "current.json").read_text())
    build, base = current["build"], current["base"]
    if current["channel"] != updater.CHANNEL:
        raise SystemExit("Wrong update channel")
    if base != codebundle.base():
        print("Native changes pending. Skipping code-only publication.")
        return None
    if not base:
        raise SystemExit("Android base changed: publish a compatible full APK first")
    if type(build) is not int or build < 35:
        raise SystemExit("Invalid Transport channel version")
    old = channel / str(build) / "nmdp-code.zip"
    sig = old.with_suffix(".sig")
    if old.stat().st_size != current["size"] or not ota.verify(old.read_bytes(), sig.read_bytes(), *CHANNEL_KEY):
        raise SystemExit("Current published bundle does not verify")
    with ZipFile(old) as bundle:
        if json.loads(bundle.read("manifest.json")) != {"build": build, "base": base}:
            raise SystemExit("Current signed bundle does not match channel metadata")
    with TemporaryDirectory() as directory:
        path = Path(directory) / "candidate.zip"
        codebundle.make(build + 1, base, path)
        return None if same_code(old, path) else build + 1


if __name__ == "__main__":
    candidate = next_build()
    if len(sys.argv) == 2:
        with Path(sys.argv[1]).open("a") as out:
            out.write(f"build={candidate or ''}\n")
    print("Channel unchanged" if candidate is None else f"Candidate {candidate} requires signing")
