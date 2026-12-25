"""Component kit: every family compiles in each script, has its states and documentation, and runs twice on the fake file."""
import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'tools'), str(ROOT / 'tests')]

import design_craft
import design_kit as kit
import design_kit_core
from design_kit_blocks import figure
from design_kit_text import wrap
import design_ops_compile
import design_pattern_art
import design_patterns
from test_design_patterns import run_in_one_file, run_twice, shape

STATES = {'button': {'Default', 'Hover', 'Focus', 'Pressed', 'Disabled', 'Loading'}, 'button-inverse': {'Default', 'Hover', 'Focus', 'Pressed', 'Disabled', 'Loading'},
          'input': {'Default', 'Hover', 'Focus', 'Error', 'Error focus', 'Read-only', 'Disabled'}, 'select': {'Open'}, 'product-card': {'Default', 'Hover', 'Focus', 'Sold out', 'Loading'},
          'composer': {'Empty', 'Typing', 'Sending', 'Error', 'Disabled'}, 'checkbox': {'Default', 'Hover', 'Focus', 'Disabled'}, 'switch': {'Default', 'Hover', 'Focus', 'Disabled'}, 'table-cell': {'Default', 'Hover'}}


def layers(document):
    pending = [op for op in document['ops'] if 'op' not in op]
    while pending:
        layer = pending.pop()
        yield layer
        pending += layer.get('children', [])


class KitTest(unittest.TestCase):
    def test_every_family_compiles_in_every_script(self):
        self.assertGreaterEqual(len(kit.FAMILIES), 30)
        for index, name in enumerate(kit.FAMILIES):
            for script in kit.SCRIPTS:
                surface = tuple(kit.SURFACES)[index % len(kit.SURFACES)]
                with self.subTest(family=name, script=script, surface=surface):
                    self.assertTrue(design_ops_compile.compile_document(kit.build(name, script=script, surface=surface), ROOT).payload['ops'])

    def test_families_of_every_structure_run_twice_without_mismatch_or_copies(self):
        names = ('dialog', 'drawer', 'date-picker', 'composer', 'input', 'select', 'product-card', 'table', 'pagination', 'chat-bubble')
        results = run_twice([kit.build(name) for name in names])
        for at, result in enumerate(results):
            with self.subTest(family=names[at // 2], run=at % 2 + 1):
                self.assertEqual((result['status'], result['failed'], result['mismatches']), ('applied', None, []))
        self.assertEqual([result['top'] for result in results[::2]], [result['top'] for result in results[1::2]])

    def test_interactive_families_have_their_states(self):
        for family, states in STATES.items():
            with self.subTest(family=family):
                names = {part.split('=')[1] for layer in layers(kit.build(family)) if layer.get('type') == 'COMPONENT'
                         for part in layer.get('name', '').split(', ') if part.startswith('State=')}
                self.assertLessEqual(states, names)

    def test_documentation_shows_light_and_dark(self):
        for name in kit.FAMILIES:
            with self.subTest(family=name):
                self.assertIn('"craft.color": "Dark"', json.dumps(kit.build(name)))

    def test_every_brand_and_voice_is_readable(self):
        pairs = (('text/secondary', 'bg/canvas', 4.5), ('accent/on-fill', 'accent/fill-pressed', 4.5), ('accent/text', 'bg/surface', 4.5), ('selected/text', 'selected/fill', 4.5), ('accent/mark', 'bg/surface', 3),
                 ('band/on-fill', 'band/fill', 4.5), ('inverse/ink', 'inverse/fill-pressed', 4.5), ('check/on-fill', 'check/fill', 4.5), ('check/edge', 'bg/surface', 3), ('text/primary', 'event/pressed', 4.5))
        for brand in ('#2B4ACB', '#FFCC00', '#A3E635', '#111111', '#FFFFFF', '#D7003A', '#808080'):
            for voice in design_craft.VOICES:
                theme = design_craft.theme(brand, voice=voice)
                for mode, roles in theme['color'].items():
                    for ink, ground, least in pairs:
                        with self.subTest(brand=brand, voice=voice, mode=mode, ink=ink):
                            self.assertGreaterEqual(design_craft.contrast(theme['primitives'][roles[ink]], theme['primitives'][roles[ground]]), least)

    def test_a_figure_is_cut_from_its_unit(self):
        self.assertEqual([figure(value) for value in ('$18,420', '2,430만 원', '¥24,000', '86%', '86 %', '118.420,00 €', '148건', 'Free')],
                         [('$18,420', ''), ('2,430', '만 원'), ('¥24,000', ''), ('86%', ''), ('86 %', ''), ('118.420,00', '€'), ('148', '건'), ('Free', '')])

    def test_the_current_bar_leads_the_others(self):
        for brand in ('#2E6A57', '#2B4ACB', '#00B8D9', '#FFCC00', '#111111', '#D7003A', '#FF6B00'):
            theme = design_craft.theme(brand)
            for mode, roles in theme['color'].items():
                with self.subTest(brand=brand, mode=mode):
                    self.assertGreaterEqual(design_craft.contrast(theme['primitives'][roles['chart/strong']], theme['primitives'][roles['chart/quiet']]), 2)

    def test_a_shadow_is_darker_than_every_table(self):
        tables = []
        one = design_kit_core.Kit('#2E6A57')
        one.role = lambda name, light, dark, **more: tables.extend((light, dark)) or name
        for glaze in design_pattern_art.GLAZES:
            design_pattern_art.wall(one, glaze)
        light = lambda value: design_craft.rgb_to_oklch(design_craft.parse_color(value))[0]
        self.assertGreater(len(tables), 8)
        self.assertLess(light(design_pattern_art.SHADOW), min(map(light, tables)))

    def test_titles_break_between_phrases(self):
        style = design_craft.theme('#2E6A57', surface='marketing', script='ja')['type']['heading/xl']
        self.assertEqual(wrap('売れた器より、割れた器のほうが多くを教えてくれます。', style, 420, 'ja', True).split('\n')[1][:4], '割れた器')

    def test_tokens_kit_and_screens_write_the_same_values(self):
        def written(document):
            place = {op['as']: op['name'] for op in document['ops'] if op.get('op') == 'collection-create'}
            return {(place.get(op.get('collection')), op['name']): {key: value for key, value in op.items() if key != 'as'} for op in document['ops'] if op.get('op', '').endswith('-create')}
        for surface, family, screen in (('product', 'button', 'settings'), ('mobile', 'input', 'feed'), ('marketing', 'button', 'landing'), ('data', 'badge', 'table')):
            for script in kit.SCRIPTS:
                base = written(design_craft.to_ops(design_craft.theme('#D7003A', surface=surface, script=script)))
                for other in (written(kit.build(family, brand='#D7003A', surface=surface, script=script)), written(design_patterns.build(screen, brand='#D7003A', surface=surface, script=script))):
                    with self.subTest(surface=surface, script=script):
                        shared = base.keys() & other.keys()
                        self.assertGreater(len(shared), 150)
                        self.assertEqual({name: base[name] for name in shared}, {name: other[name] for name in shared})

    def test_a_document_leaves_what_others_made(self):
        # A dialog uses the button and icons that the first document has already placed.
        steps = run_in_one_file([kit.build('button'), kit.build('dialog'), design_patterns.build('dashboard'), kit.build('textarea')])
        for before, after in zip(steps, steps[1:]):
            moved = {name: (home, after['parents'].get(name)) for name, home in before['parents'].items() if after['parents'].get(name) != home}
            self.assertEqual(moved, {})

    def test_new_frames_do_not_cover_each_other(self):
        # The card and the slider need more room in the shared Components frame than the badge that made it.
        top = run_in_one_file([kit.build('badge'), design_patterns.build('signin', mode='both'), kit.build('card'), kit.build('slider')])[-1]['top']
        self.assertEqual(len(top), 6)
        for index, (name, x, y, w, h) in enumerate(top):
            for other, left, up, wide, high in top[:index]:
                with self.subTest(name=name, other=other):
                    self.assertFalse(x < left + wide and left < x + w and y < up + high and up < y + h)
        placed = {op['as']: (op.get('x'), op.get('y')) for op in kit.build('badge', at=(40, 80))['ops'] if op.get('as') in ('kit.library', 'kit.sheet/badge')}
        self.assertEqual(placed, {'kit.library': (40 + kit.SHEET, 80), 'kit.sheet/badge': (40, 80)})

    def test_icons_have_their_colour_without_variable_modes(self):
        document = kit.build('button')
        self.assertTrue(all(len(op['modes']) < 3 for op in document['ops'] if op.get('op') == 'collection-create'))
        [done] = run_in_one_file([document])
        self.assertIn('accent/on-fill', done['icons'])
        self.assertIn('Size=Medium, Emphasis=Primary, State=Default', done['icons']['accent/on-fill'])

    def test_only_what_is_new_is_shown_and_read_back(self):
        self.assertEqual(run_in_one_file([kit.build('switch')])[0]['renders'], ['Switch / documentation'])
        self.assertEqual(kit.build('switch')['inspect'], ['kit.sheet/switch'])

    def test_words_have_the_same_shape(self):
        words = json.loads((ROOT / 'library/design-ops/kit/text.json').read_text(encoding='utf-8'))
        self.assertEqual(shape(words['en']), shape(words['ko']))
        self.assertEqual(shape(words['en']), shape(words['ja']))

    def test_command_line(self):
        with tempfile.TemporaryDirectory() as folder, contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as errors:
            self.assertEqual(kit.main(['list']), 0)
            self.assertEqual(kit.main(['build', 'badge', '--out', folder]), 0)
            self.assertIn('ops', json.loads((Path(folder) / 'badge.json').read_text(encoding='utf-8')))
            self.assertEqual(kit.main(['build', 'nothing']), 1)
            self.assertEqual(kit.main(['build', 'badge', '--out', str(Path(folder) / 'badge.json')]), 1)
        self.assertIn('error: [Errno', errors.getvalue())
        self.assertEqual({row['family'] for row in json.loads(out.getvalue())}, set(kit.FAMILIES))
        self.assertIn('nothing', errors.getvalue())

    def test_a_place_left_of_the_page_origin_is_an_ordinary_place(self):
        for command, name in ((kit, 'badge'), (design_patterns, 'signin')):
            for form in (['--at', '-100.5,-20'], ['--at=-100.5,-20']):
                with self.subTest(name, form=form), contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()):
                    self.assertEqual(command.main(['build', *form, name]), 0)
                    self.assertIn((-100.5, -20), [(op.get('x'), op.get('y')) for op in json.loads(out.getvalue())['ops']])
        with contextlib.redirect_stderr(io.StringIO()) as errors, self.assertRaises(SystemExit):
            kit.main(['build', 'badge', '--at', '100'])
        self.assertIn('--at: expected X,Y', errors.getvalue())


if __name__ == '__main__':
    unittest.main()
