"""Craft lint: ranking of good and bad layouts, one trigger and one clean case per rule, and fixes that remove their finding."""
import copy
import io
import json
import math
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import design_craft as dc  # noqa: E402
import design_lint as lint  # noqa: E402

THEME = dc.theme('#2563eb')


def paint(value, **extra):
    r, g, b, a = dc.parse_color(value)
    return {'type': 'SOLID', 'color': {'r': r, 'g': g, 'b': b}, **({'opacity': a} if a < 1 else {}), **extra}


def tone(name, mode='light'):
    return dc.resolve(THEME, name, mode)


def text(value, size=14, color=None, *, w=None, line=None, weight=400, track=0, align='LEFT', name=None, theme=THEME, **extra):
    script = lint.script_of(value)
    width = round(lint.text_em(value) * size) + 1 if w is None else w
    line = line or dc.leading(size, script)
    rows = 1 if w is None else max(1, -(-lint.text_em(value) * size // w))
    seg = {'start': 0, 'end': len(value), 'fontSize': size, 'fontName': {'family': 'Inter', 'style': 'Regular'}, 'fontWeight': weight,
           'lineHeight': {'unit': 'PIXELS', 'value': line}, 'letterSpacing': {'unit': 'PERCENT', 'value': track * 100},
           'fills': [paint(color or tone('text/primary'))], **extra.pop('seg', {})}
    return {'type': 'TEXT', 'name': name or value, 'w': width, 'h': extra.pop('h', line * rows),
            'text': {'characters': value, 'align': align, 'autoResize': 'WIDTH_AND_HEIGHT' if w is None else 'HEIGHT', **extra.pop('text', {}), 'segments': [seg]}, **extra}


def box(name, w, h, children=(), *, fill=None, type='FRAME', **extra):
    return {'type': type, 'name': name, 'w': w, 'h': h, **({'fills': [paint(fill)]} if fill else {}), **extra, 'children': list(children)}


def auto(name, mode, gap, pad, children, *, w=None, h=None, counter='MIN', **extra):
    """A frame laid out like Figma auto layout, so positions and gaps are consistent."""
    pad = [pad] * 4 if isinstance(pad, (int, float)) else [pad[0], pad[1], pad[0], pad[1]] if len(pad) == 2 else pad
    row, at = mode == 'HORIZONTAL', pad[3] if mode == 'HORIZONTAL' else pad[0]
    cross = max((c['h'] if row else c['w']) for c in children)
    inner = (h - pad[0] - pad[2] if h else cross) if row else (w - pad[1] - pad[3] if w else cross)
    for c in children:
        lead = pad[0] if row else pad[3]
        free = inner - (c['h'] if row else c['w'])
        c['x'], c['y'] = (at, lead + (free / 2 if counter == 'CENTER' else 0)) if row else (lead + (free / 2 if counter == 'CENTER' else 0), at)
        at += (c['w'] if row else c['h']) + gap
    size = (w or at - gap + pad[1], h or cross + pad[0] + pad[2]) if row else (w or cross + pad[1] + pad[3], h or at - gap + pad[2])
    return box(name, *size, children, layout={'mode': mode, 'gap': gap, 'pad': pad, 'primary': 'MIN', 'counter': counter}, **extra)


def flat(*roots):
    """Nested helper frames -> the flat Snapshot array of the contract."""
    out = []

    def walk(node, parent, ox, oy):
        node = copy.deepcopy(node)
        kids = node.pop('children', [])
        node.setdefault('x', 0), node.setdefault('y', 0)
        node.update(id=node.get('id') or f'1:{len(out) + 1}', parent=parent)
        node['abs'] = {'x': ox + node['x'], 'y': oy + node['y']}
        out.append(node)
        for kid in kids:
            walk(kid, node['id'], node['abs']['x'], node['abs']['y'])
    for root in roots:
        walk(root, '0:1', 0, 0)
    return out


def apply(nodes, ops):
    """What the bridge does to a snapshot for the few operations the linter emits. Canonical props only."""
    nodes = copy.deepcopy(nodes)
    by_id = {n['id']: n for n in nodes}
    values = {t['ref']: t['value'] for t in dc.tokens(THEME)}

    def color(p):
        ref = p.get('color', {}).get('$var')
        return {**paint(values.get(ref, '#123456')), 'boundVariables': {'color': {'type': 'VARIABLE_ALIAS', 'id': ref}}} if ref else p
    for op in ops:
        for target in op.get('targets') or [op['target']]:
            node = by_id[target]
            for props, seg_at in [(op['props'], None)] if op['op'] == 'set' else [(r['props'], r['start']) for r in op['ranges']]:
                for key, value in props.items():
                    segs = [s for s in node.get('text', {}).get('segments', []) if seg_at in (None, s['start'])]
                    layout = node.setdefault('layout', {'pad': [0] * 4}) if key in ('layoutMode', 'itemSpacing', *lint.PADS, 'counterAxisSpacing') else {}
                    if key == 'fills' and node['type'] == 'TEXT':
                        for s in segs:
                            s['fills'] = [color(p) for p in value]
                    elif key in ('fills', 'strokes'):
                        node[key] = [color(p) for p in value]
                    elif key in ('fontSize', 'lineHeight', 'letterSpacing'):
                        for s in segs:
                            s[key] = value
                        if node['text']['autoResize'] == 'WIDTH_AND_HEIGHT':
                            node['w'] = round(lint.text_em(node['text']['characters']) * segs[0]['fontSize']) + 1
                        lines = lint.Lint(nodes, 'product', None, None).lines({**node, 'text': {**node['text'], 'autoResize': 'NONE'}}, segs[0]['fontSize'], 1)
                        node['h'] = lines * segs[0]['lineHeight'].get('value', 20)
                    elif key == 'layoutMode':
                        layout['mode'] = value
                    elif key == 'itemSpacing':
                        layout['gap'] = value
                    elif key == 'counterAxisSpacing':
                        layout['crossGap'] = value
                    elif key in lint.PADS:
                        at, old = lint.PADS.index(key), layout['pad'][lint.PADS.index(key)]
                        layout['pad'][at] = value
                        node['h' if at in (0, 2) else 'w'] += value - old
                        if at in (0, 3):
                            for kid in nodes[nodes.index(node) + 1:]:
                                if kid['parent'] == target:
                                    kid['y' if at == 0 else 'x'] += value - old
                                    kid.pop('abs', None)
                    elif key == 'cornerRadius':
                        node['radius'] = value
                    elif key in lint.CORNERS:
                        node['radius'] = lint.radii(node)
                        node['radius'][lint.CORNERS.index(key)] = value
                    elif key in ('minWidth', 'width', 'maxWidth', 'minHeight', 'height'):
                        side = 'w' if 'idth' in key else 'h'
                        node[side] = max(node[side], value) if key.startswith('min') else min(node[side], value) if key.startswith('max') else value
                    elif key in ('x', 'y'):
                        node.pop('abs', None)
                        node[key] = value
                    elif key == 'textAlignHorizontal':
                        node['text']['align'] = value
                    elif key == 'textAutoResize':
                        node['text']['autoResize'] = value
                    elif key == 'bind':
                        node.setdefault('bound', {}).update({k: v['$var'] for k, v in value.items()})
                    elif key in ('name', 'effects', 'strokeWeight', 'reactions'):
                        node[key] = value
                    else:
                        assert key in ('counterAxisAlignItems', 'layoutSizingHorizontal', 'layoutSizingVertical'), key
    return nodes


def button(label, fill='accent/fill', ink='accent/on-fill', name='Button', h=40, **extra):
    t = text(label, 14, tone(ink), weight=500)
    return auto(name, 'HORIZONTAL', 8, [(h - 20) / 2, 16, (h - 20) / 2, 16], [t], fill=tone(fill), radius=6, **extra)


# --- good layouts ---------------------------------------------------------------------------------

def dashboard():
    cards = []
    for label, value, delta in (('Net revenue', '$48,210', '+4.2% on last week'), ('Orders', '1,284', '+31 since Monday'),
                                ('Refund rate', '1.8%', 'Lowest since March'), ('Open tickets', '37', '12 waiting over a day')):
        cards.append(auto(f'KPI / {label}', 'VERTICAL', 8, 16, [text(label, 12, tone('text/secondary')), text(value, 24, weight=600), text(delta, 12, tone('text/secondary'))],
                          w=280, fill=tone('bg/surface'), radius=8, strokes=[paint(tone('border/subtle'))], strokeWeight=1))
    rows = []
    for name, owner, total in (('Harbour Coffee', 'Mina Park', '$12,480.00'), ('Lind & Sons', 'Jonas Lind', '$9,130.50'), ('Atlas Print', 'Rosa Diaz', '$860.25')):
        rows.append(auto(f'Row / {name}', 'HORIZONTAL', 16, [10, 16, 10, 16], [text(name, 14, w=400), text(owner, 14, tone('text/secondary'), w=400), text(total, 14, w=296, align='RIGHT')],
                         w=1168, fill=tone('bg/surface')))
    table = auto('Accounts table', 'VERTICAL', 0, 0, rows, w=1168, fill=tone('bg/surface'))
    head = auto('Page header', 'HORIZONTAL', 24, 0, [text('Weekly overview', 20, weight=600), button('Export report')], w=1168, counter='CENTER')
    section = auto('Accounts', 'VERTICAL', 12, 0, [text('Largest accounts', 16, weight=600), table], w=1168)
    return flat(auto('Dashboard', 'VERTICAL', 24, 32, [head, auto('KPI group', 'HORIZONTAL', 16, 0, cards), section], w=1232, h=800, fill=tone('bg/canvas')))


def sign_in():
    def field(label, value):
        shell = auto(f'{label} input', 'HORIZONTAL', 8, [10, 12, 10, 12], [text(value, 14, tone('text/secondary'), w=312)], w=336, h=40, fill=tone('bg/surface'),
                     strokes=[paint(tone('border/control'))], strokeWeight=1, radius=6)
        return auto(f'{label} field', 'VERTICAL', 8, 0, [text(label, 14, weight=500), shell])
    form = auto('Sign-in form', 'VERTICAL', 16, 0, [field('Work email', 'mina@harbour.example'), field('Password', 'At least 12 characters'), button('Sign in', w=336)])
    intro = auto('Intro', 'VERTICAL', 8, 0, [text('Welcome back', 24, weight=600, track=-.018), text('Use the address your team invited.', 14, tone('text/secondary'))])
    return flat(auto('Sign in', 'VERTICAL', 32, 32, [intro, form], w=400, h=560, fill=tone('bg/surface')))


def landing():
    copy_block = auto('Hero copy', 'VERTICAL', 24, 0, [
        text('Freight that lands when you said it would', 64, w=720, weight=600, track=-.022),
        text('Plan routes, book carriers and tell customers the truth about arrival, from one board your whole team reads.', 20, tone('text/secondary'), w=600),
        button('Start a route', h=48)])
    proof = auto('Proof', 'VERTICAL', 16, 0, [text('Built with dispatchers', 32, weight=600, track=-.022),
                                             text('Every screen was drawn next to a night shift in Rotterdam. The board shows what is late first, because that is what they open it for.', 16,
                                                  tone('text/secondary'), w=560)])
    return flat(auto('Landing', 'VERTICAL', 96, 64, [copy_block, proof], w=1440, h=900, fill=tone('bg/canvas')))


def korean_mobile():
    rows = [auto(f'항목 / {n}', 'HORIZONTAL', 16, [16, 16, 16, 16], [text(n, 16, w=200, weight=500), text(p, 16, w=110, align='RIGHT')], w=358, fill=tone('bg/surface'))
            for n, p in (('제주 감귤 한 상자', '18,900원'), ('산청 딸기 두 팩', '14,500원'), ('강릉 초당 두부', '4,800원'))]
    items = auto('장바구니 목록', 'VERTICAL', 0, 0, rows, w=358, fill=tone('bg/surface'))
    return flat(auto('장바구니', 'VERTICAL', 24, 16, [text('담아 둔 상품이 세 개 있어요', 24, weight=700), items, button('38,200원 결제하기', name='Button / Primary', h=52)], w=390, h=844, fill=tone('bg/canvas')))


# --- bad layouts ----------------------------------------------------------------------------------

def neon_lorem():
    items = [box('Rectangle 1', 700, 300, x=20, y=20, fill='#39ff14', type='RECTANGLE'),
             text('asdf asdf', 28, '#ff00ff', x=41, y=30, name='asdf'), text('Lorem ipsum dolor sit amet, consectetur adipiscing elit.', 27, '#ff00ff', x=43, y=52),
             text('asdf', 18.5, '#ffff00', x=40, y=100), text('Lorem ipsum', 18, '#00ffff', x=44, y=160),
             box('Frame 12', 120, 18, [text('Button', 10, '#39ff14', x=2, y=2, line=12)], x=40, y=250, fill='#ff00ff', radius=9),
             box('Frame 13', 120, 18, [text('Button', 10, '#ffff00', x=2, y=2, line=12)], x=163, y=251, fill='#ff0000', radius=3)]
    return flat(box('Frame 1', 760, 400, items, fill='#0a0a0a'))


def cream_cliche():
    ink, clay = '#1a1a1a', '#D97757'
    cards = [auto(f'Frame {i}', 'VERTICAL', 12, 24, [box('Rectangle 3', 40, 40, fill='#e9d9cf', radius=10, type='RECTANGLE'), text(f'0{i}', 12, clay), text(t, 20, ink, weight=600), text(d, 14, '#b8a99a')],
                  w=300, h=220, fill='#ffffff', radius=16, strokes=[paint('#eadfd2')], strokeWeight=1,
                  effects=[{'type': 'DROP_SHADOW', 'color': {'r': 0, 'g': 0, 'b': 0, 'a': .3}, 'offset': {'x': 0, 'y': 20}, 'radius': 48, 'visible': True}])
             for i, t, d in ((1, 'Fast', 'Everything is fast.'), (2, 'Simple', 'Everything is simple.'), (3, 'Secure', 'Everything is secure.'))]
    sections = [auto(f'Frame 2{k}', 'VERTICAL', 8, 0, [text(e, 12, clay, track=.2), text(h, 40, ink, w=560, track=0)]) for k, (e, h) in
                enumerate((('01 / ABOUT', 'We craft timeless things'), ('02 / WORK', 'Selected stories of craft'), ('03 / CONTACT', 'Let us talk about craft')))]
    return flat(auto('Frame 9', 'VERTICAL', 24, 24, [*sections, auto('Frame 5', 'HORIZONTAL', 24, 0, cards)], w=1200, h=1000, fill='#F4F1EA'))


GOOD = {'dashboard': (dashboard, 'data'), 'sign-in': (sign_in, 'product'), 'landing': (landing, 'marketing'), 'korean-mobile': (korean_mobile, 'mobile')}
BAD = {'neon-lorem': neon_lorem, 'cream-cliche': cream_cliche}


def run(nodes, profile='product', **options):
    return lint.lint_snapshot(nodes, profile=profile, **options)


def found(nodes, profile='product', **options):
    return {f['rule'] for f in run(nodes, profile, **options)['findings']}


class Ranking(unittest.TestCase):
    def test_good_layouts_have_no_errors_or_warnings(self):
        for name, (build, profile) in GOOD.items():
            with self.subTest(name):
                result = run(build(), profile)
                self.assertEqual([(f['rule'], f['name'], f['measured']) for f in result['findings'] if f['severity'] != 'advice'], [])
                self.assertGreater(result['score'], 90)

    def test_every_good_layout_beats_every_bad_one_in_every_profile_it_could_claim(self):
        for good, (build, profile) in GOOD.items():
            for bad, make in BAD.items():
                for claimed in dc.craft()['profiles']['surface']:
                    with self.subTest(good=good, bad=bad, claimed=claimed):
                        self.assertGreater(run(build(), profile)['score'] - 30, run(make(), claimed)['score'])

    def test_neon_lorem_fails_hard_and_equal_kpi_cards_do_not(self):
        neon = run(neon_lorem())
        self.assertGreaterEqual(neon['counts']['error'], 4)
        self.assertLess(neon['score'], 30)
        self.assertTrue({'placeholder-text', 'colour-overload', 'type-step', 'text-overlap', 'contrast-text'} <= {f['rule'] for f in neon['findings']})
        self.assertNotIn('ai-identical-cards', found(dashboard(), 'data'))
        self.assertIn('ai-identical-cards', found(dashboard(), 'marketing'))

    def test_the_current_ai_cliche_is_named(self):
        self.assertTrue({'ai-cream-terracotta', 'ai-eyebrow', 'ai-numbered', 'ai-icon-tile', 'ai-hairline-shadow', 'ai-identical-cards'} <= found(cream_cliche(), 'marketing'))

    def test_each_added_defect_lowers_the_score(self):
        for name, (build, profile) in GOOD.items():
            nodes = build()
            texts = [n for n in nodes if n['type'] == 'TEXT']
            scores = [run(nodes, profile)['score']]
            for damage in (lambda: texts[1]['text']['segments'][0].update(fills=[paint('#c9c9c9')]),
                           lambda: texts[0]['text']['segments'][0].update(letterSpacing={'unit': 'PIXELS', 'value': 12}),
                           lambda: texts[2]['text']['segments'][0].update(fontSize=9),
                           lambda: texts[-1]['text'].update(characters='Lorem ipsum'),
                           lambda: next(n for n in nodes if n.get('layout', {}).get('gap')).get('layout').update(gap=13)):
                damage()
                scores.append(run(nodes, profile)['score'])
            with self.subTest(name):
                self.assertEqual(scores, sorted(scores, reverse=True))
                self.assertEqual(len(set(scores)), len(scores))

    def test_theme_type_and_spacing_pass_their_own_lint(self):
        rules = {'type-scale', 'line-height', 'tracking', 'text-min-size', 'spacing-scale'}
        samples = {'latin': 'Dispatch board shows late loads first', 'ko': '배송이 늦은 화물을 먼저 보여 줍니다', 'ja': '遅れている荷物を先に表示します'}
        for surface in dc.surfaces():
            for script, sample in samples.items():
                for platform in ('web', 'ios', 'android'):
                    theme = dc.theme('#2563eb', surface=surface, script=script, platform=platform)
                    rows = []
                    for name, props in theme['type'].items():
                        rows.append(text(sample, props['fontSize'], w=round(lint.text_em(sample) * props['fontSize'] * (.6 if 'body' in name else 1.1)), line=props['lineHeight']['value'], name=name,
                                         seg={'letterSpacing': props['letterSpacing'], 'fontName': props['fontName']}))
                    nodes = flat(auto('Specimen', 'VERTICAL', theme['size']['gap/stack'], theme['size']['inset/page'], rows, fill='#ffffff'))
                    bad = [(f['rule'], f['name'], f['measured']) for f in run(nodes, {'surface': surface, 'platform': platform})['findings'] if f['rule'] in rules]
                    # Captions and dense body are not paragraphs; the sample wraps them on purpose only for body roles.
                    with self.subTest(surface=surface, script=script, platform=platform):
                        self.assertEqual([b for b in bad if not (b[0] == 'text-min-size' and b[1] == 'body/sm')], [])


def page(*children, fill='#ffffff', w=800, h=600, **extra):
    return flat(box('Screen', w, h, children, fill=fill, **extra))


def card(name, *children, w=240, h=160, **extra):
    return box(name, w, h, children, **{'fill': '#ffffff', 'radius': 12, 'strokes': [paint('#dddddd')], 'strokeWeight': 1, **extra})


SHADOW = {'type': 'DROP_SHADOW', 'color': {'r': 0, 'g': 0, 'b': 0, 'a': .5}, 'offset': {'x': 0, 'y': 12}, 'radius': 8, 'visible': True}
VIOLET = {'type': 'GRADIENT_LINEAR', 'gradientTransform': [[1, 0, 0], [0, 1, 0]], 'gradientStops': [{'position': 0, 'color': {'r': .5, 'g': .2, 'b': .95, 'a': 1}}, {'position': 1, 'color': {'r': .8, 'g': .2, 'b': .9, 'a': 1}}]}
IMAGE = {'type': 'IMAGE', 'scaleMode': 'FILL', 'imageHash': 'abc'}
PARAGRAPH = 'Every shipment gets one owner, one clock and one place to complain, so nobody has to ask where the truck is.'


def table(align='LEFT', values=('9', '1,280', '37')):
    return [box(f'Order row {i}', 600, 40, [text(f'Account {i}', 14, w=200, x=16, y=10), text(v, 14, w=120, x=400, y=10, align=align)], x=40, y=40 + 40 * i) for i, v in enumerate(values)]


# rule: (snapshot that triggers it, snapshot that must not, profile)
CASES = {
    'contrast-text': (lambda: page(text('Pay now', 14, '#aaaaaa', x=40, y=40)), lambda: page(text('Pay now', 14, '#767676', x=40, y=40)), 'product'),
    'contrast-image': (lambda: page(box('Photo', 400, 300, fills=[IMAGE], type='RECTANGLE'), text('Over the photo', 24, '#ffffff', x=40, y=40)),
                       lambda: page(box('Photo', 400, 300, fills=[IMAGE], type='RECTANGLE'), box('Scrim', 400, 300, fills=[paint('#000000b3')], type='RECTANGLE'), text('Over the photo', 24, '#ffffff', x=40, y=40)), 'product'),
    'contrast-ui': (lambda: page(box('Chevron', 16, 16, type='VECTOR', fill='#dddddd', x=40, y=40)), lambda: page(box('Chevron', 16, 16, type='VECTOR', fill='#777777', x=40, y=40)), 'product'),
    'text-overlap': (lambda: page(text('First line here', 16, x=40, y=40), text('Second line here', 16, x=60, y=48)), lambda: page(text('First line here', 16, x=40, y=40), text('Second line here', 16, x=40, y=72)), 'product'),
    'missing-font': (lambda: page(text('Hello there', 16, hasMissingFont=True)), lambda: page(text('Hello there', 16)), 'product'),
    'text-min-size': (lambda: page(text('Terms apply', 9, x=40, y=40)), lambda: page(text('Terms apply', 12, x=40, y=40)), 'product'),
    'type-scale': (lambda: page(text('Odd size', 18.5, x=40, y=40)), lambda: page(text('Even size', 18, x=40, y=40)), 'product'),
    'type-step': (lambda: page(text('Alpha', 28, x=40, y=40), text('Beta', 27, x=40, y=100)), lambda: page(text('Alpha', 28, x=40, y=40), text('Beta', 20, x=40, y=100)), 'product'),
    'type-count': (lambda: page(*(text('Level words', s, x=40, y=40 + 90 * i) for i, s in enumerate((12, 14, 16, 20, 24, 32)))), lambda: page(*(text('Level words', s, x=40, y=40 + 90 * i) for i, s in enumerate((12, 14, 20)))), 'product'),
    'type-hierarchy': (lambda: page(*(text(f'Line number {i}', 16, x=40, y=40 * i + 40) for i in range(5))), lambda: page(text('Orders', 24, x=40, y=0), *(text(f'Line number {i}', 16, x=40, y=40 * i + 40) for i in range(5))), 'product'),
    'type-weights': (lambda: page(*(text('Weight', 16, x=40, y=40 * i, weight=w) for i, w in enumerate((400, 500, 600, 700)))), lambda: page(*(text('Weight', 16, x=40, y=40 * i, weight=w) for i, w in enumerate((400, 600)))), 'product'),
    'type-families': (lambda: page(*(text('Family', 16, x=40, y=40 * i, seg={'fontName': {'family': f, 'style': 'Regular'}}) for i, f in enumerate(('Inter', 'Lora', 'Sora')))), lambda: page(text('Family', 16)), 'product'),
    'line-height': (lambda: page(text(PARAGRAPH, 16, w=420, line=17, x=40, y=40)), lambda: page(text(PARAGRAPH, 16, w=420, line=24, x=40, y=40)), 'product'),
    'line-height-auto': (lambda: page(text(PARAGRAPH, 16, w=420, line=19.2, x=40, y=40, seg={'lineHeight': {'unit': 'AUTO'}})), lambda: page(text(PARAGRAPH, 16, w=420, x=40, y=40)), 'product'),
    'tracking': (lambda: page(text('Freight', 32, x=40, y=40, seg={'letterSpacing': {'unit': 'PIXELS', 'value': 6}})), lambda: page(text('Freight', 32, x=40, y=40, track=-.022)), 'product'),
    'measure': (lambda: page(text(PARAGRAPH * 3, 16, w=1000, x=40, y=40), w=1200), lambda: page(text(PARAGRAPH * 3, 16, w=520, x=40, y=40), w=1200), 'product'),
    'text-clipped': (lambda: page(text(PARAGRAPH, 16, w=300, h=24, x=40, y=40, text={'autoResize': 'NONE'})), lambda: page(text(PARAGRAPH, 16, w=300, x=40, y=40)), 'product'),
    'text-truncated': (lambda: page(text(PARAGRAPH, 16, w=300, h=24, x=40, y=40, text={'truncation': 'ENDING', 'maxLines': 1})), lambda: page(text('Short', 16, w=300, x=40, y=40, text={'truncation': 'ENDING', 'maxLines': 1})), 'product'),
    'number-truncated': (lambda: page(text('$1,284,900.00', 16, w=64, h=24, x=40, y=40, text={'truncation': 'ENDING', 'maxLines': 1})), lambda: page(text('$1,284', 16, w=64, h=24, x=40, y=40, text={'truncation': 'ENDING', 'maxLines': 1})), 'data'),
    'figure-wrapped': (lambda: page(text('$1,284,900.00', 32, w=120, x=40, y=40)), lambda: page(text('$1,284,900.00', 32, x=40, y=40)), 'data'),
    'art-cut': (lambda: page(box('Picture', 100, 100, [box('Jug', 60, 60, type='VECTOR', fill='#335544', x=20, y=50)], clips=True, x=40, y=40)),
                lambda: page(box('Picture', 100, 100, [box('Jug', 60, 60, type='VECTOR', fill='#335544', x=20, y=40), box('Sun', 200, 200, type='VECTOR', fill='#eeccaa', x=-120, y=-120)], clips=True, x=40, y=40)), 'product'),
    'target-overlap': (lambda: page(button('Delete', x=40, y=40), button('Archive', 'fill/neutral', 'text/primary', x=90, y=60)), lambda: page(button('Delete', x=40, y=40), button('Archive', 'fill/neutral', 'text/primary', x=40, y=96)), 'product'),
    'spacing-scale': (lambda: flat(auto('Screen', 'VERTICAL', 13, 32, [text('One', 14), text('Two', 14)])), lambda: flat(auto('Screen', 'VERTICAL', 12, 32, [text('One', 14), text('Two', 14)])), 'product'),
    'proximity': (lambda: page(auto('Summary', 'VERTICAL', 32, 12, [text('Total', 14), text('Tax', 14)], fill='#eeeeee')), lambda: page(auto('Summary', 'VERTICAL', 8, 12, [text('Total', 14), text('Tax', 14)], fill='#eeeeee')), 'product'),
    'heading-proximity': (lambda: page(auto('Article', 'VERTICAL', 16, 0, [text(PARAGRAPH, 14, w=400), text('Next chapter', 24), text(PARAGRAPH, 14, w=400)])),
                          lambda: page(auto('Article', 'VERTICAL', 40, 0, [text(PARAGRAPH, 14, w=400), auto('Chapter', 'VERTICAL', 8, 0, [text('Next chapter', 24), text(PARAGRAPH, 14, w=400)])])), 'product'),
    'group-gap': (lambda: page(auto('Form', 'VERTICAL', 8, 0, [auto('Name group', 'VERTICAL', 16, 0, [text('Name'), text('Hint')]), text('Other')])), lambda: page(auto('Form', 'VERTICAL', 16, 0, [auto('Name group', 'VERTICAL', 4, 0, [text('Name'), text('Hint')]), text('Other')])), 'product'),
    'spacing-monotony': (lambda: page(*(auto(f'Block {c}', 'VERTICAL', 16, 0, [text('One'), text('Two')], x=300 * (i % 2), y=100 * (i // 2)) for i, c in enumerate('abcdefghijkl'))), lambda: page(auto('Block', 'VERTICAL', 16, 0, [text('One'), text('Two')])), 'product'),
    'text-padding': (lambda: page(auto('Notice', 'HORIZONTAL', 0, [2, 3, 2, 3], [text('Saved to drafts', 14)], fill='#dbe8ff', x=40, y=40)), lambda: page(auto('Notice', 'HORIZONTAL', 0, [8, 12, 8, 12], [text('Saved to drafts', 14)], fill='#dbe8ff', x=40, y=40)), 'product'),
    'align-near-miss': (lambda: page(text('Name', 14, x=40, y=40), text('Address', 14, x=40, y=80), text('Phone', 14, x=43, y=140)), lambda: page(text('Name', 14, x=40, y=40), text('Address', 14, x=40, y=80), text('Phone', 14, x=40, y=140)), 'product'),
    'subpixel': (lambda: page(box('Tile', 100, 100, fill='#cccccc', x=40.37, y=40)), lambda: page(box('Tile', 100, 100, fill='#cccccc', x=40, y=40)), 'product'),
    'nested-radius': (lambda: page(card('Panel', box('Thumb', 224, 100, fill='#336699', radius=12, x=8, y=8, type='RECTANGLE'), x=40, y=40, radius=16)), lambda: page(card('Panel', box('Thumb', 224, 100, fill='#336699', radius=8, x=8, y=8, type='RECTANGLE'), x=40, y=40, radius=16)), 'product'),
    'stroke-consistency': (lambda: page(*(card(f'Plan {c}', x=250 * i, y=0, strokeWeight=w) for i, (c, w) in enumerate(zip('abc', (1, 1, 2))))), lambda: page(*(card(f'Plan {c}', x=250 * i, y=0) for i, c in enumerate('abc'))), 'product'),
    'shadow-quality': (lambda: page(card('Panel', x=40, y=40, effects=[SHADOW])), lambda: page(card('Panel', x=40, y=40, effects=dc.resolve(THEME, 'shadow/md'))), 'product'),
    'target-size': (lambda: page(auto('Delete button', 'HORIZONTAL', 0, [2, 4, 2, 4], [text('X', 12)], x=40, y=40, reactions=[]), auto('Edit button', 'HORIZONTAL', 0, [2, 4, 2, 4], [text('E', 12)], x=140, y=40)),
                    lambda: page(button('Delete it', h=44, x=40, y=40), button('Edit it', 'fill/neutral', 'text/primary', h=44, x=240, y=40)), 'mobile'),
    'one-primary': (lambda: page(button('Save draft', x=40, y=40), button('Publish', x=240, y=40)), lambda: page(button('Publish', x=40, y=40), button('Save draft', 'fill/neutral', 'text/primary', name='Button / Secondary', x=240, y=40)), 'product'),
    'default-name': (lambda: page(box('Frame 1268', 200, 100, [text('Billing address', 16)], x=40, y=40)), lambda: page(box('Billing', 200, 100, [text('Billing address', 16)], x=40, y=40)), 'product'),
    'missing-auto-layout': (lambda: page(box('Menu', 200, 200, [text('Home', 14, x=16, y=16), text('Orders', 14, x=16, y=48), text('Team', 14, x=16, y=80)])), lambda: page(auto('Menu', 'VERTICAL', 12, 16, [text('Home'), text('Orders'), text('Team')])), 'product'),
    'tabular-align': (lambda: page(*table()), lambda: page(*table('RIGHT')), 'data'),
    'placeholder-text': (lambda: page(text('Lorem ipsum dolor', 14)), lambda: page(text('Arrives on Tuesday', 14)), 'product'),
    'sample-content': (lambda: page(*(text(value, 14, x=40, y=40 + 40 * at) for at, value in enumerate(('Learn to throw a bowl you will use every day', 'Find a class', 'The wheel is free on Tuesday', 'From a lump of clay to your kitchen')))),
                       lambda: page(*(text(value, 14, x=40, y=40 + 40 * at) for at, value in enumerate(('Forgot your password?', 'Sign in', 'New here? Create an account')))), 'product'),
    'duplicate-rows': (lambda: page(*(box(f'Order {c}', 300, 40, [text('Mina Park', 14, x=8, y=8), text('Paid', 14, x=200, y=8)], x=0, y=48 * i) for i, c in enumerate('abc'))),
                       lambda: page(*(box(f'Order {c}', 300, 40, [text(n, 14, x=8, y=8), text('Paid', 14, x=200, y=8)], x=0, y=48 * i) for i, (c, n) in enumerate(zip('abc', ('Mina', 'Jonas', 'Rosa'))))), 'product'),
    'dark-elevation': (lambda: page(card('Panel', text('Status', 14, '#ffffff', x=16, y=16), fill='#050505', x=40, y=40), fill='#1c1c1f'), lambda: page(card('Panel', text('Status', 14, '#ffffff', x=16, y=16), fill='#2a2a2e', x=40, y=40), fill='#1c1c1f'), 'product'),
    'state-completeness': (lambda: flat(box('Button', 300, 100, [box(f'State={s}', 80, 40, type='COMPONENT') for s in ('Default', 'Hover')], type='COMPONENT_SET')),
                           lambda: flat(box('Button', 600, 100, [box(f'State={s}', 80, 40, type='COMPONENT') for s in ('Default', 'Hover', 'Focus', 'Pressed', 'Disabled', 'Loading')], type='COMPONENT_SET')), 'product'),
    'motion': (lambda: page(box('Go', 100, 40, reactions=[{'trigger': {'type': 'ON_CLICK'}, 'actions': [{'type': 'NODE', 'destinationId': '1:9', 'navigation': 'NAVIGATE', 'transition': {'type': 'SMART_ANIMATE', 'duration': .9, 'easing': {'type': 'LINEAR'}}}]}])),
               lambda: page(box('Go', 100, 40, reactions=[{'trigger': {'type': 'ON_CLICK'}, 'actions': [{'type': 'NODE', 'destinationId': '1:9', 'navigation': 'NAVIGATE', 'transition': {'type': 'SMART_ANIMATE', 'duration': .25, 'easing': {'type': 'EASE_OUT'}}}]}])), 'product'),
    'ai-gradient-text': (lambda: page(text('Freight', 48, x=40, y=40, seg={'fills': [VIOLET]})), lambda: page(text('Freight', 48, x=40, y=40)), 'marketing'),
    'ai-violet-gradient': (lambda: page(box('Hero', 700, 300, fills=[VIOLET])), lambda: page(box('Hero', 700, 300, fill='#2563eb')), 'marketing'),
    'ai-side-stripe': (lambda: page(card('Tip', box('Bar', 4, 160, fill='#e11d48', type='RECTANGLE'), text('Read this', 14, x=20, y=20), x=40, y=40)), lambda: page(card('Tip', text('Read this', 14, x=20, y=20), x=40, y=40)), 'marketing'),
    'ai-nested-cards': (lambda: page(card('Outer', card('Inner', text('Deep', 14, x=16, y=16), w=200, h=100, fill='#f0f0f0', x=16, y=16), x=40, y=40)), lambda: page(card('Outer', text('Deep', 14, x=16, y=16), x=40, y=40)), 'marketing'),
    'ai-glow': (lambda: page(card('Panel', x=40, y=40, effects=[{**SHADOW, 'color': {'r': .4, 'g': .2, 'b': 1, 'a': .5}, 'offset': {'x': 0, 'y': 0}, 'radius': 40}])), lambda: page(card('Panel', x=40, y=40)), 'marketing'),
    'ai-oversized': (lambda: page(text('Big', 140, x=40, y=40)), lambda: page(text('Big', 80, x=40, y=40)), 'marketing'),
    'ai-all-centered': (lambda: page(*(text(f'Line of words {i}', 16, w=400, x=200, y=40 * i, align='CENTER') for i in range(6))), lambda: page(*(text(f'Line of words {i}', 16, w=400, x=200, y=40 * i) for i in range(6))), 'marketing'),
    'ai-acid-accent': (lambda: page(box('Badge', 200, 60, fill='#ccff00', x=40, y=40), fill='#0a0a0a'), lambda: page(box('Badge', 200, 60, fill='#8899aa', x=40, y=40), fill='#0a0a0a'), 'marketing'),
    'colour-overload': (lambda: page(box('Left', 300, 300, fill='#39ff14'), box('Right', 300, 300, fill='#ff00ff', x=300)), lambda: page(box('Left', 300, 300, fill='#2563eb'), box('Right', 300, 300, fill='#e5e7eb', x=300)), 'product'),
    # Five-plus node tells are covered by the cliche layout, their absence by the good landing page.
    'ai-eyebrow': (cream_cliche, landing, 'marketing'), 'ai-icon-tile': (cream_cliche, landing, 'marketing'), 'ai-identical-cards': (cream_cliche, landing, 'marketing'),
    'ai-hairline-shadow': (cream_cliche, landing, 'marketing'), 'ai-numbered': (cream_cliche, landing, 'marketing'), 'ai-cream-terracotta': (cream_cliche, landing, 'marketing'),
}
CASES['unbound-token'] = (lambda: page(text('Second', 14, tone('text/secondary'), x=40, y=40)), lambda: flat(text('Second', 14, seg={'fills': [paint(tone('text/secondary'), boundVariables={'color': {'id': 'VariableID:1:2'}})]})), 'product')
# Rules whose repair is mechanical. The rest need a designer's decision and must not carry a fix.
FIXED = {'contrast-text', 'text-min-size', 'type-scale', 'line-height', 'line-height-auto', 'tracking', 'measure', 'text-clipped', 'spacing-scale', 'proximity', 'text-padding', 'align-near-miss', 'subpixel',
         'nested-radius', 'stroke-consistency', 'shadow-quality', 'target-size', 'default-name', 'unbound-token', 'missing-auto-layout', 'tabular-align', 'motion'}


class Rules(unittest.TestCase):
    maxDiff = None

    def test_every_rule_has_a_case(self):
        self.assertEqual(set(CASES), set(dc.craft()['rules']))

    def test_rule_fires_on_the_defect_and_stays_quiet_on_the_repair(self):
        for rule, (bad, good, profile) in CASES.items():
            with self.subTest(rule):
                self.assertIn(rule, found(bad(), profile, theme=THEME))
                self.assertNotIn(rule, found(good(), profile, theme=THEME))

    def test_emitted_fix_removes_the_finding(self):
        carried = set()
        for rule, (bad, _, profile) in CASES.items():
            nodes = bad()
            hits = [f for f in run(nodes, profile, theme=THEME)['findings'] if f['rule'] == rule]
            fixes = [f['fix'] for f in hits if 'fix' in f]
            if fixes:
                carried.add(rule)
                with self.subTest(rule):
                    left = [f for f in run(apply(nodes, fixes), profile, theme=THEME)['findings'] if f['rule'] == rule and 'fix' in f]
                    self.assertEqual(left, [])
        self.assertEqual(carried, FIXED)

    def test_all_fixes_together_improve_bad_layouts_and_converge(self):
        for name, build in BAD.items():
            nodes = build()
            before = run(nodes, theme=THEME)
            for _ in range(3):
                nodes = apply(nodes, lint.fix_ops(run(nodes, theme=THEME))['ops'])
            after = run(nodes, theme=THEME)
            with self.subTest(name):
                self.assertGreater(after['score'], before['score'])
                self.assertLess(after['counts']['error'] + after['counts']['warn'], before['counts']['error'] + before['counts']['warn'])

    def test_fix_ops_use_only_contract_operations_and_props(self):
        import design_ops_compile
        contract = json.loads((ROOT / 'library/design-ops/contract.json').read_text(encoding='utf-8'))
        for rule, (bad, _, profile) in CASES.items():
            document = lint.fix_ops(run(bad(), profile, theme=THEME))
            if document['ops']:
                with self.subTest(rule):
                    design_ops_compile.compile_document(document)
            for op in document['ops']:
                self.assertIn(op['op'], contract['ops'])
                table = contract['props'] if op['op'] == 'set' else contract['textRangeProps']
                for props in [op['props']] if op['op'] == 'set' else [r['props'] for r in op['ranges']]:
                    self.assertLessEqual(set(props), set(table), rule)
                    self.assertLessEqual(set(props.get('bind', {})), {*contract['bindable']['node'], *contract['bindable']['text']})


class Pictures(unittest.TestCase):
    """Rules for icons and layers leave the shapes of a drawing alone."""
    def shapes(self, *colors, **extra):
        return [box('Vector', 9.4, 9.4, type='VECTOR', fill=color, x=3.3 + at, y=4.1, **extra) for at, color in enumerate(colors)]

    def test_the_shapes_of_a_picture_are_not_icons_or_layers(self):
        for name, size, colors in (('large', 120, ('#dddddd',)), ('small with colours', 40, ('#dddddd', '#cccccc', '#bbbbbb'))):
            with self.subTest(name):
                group = box('Group', size - .5, size - .5, self.shapes(*colors), type='GROUP', x=.5, y=.5)
                stand = auto('Vase', 'HORIZONTAL', 0, [0, 0, 43, 0], [box('Drawing', size, size, [group])], w=300, h=200, fill='#f4f4f4')
                self.assertFalse({'contrast-ui', 'subpixel', 'default-name', 'spacing-scale'} & found(page(stand), 'marketing'))

    def test_an_icon_is_still_checked(self):
        self.assertIn('contrast-ui', found(page(box('Icon', 20, 20, self.shapes('#dddddd'), x=40, y=40))))

    def test_initials_in_a_disc_need_no_text_padding(self):
        disc = auto('Avatar', 'HORIZONTAL', 0, [8, 7, 8, 7], [text('MJ', 12, '#111111', w=18, line=16)], w=32, h=32, counter='CENTER', fill='#e2e8e5', radius=999)
        self.assertNotIn('text-padding', found(page(disc)))

    def test_a_hanging_bracket_is_not_cut_by_the_screen(self):
        mark = text('「', 24, w=24, x=-4, y=40, line=34, track=.02)
        self.assertFalse({'text-clipped', 'contrast-text', 'tracking'} & found(flat(box('Screen', 390, 300, [mark], fill='#ffffff', clips=True)), 'marketing'))


class Backdrops(unittest.TestCase):
    def ratio(self, nodes):
        return [f['measured'] for f in run(nodes)['findings'] if f['rule'] == 'contrast-text']

    def test_a_sibling_under_half_of_the_text_counts(self):
        slab = box('Slab', 60, 60, fill='#111111', x=0, y=0, type='RECTANGLE')
        self.assertEqual(self.ratio(page(slab, text('Half on black, half on white', 16, '#111111', x=10, y=10)))[0]['background'], '#111111')
        self.assertEqual(self.ratio(page(text('Half on black, half on white', 16, '#111111', x=10, y=10), box('Later', 5, 5, fill='#111111', x=700, y=500))), [])

    def test_opacity_clipping_and_wide_boxes(self):
        self.assertTrue(self.ratio(page(box('Faded', 300, 100, [text('Quiet words', 14, '#444444', x=8, y=8)], opacity=.4))))
        clipped = box('Mask', 100, 100, [box('Big', 700, 100, fill='#111111', type='RECTANGLE')], clips=True)
        self.assertEqual(self.ratio(page(clipped, text('Outside the clip', 14, '#111111', x=200, y=10))), [])
        self.assertEqual(self.ratio(page(box('Dark half', 300, 60, fill='#111111', x=400, type='RECTANGLE'), text('Short', 14, '#111111', w=700, x=10, y=10))), [])

    def test_linear_gradient_is_read_at_the_text_and_disabled_controls_are_exempt(self):
        fade = {'type': 'GRADIENT_LINEAR', 'gradientTransform': [[1, 0, 0], [0, 1, 0]], 'gradientStops': [{'position': 0, 'color': {'r': 1, 'g': 1, 'b': 1, 'a': 1}}, {'position': 1, 'color': {'r': 0, 'g': 0, 'b': 0, 'a': 1}}]}
        self.assertEqual(self.ratio(page(box('Fade', 800, 100, fills=[fade], type='RECTANGLE'), text('Left', 14, '#111111', x=10, y=10))), [])
        self.assertTrue(self.ratio(page(box('Fade', 800, 100, fills=[fade], type='RECTANGLE'), text('Right', 14, '#111111', x=700, y=10))))
        self.assertEqual(self.ratio(page(button('Pay', 'fill/disabled', 'text/disabled', name='Button / Disabled'))), [])

    def test_a_state_switches_contrast_off_and_a_screen_name_does_not(self):
        row = lambda **extra: box('Accounts', 300, 60, [text('Pale words', 14, '#aaaaaa', x=8, y=8)], **extra)
        self.assertTrue(self.ratio(page(box('Inactive users', 700, 400, [row()]))))
        self.assertTrue(self.ratio(flat(box('Inactive users', 700, 400, [row()], fill='#ffffff'))))
        self.assertTrue(self.ratio(page(row(type='INSTANCE', component={'props': {'Label#1:2': 'Inactive accounts', 'State': 'Default'}}))))
        for component in ({'props': {'State': 'Disabled'}}, {'props': {}, 'mainName': 'State=Disabled, Size=Small'}, {'props': {'Disabled#4:1': True}}, {'props': {'Disabled #1#4:1': True, 'Disabled #2#4:2': False}}, {'props': {'Enabled': False}}):
            with self.subTest(component=component):
                self.assertEqual(self.ratio(page(row(type='INSTANCE', component=component))), [])
        self.assertTrue(self.ratio(page(row(type='INSTANCE', component={'props': {'Disabled#4:1': False}}))))

    def test_layers_without_opacity_are_not_judged(self):
        ghost = text('Saving', 14, '#eeeeee', x=8, y=8)
        self.assertEqual(self.ratio(page(box('Busy', 300, 60, [ghost], opacity=0))), [])
        self.assertEqual(self.ratio(page({**ghost, 'opacity': 0})), [])

    def test_a_label_without_its_button_is_reported_as_unknown_and_not_repainted(self):
        # A batch that touched only the label inspects only the label.
        nodes = [{**row, 'parent': '7:7'} for row in flat(text('Pay', 14, '#ffffff', x=16, y=10))]
        result = run(nodes)
        self.assertNotIn('contrast-text', {f['rule'] for f in result['findings']})
        self.assertIn('background unknown', result['notes'][0])
        # With the painted layer around it as context the label is checked, and the context itself is not.
        around = {'id': '7:7', 'parent': '0:1', 'type': 'FRAME', 'name': 'Frame 9', 'x': 0, 'y': 0, 'w': 90, 'h': 40, 'fills': [paint('#93c5fd')], 'context': True}
        result = run([around, *nodes])
        self.assertEqual({f['node'] for f in result['findings']}, {nodes[0]['id']})
        self.assertIn('contrast-text', {f['rule'] for f in result['findings']})

    def test_a_white_label_on_the_brand_darkens_the_fill_and_keeps_the_label(self):
        nodes = page(auto('Pay button', 'HORIZONTAL', 0, [10, 16, 10, 16], [text('Pay', 14, '#ffffff')], fill='#a78bfa', radius=8, x=40, y=40))
        finding = next(f for f in run(nodes)['findings'] if f['rule'] == 'contrast-text')
        self.assertEqual(finding['fix']['target'], nodes[1]['id'])
        fixed = apply(nodes, [finding['fix']])
        self.assertEqual(self.ratio(fixed), [])
        self.assertAlmostEqual(dc.rgb_to_oklch(lint.solid(fixed[1]))[2], dc.rgb_to_oklch(dc.parse_color('#a78bfa'))[2], delta=6)
        gradient = page(box('Banner', 600, 100, [text('Total spend', 14, '#bbbbbb', x=16, y=10)], fills=[VIOLET], x=0, y=0))
        self.assertEqual([('fix' in f) for f in run(gradient)['findings'] if f['rule'] == 'contrast-text'], [False])
        nodes[1]['fills'][0]['boundVariables'] = {'color': {'type': 'VARIABLE_ALIAS', 'id': 'VariableID:1:1'}}
        finding = next(f for f in run(nodes)['findings'] if f['rule'] == 'contrast-text')
        self.assertNotIn('fix', finding)
        self.assertIn('token', finding['expected']['how'])

    def test_recolouring_keeps_the_hue_and_uses_a_token_of_the_same_role(self):
        def color(value):
            return next(f['fix']['props']['fills'][0]['color'] for f in run(page(text('Fine print', 14, value, x=40, y=40)), theme=THEME)['findings'] if f['rule'] == 'contrast-text')
        self.assertIn(color('#aaaaaa'), [{'$var': f'Kit Color/text/{n}'} for n in ('secondary', 'tertiary')])
        self.assertEqual(color('#7ea6f5'), {'$var': 'Kit Color/accent/text'})
        variable = lambda value: [{'ref': 'v1', 'name': 'text/muted', 'type': 'COLOR', 'scopes': ['TEXT_FILL'], 'value': value}]
        for value, taken in (('#00000066', False), ('#000000cc', True)):
            fixes = [f['fix']['props']['fills'][0]['color'] for f in run(page(text('Fine print', 14, '#aaaaaa', x=40, y=40)), tokens=variable(value))['findings'] if f['rule'] == 'contrast-text']
            self.assertEqual([fix == {'$var': 'v1'} for fix in fixes], [taken], value)
        pink = color('#ff6fd0')
        self.assertNotIn('$var', pink)
        self.assertAlmostEqual(dc.rgb_to_oklch(tuple(pink[k] for k in 'rgb'))[2], dc.rgb_to_oklch(dc.parse_color('#ff6fd0'))[2], delta=3)

    def test_mixed_segments_get_a_range_fix(self):
        node = text('Total 42 dollars', 14, '#111111', x=40, y=40)
        seg = node['text']['segments'][0]
        node['text']['segments'] = [{**seg, 'end': 6}, {**seg, 'start': 6, 'fills': [paint('#cccccc')]}]
        fixes = [f['fix'] for f in run(page(node))['findings'] if f['rule'] == 'contrast-text']
        self.assertEqual([(f['op'], f['ranges'][0]['start'], f['ranges'][0]['end']) for f in fixes], [('text-range', 6, 16)])


class Interface(unittest.TestCase):
    def test_a_small_part_of_a_line_is_no_paragraph(self):
        def judged(value, cut, h, small=12, auto=False):
            node = text(value, 40, line=48, h=h, w=260, x=40, y=40)
            seg = node['text']['segments'][0]
            line = {'unit': 'AUTO'} if auto else {'unit': 'PIXELS', 'value': 16}
            node['text']['segments'] = [{**seg, 'end': cut}, {**seg, 'start': cut, 'fontSize': small, 'lineHeight': line}]
            return found(page(node)) & {'text-min-size', 'line-height-auto', 'measure'}
        self.assertEqual(judged('$49 per month', 3, 48), set())
        self.assertEqual(judged('$49 per month', 3, 48, auto=True), set())
        self.assertEqual(judged('$49 per month, billed once a year', 3, 64), {'text-min-size'}, 'the small part goes on below the price')
        self.assertEqual(judged('$49 per month, billed once a year', 3, 65, auto=True), {'text-min-size', 'line-height-auto'})
        line = text('* ' + PARAGRAPH, 16, line=48, w=900, h=48, x=40, y=40)
        seg = line['text']['segments'][0]
        line['text']['segments'] = [{**seg, 'end': 1, 'lineHeight': {'unit': 'PIXELS', 'value': 16}}, {**seg, 'start': 1}]
        self.assertNotIn('measure', found(page(line, w=1200)), 'one line, whatever the height of its first sign')

        def measured(small, tall, h):
            words = PARAGRAPH * 3 + ' Call 555 0100 at any hour, or write to the desk.'
            node = text(words, 12, line=small, w=1200, h=h, x=40, y=40)
            seg, cut = node['text']['segments'][0], words.index('555')
            number = {**seg, 'start': cut, 'end': cut + 8, 'fontSize': 24, 'lineHeight': {'unit': 'PIXELS', 'value': tall}}
            node['text']['segments'] = [{**seg, 'end': cut}, number, {**seg, 'start': cut + 8}]
            return 'measure' in found(page(node, w=1300))
        self.assertTrue(measured(16, 36, 52), 'two lines, one of them as high as the large number')
        self.assertTrue(measured(18, 40, 58))
        self.assertTrue(measured(16, 36, 68), 'three lines')
        self.assertFalse(measured(16, 36, 36), 'one line')

        words = '99.9% 가동률은 지난 구십 일 동안 모든 지역에서 바깥에서 일 분마다 잰 값이며 계획된 작업 시간도 함께 넣어 계산했습니다'
        node = text(words, 12, w=1200, h=46, x=40, y=40)
        seg = {key: value for key, value in node['text']['segments'][0].items() if key != 'lineHeight'}
        node['text']['segments'] = [{**seg, 'end': 5, 'fontSize': 32}, {**seg, 'start': 5}]
        self.assertNotIn('measure', found(page(node, w=1300)), 'one line that starts with its large part')
        blank = text('Title\n\nBody', 16, w=300, h=72, x=40, y=40)
        seg = blank['text']['segments'][0]
        blank['text']['segments'] = [{**seg, 'end': 6}, {**seg, 'start': 6, 'end': 7, 'lineHeight': {'unit': 'PIXELS', 'value': 0}}, {**seg, 'start': 7}]
        found(page(blank))

    def test_offsets_count_utf16_units(self):
        node = text('🎉🎉 Total 42', 14, '#111111', x=40, y=40)
        seg = node['text']['segments'][0]
        node['text']['segments'] = [{**seg, 'end': 11}, {**seg, 'start': 11, 'end': 13, 'fills': [paint('#cccccc')]}]
        self.assertEqual([s['chars'] for s in lint.segments(node)], ['🎉🎉 Total ', '42'])
        self.assertEqual([f['measured']['text'] for f in run(page(node))['findings'] if f['rule'] == 'contrast-text'], ['42'])

    def test_size_fixes_never_push_controls_into_each_other(self):
        small = lambda label, x: box(f'{label} button', 20, 20, [text(label, 12, x=6, y=2)], x=x, y=40, fill='#eeeeee', radius=4)
        fixes = lambda *kids: [('fix' in f) for f in run(page(*kids), {'surface': 'product', 'platform': 'ios'})['findings'] if f['rule'] == 'target-size']
        self.assertEqual(fixes(small('A', 40), small('B', 70)), [False, False])
        self.assertEqual(fixes(small('A', 40), small('B', 200)), [True, True])

    def test_a_layer_between_two_edges_is_reported_and_not_moved(self):
        words = [text(word, 14, x=x, y=40 + 40 * at) for at, (word, x) in enumerate((('Heading', 20), ('Caption', 24), ('First field', 27), ('Second field', 27)))]
        hits = [f for f in run(page(*words))['findings'] if f['rule'] == 'align-near-miss' and f['name'] == 'Caption']
        self.assertEqual([('fix' in f) for f in hits], [False])

    def test_short_lines_in_a_wide_box_are_not_long_lines(self):
        short = '\n'.join(f'Item number {n} is here' for n in range(10))
        wide = lambda words: 'measure' in found(page(text(words, 14, w=700, h=200, x=40, y=40)))
        self.assertEqual((wide(short), wide(f'{short}\n{PARAGRAPH}')), (False, True))

    def test_a_turned_text_is_where_it_is_drawn(self):
        # Counter-clockwise around its first corner, so this axis title runs from y 300 up to 170.
        title = lambda w=130, **extra: text('Revenue in million', 14, w=w, h=20, x=24, y=300, rotation=90, **extra)
        overlap = lambda *kids: 'text-overlap' in found(page(*kids))
        self.assertFalse(overlap(title(), text('0', 14, x=50, y=300)))
        self.assertTrue(overlap(title(), text('100', 14, x=26, y=230)))
        self.assertFalse(overlap(title(align='RIGHT', w=260), text('100', 14, x=26, y=230)), 'the words are at the far end of the box')
        turned = page(box('Axis', 200, 20, [text('Low', 14, x=0, y=0)], x=24, y=300, rotation=90), text('5', 14, x=26, y=286))
        self.assertEqual([f['name'] for f in run(turned)['findings'] if f['rule'] == 'text-overlap'], ['5'])
        group = page(box('Group', 200, 20, [text('Low', 14, x=0, y=0, rotation=90)], type='GROUP', x=24, y=300, rotation=90), text('5', 14, x=26, y=286))
        self.assertIn('text-overlap', found(group), 'the rotation of a layer in a group already has the one of the group')

    def test_a_slanted_layer_does_not_cover_the_box_around_it(self):
        for shape in ({'w': 500, 'h': 4, 'x': 20, 'y': 380}, {'w': 200, 'h': 200, 'x': 60, 'y': 200}):
            slanted = {**box('Slanted', shape['w'], shape['h'], [], fill='#111111', x=shape['x'], y=shape['y'], rotation=45), 'type': 'RECTANGLE'}
            self.assertNotIn('contrast-text', found(page(slanted, text('Title', 14, '#222222', x=40, y=60))))

    def test_slanted_layers_are_compared_by_their_shape(self):
        # Turned by 45 degrees around the first corner: up and to the right. The second text lies in the box around the first one, beside its words.
        slant = lambda x, y, words='Diagonal words', **extra: text(words, 14, w=200, h=20, x=x, y=y, rotation=45, **extra)
        overlap = lambda *kids: 'text-overlap' in found(page(*kids))
        self.assertFalse(overlap(slant(40, 300), text('Beside', 14, x=40, y=210)))
        self.assertTrue(overlap(slant(40, 300), slant(44, 300)))
        stripe = lambda **place: {**box('Stripe', 200, 200, [], fill='#111111', rotation=45, **place), 'type': 'RECTANGLE'}
        self.assertIn('contrast-text', found(page(stripe(x=60, y=200), text('Title', 14, '#222222', x=180, y=200))), 'in the middle of the stripe')
        self.assertNotIn('contrast-text', found(page(stripe(x=60, y=200), text('Title', 14, '#222222', x=62, y=70))), 'in an empty corner of the box around it')
        self.assertNotIn('target-overlap', found(page(button('One', x=40, y=300, rotation=45), button('Two', x=40, y=220))))
        self.assertIn('target-overlap', found(page(button('One', x=40, y=300, rotation=45), button('Two', x=60, y=250))))
        inside = lambda along: text('Inside', 14, w=60, h=20, x=along * math.cos(math.pi / 6) + 10, y=20 * math.cos(math.pi / 6) - along / 2)
        clip = lambda along: 'text-clipped' in found(page(box('Tilted', 200, 60, [inside(along)], x=60, y=300, rotation=30, clips=True)))
        self.assertEqual((clip(20), clip(170)), (False, True))

    def test_the_letters_that_figma_measured_count_before_the_estimate(self):
        overlap = lambda **ink: 'text-overlap' in found(page(text('illicit illicit', 14, w=200, h=20, x=40, y=40, **ink), text('Beside', 14, x=95, y=40)))
        measured = text('illicit illicit', 14, w=200, h=20, x=40, y=40)
        measured['text']['ink'] = [0, 4, 50, 12]
        self.assertTrue(overlap(), 'the estimate is wider than these narrow letters')
        self.assertFalse('text-overlap' in found(page(measured, text('Beside', 14, x=95, y=40))))
        tall = text('One line by the estimate', 14, w=400, h=20, x=40, y=40)
        tall['text'].update(autoResize='NONE', ink=[0, 3, 180, 53])
        self.assertIn('text-clipped', found(page(tall)), 'the letters need three lines')

    def test_an_alias_takes_the_mode_of_its_own_collection(self):
        alias, modes = {'type': 'VARIABLE_ALIAS', 'id': 'VariableID:1:1'}, lambda key: [{'id': f'{key}:0', 'name': 'Light'}, {'id': f'{key}:1', 'name': 'Dark'}]
        tokens = lint.variable_tokens([
            {'id': 'c1', 'name': 'Brand', 'modes': modes(1), 'variables': [{'id': 'VariableID:1:1', 'name': 'ink', 'type': 'COLOR', 'values': {'Light': '#445566', 'Dark': '#aabbcc'}, 'scopes': []}]},
            {'id': 'c2', 'name': 'Color', 'modes': modes(2), 'variables': [{'id': 'VariableID:2:2', 'name': 'text', 'type': 'COLOR', 'values': {'Light': alias, 'Dark': alias}, 'scopes': ['TEXT_FILL']}]}])
        at = next(token['at'] for token in tokens if token['ref'] == 'VariableID:2:2')
        self.assertEqual([at(chosen) for chosen in ({}, {'c1': '1:1'}, {'c2': '2:1', 'c1': '1:0'}, {'c2': '2:1'})],
                         [('#445566', True), ('#aabbcc', True), ('#445566', True), ('#445566', False)])

    def test_a_menu_over_a_button_is_no_overlap(self):
        menu = box('Menu', 200, 120, [button('Rename', x=8, y=8)], fill='#ffffff', x=40, y=40)
        self.assertNotIn('target-overlap', found(page(button('Delete', x=40, y=40), menu)))

    def test_a_chosen_day_is_not_a_second_primary(self):
        day = button('14', name='Calendar day', h=40, x=40, y=200)
        chosen = button('Week', name='View', x=240, y=200, type='INSTANCE', component={'props': {'State': 'Selected'}})
        self.assertNotIn('one-primary', found(page(button('Publish', x=40, y=40), day, chosen)))

    def test_hidden_and_scrolled_text_is_not_reported(self):
        strip = box('Dates', 200, 40, [text('Monday', 14, x=8, y=8), text('Tuesday', 14, x=190, y=8), text('Friday', 14, x=400, y=8)], clips=True, overflow='HORIZONTAL', x=600, y=40)
        self.assertNotIn('text-clipped', found(page(strip, clips=True)))
        covered = box('Panel', 200, 40, [text('Above the fold', 14, x=8, y=8), text('Below the fold', 14, x=8, y=60)], clips=True, x=40, y=40)
        self.assertNotIn('text-overlap', found(page(covered, text('Under the panel', 14, x=48, y=100))))

    def test_a_poster_is_not_a_web_page(self):
        poster = page(text('Jazz', 320, x=40, y=40, seg={'letterSpacing': {'unit': 'PERCENT', 'value': -8}}), text('Doors at nine', 8, x=40, y=700),
                      box('Glow', 300, 300, fills=[VIOLET], x=700, y=700, blendMode='SCREEN', type='RECTANGLE'), w=1080, h=1350)
        result = run(poster, 'graphic')
        self.assertEqual({f['rule'] for f in result['findings']}, {'text-min-size'})
        self.assertIn('judge by eye', result['notes'][0])
        self.assertEqual(lint.fix_ops(result)['ops'], [])
        for finding in run(poster, 'marketing')['findings']:
            if finding['name'] == 'Jazz' and 'fix' in finding:
                self.assertNotIn(finding['rule'], ('type-scale', 'tracking', 'text-min-size'))

    def test_screens_come_before_component_sheets(self):
        sheet = box('Button', 300, 100, [box('State=Default', 80, 40, [text('Faint', 14, '#cccccc')], type='COMPONENT')], type='COMPONENT_SET')
        names = [f['name'] for f in run(flat(sheet, box('Screen', 800, 600, [text('Fainter', 14, '#dddddd', x=8, y=8)], fill='#ffffff')))['findings'] if f['rule'] == 'contrast-text']
        self.assertEqual(names, ['Fainter', 'Faint'])

    def test_a_dark_frame_gets_the_dark_value_of_a_token(self):
        variables = [{'id': 'c2', 'name': 'Color', 'modes': [{'id': '1:0', 'name': 'Light'}, {'id': '1:1', 'name': 'Dark'}], 'variables': [
            {'id': 'VariableID:2:2', 'name': 'text/muted', 'type': 'COLOR', 'values': {'Light': '#445566', 'Dark': '#aabbcc'}, 'scopes': ['TEXT_FILL']}]}]
        def picked(color, tokens=None, **frame):
            nodes = page(text('Raw', 14, color, x=40, y=40), fill='#101010', **frame)
            hits = [f for f in run(nodes, tokens=tokens or lint.variable_tokens(variables))['findings'] if f['rule'] == 'unbound-token']
            return [('fix' in f) for f in hits]
        self.assertEqual(picked('#aabbcc', modes={'c2': '1:1'}), [True])
        self.assertEqual(picked('#445566', modes={'c2': '1:1'}), [])
        # A theme file knows modes by name only; which one the frame uses stays open, so the name is reported without a repair.
        self.assertEqual(picked(tone('text/secondary'), tokens=dc.tokens(THEME), modes={'c9': '9:1'}), [False])
        self.assertEqual(picked(tone('text/secondary'), tokens=dc.tokens(THEME)), [True])

    def test_fix_documents_are_never_empty_or_half_empty(self):
        import design_ops_compile
        both = {'findings': [{'fix': {'op': 'set', 'target': '1:1', 'props': {'cornerRadius': 8}}}, {'fix': {'op': 'set', 'target': '1:1', 'props': {'bind': {'cornerRadius': {'$var': 'Dimension/radius/8'}}}}}]}
        document = lint.fix_ops(both)
        self.assertEqual(document, {'ops': [{'op': 'set', 'target': '1:1', 'props': {'cornerRadius': 8}}]})
        design_ops_compile.compile_document(document)
        both['findings'][0]['fix']['props'] = {'topLeftRadius': 8, 'topRightRadius': 8}
        self.assertEqual(lint.fix_ops(both)['ops'][0]['props'], {'topLeftRadius': 8, 'topRightRadius': 8}, 'a token for all four corners would undo the two')
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / 'fix.json'
            self.assertIn('nothing to fix', lint.write_fixes({'findings': []}, target))
            self.assertFalse(target.exists())

    def test_variables_already_bound_in_the_file_are_found_without_a_theme(self):
        bound = text('Bound', 14, x=40, y=40, seg={'fills': [paint('#445566', boundVariables={'color': {'type': 'VARIABLE_ALIAS', 'id': 'VariableID:7:7'}})]})
        hits = [f for f in run(page(bound, text('Raw twin', 14, '#445566', x=40, y=80)))['findings'] if f['rule'] == 'unbound-token']
        self.assertEqual([h['fix']['props']['fills'][0]['color'] for h in hits], [{'$var': 'VariableID:7:7'}])

    def test_variables_of_a_look_result_are_matched_through_aliases(self):
        look = {'inspect': {'nodes': flat(text('Raw', 14, '#445566'))}, 'lists': {'variables': [
            {'id': 'c1', 'name': 'Primitives', 'modes': [{'id': 'm', 'name': 'Value'}], 'variables': [{'id': 'VariableID:1:1', 'name': 'slate/600', 'type': 'COLOR', 'values': {'Value': {'r': .2667, 'g': .3333, 'b': .4, 'a': 1}}, 'scopes': []}]},
            {'id': 'c2', 'name': 'Color', 'modes': [{'id': 'l', 'name': 'Light'}, {'id': 'd', 'name': 'Dark'}], 'variables': [
                {'id': 'VariableID:2:2', 'name': 'text/muted', 'type': 'COLOR', 'values': {'Light': {'type': 'VARIABLE_ALIAS', 'id': 'VariableID:1:1'}}, 'scopes': ['TEXT_FILL']}]}]}}
        hits = [f for f in run(look)['findings'] if f['rule'] == 'unbound-token']
        self.assertEqual([(h['expected'], h['fix']['props']['fills'][0]['color']) for h in hits], [({'token': {'fills': 'text/muted'}}, {'$var': 'VariableID:2:2'})])

    def test_bridge_details_scrolling_masks_grid_gaps_and_side_strokes(self):
        scroller = box('List', 200, 100, [text('Below the fold', 14, x=8, y=92)], clips=True, overflow='VERTICAL')
        self.assertNotIn('text-clipped', found(page(scroller)))
        scroller.pop('overflow')
        self.assertIn('text-clipped', found(page(scroller)))
        self.assertNotIn('contrast-text', found(page(box('Mask', 300, 100, fill='#000000', mask='ALPHA', type='RECTANGLE'), text('Dark ink', 14, x=8, y=8))))
        self.assertIn('spacing-scale', found(page(box('Tiles', 300, 100, layout={'mode': 'GRID', 'rowGap': 13, 'columnGap': 16, 'pad': [0, 0, 0, 0]}))))
        self.assertIn('ai-side-stripe', found(page(card('Tip', text('Read this', 14, x=20, y=20), strokes=[paint('#e11d48')], strokeWeight=[0, 0, 0, 4], x=40, y=40)), 'marketing'))

    def test_instance_sublayers_carry_no_fix_and_styled_text_is_not_detached(self):
        nodes = page(box('Card', 300, 100, [text('Faint', 14, '#cccccc', x=8, y=8)], type='INSTANCE'), text('Styled', 9, x=40, y=300, seg={'textStyleId': 'S:1'}))
        rows = {f['rule']: f for f in run(nodes)['findings']}
        self.assertNotIn('fix', rows['contrast-text'])
        self.assertNotIn('fix', rows['text-min-size'])

    def test_ignore_and_bad_profiles(self):
        self.assertNotIn('ai-violet-gradient', found(CASES['ai-violet-gradient'][0](), {'surface': 'marketing', 'ignore': ['ai-violet-gradient']}))
        for profile in ('poster', {'surface': 'product', 'ignore': ['nope']}, {'platform': 'tv'}, {'tone': 'warm'}):
            with self.assertRaises(ValueError):
                run(dashboard(), profile)
        with self.assertRaises(ValueError):
            run([])
        with self.assertRaisesRegex(ValueError, 'row 9:9 has no type'):
            run([{'id': '9:9', 'name': 'Card'}])

    def test_the_prefix_comes_from_the_theme_file(self):
        with tempfile.TemporaryDirectory() as directory:
            source, theme = Path(directory) / 'look.json', Path(directory) / 'theme.json'
            source.write_text(json.dumps({'inspect': {'nodes': neon_lorem()}}), encoding='utf-8')
            theme.write_text(json.dumps(THEME), encoding='utf-8')
            with redirect_stdout(io.StringIO()), patch.object(lint, 'lint_snapshot', wraps=lint.lint_snapshot) as call:
                lint.main(['lint', str(source), '--theme', str(theme)])
        self.assertEqual({row['ref'].split('/')[0] for row in call.call_args.kwargs['tokens']}, {'Kit Color', 'Kit Dimension'})

    def test_a_file_that_is_no_theme_is_named(self):
        with tempfile.TemporaryDirectory() as directory:
            source, theme = Path(directory) / 'look.json', Path(directory) / 'theme.json'
            source.write_text(json.dumps({'inspect': {'nodes': neon_lorem()}}), encoding='utf-8')
            for wrong in (dc.to_ops(THEME), [], {}):
                theme.write_text(json.dumps(wrong), encoding='utf-8')
                with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as said:
                    code = lint.main(['lint', str(source), '--theme', str(theme)])
                self.assertEqual((code, out.getvalue()), (2, ''))
                self.assertEqual(said.getvalue(), f'error: {theme} is not a theme; save the output of "design_craft.py theme"\n')

    def test_command_line_writes_fixes(self):
        with tempfile.TemporaryDirectory() as directory:
            source, target, theme = (Path(directory) / n for n in ('look.json', 'ops.json', 'theme.json'))
            source.write_text(json.dumps({'inspect': {'nodes': neon_lorem()}}), encoding='utf-8')
            theme.write_text(json.dumps(THEME), encoding='utf-8')
            with redirect_stdout(io.StringIO()) as out:
                code = lint.main(['lint', str(source), '--profile', 'marketing', '--theme', str(theme), '--fix-out', str(target)])
            self.assertEqual(code, 1)
            self.assertIn('placeholder-text', out.getvalue())
            self.assertTrue(json.loads(target.read_text(encoding='utf-8'))['ops'])


if __name__ == '__main__':
    unittest.main()
