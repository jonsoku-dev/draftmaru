"""Regression tests for fixed bugs in CHANGELOG.md that had no direct test.

Git history before 1.13.0 is not public, so the bug list comes from CHANGELOG.md.
Each test names the release that fixed the bug and checks only public behaviour,
so internal refactors keep passing as long as the bug stays fixed.
"""
from pathlib import Path, PurePosixPath
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import check_project
import graph_sync
import plugin_panel


def fixture():
    graph = {'design_system': {'version': 1, 'tokens': {
        'b/size/root': {'type': 'FLOAT', 'value': 16},
        'b/size/alias': {'type': 'FLOAT', 'alias': 'b/size/root'}},
        'components': {'card': {'properties': {'paddingLeft': 'b/size/alias'},
                                'web': {'selector': '#card'},
                                'native': {'mainKeys': ['main'], 'instanceKeys': ['instance']}}}}}
    variables = [
        {'id': 'root', 'name': 'b/size/root', 'resolvedType': 'FLOAT', 'valuesByMode': {'mode': 16},
         'variableCollectionId': 'collection'},
        {'id': 'alias', 'name': 'b/size/alias', 'resolvedType': 'FLOAT',
         'valuesByMode': {'mode': {'type': 'VARIABLE_ALIAS', 'id': 'root'}}, 'variableCollectionId': 'collection'}]
    nodes = [{'id': key, 'type': kind, 'parentId': 'page', 'mainComponentId': 'main', 'paddingLeft': 16,
              'boundVariables': {'paddingLeft': {'type': 'VARIABLE_ALIAS', 'id': 'alias'}}}
             for key, kind in (('main', 'COMPONENT'), ('instance', 'INSTANCE'))]
    native = {'fileKey': 'file', 'pageId': 'page', 'variables': variables, 'nodes': nodes,
              'collections': [{'id': 'collection', 'modes': [{'modeId': 'mode'}], 'defaultModeId': 'mode'}]}
    return graph, native


class MacTemporaryFolderAlias(unittest.TestCase):
    """1.10.0: a re-check must find the same input when /var and /private/var are mixed."""

    def macos(self):
        aliases = {Path('/var'): Path('/private/var'), Path('/tmp'): Path('/private/tmp'), Path('/etc'): Path('/private/etc')}
        real_is_symlink, real_resolve = Path.is_symlink, Path.resolve
        def is_symlink(path):
            return path in aliases or real_is_symlink(path)
        def resolve(path, strict=False):
            return aliases.get(path) or real_resolve(path, strict=strict)
        return [patch.object(check_project.sys, 'platform', 'darwin'),
                patch.object(Path, 'is_symlink', is_symlink), patch.object(Path, 'resolve', resolve)]

    def test_both_spellings_of_a_temporary_project_name_the_same_path(self):
        patches = self.macos()
        for item in patches:
            item.start()
            self.addCleanup(item.stop)
        short = check_project.project_path('/var/folders/ab/T/project/brief.md')
        long = check_project.project_path('/private/var/folders/ab/T/project/brief.md')
        self.assertEqual(short, long)
        self.assertEqual(PurePosixPath(short), PurePosixPath('/private/var/folders/ab/T/project/brief.md'))

    def test_the_system_alias_is_not_reported_as_a_user_symlink(self):
        patches = self.macos()
        for item in patches:
            item.start()
            self.addCleanup(item.stop)
        self.assertFalse(check_project.has_symlink(Path('/var/folders/ab/T/project')))
        self.assertFalse(check_project.has_symlink(Path('/tmp/project')))

    def test_a_link_the_user_made_is_still_reported(self):
        with patch.object(Path, 'is_symlink', lambda path: path == Path('/work/linked')), \
                patch.object(Path, 'resolve', lambda path, strict=False: Path('/elsewhere') if path == Path('/work/linked') else path):
            self.assertTrue(check_project.has_symlink(Path('/work/linked/project')))

    def test_other_systems_keep_the_path_they_were_given(self):
        with patch.object(check_project.sys, 'platform', 'linux'):
            self.assertEqual(check_project.project_path('/var/tmp/project'), Path('/var/tmp/project'))


class StoredPlanAliasCycle(unittest.TestCase):
    """1.9.1: the faster Design sync still rejects a native alias cycle instead of looping."""

    def test_a_self_alias_is_rejected(self):
        graph, native = fixture()
        plan = graph_sync.build_plan(graph, native)
        native['variables'][0]['valuesByMode']['mode'] = {'type': 'VARIABLE_ALIAS', 'id': 'root'}
        with self.assertRaisesRegex(ValueError, 'native alias cycle'):
            graph_sync.normalize(native, plan)

    def test_a_two_variable_cycle_is_rejected(self):
        graph, native = fixture()
        plan = graph_sync.build_plan(graph, native)
        native['variables'][0]['valuesByMode']['mode'] = {'type': 'VARIABLE_ALIAS', 'id': 'alias'}
        with self.assertRaisesRegex(ValueError, 'native alias cycle'):
            graph_sync.normalize(native, plan)

    def test_the_acyclic_file_still_verifies(self):
        graph, native = fixture()
        plan = graph_sync.build_plan(graph, native)
        before, _ = graph_sync.verify_readback(plan, graph_sync.normalize(native, plan))
        self.assertEqual(before, {'b/size/root': 16, 'b/size/alias': 16})


class PanelTranslationsReadOnce(unittest.TestCase):
    """1.9.1: one Design panel render reads each translation file once, and edits show on the next render."""

    def render(self):
        return graph_sync.graph_panel('discovery', {'file_key': 'file', 'page_id': 'page'}, session='fixed')

    def test_each_locale_file_is_read_once_per_render(self):
        locales = (plugin_panel.BRIDGE / 'locales').resolve()
        reads = []
        original = Path.read_text
        def counting(path, *args, **kwargs):
            if path.resolve().parent == locales:
                reads.append(path.name)
            return original(path, *args, **kwargs)
        with patch.object(Path, 'read_text', counting):
            self.render()
        self.assertTrue(reads)
        self.assertEqual(sorted(reads), sorted(set(reads)))

    def test_a_translation_edit_reaches_the_next_render(self):
        locales = plugin_panel.BRIDGE / 'locales'
        source = locales / 'graph.json'
        original = Path.read_text
        marker = 'Regression marker 91c2'
        def edited(path, *args, **kwargs):
            text = original(path, *args, **kwargs)
            if path.resolve() == source.resolve():
                import json
                catalog = json.loads(text)
                catalog = {key: {code: marker for code in values} for key, values in catalog.items()}
                return json.dumps(catalog)
            return text
        first = self.render()
        with patch.object(Path, 'read_text', edited):
            second = self.render()
        self.assertNotIn(marker, first)
        self.assertIn(marker, second)
        self.assertNotIn(marker, self.render())


if __name__ == '__main__':
    unittest.main()
