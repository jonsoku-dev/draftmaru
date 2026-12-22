"""Check the registered-home role and asset integrity independently of the browser."""
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import plugin_panel
import runtime_authority


class PetHomeTests(unittest.TestCase):
    def test_publisher_requires_registered_role_and_verified_catalog(self):
        source = ROOT / 'tools/figma_workspace.py'
        self.assertEqual(runtime_authority.check(ROOT), [])
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / 'library').symlink_to(ROOT / 'library', target_is_directory=True)
            destination = root / 'tools/figma_workspace.py'
            destination.parent.mkdir()
            for wrong in ("render_app('relay', home_model)", 'render_app(registered_home_view())',
                          'render_app(registered_home_view(), {})'):
                with self.subTest(wrong=wrong):
                    destination.write_text(source.read_text().replace(
                        'render_app(registered_home_view(), home_model)', wrong))
                    self.assertIn('PUBLISHER_HOME_ROLE_DRIFT',
                                  {f['code'] for f in runtime_authority.check(root)})

    def test_modified_or_unlisted_pet_does_not_enter_the_published_model(self):
        with tempfile.TemporaryDirectory() as folder:
            directory = Path(folder) / 'pets'
            shutil.copytree(ROOT / 'library/panel-design/pets', directory)
            data = (directory / 'catalog.json').read_bytes()
            (directory / 'personal.png').write_bytes(b'private')
            original = plugin_panel._pet_assets(directory, data)
            self.assertEqual([len(original[key]) for key in ('first', 'second')], [2, 3])
            self.assertNotIn('personal.png', json.dumps(original))
            (directory / 'bronze-01-face.png').write_bytes(b'changed')
            with self.assertRaisesRegex(ValueError, 'does not match catalog'):
                plugin_panel._pet_assets(directory, data)

    def test_catalog_admits_only_known_regular_png_files(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory())) / 'pets'
        shutil.copytree(ROOT / 'library/panel-design/pets', directory)
        catalog = json.loads((directory / 'catalog.json').read_bytes())
        for change, message in [({'version': 2}, 'Unknown pet catalog format'),
                                ({'first': ['../secret']}, 'Invalid pet asset name'),
                                ({'first': ['absent']}, 'Missing pet asset')]:
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                plugin_panel._pet_assets(directory, json.dumps({**catalog, **change}).encode())
        face = directory / 'bronze-01-face.png'
        face.rename(directory / 'moved.png')
        face.symlink_to(directory / 'moved.png')
        with self.assertRaisesRegex(ValueError, 'Missing pet asset'):
            plugin_panel._pet_assets(directory, json.dumps(catalog).encode())

    def test_mutated_home_model_is_never_served_from_inline_cache(self):
        home_view = plugin_panel.registered_home_view()
        baseline_model = plugin_panel.registered_home_model()
        first = plugin_panel.render_app(home_view, baseline_model)
        second = plugin_panel.render_app(home_view, plugin_panel.registered_home_model())
        self.assertEqual(first, second)
        mutated = plugin_panel.registered_home_model()
        mutated['petRoom']['limits'] = {**mutated['petRoom']['limits'], 'marker': 'mutated-limit'}
        rendered_mutated = plugin_panel.render_app(home_view, mutated)
        self.assertIn('mutated-limit', rendered_mutated)
        self.assertNotIn('mutated-limit', first)
        self.assertEqual(plugin_panel.render_app(home_view, plugin_panel.registered_home_model()), first)
