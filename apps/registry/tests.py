from django.test import TestCase

# Create your tests here.


from unittest.mock import patch
import hashlib
import json

from django.test import TestCase

from .models import ReferenceEntry
from . import reference_sync as sync


def fixture():
    return {
        "products": [["P1", "Sample item", "", "M1", "Sample manufacturer", "Sample country", "", "", "", "", "", "", "", ""]],
        "companies": [["C1", "Sample company", "1", "1"]],
        "suppliers": [["S1", "Sample supplier", "1", "1", "Reference"]],
        "factories": [["M1", "Sample manufacturer", "CO1", "Sample country", "1", "C1", "Sample company"]],
        "company_factories": [["C1", "Sample company", "M1", "Sample manufacturer", "Sample country", "Reference"]],
        "supplier_products": [["P1", "Sample item", "S1", "Sample supplier", "M1", "Sample manufacturer", "Reference"]],
        "countries": [["CO1", "Sample country"]],
    }


class ReferenceSyncTests(TestCase):
    def test_local_import_and_snapshot(self):
        sync.replace_local(sync.validate_records(fixture()))
        self.assertEqual(ReferenceEntry.objects.count(), 7)
        self.assertTrue(sync.state().dirty)
        self.assertEqual(json.loads(sync.snapshot())["records"]["products"][0][0], "P1")

    def test_bad_relation_rejected(self):
        records = fixture()
        records["products"][0][3] = "missing"
        with self.assertRaises(sync.SyncError):
            sync.validate_records(records)

    def test_unsynced_local_not_replaced(self):
        sync.replace_local(sync.validate_records(fixture()))
        with patch.object(sync, "read_key", return_value="a" * 43), patch.object(sync, "_request") as req:
            with self.assertRaises(sync.SyncError):
                sync.pull()
            req.assert_not_called()
        self.assertEqual(ReferenceEntry.objects.count(), 7)

    def test_pull_checksum_and_atomic_replacement(self):
        payload = json.dumps({"version":1, "records":fixture()}).encode()
        digest = hashlib.sha256(payload).hexdigest()
        with patch.object(sync, "read_key", return_value="a" * 43), patch.object(sync, "_request", return_value=(200,payload,digest)):
            self.assertTrue(sync.pull())
        self.assertEqual(ReferenceEntry.objects.count(), 7)
        self.assertFalse(sync.state().dirty)
        self.assertEqual(sync.state().remote_digest, digest)
        with patch.object(sync, "read_key", return_value="a" * 43), patch.object(sync, "_request", return_value=(200,payload,"0"*64)):
            with self.assertRaises(sync.SyncError):
                sync.pull()
        self.assertEqual(ReferenceEntry.objects.count(), 7)

    def test_publish_conflict_preserves_local(self):
        sync.replace_local(sync.validate_records(fixture()))
        with patch.object(sync, "_request", return_value=(200,b"", "a"*64)):
            with self.assertRaises(sync.SyncError):
                sync.publish("b"*43)
        self.assertTrue(sync.state().dirty)
        self.assertEqual(ReferenceEntry.objects.count(), 7)

    def test_unchanged_remote_updates_check_time_without_replacing_local(self):
        digest = "e" * 64
        sync.replace_local(sync.validate_records(fixture()), digest)
        before = sync.state()
        with patch.object(sync, "read_key", return_value="a" * 43), patch.object(
            sync, "_request", return_value=(304, b"", "")
        ) as request:
            self.assertFalse(sync.pull())
        self.assertEqual(request.call_args.kwargs["headers"]["If-None-Match"], '"' + digest + '"')
        after = sync.state()
        self.assertGreaterEqual(after.last_checked, before.last_checked)
        self.assertEqual(after.last_synced, before.last_synced)
        self.assertEqual(ReferenceEntry.objects.count(), 7)
