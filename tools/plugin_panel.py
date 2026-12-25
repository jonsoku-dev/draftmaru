"""Build an offline Figma panel with only its own messages."""
from collections import namedtuple
import base64
import hashlib
from html import escape
from panel_artifacts import display_name, read_panel_artifact
from relay_limits import read_limits
import json
import re
from pathlib import Path

BRIDGE = Path(__file__).resolve().parents[1] / 'figma-bridge'
ROOT = BRIDGE.parent
_VIEW_SIGNAL = re.compile(r'render_app\(["\']([a-z][a-z0-9-]*)["\']')
_VIEW_ID_RE = re.compile(r'[a-z][a-z0-9-]*')
_PARAM_RE = re.compile(r'\{(\w+)\}')
_STANDALONE_TOKEN_RE = re.compile(r'\{\{(local|token|media):([a-zA-Z0-9_-]+)\}\}')
_VIEW_ATTR_RE = re.compile(r'<html\b[^>]*\bdata-flow-view=["\']([^"\']+)["\']', re.I)
_PET_ASSET_NAME_RE = re.compile(r'[a-z0-9-]+[.]png')
_SCRIPT_CLOSE_RE = re.compile(r'</script', re.I)
_DASH_RUN_RE = re.compile(r'-(?=-)')


def load_view_registry(*, root=ROOT, graph_path=None):
    """Load and validate the route-to-React-source graph used by the panel."""
    root = Path(root).resolve()
    graph_path = Path(graph_path) if graph_path is not None else root / 'library/panel-design/views.json'
    graph_path = graph_path.resolve()
    try:
        graph = json.loads(graph_path.read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f'Panel view graph unavailable: {error}') from error
    if not isinstance(graph, dict) or graph.get('schema') != 'draftmaru-panel-view-graph-v1' or graph.get('version') != 1:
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
        if (not _VIEW_ID_RE.fullmatch(view_id) or view.get('role') not in ('registered-home', 'task') or
                view.get('lifecycle') != 'active'):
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
    for path in sorted((root / 'tools').glob('*.py')):
        raw = path.read_bytes()
        if b'render_app(' in raw:
            for match in _VIEW_SIGNAL.finditer(raw.decode('utf-8')):
                signals.setdefault(match.group(1), f'tools/{path.name}')
    missing = sorted(set(signals) - set(routes))
    if missing:
        raise ValueError(f'Panel entrypoint references unregistered view {missing[0]} in {signals[missing[0]]}')
    return routes


VIEW_REGISTRY = load_view_registry()


def registered_home_view(view_registry=None):
    """Return the single route designated as the registered plugin home."""
    registry = VIEW_REGISTRY if view_registry is None else view_registry
    homes = [view_id for view_id, route in registry.items() if route['role'] == 'registered-home']
    if len(homes) != 1:
        raise ValueError('Panel view graph must define exactly one registered-home route')
    return homes[0]


PanelLocales = namedtuple('PanelLocales', ('codes', 'catalogs'))


def load_locales():
    """Validate a single render's catalogues, preserving the first entry's language order."""
    files = sorted((BRIDGE / 'locales').glob('*.json'))
    if not files:
        raise ValueError('Locale catalogues required')
    catalogs = {}
    found = None
    expected = None
    for source in files:
        catalog = json.loads(source.read_text(encoding='utf-8'))
        if not isinstance(catalog, dict) or not catalog:
            raise ValueError(f'Empty locale catalogue: {source.name}')
        catalogs[source.stem] = catalog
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
    return PanelLocales(found, catalogs)


def supported_locales():
    return load_locales().codes


def panel_messages(view):
    return _panel_messages(view, load_locales().catalogs)


def _panel_messages(view, catalogs):
    messages = {}
    max_nodes_limit = None
    workspace_prefixes = ('workspace.language',)
    if view == 'graph':
        workspace_prefixes += ('workspace.journalPhase.', 'workspace.op.', 'workspace.assetKind.',
                               'workspace.assetStatus.', 'workspace.dependencyState.')
    if view == 'relay':
        workspace_prefixes += ('workspace.profile.plan.', 'workspace.profile.seat.')
    for group in dict.fromkeys(('workspace', view)):
        if group not in catalogs:
            raise FileNotFoundError(BRIDGE / 'locales' / (group + '.json'))
        for key, values in catalogs[group].items():
            if group == 'workspace' and not key.startswith(workspace_prefixes):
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


def standalone_view_css(view, bridge):
    data = json.loads((bridge / 'standalone-views.json').read_bytes())
    if data['schema'] != 'draftmaru-standalone-style-v1':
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
    marker = '/* DRAFTMARU_PANEL_CSS */'
    if html.count(marker) != 1:
        raise ValueError('Figma panel requires exactly one shared stylesheet marker')
    html = html.replace(marker, read_panel_artifact(BRIDGE.parent, 'shellStyle'))
    view = _VIEW_ATTR_RE.search(html)
    if not view:
        return html
    from panel_components import render_components
    locales = load_locales()
    html = render_components(html, view[1], locales=locales)
    if '/* FLOW_STANDALONE_VIEW */' in html:
        html = html.replace('/* FLOW_STANDALONE_VIEW */', standalone_view_css(view[1], BRIDGE))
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
    files = catalog['files']
    def image(name):
        if not _PET_ASSET_NAME_RE.fullmatch(name):
            raise ValueError('Invalid pet asset name')
        path = directory / name
        if path.is_symlink() or not path.is_file():
            raise ValueError('Missing pet asset')
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != files[name]:
            raise ValueError(f'Pet asset does not match catalog: {name}')
        return 'data:image/png;base64,' + base64.b64encode(raw).decode('ascii')
    def row(names):
        return [{'id': name, 'sheets': [image(f'{name}-{kind}.png')
                 for kind in ('01-face', '02-run', '03-act')]} for name in names]
    return {'limits': catalog['limits'], 'first': row(catalog['first']), 'second': row(catalog['second']),
            'backgrounds': {k: image(k + '.png') for k in catalog['backgrounds']},
            'art': {k: image(k + '.png') for k in ('pets','settings','yarn','x','spark','heart')}}


def registered_home_model():
    directory = ROOT / 'library' / 'panel-design' / 'pets'
    return {'petRoom': _pet_assets(directory, (directory / 'catalog.json').read_bytes())}


def project_license():
    return (BRIDGE.parent / 'LICENSE').read_text(encoding='utf-8').strip()


def comment_text(text):
    """Text for an HTML comment. A space splits each run of hyphens, because only a run can close or open a comment."""
    return _DASH_RUN_RE.sub('- ', text)


def _license_comment():
    """The page is often copied without the plugin, so it carries the notices of all code in it."""
    return '<!--\n' + comment_text('\n\n'.join((
        display_name(), project_license(), 'Third-party code in this page',
        read_panel_artifact(BRIDGE.parent, 'licenses').strip()))) + '\n-->'


def script_notice():
    """One line for generated code, which contains only this project's own source."""
    title, *lines = project_license().splitlines()
    holders = [line.strip() for line in lines if line.startswith('Copyright')]
    return f"/*! {'. '.join((display_name(), title, *holders))}. The full license text is in ui.html in this folder. */\n"


def render_app(view, model=None, *, view_registry=None):
    """Render one view of the locally bundled React application."""
    registry = VIEW_REGISTRY if view_registry is None else view_registry
    if view not in registry:
        raise ValueError('Unknown Figma app view')
    def inline_data(value):
        return json.dumps(value, ensure_ascii=True, allow_nan=False, separators=(',', ':')).replace('<', r'\u003c')
    runtime = (BRIDGE / 'panel_i18n.js').read_text(encoding='utf-8').replace('__FLOW_MESSAGES__', inline_data(panel_messages(registry[view]['locale'])))
    script = _SCRIPT_CLOSE_RE.sub(lambda _match: r'<\/script', read_panel_artifact(BRIDGE.parent, 'script'))
    css = read_panel_artifact(BRIDGE.parent, 'bundleStyle')
    data = inline_data(model or {})
    return (f'<!doctype html><html lang="ko" data-flow-view="{view}"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1"><title>' + escape(display_name()) + '</title>'
            + _license_comment() + f'<style>{css}</style></head><body class="panel react-panel"><div id="flow-root"></div>'
            + f'<script type="application/json" id="flow-model">{data}</script><script>{runtime}\n{script}</script></body></html>')
