import contextlib
import copy
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))

import design_ops_coverage as coverage
from design_ops_types import catalog, contract


class CoverageTest(unittest.TestCase):
    def setUp(self):
        self.table = copy.deepcopy(contract())

    def test_every_member_has_a_class_and_the_file_is_current(self):
        self.assertEqual(coverage.main(['check']), 0)
        data, problems = coverage.build()
        self.assertEqual(problems, [])
        for name, row in data['members'].items():
            self.assertIn(row['class'], coverage.CLASSES)
            self.assertTrue(row.get('by') or row.get('why') or row['class'] == 'read', name)

    def test_every_operation_field_and_property_is_used_in_a_finished_batch(self):
        records = coverage.observe()
        self.assertEqual(coverage.missed(records), [])
        # Each of these is a claim that only a test can prove, so without its record the check has to name it.
        for record, name in (('op boolean.operation=UNION', 'boolean: operation UNION'), ('SECTION.visible', 'SECTION visible'),
                             ('GRID style.layoutGrids', 'GRID style layoutGrids'), ('TEXT_PATH.setRangeFills', 'TEXT_PATH text range fills'),
                             ('FRAME.setBoundVariable:itemSpacing', 'FRAME bind itemSpacing'), ('PluginAPI.combineAsVariants', 'variants: PluginAPI.combineAsVariants')):
            self.assertTrue(record in records, record)
            self.assertIn(name, coverage.missed(records - {record}))
        self.table['props']['isMask']['on'].append('SECTION')
        self.assertEqual(coverage.missed(records, self.table), ['SECTION isMask'])

    def test_known_members(self):
        members = coverage.build()[0]['members']
        self.assertEqual(members['PluginAPI.combineAsVariants'], {'class': 'op', 'by': 'variants'})
        self.assertEqual(members['MinimalFillsMixin.fills'], {'class': 'prop', 'by': 'fills'})
        self.assertEqual(members['MeasurementsMixin.addMeasurement']['class'], 'excluded')
        self.assertNotIn('StickyNode.clone', members)

    def test_a_forgotten_member_is_a_problem(self):
        self.table['ops']['rescale']['api'] = []
        del self.table['props']['isMask']
        problems = '\n'.join(coverage.classify(self.table)[1])
        self.assertIn('LayoutMixin.rescale has no class', problems)
        self.assertIn('BlendMixin.isMask has no class', problems)

    def test_a_getter_without_a_command_is_not_called_covered(self):
        members = coverage.build()[0]['members']
        self.assertEqual((members['PageNode.selection']['class'], members['ExportMixin.exportAsync']['class']), ('op', 'read'))
        self.assertEqual(members['TeamLibraryAPI.getVariablesInLibraryCollectionAsync']['class'], 'read')
        for name in ('PluginAPI.getSelectionColors', 'BaseNodeMixin.getCSSAsync', 'ComponentNode.getInstancesAsync'):
            self.assertEqual(members[name]['class'], 'not-exposed', name)
            self.assertIn(members[name]['why'], coverage.markdown(coverage.build()[0]))
        with mock.patch.object(coverage, 'NOT_EXPOSED', {}):
            self.assertTrue(any('getCSSAsync is a getter that the bridge does not call' in row for row in coverage.classify()[1]))

    def test_a_refused_property_needs_its_reason(self):
        self.table['refusedProps']['LINE'].pop('height')
        self.assertTrue(any('height: also exists on LINE' in row for row in coverage.contract_problems(self.table)))

    def test_contract_entries_must_match_the_typings(self):
        props, ops = self.table['props'], self.table['ops']
        ops['move']['api'].append('ChildrenMixin.teleport')
        props['opacity']['on'].remove('FRAME')
        props['pointCount']['on'].append('FRAME')
        props['blendMode']['enum'].remove('MULTIPLY')
        props['effects']['shape'] = 'ReadonlyArray<Efect>'
        problems = coverage.contract_problems(self.table)
        self.assertEqual(len(problems), 5, problems)
        for text in ('ChildrenMixin.teleport', 'opacity: also exists on FRAME', 'FrameNode has no pointCount', 'MULTIPLY', 'Efect'):
            self.assertTrue(any(text in problem for problem in problems), text)

    def test_a_name_that_the_typings_do_not_have_is_a_problem(self):
        self.table['ops']['ungroup']['on'].append('STICKER')
        self.table['textRangeProps']['fills'] = 'setRangePaint'
        self.table['props']['width'].pop('via')
        with mock.patch.object(coverage, 'catalog', lambda: {**catalog(), 'groups': [*catalog()['groups'], {'ops': {'move': {}}, 'props': []}]}):
            problems = coverage.contract_problems(self.table)
        for text in ('operation ungroup: unknown node type', 'textRangeProps fills: setRangePaint', 'width: FrameNode.width is readonly', 'catalog.json: move is in 2 groups'):
            self.assertTrue(any(text in problem for problem in problems), (text, problems))

    def test_a_member_that_is_still_to_come_is_listed(self):
        name = 'MeasurementsMixin.addMeasurement'
        with mock.patch.object(coverage, 'MISSING', {name: 'needs a dialog'}):
            data = coverage.build()[0]
        self.assertEqual((data['members'][name], data['counts']['missing']), ({'class': 'missing', 'why': 'needs a dialog'}, 1))
        self.assertIn(f'- `{name}`: needs a dialog', coverage.markdown(data))

    def command(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = coverage.main([*argv])
        return code, out.getvalue(), err.getvalue()

    def test_check_refuses_an_old_file_and_write_renews_it(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(coverage, 'COVERAGE_PATH', Path(folder) / 'coverage.json') as path:
            code, out, err = self.command('check')
            self.assertEqual((code, json.loads(out)['problems']), (1, 1))
            self.assertIn('coverage.json is out of date', err)
            self.assertEqual(self.command('write')[0], 0)
            self.assertEqual(json.loads(path.read_text('utf-8'))['refused'], contract()['refusedProps'])
            self.assertEqual(self.command('check')[0], 0)
        self.assertEqual(self.command('markdown')[1], coverage.markdown(coverage.build()[0]) + '\n')

    def test_observe_names_what_no_test_did(self):
        every = {proof for proofs in coverage.required().values() for proof in proofs}
        for records, wanted in ((every, (0, 0, '')), (every - {'op boolean.operation=UNION'}, (1, 1, 'no test did this: boolean: operation UNION\n'))):
            with mock.patch.object(coverage, 'observe', return_value=records):
                code, out, err = self.command('observe')
            self.assertEqual((code, json.loads(out)['missed'], err), wanted)
        with mock.patch.object(subprocess, 'run', return_value=subprocess.CompletedProcess([], 1, 'not ok 3', '')), self.assertRaisesRegex(RuntimeError, 'bridge tests fail: not ok 3'):
            coverage.observe()

    def test_markdown_lists_every_operation_and_editor_only_feature(self):
        text = coverage.markdown(coverage.build()[0])
        for name in contract()['ops']:
            self.assertIn(f'| `{name}` |', text)
        for row in catalog()['uiOnly']:
            self.assertIn(row['feature'], text)


if __name__ == '__main__':
    unittest.main()
