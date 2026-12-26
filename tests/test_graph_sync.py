import contextlib
import copy
import hashlib
import io
from itertools import product
import json
import re
import shutil
import subprocess
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from graph_design_system import load_graph, update_graph_values, emit_web_module, resolve_design_system, _atomic_write
from graph_sync import bind_adopted_plan, build_adoption_plan, build_plan, native_property, normalize, receipt, export_bundle, import_values, merge_roots, verify_readback, main, verify_web_proof, recover_projection, discovery_bundle, graph_panel


def fixture():
    graph = {'design_system': {'version': 1, 'tokens': {
        'b/size/button': {'type': 'FLOAT', 'value': 18},
        'b/type/button': {'type': 'FLOAT', 'alias': 'b/size/button'},
        'b/space/padding-16': {'type': 'FLOAT', 'value': 18}},
        'components': {'button': {'properties': {'fontSize': 'b/type/button',
            'paddingLeft': 'b/space/padding-16', 'paddingRight': 'b/space/padding-16'},
            'native': {'mainKeys': ['main'], 'instanceKeys': ['instance']},
            'web': {'selector': '#invite-submit'}}}}}
    variables = [
        {'id': 'root', 'name': 'b/size/button', 'resolvedType': 'FLOAT', 'valuesByMode': {'mode': 18}, 'variableCollectionId': 'collection'},
        {'id': 'alias', 'name': 'b/type/button', 'resolvedType': 'FLOAT', 'valuesByMode': {'mode': {'type': 'VARIABLE_ALIAS', 'id': 'root'}}, 'variableCollectionId': 'collection'},
        {'id': 'padding', 'name': 'b/space/padding-16', 'resolvedType': 'FLOAT', 'valuesByMode': {'mode': 18}, 'variableCollectionId': 'collection'}]
    nodes = []
    for key, kind in [('main', 'COMPONENT'), ('instance', 'INSTANCE')]:
        nodes.append({'id': key, 'semanticKey': key, 'type': kind, 'parentId': 'page', 'mainComponentId': 'main',
            'paddingLeft': 18, 'paddingRight': 18, 'boundVariables': {
                'paddingLeft': {'type': 'VARIABLE_ALIAS', 'id': 'padding'},
                'paddingRight': {'type': 'VARIABLE_ALIAS', 'id': 'padding'}}})
        nodes.append({'id': key + '.text', 'type': 'TEXT', 'parentId': key, 'fontSize': 18,
            'boundVariables': {'fontSize': [{'type': 'VARIABLE_ALIAS', 'id': 'alias'}]}})
    native = {'fileKey': 'file', 'pageId': 'page', 'collections': [{'id': 'collection', 'modes': [{'modeId': 'mode'}], 'defaultModeId': 'mode'}],
              'variables': variables, 'nodes': nodes}
    return graph, native


class GraphSyncTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.graph, self.native = fixture()
        self.path = self.directory / 'graph.json'
        self.path.write_text(json.dumps(self.graph))
        self.plan = build_plan(load_graph(self.path), self.native)
        self.focused = normalize(self.native, self.plan)
        self.focused['schema'] = 'draftmaru-graph-token-readback-v1'
        self.focused['baseline'] = {'page_id': 'page', 'collection_id': 'collection', 'graph_sha256': self.plan['graph_sha256']}
        self.pairing = receipt(load_graph(self.path), self.plan, self.focused)
        self.web = self.directory / 'tokens.mjs'

    def changed(self, token, value):
        data = copy.deepcopy(self.focused)
        for item in data['tokens']:
            if item['key'] == token or item['key'] == 'b/type/button' and token == 'b/size/button':
                item['resolved'] = value
        for component in data['components']:
            for consumer in component['consumers']:
                if token == 'b/size/button' and consumer['field'] == 'fontSize' or token == 'b/space/padding-16' and consumer['field'].startswith('padding'):
                    consumer['value'] = value
        return data

    def web_proof(self):
        resolved = resolve_design_system(load_graph(self.path))
        return {'schema': 'draftmaru-graph-web-readback-v1', 'graph_sha256': resolved['graphSha256'],
                'observed_at': '2026-11-10T00:00:00Z', 'url': 'http://localhost:3000/',
                'components': [{'id': 'button', 'selector': '#invite-submit',
                    'graph_sha256': resolved['graphSha256'], 'properties': resolved['components']['button']}]}

    def test_web_proof_rejects_bad_units_stale_missing_and_selector_mismatch(self):
        proof = self.web_proof()
        self.assertTrue(verify_web_proof(load_graph(self.path), proof))
        mutations = [lambda d: d['components'][0]['properties'].update(fontSize='18px'),
                     lambda d: d.update(graph_sha256='0' * 64), lambda d: d.update(components=[]),
                     lambda d: d['components'][0].update(selector='#elsewhere')]
        for mutation in mutations:
            bad = copy.deepcopy(proof)
            mutation(bad)
            with self.assertRaises(ValueError):
                verify_web_proof(load_graph(self.path), bad)
        with self.assertRaises(ValueError):
            verify_web_proof(load_graph(self.path), {})

    def test_web_write_failure_is_recoverable_twice_without_graph_rollback(self):
        def fail_web(path, raw):
            if Path(path) == self.web:
                raise OSError('injected web failure')
            return _atomic_write(path, raw)
        output = self.directory / 'failed'
        with patch('graph_design_system._atomic_write', side_effect=fail_web), self.assertRaisesRegex(RuntimeError, 'recover'):
            import_values(self.path, self.pairing, self.changed('b/size/button', 24), self.web, output, True)
        self.assertEqual(load_graph(self.path)['design_system']['tokens']['b/size/button']['value'], 24)
        self.assertEqual(json.loads((output / 'recovery.json').read_text())['state'], 'prepared')
        for _ in range(2):
            self.assertTrue(recover_projection(output / 'recovery.json')['recovered'])
            self.assertIn('24px', self.web.read_text())
        update_graph_values(self.path, {'b/size/button': 30}, load_graph(self.path).source_sha256)
        with self.assertRaisesRegex(ValueError, 'drifted'):
            recover_projection(output / 'recovery.json')

    def test_rejected_noop_import_cannot_recover_over_a_web_edit(self):
        emit_web_module(self.path, self.web)
        before = self.path.read_bytes()
        expected_web = hashlib.sha256(self.web.read_bytes()).hexdigest()
        replacement = b'// newer web bytes\n'

        def drift_after_preview(*args, **kwargs):
            self.web.write_bytes(replacement)
            return update_graph_values(*args, **kwargs)

        output = self.directory / 'mid-import-drift'
        with patch('graph_sync.update_graph_values', side_effect=drift_after_preview):
            with self.assertRaisesRegex(ValueError, 'stale web projection'):
                import_values(self.path, self.pairing, self.focused, self.web, output, True,
                              expected_web_sha256=expected_web)
        journal = output / 'recovery.json'
        journal_before = journal.read_bytes()
        with self.assertRaisesRegex(ValueError, 'stale web projection'):
            recover_projection(journal)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.web.read_bytes(), replacement)
        self.assertEqual(journal.read_bytes(), journal_before)

        output = self.directory / 'preexisting-web-drift'
        with self.assertRaisesRegex(ValueError, 'stale web projection'):
            import_values(self.path, self.pairing, self.focused, self.web, output, True,
                          expected_web_sha256=expected_web)
        self.assertFalse((output / 'recovery.json').exists())
        self.assertEqual(self.web.read_bytes(), replacement)

    def test_export_actual_identities_plugin_and_exact_web(self):
        result = export_bundle(self.path, self.directory / 'export', self.web, baseline=self.native, plugin_id='12345')
        plan = json.loads((self.directory / 'export/native-plan.json').read_text())
        self.assertEqual(plan['tokens'][1]['alias_chain'], ['alias', 'root'])
        self.assertEqual(plan['components'][0]['instance_keys'], ['instance'])
        manifest = json.loads((self.directory / 'export/manifest.json').read_text())
        self.assertEqual(manifest['id'], '12345')
        self.assertEqual(manifest['ui'], 'ui.html')
        self.assertTrue(manifest['enablePrivatePluginApi'])
        html = (self.directory / 'export' / manifest['ui']).read_text()
        config = json.loads(re.search(r'<script id="graph-panel-config" type="application/json">(.*?)</script>', html, re.S).group(1))
        self.assertEqual(config['mode'], 'sync')
        self.assertGreaterEqual(len(config['session']), 32)
        self.assertIn('const GRAPH_PANEL_SESSION = ' + json.dumps(config['session']), (self.directory / 'export/code.js').read_text())
        self.assertEqual(config['stats'], {'tokens': 3, 'components': 1, 'mains': 1, 'instances': 1, 'updates': 0, 'creates': 0, 'bindings': 0})
        self.assertEqual(config['main_ids'], ['main'])
        self.assertNotIn('DRAFTMARU_PANEL_CSS', html)
        self.assertNotIn('__GRAPH_PANEL_CONFIG__', html)
        self.assertEqual(result['graph_sha256'], load_graph(self.path).source_sha256)
        self.assertIn('18px', self.web.read_text())

    def test_native_18_to_24_import_keeps_alias_and_generates_web(self):
        report = import_values(self.path, self.pairing, self.changed('b/size/button', 24), self.web, self.directory / 'import', True)
        graph = load_graph(self.path)
        self.assertEqual(graph['design_system']['tokens']['b/size/button']['value'], 24)
        self.assertEqual(graph['design_system']['tokens']['b/type/button'], {'type': 'FLOAT', 'alias': 'b/size/button'})
        self.assertIn('24px', self.web.read_text())
        self.assertTrue(report['applied'])
        self.assertFalse(report['pairing_advanced'])
        self.assertEqual(report['graph_sha256_after'], graph.source_sha256)

    def discovery_edit(self):
        data = copy.deepcopy(self.native)
        data['schema'] = 'draftmaru-graph-native-discovery-v1'
        data['graphSSOT'] = copy.deepcopy(self.focused['baseline'])
        data['variables'][0]['valuesByMode']['mode'] = 24
        for node in data['nodes']:
            if node['type'] == 'TEXT':
                node['fontSize'] = 24
        return data

    def test_import_rejects_invalid_discovery_markers_without_any_writes(self):
        self.web.write_text('existing web module')
        before = {path.relative_to(self.directory): path.read_bytes()
                  for path in self.directory.rglob('*') if path.is_file()}
        for case in ('stale', 'missing', 'conflicting'):
            data = self.discovery_edit()
            if case == 'stale':
                data['graphSSOT']['graph_sha256'] = '0' * 64
            elif case == 'missing':
                del data['graphSSOT']
            else:
                data['baseline'] = {'graph_sha256': '0' * 64}
            with self.subTest(case=case), self.assertRaisesRegex(ValueError, 'native graph marker'):
                import_values(self.path, self.pairing, data, self.web, self.directory / case, True)
            self.assertEqual({path.relative_to(self.directory): path.read_bytes()
                              for path in self.directory.rglob('*') if path.is_file()}, before)
            self.assertFalse((self.directory / case).exists())

    def test_import_accepts_matching_discovery_marker(self):
        for shape in ('graphSSOT', 'baseline', 'both'):
            data = self.discovery_edit()
            if shape == 'baseline':
                data['baseline'] = data.pop('graphSSOT')
            elif shape == 'both':
                data['baseline'] = copy.deepcopy(data['graphSSOT'])
            with self.subTest(shape=shape):
                report = import_values(self.path, self.pairing, data, self.web, self.directory / shape, True)
                self.assertTrue(report['applied'])
        self.assertEqual(load_graph(self.path)['design_system']['tokens']['b/size/button']['value'], 24)
        self.assertIn('24px', self.web.read_text())

    def test_import_rejects_conflicting_focused_markers(self):
        data = self.changed('b/size/button', 24)
        data['graphSSOT'] = {'graph_sha256': '0' * 64}
        with self.assertRaisesRegex(ValueError, 'conflicting native graph markers'):
            import_values(self.path, self.pairing, data, self.web, self.directory / 'conflicting', True)

    def test_import_preserves_untyped_native_compatibility(self):
        data = self.discovery_edit()
        del data['schema'], data['graphSSOT']
        report = import_values(self.path, self.pairing, data, self.web, self.directory / 'legacy', True)
        self.assertTrue(report['applied'])
        self.assertEqual(load_graph(self.path)['design_system']['tokens']['b/size/button']['value'], 24)

    def test_reverse_import_can_export_actual_before_for_marker_reconciliation(self):
        actual = self.changed('b/size/button', 24)
        report = import_values(self.path, self.pairing, actual, self.web, self.directory / 'import', True)
        # The guide passes the report for a variable edit too, where no layer needs a repair.
        export_bundle(self.path, self.directory / 'repair', self.web, baseline=actual, pairing=self.pairing, import_report=report)
        repair = json.loads((self.directory / 'repair/native-plan.json').read_text())
        self.assertEqual((repair['tokens'][0]['before'], repair['tokens'][0]['value'], repair['repair_bindings']), (24, 24, []))
        export_bundle(self.path, self.directory / 'reconcile', self.web, baseline=actual, pairing=self.pairing)
        discovery_marker = copy.deepcopy(actual)
        discovery_marker['graphSSOT'] = discovery_marker.pop('baseline')
        export_bundle(self.path, self.directory / 'reconcile-discovery-marker', self.web, baseline=discovery_marker, pairing=self.pairing)
        discovery_marker['baseline'] = {'graph_sha256':'wrong'}
        with self.assertRaisesRegex(ValueError, 'conflicting native graph markers'):
            export_bundle(self.path, self.directory / 'reconcile-conflicting-markers', self.web, baseline=discovery_marker, pairing=self.pairing)

        plan = json.loads((self.directory / 'reconcile/native-plan.json').read_text())
        self.assertEqual(plan['previous_graph_sha256'], self.pairing['graph_sha256'])
        self.assertEqual(plan['graph_sha256'], load_graph(self.path).source_sha256)
        self.assertEqual(plan['tokens'][0]['before'], 24)
        self.assertEqual(plan['tokens'][0]['value'], 24)

    def test_three_way_disjoint_and_convergent_accept_divergent_reject(self):
        update_graph_values(self.path, {'b/space/padding-16': 30}, load_graph(self.path).source_sha256)
        observed, _ = verify_readback(self.plan, self.changed('b/size/button', 24))
        self.assertEqual(merge_roots(load_graph(self.path), self.pairing, observed), {'b/size/button': 24})
        update_graph_values(self.path, {'b/size/button': 24}, load_graph(self.path).source_sha256)
        self.assertEqual(merge_roots(load_graph(self.path), self.pairing, observed), {})
        update_graph_values(self.path, {'b/size/button': 30}, load_graph(self.path).source_sha256)
        with self.assertRaisesRegex(ValueError, 'divergent'):
            merge_roots(load_graph(self.path), self.pairing, observed)

    def test_three_way_merge_preserves_local_only_edits_across_value_combinations(self):
        root, alias = 'b/size/button', 'b/type/button'
        initial_graph = self.path.read_bytes()
        for base, local, native in product((18, 24, 30), repeat=3):
            with self.subTest(base=base, local=local, native=native):
                graph = load_graph(self.path)
                graph['design_system']['tokens'][root]['value'] = local
                pairing = copy.deepcopy(self.pairing)
                pairing['tokens'].update({root: base, alias: base})
                observed, _ = verify_readback(self.plan, self.changed(root, native))
                if native == base or native == local:
                    self.assertEqual(merge_roots(graph, pairing, observed), {})
                elif local == base:
                    self.assertEqual(merge_roots(graph, pairing, observed), {root: native})
                else:
                    with self.assertRaisesRegex(ValueError, 'divergent'):
                        merge_roots(graph, pairing, observed)
                self.assertEqual(self.path.read_bytes(), initial_graph)

    def test_wrong_scope_alias_binding_identity_rejected_without_graph_write(self):
        mutations = [lambda d: d.update(status='rolled-back'), lambda d: d.update(status='rollback-conflict'),
                     lambda d: d.update(migration_pending=True), lambda d: d.update(file_key='wrong'), lambda d: d.update(page_id='wrong'),
                     lambda d: d.update(collection_id='wrong'),
                     lambda d: d['tokens'][1].update(alias_chain=['alias', 'elsewhere']),
                     lambda d: d['components'][0]['consumers'][0].update(binding=None),
                     lambda d: d['components'][1].update(main_component_id='other'),
                     lambda d: d['components'][0]['consumers'][0].update(node_id='replaced')]
        before = self.path.read_bytes()
        for index, mutate in enumerate(mutations):
            data = self.changed('b/size/button', 24)
            mutate(data)
            with self.subTest(index=index), self.assertRaises(ValueError):
                import_values(self.path, self.pairing, data, self.web, self.directory / f'bad{index}', True)
            self.assertEqual(self.path.read_bytes(), before)
            self.assertFalse(self.web.exists())

    def test_initial_getter_rejects_graph_alias_and_declared_scope_drift(self):
        native = copy.deepcopy(self.native)
        native['variables'][1]['valuesByMode']['mode'] = 18
        with self.assertRaisesRegex(ValueError, 'alias'):
            build_plan(load_graph(self.path), native)
        self.graph['design_system']['native'] = {'file_key': 'wrong'}
        with self.assertRaisesRegex(ValueError, 'file_key'):
            build_plan(self.graph, self.native)

    def test_graph_panel_lists_primitive_root_when_alias_precedes_it(self):
        plan = copy.deepcopy(self.plan)
        root, alias, padding = plan['tokens']
        root.update(key='spacing/base', variable_name='spacing/base', before=12, value=16)
        alias.update(key='button/gap', variable_name='button/gap', before=12, value=16)
        plan['tokens'] = [alias, root, padding]
        plan['components'][0]['properties'] = {'gap': 'button/gap'}
        html = graph_panel('sync', plan, plan)
        config = json.loads(re.search(r'<script id="graph-panel-config" type="application/json">(.*?)</script>', html, re.S).group(1))
        token_change = next(change for change in config['changes'] if change['kind'] == 'token')
        self.assertEqual((token_change['name'], token_change['before'], token_change['after']),
                         ('spacing/base', '12', '16'))
        self.assertEqual(token_change['root'], 'root')
        self.assertRegex(token_change['identity'], r'^[a-f0-9]{64}$')
        self.assertRegex(token_change['group'], r'^[a-f0-9]{64}$')
        self.assertEqual(config['stats']['updates'], 1)

    def test_graph_panel_escapes_untrusted_scope_without_losing_actual_values(self):
        value = '</script><img src=x onerror=alert(1)>&'
        html = graph_panel('discovery', {'file_key': value, 'page_id': 'page', 'allowed_page_ids': ['page']})
        config = json.loads(re.search(r'<script id="graph-panel-config" type="application/json">(.*?)</script>', html, re.S).group(1))
        self.assertEqual(config['file_key'], value)
        self.assertNotIn(value, html)
        self.assertIn('<body class="panel">', html)
        self.assertIn('Draftmaru', html)
        self.assertNotIn('innerHTML', html)

    def test_discovery_emits_scoped_read_only_installable_plugin(self):
        output = self.directory / 'discover'
        result = discovery_bundle('file', '0:1', ['0:2'], output, '12345')
        self.assertEqual(result['allowed_page_ids'], ['0:1', '0:2'])
        source = (output / 'code.js').read_text()
        self.assertIn('draftmaru-graph-native-discovery-v1', source)
        self.assertIn('readNativeSemantics(figma, page)', source)
        self.assertIn("page.getPluginData('graphSSOT')", source)
        self.assertNotIn('setValueForMode', source)
        self.assertNotIn('setBoundVariable', source)
        manifest = json.loads((output / 'manifest.json').read_text())
        self.assertEqual(manifest['id'], '12345')
        self.assertEqual(manifest['ui'], 'ui.html')
        self.assertTrue(manifest['enablePrivatePluginApi'])
        html = (output / manifest['ui']).read_text()
        config = json.loads(re.search(r'<script id="graph-panel-config" type="application/json">(.*?)</script>', html, re.S).group(1))
        self.assertEqual(config['mode'], 'discovery')
        self.assertIn('const GRAPH_PANEL_SESSION = ' + json.dumps(config['session']), source)
        self.assertEqual(config['pages'], ['0:1', '0:2'])
        self.assertIn('figma.showUI(__html__', source)
        self.assertIn('themeColors: true', source)
        if shutil.which('node'):
            subprocess.run(['node', '--check', str(output / 'code.js')], check=True, capture_output=True)
            write_trap_probe = r"""
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const code = fs.readFileSync(process.argv[1], 'utf8');
const token = process.argv[2];
const FORBIDDEN = new Set([
  'setPluginData', 'setSharedPluginData', 'setValueForMode', 'setBoundVariable',
  'setBoundVariableForPaint', 'resize', 'appendChild', 'insertChild', 'remove',
  'createRectangle', 'createFrame', 'createText', 'createComponent', 'createVariable',
  'createVariableCollection', 'setReactionsAsync', 'setRelaunchData',
]);
let writes = 0;
function readonlyProxy(target, label) {
  return new Proxy(target, {
    get(obj, prop, receiver) {
      if (typeof prop === 'string' && FORBIDDEN.has(prop)) {
        writes++;
        throw new Error(`write-trap: ${label}.${prop}`);
      }
      return Reflect.get(obj, prop, receiver);
    },
    set(obj, prop) {
      writes++;
      throw new Error(`write-trap: set ${label}.${String(prop)}`);
    },
    defineProperty(obj, prop) {
      writes++;
      throw new Error(`write-trap: defineProperty ${label}.${String(prop)}`);
    },
    deleteProperty(obj, prop) {
      writes++;
      throw new Error(`write-trap: deleteProperty ${label}.${String(prop)}`);
    },
  });
}
function makePage(id) {
  const pageObj = {id, type: 'PAGE', name: id, children: [], async loadAsync() {},
    findAll() { return this.children; }, getPluginData() { return ''; }};
  const pageProxy = readonlyProxy(pageObj, `page(${id})`);
  const child = readonlyProxy({id: id + '-rect', parent: pageProxy, type: 'RECTANGLE', name: 'Rect',
    width: 40, height: 20, fills: [], getPluginData() { return ''; }}, `node(${id}-rect)`);
  pageObj.children.push(child);
  return pageProxy;
}
const pages = new Map([['0:1', makePage('0:1')], ['0:2', makePage('0:2')]]);
const messages = [];
const figma = readonlyProxy({
  fileKey: 'file',
  currentPage: pages.get('0:1'),
  async getNodeByIdAsync(id) { return pages.get(id); },
  variables: readonlyProxy({async getLocalVariableCollectionsAsync() { return []; }}, 'figma.variables'),
  showUI() {},
  ui: {postMessage(value) { messages.push(value); }},
}, 'figma');
vm.runInNewContext(code, {figma, __html__: ''});
Promise.resolve(figma.ui.onmessage({type: 'read', session: token})).then(() => {
  assert.equal(writes, 0);
  const last = messages.at(-1);
  assert.equal(last.error, undefined, String(last.error));
  assert.equal(last.readback.schema, 'draftmaru-graph-native-discovery-v1');
}).catch(err => { console.error(err); process.exit(1); });
"""
            probe = subprocess.run(['node', '-e', write_trap_probe, str(output / 'code.js'), config['session']],
                                   capture_output=True, text=True, timeout=30)
            self.assertEqual(probe.returncode, 0, probe.stdout + probe.stderr)

    def adoption_graph(self):
        graph = copy.deepcopy(self.graph)
        design = graph['design_system']
        design['id'] = 'test-invite'
        rename = {key: key.removeprefix('b/') for key in design['tokens']}
        design['tokens'] = {rename[key]: {**value, **({'alias': rename[value['alias']]} if 'alias' in value else {})}
                            for key, value in design['tokens'].items()}
        for component in design['components'].values():
            component['properties'] = {field: rename[key] for field, key in component['properties'].items()}
        return graph

    def test_adoption_creates_independent_tokens_and_pins_only_declared_consumers(self):
        graph = self.adoption_graph()
        native = copy.deepcopy(self.native)
        native['nodes'].append({'id': 'reset.text', 'type': 'TEXT', 'parentId': 'page', 'fontSize': 18,
                                'boundVariables': {'fontSize': [{'type': 'VARIABLE_ALIAS', 'id': 'alias'}]}})
        before = copy.deepcopy(native)
        plan = build_plan(graph, native, adopt=True)
        self.assertEqual(native, before)
        self.assertEqual(plan['namespace'], 'ssot/test-invite')
        self.assertTrue(all(token['create'] for token in plan['tokens']))
        self.assertTrue(all(token['variable_name'].startswith('ssot/test-invite/') for token in plan['tokens']))
        self.assertFalse(any(item['node_id'] == 'reset.text' for item in plan['migrations']))
        self.assertEqual({item['before_variable_id'] for item in plan['migrations']}, {'alias', 'padding'})
        self.assertEqual({item['before_value'] for item in plan['migrations']}, {18})
        with self.assertRaisesRegex(ValueError, 'undeclared consumer'):
            build_plan(load_graph(self.path), native)

    def test_adoption_ignores_unrelated_collections_but_rejects_mixed_scoped_bindings(self):
        graph, native = self.adoption_graph(), copy.deepcopy(self.native)
        native['collections'].append({'id': 'unrelated-collection', 'modes': [{'modeId': 'other-mode'}], 'defaultModeId': 'other-mode'})
        native['variables'].append({'id': 'unrelated', 'name': 'other/font', 'resolvedType': 'FLOAT',
            'variableCollectionId': 'unrelated-collection', 'valuesByMode': {'other-mode': 22}})
        native['nodes'].append({'id': 'other-system.text', 'parentId': 'page', 'type': 'TEXT', 'fontSize': 22,
            'boundVariables': {'fontSize': {'type': 'VARIABLE_ALIAS', 'id': 'unrelated'}}})
        before = copy.deepcopy(native)
        plan = build_plan(graph, native, adopt=True)
        self.assertEqual(plan['collection_id'], 'collection')
        self.assertEqual(native, before)
        next(node for node in native['nodes'] if node['id'] == 'instance.text')['boundVariables']['fontSize'] = {'type': 'VARIABLE_ALIAS', 'id': 'unrelated'}
        with self.assertRaisesRegex(ValueError, 'one exact native collection'):
            build_plan(graph, native, adopt=True)

    def test_adoption_pairs_actual_new_ids_and_preserves_strict_future_ids(self):
        graph = self.adoption_graph()
        plan = build_plan(graph, self.native, adopt=True)
        focused = copy.deepcopy(self.focused)
        ids = {token['variable_name']: 'created-' + str(index) for index, token in enumerate(plan['tokens'])}
        focused['tokens'] = [{
            'key': token['key'], 'type': token['type'], 'variable_name': token['variable_name'],
            'variable_id': ids[token['variable_name']], 'root_variable_id': ids[token['root_variable_name']],
            'alias_chain': [ids[name] for name in token['alias_chain_names']], 'resolved': token['value']}
            for token in plan['tokens']]
        for component in focused['components']:
            for consumer in component['consumers']:
                key = graph['design_system']['components']['button']['properties'][consumer['field']]
                consumer['binding'] = {'type': 'VARIABLE_ALIAS', 'id': ids['ssot/test-invite/' + key]}
        paired = receipt(graph, plan, focused)
        self.assertTrue(all(not token.get('create') for token in paired['plan']['tokens']))
        self.assertNotIn('migrations', paired['plan'])
        self.assertTrue(all(token['variable_id'].startswith('created-') for token in paired['plan']['tokens']))
        broken = copy.deepcopy(focused)
        broken['tokens'][0]['variable_name'] = 'shared/old'
        with self.assertRaisesRegex(ValueError, 'name/type'):
            receipt(graph, plan, broken)
        broken = copy.deepcopy(focused)
        broken['tokens'][1]['alias_chain'] = [broken['tokens'][1]['variable_id']]
        with self.assertRaisesRegex(ValueError, 'topology'):
            receipt(graph, plan, broken)

    def test_adoption_requires_namespace_absent_names_and_allowed_page_scope(self):
        graph = self.adoption_graph()
        del graph['design_system']['id']
        with self.assertRaisesRegex(ValueError, 'requires design_system'):
            build_plan(graph, self.native, adopt=True)
        graph = self.adoption_graph()
        native = copy.deepcopy(self.native)
        native['variables'].append({**native['variables'][0], 'id': 'collision', 'name': 'ssot/test-invite/size/button'})
        with self.assertRaisesRegex(ValueError, 'already exist'):
            build_plan(graph, native, adopt=True)
        native = copy.deepcopy(self.native)
        next(node for node in native['nodes'] if node['id'] == 'instance')['parentId'] = 'other-page'
        with self.assertRaisesRegex(ValueError, 'outside allowed'):
            build_plan(graph, native, adopt=True)
        graph['design_system']['native'] = {'allowed_page_ids': ['page', 'other-page']}
        plan = build_plan(graph, native, adopt=True)
        self.assertEqual(plan['node_page_ids']['instance'], 'other-page')

    def test_direct_main_padding_and_instance_font_promote_shared_component_and_guard_repairs(self):
        edited = copy.deepcopy(self.focused)
        for group in edited['components']:
            for consumer in group['consumers']:
                if group['node_id'] == 'main' and consumer['field'] == 'paddingLeft':
                    consumer.update(value=24, binding=None)
                if group['node_id'] == 'instance' and consumer['field'] == 'fontSize':
                    consumer.update(value=20, binding=None)
        before_native = copy.deepcopy(edited)
        report = import_values(self.path, self.pairing, edited, self.web, self.directory / 'direct', True, 'component')
        self.assertEqual(edited, before_native)
        self.assertEqual(report['updates'], {'b/size/button': 20, 'b/space/padding-16': 24})
        self.assertEqual(len(report['repair_bindings']), 2)
        self.assertEqual(report['affected_components'][0]['instance_ids'], ['instance'])
        self.assertEqual(report['affected_components'][0]['web_selector'], '#invite-submit')
        self.assertIn('20px', self.web.read_text())
        self.assertIn('24px', self.web.read_text())
        export_bundle(self.path, self.directory / 'repair-export', self.web, baseline=edited, pairing=self.pairing, import_report=report)
        plan = json.loads((self.directory / 'repair-export/native-plan.json').read_text())
        self.assertEqual(plan['repair_bindings'], report['repair_bindings'])
        self.assertEqual(plan['tokens'][0]['before'], 18)
        self.assertEqual(plan['tokens'][0]['value'], 20)
        with self.assertRaisesRegex(ValueError, 'native value mismatch|binding/getter'):
            receipt(load_graph(self.path), plan, edited)
        changed_again = copy.deepcopy(edited)
        changed_again['components'][0]['consumers'][1]['value'] = 26
        with self.assertRaisesRegex(ValueError, 'unaccepted'):
            export_bundle(self.path, self.directory / 'changed-again', self.web, baseline=changed_again, pairing=self.pairing, import_report=report)

    def test_direct_edits_require_explicit_scope_and_reject_competing_values(self):
        edited = copy.deepcopy(self.focused)
        padding = edited['components'][0]['consumers'][1]
        padding.update(value=24, binding=None)
        before = self.path.read_bytes()
        with self.assertRaisesRegex(ValueError, 'binding/getter'):
            import_values(self.path, self.pairing, edited, self.web, self.directory / 'implicit', True)
        conflicting = copy.deepcopy(edited)
        conflicting['components'][1]['consumers'][2].update(value=30, binding=None)
        with self.assertRaisesRegex(ValueError, 'conflicting direct'):
            import_values(self.path, self.pairing, conflicting, self.web, self.directory / 'conflict', True, 'component')
        variable_edit = self.changed('b/space/padding-16', 22)
        variable_edit['components'][0]['consumers'][1].update(value=24, binding=None)
        with self.assertRaisesRegex(ValueError, 'variable and direct'):
            import_values(self.path, self.pairing, variable_edit, self.web, self.directory / 'variable-conflict', True, 'component')
        self.assertEqual(self.path.read_bytes(), before)
        update_graph_values(self.path, {'b/space/padding-16': 22}, load_graph(self.path).source_sha256)
        with self.assertRaisesRegex(ValueError, 'divergent same-token'):
            import_values(self.path, self.pairing, edited, self.web, self.directory / 'graph-conflict', True, 'component')

    def test_unmapped_direct_property_is_reported_without_promotion(self):
        edited = copy.deepcopy(self.focused)
        edited['components'][0]['consumers'].append({'node_id': 'main', 'field': 'opacity', 'value': 0.5, 'binding': None})
        report = import_values(self.path, self.pairing, edited, self.web, self.directory / 'unmapped', False, 'component')
        self.assertEqual(report['updates'], {})
        self.assertEqual(report['unsupported_changes'][0]['field'], 'opacity')
        self.assertEqual(report['repair_bindings'], [])

    def test_style_adoption_reads_unbound_paints_radius_and_rejects_lossy_sources(self):
        graph, native = self.adoption_graph(), copy.deepcopy(self.native)
        graph['design_system']['tokens'].update({'surface': {'type': 'COLOR', 'value': {'r': 0, 'g': 0, 'b': 1, 'a': 1}},
                                                'radius': {'type': 'FLOAT', 'value': 8}})
        graph['design_system']['components']['button']['properties'].update(backgroundColor='surface', borderRadius='radius')
        for node in native['nodes']:
            if node['type'] in {'COMPONENT', 'INSTANCE'}:
                node.update(fills=[{'type': 'SOLID', 'color': {'r': 0, 'g': 0, 'b': 1}}], cornerRadius=8)
        plan = build_plan(graph, native, adopt=True)
        styles = [repair for repair in plan['migrations'] if repair['field'] in {'backgroundColor', 'borderRadius'}]
        self.assertEqual(len(styles), 4)
        self.assertTrue(all(repair['before_variable_id'] is None for repair in styles))
        native['nodes'][0]['fills'].append({'type': 'SOLID', 'color': {'r': 0, 'g': 1, 'b': 0}})
        with self.assertRaisesRegex(ValueError, 'mixed native paint'):
            build_plan(graph, native, adopt=True)

    def test_direct_color_blue_to_green_and_radius_8_to_12_update_graph_and_web(self):
        blue, green = {'r': 0, 'g': 0, 'b': 1, 'a': 1}, {'r': 0, 'g': 1, 'b': 0, 'a': 1}
        graph, native = copy.deepcopy(self.graph), copy.deepcopy(self.native)
        graph['design_system']['tokens'].update({'surface': {'type': 'COLOR', 'value': blue}, 'radius': {'type': 'FLOAT', 'value': 8}})
        graph['design_system']['components']['button']['properties'].update(backgroundColor='surface', borderRadius='radius')
        for name, kind, value in [('surface', 'COLOR', blue), ('radius', 'FLOAT', 8)]:
            native['variables'].append({'id': name, 'name': name, 'resolvedType': kind, 'variableCollectionId': 'collection', 'valuesByMode': {'mode': value}})
        for node in native['nodes']:
            if node['type'] in {'COMPONENT', 'INSTANCE'}:
                node.update(fills=[{'type': 'SOLID', 'color': {'r': 0, 'g': 0, 'b': 1}, 'boundVariables': {'color': {'type': 'VARIABLE_ALIAS', 'id': 'surface'}}}], cornerRadius=8)
                node['boundVariables']['cornerRadius'] = {'type': 'VARIABLE_ALIAS', 'id': 'radius'}
        self.path.write_text(json.dumps(graph))
        plan = build_plan(load_graph(self.path), native)
        actual = normalize(native, plan)
        paired = receipt(load_graph(self.path), plan, actual)
        actual.update(schema='draftmaru-graph-token-readback-v1', baseline={'graph_sha256': paired['graph_sha256']})
        for group in actual['components']:
            for consumer in group['consumers']:
                if group['node_id'] == 'main' and consumer['field'] == 'backgroundColor':
                    consumer.update(value=green, binding=None)
                if group['node_id'] == 'instance' and consumer['field'] == 'borderRadius':
                    consumer.update(value=12, binding=None)
        report = import_values(self.path, paired, actual, self.web, self.directory / 'design-edit', True, 'component')
        self.assertEqual(report['updates'], {'surface': green, 'radius': 12})
        after = load_graph(self.path)
        self.assertEqual(after['design_system']['tokens']['surface']['value'], green)
        self.assertEqual(after['design_system']['tokens']['radius']['value'], 12)
        self.assertIn('rgba(0, 255, 0, 1)', self.web.read_text())
        self.assertIn('12px', self.web.read_text())
        proof = self.web_proof()
        self.assertTrue(verify_web_proof(after, proof))

    def test_incremental_adoption_preserves_existing_tokens_and_allows_new_disjoint_surface_component(self):
        graph = self.adoption_graph()
        native = copy.deepcopy(self.native)
        prefix = 'ssot/test-invite/'
        for variable in native['variables']:
            variable['name'] = prefix + variable['name'].removeprefix('b/')
        old_plan = build_plan(graph, native)
        paired = receipt(graph, old_plan, normalize(native, old_plan))
        native['graphSSOT'] = {'page_id': 'page', 'collection_id': 'collection', 'graph_sha256': paired['graph_sha256']}
        graph['design_system']['tokens'].update({'surface': {'type': 'COLOR', 'value': {'r': 0, 'g': 0, 'b': 1, 'a': 1}},
                                                'radius': {'type': 'FLOAT', 'value': 8}})
        graph['design_system']['components']['button']['properties']['borderRadius'] = 'radius'
        graph['design_system']['components']['surface'] = {'properties': {'backgroundColor': 'surface'},
            'native': copy.deepcopy(graph['design_system']['components']['button']['native']), 'web': {'selector': '#invite-submit:not(:disabled)'}}
        for node in native['nodes']:
            if node['type'] in {'COMPONENT', 'INSTANCE'}:
                node.update(fills=[{'type': 'SOLID', 'color': {'r': 0, 'g': 0, 'b': 1}}], cornerRadius=8)
        self.path.write_text(json.dumps(graph))
        before = copy.deepcopy(native)
        export_bundle(self.path, self.directory / 'extension', self.web, native, paired, adopt=True)
        plan = json.loads((self.directory / 'extension/native-plan.json').read_text())
        self.assertEqual(native, before)
        self.assertEqual(plan['previous_graph_sha256'], paired['graph_sha256'])
        self.assertEqual(len([token for token in plan['tokens'] if token.get('create')]), 2)
        self.assertEqual([token['variable_id'] for token in plan['tokens'] if not token.get('create')], ['root', 'alias', 'padding'])
        self.assertEqual({repair['field'] for repair in plan['migrations']}, {'backgroundColor', 'borderRadius'})
        graph['design_system']['tokens']['size/button']['value'] = 30
        self.path.write_text(json.dumps(graph))
        with self.assertRaisesRegex(ValueError, 'existing owned token'):
            export_bundle(self.path, self.directory / 'bad-extension', self.web, native, paired, adopt=True)

    def test_web_path_cannot_overwrite_canonical_graph(self):
        before = self.path.read_bytes()
        with self.assertRaisesRegex(ValueError, 'overwrite graph'):
            import_values(self.path, self.pairing, self.changed('b/size/button', 24), self.path, self.directory / 'bad-path', True)
        self.assertEqual(self.path.read_bytes(), before)

    def test_preview_does_not_change_canonical_graph_or_web(self):
        before = self.path.read_bytes()
        report = import_values(self.path, self.pairing, self.changed('b/size/button', 24), self.web, self.directory / 'preview')
        self.assertFalse(report['applied'])
        self.assertEqual(self.path.read_bytes(), before)
        self.assertFalse(self.web.exists())

    def test_stale_graph_during_cas_does_not_overwrite(self):
        before = self.path.read_bytes()
        original = update_graph_values
        def race(path, updates, sha, **kwargs):
            if Path(path) == self.path:
                self.path.write_bytes(before + b' ')
            return original(path, updates, sha, **kwargs)
        with patch('graph_sync.update_graph_values', side_effect=race), self.assertRaisesRegex(ValueError, 'stale'):
            import_values(self.path, self.pairing, self.changed('b/size/button', 24), self.web, self.directory / 'race', True)
        self.assertEqual(self.path.read_bytes(), before + b' ')
        self.assertFalse(self.web.exists())

    def test_pair_cli_requires_current_applied_marker_and_plan(self):
        plan = self.directory / 'native-plan.json'
        plan.write_text(json.dumps(self.plan))
        readback = self.directory / 'readback.json'
        readback.write_text(json.dumps(self.focused))
        out = self.directory / 'pairing.json'
        emit_web_module(self.path, self.web)
        proof_path = self.directory / 'web-proof.json'
        proof_path.write_text(json.dumps(self.web_proof()))
        args = ['pair', '--graph', str(self.path), '--readback', str(readback), '--out', str(out),
                '--web-module', str(self.web), '--web-proof', str(proof_path)]
        self.assertEqual(main(args[:-2]), 2)
        self.assertFalse(out.exists())
        self.assertEqual(main(args), 0)
        self.focused['baseline']['graph_sha256'] = '0' * 64
        readback.write_text(json.dumps(self.focused))
        self.assertEqual(main(args), 2)

    def assert_refused(self, cases, build):
        for message, change in cases:
            with self.subTest(message):
                graph, native = self.adoption_graph() if build is not build_plan else copy.deepcopy(self.graph), copy.deepcopy(self.native)
                change(graph['design_system'], native)
                with self.assertRaisesRegex(ValueError, message):
                    build(graph, native)

    def test_pairing_refuses_malformed_or_differing_native_data(self):
        alias = {'type': 'VARIABLE_ALIAS', 'id': 'loop'}

        def node(**fields):
            return lambda _design, native: native['nodes'].append({'id': 'extra', 'type': 'FRAME', 'parentId': 'page', **fields})
        self.assert_refused((
            ('invalid native nodes list', lambda _d, n: n.update(nodes={})), ('invalid native collection list', lambda _d, n: n.update(collections={})),
            ('ambiguous collection', lambda _d, n: n['collections'].append(n['collections'][0])), ('ambiguous main: main', lambda _d, n: n['nodes'].append(n['nodes'][0])),
            ('single native mode', lambda _d, n: n['collections'][0]['modes'].append({'modeId': 'dark'})), ('share one native collection', lambda _d, n: n['variables'][2].update(variableCollectionId='other')),
            ('actual file/page identity', lambda _d, n: n.update(fileKey='')), ('token type mismatch: b/size', lambda _d, n: n['variables'][0].update(resolvedType='STRING')),
            ('token value mismatch: b/size', lambda _d, n: n['variables'][0]['valuesByMode'].update(mode=19)), ('missing or ambiguous native token: b/size', lambda _d, n: n['variables'][0].update(name=None)),
            ('invalid design system ID', lambda d, _n: d.update(id=7)), ('native namespace', lambda d, _n: d.update(namespace='other/name')),
            ('allowed native page IDs', lambda d, _n: d.update(native={'allowed_page_ids': []})),
            ('discovery allowed pages differ', lambda _d, n: n.update(schema='draftmaru-graph-native-discovery-v1', allowed_page_ids=['page', 'other'])),
            ('node parent cycle', lambda _d, n: n['nodes'][0].update(parentId='main.text')),
            ('native alias cycle', lambda _d, n: (n['variables'].append({'id': 'loop', 'name': 'loop', 'valuesByMode': {'mode': alias}, 'variableCollectionId': 'collection'}), node(boundVariables={'opacity': alias})(_d, n))),
            ('invalid native boundVariables', node(boundVariables=[])), ('invalid native paints', node(fills={})), ('invalid native paint$', node(fills=[1])),
            ('invalid native boundVariables', node(strokes=[{'boundVariables': 1}])),
            ('undeclared consumer: extra.strokes', node(strokes=[{'boundVariables': {'color': {'type': 'VARIABLE_ALIAS', 'id': 'root'}}}])),
        ), build_plan)
        native = copy.deepcopy(self.native)
        native['nodes'] += [{'id': 'plain', 'type': 'FRAME', 'fills': [{'type': 'SOLID', 'boundVariables': {}}]}, {'type': 'NOTE'}, {'id': 7}]
        self.assertEqual(build_plan(self.graph, native)['components'], self.plan['components'])

    def test_native_properties_reject_mixed_or_unsupported_values(self):
        paint = {'type': 'SOLID', 'color': {'r': 0, 'g': 0, 'b': 0}}
        corners = dict.fromkeys(('topLeftRadius', 'topRightRadius', 'bottomLeftRadius', 'bottomRightRadius'), 4)
        alias, other = {'type': 'VARIABLE_ALIAS', 'id': 'v'}, {'type': 'VARIABLE_ALIAS', 'id': 'w'}
        swap = {'type': 'INSTANCE_SWAP', 'value': '1:2'}
        for field, node, message in (
                ('color', {'fillStyleId': 's'}, 'style-backed native paint'), ('color', {'fills': [{**paint, 'boundVariables': 1}]}, 'paint boundVariables'),
                ('borderRadius', {**corners, 'boundVariables': {'topLeftRadius': alias}}, 'mixed native corner bindings'),
                ('instanceSwap', {'componentProperties': []}, 'componentProperties'), ('instanceSwap', {'componentProperties': {'a': {**swap, 'boundVariables': []}}}, 'swap boundVariables'),
                ('instanceSwap', {'componentProperties': {'a': swap, 'b': swap}}, 'ambiguous native instanceSwap'), ('instanceSwap', {}, 'missing native instanceSwap'),
                ('width', {'width': 4}, 'width requires fixed'), ('fontFamily', {'fontName': 'Inter'}, 'invalid native fontName'),
                ('gap', {'itemSpacing': 4, 'boundVariables': {'itemSpacing': [alias, other]}}, 'mixed native bindings'), ('gap', {'itemSpacing': 4, 'boundVariables': {'itemSpacing': {'id': 'v'}}}, 'unsupported native binding')):
            with self.subTest(field=field, message=message), self.assertRaisesRegex(ValueError, message):
                native_property({'id': 'n', 'type': 'FRAME', **node}, field)
        for field, node, expected in (
                ('instanceSwap', {'componentProperties': {'a': {**swap, 'boundVariables': {'value': alias}}}}, ('1:2', alias)), ('instanceSwap', {'type': 'INSTANCE', 'mainComponentId': '1:3'}, ('1:3', None)),
                ('fontFamily', {'nativeFontFamily': 'Inter', 'fontName': 'mixed'}, ('Inter', None)), ('height', {'height': 5, 'layoutSizingVertical': 'FIXED'}, (5, None)), ('visible', {}, (True, None))):
            with self.subTest(field=field):
                self.assertEqual(native_property({'id': 'n', 'type': 'FRAME', **node}, field), expected)

    def test_an_instance_swap_reads_the_component_or_its_nested_instances(self):
        graph, native = copy.deepcopy(self.graph), copy.deepcopy(self.native)
        graph['design_system']['tokens']['b/icon'] = {'type': 'STRING', 'value': '1:9'}
        graph['design_system']['components']['button']['properties']['instanceSwap'] = 'b/icon'
        native['variables'].append({'id': 'icon', 'name': 'b/icon', 'resolvedType': 'STRING', 'valuesByMode': {'mode': '1:9'}, 'variableCollectionId': 'collection'})
        swap = {'componentProperties': {'Icon': {'type': 'INSTANCE_SWAP', 'value': '1:9', 'boundVariables': {'value': {'type': 'VARIABLE_ALIAS', 'id': 'icon'}}}}}
        native['nodes'][0].update(swap)
        native['nodes'].append({'id': 'instance.icon', 'type': 'INSTANCE', 'parentId': 'instance', **swap})
        plan = build_plan(graph, native)
        self.assertEqual([consumer['node_id'] for group in normalize(native, plan)['components'] for consumer in group['consumers'] if consumer['field'] == 'instanceSwap'], ['main', 'instance.icon'])
        native['nodes'].pop()
        with self.assertRaisesRegex(ValueError, 'binding/getter mismatch: instance.instanceSwap'):
            build_plan(graph, native)

    def test_adoption_refuses_ambiguous_scope_or_old_bindings(self):
        def unbound(_design, native):
            for node in native['nodes']:
                node['boundVariables'] = {}

        def rebind(value):
            return lambda _d, n: n['nodes'][1]['boundVariables'].update(fontSize={'type': 'VARIABLE_ALIAS', 'id': value})

        def variable(**fields):
            row = {'id': 'odd', 'name': 'odd', 'resolvedType': 'FLOAT', 'valuesByMode': {'mode': 18}, 'variableCollectionId': 'collection', **fields}
            return lambda d, n: (n['variables'].append(row), rebind('odd')(d, n))

        def overlapping(design, _native):
            design['components']['second'] = {**copy.deepcopy(design['components']['button']), 'web': {'selector': '#second'}}
        self.assert_refused((
            ('actual consumers', lambda _d, n: n['nodes'].pop()), ('actual existing binding variable', rebind('gone')), ('No binding found', unbound),
            ('differs from graph scope', lambda d, _n: d.update(native={'collection_id': 'other'})), ('single native mode', lambda _d, n: n['collections'][0]['modes'].append({'modeId': 'dark'})),
            ('wrong native file_key', lambda _d, n: n.update(fileKey='')), ('wrong native page_id', lambda d, _n: d.update(native={'page_id': 'other', 'allowed_page_ids': ['page']})),
            ('marker scope mismatch', lambda _d, n: n.update(baseline={'page_id': 'other'})), ('undeclared instance consumer', lambda _d, n: n['nodes'].append({'id': 'copy', 'type': 'INSTANCE', 'mainComponentId': 'main', 'parentId': 'page'})),
            ('source mismatch', lambda _d, n: n['nodes'][0].update(type='FRAME')), ('overlapping component field', overlapping),
            ('ownership mismatch', lambda _d, n: n.update(schema='draftmaru-graph-native-discovery-v1', allowed_page_ids=['page'])),
            ('alias chain', variable(valuesByMode={'mode': {'type': 'VARIABLE_ALIAS', 'id': 'odd'}})), ('scope/type mismatch', variable(resolvedType='STRING')),
            ('binding/getter mismatch', variable(valuesByMode={'mode': 19})),
        ), build_adoption_plan)

    def test_adoption_covers_every_text_layer_and_a_first_binding_in_a_declared_collection(self):
        graph, native = self.adoption_graph(), copy.deepcopy(self.native)
        native['nodes'].append({'id': 'main.hint', 'type': 'TEXT', 'parentId': 'main', 'fontSize': 18})
        plan = build_adoption_plan(graph, native)
        self.assertEqual({(row['node_id'], row['before_variable_id']) for row in plan['migrations'] if row['field'] == 'fontSize'}, {('main.text', 'alias'), ('main.hint', None), ('instance.text', 'alias')})
        for node in native['nodes']:
            node['boundVariables'] = {}
        graph['design_system']['native'] = {'collection_id': 'collection'}
        native['collections'][0]['owner'] = {'pageId': 'page', 'collectionId': 'collection'}
        native.update(schema='draftmaru-graph-native-discovery-v1', allowed_page_ids=['page'])
        plan = build_adoption_plan(graph, native)
        self.assertEqual(plan['collection_id'], 'collection')
        self.assertEqual({row['before_variable_id'] for row in plan['migrations']}, {None})

    def test_an_extension_keeps_every_paired_token_component_and_scope(self):
        prefix = 'ssot/test-invite/'
        base = copy.deepcopy(self.native)
        for variable in base['variables']:
            variable['name'] = prefix + variable['name'].removeprefix('b/')
        graph = self.adoption_graph()
        paired = receipt(graph, build_plan(graph, base), normalize(base, build_plan(graph, base)))
        base['graphSSOT'] = {'page_id': 'page', 'collection_id': 'collection', 'graph_sha256': paired['graph_sha256']}

        def rename_token(design, _native, _previous):
            design['tokens']['space/other'] = design['tokens'].pop('space/padding-16')
            design['components']['button']['properties'].update(paddingLeft='space/other', paddingRight='space/other')

        def rename_component(design, _native, _previous):
            design['components']['other'] = design['components'].pop('button')

        def taken_name(design, native, _previous):
            design['tokens']['new'] = {'type': 'FLOAT', 'value': 1}
            native['variables'].append({**native['variables'][0], 'id': 'taken', 'name': prefix + 'new'})
        for message, change in (('previous pairing receipt required', lambda _d, _n, p: p.update(schema='x')), ('cannot remove owned tokens', rename_token),
                                ('cannot change native page', lambda d, _n, _p: d.update(native={'page_id': 'page'})), ('cannot remove existing components', rename_component),
                                ('existing component mappings', lambda d, _n, _p: d['components']['button']['properties'].update(paddingLeft='size/button')), ('token name already exists', taken_name),
                                ('exact current pairing marker', lambda _d, n, _p: n['graphSSOT'].update(graph_sha256='0' * 64)), ('new dedicated token', lambda d, _n, _p: d['components']['button']['properties'].update(paddingTop='size/button'))):
            with self.subTest(message):
                design, native, previous = copy.deepcopy(graph), copy.deepcopy(base), copy.deepcopy(paired)
                for node in native['nodes']:
                    node['paddingTop'] = 18
                change(design['design_system'], native, previous)
                with self.assertRaisesRegex(ValueError, message):
                    build_adoption_plan(design, native, previous)

    def test_adopted_ids_must_be_complete_and_unique(self):
        plan = build_plan(self.adoption_graph(), self.native, adopt=True)
        rows = [{'key': token['key'], 'variable_name': token['variable_name'], 'type': token['type'], 'variable_id': f'v{i}'} for i, token in enumerate(plan['tokens'])]
        for message, data in (('failed or pending', {'migration_pending': True}), ('coverage mismatch', {'tokens': rows[:-1]}), ('ambiguous adopted token', {'tokens': [{**row, 'variable_id': 'same'} for row in rows]})):
            with self.subTest(message), self.assertRaisesRegex(ValueError, message):
                bind_adopted_plan(plan, data)
        self.assertIs(bind_adopted_plan(self.plan, {}), self.plan)

    def test_discovery_refuses_unclear_scope_and_unsafe_paths(self):
        big, linked = self.directory / 'big.json', self.directory / 'linked'
        big.write_bytes(b' ' * (256 * 1024 + 1))
        linked.symlink_to(self.directory)
        for message, args, options in (('page ID required', ('file', '', []), {}), ('timing or getter-counts', ('file', '0:1', []), {'read_measure': 'other'}),
                                       ('current page', ('file', '0:1', ['0:2']), {'api_probe_path': big}), ('bounded regular selection', ('file', '0:1', []), {'api_probe_path': big})):
            with self.subTest(message), self.assertRaisesRegex(ValueError, message):
                discovery_bundle(*args, self.directory / f'out-{len(message)}', **options)
        with self.assertRaisesRegex(ValueError, 'symbolic links'):
            discovery_bundle('file', '0:1', [], linked)
        self.assertEqual(sorted(path.name for path in self.directory.glob('out-*')), [])

    def test_a_full_disk_does_not_block_the_next_try(self):
        out = self.directory / 'retry'
        for name, build in (('discovery', lambda: discovery_bundle('file', '0:1', [], out)),
                            ('export', lambda: export_bundle(self.path, out, self.web, baseline=self.native, plugin_id='12345'))):
            with self.subTest(name):
                with patch.object(Path, 'write_text', side_effect=OSError(28, 'No space left on device')), self.assertRaisesRegex(OSError, 'No space left'):
                    build()
                self.assertFalse(out.exists())
                build()
                shutil.rmtree(out)

    def run_main(self, *args):
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = main([str(arg) for arg in args])
        return code, json.loads(stdout.getvalue()) if stdout.getvalue() else None, stderr.getvalue()

    def test_commands_import_recover_and_report_status(self):
        pairing, readback, out = self.directory / 'pairing.json', self.directory / 'readback.json', self.directory / 'import'
        pairing.write_text(json.dumps(self.pairing))
        readback.write_text(json.dumps(self.changed('b/size/button', 24)))
        status = ('status', '--graph', self.path)
        self.assertEqual(self.run_main(*status)[:2], (0, {'graph_sha256': self.plan['graph_sha256'], 'paired': False}))
        code, before, _ = self.run_main(*status, '--pairing', pairing)
        self.assertEqual((code, before), (0, {'graph_sha256': self.plan['graph_sha256'], 'paired': True, 'graph_matches_pairing': True}))
        imported = ('import', '--graph', self.path, '--readback', readback, '--web-module', self.web, '--out', out)
        self.assertEqual(self.run_main(*imported)[2], 'graph_sync: --pairing required\n')
        code, result, _ = self.run_main(*imported, '--pairing', pairing, '--apply')
        self.assertEqual((code, result['applied']), (0, True))
        self.assertIn('24px', self.web.read_text())
        self.assertTrue(self.run_main('recover', '--recovery', out / 'recovery.json')[1]['recovered'])
        self.assertTrue(self.run_main(*status, '--pairing', pairing, '--readback', readback)[1]['native_matches_graph'])
        self.assertEqual(self.run_main('export', '--graph', self.path, '--web-module', self.web, '--out', out)[2], 'graph_sync: provide --native-readback or --pairing\n')

    def test_pair_command_names_the_stale_or_missing_evidence(self):
        plan, readback = self.directory / 'native-plan.json', self.directory / 'readback.json'
        self.graph['design_system']['components']['button'].pop('web')
        self.path.write_text(json.dumps(self.graph))
        plan_value = build_plan(load_graph(self.path), self.native)
        self.focused['baseline']['graph_sha256'] = plan_value['graph_sha256']
        command = ('pair', '--graph', self.path, '--readback', readback)
        out = self.directory / 'paired.json'
        readback.write_text(json.dumps(self.native))
        self.assertIn('focused native getter readback', self.run_main(*command, '--out', out)[2])
        readback.write_text(json.dumps(self.focused))
        self.assertIn('requires native-plan.json', self.run_main(*command, '--out', out)[2])
        plan.write_text(json.dumps({**plan_value, 'graph_sha256': '0' * 64}))
        self.assertIn('export again before pairing', self.run_main(*command, '--out', out)[2])
        plan.write_text(json.dumps(plan_value))
        self.web.write_text('// edited by hand')
        self.assertIn('web module differs from graph', self.run_main(*command, '--out', out, '--web-module', self.web)[2])
        self.assertIn('must not overwrite', self.run_main(*command, '--out', readback)[2])
        self.assertFalse(out.exists())
        self.assertEqual(self.run_main(*command, '--out', out)[:2], (0, {'graph_sha256': plan_value['graph_sha256'], 'pairing': str(out), 'web_artifact_verified': False}))
        self.assertEqual(json.loads(out.read_text())['graph_sha256'], plan_value['graph_sha256'])


if __name__ == '__main__':
    unittest.main()
