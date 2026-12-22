"""Seeded invariant checks for durable local state and safe file publication.

Covers `private_io`, `change_journal`, `figma_sync_session`, `workspace_registry`,
`snapshot_provenance` and `asset_exchange_io`, through public entry points only.

Each test states one invariant (its ID opens the docstring) and checks it on generated
inputs or histories against a small reference model written in this file. Where a check
could pass for the wrong reason it also runs a negative control: a deliberately wrong
writer, model or input that the same check must reject.

Tests named `test_counterexample_*` assert an invariant that is FALSE today. They are
expected failures and become unexpected successes once the code is fixed.

A failing case prints its seed; every generator is `random.Random(seed)`.
"""
import base64
import contextlib
import copy
from datetime import datetime
import functools
import hashlib
import io
import json
import os
from pathlib import Path
import random
import re
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import threading
import types
import unicodedata
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET
import zipfile
import zlib

ROOT = Path(__file__).resolve().parents[1]
for _directory in (ROOT / 'tools', ROOT / 'tests'):
    if str(_directory) not in sys.path:
        sys.path.insert(0, str(_directory))

import change_journal
import private_io
import schema_ids
import snapshot_provenance as provenance
import workspace_registry

POSIX = os.name == 'posix'
if POSIX:
    import asset_exchange_io as asset_io
    from design_system import compile_design
    from figma_sync_session import SyncSession
    from test_sync_figma_tokens import fixture_export

CASES = 200


def sha(data):
    return hashlib.sha256(data).hexdigest()


def tree(root, skip=()):
    """Every entry below root: relative name -> kind, permission bits and bytes (or link target)."""
    skip_set = set(skip)
    found = {}

    def walk(folder, prefix):
        with os.scandir(folder) as entries:
            for entry in entries:
                name = f'{prefix}{entry.name}'
                if name in skip_set:
                    continue
                info = entry.stat(follow_symlinks=False)
                mode = info.st_mode
                if stat.S_ISLNK(mode):
                    found[name] = ('link', os.readlink(entry.path))
                elif stat.S_ISDIR(mode):
                    found[name] = ('dir', stat.S_IMODE(mode))
                    walk(entry.path, name + '/')
                elif stat.S_ISREG(mode):
                    with open(entry.path, 'rb') as stream:
                        found[name] = ('file', stat.S_IMODE(mode), stream.read())
                else:
                    found[name] = ('special', stat.S_IFMT(mode))

    if os.path.isdir(root):
        walk(os.fspath(root), '')
    return found


def bits(path):
    return stat.S_IMODE(os.lstat(path).st_mode)


@contextlib.contextmanager
def umask(value):
    previous = os.umask(value)
    try:
        yield
    finally:
        os.umask(previous)


# --------------------------------------------------------------------------------------
# private_io
# --------------------------------------------------------------------------------------

LIMITED_WRITER = r'''
import errno, json, os, resource, sys
sys.path.insert(0, sys.argv[1])
import private_io
resource.setrlimit(resource.RLIMIT_FSIZE, (1024, resource.getrlimit(resource.RLIMIT_FSIZE)[1]))
outcome = {}
for kind in ('path', 'dir_fd', 'exclusive'):
    folder = os.path.join(sys.argv[2], kind)
    try:
        if kind == 'path':
            private_io.atomic_write(os.path.join(folder, 'state.bin'), b'x' * 65536)
        else:
            fd = os.open(folder, os.O_RDONLY)
            try:
                private_io.atomic_write_dir_fd(fd, 'state.bin', b'x' * 65536, exclusive=kind == 'exclusive')
            finally:
                os.close(fd)
        outcome[kind] = 'written'
    except OSError as error:
        outcome[kind] = errno.errorcode.get(error.errno, str(error.errno))
print(json.dumps(outcome))
'''

COUNTER_WORKER = r'''
import json, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import private_io
counter = Path(sys.argv[2])
for _ in range(int(sys.argv[3])):
    with private_io.locked_update(counter):
        private_io.atomic_write_json(counter, {'n': json.loads(counter.read_bytes())['n'] + 1})
'''


@functools.lru_cache(maxsize=None)
def writes_refused_by_the_kernel():
    """Each writer runs in a child whose file-size limit (1 KiB) makes the kernel refuse a 64 KiB payload.

    Returns, per writer, the OS error name and the directory before and after; None where limits are unavailable.
    """
    try:
        import resource  # noqa: F401
    except ImportError:
        return None
    kinds = ('path', 'dir_fd', 'exclusive')
    with tempfile.TemporaryDirectory() as temporary:
        base = Path(temporary).resolve()
        for kind in kinds:
            (base / kind).mkdir()
            if kind != 'exclusive':
                (base / kind / 'state.bin').write_bytes(b'previous')
                os.chmod(base / kind / 'state.bin', 0o644)
        before = {kind: tree(base / kind) for kind in kinds}
        done = subprocess.run([sys.executable, '-B', '-c', LIMITED_WRITER, str(ROOT / 'tools'), str(base)],
                              capture_output=True, text=True, timeout=60)
        if done.returncode != 0:
            raise RuntimeError(done.stderr)
        outcome = json.loads(done.stdout)
        return {kind: {'error': outcome[kind], 'before': before[kind], 'after': tree(base / kind)} for kind in kinds}


def json_document(rng, depth=0):
    """A JSON value with awkward but legal content: astral and lone-surrogate text, big ints, tiny floats."""
    kinds = ['int', 'float', 'text', 'bool', 'null'] + (['list', 'dict'] * 2 if depth < 3 else [])
    kind = rng.choice(kinds) if depth else 'dict'
    if kind == 'int':
        return rng.choice([0, -1, rng.randint(-2 ** 70, 2 ** 70)])
    if kind == 'float':
        return rng.choice([0.5, -0.0, 1e308, 5e-324, rng.uniform(-1e6, 1e6)])
    if kind == 'text':
        return json_text(rng)
    if kind == 'bool':
        return rng.random() < 0.5
    if kind == 'null':
        return None
    if kind == 'list':
        return [json_document(rng, depth + 1) for _ in range(rng.randint(0, 4))]
    return {json_text(rng): json_document(rng, depth + 1) for _ in range(rng.randint(0, 4))}


def json_text(rng):
    pieces = ['a', 'Z', ' ', '"', '\\', '/', '\n', '\x00', '\x7f', 'é', '한글', '日本', '\U0001f600', '\ud800', '\u2028', '']
    return ''.join(rng.choice(pieces) for _ in range(rng.randint(0, 5)))


def same_json(left, right):
    """Equality that also holds bool/int/float apart and keeps object key order."""
    if type(left) is not type(right):
        return False
    if isinstance(left, dict):
        return list(left) == list(right) and all(same_json(left[key], right[key]) for key in left)
    if isinstance(left, list):
        return len(left) == len(right) and all(same_json(a, b) for a, b in zip(left, right))
    if isinstance(left, float):
        return left == right and str(left) == str(right)
    return left == right


@unittest.skipUnless(POSIX, 'owner-only modes, umask and flock are POSIX behaviour')
class PrivateIoInvariants(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.dir = Path(temporary.name).resolve()

    @staticmethod
    def publication_faults(folder, target, payload, mode, old):
        """What an observer could hold against one finished write of `payload` to `target`."""
        faults = []
        expected = {target.name} | ({'witness'} if old is not None else set())
        present = {unicodedata.normalize('NFC', name) for name in os.listdir(folder)}
        if present != expected:
            faults.append(f'unexpected entries {sorted(present ^ expected)}')
        if target.read_bytes() != payload:
            faults.append('published bytes differ')
        if bits(target) != mode:
            faults.append(f'mode {bits(target):o} instead of {mode:o}')
        if old is not None and (folder / 'witness').read_bytes() != old:
            faults.append('the previous file was rewritten in place')
        return faults

    def test_atomic_writes_publish_exact_bytes_and_mode_under_any_umask_and_predecessor(self):
        """D1: after any atomic writer returns, the target holds exactly the payload, its mode is exactly the
        requested one (0600 by default) whatever the process umask and whatever looser file was there before,
        nothing else was created beside it, and the predecessor's inode was replaced, never rewritten in place
        (a hard link to the old file still reads the old bytes)."""
        names = ['state.json', 'a b.bin', 'ünï 한.dat', '.hidden', 'x' * 200]
        for seed in range(CASES):
            rng = random.Random(seed)
            with self.subTest(seed=seed):
                folder = self.dir / f'd1-{seed}'
                folder.mkdir()
                target = folder / rng.choice(names)
                old = rng.randbytes(rng.randint(0, 64)) if rng.random() < 0.6 else None
                if old is not None:
                    target.write_bytes(old)
                    os.chmod(target, rng.choice([0o666, 0o644, 0o755, 0o600, 0o400]))
                    os.link(target, folder / 'witness')
                payload = rng.randbytes(rng.choice([0, 1, 17, 4096, 70000]))
                writer = rng.choice(['path', 'path', 'mode', 'dir_fd'] + (['exclusive'] if old is None else []))
                mode = rng.choice([0o600, 0o640, 0o644, 0o400]) if writer == 'mode' else 0o600
                with umask(rng.choice([0, 0o002, 0o022, 0o027, 0o077])):
                    if writer == 'path':
                        private_io.atomic_write(target, payload)
                    elif writer == 'mode':
                        private_io.atomic_write(target, payload, mode=mode)
                    else:
                        descriptor = os.open(folder, os.O_RDONLY)
                        try:
                            private_io.atomic_write_dir_fd(descriptor, target.name, payload, exclusive=writer == 'exclusive')
                        finally:
                            os.close(descriptor)
                self.assertEqual(self.publication_faults(folder, target, payload, mode, old), [])

    def test_the_publication_check_rejects_a_plain_in_place_writer(self):
        """D1 negative control: an ordinary `open(..., 'wb')` under umask 0 is caught on mode (new file) and on
        rewriting the predecessor in place (existing file)."""
        for old in (None, b'previous'):
            with self.subTest(predecessor=old is not None):
                folder = self.dir / ('fresh' if old is None else 'existing')
                folder.mkdir()
                target = folder / 'state.json'
                if old is not None:
                    target.write_bytes(old)
                    os.chmod(target, 0o600)
                    os.link(target, folder / 'witness')
                with umask(0), open(target, 'wb') as stream:
                    stream.write(b'payload')
                self.assertNotEqual(self.publication_faults(folder, target, b'payload', 0o600, old), [])

    def test_failed_writes_leave_the_directory_exactly_as_it_was(self):
        """D2: when a write cannot complete, the target keeps its previous bytes and mode and no temporary
        sibling stays behind: for a payload that is not bytes, a target that is a non-empty directory, a symlink
        or dangling symlink target (refused, the link's destination untouched or still absent), a document JSON
        cannot express, and an exclusive create onto an existing name."""
        folder = self.dir / 'folder'
        (folder / 'occupied').mkdir(parents=True)
        (folder / 'occupied' / 'child').write_bytes(b'child')
        (folder / 'state.json').write_bytes(b'previous')
        os.chmod(folder / 'state.json', 0o640)
        (folder / 'link').symlink_to(folder / 'state.json')
        (folder / 'dangling').symlink_to(folder / 'missing')
        descriptor = os.open(folder, os.O_RDONLY)
        self.addCleanup(os.close, descriptor)
        attempts = {
            'text payload': (TypeError, lambda: private_io.atomic_write(folder / 'state.json', 'text')),
            'directory target': (OSError, lambda: private_io.atomic_write(folder / 'occupied', b'new')),
            'symlink target': (ValueError, lambda: private_io.atomic_write(folder / 'link', b'new')),
            'dangling symlink target': (ValueError, lambda: private_io.atomic_write(folder / 'dangling', b'new')),
            'symlink json target': (ValueError, lambda: private_io.atomic_write_json(folder / 'link', {})),
            'non-finite json': (ValueError, lambda: private_io.atomic_write_json(folder / 'state.json', {'a': [float('inf')]})),
            'unserialisable json': (TypeError, lambda: private_io.atomic_write_json(folder / 'state.json', {'a': object()})),
            'text payload by descriptor': (TypeError, lambda: private_io.atomic_write_dir_fd(descriptor, 'state.json', 'text')),
            'exclusive onto a file': (
                FileExistsError, lambda: private_io.atomic_write_dir_fd(descriptor, 'state.json', b'new', exclusive=True)),
            'exclusive onto a dangling link': (
                FileExistsError, lambda: private_io.atomic_write_dir_fd(descriptor, 'dangling', b'new', exclusive=True)),
        }
        before = tree(folder)
        for label, (error, attempt) in attempts.items():
            with self.subTest(attempt=label):
                with self.assertRaises(error):
                    attempt()
                self.assertEqual(tree(folder), before)

    def test_writes_the_kernel_refuses_midway_leave_the_directory_exactly_as_it_was(self):
        """D2 (continued): the same holds when the failure comes from the kernel in the middle of the write. In a
        child process whose file-size limit is 1 KiB, a 64 KiB payload is refused (EFBIG, as a full disk answers
        ENOSPC) by `atomic_write` and by `atomic_write_dir_fd`; the previous file keeps its bytes and mode and no
        temporary sibling stays behind. (The exclusive variant does not hold this: see D3.)"""
        refused = writes_refused_by_the_kernel()
        if refused is None or 'written' in (refused['path']['error'], refused['dir_fd']['error']):
            self.skipTest('this platform does not enforce a file-size limit')
        for kind in ('path', 'dir_fd'):
            with self.subTest(writer=kind):
                self.assertEqual(refused[kind]['before'], {'state.bin': ('file', 0o644, b'previous')})
                self.assertEqual(refused[kind]['after'], refused[kind]['before'])

    def test_counterexample_refused_exclusive_write_leaves_a_truncated_file_under_the_final_name(self):
        """D3 (counterexample): a write that fails publishes nothing.

        Input: `atomic_write_dir_fd(fd, 'state.bin', 64 KiB, exclusive=True)` in a process whose file-size limit
        is 1 KiB (the kernel answers EFBIG, exactly as a full disk answers ENOSPC).
        Expected: the directory is still empty. Observed: `state.bin` exists holding the first 1024 bytes.
        With `exclusive=False` the same failure leaves nothing (D2). Passing a non-bytes payload reproduces it
        without a limit and leaves a 0-byte file.
        Why it matters: `write_new` in tools/metrics/feedback.py and `write_json(..., exclusive=True)` in
        tools/promote_idea.py publish this way; after one failed write the name is taken by a partial file, a
        reader sees truncated JSON, and every retry is refused as "already exists". Needs a write failure (full
        disk, quota, I/O error) or a process killed mid-write; not reachable while writes succeed.
        """
        refused = writes_refused_by_the_kernel()
        if refused is None or refused['exclusive']['error'] == 'written':
            self.skipTest('this platform does not enforce a file-size limit')
        self.assertEqual(refused['exclusive']['after'], refused['exclusive']['before'])

    def test_json_documents_read_back_equal_and_non_finite_numbers_change_nothing(self):
        """D4: for any JSON document with string keys (including lone surrogates, astral characters, control
        characters, 70-bit integers and subnormal floats) the file written by `atomic_write_json` parses back to
        an equal document with the same key order; a NaN or infinity anywhere inside is refused with ValueError
        and leaves the previous file byte-identical."""
        for seed in range(CASES):
            rng = random.Random(seed)
            with self.subTest(seed=seed):
                path = self.dir / f'd4-{seed}.json'
                document = json_document(rng)
                private_io.atomic_write_json(path, document)
                written = path.read_bytes()
                self.assertTrue(same_json(json.loads(written), document))
                poisoned = {'kept': document, 'bad': [[rng.choice([float('nan'), float('inf'), float('-inf')])]]}
                with self.assertRaises(ValueError):
                    private_io.atomic_write_json(path, poisoned)
                self.assertEqual(path.read_bytes(), written)

    def test_the_round_trip_check_notices_keys_that_are_not_strings(self):
        """D4 negative control: `{1: 'a', '1': 'b'}` cannot come back equal (today it is written with the key "1"
        twice and reads back as one entry), so the comparison must not call it a round trip. Either refusing the
        document or returning something different satisfies this control; silently losing an entry is why callers
        must only pass string keys."""
        path = self.dir / 'keys.json'
        document = {1: 'a', '1': 'b'}
        try:
            private_io.atomic_write_json(path, document)
        except (TypeError, ValueError):
            return
        self.assertFalse(same_json(json.loads(path.read_bytes()), document))

    def test_locked_update_never_loses_an_increment_across_threads_and_processes(self):
        """D5: read-modify-write sections under `locked_update` are mutually exclusive between threads and
        between processes: 6 threads x 25 plus 3 processes x 40 increments of one counter file end at exactly
        270. The lock file is one inode for the whole run (never replaced), stays 0600, and the directory holds
        nothing but the counter and its lock."""
        counter = self.dir / 'shared' / 'counter.json'
        with private_io.locked_update(counter):
            private_io.atomic_write_json(counter, {'n': 0})
        lock = counter.with_name('counter.json.lock')
        inode = lock.stat().st_ino

        def bump(times):
            for _ in range(times):
                with private_io.locked_update(counter):
                    private_io.atomic_write_json(counter, {'n': json.loads(counter.read_bytes())['n'] + 1})

        workers = [subprocess.Popen([sys.executable, '-B', '-c', COUNTER_WORKER, str(ROOT / 'tools'), str(counter), '40'])
                   for _ in range(3)]
        threads = [threading.Thread(target=bump, args=(25,)) for _ in range(6)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        for worker in workers:
            self.assertEqual(worker.wait(timeout=60), 0)
        self.assertEqual(json.loads(counter.read_bytes()), {'n': 6 * 25 + 3 * 40})
        self.assertEqual((lock.stat().st_ino, bits(lock), bits(counter)), (inode, 0o600, 0o600))
        self.assertEqual(sorted(os.listdir(counter.parent)), ['counter.json', 'counter.json.lock'])

    def test_the_counter_check_notices_an_unlocked_update(self):
        """D5 negative control: the same read-modify-write without the lock, with both readers forced to read
        before either writes, ends at 1 instead of 2."""
        counter = self.dir / 'counter.json'
        private_io.atomic_write_json(counter, {'n': 0})
        both_read = threading.Barrier(2, timeout=30)

        def bump():
            value = json.loads(counter.read_bytes())['n']
            both_read.wait()
            private_io.atomic_write_json(counter, {'n': value + 1})

        threads = [threading.Thread(target=bump) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertNotEqual(json.loads(counter.read_bytes()), {'n': 2})

    def test_a_new_parent_is_owner_only_and_an_existing_one_keeps_its_bits(self):
        """D6: after `atomic_write_json` (or `atomic_write(create_parent=True)`) the file's immediate parent has
        no group or world bits when the call created it, also three levels at once; a directory that already
        existed can be the user's own and keeps its bits, unless `ensure_private_parent` is asked to tighten it;
        `locked_update` creates a missing parent owner-only and its lock file is exactly 0600; no call ever loosens a directory. Checked under umask 0, 002, 022 and 077.

        Not asserted because it is false: ancestors created above the immediate parent get the plain umask
        default (0777 under umask 0), and `locked_update` leaves a loose pre-existing parent as it found it.
        """
        for seed in range(CASES):
            rng = random.Random(seed)
            with self.subTest(seed=seed):
                base = self.dir / f'd6-{seed}'
                base.mkdir()
                parent = base / rng.choice(['one', 'one/two/three'])
                existing = rng.choice([None, 0o755, 0o777, 0o750, 0o700])
                if existing is not None:
                    parent.mkdir(parents=True)
                    os.chmod(parent, existing)
                writer = rng.choice(['json', 'bytes', 'lock', 'lock+json', 'private'])
                target = parent / 'state.json'
                with umask(rng.choice([0, 0o002, 0o022, 0o077])):
                    if writer == 'json':
                        private_io.atomic_write_json(target, {'seed': seed})
                    elif writer == 'private':
                        private_io.ensure_private_parent(target)
                        private_io.atomic_write_json(target, {'seed': seed})
                    elif writer == 'bytes':
                        private_io.atomic_write(target, b'x', create_parent=True)
                    else:
                        with private_io.locked_update(target):
                            if writer == 'lock+json':
                                private_io.atomic_write_json(target, {'seed': seed})
                self.assertEqual(bits(parent), 0o700 if existing is None or writer == 'private' else existing)
                if 'lock' in writer:
                    self.assertEqual(bits(parent / 'state.json.lock'), 0o600)
                if writer != 'lock':
                    self.assertEqual(bits(target), 0o600)


# --------------------------------------------------------------------------------------
# change_journal
# --------------------------------------------------------------------------------------

PROPERTIES = ['fills', 'height', 'name', 'opacity', 'visible', 'width', 'x', 'y']
# The journal's declared bounds; the fallbacks are today's values, should the constants ever be renamed.
MAX_EVENTS = getattr(change_journal, 'MAX_EVENTS', 500)
MAX_STREAMS = getattr(change_journal, 'MAX_STREAMS', 32)
MAX_SOURCES = getattr(change_journal, 'MAX_SOURCES', 16)


def native_event(seq, salt):
    """The event a plugin session numbers `seq`; a replay of the same number carries the same content."""
    pick = random.Random(f'{salt}:{seq}')
    kind = pick.choice(['CREATE', 'DELETE', 'PROPERTY_CHANGE'])
    return {'seq': seq, 'node_id': f'{pick.randint(1, 99)}:{pick.randint(1, 999)}', 'type': kind,
            'properties': pick.sample(PROPERTIES, pick.randint(0, 3)) if kind == 'PROPERTY_CHANGE' else [],
            'origin': pick.choice(['unknown', 'figma-flow-plugin'])}


def journal_scope(stream, source):
    return {'file_key': stream[0], 'page_id': stream[1], 'generation': source[0], 'session_id': source[1]}


class ReferenceJournal:
    """The journal as plain lists: per page stream an append-only log of rows numbered 1, 2, 3, ...

    A row is one accepted change or one gap marker. Each plugin session (source) is acknowledged up to one
    sequence number of its own; events at or below it are replays and add nothing. Only the newest `limit`
    rows are kept. The keyword switches build deliberately wrong models for the negative control.
    """

    def __init__(self, *, limit=MAX_EVENTS, skip_replays=True, number_gaps=True):
        self.streams, self.limit, self.skip_replays, self.number_gaps = {}, limit, skip_replays, number_gaps

    def ingest(self, batch, reconnected=False):
        """The expected receipt, new rows and whether anything was stored; None when the batch must be refused."""
        scope, cursor = batch['scope'], batch['cursor']
        key, source_key = (scope['file_key'], scope['page_id']), (scope['generation'], scope['session_id'])
        stream = copy.deepcopy(self.streams.get(key, {'seq': 0, 'rows': [], 'sources': {}, 'last': None}))
        rows = []

        def gap_row(reason, **span):
            if self.number_gaps:
                stream['seq'] += 1
                rows.append({'seq': stream['seq'], 'gap': {**span, 'reason': reason}})

        created = source_key not in stream['sources']
        rollover = created and bool(stream['sources'])
        if created:
            if rollover:
                gap_row('session_rollover')
            stream['sources'][source_key] = {'epoch': cursor['epoch'], 'seq': 0, 'status': None}
        elif reconnected:
            gap_row('connection_restarted')
        source = stream['sources'][source_key]
        if source['epoch'] != cursor['epoch']:
            gap_row('cursor_epoch_changed')
            source.update(epoch=cursor['epoch'], seq=0)
        if batch['status'] == 'unavailable' and source['status'] != 'unavailable':
            gap_row('listener_unavailable')
        status_changed = source['status'] != batch['status']
        source['status'] = batch['status']
        gap = batch['gap']
        if gap and gap['to'] > source['seq']:
            gap_row('native_overflow', **gap)
            source['seq'] = gap['to']
        for event in batch['events']:
            if event['seq'] <= source['seq']:
                if self.skip_replays:
                    continue
            elif event['seq'] != source['seq'] + 1:
                return None
            stream['seq'] += 1
            rows.append({'seq': stream['seq'], 'event': {'scope': scope, **event}})
            source['seq'] = max(source['seq'], event['seq'])
        if batch['status'] == 'available' and cursor['seq'] > source['seq']:
            return None
        stored = created or bool(rows) or status_changed
        if stored:
            stream['rows'] = (stream['rows'] + rows)[-self.limit:]
            stream['last'] = source_key
            self.streams[key] = stream
        receipt = {'scope': scope, 'status': batch['status'], 'accepted_cursor': {'epoch': source['epoch'], 'seq': source['seq']},
                   'gap': gap, 'session_rollover': rollover}
        if batch['status'] == 'unavailable':
            receipt['reason'] = 'page-listener-unavailable'
        return types.SimpleNamespace(receipt=receipt, stored=stored,
                                     rows=[('gap' if 'gap' in row else 'change', row['seq']) for row in rows])

    def query(self, key, cursor_seq=None, *, same_epoch=True, active=None):
        """What a consumer must be told for a cursor at `cursor_seq`; 'ahead' when the cursor must be refused."""
        stream = self.streams.get(key)
        if stream is None:
            gap = None if cursor_seq is None else {'from': cursor_seq + 1, 'to': cursor_seq + 1, 'reason': 'journal_expired'}
            return {'high': None, 'events': [], 'gap': gap, 'session_rollover': False, 'status': 'unavailable',
                    'reason': 'no-native-feed' if cursor_seq is None else 'journal_expired', 'source_cursor': None}
        high, source = stream['seq'], stream['sources'][active or stream['last']]
        answer = {'high': high, 'events': [], 'gap': None, 'session_rollover': False, 'status': source['status'],
                  'reason': 'page-listener-unavailable' if source['status'] == 'unavailable' else None,
                  'source_cursor': {'epoch': source['epoch'], 'seq': source['seq']}}
        if cursor_seq is None:
            return answer
        if same_epoch and cursor_seq > high:
            return 'ahead'
        rows = [row for row in stream['rows'] if row['seq'] > cursor_seq]
        if not same_epoch or len(rows) != high - cursor_seq:
            return {**answer, 'gap': {'from': cursor_seq + 1 if same_epoch else 1, 'to': max(1, high), 'reason': 'cursor_expired'}}
        gaps = [row['gap'] for row in rows if 'gap' in row]
        return {**answer, 'events': [row['event'] for row in rows if 'event' in row], 'gap': gaps[-1] if gaps else None,
                'session_rollover': any(gap['reason'] == 'session_rollover' for gap in gaps)}


def journal_history(case, seed, path, model):
    """Drive one seeded history through the real journal and `model`, comparing every observable answer."""
    rng = random.Random(seed)
    streams = [('FILE-A', '0:1'), ('FILE-A', '7:2'), ('FILE-B', '0:1')][:rng.randint(1, 3)]
    beliefs, epochs, tails = {}, {}, {}

    def fresh_epoch():
        return '%032x' % rng.getrandbits(128)

    def stored():
        """Identity of the journal file: a rewrite changes the inode even when the bytes stay the same."""
        if not path.exists():
            return None
        info = path.stat()
        return path.read_bytes(), info.st_ino, info.st_mtime_ns

    def ingest(stream, kind, count):
        known = [key for key in beliefs if key[0] == stream]
        if not known or (len(known) < 3 and rng.random() < 0.15):
            key = (stream, ('%064x' % rng.getrandbits(256), f'session-{len(beliefs)}'))
            beliefs[key] = {'epoch': fresh_epoch(), 'seq': 0}
        else:
            key = rng.choice(known)
        belief, scope = beliefs[key], journal_scope(*key)
        epoch, done = belief['epoch'], belief['seq']
        first, last, gap, status, reconnected, cursor_seq = done + 1, done + count, None, 'available', False, None
        if kind == 'overlap':
            first = max(1, done - rng.randint(0, 3))
        elif kind == 'replay':
            first, last = max(1, done - rng.randint(0, 3)), done
        elif kind == 'idle':
            last = done
        elif kind in ('overflow', 'overflow-only'):
            lost = rng.randint(1, 4)
            gap = {'from': done + 1, 'to': done + lost}
            first, last = done + lost + 1, done + lost + (count if kind == 'overflow' else 0)
        elif kind == 'stale-gap' and done:
            gap = {'from': rng.randint(1, done), 'to': done}
        elif kind == 'hole':
            first, last = done + 2, done + 1 + count
        elif kind == 'ahead':
            last, cursor_seq = done, done + rng.randint(1, 3)
        elif kind == 'unavailable':
            last, status = done, 'unavailable'
        elif kind == 'epoch':
            epoch, first, last, done = fresh_epoch(), 1, rng.randint(0, 4), 0
        elif kind == 'restart':
            last, reconnected = done + rng.randint(0, 3), True
        events = [native_event(seq, epoch) for seq in range(first, last + 1)]
        if cursor_seq is None:
            cursor_seq = max(done, last, gap['to'] if gap else 0)
        batch = {'scope': scope, 'cursor': {'epoch': epoch, 'seq': cursor_seq}, 'events': events, 'gap': gap, 'status': status}
        if status == 'unavailable':
            batch['reason'] = 'page-listener-unavailable'
        expected = model.ingest(copy.deepcopy(batch), reconnected)
        before, rows = stored(), []
        if expected is None:
            with case.assertRaises(ValueError):
                change_journal.ingest(path, batch, scope, reconnected=reconnected, on_accepted=rows.extend)
            case.assertEqual((stored(), rows), (before, []), 'a refused batch changed the journal')
            return
        receipt = change_journal.ingest(path, batch, scope, reconnected=reconnected, on_accepted=rows.extend)
        case.assertEqual(receipt, expected.receipt)
        case.assertEqual([(row['kind'], row['seq']) for row in rows], expected.rows)
        if not expected.stored:
            case.assertEqual(stored(), before, 'a batch that adds nothing rewrote the journal')
        beliefs[key] = {'epoch': epoch, 'seq': receipt['accepted_cursor']['seq']}
        durable = change_journal.query(path, *stream, active_scope=scope)
        case.assertEqual(durable['source_cursor'], receipt['accepted_cursor'], 'acknowledged but not stored')

    def query(stream, kind):
        high = model.streams[stream]['seq'] if stream in model.streams else 0
        epoch, cursor, same_epoch, active, target = epochs.get(stream), None, True, None, stream
        if kind == 'tail':
            cursor = tails.get(stream)
        elif kind == 'old' and epoch:
            cursor = {'epoch': epoch, 'seq': rng.randint(0, high)}
        elif kind == 'start' and epoch:
            cursor = {'epoch': epoch, 'seq': 0}
        elif kind == 'foreign':
            cursor, same_epoch = {'epoch': fresh_epoch(), 'seq': rng.randint(0, high + 3)}, False
        elif kind == 'ahead' and epoch:
            cursor = {'epoch': epoch, 'seq': high + rng.randint(1, 3)}
        elif kind == 'unknown':
            target, cursor = ('FILE-Z', '9:9'), rng.choice([None, {'epoch': fresh_epoch(), 'seq': rng.randint(0, 5)}])
        elif kind == 'source' and stream in model.streams:
            active = rng.choice(sorted(model.streams[stream]['sources']))
        expected = model.query(target, None if cursor is None else cursor['seq'], same_epoch=same_epoch, active=active)
        before = stored()
        arguments = dict(cursor=cursor, active_scope=journal_scope(target, active) if active else None)
        if expected == 'ahead':
            with case.assertRaises(ValueError):
                change_journal.query(path, *target, **arguments)
            return
        answer = change_journal.query(path, *target, **arguments)
        case.assertEqual(stored(), before, 'a query wrote to the journal')
        for field in ('events', 'session_rollover', 'status', 'reason', 'source_cursor'):
            case.assertEqual(answer[field], expected[field], field)
        case.assertEqual(answer['high_water'], answer['cursor'])
        if expected['high'] is None:
            case.assertIsNone(answer['cursor'])
        else:
            epochs.setdefault(target, answer['cursor']['epoch'])
            case.assertRegex(answer['cursor']['epoch'], r'\A[0-9a-f]{32}\Z')
            case.assertEqual(answer['cursor'], {'epoch': epochs[target], 'seq': expected['high']})
        case.assertEqual(None if answer['gap'] is None else answer['gap']['reason'],
                         None if expected['gap'] is None else expected['gap']['reason'])
        if expected['gap'] and 'from' in expected['gap']:
            case.assertEqual(answer['gap'], expected['gap'])
        if kind == 'tail':
            tails[stream] = answer['cursor']

    if rng.random() < 0.08:  # fill one stream to the row limit so the oldest rows are dropped
        for _ in range(5):
            ingest(streams[0], 'fresh', 100)
            if rng.random() < 0.4:
                query(streams[0], 'tail')
    kinds = ['fresh', 'overlap', 'replay', 'idle', 'overflow', 'overflow-only', 'stale-gap', 'hole', 'ahead',
             'unavailable', 'epoch', 'restart']
    for _ in range(rng.randint(7, 11)):
        stream = rng.choice(streams)
        if rng.random() < 0.35:
            query(stream, rng.choice(['tail', 'tail', 'tail', 'head', 'old', 'foreign', 'ahead', 'unknown', 'source']))
        else:
            ingest(stream, rng.choices(kinds, weights=[6, 2, 2, 2, 2, 1, 1, 1, 1, 1, 1, 1])[0], rng.randint(1, 5))
    for stream in streams:
        query(stream, 'tail')
        query(stream, 'start')


class ChangeJournalInvariants(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.dir = Path(temporary.name).resolve()

    def test_random_histories_match_the_reference_journal(self):
        """D7: over 200 random histories (several page streams and plugin sessions; fresh, overlapping and fully
        replayed batches; native overflow gaps; reconnects; epoch changes; listener outages; batches with a
        sequence hole or a cursor beyond their events; one history in twelve filled past the row limit) the
        journal agrees with the reference model on every receipt, every `on_accepted` row list and every query
        answer (events in append order, exactly once; the last gap; rollover flag; high-water mark; per-session
        cursor and status), for cursors at the tail, anywhere in the past, at the very start, from another
        epoch, ahead of the head and on an unknown stream. Also: a refused batch and a batch that adds nothing
        (a full replay, an idle heartbeat) leave the file untouched (same bytes, same inode, same mtime); a query
        never writes; every acknowledged cursor is readable back from disk at once; the file is 0600."""
        for seed in range(CASES):
            with self.subTest(seed=seed):
                path = self.dir / f'd7-{seed}' / 'state' / 'changes.json'
                journal_history(self, seed, path, ReferenceJournal())
                if POSIX and path.exists():
                    self.assertEqual((bits(path), bits(path.parent) & 0o077), (0o600, 0))

    def test_the_history_comparison_rejects_wrong_reference_models(self):
        """D7 negative control: a model that appends replayed events again, one that never drops old rows, and
        one that gives gap markers no sequence number are each contradicted by some history."""
        wrong = {'replays append': dict(skip_replays=False), 'no row limit': dict(limit=10 ** 9),
                 'unnumbered gaps': dict(number_gaps=False)}
        for label, switches in wrong.items():
            with self.subTest(model=label):
                caught = None
                for seed in range(CASES):
                    try:
                        journal_history(self, seed, self.dir / label / str(seed) / 'changes.json', ReferenceJournal(**switches))
                    except self.failureException:
                        caught = seed
                        break
                self.assertIsNotNone(caught, 'no history contradicted the wrong model')

    def test_the_journal_stays_within_its_declared_bounds_and_drops_oldest_first(self):
        """D8: at the real limits the journal keeps at most MAX_EVENTS rows per stream, MAX_STREAMS streams and
        MAX_SOURCES sessions per stream, always dropping the oldest. After MAX_EVENTS + 200 single-session
        changes a cursor exactly MAX_EVENTS behind the head still gets every one of the newest MAX_EVENTS events
        in order with no gap, and a cursor one row older gets no events and a `cursor_expired` gap spanning the
        missed range (never a silently shortened list); the file stops growing once the limit is reached (700
        further changes take no more room). After MAX_STREAMS + 8 pages the 8 least recently written pages
        answer "no feed" (or `journal_expired` to a cursor) and the rest still answer. After MAX_SOURCES + 4
        sessions on one page only the newest MAX_SOURCES still have a stored cursor."""
        limit, session = MAX_EVENTS, ('a' * 64, 'solo')
        path, stream = self.dir / 'rows.json', ('FILE', '0:1')
        scope, epoch = journal_scope(stream, session), 'd' * 32
        self.assertEqual((limit % 100, limit >= 200), (0, True), 'this check feeds the journal 100 changes at a time')

        def hundred_more(start):
            events = [native_event(seq, 'rows') for seq in range(start + 1, start + 101)]
            change_journal.ingest(path, {'scope': scope, 'cursor': {'epoch': epoch, 'seq': start + 100}, 'events': events,
                                         'gap': None, 'status': 'available'}, scope)
            return path.stat().st_size

        total = limit + 200
        sizes = [hundred_more(start) for start in range(0, total, 100)]
        head = change_journal.query(path, *stream)['cursor']
        self.assertEqual(head['seq'], total)
        kept = change_journal.query(path, *stream, cursor={**head, 'seq': total - limit})
        self.assertEqual([event['seq'] for event in kept['events']], list(range(total - limit + 1, total + 1)))
        self.assertIsNone(kept['gap'])
        self.assertEqual(kept['events'][0], {'scope': scope, **native_event(total - limit + 1, 'rows')})
        lost = change_journal.query(path, *stream, cursor={**head, 'seq': total - limit - 1})
        self.assertEqual((lost['events'], lost['gap']), ([], {'from': total - limit, 'to': total, 'reason': 'cursor_expired'}))
        sizes += [hundred_more(start) for start in range(total, total + 700, 100)]
        full = sizes[limit // 100 - 1]
        self.assertGreater(full, (limit // 100 - 1) * sizes[0])
        self.assertLess(max(sizes[limit // 100:]), 1.1 * full, 'the journal file keeps growing past the row limit')

        path, pages = self.dir / 'streams.json', MAX_STREAMS + 8
        for page in range(pages):
            scope = journal_scope(('FILE', f'{page}:1'), session)
            change_journal.ingest(path, {'scope': scope, 'cursor': {'epoch': epoch, 'seq': 1}, 'events': [native_event(1, page)],
                                         'gap': None, 'status': 'available'}, scope)
        answers = [change_journal.query(path, 'FILE', f'{page}:1') for page in range(pages)]
        self.assertEqual([answer['cursor'] is None for answer in answers], [True] * 8 + [False] * MAX_STREAMS)
        self.assertEqual(answers[0]['reason'], 'no-native-feed')
        expired = change_journal.query(path, 'FILE', '0:1', cursor={'epoch': epoch, 'seq': 0})
        self.assertEqual((expired['events'], expired['gap']['reason']), ([], 'journal_expired'))

        path, sessions = self.dir / 'sources.json', MAX_SOURCES + 4
        for index in range(sessions):
            scope = journal_scope(stream, ('a' * 64, f'session-{index}'))
            change_journal.ingest(path, {'scope': scope, 'cursor': {'epoch': epoch, 'seq': 1}, 'events': [native_event(1, index)],
                                         'gap': None, 'status': 'available'}, scope)
        scopes = [journal_scope(stream, ('a' * 64, f'session-{index}')) for index in range(sessions)]
        cursors = [change_journal.query(path, *stream, active_scope=scope)['source_cursor'] for scope in scopes]
        self.assertEqual([cursor is None for cursor in cursors], [True] * 4 + [False] * MAX_SOURCES)

    def test_a_truncated_journal_is_refused_whole_and_never_rewritten(self):
        """D9: for every strict prefix of a real journal file, `query` and `ingest` either raise ValueError and
        leave the bytes untouched, or (only when nothing but trailing whitespace was cut) answer exactly as for
        the complete file. A cut journal never yields a different, shorter history."""
        path, stream, session = self.dir / 'changes.json', ('FILE', '0:1'), ('a' * 64, 'solo')
        scope = journal_scope(stream, session)

        def batch(first, last):
            return {'scope': scope, 'cursor': {'epoch': 'd' * 32, 'seq': last}, 'gap': None, 'status': 'available',
                    'events': [native_event(seq, 'cut') for seq in range(first, last + 1)]}

        change_journal.ingest(path, batch(1, 2), scope)
        complete = path.read_bytes()
        cursor = {**change_journal.query(path, *stream)['cursor'], 'seq': 0}
        whole = change_journal.query(path, *stream, cursor=cursor)
        self.assertEqual(len(whole['events']), 2)
        refused = 0
        for length in range(len(complete)):
            cut = complete[:length]
            path.write_bytes(cut)
            try:
                answer = change_journal.query(path, *stream, cursor=cursor)
            except ValueError:
                refused += 1
                with self.assertRaises(ValueError):
                    change_journal.ingest(path, batch(3, 3), scope)
                self.assertEqual(path.read_bytes(), cut, f'prefix of {length} bytes was rewritten')
            else:
                self.assertEqual((complete[length:].strip(), answer), (b'', whole), f'prefix of {length} bytes')
        self.assertGreater(refused, len(complete) - 8)

    def test_counterexample_a_live_session_is_locked_out_after_its_stream_is_evicted(self):
        """D10 (counterexample): a plugin session the journal has acknowledged can always continue from the
        cursor it was acknowledged at.

        History: session S on page P0 sends one change and is acknowledged at seq 1; it then stays open and
        idle, sending a heartbeat (same epoch, cursor seq 1, no events) after every other write. MAX_STREAMS
        (32) other pages each ingest one batch.
        Expected: every heartbeat is accepted with `accepted_cursor.seq == 1`.
        Observed: the 32nd page evicts P0's stream (idle heartbeats are never stored, so a live stream looks
        least recently used) and from then on every heartbeat raises ValueError "Native change cursor exceeds
        received events"; a batch with new events raises "unreported sequence gap". Nothing is stored, so it
        repeats forever. The same happens after MAX_SOURCES (16) other sessions appeared on the same page, and
        if changes.json is removed while the session is open (both checked by hand).
        Why it matters: `figma_control._poll_once` ingests the batch inside the plugin poll, so that session's
        polls fail until the plugin is reopened. Reachable without a hostile process, but only with more than 32
        page streams written in one workspace while an older page's session with at least one acknowledged
        change is still open, which needs a second plugin window (one window forgets its own old pages first).
        """
        path, stream, source, epoch = self.dir / 'changes.json', ('FILE', '0:1'), ('a' * 64, 'live'), 'd' * 32
        scope = journal_scope(stream, source)
        heartbeat = {'scope': scope, 'cursor': {'epoch': epoch, 'seq': 1}, 'events': [], 'gap': None, 'status': 'available'}
        change_journal.ingest(path, {**heartbeat, 'events': [native_event(1, 'live')]}, scope)
        for page in range(1, MAX_STREAMS + 1):
            other = journal_scope(('FILE', f'{page}:1'), ('a' * 64, 'visitor'))
            change_journal.ingest(path, {'scope': other, 'cursor': {'epoch': 'e' * 32, 'seq': 0}, 'events': [], 'gap': None,
                                         'status': 'available'}, other)
            try:
                receipt = change_journal.ingest(path, copy.deepcopy(heartbeat), scope)
            except ValueError as error:
                self.fail(f'heartbeat refused after {page} other pages: {error}')
            self.assertEqual(receipt['accepted_cursor'], {'epoch': epoch, 'seq': 1})


# --------------------------------------------------------------------------------------
# figma_sync_session
# --------------------------------------------------------------------------------------

PAINTS = {'green': ((0, 1, 0), '#00ff00'), 'red': ((1, 0, 0), '#ff0000'), 'navy': ((0, 0, 0.5019607843137255), '#000080')}
CRASH_HOOKS = ('replace', 'rename', 'unlink', 'remove', 'rmdir', 'mkdir', 'chmod', 'link')
CRASHED, BROKEN = 17, 3


def session_fixture(root):
    """A private copy of the review-cards example, its resolved model and the native readback that matches it."""
    app = root / 'cards'
    shutil.copytree(ROOT / 'examples/review-cards', app)
    model = compile_design(json.loads((app / 'design.json').read_text(encoding='utf-8')))
    resolved = root / 'resolved.json'
    resolved.write_text(json.dumps(model), encoding='utf-8')
    return app, resolved, fixture_export(model, sha(resolved.read_bytes()))


def readback(base, colour, at=None):
    """The native snapshot in which the palette.blue variable holds `colour`, optionally time-stamped."""
    snapshot = copy.deepcopy(base)
    if colour != 'original':
        red, green, blue = PAINTS[colour][0]
        variable = next(item for item in snapshot['variables'] if item['semantic_id'] == 'palette.blue')
        variable['valuesByMode']['default'] = {'r': red, 'g': green, 'b': blue, 'a': 1}
    if at is not None:
        snapshot['exported_at'] = at
    return snapshot


def blue_in_css(app):
    return re.search(r'--palette-blue:\s*(#[0-9a-fA-F]+);', (app / 'app/tokens.css').read_text(encoding='utf-8'))[1]


def instant(value):
    """An ISO timestamp in UTC as a datetime; None stays None; anything else is malformed."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(value)
    parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if parsed.tzinfo is None or parsed.utcoffset().total_seconds() != 0:
        raise ValueError(value)
    return parsed


class ReferenceSession:
    """A sync session as four facts: the colour the project holds, the last committed snapshot and whether it
    was the baseline or an applied change, and the newest export time accepted so far."""

    def __init__(self):
        self.local, self.committed, self.kind, self.latest = 'original', None, None, None

    def sync(self, snapshot, colour):
        """The expected status; None when the readback must be refused and nothing may change."""
        if not isinstance(snapshot, dict) or colour is None:
            return None
        try:
            at = instant(snapshot.get('exported_at'))
        except ValueError:
            return None
        latest = self.latest if self.latest is not None else instant((self.committed or {}).get('exported_at'))
        if latest is not None and (at is None or at < latest):
            return None
        if self.committed is not None and snapshot == self.committed:
            return 'unchanged'
        if self.committed is None:
            if colour != self.local:
                return None
            self.committed, self.kind, self.latest = snapshot, 'baseline', at
            return 'baseline'
        if colour == self.local:
            self.latest = at
            return 'unchanged'
        self.local, self.committed, self.kind, self.latest = colour, snapshot, 'applied', at
        return 'applied'


def run_until_crash(point, action):
    """Run `action` in a forked child that dies without any cleanup just before its `point`-th directory
    mutation (rename, unlink, mkdir, rmdir, chmod, link). Returns the child's exit code."""
    pid = os.fork()
    if pid == 0:
        code = 0
        try:
            count = 0

            def hooked(original):
                def call(*args, **kwargs):
                    nonlocal count
                    count += 1
                    if count == point:
                        os._exit(CRASHED)
                    return original(*args, **kwargs)
                return call

            for name in CRASH_HOOKS:
                setattr(os, name, hooked(getattr(os, name)))
            action()
        except BaseException:
            code = BROKEN
        finally:
            os._exit(code)
    return os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1])


def observe_crash_points():
    """Kill an applying sync at each of its directory mutations in turn, then restart and send the same click.

    One observation per crash point: whether the project files were all old, all new or mixed at the moment
    of death, whether the session journal was present, and what the restarted session then did.
    """
    observations = []
    with tempfile.TemporaryDirectory() as temporary:
        root, pristine = Path(temporary).resolve() / 'work', Path(temporary).resolve() / 'pristine'
        root.mkdir()
        app, resolved, base = session_fixture(root)
        after = readback(base, 'green')
        files = ('design.json', 'app/tokens.css', 'app/components.css')

        def session():
            return SyncSession(app, resolved, 'main:page', root / 'state')

        def project():
            return {name: sha((app / name).read_bytes()) for name in files}

        def restore():
            shutil.rmtree(root)
            shutil.copytree(pristine, root, symlinks=True)

        session().sync(base)
        shutil.copytree(root, pristine, symlinks=True)
        old = project()
        session().sync(after)
        new = project()
        for point in range(1, 200):
            restore()
            code = run_until_crash(point, lambda: session().sync(after))
            if code == 0:
                break
            seen = {'point': point, 'exit': code, 'journal': (root / 'state/pending.json').exists(),
                    'project': 'old' if project() == old else 'new' if project() == new else 'mixed', 'error': None}
            try:
                seen['statuses'] = [session().sync(after)['status'], session().sync(after)['status']]
                snapshot, result = session().last_comparison()
                seen['comparison'] = [snapshot == after, result['status']]
                seen['converged'] = project() == new and not (root / 'state/pending.json').exists()
            except ValueError as error:
                seen['error'] = str(error)
            observations.append(seen)
    return observations


def print_crash_points():
    print(json.dumps(observe_crash_points()))


@functools.lru_cache(maxsize=None)
def crash_matrix():
    """The observations of `observe_crash_points`, made in a fresh single-threaded interpreter: forking the test
    process itself would copy whatever threads and locks earlier tests left behind."""
    program = ('import sys; sys.path[:0] = sys.argv[1:3]; '
               'import test_invariants_durable_state as checks; checks.print_crash_points()')
    done = subprocess.run([sys.executable, '-B', '-c', program, str(ROOT / 'tools'), str(ROOT / 'tests')],
                          capture_output=True, text=True, timeout=120)
    if done.returncode != 0:
        raise RuntimeError(done.stderr[-2000:])
    return json.loads(done.stdout.splitlines()[-1])


@unittest.skipUnless(POSIX, 'sync sessions use POSIX locks and modes')
class SyncSessionInvariants(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.dir = Path(temporary.name).resolve()

    def check_private_state(self, state):
        """The session directory is owner-only and so is everything directly inside it (which shields the rest)."""
        self.assertEqual(bits(state), 0o700)
        for entry in state.iterdir():
            self.assertEqual(bits(entry), 0o700 if entry.is_dir() else 0o600, entry.name)

    def test_random_histories_match_the_reference_session(self):
        """D11: over random histories of clicks (snapshots in four colours with missing, older, equal, newer or
        malformed export times; exact resends; junk payloads; `last_comparison`), each sent to a session object
        that is usually rebuilt from disk first, the session agrees with the reference model on every status
        and refusal, and:
        - the project's token CSS shows exactly the model's colour, and the whole project tree is a pure
          function of that colour (returning to a colour restores every file byte for byte);
        - a refused click changes nothing in the project and nothing in the session directory;
        - `unchanged` and `last_comparison` never touch the project and never add or remove session files;
        - `last_comparison` returns the last committed snapshot and its status, None before any commit;
        - no journal (pending.json) survives a returned call; the state directory and every entry directly in
          it stay owner-only (0700 directories, 0600 files).
        24 histories of 7 to 10 calls: an applying sync costs about 25 ms, so 200 would not fit the time budget.
        """
        junk = [[], 'text', None, 7, {}, {'format': 'something-else'}]
        for seed in range(24):
            rng = random.Random(seed)
            with self.subTest(seed=seed):
                root = self.dir / f'd11-{seed}'
                root.mkdir()
                app, resolved, base = session_fixture(root)
                state, model, minute = root / 'state', ReferenceSession(), 21
                css = {'original': blue_in_css(app), **{name: paint[1] for name, paint in PAINTS.items()}}
                projects, session = {'original': tree(app)}, None
                for step in range(rng.randint(7, 10)):
                    if session is None or rng.random() < 0.7:
                        session = SyncSession(app, resolved, 'main:page', state)
                    action = rng.choice(['sync'] * 5 + ['resend', 'resend', 'compare', 'compare', 'junk'])
                    if step == 0 and rng.random() < 0.8:
                        action = 'sync'
                    project_before, state_before = tree(app), tree(state, skip=('lock',))
                    if action == 'compare':
                        answer = session.last_comparison()
                        expected = None if model.committed is None else (model.committed, model.kind)
                        self.assertEqual(answer and (answer[0], answer[1]['status']), expected)
                        self.assertEqual((tree(app), tree(state, skip=('lock',))), (project_before, state_before))
                        continue
                    if action == 'junk':
                        colour, snapshot = None, rng.choice(junk)
                    elif action == 'resend' and model.committed is not None:
                        colour, snapshot = model.local, copy.deepcopy(model.committed)
                    else:
                        colour = 'original' if step == 0 and rng.random() < 0.8 else rng.choice(['original', *PAINTS])
                        shift = rng.choice([None, None, -rng.randint(1, 20), 0, rng.randint(1, 3), 'naive', 'offset', 'number'])
                        if isinstance(shift, int):
                            minute = max(minute, minute + shift)
                            at = f'2026-11-08T10:{minute + min(shift, 0):02d}:00' + rng.choice(['Z', '+00:00', '.000Z'])
                        else:
                            at = {None: None, 'naive': '2026-11-08T10:59:00', 'offset': '2026-11-08T12:59:00+02:00',
                                  'number': 5}[shift]
                        snapshot = readback(base, colour, at)
                    expected = model.sync(copy.deepcopy(snapshot), colour)
                    if expected is None:
                        with self.assertRaises(ValueError):
                            session.sync(snapshot)
                        self.assertEqual((tree(app), tree(state, skip=('lock',))), (project_before, state_before))
                        continue
                    result = session.sync(snapshot)
                    self.assertEqual(result['status'], expected)
                    self.assertEqual(blue_in_css(app), css[model.local])
                    self.assertEqual(tree(app), projects.setdefault(model.local, tree(app)))
                    self.assertFalse((state / 'pending.json').exists())
                    self.check_private_state(state)
                    if expected == 'unchanged':
                        self.assertEqual(tree(app), project_before)
                        self.assertEqual(sorted(tree(state, skip=('lock',))), sorted(state_before))
                        self.assertEqual((result['changed_tokens'], result['report']), ([], None))
                    else:
                        self.assertEqual(result['changed_tokens'], ['palette.blue'] if expected == 'applied' else [])
                        self.assertIn(state, Path(result['report']).parents)

    def test_the_session_check_rejects_a_reference_that_ignores_export_times(self):
        """D11 negative control: a model without the "never accept an older export" rule predicts `applied` for
        a snapshot stamped before the last accepted one; the real session refuses it, so the comparison fails."""
        app, resolved, base = session_fixture(self.dir)
        session = SyncSession(app, resolved, 'main:page', self.dir / 'state')
        self.assertEqual(session.sync(readback(base, 'original', '2026-11-08T10:05:00Z'))['status'], 'baseline')
        careless = ReferenceSession()
        careless.sync(readback(base, 'original'), 'original')
        stale = readback(base, 'green', '2026-11-08T10:04:00Z')
        self.assertEqual(careless.sync(stale, 'green'), 'applied')
        with self.assertRaises(ValueError):
            session.sync(stale)

    def test_state_can_only_live_outside_the_project_in_an_owner_only_directory(self):
        """D12: the constructor refuses, without creating or changing anything, a state directory that resolves
        inside the project however it is spelled (direct, nested and not yet existing, through `..`, through a
        symlinked parent, the project itself), a state directory that is a symlink, and an existing directory
        with group or world bits (it is not tightened behind the user's back). A page id is only ever compared,
        never turned into a path: with a snapshot whose page carries a hostile id (`../..`, absolute, NUL,
        4 kB long, non-ASCII) a sync either is refused or writes only below the state directory."""
        app, resolved, base = session_fixture(self.dir)
        (self.dir / 'elsewhere').mkdir(mode=0o700)
        (self.dir / 'into-project').symlink_to(app / 'app')
        (self.dir / 'alias').symlink_to(self.dir / 'elsewhere')
        (self.dir / 'loose').mkdir()
        os.chmod(self.dir / 'loose', 0o755)
        spellings = {'inside': app / 'state', 'nested and missing': app / 'a/b/c', 'project itself': app,
                     'through dot-dot': self.dir / 'elsewhere' / '..' / 'cards' / 'state',
                     'through a symlinked parent': self.dir / 'into-project' / 'state',
                     'a symlink': self.dir / 'alias', 'group and world readable': self.dir / 'loose'}
        before = tree(self.dir)
        for label, state in spellings.items():
            with self.subTest(state=label):
                with self.assertRaises(ValueError):
                    SyncSession(app, resolved, 'main:page', state)
                self.assertEqual(tree(self.dir), before)
        for index, hostile in enumerate(('../../escape', '/tmp/escape', 'a/b', 'nul\x00byte', 'x' * 4096, 'ページ', '..', '')):
            with self.subTest(page_id=hostile[:16]):
                snapshot = json.loads(json.dumps(base).replace('main:page', json.dumps(hostile)[1:-1]))
                state = self.dir / 'elsewhere' / f'state-{index}'
                try:
                    status = SyncSession(app, resolved, hostile, state).sync(snapshot)['status']
                except ValueError:
                    status = 'refused'
                self.assertIn(status, ('baseline', 'refused'))
                self.assertEqual(tree(self.dir, skip=('elsewhere',)),
                                 {name: entry for name, entry in before.items() if not name.startswith('elsewhere')})
                self.assertEqual([entry.name for entry in (self.dir / 'elsewhere').iterdir()
                                  if not entry.name.startswith('state-')], [])

    @unittest.skipUnless(hasattr(os, 'fork'), 'crash points are injected in a forked child')
    def test_a_sync_killed_while_the_project_files_are_whole_always_recovers(self):
        """D13: kill an applying sync, with no cleanup at all, just before each of its directory mutations in
        turn. Whenever the project files are all old or all new at that moment, a restarted session given the
        same click answers `applied` exactly once (the next identical click is `unchanged`), the project ends in
        the new state, the journal is gone and `last_comparison` returns the applied snapshot. The matrix must
        contain crash points before the journal exists, with the journal and old files, and with the journal and
        new files, so we know the kill really lands in each phase."""
        matrix = crash_matrix()
        self.assertGreaterEqual(len(matrix), 10)
        self.assertEqual({seen['exit'] for seen in matrix}, {CRASHED})
        phases = {(seen['journal'], seen['project']) for seen in matrix}
        self.assertTrue({(False, 'old'), (True, 'old'), (True, 'new')} <= phases, phases)
        for seen in matrix:
            if seen['project'] != 'mixed':
                with self.subTest(point=seen['point']):
                    self.assertEqual((seen['error'], seen.get('statuses'), seen.get('comparison'), seen.get('converged')),
                                     (None, ['applied', 'unchanged'], [True, 'applied'], True))

    @unittest.skipUnless(hasattr(os, 'fork'), 'crash points are injected in a forked child')
    def test_counterexample_a_sync_killed_between_two_project_file_renames_wedges_the_session(self):
        """D14 (counterexample): after a crash at any point, sending the same click again completes the sync.

        History: baseline; then a sync that changes palette.blue is killed after `design.json` was renamed into
        place and before `app/tokens.css` was (one of about 25 directory mutations of that sync).
        Expected: the restarted session finishes or undoes the interrupted apply (its journal records the hash
        of every file before and the wrapper holds the planned content, so the mixed state is recognisable).
        Observed: every later `sync` and `last_comparison` raises ValueError "Interrupted sync has partial writes
        or local edits; inspect pending.json before continuing." and the project stays half applied
        (design.json new, tokens.css old) until someone repairs it by hand.
        Why it matters: the session fails closed (nothing is overwritten or lost), but the live sync for that
        project is dead with no automatic way out. Needs the process to die (kill, power loss) inside a window
        of well under a millisecond; not reachable while the process survives.
        """
        self.assertEqual([[seen['point'], seen['project'], seen['error']] for seen in crash_matrix() if seen['error']], [])


# --------------------------------------------------------------------------------------
# workspace_registry
# --------------------------------------------------------------------------------------

class ReferenceRegistry:
    """The registry as a list of rows, most recently changed first, with an optional default path.

    The 32-row cap is left out: the generated histories stay far below it and D16 checks it on its own.
    """

    def __init__(self, *, newest_first=True):
        self.rows, self.default, self.newest_first = [], None, newest_first

    def register(self, path, plugin_id, port, set_default):
        """True when the registry file must be rewritten, False when the call must leave it untouched."""
        row = {'path': path, 'plugin_id': plugin_id, 'control_port': port}
        if row in self.rows and not (set_default and self.default != path):
            return False
        others = [item for item in self.rows if item['path'] != path]
        self.rows = [row, *others] if self.newest_first else [*others, row]
        if set_default:
            self.default = path
        return True


def make_workspace(path, plugin_id, port=None):
    path.mkdir(mode=0o700, parents=True)
    os.chmod(path, 0o700)
    (path / 'manifest.json').write_text('{}')
    for name, value in (('identity.json', {'plugin_id': plugin_id}),
                        ('control.json', {'schema': schema_ids.ID['control'], 'port': port})):
        if name == 'identity.json' or port is not None:
            (path / name).write_text(json.dumps(value))
            os.chmod(path / name, 0o600)


def registry_history(case, seed, base, model):
    """Drive one seeded history of registrations, disk changes and discoveries; compare with `model`."""
    rng = random.Random(seed)
    registry = workspace_registry.registry_path()
    case.assertTrue(str(registry).startswith(str(base)), 'the registry must live in the temporary config root')
    disk = {}  # canonical path -> what the directory currently is: (plugin id, control port) or None when unusable
    for index in range(rng.randint(2, 4)):
        path = base / 'work' / f'space {index} é'
        port = rng.choice([None, 49200 + index])
        make_workspace(path, str(1000 + index), port)
        disk[str(path)] = (str(1000 + index), port)
    for index in range(rng.randint(0, 2)):
        path = base / 'work' / f'broken-{index}'
        path.mkdir(mode=0o700, parents=True)
        if rng.random() < 0.5:
            (path / 'identity.json').write_text('{"plugin_id":"77"}')  # no manifest: not a workspace
        disk[str(path)] = None
    disk[str(base / 'work' / 'never-created')] = None
    (base / 'links').mkdir()
    first_seen = {}

    def spelled(path):
        choice = rng.choice(['plain', 'slash', 'dot', 'dot-dot', 'link'])
        if choice == 'link' and Path(path).is_dir():
            link = base / 'links' / f'link-{rng.getrandbits(32):08x}'
            link.symlink_to(path)
            return str(link)
        return {'slash': path + '/', 'dot': path + '/.', 'dot-dot': path + '/../' + Path(path).name}.get(choice, path)

    def stored():
        """Identity of the registry file: a rewrite changes the inode even when the bytes stay the same."""
        if not registry.exists():
            return None
        info = registry.stat()
        return registry.read_bytes(), info.st_ino, info.st_mtime_ns

    def check_file():
        if not model.rows:
            return
        data = json.loads(registry.read_bytes())
        case.assertEqual(data['schema'], 'figma-flow-workspace-registry-v1')
        case.assertEqual([{key: row[key] for key in ('path', 'plugin_id', 'control_port')} for row in data['workspaces']],
                         model.rows)
        case.assertEqual(data['default_workspace'], model.default)
        case.assertIn(model.default, [None, *(row['path'] for row in model.rows)])
        for row in data['workspaces']:
            case.assertEqual(first_seen.setdefault(row['path'], row['registered_at']), row['registered_at'])
            case.assertLessEqual(row['registered_at'], row['updated_at'])
        case.assertEqual((bits(registry), bits(registry.parent)), (0o600, 0o700))
        case.assertLessEqual(set(os.listdir(registry.parent)), {'workspaces.json', 'workspaces.json.lock'})

    for _ in range(rng.randint(5, 8)):
        action = rng.choice(['register'] * 5 + ['again', 'discover', 'discover', 'edit'])
        path = rng.choice(sorted(disk))
        if action == 'edit' and disk[path] is not None:
            if rng.random() < 0.5:
                shutil.rmtree(path)
                disk[path] = None
            else:
                port = rng.choice([None, rng.randint(49300, 49400)])
                (Path(path) / 'control.json').unlink(missing_ok=True)
                if port is not None:
                    (Path(path) / 'control.json').write_text(json.dumps({'schema': schema_ids.ID['control'], 'port': port}))
                    os.chmod(Path(path) / 'control.json', 0o600)
                disk[path] = (disk[path][0], port)
        elif action in ('register', 'again'):
            explicit_id = rng.choice([None, None, None, '4242', 'not-a-number'])
            explicit_port = rng.choice([None, None, None, 50123])
            set_default = rng.random() < 0.25
            if action == 'again' and model.rows:
                row = rng.choice(model.rows)
                path, explicit_id, explicit_port, set_default = row['path'], row['plugin_id'], row['control_port'], False
            found = disk[path]
            plugin_id = explicit_id or (found[0] if found else None)
            port = explicit_port if explicit_port is not None else (found[1] if found else None)
            before = stored()
            accepted = workspace_registry.register_workspace(spelled(path), plugin_id=explicit_id, control_port=explicit_port,
                                                             set_default=set_default)
            if plugin_id is None or not plugin_id.isdigit():
                case.assertFalse(accepted)
                case.assertEqual(stored(), before)
            else:
                case.assertTrue(accepted)
                if not model.register(path, plugin_id, port, set_default):
                    case.assertEqual(stored(), before, 'an identical registration rewrote the registry')
        else:
            before, listing = stored(), tree(base, skip=('links',))
            found = workspace_registry.discover_workspaces()
            expected = [{'path': row['path'], 'plugin_id': disk[row['path']][0], 'control_port': disk[row['path']][1],
                         'is_default': row['path'] == model.default, 'valid': True}
                        for row in model.rows if disk[row['path']] is not None]
            case.assertEqual([{key: row[key] for key in expected[0]} for row in found] if expected else found, expected)
            chosen = next((row['path'] for row in expected if row['is_default']),
                          expected[0]['path'] if len(expected) == 1 else None)
            case.assertEqual(workspace_registry.resolve_workspace(), None if chosen is None else Path(chosen))
            case.assertEqual((stored(), tree(base, skip=('links',))), (before, listing), 'discovery changed the disk')
        check_file()


@unittest.skipUnless(POSIX, 'the registry relies on POSIX owner-only modes and flock')
class WorkspaceRegistryInvariants(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.dir = Path(temporary.name).resolve()

    @contextlib.contextmanager
    def config_root(self, name):
        """A private machine: its own home and XDG config root under the temporary directory."""
        base = self.dir / name
        (base / 'home').mkdir(parents=True)
        with patch.dict(os.environ, {'XDG_CONFIG_HOME': str(base / 'config'), 'HOME': str(base / 'home')}):
            yield base

    def test_random_histories_match_the_reference_registry(self):
        """D15: over random histories of registrations (a workspace named plainly, with a trailing slash, `/.`,
        a `..` segment or through a fresh symlink; with and without an explicit plugin id, port or default flag;
        of directories that are valid, broken or missing), on-disk edits and discoveries:
        - the registry file always equals the model: one row per real directory however it was spelled, most
          recently changed first, and the default is None or one of the rows;
        - a registration returns False and changes nothing exactly when no numeric plugin id is known;
        - repeating a registration that changes nothing does not rewrite the file (same bytes, inode and mtime);
          `registered_at` of a row never changes afterwards;
        - discovery returns exactly the registered rows whose directory is a valid workspace right now, in
          registry order, reporting the id and port found on disk now; it never returns an unregistered path
          and never changes a byte or creates a file anywhere (not even the lock or the config directory);
        - the registry is 0600 in a 0700 directory holding only the registry and its lock."""
        for seed in range(CASES):
            with self.subTest(seed=seed), self.config_root(f'd15-{seed}') as base:
                self.assertEqual(workspace_registry.discover_workspaces(), [])
                self.assertFalse((base / 'config').exists(), 'discovery created the config root')
                registry_history(self, seed, base, ReferenceRegistry())

    def test_the_registry_check_rejects_a_reference_that_appends_instead_of_moving_to_front(self):
        """D15 negative control: a model that keeps registration order (new rows last) is contradicted."""
        caught = None
        for seed in range(CASES):
            with self.config_root(f'control-{seed}') as base:
                try:
                    registry_history(self, seed, base, ReferenceRegistry(newest_first=False))
                except self.failureException:
                    caught = seed
                    break
        self.assertIsNotNone(caught)

    def test_the_registry_keeps_32_rows_and_never_evicts_the_default(self):
        """D16: after 45 registrations the registry holds exactly 32 rows: the default (registered fourth, so
        long the oldest) plus the 31 most recently registered, newest first; discovery returns those 32, and
        `resolve_workspace` still answers the default."""
        with self.config_root('cap') as base:
            paths = [base / 'work' / f'w{index:02d}' for index in range(45)]
            for index, path in enumerate(paths):
                make_workspace(path, str(index))
                self.assertTrue(workspace_registry.register_workspace(path, set_default=index == 3))
            data = json.loads(workspace_registry.registry_path().read_bytes())
            expected = [str(path) for path in reversed(paths[14:])] + [str(paths[3])]
            self.assertEqual([row['path'] for row in data['workspaces']], expected)
            self.assertEqual(data['default_workspace'], str(paths[3]))
            self.assertEqual([row['path'] for row in workspace_registry.discover_workspaces()], expected)
            self.assertEqual(workspace_registry.resolve_workspace(), paths[3])

    def test_concurrent_registrations_lose_no_row(self):
        """D17: 16 threads registering 16 different workspaces at once all return True and all 16 rows are in
        the registry afterwards (each registration is a locked read-modify-write of one shared file)."""
        with self.config_root('threads') as base:
            paths = [base / 'work' / f'w{index}' for index in range(16)]
            for index, path in enumerate(paths):
                make_workspace(path, str(index))
            results, start = [], threading.Barrier(len(paths), timeout=30)

            def register(path):
                start.wait()
                results.append(workspace_registry.register_workspace(path))

            threads = [threading.Thread(target=register, args=(path,)) for path in paths]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
            self.assertEqual(results, [True] * len(paths))
            rows = json.loads(workspace_registry.registry_path().read_bytes())['workspaces']
            self.assertEqual(sorted(row['path'] for row in rows), sorted(str(path) for path in paths))

    def test_counterexample_discovery_lists_one_directory_twice_after_a_registered_path_becomes_a_symlink(self):
        """D18 (counterexample): discovery returns each real workspace directory at most once.

        History: register `old` and `new` (two valid workspaces, no default); then replace the directory `old`
        with a symlink to `new` (a workspace was moved and a compatibility link left behind).
        Expected: one discovered row for `new`, so `resolve_workspace()` returns it as the sole workspace.
        Observed: two rows with the identical path `new` (rows are de-duplicated by the stored string, not by
        the directory they resolve to), so `resolve_workspace()` returns None and the caller must ask the user
        to choose between two identical entries.
        Reachability: registration itself always stores resolved paths (D15), so this needs the user to turn an
        already registered directory into a symlink to another registered one; not hostile, but unusual.
        """
        with self.config_root('moved') as base:
            old, new = base / 'work' / 'old', base / 'work' / 'new'
            for path, plugin_id in ((old, '1'), (new, '2')):
                make_workspace(path, plugin_id)
                self.assertTrue(workspace_registry.register_workspace(path))
            shutil.rmtree(old)
            old.symlink_to(new)
            found = [row['path'] for row in workspace_registry.discover_workspaces()]
            self.assertEqual(found, [str(new)])
            self.assertEqual(workspace_registry.resolve_workspace(), new)


# --------------------------------------------------------------------------------------
# snapshot_provenance
# --------------------------------------------------------------------------------------

VERSION, COMMIT, ORGANIZATION = '1.7.0', 'a' * 40, 'git.example.invalid/team/package'
MANIFESTS = ('plugin.json', '.codex-plugin/plugin.json')
SEGMENTS = ['tool', 'lib', 'a b', 'ünï', '한글', 'x.y', '-dash', '_under', 'Mixed', 'dot.', 'emoji\U0001f600', 'q' * 40,
            '.hidden']


def release_transport(archive):
    """Stand in for GitHub: the release metadata that vouches for exactly this ZIP, and the ZIP itself."""
    name = f'figma-flow-plugin-{VERSION}.zip'
    api = f'https://api.github.com/repos/{provenance.REPOSITORY}/releases/tags/v{VERSION}'
    url = f'https://github.com/{provenance.REPOSITORY}/releases/download/v{VERSION}/{name}'
    raw = archive.read_bytes()
    release = {'tag_name': 'v' + VERSION, 'draft': False, 'prerelease': False,
               'assets': [{'name': name, 'browser_download_url': url, 'digest': 'sha256:' + sha(raw)}]}

    def transport(target, *, timeout):
        reply = io.BytesIO(json.dumps(release).encode() if target == api else raw)
        reply.geturl = lambda: target
        return reply
    return transport


def provenance_cli(role, case, *arguments):
    """Run the provenance command line; returns (exit code, stdout)."""
    output = io.StringIO()
    with contextlib.redirect_stdout(output), contextlib.redirect_stderr(io.StringIO()), \
            patch('urllib.request.urlopen', side_effect=release_transport(case.archive)):
        try:
            provenance.main([role, '--zip', str(case.archive), '--version', VERSION, '--canonical-commit', COMMIT,
                             '--root', str(case.root), *arguments])
        except SystemExit as stop:
            return stop.code, output.getvalue()
    return 0, output.getvalue()


def inventory_digest(files):
    """The tree digest computed from the model alone: git-style mode and SHA-256 per path, canonical JSON."""
    rows = {name: {'mode': '100755' if executable else '100644', 'sha256': sha(data)} for name, (data, executable) in files.items()}
    return sha(json.dumps(rows, ensure_ascii=True, sort_keys=True, separators=(',', ':')).encode())


def write_package(root, files, rng):
    root.mkdir(parents=True)
    for name in rng.sample(sorted(files), len(files)):  # creation order must not matter
        data, executable = files[name]
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_bytes(data)
        os.chmod(root / name, rng.choice([0o755, 0o700, 0o711]) if executable else rng.choice([0o644, 0o600, 0o664]))


def snapshot_case(work, seed):
    """A random release ZIP, a candidate tree edited from it, the plan the tool printed and the prepared receipt."""
    rng = random.Random(seed)
    manifest = json.dumps({'name': 'figma-flow', 'version': VERSION}).encode()
    release = {name: (manifest, False) for name in MANIFESTS}
    folders = ['', *('/'.join(rng.sample(SEGMENTS, rng.randint(1, 3))) + '/' for _ in range(rng.randint(0, 3)))]
    for segment in rng.sample(SEGMENTS, rng.randint(2, 7)):
        release[rng.choice(folders) + segment] = (rng.randbytes(rng.choice([0, 1, 30, 3000])), rng.random() < 0.3)
    release = {name: value for name, value in release.items()
               if not any(other != name and (other + '/').startswith(name + '/') for other in release)}
    case = types.SimpleNamespace(seed=seed, root=work / 'final', archive=work / 'release.zip', release=release, files=dict(release))
    write_package(work / 'released', release, rng)
    with zipfile.ZipFile(case.archive, 'w') as archive:
        archive.comment = COMMIT.encode()
        for path in sorted((work / 'released').rglob('*')):
            archive.write(path, 'figma-flow-plugin/' + path.relative_to(work / 'released').as_posix())
    for _ in range(rng.randint(0, 3)):  # the organization's reviewed edits
        editable = sorted(name for name in case.files if name not in MANIFESTS)
        edit = rng.choice(['add', 'delete', 'change', 'mode'])
        if edit == 'add' or not editable:
            case.files[f'org-{rng.getrandbits(24):06x}.txt'] = (rng.randbytes(rng.randint(0, 40)), rng.random() < 0.3)
        elif edit == 'delete':
            del case.files[rng.choice(editable)]
        elif edit == 'change':
            name = rng.choice(editable)
            case.files[name] = (case.files[name][0] + b'!', case.files[name][1])
        else:
            name = rng.choice(editable)
            case.files[name] = (case.files[name][0], not case.files[name][1])
    write_package(case.root, case.files, rng)
    code, printed = provenance_cli('plan', case)
    case.plan = json.loads(printed) if code == 0 else None
    case.prepared, _ = provenance_cli('prepare', case, '--organization', ORGANIZATION,
                                      '--approved-tree-sha256', inventory_digest(case.files))
    evidence = case.root / provenance.META / provenance.RECEIPT
    case.approval = evidence.read_bytes() if evidence.is_file() else None
    case.canonical = provenance.archive_manifest(case.archive, VERSION, COMMIT)
    return case


def verified(case):
    """True when the candidate tree verifies against the organization's receipt, False when it is refused."""
    try:
        provenance.verify_candidate(case.root, VERSION, COMMIT, ORGANIZATION, canonical_manifest=case.canonical,
                                    organization_approval=case.approval)
    except ValueError:
        return False
    return True


def tree_mutations(case, rng):
    """Single changes to a verified tree, as (label, apply) pairs; apply returns the function that undoes it."""
    root, names = case.root, sorted(case.files)
    name, other = rng.choice(names), rng.choice(names)
    path, data = root / name, case.files[name][0]

    def rewrite(target, content):
        def apply():
            previous = target.read_bytes()
            target.write_bytes(content)
            return lambda: target.write_bytes(previous)
        return apply

    def add(target, make):
        def apply():
            created = [root / parent for parent in reversed(target.relative_to(root).parents)
                       if str(parent) != '.' and not (root / parent).exists()]

            def undo():
                if target.is_symlink() or target.exists():
                    target.unlink()
                for folder in reversed(created):
                    if folder.is_dir():
                        folder.rmdir()
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
                make(target)
            except OSError:
                undo()
                raise
            return undo
        return apply

    def move(source, target):
        def apply():
            os.rename(source, target)
            return lambda: os.rename(target, source)
        return apply

    def relocate(source, target):
        def apply():
            target.parent.mkdir()
            try:
                os.rename(source, target)
            except OSError:
                target.parent.rmdir()
                raise
            return lambda: (os.rename(target, source), target.parent.rmdir())
        return apply

    def swap(left, right):
        def apply():
            first, second = left.read_bytes(), right.read_bytes()
            left.write_bytes(second)
            right.write_bytes(first)
            return lambda: (left.write_bytes(first), right.write_bytes(second))
        return apply

    def chmod(target, mode):
        def apply():
            previous = bits(target)
            os.chmod(target, mode)
            return lambda: os.chmod(target, previous)
        return apply

    def replace(target, make):
        def apply():
            hidden = root.parent / 'set-aside'
            os.rename(target, hidden)

            def undo():
                if target.is_dir() and not target.is_symlink():
                    shutil.rmtree(target)
                elif target.is_symlink() or target.exists():
                    target.unlink()
                os.rename(hidden, target)
            try:
                make(target)
            except OSError:
                undo()
                raise
            return undo
        return apply

    def fifo(target):
        swap_in = replace(target, os.mkfifo)

        def unblock():
            with contextlib.suppress(OSError):
                os.close(os.open(target, os.O_WRONLY | os.O_NONBLOCK))

        def apply():
            undo = swap_in()
            # Nothing reads the FIFO today. Should a reader ever open it, give it end-of-file instead of a hang.
            rescue = threading.Timer(5, unblock)
            rescue.daemon = True
            rescue.start()
            return lambda: (rescue.cancel(), undo())
        return apply

    fresh = f'new-{rng.getrandbits(24):06x}'
    position = rng.randrange(len(data)) if data else 0
    receipt = root / provenance.META / provenance.RECEIPT
    mutations = [
        ('append a byte', rewrite(path, data + b'\x00')),
        ('add a file', add(root / rng.choice(['', 'tool-dir/', 'a b/deeper/']) / fresh, lambda target: target.write_bytes(b''))),
        ('add a hard link', add(path.with_name(fresh), lambda target: os.link(path, target))),
        ('add a symlink', add(path.with_name(fresh), lambda target: target.symlink_to(path))),
        ('add a file with an unrepresentable name', add(root / rng.choice(['a:b', 'back\\slash', 'ctl\x01', '.GIT/config']),
                                                         lambda target: target.write_bytes(b''))),
        ('delete a file', move(path, root.parent / 'set-aside')),
        ('rename a file', move(path, path.with_name(fresh))),
        ('move a file to another directory', relocate(path, root / fresh / path.name)),
        ('toggle the executable bit', chmod(path, 0o644 if case.files[name][1] else 0o755)),
        ('set the setuid bit', chmod(path, 0o4755 if case.files[name][1] else 0o4644)),
        ('replace a file with a symlink to its bytes', replace(path, lambda target: target.symlink_to(root.parent / 'set-aside'))),
        ('replace a file with a directory', replace(path, lambda target: (target.mkdir(), (target / 'inner').write_bytes(data)))),
        ('edit the receipt', rewrite(receipt, case.approval + b' ')),
        ('add evidence beside the receipt', add(receipt.with_name('extra'), lambda target: target.write_bytes(b''))),
        ('make the receipt executable', chmod(receipt, 0o755)),
    ]
    if data:
        flipped = data[:position] + bytes([data[position] ^ 1 << rng.randrange(8)]) + data[position + 1:]
        mutations += [('flip one bit', rewrite(path, flipped)), ('drop the last byte', rewrite(path, data[:-1]))]
    if name.rsplit('/', 1)[-1].swapcase() != name.rsplit('/', 1)[-1]:
        mutations.append(('change the case of a name', move(path, path.with_name(path.name.swapcase()))))
    if case.files[other][0] != data:
        mutations.append(('swap the contents of two files', swap(path, root / other)))
    if hasattr(os, 'mkfifo'):
        mutations.append(('replace a file with a FIFO', fifo(path)))
    return mutations


@unittest.skipUnless(POSIX, 'package modes and symlinks are POSIX behaviour')
class SnapshotProvenanceInvariants(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temporary.cleanup)
        cls.cases = [snapshot_case(Path(temporary.name).resolve() / str(seed), seed) for seed in range(CASES)]

    def for_each_case(self, check):
        for case in self.cases:
            with self.subTest(seed=case.seed):
                check(case, random.Random(f'check-{case.seed}'))

    def test_plan_reports_the_independent_digest_and_the_exact_difference_from_the_release(self):
        """D19: for a random release ZIP and a candidate tree derived from it by random additions, deletions,
        content changes and executable-bit flips (file names with spaces, non-ASCII, dots and dashes; empty
        files; nested directories; files created in random order with random non-binding modes), `plan` prints
        a tree digest equal to one computed here from the model alone (path -> git mode 100644/100755 + SHA-256,
        canonical JSON), and `added`, `deleted` and `changed` are exactly the model's difference from the ZIP.
        `prepare` with that digest writes a receipt naming it; with any other digest it writes nothing."""
        def check(case, rng):
            self.assertEqual(case.plan['candidateTreeSha256'], inventory_digest(case.files))
            self.assertEqual(case.plan['added'], sorted(case.files.keys() - case.release.keys()))
            self.assertEqual(case.plan['deleted'], sorted(case.release.keys() - case.files.keys()))
            self.assertEqual(case.plan['changed'], sorted(name for name in case.files.keys() & case.release.keys()
                                                         if case.files[name] != case.release[name]))
            self.assertEqual(case.prepared, 0)
            statement = json.loads(case.approval)
            self.assertEqual((statement['candidateTreeSha256'], statement['organization'], statement['version']),
                             (inventory_digest(case.files), ORGANIZATION, VERSION))
        self.for_each_case(check)
        other = types.SimpleNamespace(root=self.cases[0].root.parent / 'unapproved', archive=self.cases[0].archive)
        write_package(other.root, self.cases[0].files, random.Random(0))
        code, _ = provenance_cli('prepare', other, '--organization', ORGANIZATION, '--approved-tree-sha256', '0' * 64)
        self.assertEqual((code, (other.root / provenance.META).exists()), (1, False))

    def test_a_prepared_tree_verifies_and_stays_verified_under_changes_it_does_not_bind(self):
        """D20: `verify_candidate` accepts every prepared tree, and keeps accepting it after changes the
        inventory deliberately does not bind: timestamps, permission bits other than "any execute bit" (0644 <->
        0600 <-> 0664; 0755 <-> 0700 <-> 0711), directory modes, and a file replaced by a new inode with the
        same bytes. (What it does bind is D21: every path, every byte and the execute bit.)"""
        def check(case, rng):
            self.assertTrue(verified(case))
            for name, (data, executable) in case.files.items():
                path = case.root / name
                change = rng.choice(['time', 'mode', 'inode', 'folder'])
                if change == 'time':
                    os.utime(path, (rng.randint(0, 2 ** 31), rng.randint(0, 2 ** 31)))
                elif change == 'mode':
                    os.chmod(path, rng.choice([0o755, 0o700, 0o711, 0o750] if executable else [0o644, 0o600, 0o664, 0o640]))
                elif change == 'inode':
                    mode = bits(path)
                    path.unlink()
                    path.write_bytes(data)
                    os.chmod(path, mode)
                elif path.parent != case.root:
                    os.chmod(path.parent, rng.choice([0o755, 0o700, 0o775]))
            self.assertTrue(verified(case))
        self.for_each_case(check)

    def test_every_single_mutation_of_files_or_evidence_fails_verification(self):
        """D21: starting from a verified tree, each single mutation makes verification fail, and undoing it
        makes verification pass again: flip one bit, append or drop a byte, add a file (also as a hard link, a
        symlink, or under a name the inventory cannot represent), delete, rename, change the case of a name,
        move to another directory, swap the contents of two files, toggle the execute bit, set setuid, replace a
        file by a symlink, a directory or a FIFO, edit the receipt, add a second evidence file, make the receipt
        executable. Three random mutations per tree, 200 trees."""
        applied = set()

        def check(case, rng):
            for label, apply in rng.sample(tree_mutations(case, rng), 3):
                try:
                    undo = apply()
                except OSError:
                    continue  # this file system cannot express the mutation (for example a name it refuses)
                try:
                    if 'setuid' in label and not any(bits(case.root / name) & 0o4000 for name in case.files):
                        continue  # this file system silently dropped the bit
                    self.assertFalse(verified(case), label)
                    applied.add(label)
                finally:
                    undo()
                self.assertTrue(verified(case), f'undoing "{label}" did not restore the tree')
        self.for_each_case(check)
        self.assertGreaterEqual(len(applied), 15, sorted(applied))
        self.assertLessEqual({'flip one bit', 'append a byte', 'add a file', 'delete a file', 'rename a file',
                              'toggle the executable bit', 'edit the receipt'}, applied)

    def test_counterexample_an_added_empty_directory_still_verifies(self):
        """D22 (counterexample): any change to the set of paths in a verified tree fails verification.

        Input: a prepared, verified tree; then `mkdir <root>/unreviewed` (also nested, also named like the
        evidence directory one level down).
        Expected: `verify_candidate` raises ValueError, as it does for an added empty file.
        Observed: it still verifies; the inventory lists files only, so empty directories are neither recorded
        nor compared.
        Why it matters: low. An empty directory carries no bytes and git ignores it too, but a snapshot reported
        as "verified against the approved tree" can differ from that tree by directories nobody reviewed.
        Reachable by any ordinary mkdir in the checkout; no hostile process needed.
        """
        case = self.cases[0]
        for name in ('unreviewed', 'tool-dir/also/unreviewed', 'tool-dir/' + provenance.META):
            (case.root / name).mkdir(parents=True)
            self.addCleanup(shutil.rmtree, case.root / name.split('/')[0], True)
        self.assertFalse(verified(case))


# --------------------------------------------------------------------------------------
# asset_exchange_io
# --------------------------------------------------------------------------------------

JPEG_BASELINE = base64.b64decode(
    '/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDABsSFBcUERsXFhceHBsgKEIrKCUlKFE6PTBCYFVlZF9VXVtqeJmBanGQc1tdhbWGkJ6j'
    'q62rZ4C8ybqmx5moq6T/wAALCAAFAAkBAREA/8QAFAABAAAAAAAAAAAAAAAAAAAAAf/EACMQAAEBBgcBAAAAAAAAAAAAAAECAAME'
    'ETFBEhMUFVFTotL/2gAIAQEAAD8AYGE1rh09zCiS1IEwFHDWRN715LO2ntHr6b//2Q==')  # 9 x 5, greyscale
JPEG_PROGRESSIVE = base64.b64decode(
    '/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDACAWGBwYFCAcGhwkIiAmMFA0MCwsMGJGSjpQdGZ6eHJmcG6AkLicgIiuim5woNqirr7E'
    'ztDOfJri8uDI8LjKzsb/2wBDASIkJDAqMF40NF7GhHCExsbGxsbGxsbGxsbGxsbGxsbGxsbGxsbGxsbGxsbGxsbGxsbGxsbGxsbG'
    'xsbGxsbGxsb/wgARCAAHAA0DASIAAhEBAxEB/8QAFAABAAAAAAAAAAAAAAAAAAAAAP/EABUBAQEAAAAAAAAAAAAAAAAAAAEC/9oA'
    'DAMBAAIQAxAAAAEKP//EABYQAQEBAAAAAAAAAAAAAAAAAAERQf/aAAgBAQABBQLBh//EABQRAQAAAAAAAAAAAAAAAAAAAAD/2gAI'
    'AQMBAT8Bf//EABURAQEAAAAAAAAAAAAAAAAAAABB/9oACAECAQE/Aa//xAAWEAEBAQAAAAAAAAAAAAAAAAAAETH/2gAIAQEABj8C'
    'ZX//xAAZEAACAwEAAAAAAAAAAAAAAAABEQAhUTH/2gAIAQEAAT8h3aThRHtpn//aAAwDAQACAAMAAAAQB//EABYRAQEBAAAAAAAA'
    'AAAAAAAAAAEAIf/aAAgBAwEBPxA1Rv/EABgRAQEAAwAAAAAAAAAAAAAAAAERAFGh/9oACAECAQE/EAGHc5c//8QAGhABAQADAQEA'
    'AAAAAAAAAAAAAREAIWFR8f/aAAgBAQABPxAGKA2AK772uRhAnjPuf//Z')  # 13 x 7, three components, progressive
SVG_SAMPLE = (
    '<svg xmlns="http://www.w3.org/2000/svg" width="80" height="60" viewBox="0 0 80 60"><defs><clipPath id="c">'
    '<rect width="80" height="60"/></clipPath><linearGradient id="g" x1="0" y1="0" x2="1" y2="1">'
    '<stop offset="0" stop-color="#123456"/><stop offset="1" stop-color="#abcdef"/></linearGradient></defs>'
    '<g clip-path="url(#c)"><path d="M0 0H80V60H0Z" fill="url(#g)"/><circle cx="4" cy="4" r="2" fill="#fff"/></g></svg>\n')
SVG_NAMESPACE = '{http://www.w3.org/2000/svg}'
SVG_ELEMENTS = {'svg', 'g', 'path', 'rect', 'circle', 'ellipse', 'line', 'polyline', 'polygon', 'defs', 'clipPath', 'mask',
                'linearGradient', 'radialGradient', 'filter', 'stop', 'feFlood', 'feBlend', 'feColorMatrix', 'feOffset',
                'feGaussianBlur', 'feComposite'}
HOSTILE_SVG = [
    '<script>alert(1)</script>', '<script xmlns="http://www.w3.org/1999/xhtml"/>', '<style>*{fill:red}</style>',
    '<foreignObject><p xmlns="http://www.w3.org/1999/xhtml">x</p></foreignObject>', '<text>hello</text>', 'stray text',
    '<image href="https://example.invalid/x.png" width="1" height="1"/>', '<use href="#c"/>', '<animate attributeName="x"/>',
    '<a href="javascript:alert(1)"><rect width="1" height="1"/></a>', '<set attributeName="onload" to="x"/>',
    '<rect width="1" height="1" onload="alert(1)"/>', '<rect width="1" height="1" style="fill:url(https://example.invalid/)"/>',
    '<rect width="1" height="1" fill="url(https://example.invalid/a.svg#p)"/>', '<rect width="1" height="1" fill="url(#missing)"/>',
    '<rect width="1" height="1" fill="url( #g )"/>', '<rect width="1" height="1" stroke="URL(#g)"/>',
    '<rect width="1" height="1" filter="url(#g)"/>', '<rect width="1" height="1" clip-path="url(#g)"/>',
    '<rect width="1" height="1" stroke="url(#c)"/>', '<rect width="1" height="1" fill="javascript:alert(1)"/>',
    '<rect width="1" height="1" xmlns:x="http://www.w3.org/1999/xlink" x:href="#c"/>', '<rect width="1" height="1" id="c"/>',
    '<rect width="1" height="1" id="1bad"/>', '<rect width="1" height="1" fill="&#117;rl(https://example.invalid/)"/>',
    '<![CDATA[x]]>', '&undefined;', '<svg width="1" height="1"/>', '<stop offset="0"/>', '<?xml-stylesheet href="x.css"?>',
    '<!DOCTYPE svg [<!ENTITY x "y">]>', '<!DOCTYPE svg SYSTEM "https://example.invalid/x.dtd">',
]
HARMLESS_SVG = ['<rect width="1" height="1" fill="url(#g)"/>', '<rect width="1" height="1" clip-path="url(#c)"/>', '<!-- note -->',
                '<g><circle cx="1" cy="1" r="1" id="fresh"/></g>']


def png_sample(rng):
    width, height = rng.randint(1, 9), rng.randint(1, 9)
    pixels = b''.join(b'\x00' + rng.randbytes(3 * width) for _ in range(height))

    def chunk(kind, data):
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 8, 2, 0, 0, 0))
            + chunk(b'tEXt', b'k\x00' + rng.randbytes(rng.randint(0, 9))) + chunk(b'IDAT', zlib.compress(pixels))
            + chunk(b'IEND', b''))


def pdf_sample(rng):
    width, height = rng.randint(1, 900), rng.randint(1, 900)
    bodies = [b'<< /Type /Catalog /Pages 2 0 R >>', b'<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
              b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %d %d] >>' % (width, height)]
    data, offsets = bytearray(b'%PDF-1.4\n'), []
    for number, body in enumerate(bodies, 1):
        offsets.append(len(data))
        data += b'%d 0 obj\n' % number + body + b'\nendobj\n'
    table = len(data)
    data += b'xref\n0 %d\n0000000000 65535 f \n' % (len(bodies) + 1) + b''.join(b'%010d 00000 n \n' % offset for offset in offsets)
    data += b'trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n' % (len(bodies) + 1, table)
    return bytes(data)


def measured(data, kind):
    """The validator's answer as (width, height), or None when it refuses; any other exception is a failure."""
    try:
        size = asset_io.measure(data, kind)
    except ValueError:
        return None
    return size['width'], size['height']


def mutate(data, rng, tokens=()):
    """One to three random edits: bit flip, byte set, deletion, insertion, duplication, move."""
    data = bytearray(data)
    for _ in range(rng.choice([1, 1, 1, 2, 3])):
        at = rng.randrange(len(data))
        edit = rng.choice(['flip', 'set', 'delete', 'insert', 'copy', 'move'])
        if edit == 'flip':
            data[at] ^= 1 << rng.randrange(8)
        elif edit == 'set':
            data[at] = rng.choice([0, 0xff, 0xd8, 0xd9, 0xda, 0xc0, 0xc2, 0xc4, 0x3c, 0x22])
        elif edit == 'delete':
            del data[at:at + rng.randint(1, 12)]
        elif edit == 'insert':
            data[at:at] = rng.choice(tokens) if tokens else rng.randbytes(rng.randint(1, 12))
        else:
            start, length = rng.randrange(len(data)), rng.randint(1, 40)
            piece = data[start:start + length]
            if edit == 'move':
                del data[start:start + length]
            data[min(at, len(data)):min(at, len(data))] = piece
        if not data:
            data = bytearray(b'\x00')
    return bytes(data)


def png_structure(data):
    """Independent reading of a PNG: (width, height) when the signature, every chunk CRC, a leading IHDR, an
    IDAT and a final IEND are all in order; None otherwise."""
    if data[:8] != b'\x89PNG\r\n\x1a\n':
        return None
    at, kinds, size = 8, [], None
    while at < len(data):
        if at + 12 > len(data):
            return None
        length, kind = struct.unpack('>I4s', data[at:at + 8])
        body, crc = data[at + 8:at + 8 + length], data[at + 8 + length:at + 12 + length]
        if len(body) != length or len(crc) != 4 or struct.unpack('>I', crc)[0] != zlib.crc32(kind + body):
            return None
        if kind == b'IHDR' and not kinds and length == 13:
            size = struct.unpack('>II', body[:8])
        kinds.append(kind)
        at += 12 + length
    return size if kinds[:1] == [b'IHDR'] and kinds[-1:] == [b'IEND'] and b'IDAT' in kinds and kinds.count(b'IHDR') == 1 else None


def jpeg_segments(data):
    """Independent walk over the length-prefixed marker segments that open the file: [(marker, payload), ...].

    It stops at the first position that is not a marker, which in a well-formed file is the entropy-coded data
    after the scan header.
    """
    at, found = 2, []
    while at + 4 <= len(data) and data[at] == 0xff:
        while at < len(data) and data[at] == 0xff:
            at += 1
        if at + 3 > len(data):
            break
        marker, length = data[at], int.from_bytes(data[at + 1:at + 3], 'big')
        if length < 2 or at + 1 + length > len(data):
            break
        found.append((marker, data[at + 3:at + 1 + length]))
        at += 1 + length
    return found


def jpeg_frame_sizes(data):
    """(width, height) declared by every frame header (SOF0..SOF15 except DHT, JPG and DAC) among those segments."""
    return [(int.from_bytes(body[3:5], 'big'), int.from_bytes(body[1:3], 'big')) for marker, body in jpeg_segments(data)
            if 0xc0 <= marker <= 0xcf and marker not in (0xc4, 0xc8, 0xcc) and len(body) >= 5]


def jpeg_tables_fit(data):
    """True when every Huffman table segment holds exactly the symbols its 16 code-length counts announce."""
    for marker, body in jpeg_segments(data):
        while marker == 0xc4 and body:
            if len(body) < 17 or len(body) < 17 + sum(body[1:17]):
                return False
            body = body[17 + sum(body[1:17]):]
    return True


def svg_violations(data):
    """Independent safety reading of an SVG document: everything a safe standalone vector export must not have."""
    text = data.decode('utf-8-sig')
    lowered = text.lower().replace('http://www.w3.org/2000/svg', '')
    faults = [needle for needle in ('<!doctype', '<!entity', '<![cdata[', '<?xml-stylesheet', 'javascript:', 'http:', 'https:',
                                    'data:', 'file:', '@import', 'xlink') if needle in lowered]
    root = ET.fromstring(re.sub(r'\A\s*<\?xml[^>]*\?>', '', text))
    identifiers = {node.get('id') for node in root.iter() if node.get('id')}
    for node in root.iter():
        if not node.tag.startswith(SVG_NAMESPACE) or node.tag[len(SVG_NAMESPACE):] not in SVG_ELEMENTS:
            faults.append(f'element {node.tag}')
        if (node.text or '').strip() or (node.tail or '').strip():
            faults.append('character data')
        for name, value in node.attrib.items():
            if name.lower().startswith('on') or name.startswith('{') or name in ('href', 'src'):
                faults.append(f'attribute {name}')
            for reference in re.findall(r'url\s*\(([^)]*)\)', value, re.I):
                if reference[:1] != '#' or reference[1:] not in identifiers:
                    faults.append(f'reference {reference}')
    return faults


@unittest.skipUnless(POSIX, 'asset publication needs POSIX directory descriptors')
class AssetExchangeIoInvariants(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.dir = Path(temporary.name).resolve()

    def test_no_cut_short_export_is_accepted(self):
        """D23: for valid PNG, baseline and progressive JPEG, PDF and SVG exports, `measure` accepts the whole
        file and refuses every strict prefix with ValueError (never another exception), except a prefix that
        only loses trailing whitespace, which measures the same. 25 generated PNG/PDF samples plus the fixed
        JPEG and SVG samples, every prefix length."""
        prefixes = 0
        for seed in range(25):
            rng = random.Random(seed)
            samples = [('PNG', png_sample(rng)), ('PDF', pdf_sample(rng))]
            if seed == 0:
                samples += [('JPG', JPEG_BASELINE), ('JPG', JPEG_PROGRESSIVE), ('SVG', SVG_SAMPLE.encode())]
            for kind, data in samples:
                with self.subTest(seed=seed, kind=kind):
                    whole = measured(data, kind)
                    self.assertIsNotNone(whole)
                    for length in range(len(data)):
                        size = measured(data[:length], kind)
                        prefixes += 1
                        if size is not None:
                            self.assertEqual((data[length:].strip(), size), (b'', whole), f'prefix of {length} bytes accepted')
        self.assertGreater(prefixes, 5000)

    def test_accepted_raster_mutants_declare_the_reported_size(self):
        """D24: after one to three random edits (bit flips, marker bytes, deletions, insertions, copies, moves)
        a PNG or JPEG is either refused with ValueError or still declares the size `measure` reports, according
        to independent readers written here: for PNG the signature, every chunk CRC, IHDR first, IDAT present
        and IEND last must hold and IHDR must carry that size; for JPEG a frame header among the leading marker
        segments must carry it. 300 mutants of each of five samples.
        Controls: the untouched samples are accepted with the size both readers find; a PNG whose IHDR width was
        edited without fixing the CRC is refused by `measure` and by the independent reader.
        Not claimed: that an accepted JPEG is decodable, or that it has only one frame header (D25)."""
        samples = [('PNG', png_sample(random.Random(seed))) for seed in range(3)]
        samples += [('JPG', JPEG_BASELINE), ('JPG', JPEG_PROGRESSIVE)]
        accepted = {'PNG': 0, 'JPG': 0}
        for index, (kind, data) in enumerate(samples):
            self.assertEqual(measured(data, kind), png_structure(data) if kind == 'PNG' else jpeg_frame_sizes(data)[0])
            for seed in range(300):
                with self.subTest(sample=index, seed=seed):
                    mutant = mutate(data, random.Random(f'{index}:{seed}'))
                    size = measured(mutant, kind)
                    if size is None:
                        continue
                    accepted[kind] += 1
                    if kind == 'PNG':
                        self.assertEqual(png_structure(mutant), size)
                    else:
                        self.assertIn(size, jpeg_frame_sizes(mutant))
        self.assertGreater(accepted['JPG'], 100, 'the JPEG mutants never reached the size comparison')
        forged = bytearray(samples[0][1])
        forged[19] ^= 0x10
        self.assertEqual((measured(bytes(forged), 'PNG'), png_structure(bytes(forged))), (None, None))

    def test_counterexample_jpegs_that_no_decoder_can_use_are_accepted(self):
        """D25 (counterexample): a JPEG that `measure` accepts is structurally sound: its tables fit their
        segments and it has one frame header, the one whose size is reported.

        Two minimal inputs, both made from the intact 199-byte baseline sample (9 x 5 px):
        1. one byte changed: the first code-length count of the first Huffman table set to 0xFF, so the table
           announces more symbols than its segment holds;
        2. thirteen bytes inserted: a second frame header (SOF3, 100 x 50 px) right after the real one.
        Expected: ValueError for both. Observed: both are accepted as 9 x 5 px, exactly like the intact file.
        (Checked once by hand with Pillow 13: it cannot decode either, and it reports input 2 as 100 x 50.)
        Why it matters: `measure` is the gate that keeps bad native bytes out of the project, but for JPEG it
        checks only the outer framing and the first SOF0-SOF2 header, where PNG is protected by chunk CRCs
        (D24: every PNG mutant with a damaged chunk is refused). A corrupt JPEG is published as a valid asset, and with input 2
        the recorded size differs from the one a reader of the file's header sees. Needs damaged or crafted
        bytes from the exporter or the relay; not reachable while Figma returns intact exports.
        """
        table = JPEG_BASELINE.index(b'\xff\xc4') + 5
        frame = JPEG_BASELINE.index(b'\xff\xc0')
        after_frame = frame + 2 + int.from_bytes(JPEG_BASELINE[frame + 2:frame + 4], 'big')
        second_frame = b'\xff\xc3' + struct.pack('>HBHHB', 11, 8, 50, 100, 1) + b'\x01\x11\x00'
        overfull = JPEG_BASELINE[:table] + b'\xff' + JPEG_BASELINE[table + 1:]
        two_frames = JPEG_BASELINE[:after_frame] + second_frame + JPEG_BASELINE[after_frame:]
        sound = jpeg_tables_fit(JPEG_BASELINE) and jpeg_frame_sizes(JPEG_BASELINE) == [(9, 5)]
        if not sound or measured(JPEG_BASELINE, 'JPG') != (9, 5):
            self.skipTest('the sample is not the expected baseline JPEG')
        if jpeg_tables_fit(overfull) or jpeg_frame_sizes(two_frames) != [(9, 5), (100, 50)]:
            self.skipTest('the sample is not the expected baseline JPEG')
        self.assertEqual({'a Huffman table larger than its segment': measured(overfull, 'JPG'),
                          'a second frame header of another size': measured(two_frames, 'JPG')},
                         {'a Huffman table larger than its segment': None, 'a second frame header of another size': None})

    def test_the_svg_validator_admits_only_inert_local_vector_content(self):
        """D26: `measure(..., 'SVG')` is an allow-list. Every hostile construct inserted into a valid export is
        refused: script, style, foreignObject, text, image, use, animation, links, event handlers, style
        attributes, external or dangling or wrongly typed `url()` references (also entity-encoded), foreign
        namespaces, duplicate or malformed ids, a nested svg, a gradient stop outside a gradient, CDATA,
        entities, DOCTYPE and processing instructions. And of
        2000 randomly edited documents (edits biased towards markup tokens) every accepted one passes an
        independent reading: only known vector elements in the SVG namespace, no character data, no `on*`,
        `href`, `src` or namespaced attribute, every `url()` pointing at an id defined in the same file, no
        scheme, DOCTYPE, entity or CDATA anywhere.
        Controls: the same insertion point accepts harmless siblings, and the independent reading flags a
        script element and an external reference when asked directly."""
        sample = SVG_SAMPLE.encode()
        self.assertEqual((measured(sample, 'SVG'), svg_violations(sample)), ((80.0, 60.0), []))
        for payload in HARMLESS_SVG:
            with self.subTest(harmless=payload):
                self.assertEqual(measured(sample.replace(b'</svg>', payload.encode() + b'</svg>'), 'SVG'), (80.0, 60.0))
        for payload in HOSTILE_SVG:
            with self.subTest(hostile=payload):
                where = b'<svg' if payload.startswith(('<!DOCTYPE', '<?')) else b'</svg>'
                document = sample.replace(where, payload.encode() + where, 1)
                self.assertIsNone(measured(document, 'SVG'))
        self.assertTrue(svg_violations(sample.replace(b'</svg>', b'<script/></svg>')))
        self.assertTrue(svg_violations(sample.replace(b'url(#g)', b'url(https://example.invalid/g)')))
        tokens = ['<', '>', '/', '"', '=', ' ', 'url(', '#', 'on', 'href', ':', '&', ';', '<!--', '-->', '<?', '?>', '<!',
                  'script', 'style', 'id', 'x', '\x00', '1', 'e9', '%', 'px', 'c', 'g']
        tokens = [token.encode() for token in tokens]
        accepted = 0
        for seed in range(2000):
            mutant = mutate(sample, random.Random(seed), tokens)
            if measured(mutant, 'SVG') is not None:
                accepted += 1
                self.assertEqual(svg_violations(mutant), [], f'seed {seed}: {mutant!r}')
        self.assertGreater(accepted, 20, 'the mutants never reached the independent reading')

    def test_accepted_relative_paths_and_filenames_cannot_leave_their_directory(self):
        """D27: whatever string `path_parts` accepts stays inside the directory it is joined to: each part is a
        plain ASCII name that is not `.` or `..`, has no separator, NUL, backslash or leading dot or dash, so the
        normalised join is a strict descendant of the root; and whatever `check_filename` accepts is a single
        such part whose extension belongs to the stated format. 1000 strings generated from hostile pieces.
        Controls: known escapes are refused and plain names are accepted, so the generator exercises both."""
        pieces = ['a', 'B7', 'logo', '.', '..', '/', '\\', '\x00', ' ', '-', '_', '.svg', '.PNG', '.jpeg', '.pdf', 'é', '한',
                  '\n', 'x' * 130, '%2e%2e', ':', '~', 'CON', 'aux.png']
        root, verdicts = '/srv/project', set()
        for seed in range(1000):
            rng = random.Random(seed)
            value = ''.join(rng.choice(pieces) for _ in range(rng.randint(1, 6)))
            with self.subTest(seed=seed, value=value[:40]):
                try:
                    parts = asset_io.path_parts(value)
                except ValueError:
                    parts = None
                verdicts.add(parts is not None)
                if parts is not None:
                    self.assertEqual('/'.join(parts), value)
                    for part in parts:
                        self.assertRegex(part, r'\A[A-Za-z0-9][A-Za-z0-9_.-]{0,127}\Z')
                    joined = os.path.normpath(os.path.join(root, *parts))
                    self.assertTrue(joined.startswith(root + '/') and joined.count('/') == root.count('/') + len(parts))
                for kind, extensions in (('PNG', ('.png',)), ('JPG', ('.jpg', '.jpeg')), ('SVG', ('.svg',)), ('PDF', ('.pdf',))):
                    try:
                        asset_io.check_filename(value, kind)
                    except ValueError:
                        continue
                    self.assertEqual(parts, [value])
                    self.assertTrue(value.lower().endswith(extensions))
                    self.assertEqual(asset_io.filename_format(value), kind)
        self.assertEqual(verdicts, {True, False})
        escapes = ('..', '../x', '/etc/passwd', 'a/../b', 'a//b', 'a/./b', '.hidden', '-flag', 'a\\b', 'a\x00b', 'a/', '',
                   'é.png', 5, None)
        for escape in escapes:
            with self.subTest(escape=escape), self.assertRaises(ValueError):
                asset_io.path_parts(escape)
        self.assertEqual(asset_io.path_parts('assets/icons/logo-2.svg'), ['assets', 'icons', 'logo-2.svg'])

    def test_publication_histories_match_a_compare_and_swap_model(self):
        """D28: over random histories of `publish` calls and outside edits in one directory, each result and the
        directory afterwards equal a compare-and-swap model: bytes already equal -> `unchanged`; current bytes
        different from the reviewed baseline (including "expected absent" and "expected present") -> `conflict`
        and nothing written; `write=False` -> `ready` and nothing written; otherwise `written`. So a file the
        caller has not reviewed is never overwritten and a dry run never writes. `before_sha256`/`after_sha256`
        are the digests of what was there before and after; a new file is created 0600 whatever the umask, a
        replaced file keeps the mode it had; no staging entry survives a call."""
        payloads = [b'', b'one', b'two' * 400, b'three\n']
        for seed in range(CASES):
            rng = random.Random(seed)
            with self.subTest(seed=seed):
                folder = self.dir / f'd28-{seed}'
                folder.mkdir()
                files = {}  # name -> (bytes, mode)
                with asset_io.root_directory(folder, write=True) as parent:
                    for _ in range(rng.randint(4, 7)):
                        name = rng.choice(['logo.svg', 'card.png', 'Card.PNG.bak'])
                        current = files.get(name)
                        if rng.random() < 0.2:  # somebody else edits or removes the file
                            if current is not None and rng.random() < 0.4:
                                (folder / name).unlink()
                                del files[name]
                            else:
                                files[name] = (rng.choice(payloads), rng.choice([0o644, 0o600, 0o640]))
                                (folder / name).write_bytes(files[name][0])
                                os.chmod(folder / name, files[name][1])
                            continue
                        data, write = rng.choice(payloads), rng.random() < 0.7
                        digest = None if current is None else sha(current[0])
                        baseline = rng.choice([digest, digest, digest, None, sha(rng.choice(payloads))])
                        with umask(rng.choice([0, 0o022, 0o077])):
                            result = asset_io.publish(parent, name, data, baseline, write=write)
                        if current is not None and current[0] == data:
                            status = 'unchanged'
                        elif baseline != digest:
                            status = 'conflict'
                        elif not write:
                            status = 'ready'
                        else:
                            status, files[name] = 'written', (data, current[1] if current else 0o600)
                        after = None if name not in files else sha(files[name][0])
                        self.assertEqual((result['status'], result['before_sha256'], result['after_sha256']),
                                         (status, digest, after))
                        self.assertEqual(asset_io.observed_sha(parent, name), after)
                        self.assertEqual(tree(folder), {key: ('file', mode, content) for key, (content, mode) in files.items()})


if __name__ == '__main__':
    unittest.main()
