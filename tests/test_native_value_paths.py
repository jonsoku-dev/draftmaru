"""Tests for fixed native value paths and privacy-safe evidence normalization."""
import contextlib
from copy import deepcopy
from datetime import datetime, timezone
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'skills/figma-flow/scripts'))
import api_priority
import native_value_paths as values
from graph import validate_graph
from review_api_coverage import observed_member_evidence


class NativeValuePathTests(unittest.TestCase):
    def test_catalog_uses_exact_pinned_types_and_fixed_routes(self):
        catalog = values.load_api_catalog()
        policy = json.loads(values.POLICY.read_bytes())
        values._validate_catalog(catalog, policy)
        graph, report = values.build_graph()
        errors, _warnings = validate_graph(graph)
        self.assertEqual(errors, [])
        self.assertEqual(report['declaration_ref'], catalog['source']['ref'])
        self.assertEqual(report['candidate_members'], len(report['candidates']))
        self.assertGreater(report['union_branches'], 0)
        self.assertIn('GRID', next(branch for route in policy['routes'] if route['id'] == 'layout-grid-rows-columns'
                                   for union in route['unions'].values() for branch in union['branches']
                                   if branch['tag'] == 'GRID')['tag'])

    def test_catalog_rejects_an_unpinned_member_and_unknown_union_tag(self):
        catalog = values.load_api_catalog()
        policy = json.loads(values.POLICY.read_bytes())
        invalid_member = deepcopy(policy)
        invalid_member['routes'][0]['owners']['Reaction'].append('arbitraryGetter')
        with self.assertRaisesRegex(ValueError, 'pinned PropertySignature'):
            values._validate_catalog(catalog, invalid_member)
        invalid_tag = deepcopy(policy)
        invalid_tag['routes'][0]['unions']['Transition']['branches'][0]['tag'] = 'ARBITRARY'
        with self.assertRaisesRegex(ValueError, 'does not declare discriminant'):
            values._validate_catalog(catalog, invalid_tag)

    def test_prior_success_exclusion_does_not_count_the_same_member_twice(self):
        _graph, report = values.build_graph()
        candidate = next(row for row in report['candidates'] if row['owner'] == 'NoiseEffectBase' and row['name'] == 'density')
        receipt = {'schema': 'figma-flow-service-inspection-receipt-v1', 'graph_sha256': 'a' * 64,
                   'observed_at': '2026-11-14T00:00:00Z', 'specimen_id': 'local-only', 'reused': True,
                   'observations': [{'id': candidate['member_id'], 'status': 'success', 'shape': 'number'}]}
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'service.json'
            path.write_text(json.dumps(receipt))
            _next_graph, updated = values.build_graph(receipts=[path])
        self.assertEqual(updated['candidate_members'], report['candidate_members'] - 1)
        self.assertIn(candidate['member_id'], {row['member_id'] for row in updated['already_observed']})

    def _synthetic_receipt(self, plan, policy, member):
        unions = {}
        for route in policy['routes']:
            for name, spec in route['unions'].items():
                unions[name] = {'observed': []}
        scenarios = [{'route': route['id'], 'status': 'created', 'assignments_attempted': 1,
                      'assignments_succeeded': 1, 'assignments_failed': 0, 'readback_objects': 1}
                     for route in policy['routes']]
        return {'schema': 'figma-flow-native-value-observation-v2',
                'graph_sha256': plan['graph_sha256'], 'policy_sha256': plan['policy_sha256'],
                'api_source_ref': plan['api_source_ref'], 'observed_at': datetime.now(timezone.utc).isoformat(),
                'getter_counts': {'success': 1, 'unavailable': 0, 'runtime_error': 0, 'unsupported': 0},
                'scenarios': scenarios,
                'observations': [{'member_id': member['member_id'], 'owner': member['owner'],
                    'name': member['name'], 'route': member['route'], 'status': 'success',
                    'value': {'value': 0.25}}],
                'union_coverage': unions}

    def test_normalized_observation_graph_survives_default_overlay_join(self):
        graph, report = values.build_graph()
        policy = json.loads(values.POLICY.read_bytes())
        member = next(row for row in report['candidates'] if row['owner'] == 'NoiseEffectBase' and row['name'] == 'density')
        plan = {'graph_sha256': report['graph_sha256'], 'policy_sha256': report['policy_sha256'],
                'api_source_ref': report['declaration_ref'], 'candidate_members': report['candidates']}
        receipt = self._synthetic_receipt(plan, policy, member)
        with tempfile.TemporaryDirectory() as folder:
            receipt_path = Path(folder) / 'receipt.json'
            plan_path = Path(folder) / 'plan.json'
            receipt_path.write_text(json.dumps(receipt))
            plan_path.write_text(json.dumps(plan))
            overlay, result = values.build_observation_graph(receipt_path, plan_path)
        audit = json.loads(values.API_AUDIT.read_bytes())
        member_evidence = observed_member_evidence(audit, overlay, require_receipts=True)
        self.assertIn(member['member_id'], member_evidence)
        combined = api_priority.build(overlays=[overlay], include_public_overlays=True)
        row = next(item for item in combined['rows'] if item['api_member_id'] == member['member_id'])
        self.assertEqual(row['evidence_status'], 'observed-in-observation-graph')
        self.assertEqual(result['successful_fields'], 1)
        self.assertEqual(result['new_audited_members'], 1)

    def test_normalizer_rejects_user_identifiers_and_raw_text(self):
        graph, report = values.build_graph()
        policy = json.loads(values.POLICY.read_bytes())
        member = next(row for row in report['candidates'] if row['owner'] == 'NoiseEffectBase' and row['name'] == 'density')
        plan = {'graph_sha256': report['graph_sha256'], 'policy_sha256': report['policy_sha256'],
                'api_source_ref': report['declaration_ref'], 'candidate_members': report['candidates']}
        receipt = self._synthetic_receipt(plan, policy, member)
        with tempfile.TemporaryDirectory() as folder:
            receipt_path = Path(folder) / 'receipt.json'
            plan_path = Path(folder) / 'plan.json'
            plan_path.write_text(json.dumps(plan))
            receipt['fileKey'] = 'private-key'
            receipt_path.write_text(json.dumps(receipt))
            with self.assertRaisesRegex(ValueError, 'unapproved fields'):
                values.build_observation_graph(receipt_path, plan_path)
            receipt.pop('fileKey')
            receipt['observations'][0]['value'] = 'PRIVATE USER TEXT'
            receipt_path.write_text(json.dumps(receipt))
            with self.assertRaisesRegex(ValueError, 'enum|identifiers|text'):
                values.build_observation_graph(receipt_path, plan_path)

    def test_public_live_value_overlay_matches_the_pinned_audit(self):
        overlay_path = ROOT / 'specs/design-inspection/value-observations.json'
        overlay = json.loads(overlay_path.read_bytes())
        audit = json.loads(values.API_AUDIT.read_bytes())
        evidence = observed_member_evidence(audit, overlay, require_receipts=True)
        priority = api_priority.build(include_public_overlays=True)
        observed = {row['api_member_id'] for row in priority['rows']
                    if row['evidence_status'] in ('observed', 'observed-in-observation-graph')}
        self.assertTrue(evidence)
        self.assertTrue(set(evidence) <= observed)
        self.assertEqual(overlay['nodes'][0]['source'], '../../docs/native-api-probe.md')

    def test_private_runner_reuses_exact_scope_without_printing_it(self):
        private_root = ROOT / '.figma-flow'
        private_root.mkdir(mode=0o700, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=private_root) as folder:
            root = Path(folder)
            scope = {'schema': 'figma-flow-native-value-path-plan-v1', 'file': 'private-file',
                     'page': '88:1', 'plugin_id': '123456'}
            scope_path = root / 'scope.json'
            scope_path.write_text(json.dumps(scope))
            audit = json.loads(values.API_AUDIT.read_bytes())
            plugin_member = next(row['key'] for row in audit['members']
                                 if row['owner'] == 'VariablesAPI' and row['name'] == 'getLocalVariableCollectionsAsync')
            service = {'schema': 'figma-flow-service-inspection-receipt-v1', 'graph_sha256': 'c' * 64,
                       'observations': [{'id': plugin_member, 'status': 'success', 'shape': 'array'}]}
            service_path = root / 'service.json'
            service_path.write_text(json.dumps(service))
            destination = root / 'private-bundle'
            result = values.prepare(destination, service_receipt=service_path, scope_plan=scope_path)
            plan = json.loads((destination / 'plan.json').read_bytes())
            self.assertEqual((plan['file'], plan['page'], plan['plugin_id']), ('private-file', '88:1', '123456'))
            self.assertEqual(plan['capabilities']['getLocalVariableCollectionsAsync'], True)
            self.assertEqual(Path(result['output']), destination)
            self.assertEqual(destination.stat().st_mode & 0o777, 0o700)
            self.assertEqual((destination / 'code.js').stat().st_mode & 0o777, 0o600)
            self.assertEqual(json.loads((destination / 'manifest.json').read_bytes())['networkAccess']['allowedDomains'], ['none'])


class ValuePathRefusalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog, cls.policy = values.load_api_catalog(), json.loads(values.POLICY.read_bytes())
        cls.graph, cls.report = values.build_graph()

    def setUp(self):
        private_root = ROOT / '.figma-flow'
        private_root.mkdir(mode=0o700, exist_ok=True)
        folder = tempfile.TemporaryDirectory(dir=private_root)
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        member = next(row for row in self.report['candidates'] if row['name'] == 'density')
        self.plan = {'graph_sha256': self.report['graph_sha256'], 'policy_sha256': self.report['policy_sha256'], 'api_source_ref': self.report['declaration_ref'], 'candidate_members': self.report['candidates']}
        self.receipt = NativeValuePathTests._synthetic_receipt(self, self.plan, self.policy, member)
        self.member = member

    def save(self, name, value):
        path = self.root / name
        path.write_text(value if isinstance(value, str) else json.dumps(value))
        return path

    def cli(self, *args):
        output, errors = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            try:
                values.main([str(arg) for arg in args])
            except SystemExit as stop:
                return stop.code, errors.getvalue()
        return 0, json.loads(output.getvalue())

    def test_a_catalogue_with_an_unpinned_route_is_refused(self):
        def route(**fields):
            return lambda policy: policy['routes'][0].update(fields)

        def source(**fields):
            return lambda policy: policy['routes'][0]['source'].update(fields)

        def branch(**fields):
            return lambda policy: policy['routes'][0]['unions']['Transition']['branches'][0].update(fields)
        for message, change in (
                ('Unsupported native value path', lambda policy: policy.update(schema='x')), ('Unexpected native value path', lambda policy: policy.update(extra=1)), ('one to sixteen fixed routes', lambda policy: policy.update(routes=[])),
                ('Invalid or duplicate fixed value path route', route(id='Bad ID')), ('one exact typed getter source', source(many='yes')), ('does not return', source(target='Effect')),
                ('Invalid owned fixture label', route(fixture='X')), ('Expected typed owner fields', route(owners=[])), ('unique fixed field list', lambda policy: policy['routes'][0]['owners'].update(Reaction=[])),
                ('Expected one pinned declaration for Nothing, found 0', lambda policy: policy['routes'][0]['owners'].update(Nothing=['a'])), ('explicit discriminated unions', route(unions=[])),
                ('discriminator and fixed branches', lambda policy: policy['routes'][0]['unions'].update(Transition={})), ('must be a pinned type alias', lambda policy: policy['routes'][0]['unions'].update(FrameNode={'discriminator': 'type', 'branches': []})),
                ('one to 32 fixed branches', lambda policy: policy['routes'][0]['unions']['Transition'].update(branches=[])), ('Invalid or duplicate branch', branch(tag='')), ('need one exact audit member', branch(previouslyObserved=True, evidenceMember=None)),
                ('Invalid fixed fields', branch(fields=['type', 'type'])), ('absent from the pinned declaration', branch(fields=['speed']))):
            with self.subTest(message):
                policy = deepcopy(self.policy)
                change(policy)
                with self.assertRaisesRegex(ValueError, message):
                    values._validate_catalog(self.catalog, policy)

    def test_a_receipt_that_does_not_match_its_plan_is_refused(self):
        scenario = self.receipt['scenarios'][0]
        union = next(iter(self.receipt['union_coverage']))
        for message, change in (
                ('graph hash does not match', {'graph_sha256': 'x'}), ('policy or API declaration', {'policy_sha256': 'x'}), ('timezone-aware', {'observed_at': '2026-11-14T00:00:00'}), ('300-field bound', {'observations': {}}),
                ('unapproved member observation', {'observations': [{}]}), ('not a unique pinned candidate', {'observations': self.receipt['observations'] * 2}), ('drifted from the plan', {'observations': [{**self.receipt['observations'][0], 'owner': 'Else'}]}),
                ('fixed route labels', {'scenarios': [scenario, scenario]}), ('counts do not reconcile', {'scenarios': [{**scenario, 'assignments_failed': 3}]}), ('match the fixed discriminant catalog', {'union_coverage': {}}),
                (f'Invalid observed branches for {union}', {'union_coverage': {**self.receipt['union_coverage'], union: {'observed': ['NEW']}}}), ('getter counts do not match', {'getter_counts': {'success': 2, 'unavailable': 0, 'runtime_error': 0, 'unsupported': 0}})):
            with self.subTest(message), self.assertRaisesRegex(ValueError, message):
                values._safe_receipt({**self.receipt, **change}, self.plan, self.policy)
        deep = []
        for _ in range(9):
            deep = [deep]
        for message, value in (('nesting bound', deep), ('finite and bounded', float('nan')), ('item bound', [0] * 17), ('shape bound', {'a b': 1}), ('unsupported projected value', {1})):
            with self.subTest(message), self.assertRaisesRegex(ValueError, message):
                values._validate_projected_value(value)
        values._validate_projected_value({'visible': True, 'blend': 'NORMAL', 'stops': [0, 1.5, None]})
        self.receipt['observations'][0]['status'] = 'unavailable'
        self.receipt['getter_counts'] = {'success': 0, 'unavailable': 1, 'runtime_error': 0, 'unsupported': 0}
        with self.assertRaisesRegex(ValueError, 'At least one audited native getter'):
            values.build_observation_graph(self.save('receipt.json', self.receipt), self.save('plan.json', self.plan))

    def test_only_known_receipts_remove_a_member_from_the_open_list(self):
        probe = self.save('probe.json', {'schema': 'figma-flow-graph-native-discovery-v1', 'api_probe': {'observations': [{'status': 'success', 'api_member_id': self.member['member_id']}, {'status': 'success', 'api_member_id': 'unknown'}]}})
        _graph, report = values.build_graph(receipts=[probe])
        self.assertEqual(report['candidate_members'], self.report['candidate_members'] - 1)
        for message, value in (('no bounded observations', {'schema': 'figma-flow-service-inspection-receipt-v1'}), ('no bounded property observations', {'schema': 'figma-flow-graph-native-discovery-v1'}), ('Use a validated API observation graph', {'schema': 'x'}), ('one MB bound', ' ' * 1_000_001)):
            with self.subTest(message), self.assertRaisesRegex(ValueError, message):
                values.build_graph(receipts=[self.save('bad.json', value)])

    def test_the_commands_build_prepare_and_normalize_inside_the_private_folder(self):
        code, summary = self.cli('build', '--out', self.root / 'new/graph.json')
        self.assertEqual((code, summary['graph_sha256'], json.loads((self.root / 'new/graph.json').read_text())), (0, self.report['graph_sha256'], self.graph))
        self.assertNotIn('candidates', summary)
        with tempfile.TemporaryDirectory() as outside:
            for target in (self.root / 'new/graph.json', Path(outside) / 'graph.json'):
                code, error = self.cli('build', '--out', target)
                self.assertEqual((code, 'non-symlink file under .figma-flow/' in error), (2, True))
        code, summary = self.cli('normalize', '--receipt', self.save('receipt.json', self.receipt), '--plan', self.save('plan.json', self.plan), '--out', self.root / 'observed.json')
        self.assertEqual((code, summary['successful_fields'], json.loads((self.root / 'observed.json').read_text())['nodes'][0]['status']), (0, 1, 'observed'))

        service = self.save('service.json', {'schema': 'figma-flow-service-inspection-receipt-v1', 'graph_sha256': 'c' * 64, 'observations': []})
        scope = ('--file-key', 'private-file', '--page-id', '88:1', '--plugin-id', '123456')
        code, summary = self.cli('prepare', *scope, '--service-receipt', service, '--out', self.root / 'bundle')
        self.assertEqual((code, json.loads((self.root / 'bundle/manifest.json').read_text())['id'], summary['output']), (0, '123456', str((self.root / 'bundle').resolve())))
        self.assertNotIn('private-file', json.dumps(summary))
        plan = self.root / 'bundle/plan.json'
        for message, args in (
                ('valid Design file key', ('--service-receipt', service)), ('either --scope-plan or explicit', (*scope, '--scope-plan', plan, '--service-receipt', service)), ('previously generated private value-path plan', ('--scope-plan', service, '--service-receipt', service)),
                ('Scope plan exceeds the one MB', ('--scope-plan', self.save('big.json', ' ' * 1_000_001), '--service-receipt', service)), ('Service receipt exceeds the one MB', (*scope, '--service-receipt', self.root / 'big.json')),
                ('validated service inspection receipt', (*scope, '--service-receipt', plan)), ('new, non-symlink output directory', ('--scope-plan', plan, '--service-receipt', service))):
            with self.subTest(message):
                code, error = self.cli('prepare', *args, '--out', self.root / 'bundle')
                self.assertEqual((code, message in error), (2, True), error)


if __name__ == '__main__':
    unittest.main()
