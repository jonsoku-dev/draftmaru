import copy
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch
import os

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE / 'tools'))
from design_system import compile_design, render
from token_code_scope import analyze, apply_plan, apply_changes, digest


class TokenCodeScopeTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / 'project'
        shutil.copytree(BASE / 'examples/review-cards', self.root)
        self.before = json.loads((self.root / 'design.json').read_text())
        self.after = copy.deepcopy(self.before)
        self.after['tokens']['palette']['blue']['$value'] = '#112233'

    def tearDown(self):
        self.temp.cleanup()

    def test_consumers_and_guarded_apply(self):
        css = self.root / 'app/style.css'
        css.write_text(css.read_text() + '\n/* preserved comment */\n\n  .primary:hover { background: #123456; }\n')
        untouched = css.read_bytes()
        expected_line = css.read_text().splitlines().index('  .primary:hover { background: #123456; }') + 1
        report = analyze(self.root, self.before, self.after)
        uses = report['observed_consumers']
        self.assertTrue(any(u['class'] == 'button--secondary' and u['screen_ids'] == ['SCR-CARDS-REVIEW'] for u in uses))
        self.assertTrue(any(o['selector'] == '.primary:hover' and o['value'] == '#123456' and o['line'] == expected_line for o in report['possible_overrides']))
        self.assertEqual([p['path'] for p in report['plan']], ['app/tokens.css'])
        apply_plan(self.root, report['plan'])
        self.assertEqual((self.root / 'app/style.css').read_bytes(), untouched)
        self.assertEqual(analyze(self.root, self.before, self.after)['plan'], [])
        with self.assertRaisesRegex(ValueError, 'stale'):
            apply_plan(self.root, report['plan'])

    def test_js_class_has_typed_graph_candidate(self):
        after = copy.deepcopy(self.before)
        after['tokens']['palette']['pale']['$value'] = '#aabbcc'
        report = analyze(self.root, self.before, after)
        entry = next(u for u in report['observed_consumers'] if u['source'] == 'app/rules/list.js' and u['class'] == 'card--default')
        self.assertIn('CODE-CARDS-LIST', entry['code_ids'])
        self.assertIn(['SCR-CARDS-LIST', 'STATE-CARDS-LIST', 'CODE-CARDS-LIST'], entry['candidate_screen_traces'])

    def test_js_classes_are_read_from_every_argument(self):
        html, script = self.root / 'app/index.html', self.root / 'app/rules/list.js'
        html.write_text(html.read_text().replace('button--secondary', 'other'))
        original = script.read_text()
        for code, classes in (
                ("node.className = 'button button--secondary';", ['button', 'button--secondary']),
                ("node.classList.add('button', 'button--secondary');", ['button', 'button--secondary']),
                ("node.classList.add(\n  name,\n  'button--secondary', kind('x'));", ['button--secondary']),
                ("node.classList.replace('other', \"button--secondary\");", ['other', 'button--secondary']),
                ("node.setAttribute('class', 'button button--secondary');", ['button', 'button--secondary']),
                ("node.classList.toggle('button--secondary', kind === 'button');", ['button--secondary']),
                ("node.classList.toggle('other', kind === 'button--secondary');", None),
                ("node.setAttribute('title', 'button--secondary');", None)):
            with self.subTest(code):
                script.write_text(original + '\n' + code + '\n')
                uses = [use['co_classes'] for use in analyze(self.root, self.before, self.after)['observed_consumers'] if use['class'] == 'button--secondary']
                self.assertEqual(uses, [classes] * len(uses))
                self.assertEqual(bool(uses), classes is not None)

    def test_a_regular_expression_does_not_hide_the_code_after_it(self):
        html, script = self.root / 'app/index.html', self.root / 'app/rules/list.js'
        html.write_text(html.read_text().replace('button--secondary', 'other'))
        original = script.read_text()
        for code in (r"""const escape = s => s.replace(/&/g, '&amp;').replace(/"/g, '&quot;').replace(/'/g, '&#39;');""",
                     r"""const plain = s.replace(
  /["'`]/g, '');""",
                     r"""const isShort = s => /don't/.test(s);""",
                     r"""function test(s) { return /[/'"]/.test(s); }""",
                     r"""const found = s.match(/https?:\/\//) && add('x');""",
                     r"""const half = (a / b) / c; const text = "it's 1/2"; const next = a[0] / 2 + ' / ';""",
                     r"""list( // don't / stop
  /* it's / fine */ a / b);"""):
            with self.subTest(code):
                script.write_text(f"{original}\n{code} node.className = 'button--secondary';\n")
                uses = [use for use in analyze(self.root, self.before, self.after)['observed_consumers'] if use['class'] == 'button--secondary']
                self.assertEqual({use['line'] for use in uses}, {len(script.read_text().splitlines())})

    def test_missing_runtime_use_is_gap(self):
        html = self.root / 'app/index.html'
        html.write_text(html.read_text().replace('button--secondary', 'other'))
        report = analyze(self.root, self.before, self.after)
        self.assertTrue(any('button--secondary' in gap for gap in report['gaps']))

    def test_preflight_and_rollback(self):
        paths = ['design.json', 'app/tokens.css']
        originals = [(self.root / p).read_bytes() for p in paths]
        changes = [{'path': p, 'preimage_sha256': digest(content), 'content': 'replacement'} for p, content in zip(paths, originals)]
        real_replace = os.replace
        def fail_second(src, dst):
            if Path(dst).resolve() == (self.root / paths[1]).resolve():
                raise OSError('injected failure')
            return real_replace(src, dst)
        with patch('token_code_scope.os.replace', side_effect=fail_second):
            with self.assertRaisesRegex(OSError, 'injected failure'):
                apply_changes(self.root, changes)
        self.assertEqual([(self.root / p).read_bytes() for p in paths], originals)
        os.link(self.root / paths[1], self.root / 'hardlink')
        with self.assertRaisesRegex(ValueError, 'regular file'):
            apply_changes(self.root, changes)
        self.assertEqual((self.root / paths[0]).read_bytes(), originals[0])

    def test_comments_and_strings_not_consumers(self):
        html = self.root / 'app/index.html'
        html.write_text(html.read_text().replace('button--secondary', 'other'))
        js = self.root / 'app/rules/list.js'
        js.write_text(js.read_text() + "\n// x.className = 'button--secondary';\nconst s = \"x.className = 'button--secondary'\";\n")
        css = self.root / 'app/style.css'
        css.write_text(css.read_text() + '\n/* .primary:hover { background: red; } */\n')
        report = analyze(self.root, self.before, self.after)
        self.assertFalse(any(u['class'] == 'button--secondary' for u in report['observed_consumers']))
        self.assertFalse(any(o['value'] == 'red' for o in report['possible_overrides']))

    def test_empty_classes_are_read(self):
        html = self.root / 'app/index.html'
        html.write_text(html.read_text().replace('<body>', '<body><div class></div>'))
        js = self.root / 'app/rules/list.js'
        js.write_text(js.read_text() + "\nnode.className = '';\nnode.classList.add('');\n")
        report = analyze(self.root, self.before, self.after)
        self.assertTrue(any(u['class'] == 'button--secondary' for u in report['observed_consumers']))

    def test_a_url_in_css_does_not_hide_the_rest_of_its_line(self):
        css = self.root / 'app/style.css'
        css.write_text(css.read_text() + '\n.primary { border-image: url(https://example.com/a.png); color: var(--color-brand); } .primary.last { background: #333333; }\n')
        report = analyze(self.root, self.before, self.after)
        self.assertTrue(any(u['css_source'] == 'app/style.css' and u['property'] == 'color' for u in report['observed_consumers']))
        self.assertTrue(any(o['value'] == '#333333' for o in report['possible_overrides']))

    def test_a_file_that_is_not_utf8_is_listed_and_the_rest_is_read(self):
        for name in ('app/style.css', 'app/rules/list.js'):
            path = self.root / name
            path.write_bytes(path.read_bytes() + b'\n/* caf\xe9 */\n')
        report = analyze(self.root, self.before, self.after)
        self.assertEqual([x['source'] for x in report['unknowns'] if 'not UTF-8' in x['reason']], ['app/style.css', 'app/rules/list.js'])
        self.assertTrue(any(u['class'] == 'button--secondary' for u in report['observed_consumers']))

    def test_untracked_runtime_and_selectors_report_unknown(self):
        (self.root / 'app/extra.ts').write_text("const shade = 'var(--color-brand)';")
        css = self.root / 'app/style.css'
        css.write_text(css.read_text() + '\n#special { color: var(--color-brand); }\n')
        html = self.root / 'app/index.html'
        html.write_text(html.read_text().replace('<body>', '<body><div style="color:var(--color-brand)"></div>'))
        report = analyze(self.root, self.before, self.after)
        self.assertTrue(any(x['source'] == 'app/extra.ts' and 'not bound' in x['reason'] for x in report['unknowns']))
        self.assertTrue(any(x.get('selector') == '#special' and 'no class' in x['reason'] for x in report['unknowns']))
        self.assertTrue(any(x['source'] == 'app/index.html' and 'inline style' in x['reason'] for x in report['unknowns']))

    def test_missing_generated_binding_blocks_change(self):
        path = self.root / 'bindings.json'
        bindings = json.loads(path.read_text())
        bindings['evidence']['CODE-CARDS-APP'].remove('app/tokens.css')
        path.write_text(json.dumps(bindings))
        with self.assertRaisesRegex(ValueError, 'not bound'):
            analyze(self.root, self.before, self.after)

    def test_css_drift_never_overwritten(self):
        css = self.root / 'app/tokens.css'
        css.write_text(css.read_text() + '/* user edit */\n')
        with self.assertRaisesRegex(ValueError, 'refusing overwrite'):
            analyze(self.root, self.before, self.after, apply=True)
        self.assertIn('user edit', css.read_text())
        components = self.root / 'app/components.css'
        components.write_text(components.read_text() + '/* custom */\n')
        report = analyze(self.root, self.before, self.before)
        self.assertTrue(any('components.css' in g for g in report['gaps']))

    def test_single_pass_css_masks_multiline_comments_and_preserves_override_order(self):
        css = self.root / 'app/style.css'
        css.write_text(
            css.read_text()
            + '\n/* line 1\n   .primary { background: #abcdef; }\n   line 3 */\n'
            + '.primary.first { background: #111111; }\n'
            + '.primary.second { background: #222222; }\n'
        )
        first = analyze(self.root, self.before, self.after)
        overrides = [o for o in first['possible_overrides'] if o['value'] in {'#111111', '#222222', '#abcdef'}]
        self.assertEqual(list(dict.fromkeys(o['value'] for o in overrides)), ['#111111', '#222222'])
        self.assertGreater(len(overrides), 2)
        self.assertEqual([o['value'] for o in overrides], sorted((o['value'] for o in overrides)))
        same_ref = analyze(self.root, self.before, self.before)
        same_copy = analyze(self.root, self.before, copy.deepcopy(self.before))
        self.assertEqual(same_ref, same_copy)
        self.assertEqual(same_ref['possible_overrides'], [])
        self.assertEqual(same_ref['observed_consumers'], [])

    def css_proposals(self):
        import io
        import token_code_scope
        before_path = self.root / 'before.json'
        after_path = self.root / 'after.json'
        before_path.write_text(json.dumps(self.before), encoding='utf-8')
        after_path.write_text(json.dumps(self.after), encoding='utf-8')
        buf = io.StringIO()
        with patch.object(sys, 'argv', ['token_code_scope.py', '--project', str(self.root), '--before', str(before_path), '--after', str(after_path), '--css-proposals']), \
             patch('sys.stdout', buf):
            code = token_code_scope.main()
        self.assertEqual(code, 0)
        return json.loads(buf.getvalue())['css_diff_proposals']

    def test_css_proposals_hold_the_declarations_that_changed(self):
        blue = self.before['tokens']['palette']['blue']
        self.before['tokens']['link'] = {'$type': 'color', '$value': '{palette.blue}'}
        self.before['token_modes'] = ['Light', 'Dark']
        for name, modes, change, expected in (
                ('base', {'Dark': '#99bbff'}, {'$value': '#112233'}, [(None, '--palette-blue: #112233;')]),
                ('mode', {'Dark': '#99bbff'}, {'$valuesByMode': {'Dark': '#ff0000'}}, [('Dark', '--palette-blue: #ff0000;')])):
            with self.subTest(name):
                blue['$valuesByMode'] = modes
                (self.root / 'app/tokens.css').write_text(render(compile_design(self.before), True)[1])
                self.after = copy.deepcopy(self.before)
                self.after['tokens']['palette']['blue'].update(change)
                self.assertEqual([(row.get('mode'), row['declaration']) for row in self.css_proposals()], expected)

        self.after = copy.deepcopy(self.before)
        self.after['tokens']['link']['$value'] = '{palette.pale}'
        self.assertIn('--link: var(--palette-pale);', [row['declaration'] for row in self.css_proposals()])

    def test_cli_css_proposals_flag_emits_diff_proposals(self):
        self.after['tokens']['ratio'] = {'$type': 'number', '$value': 1.5}
        self.after['tokens']['family'] = {'$type': 'fontFamily', '$value': 'Source Sans 3'}
        props = self.css_proposals()
        self.assertTrue(any(p['token'] == 'palette.blue' and p['proposed_value'] == '#112233' for p in props))
        self.assertEqual([p['declaration'] for p in props if p['token'] in ('family', 'ratio')], ['--family: "Source Sans 3";', '--ratio: 1.5;'])


if __name__ == '__main__':
    unittest.main()
