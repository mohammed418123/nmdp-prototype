"""Exercise the real descriptor-writing path with an Android API test double."""
import os
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import patch
from django.test import SimpleTestCase
from .pdf_output import save_to_downloads, AndroidSaveError


class Values(dict):
    def put(self, key, value):
        if not isinstance(value, str):
            raise TypeError("String values required")
        self[key] = value


class Uri:
    def toString(self):
        return "content://downloads/42"


class Descriptor:
    def __init__(self, file):
        self.file = file

    def getFd(self):
        return self.file.fileno()

    def close(self):
        self.file.close()


class Cursor:
    def moveToFirst(self):
        return True

    def getColumnIndex(self, name):
        return 0 if name == "_display_name" else -1

    def getString(self, index):
        return "permit (1).pdf"

    def close(self):
        pass


class Resolver:
    def __init__(self, path, fail=None):
        self.path, self.fail = path, fail
        self.uri = Uri()
        self.deleted = False
        self.published = False

    def insert(self, collection, values):
        assert collection == "external_primary"
        assert values["relative_path"] == "Download/NMDP/"
        assert values["is_pending"] == "1"
        assert values["mime_type"] == "application/pdf"
        return self.uri

    def openFileDescriptor(self, uri, mode):
        if self.fail == "open":
            raise OSError("test")
        return Descriptor(open(self.path, "w+b"))

    def update(self, uri, values, *_):
        assert values["is_pending"] == "0"
        if self.fail == "publish":
            return 0
        self.published = True
        return 1

    def query(self, *_):
        return Cursor()

    def delete(self, *_):
        self.deleted = True
        if os.path.exists(self.path):
            os.unlink(self.path)


class AndroidDownload(SimpleTestCase):
    def bridge(self, resolver):
        context = SimpleNamespace(getContentResolver=lambda: resolver)
        activity = SimpleNamespace(getApplicationContext=lambda: context)
        classes = {
            "org.beeware.android.MainActivity": SimpleNamespace(singletonThis=activity),
            "android.content.ContentValues": Values,
            "android.provider.MediaStore$Downloads": SimpleNamespace(getContentUri=lambda name: name),
        }
        return SimpleNamespace(jclass=classes.__getitem__)

    def test_descriptor_writes_and_returns_real_name(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "test.pdf")
            resolver = Resolver(path)
            data = b"%PDF-1.4\n" + b"x" * 250000 + b"\n%%EOF"
            with patch.dict(sys.modules, {"java": self.bridge(resolver)}):
                result = save_to_downloads(data, "permit.pdf")
            with open(path, "rb") as file:
                self.assertEqual(file.read(), data)
            self.assertEqual(result["filename"], "permit (1).pdf")
            self.assertTrue(resolver.published)
            self.assertFalse(resolver.deleted)

    def test_cleanup_on_open_and_publish_failure(self):
        for failure, expected in (("open", "فتح ملف التنزيل للكتابة"), ("publish", "إظهار الملف في التنزيلات")):
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as directory:
                path = os.path.join(directory, "test.pdf")
                resolver = Resolver(path, failure)
                with patch.dict(sys.modules, {"java": self.bridge(resolver)}):
                    with self.assertRaises(AndroidSaveError) as error:
                        save_to_downloads(b"%PDF-1.4\n%%EOF", "permit.pdf")
                self.assertEqual(error.exception.stage, expected)
                self.assertTrue(resolver.deleted)
                self.assertFalse(os.path.exists(path))

    def test_arabic_filename_preserves_identifier_and_sanitizes_paths(self):
        from .pdf_output import document_filename
        name = document_filename("تصريح نقل تجريبي", "شركة النور / للأدوية", "TRN/YEAD/2026/000001")
        self.assertIn("تصريح نقل تجريبي", name)
        self.assertIn("TRN-YEAD-2026-000001", name)
        self.assertIn("شركة النور", name)
        self.assertNotIn("/", name)
        self.assertTrue(name.endswith(".pdf"))
        long = document_filename("تصريح تجريبي", "أ" * 300, "TRN/2026/123")
        self.assertLessEqual(len(long.encode("utf-8")), 224)
        self.assertIn("TRN-2026-123", long)

    def test_notification_unavailable_does_not_raise(self):
        from .pdf_output import notify_saved_pdf
        context = SimpleNamespace(getSystemService=lambda name: SimpleNamespace(areNotificationsEnabled=lambda: False))
        with patch.dict(sys.modules, {"java": SimpleNamespace(jclass=lambda name: None)}), patch("apps.controls.pdf_output._android_context", return_value=(None, context)):
            self.assertFalse(notify_saved_pdf("content://media/external_primary/downloads/42", "test.pdf"))
