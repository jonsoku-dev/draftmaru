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


def private_dir(path, *, create=False):
    if os.name != 'posix' or fcntl is None:
        raise ValueError('Private workspaces currently require POSIX owner-only permissions')
    path = Path(path).expanduser().absolute()
    if create and not path.exists():
        path.mkdir(mode=0o700, parents=True)
    if path.is_symlink() or not path.is_dir() or path.stat().st_mode & 0o077 or path.stat().st_uid != os.getuid():
        raise ValueError('Use a dedicated owner-only workspace directory (0700), without symlinks')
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


def assemble_shared_runtime(bridge):
    from plugin_panel import panel_messages
    chat_messages = panel_messages('chat')
    copy = {key: chat_messages['chat.' + key] for key in ('defaultPrompt', 'redactedEmail')}
    prefix = _SHARED_RUNTIME_HEADER + 'const FLOW_CHAT_COPY = ' + json.dumps(copy, ensure_ascii=True) + ';\n'
    return prefix + '\n'.join((Path(bridge) / name).read_text(encoding='utf-8') for name in runtime_module_names())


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


def paired_compile(options, output, plugin_id):
    from figma_bridge import compile_plugin
    connection = read(Path(options['--paired-state']) / 'connection.json', private=True, limit=1_000_000)
    owner = connection.get('identity', {})
    if owner.get('plugin_id') != plugin_id or owner.get('resolved_sha256') != options.get('--reviewed-sha256') or owner.get('resolved_sha256') != digest(Path(options['--input']).read_bytes()):
        raise ValueError('Paired state identity or reviewed source differs from the workspace')
    if not re.fullmatch(r'[A-Za-z0-9]+', str(owner.get('file_key', ''))) or not local_endpoint.PAGE_ID_RE.fullmatch(str(owner.get('page_id', ''))):
        raise ValueError('Paired state requires exact native file and page pins')
    token = connection.get('token')
    if not isinstance(token, str) or not local_endpoint.SHA256_RE.fullmatch(token):
        raise ValueError('Invalid private paired capability')
    sync_port, preview_port = checked_port(connection['sync_port']), checked_port(connection['preview_port'])
    import http.client
    client = http.client.HTTPConnection(local_endpoint.ORIGIN_HOST, sync_port, timeout=local_endpoint.timeout_seconds('request'))
    try:
        # Invalid shape is rejected before native snapshots or project state can be applied.
        client.request('POST', '/sync', b'{}', {'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json'})
        response = client.getresponse()
        body = response.read(runtime_limits.NETWORK['maxErrorResponseBytes'])
        if response.status != 409 or json.loads(body) != {'error': 'Expected the paired native snapshot.'}:
            raise ValueError('Existing paired endpoint did not authenticate the expected protocol')
    finally:
        client.close()
    project = Path(owner.get('project', '')).resolve(strict=True)
    product = options.get('--product-graph')
    if product and Path(product).resolve() != project / 'graph.json':
        raise ValueError('Paired production graph differs from its owner')
    if not options.get('--selection') and (options.get('--batch') or options.get('--asset-receipts')):
        raise ValueError('Asset receipts require selected production admission')
    config = {'url': local_endpoint.origin(sync_port) + '/sync', 'preview_url': local_endpoint.origin(preview_port) + '/',
              'file_key': owner['file_key'], 'page_id': owner['page_id'], 'token': token}
    try:
        compile_plugin(options['--input'], options['--reviewed-sha256'], output, plugin_id,
            local_sync=config, technical_existing=not options.get('--selection'), selection_path=options.get('--selection'),
            product_graph=project / 'graph.json' if options.get('--selection') else None,
            batch_path=options.get('--batch'), asset_receipts=options.get('--asset-receipts'))
    except (ValueError, OSError, TypeError, KeyError) as error:
        raise ValueError('Trusted paired generator rejected its source admission') from error
    return owner['file_key'], owner['page_id']


def _run_graph_sync(kind, options, output, plugin_id):
    import graph_sync
    try:
        if kind == 'discover':
            file_key = options.get('--file-key')
            page_id = options.get('--page-id')
            if not file_key or not page_id:
                raise ValueError('explicit native file and page IDs required')
            graph_sync.discovery_bundle(
                file_key,
                page_id,
                list(options.get('--include-page-id') or []),
                str(output),
                plugin_id,
                options.get('--api-probe'),
                options.get('--read-measure'),
            )
        else:
            graph_path = options.get('--graph')
            native_readback = options.get('--native-readback')
            pairing = graph_sync.read(options['--pairing']) if options.get('--pairing') else None
            if not graph_path or (not native_readback and not pairing):
                raise ValueError('provide --native-readback or --pairing')
            graph_sync.export_bundle(
                graph_path,
                str(output),
                str(output / 'web-module.mjs'),
                graph_sync.read(native_readback) if native_readback else None,
                pairing,
                plugin_id,
                bool(options.get('--adopt')),
                graph_sync.read(options['--import-report']) if options.get('--import-report') else None,
            )
    except (ValueError, KeyError, OSError, RuntimeError, TypeError) as error:
        raise ValueError('Trusted generator rejected the task; verify its source pins and admission requirements') from error
    return output


def generate(kind, args, options, output, plugin_id):
    file_key = page_id = None
    if kind == 'native-edit' and '--recipe' in options:
        import workspace_recipes
        bundle = workspace_recipes.prepare_relay_example(options, output, plugin_id)
    elif kind == 'native-edit' and set(options) != {'--plan'}:
        raise ValueError('Native edit requires --plan or a scoped bundled example')
    elif kind == 'import' and '--paired-state' in options:
        file_key, page_id = paired_compile(options, output, plugin_id)
        bundle = output
    elif kind in ('discover', 'sync') and ROOT == _INSTALL_ROOT:
        bundle = _run_graph_sync(kind, options, output, plugin_id)
    else:
        if kind == 'import':
            command, tail, bundle = 'figma_bridge.py', args, output
        elif kind == 'review':
            portable = []
            for option, value in options.items():
                if option not in ('--pair-dir', '--receiver-port'):
                    portable.extend([option, value])
            command, tail, bundle = 'figma_draft.py', ['prepare', *portable], output / 'plugin'
        elif kind == 'native-edit':
            command, tail, bundle = 'native_edit.py', ['prepare', *args], output
        elif kind == 'discover':
            command, tail, bundle = 'graph_sync.py', ['discover', *args], output
        else:
            command, tail, bundle = 'graph_sync.py', ['export', *args, '--web-module', str(output / 'web-module.mjs')], output
        generator_env = None
        if kind == 'native-edit' and not os.environ.get('FIGMA_FLOW_BOOKING_APK'):
            # The compiler runs in the install directory, outside the calling project's selection.
            plan = read(Path(options['--plan']))
            if isinstance(plan, dict) and isinstance(plan.get('platform_review'), dict) and plan['platform_review'].get('runs'):
                from platform_target import previous
                selected = previous('android').get('FIGMA_FLOW_BOOKING_APK')
                if selected:
                    generator_env = {**os.environ, 'FIGMA_FLOW_BOOKING_APK': selected}
        result = subprocess.run([sys.executable, '-B', str(ROOT / 'tools' / command), *tail,
            '--out', str(output), '--plugin-id', plugin_id], cwd=ROOT, capture_output=True, timeout=180,
            env=generator_env)
        if result.returncode:
            raise ValueError('Trusted generator rejected the task; verify its source pins and admission requirements')
    if kind == 'review' and ('--pair-dir' in options or '--receiver-port' in options):
        if options.get('--selection'):
            raise ValueError('Selected production uses its own verifier; exploratory receiver pairing is unsupported')
        if not options.get('--pair-dir') or not options.get('--receiver-port'):
            raise ValueError('Paired review requires both --pair-dir and --receiver-port')
        from figma_draft import ui_html
        packet = read(output / 'packet.json')
        if not packet.get('fileKey'):
            raise ValueError('Paired review requires an explicit checked Figma file target')
        pair_dir = private_dir(options['--pair-dir'])
        pair_identity = {'schema': 'figma-flow-workspace-review-pair-v1', 'plugin_id': plugin_id,
                         'fileKey': packet['fileKey'], 'packet_sha256': packet['packet_sha256'],
                         'receiver_port': int(options['--receiver-port'])}
        owner_path = pair_dir / 'identity.json'
        if owner_path.exists() and read(owner_path, private=True, limit=4096) != pair_identity:
            raise ValueError('Review pairing belongs to a different file, packet, port or plugin')
        capability = pair_dir / 'capability'
        if not capability.exists():
            atomic(capability, secrets.token_hex(32).encode())
        token = regular(capability, private=True, limit=128).read_text().strip()
        if not local_endpoint.SHA256_RE.fullmatch(token):
            raise ValueError('Invalid private review capability')
        if not owner_path.exists():
            atomic(owner_path, encode(pair_identity))
        paired = output / 'paired-plugin'
        paired.mkdir(mode=0o700)
        for name in ('code.js', 'manifest.json'):
            atomic(paired / name, regular(bundle / name).read_bytes())
        atomic(paired / 'ui.html', ui_html({'url': local_endpoint.origin(options['--receiver-port']) + '/draft-readback', 'capability': token}, review=packet).encode())
        paired_manifest = read(paired / 'manifest.json')
        paired_manifest['networkAccess']['devAllowedDomains'] = [local_endpoint.origin(options['--receiver-port'])]
        atomic(paired / 'manifest.json', encode(paired_manifest))
        bundle = paired
    manifest = read(bundle / 'manifest.json')
    if manifest.get('id') != plugin_id or manifest.get('main') != 'code.js' or manifest.get('ui') != 'ui.html' or manifest.get('api') != '1.0.0' or manifest.get('editorType') != ['figma'] or manifest.get('documentAccess') != 'dynamic-page':
        raise ValueError('Generated plugin identity or entry contract differs from this workspace')
    domains = network(manifest)
    regular(bundle / 'code.js')
    regular(bundle / 'ui.html')
    if kind == 'sync':
        data = read(output / 'native-plan.json')
        file_key, page_id, identity = data['file_key'], data['page_id'], data
    elif kind == 'review':
        data = read(output / 'packet.json')
        file_key, identity = data.get('fileKey'), {key: value for key, value in data.items() if key != 'prepared_at'}
        if '--pair-dir' in options:
            identity = {'packet': identity, 'capability_sha256': digest(regular(Path(options['--pair-dir']) / 'capability', private=True).read_bytes())}
    elif kind == 'native-edit':
        identity = read(output / 'native-edit-plan.json')
        file_key, page_id = identity['file_key'], identity['page_id']
    elif kind == 'discover':
        file_key, page_id = options.get('--file-key'), options.get('--page-id')
        identity = options
    else:
        identity = read(output / 'reviewed-payload.json')
    return bundle, file_key, page_id, domains, digest(encode(identity))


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
    from plugin_panel import display_name
    manifest = read(workspace / 'manifest.json', private=True)
    if manifest.get('name') != display_name() or manifest.get('id') != identity['plugin_id']:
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


def task_artifacts(workspace, task):
    if task_input_freshness(workspace, task)['status'] == 'stale':
        raise ValueError('Task input sources changed; prepare a fresh admitted input record')
    check_source_pins(task.get('source_input_pins', []))
    if 'generator_args' in task:
        _, _, pins = arguments(task['kind'], task['generator_args'], create_pair=False)
        if pins != task.get('input_pins'):
            raise ValueError('Prepared task inputs changed; obtain fresh admission')
    relative = task['artifact_dir']
    if not re.fullmatch(r'\.tasks/[a-f0-9]{32}', relative):
        raise ValueError('Task artifact path escapes the private catalogue')
    folder = private_dir(child(workspace, relative))
    bundle_relative = task['bundle_relative']
    if bundle_relative not in ('.', 'plugin', 'paired-plugin'):
        raise ValueError('Unsupported task bundle entry')
    bundle = child(folder, bundle_relative)
    if set(task['artifact_hashes']) != set(DEPENDENCY_ARTIFACTS):
        raise ValueError('Prepared task artifact coverage is incomplete')
    for name, sha in task['artifact_hashes'].items():
        if name not in DEPENDENCY_ARTIFACTS or digest(regular(bundle / name, private=True).read_bytes()) != sha:
            raise ValueError('Prepared task artifacts changed; prepare a fresh admitted task')
    return bundle


def task_input_record(workspace, task):
    pin = task.get('input_record')
    if pin is None:
        return None
    if (not isinstance(pin, dict) or set(pin) != {'artifact', 'sha256'}
            or pin['artifact'] != 'input-record.json' or not isinstance(pin['sha256'], str)
            or not re.fullmatch(r'[a-f0-9]{64}', pin['sha256'])
            or not isinstance(task.get('artifact_dir'), str)
            or not re.fullmatch(r'\.tasks/[a-f0-9]{32}', task['artifact_dir'])
            or task.get('bundle_relative') not in ('.', 'plugin', 'paired-plugin')):
        raise ValueError('Invalid task input record pin')
    folder = private_dir(child(Path(workspace), task['artifact_dir']))
    raw = regular(child(folder, task['bundle_relative']) / pin['artifact'], private=True, limit=1_000_000).read_bytes()
    if digest(raw) != pin['sha256']:
        raise ValueError('Task input record changed; prepare a fresh admitted record')
    record = json.loads(raw)
    import input_effect  # Imported where a task has an input record: it is a fifth of every command's start-up.
    input_effect.summarize_input_record(record)
    return record


def task_input_freshness(workspace, task):
    """Read exact pinned input bytes without repairing state or revealing private roots."""
    result = {'taskKey': task['key'], 'revision': task['revision'], 'status': 'unverified', 'changed': []}
    record = task_input_record(workspace, task)
    if record is None or task.get('input_root') is None:
        return result
    import input_effect
    state = input_effect.freshness(record, task['input_root'])
    return {**result, 'status': state['status'],
            'changed': [input_effect._safe_ref(path) for path in state['changed']]}


def task_surface(kind, code, original_html, *, shared=False):
    """Rebuild presentation from admitted data without replacing its pinned native handler."""
    if kind == 'review':
        from figma_draft import review_page_name, review_thumbnails
        if not code.startswith('const DRAFT='):
            raise ValueError('Unknown prepared review entry')
        packet, _ = json.JSONDecoder().raw_decode(code[len('const DRAFT='):])
        pair_line = re.search(r'^const PAIR = (.*);$', original_html, re.M)
        if not pair_line:
            raise ValueError('Unknown review pairing contract')
        pair = json.loads(pair_line[1])
        candidates = []
        for candidate in packet['candidates']:
            previews = [{'viewport': viewport, 'src': 'data:image/png;base64,' + data}
                        for viewport, data in review_thumbnails(packet, candidate)]
            candidates.append({'title': candidate['title'], 'previews': previews})
        cover = [{'title': entry['title'], 'src': entry['previews'][0]['src']}
                 for entry in candidates[:2] if entry['previews']]
        model = {'candidates': candidates, 'pair': pair, 'filePinned': bool(packet.get('fileKey')),
                 'pageName': review_page_name(packet, localized='\nvar FLOW_REVIEW_NATIVE_MESSAGES = ' in code),
                 'selectedProduction': packet.get('scope') == 'selected-production', 'scope': packet['scope'], 'sourceSelection': packet.get('sourceSelection')}
        from plugin_panel import render_app
        return {'preview': cover}, render_app('review', model, shared=shared)
    if kind == 'import':
        from plugin_panel import render_app
        payload, _ = json.JSONDecoder().raw_decode(code.split('\nconst PAYLOAD = ', 1)[1])
        facts = {'productionAdmitted': bool(payload.get('native_admission') and payload.get('selected_direction')),
                 'sourceSha256': payload['source_sha256']}
        return facts, render_app('import', shared=shared)
    match = re.search(r'<script id="graph-panel-config" type="application/json">(.*?)</script>', original_html, re.S)
    if not match:
        raise ValueError('Unknown prepared graph panel')
    from plugin_panel import render_app
    return {}, render_app('graph', json.loads(match[1]), shared=shared)


def normalize_task_dependencies(tasks, dependencies=None, *, history=()):
    """Validate explicit uses-output edges. Same project does not create an edge."""
    if not isinstance(tasks, list):
        raise ValueError('Task dependency catalogue required')
    by_key = {}
    for task in tasks:
        key = task.get('key') if isinstance(task, dict) else None
        if not isinstance(key, str) or key in by_key:
            raise ValueError('duplicate or invalid task')
        by_key[key] = task
    if dependencies is not None and not isinstance(dependencies, dict):
        raise ValueError('Task dependencies must be a map')
    provided = dependencies or {}
    historical = {(row['key'], row['revision']): row for row in history}
    normalized = []
    outgoing = {}
    for task in tasks:
        explicit = task['key'] in provided or 'depends_on' in task
        raw = provided[task['key']] if task['key'] in provided else task.get('depends_on', [])
        if not isinstance(raw, list):
            raise ValueError('Task dependencies must be a list')
        edges = []
        seen = set()
        for edge in raw:
            if not isinstance(edge, dict) or set(edge) != {'task_key', 'revision', 'relation', 'artifact', 'artifact_sha256'}:
                raise ValueError('Invalid task dependency')
            target = edge['task_key']
            if any(not isinstance(edge[field], str) for field in edge):
                raise ValueError('Invalid task dependency field type')
            if not re.fullmatch(r'[a-f0-9]{64}', edge['artifact_sha256']):
                raise ValueError('Invalid task dependency artifact digest')
            if target == task['key']:
                raise ValueError(f'self edge: {task["key"]}')
            pinned = historical.get((target, edge['revision']))
            if target not in by_key and pinned is None:
                raise ValueError(f'missing target: {target}')
            if edge['relation'] != DEPENDENCY_RELATION:
                raise ValueError(f'unsupported dependency relation: {edge["relation"]}')
            if target in by_key and edge['revision'] == by_key[target].get('revision'):
                pinned = by_key[target]
            if pinned is None:
                raise ValueError(f'dependency revision is not current: {target}')
            artifact = edge['artifact']
            if not isinstance(artifact, str) or artifact not in DEPENDENCY_ARTIFACTS:
                raise ValueError(f'unregistered artifact: {artifact}')
            digest_value = edge['artifact_sha256']
            if pinned.get('artifact_hashes', {}).get(artifact) != digest_value:
                raise ValueError(f'artifact hash mismatch: {target}/{artifact}')
            identity = (target, edge['revision'], edge['relation'], artifact, digest_value)
            if identity in seen:
                raise ValueError(f'duplicate edge: {task["key"]} -> {target}')
            seen.add(identity)
            edges.append(dict(edge))
        outgoing[task['key']] = [item['task_key'] for item in edges]
        if explicit:
            stored = dict(task)
            stored['depends_on'] = edges
            normalized.append(stored)
        else:
            normalized.append(task)
    visiting, visited = set(), set()

    def walk(key):
        if key in visiting:
            raise ValueError(f'cycle: {key}')
        if key in visited:
            return
        visiting.add(key)
        for target in outgoing.get(key, []):
            walk(target)
        visiting.remove(key)
        visited.add(key)

    for key in outgoing:
        walk(key)
    return normalized


def dependency_history(workspace):
    """Use committed signed pins and retirement archives, never uncommitted generations."""
    previous = current(workspace, repair=False) if (workspace / 'manifest.json').exists() else None
    history = list(previous.get('dependency_artifacts', [])) + previous['tasks'] if previous else []
    retired = {}
    records = child(workspace, '.retired')
    if records.exists():
        entries = [read(path, private=True) for path in sorted(private_dir(records).glob('*.json'))]
        if any(not isinstance(record, dict) or not isinstance(record.get('created_at'), str) for record in entries):
            raise ValueError('Invalid retirement archive')
        for record in sorted(entries, key=lambda item: item['created_at']):
            archived = record.get('catalogue_before') if isinstance(record, dict) else None
            if (not isinstance(record, dict) or record.get('schema') != 'figma-flow-workspace-retirement-record-v1'
                    or not isinstance(archived, dict)
                    or archived.get('schema') != SCHEMA
                    or archived.get('plugin_id') != previous['plugin_id']
                    or archived.get('generation') != record.get('before_generation')
                    or not hmac.compare_digest(str(archived.get('signature', '')), sign_catalogue(workspace, archived)['signature'])):
                raise ValueError('Invalid retirement archive')
            rows = record.get('retired_tasks')
            if not isinstance(rows, list):
                raise ValueError('Invalid retirement archive tasks')
            for row in rows:
                if not isinstance(row, dict) or row not in archived.get('tasks', []):
                    raise ValueError('Invalid retirement archive task')
                history.append(row)
                retired[row['key']] = {'key': row['key'], 'revision': row['revision']}
    return history, retired


def load_task_dependency_fixtures(root):
    """Load the pinned legacy catalogue and the one declared uses-output edge."""
    root = Path(root)
    legacy = json.loads((root / 'tests/fixtures/rd03/legacy-tasks.json').read_text(encoding='utf-8'))
    declared = json.loads((root / 'tests/fixtures/rd03/declared-edges.json').read_text(encoding='utf-8'))
    if legacy.get('schema') != 'figma-flow-task-fixture-v1' or declared.get('schema') != 'figma-flow-task-fixture-v1':
        raise ValueError('Invalid task dependency fixture')
    return {'legacy': normalize_task_dependencies(legacy['tasks']), 'declared': normalize_task_dependencies(declared['tasks'])}


def public_task_metadata(task):
    """Copy the public task fields and explicit dependency edges. Extra edge fields stay out."""
    metadata = {key: task.get(key) for key in ('key', 'title', 'project', 'kind', 'fileKey', 'pageId', 'threadId', 'revision', 'handoff')}
    metadata['has_input_record'] = isinstance(task.get('input_record'), dict)
    summary = task.get('input_summary')
    if isinstance(summary, list) and summary:
        from input_effect import _safe_ref
        rows = []
        for row in summary:
            ref = row.get('ref') if isinstance(row, dict) else None
            if not isinstance(ref, str) or '/Users/' in ref or ref.startswith('/'):
                continue
            rows.append({**{field: row.get(field) for field in ('kind', 'status', 'digest')},
                         'ref': _safe_ref(ref), 'source': _safe_ref(row.get('source', ''))})
        if rows:
            metadata['input_summary'] = rows
    edges = task.get('depends_on')
    if not isinstance(edges, list) or not edges:
        return metadata
    safe = []
    for edge in edges:
        if not isinstance(edge, dict):
            continue
        safe.append({field: edge[field] for field in ('task_key', 'revision', 'relation', 'artifact', 'artifact_sha256')})
    if safe:
        metadata['depends_on'] = safe
    return metadata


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
    global _PUBLISH_STATIC_CACHE
    from panel_artifacts import read_panel_artifact
    from plugin_panel import display_name, registered_home_model, registered_home_view, render_app, supported_locales
    bridge = ROOT / 'figma-bridge'
    home_model = registered_home_model()
    static_key = (os.fspath(ROOT), runtime['implementation'])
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
        footer_parts = ['const WORKSPACE_PROFILE_POLICY = ' + json.dumps(policy, ensure_ascii=True) + ';\n']
        for source in ('profile_policy.js', 'workspace_profile.js', 'relay_view.js', 'workspace_changes.js', 'native_fast_read.js', 'device_overlay.js'):
            footer_parts.append((bridge / source).read_text(encoding='utf-8') + '\n')
        footer_parts.append(assemble_shared_runtime(bridge))
        runtime_footer_js = ''.join(footer_parts)
        _PUBLISH_STATIC_CACHE = (static_key, (limits_locales_js, packaged_assets_js, runtime_footer_js))
    code = ''.join((
        'const WORKSPACE_RUNTIME = ', json.dumps(runtime), ';\n',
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
    result = sign_catalogue(workspace, {**catalogue, 'generation': generation, 'runtime': runtime})
    atomic(folder / 'catalogue.json', encode(result))
    manifest = {'name': display_name(), 'id': catalogue['plugin_id'], 'api': '1.0.0',
        'main': f'.generations/{generation}/code.js', 'ui': f'.generations/{generation}/ui.html',
        'editorType': ['figma'], 'documentAccess': 'dynamic-page', 'enablePrivatePluginApi': True,
        'permissions': ['currentuser'],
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
    if gens_root.is_dir() and not gens_root.is_symlink():
        try:
            old_gens = [
                p for p in gens_root.iterdir()
                if p.name != generation and p.is_dir() and not p.is_symlink() and re.fullmatch(r'[a-f0-9]{32}', p.name)
            ]
            if len(old_gens) > 5:
                old_gens.sort(key=lambda p: p.stat().st_mtime_ns, reverse=True)
                for stale_dir in old_gens[5:]:
                    try:
                        shutil.rmtree(stale_dir)
                    except OSError:
                        pass
        except OSError:
            pass
    return result


def init(workspace, id_from, chat_port=None):
    assigned = read(id_from, limit=1_000_000).get('id')
    if not isinstance(assigned, str) or not re.fullmatch(r'[0-9]+', assigned):
        raise ValueError('--id-from must contain a Figma-assigned numeric plugin ID')
    workspace = Path(workspace).expanduser().absolute()
    if workspace.exists() and not (workspace / 'identity.json').exists() and any(workspace.iterdir()):
        raise ValueError('Refusing to overwrite unrelated workspace files')
    workspace = private_dir(workspace, create=True)
    with locked(workspace):
        if not (workspace / 'manifest.json').exists() or chat_port is not None:
            require_idle_publication(workspace)
        if (workspace / 'identity.json').exists():
            identity = read(workspace / 'identity.json', private=True)
            if identity != {'schema': SCHEMA, 'plugin_id': assigned}:
                raise ValueError('Workspace already belongs to a different plugin identity')
        else:
            atomic(workspace / 'identity.json', encode({'schema': SCHEMA, 'plugin_id': assigned}))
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
        catalogue = current(workspace) if (workspace / 'manifest.json').exists() else {'schema': SCHEMA, 'plugin_id': assigned, 'tasks': []}
        if not (workspace / 'manifest.json').exists() or chat_port is not None:
            catalogue = publish(workspace, catalogue)
        return {'manifest': str(workspace / 'manifest.json'), 'plugin_id': assigned, 'tasks': len(catalogue['tasks'])}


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


def prepare(workspace, key, title, kind, generator_args, project=None, thread_id=None, replace_expected=None, *, infer_thread=True, depends_on=None, input_record=None, input_root=None):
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
            if previous and previous['revision'] == revision:
                task_artifacts(workspace, previous)
                if replace_expected is not None and previous.get('generator_sha256') != before:
                    require_idle_publication(workspace)
                    repaired = {**previous, 'generator_sha256': before}
                    updated_tasks = [repaired if item['key'] == key else item for item in catalogue['tasks']]
                    result = publish(workspace, {**catalogue, 'tasks': updated_tasks})
                    _emit_workspace_prepare_metric(workspace, kind, 'metadata-updated', key, updated_tasks)
                    return {'key': key, 'revision': revision, 'unchanged': False, 'metadata_only': True,
                            'manifest': str(workspace / 'manifest.json'), 'generation': result['generation']}
                _emit_workspace_prepare_metric(workspace, kind, 'unchanged', key, catalogue['tasks'])
                return {'key': key, 'revision': revision, 'unchanged': True, 'manifest': str(workspace / 'manifest.json')}
            if previous and replace_expected is None:
                raise ValueError('Task key already exists with different inputs; use --replace-expected')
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
                return {'key': key, 'revision': revision, 'unchanged': False,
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
            _emit_workspace_prepare_metric(workspace, kind, 'prepared', key, tasks)
            return {'key': key, 'revision': revision, 'unchanged': False, 'manifest': str(workspace / 'manifest.json'),
                'generation': result['generation'], 'artifacts': str(artifact_root),
                'web_module': str(artifact_root / 'web-module.mjs') if kind == 'sync' else None}


def replay_batch(workspace, expected_catalogue, expected_implementation):
    """Regenerate stale task bundles in one private batch and publish one generation."""
    import input_effect
    if not isinstance(expected_catalogue, dict) or not re.fullmatch(r'[a-f0-9]{64}', str(expected_implementation)):
        raise ValueError('A signed workspace snapshot and trusted implementation digest are required')
    expected_signature = expected_catalogue.get('signature')
    if not isinstance(expected_signature, str) or not re.fullmatch(r'[a-f0-9]{64}', expected_signature):
        raise ValueError('A signed workspace snapshot is required')
    with locked(workspace) as root:
        catalogue = current(root, repair=False)
        if (not hmac.compare_digest(expected_signature, sign_catalogue(root, expected_catalogue)['signature'])
                or not hmac.compare_digest(expected_signature, catalogue['signature'])
                or expected_catalogue.get('generation') != catalogue['generation']
                or expected_catalogue.get('plugin_id') != catalogue['plugin_id']):
            raise ValueError('Workspace changed before native batch replay; inspect current tasks before retrying')
        if trusted_sources() != expected_implementation:
            raise ValueError('Trusted implementation changed before native batch replay')
        require_idle_publication(root)
        history, _ = dependency_history(root)
        original_tasks = catalogue['tasks']
        normalized = normalize_task_dependencies(original_tasks, history=history)
        if normalized != original_tasks:
            raise ValueError('Task dependencies changed during native batch preflight')

        admissions = {}
        for task in original_tasks:
            if 'generator_args' not in task or 'input_pins' not in task:
                raise ValueError('Legacy task has no replay arguments; prepare with original admission')
            task_artifacts(root, task)
            args, options, pins = arguments(task['kind'], task['generator_args'], create_pair=False)
            if pins != task['input_pins']:
                raise ValueError('Prepared task inputs changed; obtain fresh admission')
            record = task_input_record(root, task)
            pinned = input_effect.summarize_input_record(record) if record is not None else None
            if task.get('input_root') is not None and pinned is None:
                raise ValueError('Task input root has no admitted input record')
            payload = {'kind': task['kind'], 'args': args, 'pins': pins,
                'title': label(task['title'], 'task title', 160),
                'project': label(task.get('project'), 'project label', 120) if task.get('project') else '',
                'threadId': thread_identity(task.get('threadId')) if task.get('threadId') is not None else None}
            if 'depends_on' in task:
                payload['depends_on'] = task['depends_on']
            if pinned is not None:
                payload['input_record'] = pinned['sha256']
            if task.get('input_root') is not None:
                payload['input_root'] = str(input_effect._root(task['input_root']))
            request_sha = digest(encode(payload))
            if task.get('request_sha256') is not None and task['request_sha256'] != request_sha:
                raise ValueError('Task admission request changed; prepare a fresh admitted task')
            admissions[task['key']] = (args, options, pins, request_sha, record, pinned)

        with tempfile.TemporaryDirectory(prefix='.replay-batch-', dir=root) as temporary:
            batch = Path(temporary)
            next_tasks, staged, replayed_count = [], [], 0
            for index, task in enumerate(original_tasks):
                if task.get('generator_sha256') == expected_implementation:
                    next_tasks.append(task)
                    continue
                replayed_count += 1
                args, options, pins, request_sha, record, pinned = admissions[task['key']]
                task_stage = batch / f'task-{index:04d}'
                bundle, file_key, page_id, domains, source_sha = generate(
                    task['kind'], args, options, task_stage, catalogue['plugin_id'])
                if arguments(task['kind'], args, create_pair=False)[2] != pins:
                    raise ValueError('Task inputs changed during native batch replay')
                nested_pins = source_inputs(task_stage)
                if nested_pins != task.get('source_input_pins', []):
                    raise ValueError('Task source pins changed during native batch replay; re-admit this task')
                if file_key != task.get('fileKey') or page_id != task.get('pageId'):
                    raise ValueError('Task destination changed during native batch replay; re-admit this task')
                if task.get('input_root') is not None and input_effect.freshness(record, task['input_root'])['status'] != 'current':
                    raise ValueError('Task input sources changed during native batch replay; admit a fresh record')
                if pinned is not None:
                    atomic(bundle / 'input-record.json', pinned['bytes'])
                revision = digest(encode({'request': request_sha, 'source': source_sha,
                    'generators': expected_implementation, 'source_inputs': nested_pins}))
                if revision == task['revision']:
                    next_tasks.append({**task, 'generator_sha256': expected_implementation})
                    continue
                private_tree(task_stage)
                relative = '.tasks/' + uuid.uuid4().hex
                bundle_relative = str(bundle.relative_to(task_stage)) or '.'
                replayed = {**task, 'generator_args': args, 'input_pins': pins,
                    'source_input_pins': nested_pins, 'generator_sha256': expected_implementation,
                    'fileKey': file_key, 'pageId': page_id, 'revision': revision,
                    'request_sha256': request_sha, 'artifact_dir': relative,
                    'bundle_relative': bundle_relative, 'domains': domains,
                        'artifact_hashes': {name: digest(regular(bundle / name, private=True).read_bytes())
                        for name in DEPENDENCY_ARTIFACTS}}
                next_tasks.append(replayed)
                staged.append((task_stage, relative))

            if trusted_sources() != expected_implementation:
                raise ValueError('Trusted implementation changed during native batch replay')
            normalized = normalize_task_dependencies(next_tasks, history=history)
            if any(before.get('depends_on') != after.get('depends_on')
                   for before, after in zip(original_tasks, normalized)):
                raise ValueError('Task dependencies changed during native batch replay; re-admit dependent tasks')
            require_idle_publication(root)
            latest = current(root, repair=False)
            if (latest['generation'] != catalogue['generation']
                    or not hmac.compare_digest(latest['signature'], catalogue['signature'])):
                raise ValueError('Workspace changed during native batch replay; inspect current tasks before retrying')

            manifest_before = regular(root / 'manifest.json', private=True).read_bytes()
            catalogue_path = root / 'catalogue.json'
            catalogue_before = regular(catalogue_path, private=True).read_bytes() if catalogue_path.exists() else None
            promoted = []
            try:
                for task_stage, relative in staged:
                    destination = child(root, relative)
                    private_dir(destination.parent)
                    if destination.exists():
                        raise ValueError('Replay artifact identity collision; retry the batch')
                    os.replace(task_stage, destination)
                    promoted.append((destination, task_stage))
                published = publish(root, {**catalogue, 'tasks': normalized},
                    expected_implementation=expected_implementation)
            except Exception:
                manifest_after = regular(root / 'manifest.json', private=True).read_bytes()
                if manifest_after == manifest_before:
                    rollback_errors = []
                    for destination, task_stage in reversed(promoted):
                        if destination.exists() and not task_stage.exists():
                            try:
                                os.replace(destination, task_stage)
                            except OSError:
                                rollback_errors.append(destination.name)
                    if catalogue_before is not None:
                        atomic(catalogue_path, catalogue_before)
                    elif catalogue_path.exists():
                        catalogue_path.unlink()
                    if rollback_errors:
                        raise ValueError('Batch publication failed; staged artifacts need workspace inspection')
                    raise
                committed = current(root, repair=False)
                if (committed.get('tasks') != normalized
                        or committed.get('runtime', {}).get('implementation') != expected_implementation):
                    raise ValueError('Native batch publication outcome is uncertain; inspect the workspace before retrying')
                published = committed
            committed = current(root, repair=False)
            if (committed['generation'] != published['generation']
                    or committed.get('tasks') != normalized
                    or committed.get('runtime', {}).get('implementation') != expected_implementation):
                raise ValueError('Native batch publication did not match the validated task snapshot')
            return {'generation': committed['generation'], 'replayed': replayed_count,
                'tasks': len(normalized)}


def replay(workspace, key, expected_revision):
    with locked(workspace) as root:
        catalogue = current(root)
        row = next((row for row in catalogue['tasks'] if row['key'] == key), None)
        if not row or row['revision'] != expected_revision:
            raise ValueError('Stale task revision; list the workspace before replay')
        if 'generator_args' not in row or 'input_pins' not in row:
            raise ValueError('Legacy task has no replay arguments; prepare with original admission')
        task_artifacts(root, row)
        input_record = task_input_record(root, row)
        args = row['generator_args']
    return prepare(workspace, key, row['title'], row['kind'], args,
                   row.get('project'), row.get('threadId'), expected_revision, infer_thread=False,
                   depends_on=row.get('depends_on'), input_record=input_record, input_root=row.get('input_root'))


def list_tasks(workspace):
    with locked(workspace) as workspace:
        catalogue = current(workspace)
        return {'manifest': str(workspace / 'manifest.json'), 'plugin_id': catalogue['plugin_id'],
            'tasks': [{key: task.get(key) for key in ('key', 'title', 'project', 'kind', 'threadId', 'fileKey', 'pageId', 'revision')} for task in catalogue['tasks']]}


def activity(workspace, file_key, page_id):
    """Read bounded task and canonical operation activity for one exact Figma scope."""
    import figma_control

    root = private_dir(workspace)
    if not re.fullmatch(r'[A-Za-z0-9]{1,128}', str(file_key)) or not local_endpoint.PAGE_ID_RE.fullmatch(str(page_id)):
        raise ValueError('Exact Figma file key and numeric page ID required')
    with locked(root):
        catalogue = current(root, repair=False)
        tasks = [row for row in catalogue['tasks']
                 if row.get('fileKey') in (None, file_key) and row.get('pageId') in (None, page_id)]
        freshness = [task_input_freshness(root, row) for row in tasks if row.get('input_record')]
        requests_dir = child(root, '.control/requests')
        rows = []
        if requests_dir.exists():
            requests_dir = private_dir(requests_dir)
            for path in sorted(requests_dir.glob('*.json'), key=lambda item: item.stat().st_mtime_ns, reverse=True):
                if not re.fullmatch(r'[a-f0-9]{32}\.json', path.name):
                    continue
                request = read(path, private=True, limit=32768)
                if (request.get('schema') != figma_control.SCHEMA or request.get('id') != path.stem
                        or request.get('file_key') != file_key or request.get('page_id') != page_id
                        or request.get('operation') not in set().union(*figma_control.OPERATIONS.values())):
                    continue
                journal = figma_control.journal_history(request)
                rows.append({'taskKey': request['key'], 'revision': request['revision'],
                    'operation': request['operation'], 'operationId': request['id'],
                    'state': request.get('state', 'unknown'), 'classification': journal['classification'],
                    'phase': journal['phase'], 'phases': journal['phases']})
                if len(rows) >= 80:
                    break
        states, phases, classifications = {}, {}, {}
        for row in rows:
            for counts, value in ((states, row['state']), (phases, row['phase']), (classifications, row['classification'])):
                counts[value] = counts.get(value, 0) + 1
        active = next((row for row in rows if row['state'] in {'claimed', 'pending', 'uncertain'}), None)
        stale = next((row for row in freshness if row['status'] == 'stale'), None)
        next_action = ('resolve-uncertain-operation' if active and active['state'] == 'uncertain' else
                       'wait-for-native-operation' if active else
                       'refresh-stale-task-inputs' if stale else
                       'open-matching-task' if tasks else 'prepare-task-for-scope')
        related = []
        by_key = {row['key']: row for row in tasks}
        for row in tasks:
            for edge in row.get('depends_on', []):
                target = by_key.get(edge.get('task_key'))
                related.append({'taskKey': row['key'], 'relatedTaskKey': edge['task_key'],
                    'revision': edge['revision'], 'relation': edge['relation'], 'artifact': edge['artifact'],
                    'artifactSha256': edge['artifact_sha256'], 'available': target is not None or
                    any(item.get('key') == edge['task_key'] and item.get('revision') == edge['revision']
                        for item in dependency_history(root)[0])})
        result = {'scope': {'fileKey': file_key, 'pageId': page_id, 'runtime': catalogue.get('runtime')},
            'taskCounts': {'total': len(tasks)},
            'tasks': [{'key': row['key'], 'title': row['title'], 'kind': row['kind'], 'revision': row['revision'],
                'project': row.get('project'), 'fileKey': row.get('fileKey'), 'pageId': row.get('pageId'),
                'dependsOn': row.get('depends_on', [])} for row in tasks],
            'operationCounts': {'state': states, 'phase': phases, 'classification': classifications},
            'operations': list(reversed(rows)), 'inputFreshness': freshness,
            'relatedTasks': related, 'nextAction': next_action,
            'clientStorageHistory': {'available': False, 'reason': 'Run the signed discover viewer-history operation to retrieve native file-scoped clientStorage records.'}}
        return result


def history_detail(workspace, file_key, page_id, operation_id, task_key, revision):
    """Return existing exact-scope, read-only operation detail and safe evidence projection."""
    import figma_control
    import operation_detail

    root = private_dir(workspace)
    if not re.fullmatch(r'[A-Za-z0-9]{1,128}', str(file_key)) or not local_endpoint.PAGE_ID_RE.fullmatch(str(page_id)):
        raise ValueError('Exact Figma file key and numeric page ID required')
    if not local_endpoint.OP_ID_RE.fullmatch(str(operation_id)):
        raise ValueError('Exact control operation ID required')
    with locked(root):
        catalogue = current(root, repair=False)
        request_path = child(root, '.control/requests/' + operation_id + '.json')
        request = read(request_path, private=True, limit=32768)
        session_id = request.get('session_id')
        runtime = catalogue['runtime']
    if not isinstance(session_id, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', session_id):
        session_id = 'codex-query'
    try:
        return operation_detail.build_operation_detail(root, {'session_id': session_id,
            'file_key': file_key, 'page_id': page_id, 'runtime': runtime,
            'operation_id': operation_id, 'task_key': task_key, 'revision': revision},
            control_schema=figma_control.SCHEMA, journal_history_fn=figma_control.journal_history,
            conflict_detail_fn=figma_control.conflict_detail)
    except (operation_detail.OperationNotFoundError, operation_detail.OperationRejectedError) as error:
        raise ValueError('Operation detail rejected: ' + error.reason) from error


def refresh(workspace):
    with locked(workspace) as root:
        updated = publish(root, current(root))
        return {'manifest': str(root / 'manifest.json'), 'generation': updated['generation'], 'tasks': len(updated['tasks'])}


def retire(workspace, tasks):
    selection = read(tasks, limit=32768)
    if not isinstance(selection, dict) or set(selection) != {'schema', 'tasks'} or selection['schema'] != 'figma-flow-workspace-retirement-v1':
        raise ValueError('Invalid retirement selection schema')
    selected = selection['tasks']
    if not isinstance(selected, list) or not 1 <= len(selected) <= 128:
        raise ValueError('Retirement requires 1 to 128 exact task revisions')
    expected = {}
    for row in selected:
        if not isinstance(row, dict) or set(row) != {'key', 'revision'}:
            raise ValueError('Invalid retirement task row')
        key, revision = row['key'], row['revision']
        if not isinstance(key, str) or not re.fullmatch(r'[a-z][a-z0-9]*(?:-[a-z0-9]+)*', key) or len(key) > 64 or key in expected or not isinstance(revision, str) or not local_endpoint.SHA256_RE.fullmatch(revision):
            raise ValueError('Invalid or duplicate retirement key or revision')
        expected[key] = revision
    with locked(workspace) as root:
        catalogue = current(root, repair=False)
        rows = {row['key']: row for row in catalogue['tasks']}
        if any(key not in rows or rows[key]['revision'] != revision for key, revision in expected.items()):
            raise ValueError('Retirement conflict: unknown task or stale revision; list the workspace')
        require_idle_publication(root)
        directory = child(root, '.control')
        marker = child(root, '.control/uncertainty.json')
        if marker.exists():
            CONTROL_SCHEMA = local_endpoint.CONTROL_SCHEMA
            pending = read(marker, private=True, limit=1_000_000)
            if not isinstance(pending, dict) or pending.get('schema') != CONTROL_SCHEMA or not isinstance(pending.get('operations'), dict):
                raise ValueError('Invalid private uncertainty marker')
            uncertain = bool(pending['operations'])
        else:
            uncertain = any(request.get('state') == 'uncertain' and request.get('operation') != 'read'
                for request in (read(path, private=True, limit=32768) for path in child(directory, 'requests').glob('*.json')))
        if uncertain:
            raise ValueError('Retirement blocked: native mutation remains uncertain; re-read the native state')
        remaining = [row for row in catalogue['tasks'] if row['key'] not in expected]
        for row in remaining:
            task_artifacts(root, row)
        record = {'schema': 'figma-flow-workspace-retirement-record-v1',
            'created_at': datetime.now(timezone.utc).isoformat(), 'before_generation': catalogue['generation'],
            'catalogue_before': catalogue, 'retired_tasks': [rows[key] for key in expected]}
        records = private_dir(child(root, '.retired'), create=True)
        record_path = records / (uuid.uuid4().hex + '.json')
        if private_io.has_user_symlink_ancestor(record_path):
            raise ValueError('Refusing symlink ancestor for retirement record')
        private_io.write_private_new(record_path.parent.resolve(strict=True) / record_path.name, encode(record))
        before = regular(root / 'catalogue.json', private=True).read_bytes()
        manifest_before = regular(root / 'manifest.json', private=True).read_bytes()
        try:
            result = publish(root, {**catalogue, 'tasks': remaining})
        except Exception:
            # The manifest is the commit point; retain the intent record on failure.
            if regular(root / 'manifest.json', private=True).read_bytes() == manifest_before:
                atomic(root / 'catalogue.json', before)
            raise
        return {'retired': selected, 'record': str(record_path), 'generation': result['generation'],
            'manifest': str(root / 'manifest.json')}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest='command', required=True)
    create = commands.add_parser('init', allow_abbrev=False)
    create.add_argument('--workspace', required=True)
    create.add_argument('--id-from', required=True)
    create.add_argument('--chat-port', type=int)
    remember = commands.add_parser('remember', allow_abbrev=False, help='Remember this workspace on this PC')
    remember.add_argument('--workspace', type=Path, required=True)
    remember.add_argument('--default', dest='set_default', action='store_true', help='Select it as the PC default')
    build = commands.add_parser('prepare', allow_abbrev=False)
    for option in ('workspace', 'key', 'title', 'kind'):
        build.add_argument('--' + option, required=True)
    build.add_argument('--project')
    build.add_argument('--thread-id')
    build.add_argument('--replace-expected')
    build.add_argument('--depends-on')
    build.add_argument('--input-record')
    build.add_argument('--input-root')
    refreshing = commands.add_parser('refresh', allow_abbrev=False)
    refreshing.add_argument('--workspace', required=True)
    replaying = commands.add_parser('replay', allow_abbrev=False)
    for option in ('workspace', 'key', 'expected-revision'):
        replaying.add_argument('--' + option, required=True)
    replaying_batch = commands.add_parser('replay-batch', allow_abbrev=False)
    replaying_batch.add_argument('--workspace', required=True)
    replaying_batch.add_argument('--catalogue')
    replaying_batch.add_argument('--expected-implementation')
    listing = commands.add_parser('list', allow_abbrev=False)
    listing.add_argument('--workspace', required=True)
    reporting = commands.add_parser('activity', allow_abbrev=False)
    reporting.add_argument('--workspace', required=True)
    reporting.add_argument('--file-key', required=True)
    reporting.add_argument('--page-id', required=True)
    detail = commands.add_parser('history-detail', allow_abbrev=False)
    for option in ('workspace', 'file-key', 'page-id', 'operation-id', 'task-key', 'revision'):
        detail.add_argument('--' + option, required=True)
    retiring = commands.add_parser('retire', allow_abbrev=False)
    retiring.add_argument('--workspace', required=True)
    retiring.add_argument('--tasks', required=True)
    values = list(sys.argv[1:] if argv is None else argv)
    separator = values.index('--') if '--' in values else len(values)
    args = parser.parse_args(values[:separator])
    if os.name != 'posix' or fcntl is None:
        print('figma-workspace: private workspaces currently require POSIX owner-only permissions; use the standalone generators on this platform', file=sys.stderr)
        return 2
    try:
        if args.command == 'init':
            if separator != len(values):
                raise ValueError('init does not accept generator arguments')
            result = init(args.workspace, args.id_from, args.chat_port)
        elif args.command == 'remember':
            if separator != len(values):
                raise ValueError('remember does not accept generator arguments')
            if not workspace_registry.register_workspace(args.workspace, set_default=args.set_default):
                raise ValueError('Cannot remember workspace. Check its initialized files and the privacy and validity of the PC registry.')
            result = {'remembered': True, 'workspace': str(args.workspace.resolve())}
        elif args.command == 'refresh':
            if separator != len(values):
                raise ValueError('refresh does not accept generator arguments')
            result = refresh(args.workspace)
        elif args.command == 'replay':
            if separator != len(values):
                raise ValueError('replay does not accept new generator arguments')
            result = replay(args.workspace, args.key, args.expected_revision)
        elif args.command == 'replay-batch':
            if separator != len(values):
                raise ValueError('replay-batch does not accept new generator arguments')
            ws_root = private_dir(args.workspace)
            expected_impl = args.expected_implementation or trusted_sources()
            if args.catalogue:
                expected_catalogue = read(Path(args.catalogue), private=True, limit=1_000_000)
            else:
                with locked(ws_root) as root:
                    expected_catalogue = current(root, repair=False)
            result = replay_batch(args.workspace, expected_catalogue, expected_impl)
        elif args.command == 'retire':
            if separator != len(values):
                raise ValueError('retire does not accept generator arguments')
            result = retire(args.workspace, args.tasks)
        elif args.command == 'activity':
            if separator != len(values):
                raise ValueError('activity does not accept generator arguments')
            result = activity(args.workspace, args.file_key, args.page_id)
        elif args.command == 'history-detail':
            if separator != len(values):
                raise ValueError('history-detail does not accept generator arguments')
            result = history_detail(args.workspace, args.file_key, args.page_id,
                args.operation_id, args.task_key, args.revision)
        elif args.command == 'prepare':
            if separator == len(values):
                raise ValueError('prepare requires literal -- before trusted generator flags')
            result = prepare(args.workspace, args.key, args.title, args.kind, values[separator + 1:], args.project, args.thread_id, args.replace_expected,
                depends_on=read(args.depends_on, limit=1_000_000) if args.depends_on else None,
                input_record=read(args.input_record, limit=1_000_000) if args.input_record else None,
                input_root=args.input_root)
        else:
            if separator != len(values):
                raise ValueError('list does not accept generator arguments')
            result = list_tasks(args.workspace)
        print(json.dumps(result, ensure_ascii=True))
        return 0
    except ValueError as error:
        print('figma-workspace: ' + str(error), file=sys.stderr)
        return 2
    except (OSError, KeyError, TypeError, subprocess.TimeoutExpired):
        print('figma-workspace: preparation rejected; verify private ownership, exact arguments, source admission and current revision', file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
