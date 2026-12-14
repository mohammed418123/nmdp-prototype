"""Signed full APK channel, resumable downloads and exact APK delta verification."""
import json
import time
import http.client
import re
import urllib.request
import urllib.error
from pathlib import Path
from . import ota, apk_delta

ROOT = "https://raw.githubusercontent.com/mohammed418123/nmdp-prototype/refs/heads/feature/yemen-controls-20261212/transport-full/"
ASSETS = "https://github.com/mohammed418123/nmdp-prototype/releases/download/transport-full-"


def _read(url, limit):
    with urllib.request.urlopen(urllib.request.Request(url, headers=ota.UA), timeout=20) as r:
        data = r.read(limit + 1)
    if len(data) > limit:
        raise ValueError("metadata too large")
    return data


def _artifact(item):
    if (type(item["size"]) is not int or not 0 < item["size"] <= apk_delta.MAX_APK
            or not re.fullmatch("[0-9a-f]{64}", item["sha256"])):
        raise ValueError("invalid signed artifact")
    return item


def needs_full(full, newest, running, base):
    return bool(full and full["build"] > running and
                (full["build"] >= newest["build"] or newest["base"] != base))


def latest(pubkey):
    try:
        pointer = int(_read(ROOT + "latest.txt", 32).strip())
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise
    if not 1 <= pointer <= 999999:
        raise ValueError("bad build")
    root = ASSETS + str(pointer) + "/"
    data = _read(root + "full.json", 16384)
    sig = _read(root + "full.sig", 4096)
    if not ota.verify(data, sig, *pubkey):
        raise ValueError("bad full update signature")
    m = json.loads(data)
    if m["build"] != pointer or m["channel"] != "transport-stable" or m["package"] != "org.nmdptrial.mobile.stable.nmdp_app":
        raise ValueError("wrong full update channel")
    _artifact(m["apk"])
    if m.get("patch"):
        _artifact(m["patch"])
        if not re.fullmatch("[0-9a-f]{64}", m["patch"]["old"]):
            raise ValueError("invalid patch base")
    return m


def download(url, dest, info, progress):
    for delay in (1, 2, 4, 8, 16, None):
        try:
            return _transfer(url, dest, info, progress)
        except urllib.error.HTTPError as exc:
            if exc.code not in (408, 429, 500, 502, 503, 504) or delay is None:
                raise
            retry = exc.headers.get("Retry-After", "")
            if retry.isdecimal():
                delay = max(delay, int(retry))
                if delay > 120:
                    raise
        except (urllib.error.URLError, TimeoutError, ConnectionError,
                http.client.IncompleteRead, IncompleteDownload):
            if delay is None:
                raise
        time.sleep(delay)


class IncompleteDownload(IOError):
    pass


def _transfer(url, dest, info, progress):
    dest = Path(dest)
    part = dest.with_suffix(dest.suffix + ".part")
    total = info["size"]
    if info.get("sha256") and dest.exists() and dest.stat().st_size == total and apk_delta.sha(dest) == info["sha256"]:
        progress(100)
        return
    dest.unlink(missing_ok=True)
    offset = part.stat().st_size if part.exists() else 0
    if offset > total or offset == total and info.get("sha256") and apk_delta.sha(part) != info["sha256"]:
        part.unlink(missing_ok=True)
        offset = 0
    if offset < total:
        headers = dict(ota.UA, **{"Accept-Encoding":"identity"})
        if offset:
            headers["Range"] = f"bytes={offset}-"
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=30) as r:
            if r.status == 206:
                expected = f"bytes {offset}-{total-1}/{total}"
                if r.headers.get("Content-Range") != expected:
                    raise ValueError("invalid resume response")
            elif r.status == 200:
                offset = 0
            else:
                raise ValueError("invalid download response")
            with part.open("ab" if offset else "wb") as out:
                while True:
                    block = r.read(65536)
                    if not block:
                        break
                    offset += len(block)
                    if offset > total:
                        raise ValueError("oversized download")
                    out.write(block)
                    progress(min(99, offset * 100 // total))
    if part.stat().st_size != total:
        raise IncompleteDownload("incomplete download; partial file kept")
    if info.get("sha256") and apk_delta.sha(part) != info["sha256"]:
        part.unlink()
        raise ValueError("download hash mismatch")
    part.replace(dest)
    progress(100)


def prepare(meta, installed_apk, cache, progress):
    root = ASSETS + str(meta["build"]) + "/"
    folder = Path(cache) / "nmdp-apk" / str(meta["build"])
    folder.mkdir(parents=True, exist_ok=True)
    output = folder / "NMDP.apk"
    apk = meta["apk"]
    if output.exists() and output.stat().st_size == apk["size"] and apk_delta.sha(output) == apk["sha256"]:
        return output
    patch = meta.get("patch")
    if patch and apk_delta.sha(installed_apk) == patch["old"] and patch["size"] < apk["size"]:
        p = folder / "delta.bin"
        try:
            download(root + "delta.bin", p, patch, lambda n: progress(min(n, 98)))
            progress(99)
            apk_delta.apply(installed_apk, p, output, apk["sha256"], apk["size"])
        except urllib.error.HTTPError as exc:
            if exc.code not in (404, 410):
                raise
            download(root + "NMDP.apk", output, apk, progress)
        except ValueError:
            download(root + "NMDP.apk", output, apk, progress)
        p.unlink(missing_ok=True)
    else:
        download(root + "NMDP.apk", output, apk, progress)
    return output
