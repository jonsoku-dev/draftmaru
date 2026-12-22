from contextlib import nullcontext, redirect_stderr, redirect_stdout
import copy
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))

import graph_governance as gate


class ContractConfigTests(unittest.TestCase):
    def test_named_contract_uses_private_config_and_preserves_tap(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tests = root / 'tests'
            tests.mkdir()
            parent = root / 'parent-config'
            parent.mkdir(mode=0o700)
            trace = root / 'child.json'
            script = tests / 'contract.cjs'
            with patch.dict(os.environ, XDG_CONFIG_HOME=str(parent)):
                for expected in ('passed', 'incomplete'):
                    script.write_text("const fs = require('node:fs'); require('node:test')('named case', () => {"
                                      "const p = process.env.XDG_CONFIG_HOME;"
                                      f"fs.writeFileSync({json.dumps(str(trace))}, JSON.stringify([p, fs.statSync(p).mode & 0o777]));"
                                      + ("throw Error('synthetic failure');" if expected == 'incomplete' else "")
                                      + "});")
                    proof = gate.contract_proof(root, {'tests/contract.cjs': ['named case']})
                    self.assertEqual(proof['status'], expected)
                    child, mode = json.loads(trace.read_bytes())
                    self.assertNotEqual(Path(child), parent, 'named Node contract must isolate child XDG')
                    self.assertEqual(mode, 0o700)
                    self.assertFalse(Path(child).exists())
                    self.assertEqual(list(parent.iterdir()), [])


class PanelGovernanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.policy = gate.read_json(ROOT / gate.POLICY)
        cls.graph = gate.bind_graph(gate.read_json(ROOT / gate.GRAPH), cls.policy)
        cls.observed = gate.observe(ROOT, cls.graph, cls.policy)

    def structure(self, graph, observed):
        return gate.structure(graph, self.policy['panelBoundaries'], observed)

    def test_runtime_agreement_separates_bindings_and_usage(self):
        bindings, findings = self.structure(self.graph, self.observed)
        self.assertTrue(bindings)
        self.assertTrue(all(row['status'] == 'bound' for row in bindings))
        self.assertTrue(any(row['status'] == 'agrees' and row['rule'] == 'declared-relationship' and
                            row['evidence'][0]['line'] > 0 for row in findings))
        self.assertTrue(all(row['status'] == 'agrees' for row in findings))
        self.assertTrue(any(row['status'] == 'used' for row in self.observed['usage']))
        self.assertEqual([], gate.usage_findings(self.graph, self.observed))

    def test_required_adapter_import_cannot_be_replaced_with_reexport_or_dynamic_import(self):
        observation = copy.deepcopy(self.observed)
        for edge in observation['edges']:
            if edge.get('specifier') == './reviewTransport.mjs':
                edge['mode'] = 'dynamic'
                edge['type'] = 'REEXPORTS'
        findings = self.structure(self.graph, observation)[1]
        self.assertTrue(any(row['status'] == 'missing' and row.get('target') == 'panel-review-view'
                            for row in findings))

    def test_forbidden_glob_unbound_module_and_unresolved_call_target(self):
        graph = copy.deepcopy(self.graph)
        graph['nodes'].extend([
            {'id': 'all-views', 'kind': 'implementation', 'paths': ['panel-ui/src/**/ReviewPanel.jsx'], 'status': 'active'},
            {'id': 'missing-view', 'kind': 'implementation', 'paths': ['panel-ui/src/missing.jsx'], 'status': 'active'},
            {'id': 'future-view', 'kind': 'implementation', 'paths': ['panel-ui/src/future.jsx'], 'status': 'planned'},
        ])
        graph['relations'].extend([
            {'from': 'all-views', 'to': 'panel-review-transport', 'type': 'IMPORTS', 'state': 'forbidden'},
            {'from': 'panel-review-transport', 'to': 'missing-view', 'type': 'CALLS', 'state': 'required'},
            {'from': 'future-view', 'to': 'panel-review-transport', 'type': 'IMPORTS', 'state': 'required'},
        ])
        findings = self.structure(graph, self.observed)[1]
        self.assertIn(('all-views', 'prohibited'), [(row.get('target'), row['status']) for row in findings])
        self.assertIn(('missing-view', 'unbound'), [(row.get('target'), row['status']) for row in findings])
        self.assertTrue(any(row['status'] == 'unknown' and row['rule'] == 'relation-target-resolution' for row in findings))
        self.assertFalse(any(row.get('target') == 'future-view' for row in findings))

    def test_new_unused_candidate_and_unknown_require_distinct_actions(self):
        observation = {
            'nodes': [{'path': 'a', 'sha256': 'a' * 64}, {'path': 'b', 'sha256': 'b' * 64},
                      {'path': 'external', 'sha256': 'e' * 64}],
            'usage': [{'path': 'a', 'status': 'unused-candidate'},
                      {'path': 'b', 'status': 'unknown'},
                      {'path': 'external', 'status': 'external',
                       'evidence': {'path': ['external'], 'modes': [], 'consumer': 'report.py'}}],
            'edges': [],
            'externalEvidence': [{'path': 'external', 'consumer': 'report.py', 'certainty': 'extracted'}],
        }
        rows = gate.usage_findings(self.graph, observation)
        self.assertEqual([('a', 'needs-review'), ('b', 'unknown')], [(row['path'], row['status']) for row in rows])
        graph = {**self.graph, 'dispositions': [
            {'path': 'a', 'sha256': 'a' * 64, 'reason': 'external documentation example',
             'approval': 'maintainer example', 'reviewCondition': 'when the source changes'}
        ]}
        self.assertEqual(['b'], [row['path'] for row in gate.usage_findings(graph, observation)])
        observation['nodes'][0]['sha256'] = 'c' * 64
        self.assertEqual(['unused-module', 'usage-evidence', 'stale-disposition'],
                         [row['rule'] for row in gate.usage_findings(graph, observation)])

    def test_an_import_without_use_does_not_satisfy_the_required_call(self):
        observation = copy.deepcopy(self.observed)
        observation['edges'] = [edge for edge in observation['edges'] if edge.get('targetSymbol') != 'postDraftReceipt']
        self.assertTrue(any(row['relation']['type'] == 'CALLS' and row['status'] == 'missing'
                            for row in self.structure(self.graph, observation)[1] if 'relation' in row))

    def test_usage_receipt_rejects_omitted_duplicate_and_unknown_results(self):
        cases = [
            [],
            [*self.observed['usage'], self.observed['usage'][0]],
            [{**row, 'status': 'indeterminate'} for row in self.observed['usage']],
            [{key: value for key, value in row.items() if key != 'evidence'} for row in self.observed['usage']],
            [{**row, 'evidence': {'path': [row['path']], 'modes': []}} for row in self.observed['usage']],
        ]
        for usage in cases:
            with self.subTest(count=len(usage)), self.assertRaises(ValueError):
                gate.usage_findings(self.graph, {**self.observed, 'usage': usage})

    def test_contract_case_cannot_move_to_a_different_file(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            (root / 'original.cjs').write_text("require('node:test')('leftover check', () => {});")
            (root / 'other.cjs').write_text("require('node:test')('required proof', () => {});")
            report = gate.contract_proof(root, {'original.cjs': ['required proof'], 'other.cjs': ['required proof']})
            self.assertEqual('incomplete', report['status'])
            self.assertEqual(['required proof'], report['suites']['original.cjs']['missingCases'])
            self.assertEqual('passed', report['suites']['other.cjs']['status'])

    def test_contract_proof_preserves_suite_order_under_concurrent_completion(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            (root / 'slow.cjs').write_text(
                "require('node:test')('slow proof', async () => { await new Promise((r) => setTimeout(r, 60)); });"
            )
            (root / 'fast.cjs').write_text("require('node:test')('fast proof', () => {});")
            report = gate.contract_proof(root, {'slow.cjs': ['slow proof'], 'fast.cjs': ['fast proof']})
            self.assertEqual('passed', report['status'])
            self.assertEqual(['slow.cjs', 'fast.cjs'], list(report['suites']))

    def test_snapshot_hashes_regular_executable_and_symlink_entries_deterministically(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            env = {**os.environ, 'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_CONFIG_NOSYSTEM': '1'}
            subprocess.run(['git', '-C', scratch, 'init', '-q'], check=True, capture_output=True, env=env)
            (root / 'panel-ui/src').mkdir(parents=True)
            (root / 'panel-ui/src/a.js').write_bytes(b'export const a = 1;\n')
            script = root / 'panel-ui/src/run.js'
            script.write_bytes(b'export const b = 2;\n')
            script.chmod(0o755)
            os.symlink('missing-target.js', root / 'panel-ui/src/broken.js')
            graph = {'nodes': [{'paths': ['panel-ui/src/**']}]}
            first = gate.snapshot(root, graph)
            second = gate.snapshot(root, graph)
            self.assertEqual(first, second)
            self.assertEqual(first['paths'], 3)
            script.chmod(0o644)
            third = gate.snapshot(root, graph)
            self.assertNotEqual(third['sha256'], first['sha256'])

    def test_required_stages_and_tap_cannot_omit_or_skip_evidence(self):
        stages = {stage: {'status': 'passed', 'evidence': {'present': True}} for stage in gate.STAGES}
        self.assertEqual('passed', gate.aggregate(stages))
        for stage in gate.STAGES:
            with self.subTest(stage=stage):
                self.assertEqual('incomplete', gate.aggregate(
                    {key: result for key, result in stages.items() if key != stage}))
                self.assertEqual('incomplete', gate.aggregate(
                    {**stages, stage: {'status': 'passed', 'evidence': {}}}))
        tap = '\n'.join(['# tests 1', '# pass 1', '# fail 0', '# skipped 0', '# cancelled 0', '# todo 0'])
        self.assertEqual('passed', gate.tap_proof(tap, 0)['status'])
        self.assertEqual('incomplete', gate.tap_proof(tap.replace('# skipped 0', '# skipped 1'), 0)['status'])
        self.assertEqual('incomplete', gate.tap_proof('no report', 0)['status'])
        self.assertEqual(['required case'], gate.tap_proof(tap, 0, ['required case'])['missingCases'])
        self.assertEqual('failed', gate.tap_proof(tap, 1)['status'])

    def test_a_package_upgrade_is_known_evidence_but_a_stray_install_is_not(self):
        manifest = 'panel-ui/node_modules/react/package.json'
        with tempfile.TemporaryDirectory() as tmp:
            trees = {name: Path(tmp, name) for name in ('base', 'current')}
            for name, version in (('base', '1.0.0'), ('current', '1.1.0')):
                (trees[name] / 'panel-ui').mkdir(parents=True)
                (trees[name] / 'panel-ui/package.json').write_text(json.dumps({'dependencies': {'react': version}}))
            for installed, unknown in (('1.0.0', []), ('1.1.0', []), ('1.2.0', [manifest])):
                observed = {'findings': [], 'packages': [{'name': 'react', 'version': installed, 'manifest': manifest}]}
                with (self.subTest(installed=installed),
                      patch.object(gate, 'git', return_value=(ROOT / gate.POLICY).read_bytes()),
                      patch.object(gate, 'observe', return_value=observed),
                      patch.object(gate.graph_impact, 'panel_base_snapshot', return_value=nullcontext(trees['base']))):
                    report = gate.baseline_observation(trees['current'], 'base', self.graph, self.graph, self.observed,
                                                       ['panel-ui/package.json'])
                self.assertEqual([row['path'] for row in report['findings']], unknown)

    def test_policy_and_graph_declarations_are_checked_before_use(self):
        raw = gate.read_json(ROOT / gate.GRAPH)
        for change, reason in (
                (lambda g, p: p.update(entry='../app.jsx'), 'for entry'), (lambda g, p: p.update(networkApis=[]), 'for networkApis'),
                (lambda g, p: p.update(blockedPackages=['axios', 'axios']), 'for blockedPackages'),
                (lambda g, p: p.update(bridgeApi=''), 'native bridge API'),
                (lambda g, p: p['externalImports'].update({'a.mjs': ['./inside.mjs']}), 'external imports for a.mjs'),
                (lambda g, p: p['externalImports'].update({'a.mjs': ['../src/inside.mjs']}), 'external imports for a.mjs'),
                (lambda g, p: g['nodes'][0].update(action='guess'), 'No verification for action guess'),
                (lambda g, p: g['nodes'][0].update(binding='logOwner'), 'Unknown panel policy binding')):
            graph, policy = copy.deepcopy(raw), copy.deepcopy(self.policy)
            change(graph, policy['panelBoundaries'])
            with self.subTest(reason), self.assertRaisesRegex(ValueError, reason):
                gate.bind_graph(graph, policy)

    def test_a_possible_call_is_unknown_not_agreement(self):
        observation = copy.deepcopy(self.observed)
        for edge in observation['edges']:
            if edge.get('targetSymbol') == 'postDraftReceipt':
                edge['importCandidate'] = {'to': edge.pop('to'), 'targetSymbol': edge.pop('targetSymbol')}
        call = next(row for row in self.graph['relations'] if row.get('symbol') == 'postDraftReceipt')
        for state, words in (('required', 'before using it as evidence'), ('forbidden', 'possible prohibited')):
            graph = {**self.graph, 'relations': [{**call, 'state': state}]}
            row = next(row for row in self.structure(graph, observation)[1] if row.get('relation'))
            self.assertEqual(row['status'], 'unknown')
            self.assertIn(words, row['message'])

    def test_external_imports_need_a_contract_and_a_consumer(self):
        panel = copy.deepcopy(self.policy['panelBoundaries'])
        source, specs = next(iter(panel['externalImports'].items()))
        panel['externalImports'][source] = ['../../library/unused.json']
        observation = copy.deepcopy(self.observed)
        observation['findings'] = [{'rule': 'dynamic-import', 'path': 'panel-ui/src/app.jsx', 'location': {'line': 1}}]
        rows = gate.structure(self.graph, panel, observation)[1]
        found = {(row['status'], row['target']) for row in rows if row['rule'] == 'external-import'}
        self.assertIn(('prohibited', specs[0]), found)
        self.assertIn(('missing', '../../library/unused.json'), found)
        self.assertEqual([row['status'] for row in rows if row['rule'] == 'dynamic-import'], ['unknown'])

    def test_a_disposition_needs_a_reason_and_a_pinned_source(self):
        with self.assertRaisesRegex(ValueError, 'An unused disposition needs'):
            gate.usage_findings({**self.graph, 'dispositions': [{'path': 'a', 'sha256': 'a' * 64, 'reason': ' '}]}, self.observed)

    def test_observer_answers_are_checked(self):
        report = copy.deepcopy(self.observed)
        report['nodes'] = [row for row in report['nodes'] if not row['path'].endswith('app.jsx')]
        for reply, reason in ((subprocess.CompletedProcess([], 1, '', 'no entry'), 'Extract the observed panel Graph: no entry'),
                              (subprocess.CompletedProcess([], 0, '{}', ''), 'did not produce current source evidence'),
                              (subprocess.CompletedProcess([], 0, json.dumps(report), ''), 'omitted or duplicated')):
            with self.subTest(reason), patch.object(gate, 'run', return_value=reply), self.assertRaisesRegex(ValueError, reason):
                gate.observe(ROOT, self.graph, self.policy)


class SourceChangeTests(unittest.TestCase):
    """A small copy of the panel in its own Git repository, observed by the real extractor."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.root = Path(cls.tmp.name).resolve()
        skip = shutil.ignore_patterns('node_modules', '__pycache__')
        for name in ('panel-ui', 'vendor/acorn', 'library/panel-design', 'library/figma-profile', 'figma-bridge', 'specs/workspace-activity', 'docs/generated', 'tools',
                     'skills/figma-flow/scripts'):
            shutil.copytree(ROOT / name, cls.root / name, ignore=skip)
        for name in ('docs/maintenance-verification.md', '.gitignore', 'plugin.json', 'library/runtime-limits.json', 'library/schema-ids.json'):
            (cls.root / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, cls.root / name)
        (cls.root / 'tests').mkdir()
        (cls.root / 'tests/small.cjs').write_text("require('node:test')('small contract', () => {});")
        (cls.root / 'panel-ui/node_modules').symlink_to(ROOT / 'panel-ui/node_modules')
        (cls.root / '.git').mkdir()
        cls.git('init', '-q')
        (cls.root / '.git/info/exclude').write_text('node_modules\n')
        cls.git('add', '-A')
        cls.git('commit', '-qm', 'base')
        cls.policy = gate.read_json(cls.root / gate.POLICY)
        declared = json.loads((cls.root / gate.GRAPH).read_text())
        declared['contractTests'] = {'tests/small.cjs': ['small contract']}
        (cls.root / gate.GRAPH).write_text(json.dumps(declared))
        cls.git('commit', '-qam', 'one contract test')
        cls.graph = gate.bind_graph(declared, cls.policy)

    @classmethod
    def git(cls, *args):
        return subprocess.run(['git', '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid', '-c', 'commit.gpgsign=false',
                               '-c', 'core.hooksPath=/dev/null', *args], cwd=cls.root, check=True, capture_output=True, text=True).stdout.strip()

    def tearDown(self):
        self.git('reset', '-q', '--hard')
        self.git('clean', '-fdq')

    def edit(self, name, text):
        path = self.root / name
        path.write_text(path.read_text() + text)

    def test_changed_function_is_named_with_its_affected_views(self):
        self.edit('panel-ui/src/reviewTransport.mjs', '\nexport function addedForThisTest() { return 1; }\n')
        (self.root / 'panel-ui/src/new.mjs').write_text('export const fresh = 1;\n')
        result = gate.compare(self.root, self.graph, 'HEAD')
        self.assertEqual(result['base'], self.git('rev-parse', 'HEAD'))
        files = {row['path']: row for row in result['symbols']['files']}
        self.assertEqual(set(files), {'panel-ui/src/new.mjs', 'panel-ui/src/reviewTransport.mjs'})
        self.assertIn('addedForThisTest', json.dumps(files['panel-ui/src/reviewTransport.mjs']))
        affected = {row['path']: row for row in result['observedImpact']['targets']}
        self.assertIn('panel-review-view', affected['panel-ui/src/ReviewPanel.jsx']['bindings']['current'])
        self.assertIn('panel-review-transport', {row['id'] for row in result['impacts']})
        self.assertNotEqual(result['observedImpact']['base']['sourceFingerprint'], result['observedImpact']['current']['sourceFingerprint'])

    def test_no_change_reuses_the_current_observation(self):
        result = gate.compare(self.root, self.graph, 'HEAD', policy=self.policy)
        self.assertEqual((result['symbols'], result['impacts'], result['observedImpact']['targets']), ({'files': []}, [], []))
        with self.assertRaisesRegex(ValueError, 'explicit comparison base'):
            gate.compare(self.root, self.graph, None)

    def test_base_before_the_governance_graph(self):
        self.assertEqual(gate.read_base(self.root, 'HEAD'), self.graph)
        empty = subprocess.run(['git', 'mktree'], cwd=self.root, input='', capture_output=True, text=True, check=True).stdout.strip()
        self.assertEqual(gate.read_base(self.root, self.git('commit-tree', empty, '-m', 'empty')), gate.EMPTY_GRAPH)

    def test_historical_entry_comes_from_the_old_build_file(self):
        policy = copy.deepcopy(self.policy)
        del policy['panelBoundaries']['entry']
        build = "entryPoints: [fileURLToPath(new URL('src/app.jsx', import.meta.url))]"
        for text, reason in ((build, None), ('no entry here', 'cannot be established')):
            real = gate.git

            def show(root, *args):
                if args[0] == 'show' and args[1].endswith(gate.POLICY):
                    return json.dumps(policy).encode()
                if args[0] == 'show' and args[1].endswith('build.mjs'):
                    return text.encode()
                return real(root, *args)
            with patch.object(gate, 'git', show):
                if reason:
                    with self.assertRaisesRegex(ValueError, reason):
                        gate.baseline_observation(self.root, 'HEAD', self.graph, self.graph, {'inputFiles': {}}, {})
                else:
                    current = {'inputFiles': {}}
                    self.assertIs(gate.baseline_observation(self.root, 'HEAD', self.graph, self.graph, current, {}), current)

    def test_source_that_cannot_be_compared(self):
        name = 'panel-ui/src/reviewTransport.mjs'
        good = {'mode': '100644', 'sha256': gate.sha256((self.root / name).read_bytes()).hexdigest()}
        for change, reason in (({'before': None, 'after': {**good, 'mode': '120000'}}, 'non-regular source'),
                               ({'before': None, 'after': {**good, 'sha256': '0' * 64}}, 'changed while extracting')):
            with self.subTest(reason), self.assertRaisesRegex(ValueError, reason):
                gate.changed_symbols(self.root, 'HEAD', {name: change})
        self.assertEqual(gate.changed_symbols(self.root, 'HEAD', {'README.md': {}, 'panel-ui/src/a.css': {}}), {'files': []})
        for reply, reason in ((subprocess.CompletedProcess([], 1, '', 'bad syntax'), 'Symbol extraction failed: bad syntax'),
                              (subprocess.CompletedProcess([], 0, '{"files":[]}', ''), 'Symbol evidence is missing')):
            with patch.object(gate, 'run', return_value=reply), self.assertRaisesRegex(ValueError, reason):
                gate.changed_symbols(self.root, 'HEAD', {name: {'before': good, 'after': good}})

    def verify(self, quality=({'versions': {}}, [])):
        with patch.object(gate, 'quality_proof', return_value=quality), patch.object(gate.delivery_config, 'check', return_value=[]), \
                patch.object(gate.delivery_config, 'templates', return_value={Path('ci.yml'): ''}):
            return gate.verify(self.root, self.graph, self.policy, 'HEAD')

    def printed(self, report):
        with redirect_stdout(io.StringIO()) as out:
            gate.summary(report)
        return out.getvalue()

    def test_verify_checks_every_action_that_a_change_needs(self):
        report = self.verify()
        self.assertEqual({name: stage['status'] for name, stage in report['stages'].items()}, dict.fromkeys(gate.STAGES, 'passed'))
        self.assertEqual(report['status'], 'passed')
        self.assertIn('0 declared and 0 observed affected targets', self.printed(report))

        self.edit('docs/generated/panel-boundaries.md', 'drift')
        self.edit('panel-ui/src/reviewTransport.mjs', '\nexport const changed = 1;\n')
        report = self.verify(({'versions': {}}, [gate.finding('quality-command', 'failed', 'lint failed', target='lint:biome')]))
        self.assertEqual((report['status'], report['stages']['generation']['status']), ('incomplete', 'failed'))
        items = {row['id']: row for row in report['stages']['impact']['evidence']['impacts']}
        self.assertEqual(items['panel-review-transport']['status'], 'action-checked')
        self.assertIn('needs-review', {row['status'] for row in items.values()})
        text = self.printed(report)
        self.assertIn('lint:biome quality-command: lint failed', text)
        self.assertIn('impact-incomplete', text)

    def test_source_that_changes_during_verification_is_not_verified(self):
        def slow_quality(root):
            self.edit('panel-ui/src/reviewTransport.mjs', '\n// edited during the check\n')
            return {'versions': {}}, []
        with patch.object(gate, 'quality_proof', side_effect=slow_quality), patch.object(gate.delivery_config, 'check', side_effect=OSError('no CI files')):
            report = gate.verify(self.root, self.graph, self.policy, 'HEAD')
        self.assertEqual(report['stages']['freshness']['status'], 'failed')
        self.assertEqual(report['stages']['generation'], {'status': 'unknown', 'findings': [
            gate.finding('generation', 'unknown', 'no CI files', action='supply-evidence')]})


class QualityTests(unittest.TestCase):
    PINS = {'@biomejs/biome': '1.0.0', 'oxlint': '1.0.0', 'knip': '1.0.0'}
    KNIP = {'schema': 'figma-flow-panel-knip-v1', 'status': 'passed', 'runs': [{'mode': 'production'}, {'mode': 'development'}]}
    OXLINT = {'number_of_files': 3, 'number_of_rules': 9, 'diagnostics': []}

    def quality(self, biome='Checked 12 files in 1ms', oxlint=None, knip=None, code=0, versions=()):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / 'panel-ui'
            for name, version in {**self.PINS, **dict(versions)}.items():
                folder = project / 'node_modules' / name
                folder.mkdir(parents=True)
                (folder / 'package.json').write_text(json.dumps({'version': version}))
            (project / 'package.json').write_text(json.dumps({'devDependencies': self.PINS}))
            tools = project / 'node_modules/.bin'
            tools.mkdir()
            for name, text in (('biome', biome), ('oxlint', json.dumps(oxlint or self.OXLINT))):
                (tools / name).write_text(f"#!/bin/sh\ncat <<'END'\n{text}\nEND\nexit {code}\n")
                (tools / name).chmod(0o755)
            (project / 'knip.config.mjs').write_text(f'console.log({json.dumps(json.dumps(knip or self.KNIP))})')
            return gate.quality_proof(Path(tmp))

    def test_clean_run_has_counts_and_receipts(self):
        evidence, errors = self.quality()
        self.assertEqual(errors, [])
        self.assertEqual(evidence['versions'], self.PINS)
        steps = evidence['steps']
        self.assertEqual({name: row['status'] for name, row in steps.items()},
                         dict.fromkeys(('format:check', 'lint:biome', 'lint:oxlint', 'lint:knip'), 'passed'))
        self.assertEqual((steps['lint:biome']['files'], steps['lint:oxlint']['rules']), (12, 9))
        self.assertEqual(steps['lint:knip']['evidence'], self.KNIP)

    def test_a_check_without_evidence_is_not_a_pass(self):
        for options, targets, rule in (
                (dict(versions={'knip': '0.9.0'}), ['knip'], 'tool-version'),
                (dict(biome='Checked 0 files'), ['format:check', 'lint:biome'], 'quality-evidence'),
                (dict(oxlint={**self.OXLINT, 'number_of_files': 0}), ['lint:oxlint'], 'quality-evidence'),
                (dict(knip={**self.KNIP, 'runs': self.KNIP['runs'][:1]}), ['lint:knip'], 'quality-evidence'),
                (dict(code=1), ['format:check', 'lint:biome', 'lint:oxlint'], 'quality-command')):
            with self.subTest(rule=rule, targets=targets):
                _, errors = self.quality(**options)
                self.assertEqual([(row['target'], row['rule'], row['severity']) for row in errors],
                                 [(target, rule, 'error') for target in targets])


class CommandTests(unittest.TestCase):
    def main(self, *args, **patches):
        out, err = io.StringIO(), io.StringIO()
        with patch.object(sys, 'argv', ['graph_governance.py', *args]), patch.multiple(gate, **{'ROOT': ROOT, **patches}), redirect_stdout(out), redirect_stderr(err):
            try:
                code = gate.main()
            except SystemExit as stop:
                code = stop.code
        return code, out.getvalue(), err.getvalue()

    def test_observe_and_impact_print_evidence_for_this_repository(self):
        code, out, _ = self.main('observe')
        self.assertEqual((code, json.loads(out)['schema']), (0, 'figma-flow-observed-panel-v1'))
        code, _, error = self.main('impact')
        self.assertEqual((code, error), (1, 'Graph governance: Supply an explicit comparison base for impact verification\n'))

    def test_verify_exit_code_and_forms(self):
        stages = {'graph': {'status': 'passed'}, 'impact': {'status': 'unknown', 'findings': [gate.finding('impact', 'unknown', 'no base')]}}
        for status, code in (('passed', 0), ('incomplete', 1)):
            report = {'status': status, 'version': 'a' * 40, 'snapshot': {'sha256': 'b' * 64}, 'stages': stages}
            found, out, _ = self.main('verify', '--base', 'HEAD', verify=lambda *_, report=report: report)
            self.assertEqual(found, code)
            self.assertTrue(out.startswith(f'Panel Graph {status} for aaaaaaaaaaaa / bbbbbbbbbbbb'))
            self.assertIn('impact: no base', out)
            found, out, _ = self.main('verify', '--json', verify=lambda *_, report=report: report)
            self.assertEqual((found, json.loads(out)), (code, report))

    def test_write_doc_and_other_suites(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in (gate.POLICY, gate.GRAPH):
                (root / name).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(ROOT / name, root / name)
            self.assertEqual(self.main('write-doc', ROOT=root)[0], 0)
            self.assertEqual((root / gate.POLICY_DOC).read_bytes(), (ROOT / gate.POLICY_DOC).read_bytes())
            (root / 'tests').mkdir()
            (root / 'tests/platform_receiver.cjs').write_text('process.exit(3)')
            self.assertIn('Node test suites are missing', self.main('test-other-suites', ROOT=root)[2])
            for body, code in (('', 0), ("throw Error('x')", 1)):
                (root / 'tests/other.cjs').write_text(f"require('node:fs').writeFileSync('ran', ''); require('node:test')('a', () => {{{body}}});")
                with patch.object(gate, '_run_node_tests', lambda *args: subprocess.run(args[1], cwd=args[0], capture_output=True)):
                    self.assertEqual(self.main('test-other-suites', ROOT=root)[0], code)
                (root / 'ran').unlink()


if __name__ == '__main__':
    unittest.main()
