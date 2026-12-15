"""Plan validation for the native asset export read path."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from asset_export import validate_export


def export(*items, selection='ids'):
    return {'mode': 'export', 'selection': selection, 'items': list(items)}


def item(**changes):
    return {'node_id': 'I12:3;4:5', 'filename': 'icon.png', 'format': 'PNG', **changes}


class AssetExportPlan(unittest.TestCase):
    def test_explicit_outputs_and_current_selection_are_pinned(self):
        self.assertIsNone(validate_export(export(
            item(scale=0.5),
            item(filename='hero.JPEG', format='JPG', width=4096),
            item(filename='small.png', height=1),
            item(filename='icon.svg', format='SVG'),
            item(filename='icon.pdf', format='PDF'),
            selection='current',
        )))
        self.assertIsNone(validate_export(export(*(item(filename=f'{i}.png') for i in range(32)))))

    def test_rejects_unbounded_or_ambiguous_selection(self):
        for plan in [
            None, [], export(), export(item(), selection='page'), export(item(), selection=[]),
            {**export(item()), 'path': '/tmp/export'},
            {**export(item()), 'mode': 'place'},
            export(*(item(filename=f'{i}.png') for i in range(33))),
        ]:
            with self.subTest(plan=plan), self.assertRaises(ValueError):
                validate_export(plan)

    def test_rejects_unsafe_or_colliding_outputs(self):
        for changes in [
            {'filename': '../icon.png'}, {'filename': 'assets/icon.png'},
            {'filename': 'assets\\icon.png'}, {'filename': 'NUL.dark.png'}, {'filename': 'C:icon.png'},
            {'filename': 'icon'}, {'filename': 'icon.svg'}, {'filename': 'icon.png\n'},
            {'format': 'svg'}, {'format': []}, {'format': 'GIF', 'filename': 'icon.gif'},
            {'node_id': 'node:12'}, {'node_id': '１:２'}, {'node_id': '2:3\n'}, {'path': 'icon.png'},
        ]:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                validate_export(export(item(**changes)))
        with self.assertRaises(ValueError):
            validate_export(export(item(), item(node_id='4:5', filename='ICON.PNG')))

    def test_rejects_non_raster_or_invalid_constraints(self):
        for changes in [
            {'scale': 0}, {'scale': 5}, {'scale': float('inf')}, {'scale': float('nan')},
            {'scale': False}, {'scale': 1, 'width': 320}, {'height': 4097}, {'width': 1.5},
            {'width': '320'}, {'width': True}, {'width': 0},
            {'format': 'SVG', 'filename': 'icon.svg', 'width': 320},
            {'format': 'PDF', 'filename': 'icon.pdf', 'scale': 1},
        ]:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                validate_export(export(item(**changes)))
