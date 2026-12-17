"""Build an offline Figma panel with only its own messages and shared navigation."""
from collections import namedtuple
import base64
import hashlib
from html import escape
from panel_artifacts import read_panel_artifact
from relay_limits import read_limits
import json
import os
import re
import stat
import time
from pathlib import Path

BRIDGE = Path(__file__).resolve().parents[1] / 'figma-bridge'
ROOT = BRIDGE.parent
VIEW_GRAPH = ROOT / 'library' / 'panel-design' / 'views.json'
_VIEW_SIGNAL = re.compile(r'data-flow-view=["\']([a-z][a-z0-9-]*)["\']|render_app\(["\']([a-z][a-z0-9-]*)["\']')
_VIEW_ID_RE = re.compile(r'[a-z][a-z0-9-]*')
_PARAM_RE = re.compile(r'\{(\w+)\}')
_STANDALONE_TOKEN_RE = re.compile(r'\{\{(local|token|media):([a-zA-Z0-9_-]+)\}\}')
_VIEW_ATTR_RE = re.compile(r'<html\b[^>]*\bdata-flow-view=["\']([^"\']+)["\']', re.I)
_PET_ASSET_NAME_RE = re.compile(r'[a-z0-9-]+[.]png')
_SCRIPT_CLOSE_RE = re.compile(r'</script', re.I)
_LOCALES_CACHE = None
_DISPLAY_NAME_CACHE = None
_PANEL_I18N_CACHE = None
_PET_IMAGE_CACHE = {}
_ESCAPED_SCRIPT_CACHE = None
_INLINE_MODEL_CACHE = None


def load_view_registry(*, root=ROOT, graph_path=None):
    """Load and validate the route-to-React-source graph used by the panel."""
    root = Path(root).resolve()
    graph_path = Path(graph_path) if graph_path is not None else root / 'library/panel-design/views.json'
    graph_path = graph_path.resolve()
    try:
        graph = json.loads(graph_path.read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f'Panel view graph unavailable: {error}') from error
    if not isinstance(graph, dict) or graph.get('schema') != 'figma-flow-panel-view-graph-v1' or graph.get('version') != 1:
        raise ValueError('Unsupported panel view graph')
    nodes = graph.get('nodes')
    edges = graph.get('edges')
    if not isinstance(nodes, list) or not isinstance(edges, list):
        raise ValueError('Panel view graph requires nodes and edges arrays')
    by_id = {}
    for node in nodes:
        if not isinstance(node, dict) or not isinstance(node.get('id'), str) or not node['id'] or node['id'] in by_id:
            raise ValueError('Panel view graph contains an invalid or duplicate node ID')
        by_id[node['id']] = node
    routes = {}
    for view in (node for node in nodes if node.get('type') == 'screen'):
        view_id = view['id']
        roles = {'registered-home': 'active', 'task': 'active', 'standalone': 'legacy'}
        if (not _VIEW_ID_RE.fullmatch(view_id) or view.get('role') not in roles or
                view.get('lifecycle') != roles[view.get('role')]):
            raise ValueError(f'Invalid panel view ID or role: {view_id}')
        locale = view.get('locale')
        if not isinstance(locale, str) or not locale:
            raise ValueError(f'Panel view locale required: {view_id}')
        implementations = [edge for edge in edges if isinstance(edge, dict) and
                            edge.get('from') == view_id and edge.get('type') == 'implemented by']
        if len(implementations) != 1:
            raise ValueError(f'Panel view requires exactly one React implementation edge: {view_id}')
        implementation = by_id.get(implementations[0].get('to'))
        if not implementation or implementation.get('type') != 'code' or not isinstance(implementation.get('source'), str):
            raise ValueError(f'Panel view React implementation is missing: {view_id}')
        source = (graph_path.parent / implementation['source']).resolve()
        try:
            source.relative_to(root / 'panel-ui/src')
        except ValueError as error:
            raise ValueError(f'Panel view source must stay under panel-ui/src: {view_id}') from error
        if source.suffix != '.jsx' or not source.is_file():
            raise ValueError(f'Panel view React source is missing: {implementation["source"]}')
        routes[view_id] = {'role': view['role'], 'locale': locale, 'source': source}
    if not routes:
        raise ValueError('Panel view graph has no screen routes')
    homes = [view_id for view_id, route in routes.items() if route['role'] == 'registered-home']
    if len(homes) != 1:
        raise ValueError('Panel view graph must define exactly one registered-home route')

    signals = {}
    for folder, ext in (('figma-bridge', '.html'), ('tools', '.py')):
        directory = root / folder
        try:
            with os.scandir(directory) as listing:
                names = sorted(entry.name for entry in listing if entry.name.endswith(ext) and entry.is_file())
        except OSError:
            continue
        for name in names:
            try:
                with open(directory / name, 'rb') as stream:
                    raw = stream.read()
            except OSError:
                continue
            # Every match contains one of these two literals; most sources have neither.
            if b'data-flow-view=' not in raw and b'render_app(' not in raw:
                continue
            source = raw.decode('utf-8')
            for match in _VIEW_SIGNAL.finditer(source):
                view_id = match.group(1) or match.group(2)
                signals.setdefault(view_id, f'{folder}/{name}')
    missing = sorted(set(signals) - set(routes))
    if missing:
        raise ValueError(f'Panel entrypoint references unregistered view {missing[0]} in {signals[missing[0]]}')
    return routes


VIEW_REGISTRY = load_view_registry()
VIEWS = frozenset(VIEW_REGISTRY)


def registered_home_view(view_registry=None):
    """Return the single route designated as the registered plugin home."""
    registry = VIEW_REGISTRY if view_registry is None else view_registry
    homes = [view_id for view_id, route in registry.items() if route['role'] == 'registered-home']
    if len(homes) != 1:
        raise ValueError('Panel view graph must define exactly one registered-home route')
    return homes[0]


PanelLocales = namedtuple('PanelLocales', ('codes', 'catalogs'))


def _load_locales_entry():
    """Validate a single render's catalogues, preserving the first entry's language order."""
    global _LOCALES_CACHE
    files = sorted((BRIDGE / 'locales').glob('*.json'))
    if not files:
        raise ValueError('Locale catalogues required')
    raw_entries = tuple((source.name, source.read_text(encoding='utf-8')) for source in files)
    cache_key = (os.fspath(BRIDGE), raw_entries)
    cached = _LOCALES_CACHE
    if cached is not None and cached[0] == cache_key:
        return cached
    catalogs = {}
    found = None
    expected = None
    for filename, text in raw_entries:
        catalog = json.loads(text)
        if not isinstance(catalog, dict) or not catalog:
            raise ValueError(f'Empty locale catalogue: {filename}')
        catalogs[filename[:-5]] = catalog
        for key, values in catalog.items():
            if not isinstance(values, dict) or not values:
                raise ValueError(f'Incomplete panel translation: {key}')
            for code, value in values.items():
                if not isinstance(code, str) or not code.strip() or not isinstance(value, str) or not value.strip():
                    raise ValueError(f'Incomplete panel translation: {key}')
            if found is None:
                found = tuple(values)
                expected = values.keys()
            elif values.keys() != expected:
                raise ValueError(f'Locale catalogues disagree: {key}')
    entry = (cache_key, PanelLocales(found, catalogs), {})
    _LOCALES_CACHE = entry
    return entry


def load_locales():
    """Validate a single render's catalogues, preserving the first entry's language order."""
    return _load_locales_entry()[1]


def supported_locales():
    return load_locales().codes


def panel_messages(view):
    return _panel_messages(view, load_locales().catalogs)


def _panel_messages(view, catalogs):
    messages = {}
    max_nodes_limit = None
    workspace_prefixes = ('workspace.nav.',)
    if view == 'graph':
        workspace_prefixes += ('workspace.journalPhase.', 'workspace.op.', 'workspace.assetKind.',
                               'workspace.assetStatus.', 'workspace.dependencyState.')
    if view == 'relay':
        workspace_prefixes += ('workspace.profile.plan.', 'workspace.profile.seat.')
    for group in dict.fromkeys(('common', 'workspace', view)):
        if group not in catalogs:
            raise FileNotFoundError(BRIDGE / 'locales' / (group + '.json'))
        for key, values in catalogs[group].items():
            if group == 'workspace' and group != view and not (key.startswith(workspace_prefixes) or key == 'workspace.language'):
                continue
            if not any('{' in text for text in values.values()):
                messages[key] = values
                continue
            params = [set(_PARAM_RE.findall(v)) for v in values.values()]
            if any(p != params[0] for p in params):
                raise ValueError(f'Inconsistent translation parameters: {key}')
            if 'maxNodes' in params[0]:
                if max_nodes_limit is None:
                    max_nodes_limit = str(read_limits(BRIDGE.parent)['maxNodes'])
                values = {lang: text.replace('{maxNodes}', max_nodes_limit) for lang, text in values.items()}
            messages[key] = values
    return messages


def _inline_panel_messages(view):
    _cache_key, locales, derived = _load_locales_entry()
    max_nodes = read_limits(BRIDGE.parent)['maxNodes']
    derived_key = (view, max_nodes)
    encoded = derived.get(derived_key)
    if encoded is None:
        messages = _panel_messages(view, locales.catalogs)
        encoded = json.dumps(messages, ensure_ascii=True, allow_nan=False, separators=(',', ':')).replace('<', r'\u003c')
        derived[derived_key] = encoded
    return encoded


def _read_cached_text(path, current_cache):
    safe_cutoff = time.time_ns() - 2_000_000_000
    try:
        st = os.stat(path)
    except OSError:
        st = None
    if st is not None:
        sig = (os.fspath(path), st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)
        cacheable = st.st_mtime_ns < safe_cutoff and st.st_ctime_ns < safe_cutoff
        if cacheable and current_cache is not None and current_cache[0] == sig:
            return current_cache[1], current_cache
    else:
        sig = None
        cacheable = False
    text = path.read_text(encoding='utf-8')
    if cacheable:
        return text, (sig, text)
    return text, current_cache


def display_name():
    """Codex interface name. plugin.json is the manifest the runtime already reads for version."""
    global _DISPLAY_NAME_CACHE
    manifest_path = BRIDGE.parent / 'plugin.json'
    safe_cutoff = time.time_ns() - 2_000_000_000
    try:
        st = os.stat(manifest_path)
    except OSError:
        st = None
    if st is not None:
        sig = (os.fspath(manifest_path), st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)
        cacheable = st.st_mtime_ns < safe_cutoff and st.st_ctime_ns < safe_cutoff
        cached = _DISPLAY_NAME_CACHE
        if cacheable and cached is not None and cached[0] == sig:
            return cached[1]
    else:
        sig = None
        cacheable = False
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    name = manifest['extensions']['com.openai']['interface']['displayName']
    if not isinstance(name, str) or not name.strip():
        raise ValueError('plugin.json interface.displayName required')
    if cacheable:
        _DISPLAY_NAME_CACHE = (sig, name)
    return name


def standalone_view_css(view, bridge):
    data = json.loads((bridge / 'standalone-views.json').read_bytes())
    if data['schema'] != 'figma-flow-standalone-style-v1':
        raise ValueError('Unsupported standalone view style contract')
    style = data['views'][view]
    tokens = {t['id']:t for t in json.loads((bridge.parent / 'library/panel-design/tokens.json').read_bytes())['tokens']}
    def value(match):
        kind, name = match.groups()
        if kind == 'local':
            return style['values'][name]
        token = tokens[name]
        if kind == 'media':
            if token['kind'] != 'breakpoint' or token['light'] != token['dark']:
                raise ValueError('Standalone view requires one theme-independent breakpoint')
            return token['light']
        return 'var(--' + name + ')'
    return _STANDALONE_TOKEN_RE.sub(value,''.join(style['css']))


def render_panel(html):
    marker = '/* FIGMA_FLOW_PANEL_CSS */'
    if html.count(marker) != 1:
        raise ValueError('Figma panel requires exactly one shared stylesheet marker')
    html = html.replace(marker, read_panel_artifact(BRIDGE.parent, 'shellStyle'))
    view = _VIEW_ATTR_RE.search(html)
    if not view:
        return html
    if view[1] not in VIEWS:
        raise ValueError('Unknown Figma panel view')
    if '/* FLOW_STANDALONE_VIEW */' in html:
        html = html.replace('/* FLOW_STANDALONE_VIEW */', standalone_view_css(view[1], BRIDGE))
    if view[1] == 'chat':
        limits = json.loads((BRIDGE / 'chat-input.json').read_bytes())
        html = (html.replace('__FLOW_REQUEST_ROWS__',str(limits['message']['rows']))
                    .replace('__FLOW_REQUEST_MAX__',str(limits['message']['maxCharacters']))
                    .replace('__FLOW_PREVIEW_ROWS__',str(limits['preview']['legacyRows'])))
    from panel_components import render_components
    locales = load_locales()
    html = render_components(html, view[1], locales=locales)
    messages = json.dumps(_panel_messages(view[1], locales.catalogs), ensure_ascii=True, separators=(',', ':')).replace('<', r'\u003c')
    runtime = (BRIDGE / 'panel_i18n.js').read_text(encoding='utf-8').replace('__FLOW_MESSAGES__', messages)
    runtime += '\n' + (BRIDGE / 'panel_components.js').read_text(encoding='utf-8')
    if '<script>' not in html:
        raise ValueError('Figma panel has no script entry')
    return html.replace('<script>', '<script>\n' + runtime + '\n', 1)


def _pet_assets(directory, catalog_bytes):
    catalog = json.loads(catalog_bytes)
    if catalog.get('version') != 1:
        raise ValueError('Unknown pet catalog format')
    safe_cutoff = time.time_ns() - 2_000_000_000
    files = catalog['files']
    def image(name):
        if not _PET_ASSET_NAME_RE.fullmatch(name):
            raise ValueError('Invalid pet asset name')
        path = directory / name
        try:
            st = os.lstat(path)
        except OSError as error:
            raise ValueError('Missing pet asset') from error
        if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
            raise ValueError('Missing pet asset')
        expected = files[name]
        cacheable = st.st_mtime_ns < safe_cutoff and st.st_ctime_ns < safe_cutoff
        cache_key = (os.fspath(path), st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns, expected)
        if cacheable:
            cached = _PET_IMAGE_CACHE.get(cache_key)
            if cached is not None:
                return cached
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != expected:
            raise ValueError(f'Pet asset does not match catalog: {name}')
        encoded = 'data:image/png;base64,' + base64.b64encode(raw).decode('ascii')
        if cacheable:
            _PET_IMAGE_CACHE[cache_key] = encoded
        return encoded
    def row(names):
        return [{'id': name, 'sheets': [image(f'{name}-{kind}.png')
                 for kind in ('01-face', '02-run', '03-act')]} for name in names]
    return {'limits': catalog['limits'], 'first': row(catalog['first']), 'second': row(catalog['second']),
            'backgrounds': {k: image(k + '.png') for k in catalog['backgrounds']},
            'art': {k: image(k + '.png') for k in ('pets','settings','yarn','x','spark','heart')}}


def registered_home_model():
    directory = ROOT / 'library' / 'panel-design' / 'pets'
    return {'petRoom': _pet_assets(directory, (directory / 'catalog.json').read_bytes())}


def _clone_json_containers(value):
    if isinstance(value, dict):
        return {k: _clone_json_containers(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_clone_json_containers(item) for item in value]
    return value


def _escaped_panel_script(root):
    global _ESCAPED_SCRIPT_CACHE
    raw = read_panel_artifact(root, 'script')
    cached = _ESCAPED_SCRIPT_CACHE
    if cached is not None and cached[0] is raw:
        return cached[1]
    escaped = _SCRIPT_CLOSE_RE.sub(lambda _match: r'<\/script', raw)
    _ESCAPED_SCRIPT_CACHE = (raw, escaped)
    return escaped


def render_app(view, model=None, *, chat_context=False, shared=False, view_registry=None):
    """Render the interactive workspace with a locally bundled React application."""
    global _PANEL_I18N_CACHE, _INLINE_MODEL_CACHE
    registry = VIEW_REGISTRY if view_registry is None else view_registry
    if view not in registry or (chat_context and view != 'chat'):
        raise ValueError('Unknown Figma app view')
    def inline_data(value):
        return json.dumps(value, ensure_ascii=True, allow_nan=False, separators=(',', ':')).replace('<', r'\u003c')
    i18n_js, _PANEL_I18N_CACHE = _read_cached_text(BRIDGE / 'panel_i18n.js', _PANEL_I18N_CACHE)
    runtime = i18n_js.replace('__FLOW_MESSAGES__', _inline_panel_messages(registry[view]['locale']))
    if shared:
        script = '/* FLOW_SHARED_REACT_APPLICATION */'
        css = '/* FLOW_SHARED_PANEL_STYLES */'
    else:
        script = _escaped_panel_script(BRIDGE.parent)
        css = read_panel_artifact(BRIDGE.parent, 'bundleStyle')
    if chat_context:
        data = '/* WORKSPACE_CHAT_CONTEXT */'
    elif not model:
        data = '{}'
    else:
        cached_model = _INLINE_MODEL_CACHE
        if cached_model is not None and model == cached_model[0]:
            data = cached_model[1]
        else:
            data = inline_data(model)
            if isinstance(model, dict) and 'petRoom' in model:
                _INLINE_MODEL_CACHE = (_clone_json_containers(model), data)
    return (f'<!doctype html><html lang="ko" data-flow-view="{view}"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1"><title>' + escape(display_name()) + '</title>'
            + f'<style>{css}</style></head><body class="panel react-panel"><div id="flow-root"></div>'
            + f'<script type="application/json" id="flow-model">{data}</script><script>{runtime}\n{script}</script></body></html>')
