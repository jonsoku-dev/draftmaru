"""What the offline preview makes of each operation and property, read from its layer tree and its HTML without a browser."""
import base64
import json
from pathlib import Path
import re
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))

import design_ops_compile
import design_preview
from design_preview_model import Document

INK, PAPER = '#111111', '#ffffff'
BOX = {'type': 'RECTANGLE', 'size': [10, 10], 'fill': INK}
SVG = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 12"><path d="M0 0h1"/></svg>'


def play(*ops, **document):
    """The document after every operation, before anything is drawn."""
    return Document(design_ops_compile.compile_document({'ops': json.loads(json.dumps(ops)), **document}).payload)


def draw(*ops, node=None, mode=None, **document):
    """``(html of the first layer, notes)``"""
    _, figures, notes = design_preview.preview({'ops': json.loads(json.dumps(ops)), **document}, node=node, mode=mode)
    return figures[0][1], notes


def row(*names, **props):
    return {'type': 'FRAME', 'as': 'row', 'name': 'Row', 'layout': 'row', **props, 'children': [{**BOX, 'as': name, 'name': name} for name in names]}


def color(ink):
    return tuple(round(ink['color'][part] * 255) for part in 'rgb')


class PlayTest(unittest.TestCase):
    def order(self, *ops):
        return [layer.name for layer in play(*ops).names['row'].children]

    def test_a_move_lands_where_the_bridge_puts_it(self):
        start = row('a', 'b', 'c', 'd')
        for fields, wanted in (({'target': 'a', 'before': 'c'}, 'bacd'), ({'target': 'a', 'after': 'c'}, 'bcad'), ({'target': 'd', 'before': 'b'}, 'adbc'),
                               ({'targets': ['a', 'b'], 'after': 'd'}, 'cdab'), ({'targets': ['d', 'c'], 'index': 1}, 'adcb'), ({'target': 'a', 'index': 2}, 'bcad'),
                               ({'target': 'b'}, 'acdb')):
            with self.subTest(fields):
                self.assertEqual(''.join(self.order(start, {'op': 'move', 'parent': 'row', **fields})), wanted)

    def test_a_clone_lies_beside_its_source(self):
        self.assertEqual(self.order(row('a', 'b'), {'op': 'clone', 'target': 'a', 'as': 'copy', 'props': {'name': 'copy'}}), ['a', 'copy', 'b'])
        copied = play(row('a', 'b'), {'type': 'FRAME', 'as': 'other'}, {'op': 'clone', 'target': 'row', 'as': 'copy', 'parent': 'other'}, {'op': 'set', 'target': 'a', 'fill': PAPER})
        self.assertEqual(color(copied.names['copy'].children[0].props['fills'][0]), (17, 17, 17), 'a later change of the source leaves the copy alone')

    def test_delete_ungroup_and_combine(self):
        self.assertEqual(self.order(row('a', 'b'), {'op': 'delete', 'targets': ['a']}), ['b'])
        grouped = [row('a', 'b', 'c'), {'op': 'group', 'targets': ['a', 'b'], 'as': 'g', 'index': 0, 'props': {'name': 'G'}}]
        self.assertEqual(self.order(*grouped), ['G', 'c'])
        self.assertEqual(self.order(*grouped, {'op': 'ungroup', 'target': 'g'}), ['a', 'b', 'c'])
        for op in ({'op': 'group'}, {'op': 'flatten'}, {'op': 'boolean', 'operation': 'UNION'}):
            for targets, wanted in (('ab', 'Gcd'), ('ac', 'bGd'), ('cd', 'abG')):
                made = {**op, 'targets': list(targets), 'as': 'g', 'props': {'name': 'G'}}
                self.assertEqual(''.join(self.order(row('a', 'b', 'c', 'd'), made)), wanted, 'the place of the topmost source')
            self.assertEqual(self.order(row('a', 'b'), {**BOX, 'as': 'x'}, {**BOX, 'as': 'y'}, {**op, 'targets': ['x', 'y'], 'parent': 'row', 'as': 'g', 'props': {'name': 'G'}}), ['a', 'b', 'G'])
        for op, words in (({'op': 'flatten'}, None), ({'op': 'boolean', 'operation': 'UNION'}, 'separate shapes'),
                          ({'op': 'transform-group', 'modifiers': [{'type': 'REPEAT', 'repeatType': 'LINEAR', 'unitType': 'PIXELS', 'offset': 8, 'axis': 'HORIZONTAL', 'count': 2}]}, 'Transform modifiers')):
            done = play(row('a', 'b'), {**op, 'targets': ['a', 'b'], 'as': 'g'})
            self.assertEqual([layer.type for layer in done.names['row'].children], ['GROUP'])
            self.assertEqual(any(words in note for note in done.notes), True) if words else self.assertEqual(done.notes, [])

    def test_what_has_no_picture_is_named_once(self):
        track = {'op': 'motion-track', 'target': 'row', 'field': 'OPACITY', 'track': [[0, 0], [1, 1]]}
        self.assertEqual(play(row('a'), track, track).notes, ['motion-track is not shown in the preview'])
        self.assertEqual(play(row('a'), {'op': 'aspect-lock', 'target': 'row', 'locked': True}).notes, [])
        self.assertEqual(play(row('a'), {'op': 'set', 'target': '12:3', 'opacity': 1}).notes, ["set needs '12:3' from the open file; skipped"])
        self.assertIn('outlined stroke', play(row('a'), {'op': 'outline-stroke', 'target': 'a', 'as': 'o'}, {'op': 'set', 'target': 'o', 'opacity': .5}).notes[0])
        html, notes = draw(row('a', fillStyle='Brand/Red', stroke={'$var': 'Color/line'}))
        self.assertEqual(notes, ["style 'Brand/Red' is not in this document", "variable 'Color/line' is not in this document; drawn in magenta"])
        self.assertIn('rgb(255,0,255)', html)

    def test_scale_and_size(self):
        done = play({**row('a', gap=4, padding=2, w=100, h=20), 'x': 7}, {'op': 'rescale', 'target': 'row', 'scale': 2})
        self.assertEqual([done.names['row'].props[name] for name in ('width', 'itemSpacing', 'paddingLeft', 'x')], [200, 8, 4, 7])
        self.assertEqual(done.names['a'].props['width'], 20)
        words = {'text': 'Hello you', 'as': 't', 'props': {'fontSize': 16, 'lineHeight': {'unit': 'PIXELS', 'value': 24}, 'letterSpacing': {'unit': 'PIXELS', 'value': 1}}}
        grid = {'type': 'FRAME', 'as': 'g', 'w': 90, 'h': 90, 'props': {'layoutMode': 'GRID', 'gridRowCount': 1, 'gridColumnCount': 1, 'gridRowGap': 3, 'gridColumnGap': 5},
                'effects': {'y': 4, 'blur': 8, 'spread': 1}, 'children': [words]}
        done = play(grid, {'text': 'Plain', 'as': 'plain'}, {'op': 'text-range', 'target': 't', 'ranges': [{'match': 'you', 'props': {'fontSize': 20}}]},
                    {'op': 'clone', 'target': 'g', 'as': 'same'}, {'op': 'rescale', 'targets': ['g', 'plain'], 'scale': 2})
        shadow = lambda name: (lambda effect: (effect['offset']['y'], effect['radius'], effect['spread']))(done.names[name].props['effects'][0])
        runs = lambda layer: [(props['fontSize'], props['lineHeight']['value'], props['letterSpacing']['value']) for *_, props in done.expand(layer).segments()]
        self.assertEqual((shadow('g'), runs(done.names['t'])), ((8, 16, 2), [(32, 48, 2), (40, 48, 2)]))
        self.assertEqual([done.names['g'].props[name] for name in ('gridRowGap', 'gridColumnGap')], [6, 10])
        self.assertEqual((shadow('same'), runs(done.names['same'].children[0])), ((4, 8, 1), [(16, 24, 1), (20, 24, 1)]))
        self.assertEqual(done.names['plain'].props['fontSize'], 24)
        sized = play(row('a'), {'op': 'set', 'target': 'row', 'props': {'width': 300}})
        self.assertEqual(sized.names['row'].props['layoutSizingHorizontal'], 'FIXED')
        whole = play({**BOX, 'as': 'r', 'radius': [1, 2, 3, 4]}, {'op': 'set', 'target': 'r', 'radius': 9})
        self.assertEqual(whole.expand(whole.names['r']).corners(), [9, 9, 9, 9])

    def test_text_edits_keep_the_styles_around_them(self):
        def runs(*edits, ranges=({'match': 'Hello', 'props': {'fontSize': 20}},), text='Hello you'):
            done = play({'text': text, 'as': 't'}, {'op': 'text-range', 'target': 't', 'ranges': list(ranges)}, *({'op': 'text-edit', 'target': 't', 'edits': [edit]} for edit in edits))
            return [(part, props['fontSize']) for _, _, part, props in done.expand(done.names['t']).segments()]

        for edit, wanted in (({'insert': '!'}, [('Hello', 20), (' you!', 12)]), ({'insert': 's', 'at': 5}, [('Hellos', 20), (' you', 12)]),
                             ({'insert': 's', 'at': 5, 'style': 'AFTER'}, [('Hello', 20), ('s you', 12)]), ({'insert': 'Oh ', 'at': 0}, [('Oh Hello', 20), (' you', 12)]),
                             ({'delete': [3, 6]}, [('Hel', 20), ('you', 12)]), ({'replace': 'you', 'with': 'all of you'}, [('Hello', 20), (' all of you', 12)]),
                             ({'replace': 'Hello', 'with': 'Hi'}, [('Hi', 20), (' you', 12)])):
            with self.subTest(edit):
                self.assertEqual(runs(edit), wanted)
        self.assertEqual(runs({'replace': 'a', 'with': 'bb', 'occurrence': 'all'}, ranges=[{'match': 'a', 'occurrence': 2, 'props': {'fontSize': 20}}], text='a a a'),
                         [('bb ', 12), ('bb', 20), (' bb', 12)])
        self.assertEqual(runs({'replace': 'a', 'with': '', 'occurrence': 3}, ranges=[{'match': 'a', 'occurrence': 'all', 'props': {'fontSize': 20}}], text='a a a'),
                         [('a', 20), (' ', 12), ('a', 20), (' ', 12)])

    def test_styles_reach_the_text_they_name(self):
        size = [{'op': 'collection-create', 'name': 'Size', 'modes': ['One']}, {'op': 'variable-create', 'collection': 'Size', 'name': 'big', 'type': 'FLOAT', 'values': 30, 'as': 'big'}]
        styles = [{'op': 'style-create', 'kind': 'TEXT', 'name': 'Title', 'as': 'title', 'props': {'fontSize': {'$var': 'big'}, 'textCase': 'UPPER'}},
                  {'op': 'style-create', 'kind': 'PAINT', 'name': 'Red', 'as': 'red', 'props': {'paints': ['#ff0000']}},
                  {'op': 'style-create', 'kind': 'EFFECT', 'name': 'Soft', 'as': 'soft', 'props': {'effects': {'y': 2, 'blur': 4}}}]
        done = play(*size, *styles, {'text': 'Hi', 'as': 't', 'textStyle': 'title', 'fillStyle': 'red', 'effectStyle': 'soft'})
        view = done.expand(done.names['t'])
        self.assertEqual((view.get('fontSize'), view.get('textCase'), color(view.paints('fills')[0]), view.effects()[0]['radius']), (30, 'UPPER', (255, 0, 0), 4))
        done = play(*size, *styles, {'text': 'Hi you', 'as': 't'}, {'op': 'text-range', 'target': 't', 'ranges': [{'match': 'Hi', 'props': {'textStyle': 'title', 'fills': ['#0000ff']}}]},
                    {'op': 'style-set', 'style': 'title', 'props': {'name': 'Heading', 'bind': {'fontSize': None}, 'textCase': 'LOWER'}}, {'op': 'style-delete', 'style': 'soft'})
        first = done.expand(done.names['t']).segments()[0][3]
        self.assertEqual((first['textCase'], color(first['fills'][0]), first['textStyle'].name), ('LOWER', (0, 0, 255), 'Heading'))
        self.assertEqual([style.name for style in done.styles], ['Heading', 'Red'])

    def test_a_part_of_a_text_reads_variables_and_styles_like_the_whole(self):
        ops = [{'op': 'collection-create', 'name': 'Size', 'modes': ['One', 'Two']},
               {'op': 'variable-create', 'collection': 'Size', 'name': 'big', 'type': 'FLOAT', 'values': {'One': 30, 'Two': 40}, 'as': 'big'},
               {'op': 'style-create', 'kind': 'TEXT', 'name': 'Title', 'props': {'fontSize': {'$var': 'big'}}},
               {'op': 'style-create', 'kind': 'PAINT', 'name': 'Red', 'props': {'paints': ['#ff0000']}}]
        for props, size, ink in (({'textStyle': 'Title'}, 40, (17, 17, 17)), ({'bind': {'fontSize': {'$var': 'big'}}}, 40, (17, 17, 17)), ({'fillStyle': 'Red'}, 14, (255, 0, 0))):
            with self.subTest(props):
                done = play(*ops, {'text': 'Hello you', 'as': 't', 'fill': INK, 'props': {'fontSize': 14, 'modes': {'Size': 'Two'}}},
                            {'op': 'text-range', 'target': 't', 'ranges': [{'match': 'you', 'props': props}]})
                _, (_, _, part, found) = done.expand(done.names['t']).segments()
                self.assertEqual((part, found['fontSize'], color(found['fills'][0]), done.notes), ('you', size, ink, []))
                self.assertEqual(found['fillStyle'] is not None, 'fillStyle' in props)
        done = play({'text': 'Hi', 'as': 't'}, {'op': 'text-range', 'target': 't', 'ranges': [{'match': 'Hi', 'props': {'bind': {'fontSize': {'$var': 'Size/gone'}}}}]})
        self.assertEqual(done.expand(done.names['t']).segments()[0][3]['fontSize'], 12)
        self.assertEqual(done.notes, ["variable 'Size/gone' is not in this document"])

    def test_a_paint_or_effect_of_its_own_replaces_the_style(self):
        styles = [{'op': 'style-create', 'kind': 'PAINT', 'name': 'Red', 'props': {'paints': ['#ff0000']}},
                  {'op': 'style-create', 'kind': 'EFFECT', 'name': 'Soft', 'props': {'effects': {'y': 2, 'blur': 4}}}]
        styled, own = {'fillStyle': 'Red', 'strokeStyle': 'Red', 'effectStyle': 'Soft'}, {'fill': '#0000ff', 'stroke': '#0000ff', 'effects': {'y': 2, 'blur': 9}}
        button = {'type': 'COMPONENT', 'as': 'c', 'children': [{**BOX, 'name': 'Dot', **styled}], **styled}
        for name, ops in (('set', [{**BOX, 'as': 'x', **styled}, {'op': 'set', 'target': 'x', **own}]),
                          ('clone', [{**BOX, 'as': 'a', **styled}, {'op': 'clone', 'target': 'a', 'as': 'x', 'props': own}]),
                          ('instance', [button, {'type': 'INSTANCE', 'component': 'c', 'as': 'x', **own}]),
                          ('inside', [button, {'type': 'INSTANCE', 'component': 'c', 'as': 'i'}, {'op': 'set', 'target': 'i/Dot', **own}]),
                          ('detached', [button, {'type': 'INSTANCE', 'component': 'c', 'as': 'i', **own}, {'op': 'instance-detach', 'target': 'i', 'as': 'x'}])):
            with self.subTest(name):
                done = play(*styles, *ops)
                view = done.expand(done.names['x']) if 'x' in done.names else done.expand(done.names['i']).children[0]
                self.assertEqual((color(view.paints('fills')[0]), color(view.paints('strokes')[0]), view.effects()[0]['radius'], [kind for kind in view.style if kind != 'textStyle']),
                                 ((0, 0, 255), (0, 0, 255), 9, []))
        back = play(*styles, {**BOX, 'as': 'x', **styled}, {'op': 'set', 'target': 'x', **own}, {'op': 'set', 'target': 'x', **styled})
        self.assertEqual(color(back.expand(back.names['x']).paints('fills')[0]), (255, 0, 0))

    def test_modes_and_variables(self):
        base = [{'op': 'collection-create', 'name': 'Color', 'modes': ['Light', 'Dark'], 'as': 'c'},
                {'op': 'variable-create', 'collection': 'c', 'name': 'ink', 'type': 'COLOR', 'values': {'Light': '#000', 'Dark': '#fff'}, 'as': 'ink'},
                {'op': 'variable-create', 'collection': 'c', 'name': 'text', 'type': 'COLOR', 'values': {'$var': 'ink'}, 'as': 'text'}]
        frame = {'type': 'FRAME', 'as': 'f', 'fill': {'$var': 'text'}}
        ink = lambda *ops, **props: (lambda done: color(done.expand(done.names['f']).paints('fills')[0]))(play(*base, *ops, {**frame, **props}))
        self.assertEqual((ink(), ink(modes={'c': 'Dark'})), ((0, 0, 0), (255, 255, 255)), 'an alias follows the mode')
        self.assertEqual(ink({'op': 'mode-rename', 'collection': 'c', 'mode': 'Dark', 'name': 'Night'}, modes={'c': 'Night'}), (255, 255, 255))
        self.assertEqual(ink({'op': 'mode-add', 'collection': 'c', 'name': 'Red'}, {'op': 'variable-set', 'variable': 'ink', 'values': {'Red': '#ff0000'}}, {'op': 'variable-set', 'variable': 'text', 'values': {'Red': {'$var': 'ink'}}}, modes={'c': 'Red'}), (255, 0, 0))
        done = play(*base, {'op': 'mode-add', 'collection': 'c', 'name': 'Dark', 'ifExists': 'reuse'}, {'op': 'variable-set', 'variable': 'ink', 'name': 'line'})
        self.assertEqual((done.collections[0].modes, [row.name for row in done.variables]), (['Light', 'Dark'], ['line', 'text']))
        done = play(*base[:2], {'op': 'variable-delete', 'variable': 'Color/other'}, {'op': 'mode-remove', 'collection': 'Shape', 'mode': 'One'})
        self.assertEqual(done.notes, ["variable-delete needs 'Color/other' from the open file; skipped", "mode-remove needs 'Shape' from the open file; skipped"])
        clear = play(*base, {**frame, 'props': {'fill': {'$var': 'text'}, 'opacity': .4, 'bind': {'width': {'$var': 'Size/w'}}}})
        self.assertIn("create needs 'Size/w' from the open file; skipped", clear.notes)
        composed = play(*base, {'op': 'variable-create', 'collection': 'c', 'name': 'veil', 'type': 'COLOR', 'values': '#00000080', 'as': 'veil'}, {**frame, 'fill': {'$var': 'veil'}})
        self.assertAlmostEqual(composed.expand(composed.names['f']).paints('fills')[0]['opacity'], .5, 2)

    def test_an_alias_to_a_variable_of_the_open_file_is_named(self):
        def sem(kind, target):
            return [{'op': 'collection-create', 'name': 'Sem', 'modes': ['L'], 'as': 's'}, {'op': 'variable-create', 'collection': 's', 'name': 'v', 'type': kind, 'values': {'L': {'$var': target}}, 'as': 'v'}]

        html, notes = draw(*sem('COLOR', 'Primitives/blue'), {'type': 'FRAME', 'size': [9, 9], 'fill': {'$var': 'v'}})
        self.assertIn('rgb(255,0,255)', html)
        self.assertEqual(notes, ["variable 'Primitives/blue' is not in this document; drawn in magenta"])
        style = {'op': 'style-create', 'kind': 'TEXT', 'name': 'Body', 'as': 'body', 'props': {'fontSize': {'$var': 'v'}}}
        card = {'type': 'FRAME', 'layout': 'row', 'w': 90, 'h': 40, 'padding': {'$var': 'v'}, 'children': [{'text': 'x', 'textStyle': 'body'}, {
            'type': 'FRAME', 'w': 'fill', 'h': 'fill', 'children': [{**BOX, 'props': {'constraints': {'horizontal': 'MAX', 'vertical': 'MIN'}}}]}]}
        html, notes = draw(*sem('FLOAT', 'Primitives/4'), style, card)
        self.assertIn('font-size:12px', html)
        self.assertIn("variable 'Primitives/4' is not in this document", notes)

    def test_a_colour_with_an_opacity_of_its_own(self):
        def veil(value):
            made = [{'op': 'variable-create', 'collection': 's', 'name': name, 'type': kind, 'values': {'L': given}, 'as': name}
                    for name, kind, given in (('ink', 'COLOR', '#0000FF'), ('half', 'FLOAT', 50), ('veil', 'COLOR', value))]
            return draw({'op': 'collection-create', 'name': 'Sem', 'modes': ['L'], 'as': 's'}, *made, {'type': 'FRAME', 'size': [9, 9], 'fill': {'$var': 'veil'}})
        for value, drawn, notes in (({'color': '#000000', 'opacity': {'$var': 'half'}}, 'rgba(0,0,0,0.5)', []), ({'color': {'$var': 'ink'}, 'opacity': 25}, 'rgba(0,0,255,0.25)', []),
                                    ({'color': '#000000', 'opacity': {'$var': 'Far/o'}}, 'rgb(0,0,0)', ["variable 'Far/o' is not in this document; drawn opaque"]),
                                    ({'color': {'$var': 'Far/ink'}, 'opacity': 100}, 'rgb(255,0,255)', ["variable 'Far/ink' is not in this document; drawn in magenta"])):
            with self.subTest(value=value):
                html, said = veil(value)
                self.assertIn(drawn, html)
                self.assertEqual(said, notes)

    def test_a_renamed_variable_keeps_the_kind_of_its_values(self):
        html, _ = draw({'op': 'collection-create', 'name': 'Sem', 'modes': ['L']}, {'op': 'variable-create', 'collection': 'Sem', 'name': 'a', 'type': 'COLOR', 'values': '#00FF00'},
                       {'op': 'variable-create', 'collection': 'Sem', 'name': 't', 'type': 'STRING', 'values': 'one'}, {'op': 'variable-set', 'variable': 'Sem/a', 'name': 'b'},
                       {'op': 'variable-set', 'variable': 'Sem/t', 'name': 'u'}, {'op': 'variable-set', 'variable': 'Sem/b', 'values': '#FF0000'},
                       {'op': 'variable-set', 'variable': 'Sem/u', 'values': '#FF0000'},
                       {'type': 'FRAME', 'size': [9, 9], 'fill': {'$var': 'Sem/b'}, 'children': [{'text': 'x', 'bind': {'characters': {'$var': 'Sem/u'}}}]})
        self.assertIn('rgb(255,0,0)', html)
        self.assertIn('#FF0000', html)
        self.assertNotIn('$text', html)

    def test_a_mode_of_the_open_file_is_named(self):
        theme = {'op': 'collection-create', 'name': 'Theme', 'modes': ['Light'], 'ifExists': 'reuse', 'as': 't'}
        done = play(theme, {'op': 'mode-rename', 'collection': 't', 'mode': 'Dim', 'name': 'Dark'}, {'op': 'mode-remove', 'collection': 't', 'mode': 'Old'})
        self.assertEqual(done.notes, ["mode-rename needs 'Dim' from the open file; skipped", "mode-remove needs 'Old' from the open file; skipped"])

    def test_a_text_style_of_the_open_file_is_named(self):
        html, notes = draw({'text': 'Hi you', 'as': 't'}, {'op': 'text-range', 'target': 't', 'ranges': [{'match': 'Hi', 'props': {'textStyle': {'$style': 'Body'}, 'fontSize': 20}}]})
        self.assertIn('font-size:20px', html)
        self.assertEqual(notes, ["style 'Body' is not in this document"])

    def test_a_binding_can_be_removed(self):
        size = [{'op': 'collection-create', 'name': 'Size', 'modes': ['One'], 'as': 's'}, {'op': 'variable-create', 'collection': 's', 'name': 'w', 'type': 'FLOAT', 'values': 40, 'as': 'w'}]
        done = play(*size, {'type': 'RECTANGLE', 'as': 'r', 'h': 4, 'w': {'$var': 'w'}})
        self.assertEqual(done.expand(done.names['r']).get('width'), 40)
        done = play(*size, {'type': 'RECTANGLE', 'as': 'r', 'h': 4, 'w': {'$var': 'w'}}, {'op': 'set', 'target': 'r', 'props': {'bind': {'width': None}}})
        self.assertIsNone(done.expand(done.names['r']).get('width'))


class ComponentPlayTest(unittest.TestCase):
    LABEL = {'text': 'Go', 'as': 'label', 'name': 'Label'}
    BUTTON = [{'type': 'COMPONENT', 'as': 'button', 'name': 'Button', 'layout': 'row', 'padding': 4, 'fill': '#0000ff', 'children': [LABEL, {**BOX, 'as': 'dot', 'name': 'Dot'}]},
              {'op': 'prop-add', 'target': 'button', 'name': 'Text', 'type': 'TEXT', 'default': 'Go', 'as': 'text', 'apply': [{'target': 'label', 'field': 'characters'}]},
              {'op': 'prop-add', 'target': 'button', 'name': 'Dot', 'type': 'BOOLEAN', 'apply': [{'target': 'dot', 'field': 'visible'}]},
              {'type': 'INSTANCE', 'component': 'button', 'as': 'use'}]

    def words(self, *ops, name='use'):
        done = play(*self.BUTTON, *ops)
        view = done.expand(done.names[name])
        return [child.get('characters') if child.type == 'TEXT' else child.name for child in view.children if child.shown()]

    def test_property_values_reach_the_layers(self):
        values = {'op': 'instance-props', 'target': 'use', 'values': {'text': 'Save', 'Dot': False}}
        self.assertEqual((self.words(), self.words(values), self.words(values, {'op': 'instance-reset', 'target': 'use'})), (['Go', 'Dot'], ['Save'], ['Go', 'Dot']))
        self.assertEqual(self.words({'op': 'prop-edit', 'target': 'button', 'name': 'Text', 'value': {'name': 'Words', 'defaultValue': 'Buy'}}), ['Buy', 'Dot'])
        numbered = {'op': 'prop-edit', 'target': 'button', 'name': 'Text', 'value': {'name': 'Item #1'}}
        self.assertEqual(self.words(numbered, {'op': 'instance-props', 'target': 'use', 'values': {'Item #1': 'Save'}}), ['Save', 'Dot'])
        self.assertEqual(self.words(values, {'op': 'prop-delete', 'target': 'button', 'name': 'Dot'}), ['Save', 'Dot'])

    def test_a_detached_instance_keeps_what_it_showed(self):
        detach = {'op': 'instance-detach', 'target': 'use', 'as': 'free'}
        values = {'op': 'instance-props', 'target': 'use', 'values': {'Text': 'Save'}}
        done = play(*self.BUTTON, values, detach)
        free = done.names['free']
        self.assertEqual((free.type, free.props['layoutMode'], free.children[0].props['characters']), ('FRAME', 'HORIZONTAL', 'Save'))
        inside = {'op': 'set', 'target': 'use/Dot', 'opacity': .5}
        self.assertEqual(play(*self.BUTTON, inside, detach).notes, ['Changes inside an instance are not drawn after it is detached'])

    def test_a_scaled_instance_is_drawn_like_the_same_layers_in_a_frame(self):
        corner = {**BOX, 'name': 'Corner', 'x': 80, 'y': 5, 'constraints': {'horizontal': 'MAX', 'vertical': 'MIN'}}
        part = {'name': 'Part', 'layout': 'row', 'padding': 4, 'radius': 2, 'children': [{'text': 'Go', 'name': 'Label'}]}
        inner = {'type': 'COMPONENT', 'as': 'part', **part}
        whole = lambda child: {'name': 'Card', 'size': [100, 40], 'children': [corner, child]}
        nested = {'type': 'INSTANCE', 'name': 'Part', 'component': 'part', 'x': 6, 'as': 'nested'}
        make = [inner, {'type': 'COMPONENT', 'as': 'card', **whole(nested)}, {'type': 'INSTANCE', 'component': 'card', 'as': 'use', 'x': 9}, {'type': 'FRAME', 'as': 'plain', 'x': 9, **whole({'type': 'FRAME', 'x': 6, **part})}]
        paint = lambda name, *ops: re.sub('background:[^;]*;', '', draw(*make, *ops, node=name)[0])
        twice = [{'op': 'rescale', 'targets': ['use', 'plain'], 'scale': 1.5}, {'op': 'rescale', 'targets': ['use', 'plain'], 'scale': 2}]
        self.assertIn('font-size:36px', paint('plain', *twice))
        self.assertIn('right:30px', paint('use', *twice))
        self.assertEqual(paint('use', *twice).replace('right:30px', 'left:240px'), paint('plain', *twice).replace('right:30px', 'left:240px'))
        detached = paint('free', *twice, {'op': 'instance-detach', 'target': 'use', 'as': 'free'})
        self.assertEqual((detached.count('font-size:36px'), detached.startswith('<div data-i="0" style="width:300px')), (1, True))
        self.assertIn('padding:24px 24px 24px 24px', paint('use', {'op': 'rescale', 'target': 'nested', 'scale': 2}, *twice))
        before, after = {'op': 'set', 'target': 'use/Label', 'props': {'fontSize': 20}}, {'op': 'set', 'target': 'use/Part', 'props': {'paddingLeft': 7}}
        changed = paint('use', before, *twice, after)
        self.assertIn('font-size:60px', changed)
        self.assertIn('padding:12px 12px 12px 7px', changed)
        style = {'op': 'style-create', 'kind': 'TEXT', 'name': 'Body', 'props': {'fontSize': 17}}
        self.assertIn('font-size:17px', paint('use', style, *twice, {'op': 'set', 'target': 'use/Label', 'props': {'textStyle': 'Body'}}))
        copied = paint('copy', *twice, {'op': 'clone', 'target': 'use', 'as': 'copy', 'props': {'name': 'copy'}})
        self.assertIn('font-size:36px', copied)

    def test_one_radius_or_weight_replaces_those_of_the_single_corners_and_sides(self):
        size = [{'op': 'collection-create', 'name': 'Size'}, {'op': 'variable-create', 'collection': 'Size', 'name': 'five', 'type': 'FLOAT', 'values': 5, 'as': 'five'}]
        five = {'$var': 'five'}
        edges = {'topLeftRadius': 20, 'topRightRadius': five, 'strokeTopWeight': 3, 'strokeLeftWeight': five}
        card = {'type': 'COMPONENT', 'as': 'c', 'size': [100, 50], 'fill': INK, 'props': edges, 'children': [{**BOX, 'name': 'Dot', 'props': edges}]}

        make = [*size, card, {'type': 'INSTANCE', 'component': 'c', 'as': 'i'}, {**BOX, 'as': 'x', 'props': edges}]
        detach = {'op': 'instance-detach', 'target': 'i', 'as': 'free'}

        for props, wanted in (({'opacity': 1}, ([20, 5, 0, 0], [3, 1, 1, 5])), ({'cornerRadius': 0, 'strokeWeight': 2}, ([0] * 4, [2] * 4)), ({'cornerRadius': five, 'strokeWeight': five}, ([5] * 4, [5] * 4)),
                              ({'cornerRadius': 1, 'topLeftRadius': 7, 'strokeWeight': 2, 'strokeTopWeight': five}, ([7, 1, 1, 1], [5, 2, 2, 2]))):
            change = lambda target: {'op': 'set', 'target': target, 'props': props}
            for way, ops, pick in (('layer', [change('x')], lambda expand: expand('x')), ('instance', [change('i')], lambda expand: expand('i')),
                                   ('detached', [change('i'), detach], lambda expand: expand('free')), ('inside', [change('i/Dot')], lambda expand: expand('i').children[0])):
                with self.subTest(way, props=props):
                    done = play(*make, *ops)
                    view = pick(lambda name: done.expand(done.names[name]))
                    self.assertEqual((view.corners(), view.stroke_sides()), wanted)

    def test_variants_and_swaps(self):
        pair = [{'type': 'COMPONENT', 'as': name, 'name': f'State={name}', 'children': [{'text': name}]} for name in ('On', 'Off')]
        family = [*pair, {'op': 'variants', 'targets': ['On', 'Off'], 'as': 'set', 'props': {'name': 'Switch'}, 'grid': {'columns': 1}}, {'type': 'INSTANCE', 'component': 'set', 'as': 'i'}]

        def shown(*ops, **props):
            done = play(*family, *ops)
            view = done.expand(done.names['i'])
            return view.name, view.children[0].get('characters')

        self.assertEqual(shown(), ('Switch', 'On'))
        self.assertEqual(shown({'op': 'instance-swap', 'target': 'i', 'component': 'Off'}), ('Switch', 'Off'))
        self.assertEqual(shown({'op': 'prop-add', 'target': 'set', 'name': 'Size', 'type': 'TEXT', 'default': 'x'}, {'op': 'instance-props', 'target': 'i', 'values': {'State': 'Off'}}), ('Switch', 'Off'))
        html, _ = draw(*family, node='set')
        self.assertIn('grid-template-columns:repeat(1,max-content);gap:24px 24px;padding:24px', html)

    def test_an_instance_of_a_component_of_the_open_file_is_an_empty_box(self):
        bar = {'type': 'FRAME', 'name': 'Bar', 'layout': 'row', 'children': [{'type': 'INSTANCE', 'as': 'i', 'component': '12:34', 'w': 40}, {'text': 'Next'}]}
        note = "component '12:34' is not in this document; drawn as an empty box"
        html, notes = draw(bar, {'op': 'instance-props', 'target': 'i', 'values': {'Label': 'Go'}}, {'op': 'set', 'target': 'i/Icon', 'opacity': .5}, {'op': 'set', 'target': 'i', 'h': 20})
        self.assertEqual(notes, [note])
        self.assertRegex(html, 'width:40px;flex:none;height:20px')
        self.assertIn('Next', html)
        self.assertEqual(draw(bar, {'op': 'instance-detach', 'target': 'i', 'as': 'free'})[1], [note])
        done = play(*self.BUTTON, bar, {'op': 'instance-swap', 'target': 'i', 'component': 'button'})
        self.assertEqual(len(done.expand(done.names['i']).children), 2)

    def test_a_swap_to_a_component_of_the_open_file_keeps_the_current_one(self):
        def shown(default, *ops):
            done = play(*self.BUTTON, {'type': 'COMPONENT', 'as': 'card', 'name': 'Card', 'children': [{'type': 'INSTANCE', 'as': 'icon', 'name': 'Icon', 'component': 'button'}]},
                        {'op': 'prop-add', 'target': 'card', 'name': 'Icon', 'type': 'INSTANCE_SWAP', 'default': default, 'apply': [{'target': 'icon', 'field': 'mainComponent'}]},
                        {'type': 'INSTANCE', 'component': 'card', 'as': 'c'}, *ops)
            return len(done.expand(done.names['c']).children[0].children), done.notes

        note = ["component '12:34' is not in this document; the one it replaces is drawn"]
        self.assertEqual(shown('12:34'), (2, note))
        self.assertEqual(shown('button', {'op': 'instance-props', 'target': 'c', 'values': {'Icon': '12:34'}}), (2, note))

    def test_a_frame_becomes_a_component_and_takes_a_slot(self):
        done = play(row('a'), {'op': 'component-from', 'target': 'row', 'as': 'card', 'props': {'name': 'Card'}}, {'op': 'slot-create', 'target': 'card', 'as': 'body', 'props': {'name': 'Body'}},
                    {'type': 'INSTANCE', 'component': 'card', 'as': 'use', 'w': 80})
        view = done.expand(done.names['use'])
        self.assertEqual((view.name, [child.name for child in view.children], view.get('layoutSizingHorizontal')), ('Card', ['a', 'Body'], 'FIXED'))


class DrawTest(unittest.TestCase):
    def says(self, words, *ops, notes=(), absent=(), **options):
        html, found = draw(*ops, **options)
        for word in [words] if isinstance(words, str) else words:
            self.assertIn(word, html)
        for word in absent:
            self.assertNotIn(word, html)
        self.assertEqual([note for note in notes if not any(note in row for row in found)], [], found)
        self.assertEqual(len(found), len(notes), found)
        return html

    def test_fills(self):
        photo = base64.b64encode(b'GIF89a\1\0\1\0').decode()
        fill = lambda *paints: {'type': 'FRAME', 'size': [20, 20], 'fills': list(paints)}
        assets = {'photo': {'kind': 'image', 'base64': photo}}
        self.says(f'background:url(data:image/gif;base64,{photo}) center/contain no-repeat', fill({'image': 'photo', 'fit': 'fit'}), assets=assets)
        self.says(['class="f"', 'center/auto repeat;opacity:0.5'], fill({'image': 'photo', 'fit': 'tile', 'scalingFactor': 1, 'opacity': .5}), assets=assets)
        self.says('linear-gradient(#c9ccd1,#c9ccd1)', fill({'type': 'IMAGE', 'scaleMode': 'FILL', 'imageHash': None}), notes=['An image fill without a file'])
        self.says('mix-blend-mode:color-burn', fill({'color': INK, 'type': 'SOLID', 'blendMode': 'LINEAR_BURN'}))
        self.says('mix-blend-mode:multiply', fill({'color': INK, 'type': 'SOLID', 'blendMode': 'MULTIPLY'}))
        self.says('<div', fill({'type': 'SOLID', 'color': INK, 'visible': False}), absent=['background'])
        html = self.says('100% 100%', fill({'angular': [INK, PAPER]}), notes=['gradient angular is drawn as a radial gradient'])
        self.assertIn(b'<radialGradient', base64.b64decode(re.search(r'svg\+xml;base64,([^&"]+)', html)[1]))
        pattern = {'type': 'PATTERN', 'sourceNodeId': 'dot', 'tileType': 'RECTANGULAR', 'scalingFactor': 1, 'spacing': {'x': 0, 'y': 0}, 'horizontalAlignment': 'START'}
        self.says('<div', {**BOX, 'as': 'dot'}, fill(pattern), node='Frame', notes=['pattern fills are not shown'])

    def test_strokes_and_effects(self):
        frame = {'type': 'FRAME', 'size': [20, 20], 'fill': PAPER}
        self.says(['inset:-1px -1px -1px -1px', 'border-style:dashed', 'border-width:2px 2px 2px 2px', 'border-radius:5px'], {**frame, 'radius': 4, 'stroke': {'color': INK, 'width': 2, 'align': 'center', 'dash': [2, 2]}})
        self.says(['border-color:#888', 'overflow-clip-margin:3px'], {**frame, 'stroke': {'color': {'linear': [INK, PAPER]}, 'width': 3, 'align': 'outside'}}, notes=['Gradient strokes on boxes'])
        self.says('<div', {**frame, 'stroke': {'color': INK, 'width': 0}}, absent=['class="s"'])
        self.says(['box-shadow:0px 2px 4px 1px rgba(0,0,0,0.251),inset 1px 0px 0px 0px rgb(17,17,17)', 'filter:blur(4px)', 'backdrop-filter:blur(3px)'],
                  {**frame, 'effects': [{'y': 2, 'blur': 4, 'spread': 1}, {'x': 1, 'color': INK, 'inner': True}, {'type': 'LAYER_BLUR', 'radius': 8}, {'type': 'BACKGROUND_BLUR', 'radius': 6}]})
        self.says('filter:drop-shadow(0px 2px 2px', {**frame, 'fills': [], 'shadow': {'y': 2, 'blur': 4}})
        self.says('<div', {**frame, 'effects': [{'type': 'LAYER_BLUR', 'radius': 8, 'visible': False}]}, absent=['blur('])
        self.says('<div', {**frame, 'effects': [{'type': 'NOISE', 'noiseType': 'MONOTONE', 'noiseSize': 1, 'density': .5, 'color': INK}]}, notes=['noise effects are not shown'])

    def test_box_properties(self):
        frame = {'type': 'FRAME', 'size': [20, 20]}
        self.says(['opacity:0.5', 'mix-blend-mode:multiply', 'transform:rotate(-45deg);transform-origin:0 0'], {**frame, 'opacity': .5, 'blendMode': 'MULTIPLY', 'rotation': 45})
        self.says('display:none', {**frame, 'children': [{**BOX, 'isMask': True}]}, notes=['Masks are not applied'])
        self.says('border-radius:50%', {'type': 'ELLIPSE', 'size': [8, 8], 'fill': INK, 'stroke': INK})
        self.says('width:20px', {**frame, 'children': [{**BOX, 'visible': False}]}, absent=['data-i="1"'])
        self.says(['min-width:10px', 'max-height:90px'], {**frame, 'layout': 'row', 'minWidth': 10, 'maxHeight': 90})
        self.says('data-i="1"', {**frame, 'clipsContent': False, 'children': [BOX]}, absent=['overflow:clip'])
        grouped = [{**frame, 'as': 'f', 'children': [{**BOX, 'as': 'a'}, {**BOX, 'as': 'b'}]}, {'op': 'group', 'targets': ['a', 'b'], 'as': 'g'}]
        self.assertRegex(draw(*grouped)[0], r'data-i="1" style="[^"]*left:0;top:0"')

    def test_a_group_in_a_stack_takes_the_space_of_its_layers(self):
        def drawn(bars, *before, op=None):
            ops = [*({'type': 'RECTANGLE', 'as': f'b{at}', 'fill': INK, **bar} for at, bar in enumerate(bars)), {'type': 'FRAME', 'as': 'row', 'layout': 'row', 'gap': 4, 'children': [BOX]}, *before,
                   {'op': 'boolean', 'operation': 'UNION', 'targets': [f'b{at}' for at in range(len(bars))], 'as': 'plus', **(op or {'parent': 'row', 'index': 0})}]
            html, notes = draw(*ops, node='row')
            return re.search(r'data-i="1" style="([^"]*)"><div style="([^"]*)"', html), [note for note in notes if 'group' in note]

        plus = [{'x': 30, 'y': 20, 'size': [4, 24]}, {'x': 20, 'y': 30, 'size': [24, 4]}]
        found, notes = drawn(plus)
        self.assertEqual((found[1], found[2], notes), ('width:24px;flex:none;height:24px', 'position:absolute;left:-20px;top:-20px', []))
        found, _ = drawn([{'x': 10, 'y': 10, 'size': [20, 4], 'rotation': 90}, {'x': 10, 'y': 0, 'size': [2, 2], 'visible': False}])
        self.assertEqual((found[1], found[2]), ('width:4px;flex:none;height:20px', 'position:absolute;left:-10px;top:10px'))
        inner = {'op': 'group', 'targets': ['b0'], 'as': 'b9'}
        found, _ = drawn(plus, inner, op={'parent': 'row', 'index': 0, 'targets': ['b9', 'b1']})
        self.assertEqual(found[1], 'width:24px;flex:none;height:24px')
        unknown = [{**plus[0]}, {'type': 'TEXT', 'text': 'Hi'}]
        self.assertEqual(drawn(unknown), (None, ["The size of the group 'Group' is not known, so it takes no space in the preview"]))
        self.assertEqual(draw(row('a', 'b', 'c'), {'op': 'group', 'targets': ['a', 'b'], 'as': 'g'})[1], ["Layers of the group 'Group' have no position, so they are drawn on top of each other"])

    def test_children_of_a_stack(self):
        stack = lambda child, **props: {'type': 'FRAME', 'layout': 'row', 'size': [100, 20], 'padding': 2, **props, 'children': [BOX, {'type': 'RECTANGLE', 'fill': INK, **child}]}
        second = lambda *args, **props: re.search(r'data-i="2" style="([^"]*)"', draw(stack(*args, **props))[0])[1]
        self.assertIn('flex:1 1 0px;min-width:0', second({'w': 'fill', 'h': 4}))
        self.assertNotIn('min-width:0', second({'w': 'fill', 'h': 4, 'minWidth': 9}))
        self.assertIn('align-self:stretch', second({'w': 4, 'h': 'fill'}))
        self.assertIn('width:100%', second({'w': 'fill', 'h': 4, 'maxWidth': 50}, layout='column'))
        self.assertIn('flex:1 1 0px', second({'w': 4, 'h': 4, 'layoutGrow': 1}))
        self.assertIn('align-self:stretch', second({'w': 4, 'h': 4, 'layoutAlign': 'STRETCH'}))
        self.assertIn('margin-left:-4px', second({'w': 4, 'h': 4}, gap=-4))
        self.assertIn('z-index:99', second({'w': 4, 'h': 4}, itemReverseZIndex=True))
        self.assertIn('position:absolute;left:3px;top:0px', second({'w': 4, 'h': 4, 'x': 3, 'layoutPositioning': 'ABSOLUTE'}))
        self.assertIn('width:max-content', draw({'type': 'FRAME', 'layout': 'row', 'children': [{'type': 'FRAME', 'layout': 'row', 'w': 'fill', 'h': 4, 'name': 'In'}]}, node='In')[0], 'a layer that fills hugs when it is drawn alone')
        self.says('flex-wrap:wrap;align-content:space-between', stack({'w': 4, 'h': 4}, layoutWrap='WRAP', counterAxisAlignContent='SPACE_BETWEEN'))

    def test_children_of_a_grid(self):
        grid = {'type': 'FRAME', 'layout': 'grid', 'w': 90, 'h': 90, 'gap': [4, 8], 'gridColumnSizes': [{'type': 'FIXED', 'value': 20}, {'type': 'FLEX', 'value': 2}, {'type': 'HUG'}],
                'children': [{**BOX, 'gridCell': [0, 1], 'gridColumnSpan': 2, 'gridChildHorizontalAlign': 'MAX', 'gridChildVerticalAlign': 'CENTER'}, {'type': 'RECTANGLE', 'w': 'fill', 'h': 'fill'}]}
        self.says(['grid-template-columns:20px minmax(0,2fr) max-content', 'grid-template-rows:minmax(0,1fr)', 'gap:4px 8px', 'grid-row:1 / span 1;grid-column:2 / span 2;justify-self:end;align-self:center',
                   'justify-self:stretch;min-width:0;align-self:stretch;min-height:0;grid-row:span 1;grid-column:span 1'], grid)

    def test_constraints_follow_the_size_of_the_instance(self):
        pinned = lambda **rule: [{'type': 'COMPONENT', 'as': 'c', 'size': [100, 50], 'children': [{**BOX, 'x': 10, 'y': 5, 'constraints': {'horizontal': 'MIN', 'vertical': 'MIN', **rule}}]},
                                 {'type': 'INSTANCE', 'component': 'c', 'as': 'i', 'name': 'Use', 'w': 200, 'h': 50}]
        for rule, css in (({'horizontal': 'MAX'}, 'right:80px;top:5px'), ({'horizontal': 'STRETCH'}, 'left:10px;right:80px;top:5px'), ({'horizontal': 'CENTER'}, 'left:calc(50% + -40px)'),
                          ({'vertical': 'SCALE'}, 'top:10.0000%;bottom:70.0000%')):
            self.says(css, *pinned(**rule), node='Use')
        self.says('left:10px', {'type': 'FRAME', 'layout': 'row', 'w': 'hug', 'h': 40, 'children': [
            BOX, {**BOX, 'name': 'Badge', 'x': 10, 'layoutPositioning': 'ABSOLUTE', 'constraints': {'horizontal': 'MAX', 'vertical': 'MIN'}}]}, notes=["constraint MAX of 'Badge' is ignored"])

    def test_shapes(self):
        stroke = {'color': INK, 'width': 2, 'dash': [4, 2]}
        self.says(['M 0 0 L 30 0', 'stroke-width="2"', 'stroke-linecap="round"', 'stroke-dasharray="4 2"', 'height:0px'], {'type': 'LINE', 'w': 30, 'stroke': stroke, 'strokeCap': 'ROUND'})
        star = self.says(['stroke-linejoin="bevel"', 'fill="rgb(17,17,17)"'], {'type': 'STAR', 'size': [40, 40], 'pointCount': 4, 'innerRadius': .5, 'fill': INK, 'stroke': INK, 'strokeJoin': 'BEVEL'})
        self.assertEqual(re.search(r'd="M ([^"]*)"', star)[1].count('L'), 7)
        self.assertIn('M 20.000 0.000 L ', draw({'type': 'POLYGON', 'size': [40, 40], 'pointCount': 3})[0])
        arc = lambda **fields: {'type': 'ELLIPSE', 'size': [40, 40], 'fill': INK, 'arcData': {'startingAngle': 0, 'endingAngle': 3, 'innerRadius': 0, **fields}}
        self.says(' 0 0 1 0.200 22.822 L 20.0 20.0 Z', arc())
        self.says(['A 10.0 10.0 0 1 0', ' Z'], arc(endingAngle=7, innerRadius=.5))
        self.says(['fill="url(#g1)"', '<linearGradient id="g1"', 'gradientUnits="objectBoundingBox"'], {'type': 'POLYGON', 'size': [9, 9], 'fill': {'linear': [INK, PAPER]}})

    def test_vectors_know_their_own_size(self):
        path = lambda rule, data='M 0 0 L 12 0 L 12 .5 Z': {'type': 'VECTOR', 'fill': INK, 'stroke': INK, 'vectorPaths': [{'windingRule': rule, 'data': data}]}
        self.says(['viewBox="0 0 12 0.5"', 'width:12px;height:0.5px', 'fill-rule="evenodd"'], path('EVENODD'))
        self.says('fill="none"', path('NONE'), absent=['fill-rule'])
        network = {'vertices': [{'x': 0, 'y': 0}, {'x': 8, 'y': 4}], 'segments': [{'start': 0, 'end': 1, 'tangentStart': {'x': 2, 'y': 0}}]}
        self.says(['M 0 0 C 2 0 8 4 8 4', 'viewBox="0 0 8 4"'], {'type': 'VECTOR', 'vectorNetwork': network, 'stroke': INK})
        self.says('width:0px;height:0px', {'type': 'VECTOR'})
        icon = self.says('width:24px;height:12px', {'type': 'SVG', 'svg': SVG})
        self.assertIn(b'preserveAspectRatio="none"', base64.b64decode(re.search(r'base64,([^"]+)"', icon)[1]))
        bare = self.says('width:9px;height:100px', {'type': 'SVG', 'svg': '<svg width="9"/>'})
        self.says('width:24px;height:20px', {'type': 'SVG', 'svg': '<svg viewBox="0 0 24 20" stroke-width="1.5"/>'})
        self.says('width:48px;height:32px', {'type': 'SVG', 'svg': "<svg width='48' height='32px' viewBox='0 0 24 24'/>"})
        self.says('width:24px;height:20px', {'type': 'SVG', 'svg': '<svg width="100%" height="50 %" viewBox="0\n0 24 20"/>'})
        for box in ('', 'none', '0 0 100% 100%'):
            self.says('width:9px;height:7px', {'type': 'SVG', 'svg': f'<svg width="9" height="7" viewBox="{box}"/>'})
        self.assertIn(b'viewBox="0 0 9 100"', base64.b64decode(re.search(r'base64,([^"]+)"', bare)[1]))

    def test_a_layer_without_a_size_of_its_own_is_rescaled(self):
        icon, path = {'type': 'SVG', 'svg': SVG}, {'type': 'VECTOR', 'fill': INK, 'vectorPaths': [{'windingRule': 'NONZERO', 'data': 'M 0 0 L 24 0 L 24 12 Z'}]}
        twice = {'op': 'rescale', 'target': 't', 'scale': 2}
        for layer in (icon, path):
            self.says('width:48px;height:24px', {**layer, 'as': 't'}, twice)
            self.says('width:96px;height:48px', {**layer, 'as': 't'}, twice, twice)
            self.says('width:10px;height:24px', {**layer, 'as': 't'}, twice, {'op': 'set', 'target': 't', 'w': 10})
            self.says('width:48px;flex:none;height:24px', {'type': 'FRAME', 'as': 't', 'layout': 'row', 'children': [layer]}, twice)
            card = [{'type': 'COMPONENT', 'as': 'c', 'size': [100, 50], 'children': [{**layer, 'x': 10, 'constraints': {'horizontal': 'MAX', 'vertical': 'MIN'}}]},
                    {'type': 'INSTANCE', 'component': 'c', 'as': 't', 'name': 'Use'}, twice]
            self.says('right:132px;top:0px;width:48px;height:24px', *card, node='Use')
            self.says('width:48px;height:24px', *card, {'op': 'instance-detach', 'target': 't', 'as': 'free'}, node='free')
        self.says('viewBox="0 0 24 12"', {**path, 'as': 't'}, twice)
        self.says('width:24px;height:12px', {**path, 'as': 't'}, twice, {'op': 'set', 'target': 't', 'props': {'vectorPaths': path['vectorPaths']}})
        self.says('width:200px;height:200px', {'type': 'RECTANGLE', 'as': 't', 'fill': INK}, twice)

    def test_text(self):
        text = {'text': 'A < B', 'as': 't'}
        self.says(['A &lt; B', 'font-family:&quot;Inter&quot;', 'line-height:normal', 'text-align:left', 'white-space:pre'], text)
        self.says(['font-style:italic', 'font-weight:600', 'line-height:1.5', 'letter-spacing:-0.02em', 'text-transform:uppercase', 'text-decoration:underline', 'text-align:center', 'text-wrap-style:balance',
                   'text-box:trim-both cap alphabetic', 'white-space:pre-wrap'], {**text, 'font': 'Inter/Semi Bold Italic', 'lineHeight': '150%', 'letterSpacing': '-2%', 'textCase': 'UPPER', 'textDecoration': 'UNDERLINE',
                                                                                  'textAlignHorizontal': 'CENTER', 'textWrapStyle': 'BALANCE', 'leadingTrim': 'CAP_HEIGHT', 'w': 90})
        self.says(['line-height:20px', 'letter-spacing:1px', 'text-decoration:line-through', 'justify-content:center', 'height:40px'],
                  {**text, 'lineHeight': 20, 'letterSpacing': 1, 'textDecoration': 'STRIKETHROUGH', 'w': 90, 'h': 40, 'textAlignVertical': 'CENTER'})
        self.says('-webkit-line-clamp:2', {**text, 'w': 90, 'maxLines': 2})
        self.says('color:transparent', {**text, 'fills': []})
        self.says(['-webkit-background-clip:text', 'image/svg+xml'], {**text, 'fill': {'linear': [INK, PAPER]}})
        self.says('ui-monospace', {**text, 'font': 'JetBrains Mono'})
        self.says('Hiragino Mincho ProN', {**text, 'font': 'Shippori Mincho/Regular'})
        curve = [{'type': 'ELLIPSE', 'as': 'e', 'size': [9, 9]}, {'type': 'TEXT_PATH', 'as': 'p', 'name': 'Curve', 'text': 'Round', 'vector': 'e', 'segment': 0, 'offset': 0}]
        self.says('Round', *curve, node='Curve', notes=['drawn as a straight line'])

    def test_a_page_of_its_own_is_not_drawn(self):
        html, notes = draw({'type': 'PAGE', 'as': 'p', 'name': 'Second'}, {'type': 'FRAME', 'parent': 'p', 'as': 'f'}, {'type': 'FRAME', 'name': 'Here', 'size': [4, 4]})
        self.assertEqual((html.count('data-i'), notes), (1, []))

    def test_a_mode_with_a_slash_in_its_name_gets_a_file(self):
        document = {'ops': [{'op': 'collection-create', 'name': 'Theme', 'modes': ['Light / A', 'Dark / A']}, row('a')]}
        with tempfile.TemporaryDirectory() as folder:
            result, _ = design_preview.render(document, folder, mode='Dark / A', png=False)
            self.assertEqual([Path(result['html'])], list(Path(folder).resolve().iterdir()))
            self.assertEqual(Path(result['html']).name, 'preview.dark - a.html')

    def test_the_page_says_its_language_and_embeds_a_font(self):
        painter, figures, _ = design_preview.preview({'ops': [{'text': 'x', 'font': 'Noto Sans KR/Bold'}]})
        html = design_preview.page(painter, figures, 'A & B', [('My </style>', 'data:font/sfnt;base64,AA')])
        self.assertIn('<html lang="ko">', html)
        self.assertIn('A &amp; B (approximate preview)', html)
        self.assertIn('font-family:"My \\3c /style>"', html)


if __name__ == '__main__':
    unittest.main()
