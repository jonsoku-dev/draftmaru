"""Screen patterns: every composition compiles at every width and script, runs twice on the fake file, and takes other content."""
import contextlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))

import design_kit
import design_ops_compile
import design_pattern_content
import design_patterns as patterns
from design_kit_core import Kit
from design_pattern_base import Screen

CONTENT = ROOT / 'library' / 'design-ops' / 'patterns'
EXAMPLES = ROOT / 'examples' / 'design-ops' / 'showcase'
RUN = """
const {createFakeFigma, runOps} = require(process.argv[1]);
(async () => {
  const results = [];
  for (const {ops, ...rest} of JSON.parse(require('fs').readFileSync(0))) {
    const fonts = ops.map(op => op.props?.fontName).filter(font => font?.family);
    const fake = createFakeFigma({fonts: [{family: 'Inter', style: 'Regular'}, ...fonts]});
    for (const pass of [1, 2]) {
      const done = await runOps(fake, ops, rest);
      results.push({status: done.status, failed: done.failed ?? null, mismatches: done.mismatches ?? [], top: fake.figma.currentPage.children.length});
    }
  }
  process.stdout.write(JSON.stringify(results));
})();
"""


ONE_FILE = """
const {createFakeFigma, runOps} = require(process.argv[1]);
(async () => {
  const {payloads, limit} = JSON.parse(require('fs').readFileSync(0)), fonts = payloads.flatMap(({ops}) => ops.map(op => op.props?.fontName).filter(font => font?.family));
  const fake = createFakeFigma({fonts: [{family: 'Inter', style: 'Regular'}, ...fonts]}), results = [];
  if (limit) fake.modeLimit = limit;
  for (const {ops, ...rest} of payloads) {
    const done = await runOps(fake, ops, rest), parents = {}, page = fake.figma.currentPage;
    for (const node of page.findAll(() => true)) if (!node.id.startsWith('I')) parents[node.id + ' ' + node.name] = node.parent.id;
    results.push({status: done.status, failed: done.failed ?? null, warnings: done.warnings ?? [], parents, top: page.children.map(node => [node.name, node.x, node.y, node.width, node.height]), renders: (done.renders ?? []).map(row => row.name)});
    for (const stroke of page.findAll(node => node.name === 'Stroke' && node.parent.type === 'INSTANCE')) {
      const color = await fake.figma.variables.getVariableByIdAsync(stroke.strokes[0].boundVariables.color.id);
      ((results.at(-1).icons ??= {})[color.name] ??= []).push(stroke.parent.parent.name);
    }
  }
  process.stdout.write(JSON.stringify(results));
})();
"""


def run_in_one_file(documents, limit=None):
    """Results of documents that run one after another in the same file; ``limit`` is the number of modes its plan allows."""
    payloads = [design_ops_compile.compile_document(document, ROOT).payload for document in documents]
    done = subprocess.run(['node', '-e', ONE_FILE, str(ROOT / 'tests/helpers/fake_design_figma.cjs')], input=json.dumps({'payloads': payloads, 'limit': limit}), capture_output=True, text=True, check=True, timeout=300)
    return json.loads(done.stdout)


def run_twice(documents):
    payloads = [design_ops_compile.compile_document(document, ROOT).payload for document in documents]
    done = subprocess.run(['node', '-e', RUN, str(ROOT / 'tests/helpers/fake_design_figma.cjs')], input=json.dumps(payloads), capture_output=True, text=True, check=True, timeout=300)
    return json.loads(done.stdout)


def shape(value):
    if isinstance(value, dict):
        return {key: shape(entry) for key, entry in value.items()}
    return [shape(entry) for entry in value] if isinstance(value, list) else 'number' if type(value) in (int, float) else type(value).__name__


def layers(document):
    found = [op for op in document['ops'] if op.get('as', '').startswith('screen/')]
    for layer in found:
        found.extend(layer.get('children', []))
    return found


def content(path):
    return json.loads(path.read_text(encoding='utf-8'))


class PatternTest(unittest.TestCase):
    def test_every_composition_compiles_within_the_limits(self):
        # Each script goes through every width; the pairs rotate so that the test stays short.
        scripts = ('latin', 'ko', 'ja')
        for index, (name, meta) in enumerate(patterns.PATTERNS.items()):
            for step, variant in enumerate(meta['variants']):
                for at, width in enumerate(patterns.WIDTHS):
                    script = scripts[(index + step + at) % 3]
                    with self.subTest(name=name, variant=variant, width=width, script=script):
                        compiled = design_ops_compile.compile_document(patterns.build(name, variant=variant, width=width, script=script, mode='both'), ROOT)
                        self.assertLessEqual(len(compiled.payload['ops']), 2000)
                        self.assertEqual(compiled.warnings, [])

    def test_a_large_document_leaves_out_unused_tokens(self):
        document, notes = patterns.compose('table', variant='list', width=1440, mode='both')
        self.assertIn('nothing here uses', ' '.join(notes))
        self.assertTrue(design_ops_compile.compile_document(document, ROOT).payload['ops'])
        order = content(CONTENT / 'en.json')['orders'][0]
        with self.assertRaisesRegex(ValueError, 'fewer rows'):
            patterns.build('table', variant='list', content={'orders': [order] * 90})

    def test_plans_with_few_modes(self):
        # Starter files take one mode in a collection, Professional ones ten.
        for limit, options in ((1, {'modes': ('light',)}), (4, {})):
            with self.subTest(limit=limit, **options):
                kit = {key: value for key, value in options.items() if key == 'modes'}
                for done in run_in_one_file([design_kit.build('button', **kit), patterns.build('signin', **options), patterns.build('table', **options)], limit):
                    self.assertEqual((done['status'], done['failed']), ('applied', None))

    def test_runs_twice_without_mismatch_or_copies(self):
        documents = [patterns.build('dashboard', width=1440), patterns.build('article', width=768, script='ja'),
                     patterns.build('signin', width=390, mode='both'), patterns.build('table', width=768, content=content(EXAMPLES / 'long-german-content.json')),
                     patterns.build('landing', width=390, script='ko', content=content(CONTENT / 'sets/travel-ko.json'), voice='soft')]
        results = run_twice(documents)
        for at, result in enumerate(results):
            with self.subTest(document=at // 2, run=at % 2 + 1):
                self.assertEqual((result['status'], result['failed'], result['mismatches']), ('applied', None, []))
        self.assertEqual([result['top'] for result in results[::2]], [result['top'] for result in results[1::2]])

    def test_dates_and_numbers_are_never_cut(self):
        # Also in a face that runs 6 percent wider than the measured one.
        for script, words in (('latin', content(CONTENT / 'en.json')), ('ko', content(CONTENT / 'ko.json')), ('ja', content(CONTENT / 'ja.json')), ('latin', content(EXAMPLES / 'long-german-content.json'))):
            screen = Screen(Kit(script=script), {'images': {}, 'art': {}, **words}, 1440, 'Orders')
            for room in range(560, 1600, 40):
                _, customer, *wide = screen.columns(screen.t['orders'], room, 44)
                for (at, style), width in zip(((3, 'body/md'), (4, 'label/sm'), (5, 'body/md')), wide):
                    values = [screen.t['status'][entry[at]][0] if at == 4 else entry[at] for entry in screen.t['orders']]
                    needed = max(screen.kit.wide(value, style) for value in values) * 1.06 + 24
                    with self.subTest(script=script, room=room, column=at):
                        self.assertGreaterEqual(width, needed)

    def test_pages_are_counted(self):
        for script, last in (('latin', '28'), ('ko', '28'), ('ja', '28')):
            self.assertIn(f'"Last page": "{last}"', json.dumps(patterns.build('table', script=script)))

    def test_a_partial_translation_is_noted(self):
        self.assertEqual(patterns.untranslated(content(EXAMPLES / 'long-german-content.json')), [])
        self.assertIn('landing', patterns.untranslated({'brand': 'Bäckerei', 'orders': []}))

    def test_locales_have_the_same_shape(self):
        texts = {locale: json.loads((CONTENT / f'{locale}.json').read_text(encoding='utf-8')) for locale in ('en', 'ko', 'ja')}
        self.assertEqual(shape(texts['en']), shape(texts['ko']))
        self.assertEqual(shape(texts['en']), shape(texts['ja']))

    def test_colours_and_text_come_from_tokens(self):
        def walk(layer, drawn=False):
            # The pots are drawings with their own colours, and so is the gradient behind them.
            drawn = drawn or layer.get('type') == 'SVG'
            for key in ('fill', 'stroke'):
                if isinstance(layer.get(key), str) and not drawn:
                    literal.append((layer.get('name'), key, layer[key]))
            if layer.get('type') == 'TEXT':
                texts.append(layer)
            for child in layer.get('children', []):
                walk(child, drawn)
        literal, texts = [], []
        for op in patterns.build('table', width=1440)['ops']:
            if 'op' not in op:
                walk(op)
        self.assertEqual(literal, [])
        self.assertGreater(len(texts), 20)
        self.assertEqual([text['name'] if 'name' in text else text['text'] for text in texts if 'textStyle' not in text], [])

    def test_content_replaces_parts_and_reports_mistakes(self):
        document = json.dumps(patterns.build('landing', content={'brand': 'Fern Street Bakery', 'images': {'loaf': 'loaf.png', 'other': 'other.png'}, 'art': {'jar': 'loaf'}}))
        self.assertIn('Fern Street Bakery', document)
        self.assertNotIn('Wheel & Kiln', document)
        self.assertEqual(json.loads(document)['images'], {'loaf': 'loaf.png'})
        with self.assertRaisesRegex(ValueError, 'unknown content bramd'):
            patterns.build('landing', content={'bramd': 'x'})
        with self.assertRaisesRegex(ValueError, 'shape of en.json'):
            patterns.build('search', content={'products': [{'name': 'No price'}]})

    def test_the_plan_has_a_row_for_every_kiln_and_a_column_for_every_day(self):
        words = content(CONTENT / 'en.json')['dashboard']
        kilns, days = words['kilns'], words['days']
        for count, week in ((4, days), (3, [*days, 'Sun 15']), (5, [*days, 'Sun 15', 'Mon 16'])):
            for width in patterns.WIDTHS:
                with self.subTest(kilns=count, days=len(week), width=width):
                    document = patterns.build('dashboard', variant='plan', width=width, content={'dashboard': {'kilns': (kilns * 2)[:count], 'days': week}})
                    self.assertTrue(design_ops_compile.compile_document(document, ROOT).payload['ops'])

    def test_every_onboarding_choice_is_on_the_screen(self):
        choices = content(CONTENT / 'en.json')['onboarding']['choices']
        for count in (1, 2, 4, 5, 6):
            for width in patterns.WIDTHS:
                with self.subTest(choices=count, width=width):
                    document = patterns.build('onboarding', variant='choices', width=width, content={'onboarding': {'choices': choices[:count]}})
                    self.assertTrue(design_ops_compile.compile_document(document, ROOT).payload['ops'])
                    names = [layer['name'] for layer in layers(document)]
                    self.assertEqual([names.count(name) for name, *_ in choices[:count]], [1] * count)
                    self.assertEqual(names.count('Rest'), 0 if width < 768 else -count % 3)

    def test_the_week_has_the_hours_of_its_classes(self):
        for blocks, hours in (([[2, 10, 1, 'Noon', '3 left']], '9:00 21:00'), ([[1, 7, 1.5, 'Early', '3 left'], [2, 21.5, 1, 'Late', '3 left']], '7:00 23:00')):
            with self.subTest(hours):
                document = patterns.build('booking', variant='week', width=1440, content={'booking': {'blocks': blocks}})
                found = layers(document)
                axis = next(layer for layer in found if layer.get('name') == 'Hours')['children']
                self.assertEqual(axis[0]['text'] + ' ' + axis[-1]['text'], hours)
                days = [layer for layer in found if layer.get('name') == 'Classes']
                placed = [(event, day['h']) for day in days for event in day.get('children', []) if event['name'] in ('Noon', 'Early', 'Late')]
                self.assertEqual(len(placed), len(blocks))
                for event, height in placed:
                    self.assertTrue(0 <= event['y'] and event['y'] + event['size'][1] <= height, event['name'])

    def test_a_dashboard_without_sales_has_flat_bars(self):
        for width in patterns.WIDTHS:
            with self.subTest(width=width):
                document = patterns.build('dashboard', width=width, content={'dashboard': {'values': [0] * 6}})
                self.assertTrue(design_ops_compile.compile_document(document, ROOT).payload['ops'])
        with self.assertRaisesRegex(ValueError, '^dashboard.values takes no value below 0$'):
            patterns.build('dashboard', content={'dashboard': {'values': [1, 0, 0, -1, 0, 0]}})

    def test_a_member_sees_every_piece(self):
        pieces = [*content(CONTENT / 'en.json')['profile']['pieces'], ['Tea caddy', 'Bisque on Monday', 'paid']]
        for width in patterns.WIDTHS:
            with self.subTest(width=width):
                document = patterns.build('profile', variant='member', width=width, content={'profile': {'pieces': pieces}})
                self.assertTrue(design_ops_compile.compile_document(document, ROOT).payload['ops'])
                shown = next(layer for layer in layers(document) if layer.get('name') == 'Pieces')
                self.assertEqual([layer['name'] for layer in shown['children']], [name for name, *_ in pieces])

    def test_long_tab_names_compile_on_a_phone(self):
        tabs = ['Sculptures and more', 'Upcoming classes', 'Reviews by buyers', 'Photographs', 'About me']
        for name, variants in {'profile': ['maker'], 'settings': ['tabs'], 'feed': ['journal', 'mosaic']}.items():
            for variant in variants:
                with self.subTest(name=name, variant=variant):
                    document = patterns.build(name, variant=variant, width=390, content={name: {'tabs': tabs}})
                    self.assertTrue(design_ops_compile.compile_document(document, ROOT).payload['ops'])

    def test_more_choices_than_a_component_holds_are_shown_another_way_or_refused(self):
        ranges, periods = ['Day', 'Week', 'Month', 'Year', 'All'], ['Weekly', 'Monthly', 'Quarterly', 'Yearly', 'Once']
        documents = [patterns.build('dashboard', width=width, content={'dashboard': {'ranges': ranges}}) for width in patterns.WIDTHS]
        documents += [patterns.build('pricing', width=width, content={'pricing': {'period': periods}}) for width in patterns.WIDTHS]
        for done in run_twice(documents):
            self.assertEqual((done['status'], done['failed'], done['mismatches']), ('applied', None, []))
        for variant in patterns.PATTERNS['checkout']['variants']:
            with self.assertRaisesRegex(ValueError, '^checkout.steps takes at most 4 steps$'):
                patterns.build('checkout', variant=variant, content={'checkout': {'steps': ['Cart', 'Delivery', 'Payment', 'Review', 'Done']}})
        for name, variant in (('settings', 'tabs'), ('feed', 'journal'), ('profile', 'maker')):
            with self.subTest(name), self.assertRaisesRegex(ValueError, '^a row of tabs takes at most 5 names, got 6$'):
                patterns.build(name, variant=variant, content={name: {'tabs': [*ranges, 'Billing']}})

    def test_empty_lists_and_sections_choose_the_parts_of_a_page(self):
        def parts(name, content):
            screen = next(op for op in patterns.build(name, content=content)['ops'] if op.get('as', '').startswith('screen/'))
            return [layer['name'] for layer in screen['children']]
        whole = ['Navigation band', 'Opening', 'Classes', 'How it works', 'A member', 'Next step', 'Footer band']
        self.assertEqual(parts('landing', None), whole)
        self.assertEqual(parts('landing', {'classes': []}), [name for name in whole if name != 'Classes'])
        self.assertEqual(parts('landing', {'sections': {'landing': ['next step', 'Classes']}}), ['Navigation band', 'Next step', 'Classes', 'Footer band'])
        # Every list that names a part can be empty at every width, and the sample rows of that part do not come back.
        for name, lists in design_pattern_content.PARTS.items():
            for path, names in lists.items():
                content = [] if '.' not in path else {path.split('.')[1]: []}
                for variant in patterns.PATTERNS[name]['variants']:
                    for width in (min(patterns.WIDTHS), max(patterns.WIDTHS)):
                        with self.subTest(name=name, variant=variant, width=width, path=path):
                            if (path, variant) == ('dashboard.kilns', 'plan') or (path, name) == ('orders', 'table'):
                                continue
                            document = patterns.build(name, variant=variant, width=width, content={path.split('.')[0]: content})
                            self.assertTrue(design_ops_compile.compile_document(document, ROOT).payload['ops'])
        with self.assertRaisesRegex(ValueError, 'at least one row in orders'):
            patterns.build('table', content={'orders': []})
        with self.assertRaisesRegex(ValueError, 'no section Hero; this screen has Opening'):
            patterns.build('landing', content={'sections': {'landing': ['Hero']}})
        with self.assertRaisesRegex(ValueError, 'one piece'):
            patterns.build('signin', content={'sections': {'signin': ['Form']}})

    def test_leaving_out_a_part_keeps_the_keys_of_the_others(self):
        # A second run updates the layer with the same key, so the key of a part that is gone must not go to another part.
        def keyed(**options):
            found = {}

            def walk(layer):
                found[layer['key']] = (layer['type'], layer['name'])
                for child in layer.get('children', []):
                    walk(child)
            walk(next(op for op in patterns.build(name, variant=variant, width=width, **options)['ops'] if op.get('as', '').startswith('screen/')))
            return found
        cases = [('landing', {'sections': {'landing': wanted}}) for wanted in (['Opening', 'How it works'], ['Next step', 'Classes'])]
        cases += [(name, {path.split('.')[0]: {path.split('.')[1]: []} if '.' in path else []}) for name, lists in design_pattern_content.PARTS.items() for path in lists]
        for name, chosen in cases:
            for variant in patterns.PATTERNS[name]['variants']:
                for width in (min(patterns.WIDTHS), max(patterns.WIDTHS)):
                    if (variant, 'kilns' in chosen.get('dashboard', {})) == ('plan', True):
                        continue
                    with self.subTest(name=name, variant=variant, width=width, content=chosen):
                        whole, part = keyed(), keyed(content=chosen)
                        self.assertEqual({key: whole[key] for key in part.keys() & whole.keys()}, {key: part[key] for key in part.keys() & whole.keys()})
                        self.assertGreater(len(part.keys() & whole.keys()), 1)

    def test_a_screen_with_a_part_left_out_says_what_to_do_with_one_of_an_earlier_version(self):
        said = lambda name, **options: patterns.OLD_KEYS in patterns.compose(name, **options)[1]
        self.assertTrue(said('landing', content={'classes': []}))
        self.assertTrue(said('landing', content={'sections': {'landing': ['Opening', 'How it works']}}))
        self.assertTrue(said('dashboard', content={'dashboard': {'kpis': []}}))
        self.assertFalse(said('landing'))
        self.assertFalse(said('signin', content={'classes': []}))  # It shows no classes, so its keys are the same.

    def test_sample_content_is_said(self):
        note = lambda **options: [note for note in patterns.compose('landing', **options)[1] if 'sample' in note]
        self.assertRegex(note()[0], r'landing \d+.* drawings')
        self.assertIn('content key images', note(content={'brand': 'Nordlicht'})[0])
        own = {key: value for key, value in content(CONTENT / 'sets/travel-ko.json').items() if key != 'art'}
        self.assertNotIn('landing', (note(script='ko', content=own) or [''])[0])

    def test_content_sets_fit_every_screen(self):
        for file in (*sorted((CONTENT / 'sets').glob('*.json')), EXAMPLES / 'long-german-content.json'):
            words, script = content(file), 'ko' if file.stem.endswith('-ko') else 'latin'
            for index, (name, meta) in enumerate(patterns.PATTERNS.items()):
                for step, variant in enumerate(meta['variants']):
                    width = (320, 390, 768, 1440, 1920)[(index + step) % 5]
                    with self.subTest(content=file.stem, name=name, variant=variant, width=width):
                        self.assertLessEqual(len(design_ops_compile.compile_document(patterns.build(name, variant=variant, width=width, script=script, content=words), ROOT).payload['ops']), 2000)

    def test_brands_of_every_lightness_compile(self):
        for brand in ('#FFCC00', '#111111', '#D7003A', '#F5F5F5'):
            for mode in ('light', 'dark'):
                with self.subTest(brand=brand, mode=mode):
                    self.assertTrue(design_ops_compile.compile_document(patterns.build('landing', brand=brand, mode=mode), ROOT).payload['ops'])

    def test_wrong_choices_are_named(self):
        for options, message in (({'variant': 'no'}, 'overview, plan'), ({'width': 100}, 'between'), ({'mode': 'dim'}, 'light, dark or both'),
                                 ({'mode': 'both', 'modes': ('light',)}, 'cannot show a both screen'), ({'content': {'sections': {'absent': []}}}, 'sections has no screen absent')):
            with self.assertRaisesRegex(ValueError, message):
                patterns.build('dashboard', **options)
        with self.assertRaisesRegex(ValueError, "Unknown pattern 'absent'"):
            patterns.build('absent')

    def test_command_line(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(patterns.main(['list']), 0)
        self.assertEqual(len(json.loads(out.getvalue())['patterns']), len(patterns.PATTERNS))
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / 'content.json'
            file.write_text(json.dumps({'images': {'mark': 'mark.png'}, 'art': {'mark': 'mark'}}), encoding='utf-8')
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(patterns.main(['build', 'signin', '--width', '390', '--content', str(file)]), 0)
            self.assertEqual(json.loads(out.getvalue())['images'], {'mark': str((Path(folder) / 'mark.png').resolve())})

            content = json.loads((CONTENT / 'en.json').read_text(encoding='utf-8'))
            del content['orders']
            file.write_text(json.dumps(content), encoding='utf-8')
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()) as said:
                self.assertEqual(patterns.main(['build', 'signin', '--content', str(file)]), 0)
                self.assertIn('note: the content has no orders;', said.getvalue())
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()) as said:
                self.assertEqual(patterns.main(['build', 'absent']), 1)
            self.assertEqual((out.getvalue(), said.getvalue()[:32]), ('', "error: Unknown pattern 'absent';"))

    def test_content_of_a_wrong_kind_is_one_line_of_error(self):
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / 'content.json'
            for value, message in (([1], 'the content must be an object'), ('x', 'the content must be an object'), ([], 'the content must be an object'), (None, 'the content must be an object'),
                                   ({'art': None}, 'art must be an object'), ({'images': None}, 'images must be an object'), ({'images': {'a': None}}, 'images.a must be the path of a picture'),
                                   ({'sections': None}, 'sections must be an object'), ({'products': 5}, 'products must be a list'), ({'landing': {'how': {}}}, 'landing.how must be a list'),
                                   ({'landing': {'by': None}}, 'shape of en.json')):
                file.write_text(json.dumps(value), encoding='utf-8')
                with self.subTest(content=value), contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as said:
                    self.assertEqual(patterns.main(['build', 'landing', '--content', str(file)]), 1)
                    self.assertEqual((out.getvalue(), said.getvalue().count('\n')), ('', 1))
                    self.assertRegex(said.getvalue(), '^error: .*' + message)

    def test_examples_compile(self):
        self.assertTrue(design_ops_compile.compile_document(patterns.build('landing', content=json.loads((EXAMPLES / 'bakery-content.json').read_text(encoding='utf-8'))), ROOT))
        for file in EXAMPLES.glob('*.json'):
            if 'content' not in file.name:
                with self.subTest(file=file.name):
                    self.assertTrue(design_ops_compile.compile_document(json.loads(file.read_text(encoding='utf-8')), ROOT).payload['ops'])


if __name__ == '__main__':
    unittest.main()
