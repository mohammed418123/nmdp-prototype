"""Exact-byte APK delta format. No executable code is taken from an unverified patch."""
import hashlib
import json
import shutil
import struct
import zipfile
from pathlib import Path

MAX_APK = 512 * 1024 * 1024
MAX_HEADER = 8 * 1024 * 1024
BLOCK = 65536
MAGIC = b"NMDPAPK1"


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(BLOCK), b""):
            h.update(block)
    return h.hexdigest()


def chunks(path):
    # Align at ZIP local entry boundaries, so unchanged compressed APK entries
    # can be reused even when their position in the archive shifts.
    size = Path(path).stat().st_size
    if not 0 < size <= MAX_APK:
        raise ValueError("invalid APK size")
    with zipfile.ZipFile(path) as z:
        points = sorted({0, size, z.start_dir} | {i.header_offset for i in z.infolist()})
    with open(path, "rb") as f:
        for start, end in zip(points, points[1:]):
            for offset in range(start, end, BLOCK):
                f.seek(offset)
                yield offset, f.read(min(BLOCK, end - offset))


def make(old, new, patch):
    index = {}
    for off, data in chunks(old):
        index.setdefault(hashlib.sha256(data).digest(), (off, len(data)))
    pieces, payload_size = [], 0
    payload = Path(str(patch) + ".payload")
    try:
        with payload.open("wb") as out:
            for off, data in chunks(new):
                match = index.get(hashlib.sha256(data).digest())
                if match and match[1] == len(data):
                    pieces.append([match[0], len(data)])
                else:
                    pieces.append([-1, len(data)])
                    out.write(data)
                    payload_size += len(data)
        header = json.dumps({"old": sha(old), "new": sha(new),
            "size": Path(new).stat().st_size, "pieces": pieces}, separators=(",", ":")).encode()
        if len(header) > MAX_HEADER:
            raise ValueError("patch header too large")
        with open(patch, "wb") as out, payload.open("rb") as src:
            out.write(MAGIC + struct.pack(">I", len(header)) + header)
            shutil.copyfileobj(src, out, BLOCK)
    finally:
        payload.unlink(missing_ok=True)


def apply(old, patch, output, expected_sha, expected_size):
    old, patch, output = map(Path, (old, patch, output))
    if not 0 < expected_size <= MAX_APK or patch.stat().st_size > MAX_APK:
        raise ValueError("invalid APK or patch size")
    tmp = output.with_suffix(".tmp")
    try:
        with patch.open("rb") as src, old.open("rb") as base, tmp.open("wb") as out:
            if src.read(8) != MAGIC:
                raise ValueError("invalid patch")
            length = struct.unpack(">I", src.read(4))[0]
            if not 0 < length <= MAX_HEADER:
                raise ValueError("invalid patch header")
            meta = json.loads(src.read(length))
            if meta["old"] != sha(old) or meta["new"] != expected_sha or meta["size"] != expected_size:
                raise ValueError("incompatible patch")
            total = 0
            old_size = old.stat().st_size
            for offset, length in meta["pieces"]:
                if type(offset) is not int or type(length) is not int or not 0 < length <= BLOCK:
                    raise ValueError("invalid piece")
                total += length
                if total > expected_size:
                    raise ValueError("oversized output")
                if offset == -1:
                    data = src.read(length)
                elif 0 <= offset <= old_size - length:
                    base.seek(offset)
                    data = base.read(length)
                else:
                    raise ValueError("invalid source offset")
                if len(data) != length:
                    raise ValueError("truncated patch")
                out.write(data)
            if total != expected_size or src.read(1):
                raise ValueError("wrong output length")
        if sha(tmp) != expected_sha:
            raise ValueError("APK digest mismatch")
        tmp.replace(output)
    finally:
        tmp.unlink(missing_ok=True)
