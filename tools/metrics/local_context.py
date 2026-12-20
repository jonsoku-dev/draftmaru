"""Bounded, secret-scrubbed design context kept only in the private local journal.

The projection carries scope IDs plus text and geometry from an accepted readback. It never carries URLs,
links, image or vector payloads, plugin data or other arbitrary readback fields, and it is never exported.
"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
import re
import sys as _sys
from typing import Any

_TOOLS = Path(__file__).resolve().parents[1]
if str(_TOOLS) not in _sys.path:
    _sys.path.insert(0, str(_TOOLS))
import secret_patterns

from .secrets import scrub_secrets

MAX_CONTEXT_BYTES = 16 * 1024  # Encoded as in the journal row, so a 50-row flush stays under 1 MiB.
MAX_NODES = 256
MAX_SELECTION = 64
MAX_SCREENS = 256
MAX_NAME_CHARS = 200
MAX_TEXT_CHARS = 2000
MAX_SOURCE_TEXT_CHARS = 64 * 1024  # Larger strings are dropped rather than holding the relay for scrubbing.
MAX_COORDINATE = 10_000_000
_FILE_KEY = re.compile(r'[A-Za-z0-9_-]{1,128}')
_NODE_ID = re.compile(r'I?[0-9]{1,12}:[0-9]{1,12}(?:;[0-9]{1,12}:[0-9]{1,12}){0,15}')
_SCREEN_ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}')
_NODE_TYPE = re.compile(r'[A-Z_]{1,32}')
_SCREEN_STATUS = {'current', 'changed', 'missing'}
_GEOMETRY = ('x', 'y', 'width', 'height')
_CREDENTIAL_ENV = secret_patterns.CREDENTIAL_ENV_RE


class _Projection:
    def __init__(self, known: tuple[str, ...]):
        self.known = known
        self.truncated = False
        self.remaining = MAX_SOURCE_TEXT_CHARS

    def text(self, value: Any, limit: int) -> str | None:
        if not isinstance(value, str):
            return None
        if len(value) > self.remaining:
            self.truncated = True
            return None
        self.remaining -= len(value)
        try:
            clean = scrub_secrets(value, self.known)
            if len(clean) > limit:
                self.truncated = True
                clean = scrub_secrets(clean[:limit])  # A clipped tail must not form a new credential shape.
        except Exception:  # A scrubber failure drops the text instead of storing it raw.
            self.truncated = True
            return None
        return clean

    def identifier(self, value: Any, pattern: re.Pattern[str]) -> str | None:
        try:
            if isinstance(value, str) and pattern.fullmatch(value) and scrub_secrets(value, self.known) == value:
                return value
        except Exception:
            pass
        return None

    @staticmethod
    def number(value: Any, *, size: bool) -> int | float | None:
        if type(value) not in (int, float) or not math.isfinite(value) or abs(value) > MAX_COORDINATE:
            return None
        return None if size and value < 0 else value

    def node(self, raw: Any, text_field: str) -> dict[str, Any] | None:
        if not isinstance(raw, dict) or (node_id := self.identifier(raw.get('id'), _NODE_ID)) is None:
            return None
        node: dict[str, Any] = {'id': node_id}
        if (name := self.text(raw.get('name'), MAX_NAME_CHARS)) is not None:
            node['name'] = name
        if (node_type := self.identifier(raw.get('type'), _NODE_TYPE)) is not None:
            node['type'] = node_type
        if (text := self.text(raw.get(text_field), MAX_TEXT_CHARS)) is not None:
            node[text_field] = text
        for key in _GEOMETRY:
            if (value := self.number(raw.get(key), size=key in ('width', 'height'))) is not None:
                node[key] = value
        return node

    def screen(self, raw: Any) -> dict[str, Any] | None:
        if not isinstance(raw, dict):
            return None
        screen: dict[str, Any] = {}
        if (screen_id := self.identifier(raw.get('screen_id'), _SCREEN_ID)) is not None:
            screen['screen_id'] = screen_id
        if (frame_id := self.identifier(raw.get('frame_id'), _NODE_ID)) is not None:
            screen['frame_id'] = frame_id
        if raw.get('status') in _SCREEN_STATUS:
            screen['status'] = raw['status']
        viewport = raw.get('viewport')
        if isinstance(viewport, dict):
            size = {key: value for key in ('width', 'height')
                    if (value := self.number(viewport.get(key), size=True)) is not None}
            if size:
                screen['viewport'] = size
        return screen or None  # A web focus entry may carry only geometry.

    def entries(self, raw: Any, limit: int, convert) -> list[dict[str, Any]]:
        if not isinstance(raw, list):
            return []
        if len(raw) > limit:
            self.truncated = True
        return [entry for item in raw[:limit] if (entry := convert(item)) is not None]


def _size(value: Any) -> int:
    """Measure with the journal's JSON-line encoder settings."""
    return len(json.dumps(value, ensure_ascii=True, allow_nan=False))


def _bounded(context: dict[str, Any], projection: _Projection) -> dict[str, Any]:
    """Keep leading entries per list until the serialized context fits its byte cap."""
    budget = MAX_CONTEXT_BYTES - _size({**{key: value for key, value in context.items()
                                           if not isinstance(value, list)}, 'truncated': True})
    for key in ('selection', 'screens', 'nodes'):
        kept = []
        for entry in context.get(key, ()):
            cost = _size(entry) + 2 + (len(key) + 6 if not kept else 0)  # '", "key": [' framing and ', ' joins.
            if cost > budget:
                projection.truncated = True
                break
            budget -= cost
            kept.append(entry)
        if kept:
            context[key] = kept
        else:
            context.pop(key, None)
    if projection.truncated:
        context['truncated'] = True
    return context


def _project(file_key: Any, page_id: Any, readback: Any, projection: _Projection,
             *, stored: bool = False) -> dict[str, Any] | None:
    file_key = projection.identifier(file_key, _FILE_KEY)
    page_id = projection.identifier(page_id, _NODE_ID)
    if file_key is None or page_id is None:
        return None
    context: dict[str, Any] = {'file_key': file_key, 'page_id': page_id}
    if not isinstance(readback, dict):
        return context  # No accepted readback: keep scope only, no source-derived content.
    if stored:
        page_name, selection_nodes = readback.get('page_name'), readback.get('selection')
        screens = readback.get('screens')
    else:
        scope = {'fileKey': file_key, 'file_key': file_key, 'pageId': page_id, 'page_id': page_id}
        if any(readback.get(key) not in (None, expected) for key, expected in scope.items()):
            return context
        selection = readback.get('selection')
        selection_nodes = page_name = None
        if (isinstance(selection, dict) and isinstance(page := selection.get('page'), dict)
                and page.get('id') == page_id and selection.get('fileKey') in (None, file_key)):
            page_name, selection_nodes = page.get('name'), selection.get('nodes')
        web = readback.get('web_design')
        screens = web.get('screens') if isinstance(web, dict) else None
    if (name := projection.text(page_name, MAX_NAME_CHARS)) is not None:
        context['page_name'] = name
    for key, raw, limit, convert in (
        ('selection', selection_nodes, MAX_SELECTION, lambda item: projection.node(item, 'textExcerpt')),
        ('screens', screens, MAX_SCREENS, projection.screen),
        ('nodes', readback.get('nodes'), MAX_NODES, lambda item: projection.node(item, 'characters')),
    ):
        if entries := projection.entries(raw, limit, convert):
            context[key] = entries
    return _bounded(context, projection)


def _environment_secrets() -> tuple[str, ...]:
    return tuple(value for name, value in os.environ.items() if _CREDENTIAL_ENV.search(name) and value)


def project(context: Any) -> dict[str, Any] | None:
    """Project caller context {'file_key', 'page_id', 'readback', 'secrets'} for the private journal."""
    if not isinstance(context, dict):
        return None
    secrets = context.get('secrets')
    known = tuple(value for value in secrets if isinstance(value, str)) if isinstance(secrets, (tuple, list)) else ()
    try:
        projected = _project(context.get('file_key'), context.get('page_id'), context.get('readback'),
                             _Projection(known + _environment_secrets()))
        return projected if projected is None or _size(projected) <= MAX_CONTEXT_BYTES else None
    except Exception:  # Context is optional; never let a malformed readback leak or drop the metric.
        return None


_STORED_KEYS = {'file_key', 'page_id', 'page_name', 'selection', 'screens', 'nodes', 'truncated'}


def validate(stored: Any) -> dict[str, Any] | None:
    """Accept a stored context only if re-projecting it is a no-op within every bound."""
    if not isinstance(stored, dict) or set(stored) - _STORED_KEYS or stored.get('truncated', True) is not True:
        return None
    for key, limit in (('selection', MAX_SELECTION), ('screens', MAX_SCREENS), ('nodes', MAX_NODES)):
        if key in stored and (not isinstance(stored[key], list) or not 0 < len(stored[key]) <= limit):
            return None
    content = {key: stored[key] for key in ('page_name', 'selection', 'screens', 'nodes') if key in stored}
    projection = _Projection(())
    projection.truncated = 'truncated' in stored
    try:
        again = _project(stored.get('file_key'), stored.get('page_id'), content if content else None,
                         projection, stored=True)
        size = _size(stored)
    except (TypeError, ValueError, RecursionError):
        return None
    return again if again == stored and size <= MAX_CONTEXT_BYTES else None
