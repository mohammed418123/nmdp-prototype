"""Offline tests for the full Android updater (no signing secrets needed)."""
import hashlib
import io
from unittest import mock
import http.server
import sys
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))
from nmdp_app import apk_delta, full_update, ota
from nmdp_app.channel_key import CHANNEL_KEY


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

    def test_newer_code_does_not_hide_required_native_upgrade(self):
        latest = {"build": 69, "base": "next"}
        self.assertTrue(full_update.needs_full({"build": 67}, latest, 66, "old"))
        self.assertFalse(full_update.needs_full({"build": 67}, latest, 67, "next"))
        self.assertFalse(full_update.needs_full({"build": 67}, latest, 68, "old"))

    def test_automatic_network_resume(self):
        data = b"content" * 20000
        first = io.BytesIO(data[:70000])
        first.status = 200
        second = io.BytesIO(data[70000:])
        second.status = 206
        second.headers = {"Content-Range": f"bytes 70000-{len(data)-1}/{len(data)}"}
        with mock.patch("urllib.request.urlopen", side_effect=[first, second]) as get, mock.patch("time.sleep"):
            out = self.root / "target.apk"
            full_update.download("https://example.invalid/file", out,
                {"size":len(data), "sha256":hashlib.sha256(data).hexdigest()}, lambda n: None)
            self.assertEqual(get.call_args.args[0].get_header("Range"), "bytes=70000-")
            self.assertEqual(out.read_bytes(), data)

    def test_bad_hash_never_ready(self):
        response = io.BytesIO(b"bad")
        response.status = 200
        out = self.root / "test.apk"
        with mock.patch("urllib.request.urlopen", return_value=response), self.assertRaises(ValueError):
            full_update.download("https://example.invalid/file", out,
                {"size":3, "sha256":"0"*64}, lambda n: None)
        self.assertFalse(out.exists())

    def test_rollback_previous_compatible_only(self):
        for version in (68, 69):
            folder = self.root / "code" / str(version)
            folder.mkdir(parents=True)
            (folder / "manifest.json").write_text("{}")
        ota._save(self.root, dict(active=69, previous=68, base="same"))
        ota.failed(self.root, 69)
        self.assertEqual(ota.select(self.root, 67, "same")[1], 68)
        self.assertEqual(ota.select(self.root, 67, "different")[1], 67)

    def test_real_signed_code_and_rejected_tampering(self):
        channel = Path(__file__).resolve().parents[2] / "transport-channel" / "66"
        data = (channel / "nmdp-code.zip").read_bytes()
        sig = (channel / "nmdp-code.sig").read_bytes()
        self.assertTrue(ota.verify(data, sig, *CHANNEL_KEY))
        self.assertFalse(ota.verify(data + b"x", sig, *CHANNEL_KEY))
        def response(request, **kwargs):
            stream = io.BytesIO(sig if request.full_url.endswith(".sig") else data)
            stream.status = 200
            stream.headers = {}
            return stream
        assets = {n:"https://example.invalid/" + n for n in ("nmdp-code.zip", "nmdp-code.sig")}
        with mock.patch("urllib.request.urlopen", side_effect=response):
            status, _ = ota.install(self.root, dict(build=66, size=len(data), assets=assets),
                                    65, "265aa21a7ca11443", CHANNEL_KEY)
        self.assertEqual(status, "installed")
        self.assertEqual(ota.select(self.root, 35, "265aa21a7ca11443")[1], 66)

    def test_published_code_delta(self):
        channel = Path(__file__).resolve().parents[2] / "transport-channel"
        old, new = (channel / str(n) / "nmdp-code.zip" for n in (65, 66))
        patch, result = self.root / "code.delta", self.root / "target.zip"
        apk_delta.make(old, new, patch)
        self.assertLess(patch.stat().st_size, new.stat().st_size)
        apk_delta.apply(old, patch, result, apk_delta.sha(new), new.stat().st_size)
        self.assertTrue(ota.verify(result.read_bytes(), new.with_suffix(".sig").read_bytes(), *CHANNEL_KEY))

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
