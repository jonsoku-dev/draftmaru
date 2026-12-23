#!/usr/bin/env python3
"""Prepare a page-scoped, idempotent Little Hands booking CTA provision plan."""
if __name__ == '__main__' and not __package__:
    import host_versions
    host_versions.use_environment()

import argparse
import schema_ids
import hashlib
import json
import math
from pathlib import Path
import re

from graph_design_system import load_graph, load_graph_bytes, resolve_design_system
from graph_sync import token_native_names
from native_handoff import little_hands_source_labels, normalize
from native_edit import ID, MAX_PROVISION_PLAN_BYTES, PLAN_SCHEMA, _check_js_safe_integers
from family_provision import _exact_json_equal
from native_appearance import appearance
import runtime_limits


STARTER = appearance('starterCta')
ROOT_KEY = STARTER['frameKey']
PLAN_KIND = schema_ids.ID['starterCtaProvision']
SEED_COLLECTION = STARTER['seedCollection']
SEED_VARIABLE = STARTER['seedVariable']
INSTANCE_KEYS = tuple(STARTER['instanceKeys'])
SHA256_RE = re.compile(r'[a-f0-9]{64}')
_FILE_KEY_RE = re.compile(r'[A-Za-z0-9_-]+\Z')
_HEX6_RE = re.compile(r'#[0-9a-fA-F]{6}')
_PROVISION_REQUIRED = frozenset({
    'schema', 'graph_sha256', 'token_source_sha256', 'readback_sha256', 'frame_key', 'main_key',
    'instance_keys', 'seed_collection_name', 'seed_variable_name', 'canonical_variable_name',
    'background_color', 'text_color', 'labels', 'page_roots', 'position',
    'source_graph_path', 'token_source_path', 'readback_path',
})
_PROVISION_WITH_LABEL = _PROVISION_REQUIRED | {'label_source_path', 'label_source_sha256'}


def _color(value, name):
    if not isinstance(value, str) or _HEX6_RE.fullmatch(value) is None:
        raise ValueError(f'Expected an opaque six-digit CSS color: {name}')
    return {channel: int(value[index:index + 2], 16) / 255 for channel, index in (('r', 1), ('g', 3), ('b', 5))}


def _root_projection(row):
    box = row.get('absoluteBoundingBox')
    if (not isinstance(row.get('id'), str) or not ID.fullmatch(row['id'])
            or not isinstance(row.get('type'), str) or not isinstance(row.get('name'), str)):
        raise ValueError(f'Valid top-level node identity required: {row.get("id")}')
    if (not isinstance(box, dict)
            or not all(type(box.get(field)) in (int, float) and math.isfinite(box[field])
                       for field in ('x', 'y', 'width', 'height'))):
        raise ValueError(f'Actual top-level bounds required: {row.get("id")}')
    return {field: row.get(field) for field in ('id', 'type', 'name', 'semanticKey', 'x', 'y', 'width', 'height', 'absoluteBoundingBox')}


def _regular_source_file(raw_path, label):
    if not isinstance(raw_path, str) or not Path(raw_path).is_absolute():
        raise ValueError(f'Absolute pinned path required: {label}')
    candidate = Path(raw_path)
    if candidate.is_symlink() or not candidate.is_file():
        raise ValueError(f'Pinned Starter CTA source changed or is unavailable: {label}')
    resolved = candidate.resolve()
    if str(resolved) != raw_path:
        raise ValueError(f'Pinned Starter CTA source changed or is unavailable: {label}')
    return resolved


def _build_provision(graph_path, readback_path, file_key, page_id, *, prefetched=None):
    cached_graph = prefetched.get(graph_path) if prefetched else None
    if cached_graph is not None:
        graph_file, graph_bytes, graph_sha = cached_graph
        graph = load_graph_bytes(graph_bytes, graph_sha)
    else:
        graph_file = Path(graph_path).resolve()
        graph = load_graph(graph_file)
    resolved = resolve_design_system(graph)
    design = graph.get('design_system', {})
    component = design.get('components', {}).get(STARTER['componentId'])
    native = component.get('native') if isinstance(component, dict) else None
    if not isinstance(native, dict) or native.get('mainKeys') != [STARTER['mainKey']] or native.get('instanceKeys') != list(INSTANCE_KEYS):
        raise ValueError('Little Hands booking CTA native semantic key contract is missing or changed')
    if component['properties'].get('backgroundColor') != STARTER['semanticToken'] or native.get('semanticToken') != STARTER['semanticToken']:
        raise ValueError('Booking CTA component must use the graph semantic primary action color')
    token_value = resolved['tokens'].get(STARTER['semanticToken'])
    if not isinstance(token_value, dict) or not all(type(token_value.get(channel)) in (int, float) for channel in 'rgb'):
        raise ValueError('Resolved graph primary action color is unavailable')
    _, native_names = token_native_names(graph, require_namespace=True)

    cached_rb = prefetched.get(readback_path) if prefetched else None
    if cached_rb is not None:
        rb_file, raw, rb_sha256 = cached_rb
    else:
        rb_file = Path(readback_path).resolve()
        raw = rb_file.read_bytes()
        rb_sha256 = hashlib.sha256(raw).hexdigest()
    readback = json.loads(raw)
    if (readback.get('schema') != schema_ids.ID['graphNativeDiscovery'] or readback.get('fileKey') != file_key
            or readback.get('pageId') != page_id or readback.get('allowed_page_ids') != [page_id]):
        raise ValueError('Full native discovery must match the exact file and existing page')
    nodes, parents = normalize(readback)
    page = nodes.get(page_id)
    if not page or page.get('type') != 'PAGE':
        raise ValueError('Actual selected native page is absent from full discovery')
    by_semantic_key = {}
    for row in readback['nodes']:
        sk = row.get('semanticKey')
        if sk is not None:
            by_semantic_key.setdefault(sk, []).append(row)
    owned = by_semantic_key.get(ROOT_KEY, ())
    if len(owned) > 1:
        raise ValueError('Duplicate owned CTA workbench frame key')
    frame = owned[0] if owned else None
    if frame and parents.get(frame['id']) != page_id:
        raise ValueError('Existing CTA workbench key belongs to another parent')
    frame_id = frame['id'] if frame else None
    root_rows = [_root_projection(row) for row in readback['nodes'] if parents.get(row['id']) == page_id and row['id'] != frame_id]
    root_rows.sort(key=lambda row: row['id'])
    if len(root_rows) > runtime_limits.LIMITS['nativeEdit']['maxRoots']:
        raise ValueError('Bounded existing page root snapshot required')
    for key in (STARTER['mainKey'], *INSTANCE_KEYS):
        matches = by_semantic_key.get(key, ())
        if len(matches) > 1 or (matches and (not frame or parents.get(matches[0]['id']) != frame_id)):
            raise ValueError(f'CTA semantic key is already used outside the owned workbench: {key}')
    seed_collections = [row for row in readback.get('collections', []) if row.get('name') == SEED_COLLECTION]
    if frame:
        if (len(seed_collections) != 1 or seed_collections[0].get('owner', {}).get('pageId') != page_id
                or seed_collections[0].get('owner', {}).get('collectionId') != seed_collections[0].get('id')):
            raise ValueError('Existing CTA workbench requires its uniquely owned seed token collection')
    elif seed_collections:
        raise ValueError('CTA seed collection already exists without its owned frame; inspect the partial run')
    token_file = (graph_file.parent / 'tokens.json').resolve()
    cached_tokens = prefetched.get(str(token_file)) if prefetched else None
    if cached_tokens is not None:
        _, token_bytes, token_sha256 = cached_tokens
    else:
        token_bytes = token_file.read_bytes()
        token_sha256 = hashlib.sha256(token_bytes).hexdigest()
    palette = json.loads(token_bytes)['colors']
    background = {channel: token_value[channel] for channel in 'rgb'}
    text_color = _color(palette['cream'], 'cream')
    if frame:
        box = frame.get('absoluteBoundingBox')
        if not isinstance(box, dict) or not all(type(box.get(k)) in (int, float) and math.isfinite(box[k]) for k in ('x', 'y')):
            raise ValueError('Existing owned CTA workbench bounds are required')
        position = {'x': box['x'], 'y': box['y']}
    else:
        if not root_rows:
            raise ValueError('Actual page children with bounds are required to place the workbench')
        position = {'x': max(row['absoluteBoundingBox']['x'] + row['absoluteBoundingBox']['width'] for row in root_rows) + STARTER['canvasGap'],
                    'y': 0}
    action = next((node for node in graph.get('nodes', []) if node.get('web_action') == INSTANCE_KEYS[0]), None)
    copy_source = little_hands_source_labels(action, INSTANCE_KEYS)
    labels = copy_source.get('template_branch_labels', {})
    if any(not isinstance(labels.get(key), str) or not labels[key] for key in INSTANCE_KEYS):
        raise ValueError('Both booking CTA branch labels must exist in the declared app template')
    template = (Path(__file__).resolve().parents[1] / copy_source['source']).resolve()
    provision = {
        'schema': PLAN_KIND, 'graph_sha256': graph.source_sha256,
        'token_source_sha256': token_sha256,
        'readback_sha256': rb_sha256,
        'source_graph_path': str(graph_file), 'token_source_path': str(token_file),
        'readback_path': str(rb_file),
        'frame_key': ROOT_KEY, 'main_key': STARTER['mainKey'], 'instance_keys': list(INSTANCE_KEYS),
        'seed_collection_name': SEED_COLLECTION, 'seed_variable_name': SEED_VARIABLE,
        'canonical_variable_name': native_names[STARTER['semanticToken']],
        'background_color': background, 'text_color': text_color,
        'labels': {'main': STARTER['mainLabel'], **labels},
        'label_source_path': str(template), 'label_source_sha256': copy_source['source_sha256'],
        'page_roots': root_rows, 'position': position,
    }
    return provision, graph.source_sha256, rb_sha256


def validate_provision(plan):
    provision = plan.get('provision')
    if (not isinstance(provision, dict)
            or provision.get('schema') != PLAN_KIND
            or provision.keys() not in (_PROVISION_REQUIRED, _PROVISION_WITH_LABEL)):
        raise ValueError('Exact Little Hands CTA provision contract required')
    if (provision['frame_key'] != ROOT_KEY or provision['main_key'] != STARTER['mainKey']
            or provision['instance_keys'] != list(INSTANCE_KEYS)):
        raise ValueError('Stable Little Hands booking CTA semantic keys required')
    if provision['seed_collection_name'] != SEED_COLLECTION or provision['seed_variable_name'] != SEED_VARIABLE:
        raise ValueError('Dedicated owned Little Hands CTA seed token mapping required')
    if provision['canonical_variable_name'] != STARTER['canonicalVariableName']:
        raise ValueError('Current graph native semantic token name required')

    digest_fields = ['graph_sha256', 'token_source_sha256', 'readback_sha256']
    sources = [('source_graph_path', 'graph_sha256'), ('token_source_path', 'token_source_sha256'), ('readback_path', 'readback_sha256')]
    if 'label_source_path' in provision:
        digest_fields.append('label_source_sha256')
        sources.append(('label_source_path', 'label_source_sha256'))
    for field in digest_fields:
        if not isinstance(provision[field], str) or not SHA256_RE.fullmatch(provision[field]):
            raise ValueError(f'Valid pinned {field} required')
    prefetched = {}
    for path_field, digest_field in sources:
        raw_path = provision[path_field]
        expected_sha = provision[digest_field]
        resolved = _regular_source_file(raw_path, path_field)
        raw_bytes = resolved.read_bytes()
        if hashlib.sha256(raw_bytes).hexdigest() != expected_sha:
            raise ValueError(f'Pinned Starter CTA source changed or is unavailable: {path_field}')
        prefetched[raw_path] = (resolved, raw_bytes, expected_sha)

    expected, _, _ = _build_provision(
        provision['source_graph_path'],
        provision['readback_path'],
        plan['file_key'],
        plan['page_id'],
        prefetched=prefetched,
    )
    if not _exact_json_equal(provision, expected):
        raise ValueError('Starter CTA provision plan differs from its pinned canonical sources')
    return plan


def prepare(graph_path, readback_path, file_key, page_id, out):
    if not isinstance(file_key, str) or _FILE_KEY_RE.fullmatch(file_key) is None:
        raise ValueError('Exact safe native file_key required')
    if not isinstance(page_id, str) or not ID.fullmatch(page_id):
        raise ValueError('Exact safe native page_id required')
    output = Path(out)
    if output.exists() or output.is_symlink():
        raise FileExistsError(f'Refusing to overwrite existing provision plan: {output}')
    provision, graph_sha256, readback_sha256 = _build_provision(graph_path, readback_path, file_key, page_id)
    plan = {
        'schema': PLAN_SCHEMA, 'file_key': file_key, 'page_id': page_id,
        'provision': provision,
    }
    _check_js_safe_integers(plan)
    if provision['canonical_variable_name'] != STARTER['canonicalVariableName']:
        raise ValueError('Current graph native semantic token name required')
    payload = (json.dumps(plan, ensure_ascii=False, indent=2, allow_nan=False) + '\n').encode('utf-8')
    if len(payload) > MAX_PROVISION_PLAN_BYTES:
        raise ValueError('Bounded plan JSON required')
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open('xb') as stream:
        stream.write(payload)
    return {'plan': str(output.resolve()), 'file_key': file_key, 'page_id': page_id,
            'graph_sha256': graph_sha256, 'readback_sha256': readback_sha256,
            'status': 'prepared-not-executed'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('prepare', choices=['prepare'])
    parser.add_argument('--graph', required=True)
    parser.add_argument('--readback', required=True)
    parser.add_argument('--file-key', required=True)
    parser.add_argument('--page-id', required=True)
    parser.add_argument('--out', required=True)
    args = parser.parse_args()
    try:
        result = prepare(args.graph, args.readback, args.file_key, args.page_id, args.out)
    except (OSError, ValueError, TypeError, KeyError) as error:
        parser.exit(2, f'starter_cta: {error}\n')
    print(json.dumps(result, ensure_ascii=False))


if __name__ == '__main__':
    main()
