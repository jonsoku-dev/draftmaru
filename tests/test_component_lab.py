"""Token extraction and one-literal changes, on a synthetic pinned source instead of the real library."""
import contextlib
import hashlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import component_lab
import native_edit

COLORS = ('accent', 'on-accent', 'background-body', 'background-surface', 'text-primary', 'error', 'on-error')
TOKENS = '\n'.join([f"'--color-{name}': 'light-dark(#0064E0, #0171E3)'," for name in COLORS]
                   + ["'--size-element-sm': '28px',", "'--size-element-md': '2rem',", "'--size-element-lg': '40px',",
                      "'--radius-element': '8px',", "'--spacing-6': '1.5rem',"]) + '\n'
BUTTON = 'const styles = {\n  primary: {},\n  ghost: {},\n};\n'
FIELDS = ('color', 'backgroundColor', 'height', 'borderRadius', 'gap')
VALUES = {'color': ('color/accent', {'r': 0, 'g': 0, 'b': 0, 'a': 1}), 'backgroundColor': ('color/error', {'r': 0, 'g': 0, 'b': 0, 'a': 1}),
          'height': ('size/element-md', 32), 'borderRadius': ('radius/element', 8), 'gap': ('spacing/6', 24)}


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


class ComponentLabTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.source = self.root / 'src'
        for name, text in (('theme/tokens.stylex.ts', TOKENS), ('Button/Button.tsx', BUTTON)):
            path = self.source / name
            path.parent.mkdir(parents=True)
            path.write_text(text)
        self.mapping = {'revision': 'a' * 40, 'props': {'variant': ['primary', 'ghost']},
                        'files': {'theme/tokens.stylex.ts': sha(TOKENS), 'Button/Button.tsx': sha(BUTTON)}}
        self.write_mapping()
        patcher = mock.patch.object(component_lab, 'MAPPING', self.root / 'mapping.json')
        patcher.start()
        self.addCleanup(patcher.stop)
        self.spec = {'source': str(self.source), 'revision': 'a' * 40}
        self.lab = {'revision': 'a' * 40, 'instances': [{'id': '3:1', 'main': '2:1'}],
                    'variants': [{'id': '2:1', 'binding_candidates': [
                        {'node': f'2:{10 + i}', 'field': field, 'token': VALUES[field][0], 'before': VALUES[field][1]}
                        for i, field in enumerate(FIELDS)]}, {'id': '2:2', 'binding_candidates': []}]}

    def write_mapping(self):
        (self.root / 'mapping.json').write_text(json.dumps(self.mapping))

    def replace_source(self, name, text):
        (self.source / name).write_text(text)
        self.mapping['files'][name] = sha(text)
        self.write_mapping()

    def observation(self, **extra):
        path = self.root / 'readback.json'
        path.write_text(json.dumps({'fileKey': 'demo', 'pageId': '1:1', **extra}))
        return path

    def run_main(self, *args, out='plan.json'):
        argv = ['component_lab.py', '--source', str(self.source), '--file-key', 'demo', '--page-id', '1:1',
                '--out', str(self.root / out), *map(str, args)]
        stdout, stderr = io.StringIO(), io.StringIO()
        with mock.patch.object(sys, 'argv', argv), contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            try:
                component_lab.main()
            except SystemExit as exc:
                return exc.code, stderr.getvalue()
        return json.loads((self.root / out).read_text()), json.loads(stdout.getvalue())

    def test_extract_reads_both_modes_converts_rem_and_pins_each_file(self):
        pins = []
        modes = component_lab.extract(self.spec, pins)['modes']
        self.assertEqual(modes['Light']['color']['accent']['$value'], '#0064E0')
        self.assertEqual(modes['Dark']['color']['accent']['$value'], '#0171E3')
        self.assertEqual(modes['Light']['size'], {'element-sm': {'$type': 'number', '$value': 28.0},
                                                  'element-md': {'$type': 'number', '$value': 32.0},
                                                  'element-lg': {'$type': 'number', '$value': 40.0}})
        self.assertEqual(modes['Dark']['button']['primary']['$value'], '{color.accent}')
        self.assertEqual([p['sha256'] for p in pins], [sha(TOKENS), sha(BUTTON)])

    def test_extract_refuses_a_source_that_is_not_the_pinned_one(self):
        cases = {
            'pinned Astryx': lambda: self.spec.update(revision='b' * 40),
            'Changed Astryx': lambda: (self.source / 'Button/Button.tsx').write_text('other'),
            'Missing pinned': lambda: (self.source / 'Button/Button.tsx').unlink(),
        }
        for message, change in cases.items():
            with self.subTest(message):
                before = dict(self.spec)
                change()
                with self.assertRaisesRegex(ValueError, message):
                    component_lab.extract(self.spec)
                self.spec = before
                (self.source / 'Button/Button.tsx').write_text(BUTTON)
        for name, text, message in (
                ('theme/tokens.stylex.ts', TOKENS.replace('light-dark(#0064E0, #0171E3)', 'red', 1), 'light and dark colors'),
                ('theme/tokens.stylex.ts', TOKENS.replace("'8px'", "'50%'"), 'fixed element dimensions'),
                ('Button/Button.tsx', BUTTON.replace('ghost', 'quiet'), 'Button API changed')):
            with self.subTest(message):
                original = (self.source / name).read_text()
                self.replace_source(name, text)
                with self.assertRaisesRegex(ValueError, message):
                    component_lab.extract(self.spec)
                self.replace_source(name, original)

    def test_command_writes_a_lab_plan_and_never_replaces_it(self):
        plan, preview = self.run_main()
        self.assertEqual(plan['component_lab'], self.spec)
        self.assertEqual(preview['mapping']['revision'], 'a' * 40)
        with self.assertRaises(FileExistsError):
            self.run_main()

    def test_command_plans_bindings_for_used_variants_only(self):
        plan, preview = self.run_main('--readback', self.observation(component_lab=self.lab))
        self.assertNotIn('component_lab', plan)
        self.assertEqual({(b['field'], b['main'], tuple(b['instances'])) for b in plan['adoption']['bindings']},
                         {(field, '2:1', ('3:1',)) for field in FIELDS})
        self.assertEqual(plan['adoption']['collection'], 'Astryx · ' + 'a' * 12)
        self.assertEqual(preview['bindings'], plan['adoption']['bindings'])
        self.assertEqual(len(plan['code_inputs']['files']), 3)
        plan['adoption']['bindings'][0]['before'] = {'r': 1, 'g': 1, 'b': 1, 'a': 1}
        with self.assertRaisesRegex(ValueError, 'Consumer plan differs'):
            native_edit.validate_plan(plan)

    def test_binding_plan_needs_the_matching_revision_and_every_field(self):
        preview = component_lab.extract(self.spec)
        for change, message in ((dict(revision='b' * 40), 'matching component revision'), (dict(instances=[]), 'matching component revision'),
                                (dict(variants=[dict(self.lab['variants'][0], binding_candidates=self.lab['variants'][0]['binding_candidates'][1:])]),
                                 'all requested')):
            with self.subTest(change=list(change)), self.assertRaisesRegex(ValueError, message):
                component_lab.binding_plan(preview, {'component_lab': {**self.lab, **change}})

    def adoption(self, value='#0171E3', **item):
        color = {k: int(value[i:i + 2], 16) / 255 for k, i in zip('rgb', (1, 3, 5))} | {'a': 1}
        return {'collection_id': 'c1', 'consumers': [{'binding': 'v1'}], 'modes': [{'name': 'Light', 'modeId': 'l'}, {'name': 'Dark', 'modeId': 'd'}],
                'inventory': [dict(id='v1', name='color/accent', type='COLOR', current=True, values={'l': color, 'd': color}, **item)]}

    def changed(self, before, after):
        path = self.root / 'changed.ts'
        path.write_text(TOKENS.replace(before, after, 1))
        return path

    def test_command_turns_one_dark_literal_into_one_variable_edit(self):
        changed = self.changed('#0171E3', '#112233')
        plan, preview = self.run_main('--readback', self.observation(adoption=self.adoption()), '--changed-tokens', changed)
        self.assertEqual((plan['variableedit']['variable_id'], plan['variableedit']['mode_id']), ('v1', 'd'))
        self.assertAlmostEqual(plan['variableedit']['after']['r'], 0x11 / 255)
        self.assertEqual(preview['change'], plan['variableedit'])
        self.assertEqual(len(plan['code_inputs']['files']), 4)
        tampered = json.loads(json.dumps(plan))
        tampered['variableedit']['mode_id'] = 'l'
        with self.assertRaisesRegex(ValueError, 'Source update differs'):
            component_lab.check_inputs(tampered)
        with self.assertRaisesRegex(ValueError, 'Observed scope differs'):
            component_lab.check_inputs(dict(plan, page_id='9:9'))
        changed.write_text('later edit')
        with self.assertRaisesRegex(ValueError, 'Source or observation changed'):
            component_lab.check_inputs(plan)
        plan['code_inputs']['files'].pop()
        with self.assertRaisesRegex(ValueError, 'Pin source and observed'):
            component_lab.check_inputs(plan)

    def test_change_plan_refuses_an_unobserved_or_empty_change(self):
        preview = component_lab.extract(self.spec)
        tokens = self.source / 'theme/tokens.stylex.ts'
        with self.assertRaisesRegex(ValueError, 'observed source value'):
            component_lab.change_plan(preview, {'adoption': self.adoption('#ffffff')}, tokens, self.changed('#0171E3', '#112233'))
        with self.assertRaisesRegex(ValueError, 'No token change'):
            component_lab.change_plan(preview, {'adoption': self.adoption()}, tokens, self.changed('#0171E3', '#0171e3'))
        with self.assertRaisesRegex(ValueError, 'Read bound consumers'):
            component_lab.change_plan(preview, {'adoption': dict(self.adoption(), consumers=[])}, tokens, tokens)
        with self.assertRaisesRegex(ValueError, 'One supported color'):
            component_lab.change_plan(preview, {'adoption': self.adoption()}, tokens, self.changed('light-dark(#0064E0, #0171E3)', 'red'))

    def test_command_refuses_a_change_without_a_readback_or_from_another_page(self):
        code, message = self.run_main('--changed-tokens', self.changed('#0171E3', '#112233'))
        self.assertEqual(code, 2)
        self.assertIn('A readback is required', message)
        with self.assertRaisesRegex(ValueError, 'does not match the selected scope'):
            self.run_main('--readback', self.observation(pageId='9:9', component_lab=self.lab))
        self.assertFalse((self.root / 'plan.json').exists())


if __name__ == '__main__':
    unittest.main()
