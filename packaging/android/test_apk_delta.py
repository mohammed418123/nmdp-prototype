"""Offline tests for the full Android updater (no signing secrets needed)."""
import hashlib
import http.server
import sys
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))
from nmdp_app import apk_delta, full_update


class DeltaTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def archive(self, name, version):
        p = self.root / name
        with zipfile.ZipFile(p, "w", compression=zipfile.ZIP_STORED) as z:
            z.writestr("new-entry", str(version) * version)
            z.writestr("unchanged", b"A" * 262144)
            z.writestr("changed", bytes([version]) * 1024)
        return p

    def test_exact_reconstruction(self):
        old, new = self.archive("old.apk", 1), self.archive("new.apk", 2)
        patch, result = self.root / "delta.bin", self.root / "result.apk"
        apk_delta.make(old, new, patch)
        self.assertLess(patch.stat().st_size, new.stat().st_size)
        apk_delta.apply(old, patch, result, apk_delta.sha(new), new.stat().st_size)
        self.assertEqual(result.read_bytes(), new.read_bytes())

    def test_wrong_base_rejected(self):
        old, new = self.archive("old.apk", 1), self.archive("new.apk", 2)
        patch, result = self.root / "delta.bin", self.root / "result.apk"
        apk_delta.make(old, new, patch)
        with self.assertRaises(ValueError):
            apk_delta.apply(new, patch, result, apk_delta.sha(new), new.stat().st_size)
        self.assertFalse(result.exists())

    def test_corrupt_patch_rejected(self):
        old, new = self.archive("old.apk", 1), self.archive("new.apk", 2)
        patch, result = self.root / "delta.bin", self.root / "result.apk"
        apk_delta.make(old, new, patch)
        raw = patch.read_bytes()
        patch.write_bytes(raw[:-1] + bytes([raw[-1] ^ 1]))
        with self.assertRaises(ValueError):
            apk_delta.apply(old, patch, result, apk_delta.sha(new), new.stat().st_size)
        self.assertFalse(result.exists())

    def test_resume(self):
        data = b"sample-verified-apk" * 10000
        seen = []
        class Server(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                offset = int(self.headers["Range"].split("=")[1].split("-")[0])
                seen.append(offset)
                self.send_response(206)
                self.send_header("Content-Range", f"bytes {offset}-{len(data)-1}/{len(data)}")
                self.end_headers()
                self.wfile.write(data[offset:])
            def log_message(self, *args):
                pass
        server = http.server.HTTPServer(("127.0.0.1", 0), Server)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        dest = self.root / "resume.apk"
        dest.with_suffix(".apk.part").write_bytes(data[:1234])
        full_update.download(f"http://127.0.0.1:{server.server_port}/",
            dest, {"size":len(data),"sha256":hashlib.sha256(data).hexdigest()}, lambda p: None)
        self.assertEqual(seen, [1234])
        self.assertEqual(dest.read_bytes(), data)


if __name__ == "__main__":
    unittest.main()
