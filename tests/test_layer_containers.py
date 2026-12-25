"""The declared container tree of a draft: how it places its children and what it refuses."""
import copy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import design_directions as directions

NO_PADDING = [0, 0, 0, 0]


def layers():
    return [{'id': name, 'x': 0, 'y': 0, 'w': width, 'h': height} for name, width, height in (('a', 30, 10), ('b', 50, 20), ('c', 20, 30))]


def flow(direction, key='row', children=('a', 'b', 'c'), parent=None, **fields):
    outside = {name: fields.pop(name) for name in ('origin', 'box') if name in fields}
    return {'key': key, 'kind': 'auto-layout', 'parent': parent, 'children': list(children), **outside,
            'layout': {'direction': direction, 'gap': 5, 'padding': NO_PADDING, 'width': 'hug', 'height': 'hug', **fields}}


def group(key='set', children=('a', 'b'), parent=None, **fields):
    return {'key': key, 'kind': 'group', 'parent': parent, 'children': list(children), **fields}


def solve(*containers, rows=None):
    return directions.solve_container_geometry({'layers': layers() if rows is None else rows, 'containers': list(containers)})


class ContainerPlacementTests(unittest.TestCase):
    def test_children_follow_the_declared_flow(self):
        frame = {'key': 'card', 'kind': 'frame', 'parent': None, 'children': ['a'], 'box': [0, 0, 100, 100], 'origin': [5, 6]}
        for name, containers, expected in (
                ('padded row', [flow('HORIZONTAL', origin=[100, 200], padding=[1, 2, 3, 4])], {'a': (104, 201), 'b': (139, 201), 'c': (194, 201)}),
                ('stack from its box', [flow('VERTICAL', auto_solve=True, box=[10, 20, 100, 100])], {'a': (10, 20), 'b': (10, 35), 'c': (10, 60)}),
                ('stack where it stands', [flow('VERTICAL', auto_solve=True, padding=[1, 1, 1, 1])], {'a': (0, 0), 'b': (0, 15), 'c': (0, 40)}),
                ('wrap at the box width', [flow('HORIZONTAL', auto_solve=True, wrap=True, counter_gap=7, box=[0, 0, 90, 100])], {'a': (0, 0), 'b': (35, 0), 'c': (0, 27)}),
                ('wrap at the maximum width', [flow('HORIZONTAL', auto_solve=True, wrap=True, max_width=40)], {'a': (0, 0), 'b': (0, 15), 'c': (0, 40)}),
                ('wrap without a limit', [flow('HORIZONTAL', auto_solve=True, wrap=True)], {'a': (0, 0), 'b': (35, 0), 'c': (90, 0)}),
                ('grid', [flow('GRID', auto_solve=True, columns=2, column_gap=4, row_gap=6)], {'a': (0, 0), 'b': (34, 0), 'c': (0, 26)}),
                ('group', [group(origin=[50, 60])], {'a': (50, 60), 'b': (50, 60), 'c': (0, 0)}), ('frame', [frame], {'a': (5, 6), 'b': (0, 0)}),
                ('nested stack', [flow('HORIZONTAL', children=['stack', 'c'], origin=[10, 10]), flow('VERTICAL', 'stack', ['a', 'b'], 'row', auto_solve=True, gap=0)], {'a': (10, 10), 'b': (10, 20), 'c': (65, 10)}),
                ('moved twice', [flow('HORIZONTAL', children=['set', 'c'], origin=[10, 10]), group(parent='row', origin=[40, 40])], {'a': (10, 10), 'b': (10, 10), 'c': (65, 10)}),
                ('moved back', [flow('HORIZONTAL', children=['set', 'c'], origin=[0, 0]), group(parent='row', origin=[40, 40])], {'a': (0, 0), 'c': (55, 0)}),
                ('group in a group', [flow('VERTICAL', children=['outer'], origin=[7, 8]), group('outer', ['inner'], 'row'), group('inner', ['a', 'b'], 'outer')], {'a': (7, 8), 'b': (7, 8)}),
                ('both groups moved', [group('outer', ['inner'], origin=[7, 8]), group('inner', ['a'], 'outer', origin=[3, 3])], {'a': (7, 8)})):
            with self.subTest(name):
                fixture = {'layers': layers(), 'containers': containers}
                before = copy.deepcopy(fixture)
                solved = directions.solve_container_geometry(fixture)
                placed = {row['id']: (row['x'], row['y']) for row in solved['layers']}
                self.assertEqual({key: placed[key] for key in expected}, expected)
                self.assertEqual(fixture, before)
                self.assertEqual(len(directions.normalize_layer_containers(solved)['containers']), len(containers))
        self.assertEqual(solve(frame)['containers'][0]['box'], [5, 6, 100, 100])

    def test_a_frame_in_a_moved_frame_keeps_its_place_in_that_frame(self):
        def frame(key, children, parent, box, **fields):
            return {'key': key, 'kind': 'frame', 'parent': parent, 'children': children, 'box': box, **fields}
        rows = [{'id': 'a', 'x': 20, 'y': 20, 'w': 30, 'h': 10}]
        inner = frame('inner', ['a'], 'outer', [5, 5, 50, 50])
        for name, containers, boxes, placed in (
                ('frame in a frame', [frame('outer', ['inner'], None, [10, 10, 100, 100], origin=[110, 10]), inner], {'outer': [110, 10, 100, 100], 'inner': [5, 5, 50, 50]}, (120, 20)),
                ('group between', [frame('outer', ['set'], None, [10, 10, 100, 100], origin=[110, 10]), group(children=['inner'], parent='outer'), {**inner, 'parent': 'set'}], {'inner': [5, 5, 50, 50]}, (120, 20)),
                ('stack between', [frame('outer', ['row'], None, [10, 10, 100, 100], origin=[110, 10]), flow('VERTICAL', children=['inner'], parent='outer', origin=[17, 18]), {**inner, 'parent': 'row'}], {'inner': [7, 8, 50, 50]}, (122, 23)),
                ('own place', [frame('outer', ['inner'], None, [10, 10, 100, 100], origin=[110, 10]), {**inner, 'origin': [8, 9]}], {'inner': [8, 9, 50, 50]}, (123, 24))):
            with self.subTest(name):
                solved = solve(*containers, rows=rows)
                self.assertEqual({row['key']: row['box'] for row in solved['containers'] if row['key'] in boxes}, boxes)
                self.assertEqual((solved['layers'][0]['x'], solved['layers'][0]['y']), placed)
                self.assertEqual(solved['containers'][0]['origin'], [110, 10])
                self.assertEqual(directions.solve_container_geometry(solved), solved)

    def test_a_frame_with_its_own_origin_moves_once_with_its_container(self):
        def card(key, child, y, parent):
            return {'key': key, 'kind': 'frame', 'parent': parent, 'children': [child], 'box': [0, 0, 40, 30], 'origin': [16, y]}
        rows = [{'id': 'a', 'x': 0, 'y': 0, 'w': 10, 'h': 10}, {'id': 'b', 'x': 0, 'y': 0, 'w': 10, 'h': 10}]
        for name, outer, expected in (
                ('stack', flow('VERTICAL', children=['one', 'two'], auto_solve=True, gap=8), [[16, 16, 40, 30], [16, 54, 40, 30]]),
                ('stack with its own origin', flow('VERTICAL', children=['one', 'two'], origin=[100, 100], gap=8), [[100, 100, 40, 30], [100, 138, 40, 30]]),
                ('group', group(children=['one', 'two'], origin=[100, 100]), [[100, 100, 40, 30], [100, 138, 40, 30]])):
            with self.subTest(name):
                solved = solve(outer, card('one', 'a', 16, outer['key']), card('two', 'b', 54, outer['key']), rows=rows)
                self.assertEqual([row['box'] for row in solved['containers'][1:]], expected)
                self.assertEqual([[row['x'], row['y']] for row in solved['layers']], [box[:2] for box in expected])
                self.assertEqual(len(directions.normalize_layer_containers(solved)['containers']), 3)

    def test_a_tree_without_a_request_is_returned_as_it_is(self):
        for fixture in ({'layers': layers(), 'containers': []}, {'layers': layers(), 'containers': [group()]}, None):
            self.assertIs(directions.solve_container_geometry(fixture), fixture)

    def test_a_declaration_that_cannot_be_solved_moves_nothing_and_is_refused(self):
        unsized = [{'id': 'a'}, *layers()[1:]]
        for message, containers, rows in (
                ('missing target: gone', [flow('VERTICAL', children=['a', 'gone'], auto_solve=True)], None), ('auto-layout declaration', [flow('VERTICAL', auto_solve=True, padding=[-1, 0, 0, 0])], None),
                ('auto-layout declaration', [flow('VERTICAL', auto_solve=True, gap=-1)], None), ('grid columns required', [flow('GRID', auto_solve=True, columns=0)], None), ('auto-layout declaration', [flow('GRID', auto_solve=True, columns=1, row_gap=-1)], None),
                ('counter_gap must be finite', [flow('HORIZONTAL', auto_solve=True, wrap=True, counter_gap=-1)], None), ('container children required', [flow('VERTICAL', children=[], auto_solve=True)], None),
                ('container children required', [flow('VERTICAL', children=['set'], auto_solve=True), group(children=[], parent='row')], None), ('container children required', [flow('VERTICAL', children=['set'], origin=[0, 0]), group(children=[], parent='row', box=[0, 0, 5, 5])], None),
                ('cycle: one', [flow('VERTICAL', 'one', ['two'], 'two', auto_solve=True), flow('VERTICAL', 'two', ['one'], 'one', auto_solve=True)], None),
                ('duplicate or invalid container key', [flow('VERTICAL', children=['gone'], auto_solve=True), 'stack'], None), ('duplicate or invalid container key', [group('a', ['b'], origin=[0, 0])], None),
                (None, [flow('VERTICAL', auto_solve=True)], unsized)):
            with self.subTest(message):
                solved = solve(*containers, rows=rows)
                self.assertEqual(solved['layers'], rows or layers())
                if message:
                    with self.assertRaisesRegex(ValueError, message):
                        directions.normalize_layer_containers(solved)
        with self.assertRaisesRegex(ValueError, r'valid origin \[x, y\] required: row'):
            solve(flow('VERTICAL', origin=[1]))


class ContainerRefusalTests(unittest.TestCase):
    def refused(self, message, *containers, rows=None):
        with self.subTest(message), self.assertRaisesRegex(ValueError, message):
            directions.normalize_layer_containers({'layers': layers() if rows is None else rows, 'containers': list(containers)})

    def test_the_tree_names_each_layer_and_container_once(self):
        for fixture, message in ((None, 'layer fixture required'), ({'layers': {}}, 'layers and containers are required')):
            with self.assertRaisesRegex(ValueError, message):
                directions.normalize_layer_containers(fixture)
        self.refused('duplicate or invalid layer', rows=[{'id': 'a'}, {'id': 'a'}])
        self.refused('duplicate or invalid container key', group(), group())
        self.refused('container children required: set', group(children=['a', 'a']))
        self.refused('duplicate parent: a', group(), group('second', ['a']))
        self.refused('parent mismatch: inner', group('outer', ['inner']), group('inner', ['a']))
        self.refused('invalid parent: set', group(parent=''))
        self.refused('missing parent: set', group(parent='gone'))
        self.refused('cycle or disconnected container', group('outer', ['b']), group('inner', ['a'], 'outer'))

    def test_each_kind_declares_only_valid_values(self):
        frame = {'key': 'card', 'kind': 'frame', 'parent': None, 'children': ['a'], 'box': [0, 0, 40, 40]}
        self.refused('unsupported container: card', {**frame, 'kind': 'stack'})
        self.refused('group cannot own layout, fill, or clip: set', group(clip=True))
        self.refused('frame box required: card', {**frame, 'box': [0, 0, 0, 40]})
        self.refused('frame clip must be boolean: card', {**frame, 'clip': 'yes'})
        self.refused('scroll requires a clipped frame', {**frame, 'scroll': 'vertical'})
        self.refused('fill requires a declared Auto Layout parent: row', flow('VERTICAL', width='fill'))
        for message, direction, fields in (
                ('auto-layout declaration required', 'DIAGONAL', {}), ('grid columns required', 'GRID', {}), ('grid rows must be positive int', 'GRID', {'columns': 1, 'rows': 0}), ('auto-layout declaration required', 'GRID', {'columns': 1, 'column_gap': -1}),
                ('wrap must be boolean', 'HORIZONTAL', {'wrap': 'yes'}), ('wrap requires HORIZONTAL direction', 'VERTICAL', {'wrap': True}), ('counter_gap must be finite', 'HORIZONTAL', {'counter_gap': None}), ('max_height must be finite', 'VERTICAL', {'max_height': -1}),
                ('min_width exceeds max_width', 'VERTICAL', {'min_width': 9, 'max_width': 8}), ('min_height exceeds max_height', 'VERTICAL', {'min_height': 9, 'max_height': 8})):
            self.refused(message + ': row' if message != 'counter_gap must be finite' and message != 'max_height must be finite' else message, flow(direction, **fields))

    def test_pinned_geometry_must_follow_the_flow(self):
        for direction, fields in (('VERTICAL', {}), ('HORIZONTAL', {}), ('GRID', {'columns': 2}), ('HORIZONTAL', {'wrap': True})):
            self.refused('declared flow contradicts pinned geometry: row', flow(direction, **fields))


if __name__ == '__main__':
    unittest.main()
