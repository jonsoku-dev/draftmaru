"""Evaluate exact source and selected Design nodes for check_project."""
import hashlib
import hmac
import json
import os
from pathlib import Path
import re

from graph_document import decode_json
import local_endpoint
import relay_limits
import runtime_limits
import schema_ids


def _lazy(name):
    value = globals().get(name)
    if value is None:
        return __getattr__(name)
    return value


def __getattr__(name):
    if name == 'control':
        import figma_control as _mod
    elif name == 'workspace':
        import figma_workspace as _mod
    elif name == 'local_io':
        import asset_exchange_io as _mod
    elif name == 'graph':
        import graph as _mod
    elif name == 'ast':
        import ast as _mod
    elif name == 'subprocess':
        import subprocess as _mod
    elif name == 'quote':
        from urllib.parse import quote as _mod
    else:
        raise AttributeError(f'module {__name__!r} has no attribute {name!r}')
    globals()[name] = _mod
    return _mod


NODE_ID = re.compile(r'I?[0-9]+:[0-9]+(?:;[0-9]+:[0-9]+)*')
OPERATION_ID = re.compile(r'[a-f0-9]{32}')
CODE_LIMIT = 4_000_000
MAX_COORDINATE = runtime_limits.LIMITS['geometry']['maxAbsCoordinate']
ACORN = Path(__file__).resolve().parents[1] / 'vendor/acorn/acorn.js'
JS_SYMBOL = """
const fs = require('node:fs');
const acorn = require(process.argv[1]);
const source = fs.readFileSync(0, 'utf8');
const symbol = process.argv[2];
const {body} = acorn.parse(source, {ecmaVersion:'latest', sourceType:'module', locations:true});
const matches = [];
for (const statement of body) {
  const node = statement.declaration || statement;
  const definitions = node.type === 'VariableDeclaration' ? node.declarations :
    ['FunctionDeclaration', 'ClassDeclaration'].includes(node.type) ? [node] : [];
  for (const definition of definitions) {
    if (definition.id?.name === symbol) matches.push(definition.id.loc.start.line);
  }
}
process.stdout.write(JSON.stringify(matches));
"""


def source_line(path, raw, symbol):
    source = raw.decode('utf-8')
    if path.suffix == '.py':
        ast_mod = _lazy('ast')
        lines = [node.lineno for node in ast_mod.parse(source).body
                 if isinstance(node, (ast_mod.FunctionDef, ast_mod.AsyncFunctionDef, ast_mod.ClassDef)) and node.name == symbol]
    elif path.suffix in ('.js', '.mjs', '.cjs'):
        sub = _lazy('subprocess')
        try:
            result = sub.run(['node', '-e', JS_SYMBOL, str(ACORN), symbol], input=source,
                             capture_output=True, text=True, timeout=10)
        except sub.TimeoutExpired as exc:
            raise TimeoutError(str(exc)) from exc
        if result.returncode:
            raise ValueError('JavaScript source could not be parsed')
        lines = json.loads(result.stdout)
    else:
        raise ValueError('Source symbol requires JavaScript or Python')
    if len(lines) != 1:
        raise ValueError('Source symbol must be one top-level declaration')
    return lines[0]


def getter(root, catalogue, operation):
    filename = operation + '.json'
    if not OPERATION_ID.fullmatch(operation):
        raise ValueError('Exact control operation ID required')
    ws = _lazy('workspace')
    ctrl = _lazy('control')
    request, receipt = [
        ws.read(ws.child(root, f'.control/{folder}/{filename}'), private=True, limit=32768)
        for folder in ('requests', 'receipts')
    ]
    if (not isinstance(receipt, dict) or request != receipt
            or receipt.get('schema') != local_endpoint.CONTROL_SCHEMA or receipt.get('id') != operation
            or receipt.get('state') != 'ok' or receipt.get('operation') != 'selection-info'
            or receipt.get('viewer_options') != {'include_text': False}
            or not isinstance(receipt.get('handoff_manifest_sha256'), str)
            or not hmac.compare_digest(str(receipt.get('handoff_signature', '')), ctrl.handoff_signature(root, receipt))):
        raise ValueError('No authenticated handoff receipt for this operation')
    local_endpoint.validate_lifecycle(receipt)
    phases = [row['phase'] for row in receipt['phase_events']]
    if 'native-started' not in phases or phases[-1] != 'result-received':
        raise ValueError('Handoff has no terminal native getter')
    path = ws.child(root, f'.control/readbacks/{filename}')
    if str(path) != receipt.get('readback'):
        raise ValueError('Handoff readback is outside the canonical control path')
    raw = ws.regular(path, private=True, limit=ctrl.MAX_READBACK).read_bytes()
    sha = ws.digest(raw)
    if not hmac.compare_digest(sha, receipt['handoff_readback_sha256']):
        raise ValueError('Handoff readback differs from the signed result bytes')
    readback = decode_json(raw)
    scope = receipt['file_key'], receipt['page_id']
    selection = readback.get('selection') if isinstance(readback, dict) else None
    page = selection.get('page') if isinstance(selection, dict) else None
    if (not isinstance(page, dict) or (selection.get('fileKey'), page.get('id')) != scope
            or (readback.get('schema'), readback.get('operation'), readback.get('fileKey'), readback.get('pageId'))
            != (schema_ids.ID['viewerResult'], 'selection-info', *scope)
            or 'details' in readback or 'geometry' in readback):
        raise ValueError('Handoff readback lacks the exact native selection scope')
    rows = selection.get('nodes')
    if not isinstance(rows, list) or len(rows) > relay_limits.MAX_NODES:
        raise ValueError('Native selection rows are malformed')
    nodes = {}
    for row in rows:
        node_id = row.get('id') if isinstance(row, dict) else None
        if (not isinstance(node_id, str) or not NODE_ID.fullmatch(node_id) or node_id in nodes
                or not isinstance(row.get('type'), str) or not re.fullmatch(r'[A-Z_]{1,64}', row['type'])
                or row['type'] in ('DOCUMENT', 'PAGE')
                or any(type(row.get(key)) not in (int, float) or not -MAX_COORDINATE <= row[key] <= MAX_COORDINATE
                       for key in ('x', 'y', 'width', 'height'))
                or row['width'] < 0 or row['height'] < 0 or 'textExcerpt' in row):
            raise ValueError('Native selection has a malformed or duplicate node')
        nodes[node_id] = row['type']
    task = next((row for row in catalogue['tasks']
                 if (row['key'], row['revision'], row['kind'], row.get('fileKey'), row.get('pageId'))
                 == (receipt['key'], receipt['revision'], 'discover', *scope)), None)
    current = task is not None
    if current:
        try:
            ws.task_artifacts(root, task)
        except (OSError, ValueError):
            current = False
    return scope, nodes, current, {
        'operation_id': operation, 'task': receipt['key'], 'revision': receipt['revision'],
        'readback_sha256': sha, 'manifest_sha256': receipt['handoff_manifest_sha256'],
        'observed_at': receipt['phase_events'][-1]['time'], 'completed_at': receipt['completed_at'],
    }


def evaluate(data, declaration, graph_path, manifest, manifest_dir, check, workspace_path, operations):
    targets = declaration.get('targets') if isinstance(declaration, dict) else None
    report = {
        'schema': 'figma-flow-traceable-handoff-v1', 'status': 'incomplete',
        'manifest_sha256': manifest['manifest_sha256'], 'graph_sha256': check['inputs']['graph']['sha256'],
        'targets': [], 'errors': [],
    }
    if not isinstance(targets, dict) or not targets or not all(isinstance(key, str) and key for key in targets):
        report['errors'].append('Declare at least one graph target in traceable_handoff.targets')
        return report
    getters = {}
    if operations:
        ws = _lazy('workspace')
        try:
            with ws.locked(workspace_path) as root:
                catalogue = ws.current(root, repair=False)
                for operation in operations:
                    try:
                        scope, nodes, current, proof = getter(root, catalogue, operation)
                        previous = getters.get(scope)
                        if previous is None or previous[2]['completed_at'] < proof['completed_at']:
                            getters[scope] = nodes, current, proof
                    except (OSError, ValueError, TypeError, KeyError) as exc:
                        report['errors'].append(f'{operation}: {exc}')
        except (OSError, ValueError, TypeError, KeyError) as exc:
            report['errors'].append(f'Could not open signed Figma workspace: {exc}')
    graph_mod = _lazy('graph')
    io_mod = _lazy('local_io')
    quote_fn = _lazy('quote')
    graph_nodes = {row['id']: row for row in data['nodes']}
    edges = {(edge['from'], edge['to'], edge['type']) for edge in data['edges']}
    for target, binding in targets.items():
        row = {'target': target, 'status': 'missing-binding'}
        report['targets'].append(row)
        try:
            if not isinstance(binding, dict) or set(binding) != {'figma', 'code_node'}:
                raise ValueError('Bind the exact Figma node and a graph code node')
            figma, code_id = binding['figma'], binding['code_node']
            if not isinstance(figma, dict) or set(figma) != {'file_key', 'page_id', 'node_id'}:
                raise ValueError('Bind the exact Figma file key, page ID, and node ID')
            file_key, page_id, node_id = (figma[key] for key in ('file_key', 'page_id', 'node_id'))
            local_endpoint.scope(file_key, page_id, manifest['manifest_sha256'])
            if not isinstance(node_id, str) or len(node_id) > 120 or not NODE_ID.fullmatch(node_id):
                raise ValueError('Bind an exact Figma scene node ID')
            row['figma'] = {**figma, 'url': f'https://www.figma.com/design/{file_key}?node-id='
                            + quote_fn(node_id.replace(':', '-'), safe='')}
            if (not isinstance(code_id, str) or (target, code_id, 'implemented by') not in edges
                    or graph_nodes.get(target, {}).get('type') not in graph_mod.LOCAL_TRACE_ENDPOINTS['implemented by'][0]
                    or graph_nodes.get(code_id, {}).get('type') != 'code'):
                raise ValueError('Target must have a graph implemented by edge to the bound code node')
            source, delimiter, symbol = graph_nodes[code_id].get('source', '').partition('#')
            if not delimiter or not symbol or not (symbol.isidentifier() or re.fullmatch(r'[$\w]+', symbol)):
                raise ValueError('Code node source must end with an exact #symbol')
            parts = io_mod.path_parts(source)
            path = graph_path.parent.joinpath(*parts)
            relative = os.path.relpath(path, manifest_dir)
            pin = next((item for item in manifest['nodes'].get(code_id, {}).get('evidence', [])
                        if item['path'] == relative and item['availability'] == 'local-hashed'), None)
            row['code'] = {'node': code_id, 'path': source, 'symbol': symbol}
            try:
                with io_mod.directory((*graph_path.parent.resolve().parts[1:], *parts[:-1])) as parent:
                    raw, _ = io_mod.read_file(parent, parts[-1], CODE_LIMIT)
            except (OSError, ValueError) as exc:
                if pin:
                    row.update(status='stale', reason='Pinned source file is unavailable')
                    continue
                raise ValueError('Code source is unavailable within the project') from exc
            row['code']['sha256'] = hashlib.sha256(raw).hexdigest()
            if (not pin or pin['sha256'] != row['code']['sha256']
                    or any(manifest['inputs'][key]['sha256'] != check['inputs'][key]['sha256']
                           for key in ('graph', 'bindings', 'brief'))):
                row.update(status='stale', reason='Graph, brief, bindings, or source differs from the project manifest')
                continue
            row['code']['line'] = source_line(path, raw, symbol)
        except (OSError, SyntaxError, TypeError, ValueError) as exc:
            row['reason'] = str(exc).split('\n', 1)[0]
            continue
        match = getters.get((file_key, page_id))
        if not match:
            row.update(status='missing-getter', reason='No authenticated selection getter for this file and page')
            continue
        nodes, current, proof = match
        row['getter'] = {key: value for key, value in proof.items() if key != 'completed_at'}
        if not current or proof['manifest_sha256'] != manifest['manifest_sha256']:
            row.update(status='stale', reason='Selection getter belongs to a different manifest or task revision')
        elif node_id not in nodes:
            row.update(status='missing-getter', reason='Exact Figma node was absent from the observed selection')
        else:
            row['figma']['type'] = nodes[node_id]
            row['status'] = 'complete'
    if not report['errors'] and all(row['status'] == 'complete' for row in report['targets']):
        report['status'] = 'complete'
    return report


def markdown(report):
    graph_mod = _lazy('graph')
    lines = ['# 디자인과 개발 인계', '', f"프로젝트 기준본 `{report['manifest_sha256']}`", '',
             '| 그래프 대상 | Figma 노드 | 코드 | 상태 | 근거 또는 이유 |', '| --- | --- | --- | --- | --- | --- |']
    for row in report['targets']:
        code, figma = row.get('code'), row.get('figma')
        design = f"[{figma['node_id']}]({figma['url']})" if figma else ''
        source = graph_mod._markdown_text(f"{code['path']}#{code['symbol']}") if code else ''
        if code and 'line' in code:
            source += f" ({code['line']}행)"
        result = row.get('reason') or row['getter']['operation_id']
        lines.append(f"| {graph_mod._markdown_text(row['target'])} | {design} | {source} | {row['status']} | {graph_mod._markdown_text(result)} |")
    if report['errors']:
        lines.extend(['', *('- ' + graph_mod._markdown_text(error) for error in report['errors'])])
    return '\n'.join(lines) + '\n'
