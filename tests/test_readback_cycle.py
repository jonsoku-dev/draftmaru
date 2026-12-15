"""Unscoped native readbacks must validate ancestry before using a saved plan."""
import unittest

from tests.test_graph_sync import build_plan, fixture, normalize, verify_readback


class ReadbackCycleTests(unittest.TestCase):
    def test_direct_fields_still_reject_a_new_cycle_in_raw_readback(self):
        graph, data = fixture()
        plan = build_plan(graph, data)
        del plan['components'][0]['properties']['fontSize']
        data['nodes'][0]['parentId'] = 'child'
        data['nodes'].append({'type': 'FRAME', 'id': 'child', 'parentId': 'main'})
        with self.assertRaisesRegex(ValueError, 'native node parent cycle'):
            verify_readback(plan, normalize(data, plan))
