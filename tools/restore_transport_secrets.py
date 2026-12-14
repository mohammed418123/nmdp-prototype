"""Provision the existing trial signing identities from a trusted admin workstation.

Requires pyzipper, cryptography and authenticated GitHub CLI. Run with the path
to the encrypted Drive ZIP outside the checkout. Enter the recovery password
at the hidden prompt. No decrypted key files are written to disk.
"""
import argparse
import base64
import getpass
import os
from pathlib import Path
import subprocess
import sys

import pyzipper
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.serialization import pkcs12

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "packaging/android/src"))
from nmdp_app.channel_key import CHANNEL_KEY

REPO = "mohammed418123/nmdp-prototype"
ENV = "nmdp-transport-stable"
CERT = "48f53db1cc0706e5ebd0cc1d00664fbd50c70aba291eef973ed46f9400b1b318"


def verify(archive, password):
    if archive.resolve().is_relative_to(ROOT):
        raise ValueError("Keep recovery files outside the checkout")
    with pyzipper.AESZipFile(archive) as z:
        if sorted(z.namelist()) != ["channel.pem", "pass", "sign.keystore"] or any(
            i.file_size > 65536 or not i.flag_bits & 1 for i in z.infolist()
        ):
            raise ValueError("Unexpected recovery archive")
        z.setpassword(password)
        ks, pw, pem = (z.read(n) for n in ("sign.keystore", "pass", "channel.pem"))
    pw = pw.strip()
    key, cert, _ = pkcs12.load_key_and_certificates(ks, pw)
    if key.public_key() != cert.public_key() or cert.fingerprint(hashes.SHA256()).hex() != CERT:
        raise ValueError("Original APK identity required")
    pub = serialization.load_pem_private_key(pem, None).public_key().public_numbers()
    if (pub.n, pub.e) != (int(CHANNEL_KEY[0], 16), int(CHANNEL_KEY[1])):
        raise ValueError("Original channel identity required")
    return {"NMDP_TRANSPORT_APK_KEYSTORE_B64": base64.b64encode(ks),
            "NMDP_TRANSPORT_APK_PASSWORD": pw,
            "NMDP_TRANSPORT_SIGNING_KEY": pem}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("archive", type=Path)
    parser.add_argument("--verify-only", action="store_true")
    args = parser.parse_args()
    if not sys.stdin.isatty():
        raise SystemExit("An interactive, hidden password prompt is required")
    secrets = verify(args.archive, getpass.getpass("Recovery password: ").strip().encode())
    print("Original certificate and channel verified")
    if args.verify_only:
        return
    env = dict(os.environ, GH_HOST="github.com", GH_PROMPT_DISABLED="1")
    env.pop("GH_DEBUG", None)
    def gh(*args, data=None):
        return subprocess.run(["gh", *args], input=data, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, check=True, env=env).stdout.strip()
    if gh("api", "user", "--jq", ".login") != b"mohammed418123":
        raise SystemExit("Sign in with the repository owner account")
    target = ["--repo", REPO, "--env", ENV]
    gh("secret", "list", *target)
    for name, value in secrets.items():
        gh("secret", "set", name, *target, data=value)
    names = gh("secret", "list", *target, "--json", "name", "--jq", ".[].name").decode().splitlines()
    if not set(secrets).issubset(names):
        raise SystemExit("Secret names could not be verified")
    print("All three environment secret names verified")


if __name__ == "__main__":
    main()
