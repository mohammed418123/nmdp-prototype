"""Prepare the v2 mobile source identically for APK builds and code-only updates."""
import os
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ANDROID = ROOT / "packaging/android"
APP = ANDROID / "src/nmdp_app"

def replace_once(path, old, new):
    text = path.read_text(encoding="utf-8")
    if text.count(old) != 1:
        raise ValueError(f"Unexpected source in {path.name}")
    path.write_text(text.replace(old, new, 1), encoding="utf-8")

def main():
    key = Path(os.environ["NMDP_CHANNEL_KEY"]).resolve(strict=True)
    if key.is_relative_to(ROOT):
        raise ValueError("Private signing key must be outside the repository")
    public = subprocess.check_output(
        ["openssl", "pkey", "-in", str(key), "-pubout"]
    )
    mod = subprocess.check_output(
        ["openssl", "rsa", "-pubin", "-noout", "-modulus"], input=public
    ).decode().strip().split("=", 1)[1]
    details = subprocess.check_output(
        ["openssl", "pkey", "-pubin", "-text", "-noout"], input=public
    ).decode()
    match = re.search(r"Exponent:\s*(\d+)", details, re.IGNORECASE)
    if not match or int(mod, 16).bit_length() < 2048:
        raise ValueError("Expected RSA key of at least 2048 bits")
    (APP / "channel_key.py").write_text(
        f'CHANNEL_KEY = ("{mod.upper()}", {int(match.group(1))})\n',
        encoding="utf-8",
    )
    replace_once(ANDROID / "pyproject.toml", 'bundle = "org.nmdptrial.mobile"', 'bundle = "org.nmdptrial.mobile.v2"')
    replace_once(ANDROID / "pyproject.toml", 'formal_name = "NMDP Mobile"', 'formal_name = "NMDP Mobile V2"')
    replace_once(APP / "app.py", '"org.nmdptrial.mobile.nmdp_app"', '"org.nmdptrial.mobile.v2.nmdp_app"')
    replace_once(APP / "updater.py", "/mobile-channel/", "/mobile-channel-v2/")
    replace_once(APP / "updater.py", "yemen-mobile-v1", "yemen-mobile-v2")

if __name__ == "__main__":
    main()
