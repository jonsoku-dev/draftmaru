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

    def test_invalid_data_and_unsafe_store_entries_are_refused(self):
        with self.assertRaisesRegex(ValueError, 'bytes-like'):
            blob_store.put_blob(self.root, 'text')
        digest = blob_store.put_blob(self.root, b'kept')['sha256']
        blobs = self.root / '.control' / 'blobs'
        shard, blob, meta = blobs / digest[:2], blobs / digest[:2] / digest, blobs / digest[:2] / f'{digest}.meta.json'

        for path, error in ((blob, 'blob target'), (meta, 'metadata target')):
            with self.subTest(path=path.name):
                saved = path.read_bytes()
                path.unlink()
                path.symlink_to(self.root / 'elsewhere')
                with self.assertRaisesRegex(ValueError, error):
                    blob_store.put_blob(self.root, b'kept')
                with self.assertRaisesRegex(ValueError, 'symlink'):
                    blob_store.stat_store(self.root)
                self.assertEqual(blob_store.has_blob(self.root, digest), path == meta)
                self.assertFalse((self.root / 'elsewhere').exists())
                path.unlink()
                path.write_bytes(saved)
                path.chmod(0o600)

        blob.chmod(0o644)
        with self.assertRaisesRegex(ValueError, 'owner-only'):
            blob_store.get_blob(self.root, digest)
        blob.chmod(0o600)
        with (patch.object(blob_store, '_blob_limits', return_value={'maxBlobBytes': 3, 'maxMediaTypeChars': 128}), self.assertRaisesRegex(ValueError, 'maximum byte limit')):
            blob_store.get_blob(self.root, digest)
        shard.chmod(0o755)
        with self.assertRaisesRegex(ValueError, 'owner-only'):
            blob_store.get_blob(self.root, digest)
        self.assertTrue(blob_store.put_blob(self.root, b'kept')['existed'])
        self.assertEqual(shard.stat().st_mode & 0o777, 0o700)

        blob.unlink()
        blob.mkdir()
        with self.assertRaisesRegex(ValueError, 'regular file'):
            blob_store.get_blob(self.root, digest)

    def test_a_file_in_place_of_a_store_folder_is_refused(self):
        control = self.root / '.control'
        control.mkdir(mode=0o700)
        (control / 'blobs').write_text('')
        for call in (lambda: blob_store.put_blob(self.root, b'x'), lambda: blob_store.stat_store(self.root)):
            with self.assertRaisesRegex(ValueError, 'Expected directory'):
                call()
        (control / 'blobs').unlink()
        control.chmod(0o500)
        with self.assertRaises(PermissionError):
            blob_store.put_blob(self.root, b'x')
        control.chmod(0o700)

    def test_missing_blobs_and_damaged_metadata_read_as_absent(self):
        digest = hashlib.sha256(b'kept').hexdigest()

        def assert_absent():
            self.assertFalse(blob_store.has_blob(self.root, digest))
            self.assertIsNone(blob_store.get_blob_meta(self.root, digest))
            with self.assertRaisesRegex(FileNotFoundError, digest):
                blob_store.get_blob(self.root, digest)
        assert_absent()
        self.assertEqual(blob_store.stat_store(self.root), {'blobs': 0, 'total_bytes': 0})
        blobs = blob_store.blobs_dir(self.root)
        (blobs / 'notes').mkdir()
        assert_absent()
        (blobs / digest[:2]).mkdir(mode=0o700)
        assert_absent()
        self.assertEqual(blob_store.stat_store(self.root), {'blobs': 0, 'total_bytes': 0})

        blob_store.put_blob(self.root, b'kept', media_type='text/plain')
        meta = blobs / digest[:2] / f'{digest}.meta.json'
        for damaged in ('{', '{"sha256":"' + digest + '","bytes":true,"media_type":"text/plain"}'):
            meta.write_text(damaged)
            self.assertIsNone(blob_store.get_blob_meta(self.root, digest))
            self.assertEqual(blob_store.put_blob(self.root, b'kept', media_type='text/css'), {'sha256': digest, 'bytes': 4, 'media_type': 'text/css', 'existed': True})
            self.assertEqual(blob_store.get_blob_meta(self.root, digest)['media_type'], 'text/css')

    def test_storing_again_repairs_a_damaged_blob(self):
        digest = blob_store.put_blob(self.root, b'kept')['sha256']
        (self.root / '.control' / 'blobs' / digest[:2] / digest).write_bytes(b'broken')
        self.assertFalse(blob_store.put_blob(self.root, b'kept')['existed'])
        self.assertEqual(blob_store.get_blob(self.root, digest), b'kept')


if __name__ == '__main__':
    unittest.main()
