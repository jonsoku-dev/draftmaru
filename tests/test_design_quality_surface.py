"""Regression set for the surface-aware gate: probe screens a designer would reject must rank below ones they would keep."""
import copy
import hashlib
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import design_critique  # noqa: E402
import design_quality as quality  # noqa: E402

COLORS = {'bg': '#ffffff', 'ink': '#111111', 'accent': '#1d4ed8', 'surface': '#f3f4f6'}


def screen(layers, colors=COLORS, controls=None, styles=None, viewport='desktop', **state):
    return {'schema': quality.LAYOUT_SCHEMA, 'candidates': [{
        'id': 'a', 'colors': colors, 'fonts': {'body': {'family': 'Inter', 'style': 'Regular'}},
        'control_styles': {viewport: styles or {}},
        'state_layouts': {viewport: {'cover': {
            'width': 1280, 'height': 800, 'bg': 'bg', 'layers': layers, 'control_boxes': controls or {},
            'layout_grids': [{'pattern': 'COLUMNS', 'count': 12}], **state}}}}]}


def text(id, value, x, y, w, h, size, leading=None, ink='ink', **extra):
    return {'id': id, 'kind': 'text', 'value': value, 'x': x, 'y': y, 'w': w, 'h': h, 'size': size,
            'leading': leading or round(size * 1.4), 'ink': ink, 'font': 'body', **extra}


def shape(id, kind, x, y, w, h, fill='accent', role='illustration', **extra):
    return {'id': id, 'kind': kind, 'x': x, 'y': y, 'w': w, 'h': h, 'fill': fill, 'role': role, **extra}


HERO = shape('im', 'ellipse', 848, 160, 360, 360)
NOTE = text('n', 'small', 64, 72, 200, 20, 13, 20)
BODY = text('b', 'Body copy line.', 64, 240, 480, 56, 20, 28)


def stack(children):
    return [{'key': 'c', 'kind': 'auto-layout', 'children': children, 'layout': {'direction': 'VERTICAL', 'gap': 16}}]


def neon():
    layers = [shape('dot', 'ellipse', 8, 8, 8, 8), text('t1', 'lorem ipsum dolor', 16, 40, 720, 56, 40, 56),
              text('t2', 'asdf asdf', 904, 320, 360, 88, 24, 36), text('t3', 'Text Text', 64, 640, 320, 24, 16, 24),
              shape('blk', 'rect', 400, 400, 304, 200, role='surface')]
    return screen(layers, {'bg': '#00ff00', 'ink': '#000000', 'accent': '#ff00ff', 'surface': '#ffff00'},
                  containers=stack([l['id'] for l in layers]))


def dashboard():
    layers = [shape('canvas', 'rect', 0, 0, 1280, 800, 'surface', 'surface')]
    for i, (label, value) in enumerate((('Net revenue', '$48,290'), ('Orders', '1,204'), ('Refund rate', '1.8%'), ('Average order', '$40.11'))):
        x = 24 + i * 312
        layers += [shape(f'card{i}', 'rect', x, 88, 296, 120, 'bg', 'surface', radius=12),
                   text(f'l{i}', label, x + 16, 104, 200, 20, 13, 20), text(f'v{i}', value, x + 16, 136, 200, 36, 28, 36)]
    layers.append(text('h', 'Overview', 24, 24, 400, 32, 24, 32))
    return screen(layers, containers=stack([l['id'] for l in layers]))


def sign_in():
    return screen([text('h', 'Sign in', 480, 240, 320, 32, 24, 32), text('p', 'Use your work account.', 480, 272, 320, 20, 14, 20),
                   text('l', 'Email', 480, 304, 320, 20, 14, 20)],
                  controls={'go': [480, 400, 320, 44]}, styles={'Primary': {'fill': 'accent', 'ink': 'bg', 'fontSize': 14}})


def cliche():
    return screen([text('h', 'Craft, considered', 64, 120, 800, 96, 72, 80), text('b', 'A quiet place for work that lasts.', 64, 240, 480, 56, 20, 28),
                   text('n', '01 / ABOUT', 64, 72, 200, 20, 13, 20), HERO], {'bg': '#F4F1EA', 'ink': '#1a1a1a', 'accent': '#C8553D'})


def tracked():
    return screen([text('h', 'Display', 64, 120, 900, 96, 72, 80, letter_spacing=12), BODY, NOTE, HERO])


def straddle():
    return screen([shape('slab', 'rect', 64, 200, 280, 80, 'ink', 'surface'),
                   text('s', 'Half of this sentence is invisible here', 64, 216, 640, 48, 32, 40), dict(BODY, y=320), NOTE, HERO])


def muddy():
    return screen([text('h', 'Display', 64, 120, 900, 40, 28, 36), dict(BODY, size=27, leading=36), dict(NOTE, h=28, size=18.5, leading=24),
                   text('q', 'small', 64, 400, 200, 28, 18, 24), HERO])


def full(layout):
    return quality.evaluate(layout, expert=True, aesthetic=True)


def codes(report):
    return {item['code'] for item in report['errors'] + report['warnings']}


def rank(report):
    """Defects per screen, worst first by errors; lower is better."""
    screens = len(report['metrics'])
    return report['summary']['errors'] / screens, report['summary']['warnings'] / screens


class RankingTests(unittest.TestCase):
    def test_rejected_screens_rank_below_kept_ones(self):
        example = quality.run(ROOT / 'examples/native-direction-review/native-layout.json', expert=True, aesthetic=True)
        kept = {'dashboard': full(dashboard()), 'sign-in': full(sign_in()), 'example': example}
        rejected = {'neon': (neon, 'placeholder-copy'), 'cliche': (cliche, 'ai-slop-pattern'), 'tracked': (tracked, 'weak-type-hierarchy'),
                    'straddle': (straddle, 'contrast'), 'muddy': (muddy, 'type-scale')}
        for bad, (build, reason) in rejected.items():
            report = full(build())
            self.assertIn(reason, codes(report), bad)
            for good, kept_report in kept.items():
                with self.subTest(rejected=bad, kept=good):
                    self.assertGreater(rank(report), rank(kept_report))
        self.assertFalse(example['errors'])

    def test_kept_screens_get_no_composition_findings(self):
        for build in (dashboard, sign_in):
            with self.subTest(build=build.__name__):
                self.assertLessEqual(codes(full(build())), set(quality._EXPERT_WARNING_CODES))


class SurfaceKindTests(unittest.TestCase):
    def kind(self, layout):
        metrics = quality.evaluate(layout)['metrics'].values()
        return [(m['surface_kind'], m['surface_kind_source']) for m in metrics]

    def test_inference(self):
        self.assertEqual(self.kind(dashboard()), [('data', 'inferred')])
        self.assertEqual(self.kind(sign_in()), [('form', 'inferred')])
        self.assertEqual(self.kind(cliche()), [('marketing', 'inferred')])
        self.assertEqual(self.kind(screen([text('a', 'HP 80/100', 8, 8, 100, 20, 14), text('b', 'SCORE 1200', 200, 8, 100, 20, 14)])), [('game', 'inferred')])
        settings = screen([text('h', 'Notifications', 24, 24, 300, 32, 24)], controls={k: [24, y, 200, 44] for k, y in (('a', 80), ('b', 140), ('c', 200))})
        self.assertEqual(self.kind(settings), [('product', 'inferred')])
        self.assertEqual(self.kind(screen([NOTE])), [('marketing', 'default')])

    def test_campaign_with_statistics_or_signup_stays_marketing(self):
        extras = [text(f's{i}', v, 64 + i * 160, 500, 120, 32, 24) for i, v in enumerate(('10k', '99.9%', '$1,200'))]
        self.assertEqual(self.kind(screen(cliche()['candidates'][0]['state_layouts']['desktop']['cover']['layers'] + extras
                                          + [text('e', 'Email', 64, 600, 120, 20, 14), text('l', 'Log in', 1100, 24, 80, 20, 14)])), [('marketing', 'inferred')])

    def test_statistics_without_a_picture_do_not_make_a_campaign_a_dashboard(self):
        stats = [text(f's{i}', v, 64 + i * 160, 500, 120, 32, 24) for i, v in enumerate(('10k', '99.9%', '$1,200'))]
        headline = text('h', 'Craft, considered', 64, 120, 800, 96, 72, 80)
        self.assertEqual(self.kind(screen([headline, BODY, *stats])), [('marketing', 'inferred')])
        # A figure set large is still a figure.
        self.assertEqual(self.kind(screen([dict(headline, value='1,204ms'), *stats])), [('data', 'inferred')])

    def test_page_numbers_and_steps_are_not_data(self):
        self.assertEqual(self.kind(screen([text(f'p{i}', str(i), 64 + 40 * i, 500, 24, 20, 14) for i in range(1, 5)])), [('marketing', 'default')])

    def test_undecided_state_follows_the_entry_screen(self):
        layout = dashboard()
        states = layout['candidates'][0]['state_layouts']['desktop']
        states['empty'] = dict(states['cover'], layers=[text('h', 'Overview', 24, 24, 400, 32, 24, 32), text('m', 'No orders yet', 24, 80, 400, 20, 14)])
        self.assertEqual(self.kind(layout), [('data', 'inferred')] * 2)

    def test_explicit_kind_wins_from_the_nearest_level_and_rejects_unknown(self):
        layout = sign_in()
        layout['surface_kind'] = 'marketing'
        self.assertIn('no-visual-anchor', codes(quality.evaluate(layout)))
        layout['candidates'][0]['surface_kind'] = 'data'
        self.assertEqual(self.kind(layout), [('data', 'explicit')])
        layout['candidates'][0]['state_layouts']['desktop']['cover']['surface_kind'] = 'form'
        self.assertEqual(self.kind(layout), [('form', 'explicit')])
        layout['surface_kind'] = layout['candidates'][0]['surface_kind'] = None
        layout['candidates'][0]['state_layouts']['desktop']['cover']['surface_kind'] = 'landing'
        with self.assertRaisesRegex(ValueError, 'surface_kind'):
            quality.evaluate(layout)


class AnchorAndScaleTests(unittest.TestCase):
    def entry(self, *shapes):
        return codes(quality.evaluate(screen([text('h', 'Display', 64, 120, 700, 96, 72, 80), BODY, NOTE, *shapes])))

    def test_anchor_needs_thirty_percent_of_the_short_side(self):
        self.assertIn('no-visual-anchor', self.entry(shape('dot', 'ellipse', 900, 200, 232, 232)))
        self.assertNotIn('no-visual-anchor', self.entry(shape('sun', 'ellipse', 900, 200, 240, 240)))
        # Overlapping discs count once; a wide banner and a composed group count by area; hidden or off-frame parts do not count.
        self.assertIn('no-visual-anchor', self.entry(*(shape(f'd{i}', 'ellipse', 900, 200, 200, 200) for i in range(4))))
        self.assertNotIn('no-visual-anchor', self.entry(shape('banner', 'rect', 0, 500, 1280, 160)))
        self.assertIn('no-visual-anchor', self.entry(shape('ghost', 'ellipse', 900, 200, 400, 400, opacity=0)))
        self.assertIn('no-visual-anchor', self.entry(shape('bleed', 'ellipse', 1240, 200, 400, 400)))

    def test_type_scale_checks_the_ratio(self):
        def scale(*sizes, kind='marketing'):
            layers = [text(f't{i}', 'Copy', 64, 40 + 100 * i, 600, 80, size) for i, size in enumerate(sizes)]
            return 'type-scale' in codes(quality.evaluate(dict(screen(layers), surface_kind=kind)))
        self.assertFalse(scale(14, 16, 20, 56))
        self.assertFalse(scale(13, 16, 20, 25, 31))  # 1.25 scale after rounding to whole pixels
        self.assertTrue(scale(16, 24, 26, 56))
        self.assertTrue(scale(18, 18.5, 27, 28))
        self.assertFalse(scale(13, 24, 28, kind='data'))
        self.assertTrue(scale(16, 16, kind='product'))
        self.assertFalse(scale(16, kind='product'))


class ContrastBoxTests(unittest.TestCase):
    def errors(self, *under, ink='ink', **state):
        layers = [*under, text('t', 'Readable sentence', 100, 100, 400, 40, 20, 28, ink=ink)]
        return {e['code'] for e in quality.evaluate(screen(layers, **state))['errors']}

    def test_any_real_part_of_the_box_counts(self):
        self.assertIn('contrast', self.errors(shape('left', 'rect', 100, 80, 80, 80, 'ink', 'surface')))
        self.assertIn('contrast', self.errors(shape('disc', 'ellipse', 420, 80, 160, 80, 'ink')))
        self.assertNotIn('contrast', self.errors(shape('panel', 'rect', 80, 80, 440, 80, 'surface', 'surface')))

    def test_rules_underlines_and_slivers_do_not_block(self):
        self.assertNotIn('contrast', self.errors(shape('rule', 'rect', 100, 136, 400, 8, 'ink', 'divider')))
        self.assertNotIn('contrast', self.errors(shape('underline', 'rect', 100, 137, 400, 3, 'ink', 'surface')))
        self.assertNotIn('contrast', self.errors(shape('edge', 'rect', 490, 0, 300, 300, 'ink', 'surface')))

    def test_covered_slab_is_not_the_background(self):
        self.assertNotIn('contrast', self.errors(shape('slab', 'rect', 100, 80, 80, 80, 'ink', 'surface'), shape('card', 'rect', 90, 70, 420, 100, 'bg', 'surface')))


class ExpertFalsePositiveTests(unittest.TestCase):
    def test_absent_grid_uses_plugin_default(self):
        layout = tracked()
        state = layout['candidates'][0]['state_layouts']['desktop']['cover']
        del state['layout_grids']
        self.assertNotIn('missing-layout-grid', codes(full(layout)))
        state['layout_grids'] = []
        self.assertIn('missing-layout-grid', codes(full(layout)))

    def test_repeated_text_is_not_a_component_but_repeated_cards_are(self):
        labels = [text(f'l{i}', 'Label', 64, 300 + 40 * i, 200, 20, 14) for i in range(4)]
        self.assertNotIn('repeated-uncomponentized-pattern', codes(full(screen(labels))))
        cards = [shape(f'c{i}', 'rect', 64 + 200 * i, 300, 160, 80, 'surface', 'surface') for i in range(3)]
        self.assertIn('repeated-uncomponentized-pattern', codes(full(screen(cards))))

    def test_reflow_applies_to_wrapping_copy_without_a_spare_line(self):
        long = 'A paragraph long enough to wrap onto a second line'
        def risk(value, h):
            layers = [text('p', value, 64, 100, 320, h, 16, 24), text('next', 'Next', 64, 104 + h, 320, 24, 16, 24)]
            return 'text-reflow-overlap-risk' in codes(full(screen(layers)))
        self.assertTrue(risk(long, 48))
        self.assertFalse(risk('Net revenue', 24))
        self.assertFalse(risk(long, 72))
        self.assertTrue(risk('この文章は分かち書きがなくても狭い段では折り返されて次の行に続きます', 48))


class AestheticTests(unittest.TestCase):
    def slop(self, layout):
        return [w['message'] for w in full(layout)['warnings'] if w['code'] == 'ai-slop-pattern']

    def test_full_bleed_surface_is_ground(self):
        self.assertGreater(full(dashboard())['metrics']['a/desktop/cover']['aesthetic_quality']['whitespace_ratio'], .5)
        crowded = [shape(f'c{i}', 'rect', 0, i * 200, 1240, 200, 'surface', 'surface') for i in range(4)]
        self.assertIn('whitespace-imbalance', codes(full(screen(crowded))))

    def test_equal_cards_are_a_tell_only_on_campaign_surfaces(self):
        layout = dashboard()
        self.assertEqual(self.slop(layout), [])
        layout['surface_kind'] = 'marketing'
        self.assertRegex(self.slop(layout)[0], '균일 카드 4개')

    def test_eyebrow_on_every_section_and_section_numbers(self):
        def sections(eyebrows):
            layers = [HERO, text('h0', 'Main headline', 64, 40, 700, 64, 48)]
            for i in range(4):
                layers.append(text(f'h{i + 1}', 'Section headline', 64, 180 + 150 * i, 600, 40, 28))
                if i < len(eyebrows):
                    layers.append(text(f'e{i}', eyebrows[i], 64, 152 + 150 * i, 300, 20, 13))
            return ' '.join(self.slop(screen(layers)))
        self.assertIn('소제목 라벨', sections(['OUR WORK', 'PROCESS', 'TEAM', 'CONTACT']))
        self.assertEqual(sections(['OUR WORK']), '')
        self.assertIn('01/02/03', sections(['01 / About', '02 / Process', '03 / Team']))
        self.assertEqual(sections(['01:30', '02:00', '03:45']), '')

    def test_stock_cream_and_clay_need_each_other(self):
        self.assertRegex(self.slop(cliche())[0], '크림')
        for change in ({'bg': '#ffffff'}, {'accent': '#1d4ed8'}, {'accent': '#b91c1c'}):
            layout = cliche()
            layout['candidates'][0]['colors'].update(change)
            self.assertEqual(self.slop(layout), [], change)

    def test_tracking_limits_scale_with_size_and_case(self):
        def loose(value, size, spacing):
            return 'weak-type-hierarchy' in codes(full(screen([text('h', 'Display', 64, 120, 900, 96, 72, 80), text('t', value, 64, 300, 800, 40, size, letter_spacing=spacing)])))
        self.assertFalse(loose('SELECTED WORK', 12, 2))
        self.assertFalse(loose('Tight heading', 40, -1))
        self.assertTrue(loose('Loose heading', 40, 6))


class CopyLintTests(unittest.TestCase):
    def test_placeholder_strings(self):
        for value in ('Lorem ipsum dolor', 'asdf', 'asdfgh jkl', 'Test', 'test 123', '테스트', 'Text Text', 'Button 2', 'Your text here', 'ㅁㄴㅇㄹ', 'Dummy text', 'TBD'):
            self.assertTrue(quality.is_placeholder_copy(value), value)
        for value in ('Title', 'Your data is encrypted', 'Test results are ready', 'Your title insurance', 'Contest', 'Latest text', 'Testing center hours',
                      '텍스트를 입력하세요', '본문', 'Text size', 'Label maker', '2 tests failed'):
            self.assertFalse(quality.is_placeholder_copy(value), value)

    def test_product_button_labels_are_linted(self):
        layout = screen([NOTE], product_buttons={'go': {'box': [64, 300, 200, 44], 'variant': 'Primary', 'label': 'asdf'}})
        self.assertEqual([w['layer'] for w in quality.evaluate(layout)['warnings'] if w['code'] == 'placeholder-copy'], ['go'])


class RecordedReviewTests(unittest.TestCase):
    """Reviews recorded before this gate pinned each warning by digest."""

    def test_legacy_rules_reproduce_the_pinned_findings(self):
        reports = [quality.evaluate(build(), expert=expert, legacy_rules=True) for expert in (False, True)
                   for build in (neon, dashboard, sign_in, cliche, tracked, straddle, muddy)]
        pinned = json.dumps([[r['errors'], r['warnings']] for r in reports], ensure_ascii=False, sort_keys=True)
        self.assertEqual(hashlib.sha256(pinned.encode()).hexdigest(), 'e57585499e88b3e5dfafad3cf73c002c2cd6445b5a63ba42d50fa9e1129b0ea8')

    def test_critique_runs_the_full_gate_for_new_reviews_only(self):
        data = {'brief': 'b', 'native_layout': 'layout', 'candidates': []}
        for schema, expected in ((design_critique.SCHEMA, {'expert': True, 'aesthetic': True}), (design_critique.LEGACY_SCHEMA, {'legacy_rules': True})):
            review = {'schema': schema, 'brief': 'b', 'native_layout': 'layout', 'candidates': []}
            with patch('design_quality.run', return_value={'errors': [], 'warnings': []}) as run:
                design_critique.validate(data, copy.deepcopy(review), lambda record: record, lambda value: value)
            run.assert_called_once_with('layout', **expected)
        with self.assertRaisesRegex(ValueError, 'v3'):
            design_critique.refuse_new_legacy(review)


if __name__ == '__main__':
    unittest.main()
