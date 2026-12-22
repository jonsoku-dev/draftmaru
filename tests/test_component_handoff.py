"""The component-only offline handoff: graph, native getter and web proof of one booking button. No live Figma evidence."""
import copy
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import graph_sync
import native_handoff as handoff
from graph_design_system import emit_web_module, load_graph, resolve_design_system

COMPONENT = 'button.bookingCTA'
KEYS = ['reserve-preview', 'reserve-login']
RED = {'r': 1, 'g': 0, 'b': 0}
SELECTOR = '.button.booking-cta:not(:hover):not(:active)'


def alias(identity):
    return {'type': 'VARIABLE_ALIAS', 'id': identity}


def text(identity, parent, characters):
    return {'id': identity, 'type': 'TEXT', 'parentId': parent, 'characters': characters, 'fontSize': 16}


class ComponentHandoffTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        product = json.loads((ROOT / 'apps/little-hands/design/graph.json').read_text())
        action = next(node for node in product['nodes'] if node.get('web_action') == KEYS[0])
        screen = next(node for node in product['nodes'] if node['id'] == action['source_screen'])
        self.graph = self.root / 'graph.json'
        self.graph.write_text(json.dumps({'nodes': [action, screen], 'design_system': {'id': 'little-hands', 'version': 1, 'tokens': {
            'color.bookingCta': {'type': 'COLOR', 'value': RED}, 'color.action.primary': {'type': 'COLOR', 'alias': 'color.bookingCta'}},
            'components': {COMPONENT: {'properties': {'backgroundColor': 'color.action.primary'}, 'web': {'selector': SELECTOR},
                'native': {'mainKeys': ['button/main'], 'instanceKeys': KEYS, 'semanticToken': 'color.action.primary'}}}}}, ensure_ascii=False))
        graph = load_graph(self.graph)
        resolved = resolve_design_system(graph)
        names = graph_sync.token_native_names(graph, require_namespace=True)[1]
        self.web = self.root / 'tokens.mjs'
        emit_web_module(self.graph, self.web)
        fill = [{'type': 'SOLID', 'color': RED, 'boundVariables': {'color': alias('v:semantic')}}]
        tokens = [{'key': key, 'variable_id': identity, 'variable_name': names[key], 'type': 'COLOR', 'resolved': resolved['tokens'][key]}
                  for identity, key in (('v:raw', 'color.bookingCta'), ('v:semantic', 'color.action.primary'))]
        self.pairing = {'schema': graph_sync.RECEIPT, 'graph_sha256': resolved['graphSha256'], 'primitive_roots': resolved['primitiveRoots'],
            'declarations': graph['design_system']['components'], 'native_scope': {}, 'tokens': tokens,
            'web_module_sha256': hashlib.sha256(self.web.read_bytes()).hexdigest(),
            'web_proof': {'schema': 'figma-flow-graph-web-readback-v1', 'graph_sha256': resolved['graphSha256'],
                'observed_at': '2026-11-13T14:00:00Z', 'url': 'http://localhost:8769/sessions/1/',
                'components': [{'id': COMPONENT, 'selector': SELECTOR, 'graph_sha256': resolved['graphSha256'], 'properties': resolved['components'][COMPONENT]}]},
            'plan': {'file_key': 'fixture', 'page_id': '1:1', 'collection_id': 'c:1',
                'tokens': [{'key': row['key'], 'variable_name': row['variable_name']} for row in tokens],
                'components': [{'id': COMPONENT, 'properties': {'backgroundColor': 'color.action.primary'}, 'main_keys': ['1:5'], 'instance_keys': ['1:3', '1:4']}]}}
        self.readback = {'schema': 'figma-flow-graph-native-discovery-v1', 'fileKey': 'fixture', 'pageId': '1:1', 'allowed_page_ids': ['1:1'],
            'exported_at': '2026-11-13T15:00:00Z', 'nodes': [
                {'id': '1:2', 'type': 'FRAME', 'name': 'Workbench', 'semanticKey': 'workbench', 'parentId': '1:1'},
                {'id': '1:5', 'type': 'COMPONENT', 'semanticKey': 'button/main', 'parentId': '1:2', 'fills': fill}, text('1:6', '1:5', 'Reserve'),
                {'id': '1:3', 'type': 'INSTANCE', 'semanticKey': KEYS[0], 'parentId': '1:2', 'mainComponentId': '1:5', 'fills': fill}, text('1:7', '1:3', '예약 내용 확인'),
                {'id': '1:4', 'type': 'INSTANCE', 'semanticKey': KEYS[1], 'parentId': '1:2', 'mainComponentId': '1:5', 'fills': fill}, text('1:8', '1:4', '로그인하고 예약하기')],
            'collections': [{'id': 'c:1', 'name': 'Tokens', 'modes': [{'modeId': 'm:1', 'name': 'Default'}]}],
            'variables': [{'id': 'v:raw', 'name': names['color.bookingCta'], 'variableCollectionId': 'c:1', 'resolvedType': 'COLOR', 'valuesByMode': {'m:1': RED}},
                          {'id': 'v:semantic', 'name': names['color.action.primary'], 'variableCollectionId': 'c:1', 'resolvedType': 'COLOR', 'valuesByMode': {'m:1': alias('v:raw')}}]}
        self.planning = {'schema': 1, 'policyId': 'POLICY-1', 'currentGraphSha256': graph.source_sha256, 'reviewDecision': 'approved',
            'directScreens': [{'id': 'S', 'title': 'Session', 'relation': 'governs'}],
            'acceptance': [{'id': 'AC-1', 'title': 'Only once', 'status': 'passed'}], 'tests': [{'id': 'T-1', 'title': 'Twice', 'status': 'planned'}]}

    def save(self, name, value):
        path = self.root / name
        path.write_text(json.dumps(value, ensure_ascii=False))
        return path

    def report(self, readback=None, pairing=None, **options):
        return handoff.component_scope_report(readback or self.readback, self.graph, self.save('pairing.json', pairing or self.pairing), COMPONENT, **options)

    def run_cli(self, *extra, out='pack', readback=None, base=('--offline-pack', '--confirm-included-text')):
        self.save('pairing.json', self.pairing)
        paired = ('--graph-sync-graph', str(self.graph), '--graph-sync-pairing', str(self.root / 'pairing.json'), '--web-module', str(self.web)) if '--offline-pack' in base else ()
        return subprocess.run([sys.executable, '-B', str(ROOT / 'tools/native_handoff.py'), '--readback', str(self.save('readback.json', readback or self.readback)),
            '--out', str(self.root / out), *base, *paired, *extra], capture_output=True, text=True)

    def test_the_pack_joins_the_graph_field_the_native_getters_and_the_browser_proof(self):
        run = self.run_cli('--component-key', COMPONENT, '--planning-report', str(self.save('planning.json', self.planning)), '--revision', 'r7')
        self.assertEqual(run.returncode, 0, run.stderr)
        pack = json.loads((self.root / 'pack/handoff.json').read_text())
        scope, provenance = pack['report']['component_scope'], pack['provenance']
        self.assertEqual(scope['sync_fields'], [{'field': 'backgroundColor', 'token_key': 'color.action.primary', 'native_getter': RED,
                                                 'browser_computed': scope['sync_fields'][0]['browser_computed'], 'status': 'matched'}])
        self.assertEqual([row['label']['characters'] for row in scope['instances']], ['예약 내용 확인', '로그인하고 예약하기'])
        self.assertEqual((scope['text_comparison']['status'], scope['planning_context']['freshness']), ('matched', 'current'))
        self.assertEqual(scope['graph_context']['action']['web_action'], KEYS[0])
        self.assertEqual(provenance['selected_scope'], {'kind': 'component', 'component_key': COMPONENT, 'frame_id': '1:2', 'main_id': '1:5', 'instance_ids': ['1:3', '1:4']})
        self.assertEqual((provenance['contract_sha256'], provenance['revision_status'], provenance['graph_sync']['instance_ids']), (None, 'claimed-unverified', ['1:3', '1:4']))
        spec = (self.root / 'pack/screen-spec.md').read_text()
        for part in ('fixture?node-id=1-5', '`backgroundColor` → `color.action.primary`: **matched**', 'POLICY-1', '`AC-1` (passed)', '`T-1` (planned)', '상태: **matched**'):
            self.assertIn(part, spec)
        self.assertIn('component_scope', json.loads((self.root / 'pack/screen-spec.json').read_text()))

    def test_a_plan_of_an_older_graph_stays_labelled_stale(self):
        planning = {**self.planning, 'currentGraphSha256': '0' * 64}
        self.assertEqual(self.report(planning_report_path=self.save('planning.json', planning))['component_scope']['planning_context']['freshness'], 'stale')
        with self.assertRaisesRegex(ValueError, 'evidence-backed G2 policy impact report'):
            self.report(planning_report_path=self.save('planning.json', {'schema': 1}))

    def test_a_changed_native_scene_is_refused_with_its_reason(self):
        def edit(identity, **fields):
            return lambda raw, _: next(row for rows in (raw['nodes'], raw['variables'], raw['collections']) for row in rows if row['id'] == identity).update(fields)
        cases = (
            ('full selected-page native discovery', lambda raw, _: raw.update(allowed_page_ids=['1:1', '2:2'])),
            ('differs from the current graph pairing file/page', lambda raw, _: raw.update(fileKey='other')),
            ('local main getter is missing or changed', edit('1:5', semanticKey='renamed')),
            ('observed visible workbench frame', edit('1:2', visible=False)),
            ('missing, misplaced, or detached from the local main: ' + KEYS[1], edit('1:4', mainComponentId='1:9')),
            ('one observed visible text layer: ' + KEYS[0], edit('1:7', parentId='1:2')),
            ('main requires one observed text layer', edit('1:6', parentId='1:2')),
            ('native color collection is missing', lambda raw, _: raw.update(collections=[])),
            ('must have one actual mode', edit('c:1', modes=[])),
            ('missing from its actual collection', edit('v:raw', variableCollectionId='c:2')),
            ('Missing or cyclic actual graph variable alias', edit('v:raw', valuesByMode={'m:1': alias('v:semantic')})),
            ('Missing or invalid actual native variable value: v:raw', edit('v:raw', valuesByMode={'m:1': 'red'})),
            ('fill is not bound to its paired semantic graph token', edit('1:5', fills=[{'type': 'SOLID', 'color': RED}])),
            ('one actual local main and two observed instances', lambda _, pairing: pairing['plan']['components'][0].update(instance_keys=['1:3'])),
            ('pairing component topology changed', lambda _, pairing: pairing['plan'].update(components=[])),
        )
        for message, change in cases:
            with self.subTest(message):
                readback, pairing = copy.deepcopy((self.readback, self.pairing))
                change(readback, pairing)
                with self.assertRaisesRegex(ValueError, message.replace('/', '.')):
                    self.report(readback, pairing)
        with self.assertRaisesRegex(ValueError, 'absent from the current graph'):
            handoff.component_scope_report(self.readback, self.graph, self.save('pairing.json', self.pairing), 'button.other')

    def test_different_copy_and_color_are_reported_not_hidden(self):
        readback = copy.deepcopy(self.readback)
        readback['nodes'][1]['fills'] = [{**readback['nodes'][1]['fills'][0], 'color': {'r': 0, 'g': 0, 'b': 1}}]
        readback['nodes'][4]['characters'] = '예약하기'
        scope = self.report(readback)['component_scope']
        self.assertEqual((scope['sync_fields'][0]['status'], scope['text_comparison']['status']), ('mismatch', 'differs'))
        self.assertIn('**mismatch**', handoff.component_markdown({'component_scope': scope}))
        # The pack itself is refused, because the main getter no longer equals the paired token.
        run = self.run_cli('--component-key', COMPONENT, readback=readback)
        self.assertEqual(run.returncode, 2)
        self.assertIn('Paired CTA main/instance getter differs from its graph token: 1:5', run.stderr)
        self.assertFalse((self.root / 'pack').exists())

    def test_the_command_refuses_unclear_or_contradicting_options(self):
        pack = ('--offline-pack', '--confirm-included-text')
        for message, base, extra, readback in (
                ('--confirm-included-text requires --offline-pack', ('--confirm-included-text',), (), None),
                ('--component-key requires --offline-pack', (), ('--component-key', COMPONENT), None),
                ('graph_sync pairing inputs require --offline-pack', (), ('--web-module', str(self.web)), None),
                ('a screen --contract or --component-key is required', (), (), None),
                ('choose either --component-key or a screen --contract', pack, ('--component-key', COMPONENT, '--contract', 'x.json'), None),
                ('native handoff blocked', pack, ('--component-key', 'button.other'), None),
                ('must be 64 hexadecimal characters', pack, ('--component-key', COMPONENT, '--graph-sha256', 'abc'), None),
                ('differs from the current graph_sync pairing', pack, ('--component-key', COMPONENT, '--graph-sha256', '0' * 64), None),
                ('differs from the graph SHA observed in native readback', pack, ('--component-key', COMPONENT), {**self.readback, 'graphSSOT': {'graph_sha256': '0' * 64}}),
                ('Supplied revision differs', pack, ('--component-key', COMPONENT, '--revision', 'r2'), {**self.readback, 'revision': 'r1'})):
            with self.subTest(message):
                run = self.run_cli(*extra, base=base, readback=readback)
                self.assertEqual(run.returncode, 2)
                self.assertIn(message, run.stderr)
                self.assertFalse((self.root / 'pack').exists())

    def test_the_source_labels_come_only_from_the_approved_templates(self):
        self.assertEqual(handoff.little_hands_source_labels(None, KEYS)['status'], 'unavailable')
        for source, reason in (('../../../README.md', 'outside the approved'), ('../templates/missing.html', 'template is unavailable')):
            self.assertIn(reason, handoff.little_hands_source_labels({'source': source}, KEYS)['reason'])
            self.assertEqual(handoff._little_hands_template_copy({'source': source}, [])['status'], 'unavailable')


if __name__ == '__main__':
    unittest.main()
