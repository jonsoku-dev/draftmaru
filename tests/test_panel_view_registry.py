import copy
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import plugin_panel

VIEW_GRAPH = ROOT / 'library/panel-design/views.json'


def isolated_registry(graph):
    temporary = tempfile.TemporaryDirectory()
    root = Path(temporary.name)
    graph_path = root / 'library/panel-design/views.json'
    graph_path.parent.mkdir(parents=True)
    graph_path.write_text(json.dumps(graph), encoding='utf-8')
    for node in graph['nodes']:
        if node.get('type') != 'code' or not node.get('source'):
            continue
        source = (graph_path.parent / node['source']).resolve()
        parts = Path(node['source']).parts
        source_index = parts.index('panel-ui')
        original = ROOT.joinpath(*parts[source_index:])
        if original.is_file():
            source.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(original, source)
    for folder in ('figma-bridge', 'tools'):
        target = root / folder
        target.mkdir(parents=True, exist_ok=True)
    for source in (ROOT / 'figma-bridge').glob('*.html'):
        shutil.copyfile(source, root / 'figma-bridge' / source.name)
    for name in ('figma_workspace.py', 'figma_draft.py', 'relay_alignment.py'):
        shutil.copyfile(ROOT / 'tools' / name, root / 'tools' / name)
    return temporary, root, graph_path


class PanelViewRegistryTests(unittest.TestCase):
    def test_registry_owns_routes_roles_and_registered_home(self):
        registry = plugin_panel.VIEW_REGISTRY
        self.assertEqual(set(registry), {'relay', 'workspace', 'import', 'review', 'graph', 'chat'})
        self.assertEqual(plugin_panel.registered_home_view(), 'relay')
        self.assertEqual({key for key, value in registry.items() if value['role'] == 'task'},
                         {'import', 'review', 'graph'})
        self.assertEqual({key for key, value in registry.items() if value['role'] == 'standalone'},
                         {'workspace', 'chat'})

    def test_added_view_reaches_python_renderer(self):
        graph = json.loads(VIEW_GRAPH.read_text(encoding='utf-8'))
        graph['nodes'].extend([
            {'id': 'preview', 'type': 'screen', 'title': 'Preview task surface', 'status': 'observed',
             'role': 'task', 'lifecycle': 'active', 'locale': 'relay'},
            {'id': 'react-preview', 'type': 'code', 'title': 'Preview React view', 'status': 'observed',
             'source': '../../panel-ui/src/RelayViewer.jsx'},
        ])
        graph['edges'].append({'from': 'preview', 'type': 'implemented by', 'to': 'react-preview'})
        temporary, root, graph_path = isolated_registry(graph)
        try:
            registry = plugin_panel.load_view_registry(root=root, graph_path=graph_path)
            self.assertEqual(registry['preview']['role'], 'task')
            rendered = plugin_panel.render_app('preview', view_registry=registry)
            self.assertIn('data-flow-view="preview"', rendered)
        finally:
            temporary.cleanup()

    def test_removed_view_with_existing_entrypoint_is_reported(self):
        graph = json.loads(VIEW_GRAPH.read_text(encoding='utf-8'))
        graph['nodes'] = [node for node in graph['nodes'] if node['id'] not in {'relay', 'react-relay'}]
        next(node for node in graph['nodes'] if node.get('role') == 'task').update(
            role='registered-home', lifecycle='active')
        graph['edges'] = [edge for edge in graph['edges'] if edge['from'] != 'relay' and edge['to'] != 'react-relay']
        temporary, root, graph_path = isolated_registry(graph)
        try:
            with self.assertRaisesRegex(ValueError, "unregistered view relay"):
                plugin_panel.load_view_registry(root=root, graph_path=graph_path)
        finally:
            temporary.cleanup()

    def test_duplicate_registered_home_and_missing_component_are_rejected(self):
        graph = json.loads(VIEW_GRAPH.read_text(encoding='utf-8'))
        workspace = next(node for node in graph['nodes'] if node['id'] == 'workspace')
        workspace.update(role='registered-home', lifecycle='active')
        temporary, root, graph_path = isolated_registry(graph)
        try:
            with self.assertRaisesRegex(ValueError, 'exactly one registered-home'):
                plugin_panel.load_view_registry(root=root, graph_path=graph_path)
        finally:
            temporary.cleanup()

        graph = json.loads(VIEW_GRAPH.read_text(encoding='utf-8'))
        implementation = next(node for node in graph['nodes'] if node['id'] == 'react-relay')
        implementation['source'] = '../../panel-ui/src/Missing.jsx'
        temporary, root, graph_path = isolated_registry(graph)
        try:
            with self.assertRaisesRegex(ValueError, 'React source is missing'):
                plugin_panel.load_view_registry(root=root, graph_path=graph_path)
        finally:
            temporary.cleanup()

    def test_each_invalid_graph_names_the_view_that_is_wrong(self):
        original = json.loads(VIEW_GRAPH.read_text(encoding='utf-8'))
        temporary, root, graph_path = isolated_registry(original)
        self.addCleanup(temporary.cleanup)

        def node(graph, name):
            return next(row for row in graph['nodes'] if row['id'] == name)

        def outside(graph):
            node(graph, 'react-relay')['source'] = '../../tools/plugin_panel.py'

        for change, message in [
            (lambda graph: graph.update(version=2), 'Unsupported panel view graph'),
            (lambda graph: graph.update(nodes={}), 'requires nodes and edges arrays'),
            (lambda graph: graph['nodes'].append(node(graph, 'relay')), 'invalid or duplicate node ID'),
            (lambda graph: graph['nodes'].append('relay'), 'invalid or duplicate node ID'),
            (lambda graph: node(graph, 'relay').update(role='task', lifecycle='legacy'), 'Invalid panel view ID or role: relay'),
            (lambda graph: node(graph, 'relay').update(locale=''), 'locale required: relay'),
            (lambda graph: graph['edges'].append({'from': 'relay', 'type': 'implemented by', 'to': 'react-relay'}),
             'exactly one React implementation edge: relay'),
            (lambda graph: node(graph, 'react-relay').update(source=7), 'implementation is missing: relay'),
            (outside, 'must stay under panel-ui/src: relay'),
            (lambda graph: graph.update(nodes=[], edges=[]), 'no screen routes'),
        ]:
            graph = copy.deepcopy(original)
            change(graph)
            graph_path.write_text(json.dumps(graph), encoding='utf-8')
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                plugin_panel.load_view_registry(root=root)
        graph_path.write_text('{', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'Panel view graph unavailable'):
            plugin_panel.load_view_registry(root=root)

        graph_path.write_text(json.dumps(original), encoding='utf-8')
        shutil.rmtree(root / 'figma-bridge')
        self.assertEqual(set(plugin_panel.load_view_registry(root=root)), set(plugin_panel.VIEW_REGISTRY),
                         'an installation without the HTML folder still has its routes')

    def test_node_bundler_view_registry_suite(self):
        result = subprocess.run(
            ['node', '--test', str(ROOT / 'tests/test_panel_view_registry.mjs')],
            cwd=ROOT, capture_output=True, text=True, timeout=60,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == '__main__':
    unittest.main()
