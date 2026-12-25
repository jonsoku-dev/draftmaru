"""Durable, bounded journal for verified Figma-to-canonical change intake."""
import hashlib
import json
import os
import re
import secrets
import threading
import time
from pathlib import Path

import figma_workspace as workspace
import graph_document
import private_io

MAX_JOURNAL_BYTES = 16 * 1024 * 1024
# Release 4.2.1 and older could write a file that was one batch over the limit. Read it, so that the next write trims it.
MAX_BATCH_BYTES = 1024 * 1024

MAX_EVENTS = 500
MAX_STREAMS = 32
MAX_AGE = 7 * 24 * 60 * 60
SOURCE_TTL = 20
MAX_SOURCES = 16
MAX_RECENCY_JOURNALS = 64
KNOWN_PROPERTIES = frozenset(json.loads((Path(__file__).resolve().parents[1] /
                                        'library/figma-profile/policy.json').read_bytes())['nodeChangeProperties'])
CHANGE_TYPES = {'CREATE', 'DELETE', 'PROPERTY_CHANGE'}
_condition = threading.Condition()
_recency_by_path = {}
_touch_tick = 0


def _recency_key(path):
    try:
        return str(Path(path).resolve())
    except OSError:
        return str(path)


def _recency_for(path, *, create=False):
    rkey = _recency_key(path)
    entry = _recency_by_path.pop(rkey, None)
    if entry is None:
        if not create:
            return None
        entry = {'streams': {}, 'sources': {}}
        while len(_recency_by_path) >= MAX_RECENCY_JOURNALS:
            oldest_key = next(iter(_recency_by_path))
            _recency_by_path.pop(oldest_key, None)
    _recency_by_path[rkey] = entry
    return entry


def _key(file_key, page_id):
    return hashlib.sha256((file_key + '\0' + page_id).encode()).hexdigest()


def _source_key(scope):
    return hashlib.sha256((scope['generation'] + '\0' + scope['session_id']).encode()).hexdigest()


def _read(path):
    if path.is_symlink():
        raise ValueError('Refusing a symlink change journal')
    try:
        info = path.stat()
    except FileNotFoundError:
        _recency_by_path.pop(_recency_key(path), None)
        return {'schema': 'draftmaru-change-journal-v1', 'streams': {}}
    if not os.path.isfile(path) or info.st_size > MAX_JOURNAL_BYTES + MAX_BATCH_BYTES:
        raise ValueError('Invalid change journal')
    value = graph_document.decode_json(path.read_bytes())
    if not isinstance(value, dict) or value.get('schema') != 'draftmaru-change-journal-v1' or not isinstance(value.get('streams'), dict):
        raise ValueError('Invalid change journal')
    return value


def _write(path, value):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    raw = workspace.encode(value)
    while len(raw) > MAX_JOURNAL_BYTES and (times := sorted(row['at'] for stream in value['streams'].values() for row in stream['events'])):
        # Drop the oldest tenth of all events. query() then reports a cursor_expired gap.
        oldest = times[len(times) // 10]
        for stream in value['streams'].values():
            stream['events'] = [row for row in stream['events'] if row['at'] > oldest]
        raw = workspace.encode(value)
    workspace.atomic(path, raw)
    fd = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _stream(value, file_key, page_id, *, recency=None):
    key = _key(file_key, page_id)
    stream = value['streams'].get(key)
    if stream is None:
        if len(value['streams']) >= MAX_STREAMS:
            mem_streams = recency['streams'] if recency else {}
            oldest = min(
                value['streams'],
                key=lambda k: (1, mem_streams[k][1]) if k in mem_streams else (0, value['streams'][k].get('touched_at', 0)),
            )
            del value['streams'][oldest]
            if recency:
                recency['streams'].pop(oldest, None)
                for skey in [pair for pair in recency['sources'] if pair[0] == oldest]:
                    recency['sources'].pop(skey, None)
        stream = {'file_key': file_key, 'page_id': page_id, 'epoch': secrets.token_hex(16), 'seq': 0,
                  'events': [], 'sources': {}, 'scope': None, 'status': 'available', 'reason': None,
                  'touched_at': time.time()}
        value['streams'][key] = stream
    if 'sources' not in stream:
        stream['sources'] = {}
        old = stream.pop('source', None)
        if old:
            old_scope = {'generation': old['generation'], 'session_id': old['session_id']}
            stream['sources'][_source_key(old_scope)] = {**old, 'last_seen': stream.get('touched_at', time.time()),
                                                         'status': stream.get('status', 'available')}
    now = time.time()
    stream['touched_at'] = now
    stream['events'] = [row for row in stream['events'] if now - row['at'] <= MAX_AGE]
    return stream


def _append_gap(stream, reason, source_seq):
    stream['seq'] += 1
    gap = {'from': source_seq + 1, 'to': source_seq + 1, 'reason': reason}
    stream['events'].append({'at': time.time(), 'kind': 'gap', 'seq': stream['seq'], 'gap': gap})


def ingest(path, batch, verified_scope, *, reconnected=False, on_accepted=None):
    """Persist each source cursor independently before acknowledging its batch."""
    if not isinstance(batch, dict) or set(batch) - {'scope', 'cursor', 'events', 'gap', 'status', 'reason'} or not {'scope', 'cursor', 'events', 'gap', 'status'} <= set(batch):
        raise ValueError('Invalid native change batch')
    scope = batch['scope']
    if scope != verified_scope:
        raise ValueError('Native changes differ from the authenticated active page')
    cursor = batch['cursor']
    if not isinstance(cursor, dict) or set(cursor) != {'epoch', 'seq'} or not isinstance(cursor['epoch'], str) or not re.fullmatch(r'[a-f0-9]{32}', cursor['epoch']) or type(cursor['seq']) is not int or cursor['seq'] < 0:
        raise ValueError('Invalid native change cursor')
    status = batch['status']
    reason = batch.get('reason')
    if (status not in ('available', 'unavailable') or
            (status == 'unavailable' and reason != 'page-listener-unavailable') or
            (status == 'available' and reason is not None)):
        raise ValueError('Invalid native listener status')
    events = batch['events']
    if not isinstance(events, list) or len(events) > 100:
        raise ValueError('Invalid bounded native change events')
    prior_seq = -1
    for event in events:
        if not isinstance(event, dict) or set(event) - {'seq', 'node_id', 'type', 'properties', 'unknown_properties', 'properties_truncated', 'origin'} or not {'seq', 'node_id', 'type', 'properties', 'origin'} <= set(event):
            raise ValueError('Invalid native change event')
        if type(event['seq']) is not int or event['seq'] <= prior_seq or event['seq'] > cursor['seq']:
            raise ValueError('Native change sequence is not ordered')
        unknown = event.get('unknown_properties', [])
        if (not isinstance(event['node_id'], str) or not re.fullmatch(r'[A-Za-z0-9:;_-]{1,160}', event['node_id']) or
                (not isinstance(event['type'], str) or event['type'] not in CHANGE_TYPES) or not isinstance(event['properties'], list) or len(event['properties']) > 32 or
                any(not isinstance(item, str) or item not in KNOWN_PROPERTIES for item in event['properties']) or len(set(event['properties'])) != len(event['properties']) or
                not isinstance(unknown, list) or len(unknown) > 32 or
                any(not isinstance(item, str) or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,63}', item) or item in KNOWN_PROPERTIES for item in unknown) or
                len(set(unknown)) != len(unknown) or
                ('properties_truncated' in event and not isinstance(event['properties_truncated'], bool)) or
                (len(event['properties']) + len(unknown) > 32 and event.get('properties_truncated') is not True) or
                event['origin'] not in ('draftmaru-plugin', 'unknown')):
            raise ValueError('Invalid native change event fields')
        prior_seq = event['seq']
    gap = batch['gap']
    if gap is not None and (not isinstance(gap, dict) or set(gap) != {'from', 'to'} or
            type(gap['from']) is not int or type(gap['to']) is not int or not 1 <= gap['from'] <= gap['to'] <= cursor['seq']):
        raise ValueError('Invalid native change gap')
    if status == 'unavailable' and (events or gap is not None):
        raise ValueError('Unavailable listener batches cannot contain changes or gaps')
    global _touch_tick
    path = Path(path)
    with _condition:
        with private_io.locked_update(path):
            value = _read(path)
            recency = _recency_for(path, create=True)
            stream_key = _key(scope['file_key'], scope['page_id'])
            stream = _stream(value, scope['file_key'], scope['page_id'], recency=recency)
            sources = stream['sources']
            key = _source_key(scope)
            source = sources.get(key)
            source_created = source is None
            now = time.time()
            prior_status = source.get('status') if source else None
            rollover = False
            first_new_row = len(stream['events'])
            if source is None:
                if sources:
                    prior = max(sources.values(), key=lambda item: item.get('last_seen', 0))
                    _append_gap(stream, 'session_rollover', prior['cursor']['seq'])
                    rollover = True
                if len(sources) >= MAX_SOURCES:
                    mem_sources = recency['sources']
                    stale = [
                        item_key for item_key, item in sources.items()
                        if now - max(
                            item.get('last_seen', 0),
                            mem_sources[(stream_key, item_key)][0] if (stream_key, item_key) in mem_sources else 0,
                        ) > SOURCE_TTL
                    ]
                    evict = stale[0] if stale else min(
                        sources,
                        key=lambda item_key: (
                            (1, mem_sources[(stream_key, item_key)][1])
                            if (stream_key, item_key) in mem_sources
                            else (0, sources[item_key].get('last_seen', 0))
                        ),
                    )
                    sources.pop(evict, None)
                    mem_sources.pop((stream_key, evict), None)
                source = {'epoch': cursor['epoch'], 'cursor': {'epoch': cursor['epoch'], 'seq': 0},
                          'session_id': scope['session_id'], 'generation': scope['generation'],
                          'last_seen': now, 'status': status, 'reason': reason}
                sources[key] = source
            if reconnected and not source_created:
                _append_gap(stream, 'connection_restarted', source['cursor']['seq'])
            epoch_changed = source['epoch'] != cursor['epoch']
            if epoch_changed:
                _append_gap(stream, 'cursor_epoch_changed', source['cursor']['seq'])
                source.update(epoch=cursor['epoch'], cursor={'epoch': cursor['epoch'], 'seq': 0})
            if status == 'unavailable' and prior_status != 'unavailable':
                _append_gap(stream, 'listener_unavailable', source['cursor']['seq'])
            source['last_seen'] = now
            source['status'], source['reason'] = status, reason
            stream['status'], stream['reason'] = status, reason
            stream['scope'] = scope
            accepted = source['cursor']

            def append_event(event):
                if event['seq'] <= accepted['seq']:
                    return
                if event['seq'] != accepted['seq'] + 1:
                    raise ValueError('Native change batch has an unreported sequence gap')
                stream['seq'] += 1
                stream['events'].append({'at': time.time(), 'kind': 'change', 'seq': stream['seq'],
                                         'source_epoch': cursor['epoch'], 'source_seq': event['seq'],
                                         'scope': scope, 'event': event})
                accepted['seq'] = event['seq']

            if gap:
                for event in events:
                    if event['seq'] >= gap['from']:
                        break
                    append_event(event)
                if gap['to'] > accepted['seq']:
                    if gap['from'] > accepted['seq'] + 1:
                        raise ValueError('Native change batch has an unreported sequence gap')
                    stream['seq'] += 1
                    overflow = {**gap, 'reason': 'native_overflow'}
                    stream['events'].append({'at': time.time(), 'kind': 'gap', 'seq': stream['seq'], 'gap': overflow})
                    accepted['seq'] = gap['to']
                for event in events:
                    append_event(event)
            else:
                for event in events:
                    append_event(event)
            if status == 'available' and cursor['seq'] > accepted['seq']:
                if not gap or gap['to'] < cursor['seq']:
                    raise ValueError('Native change cursor exceeds received events')
                accepted['seq'] = cursor['seq']
            source['cursor'] = accepted
            _touch_tick += 1
            recency['streams'][stream_key] = (now, _touch_tick)
            recency['sources'][(stream_key, key)] = (now, _touch_tick)
            accepted_rows = stream['events'][first_new_row:]
            changed = source_created or bool(accepted_rows) or prior_status != status
            stream['events'] = stream['events'][-MAX_EVENTS:]
            if changed:
                for skey, srow in value['streams'].items():
                    if skey in recency['streams']:
                        srow['touched_at'] = max(srow.get('touched_at', 0), recency['streams'][skey][0])
                for src_key, src_row in sources.items():
                    mem_src = recency['sources'].get((stream_key, src_key))
                    if mem_src is not None:
                        src_row['last_seen'] = max(src_row.get('last_seen', 0), mem_src[0])
                _write(path, value)
        if on_accepted:
            on_accepted(accepted_rows)
        if changed:
            _condition.notify_all()
        return {'scope': scope, 'status': status, **({'reason': reason} if reason else {}), 'accepted_cursor': dict(accepted), 'gap': gap,
                'session_rollover': rollover}


def query(path, file_key, page_id, cursor=None, timeout=0, *, active_scope=None, online=False, status_provider=None):
    if not isinstance(timeout, (int, float)) or isinstance(timeout, bool) or not 0 <= timeout <= 60:
        raise ValueError('Change wait timeout must be between 0 and 60 seconds')
    if cursor is not None and (not isinstance(cursor, dict) or set(cursor) != {'epoch', 'seq'} or
            not isinstance(cursor['epoch'], str) or type(cursor['seq']) is not int or cursor['seq'] < 0):
        raise ValueError('Invalid change resume cursor')
    deadline = time.monotonic() + timeout
    path = Path(path)
    with _condition:
        while True:
            if path.exists() or path.is_symlink():
                with private_io.locked_update(path):
                    value = _read(path)
            else:
                value = _read(path)
            stream = value['streams'].get(_key(file_key, page_id))
            if status_provider:
                resolved_scope, resolved_online = status_provider()
            else:
                resolved_scope = active_scope() if callable(active_scope) else active_scope
                resolved_online = online() if callable(online) else online
            if stream is None:
                return {'scope': None, 'events': [], 'cursor': None, 'high_water': None, 'source_cursor': None,
                        'gap': ({'from': cursor['seq'] + 1, 'to': cursor['seq'] + 1,
                                 'reason': 'journal_expired'} if cursor is not None else None),
                        'session_rollover': False, 'status': 'unavailable',
                        'reason': 'journal_expired' if cursor is not None else 'no-native-feed',
                        'offline': not resolved_online}
            high = {'epoch': stream['epoch'], 'seq': stream['seq']}
            if cursor is not None and cursor['epoch'] == high['epoch'] and cursor['seq'] > high['seq']:
                raise ValueError('Change cursor is ahead of journal high-water')
            start = high if cursor is None else cursor
            now = time.time()
            rows = [row for row in stream['events'] if now - row['at'] <= MAX_AGE and row['seq'] > start['seq']]
            expired = cursor is not None and (cursor['epoch'] != high['epoch'] or len(rows) != high['seq'] - start['seq'])
            scope = resolved_scope or stream.get('scope')
            source = stream.get('sources', {}).get(_source_key(scope)) if scope else None
            if source is None and scope and 'sources' not in stream:
                source = stream.get('source')
                if source and any(source[field] != scope[field] for field in ('session_id', 'generation')):
                    source = None
            status_source = source or stream
            status = status_source.get('status', 'available')
            if cursor is None or expired or rows or status == 'unavailable' or time.monotonic() >= deadline:
                result = [row for row in rows if row.get('kind') == 'change'] if not expired else []
                gap = ({'from': (1 if cursor['epoch'] != high['epoch'] else start['seq'] + 1),
                        'to': max(1, high['seq']), 'reason': 'cursor_expired'} if expired else None)
                gaps = [row['gap'] for row in rows if row.get('kind') == 'gap'] if not expired else []
                if gaps:
                    gap = gaps[-1]
                session_rollover = any(item['reason'] == 'session_rollover' for item in gaps)
                return {'scope': scope, 'events': [{'scope': row['scope'], **row['event']} for row in result],
                        'cursor': high, 'high_water': high, 'source_cursor': source['cursor'] if source else None,
                        'gap': gap, 'session_rollover': session_rollover,
                        'status': status, 'reason': status_source.get('reason'), 'offline': not resolved_online}
            remaining = deadline - time.monotonic()
            _condition.wait(remaining)
