"""Guard the public lookup behavior for partial and inherited API declarations."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from figma_api_inventory import inherited_members
from native_api_probe import candidates_for_type


class MemberLookupTests(unittest.TestCase):
    def test_unmapped_receivers_need_no_member_catalog(self):
        self.assertEqual(candidates_for_type({}, {}, 'UNSUPPORTED'), [])
        self.assertEqual(candidates_for_type({'nodes': []}, {}, 'TEXT'), [])

    def test_effective_members_require_ids_even_for_an_empty_selection(self):
        catalog = {'declarations': [{'name': 'Frame', 'effective_member_ids': []}],
                   'members': [{'owner': 'Frame'}]}
        with self.assertRaisesRegex(KeyError, 'id'):
            inherited_members(catalog, 'Frame')

    def test_effective_ids_preserve_catalog_order_and_multiplicity(self):
        rows = [{'id': 'b'}, {'id': 'a'}, {'id': 'b'}]
        catalog = {'declarations': [{'name': 'Frame', 'effective_member_ids': ['a', 'b', 'a']}],
                   'members': rows}
        self.assertEqual(inherited_members(catalog, 'Frame'), rows)

    def test_unresolved_inheritance_uses_owners_once_even_in_cycles(self):
        rows = [{'owner': 'Base'}, {'owner': 'Child'}, {'owner': 'Other'}]
        catalog = {'declarations': [{'name': 'Child', 'extends': ['Base', 'Other']},
                                    {'name': 'Base', 'extends': ['Child']},
                                    {'name': 'Other', 'extends': ['Base']}],
                   'members': rows}
        self.assertEqual(inherited_members(catalog, 'Child'), [rows[1], rows[0], rows[2]])

    def test_invalid_selection_is_rejected_before_loading_node_types(self):
        from native_api_probe import SELECTION_SCHEMA, load_catalog, prepare

        selection = {'schema': SELECTION_SCHEMA, 'fileKey': 'FILE', 'pageId': '1:1', 'nodes': [{}]}
        catalog = {'source': load_catalog()['source']}
        try:
            prepare(selection, file_key='FILE', page_id='1:1', catalog=catalog)
        except KeyError:
            self.fail('Selection validation must precede catalog lookup')
        except ValueError as error:
            self.assertIn('Each selected item', str(error))
        else:
            self.fail('Malformed selection accepted')
