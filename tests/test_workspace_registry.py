"""The per-PC workspace list refuses a damaged file on write and ignores it on discovery."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import schema_ids
import workspace_registry as registry


@unittest.skipUnless(os.name == 'posix', 'Private workspace permissions currently require POSIX')
class WorkspaceRegistryTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ, {'XDG_CONFIG_HOME': str(self.root / 'config')}))
        self.path = registry.registry_path()

    def workspace(self, name, *, plugin_id='12345', port=None, alias=None):
        folder = self.root / name
        folder.mkdir(mode=0o700)
        self.private(folder / 'identity.json', {'plugin_id': plugin_id, **({'alias': alias} if alias else {})})
        self.private(folder / 'manifest.json', {})
        if port is not None:
            self.private(folder / 'control.json', {'schema': schema_ids.ID['control'], 'port': port})
        return folder

    def private(self, path, value):
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        path.write_text(json.dumps(value), encoding='utf-8')
        path.chmod(0o600)

    def write(self, rows, **extra):
        self.private(self.path, {'schema': registry.SCHEMA, 'default_workspace': None, 'workspaces': rows, **extra})

    def test_damaged_list_is_never_overwritten_and_never_used(self):
        folder = self.workspace('project')
        row = {'path': str(folder), 'plugin_id': '12345'}
        for name, rows, extra in [
            ('schema', [row], {'schema': 'other'}),
            ('rows', None, {}),
            ('size', [{**row, 'path': f'/w/{number}'} for number in range(33)], {}),
            ('entry', ['text'], {}),
            ('relative path', [{**row, 'path': 'project'}], {}),
            ('NUL in path', [{**row, 'path': '/w\x00'}], {}),
            ('repeated path', [row, row], {}),
            ('plugin ID', [{**row, 'plugin_id': 12345}], {}),
            ('port', [{**row, 'control_port': 1}], {}),
            ('timestamp', [{**row, 'updated_at': 5}], {}),
            ('default', [row], {'default_workspace': 7}),
        ]:
            with self.subTest(name=name):
                self.write(rows, **extra)
                before = self.path.read_bytes()
                self.assertEqual(registry.discover_workspaces(), [])
                self.assertFalse(registry.register_workspace(folder))
                self.assertEqual(self.path.read_bytes(), before)
        self.write([row])
        self.assertEqual([found['path'] for found in registry.discover_workspaces()], [str(folder)])

    def test_only_a_private_workspace_with_an_identity_is_valid(self):
        folder = self.workspace('project', port=43188, alias='Shop')
        self.assertEqual(registry.inspect_workspace_dir(folder), {
            'path': str(folder), 'valid': True, 'plugin_id': '12345', 'control_port': 43188, 'alias': 'Shop'})
        self.private(folder / 'control.json', {'schema': schema_ids.ID['control'], 'port': 1})
        self.assertIsNone(registry.inspect_workspace_dir(folder)['control_port'])
        folder.chmod(0o750)
        self.assertEqual(registry.inspect_workspace_dir(folder), {'path': str(folder), 'valid': False})
        folder.chmod(0o700)
        (folder / 'manifest.json').unlink()
        self.assertFalse(registry.inspect_workspace_dir(folder)['valid'])
        self.assertFalse(registry.inspect_workspace_dir(self.root / 'absent')['valid'])

    def test_registration_refuses_unclear_consent_and_drops_an_unusable_port(self):
        folder = self.workspace('project')
        self.assertFalse(registry.register_workspace(folder, set_default='yes'))
        self.assertFalse(registry.register_workspace(self.root / 'absent'))
        self.assertFalse(registry.register_workspace(folder, plugin_id='not a number'))
        self.assertFalse(self.path.exists())
        self.assertTrue(registry.register_workspace(folder, control_port=1))
        row = registry.load_registry()['workspaces'][0]
        self.assertIsNone(row['control_port'])
        before = self.path.read_bytes()
        self.assertTrue(registry.register_workspace(folder))
        self.assertEqual(self.path.read_bytes(), before, 'an unchanged registration writes nothing')
        self.assertTrue(registry.register_workspace(folder, alias='Shop', set_default=True))
        updated = registry.load_registry()
        self.assertEqual((updated['default_workspace'], updated['workspaces'][0]['alias']), (str(folder), 'Shop'))
        self.assertEqual(updated['workspaces'][0]['registered_at'], row['registered_at'])

    def test_a_full_list_drops_the_oldest_row_but_keeps_the_default(self):
        rows = [{'path': f'/w/{number}', 'plugin_id': '12345'} for number in range(32)]
        self.write(rows, default_workspace='/w/31')
        folder = self.workspace('project')
        self.assertTrue(registry.register_workspace(folder))
        saved = registry.load_registry()
        paths = [row['path'] for row in saved['workspaces']]
        self.assertEqual((len(paths), paths[0], paths[-1]), (32, str(folder), '/w/31'))
        self.assertNotIn('/w/30', paths)

    def test_two_names_for_one_folder_are_one_workspace(self):
        folder, other = self.workspace('project'), self.workspace('other')
        link = self.root / 'link'
        link.symlink_to(folder, target_is_directory=True)
        rows = [{'path': str(path), 'plugin_id': '12345'} for path in (folder, link, other, self.root / 'gone')]
        self.write(rows)
        self.assertEqual([(row['path'], row['is_default']) for row in registry.discover_workspaces()],
                         [(str(folder), False), (str(other), False)])
        self.assertIsNone(registry.resolve_workspace(), 'two workspaces and no default need a choice')
        self.write(rows, default_workspace=str(link))
        self.assertEqual(registry.resolve_workspace(), folder)
        self.assertEqual(registry.resolve_workspace(other), other)
        self.write(rows[2:])
        self.assertEqual(registry.resolve_workspace(), other)
        self.write([])
        self.assertIsNone(registry.resolve_workspace())


if __name__ == '__main__':
    unittest.main()
