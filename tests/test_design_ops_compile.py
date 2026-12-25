import base64
import contextlib
import io
import json
import os
from pathlib import Path
import random
import shutil
import struct
import subprocess
import sys
import tempfile
import unicodedata
import unittest
from unittest import mock
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))

import design_craft
import design_ops
import design_ops_compile as compiler
from design_ops_types import catalog, contract
import dynamic_plan
import figma_control

KEY = 'key:' + '0123456789' * 4


def png(width=2, height=2):
    def chunk(kind, data):
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))
    rows = b''.join(b'\0' + b'\xff\x00\x00' * width for _ in range(height))
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 8, 2, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(rows)) + chunk(b'IEND', b''))


def build(*ops, **document):
    return compiler.compile_document({'ops': list(ops), **document}).payload


def props(op, **document):
    return build(op, **document)['ops'][0]['props']


class CompileTest(unittest.TestCase):
    def errors(self, *ops, **document):
        with self.assertRaises(compiler.DesignOpsError) as caught:
            build(*ops, **document)
        return caught.exception.errors

    def refuses(self, path, words, *ops, **document):
        """One error, at this path, that says this."""
        rows = self.errors(*ops, **document)
        self.assertEqual([row['path'] for row in rows], [path], rows)
        for word in [words] if isinstance(words, str) else words:
            self.assertIn(word, rows[0]['message'])

    # Short notation ----------------------------------------------------------------------------------

    def test_nested_children_become_ordered_operations_with_parents(self):
        ops = build({'type': 'FRAME', 'as': 'card', 'layout': 'column', 'children': [
            {'text': 'Title'}, {'layout': 'row', 'children': [{'type': 'RECTANGLE', 'size': [8, 8]}]}]})['ops']
        self.assertEqual([op['type'] for op in ops], ['FRAME', 'TEXT', 'FRAME', 'RECTANGLE'])
        self.assertEqual([op.get('parent') for op in ops], [None, 'card', 'card', ops[2]['as']])
        self.assertTrue(all('children' not in op for op in ops))

    def test_short_layout_keys(self):
        value = props({'type': 'FRAME', 'layout': 'row', 'gap': 8, 'padding': [4, 12], 'radius': [1, 2, 3, 4], 'w': 200, 'h': 'hug',
                       'justify': 'between', 'align': 'center'})
        self.assertEqual({key: value[key] for key in ('layoutMode', 'itemSpacing', 'paddingTop', 'paddingRight', 'topLeftRadius', 'bottomLeftRadius',
                                                      'width', 'layoutSizingHorizontal', 'layoutSizingVertical', 'primaryAxisAlignItems',
                                                      'counterAxisAlignItems')},
                         {'layoutMode': 'HORIZONTAL', 'itemSpacing': 8, 'paddingTop': 4, 'paddingRight': 12, 'topLeftRadius': 1, 'bottomLeftRadius': 4,
                          'width': 200, 'layoutSizingHorizontal': 'FIXED', 'layoutSizingVertical': 'HUG', 'primaryAxisAlignItems': 'SPACE_BETWEEN',
                          'counterAxisAlignItems': 'CENTER'})
        grid = props({'type': 'FRAME', 'layout': 'grid', 'w': 200, 'h': 200, 'gap': [8, 16]})
        self.assertEqual((grid['gridRowGap'], grid['gridColumnGap']), (8, 16))

    def test_properties_follow_the_contract_order(self):
        value = props({'type': 'FRAME', 'opacity': .5, 'fill': '#fff', 'padding': 4, 'layout': 'row', 'name': 'A'})
        order = list(contract()['props'])
        self.assertEqual(list(value), sorted(value, key=order.index))

    def test_paints(self):
        self.assertEqual(props({'type': 'FRAME', 'fill': '#FF000080'})['fills'],
                         [{'type': 'SOLID', 'color': {'r': 1, 'g': 0, 'b': 0}, 'opacity': round(128 / 255, 6)}])
        gradient = props({'type': 'FRAME', 'fill': {'linear': [['#000', 0], ['#fff', 1]], 'angle': 90}})['fills'][0]
        self.assertEqual(gradient['gradientTransform'], [[1, 0, 0], [0, 1, 0]])
        down = props({'type': 'FRAME', 'fill': {'linear': ['#000', '#fff']}})['fills'][0]
        # The transform maps the layer to the gradient, so the bottom edge must land on position 1.
        a, b, c = down['gradientTransform'][0]
        self.assertAlmostEqual(a * .5 + b * 0 + c, 0)
        self.assertAlmostEqual(a * .5 + b * 1 + c, 1)
        self.assertEqual(props({'type': 'FRAME', 'fill': {'$var': 'Color/bg'}})['fills'], [{'type': 'SOLID', 'color': {'$var': 'Color/bg'}}])

    def test_a_nested_frame_is_transparent_and_a_top_level_frame_is_not(self):
        ops = build({'type': 'FRAME', 'children': [{'type': 'FRAME'}, {'type': 'FRAME', 'fill': '#fff'}]})['ops']
        self.assertNotIn('fills', ops[0]['props'])
        self.assertEqual(ops[1]['props']['fills'], [])
        self.assertEqual(len(ops[2]['props']['fills']), 1)

    def test_text_notation(self):
        value = props({'text': 'Hi', 'font': 'Inter/Semi Bold', 'lineHeight': '150%', 'letterSpacing': '-2%', 'w': 200, 'maxLines': 2})
        self.assertEqual(value['fontName'], {'family': 'Inter', 'style': 'Semi Bold'})
        self.assertEqual(value['lineHeight'], {'value': 150, 'unit': 'PERCENT'})
        self.assertEqual(value['letterSpacing'], {'value': -2, 'unit': 'PERCENT'})
        self.assertEqual((value['textAutoResize'], value['textTruncation']), ('HEIGHT', 'ENDING'))
        self.assertEqual(props({'text': 'Hi', 'lineHeight': 'auto'})['lineHeight'], {'unit': 'AUTO'})

    def test_scalar_variables_move_to_bind(self):
        value = props({'type': 'FRAME', 'layout': 'row', 'gap': {'$var': 'Size/8'}, 'radius': {'$var': 'Size/8'}})
        self.assertEqual(value['bind'], {'itemSpacing': {'$var': 'Size/8'}, 'cornerRadius': {'$var': 'Size/8'}})
        self.assertNotIn('itemSpacing', value)
        self.refuses('ops[0].props.rotation', 'cannot bind', {'type': 'FRAME', 'rotation': {'$var': 'Size/8'}})

    def test_reactions_use_seconds_and_wait_for_later_layers(self):
        ops = build({'type': 'FRAME', 'as': 'a', 'reactions': {'on': 'click', 'to': 'b', 'animate': 'push-left', 'duration': 300}},
                    {'type': 'FRAME', 'as': 'b'})['ops']
        self.assertNotIn('reactions', ops[0]['props'])
        self.assertEqual((ops[2]['op'], ops[2]['target']), ('set', 'a'))
        action = ops[2]['props']['reactions'][0]['actions'][0]
        self.assertEqual(action['destinationId'], {'$ref': 'b'})
        self.assertEqual((action['transition']['type'], action['transition']['direction'], action['transition']['duration']), ('PUSH', 'LEFT', .3))

    def test_theme_tokens(self):
        theme = design_craft.theme('#2563EB')
        value = props({'text': 'Hi', 'typography': 'body/md', 'shadow': 'md'}, theme=theme)
        self.assertEqual(value['fontSize'], theme['type']['body/md']['fontSize'])
        self.assertEqual(value['effects'][0]['type'], 'DROP_SHADOW')
        self.refuses('ops[0].props.shadow', 'needs a "theme"', {'type': 'FRAME', 'shadow': 'md'})
        self.refuses('ops[0].props.shadow', 'no shadow token', {'type': 'FRAME', 'shadow': 'huge'}, theme=theme)

    def test_the_whole_craft_token_set_compiles(self):
        payload = compiler.compile_document(design_craft.to_ops(design_craft.theme('#2563EB'))).payload
        self.assertGreater(len(payload['ops']), 100)

    # Names and references ----------------------------------------------------------------------------

    def test_wrong_names_suggest_the_nearest(self):
        self.refuses('ops[0].op', "did you mean 'create'", {'op': 'creat', 'type': 'FRAME'})
        self.refuses('ops[0].type', "did you mean 'FRAME'", {'type': 'FRAM'})
        self.refuses('ops[0].opacty', "did you mean 'opacity'", {'type': 'FRAME', 'opacty': 1})
        self.refuses('ops[0].props.blendMode', "did you mean 'MULTIPLY'", {'type': 'FRAME', 'blendMode': 'MULTPLY'})
        self.refuses('rendr', "did you mean 'render'", {'type': 'FRAME'}, rendr=[])
        self.refuses('ops[1].target', "did you mean 'card'", {'type': 'FRAME', 'as': 'card'}, {'op': 'set', 'target': 'crad', 'opacity': 1})

    def test_references_must_be_declared_before_use_and_once(self):
        self.refuses('ops[0].target', 'declared later, by ops[1]', {'op': 'set', 'target': 'b', 'opacity': 1}, {'type': 'FRAME', 'as': 'b'})
        self.refuses('ops[1].as', 'already declared by ops[0]', {'type': 'FRAME', 'as': 'a'}, {'type': 'FRAME', 'as': 'a'})
        self.refuses('ops[1].target', 'is a variable, not a layer',
                     {'op': 'variable-create', 'collection': 'VariableCollectionId:1:2', 'name': 'x', 'type': 'FLOAT', 'as': 'v'},
                     {'op': 'set', 'target': 'v', 'opacity': 1})
        self.refuses('ops[0].component', '40-digit', {'type': 'INSTANCE', 'component': 'key:abc'})
        self.assertEqual(build({'type': 'INSTANCE', 'component': KEY})['ops'][0]['component'], KEY)

    def test_a_consumed_layer_cannot_be_used_again(self):
        self.refuses('ops[2].target', ['no longer exists', "with \"mark\""], {'type': 'RECTANGLE', 'as': 'a'},
                     {'op': 'flatten', 'targets': ['a'], 'as': 'mark'}, {'op': 'set', 'target': 'a', 'opacity': 1})

    def test_deletes_run_last(self):
        ops = build({'op': 'delete', 'target': '1:2'}, {'op': 'set', 'target': '1:3', 'opacity': 1})['ops']
        self.assertEqual([op['op'] for op in ops], ['set', 'delete'])

    def test_a_path_to_something_new_becomes_its_name(self):
        ops = build({'op': 'collection-create', 'name': 'Color', 'modes': ['Light', 'Dark']},
                    {'op': 'variable-create', 'collection': 'Color', 'name': 'bg', 'type': 'COLOR', 'values': '#fff'},
                    {'type': 'FRAME', 'fill': {'$var': 'Color/bg'}, 'modes': {'Color': 'Dark'}})['ops']
        self.assertEqual(ops[1]['collection'], ops[0]['as'])
        self.assertEqual(set(ops[1]['values']), {'Light', 'Dark'})
        self.assertEqual(ops[2]['props']['fills'][0]['color'], {'$var': ops[1]['as']})

    def test_variables_are_checked_against_type_mode_and_scope(self):
        start = [{'op': 'collection-create', 'name': 'C', 'modes': ['Light']},
                 {'op': 'variable-create', 'collection': 'C', 'name': 'n', 'type': 'FLOAT', 'values': {'Light': 4}}]
        self.refuses('ops[2].props.fills[0].color', 'needs a COLOR variable', *start, {'type': 'FRAME', 'fill': {'$var': 'C/n'}})
        self.refuses('ops[2].props.modes.C', "no mode 'Lihgt'", *start, {'type': 'FRAME', 'modes': {'C': 'Lihgt'}})
        self.refuses('ops[2].values.Light', 'number', *start, {'op': 'variable-set', 'variable': 'C/n', 'values': {'Light': 'four'}})
        self.refuses('ops[2].scopes', 'does not fit', *start, {'op': 'variable-set', 'variable': 'C/n', 'scopes': ['ALL_FILLS']})
        self.refuses('ops[2].name', 'cannot contain', *start, {'op': 'variable-create', 'collection': 'C', 'name': 'a.b', 'type': 'FLOAT'})

    def test_only_figma_knows_the_modes_of_a_reused_collection(self):
        reused = {'op': 'collection-create', 'name': 'Theme', 'modes': ['Light', 'Dark'], 'ifExists': 'reuse', 'as': 't'}
        ops = build(reused, {'type': 'FRAME', 'w': 10, 'h': 10, 'modes': {'Theme': 'High contrast'}})['ops']
        self.assertEqual(ops[1]['props']['modes'], {'Theme': 'High contrast'})
        build(reused, {'op': 'collection-extend', 'collection': 't', 'name': 'Brand'}, {'type': 'FRAME', 'modes': {'Brand': 'Dark'}})

    def test_star_reaches_modes_that_only_the_file_has(self):
        def values(**theme):
            ops = build({'op': 'collection-create', 'name': 'Theme', 'modes': ['Light', 'Dark'], **theme},
                        {'op': 'variable-create', 'collection': 'Theme', 'name': 'gap', 'type': 'FLOAT', 'values': {'*': 9}, 'ifExists': 'update'},
                        {'op': 'variable-set', 'variable': 'Theme/gap', 'values': 8})['ops']
            return [op['values'] for op in ops[1:]]

        for kept in ('update', 'reuse'):
            self.assertEqual(values(ifExists=kept), [{'*': 9}, {'*': 8}])
        self.assertEqual(values(), [{'Light': 9, 'Dark': 9}, {'Light': 8, 'Dark': 8}])

    def test_a_text_that_reads_as_a_colour_follows_the_kind_of_the_variable(self):
        red, words = {'r': 1, 'g': 0, 'b': 0, 'a': 1}, {'op': 'variable-set', 'values': '#FF0000'}
        self.assertEqual(build({**words, 'variable': 'Brand/hex'})['ops'][0]['values'], {'*': {'$text': '#FF0000', '$color': red}})
        for kind, wanted in (('STRING', '#FF0000'), ('COLOR', red)):
            made = {'op': 'variable-create', 'collection': 'VariableCollectionId:1:2', 'name': 'x', 'type': kind, 'as': 'x'}
            self.assertEqual(build(made, {**words, 'variable': 'x'})['ops'][1]['values'], {'*': wanted})
        ease = {'op': 'variable-create', 'collection': 'VariableCollectionId:1:2', 'name': 'x', 'type': 'EASING', 'as': 'x'}
        self.assertEqual(build(ease, {**words, 'variable': 'x', 'values': 'ease-out'})['ops'][1]['values'], {'*': {'type': 'EASE_OUT'}})
        self.refuses('ops[1].values.*', 'not a colour', {**ease, 'type': 'COLOR'}, {**words, 'variable': 'x', 'values': 'redd'})

    # Values ------------------------------------------------------------------------------------------

    def test_ranges(self):
        for key, value in (('opacity', 1.5), ('radius', -1), ('w', 0)):
            with self.subTest(key):
                self.assertEqual(len(self.errors({'type': 'FRAME', key: value})), 1)
        self.refuses('ops[0].props.pointCount', 'at least 3', {'type': 'STAR', 'pointCount': 2})
        self.refuses('ops[0].props.fills[0].color.r', 'between 0 and 1', {'type': 'FRAME', 'fill': {'type': 'SOLID', 'color': {'r': 255, 'g': 0, 'b': 0}}})
        self.refuses('ops[0].props.opacity', 'needs a number', {'type': 'FRAME', 'opacity': True})

    def test_shapes(self):
        self.refuses('ops[0].props.fills[0].type', "did you mean 'SOLID'", {'type': 'FRAME', 'fills': [{'type': 'SOLD', 'color': {'r': 0, 'g': 0, 'b': 0}}]})
        self.refuses('ops[0].props.effects[0].radus', "did you mean 'radius'",
                     {'type': 'FRAME', 'effects': [{'type': 'LAYER_BLUR', 'radius': 4, 'radus': 4}]})
        self.refuses('ops[0].props.exportSettings[0].format', 'not allowed', {'type': 'FRAME', 'exportSettings': [{'format': 'BMP'}]})
        self.refuses('ops[0].props.vectorNetwork.segments[0].end', 'vertex 5 does not exist',
                     {'type': 'VECTOR', 'vectorNetwork': {'vertices': [{'x': 0, 'y': 0}], 'segments': [{'start': 0, 'end': 5}]}})
        self.refuses('ops[0].props.vectorPaths[0].data', 'absolute M, L, Q, C and Z',
                     {'type': 'VECTOR', 'vectorPaths': [{'windingRule': 'NONZERO', 'data': 'M0,0 h10'}]})
        self.refuses('ops[0].props.reactions[0].actions[0].url', 'http', {'type': 'FRAME', 'reactions': {'url': 'example'}})

    def test_keyframes(self):
        track = build({'op': 'motion-track', 'target': '1:2', 'field': 'opacity', 'track': [[0, 0], [.4, 1, 'ease-out']]})['ops'][0]
        self.assertEqual(track['field'], {'type': 'PROPERTY', 'name': 'OPACITY'})
        self.assertEqual(track['track']['keyframes'][1], {'timelinePosition': .4, 'value': {'type': 'FLOAT', 'value': 1}, 'easing': {'type': 'EASE_OUT'}})
        self.refuses('ops[0].track.keyframes', 'must increase', {'op': 'motion-track', 'target': '1:2', 'field': 'OPACITY', 'track': [[1, 0], [0, 1]]})

    def test_keyframes_of_a_3d_transform(self):
        turned = {'type': 'FRAME', 'as': 'card', 'props': {'transform3d': {'type': 'FIXED_ORDER', 'translateZ': 0, 'rotateX': 0, 'rotateY': 20, 'rotateZ': 0}}}
        spin = {'op': 'motion-track', 'target': 'card', 'field': 'TRANSFORM_3D_ROTATION_Y', 'track': [[0, 0], [1, 180]]}
        self.assertEqual(build(turned, spin)['ops'][1]['field'], {'type': 'PROPERTY', 'name': 'TRANSFORM_3D_ROTATION_Y'})
        self.refuses('ops[1].field', 'FIXED_ORDER', {'type': 'FRAME', 'as': 'card'}, spin)
        self.refuses('ops[1].track.keyframes[1].value', 'needs a number', turned, {**spin, 'track': [[0, 0], [1, True]]})
        self.refuses('ops[0].track.keyframes[0].value', 'at least 0',
                     {'op': 'motion-track', 'target': '1:2', 'field': 'SCENE_3D_PERSPECTIVE', 'track': [[0, -1], [1, 800]]})
        self.refuses('ops[0].props.transform3d.type', 'FREEFORM', {'type': 'FRAME', 'props': {'transform3d': {'type': 'FREEFORM', 'backfaceVisible': True}}})

    def test_receivers(self):
        self.refuses('ops[0].props.layoutMode', 'does not exist on TEXT', {'text': 'x', 'layout': 'row'})
        self.refuses('ops[1].target', "'a' is FRAME", {'type': 'FRAME', 'as': 'a'}, {'op': 'instance-detach', 'target': 'a', 'as': 'b'})
        self.refuses('ops[0].children', 'INSTANCE cannot hold children', {'type': 'INSTANCE', 'component': '1:2', 'children': [{'text': 'x'}]})
        self.refuses('ops[1].parent', 'sealed', {'type': 'INSTANCE', 'as': 'i', 'component': '1:2'}, {'text': 'x', 'type': 'TEXT', 'parent': 'i'})

    def test_layout_rules(self):
        self.refuses('ops[0].props.itemSpacing', 'needs auto layout', {'type': 'FRAME', 'gap': 4})
        self.refuses('ops[0].props.layoutSizingHorizontal', 'auto-layout parent', {'type': 'FRAME', 'w': 'fill'})
        self.refuses('ops[0].props.layoutSizingHorizontal', 'HUG needs auto layout', {'type': 'FRAME', 'w': 'hug'})
        self.refuses('ops[0].children[0].props.x', 'no effect inside auto layout', {'type': 'FRAME', 'layout': 'row', 'children': [{'type': 'RECTANGLE', 'x': 4}]})
        build({'type': 'FRAME', 'layout': 'row', 'children': [{'type': 'RECTANGLE', 'x': 4, 'layoutPositioning': 'ABSOLUTE'}]})
        self.refuses('ops[0].props.layoutPositioning', 'auto-layout parent', {'type': 'FRAME', 'layoutPositioning': 'ABSOLUTE'})
        self.refuses('ops[0].children[0].props.layoutSizingHorizontal', 'ABSOLUTE layer cannot FILL',
                     {'type': 'FRAME', 'layout': 'row', 'children': [{'type': 'RECTANGLE', 'w': 'fill', 'layoutPositioning': 'ABSOLUTE'}]})
        self.refuses('ops[0].props.counterAxisSpacing', 'WRAP', {'type': 'FRAME', 'layout': 'row', 'gap': [4, 8]})
        self.refuses('ops[0].props.minWidth', 'larger than maxWidth', {'type': 'FRAME', 'layout': 'row', 'minWidth': 40, 'maxWidth': 20})
        # An existing layer can have any layout, so nothing is refused without proof.
        build({'op': 'set', 'target': '1:2', 'props': {'gap': 4, 'w': 'fill'}})

    def test_fill_inside_a_hugging_parent_is_a_warning(self):
        done = compiler.compile_document({'ops': [{'type': 'FRAME', 'layout': 'column', 'children': [{'text': 'x', 'w': 'fill'}]}]})
        self.assertEqual([row['code'] for row in done.warnings], ['fill-in-hug'])

    def test_grid_cells(self):
        def grid(*cells):
            return {'type': 'FRAME', 'layout': 'grid', 'w': 200, 'h': 200, 'gridRowCount': 1, 'gridColumnCount': 2, 'children': [
                {'type': 'RECTANGLE', 'gridCell': cell} for cell in cells]}
        build(grid([0, 0], [0, 1]))
        self.refuses('ops[0].children[0].props.gridCell', 'outside the grid', grid([1, 0]))
        self.refuses('ops[0].children[1].props.gridCell', 'already taken', grid([0, 0], [0, 0]))
        self.refuses('ops[0].children[0].props.gridCell', 'layout": "grid"', {'type': 'FRAME', 'layout': 'row', 'children': [{'type': 'RECTANGLE', 'gridCell': [0, 0]}]})

    def test_text_ranges_count_like_figma(self):
        text = {'text': 'A \U0001F600 b', 'type': 'TEXT', 'as': 't'}
        build(text, {'op': 'text-range', 'target': 't', 'ranges': [{'start': 5, 'end': 6, 'props': {'fontSize': 20}}]})
        self.refuses('ops[1].ranges[0]', 'has 6 characters', text, {'op': 'text-range', 'target': 't', 'ranges': [{'start': 0, 'end': 7, 'props': {'fontSize': 20}}]})
        self.refuses('ops[1].ranges[0].match', 'occurs 0 times', text, {'op': 'text-range', 'target': 't', 'ranges': [{'match': 'zz', 'props': {'fontSize': 20}}]})
        self.refuses('ops[0].ranges[0].props.textAlignHorizontal', 'cannot be set on a text range',
                     {'op': 'text-range', 'target': '1:2', 'ranges': [{'start': 0, 'end': 1, 'props': {'textAlignHorizontal': 'LEFT'}}]})

    def test_components(self):
        make = [{'type': 'COMPONENT', 'as': 'a', 'name': 'State=On', 'children': [{'text': 'x', 'as': 'label'}]}, {'type': 'COMPONENT', 'as': 'b', 'name': 'State=Off'}]
        build(*make, {'op': 'variants', 'targets': ['a', 'b'], 'as': 's'},
              {'op': 'prop-add', 'target': 's', 'name': 'Label', 'type': 'TEXT', 'default': 'x', 'apply': [{'target': 'label', 'field': 'characters'}]})
        self.refuses('ops[1].type', 'component set', make[0], {'op': 'prop-add', 'target': 'a', 'name': 'State', 'type': 'VARIANT', 'default': 'On'})
        self.refuses('ops[1].apply[0].field', "drives 'visible'", make[0],
                     {'op': 'prop-add', 'target': 'a', 'name': 'Show', 'type': 'BOOLEAN', 'apply': [{'target': 'label', 'field': 'characters'}]})
        self.refuses('ops[2].targets', 'same variant', make[0], {**make[1], 'name': 'State=On'}, {'op': 'variants', 'targets': ['a', 'b'], 'as': 's'})
        self.refuses('ops[0].children[0].component', 'instance of itself', {'type': 'COMPONENT', 'as': 'a', 'children': [{'type': 'INSTANCE', 'component': 'a'}]})

    def test_a_second_run_reuses_by_name_or_key(self):
        style = {'op': 'style-create', 'kind': 'PAINT', 'name': 'Brand', 'props': {'paints': ['#ff0000']}}
        for value in ('error', 'reuse', 'update'):
            self.assertEqual(build({**style, 'ifExists': value})['ops'][0]['ifExists'], value)
        self.refuses('ops[0].ifExists', 'reuse', {**style, 'ifExists': 'skip'})
        self.assertNotIn('ifExists', build(style)['ops'][0])
        ops = build({'type': 'COMPONENT', 'as': 'a', 'key': 'kit/a'}, {'type': 'COMPONENT', 'as': 'b', 'key': 'kit/b'},
                    {'op': 'variants', 'targets': ['a', 'b'], 'as': 'set', 'key': 'kit/set'})['ops']
        self.assertEqual([op['key'] for op in ops], ['kit/a', 'kit/b', 'kit/set'])

    def test_pages_can_be_ordered(self):
        self.assertEqual(build({'type': 'PAGE', 'name': 'New', 'as': 'new'}, {'op': 'page-move', 'target': 'new', 'index': 0})['ops'][1],
                         {'op': 'page-move', 'target': 'new', 'index': 0})
        self.assertTrue(self.errors({'op': 'page-move', 'target': '0:2'}))
        self.assertTrue(self.errors({'op': 'page-move', 'target': '0:2', 'index': 0, 'before': '0:3'}))

    def test_the_selection_is_a_target_and_no_name(self):
        self.assertEqual(build({'op': 'set', 'target': 'selection', 'opacity': .5})['ops'][0]['target'], 'selection')
        self.assertTrue(self.errors({'type': 'FRAME', 'as': 'selection'}))

    def test_an_ambiguous_text_match_is_an_error(self):
        text = {'text': 'one and one', 'as': 't'}
        row = {'match': 'one', 'props': {'fontSize': 20}}
        rows = self.errors(text, {'op': 'text-range', 'target': 't', 'ranges': [row]})
        self.assertIn('"occurrence": 1 to 2', rows[0]['message'])
        self.assertEqual(build(text, {'op': 'text-range', 'target': 't', 'ranges': [{**row, 'occurrence': 2}]})['ops'][1]['ranges'][0]['occurrence'], 2)
        # The text of an existing layer is unknown here, so the compiler leaves the choice open and the bridge decides.
        self.assertNotIn('occurrence', build({'op': 'text-range', 'target': '1:2', 'ranges': [row]})['ops'][0]['ranges'][0])

    def test_what_figma_cannot_do_says_why(self):
        self.refuses('ops[0].op', 'Assets panel', {'op': 'publish-library'})
        self.refuses('ops[0].overlayPositionType', 'readonly', {'type': 'FRAME', 'overlayPositionType': 'CENTER'})
        self.refuses('ops[0].type', "use the 'group' operation", {'type': 'GROUP'})
        self.refuses('ops[0].props.complexStrokeProperties.brushName', 'not set',
                     {'type': 'VECTOR', 'complexStrokeProperties': {'type': 'BRUSH', 'brushType': 'STRETCH', 'brushName': 'CUSTOM', 'direction': 'FORWARD'}})

    def test_all_problems_are_reported_in_document_order(self):
        rows = self.errors({'type': 'FRAME', 'opacity': 2}, {'op': 'nope'}, {'type': 'FRAM'})
        self.assertEqual([row['op'] for row in rows], [0, 1, 2])

    def test_wrong_value_types_are_reported_and_never_crash(self):
        documents = [json.loads(path.read_bytes()) for path in (ROOT / 'examples' / 'design-ops').glob('*.json')]
        documents += [{'ops': [row['example']]} for group in catalog()['groups'] for row in group['ops'].values()]
        junk = [None, True, -1, '', 'x', [], {}, [None], {'$var': 3}, {'$ref': 'x'}, {'type': 5}]
        chance = random.Random(7)

        def places(value, path=()):
            if path:
                yield path
            for key, item in value.items() if isinstance(value, dict) else enumerate(value) if isinstance(value, list) else ():
                yield from places(item, (*path, key))

        for _ in range(600):
            document = json.loads(json.dumps(chance.choice(documents)))
            path = chance.choice(list(places(document)))
            at = document
            for key in path[:-1]:
                at = at[key]
            at[path[-1]] = chance.choice(junk)
            with self.subTest(path=path, value=at[path[-1]]), contextlib.suppress(compiler.DesignOpsError):
                json.dumps(compiler.compile_document(document).payload, allow_nan=False)

    def test_limits(self):
        with mock.patch.object(compiler, 'LIMITS', {**compiler.LIMITS, 'maxOps': 2}):
            self.assertIn('limit is 2', self.errors({'type': 'FRAME', 'children': [{'text': 'a'}, {'text': 'b'}]})[0]['message'])
        scene = {'type': 'FRAME', 'as': 'a', 'children': [{'type': 'FRAME', 'as': 'b'}]}
        self.assertEqual(build(scene, render=[{'target': 'a', 'format': 'GIF', 'fps': 15, 'loopCount': 0}])['render'], [{'target': 'a', 'format': 'GIF', 'fps': 15, 'loopCount': 0}])
        for where, words, row in (('fps', '12, 24, 30', {'format': 'MP4', 'fps': 25}), ('loopCount', 'does not apply to WEBM', {'format': 'WEBM', 'loopCount': 1}), ('loopCount', '1000', {'format': 'GIF', 'loopCount': 2000}),
                                  ('quality', 'does not apply to PNG', {'quality': 'LOW'}), ('scale', 'or give a width', {'format': 'MP4', 'scale': 1.2}), ('target', 'directly on a page', {'target': 'b', 'format': 'MP4'}), ('format', 'MP4', {'format': 'AVI'})):
            self.refuses(f'render[0].{where}', words, scene, render=[{'target': 'a', **row}])
        self.refuses('render[0]', 'pixels', {'type': 'FRAME', 'as': 'a', 'size': [4000, 4000]}, render=[{'target': 'a', 'scale': 4}])

    # What the bridge or Figma would refuse later -------------------------------------------------------

    def test_a_delete_never_removes_a_result_of_the_batch(self):
        create = {'op': 'collection-create', 'name': 'Color', 'ifExists': 'update'}
        for doomed, made in (({'op': 'collection-delete', 'collection': 'Color'}, create),
                             ({'op': 'collection-delete', 'collection': 'Color'}, {'op': 'variable-create', 'collection': 'Color', 'name': 'bg', 'type': 'COLOR', 'values': {'Light': '#fff'}}),
                             ({'op': 'style-delete', 'style': 'Body'}, {'op': 'style-create', 'name': 'Body', 'kind': 'TEXT', 'ifExists': 'update'}),
                             ({'op': 'mode-remove', 'collection': 'Color', 'mode': 'Dark'}, {'op': 'mode-add', 'collection': 'Color', 'name': 'Dark', 'ifExists': 'reuse'}),
                             ({'op': 'variable-delete', 'variable': 'Color/bg'}, {'op': 'variable-create', 'collection': 'Color', 'name': 'bg', 'type': 'COLOR', 'values': {'Light': '#fff'}, 'ifExists': 'update'})):
            with self.subTest(doomed['op']):
                self.refuses('ops[0]', 'Deletes always run last', doomed, made)
        build({'op': 'mode-remove', 'collection': 'Color', 'mode': 'Dark'}, {'op': 'variable-create', 'collection': 'Color', 'name': 'bg', 'type': 'COLOR', 'values': {'Light': '#fff'}})
        build({'op': 'style-delete', 'style': 'Old'}, {'op': 'style-create', 'name': 'New', 'kind': 'TEXT'})

    def test_a_layer_and_what_holds_it_cannot_be_grouped_together(self):
        nested = [{'type': 'FRAME', 'as': 'a', 'children': [{'type': 'FRAME', 'as': 'b'}]}, {'type': 'RECTANGLE', 'as': 'r'}]
        for op in ('group', 'flatten'):
            self.refuses('ops[2].targets[1]', "'a' holds another layer", *nested, {'op': op, 'targets': ['b', 'a'], 'as': 'g'}, {'op': 'move', 'target': 'r', 'parent': 'b'})
        self.refuses('ops[2].targets[0]', 'holds another layer', *nested, {'op': 'group', 'targets': ['a', 'r'], 'as': 'g', 'parent': 'b'})

    def test_a_grid_without_a_size_hugs_or_asks_for_one(self):
        fixed, flexible = [{'type': 'FIXED', 'value': 40}, {'type': 'HUG'}], [{'type': 'FLEX', 'value': 1}]
        value = props({'type': 'FRAME', 'layout': 'grid', 'w': 300, 'gridRowCount': 2, 'gridRowSizes': fixed})
        self.assertEqual((value.get('layoutSizingVertical'), value['width']), ('HUG', 300))
        self.refuses('ops[0].props.height', 'needs "h"', {'type': 'FRAME', 'layout': 'grid', 'w': 300, 'gridRowCount': 1, 'gridRowSizes': flexible})
        self.refuses('ops[0].props.width', 'needs "w"', {'type': 'FRAME', 'layout': 'grid', 'h': 300})

    def test_a_text_outside_auto_layout_hugs_by_its_resize_mode(self):
        self.assertEqual({key: value for key, value in props({'type': 'TEXT', 'text': 'a', 'w': 'hug', 'h': 'hug'}).items() if key != 'characters'}, {'textAutoResize': 'WIDTH_AND_HEIGHT'})
        self.assertEqual(props({'type': 'TEXT', 'text': 'a', 'w': 80, 'h': 'hug'})['textAutoResize'], 'HEIGHT')
        inside = build({'type': 'FRAME', 'layout': 'row', 'children': [{'text': 'a', 'w': 'hug'}]})['ops'][1]['props']
        self.assertEqual(inside['layoutSizingHorizontal'], 'HUG')
        self.refuses('ops[0].props.layoutSizingHorizontal', 'hugs both axes', {'type': 'TEXT', 'text': 'a', 'w': 'hug', 'h': 40})

    def test_facts_of_the_document_are_checked(self):
        size = {'$var': 'Size/a'}
        self.refuses('ops[0].props.bind.fontSize', 'does not exist on FRAME', {'type': 'FRAME', 'fontSize': size})
        self.refuses('ops[0].props.bind.topLeftRadius', 'does not exist on ELLIPSE', {'type': 'ELLIPSE', 'props': {'bind': {'topLeftRadius': size}}})
        empty = {'op': 'text-range', 'target': 't', 'ranges': [{'start': 0, 'end': 4, 'props': {'fontSize': 20}}]}
        self.refuses('ops[1].ranges[0]', 'has 0 characters', {'type': 'TEXT', 'as': 't'}, empty)
        build({'type': 'TEXT', 'as': 't', 'key': 't'}, empty)  # an earlier run can have filled it
        icon = {'type': 'SVG', 'svg': '<svg xmlns="http://www.w3.org/2000/svg"/>'}
        for field, value in (('layoutSizingHorizontal', 'HUG'), ('minWidth', 10), ('layoutWrap', 'WRAP')):
            self.refuses(f'ops[0].props.{field}', '', {**icon, 'props': {field: value}})
        button = [{'type': 'COMPONENT', 'as': 'b', 'children': [{'text': 'x', 'as': 'l'}]}, {'op': 'prop-add', 'target': 'b', 'name': 'Label', 'type': 'TEXT', 'default': 'x', 'as': 'label'},
                  {'type': 'INSTANCE', 'component': 'b', 'as': 'i'}]
        build(*button, {'op': 'instance-props', 'target': 'i', 'values': {'Label': 'y'}}, {'op': 'instance-props', 'target': 'i', 'values': {'label': 'y'}})
        self.refuses('ops[3].values.Labl', "did you mean 'Label'", *button, {'op': 'instance-props', 'target': 'i', 'values': {'Labl': 'y'}})
        numbered = [button[0], {**button[1], 'name': 'Item #1'}, button[2]]
        build(*numbered, {'op': 'instance-props', 'target': 'i', 'values': {'Item #1': 'y'}})
        self.refuses('ops[3].values.Item #2', "did you mean 'Item #1'", *numbered, {'op': 'instance-props', 'target': 'i', 'values': {'Item #2': 'y'}})

    def test_a_property_cannot_take_the_name_of_a_variant_axis(self):
        make = [{'type': 'COMPONENT', 'as': name, 'name': f'State={name}'} for name in ('a', 'b')]
        self.refuses('ops[3].name', 'already a VARIANT property', *make, {'op': 'variants', 'targets': ['a', 'b'], 'as': 's'},
                     {'op': 'prop-add', 'target': 's', 'name': 'State', 'type': 'BOOLEAN'})

    def test_a_grid_knows_its_tracks(self):
        def grid(**props):
            return {'type': 'FRAME', 'as': 'g', 'layout': 'grid', 'w': 300, 'h': 300, 'gridRowCount': 2, 'gridColumnCount': 2, **props}

        fixed = [{'type': 'FIXED', 'value': 10}]
        self.refuses('ops[0].props.gridColumnSizes', 'has 1 tracks, and gridColumnCount is 2', grid(gridColumnSizes=fixed))
        for count in ('gridColumnCount', 'gridRowCount'):
            self.refuses(f'ops[0].props.{count}', 'must be at least 1, got 0', grid(**{count: 0}, children=[{'type': 'TEXT', 'text': 'a'}]))
        self.refuses('ops[1].props.gridRowSizes', 'has 3 tracks', grid(), {'op': 'set', 'target': 'g', 'gridRowSizes': fixed * 3})
        self.refuses('ops[1].props.layoutSizingHorizontal', 'cannot HUG its width', grid(), {'op': 'set', 'target': 'g', 'w': 'hug'})
        self.refuses('ops[1].props.gridColumnCount', 'cannot HUG its width', grid(w='hug', gridColumnSizes=fixed * 2), {'op': 'set', 'target': 'g', 'gridColumnCount': 3})
        self.refuses('ops[1].props.gridRowCount', 'leaves out cell [1, 1]', grid(children=[{'type': 'RECTANGLE', 'gridCell': [1, 1]}]), {'op': 'set', 'target': 'g', 'gridRowCount': 1})
        # The sizes say how many tracks there are; Figma counts the rows of an automatic grid.
        self.assertEqual(props({'type': 'FRAME', 'layout': 'grid', 'w': 300, 'h': 300, 'gridColumnSizes': fixed * 3})['gridColumnCount'], 3)
        self.assertNotIn('gridRowCount', props({'type': 'FRAME', 'layout': 'grid', 'w': 300, 'h': 300, 'gridAutoTracks': 'ROWS', 'gridRowSizes': fixed}))

    def test_a_layer_without_a_cell_takes_the_first_free_one(self):
        def grid(*children, **props):
            return {'type': 'FRAME', 'as': 'g', 'layout': 'grid', 'w': 300, 'h': 300, 'gridRowCount': 2, 'gridColumnCount': 2, **props,
                    'children': [{'type': 'RECTANGLE', 'as': f'r{index}', **child} for index, child in enumerate(children)]}

        self.refuses('ops[0].children[1].props.gridCell', 'give every layer of this grid one', grid({}, {'gridCell': [0, 0]}))
        self.refuses('ops[0].children[1].props.gridColumnSpan', 'cell [0, 1] with span [1, 2]', grid({}, {'gridColumnSpan': 2}))
        self.refuses('ops[0].children[0].props.gridRowSpan', 'taller than the grid', grid({'gridRowSpan': 3}))
        self.refuses('ops[0].children[0].props.gridCell', 'ABSOLUTE', grid({'gridCell': [0, 0], 'layoutPositioning': 'ABSOLUTE'}))
        # A layer that moves away frees its cell, and after a reorder nobody knows the cells.
        build(grid({'gridCell': [0, 0]}), {'op': 'set', 'target': 'r0', 'gridCell': [1, 1]}, {'type': 'RECTANGLE', 'parent': 'g', 'gridCell': [0, 0]})
        build(grid({'gridCell': [0, 0]}), {'op': 'reorder-tracks', 'target': 'g', 'axis': 'ROWS', 'from': [0], 'to': 2}, {'type': 'RECTANGLE', 'parent': 'g', 'gridCell': [0, 0]})
        build({'type': 'FRAME', 'as': 'g', 'layout': 'grid', 'w': 300, 'h': 300, 'gridColumnCount': 1, 'gridAutoTracks': 'ROWS', 'children': [{'type': 'RECTANGLE', 'as': f'r{index}'} for index in range(2)]},
              {'op': 'move', 'target': 'r0', 'parent': 'page'}, {'type': 'RECTANGLE', 'parent': 'g', 'gridCell': [1, 0]})
        # A grid with a key can be in the file already, with its layers in other cells.
        done = compiler.compile_document({'ops': [{**grid({}, {'gridCell': [0, 0]}), 'key': 'board'}]})
        self.assertEqual([row['code'] for row in done.warnings], ['grid-cell-conflict'])

    def test_layout_guides_that_figma_ignores_or_cannot_show(self):
        def codes(side='COLUMNS', **grid):
            return [row['message'] for row in compiler.compile_document({'ops': [{'type': 'FRAME', 'size': [390, 844], 'layoutGrids': [{'pattern': side, 'count': 4, 'gutterSize': 16, **grid}]}]}).warnings]

        self.assertEqual((codes(alignment='STRETCH', offset=24), codes(alignment='CENTER', sectionSize=60), codes(alignment='MIN', sectionSize=60, offset=24)), ([], [], []))
        self.assertRegex(codes(alignment='STRETCH', sectionSize=60)[0], 'no effect')
        self.assertRegex(codes(alignment='CENTER', sectionSize=60, offset=8)[0], 'no effect')
        self.assertRegex(codes(alignment='STRETCH', gutterSize=120, offset=20)[0], 'no room')
        self.assertRegex(codes(alignment='MIN', sectionSize=100, offset=24)[0], 'needs 472 and the layer has a width of 390')
        self.assertEqual(codes('ROWS', alignment='MIN', sectionSize=100, offset=24), [])
        self.assertRegex(compiler.compile_document({'ops': [{'type': 'FRAME', 'size': [90, 90], 'gridStyle': 'Columns', 'layoutGrids': [{'pattern': 'GRID', 'sectionSize': 8}]}]}).warnings[0]['message'], 'detaches the style')

    def test_a_grid_child_fits_its_grid(self):
        self.refuses('ops[0].children[0].props.gridColumnSpan', 'wider than the grid', {'type': 'FRAME', 'layout': 'grid', 'w': 200, 'h': 200, 'gridColumnCount': 2, 'children': [{'type': 'RECTANGLE', 'gridColumnSpan': 3}]})
        self.refuses('ops[0].props.counterAxisAlignItems', 'only in a row', {'type': 'FRAME', 'layout': 'grid', 'w': 200, 'h': 200, 'align': 'baseline'})

    def test_odd_json_is_reported_with_its_place(self):
        with self.assertRaises(compiler.DesignOpsError) as caught:
            compiler.compile_document({'ops': [{'type': 'FRAME'}], 'assets': ['a']})
        self.assertEqual(caught.exception.errors[0]['path'], 'assets')
        for network in ({'vertices': 3, 'segments': []}, {'vertices': [], 'segments': 3}, {'vertices': [], 'segments': [], 'regions': 3}, {'vertices': [], 'segments': [], 'regions': [{'loops': 3}]}):
            self.assertTrue(self.errors({'type': 'VECTOR', 'props': {'vectorNetwork': network}}))

    def test_fill_across_a_hugging_row_needs_a_sibling_with_a_size(self):
        def codes(*children):
            return [row['code'] for row in compiler.compile_document({'ops': [{'type': 'FRAME', 'layout': 'row', 'children': [*children]}]}).warnings]
        bar = {'type': 'RECTANGLE', 'w': 4, 'h': 'fill'}
        self.assertEqual((codes(bar, {'text': 'Quote'}), codes(bar), codes(bar, bar)), ([], ['fill-in-hug'], ['fill-in-hug', 'fill-in-hug']))
        self.assertEqual(codes({'type': 'RECTANGLE', 'w': 'fill', 'h': 4}, {'text': 'Quote'}), ['fill-in-hug'])

    def test_a_layer_inside_an_instance_is_addressed_by_its_name(self):
        icon = [{'type': 'COMPONENT', 'as': 'c', 'children': [{'type': 'RECTANGLE', 'name': 'Shape', 'as': 'shape'}]}, {'type': 'INSTANCE', 'component': 'c', 'as': 'i'}]
        self.assertEqual(build(*icon, {'op': 'set', 'target': 'i/Shape', 'fill': '#fff'})['ops'][-1]['target'], 'i/Shape')
        build({'op': 'set', 'target': '12:3/Icon/Shape', 'fill': '#fff'})
        self.refuses('ops[1].target', "did you mean 'card/title'", {'type': 'FRAME', 'as': 'card', 'children': [{'text': 'x', 'as': 'card/title'}]}, {'op': 'set', 'target': 'card/titel', 'opacity': 1})

    # Views and files ---------------------------------------------------------------------------------

    def test_the_result_shows_what_changed_by_default(self):
        self.assertEqual([row['target'] for row in build({'type': 'FRAME', 'as': 'a', 'children': [{'text': 'x', 'as': 't'}]})['render']], ['a'])
        self.assertEqual([row['target'] for row in build({'type': 'TEXT', 'text': 'x', 'parent': '1:2'})['render']], ['1:2'])
        self.assertEqual([row['target'] for row in build({'op': 'set', 'target': '1:3', 'opacity': 1})['render']], ['1:3'])
        self.assertEqual(build({'op': 'set', 'targets': ['1:3', '1:4'], 'opacity': 1})['render'], [{'target': '1:3', 'screens': ['1:3', '1:4']}])
        self.assertNotIn('render', build({'type': 'FRAME'}, dryRun=True))
        self.assertTrue(build({'type': 'FRAME'})['inspect'])

    def test_images_come_from_disk(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / 'photo.png').write_bytes(png())
            (Path(folder) / 'notes.png').write_bytes(b'not an image')
            document = {'ops': [{'type': 'FRAME', 'fill': {'image': 'photo', 'fit': 'fit'}}], 'images': {'photo': 'photo.png'}}
            payload = compiler.compile_document(document, folder).payload
            self.assertEqual(payload['ops'][0]['props']['fills'], [{'type': 'IMAGE', 'scaleMode': 'FIT', 'imageHash': {'$image': 'photo'}}])
            self.assertEqual(base64.b64decode(payload['assets']['photo']['base64']), png())
            for path, words in (('notes.png', 'PNG, JPEG or GIF'), ('none.png', 'cannot read')):
                with self.assertRaisesRegex(compiler.DesignOpsError, words):
                    compiler.compile_document({**document, 'images': {'photo': path}}, folder)
        self.refuses('ops[0].props.fills[0].imageHash', 'no image asset', {'type': 'FRAME', 'fill': {'image': 'photo'}})

    def test_every_catalog_example_and_example_file_is_valid_for_the_control_plane(self):
        for group in catalog()['groups']:
            for name, row in group['ops'].items():
                with self.subTest(name):
                    self.assertEqual(row['example'].get('op', 'create'), name)
                    dynamic_plan._validate_design_ops(build(row['example']))
        files = sorted((ROOT / 'examples' / 'design-ops').glob('*.json'))
        self.assertGreaterEqual(len(files), 3)
        for path in files:
            with self.subTest(path.name):
                done = compiler.compile_document(json.loads(path.read_bytes()), path.parent)
                self.assertEqual(done.warnings, [])
                dynamic_plan._validate_design_ops(done.payload)


@unittest.skipUnless(shutil.which('node'), 'needs node')
class ExecutorTest(unittest.TestCase):
    def test_what_the_check_accepts_the_bridge_accepts(self):
        """Random documents without grids, which the next test covers."""
        chance, table = random.Random(5), {name: spec for name, spec in contract()['props'].items() if not name.startswith('grid') and spec['value'] in ('number', 'boolean', 'enum')}

        def props(kind):
            result = {}
            for name in chance.sample(sorted(table), 5):
                spec = table[name]
                if kind in spec['on'] or chance.random() < .1:
                    result[name] = chance.choice([item for item in spec['enum'] if item != 'GRID']) if spec['value'] == 'enum' else design_ops.property_example(name, spec)
                    if spec['value'] == 'number' and chance.random() < .3:
                        result[name] = {'$var': 'S/n'}
            return result

        def layer(names, depth):
            kind, name = chance.choice(('FRAME', 'COMPONENT') if depth == 0 else ('FRAME', 'TEXT', 'ELLIPSE', 'RECTANGLE', 'SVG')), f'l{len(names)}'
            names.append(name)
            row = {'type': kind, 'as': name, 'props': props(kind), **{side: chance.choice(('hug', 'fill', 40)) for side in 'wh' if chance.random() < .3}}
            if kind == 'SVG':
                row['svg'] = '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24"/>'
            if kind in ('FRAME', 'COMPONENT'):
                row['layout'] = chance.choice(('row', 'column', 'none'))
                row['children'] = [layer(names, depth + 1) for _ in range(chance.randint(0, 3 - depth))]
            return row

        batches, documents = [], []
        while len(batches) < 150:
            names = []
            ops = [layer(names, 0), {'type': 'RECTANGLE', 'as': 'spare'}]
            for _ in range(chance.randint(0, 3)):
                target, other = chance.choice(names), chance.choice(names)
                ops.append(chance.choice([{'op': 'move', 'target': target, 'parent': other}, {'op': 'group', 'targets': [target, other], 'as': f'm{len(ops)}'}, {'op': 'delete', 'target': target},
                                          {'op': 'text-range', 'target': target, 'ranges': [{'start': 0, 'end': 4, 'props': {'fontSize': 20}}]}, {'op': 'set', 'target': target, 'opacity': .5}]))
            first = [{'op': 'collection-create', 'name': 'S', 'modes': ['a']}, {'op': 'variable-create', 'collection': 'S', 'name': 'n', 'type': 'FLOAT', 'values': {'a': 8}}]
            try:
                batches.append(compiler.compile_document({'ops': first + ops}).payload['ops'])
                documents.append(ops)
            except compiler.DesignOpsError:
                pass
        script = '''const {createFakeFigma, runOps} = require('./tests/helpers/fake_design_figma.cjs');
            (async () => { const out = []; for (const ops of JSON.parse(require('fs').readFileSync(0))) out.push((await runOps(createFakeFigma(), ops)).failed); console.log(JSON.stringify(out)); })();'''
        done = subprocess.run(['node', '-e', script], input=json.dumps(batches), capture_output=True, text=True, cwd=ROOT, timeout=120, check=True)
        for document, failed in zip(documents, json.loads(done.stdout), strict=True):
            self.assertIsNone(failed, json.dumps(document))

    def test_the_check_and_the_bridge_agree_about_the_cells_of_a_grid(self):
        chance = random.Random(11)
        batches, refused = [], []
        for _ in range(400):
            grid = {'layoutMode': 'GRID', 'width': 300, 'height': 300, 'gridRowCount': chance.randint(2, 3), 'gridColumnCount': chance.randint(2, 3)}
            count = chance.randint(1, 4)
            ops = [{'op': 'create', 'type': 'FRAME', 'as': 'g', 'props': grid}, {'op': 'create', 'type': 'RECTANGLE', 'as': 'spare', 'props': {'name': 'Spare'}}]

            def cell():
                props = {'gridCell': [chance.randint(0, 2), chance.randint(0, 2)]} if chance.random() < .5 else {}
                return {**props, **{name: 2 for name in ('gridRowSpan', 'gridColumnSpan') if chance.random() < .15}}

            for index in range(count):
                ops.append({'op': 'create', 'type': 'RECTANGLE', 'as': f'r{index}', 'parent': 'g', 'props': {'name': f'R{index}', **cell()}})
            for _ in range(chance.randint(0, 3)):
                target = f'r{chance.randrange(count)}'
                ops.append(chance.choice([{'op': 'set', 'target': target, 'props': {'opacity': .5, **cell()}}, {'op': 'move', 'target': target, 'parent': 'page'}, {'op': 'move', 'target': 'spare', 'parent': 'g'},
                                          {'op': 'set', 'target': 'g', 'props': {chance.choice(('gridRowCount', 'gridColumnCount')): chance.randint(1, 4)}}]))
            try:
                compiler.compile_document({'ops': json.loads(json.dumps(ops))})
                refused.append(None)
            except compiler.DesignOpsError as problem:
                refused.append(str(problem))
            batches.append(ops)
        script = '''const {createFakeFigma, runOps} = require('./tests/helpers/fake_design_figma.cjs');
            (async () => { const out = []; for (const ops of JSON.parse(require('fs').readFileSync(0))) out.push((await runOps(createFakeFigma(), ops)).failed); console.log(JSON.stringify(out)); })();'''
        done = subprocess.run(['node', '-e', script], input=json.dumps(batches), capture_output=True, text=True, cwd=ROOT, timeout=120, check=True)
        for ops, problem, failed in zip(batches, refused, json.loads(done.stdout), strict=True):
            self.assertEqual(problem is None, failed is None, json.dumps([ops, problem, failed]))
        self.assertGreater(min(sum(item is None for item in refused), sum(item is not None for item in refused)), 60)

    def test_compiled_documents_run_in_the_bridge(self):
        """The compiler and the bridge read the same contract; this proves it on a simulated file."""
        folder = ROOT / 'examples' / 'design-ops'
        documents = {name: json.loads((folder / f'{name}.json').read_bytes()) for name in ('settings-screen', 'prototype-flow')}
        documents['craft'] = design_craft.to_ops(design_craft.theme('#2563EB'))
        payloads = {name: compiler.compile_document(document, folder).payload for name, document in documents.items()}
        script = '''const {createFakeFigma, runOps} = require('./tests/helpers/fake_design_figma.cjs');
            (async () => { const out = {};
              for (const [name, {ops, ...rest}] of Object.entries(JSON.parse(require('fs').readFileSync(0)))) out[name] = await runOps(createFakeFigma(), ops, rest);
              console.log(JSON.stringify(out)); })();'''
        done = subprocess.run(['node', '-e', script], input=json.dumps(payloads), capture_output=True, text=True, cwd=ROOT, timeout=120, check=True)
        for name, result in json.loads(done.stdout).items():
            with self.subTest(name):
                self.assertEqual((result['status'], result['failed']), ('applied', None))
                screens = [name for row in payloads[name].get('render', []) for name in row.get('screens', [row['target']])]
                self.assertEqual([row['id'] for row in result['renders']], [result['refs'][name]['id'] for name in screens])


class CommandTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()
        self.out = self.folder / 'out'
        self.file = self.folder / 'doc.json'
        self.file.write_text(json.dumps({'ops': [{'type': 'FRAME', 'as': 'card', 'size': [2, 2]}, {'op': 'set', 'target': 'card', 'opacity': .5}]}))

    def call(self, *arguments, reply=None, stdin=None):
        """Return ``(exit code, printed JSON or text, calls to the control plane)``."""
        output, self.stderr = io.StringIO(), io.StringIO()
        effect = {'side_effect': reply} if isinstance(reply, Exception) else {'return_value': reply}
        with mock.patch.object(figma_control, 'run_dynamic_plan', **effect) as sent, contextlib.redirect_stdout(output), \
                contextlib.redirect_stderr(self.stderr), mock.patch.object(sys, 'stdin', io.TextIOWrapper(io.BytesIO(stdin or b''))):
            code = design_ops.main([str(item) for item in arguments])
        text = output.getvalue()
        return code, json.loads(text) if text.startswith('{') else text, sent.call_args_list

    def live(self, command, *arguments, reply=None):
        return self.call(command, *arguments, '--workspace', self.folder, '--file-key', 'FILE', '--page-id', '0:1', '--out-dir', self.out, reply=reply)

    def result(self, status='applied', **fields):
        return {'plan_id': 'a' * 32, 'state': 'ok', 'result': {'plan_id': 'a' * 32, 'status': status, 'refs': {'card': {'id': '1:2', 'type': 'FRAME'}}, **fields}}

    def test_check_and_compile(self):
        code, value, sent = self.call('check', self.file)
        self.assertEqual((code, value['status'], value['refs'], sent), (0, 'valid', ['card'], []))
        code, value, _ = self.call('check', '-', stdin=b'{"ops": [{"type": "FRAM"}]}')
        self.assertEqual((code, value['errors'][0]['path']), (1, 'ops[0].type'))
        self.assertEqual(self.call('check', '-', stdin=b'{')[0], 1)
        self.assertEqual(self.call('compile', self.file)[1]['ops'][0]['op'], 'create')

    def test_names_that_the_file_system_takes_for_one_get_their_own_images(self):
        rows = [{'name': unicodedata.normalize(form, '카드'), 'id': f'1:{at}', 'format': 'PNG', 'base64': base64.b64encode(png(at)).decode()} for at, form in ((2, 'NFC'), (3, 'NFD'))]
        self.assertEqual([(row['id'], Path(row['path']).name, Path(row['path']).read_bytes()) for row in design_ops._write_renders(rows, self.folder / 'images')],
                         [('1:2', '카드.png', png(2)), ('1:3', '카드-2.png', png(3))])

    def test_run_writes_images_and_prints_no_base64(self):
        nodes = [{'id': '1:2', 'parent': '0:1', 'type': 'FRAME', 'name': 'Card', 'x': 0, 'y': 0, 'w': 2, 'h': 2, 'abs': {'x': 0, 'y': 0}}]
        renders = [{'name': '../Card', 'id': '1:2', 'format': 'PNG', 'width': 2, 'height': 2, 'bytes': 9, 'base64': base64.b64encode(png()).decode()}] * 2
        code, value, sent = self.live('run', self.file, reply=self.result(renders=renders, inspect={'nodes': nodes}, timing={'apply_ms': 3}))
        self.assertEqual((code, value['status'], value['timing']), (0, 'applied', {'apply_ms': 3}))
        self.assertNotIn('base64', json.dumps(value))
        paths = [Path(row['path']) for row in value['renders']]
        self.assertEqual({path.parent for path in paths}, {self.out})
        self.assertEqual(len(set(paths)), 2)
        for path in paths:
            self.assertEqual(path.read_bytes(), png())
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.out.stat().st_mode & 0o777, 0o700)
        self.assertIn('findings', value['lint'])
        self.assertEqual(sent[0].kwargs['kind'], 'design-ops')
        self.assertEqual((sent[0].kwargs['file_key'], sent[0].kwargs['page_id']), ('FILE', '0:1'))

    def test_a_folder_that_cannot_hold_the_results_is_refused_before_figma_gets_the_batch(self):
        taken, locked, real, link = (self.folder / name for name in ('taken', 'locked', 'real', 'link'))
        taken.write_text('a file')
        locked.mkdir(mode=0o500)
        real.mkdir()
        link.symlink_to(real)
        for folder in (taken, taken / 'out', link / 'out', *([locked, locked / 'out'] if os.geteuid() else [])):
            with self.subTest(folder):
                self.out = folder
                code, value, sent = self.live('run', self.file, reply=self.result())
                self.assertEqual((code, value['status'], value['errors'][0]['path'], sent), (1, 'invalid', '--out-dir', []))
                self.assertEqual(self.live('look', '--reconcile', 'a' * 32, reply=self.result('looked'))[0], 0, 'a read without files needs no folder')

    def test_an_applied_batch_stays_applied_when_a_result_file_cannot_be_written(self):
        renders = [{'name': 'Card', 'id': '1:2', 'format': 'PNG', 'width': 2, 'height': 2, 'bytes': 9, 'base64': base64.b64encode(png()).decode()}]
        reply = self.result(renders=renders, scope='edit', reused=['card'], lists={'pages': []}, inspect={'nodes': [{'id': '1:2'}]}, mismatches=[{'path': 'opacity'}])
        with mock.patch.object(design_ops.private_io, 'atomic_write', side_effect=OSError(28, 'No space left on device')):
            code, value, _ = self.live('run', self.file, '--no-lint', reply=reply)
        self.assertEqual((code, value['status'], value['plan_id'], value['refs']['card']['id']), (0, 'applied', 'a' * 32, '1:2'))
        self.assertEqual(value['mismatches'], [{'path': 'opacity'}])
        self.assertIn('No space left', value['output_error'])
        self.assertIn('Do not run', value['output_error'])
        self.assertIn('look --render', value['completion']['before_done'][-1])
        self.assertFalse({'renders', 'all_refs', 'lists', 'inspect'} & set(value))
        with mock.patch.object(design_ops.private_io, 'atomic_write', side_effect=OSError(28, 'No space left on device')):
            code, value, _ = self.live('look', '--node', '1:2', '--no-lint', reply=self.result('looked', renders=renders))
        self.assertEqual((code, value['status']), (1, 'looked'))
        self.assertNotIn('Do not run', value['output_error'])

    def test_a_small_edit_ends_with_its_picture_and_a_screen_with_the_handoff_check(self):
        render = [{'name': 'Go', 'id': '1:2', 'format': 'PNG', 'width': 2, 'height': 2, 'bytes': 9, 'base64': base64.b64encode(png()).decode()}]
        steps = lambda **more: self.live('run', self.file, reply=self.result(**more))[1]['completion']['before_done']
        self.assertEqual(steps(scope='edit', renders=render), ['open the PNG and look at the change'])
        self.assertEqual(steps(scope='edit', mismatches=[{'path': 'opacity'}]), ['correct the values under mismatches', 'open a PNG of the changed layer (look --render) and look at the change'])
        self.assertIn('native handoff check', steps(scope='screen', renders=render)[-1])
        failed = {'index': 0, 'op': 'set', 'code': 'figma-error', 'message': 'no', 'target': 'card'}
        self.assertNotIn('completion', self.live('run', self.file, reply=self.result('rolled-back', failed=failed))[1])

    def test_a_failure_names_the_place_in_the_document(self):
        failed = {'index': 1, 'op': 'set', 'code': 'figma-error', 'message': 'no', 'target': 'card'}
        code, value, _ = self.live('run', self.file, reply=self.result('rolled-back', failed=failed, safe_to_retry=True, rollback={'restored': 1}))
        self.assertEqual((code, value['failed']['at'], value['safe_to_retry']), (2, 'ops[1]', True))
        self.assertNotIn('next', value)
        self.file.write_text(json.dumps({'ops': [{'type': 'FRAME', 'children': [{'text': 'a'}, {'text': 'b'}]}, {'op': 'set', 'target': '9:1', 'opacity': 1}, {'op': 'set', 'target': '9:2', 'opacity': 1}]}))
        warnings = [{'code': 'unknown-ref', 'target': '9:2', 'message': 'ops[4] set: Node "9:2" was not found'}, {'code': 'note', 'target': None, 'message': 'ops[9] is not in the document'}]
        rollback = {'strategy': 'journal', 'conflicts': [{'target': None, 'what': 'undo', 'message': 'what they did stays: ops[1] create, ops[3] set'}]}
        value = self.live('run', self.file, reply=self.result('rollback-conflict', failed={**failed, 'index': 3}, warnings=warnings, rollback=rollback))[1]
        self.assertEqual([row['message'] for row in value['warnings']], ['ops[2] set: Node "9:2" was not found', 'ops[9] is not in the document'])
        self.assertEqual(value['rollback']['conflicts'][0]['message'], 'what they did stays: ops[0].children[0] create, ops[1] set')

    def test_a_lost_answer_prints_the_command_that_reads_the_outcome(self):
        code, value, _ = self.live('run', self.file, reply={'plan_id': 'b' * 32, 'state': 'uncertain', 'result': None, 'error': 'timed out'})
        self.assertEqual((code, value['status']), (2, 'uncertain'))
        self.assertIn('--reconcile ' + 'b' * 32, value['next'])
        blocked = figma_control.ControlDiagnostic('Previous mutation remains uncertain. {"reconcile":"' + 'c' * 32 + '"}')
        code, value, _ = self.live('run', self.file, reply=blocked)
        self.assertEqual(code, 2)
        self.assertIn('--reconcile ' + 'c' * 32, value['next'])
        self.assertIn('python3 -B ', value['next'])
        self.assertNotIn('if_that_page_was_deleted', value)
        entry = {'c' * 32: {'operation': 'dynamic-plan:design-ops', 'page_id': '7:7', 'expires_at': 0}}
        code, value, _ = self.live('run', self.file, reply=figma_control.ControlDiagnostic(figma_control._uncertain_plan_message(entry)))
        self.assertIn('--page-id 7:7 --reconcile', value['next'], 'the batch ran on another page, and its receipt is there')
        self.assertIn('--list pages', value['if_that_page_was_deleted'])

    def test_the_repairs_of_the_lint_go_to_a_document(self):
        node = {'id': '1:2', 'parent': '0:1', 'type': 'TEXT', 'name': 'Note', 'x': 0, 'y': 0, 'w': 90, 'h': 12, 'abs': {'x': 0, 'y': 0},
                'text': {'characters': 'Small print', 'segments': [{'start': 0, 'end': 11, 'fontSize': 9, 'fills': []}]}}
        target = self.folder / 'fix.json'
        _, value, _ = self.live('look', '--node', '1:2', '--fix-out', target, reply=self.result('looked', inspect={'nodes': [node]}))
        self.assertIn('1 fixes written', value['lint']['fixes'])
        self.assertEqual(self.call('check', target)[0], 0)
        _, value, _ = self.live('look', '--node', '1:2', '--fix-out', self.folder / 'missing/fix.json', reply=self.result('looked', inspect={'nodes': [node]}))
        self.assertTrue(value['lint'].get('findings'), value['lint'])
        self.assertIn('the fixes were not written', value['lint']['fixes'])

    def test_a_plan_with_fewer_modes_gets_the_option_that_helps(self):
        failed = {'index': 0, 'op': 'collection-create', 'code': 'figma-error', 'message': 'in addMode: Limited to 1 modes only'}
        self.assertIn('--single-mode', self.live('run', self.file, reply=self.result('rolled-back', failed=failed))[1]['hint'])

    def test_a_file_without_dev_mode_gets_the_reason(self):
        failed = {'index': 0, 'op': 'dev-resource-add', 'code': 'figma-error', 'message': 'unable to fetch related links Error: XHR for "related_links" failed with status 403'}
        self.assertIn('Dev Mode', self.live('run', self.file, reply=self.result('rolled-back', failed=failed))[1]['hint'])

    def test_dry_run(self):
        code, _, sent = self.live('run', self.file, '--dry-run', reply=self.result('checked'))
        self.assertEqual(code, 0)
        self.assertTrue(sent[0].kwargs['payload']['dryRun'])
        self.assertNotIn('render', sent[0].kwargs['payload'])

    def test_look(self):
        code, _, sent = self.live('look', '--node', '1:2', '--depth', 1, '--list', 'styles,fonts:Inter', reply=self.result('looked', lists={'styles': []}))
        self.assertEqual(code, 0)
        payload = sent[0].kwargs['payload']
        self.assertEqual(payload, {'render': [{'target': '1:2', 'format': 'PNG'}], 'inspect': {'targets': ['1:2'], 'depth': 1}, 'list': ['styles', 'fonts:Inter', 'variables']})
        dynamic_plan._validate_design_look(payload)
        code, value, sent = self.live('look', '--list', 'stlyes')
        self.assertEqual((code, sent), (1, []))
        self.assertIn("did you mean 'styles'", value['errors'][0]['message'])
        self.assertEqual(self.live('look')[0], 1)

    def test_look_lints_with_the_variables_of_the_file_and_does_not_print_them(self):
        nodes = [{'id': '1:2', 'parent': '0:1', 'type': 'FRAME', 'name': 'Card', 'x': 0, 'y': 0, 'w': 2, 'h': 2, 'abs': {'x': 0, 'y': 0}}]
        reply = self.result('looked', inspect={'nodes': nodes}, lists={'styles': [], 'variables': [{'name': 'space/4'}]})
        with mock.patch('design_lint.lint_snapshot', return_value={'findings': []}) as lint:
            _, value, _ = self.live('look', '--node', '1:2', '--list', 'styles', reply=reply)
        self.assertEqual(lint.call_args.args[0]['lists']['variables'], [{'name': 'space/4'}])
        self.assertNotIn('space/4', json.dumps(value))
        self.assertNotIn('list', self.live('look', '--node', '1:2', '--no-lint', reply=self.result('looked'))[2][0].kwargs['payload'])

    def test_outline(self):
        rows = [{'id': '1:2', 'depth': 0, 'type': 'FRAME', 'name': 'Card', 'w': 2, 'h': 2}]
        code, _, sent = self.live('look', '--outline', '--depth', 2, reply=self.result('looked', inspect={'outline': rows}))
        self.assertEqual((code, sent[0].kwargs['payload']), (0, {'inspect': {'targets': ['page'], 'depth': 2, 'outline': True}}))
        dynamic_plan._validate_design_look(sent[0].kwargs['payload'])
        code, _, sent = self.live('look', '--outline', 'selection', reply=self.result('looked', inspect={'outline': rows}))
        self.assertEqual(sent[0].kwargs['payload']['inspect']['targets'], ['selection'])
        self.assertEqual(self.live('look', '--outline', '--node', '1:2')[0], 1)

    def test_catalog_names_every_operation_and_property(self):
        text = self.call('catalog')[1]
        for name in [*contract()['ops'], *contract()['props']]:
            self.assertIn(name, text)
        for name in [*contract()['ops'], *contract()['props'], *contract()['styleProps'], *contract()['textRangeProps'], *contract()['excludedProps'], 'Paint', 'padding']:
            with self.subTest(name):
                self.assertEqual(self.call('catalog', name)[0], 0)
        self.assertEqual(self.call('catalog', 'fnt')[0], 1)
        for name in ('FRAME', 'SVG', 'INSTANCE', 'PAGE', 'RECTANGLE', 'key', 'animate', 'grid'):
            with self.subTest(name):
                code, text = self.call('catalog', name)[:2]
                self.assertEqual((code, '{' in text), (0, True))

    def test_every_catalog_answer_has_an_example_that_works(self):
        for name, row in catalog()['topics'].items():
            with self.subTest(name):
                self.assertTrue(build({'as': 'x', **row['example']} if 'op' not in row['example'] else row['example']))
        for name, spec in {**contract()['styleProps'], **contract()['props']}.items():
            example = design_ops.property_example(name, spec)
            with self.subTest(name):
                self.assertIsNotNone(example)
                if name not in contract()['props']:
                    build({'op': 'style-set', 'style': 'A', 'props': {name: example}})
                else:
                    build({'op': 'set', 'target': '1:2', 'props': {name: example}})

    def test_long_results_go_to_files_and_what_needs_an_answer_comes_first(self):
        refs = {**{f'kit.part-{index}': {'id': f'1:{index}', 'type': 'TEXT'} for index in range(400)}, 'card': {'id': '2:1', 'type': 'FRAME'}}
        code, value, _ = self.live('run', self.file, reply=self.result(refs=refs, reused=[*refs], warnings=[{'code': 'x', 'target': None, 'message': 'y'}]))
        self.assertEqual((code, value['refs'], value['reused'], value['all_refs']['refs']), (0, {'card': refs['card']}, 401, 401))
        self.assertLess(len(json.dumps(value)), 2000)
        self.assertLess(list(value).index('warnings'), list(value).index('refs'))
        self.assertEqual(json.loads(Path(value['all_refs']['path']).read_text()), {'refs': refs, 'reused': [*refs]})
        color, alias = {'r': 1, 'g': 1, 'b': 1, 'a': .5}, {'type': 'VARIABLE_ALIAS', 'id': 'V:1'}
        lists = {'variables': [{'id': 'C:1', 'name': 'Color', 'modes': [], 'variables': [{'id': 'V:1', 'name': 'white', 'type': 'COLOR', 'values': {'Light': color, 'Dark': {**color, 'a': 1}}, 'scopes': []},
                                                                                        {'id': 'V:2', 'name': 'bg', 'type': 'COLOR', 'values': {'Light': alias, 'Dark': alias}, 'scopes': []}]}],
                 'styles': [{'id': 'S:1', 'name': 'Body', 'kind': 'TEXT', 'fontName': {'family': 'Inter', 'style': 'Regular'}, 'fontSize': 16, 'lineHeight': {'unit': 'PIXELS', 'value': 24}},
                            {'id': 'S:2', 'name': 'Red', 'kind': 'PAINT', 'paints': [{'type': 'SOLID', 'color': {'r': 1, 'g': 0, 'b': 0}}]}]}
        library = [{'library': 'Brand', 'name': 'Tokens', 'key': 'c', 'variables': [{'name': 'space/16', 'type': 'FLOAT', 'key': 'a' * 40}]}]
        value = self.live('look', '--list', 'library-variables', reply=self.result('looked', lists={'library-variables': library}))[1]['lists']
        self.assertEqual(value['library-variables'], ['Brand / Tokens/space/16: FLOAT key:' + 'a' * 40])
        value = self.live('look', '--list', 'variables,styles', reply=self.result('looked', lists=lists))[1]['lists']
        self.assertEqual(value['variables'], ['Color/white: Light #FFFFFF80, Dark #FFFFFF', 'Color/bg: -> Color/white'])
        self.assertEqual(value['styles'], ['TEXT Body: Inter Regular 16/24', 'PAINT Red: #FF0000'])
        self.assertEqual(json.loads(Path(value['path']).read_text()), lists)

    def test_lists_are_one_line_per_item_and_stop_at_a_limit(self):
        parts = [{'id': f'1:{index}', 'type': 'COMPONENT', 'name': f'Part {index}', 'w': 24, 'h': 24} for index in range(design_ops.MAX_ROWS + 2)]
        parts[0].update(page='Kit', props={'Item #1#1:2': {}, 'Icon#1:3': {}, 'Size #1': {}})
        lists = {'variables': [{'id': 'C:1', 'name': 'Empty', 'modes': [], 'variables': []}, {'id': 'C:2', 'name': 'Size', 'modes': [], 'variables': [{'id': 'V:1', 'name': 's', 'values': {'One': 4}}]}],
                 'not-imported': [{'id': '4:5', 'element_id': 'el-7', 'w': 40, 'h': 20.5, 'screen': {'id': '4:1', 'name': 'Home'}, 'reason': 'embedded page (iframe)'}],
                 'all-components': parts, 'pages': [{'id': '0:1', 'name': 'First'}],
                 'styles': [{'name': 'Lift', 'kind': 'EFFECT', 'effects': [{'type': 'DROP_SHADOW'}]}, {'name': 'None', 'kind': 'GRID'},
                            {'name': 'Big', 'kind': 'TEXT', 'fontName': {'family': 'Inter', 'style': 'Bold'}, 'fontSize': 30, 'lineHeight': {'unit': 'PERCENT', 'value': 120}}]}
        value = self.live('look', '--list', 'pages', reply=self.result('looked', lists=lists))[1]['lists']
        self.assertEqual(value['variables'], ['Empty: no variables', 'Size/s: 4'])
        self.assertEqual(value['all-components'][:2], ['1:0 COMPONENT "Part 0" 24x24 on Kit (Item #1, Icon, Size #1)', '1:1 COMPONENT "Part 1" 24x24'])
        self.assertEqual(value['not-imported'], ['4:5 el-7 40x20.5 in "Home": embedded page (iframe)'])
        self.assertEqual(value['all-components'][-1], '... 2 more in the file')
        self.assertEqual((value['pages'], value['styles']), ([{'id': '0:1', 'name': 'First'}], ['EFFECT Lift: drop_shadow', 'GRID None', 'TEXT Big: Inter Bold 30/120%']))

    def test_a_reply_says_what_it_left_out(self):
        nodes = [{'id': '1:2', 'parent': '0:1', 'type': 'FRAME', 'name': 'Card', 'x': 0, 'y': 0, 'w': 2, 'h': 2, 'abs': {'x': 0, 'y': 0}}]
        many = {'findings': [{'rule': 'x'}] * (design_ops.MAX_FINDINGS + 3)}
        reply = self.result('looked', inspect={'nodes': nodes, 'outline': [{'id': '1:2', 'depth': 0, 'type': 'FRAME', 'name': 'Card', 'w': 2, 'h': 2}], 'truncated': True})
        with mock.patch('design_lint.lint_snapshot', return_value=many):
            value = self.live('look', '--node', '1:2', reply=reply)[1]
        self.assertEqual((len(value['lint']['findings']), value['lint']['more'], value['truncated'], value['inspect']['truncated']), (design_ops.MAX_FINDINGS, 3, True, True))
        with mock.patch('design_lint.lint_snapshot', side_effect=KeyError('abs')):
            value = self.live('look', '--node', '1:2', reply=reply)[1]
        self.assertEqual((value['status'], value['lint']), ('looked', {'error': "the lint did not run: KeyError: 'abs'"}))
        self.assertNotIn('lint', self.live('look', '--node', '1:2', '--no-lint', reply=reply)[1])

    def test_a_batch_that_figma_never_took_can_run_again(self):
        for state in ('expired', 'pending'):
            code, value, _ = self.live('run', self.file, reply={'plan_id': 'b' * 32, 'state': state, 'result': None, 'page_deleted': ['c' * 32]})
            self.assertEqual((code, value['cleared']['plans']), (2, ['c' * 32]))
            self.assertIn('nothing changed', value['next'])
        # The error of a dry run that Figma did take says what to do; "never took the batch" would be wrong.
        value = self.live('run', self.file, '--dry-run', reply={'state': 'expired', 'phases': ['queued', 'claimed'], 'result': None, 'error': 'Figma picked it up'})[1]
        self.assertEqual((value['status'], value['error'], value.get('next')), ('expired', 'Figma picked it up', None))
        self.assertNotIn('next', self.live('run', self.file, reply={'state': 'failed'})[1])
        self.assertEqual(self.live('look', '--list', 'pages', reply=ValueError('no session'))[:2], (2, {'status': 'no-result', 'error': 'no session'}))

    def test_a_theme_and_warnings_go_with_the_document(self):
        theme = {'surface': 'product', 'platform': 'ios', 'modes': ['Light']}
        (self.folder / 'theme.json').write_text(json.dumps(theme))
        self.file.write_text(json.dumps({'theme': 'theme.json', 'ops': [{'type': 'FRAME', 'as': 'card', 'size': [2, 2], 'layoutGrids': [{'pattern': 'COLUMNS', 'alignment': 'STRETCH', 'gutterSize': 8, 'count': 4, 'sectionSize': 9}]}]}))
        reply = self.result(inspect={'nodes': [{'id': '1:2'}]})
        with mock.patch('design_lint.lint_snapshot', return_value={}) as lint:
            self.live('run', self.file, reply=reply)
            self.assertIn('warning: ops[0].props.layoutGrids[0].sectionSize: has no effect', self.stderr.getvalue())
            self.live('run', self.file, '--profile', 'marketing', reply=reply)
        self.assertEqual([call.kwargs['profile'] for call in lint.call_args_list], [{'surface': 'product', 'platform': 'ios'}, 'marketing'])
        self.assertEqual(lint.call_args.kwargs['theme'], theme)

    def test_compile_can_write_a_file(self):
        target = self.folder / 'payload.json'
        self.assertEqual(self.call('compile', self.file, '--out', target)[:2], (0, f'{target}\n'))
        self.assertEqual(json.loads(target.read_text())['ops'][0]['op'], 'create')
        self.file.write_text(json.dumps({'ops': [{'type': 'FRAME', 'layoutGrids': [{'pattern': 'COLUMNS', 'alignment': 'STRETCH', 'gutterSize': 8, 'count': 4, 'sectionSize': 9}]}]}))
        self.assertEqual(self.call('compile', self.file)[0], 0)
        self.assertIn('warning: ops[0]', self.stderr.getvalue())

    def test_catalog_of_one_group(self):
        for group in catalog()['groups']:
            code, text, _ = self.call('catalog', '--group', group['id'])
            self.assertEqual(code, 0)
            for name in [*group['ops'], *group['props']]:
                self.assertIn(name, text)
            for row in catalog()['uiOnly']:
                self.assertEqual(f"not possible: {row['feature']}" in text, row['group'] == group['id'])

    def test_only_the_outer_names_are_printed_when_there_are_many(self):
        self.assertEqual(design_ops._own_names(['kit/input', 'icon/eye', 'auto/x', 'card', 'card/title', 'card.icon']), ['card', 'card/title', 'card.icon'])
        self.assertEqual(design_ops._own_names(['screen', *(f'screen/{index}te' for index in range(60)), 'toast.text']), ['screen', 'toast.text'])

    def test_half_an_emoji_does_not_stop_the_output(self):
        rows = [{'id': '1:2', 'depth': 0, 'type': 'TEXT', 'name': 'A\ud83d', 'text': 'cut \ud83d'}]
        code, value, _ = self.live('look', '--outline', reply=self.result('looked', inspect={'outline': rows}))
        self.assertEqual((code, len(value['outline'])), (0, 1))


if __name__ == '__main__':
    unittest.main()
