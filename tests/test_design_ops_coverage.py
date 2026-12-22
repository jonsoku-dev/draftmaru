import copy
from pathlib import Path
import sys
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

    def test_markdown_lists_every_operation_and_editor_only_feature(self):
        text = coverage.markdown(coverage.build()[0])
        for name in contract()['ops']:
            self.assertIn(f'| `{name}` |', text)
        for row in catalog()['uiOnly']:
            self.assertIn(row['feature'], text)


if __name__ == '__main__':
    unittest.main()
