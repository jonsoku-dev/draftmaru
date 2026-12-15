"""Inspection only needs kinds for requested Design members."""
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from design_api_inspect import prepare


class InspectionLookupTests(unittest.TestCase):
    def test_unrelated_partial_row_does_not_hide_ambiguous_member(self):
        row = {'owner': 'PluginAPI', 'name': 'apiVersion', 'kind': 'PropertySignature'}
        inventory = {'rows': [row, row, {'owner': 'PluginAPI', 'name': 'extensionOutsideReview'}]}
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp).resolve() / 'inspection'
            with self.assertRaisesRegex(ValueError, r'PluginAPI\.apiVersion, found 2'):
                try:
                    prepare(target, 'SampleDesignFile', '2:1', '123456', inventory=inventory)
                except KeyError as error:
                    self.fail(f'Unrelated row masked duplicate member with {error}')
            self.assertFalse(target.exists())
