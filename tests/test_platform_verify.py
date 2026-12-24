import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
from platform_verify import GRAPH, judgment, sha, steps
from platform_report import compare
from platform_install import fingerprint, install


class ReviewEvidence(unittest.TestCase):
    def test_independent_oracle_for_price_cancel_and_missing_layout(self):
        expected = steps(json.loads(GRAPH.read_text()))
        self.assertEqual([row['amount'] for row in expected],['300,000원']*2 + ['160,000원']*3 + ['300,000원','160,000원'])
        self.assertEqual(expected[3]['dates'],expected[6]['dates'])
        self.assertEqual(judgment(expected[3],dict(expected[3],visible=True,amount='140,000원')),['amount'])
        self.assertEqual(judgment(expected[3],dict(expected[3],visible=False)),['clipped'])
        self.assertIn('clipped',judgment(expected[3],expected[3]))

    def test_standalone_install_is_bounded_and_rejects_replacement(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory).resolve()/'verifier'
            receipt=install(path)
            self.assertFalse((path/'tools/figma_control.py').exists())
            self.assertEqual((path/'LICENSE').read_bytes(),(ROOT/'LICENSE').read_bytes())
            self.assertEqual(receipt['sha256'],fingerprint(path))
            with self.assertRaises(ValueError):
                install(path)
            (path/'examples/platform-design/web/index.html').write_text('changed')
            self.assertNotEqual(receipt['sha256'],fingerprint(path))

    def test_missing_steps_stale_design_and_missing_platforms_cannot_pass(self):
        summary,_ = compare([])
        self.assertEqual(set(summary.values()),{'not-run'})
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'result.json'
            graph = json.loads(GRAPH.read_text())
            request = dict(engine=fingerprint(),platform='web',design=sha(GRAPH.read_bytes()),registered=graph['id'],
                           version=graph['version'],plan=graph['plan'],large=True,fault='none',environment={'build':'b'})
            data = dict(request=request,approval=sha(json.dumps(request,sort_keys=True).encode()),
                        status='passed',started=1,ended=2,steps=[{}])
            path.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError,'Missing observation'):
                compare([path])
            request['design'] = 'stale'
            path.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError,'Stale'):
                compare([path])
