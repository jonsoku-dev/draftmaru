import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'tools'), str(ROOT/'tests')]
from flow_text_geometry import inspect_text_geometry
from test_flow_inspection import write_flow


def row_layout():
    elements = []
    nodes = {}
    for i, (width, native) in enumerate([(188, 207), (203, 223), (115, 126)]):
        y, row, label = 40*i, f'row{i}', f'label{i}'
        elements.extend([
            dict(id=row, kind='frame', path=[], box=dict(x=0, y=y, width=350, height=40)),
            dict(id='chip'+row, kind='frame', path=[row], box=dict(x=0, y=y, width=106, height=40)),
            dict(id=label, kind='text', path=[row], box=dict(x=138, y=y+10, width=width, height=20),
                 text=dict(characters='Text', fontSize=13, textAlignHorizontal='left')),
        ])
        nodes[row] = dict(type='FRAME', width=350, height=40, elementId=row)
        nodes[label] = dict(type='TEXT', elementId=label, parentId=row, x=118, y=10, width=native, height=20)
    return dict(elements=elements), nodes


class NativeAcceptanceTests(unittest.TestCase):
    def test_geometry_required_for_completely_unmapped_legacy_input(self):
        with tempfile.TemporaryDirectory() as tmp:
            graph, receipt = write_flow(Path(tmp))
            path = Path(tmp)/'read.json'
            path.write_text(json.dumps(receipt))
            r = subprocess.run([sys.executable, '-B', 'tools/design_actions.py', 'inspect-flow',
                                '--graph', graph, '--readback', path, '--require-text-geometry'],
                               cwd=ROOT, text=True, capture_output=True)
            self.assertEqual(r.returncode, 1, r.stderr)
            for screen in json.loads(r.stdout)['screens']:
                self.assertIn('text_geometry_unverified', screen['issues'])
                self.assertNotEqual(screen['status'], 'current')

    def test_right_padding_must_be_preserved_before_overflow(self):
        screen, nodes = row_layout()
        screen['elements'] = [screen['elements'][0], screen['elements'][2]]
        screen['elements'][1]['box'].update(x=252, width=80)
        nodes['label0'].update(x=252, width=96)
        result = inspect_text_geometry(screen, 'frame', nodes)
        self.assertEqual(result['status'], 'failed', 'a wider label collapsed the trailing inset')
        nodes['label0']['x'] = 236
        self.assertEqual(inspect_text_geometry(screen, 'frame', nodes)['status'], 'current')

    def test_rows_share_a_safe_column_but_a_shifted_row_is_not_accepted(self):
        screen, nodes = row_layout()
        self.assertEqual(inspect_text_geometry(screen, 'frame', nodes)['status'], 'current',
                         'a common fitted column was reported as moved')
        nodes['label0']['x'] = 138
        bad = inspect_text_geometry(screen, 'frame', nodes)
        self.assertEqual([f['element'] for f in bad['findings']], [3])
        for n in nodes.values():
            if n['type'] == 'TEXT':
                n['x'] = 103
        self.assertEqual(inspect_text_geometry(screen, 'frame', nodes)['status'], 'failed')
