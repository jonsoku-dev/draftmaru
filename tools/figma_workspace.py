#!/usr/bin/env python3
"""Compile trusted Figma Flow tasks into one private, atomically published plugin."""
import sys

if __name__ == '__main__':
    sys.dont_write_bytecode = True

import argparse
import schema_ids
from contextlib import contextmanager
from datetime import datetime, timezone
from functools import lru_cache
try:
    import fcntl
except ImportError:
    fcntl = None
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import tempfile
import time
import uuid

from relay_limits import control_transport, read_limits
import local_endpoint
import stat
import graph_document
import private_io
import runtime_limits
import secret_patterns
import workspace_registry

ROOT = Path(__file__).resolve().parents[1]
_INSTALL_ROOT = ROOT
PANEL_CONTRACT_GRAPH = json.loads((ROOT / 'library' / 'panel-design' / 'contracts.json').read_text(encoding='utf-8'))
PANEL_CONTRACTS = {node['id']: node for node in PANEL_CONTRACT_GRAPH['nodes']}
DEPENDENCY_ARTIFACTS = tuple(PANEL_CONTRACTS['dependency-artifacts']['values'])
DEPENDENCY_RELATION = PANEL_CONTRACTS['dependency-artifacts']['relation']
WORKSPACE_ACTIVITY_GRAPH = json.loads((ROOT / 'specs' / 'workspace-activity' / 'graph.json').read_text(encoding='utf-8'))
WORKSPACE_ACTIVITY_CONTRACT = next(node for node in WORKSPACE_ACTIVITY_GRAPH['nodes'] if node['id'] == 'CONTRACT-ACTIVITY-01')
SCHEMA = 'figma-flow-workspace-v1'
RETIREMENT_RECORD_SCHEMA = 'figma-flow-workspace-retirement-record-v1'
MAX_BYTES = 256 * 1024 * 1024
OPTIONS = {
    'native-edit': {'--plan', '--recipe', '--file-key', '--page-id'},
    'import': {'--input', '--reviewed-sha256', '--selection', '--product-graph', '--batch', '--asset-receipts', '--paired-state'},
    'review': {'--manifest', '--layout', '--file-key', '--pair-dir', '--receiver-port', '--selection', '--product-graph', '--change-request', '--plan'},
    'discover': {'--file-key', '--page-id', '--include-page-id', '--api-probe', '--read-measure'},
    'sync': {'--graph', '--pairing', '--native-readback', '--import-report', '--adopt'},
}
PATH_OPTIONS = {'--plan', '--input', '--selection', '--product-graph', '--batch', '--asset-receipts', '--manifest', '--layout', '--graph', '--pairing', '--native-readback', '--import-report', '--change-request', '--api-probe'}


def encode(value):
    return (json.dumps(value, ensure_ascii=True, allow_nan=False, indent=2) + '\n').encode()


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def regular(path, *, private=False, limit=MAX_BYTES):
    path = Path(path).expanduser().absolute()
    if private and (os.name != 'posix' or fcntl is None):
        raise ValueError('Private workspaces currently require POSIX owner-only permissions')
    if path.is_symlink() or not path.is_file() or path.stat().st_size > limit:
        raise ValueError('Expected a bounded regular file without symlinks')
    if private and (path.stat().st_mode & 0o077 or path.stat().st_uid != os.getuid()):
        raise ValueError('Private state files require owner-only permissions')
    return path


def read(path, **kwargs):
    return graph_document.decode_json(regular(path, **kwargs).read_bytes())


def atomic(path, raw):
    private_io.atomic_write(path, raw)


_ALIAS_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]{0,31}$')
_KEEP_PREVIOUS_GENERATIONS = 5


class StaleTaskInputsError(ValueError):
    """Raised when one or more pinned input files of a prepared task changed on disk."""

    def __init__(self, message, diagnostic):
        super().__init__(message)
        self.diagnostic = diagnostic


def validate_alias(value):
    if not isinstance(value, str) or not _ALIAS_RE.fullmatch(value):
        raise ValueError('Workspace alias must match [A-Za-z0-9][A-Za-z0-9._-]{0,31}')
    if value.strip().lower() == 'figma flow':
        raise ValueError('Workspace alias cannot duplicate the base product name')
    return value


def workspace_manifest_name(alias=None):
    from panel_artifacts import display_name  # plugin_panel validates every panel view on import
    base = display_name()
    return f'{base} ({alias})' if alias else base


def _read_workspace_alias(workspace):
    identity = read(workspace / 'identity.json', private=True)
    alias = identity.get('alias')
    return validate_alias(alias) if alias is not None else None




def _changed_input_pins(task, current_pins):
    old_pins = task.get('input_pins') if isinstance(task.get('input_pins'), dict) else {}
    args = list(task.get('generator_args') or [])
    flag_basenames = {}
    idx = 0
    while idx < len(args):
        token = args[idx]
        if isinstance(token, str) and token.startswith('--') and idx + 1 < len(args):
            nxt = args[idx + 1]
            if isinstance(nxt, str) and not nxt.startswith('--'):
                flag_basenames[token] = Path(nxt).name
            idx += 2
        else:
            idx += 1
    changed = []
    for key in sorted(set(old_pins) | set(current_pins)):
        if old_pins.get(key) != current_pins.get(key):
            changed.append({
                'flag': key,
                'basename': flag_basenames.get(key, Path(key).name),
                'pinned_sha256': old_pins.get(key),
                'current_sha256': current_pins.get(key),
            })
    return changed


def _build_stale_inputs_error(workspace, task, changed_pins, *, stage='input-pins'):
    task_key = str(task.get('key', 'unknown'))
    revision = str(task.get('revision', ''))
    action = (
        f'Source inputs changed for prepared task {task_key!r} (current revision {revision}). '
        f'Re-prepare with `python3 -B tools/figma_workspace.py prepare --workspace <WORKSPACE> --key {task_key} '
        f'--replace-expected {revision} ...` (then reopen the same plugin), or retire it with '
        f'`python3 -B tools/figma_workspace.py retire --workspace <WORKSPACE> --tasks <SELECTION_JSON>`.'
    )
    diagnostic = {
        'stage': stage,
        'kind': 'stale-prepared-task-inputs',
        'task_key': task_key,
        'current_revision': revision,
        'changed_pins': changed_pins,
        'action': action,
    }
    return StaleTaskInputsError(action, diagnostic)


def private_dir(path, *, create=False):
    if os.name != 'posix' or fcntl is None:
        raise ValueError('Private workspaces currently require POSIX owner-only permissions')
    path = Path(path).expanduser().absolute()
    if create and not path.exists():
        path.mkdir(mode=0o700, parents=True)
    if path.is_symlink() or not path.is_dir():
        raise ValueError('Use a dedicated owner-only workspace directory (0700), without symlinks')
    st = path.stat()
    mode = stat.S_IMODE(st.st_mode)
    if (mode & 0o077) or st.st_uid != os.getuid():
        raise ValueError(
            f'Use a dedicated owner-only workspace directory (0700), without symlinks '
            f'(observed mode 0o{mode:03o}; run `chmod 700` on the workspace directory)'
        )
    return path


@contextmanager
def locked(workspace):
    workspace = private_dir(workspace)
    lock_path = workspace / '.workspace.lock'
    fd = os.open(lock_path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    with os.fdopen(fd, 'a+b') as lock:
        st = os.fstat(lock.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid() or (st.st_mode & 0o077):
            raise ValueError('Workspace lock must be private')
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield workspace


def label(value, name, limit):
    if not isinstance(value, str) or not value.strip() or len(value) > limit or any(ord(character) < 32 for character in value):
        raise ValueError(f'Invalid {name}')
    if secret_patterns.CREDENTIAL_VALUE_RE.search(value):
        raise ValueError('Credentials cannot be used as task labels')
    return value


def thread_identity(value):
    value = value or os.environ.get('CODEX_THREAD_ID')
    if value is None:
        return None
    if not isinstance(value, str) or not re.fullmatch(r'[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}', value):
        raise ValueError('Supply an originating Codex UUID with --thread-id or CODEX_THREAD_ID')
    return str(uuid.UUID(value))


MAX_PINNED_BYTES = 1_000_000
MAX_PINNED_SOURCES = 4096


def checked_port(value):
    if not local_endpoint.valid_port(value):
        raise ValueError('Expected a localhost port between 1024 and 65535')
    return value


def network(manifest):
    value = manifest.get('networkAccess', {})
    if value.get('allowedDomains') != ['none'] or set(value) - {'allowedDomains', 'devAllowedDomains'}:
        raise ValueError('Generated task requests an unsupported network boundary')
    domains = value.get('devAllowedDomains', [])
    if not isinstance(domains, list) or len(domains) > 8 or len(set(domains)) != len(domains):
        raise ValueError('Local development domains must be bounded and unique')
    for domain in domains:
        match = local_endpoint.ORIGIN_PATTERN.fullmatch(domain) if isinstance(domain, str) else None
        if not match:
            raise ValueError('Only exact localhost development origins are allowed')
        checked_port(int(match[1]))
    return domains


def runtime_module_names():
    return ('workspace_chat.js', 'workspace_transport.js', 'workspace_control.js', 'workspace_host.js')


def bundle_task_kinds():
    policy = read(ROOT / 'library' / 'figma-profile' / 'policy.json')
    return tuple(sorted(policy['taskOperations']))


def public_runtime_symbols():
    return (
        'assemble_shared_runtime',
        'bundle_task_kinds',
        'controlExecute',
        'controlRequest',
        'load_runtime_boundary_trace',
        'runtime_module_names',
        'trusted_sources',
        'workspaceControlTick',
    )


_SHARED_RUNTIME_HEADER = (
    'globalThis.WORKSPACE_PANEL_CONTRACTS = '
    + json.dumps(PANEL_CONTRACT_GRAPH, ensure_ascii=True, allow_nan=False, separators=(',', ':'))
    + ';\nglobalThis.WORKSPACE_ACTIVITY_CONTRACT = '
    + json.dumps(WORKSPACE_ACTIVITY_CONTRACT, ensure_ascii=True, allow_nan=False, separators=(',', ':'))
    + ';\n'
)
_TRUSTED_IGNORED = frozenset(('node_modules', '__pycache__', '.cache', '.pytest_cache', '.mypy_cache', '.git'))
_SCRIPT_CLOSE_RE = re.compile(r'</script', re.I)


class _SuffixView:
    __slots__ = ('suffix',)

    def __init__(self, suffix):
        self.suffix = suffix


@lru_cache(maxsize=None)
def _file_suffix(name):
    dot = name.rfind('.')
    return _SuffixView(name[dot:] if dot > 0 else '')




def _source_files(folder, ignored):
    """Non-directory entries under ROOT/folder as (relative path, DirEntry), walked like os.walk without following
    directory symlinks. DirEntry answers file-type questions from the directory listing, without a stat per file."""
    root = os.fspath(ROOT)
    files, pending = [], [folder]
    while pending:
        directory = pending.pop()
        try:
            with os.scandir(os.path.join(root, directory)) as listing:
                entries = list(listing)
        except OSError:
            continue
        for entry in entries:
            name = entry.name
            relative = directory + '/' + name
            try:
                is_dir = entry.is_dir()
            except OSError:
                is_dir = False
            if not is_dir:
                files.append((relative, entry))
            # Release audit records describe other revisions and are never compiled into the host.
            elif name not in ignored and relative != 'library/figma-api/audit':
                try:
                    is_link = entry.is_symlink()
                except OSError:
                    is_link = False
                if not is_link:
                    pending.append(relative)
    # The same order as sorting the Path objects: component by component.
    files.sort(key=lambda item: item[0].split('/'))
    return files


_TRUSTED_SOURCES_CACHE = None
_PUBLISH_STATIC_CACHE = None


def trusted_sources():
    global _TRUSTED_SOURCES_CACHE
    safe_cutoff = time.time_ns() - 2_000_000_000
    seen = set()
    matched = []
    signature = []
    cacheable = True
    for folder in ('tools', 'figma-bridge', 'library'):
        for relative, entry in _source_files(folder, _TRUSTED_IGNORED):
            # npm's local parser installation is tooling, not a native runtime input.
            if relative == 'library/figma-api/package-lock.json':
                continue
            path = _file_suffix(entry.name)
            runtime_source = path.suffix in {'.py', '.js', '.html', '.css', '.json'}
            library_source = folder == 'library' and path.suffix in {'.cjs', '.mjs', '.ts'}
            if not (runtime_source or library_source):
                continue
            try:
                is_file = entry.is_file()
            except OSError:
                is_file = False
            if is_file:
                try:
                    is_link = entry.is_symlink()
                except OSError:
                    is_link = False
                if is_link:
                    raise ValueError('Trusted generator sources cannot be symlinks')
                seen.add(relative)
                matched.append((relative, entry.path))
                st = entry.stat(follow_symlinks=False)
                signature.append((relative, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns))
                if st.st_mtime_ns >= safe_cutoff or st.st_ctime_ns >= safe_cutoff:
                    cacheable = False
    missing = [name for name in runtime_module_names() if f'figma-bridge/{name}' not in seen]
    if missing:
        raise ValueError('runtime module missing from trusted sources')
    cache_key = (os.fspath(ROOT), tuple(signature)) if cacheable else None
    cached = _TRUSTED_SOURCES_CACHE
    if cacheable and cached is not None and cached[0] == cache_key:
        return cached[1]
    hasher = hashlib.sha256()
    for relative, file_path in matched:
        hasher.update(relative.encode())
        with open(file_path, 'rb') as stream:
            hasher.update(stream.read())
    result = hasher.hexdigest()
    if cacheable:
        _TRUSTED_SOURCES_CACHE = (cache_key, result)
    return result


def load_runtime_boundary_trace():
    """Return the pinned control routes and trusted source range."""
    path = ROOT / 'tests' / 'fixtures' / 'rd07' / 'protocol-trace.json'
    trace = json.loads(path.read_text(encoding='utf-8'))
    if trace.get('schema') != 'figma-flow-runtime-boundary-v1':
        raise ValueError('runtime boundary trace schema mismatch')
    return trace


def arguments(kind, values, *, create_pair=True):
    result, parsed, pins = [], {}, {}
    index = 0
    while index < len(values):
        item = values[index]
        option, equals, value = item.partition('=')
        if option not in OPTIONS[kind]:
            raise ValueError('Only exact flags from the selected trusted generator are accepted')
        if option in parsed and option != '--include-page-id':
            raise ValueError('Duplicate generator option')
        if option == '--adopt':
            if equals:
                raise ValueError('--adopt does not take a value')
            value = True
            result.append(option)
        else:
            if not equals:
                index += 1
                if index == len(values):
                    raise ValueError('Missing generator option value')
                value = values[index]
            if not value or value.startswith('--'):
                raise ValueError('Missing generator option value')
            if option in PATH_OPTIONS:
                path = regular(value)
                value = str(path.resolve())
                pins[option] = digest(path.read_bytes())
            elif option == '--pair-dir':
                value = str(private_dir(value, create=create_pair).resolve())
            elif option == '--receiver-port':
                value = str(checked_port(int(value)))
            elif option == '--paired-state':
                value = str(private_dir(value).resolve())
                pins[option] = digest(regular(Path(value) / 'connection.json', private=True, limit=1_000_000).read_bytes())
            result.extend([option, value])
        parsed.setdefault(option, []).append(value)
        index += 1
    return result, {key: value if key == '--include-page-id' else value[0] for key, value in parsed.items()}, pins




def private_tree(path):
    total = 0
    for item in [path, *path.rglob('*')]:
        if item.is_symlink() or not (item.is_dir() or item.is_file()):
            raise ValueError('Generated artifacts must be regular files or directories')
        if item.is_file():
            total += item.stat().st_size
        item.chmod(0o700 if item.is_dir() else 0o600)
    if total > MAX_BYTES:
        raise ValueError('Generated task exceeds the private artifact size limit')


def child(workspace, relative):
    path = workspace
    for part in Path(relative).parts:
        if part in ('..', '/', ''):
            raise ValueError('Workspace path escape')
        path = path / part
        if path.is_symlink():
            raise ValueError('Workspace paths cannot traverse symlinks')
    return path


def sign_catalogue(workspace, catalogue):
    key = regular(Path(workspace) / 'compiler.key', private=True, limit=128).read_bytes()
    if len(key) != 32:
        raise ValueError('Invalid private compiler signing key')
    payload = {name: value for name, value in catalogue.items() if name != 'signature'}
    return {**payload, 'signature': hmac.new(key, encode(payload), hashlib.sha256).hexdigest()}


def require_idle_publication(workspace):
    CONTROL_SCHEMA = local_endpoint.CONTROL_SCHEMA
    directory = child(workspace, '.control')
    if not directory.exists():
        return
    directory = child(private_dir(directory), 'requests')
    if not directory.exists():
        return
    for path in private_dir(directory).glob('*.json'):
        request = read(path, private=True, limit=32768)
        if not isinstance(request, dict) or request.get('schema') != CONTROL_SCHEMA:
            raise ValueError('Invalid private control request')
        if request.get('state') == 'claimed':
            raise ValueError('Workspace publication blocked: wait for current native run to finish; inspect status with figma_control.py status')


def current(workspace, *, repair=True):
    identity = read(workspace / 'identity.json', private=True)
    if identity.get('schema') != SCHEMA or not re.fullmatch(r'[0-9]+', str(identity.get('plugin_id', ''))):
        raise ValueError('Unknown workspace identity')
    alias = validate_alias(identity['alias']) if identity.get('alias') is not None else None
    manifest = read(workspace / 'manifest.json', private=True)
    if manifest.get('name') != workspace_manifest_name(alias) or manifest.get('id') != identity['plugin_id']:
        raise ValueError('Foreign plugin identity cannot be replaced')
    match = re.fullmatch(r'\.generations/([a-f0-9]{32})/code.js', str(manifest.get('main', '')))
    if not match or manifest.get('ui') != f'.generations/{match[1]}/ui.html':
        raise ValueError('Workspace generation pointer is invalid')
    folder = private_dir(child(workspace, '.generations/' + match[1]))
    catalogue = read(folder / 'catalogue.json', private=True)
    if not hmac.compare_digest(str(catalogue.get('signature', '')), sign_catalogue(workspace, catalogue)['signature']):
        raise ValueError('Workspace catalogue signature mismatch')
    if catalogue.get('plugin_id') != identity['plugin_id'] or catalogue.get('generation') != match[1] or catalogue.get('schema') != SCHEMA:
        raise ValueError('Workspace catalogue identity mismatch')
    if repair and (not (workspace / 'catalogue.json').exists() or read(workspace / 'catalogue.json', private=True) != catalogue):
        require_idle_publication(workspace)
        atomic(workspace / 'catalogue.json', encode(catalogue))
    return catalogue


def check_source_pins(pins):
    if not isinstance(pins, list) or len(pins) > 256:
        raise ValueError('Invalid bounded source input pins')
    seen = set()
    for pin in pins:
        if not isinstance(pin, dict) or set(pin) != {'path', 'sha256'}:
            raise ValueError('Invalid source input pin')
        path, sha = pin['path'], pin['sha256']
        if not isinstance(path, str) or not Path(path).is_absolute() or path in seen or not isinstance(sha, str) or not re.fullmatch(r'[a-f0-9]{64}', sha):
            raise ValueError('Invalid source input path or digest')
        seen.add(path)
        if digest(regular(path).read_bytes()) != sha:
            raise ValueError('Source inputs changed; obtain fresh admission before preparation')
    return pins


def source_inputs(staging):
    sidecar = staging / 'source-inputs.json'
    if not sidecar.exists():
        return []
    value = read(sidecar, private=True, limit=128 * 1024)
    if not isinstance(value, dict) or set(value) != {'schema', 'pins'} or value['schema'] != schema_ids.ID['sourcePins']:
        raise ValueError('Invalid generator source input sidecar')
    return check_source_pins(value['pins'])


def runtime_info(catalogue):
    return {'version': read(ROOT / 'plugin.json')['version'],
            'implementation': trusted_sources(), 'generation': catalogue['generation']}




















_LAST_PUBLICATION_RETENTION = {}


def assemble_shared_runtime(bridge):
    from plugin_panel import panel_messages
    chat_messages = panel_messages('chat')
    copy = {key: chat_messages['chat.' + key] for key in ('defaultPrompt', 'redactedEmail')}
    prefix = _SHARED_RUNTIME_HEADER + 'const FLOW_CHAT_COPY = ' + json.dumps(copy, ensure_ascii=True) + ';\n'
    return prefix + '\n'.join((Path(bridge) / name).read_text(encoding='utf-8') for name in runtime_module_names())



# Documentation and compiler hints in library/design-ops/contract.json. The plugin never reads them.
_DESIGN_CONTRACT_DOCS = frozenset({'schema', 'description', 'excludedProps', 'newerTypes'})
_DESIGN_CONTRACT_ROW_DOCS = frozenset({'api', 'makes', 'note', 'since', 'via', 'beta'})


def _plugin_design_contract():
    contract = read(ROOT / 'library' / 'design-ops' / 'contract.json')
    if contract.get('schema') != schema_ids.ID['designOpsContract']:
        raise ValueError('Unknown design-ops contract')
    tables = {
        table: {name: {key: value for key, value in row.items() if key not in _DESIGN_CONTRACT_ROW_DOCS}
                for name, row in contract[table].items()}
        for table in ('ops', 'props', 'styleProps')
    }
    return {**{key: value for key, value in contract.items() if key not in _DESIGN_CONTRACT_DOCS}, **tables}


def publish(workspace, catalogue, *, expected_implementation=None):
    if expected_implementation is not None and not re.fullmatch(r'[a-f0-9]{64}', expected_implementation):
        raise ValueError('Expected trusted implementation digest required for pinned publication')
    history, retired = dependency_history(workspace)
    if not isinstance(catalogue.get('tasks'), list):
        raise ValueError('Task dependency catalogue required')
    admitted_keys = {row['key'] for row in catalogue['tasks']
                     if isinstance(row, dict) and isinstance(row.get('key'), str)} | retired.keys()
    history = [row for row in history if row['key'] in admitted_keys]
    catalogue = {**catalogue, 'tasks': normalize_task_dependencies(catalogue['tasks'], history=history)}
    active = {(row['key'], row['revision']) for row in catalogue['tasks']}
    required = {(edge['task_key'], edge['revision']) for row in catalogue['tasks']
                for edge in row.get('depends_on', [])} - active
    pins = {(row['key'], row['revision']): row for row in history}
    retained = [pins[identity] for identity in sorted(required)]
    for row in retained:
        # Historical source inputs can change; only the immutable output remains pinned.
        task_artifacts(workspace, {key: value for key, value in row.items()
                                  if key not in ('generator_args', 'source_input_pins', 'input_root')})
    catalogue['dependency_artifacts'] = retained
    active_keys = {row['key'] for row in catalogue['tasks']}
    tombstones = [row for key, row in sorted(retired.items()) if key not in active_keys]
    require_idle_publication(workspace)
    generation = uuid.uuid4().hex
    runtime = runtime_info({'generation': generation})
    if expected_implementation is not None and runtime['implementation'] != expected_implementation:
        raise ValueError('Trusted implementation changed before pinned batch publication')
    folder = child(workspace, '.generations/' + generation)
    folder.mkdir(mode=0o700)
    tasks, domains = [], set()
    for task in catalogue['tasks']:
        bundle = task_artifacts(workspace, task)
        domains.update(task['domains'])
        metadata = public_task_metadata(task)
        code = regular(bundle / 'code.js', private=True).read_text()
        facts, html = task_surface(task['kind'], code, regular(bundle / 'ui.html', private=True).read_text(), shared=True)
        metadata.update(facts, paired=bool(task['domains']))
        tasks.append(json.dumps(metadata, ensure_ascii=True)[:-1] + ',"run":function(){const figma=workspaceTaskFigma();const __html__=workspaceTaskHtml(workspaceAppHtml(' + json.dumps(html, ensure_ascii=True) + '));\n' + code + '\n}}')
    control = None
    if (workspace / 'control.json').exists():
        from figma_control import config
        private = config(workspace)
        control = {'url': local_endpoint.origin(private['port']), 'token': private['token']}
        domains.add(control['url'])
    if len(domains) > 8:
        raise ValueError('Workspace exceeds its exact localhost origin limit')
    from panel_artifacts import read_panel_artifact
    from plugin_panel import display_name, registered_home_model, registered_home_view, render_app, supported_locales
    bridge = ROOT / 'figma-bridge'
    home_model = registered_home_model()
    static_key = (os.fspath(ROOT), runtime['implementation'])
    global _PUBLISH_STATIC_CACHE
    static_cached = _PUBLISH_STATIC_CACHE
    if static_cached is not None and static_cached[0] == static_key:
        limits_locales_js, packaged_assets_js, runtime_footer_js = static_cached[1]
    else:
        limits_locales_js = (
            'const WORKSPACE_READ_LIMITS = ' + json.dumps(read_limits(ROOT)) + ';\n'
            'const WORKSPACE_RELAY_VIEWER = true;\n'
            'const FLOW_LOCALES = ' + json.dumps(list(supported_locales()), ensure_ascii=True) + ';\n'
        )
        react_js = _SCRIPT_CLOSE_RE.sub(lambda _match: r'<\/script', read_panel_artifact(bridge.parent, 'script'))
        packaged_assets_js = (
            'const packagedReact = ' + json.dumps(react_js) + ';\n'
            'const packagedCSS = ' + json.dumps(read_panel_artifact(bridge.parent, 'bundleStyle')) + ';\n'
            "function workspaceAppHtml(template){return template.replace('/* FLOW_SHARED_PANEL_STYLES */',()=>packagedCSS).replace('/* FLOW_SHARED_REACT_APPLICATION */',()=>packagedReact);}\n"
        )
        policy = read(ROOT / 'library' / 'figma-profile' / 'policy.json')
        control_transport(policy)
        footer_parts = [
            'const WORKSPACE_PROFILE_POLICY = ' + json.dumps(policy, ensure_ascii=True) + ';\n',
            'const DESIGN_OPS_CONTRACT = ' + json.dumps(_plugin_design_contract(), ensure_ascii=True, separators=(',', ':')) + ';\n',
            'const DESIGN_OPS_LIMITS = ' + json.dumps(dict(runtime_limits.LIMITS['designOps'])) + ';\n',
        ]
        for source in ('profile_policy.js', 'workspace_profile.js', 'relay_view.js', 'workspace_changes.js', 'native_fast_read.js',
                       'design_ops_values.js', 'design_ops_nodes.js', 'design_ops_library.js', 'design_ops_look.js', 'design_ops_rollback.js', 'design_ops.js',
                       'device_overlay.js'):
            footer_parts.append((bridge / source).read_text(encoding='utf-8') + '\n')
        footer_parts.append(assemble_shared_runtime(bridge))
        runtime_footer_js = ''.join(footer_parts)
        _PUBLISH_STATIC_CACHE = (static_key, (limits_locales_js, packaged_assets_js, runtime_footer_js))
    alias = _read_workspace_alias(workspace)
    code = ''.join((
        'const WORKSPACE_RUNTIME = ', json.dumps(runtime), ';\n',
        'const WORKSPACE_ALIAS = ', json.dumps(alias, ensure_ascii=True), ';\n',
        'const WORKSPACE_PET_LIMITS = ', json.dumps(home_model['petRoom']['limits']), ';\n',
        limits_locales_js,
        'const FLOW_TASKS = [', ',\n'.join(tasks), '];\n',
        'const FLOW_RETIRED = ', json.dumps(tombstones, ensure_ascii=True), ';\n',
        packaged_assets_js,
        'const WORKSPACE_CONTROL_CONFIG = ', json.dumps(control, ensure_ascii=True), ';\n',
        runtime_footer_js,
    ))
    if runtime['implementation'] != trusted_sources():
        raise ValueError('Trusted runtime sources changed during publication; retry')
    atomic(folder / 'code.js', code.encode())
    atomic(folder / 'ui.html', render_app(registered_home_view(), home_model).encode())
    retention = _plan_generation_retention(workspace, new_generation=generation, keep_previous=_KEEP_PREVIOUS_GENERATIONS)
    result = sign_catalogue(workspace, {**catalogue, 'generation': generation, 'runtime': runtime, **({'alias': alias} if alias else {})})
    atomic(folder / 'catalogue.json', encode(result))
    manifest_name = workspace_manifest_name(alias)
    manifest = {'name': manifest_name, 'id': catalogue['plugin_id'], 'api': '1.0.0',
        'main': f'.generations/{generation}/code.js', 'ui': f'.generations/{generation}/ui.html',
        'editorType': ['figma'], 'documentAccess': 'dynamic-page', 'enablePrivatePluginApi': True,
        'permissions': ['currentuser', 'teamlibrary'],
        'networkAccess': {'allowedDomains': ['none']}}
    if domains:
        manifest['networkAccess']['devAllowedDomains'] = sorted(domains)
    network(manifest)
    cat_path = workspace / 'catalogue.json'
    before_cat = regular(cat_path, private=True).read_bytes() if cat_path.exists() else None
    atomic(cat_path, encode(result))
    try:
        atomic(workspace / 'manifest.json', encode(manifest))
    except Exception:
        try:
            if before_cat is not None:
                atomic(cat_path, before_cat)
            else:
                cat_path.unlink(missing_ok=True)
        except Exception:
            pass
        raise
    gens_root = workspace / '.generations'
    pruned_actual = []
    if gens_root.is_dir() and not gens_root.is_symlink():
        for stale_name in retention['pruned_generations']:
            stale_dir = gens_root / stale_name
            try:
                if stale_dir.is_dir() and not stale_dir.is_symlink():
                    shutil.rmtree(stale_dir)
                    pruned_actual.append(stale_name)
            except OSError:
                pass
    _LAST_PUBLICATION_RETENTION[str(workspace)] = {
        'added_generation': generation,
        'preserved_generations': retention['preserved_generations'],
        'pruned_generations': pruned_actual,
    }
    return result




def _add_prepare_input_args(parser):
    parser.add_argument('--input-record')
    parser.add_argument('--input-root')


def init(workspace, id_from, chat_port=None, alias=None):
    assigned = read(id_from, limit=1_000_000).get('id')
    if not isinstance(assigned, str) or not re.fullmatch(r'[0-9]+', assigned):
        raise ValueError('--id-from must contain a Figma-assigned numeric plugin ID')
    normalized_alias = validate_alias(alias) if alias is not None else None
    workspace = Path(workspace).expanduser().absolute()
    if workspace.exists() and not (workspace / 'identity.json').exists() and any(workspace.iterdir()):
        raise ValueError('Refusing to overwrite unrelated workspace files')
    workspace = private_dir(workspace, create=True)
    with locked(workspace):
        if not (workspace / 'manifest.json').exists() or chat_port is not None or normalized_alias is not None:
            require_idle_publication(workspace)
        alias_changed = False
        if (workspace / 'identity.json').exists():
            identity = read(workspace / 'identity.json', private=True)
            allowed_keys = {'schema', 'plugin_id', 'alias'}
            if not set(identity).issubset(allowed_keys) or identity.get('schema') != SCHEMA or identity.get('plugin_id') != assigned:
                raise ValueError('Workspace already belongs to a different plugin identity')
            existing_alias = identity.get('alias')
            if normalized_alias is not None and normalized_alias != existing_alias:
                updated_identity = {'schema': SCHEMA, 'plugin_id': assigned, 'alias': normalized_alias}
                atomic(workspace / 'identity.json', encode(updated_identity))
                alias_changed = True
                active_alias = normalized_alias
            else:
                active_alias = existing_alias
        else:
            new_identity = {'schema': SCHEMA, 'plugin_id': assigned}
            if normalized_alias is not None:
                new_identity['alias'] = normalized_alias
            atomic(workspace / 'identity.json', encode(new_identity))
            active_alias = normalized_alias
        if chat_port is not None:
            checked_port(chat_port)
            if (workspace / 'chat.json').exists():
                if read(workspace / 'chat.json', private=True)['port'] != chat_port:
                    raise ValueError('Workspace already owns a different chat endpoint')
            else:
                atomic(workspace / 'chat.json', encode({'schema': schema_ids.ID['workspaceChat'], 'port': chat_port, 'token': secrets.token_hex(32)}))
        if not (workspace / 'compiler.key').exists():
            atomic(workspace / 'compiler.key', secrets.token_bytes(32))
        for name in ('.tasks', '.generations'):
            private_dir(workspace / name, create=True)
        catalogue = current(workspace) if (workspace / 'manifest.json').exists() and not alias_changed else {'schema': SCHEMA, 'plugin_id': assigned, 'tasks': []}
        if alias_changed and (workspace / 'catalogue.json').exists():
            catalogue = read(workspace / 'catalogue.json', private=True)
        if not (workspace / 'manifest.json').exists() or chat_port is not None or alias_changed:
            catalogue = publish(workspace, catalogue)
        return {
            'manifest': str(workspace / 'manifest.json'),
            'manifest_name': workspace_manifest_name(active_alias),
            'alias': active_alias,
            'plugin_id': assigned,
            'tasks': len(catalogue['tasks']),
        }


def _emit_workspace_prepare_metric(workspace, kind, status, key, tasks):
    try:
        if local_endpoint.read_endpoint(workspace) is None:
            return
        counts = {}
        for row in tasks or []:
            row_kind = row.get('kind')
            if row_kind:
                counts[row_kind] = counts.get(row_kind, 0) + 1
        import metrics
        metrics.emit_cli_source_event(workspace, 'workspace', {
            'kind': kind,
            'status': status,
            'task_key': key,
            'task_counts_by_kind': counts,
        })
    except Exception:
        pass


def prepare(workspace, key, title, kind, generator_args, project=None, thread_id=None, replace_expected=None, *, infer_thread=True, depends_on=None, input_record=None, input_root=None, preview=False):
    if not re.fullmatch(r'[a-z][a-z0-9]*(?:-[a-z0-9]+)*', key) or len(key) > 64:
        raise ValueError('Task keys must be lowercase readable kebab names, at most 64 characters')
    title = label(title, 'task title', 160)
    project = label(project, 'project label', 120) if project else ''
    thread_id = thread_identity(thread_id) if thread_id is not None or infer_thread else None
    if kind not in OPTIONS:
        raise ValueError('Unknown trusted task kind')
    args, options, pins = arguments(kind, generator_args)
    input_effect = None
    pinned = None
    if input_record is not None:
        import input_effect
        pinned = input_effect.summarize_input_record(input_record)
        if len(pinned['bytes']) > MAX_PINNED_BYTES:
            raise ValueError('Input record exceeds the admission limit')
    if input_root is not None:
        if pinned is None:
            raise ValueError('--input-root requires an input record')
        input_root = str(input_effect._root(input_root))
        sources = input_record.get('sources')
        if not isinstance(sources, list) or not 1 <= len(sources) <= MAX_PINNED_SOURCES:
            raise ValueError('Input record requires bounded source hashes')
        for source in sources:
            if (not isinstance(source, dict) or not isinstance(source.get('path'), str)
                    or 'sha256' not in source
                    or (source['sha256'] is not None
                        and (not isinstance(source['sha256'], str)
                             or not re.fullmatch(r'[a-f0-9]{64}', source['sha256'])))):
                raise ValueError('Invalid input record source hash')
        if input_effect.freshness(input_record, input_root)['status'] != 'current':
            raise ValueError('Input record sources changed; project and admit a fresh record')
    payload = {'kind': kind, 'args': args, 'pins': pins, 'title': title, 'project': project, 'threadId': thread_id}
    if depends_on is not None:
        payload['depends_on'] = depends_on
    if pinned is not None:
        payload['input_record'] = pinned['sha256']
    if input_root is not None:
        payload['input_root'] = input_root
    request_sha = digest(encode(payload))
    with locked(workspace) as workspace:
        catalogue = current(workspace)
        previous = next((task for task in catalogue['tasks'] if task['key'] == key), None)
        if previous and previous.get('input_root') is not None and (pinned is None or input_root is None):
            raise ValueError('Existing task requires its admitted input record and root')
        if previous and replace_expected is None and previous.get('request_sha256') != request_sha:
            raise ValueError('Task key already exists with different inputs; use --replace-expected')
        if replace_expected is not None and (not previous or previous['revision'] != replace_expected):
            raise ValueError('Stale task revision; list the workspace before replacement')
        before = trusted_sources()
        with tempfile.TemporaryDirectory(prefix='.prepare-', dir=workspace) as temporary:
            staging = Path(temporary) / 'artifacts'
            bundle, file_key, page_id, domains, source_sha = generate(kind, args, options, staging, catalogue['plugin_id'])
            if before != trusted_sources():
                raise ValueError('Trusted generator sources changed during preparation; retry')
            nested_pins = source_inputs(staging)
            if arguments(kind, args, create_pair=False)[2] != pins:
                raise ValueError('Source inputs changed during preparation')
            if input_root is not None and input_effect.freshness(input_record, input_root)['status'] != 'current':
                raise ValueError('Input record sources changed during preparation; admit a fresh record')
            revision = digest(encode({'request': request_sha, 'source': source_sha, 'generators': before, 'source_inputs': nested_pins}))
            previous_generation = catalogue.get('generation')
            if previous and previous['revision'] == revision:
                task_artifacts(workspace, previous)
                if replace_expected is not None and previous.get('generator_sha256') != before:
                    if preview:
                        ret = _plan_generation_retention(workspace, new_generation=None, keep_previous=_KEEP_PREVIOUS_GENERATIONS)
                        return {'key': key, 'revision': revision, 'unchanged': False, 'metadata_only': True,
                                'preview': True, 'reopen_required': True, 'previous_generation': previous_generation,
                                'expected_generation': previous_generation, 'would_add_generation': True,
                                'preserved_generations': ret['preserved_generations'],
                                'would_prune_generations': ret['pruned_generations'],
                                'file_key': file_key, 'page_id': page_id,
                                'manifest': str(workspace / 'manifest.json')}
                    require_idle_publication(workspace)
                    repaired = {**previous, 'generator_sha256': before}
                    updated_tasks = [repaired if item['key'] == key else item for item in catalogue['tasks']]
                    result = publish(workspace, {**catalogue, 'tasks': updated_tasks})
                    ret = _LAST_PUBLICATION_RETENTION.get(str(workspace), {})
                    _emit_workspace_prepare_metric(workspace, kind, 'metadata-updated', key, updated_tasks)
                    return {'key': key, 'revision': revision, 'unchanged': False, 'metadata_only': True,
                            'reopen_required': True, 'previous_generation': previous_generation,
                            'expected_generation': result['generation'], 'file_key': file_key, 'page_id': page_id,
                            'added_generation': ret.get('added_generation', result['generation']),
                            'preserved_generations': ret.get('preserved_generations', []),
                            'pruned_generations': ret.get('pruned_generations', []),
                            'manifest': str(workspace / 'manifest.json'), 'generation': result['generation']}
                ret = _plan_generation_retention(workspace, new_generation=None, keep_previous=_KEEP_PREVIOUS_GENERATIONS + 1)
                _emit_workspace_prepare_metric(workspace, kind, 'unchanged', key, catalogue['tasks'])
                return {'key': key, 'revision': revision, 'unchanged': True,
                        **({'preview': True, 'would_add_generation': False, 'would_prune_generations': []} if preview else {'pruned_generations': []}),
                        'reopen_required': False, 'previous_generation': previous_generation,
                        'expected_generation': previous_generation, 'file_key': file_key, 'page_id': page_id,
                        'preserved_generations': ret['existing_generations'],
                        'manifest': str(workspace / 'manifest.json')}
            if previous and replace_expected is None:
                raise ValueError('Task key already exists with different inputs; use --replace-expected')
            if preview:
                ret = _plan_generation_retention(workspace, new_generation=None, keep_previous=_KEEP_PREVIOUS_GENERATIONS)
                return {'key': key, 'revision': revision, 'unchanged': False, 'preview': True,
                        'reopen_required': True, 'previous_generation': previous_generation,
                        'expected_generation': previous_generation, 'file_key': file_key, 'page_id': page_id,
                        'would_add_generation': True,
                        'preserved_generations': ret['preserved_generations'],
                        'would_prune_generations': ret['pruned_generations'],
                        'manifest': str(workspace / 'manifest.json')}
            require_idle_publication(workspace)
            history, _ = dependency_history(workspace)
            retained = next((row for row in history if row['key'] == key and row['revision'] == revision
                             and row.get('request_sha256') == request_sha), None)
            if retained is not None:
                artifact_root = workspace / retained['artifact_dir']
                task_artifacts(workspace, retained)
                tasks = [retained if item['key'] == key else item for item in catalogue['tasks']]
                if previous is None:
                    tasks.append(retained)
                result = publish(workspace, {**catalogue, 'tasks': tasks})
                ret = _LAST_PUBLICATION_RETENTION.get(str(workspace), {})
                return {'key': key, 'revision': revision, 'unchanged': False,
                        'reopen_required': True, 'previous_generation': previous_generation,
                        'expected_generation': result['generation'], 'file_key': file_key, 'page_id': page_id,
                        'added_generation': ret.get('added_generation', result['generation']),
                        'preserved_generations': ret.get('preserved_generations', []),
                        'pruned_generations': ret.get('pruned_generations', []),
                        'manifest': str(workspace / 'manifest.json'), 'generation': result['generation'],
                        'artifacts': str(artifact_root),
                        'web_module': str(artifact_root / 'web-module.mjs') if kind == 'sync' else None}
            private_tree(staging)
            artifact_id = uuid.uuid4().hex
            relative = '.tasks/' + artifact_id
            bundle_relative = str(bundle.relative_to(staging)) or '.'
            task = {'key': key, 'title': title, 'project': project, 'kind': kind,
                'generator_args': args, 'input_pins': pins, 'source_input_pins': nested_pins, 'generator_sha256': before,
                'threadId': thread_id, 'fileKey': file_key, 'pageId': page_id,
                'revision': revision, 'request_sha256': request_sha, 'artifact_dir': relative, 'bundle_relative': bundle_relative,
                'domains': domains, 'artifact_hashes': {name: digest((bundle / name).read_bytes()) for name in DEPENDENCY_ARTIFACTS}}
            if depends_on is not None:
                task['depends_on'] = depends_on
            if pinned is not None:
                atomic(bundle / 'input-record.json', pinned['bytes'])
                task['input_record'] = {'artifact': 'input-record.json', 'sha256': pinned['sha256']}
                task['input_summary'] = pinned['summary']
                if input_root is not None:
                    task['input_root'] = input_root
            tasks = [task if item['key'] == key else item for item in catalogue['tasks']]
            if previous is None:
                tasks.append(task)
            tasks = normalize_task_dependencies(tasks, history=history)
            artifact_root = child(workspace, relative)
            manifest_before = regular(workspace / 'manifest.json', private=True).read_bytes()
            os.replace(staging, artifact_root)
            try:
                result = publish(workspace, {**catalogue, 'tasks': tasks})
            except Exception:
                # The manifest is the commit marker; never reclaim an admitted artifact.
                if regular(workspace / 'manifest.json', private=True).read_bytes() == manifest_before:
                    os.replace(artifact_root, staging)
                raise
            ret = _LAST_PUBLICATION_RETENTION.get(str(workspace), {})
            _emit_workspace_prepare_metric(workspace, kind, 'prepared', key, tasks)
            return {'key': key, 'revision': revision, 'unchanged': False, 'manifest': str(workspace / 'manifest.json'),
                'generation': result['generation'], 'artifacts': str(artifact_root),
                'reopen_required': True, 'previous_generation': previous_generation,
                'expected_generation': result['generation'], 'file_key': file_key, 'page_id': page_id,
                'added_generation': ret.get('added_generation', result['generation']),
                'preserved_generations': ret.get('preserved_generations', []),
                'pruned_generations': ret.get('pruned_generations', []),
                'web_module': str(artifact_root / 'web-module.mjs') if kind == 'sync' else None}






from workspace_compiler import (
    _plan_generation_retention,
    paired_compile,
    _run_graph_sync,
    generate,
    replay_batch,
    replay,
    task_artifacts,
    task_input_record,
    task_input_freshness,
    task_surface,
    normalize_task_dependencies,
    dependency_history,
    load_task_dependency_fixtures,
    public_task_metadata,
)
from workspace_cli import (
    list_tasks,
    activity,
    history_detail,
    refresh,
    retire,
    main,
)


if __name__ == '__main__':
    raise SystemExit(main())
