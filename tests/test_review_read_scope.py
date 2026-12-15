import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import figma_draft


class ReadScopeTests(unittest.TestCase):
    def test_missing_or_partial_coverage_is_not_a_complete_review(self):
        packet = dict(scope='exploratory-only', candidates=[], prepared_target={}, layout_pin={}, layout_sha256='0'*64)
        raw = {**packet, 'schema': 'figma-flow-native-direction-readback-v1', 'pageId': '0:1',
               'selectedPageIds': ['0:1'], 'observed_at': '2026-12-12T04:00:00Z'}
        for fields in ({}, {'coverage': {}}, {'coverage': {'complete': False}},
                       {'coverage': {'complete': True, 'profile': 'summary'}}):
            with self.subTest(fields=fields), self.assertRaisesRegex(ValueError, 'full read'):
                figma_draft._verify_complete_review(packet, {**raw, **fields}, {})
