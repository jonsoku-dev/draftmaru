"""Single owner of owner-only (0600) atomic file writes."""
from __future__ import annotations

from contextlib import contextmanager
import errno
import json
import os
from pathlib import Path
import secrets
import shutil
import stat
import sys
import tempfile

try:
    from .graph_document import decode_json as _decode_json
except ImportError:
    from graph_document import decode_json as _decode_json

DISK_ERRORS = (errno.ENOSPC, errno.EDQUOT, errno.EROFS)
# Another output path can solve these; the input is not the problem.
OUTPUT_ERRORS = (errno.EEXIST, *DISK_ERRORS)
PRIVATE_FILE_MODE = 0o600
PRIVATE_DIR_MODE = 0o700
_OS_ROOT_SYMLINKS = (
    frozenset({Path('/var'), Path('/tmp'), Path('/etc')})
    if sys.platform == 'darwin'
    else frozenset()
)


def disk_refusal(error) -> str | None:
    """What to tell the user when the disk refused a write, without the path. None for any other error."""
    if getattr(error, 'errno', None) in DISK_ERRORS:
        return f'the disk refused a write: {error.strerror}. Free some space on it or make it writable'
    return None


def has_user_symlink_ancestor(path) -> bool:
    """True when ``path`` or any non-system ancestor is a symlink."""
    candidate = Path(path).expanduser().absolute()
    return any(p not in _OS_ROOT_SYMLINKS and p.is_symlink() for p in (candidate, *candidate.parents))


def ensure_private_parent(path) -> Path:
    """Create the parent directory owner-only and tighten it when it is group/world accessible."""
    if has_user_symlink_ancestor(path):
        raise ValueError('Output path must not traverse a symlinked directory')
    parent = Path(path).expanduser().absolute().parent
    if os.name == 'posix':
        parent.mkdir(mode=PRIVATE_DIR_MODE, parents=True, exist_ok=True)
        if parent.stat().st_mode & 0o077:
            os.chmod(parent, PRIVATE_DIR_MODE)
    else:
        parent.mkdir(parents=True, exist_ok=True)
    return parent


@contextmanager
def locked_update(path: Path):
    """Serialize read/modify/replace on this path. Keep the lock inode across replacements."""
    path = Path(path)
    if has_user_symlink_ancestor(path):
        raise ValueError('Refusing a symlinked lock directory')
    path.parent.mkdir(mode=PRIVATE_DIR_MODE, parents=True, exist_ok=True)
    lock_path = path.with_name(path.name + '.lock')
    if lock_path.is_symlink():
        raise ValueError('Refusing a symlink lock')
    flags = os.O_RDWR | os.O_CREAT | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0)
    fd = os.open(lock_path, flags, PRIVATE_FILE_MODE)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise ValueError('Private file lock must be a regular file')
        if os.name == 'posix':
            import fcntl
            if info.st_uid != os.getuid() or info.st_mode & 0o077:
                raise ValueError('Private file lock must be owner-only')
            fcntl.flock(fd, fcntl.LOCK_EX)
        else:
            import msvcrt
            msvcrt.locking(fd, msvcrt.LK_LOCK, 1)
        yield
    finally:
        os.close(fd)


def atomic_write(
    path,
    raw: bytes,
    *,
    create_parent: bool = False,
    mode: int = PRIVATE_FILE_MODE,
    fsync_dir: bool = False,
) -> None:
    """Replace ``path`` with ``raw`` via fsync + rename; defaults to owner-only (0600)."""
    path = Path(path)
    if has_user_symlink_ancestor(path):
        raise ValueError('Refusing a symlink output')
    if create_parent:
        # A folder that already exists can be the user's own, so it keeps its permissions; the file is owner-only.
        path.parent.mkdir(mode=PRIVATE_DIR_MODE, parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix='.' + path.name + '-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as stream:
            if os.name == 'posix':
                os.fchmod(stream.fileno(), mode)
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        if fsync_dir and os.name == 'posix':
            dir_fd = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(dir_fd)
            finally:
                os.close(dir_fd)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def atomic_write_dir_fd(
    parent_fd: int,
    name: str,
    raw: bytes,
    *,
    exclusive: bool = False,
    temp_prefix: str = '.tmp-',
) -> None:
    """Write ``name`` relative to an already-opened directory descriptor with O_NOFOLLOW (0600)."""
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_NOFOLLOW', 0)
    temporary = None
    try:
        candidate = temp_prefix + secrets.token_hex(12)
        descriptor = os.open(candidate, flags, PRIVATE_FILE_MODE, dir_fd=parent_fd)
        temporary = candidate
        with os.fdopen(descriptor, 'wb') as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        if exclusive:
            os.link(temporary, name, src_dir_fd=parent_fd, dst_dir_fd=parent_fd, follow_symlinks=False)
        else:
            os.replace(temporary, name, src_dir_fd=parent_fd, dst_dir_fd=parent_fd)
            temporary = None
    finally:
        if temporary:
            os.unlink(temporary, dir_fd=parent_fd)


def json_bytes(data) -> bytes:
    return (json.dumps(data, ensure_ascii=True, allow_nan=False, indent=2) + '\n').encode('utf-8')


def atomic_write_json(path, data, *, create_parent: bool = True) -> None:
    atomic_write(Path(path).expanduser().absolute(), json_bytes(data), create_parent=create_parent)


def write_new(path, content: bytes | str, *, mode: int | None = None) -> None:
    """Create a file that does not exist yet. A failed write leaves no file, so the same command can run again."""
    raw = content.encode('utf-8') if isinstance(content, str) else content
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_BINARY', 0)
    fd = os.open(path, flags, 0o666 if mode is None else mode)
    try:
        with os.fdopen(fd, 'wb') as stream:
            if mode is not None and os.name == 'posix':
                os.fchmod(stream.fileno(), mode)
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
    except BaseException:
        os.unlink(path)
        raise


@contextmanager
def new_folder(path, *, parents: bool = False, mode: int = 0o777):
    """Create a folder that does not exist yet and fill it. A failure leaves no folder, so the same command can run again."""
    path = Path(path)
    path.mkdir(mode=mode, parents=parents)
    try:
        yield path
    except BaseException:
        shutil.rmtree(path, ignore_errors=True)
        raise


def write_private_new(path, content: bytes | str) -> None:
    """Create a new owner-only (0600) file without overwrite, rejecting symlinked paths."""
    path = Path(path).expanduser().absolute()
    if any(parent.is_symlink() for parent in [path, *path.parents]) or not path.parent.is_dir():
        raise ValueError('Output parent must exist and must not contain symlinks.')
    if path.exists():
        raise ValueError('Output must be a new path with an existing parent.')
    write_new(path, content, mode=PRIVATE_FILE_MODE)


def read_private_json(path, *, limit: int, label: str = 'Private JSON', decoder=None) -> dict:
    """Read a bounded owner-only regular JSON object without following symlinks."""
    path = Path(path).expanduser().absolute()
    if has_user_symlink_ancestor(path):
        raise ValueError(f'{label} must be a bounded regular file without symlinks')
    flags = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0)
    try:
        fd = os.open(path, flags)
    except OSError as exc:
        raise ValueError(f'{label} must be a bounded regular file without symlinks') from exc
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
            raise ValueError(f'{label} must be a bounded regular file without symlinks')
        if os.name == 'posix':
            if info.st_mode & 0o077 or info.st_uid != os.getuid():
                raise ValueError(f'{label} requires owner-only permissions (0600)')
        with os.fdopen(fd, 'rb') as stream:
            fd = -1
            raw = stream.read(limit + 1)
    finally:
        if fd >= 0:
            os.close(fd)
    if len(raw) > limit:
        raise ValueError(f'{label} must be a bounded regular file without symlinks')
    data = decoder(raw) if decoder is not None else _decode_json(raw)
    if not isinstance(data, dict):
        raise ValueError(f'{label} root must be a JSON object')
    return data


def resolve_within(root, relative, *, reject_symlinks: bool = True, message: str = 'Unsafe relative path') -> Path:
    """Resolve ``relative`` inside ``root``, rejecting traversal and symlinks."""
    rel = Path(relative)
    if not str(relative) or rel.is_absolute() or '..' in rel.parts or not rel.parts:
        raise ValueError(message)
    root_path = Path(root)
    candidate = root_path / rel
    if reject_symlinks:
        current = root_path
        for component in rel.parts:
            current = current / component
            if current.is_symlink():
                raise ValueError(message)
        if candidate.is_symlink():
            raise ValueError(message)
    if not candidate.resolve().is_relative_to(root_path.resolve()):
        raise ValueError(message)
    return candidate
