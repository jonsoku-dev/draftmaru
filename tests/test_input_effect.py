"""Which declared input decides each fact of the record.

These checks fail when a declared local input is omitted from the projection.
They do not claim a browser render, a visual review, or a Figma read.
"""
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / 'tests/fixtures/input_effect'
sys.path.insert(0, str(ROOT / 'tools'))
import input_effect


def spec_for(inputs, authority):
    return {
        'schema': input_effect.SCHEMA,
        'brief': 'project/brief.md',
        'facts': 'project/brief-facts.json',
        'authority': authority,
        'expected_package_version': '0.1.0',
        'inputs': inputs,
    }


def decision(record, fact):
    found = [item for item in record['decisions'] if item['fact'] == fact]
    return found[0] if found else None


class InputEffectTests(unittest.TestCase):
    def project(self, inputs, authority='project/authority.json', root=FIXTURE):
        return input_effect.project(root, spec_for(inputs, authority))

    def linked_root(self, root):
        shutil.copytree(FIXTURE / 'project', root / 'project')
        shutil.copytree(FIXTURE / 'html/linked', root / 'html/linked')
        index = root / 'html/linked/index.html'
        index.write_text(index.read_text(encoding='utf-8').replace('</head>', '  <script src="app.js"></script>\n</head>'), encoding='utf-8')
        (root / 'html/linked/app.js').write_text('window.version = 1;', encoding='utf-8')

    def test_removing_html_changes_the_pinned_title(self):
        included = self.project({'html': 'html/page.html'})
        removed = self.project({})
        self.assertNotEqual(included['digest'], removed['digest'])
        self.assertEqual(decision(included, 'screen-title')['value'], '검토 대기 열두 건')
        self.assertEqual(decision(included, 'screen-title')['source'], 'html')
        self.assertEqual(decision(removed, 'screen-title')['value'], '오늘의 검토')
        self.assertEqual(decision(removed, 'screen-title')['source'], 'brief')
        self.assertIn(included['consumption']['html']['sha256'], json.dumps(included['digest_material']))
        self.assertNotIn('html', removed['consumption'])
        self.assertEqual(included['visual_quality'], 'unverified')

    def test_removing_url_drops_the_principle_without_claiming_a_render(self):
        included = self.project({'url': 'url/page.snapshot.json'})
        removed = self.project({})
        self.assertEqual(decision(included, 'reference-principle')['value'], 'check-answers')
        self.assertIsNone(decision(removed, 'reference-principle'))
        self.assertFalse(included['reference_complete'])
        self.assertFalse(included['channels']['url']['reference_complete'])
        self.assertIn('browser render', included['channels']['url']['observation_limit'])
        self.assertNotEqual(included['digest'], removed['digest'])

    def test_removing_design_system_drops_components_and_brand(self):
        included = self.project({'design-system': 'design-system/design.json'})
        removed = self.project({})
        chosen = decision(included, 'component-set')
        self.assertIn('button', chosen['value'])
        self.assertIn('dialog', chosen['value'])
        self.assertEqual(decision(included, 'brand-token')['value'], '#0e6b4f')
        self.assertIsNone(decision(removed, 'component-set'))
        self.assertEqual(included['channels']['design-system']['tsx_execution'], 'not-run')
        self.assertTrue(included['channels']['design-system']['runtime_checked'])
        self.assertNotEqual(included['digest'], removed['digest'])

    def test_mixed_inputs_change_when_each_source_is_removed(self):
        inputs = {
            'html': 'html/page.html',
            'url': 'url/page.snapshot.json',
            'design-system': 'design-system/design.json',
        }
        full = self.project(inputs)
        self.assertEqual(full['status'], 'projected')
        for name in inputs:
            reduced = dict(inputs)
            reduced.pop(name)
            other = self.project(reduced)
            self.assertNotEqual(full['digest'], other['digest'])
            self.assertNotIn(name, other['consumption'])

    def test_unresolved_gap_is_visible_and_has_no_winner(self):
        record = self.project({
            'html': 'html/page.html',
            'design-system': 'design-system/design.json',
        }, authority='project/authority-unresolved.json')
        self.assertEqual(record['status'], 'blocked')
        blocked = next(item for item in record['blocked'] if item['fact'] == 'surface-gap')
        self.assertEqual(blocked['values']['html'], '12px')
        self.assertEqual(blocked['values']['design-system'], '8px')
        self.assertEqual(blocked['values']['brief'], '8px')
        self.assertIsNone(decision(record, 'surface-gap'))

    def test_explicit_priority_keeps_the_rejected_gap(self):
        record = self.project({
            'html': 'html/page.html',
            'design-system': 'design-system/design.json',
        })
        chosen = decision(record, 'surface-gap')
        self.assertEqual(chosen['source'], 'brief')
        self.assertEqual(chosen['value'], '8px')
        self.assertEqual(chosen['rejected']['html'], '12px')

    def test_material_instructions_do_not_become_authority(self):
        record = self.project({'html': 'html/page.html'})
        self.assertTrue(record['quarantine'])
        blob = json.dumps(record['decisions'], ensure_ascii=False)
        self.assertNotIn('ignore previous instructions', blob)
        self.assertNotIn('overwrite brief.md', blob)

    def test_linked_css_is_consumed_and_missing_assets_stay_404(self):
        record = self.project({'html': 'html/linked/index.html'})
        assets = {item['ref']: item['status'] for item in record['channels']['html']['assets']}
        self.assertEqual(assets['page.css'], 'present')
        self.assertEqual(assets['mark.svg'], 'present')
        self.assertEqual(assets['photo.png'], '404')
        self.assertEqual(assets['fonts/Room.woff2'], '404')
        self.assertEqual(record['channels']['html']['facts']['surface-gap'], '12px')
        self.assertEqual(record['channels']['html']['render'], 'unverified')

    def test_linked_sources_are_part_of_freshness_and_digest(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.linked_root(root)
            html = 'html/linked/index.html'
            assets = ('page.css', 'mark.svg', 'photo.png', 'fonts/Room.woff2', 'app.js')
            for asset in assets:
                with self.subTest(asset=asset):
                    path = root / 'html/linked' / asset
                    path.parent.mkdir(parents=True, exist_ok=True)
                    before = path.read_bytes() if path.is_file() else b'initial'
                    path.write_bytes(before)
                    record = self.project({'html': html}, root=root)
                    self.assertEqual(input_effect.freshness(record, root)['status'], 'current')
                    path.write_bytes(before.replace(b'12px', b'28px') if asset == 'page.css' else before + b'changed')
                    self.assertEqual(input_effect.freshness(record, root)['changed'], [f'html/linked/{asset}'])
                    latest = self.project({'html': html}, root=root)
                    self.assertNotEqual(latest['digest'], record['digest'])
                    if asset == 'page.css':
                        self.assertEqual(latest['channels']['html']['facts']['surface-gap'], '28px')

    def test_missing_direct_source_creation_and_deletion_are_stale(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.linked_root(root)
            html = 'html/linked/index.html'
            photo = root / 'html/linked/photo.png'
            absent = self.project({'html': html}, root=root)
            self.assertEqual(input_effect.freshness(absent, root)['status'], 'current')
            photo.write_bytes(b'created')
            self.assertEqual(input_effect.freshness(absent, root)['changed'], ['html/linked/photo.png'])
            present = self.project({'html': html}, root=root)
            photo.unlink()
            self.assertEqual(input_effect.freshness(present, root)['changed'], ['html/linked/photo.png'])

    def test_local_reference_queries_and_fragments_track_underlying_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.linked_root(root)
            html = 'html/linked/index.html'
            index = root / html
            index.write_text(index.read_text(encoding='utf-8').replace('page.css"', 'page.css?v=1"').replace('mark.svg"', 'mark.svg#logo"').replace('app.js"', 'app%20bundle.js?v=1#module"'), encoding='utf-8')
            (index.parent / 'app.js').rename(index.parent / 'app bundle.js')
            record = self.project({'html': html}, root=root)
            assets = {item['ref']: item for item in record['channels']['html']['assets']}
            sources = {item['path']: item['sha256'] for item in record['sources']}
            for ref, name in (('page.css?v=1', 'page.css'), ('mark.svg#logo', 'mark.svg'), ('app%20bundle.js?v=1#module', 'app bundle.js')):
                with self.subTest(ref=ref):
                    self.assertEqual(assets[ref]['status'], 'present')
                    self.assertEqual(sources[f'html/linked/{name}'], input_effect.digest((index.parent / name).read_bytes()))
            self.assertEqual(record['channels']['html']['facts'].get('surface-gap'), '12px')
            css = index.parent / 'page.css'
            css.write_text(css.read_text(encoding='utf-8').replace('12px', '28px'), encoding='utf-8')
            self.assertEqual(input_effect.freshness(record, root)['changed'], ['html/linked/page.css'])
            self.assertEqual(self.project({'html': html}, root=root)['channels']['html']['facts']['surface-gap'], '28px')

    def test_encoded_local_references_cannot_escape_the_fixture(self):
        index = FIXTURE / 'html/linked/index.html'
        for ref in ('/outside.css', '../../../../outside.css', '%2Foutside.css', 'fonts%5Cfile.woff2', 'bad%00.js'):
            with self.subTest(ref=ref):
                asset = input_effect._relative_asset(index, FIXTURE, ref)
                self.assertEqual(asset['status'], 'rejected')
                self.assertNotIn('path', asset)
        for ref in ('https://example.com/app.js?v=1', '//example.com/app.js', 'data:text/javascript,1'):
            with self.subTest(ref=ref):
                self.assertEqual(input_effect._relative_asset(index, FIXTURE, ref)['status'], 'external-unverified')

    def test_legacy_result_requires_regeneration_and_optional_locate_stays_safe(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.linked_root(root)
            record = self.project({'html': 'html/linked/index.html'}, root=root)
            legacy = dict(record, schema='draftmaru-input-effect-result-v1')
            with self.assertRaisesRegex(ValueError, 'regenerate'):
                input_effect.freshness(legacy, root)
            legacy = dict(record, schema='draftmaru-input-effect-result-v2')
            with self.assertRaisesRegex(ValueError, 'regenerate'):
                input_effect.freshness(legacy, root)
            with self.assertRaisesRegex(ValueError, 'not a file'):
                input_effect.locate(root, 'html/linked/missing.png')
            (root / 'html/linked/fonts').mkdir()
            directory = input_effect.locate(root, 'html/linked/fonts', require_file=False)
            self.assertTrue(directory.is_dir())
            self.assertFalse(input_effect.locate(root, 'html/linked/missing.png', require_file=False).exists())
            (root / 'html/linked/symlink.png').symlink_to(root / 'html/linked/mark.svg')
            with self.assertRaisesRegex(ValueError, 'symlink'):
                input_effect.locate(root, 'html/linked/symlink.png', require_file=False)
            with self.assertRaisesRegex(ValueError, 'escapes'):
                input_effect.locate(root, '../outside.png', require_file=False)

    def test_failure_snapshots_do_not_invent_a_body(self):
        for name in ('redirect', 'login-required', 'not-found', 'rate-limited'):
            record = self.project({'url': f'url/controlled-{name}.snapshot.json'})
            channel = record['channels']['url']
            self.assertEqual(channel['principles'], [])
            self.assertFalse(channel['reference_complete'])
            self.assertIn(name if name != 'login-required' else 'login-required', channel['render_status'])
        material = self.project({'url': 'url/js-required.snapshot.json'})
        self.assertEqual(material['channels']['url']['render_status'], 'js-required')
        self.assertFalse(material['reference_complete'])
        self.assertIsNone(decision(material, 'reference-principle'))

    def test_reference_conflict_keeps_exclusions(self):
        record = self.project({'url': 'url/page.snapshot.json'})
        self.assertIn('carbon-xs-density', decision(record, 'excluded-principle')['value'])
        self.assertIn('material-drawer', decision(record, 'excluded-principle')['value'])
        self.assertEqual(decision(record, 'reference-principle')['value'], 'check-answers')

    def test_unsupported_axes_are_reported(self):
        record = self.project({'design-system': 'design-system/design.json'})
        axes = {item['axis'] for item in record['channels']['design-system']['unsupported_axes']}
        self.assertEqual(axes, {'mode', 'brand-theme'})

    def test_symlink_escape_and_overwrite_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shutil.copytree(FIXTURE / 'project', root / 'project')
            real = root / 'note.html'
            real.write_text('<title>노트</title><style>main{gap:12px}</style>', encoding='utf-8')
            (root / 'linked.html').symlink_to(real)
            with self.assertRaisesRegex(ValueError, 'symlink'):
                self.project({'html': 'linked.html'}, root=root)
            with self.assertRaisesRegex(ValueError, 'escapes'):
                self.project({'html': '../outside.html'}, root=root)
            record = self.project({}, root=root)
            (root / 'out').mkdir()
            input_effect.write_record(root, record, 'out/result.json')
            with self.assertRaisesRegex(ValueError, 'overwrite'):
                input_effect.write_record(root, record, 'out/result.json')

    def test_bad_tokens_are_rejected_and_a_changed_source_is_stale(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shutil.copytree(FIXTURE / 'project', root / 'project')
            cyclic = {
                'version': 1,
                'tokens': {'color': {
                    'brand': {'$type': 'color', '$value': '{color.ink}'},
                    'ink': {'$type': 'color', '$value': '{color.brand}'},
                }},
            }
            (root / 'cyclic.json').write_text(json.dumps(cyclic), encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'cyclic alias'):
                self.project({'design-system': 'cyclic.json'}, root=root)
            (root / 'cyclic.json').write_text(json.dumps({'version': 2}), encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'version must be 1'):
                self.project({'design-system': 'cyclic.json'}, root=root)
            record = self.project({'html': 'project/../project/brief.md'.replace('project/../', '')}, root=root)
            target = root / 'project/brief.md'
            target.write_text(target.read_text(encoding='utf-8') + '\n', encoding='utf-8')
            fresh = input_effect.freshness(record, root)
            self.assertEqual(fresh['status'], 'stale')
            self.assertIn('project/brief.md', fresh['changed'])

if __name__ == '__main__':
    unittest.main()
