import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from tools.graph_generated import ASSET_DIR, POLICY_DOC, TOKEN_CSS, check_generated, write_policy_doc
from tools.panel_artifacts import read_panel_artifact


ROOT = Path(__file__).resolve().parents[1]
CONTRACT = Path('tools/maintenance-contract.json')


class GeneratedPanelTests(unittest.TestCase):
    def setUp(self):
        temporary = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(temporary) / 'checkout'
        self.scratch = Path(temporary) / 'scratch'
        self.scratch.mkdir()
        self.enterContext(patch.object(tempfile, 'tempdir', str(self.scratch)))
        shutil.copytree(ROOT / 'panel-ui', self.root / 'panel-ui', ignore=shutil.ignore_patterns('node_modules'))
        shutil.copytree(ROOT / 'figma-bridge', self.root / 'figma-bridge')
        for relative in ('library', 'specs', 'vendor', 'panel-ui/node_modules'):
            (self.root / relative).symlink_to(ROOT / relative, target_is_directory=True)
        for relative in (Path('plugin.json'), CONTRACT, POLICY_DOC):
            (self.root / relative).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / relative, self.root / relative)
        self.contract = json.loads((self.root / CONTRACT).read_bytes())

    def test_clean_build_then_detects_drift_without_rewriting_checkout(self):
        self.assertEqual([], check_generated(self.root, self.contract))
        self.assertEqual([], list(self.scratch.iterdir()))
        missing = ASSET_DIR / 'panel-shell.css'
        stale = ASSET_DIR / 'panels.css'
        obsolete = ASSET_DIR / 'retired.js'
        obsolete_doc = POLICY_DOC.parent / 'retired.md'
        (self.root / missing).unlink()
        (self.root / TOKEN_CSS).unlink()
        modified = (stale, obsolete, POLICY_DOC, obsolete_doc)
        for relative in modified:
            (self.root / relative).write_bytes(b'edited')

        self.assertCountEqual(check_generated(self.root, self.contract), [
            f'Missing generated file {missing}.',
            f'Missing generated file {TOKEN_CSS}.',
            f'Unexpected generated file {obsolete}.',
            f'Unexpected generated file {obsolete_doc}.',
            f'Stale generated file {stale}; regenerate it from its source.',
            f'Stale generated file {POLICY_DOC}; regenerate it from its source.',
        ])
        self.assertFalse((self.root / missing).exists())
        self.assertFalse((self.root / TOKEN_CSS).exists())
        for relative in modified:
            self.assertEqual(b'edited', (self.root / relative).read_bytes())
        self.assertEqual([], list(self.scratch.iterdir()))

    def test_partial_build_failure_cleans_up_and_preserves_current_assets(self):
        entry = self.root / 'panel-ui/src' / self.contract['panelBoundaries']['entry']
        with entry.open('a', encoding='utf-8') as source:
            source.write('\nimport "missing-panel-generation-test-package";\n')
        before = (self.root / TOKEN_CSS).read_bytes()

        findings = check_generated(self.root, self.contract)
        self.assertEqual(1, len(findings), findings)
        self.assertIn('Panel asset regeneration failed', findings[0])
        self.assertIn('missing-panel-generation-test-package', findings[0])
        self.assertEqual(before, (self.root / TOKEN_CSS).read_bytes())
        self.assertEqual([], list(self.scratch.iterdir()))

    def test_real_build_rejects_network_access_from_a_view(self):
        view = self.root / 'panel-ui/src/ReviewPanel.jsx'
        with view.open('a', encoding='utf-8') as source:
            source.write('\nfetch("/unpaired-fixture");\n')
        findings = check_generated(self.root, self.contract)
        self.assertEqual(1, len(findings), findings)
        self.assertIn('Panel asset regeneration failed', findings[0])
        self.assertIn('ReviewPanel.jsx', findings[0])
        self.assertIn('Panels have no network access', findings[0])
        self.assertEqual([], list(self.scratch.iterdir()))

    def test_successful_build_cannot_redefine_the_expected_inventory(self):
        missing = ASSET_DIR / 'panels.js'
        (self.root / missing).unlink()
        build = self.root / 'panel-ui/build.mjs'
        original = build.read_text()
        build.write_text(original + '\nawait (await import("node:fs/promises")).unlink(out + "/panels.js");\n')
        self.assertIn(f'Build did not produce a required panel artifact {missing}.', check_generated(self.root, self.contract))
        self.assertEqual([], list(self.scratch.iterdir()))

    def test_unrunnable_or_empty_build_is_a_finding(self):
        with patch.dict('os.environ', PATH=str(self.scratch)):
            findings = check_generated(self.root, self.contract)
        self.assertEqual(1, len(findings), findings)
        self.assertIn('Cannot regenerate panel assets', findings[0])
        (self.root / 'panel-ui/build.mjs').write_text('')
        findings = check_generated(self.root, self.contract)
        self.assertIn(f'Build did not produce a regular file at {TOKEN_CSS}.', findings)
        self.assertIn(f'Build did not produce a required panel artifact {ASSET_DIR / "panels.js"}.', findings)

    def test_links_and_folders_in_place_of_generated_files_are_refused(self):
        (self.root / 'panel-ui/build.mjs').write_text('')
        output = self.root / POLICY_DOC
        original = output.read_bytes()
        before = output.stat().st_mtime_ns
        write_policy_doc(self.root, self.contract)
        self.assertEqual(before, output.stat().st_mtime_ns, 'an unchanged document is not rewritten')
        output.unlink()
        output.mkdir()
        self.assertIn(f'Invalid generated path {POLICY_DOC}; use a regular file.', check_generated(self.root, self.contract))
        with self.assertRaisesRegex(ValueError, 'Move the existing entry'):
            write_policy_doc(self.root, self.contract)
        output.rmdir()
        outside = self.scratch / 'outside.md'
        outside.write_bytes(original)
        output.symlink_to(outside)
        with self.assertRaisesRegex(ValueError, 'Remove the symbolic link'):
            write_policy_doc(self.root, self.contract)
        output.unlink()
        output.parent.rmdir()
        output.parent.symlink_to(self.scratch, target_is_directory=True)
        self.assertIn(f'Unexpected generated file {POLICY_DOC.parent}.', check_generated(self.root, self.contract))
        self.assertEqual(original, outside.read_bytes())

    def test_policy_projection_follows_boundary_owner(self):
        original = (self.root / POLICY_DOC).read_text(encoding='utf-8')
        policy = self.contract['panelBoundaries']
        owner = policy['bridgeOwner']
        policy['bridgeOwner'] = 'replacement.mjs'
        write_policy_doc(self.root, self.contract)
        current = (self.root / POLICY_DOC).read_text(encoding='utf-8')
        self.assertEqual(original.replace(f'`{owner}` owns native messages', '`replacement.mjs` owns native messages'), current)

    def test_authorized_policy_expansion_passes_after_document_regeneration(self):
        policy = self.contract['panelBoundaries']
        policy['blockedPackages'].append('@fixture/direct-transport')
        (self.root / CONTRACT).write_text(json.dumps(self.contract))
        self.assertIn(f'Stale generated file {POLICY_DOC}; regenerate it from its source.',
                      check_generated(self.root, self.contract))
        write_policy_doc(self.root, self.contract)
        self.assertIn('@fixture/direct-transport', (self.root / POLICY_DOC).read_text())
        self.assertEqual([], check_generated(self.root, self.contract))
        self.assertEqual([], list(self.scratch.iterdir()))

    def test_script_rename_propagates_to_bundle_css_legal_comments_and_runtime_reader(self):
        self.contract['panelArtifacts']['script'] = 'design-panel.js'
        (self.root / CONTRACT).write_text(json.dumps(self.contract))
        stale = ('panels.js', 'panels.css', 'panels.js.LEGAL.txt')
        before = check_generated(self.root, self.contract)
        for name in stale:
            self.assertIn(f'Unexpected generated file {ASSET_DIR / name}.', before)
        subprocess.run(['node', 'panel-ui/build.mjs'], cwd=self.root, check=True, capture_output=True)
        for name in stale:
            (self.root / ASSET_DIR / name).unlink()
        write_policy_doc(self.root, self.contract)
        self.assertEqual([], check_generated(self.root, self.contract))
        for role, name in [('script', 'design-panel.js'), ('bundleStyle', 'design-panel.css')]:
            self.assertEqual(read_panel_artifact(self.root, role), (self.root / ASSET_DIR / name).read_text())


if __name__ == '__main__':
    unittest.main()
