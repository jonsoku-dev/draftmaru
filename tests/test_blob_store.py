"""Tests for owner-only content-addressable binary blob storage."""
import hashlib
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))

import blob_store


class BlobStoreTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix='ff-blob-')
        self.root = Path(self._tmp.name).resolve()
        os.chmod(self.root, 0o700)

    def tearDown(self):
        self._tmp.cleanup()

    def test_put_get_dedup_stat_and_prune(self):
        payload_a = b'\x89PNG\r\n\x1a\n' + b'\x00\xff' * 512
        payload_b = b'<svg xmlns="http://www.w3.org/2000/svg"></svg>'

        res_a1 = blob_store.put_blob(self.root, payload_a, media_type='image/png')
        self.assertFalse(res_a1['existed'])
        self.assertEqual(res_a1['bytes'], len(payload_a))
        self.assertEqual(res_a1['media_type'], 'image/png')
        self.assertEqual(res_a1['sha256'], hashlib.sha256(payload_a).hexdigest())

        res_a2 = blob_store.put_blob(self.root, payload_a, media_type='image/png')
        self.assertTrue(res_a2['existed'])
        self.assertEqual(res_a2['sha256'], res_a1['sha256'])

        res_b = blob_store.put_blob(self.root, payload_b, media_type='image/svg+xml')
        self.assertFalse(res_b['existed'])
        self.assertTrue(blob_store.has_blob(self.root, res_a1['sha256']))
        self.assertEqual(blob_store.get_blob(self.root, res_a1['sha256']), payload_a)
        self.assertEqual(blob_store.get_blob(self.root, res_b['sha256']), payload_b)

        meta = blob_store.get_blob_meta(self.root, res_a1['sha256'])
        self.assertEqual(meta['media_type'], 'image/png')
        self.assertEqual(meta['bytes'], len(payload_a))

        stats = blob_store.stat_store(self.root)
        self.assertEqual(stats, {'blobs': 2, 'total_bytes': len(payload_a) + len(payload_b)})

        removed = blob_store.prune_blobs(self.root, {res_a1['sha256']})
        self.assertEqual(removed, 1)
        self.assertTrue(blob_store.has_blob(self.root, res_a1['sha256']))
        self.assertFalse(blob_store.has_blob(self.root, res_b['sha256']))
        self.assertEqual(blob_store.stat_store(self.root)['blobs'], 1)

    def test_tamper_detection_and_input_validation(self):
        data = b'figma-flow-binary-blob'
        stored = blob_store.put_blob(self.root, data)
        digest = stored['sha256']
        blob_path = self.root / '.control' / 'blobs' / digest[:2] / digest
        os.chmod(blob_path, 0o600)
        blob_path.write_bytes(b'tampered-binary-bytes!')

        with self.assertRaisesRegex(ValueError, 'checksum mismatch'):
            blob_store.get_blob(self.root, digest, verify=True)
        self.assertEqual(blob_store.get_blob(self.root, digest, verify=False), b'tampered-binary-bytes!')

        for bad in ('', 'abc', 'G' * 64, '../' + 'a' * 61, 'A' * 64):
            with self.assertRaises(ValueError):
                blob_store.validate_digest(bad)

        with self.assertRaises(ValueError):
            blob_store.put_blob(self.root, b'x', media_type='image/png\nX-Injected: 1')

        with patch.object(blob_store, '_blob_limits', return_value={'maxBlobBytes': 8, 'maxMediaTypeChars': 128}):
            with self.assertRaisesRegex(ValueError, 'exceeds maximum byte limit'):
                blob_store.put_blob(self.root, b'0123456789')

    def test_symlink_rejection(self):
        control_dir = self.root / '.control'
        control_dir.mkdir(mode=0o700)
        target = self.root / 'outside'
        target.mkdir(mode=0o700)
        (control_dir / 'blobs').symlink_to(target)

        with self.assertRaisesRegex(ValueError, 'symlink'):
            blob_store.put_blob(self.root, b'hello')


if __name__ == '__main__':
    unittest.main()
