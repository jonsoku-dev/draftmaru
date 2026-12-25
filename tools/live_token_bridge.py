#!/usr/bin/env python3
"""Live Design-to-Device token hot-preview bridge for Draftmaru v2."""
from __future__ import annotations

if __name__ == '__main__' and not __package__:
    import host_versions
    host_versions.use_environment()

import argparse
import hashlib
import json
import math
from pathlib import Path
import re
import sys
import time

from design_system_render import css_value
import figma_workspace
import private_io
import runtime_limits
import schema_ids

SUPPORTED_FORMATS = ('css', 'react-native', 'swiftui', 'compose', 'flutter')
_TOKEN_NAME_RE = re.compile(r'[A-Za-z0-9._/-]{1,128}')
_VALUE_RE = re.compile(r'[#A-Za-z0-9.,()% _-]{1,128}')
# The token map has no types, so the key says what is a font. A CSS size, angle or time in the value means that it is not a
# list of font names. A time in seconds has one digit here, because Rubik 80s Fade is a font.
_CSS_UNIT = r'r?(?:em|ex|ch|cap|ic|lh)|[sld]?v(?:w|h|i|b|min|max)|cq(?:w|h|i|b|min|max)|p[xtc]|[cm]m|in|deg|g?rad|turn|ms'
_FONT_KEY_RE = re.compile(r'font|family', re.I)
_FONT_NAMES_RE = re.compile(rf'(?!.*(?:\d(?:{_CSS_UNIT})|\b\ds)\b)[A-Za-z][A-Za-z0-9 ,_-]*')


class TokenNameCollision(ValueError):
    """Two tokens get the same name in one output format."""


def _token_limit() -> int:
    return int(runtime_limits.LIMITS['designDeviceDiff']['maxTokenKeys'])


def _sanitize_key(name: str) -> str:
    if not isinstance(name, str) or not _TOKEN_NAME_RE.fullmatch(name.strip()):
        raise ValueError(f'Unsafe design token key: {name!r}')
    return name.strip()


def _sanitize_val(value) -> str | int | float:
    if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
        return value
    if isinstance(value, str) and _VALUE_RE.fullmatch(value.strip()):
        return value.strip()
    raise ValueError(f'Unsafe design token scalar value: {value!r}')


def extract_token_patch(before_tokens: dict, after_tokens: dict) -> dict:
    """Compute bounded added/changed/removed token delta between two token maps."""
    if not isinstance(before_tokens, dict) or not isinstance(after_tokens, dict):
        raise ValueError('Token maps must be JSON objects')
    limit = _token_limit()
    if len(before_tokens) > limit or len(after_tokens) > limit:
        raise ValueError(f'Token map exceeds key limit ({limit})')
    changed: dict = {}
    added: dict = {}
    removed: list[str] = []

    for raw_k, raw_v in after_tokens.items():
        key = _sanitize_key(raw_k)
        val = _sanitize_val(raw_v)
        if raw_k not in before_tokens:
            added[key] = val
        elif before_tokens[raw_k] != raw_v:
            changed[key] = {'before': _sanitize_val(before_tokens[raw_k]), 'after': val}

    for raw_k in before_tokens:
        if raw_k not in after_tokens:
            removed.append(_sanitize_key(raw_k))

    merged = {_sanitize_key(k): _sanitize_val(v) for k, v in after_tokens.items()}
    return {
        'schema': schema_ids.ID['liveTokenPreview'],
        'changed_count': len(changed) + len(added) + len(removed),
        'changed': changed,
        'added': added,
        'removed': sorted(removed),
        'tokens': merged,
    }


def _ident(key: str) -> str:
    parts = [p for p in re.split(r'[./_-]+', key) if p]
    name = parts[0].lower() + ''.join(p[:1].upper() + p[1:] for p in parts[1:]) if parts else 'token'
    return '_' + name if name[0].isdigit() else name


def _css_var(key: str) -> str:
    return '--draftmaru-' + re.sub(r'[./_]+', '-', key).lower()


def render_target_payload(patch: dict, target_format: str) -> str:
    """Render deterministic token overlay source/JSON for a mobile or web runtime."""
    if target_format not in SUPPORTED_FORMATS:
        raise ValueError(f'Unsupported token preview format: {target_format}')
    tokens = patch.get('tokens') if isinstance(patch.get('tokens'), dict) else {}
    ordered = sorted((_sanitize_key(k), _sanitize_val(v)) for k, v in tokens.items())
    # React Native keeps the token names, so they cannot collide there.
    generated = {'css': _css_var, 'react-native': str}.get(target_format, _ident)
    names: dict = {}
    for k, _ in ordered:
        other = names.setdefault(generated(k), k)
        if other != k:
            raise TokenNameCollision(f'Design tokens {other!r} and {k!r} produce the same generated name')

    if target_format == 'css':
        lines = [':root {']
        for k, v in ordered:
            if _FONT_KEY_RE.search(k) and _FONT_NAMES_RE.fullmatch(str(v)):
                v = ', '.join(css_value(name) for name in re.split(r', *', v))
            lines.append(f'  {_css_var(k)}: {v};')
        lines.append('}')
        return '\n'.join(lines) + '\n'

    if target_format == 'react-native':
        return json.dumps(
            {'schema': schema_ids.ID['liveTokenPreview'], 'tokens': {k: v for k, v in ordered}},
            ensure_ascii=True,
            indent=2,
            sort_keys=True,
        ) + '\n'

    if target_format == 'swiftui':
        lines = ['public enum DraftmaruTokens {']
        for k, v in ordered:
            prop = _ident(k)
            lit = str(v) if isinstance(v, (int, float)) else json.dumps(str(v))
            kind = 'Double' if isinstance(v, (int, float)) else 'String'
            lines.append(f'    public static let {prop}: {kind} = {lit}')
        lines.append('}')
        return '\n'.join(lines) + '\n'

    if target_format == 'compose':
        lines = ['object DraftmaruTokens {']
        for k, v in ordered:
            prop = _ident(k)
            if isinstance(v, float):
                lines.append(f'    const val {prop}: Double = {v}')
            elif isinstance(v, int):
                lines.append(f'    const val {prop}: Int = {v}')
            else:
                lines.append(f'    const val {prop}: String = {json.dumps(str(v))}')
        lines.append('}')
        return '\n'.join(lines) + '\n'

    lines = ['abstract final class DraftmaruTokens {']
    for k, v in ordered:
        prop = _ident(k)
        lit = str(v) if isinstance(v, (int, float)) else json.dumps(str(v))
        kind = 'num' if isinstance(v, (int, float)) else 'String'
        lines.append(f'  static const {kind} {prop} = {lit};')
    lines.append('}')
    return '\n'.join(lines) + '\n'


def _ext_for_format(target_format: str) -> str:
    return {
        'css': 'tokens.css',
        'react-native': 'tokens.rn.json',
        'swiftui': 'DraftmaruTokens.swift',
        'compose': 'DraftmaruTokens.kt',
        'flutter': 'draftmaru_tokens.dart',
    }[target_format]


def emit_preview(
    workspace,
    patch: dict,
    *,
    formats: tuple[str, ...] | list[str] = SUPPORTED_FORMATS,
    out_dir: str | Path | None = None,
) -> dict:
    """Atomically write multi-platform token hot-preview overlays and return manifest."""
    if out_dir is None:
        base = figma_workspace.private_dir(workspace) / '.control' / 'token-preview'
    else:
        base = Path(out_dir).expanduser()
        if base.is_symlink():
            raise ValueError('Refusing symlink token preview output directory')
        base = base.resolve()
    artifacts: dict[str, dict] = {}
    skipped: dict[str, str] = {}
    for fmt in formats:
        try:
            content = render_target_payload(patch, fmt).encode('utf-8')
        except TokenNameCollision as exc:
            skipped[fmt] = str(exc)
            continue
        filename = _ext_for_format(fmt)
        dest = base / filename
        private_io.atomic_write(dest, content, create_parent=True, mode=private_io.PRIVATE_FILE_MODE)
        artifacts[fmt] = {
            'path': str(dest),
            'bytes': len(content),
            'sha256': hashlib.sha256(content).hexdigest(),
        }
    if skipped and not artifacts:
        raise TokenNameCollision(next(iter(skipped.values())))
    return {
        'schema': schema_ids.ID['liveTokenPreview'],
        'changed_count': patch.get('changed_count', 0),
        'formats': list(artifacts),
        'artifacts': artifacts,
        'skipped': skipped,
        'updated_at': time.time(),
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    diff_cmd = sub.add_parser('diff', help='Diff before/after design token JSON files')
    diff_cmd.add_argument('--before', type=Path, required=True)
    diff_cmd.add_argument('--after', type=Path, required=True)

    emit_cmd = sub.add_parser('emit', help='Emit live token preview files for mobile/web targets')
    emit_cmd.add_argument('--workspace', type=Path, required=True)
    emit_cmd.add_argument('--tokens', type=Path, required=True)
    emit_cmd.add_argument('--out-dir', type=Path)

    args = parser.parse_args(argv)
    try:
        if args.command == 'diff':
            res = extract_token_patch(json.loads(args.before.read_bytes()), json.loads(args.after.read_bytes()))
        else:
            patch = extract_token_patch({}, json.loads(args.tokens.read_bytes()))
            res = emit_preview(args.workspace, patch, out_dir=args.out_dir)
            for fmt, reason in res['skipped'].items():
                print(f'live-token-bridge: not written, {fmt}: {reason}', file=sys.stderr)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f'live-token-bridge: {exc}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
