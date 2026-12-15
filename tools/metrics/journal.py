"""Private bounded diagnostics history, independent of configured metrics export."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import stat
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

if os.name == 'posix':
    import fcntl

from . import local_context
from .adapters.sink_jsonl import JsonlFileSinkAdapter
from .registry import load_schema
from .types import LIVE_GAP_REASONS, MetricSample, now_iso

MAX_BYTES = 1024 * 1024
MAX_BACKUPS = 3
_MAX_UTC_TIMESTAMP = 253402300799
_DIRECTORY = 'metrics-local'
_FILENAME = 'events.jsonl'
_VERSION = re.compile(r'[0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,4}')
_POLICY_PATH = Path(__file__).resolve().parents[2] / 'library' / 'figma-profile' / 'policy.json'
_TASK_OPERATIONS = json.loads(_POLICY_PATH.read_bytes())['taskOperations']
_TASK_KINDS = {*_TASK_OPERATIONS, 'unknown'}
_OPERATIONS = {operation for operations in _TASK_OPERATIONS.values() for operation in operations} | {'unknown'}
_STATES = {'ok', 'error', 'uncertain', 'expired', 'unknown'}
_OPERATIONS_LABELS = {'task_kind': _TASK_KINDS, 'operation': _OPERATIONS}
_TERMINAL_LABELS = {**_OPERATIONS_LABELS, 'state': _STATES}
_BOOL_TEXT = {'true', 'false'}
_CONTEXT_METRIC = 'figma_flow_operations_total'
_LABELS = {
    'figma_flow_operations_total': _TERMINAL_LABELS,
    'figma_flow_operation_queue_ms': _TERMINAL_LABELS,
    'figma_flow_operation_plugin_ms': _TERMINAL_LABELS,
    'figma_flow_operation_e2e_ms': _TERMINAL_LABELS,
    'figma_flow_readback_bytes': {**_OPERATIONS_LABELS, 'route': {'normal', 'large'}},
    'figma_flow_live_changes_total': {
        'change_type': {'CREATE', 'DELETE', 'PROPERTY_CHANGE', 'unknown'},
        'origin': {'figma-flow-plugin', 'unknown'},
    },
    'figma_flow_live_change_gaps_total': {'reason': LIVE_GAP_REASONS},
    'figma_flow_tasks_prepared_total': {
        'kind': _TASK_KINDS,
        'status': {'prepared', 'unchanged', 'metadata-updated'},
    },
    'figma_flow_workspace_tasks_count': {'kind': _TASK_KINDS},
    'figma_flow_quality_checks_total': {'passed': _BOOL_TEXT, 'strict': _BOOL_TEXT},
    'figma_flow_quality_issues_total': {'severity': {'error', 'warning'}},
    'figma_flow_native_read_ms': {
        'workload': {'discovery-full-default', 'discovery-full-timed', 'discovery-full-diagnostic', 'unknown'},
        'state': _STATES | {'missing-readback', 'workload-mismatch', 'not-full-discovery', 'scope-mismatch',
                            'invalid-counts', 'runner-timeout', 'cli-error'},
    },
}


def _retained_row(row: Any, schema: dict[str, Any]) -> dict[str, Any] | None:
    if not isinstance(row, dict) or not isinstance(name := row.get('name'), str):
        return None
    spec = schema['metrics'].get(name)
    if not spec or row.get('source') != spec['source'] or row.get('kind') != spec['type']:
        return None
    labels = row.get('labels')
    if not isinstance(labels, dict):
        return None
    if name == 'figma_flow_retouch_checks_total':
        diagnostics = schema['diagnostics']
        vocabularies = {'operation': diagnostics['operations'], 'outcome': diagnostics['outcomes']}
    elif name == 'figma_flow_retouch_issues_total':
        diagnostics = schema['diagnostics']
        reason = labels.get('reason')
        stages = diagnostics['issueStages']
        if not isinstance(reason, str) or reason not in stages:
            return None
        vocabularies = {'operation': diagnostics['operations'], 'reason': stages, 'stage': (stages[reason],)}
    else:
        vocabularies = _LABELS.get(name)
    if vocabularies is None or any(not isinstance(labels.get(key), str) or labels[key] not in allowed
                                    for key, allowed in vocabularies.items()):
        return None
    value, timestamp, version = row.get('value'), row.get('timestamp_unix'), row.get('plugin_version')
    if (type(value) not in (int, float) or not 0 <= value <= 10 ** 9
            or (spec['type'] == 'counter' and (value < 1 or value != int(value)))
            or type(timestamp) not in (int, float) or not 0 < timestamp < _MAX_UTC_TIMESTAMP
            or not isinstance(version, str) or not _VERSION.fullmatch(version)):
        return None
    retained = {
        'name': name, 'source': spec['source'], 'kind': spec['type'], 'value': value,
        'labels': {key: labels[key] for key in vocabularies},
        'timestamp_unix': timestamp, 'timestamp_iso': now_iso(round(timestamp * 1_000_000_000)),
        'plugin_version': version,
    }
    if name == _CONTEXT_METRIC and 'context' in row and (context := local_context.validate(row['context'])):
        retained['context'] = context  # Rows without context, or with an invalid one, keep their metric.
    return retained


def _check_private(info: os.stat_result, *, directory: bool = False) -> None:
    correct_type = stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode)
    if (not correct_type or info.st_uid != os.getuid() or info.st_mode & 0o077
            or (not directory and (info.st_nlink != 1 or info.st_size > MAX_BYTES))):
        raise ValueError('Local metrics journal requires bounded owner-only regular files and directories')


def _journal_directory(workspace_root: str | Path) -> Path:
    return Path(workspace_root).expanduser().absolute() / _DIRECTORY


def owns_path(workspace_root: str | Path, path: Path) -> bool:
    """Reserve the journal location against other JSONL exporters."""
    return path.resolve().is_relative_to(_journal_directory(workspace_root).resolve())


def _journal_files() -> list[str]:
    return [f'{_FILENAME}.{index}' for index in range(MAX_BACKUPS, 0, -1)] + [_FILENAME]


@contextmanager
def _locked_directory(directory: Path, *, create: bool = False) -> Iterator[int]:
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    workspace_fd = os.open(directory.parent, flags)
    try:
        _check_private(os.fstat(workspace_fd), directory=True)
        if create:
            try:
                os.mkdir(directory.name, mode=0o700, dir_fd=workspace_fd)
                os.fsync(workspace_fd)
            except FileExistsError:
                pass
        journal_fd = os.open(directory.name, flags, dir_fd=workspace_fd)
        try:
            _check_private(os.fstat(journal_fd), directory=True)
            fcntl.flock(journal_fd, fcntl.LOCK_EX if create else fcntl.LOCK_SH)
            yield journal_fd
        finally:
            os.close(journal_fd)
    finally:
        os.close(workspace_fd)


class LocalJournalSink(JsonlFileSinkAdapter):
    """Use JSONL rotation with private paths and an interprocess lock."""

    def __init__(self, workspace_root: str | Path, schema: dict[str, Any], plugin_version: str):
        super().__init__({
            'id': 'local-journal', 'type': 'jsonl-file',
            'path': str(_journal_directory(workspace_root) / _FILENAME),
            'max_bytes': MAX_BYTES, 'max_files': MAX_BACKUPS,
            'batch_size': 50, 'flush_interval_sec': 1, 'max_retries': 0,
        })
        self.schema = schema
        self.plugin_version = plugin_version

    def event(self, sample: MetricSample, *, context: dict[str, Any] | None = None) -> dict[str, Any] | None:
        """Build a journal row; only operation totals keep the bounded local design context."""
        row = {
            'name': sample.name, 'source': sample.source, 'kind': sample.kind,
            'value': sample.value, 'labels': sample.labels,
            'timestamp_unix': round(sample.timestamp_ns / 1_000_000_000, 6), 'plugin_version': self.plugin_version,
        }
        if sample.name == _CONTEXT_METRIC and context is not None:
            row['context'] = context
        return _retained_row(row, self.schema)

    def _persist(self, target: Path, payload: bytes) -> None:
        if len(payload) + 1 > MAX_BYTES:
            raise ValueError('Local metrics event batch exceeds journal cap')
        with _locked_directory(target.parent, create=True) as directory_fd:
            for name in _journal_files():
                try:
                    _check_private(os.stat(name, dir_fd=directory_fd, follow_symlinks=False))
                except FileNotFoundError:
                    continue
            rotated = self._rotate_if_needed(Path(target.name), len(payload) + 1, dir_fd=directory_fd)
            flags = os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW | os.O_NONBLOCK
            fd = os.open(target.name, flags, 0o600, dir_fd=directory_fd)
            with os.fdopen(fd, 'ab') as stream:
                info = os.fstat(fd)
                _check_private(info)
                if info.st_size and os.pread(fd, 1, info.st_size - 1) != b'\n':
                    stream.write(b'\n')  # Keep a previous interrupted write from corrupting the next row.
                stream.write(payload)
                stream.flush()
                os.fsync(fd)
            if rotated or info.st_size == 0:
                os.fsync(directory_fd)


def iter_local_events(workspace_root: str | Path) -> Iterator[dict[str, Any]]:
    """Read only validated records in timestamp order, without relying on a running relay."""
    if os.name != 'posix':
        return
    directory = _journal_directory(workspace_root)
    schema = load_schema()
    records = []
    try:
        with _locked_directory(directory) as directory_fd:
            for name in _journal_files():
                try:
                    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory_fd)
                    with os.fdopen(fd, 'rb') as stream:
                        _check_private(os.fstat(fd))
                        for line in stream.read(MAX_BYTES).splitlines(keepends=True):
                            if not line.endswith(b'\n'):
                                continue
                            try:
                                row = _retained_row(json.loads(line), schema)
                            except (ValueError, RecursionError):
                                continue
                            if row is not None:
                                records.append(row)
                except FileNotFoundError:
                    continue
    except FileNotFoundError:
        return
    yield from sorted(records, key=lambda row: row['timestamp_unix'])
