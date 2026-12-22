"""What a compare-and-swap publish reports when another writer or the operating system gets in the way."""
import ctypes
import errno
import hashlib
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import conditional_publish as publisher

NAME = 'design.json'


def sha(data):
    return hashlib.sha256(data).hexdigest()


class ConditionalPublishTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name).resolve()
        self.target = self.folder / NAME

    def publish(self, data=b'new', baseline=None, **options):
        with publisher.root_directory(self.folder, write=True) as parent:
            return publisher.publish(parent, NAME, data, baseline, write=True, temporary_prefix='.staging-', **options)

    def leftovers(self):
        return [path.name for path in self.folder.iterdir() if path != self.target]

    def race(self, function, action):
        """Run action just before the named os call that the publisher makes while it swaps the file."""
        original = getattr(os, function)

        def interrupted(*args, **options):
            if args[0] == NAME and 'dir_fd' in options | {'dir_fd': 1} and not raced:
                raced.append(True)
                action()
            return original(*args, **options)
        raced = []
        return patch.object(os, function, interrupted)

    def test_a_file_created_by_another_writer_is_kept(self):
        with self.race('link', lambda: self.target.write_bytes(b'theirs')):
            result = self.publish()
        self.assertEqual(result, {'status': 'conflict', 'before_sha256': None, 'after_sha256': sha(b'theirs'),
                                  'reason': 'Target was created by another writer during publication'})
        self.assertEqual((self.target.read_bytes(), self.leftovers()), (b'theirs', []))

    def test_a_target_removed_or_changed_before_the_swap_is_a_conflict(self):
        for action, reason, after in ((self.target.unlink, 'Target was removed during publication', None),
                                      (lambda: self.target.write_bytes(b'theirs'), 'Target changed during publication', sha(b'theirs'))):
            with self.subTest(reason=reason):
                self.target.write_bytes(b'old')
                with self.race('stat', action):
                    result = self.publish(baseline=sha(b'old'))
                self.assertEqual((result['status'], result['reason'], result['after_sha256']), ('conflict', reason, after))
                self.assertEqual(self.leftovers(), [])

    def test_a_target_replaced_by_a_link_has_no_digest(self):
        self.target.write_bytes(b'old')
        other = self.folder / 'other'
        other.write_bytes(b'other')

        def replace():
            self.target.unlink()
            self.target.symlink_to(other)
        with self.race('stat', replace):
            result = self.publish(baseline=sha(b'old'))
        self.assertEqual((result['status'], result['after_sha256']), ('conflict', None))
        self.assertEqual(other.read_bytes(), b'other')

    def test_a_failed_swap_leaves_the_target_and_no_staging_folder(self):
        self.target.write_bytes(b'old')

        def gone(source, destination, name):
            self.target.unlink()
            raise FileNotFoundError(errno.ENOENT, 'gone')
        with patch.object(publisher, 'exchange_files', gone):
            result = self.publish(baseline=sha(b'old'))
        self.assertEqual((result['reason'], self.leftovers()), ('Target was removed during publication', []))
        self.target.write_bytes(b'old')
        with patch.object(publisher, 'exchange_files', side_effect=OSError(errno.ENOTSUP, 'unsupported volume')):
            with self.assertRaisesRegex(OSError, 'unsupported volume'):
                self.publish(baseline=sha(b'old'))
        self.assertEqual((self.target.read_bytes(), self.leftovers()), (b'old', []))

    def test_an_unverifiable_swap_keeps_the_displaced_bytes_and_names_their_place(self):
        exchange = publisher.exchange_files

        def swapped_then_failed(source, destination, name):
            exchange(source, destination, name)
            raise OSError(errno.EIO, 'late error')

        def staged_file_lost(source, destination, name):
            os.unlink(name, dir_fd=source)
            raise OSError(errno.EIO, 'late error')

        def displaced_is_a_folder(source, destination, name):
            exchange(source, destination, name)
            os.unlink(name, dir_fd=source)
            os.mkdir(name, dir_fd=source)
        for fake, kept in ((swapped_then_failed, b'old'), (staged_file_lost, None), (displaced_is_a_folder, None)):
            with self.subTest(fake=fake.__name__):
                self.target.write_bytes(b'old')
                with patch.object(publisher, 'exchange_files', fake), self.assertRaises(publisher.PublishConflict) as caught:
                    self.publish(baseline=sha(b'old'))
                recovery = self.folder / caught.exception.recovery_path
                self.assertIn(caught.exception.recovery_path, str(caught.exception))
                self.assertTrue(recovery.parent.is_dir())
                if kept:
                    self.assertEqual(recovery.read_bytes(), kept)

    def test_a_target_changed_right_after_the_swap_is_reported(self):
        self.target.write_bytes(b'old')
        remove = os.rmdir

        def late_writer(*args, **options):
            remove(*args, **options)
            self.target.write_bytes(b'theirs')
        with patch.object(os, 'rmdir', late_writer):
            result = self.publish(baseline=sha(b'old'))
        self.assertEqual((result['status'], result['reason'], result['after_sha256']),
                         ('conflict', 'Target changed after publication', sha(b'theirs')))

    def test_reads_refuse_shared_control_files_and_files_that_grow(self):
        self.target.write_bytes(b'old')
        self.target.chmod(0o644)
        with publisher.root_directory(self.folder) as parent:
            with self.assertRaisesRegex(ValueError, 'owner-only control file'):
                publisher.read_file(parent, NAME, private=True)
            self.target.chmod(0o600)
            self.assertEqual(publisher.read_file(parent, NAME, private=True)[0], b'old')
            fstat, seen = os.fstat, []

            def growing(descriptor):
                info = fstat(descriptor)
                if not seen:
                    seen.append(True)
                    with self.target.open('ab') as stream:
                        stream.write(b' and more')
                return info
            with patch.object(os, 'fstat', growing), self.assertRaisesRegex(ValueError, 'File changed while reading'):
                publisher.read_file(parent, NAME, 3)

    def test_root_must_be_explicit_and_lockable(self):
        with self.assertRaisesRegex(ValueError, 'without traversal'):
            with publisher.root_directory(self.folder / '..' / self.folder.name):
                pass
        with patch.dict(sys.modules, {'fcntl': None}), self.assertRaisesRegex(OSError, 'POSIX file locking') as caught:
            with publisher.root_directory(self.folder):
                pass
        self.assertEqual(caught.exception.errno, errno.ENOTSUP)

    def test_exchange_needs_an_operating_system_call(self):
        for platform, library, call in (('linux', {}, None), ('plan9', {}, None),
                                        ('linux', {'renameat2': lambda *args: 0}, 'renameat2')):
            with self.subTest(platform=platform, call=call), patch.object(sys, 'platform', platform), \
                    patch.object(ctypes, 'CDLL', return_value=type('Library', (), {})()) as loaded:
                for name, function in library.items():
                    setattr(loaded.return_value, name, function)
                if call:
                    self.assertIsNone(publisher.exchange_files(3, 4, NAME))
                    self.assertEqual(library[call].restype, ctypes.c_int)
                else:
                    with self.assertRaisesRegex(OSError, 'Atomic file exchange is unavailable'):
                        publisher.exchange_files(3, 4, NAME)

    def test_exchange_reports_the_system_error(self):
        with publisher.root_directory(self.folder) as parent, self.assertRaises(FileNotFoundError):
            publisher.exchange_files(parent, parent, 'absent')


if __name__ == '__main__':
    unittest.main()
