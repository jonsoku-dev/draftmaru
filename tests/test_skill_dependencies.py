"""The skill preflight is local, read-only, and bound to the packaged bytes."""
import contextlib
import hashlib
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import skill_dependencies


class SkillDependencyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='技能 bundle ')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / 'Figma Flow 插件'
        (self.root / 'tools').mkdir(parents=True)
        for name in ('skill_dependencies.py', 'host_versions.py'):
            shutil.copy2(ROOT / 'tools' / name, self.root / 'tools' / name)
        shutil.copytree(ROOT / 'vendor/skills', self.root / 'vendor/skills')
        self.module = skill_dependencies
        self.enterContext(patch.multiple(skill_dependencies, PLUGIN_ROOT=self.root,
                                         MANIFEST=self.root / 'vendor/skills/manifest.json'))

    def manifest(self):
        return json.loads((self.root / 'vendor/skills/manifest.json').read_text())

    def save_manifest(self, value):
        (self.root / 'vendor/skills/manifest.json').write_text(json.dumps(value))

    def test_plugin_paths_and_cli_work_after_relocation_without_home_or_writes(self):
        before = {path.relative_to(self.root): hashlib.sha256(path.read_bytes()).hexdigest()
                  for path in self.root.rglob('*') if path.is_file()}
        with patch.object(Path, 'home', side_effect=AssertionError('global skill lookup forbidden')):
            resolved = self.module.resolve_skill('impeccable')
            self.assertEqual(resolved, (self.root / 'vendor/skills/impeccable/SKILL.md').resolve())
            result = subprocess.run([sys.executable, str(self.root / 'tools/skill_dependencies.py'), '--check'],
                                    cwd=self.temp.name, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(json.loads(result.stdout)['status'], 'ready')
        after = {path.relative_to(self.root): hashlib.sha256(path.read_bytes()).hexdigest()
                 for path in self.root.rglob('*') if path.is_file()}
        self.assertEqual(before, after)

    def test_missing_or_tampered_pinned_files_block(self):
        for identity, relative in [('impeccable', 'reference/adapt.md'), ('impeccable', 'LICENSE'),
                                   ('impeccable', 'SKILL.md')]:
            with self.subTest(identity=identity, relative=relative):
                package = self.root / 'vendor/skills' / identity / relative
                original = package.read_bytes()
                package.unlink()
                with self.assertRaises(ValueError):
                    self.module.verify_bundle()
                package.write_bytes(original + b' tampered')
                with self.assertRaises(ValueError):
                    self.module.verify_bundle()
                package.write_bytes(original)

    def test_unsafe_paths_and_symlink_escape_block(self):
        manifest = self.manifest()
        digest = manifest['skills']['impeccable']['files'].pop('reference/adapt.md')
        manifest['skills']['impeccable']['files']['../outside.md'] = digest
        self.save_manifest(manifest)
        with self.assertRaisesRegex(ValueError, 'safe relative'):
            self.module.verify_bundle()
        manifest = json.loads((ROOT / 'vendor/skills/manifest.json').read_text())
        self.save_manifest(manifest)
        path = self.root / 'vendor/skills/impeccable/reference/adapt.md'
        raw = path.read_bytes()
        outside = Path(self.temp.name) / 'outside.md'
        outside.write_bytes(raw)
        path.unlink()
        path.symlink_to(outside)
        with self.assertRaisesRegex(ValueError, 'symlink'):
            self.module.verify_bundle()

    def test_missing_bundle_blocks_without_global_fallback_and_unknown_ids_fail(self):
        (self.root / 'vendor/skills/impeccable/SKILL.md').unlink()
        with patch.object(Path, 'home', side_effect=AssertionError('global skill lookup forbidden')):
            with self.assertRaises(ValueError):
                self.module.resolve_skill('impeccable')
            with self.assertRaisesRegex(ValueError, 'unknown managed skill'):
                with patch.multiple(skill_dependencies, PLUGIN_ROOT=ROOT, MANIFEST=ROOT / 'vendor/skills/manifest.json'):
                    skill_dependencies.resolve_skill('taste')

    def test_manifest_parent_symlink_is_rejected(self):
        vendor = self.root / 'vendor'
        outside = Path(self.temp.name) / 'outside-vendor'
        vendor.rename(outside)
        vendor.symlink_to(outside, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, 'symlink'):
            self.module.verify_bundle()

    def test_bundle_ships_instructions_only_and_no_upstream_code(self):
        for identity, item in self.manifest()['skills'].items():
            kinds = {Path(name).suffix for name in item['files']}
            self.assertLessEqual(kinds, {'', '.md'}, identity)
        # vendor/skills/README.md says why these two stay out; an update must not bring them back.
        self.assertTrue({'reference/ios.md', 'reference/android.md'}.isdisjoint(self.manifest()['skills']['impeccable']['files']))

    def test_unlisted_package_files_are_rejected(self):
        (self.root / 'vendor/skills/impeccable/untracked.md').write_text('not part of the reviewed source')
        with self.assertRaisesRegex(ValueError, 'complete manifest'):
            self.module.verify_bundle()


    def test_every_manifest_field_is_checked(self):
        def taste(change):
            return lambda manifest: change(manifest['skills']['design-taste-frontend'])
        cases = {
            'unsupported managed skill manifest': [lambda m: m.update(schema='other'), lambda m: m.update(skills=[])],
            'does not match the pinned plugin bundle': [lambda m: m['skills'].pop('design-taste-frontend')],
            'invalid managed skill record': [lambda m: m['skills'].update({'design-taste-frontend': []})],
            'safe relative POSIX path': [taste(lambda s: s.update(directory='vendor\\skills')), taste(lambda s: s.update(entrypoint=None)),
                                         taste(lambda s: s.update(entrypoint='/SKILL.md')), taste(lambda s: s['source'].update(path=''))],
            'skill directory missing': [taste(lambda s: s.update(directory='vendor/skills/absent'))],
            'complete file hashes and license coverage': [taste(lambda s: s.update(files={})), taste(lambda s: s.update(license_files=[]))],
            'source provenance is invalid': [taste(lambda s: s['source'].update(repository='http://example.test/a')),
                                             taste(lambda s: s['source'].update(commit='main')), taste(lambda s: s.update(source=None))],
            'source extras are invalid': [taste(lambda s: s['source'].update(extra_files=None))],
            'invalid SHA256': [taste(lambda s: s['files'].update({'SKILL.md': 'A' * 64}))],
            'entrypoint is not pinned': [taste(lambda s: s.update(entrypoint='OTHER.md'))],
            'license file is not pinned': [taste(lambda s: s.update(license_files=['COPYING']))],
            'license identifier missing': [taste(lambda s: s.update(license=' '))],
        }
        for message, changes in cases.items():
            for index, change in enumerate(changes):
                with self.subTest(message=message, index=index):
                    manifest = json.loads((ROOT / 'vendor/skills/manifest.json').read_text())
                    change(manifest)
                    self.save_manifest(manifest)
                    with self.assertRaisesRegex(ValueError, message):
                        self.module.verify_bundle()

    def test_entrypoint_must_carry_its_own_name(self):
        entry = self.root / 'vendor/skills/design-taste-frontend/SKILL.md'
        entry.write_text(entry.read_text().replace('name: design-taste-frontend', 'name: other', 1))
        manifest = self.manifest()
        manifest['skills']['design-taste-frontend']['files']['SKILL.md'] = hashlib.sha256(entry.read_bytes()).hexdigest()
        self.save_manifest(manifest)
        with self.assertRaisesRegex(ValueError, 'frontmatter identity mismatch: design-taste-frontend'):
            self.module.verify_bundle()

    def test_unlisted_symlink_in_a_package_is_rejected(self):
        (self.root / 'vendor/skills/design-taste-frontend/link').symlink_to(self.root)
        with self.assertRaisesRegex(ValueError, 'contains symlink: design-taste-frontend'):
            self.module.verify_bundle()

    def test_command_reports_ready_or_the_blocking_reason(self):
        def run(*argv):
            out = io.StringIO()
            with patch.object(sys, 'argv', ['skill_dependencies.py', *argv]), contextlib.redirect_stdout(out):
                return self.module.main(), json.loads(out.getvalue())
        self.assertEqual((0, {'status': 'ready', 'skills': ['design-taste-frontend', 'impeccable']}), run('--check'))
        (self.root / 'vendor/skills/manifest.json').unlink()
        code, report = run('--check')
        self.assertEqual((1, 'blocked'), (code, report['status']))
        self.assertIn('manifest missing', report['error'])
        with contextlib.redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit):
            run()
        self.assertIn('use --check', err.getvalue())


if __name__ == '__main__':
    unittest.main()
