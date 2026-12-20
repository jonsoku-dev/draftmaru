"""Owner-only content-addressable binary blob store for Figma Flow v2."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import re
import time

import figma_workspace
import local_endpoint
import private_io
import runtime_limits

_SHA256_RE = local_endpoint.SHA256_RE
_SHARD_RE = re.compile(r'[a-f0-9]{2}')
_MEDIA_TYPE_RE = re.compile(
    r'[A-Za-z0-9!#$&^_.+-]+/[A-Za-z0-9!#$&^_.+-]+'
    r'(?:\s*;\s*[A-Za-z0-9_.-]+=[A-Za-z0-9_.-]+)*'
)
_META_MAX_BYTES = 4096


def _blob_limits():
    return runtime_limits.LIMITS['blobStore']


def validate_digest(digest: str) -> str:
    """Validate and return a lowercase 64-char SHA-256 hex digest."""
    if not isinstance(digest, str) or not _SHA256_RE.fullmatch(digest):
        raise ValueError('Invalid SHA-256 blob digest')
    return digest


def validate_media_type(media_type: str) -> str:
    """Validate a bounded MIME media type string."""
    max_chars = _blob_limits()['maxMediaTypeChars']
    if (not isinstance(media_type, str) or not media_type
            or len(media_type) > max_chars or not _MEDIA_TYPE_RE.fullmatch(media_type)):
        raise ValueError('Invalid blob media type')
    return media_type


def _ensure_private_subdir(parent: Path, name: str) -> Path:
    target = parent / name
    if target.is_symlink():
        raise ValueError(f'Refusing symlink in blob store: {name}')
    if not target.exists():
        try:
            target.mkdir(mode=private_io.PRIVATE_DIR_MODE, exist_ok=True)
        except OSError:
            if not target.exists():
                raise
    if target.is_symlink() or not target.is_dir():
        raise ValueError(f'Expected directory in blob store: {name}')
    if os.name == 'posix':
        info = target.stat()
        if info.st_uid != os.getuid():
            raise ValueError(f'Blob store directory must be owned by current user: {name}')
        if info.st_mode & 0o077:
            os.chmod(target, private_io.PRIVATE_DIR_MODE)
    return target


def _check_existing_dir(path: Path) -> Path | None:
    if path.is_symlink():
        raise ValueError(f'Refusing symlink in blob store: {path.name}')
    if not path.exists():
        return None
    if not path.is_dir():
        raise ValueError(f'Expected directory in blob store: {path.name}')
    if os.name == 'posix':
        info = path.stat()
        if info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ValueError('Blob store directories must be owner-only (0700)')
    return path


def _check_regular_file(path: Path, limit: int, label: str) -> Path:
    if path.is_symlink() or not path.is_file():
        raise ValueError(f'{label} must be a regular file without symlinks')
    info = path.stat()
    if info.st_size > limit:
        raise ValueError(f'{label} exceeds maximum byte limit')
    if os.name == 'posix' and (info.st_uid != os.getuid() or info.st_mode & 0o077):
        raise ValueError(f'{label} must be owner-only (0600)')
    return path


def blobs_dir(root) -> Path:
    """Return and ensure ``<workspace>/.control/blobs`` with 0700 permissions."""
    workspace = figma_workspace.private_dir(root)
    control_dir = _ensure_private_subdir(workspace, '.control')
    return _ensure_private_subdir(control_dir, 'blobs')


def _existing_blobs_dir(root) -> Path | None:
    workspace = figma_workspace.private_dir(root)
    control_dir = _check_existing_dir(workspace / '.control')
    if control_dir is None:
        return None
    return _check_existing_dir(control_dir / 'blobs')


def _blob_paths(base: Path, digest: str, *, create_shard: bool) -> tuple[Path, Path]:
    prefix = digest[:2]
    shard = _ensure_private_subdir(base, prefix) if create_shard else _check_existing_dir(base / prefix)
    if shard is None:
        shard = base / prefix
    return shard / digest, shard / f'{digest}.meta.json'


def put_blob(root, data: bytes | bytearray | memoryview, *, media_type: str = 'application/octet-stream') -> dict:
    """Store ``data`` by SHA-256 digest without symlinks or duplicate writes."""
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise ValueError('Blob data must be bytes-like')
    raw = bytes(data)
    max_bytes = _blob_limits()['maxBlobBytes']
    if len(raw) > max_bytes:
        raise ValueError('Blob exceeds maximum byte limit')
    clean_media_type = validate_media_type(media_type)
    digest = hashlib.sha256(raw).hexdigest()

    base = blobs_dir(root)
    blob_path, meta_path = _blob_paths(base, digest, create_shard=True)

    if blob_path.is_symlink():
        raise ValueError('Refusing symlink blob target')
    if meta_path.is_symlink():
        raise ValueError('Refusing symlink blob metadata target')

    if blob_path.exists():
        _check_regular_file(blob_path, max_bytes, 'Blob file')
        existing = blob_path.read_bytes()
        if hashlib.sha256(existing).hexdigest() == digest:
            existing_meta = get_blob_meta(root, digest)
            if existing_meta is None:
                meta = {
                    'sha256': digest,
                    'bytes': len(raw),
                    'media_type': clean_media_type,
                    'stored_at': time.time(),
                }
                private_io.atomic_write_json(meta_path, meta, create_parent=False)
                stored_type = clean_media_type
            else:
                stored_type = existing_meta['media_type']
            return {
                'sha256': digest,
                'bytes': len(raw),
                'media_type': stored_type,
                'existed': True,
            }

    private_io.atomic_write(blob_path, raw, create_parent=False, mode=private_io.PRIVATE_FILE_MODE)
    meta = {
        'sha256': digest,
        'bytes': len(raw),
        'media_type': clean_media_type,
        'stored_at': time.time(),
    }
    private_io.atomic_write_json(meta_path, meta, create_parent=False)
    return {
        'sha256': digest,
        'bytes': len(raw),
        'media_type': clean_media_type,
        'existed': False,
    }


def get_blob(root, digest: str, *, verify: bool = True) -> bytes:
    """Read and optionally integrity-verify stored blob bytes for ``digest``."""
    clean_digest = validate_digest(digest)
    base = _existing_blobs_dir(root)
    if base is None:
        raise FileNotFoundError(f'Blob not found: {clean_digest}')
    shard = _check_existing_dir(base / clean_digest[:2])
    if shard is None:
        raise FileNotFoundError(f'Blob not found: {clean_digest}')
    blob_path = shard / clean_digest
    if not blob_path.exists() and not blob_path.is_symlink():
        raise FileNotFoundError(f'Blob not found: {clean_digest}')
    _check_regular_file(blob_path, _blob_limits()['maxBlobBytes'], 'Blob file')
    raw = blob_path.read_bytes()
    if verify and hashlib.sha256(raw).hexdigest() != clean_digest:
        raise ValueError('Blob checksum mismatch')
    return raw


def get_blob_meta(root, digest: str) -> dict | None:
    """Return validated metadata for ``digest``, or ``None`` if absent."""
    clean_digest = validate_digest(digest)
    base = _existing_blobs_dir(root)
    if base is None:
        return None
    shard = _check_existing_dir(base / clean_digest[:2])
    if shard is None:
        return None
    meta_path = shard / f'{clean_digest}.meta.json'
    if not meta_path.exists() and not meta_path.is_symlink():
        return None
    try:
        data = private_io.read_private_json(meta_path, limit=_META_MAX_BYTES, label='Blob metadata')
    except (OSError, ValueError, UnicodeDecodeError):
        return None
    if (data.get('sha256') != clean_digest
            or type(data.get('bytes')) is not int or data['bytes'] < 0
            or not isinstance(data.get('media_type'), str)):
        return None
    return {
        'sha256': data['sha256'],
        'bytes': data['bytes'],
        'media_type': data['media_type'],
        'stored_at': data.get('stored_at'),
    }


def has_blob(root, digest: str) -> bool:
    """Return True if ``digest`` exists as a valid owner-only regular blob file."""
    clean_digest = validate_digest(digest)
    base = _existing_blobs_dir(root)
    if base is None:
        return False
    shard = _check_existing_dir(base / clean_digest[:2])
    if shard is None:
        return False
    blob_path = shard / clean_digest
    if blob_path.is_symlink() or not blob_path.is_file():
        return False
    _check_regular_file(blob_path, _blob_limits()['maxBlobBytes'], 'Blob file')
    return True


def stat_store(root) -> dict:
    """Return ``{'blobs': count, 'total_bytes': bytes}`` for all stored blobs."""
    base = _existing_blobs_dir(root)
    if base is None:
        return {'blobs': 0, 'total_bytes': 0}
    count = 0
    total_bytes = 0
    for shard in sorted(base.iterdir()):
        if shard.is_symlink() or not _SHARD_RE.fullmatch(shard.name) or not shard.is_dir():
            continue
        _check_existing_dir(shard)
        for entry in shard.iterdir():
            if entry.is_symlink():
                raise ValueError('Refusing symlink in blob store')
            if _SHA256_RE.fullmatch(entry.name) and entry.is_file():
                _check_regular_file(entry, _blob_limits()['maxBlobBytes'], 'Blob file')
                count += 1
                total_bytes += entry.stat().st_size
    return {'blobs': count, 'total_bytes': total_bytes}


def prune_blobs(root, keep_digests: set[str] | frozenset[str] | list[str] | tuple[str, ...]) -> int:
    """Remove unreferenced blobs and sidecar metadata; returns removed blob count."""
    keep = {validate_digest(item) for item in keep_digests}
    base = _existing_blobs_dir(root)
    if base is None:
        return 0
    removed = 0
    for shard in sorted(base.iterdir()):
        if shard.is_symlink():
            raise ValueError('Refusing symlink shard in blob store')
        if not _SHARD_RE.fullmatch(shard.name) or not shard.is_dir():
            continue
        _check_existing_dir(shard)
        entries = list(shard.iterdir())
        for entry in entries:
            if entry.is_symlink():
                raise ValueError('Refusing symlink in blob store')
        for entry in entries:
            name = entry.name
            if _SHA256_RE.fullmatch(name) and name not in keep and entry.is_file():
                entry.unlink()
                removed += 1
                meta = shard / f'{name}.meta.json'
                if meta.exists() and not meta.is_symlink() and meta.is_file():
                    meta.unlink()
            elif name.endswith('.meta.json'):
                digest = name[:-10]
                if _SHA256_RE.fullmatch(digest) and digest not in keep and entry.is_file():
                    if not (shard / digest).exists():
                        entry.unlink()
        if not any(shard.iterdir()):
            shard.rmdir()
    return removed
