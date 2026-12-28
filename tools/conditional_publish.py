"""Compare and publish a local file through an open directory descriptor."""
from contextlib import contextmanager
import ctypes
import errno
import hashlib
import os
from pathlib import Path
import secrets
import stat
import sys

import private_io


@contextmanager
def directory(parts, *, start=None):
    fd = os.dup(start) if start is not None else os.open('/', os.O_DIRECTORY | os.O_RDONLY)
    try:
        for part in parts:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


@contextmanager
def root_directory(path, *, write=False):
    try:
        import fcntl
    except ImportError as error:
        raise OSError(errno.ENOTSUP, 'Conditional publication requires POSIX file locking') from error
    parts = Path(path).expanduser().absolute().parts[1:]
    if '..' in parts:
        raise ValueError('Root directory must be an explicit path without traversal')
    with directory(parts) as fd:
        fcntl.flock(fd, fcntl.LOCK_EX if write else fcntl.LOCK_SH)
        yield fd


def read_file(parent, name, limit=None, *, missing=False, private=False):
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
    except FileNotFoundError:
        if missing:
            return None, None
        raise
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or (limit is not None and info.st_size > limit):
            raise ValueError('Expected a bounded regular file')
        if private and (info.st_uid != os.getuid() or info.st_mode & 0o077):
            raise ValueError('Expected an owner-only control file')
        data = stream.read() if limit is None else stream.read(limit + 1)
        if (limit is not None and len(data) > limit) or signature(os.fstat(fd)) != signature(info):
            raise ValueError('File changed while reading')
    return data, info


def signature(info):
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_mode,
            info.st_uid, info.st_gid, info.st_nlink, info.st_ctime_ns)


def exchange_files(source, destination, name):
    library = ctypes.CDLL(None, use_errno=True)
    if sys.platform == 'darwin':
        exchange = getattr(library, 'renameatx_np', None)  # RENAME_SWAP
    elif sys.platform.startswith('linux'):
        exchange = getattr(library, 'renameat2', None)  # RENAME_EXCHANGE
    else:
        exchange = None
    if exchange is None:
        raise OSError(errno.ENOTSUP, 'Atomic file exchange is unavailable')
    exchange.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint)
    exchange.restype = ctypes.c_int
    encoded = os.fsencode(name)
    if exchange(source, encoded, destination, encoded, 2) != 0:
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error))


class PublishConflict(ValueError):
    def __init__(self, recovery_path):
        self.recovery_path = recovery_path
        super().__init__(f'Could not verify the displaced entry after publication. Check '
                         f'{recovery_path} relative to the target directory for recovery.')


def observed_sha(parent, name, limit=None):
    """Digest of the entry now at name, or None when it is absent or no longer a readable regular file."""
    try:
        data = read_file(parent, name, limit, missing=True)[0]
    except (OSError, ValueError):
        return None
    return None if data is None else hashlib.sha256(data).hexdigest()


def publish(parent, name, data, baseline, *, write, limit=None, new_mode=0o644, temporary_prefix):
    """Compare-and-swap one file and report the hashes this call observed before and after it."""
    if Path(name).name != name or name in {'', '..'} or '/' in temporary_prefix:
        raise ValueError('Expected a basename and local staging prefix')
    before, info = read_file(parent, name, limit, missing=True)
    current = hashlib.sha256(before).hexdigest() if before is not None else None

    def result(status, reason=None, after=current):
        return {'status': status, 'before_sha256': current, 'after_sha256': after} | (
            {'reason': reason} if reason else {})

    def raced(reason):
        return result('conflict', reason, observed_sha(parent, name, limit))

    def written():
        after = observed_sha(parent, name, limit)
        if after != hashlib.sha256(data).hexdigest():
            return result('conflict', 'Target changed after publication', after)
        return result('written', after=after)

    if before == data:
        return result('unchanged')
    if current != baseline:
        return result('conflict', 'Target bytes differ from the reviewed baseline')
    if info is not None and info.st_nlink != 1:
        return result('conflict', f'Target has {info.st_nlink} hard links; replacing it would detach the other links')
    if not write:
        return result('ready')
    temporary = temporary_prefix + secrets.token_hex(16)
    os.mkdir(temporary, 0o700, dir_fd=parent)
    keep = False
    try:
        with directory([temporary], start=parent) as staging:
            try:
                private_io.atomic_write_dir_fd(staging, name, data, exclusive=True)
                if info is None:
                    if new_mode != private_io.PRIVATE_FILE_MODE:
                        os.chmod(name, new_mode, dir_fd=staging)
                    try:
                        os.link(name, name, src_dir_fd=staging, dst_dir_fd=parent, follow_symlinks=False)
                    except FileExistsError:
                        return raced('Target was created by another writer during publication')
                else:
                    with os.fdopen(os.open(name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=staging), 'rb') as stream:
                        os.fchmod(stream.fileno(), stat.S_IMODE(info.st_mode) & 0o777)
                        prepared = os.fstat(stream.fileno())
                    try:
                        latest = os.stat(name, dir_fd=parent, follow_symlinks=False)
                    except FileNotFoundError:
                        return raced('Target was removed during publication')
                    if signature(latest) != signature(info):
                        return raced('Target changed during publication')

                    # After the exchange even an unverified entry belongs to the editor.
                    recovery = f'{temporary}/{name}'
                    keep = True
                    try:
                        exchange_files(staging, parent, name)
                    except OSError as error:
                        try:
                            staged = os.stat(name, dir_fd=staging, follow_symlinks=False)
                        except OSError:
                            raise PublishConflict(recovery) from error
                        if signature(staged) != signature(prepared):
                            raise PublishConflict(recovery) from error
                        keep = False
                        if isinstance(error, FileNotFoundError):
                            return raced('Target was removed during publication')
                        raise

                    try:
                        displaced, moved = read_file(staging, name, limit)
                    except (OSError, ValueError) as error:
                        raise PublishConflict(recovery) from error
                    # Exchange can change ctime even if the inode and bytes match.
                    if displaced != before or signature(moved)[:-1] != signature(info)[:-1]:
                        raise PublishConflict(recovery)
                    # A program that still has the old file open can write into it unseen. No system call reports that.
                    keep = False
            finally:
                if not keep:
                    try:
                        os.unlink(name, dir_fd=staging)
                    except FileNotFoundError:
                        pass
    finally:
        if not keep:
            os.rmdir(temporary, dir_fd=parent)
    # Verify after unlinking the displaced staging entry so macOS APFS purges any stale RENAME_SWAP namecache entry.
    return written()
