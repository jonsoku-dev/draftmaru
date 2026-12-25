"""What a design-ops document is refused for: one row per rule, with the place and the words of the message."""
import base64
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))

import design_craft
import design_ops_compile as compiler
import design_ops_types as types

KEY = 'key:' + '0123456789' * 4
FRAME = {'type': 'FRAME', 'as': 'a'}
TEXT = {'type': 'TEXT', 'text': 'Hello', 'as': 't'}
COMPONENT = {'type': 'COMPONENT', 'as': 'c'}
COLLECTION = {'op': 'collection-create', 'name': 'C', 'modes': ['Light', 'Dark'], 'as': 'col'}
STYLE = {'op': 'style-create', 'kind': 'TEXT', 'name': 'Body', 'as': 'body'}


def compile_ops(*ops, **document):
    return compiler.compile_document({'ops': json.loads(json.dumps(ops)), **document})


def frame(**props):
    return ({'type': 'FRAME', **props},)


def child(outer, **inner):
    return ({'type': 'FRAME', **outer, 'children': [{'type': 'RECTANGLE', **inner}]},)


def on(target, op, **fields):
    return {'op': op, 'target': target, **fields}


class RefusalTest(unittest.TestCase):
    def problems(self, *ops, **document):
        with self.assertRaises(compiler.DesignOpsError) as caught:
            compile_ops(*ops, **document)
        return [(row['path'], row['message']) for row in caught.exception.errors]

    def table(self, rows):
        """Each row is (path, words, operations): one problem, there, saying this."""
        for path, words, ops in rows:
            with self.subTest(path=path, words=words):
                found = self.problems(*ops)
                self.assertEqual([row[0] for row in found], [path], found)
                self.assertIn(words, found[0][1])

    def warned(self, code, path, *ops):
        self.assertEqual([(row['code'], row['path']) for row in compile_ops(*ops).warnings], [(code, path)])

    # Values --------------------------------------------------------------------------------------------

    def test_references_to_styles_variables_and_names(self):
        variable = {'op': 'variable-create', 'collection': KEY, 'name': 'x', 'type': 'FLOAT'}
        self.table((
            ('ops[0].collection', 'collection-extend', [variable]),
            ('ops[0].props.fillStyle', '40-digit', frame(fillStyle='key:abc')),
            ('ops[0].props.fillStyle', 'needs {"$style": "Name"}', frame(fillStyle=3)),
            ('ops[1].props.fillStyle', 'is a TEXT style; this needs a PAINT style', [STYLE, *frame(fillStyle='body')]),
            ('ops[1].props.fillStyle', "'a' is a node", [FRAME, *frame(fillStyle='a')]),
            ('ops[0].props.reactions[0].actions[0].destinationId', "unknown name \"nowhere\"", frame(reactions={'to': 'nowhere'})),
            ('ops[0].target', 'takes a plain string: "a"', [on({'$ref': 'a'}, 'set', opacity=1)]),
            ('ops[0].target', 'needs a node id', [on(7, 'set', opacity=1)]),
            ('ops[0].style', 'needs the name, id', [{'op': 'style-delete', 'style': ''}]),
            ('ops[1].values.Label', "'col' is a collection; this needs a style", [COLLECTION, on('1:2', 'instance-props', values={'Label': {'$style': 'col'}})]),
            ('ops[0].props.modes.VariableCollectionId:1:2', 'needs a mode name or null', frame(modes={'VariableCollectionId:1:2': 3})),
            ('ops[0].props.modes', 'needs {"Collection": "Mode" | null}', frame(modes={})),
        ))

    def test_bindings(self):
        size = {'$var': 'Size/a'}
        self.table((
            ('ops[0].props.bind', 'needs {"field"', frame(bind={})),
            ('ops[0].props.bind.opacty', "did you mean 'opacity'", frame(bind={'opacty': size})),
            ('ops[0].props.bind.opacity', 'or null', frame(bind={'opacity': 'Size/a'})),
        ))
        self.assertEqual(compile_ops(on('1:2', 'set', props={'bind': {'opacity': None}})).payload['ops'][0]['props'], {'bind': {'opacity': None}})

    def test_values_that_the_typings_allow_and_figma_refuses(self):
        def network(**value):
            return ({'type': 'VECTOR', 'vectorNetwork': {'vertices': [{'x': 0, 'y': 0}] * 2, 'segments': [{'start': 0, 'end': 1}], **value}},)

        def path(data):
            return ({'type': 'VECTOR', 'vectorPaths': [{'windingRule': 'NONZERO', 'data': data}]},)

        gradient = {'linear': ['#000', '#fff']}
        self.table((
            ('ops[0].props.name', 'cannot be empty', frame(name='')),
            ('ops[0].props.opacity', 'cannot be null', frame(opacity=None)),
            ('ops[0].props.visible', 'needs a boolean', frame(visible='yes')),
            ('ops[0].props.vectorNetwork.regions[0].loops', 'segment 4 does not exist; there are 1', network(regions=[{'windingRule': 'NONZERO', 'loops': [[0, 4]]}])),
            ('ops[0].props.vectorPaths[0].data', 'L needs 2 numbers', path('M 0 0 L 4')),
            ('ops[0].props.vectorPaths[0].data', 'must start with M', path('L 0 0')),
            ('ops[0].props.annotations[0]', 'either label or labelMarkdown', frame(annotations=[{'label': 'a', 'labelMarkdown': 'b'}])),
            ('ops[0].props.annotations[0]', 'needs label, labelMarkdown or properties', frame(annotations=[{}])),
            ('ops[0].props.documentationLinks', 'keeps one', [{**COMPONENT, 'documentationLinks': [{'uri': 'https://example.com/a'}, {'uri': 'https://example.com/b'}]}]),
            ('ops[0].props.documentationLinks[0].uri', 'absolute http(s)', [{**COMPONENT, 'documentationLinks': [{'uri': 'docs/a'}]}]),
            ('ops[0].props.gridColumnSizes[0]', "a FIXED track needs 'value'", frame(layout='grid', w=9, h=9, gridColumnSizes=[{'type': 'FIXED'}])),
            ('ops[0].props.prototypeBackgrounds', 'one solid colour', [{'type': 'PAGE', 'as': 'p', 'prototypeBackgrounds': [gradient]}]),
            ('ops[0].props.backgrounds', 'one solid colour', [{'type': 'PAGE', 'as': 'p', 'backgrounds': ['#fff', '#000']}]),
            ('ops[0].props.relativeTransform', 'cannot scale', frame(relativeTransform=[[2, 0, 0], [0, 1, 0]])),
            ('ops[0].props.fills[0].rotation', 'multiple of 90', frame(fills=[{'type': 'IMAGE', 'scaleMode': 'TILE', 'imageHash': None, 'rotation': 45}])),
            ('ops[0].props.reactions[0].actions[0].transition', 'SCROLL_ANIMATE or null', frame(reactions={'to': '1:2', 'navigation': 'scroll', 'animate': 'dissolve'})),
            ('ops[0].props.reactions[0].action', 'deprecated', frame(reactions=[{'trigger': None, 'action': {'type': 'BACK'}, 'actions': [{'type': 'BACK'}]}])),
        ))
        self.assertIn(('ops[0].props.vectorPaths[0].data', 'expected string, got 4'), self.problems(*path(4)))
        self.assertIn('ops[0].props.reactions[0].actions[0]', dict(self.problems(*frame(reactions=[{'trigger': None, 'actions': [3]}]))))
        slow = {'type': 'NODE', 'destinationId': '1:2', 'navigation': 'NAVIGATE', 'transition': {'type': 'DISSOLVE', 'duration': 300, 'easing': {'type': 'LINEAR'}}}
        self.warned('long-transition', 'ops[0].props.reactions[0].actions[0].transition.duration', *frame(reactions=[{'trigger': {'type': 'ON_CLICK'}, 'actions': [slow]}]))

    def test_a_value_of_the_wrong_type_is_reported_with_the_other_problems(self):
        image = {'type': 'IMAGE', 'scaleMode': 'FILL', 'imageHash': 'abc', 'rotation': '90'}
        found = self.problems(*frame(fills=[image], reactions=[{'trigger': {'type': 'ON_CLICK'}, 'actions': 5}]), render=[{'target': '1:2', 'format': ['PNG']}])
        self.assertEqual(sorted(path for path, _ in found), ['ops[0].props.fills[0].rotation', 'ops[0].props.reactions[0].actions', 'render[0].format'], found)

    def test_layout_rules(self):
        grid = {'layout': 'grid', 'w': 300, 'h': 300, 'gridColumnCount': 2}
        stroke = {'type': 'VECTOR', 'complexStrokeProperties': {'type': 'DYNAMIC', 'frequency': 1, 'wiggle': 1, 'smoothen': 1},
                  'variableWidthStrokeProperties': {'widthProfile': 'CUSTOM', 'variableWidthPoints': [{'position': 0, 'width': 1}]}}
        self.table((
            ('ops[1].props.layoutMode', 'a slot cannot use GRID', [COMPONENT, on('c', 'slot-create', **{'as': 's'}, props={'layout': 'grid'})]),
            ('ops[0].props.gridRowCount', 'needs auto layout; add "layout": "grid"', frame(gridRowCount=2)),
            ('ops[0].props.gridRowCount', 'needs "layout": "grid"', frame(layout='row', gridRowCount=2)),
            ('ops[0].props.itemSpacing', 'use gridRowGap', frame(**grid, itemSpacing=4)),
            ('ops[0].props.gridRowCount', 'while gridAutoTracks is ROWS', frame(**grid, gridAutoTracks='ROWS', gridRowCount=2)),
            ('ops[0].props.width', 'conflicts with layoutSizingHorizontal HUG', frame(layout='row', width=20, layoutSizingHorizontal='HUG')),
            ('ops[0].children[0].props.minWidth', 'only on auto-layout frames', child({}, minWidth=4)),
            ('ops[0].props.variableWidthStrokeProperties', 'DYNAMIC', [stroke]),
            ('ops[0].children[0].props.devStatus', 'directly under a page or section', ({'type': 'FRAME', 'children': [{'type': 'FRAME', 'devStatus': {'type': 'COMPLETED'}}]},)),
            ('ops[0].props.maxLines', 'needs "textTruncation": "ENDING"', [{**TEXT, 'maxLines': 2, 'textTruncation': 'DISABLED'}]),
            ('ops[0].children[0].props.gridCell', 'ROW_AUTO_FLOW', child({**grid, 'gridItemsPositioning': 'ROW_AUTO_FLOW'}, gridCell=[0, 0])),
            ('ops[0].children[0].props.gridCell', 'counted from 0', child(grid, gridCell=[-1, 0])),
            ('ops[0].children[0].props.gridColumnSpan', 'needs a number', child(grid, gridColumnSpan='two')),
        ))
        self.warned('unused-constraints', 'ops[0].children[0].props.constraints',
                    *child({'layout': 'row'}, constraints={'horizontal': 'MIN', 'vertical': 'MIN'}))
        placed = compile_ops(*child(grid, gridChildHorizontalAlign='CENTER')).payload['ops'][1]['props']
        self.assertEqual(placed, {'gridChildHorizontalAlign': 'CENTER'}, 'an alignment takes no cell')

    # Operations ----------------------------------------------------------------------------------------

    def test_fields_that_every_operation_shares(self):
        many = [f'1:{index}' for index in range(compiler.LIMITS['maxTargetsPerOp'] + 1)]
        self.table((
            ('ops[0]', "'move' needs parent", [on('1:2', 'move')]),
            ('ops[0]', 'takes only one of target and targets', [on('1:2', 'delete', targets=['1:3'])]),
            ('ops[0].index', 'whole number of at least 0', [on('1:2', 'move', parent='1:3', index=-1)]),
            ('ops[0].title', 'needs a non-empty string', [{'op': 'version-save', 'title': ' '}]),
            ('ops[0].description', 'needs a string', [{'op': 'version-save', 'title': 'v1', 'description': 3}]),
            ('ops[0].locked', 'needs true or false', [on('1:2', 'aspect-lock', locked=1)]),
            ('ops[1].key', 'is used twice', [{**FRAME, 'key': 'k'}, {'type': 'FRAME', 'key': 'k'}]),
            ('ops[0].targets', 'needs a non-empty list', [{'op': 'delete', 'targets': []}]),
            ('ops[0].targets', f'the limit is {len(many) - 1}', [{'op': 'delete', 'targets': many}]),
            ('ops[0].targets', 'the same layer twice', [{'op': 'select', 'targets': ['1:2', '1:2']}]),
            ('ops[0].url', 'absolute http(s)', [on('1:2', 'dev-resource-add', url='example')]),
        ))
        self.assertEqual(compile_ops(on(None, 'thumbnail')).payload['ops'], [{'op': 'thumbnail', 'target': None}], 'null clears the thumbnail')
        self.assertEqual(compile_ops({'op': 'select', 'targets': []}).payload['ops'], [{'op': 'select', 'targets': []}], 'an empty list clears the selection')
        note = {'op': 'data-set', 'target': 'body', 'namespace': 'acme', 'key': 'k', 'value': 'v'}
        self.assertEqual(compile_ops(STYLE, note).payload['ops'][1], note)

    def test_after_forty_problems_the_check_stops(self):
        self.assertEqual(len(self.problems(*frame(opacity=2) * 60)), 41)

    def test_what_a_parent_can_hold(self):
        pair = [{'type': 'COMPONENT', 'as': name, 'name': f'S={name}'} for name in 'mn']
        group = {'op': 'variants', 'targets': ['m', 'n'], 'as': 'set'}
        self.table((
            ('ops[1].parent', 'RECTANGLE cannot hold children', [{'type': 'RECTANGLE', 'as': 'r'}, {'type': 'FRAME', 'parent': 'r'}]),
            ('ops[0].children[0].parent', 'a SECTION can only be inside', ({'type': 'FRAME', 'children': [{'type': 'SECTION'}]},)),
            ('ops[0].parent', 'a page has no parent', [{'type': 'PAGE', 'as': 'p', 'parent': 'page'}]),
            ('ops[3].parent', 'holds only components', [*pair, group, {'type': 'FRAME', 'parent': 'set'}]),
            ('ops[0].children[0].children[0].parent', 'cannot be inside a COMPONENT', ({**COMPONENT, 'children': [{'type': 'FRAME', 'children': [{'type': 'COMPONENT'}]}]},)),
            ('ops[1].target', 'is inside a COMPONENT', ({**COMPONENT, 'children': [FRAME]}, on('a', 'component-from', **{'as': 'x'}))),
            ('ops[1].parent', 'cannot move into itself', ({**FRAME, 'children': [{'type': 'FRAME', 'as': 'b'}]}, on('a', 'move', parent='b'))),
            ('ops[1].parent', 'sealed', ({'type': 'INSTANCE', 'component': '1:2', 'as': 'i'}, on('1:3', 'move', parent='i'))),
            ('ops[2].before', "'x' is not a child of 'a'", [FRAME, {'type': 'FRAME', 'as': 'b', 'children': [{'type': 'FRAME', 'as': 'x'}]}, on('1:3', 'move', parent='a', before='x')]),
            ('ops[1].before', 'names a layer that moves', [{**FRAME, 'children': [{'type': 'FRAME', 'as': 'b'}, {'type': 'FRAME', 'as': 'c'}]}, {'op': 'move', 'targets': ['b', 'c'], 'parent': 'a', 'before': 'b'}]),
            ('ops[0]', 'takes only one of index, before and after', [on('1:3', 'move', parent='1:2', index=0, after='1:4')]),
            ('ops[0].after', 'names the page that moves', [on('0:2', 'page-move', after='0:2')]),
            ('ops[0]', "the plan's own page", [on('page', 'delete')]),
        ))

    def test_create_takes_the_fields_of_its_type(self):
        svg = {'type': 'SVG'}
        curve = [{'type': 'ELLIPSE', 'as': 'e'}, {'type': 'TEXT_PATH', 'text': 'x', 'vector': 'e', 'segment': 0, 'offset': 0}]
        self.table((
            ('ops[0].svg', 'is required for SVG', [svg]),
            ('ops[0].component', 'is only for INSTANCE', [{'type': 'FRAME', 'component': '1:2'}]),
            ('ops[0].svg', 'DOCTYPE', [{**svg, 'svg': '<!DOCTYPE svg><svg/>'}]),
            ('ops[0].svg', 'needs a non-empty string', [{**svg, 'svg': 3}]),
            ('ops[0].svg', 'not well-formed', [{**svg, 'svg': '<svg>'}]),
            ('ops[0].svg', 'needs an <svg> root', [{**svg, 'svg': '<g/>'}]),
            ('ops[1].offset', 'between 0 and 1', [curve[0], {**curve[1], 'offset': 2}]),
            ('ops[1].offset', 'needs a number between 0 and 1', [curve[0], {**curve[1], 'offset': 'half'}]),
            ('ops[2].target', 'turned it into text on a path', [*curve, on('e', 'set', opacity=1)]),
            ('ops[0].props.name', 'only "-", "*" or spaces', [{'type': 'PAGE_DIVIDER', 'as': 'd', 'name': 'Part 1'}]),
        ))

    def test_layers_that_are_combined(self):
        half = {'type': 'RECTANGLE', 'as': 'r'}
        named = lambda first, second: [{'type': 'COMPONENT', 'as': 'm', 'name': first}, {'type': 'COMPONENT', 'as': 'n', 'name': second}]
        variants = {'op': 'variants', 'targets': ['m', 'n'], 'as': 'set'}
        self.table((
            ('ops[0].targets[0]', "'page' is PAGE", [{'op': 'group', 'targets': ['page'], 'as': 'g'}]),
            ('ops[1].targets', 'at least two layers', [half, {'op': 'boolean', 'operation': 'UNION', 'targets': ['r'], 'as': 'u'}]),
            ('ops[1].modifiers', 'at least one modifier', [half, {'op': 'transform-group', 'modifiers': [], 'targets': ['r'], 'as': 'u'}]),
            ('ops[2].grid', 'takes columns, gap and padding', [*named('S=1', 'S=2'), {**variants, 'grid': {'rows': 2}}]),
            ('ops[2].grid.columns', 'whole number of at least 1', [*named('S=1', 'S=2'), {**variants, 'grid': {'columns': 1.5}}]),
            ('ops[2].grid.gap', 'number of at least 0', [*named('S=1', 'S=2'), {**variants, 'grid': {'gap': -1}}]),
            ('ops[2].targets', 'needs "Property=Value', [*named('On', 'S=2'), variants]),
            ('ops[2].targets', 'every variant needs S', [*named('S=1', 'T=2'), variants]),
        ))
        ops = [{'type': 'FRAME', 'as': 'a', 'children': [{'type': 'RECTANGLE', 'as': 'inner'}]}, {'op': 'flatten', 'targets': ['a'], 'as': 'v'}]
        self.table([('ops[2].target', 'replaced it', [*ops, on('inner', 'set', opacity=1)])])
        # The children of a layer that becomes a component, or of an ungrouped one, stay and get another parent.
        made = [ops[0], on('a', 'component-from', **{'as': 'c'}), on('inner', 'component-from', **{'as': 'd'})]
        self.table([('ops[2].target', 'is inside a COMPONENT', made)])
        compile_ops(ops[0], on('a', 'ungroup'), on('inner', 'component-from', **{'as': 'd'}))
        self.table([('ops[2].target', 'ungrouped it', [ops[0], on('a', 'ungroup'), on('a', 'set', opacity=1)])])

    def test_set_expects_values_it_can_read(self):
        self.table((
            ('ops[0].props', 'is empty', [on('1:2', 'set', props={})]),
            ('ops[0].expect.opacty', "did you mean 'opacity'", [on('1:2', 'set', opacity=1, expect={'opacty': 1})]),
            ('ops[0].expect.opacity', 'between 0 and 1', [on('1:2', 'set', opacity=1, expect={'opacity': 3})]),
            ('ops[0].expect', 'needs {"property": current value}', [on('1:2', 'set', opacity=1, expect=3)]),
        ))

    def test_numbers_of_single_operations(self):
        tracks = {'op': 'reorder-tracks', 'target': 'a', 'axis': 'COLUMNS', 'from': [0], 'to': 1}
        grid = {**FRAME, 'layout': 'grid', 'w': 90, 'h': 90, 'gridColumnCount': 2}
        length = {'op': 'motion-duration', 'target': '1:2', 'timeline': 0, 'duration': 1}
        self.table((
            ('ops[0].scale', 'at least 0.01', [on('1:2', 'rescale', scale=0)]),
            ('ops[0].scale', 'needs a number', [on('1:2', 'rescale', scale='2x')]),
            ('ops[1].from', 'counted from 0', [grid, {**tracks, 'from': [-1]}]),
            ('ops[1].to', 'in the original order', [grid, {**tracks, 'to': 'end'}]),
            ('ops[1]', 'the grid has 2 columns', [grid, {**tracks, 'from': 2}]),
            ('ops[1].target', 'needs a grid', [FRAME, tracks]),
            ('ops[0].timeline', 'needs a timeline index', [{**length, 'timeline': None}]),
            ('ops[0].duration', 'greater than 0', [{**length, 'duration': 0}]),
            ('ops[0]', 'needs newUrl or name', [on('1:2', 'dev-resource-edit', url='https://example.com')]),
            ('ops[0].namespace', 'at least 3 letters', [on('1:2', 'data-set', namespace='a', key='k', value='v')]),
            ('ops[1].textRange', 'exactly one TEXT target', [FRAME, {'op': 'select', 'targets': ['a'], 'textRange': {'start': 0, 'end': 1}}]),
            ('ops[1].textRange', 'past the text', [TEXT, {'op': 'select', 'targets': ['t'], 'textRange': {'start': 0, 'end': 9}}]),
            ('ops[1].textRange', 'start < end', [TEXT, {'op': 'select', 'targets': ['t'], 'textRange': 3}]),
            ('ops[0].zoom', 'needs true or false', [{'op': 'select', 'targets': ['1:2'], 'zoom': 1}]),
        ))

    def test_text_ranges_and_edits(self):
        def ranged(**row):
            return [TEXT, on('t', 'text-range', ranges=[row])]

        def edited(edit):
            return [TEXT, on('t', 'text-edit', edits=[edit])]

        big = {'fontSize': 20}
        curve = [{'type': 'ELLIPSE', 'as': 'e'}, {'type': 'TEXT_PATH', 'as': 'p', 'text': 'Hello', 'vector': 'e', 'segment': 0, 'offset': 0}]
        self.table((
            ('ops[1].ranges', 'needs a non-empty list', [TEXT, on('t', 'text-range', ranges=[])]),
            ('ops[1].ranges[0]', 'needs {"start", "end", "props"}', ranged(start=0, end=1)),
            ('ops[1].ranges[0]', 'either start and end, or match', ranged(match='He', start=0, props=big)),
            ('ops[1].ranges[0]', 'start < end', ranged(start=2, end=2, props=big)),
            ('ops[1].ranges[0].match', 'needs a non-empty string', ranged(match='', props=big)),
            ('ops[1].ranges[0].occurrence', '"all" or a whole number', ranged(match='l', occurrence=0, props=big)),
            ('ops[1].ranges[0].match', 'occurs 2 times', ranged(match='l', occurrence=3, props=big)),
            ('ops[1].ranges[0].props.bind.paragraphSpacing', 'cannot be bound', ranged(start=0, end=2, props={'bind': {'paragraphSpacing': {'$var': 'S/a'}}})),
            ('ops[2].ranges[0].props.indentation', 'does not exist on TEXT_PATH', [*curve, on('p', 'text-range', ranges=[{'start': 0, 'end': 1, 'props': {'indentation': 1}}])]),
            ('ops[1].edits', 'needs a non-empty list', [TEXT, on('t', 'text-edit', edits=[])]),
            ('ops[1].edits[0]', 'needs {"insert", "at"', edited({'append': 'x'})),
            ('ops[1].edits[0].at', 'from 0 to 5', edited({'insert': 'x', 'at': 6})),
            ('ops[1].edits[0].insert', 'needs a non-empty string', edited({'insert': ''})),
            ('ops[1].edits[0].style', 'BEFORE', edited({'insert': 'x', 'style': 'LEFT'})),
            ('ops[1].edits[0].delete', 'past the text', edited({'delete': [0, 9]})),
            ('ops[1].edits[0].with', 'needs a string', edited({'replace': 'He'})),
            ('ops[1].edits[0].replace', 'occurs 0 times', edited({'replace': 'zz', 'with': ''})),
        ))
        # The whole text can bind a paragraph field, and a position after the first edit is only known to Figma.
        compile_ops(*ranged(start=0, end=5, props={'bind': {'paragraphSpacing': {'$var': 'S/a'}}}))
        compile_ops(TEXT, on('t', 'text-edit', edits=[{'insert': ' you', 'at': 5}, {'delete': [0, 9]}]))

    def test_component_properties(self):
        def add(target='c', **fields):
            return on(target, 'prop-add', **{'name': 'P', 'type': 'TEXT', 'default': 'x', **fields})

        pair = [{'type': 'COMPONENT', 'as': name, 'name': f'S={name}'} for name in 'mn']
        group = {'op': 'variants', 'targets': ['m', 'n'], 'as': 'set'}
        swap = {'type': 'INSTANCE_SWAP', 'default': KEY}
        self.table((
            ('ops[3].target', 'is a variant', [*pair, group, add('m')]),
            ('ops[1]', "needs 'default'", [COMPONENT, on('c', 'prop-add', name='P', type='INSTANCE_SWAP')]),
            ('ops[1].default', 'needs a string', [COMPONENT, add(default=3)]),
            ('ops[1].default', 'needs true or false', [COMPONENT, add(type='BOOLEAN')]),
            ('ops[1].default', '40-digit', [COMPONENT, add(**{**swap, 'default': 'key:1'})]),
            ('ops[1].default', 'has no default', [COMPONENT, add(type='SLOT')]),
            ('ops[3].default', 'needs a STRING variable', [COLLECTION, {'op': 'variable-create', 'collection': 'col', 'name': 'n', 'type': 'FLOAT', 'as': 'n'}, COMPONENT, add(default={'$var': 'n'})]),
            ('ops[1].options.preferredValues', 'only for INSTANCE_SWAP and SLOT', [COMPONENT, add(options={'preferredValues': []})]),
            ('ops[1].apply', 'needs a list', [COMPONENT, add(apply=3)]),
            ('ops[1].apply[0]', 'needs {"target", "field"}', [COMPONENT, add(apply=[{'target': '1:2'}])]),
            ('ops[1].apply[0]', 'are not applied to layers', [COMPONENT, add(type='SLOT', default='', apply=[{'target': '1:2', 'field': 'visible'}])]),
            ('ops[2].apply[0].target', "is not inside 'c'", [COMPONENT, TEXT, add(apply=[{'target': 't', 'field': 'characters'}])]),
            ('ops[1]', "needs 'value'", [COMPONENT, on('c', 'prop-edit', name='P')]),
            ('ops[1].value', 'is empty', [COMPONENT, on('c', 'prop-edit', name='P', value={})]),
            ('ops[0].values', 'needs {"Property": value}', [on('1:2', 'instance-props', values=3)]),
            ('ops[0].component', '40-digit', [on('1:2', 'instance-swap', component='key:1')]),
        ))
        # After a delete the batch no longer knows the properties, so it refuses no name.
        compile_ops(COMPONENT, add(), {'type': 'INSTANCE', 'component': 'c', 'as': 'i'}, on('c', 'prop-delete', name='P'), on('i', 'instance-props', values={'Other': 'y'}))
        # After a swap the properties are those of the new component.
        self.table([('ops[5].values.P', 'it has none', [COMPONENT, add(), {'type': 'INSTANCE', 'component': 'c', 'as': 'i'}, {'type': 'COMPONENT', 'as': 'd'},
                                                        on('i', 'instance-swap', component='d'), on('i', 'instance-props', values={'P': 'y'})])])

    def test_styles(self):
        paint = {'op': 'style-create', 'kind': 'PAINT', 'name': 'Red'}
        self.table((
            ('ops[0].props.bind', 'only text styles bind', [{**paint, 'props': {'bind': {'fontSize': {'$var': 'S/a'}}}}]),
            ('ops[0].props.opacity', 'unknown style property', [{**paint, 'props': {'opacity': 1}}]),
            ('ops[0].props.fontSize', 'does not exist on a PAINT style', [{**paint, 'props': {'fontSize': 9}}]),
            ('ops[1].name', 'already creates a style named "Red"', [paint, paint]),
            ('ops[0].after', 'folder name or null', [{'op': 'style-move', 'kind': 'PAINT', 'folder': 'Brand', 'after': 3}]),
            ('ops[1].after', 'needs a PAINT style', [STYLE, {'op': 'style-move', 'kind': 'PAINT', 'style': 'Red', 'after': 'body'}]),
        ))
        self.assertEqual(compile_ops({**paint, 'props': {'fills': '#f00'}}).payload['ops'][0]['props']['paints'][0]['color'], {'r': 1, 'g': 0, 'b': 0})
        # Styles of different kinds can share a name; the property or the operation says which one is meant.
        effect = {'op': 'style-create', 'kind': 'EFFECT', 'name': 'Red'}
        *_, made, move = compile_ops(paint, effect, STYLE, *frame(fillStyle='Red', effectStyle='Red'),
                                     {'op': 'style-move', 'kind': 'EFFECT', 'style': 'Red', 'after': 'Red'}).payload['ops']
        self.assertEqual((made['props']['fillStyle'], made['props']['effectStyle'], move['style']), ({'$style': 'auto/style-1'}, {'$style': 'auto/style-2'}, 'auto/style-2'))
        self.table((('ops[2].name', 'already creates a style named "Red"', [paint, effect, effect]),
                    ('ops[2].style', '2 styles of this batch are named "Red"; give the "as" name', [paint, effect, {'op': 'style-set', 'style': 'Red', 'props': {'description': 'x'}}])))
        bound = {'bind': {'fontSize': {'$var': 'S/a'}}}
        self.assertEqual(compile_ops({**STYLE, 'props': {'fontSize': {'$var': 'S/a'}}}).payload['ops'][0]['props'], bound)

    def test_collections_and_modes(self):
        size = {'op': 'variable-create', 'collection': 'col', 'name': 'n', 'type': 'FLOAT', 'as': 'n'}
        self.table((
            ('ops[0].modes', 'different mode names', [{'op': 'collection-create', 'name': 'C', 'modes': ['a', 'a']}]),
            ('ops[1].name', "mode 'Dark' already exists", [COLLECTION, {'op': 'mode-add', 'collection': 'col', 'name': 'Dark'}]),
            ('ops[1].mode', "did you mean 'Dark'", [COLLECTION, {'op': 'mode-rename', 'collection': 'col', 'mode': 'Drak', 'name': 'Night'}]),
            ('ops[1].mode', "no mode 'Night'", [COLLECTION, {'op': 'mode-remove', 'collection': 'col', 'mode': 'Night'}]),
            ('ops[1].values', 'do not mix', [COLLECTION, {**size, 'values': {'*': 1, 'Dark': 2}}]),
            ('ops[1].values.Night', "has no mode 'Night'", [COLLECTION, {**size, 'values': {'Light': 1, 'Dark': 1, 'Night': 2}}]),
            ('ops[1].scopes', 'cannot be combined', [COLLECTION, {**size, 'scopes': ['ALL_SCOPES', 'GAP']}]),
            ('ops[0].scopes', 'already contains', [{**size, 'collection': 'VariableCollectionId:1:2', 'type': 'COLOR', 'scopes': ['ALL_FILLS', 'TEXT_FILL']}]),
            ('ops[1].codeSyntax.web', 'WEB', [COLLECTION, {**size, 'codeSyntax': {'web': 'x'}}]),
            ('ops[2]', 'changes nothing', [COLLECTION, size, {'op': 'variable-set', 'variable': 'n'}]),
            ('ops[0].clearOverrides', 'needs true, or a list', [{'op': 'variable-set', 'variable': 'Theme/gap', 'clearOverrides': 'Brand B/Dark'}]),
            ('ops[0].clearOverrides', 'needs true, or a list', [{'op': 'variable-set', 'variable': 'Theme/gap', 'clearOverrides': [5]}]),
        ))
        self.warned('missing-mode-value', 'ops[1].values', COLLECTION, {**size, 'values': {'Light': 1}})
        # A renamed or added mode is known to what follows, and an extended collection has the modes of its source.
        night = [COLLECTION, {'op': 'mode-rename', 'collection': 'col', 'mode': 'Dark', 'name': 'Night'}, {'op': 'mode-add', 'collection': 'col', 'name': 'Dim'}]
        self.assertEqual(set(compile_ops(*night, {**size, 'values': 4}).payload['ops'][3]['values']), {'Light', 'Night', 'Dim'})
        extended = [COLLECTION, {'op': 'collection-extend', 'collection': 'col', 'name': 'Brand', 'as': 'brand'}]
        self.table([('ops[2].props.modes.brand', "has no mode 'Night'", [*extended, *frame(modes={'brand': 'Night'})])])

    def test_motion(self):
        def track(**fields):
            return on('a', 'motion-track', **{'field': 'opacity', 'track': [[0, 0], [1, 1]], **fields})

        fill = {'type': 'INDEXED_ITEM', 'collection': 'fills', 'index': 3}
        entry = {'op': 'motion-entry-add', 'style': 'move', 'animation': 'FADE'}
        moving = {'op': 'style-create', 'kind': 'ANIMATION', 'name': 'Move', 'as': 'move'}
        self.table((
            ('ops[1].track', 'needs {"keyframes"', [FRAME, track(track=3)]),
            ('ops[1].track.keyframes', 'at least one keyframe', [FRAME, track(track=[])]),
            ('ops[1].style', 'is not an animation style', [STYLE, on('1:2', 'motion-apply', style='body')]),
            ('ops[0].style', 'needs the styleId or name', [on('1:2', 'motion-apply', style='')]),
            ('ops[1].style', 'needs a ANIMATION style', [STYLE, {**entry, 'style': 'body'}]),
            ('ops[1].config', 'takes props only', [moving, {**entry, 'config': {'duration': 1}}]),
            ('ops[1].style', 'needs a ANIMATION style', [STYLE, {'op': 'motion-entry-remove', 'style': 'body', 'id': 'x'}]),
        ))
        self.warned('long-timeline', 'ops[1].track.keyframes', FRAME, track(track=[[0, 0], [400, 1]]))
        self.table([('ops[1].field.index', 'there is no fills[3]', [{**FRAME, 'fill': '#fff'}, track(field=fill)])])
        applied = compile_ops(on('1:2', 'motion-apply', style='Move', config={'props': {'curve': 'ease-out', 'x': 4}}, **{'as': 'run'})).payload['ops'][0]
        self.assertEqual(applied['config']['props'], {'curve': {'type': 'EASE_OUT'}, 'x': 4})

    # Short notation ------------------------------------------------------------------------------------

    def test_paint_notation(self):
        def fill(value):
            return compile_ops(*frame(fill=value)).payload['ops'][0]['props']['fills'][0]

        white, black = ({'r': tone, 'g': tone, 'b': tone, 'a': 1} for tone in (1, 0))
        radial = fill({'radial': ['#fff', '#000'], 'center': [.5, .5], 'radius': .5, 'opacity': .4})
        self.assertEqual(radial, {'type': 'GRADIENT_RADIAL', 'gradientTransform': [[1, 0, 0], [0, 1, 0]], 'opacity': .4,
                                  'gradientStops': [{'color': white, 'position': 0}, {'color': black, 'position': 1}]})
        canonical = {'type': 'GRADIENT_LINEAR', 'gradientTransform': [[1, 0, 0], [0, 1, 0]]}
        self.assertEqual(fill({**canonical, 'gradientStops': [{'color': {'r': 1, 'g': 1, 'b': 1}, 'position': 0}, {'color': '#000', 'position': 1}]}),
                         {**canonical, 'gradientStops': radial['gradientStops']})
        pattern = {'type': 'PATTERN', 'sourceNodeId': '1:2', 'tileType': 'RECTANGULAR', 'scalingFactor': 1, 'spacing': {'x': 0, 'y': 0}, 'horizontalAlignment': 'START'}
        self.assertEqual(fill(pattern)['sourceNodeId'], {'$ref': '1:2'})
        self.assertEqual(fill({'color': '#ffffff80', 'opacity': .5})['opacity'], round(128 / 255 * .5, 6))
        self.table([(f'ops[0].props.fill{at}', words, frame(fill=value)) for at, words, value in (
            ('', '"red" is not a colour', 'red'),
            ('.linear', 'at least two stops', {'linear': ['#fff']}),
            ('.linear[1]', 'expected [colour, position]', {'linear': ['#fff', 3]}),
            ('', 'angle needs degrees', {'linear': ['#fff', '#000'], 'angle': 'down'}),
            ('', 'radius needs a positive number', {'radial': ['#fff', '#000'], 'radius': [0, 1]}),
            ('s[0].opacity', 'expected number, got "50%"', {'color': '#ffffff80', 'opacity': '50%'}),
            ('.angel', "did you mean 'angle'", {'linear': ['#fff', '#000'], 'angel': 90}),
            ('', 'unknown paint', {'colour': '#fff'}))])
        self.assertIn(('ops[0].props.fills[0].color', "unknown field for ImagePaint"), [(path, text.split(';')[0]) for path, text in self.problems(*frame(fill={'type': 'IMAGE', 'color': '#fff'}))])

    def test_effect_notation(self):
        def effect(value):
            return compile_ops(*frame(effects=value)).payload['ops'][0]['props']['effects'][0]

        self.assertEqual(effect({'y': 2, 'blur': 4, 'color': '#000', 'inner': True, 'spread': 1}),
                         {'type': 'INNER_SHADOW', 'color': {'r': 0, 'g': 0, 'b': 0, 'a': 1}, 'offset': {'x': 0, 'y': 2}, 'radius': 4, 'spread': 1,
                          'visible': True, 'blendMode': 'NORMAL'})
        size = {'$var': 'Size/a'}
        self.assertEqual(effect({'x': size, 'y': 2, 'blur': size})['offset'], {'x': size, 'y': 2}, 'an offset takes a variable per axis')
        self.table((
            ('ops[0].props.effects', 'expected an effect object', frame(effects='soft')),
            ('ops[0].props.shadow.blr', "did you mean 'blur'", frame(shadow={'blr': 4})),
            ('ops[0].props.effects[0].offset', 'needs exactly x and y', frame(effects=[{'type': 'DROP_SHADOW', 'radius': 1, 'color': '#000', 'offset': {'x': 1, 'y': 1, 'z': 1}}])),
            ('ops[2].props.effects[0].radius', 'needs a FLOAT variable', [COLLECTION, {'op': 'variable-create', 'collection': 'col', 'name': 'c', 'type': 'COLOR', 'as': 'v'}, *frame(effects=[{'blur': {'$var': 'v'}}])]),
        ))

    def test_easing_notation(self):
        def easing(value):
            return compile_ops(on('1:2', 'motion-track', field='OPACITY', track=[[0, 0], [1, 1, value]])).payload['ops'][0]['track']['keyframes'][1]['easing']

        curve = {'type': 'CUSTOM_CUBIC_BEZIER', 'easingFunctionCubicBezier': {'x1': .2, 'y1': 0, 'x2': 0, 'y2': 1}}
        for value, wanted in (('cubic-bezier(.2, 0, 0, 1)', curve), ([.2, 0, 0, 1], curve), ('EASE_IN', {'type': 'EASE_IN'}), ({'type': 'LINEAR'}, {'type': 'LINEAR'})):
            with self.subTest(value):
                self.assertEqual(easing(value), wanted)
        for value in ('springy', 'cubic-bezier(a, b, c, d)', [1, 2]):
            self.assertIn(('ops[0].track.keyframes[1].easing', 'unknown easing'),
                          [(path, text.split(';')[0]) for path, text in self.problems(on('1:2', 'motion-track', field='OPACITY', track=[[0, 0], [1, 1, value]]))])
        moved = compile_ops(on('1:2', 'motion-track', field='SCALE_XY', track={'keyframes': [[0, [1, 2]]], 'baseValue': [1, 1]})).payload['ops'][0]['track']
        self.assertEqual((moved['keyframes'][0]['value'], moved['baseValue']), ({'type': 'VECTOR', 'value': {'x': 1, 'y': 2}}, {'type': 'VECTOR', 'value': {'x': 1, 'y': 1}}))

    def test_reaction_notation(self):
        def reaction(**value):
            return compile_ops(*frame(reactions=value)).payload['ops'][0]['props']['reactions'][0]

        go = {'to': '1:2'}
        self.assertEqual(reaction(on='after', delay=1500, **go)['trigger'], {'type': 'AFTER_TIMEOUT', 'timeout': 1.5})
        self.assertEqual(reaction(on='mouse-enter', **go)['trigger'], {'type': 'MOUSE_ENTER', 'delay': 0, 'deprecatedVersion': False})
        self.assertEqual(reaction(on='key', keys=[13], **go)['trigger'], {'type': 'ON_KEY_DOWN', 'device': 'KEYBOARD', 'keyCodes': [13]})
        self.assertEqual(reaction(on='media-hit', time=2000, **go)['trigger'], {'type': 'ON_MEDIA_HIT', 'mediaHitTime': 2})
        overlay = reaction(navigation='overlay', offset=[4, 8], resetScrollPosition=True, animate='smart', easing='linear', duration=100, **go)['actions'][0]
        self.assertEqual(overlay, {'type': 'NODE', 'destinationId': {'$ref': '1:2'}, 'navigation': 'OVERLAY', 'overlayRelativePosition': {'x': 4, 'y': 8}, 'resetScrollPosition': True,
                                   'transition': {'type': 'SMART_ANIMATE', 'easing': {'type': 'LINEAR'}, 'duration': .1}})
        # A literal value names its type, and a value that is canonical already stays.
        for value, wanted in ((True, {'type': 'BOOLEAN', 'resolvedType': 'BOOLEAN', 'value': True}), (4, {'type': 'FLOAT', 'resolvedType': 'FLOAT', 'value': 4}),
                              ('on', {'type': 'STRING', 'resolvedType': 'STRING', 'value': 'on'}), ({'$var': 'S/b'}, {'type': 'VARIABLE_ALIAS', 'value': {'$var': 'S/b'}}),
                              ('#fff', {'type': 'COLOR', 'resolvedType': 'COLOR', 'value': {'r': 1, 'g': 1, 'b': 1, 'a': 1}}),
                              ({'type': 'FLOAT', 'resolvedType': 'FLOAT', 'value': 1}, {'type': 'FLOAT', 'resolvedType': 'FLOAT', 'value': 1})):
            with self.subTest(value):
                self.assertEqual(reaction(set='S/a', value=value)['actions'], [{'type': 'SET_VARIABLE', 'variableId': {'$var': 'S/a'}, 'variableValue': wanted}])
        self.assertEqual(reaction(collection='VariableCollectionId:1:2', mode='1:0')['actions'][0],
                         {'type': 'SET_VARIABLE_MODE', 'variableCollectionId': {'$ref': 'VariableCollectionId:1:2'}, 'variableModeId': '1:0'})
        self.assertEqual(reaction(actions=[{'action': 'close'}, {'type': 'BACK'}, {'url': 'https://example.com', 'newTab': True}])['actions'],
                         [{'type': 'CLOSE'}, {'type': 'BACK'}, {'type': 'URL', 'url': 'https://example.com', 'openInNewTab': True}])
        self.table([(f'ops[0].props.reactions[0]{at}', words, frame(reactions={**go, **value})) for at, words, value in (
            ('.too', "did you mean 'to'", {'too': 1}),
            ('.on', "did you mean 'click'", {'on': 'clik'}),
            ('.delay', 'only "after" and the mouse triggers', {'delay': 3}),
            ('.keys', 'a list of key codes', {'on': 'key'}),
            ('.duration', 'an instant change has no transition', {'duration': 200}),
            ('.duration', 'milliseconds as a number', {'animate': 'smart', 'duration': -1}),
            ('.animate', 'is not a transition', {'animate': 'push-inwards'}),
            ('.actions', 'non-empty list', {'actions': []}))])
        self.table((
            ('ops[0].props.reactions[0]', 'needs one of "to", "url"', frame(reactions={'on': 'click'})),
            ('ops[0].props.reactions[0].value', 'needs a boolean, number', frame(reactions={'set': 'S/a', 'value': [1]})),
            ('ops[0].props.reactions[0].actions[0]', 'needs an object, got 3', frame(reactions={'actions': [3]})),
            ('ops[0].props.reactions[0].actions[0].animte', "did you mean 'animate'", frame(reactions={'actions': [{**go, 'animte': 'smart'}]})),
            ('ops[0].props.reactions[0].animate', 'inside an item of "actions"', frame(reactions={'actions': [go], 'animate': 'smart'})),
            ('ops[0].props.reactions[0].url', 'give each its own item', frame(reactions={**go, 'url': 'https://example.com'})),
            ('ops[0].props.reactions[0].actions[0].newTab', 'does nothing beside "to"', frame(reactions={'actions': [{**go, 'newTab': True}]})),
        ))

    def test_size_stroke_and_text_notation(self):
        value = compile_ops(*frame(stroke={'color': '#000', 'width': [1, 2, 3, 4], 'align': 'outside', 'dash': [4, 4]})).payload['ops'][0]['props']
        self.assertEqual({key: value[key] for key in value if key != 'strokes'},
                         {'strokeAlign': 'OUTSIDE', 'strokeTopWeight': 1, 'strokeRightWeight': 2, 'strokeBottomWeight': 3, 'strokeLeftWeight': 4, 'dashPattern': [4, 4]})
        self.assertEqual(compile_ops(*frame(layout='row', gap='auto', width='hug')).payload['ops'][0]['props'],
                         {'layoutMode': 'HORIZONTAL', 'primaryAxisAlignItems': 'SPACE_BETWEEN', 'layoutSizingHorizontal': 'HUG', 'layoutSizingVertical': 'HUG'})
        decorated = {**TEXT, 'textDecoration': 'UNDERLINE'}
        for color, wanted in (('auto', {'value': 'AUTO'}), ({'value': 'AUTO'}, {'value': 'AUTO'}), ('#000', {'value': {'type': 'SOLID', 'color': {'r': 0, 'g': 0, 'b': 0}}})):
            self.assertEqual(compile_ops({**decorated, 'textDecorationColor': color}).payload['ops'][0]['props']['textDecorationColor'], wanted)
        flow = compile_ops({'type': 'PAGE', 'as': 'p'}, on('p', 'set', flowStartingPoints=[{'to': '1:2', 'name': 'Start'}])).payload['ops'][1]['props']
        self.assertEqual(flow, {'flowStartingPoints': [{'nodeId': {'$ref': '1:2'}, 'name': 'Start'}]})
        self.table((
            ('ops[0].props.size', 'needs [w, h]', frame(size=4)),
            ('ops[0].props.w', '"wide" is not a size', frame(w='wide')),
            ('ops[0].props.padding', 'a list of 2 or 4 numbers', frame(layout='row', padding=[1, 2, 3])),
            ('ops[0].props.gap', 'needs a number or [main, cross]', frame(layout='row', gap=[1, 2, 3])),
            ('ops[0].props.stroke.colour', "did you mean 'color'", frame(stroke={'colour': 1, 'width': 1})),
            ('ops[0].props.stroke.align', 'use one of inside', frame(stroke={'color': '#000', 'align': 'middle'})),
            ('ops[0].props.lineHeight', 'or "auto"', [{**TEXT, 'lineHeight': 'tall'}]),
            ('ops[0].props.letterSpacing', '"120%"', [{**TEXT, 'letterSpacing': 'auto'}]),
            ('ops[0].props.font', 'needs "Family/Style"', [{**TEXT, 'font': '/Bold'}]),
        ))

    def test_variable_values(self):
        def values(kind, value):
            return compile_ops(COLLECTION, {'op': 'variable-create', 'collection': 'col', 'name': 'n', 'type': kind, 'values': value}).payload['ops'][1]['values']

        self.assertEqual(values('EASING', 'ease-in'), dict.fromkeys(('Light', 'Dark'), {'type': 'EASE_IN'}))
        self.assertEqual(values('COLOR', {'color': '#000', 'opacity': {'$var': 'S/o'}})['Dark'], {'color': {'r': 0, 'g': 0, 'b': 0, 'a': 1}, 'opacity': {'$var': 'S/o'}})
        unknown = compile_ops({'op': 'variable-set', 'variable': 'VariableID:1:2', 'values': {'Light': '#fff'}}).payload['ops'][0]['values']
        self.assertEqual(unknown, {'Light': {'$text': '#fff', '$color': {'r': 1, 'g': 1, 'b': 1, 'a': 1}}}, 'only Figma knows whether the variable holds a text or a colour')

    # Document, files and views -------------------------------------------------------------------------

    def test_the_document_itself(self):
        with self.assertRaisesRegex(compiler.DesignOpsError, 'needs a JSON object with "ops"'):
            compiler.compile_document([])
        page = {'type': 'FRAME', 'as': 'a'}
        for path, words, document in (
                ('ops', 'non-empty list', {'ops': []}), ('ops[0]', 'needs an object', {'ops': [3]}), ('ops[0]', 'needs "op"', {'ops': [{'as': 'x'}]}),
                ('ops[0].props', 'needs an object', {'ops': [{**page, 'props': 3}]}), ('ops[0].children', 'needs a list', {'ops': [{**page, 'children': 3}]}),
                ('ops[0].children[0].op', "move 'delete' to the top level", {'ops': [{**page, 'children': [{'op': 'delete', 'target': '1:2'}]}]}),
                ('ops[0].children[0].parent', 'implied by the nesting', {'ops': [{**page, 'children': [{'text': 'x', 'parent': '1:2'}]}]}),
                ('dryRun', 'true or false', {'ops': [page], 'dryRun': 'no'}), ('theme', 'needs a theme file path', {'ops': [page], 'theme': {'brand': 1}}),
                ('images', 'needs {"name"', {'ops': [page], 'images': ['a.png']}), ('assets.a', 'needs {"kind"', {'ops': [page], 'assets': {'a': 'x'}}),
                ('assets.a', 'base64 is not valid', {'ops': [page], 'assets': {'a': {'kind': 'image', 'base64': '?'}}}),
                ('inspect', 'needs true, a list of layers', {'ops': [page], 'inspect': {'layers': ['a']}}),
                ('inspect.depth', 'at least 0', {'ops': [page], 'inspect': {'targets': ['a'], 'depth': -1}}),
                ('inspect.outline', 'true or false', {'ops': [page], 'inspect': {'targets': ['a'], 'outline': 1}}),
                ('inspect.targets[0]', 'unknown layer "b"', {'ops': [page], 'inspect': ['b']}),
                ('render', 'at most', {'ops': [page], 'render': 'a'}), ('render[0]', 'needs a layer or', {'ops': [page], 'render': [{'format': 'PNG'}]}),
                ('render[0].size', "unknown key", {'ops': [page], 'render': [{'target': 'a', 'size': 2}]}),
                ('render[0]', 'only one of scale and width', {'ops': [page], 'render': [{'target': 'a', 'scale': 2, 'width': 9}]}),
                ('render[0].scale', 'greater than 0', {'ops': [page], 'render': [{'target': 'a', 'scale': 0}]})):
            with self.subTest(path=path, words=words), self.assertRaises(compiler.DesignOpsError) as caught:
                compiler.compile_document(document)
            rows = caught.exception.errors
            self.assertEqual([row['path'] for row in rows], [path], rows)
            self.assertIn(words, rows[0]['message'])
        self.assertNotIn('inspect', compile_ops(page, inspect=False).payload)
        self.assertEqual(compile_ops(page, render=['a'], inspect=['a']).payload['inspect'], {'targets': ['a']})

    def test_a_layer_that_a_link_names_gets_a_name_when_it_has_none(self):
        ops = compile_ops({'type': 'FRAME', 'as': 'top', 'children': [{'type': 'FRAME', 'reactions': {'to': 'later'}}]}, {'type': 'FRAME', 'as': 'later'}).payload['ops']
        self.assertEqual((ops[1]['as'], ops[-1]['op'], ops[-1]['target']), ('auto/link-2', 'set', 'auto/link-2'))

    def test_a_link_to_a_later_layer_follows_a_layer_that_becomes_a_component_or_a_frame(self):
        link, later = {'reactions': {'to': 'later'}}, {'type': 'FRAME', 'as': 'later'}
        turn = on('a', 'component-from', **{'as': 'A'})
        whole, part = ({'op': 'set', 'targets': ['a', '1:2'], 'props': {**link, **props}} for props in ({}, {'opacity': .5}))
        for ops, wanted in (([{**FRAME, **link}, later, turn], {'target': 'A'}), ([{**FRAME, **link}, turn, later], {'target': 'A'}),
                            ([FRAME, whole, later, turn], {'targets': ['A', '1:2']}), ([FRAME, part, later, turn], {'targets': ['A', '1:2']}),
                            ([on('1:2', 'set', **link), later, on('1:2', 'component-from', **{'as': 'c'}), COMPONENT | {'as': 'd'}], {'target': 'c'}),
                            ([COMPONENT, {'type': 'INSTANCE', 'component': 'c', 'as': 'a', **link}, later, on('a', 'instance-detach', **{'as': 'free'})], {'target': 'free'})):
            last = compile_ops(*ops).payload['ops'][-1]
            self.assertEqual((last['op'], {key: last[key] for key in ('target', 'targets') if key in last}), ('set', wanted))
        # A set that comes after the replacement names a layer that is gone.
        self.table([('ops[2].target', "'a' no longer exists", [FRAME, turn, on('a', 'set', **link), later])])

    def test_a_set_that_only_links_to_a_later_layer_runs_at_the_end(self):
        later = {'type': 'FRAME', 'as': 'later'}
        done = compile_ops(on('1:2', 'set', reactions={'to': 'later'}, expect={'name': 'Go'}), later)
        self.assertEqual([op['op'] for op in done.payload['ops']], ['create', 'set'])
        self.assertEqual((done.payload['ops'][1]['target'], done.payload['ops'][1]['expect'], done.paths), ('1:2', {'name': 'Go'}, ['ops[1]', 'ops[0]']))
        flow = compile_ops(on('page', 'set', flowStartingPoints=[{'to': 'later', 'name': 'Start'}]), later).payload['ops']
        self.assertEqual(flow[1]['props'], {'flowStartingPoints': [{'nodeId': {'$ref': 'later'}, 'name': 'Start'}]})
        self.assertEqual(self.problems(on('1:2', 'set', props={}), later), [('ops[0].props', 'is empty')])

    def test_files_of_a_document(self):
        def gif(width, height):
            return b'GIF89a' + struct.pack('<HH', width, height)

        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            (base / 'theme.json').write_text(json.dumps(design_craft.theme('#2563EB')))
            (base / 'loop.gif').write_bytes(gif(4, 4))
            (base / 'wide.gif').write_bytes(gif(20000, 4))
            (base / 'clip.mp4').write_bytes(b'\0\0\0\x18ftypmp42')
            (base / 'cut.png').write_bytes(b'\x89PNG\r\n\x1a\n')
            done = compiler.compile_document({'ops': [{**TEXT, 'typography': 'body/md'}], 'theme': 'theme.json', 'images': {'loop': 'loop.gif', 'clip': 'clip.mp4'}}, base).payload
            self.assertGreater(done['ops'][0]['props']['fontSize'], 8)
            self.assertEqual({name: row['kind'] for name, row in done['assets'].items()}, {'loop': 'image', 'clip': 'video'})
            inline = {'loop': {'kind': 'image', 'base64': base64.b64encode(gif(4, 4)).decode()}}
            for path, words, document in (
                    ('theme', 'cannot read the theme file', {'theme': 'none.json'}), ('images.w', 'px per side', {'images': {'w': 'wide.gif'}}),
                    ('images.c', '', {'images': {'c': 'cut.png'}}), ('images.loop', 'is declared twice', {'images': {'loop': 'loop.gif'}, 'assets': inline})):
                with self.subTest(path), self.assertRaises(compiler.DesignOpsError) as caught:
                    compiler.compile_document({'ops': [TEXT], **document}, base)
                self.assertEqual([row['path'] for row in caught.exception.errors], [path])
                self.assertIn(words, caught.exception.errors[0]['message'])
            with mock.patch.object(compiler, 'LIMITS', {**compiler.LIMITS, 'maxAssetBytes': 8}):
                for document in ({'images': {'loop': 'loop.gif'}}, {'assets': inline}):
                    with self.assertRaisesRegex(compiler.DesignOpsError, 'is larger than 8 bytes'):
                        compiler.compile_document({'ops': [TEXT], **document}, base)

    def test_a_look_names_what_it_wants(self):
        plan = 'a' * 32
        self.assertEqual(compiler.compile_look(render=['1:2'], reconcile=plan, lists=['fonts']), {'render': [{'target': '1:2', 'format': 'PNG'}], 'reconcile': plan, 'list': ['fonts']})
        for words, request in (('32-digit plan id', {'reconcile': 'x'}), ("did you mean 'styles'", {'lists': ['style']}), ('at least one of', {})):
            with self.assertRaisesRegex(compiler.DesignOpsError, words):
                compiler.compile_look(**request)


class DeclarationTest(unittest.TestCase):
    """The reader of the typings, on the declaration forms that Figma uses."""

    def problems(self, value, declaration):
        errors, references = [], []
        types.typings().check(value, declaration, 'at', lambda *row: errors.append(row), lambda *row: references.append(row))
        return errors

    def test_forms(self):
        for declaration, good, bad in (
                ("'a' | 'b'", 'a', 'c'), ('1 | 2.5', 2.5, 3), ('true', True, False), ('readonly (string | null)[]', ['a', None], [1]), ('[number, string]', [1, 'a'], [1]),
                ('{ readonly a: number, b?: string }', {'a': 1}, {'b': 'x'}), ('{ a: number } & { b: string }', {'a': 1, 'b': 'x'}, {'a': 1}),
                ("{ [key in 'a' | 'b']: number }", {'a': 1}, {'c': 1}), ('Record<string, number>', {'x': 1}, {'x': 'y'}), ('Partial<RGB>', {'r': 1, 'g': 0, 'b': 0}, 3),
                ('ReadonlyArray<number>', [1], 'x'), ('number', 1, float('inf')), ('number', 1, True), ('number | null', None, {}), ('string', 'x', None),
                ("PluginAPI['mixed'] | string", 'x', 4), ('undefined | boolean', False, 'no')):
            with self.subTest(declaration):
                self.assertEqual(self.problems(good, declaration), [])
                self.assertEqual(len(self.problems(bad, declaration)), 1)
        self.assertEqual(self.problems(object(), 'any'), [])

    def test_a_form_that_is_not_known_stops_the_check(self):
        for declaration, words in (('a @ b', 'Unsupported declaration syntax near'), ('Array<string', "Expected '>'"), ('=> string', 'Unsupported declaration token'), ('Strnig', 'Strnig is not in the pinned typings')):
            with self.assertRaisesRegex(ValueError, words):
                types.typings().check('x', declaration, 'at', None, None)

    def test_a_reference_needs_a_place_that_takes_it(self):
        for value, declaration, words in (({'$var': ''}, 'string', 'non-empty string'), ({'$var': 'a'}, 'number', 'cannot bind a variable here'),
                                          ({'$ref': 'a'}, 'number', '$ref is not allowed here'), ({'$image': 'a'}, 'string', 'belongs in imageHash')):
            self.assertIn(words, self.problems(value, declaration)[0][1])

    def test_a_message_names_the_expected_form(self):
        describe = types.typings().describe
        for declaration, words in (('1 | string', '1 | string'), ('number[]', '[number]'), ('[number, 2]', '[number, 2]'), ('Array<string>', '[string]'), ('{ a?: number }', '{a?: number}'),
                                   ('RGB', 'RGB'), ('any', 'any'), (types.typings().named('RGB'), 'RGB'), ("PluginAPI['mixed']", 'never')):
            self.assertEqual(describe(declaration), words)
        self.assertIn("needs 'type': one of", self.problems({'color': 1}, 'SolidPaint | ImagePaint')[0][1])


if __name__ == '__main__':
    unittest.main()
