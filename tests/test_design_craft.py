"""Craft engine: contrast proven for any brand colour, craft numbers sourced, and a design-ops document in contract vocabulary."""
import io
import itertools
import json
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
import random
import re
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import design_craft as dc  # noqa: E402

EDGE_BRANDS = ('#000000', '#ffffff', '#808080', '#fee500', '#ccff00', '#00ff00', '#ff0000', '#0000ff', '#0a0a23', '#3182f6', '#a8d5ba', 'oklch(0.7 0.2 150)', '#abc')


def wcag(first, second):
    """Independent WCAG 2.2 formula, not the module's own."""
    def light(value):
        channels = [int(value[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        r, g, b = (c / 12.92 if c <= .04045 else ((c + .055) / 1.055) ** 2.4 for c in channels)
        return .2126 * r + .7152 * g + .0722 * b
    a, b = sorted((light(first), light(second)))
    return (b + .05) / (a + .05)


class Colour(unittest.TestCase):
    def test_oklch_matches_published_values_and_round_trips(self):
        # Reference: CSS Color 4 sample conversions for the sRGB primaries.
        for value, expected in (('#ff0000', (.628, .2577, 29.23)), ('#00ff00', (.8664, .2948, 142.5)), ('#0000ff', (.452, .3132, 264.05))):
            for got, want, tolerance in zip(dc.rgb_to_oklch(dc.parse_color(value)), expected, (.001, .001, .1)):
                self.assertAlmostEqual(got, want, delta=tolerance)
        rng = random.Random(7)
        for _ in range(200):
            value = f'#{rng.randrange(1 << 24):06x}'
            self.assertEqual(dc.to_hex(dc.oklch_to_rgb(*dc.rgb_to_oklch(dc.parse_color(value)))), value)

    def test_gamut_mapping_keeps_lightness_and_hue(self):
        lightness, chroma, hue = dc.rgb_to_oklch(dc.oklch_to_rgb(.7, .4, 200))
        self.assertAlmostEqual(lightness, .7, delta=.002)
        self.assertAlmostEqual(hue, 200, delta=.5)
        self.assertLess(chroma, .2)

    def test_ramps_contain_the_brand_and_fall_in_lightness(self):
        for brand in EDGE_BRANDS:
            theme = dc.theme(brand)
            self.assertIn(dc.to_hex(dc.parse_color(brand)), theme['primitives'].values())
            for family in ('brand', 'neutral', *dc.STATUS):
                steps = sorted((int(k.split('/')[1]), v) for k, v in theme['primitives'].items() if k.startswith(family + '/') and k.split('/')[1].isdigit())
                levels = [dc.rgb_to_oklch(dc.parse_color(v))[0] for _, v in steps]
                self.assertEqual(len(levels), 15 if family == 'neutral' else 12)
                with self.subTest(brand=brand, family=family):
                    self.assertEqual(levels, sorted(levels, reverse=True))


class Proof(unittest.TestCase):
    def test_any_brand_meets_wcag_on_every_declared_surface(self):
        rng = random.Random(20261222)
        for brand in (*EDGE_BRANDS, *(f'#{rng.randrange(1 << 24):06x}' for _ in range(150))):
            theme = dc.theme(brand)
            prims = theme['primitives']
            for mode, c in theme['color'].items():
                hexes = {role: prims[step] for role, step in c.items()}
                for text, need in (('text/primary', 7), ('text/secondary', 4.5), ('accent/text', 4.5), ('danger/text', 4.5)):
                    for surface in ('canvas', 'surface', 'raised', 'overlay'):
                        self.assertGreaterEqual(wcag(hexes[text], hexes[f'bg/{surface}']), need, (brand, mode, text, surface))
                for family in ('accent', *dc.STATUS):
                    self.assertGreaterEqual(wcag(hexes[f'{family}/text'], hexes[f'{family}/subtle']), 4.5)
                    for state in ('fill', 'fill-hover', 'fill-pressed'):
                        self.assertGreaterEqual(wcag(hexes[f'{family}/on-fill'], hexes[f'{family}/{state}']), 4.5, (brand, mode, family, state))
                for edge in ('border/control', 'border/focus', 'icon/default'):
                    self.assertGreaterEqual(wcag(hexes[edge], hexes['bg/surface']), 3, (brand, mode, edge))

    def test_dark_surfaces_get_lighter_with_elevation(self):
        dark = dc.theme('#2563eb')['color']['dark']
        prims = dc.theme('#2563eb')['primitives']
        levels = [dc.luminance(dc.parse_color(prims[dark[f'bg/{s}']])) for s in ('canvas', 'surface', 'raised', 'overlay')]
        self.assertEqual(levels, sorted(set(levels)))

    def test_vivid_yellow_keeps_its_colour_and_takes_dark_ink(self):
        theme = dc.theme('#fee500')
        self.assertEqual(dc.resolve(theme, 'accent/fill'), '#fee500')
        self.assertEqual(theme['color']['light']['accent/on-fill'], 'neutral/1000')
        self.assertTrue(any('accent/fill uses' in n for n in dc.theme('#3182f6')['notes']))

    def test_the_exact_brand_can_stay_on_buttons(self):
        rng = random.Random(7)
        for brand in ('#3182f6', '#ff6b00', '#7a7a00', *(f'#{rng.randrange(1 << 24):06x}' for _ in range(60))):
            with self.subTest(brand=brand):
                theme = dc.theme(brand, exact_brand=True)
                if dc.contrast(brand, '#ffffff') >= 2 and dc.rgb_to_oklch(dc.parse_color(brand))[1] > .03:
                    self.assertEqual(dc.resolve(theme, 'accent/fill'), brand)
                self.assertEqual([row for row in dc.check_contrast(theme) if not row['ok']], [])


class Scales(unittest.TestCase):
    def test_every_option_combination_builds(self):
        profiles = dc.craft()['profiles']
        for surface, script, platform in itertools.product(dc.surfaces(), profiles['script'], profiles['platform']):
            theme = dc.theme('#2563eb', surface=surface, script=script, platform=platform)
            low = min(p['fontSize'] for p in theme['type'].values())
            self.assertGreaterEqual(low, 11)
            for props in theme['type'].values():
                self.assertGreaterEqual(props['lineHeight']['value'], props['fontSize'])

    def test_script_changes_leading_and_tracking(self):
        latin, korean, japanese = (dc.theme('#2563eb', script=s)['type'] for s in ('latin', 'ko', 'ja'))
        self.assertEqual(latin['body/lg']['lineHeight']['value'], 24)
        self.assertGreater(korean['body/lg']['lineHeight']['value'], 24)
        self.assertLess(latin['heading/xl']['letterSpacing']['value'], -2)
        self.assertEqual({p['letterSpacing']['value'] for name, p in korean.items() if not name.startswith('metric')}, {0})
        self.assertLess(dc.theme('#2563eb', script='ko', surface='marketing')['type']['display/xl']['letterSpacing']['value'], 0)
        self.assertGreater(japanese['body/lg']['letterSpacing']['value'], 0)
        self.assertEqual(korean['heading/lg']['fontName'], {'family': 'Noto Sans KR', 'style': 'Bold'})

    def test_display_leading_tightens_with_size(self):
        ratios = [dc.leading(size) / size for size in (16, 24, 40, 80)]
        self.assertEqual(ratios, sorted(ratios, reverse=True))

    def test_nested_radius(self):
        self.assertEqual([dc.nested_radius(16, 8), dc.nested_radius(12, 24), dc.nested_radius(12, 24, fallback=6), dc.nested_radius(12, 24, fallback=20)], [8, 0, 6, 12])

    def test_density_fonts_and_defaults(self):
        self.assertEqual(dc.theme('#2563eb')['density'], 'comfortable')
        self.assertLess(dc.theme('#2563eb', surface='data')['size']['control/md'], dc.theme('#2563eb')['size']['control/md'])
        fonts = dc.theme('#2563eb', fonts={'heading': {'family': 'Lora', 'styles': {600: 'SemiBold Italic'}}, 'body': 'Inter'})['type']
        self.assertEqual(fonts['heading/lg']['fontName'], {'family': 'Lora', 'style': 'SemiBold Italic'})
        self.assertEqual(fonts['label/md']['fontName'], {'family': 'Inter', 'style': 'Medium'})
        self.assertEqual(dc.theme('#2563eb', fonts='Pretendard')['type']['heading/lg']['fontName']['family'], 'Pretendard')

    def test_wrong_options_are_refused(self):
        for options in ({'surface': 'poster'}, {'script': 'th'}, {'platform': 'tv'}, {'density': 'basis'}, {'modes': ()}, {'modes': ('dim',)}, {'modes': ('light', 'light')}):
            with self.assertRaises(ValueError):
                dc.theme('#2563eb', **options)
        for brand in ('blue', '#12', '#2563eb80', None):
            with self.assertRaises(ValueError):
                dc.theme(brand)

    def test_resolve(self):
        theme = dc.theme('#2563eb')
        self.assertEqual(dc.resolve(theme, 'bg/surface'), '#ffffff')
        self.assertEqual(dc.resolve(theme, 'color/bg/surface', 'dark'), theme['primitives'][theme['color']['dark']['bg/surface']])
        self.assertEqual(dc.resolve(theme, 'space/16'), 16)
        self.assertEqual(dc.resolve(theme, 'type/heading/lg')['fontSize'], 24)
        self.assertEqual(dc.resolve(theme, 'md'), dc.resolve(theme, 'shadow/md'))
        light, dark = dc.resolve(theme, 'shadow/lg'), dc.resolve(theme, 'shadow/lg', 'dark')
        self.assertEqual(len(light), 2)
        self.assertGreater(dark[1]['color']['a'], light[1]['color']['a'])
        self.assertEqual(dc.resolve(theme, 'motion/enter')['durationMs'], 250)
        with self.assertRaisesRegex(KeyError, 'text/primary'):
            dc.resolve(theme, 'text/primry')


class Operations(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.contract = json.loads((ROOT / 'library/design-ops/contract.json').read_text(encoding='utf-8'))
        cls.theme = dc.theme('#2563eb', surface='marketing')
        cls.ops = dc.to_ops(cls.theme, 'Acme')['ops']

    def test_uses_contract_vocabulary_and_backward_references_only(self):
        declared = set()
        for op in self.ops:
            table = self.contract['ops'][op['op']]
            self.assertLessEqual(set(table['req']), set(op))
            self.assertLessEqual(set(op) - {'op'}, set(table['req']) | set(table['opt']))
            if op['op'] == 'style-create':
                for prop in op['props']:
                    self.assertIn(op['kind'], self.contract['styleProps'][prop]['on'])
            text = json.dumps(op)
            for ref in re.findall(r'"\$var": "([^"]+)"', text) + ([op['collection']] if 'collection' in op else []):
                self.assertIn(ref, declared)
            self.assertRegex(op['as'], r'^[A-Za-z][A-Za-z0-9_./-]{0,79}$')
            self.assertNotIn(op['as'], declared)
            declared.add(op['as'])

    def test_primitives_are_hidden_and_semantics_alias_them_per_mode(self):
        collections = {o['as']: o for o in self.ops if o['op'] == 'collection-create'}
        self.assertTrue(collections['craft.primitives']['hidden'])
        self.assertEqual(collections['craft.color']['modes'], ['Light', 'Dark'])
        for op in self.ops:
            if op.get('collection') == 'craft.primitives':
                self.assertEqual((op['hidden'], op['scopes']), (True, []))
            elif op.get('collection') == 'craft.color':
                self.assertEqual(set(op['values']), {'Light', 'Dark'})
                self.assertTrue(all(v['$var'].startswith('craft.p/') for v in op['values'].values()))
                self.assertTrue(op['scopes'] and 'ALL_SCOPES' not in op['scopes'])
        self.assertEqual({o['kind'] for o in self.ops if o['op'] == 'style-create'}, {'TEXT', 'EFFECT', 'GRID'})
        self.assertEqual({o['name'].split('/')[0] for o in self.ops if o['op'] == 'style-create'}, {'Acme'})

    def test_a_second_run_updates_by_name_and_the_theme_remembers_its_prefix(self):
        theme = dc.theme('#2563EB', prefix='Acme')
        ops = dc.to_ops(theme)['ops']
        self.assertEqual({op['ifExists'] for op in ops}, {'update'})
        self.assertEqual(ops, dc.to_ops(dc.theme('#2563EB'), 'Acme')['ops'])
        self.assertEqual(ops, dc.to_ops(dc.theme('#2563EB', prefix='Acme '))['ops'], 'a space at the end does not become two')
        self.assertEqual(ops, dc.to_ops(theme, ' Acme ')['ops'])
        named = {op['name'] for op in ops if op['op'] == 'collection-create'}
        self.assertEqual({row['ref'].removesuffix('/' + row['name']) for row in dc.tokens(theme)} - named, set())

    def test_document_compiles_with_the_design_ops_compiler(self):
        import design_ops_compile
        for options in ({}, {'surface': 'mobile', 'platform': 'ios', 'modes': ('light',), 'script': 'ko'}):
            compiled = design_ops_compile.compile_document(dc.to_ops(dc.theme('#2563eb', **options)))
            self.assertEqual(len(compiled.payload['ops']), len(dc.to_ops(dc.theme('#2563eb', **options))['ops']))


class Numbers(unittest.TestCase):
    def test_every_rule_and_group_cites_a_dated_source(self):
        craft = dc.craft()
        cited = set()
        for name, row in {**craft['rules'], **{k: craft[k] for k in ('color', 'type', 'space', 'radius', 'shadow', 'motion', 'grid', 'states')}}.items():
            self.assertTrue(row['sources'], name)
            self.assertRegex(row['basis'], '^[SMI]', name)
            cited |= set(row['sources'])
        self.assertLessEqual(cited, set(craft['sources']))
        for source in craft['sources'].values():
            self.assertRegex(source['url'], r'^https://')
            self.assertRegex(source['accessed'], r'^\d{4}-\d\d-\d\d$')

    def test_command_line(self):
        def call(*args):
            with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()):
                return dc.main(list(args)), out.getvalue()
        code, out = call('theme', '--brand', '#2563eb')
        self.assertEqual((code, json.loads(out)['brand']), (0, '#2563eb'))
        code, out = call('ops', '--brand', '#2563eb', '--surface', 'data', '--script', 'ko', '--prefix', 'Acme')
        self.assertEqual((code, json.loads(out)['ops'][0]['name']), (0, 'Acme Primitives'))
        # A plain "Color" could be a collection of the client, and the operations update by name.
        code, out = call('ops', '--brand', '#2563eb')
        names = {op['name'].split('/')[0] for op in json.loads(out)['ops'] if op['op'] in ('collection-create', 'style-create')}
        self.assertEqual((code, names), (0, {'Kit Primitives', 'Kit Color', 'Kit Dimension', 'Kit'}))
        code, out = call('check-contrast', '--brand', '#2563eb')
        self.assertTrue(code == 0 and all(row['ok'] for row in json.loads(out)))
        self.assertEqual(call('check-contrast', '#777777', '#ffffff')[0], 1)  # 4.478 must not round up to 4.5
        self.assertEqual(call('check-contrast', '#767676', '#ffffff')[0], 0)
        self.assertEqual(json.loads(call('check-contrast', '#00000030', '#ffffff')[1])['ratio'], 1.55)
        self.assertEqual(call('check-contrast', '#000000', '#ffffff30')[0], 2)
        self.assertEqual(call('theme', '--brand', 'blue')[0], 2)


if __name__ == '__main__':
    unittest.main()
