"""What the refactor planner skips, refuses and reports. Synthetic page data, never live Figma evidence."""
import contextlib
import copy
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'tools'), str(ROOT / 'tests')]
import figma_refactor as refactor
import native_edit
from refactor_page import instance_rows

SHADOW = {'type': 'DROP_SHADOW', 'visible': True, 'radius': 4, 'color': {'r': 0, 'g': 0, 'b': 0, 'a': 0.25}, 'offset': {'x': 0, 'y': 4}, 'spread': 0, 'blendMode': 'NORMAL'}


def paint(value=0.5, **extra):
    return {'type': 'SOLID', 'color': {'r': value, 'g': 0.2, 'b': 0.1}, **extra}


def layer(identity, parent='0:1', kind='RECTANGLE', box=(0, 0, 10, 10), **extra):
    return {'id': identity, 'parentId': parent, 'type': kind, 'name': identity, **dict(zip(('x', 'y', 'width', 'height'), box)), 'boundVariables': {}, 'look': {}, **extra}


def page(*layers):
    return {'pageId': '0:1', 'nodes': [{'id': '0:1', 'type': 'PAGE'}, *layers], 'variables': []}


def boxes(*rects, **extra):
    """One free frame with a child per rectangle."""
    return page(layer('1:0', kind='FRAME', box=(0, 0, 400, 300), layoutMode='NONE'), *(layer(f'1:{at}', '1:0', box=box, **extra) for at, box in enumerate(rects, 1)))


def full_page():
    """Three text layers with one colour, type style, shadow and grid; a 2 x 2 tile frame; three cards with one label each."""
    text = {'fontName': {'family': 'Inter', 'style': 'Regular'}, 'fontSize': 14, 'lineHeight': {'unit': 'PIXELS', 'value': 20}, 'letterSpacing': {'unit': 'PIXELS', 'value': 0}}
    nodes = [layer(f'2:{at}', kind='TEXT', characters='a', fills=[paint(0.1)], effects=[SHADOW], look={'runs': [{**text, 'fills': [paint(0.1)]}]}, **text) for at in range(1, 4)]
    nodes += [layer(f'3:{at}', kind='FRAME', layoutMode='VERTICAL', itemSpacing=8, layoutGrids=[{'pattern': 'GRID', 'sectionSize': 8, 'visible': True, 'color': {'r': 1, 'g': 0, 'b': 0, 'a': 0.1}}]) for at in range(1, 4)]
    nodes += boxes((10, 10, 40, 40), (60, 10, 40, 40), (10, 70, 40, 40), (60, 70, 40, 40))['nodes'][1:]
    nodes.append(layer('4:0', kind='FRAME', box=(0, 400, 900, 300), layoutMode='HORIZONTAL', itemSpacing=20))
    for at in range(3):
        nodes += [layer(f'4:{10 + at}', '4:0', 'FRAME', (at * 220, 410, 200, 100), layoutMode='VERTICAL'),
                  layer(f'4:{20 + at}', f'4:{10 + at}', 'TEXT', (at * 220, 420, 100, 20), characters=f'Card {at}', visible=at != 1)]
    return page(*nodes)


def applied(plan, source):
    """The page a correct apply leaves, with the ids that each promotion received."""
    post, body = copy.deepcopy(source), plan['refactor']
    nodes = {node['id']: node for node in post['nodes']}
    post['styles'] = []
    for at, promotion in enumerate(body['variable_promotions'], 1):
        post['variables'].append({'id': f'V:{at}', 'name': promotion['token_name']})
        alias = {'type': 'VARIABLE_ALIAS', 'id': f'V:{at}'}
        for binding in promotion['bindings']:
            node = nodes[binding['node_id']]
            if binding['field'] in ('fills', 'strokes'):
                node[binding['field']][binding['paint_index']]['boundVariables'] = {'color': alias}
            else:
                node['boundVariables'][binding['field']] = [alias]
    for key, field in (('text_style_promotions', 'textStyleId'), ('effect_style_promotions', 'effectStyleId'), ('grid_style_promotions', 'gridStyleId')):
        for at, promotion in enumerate(body[key], 1):
            post['styles'].append({'id': f'S:{key}{at}', 'name': promotion['style_name'], **({'effects': promotion['effects']} if 'effects' in promotion else {})})
            for identity in promotion['node_ids']:
                nodes[identity][field] = f'S:{key}{at}'
    for extraction in body['component_extractions']:
        for at, target in enumerate(extraction['instance_targets'], 1):
            values = {prop['name'] + '#1:0': {'value': target.get('property_values', {}).get(prop['name'], prop['default_value'])} for prop in extraction['component_properties']}
            post['nodes'] += instance_rows(post['nodes'], target['node_id'], f'9:{at}', refactorTargetKey=target['node_id'], componentProperties=values)
    for conversion in body['auto_layout_conversions']:
        top, right, bottom, left = conversion['padding']
        nodes[conversion['frame_id']].update(layoutMode=conversion['direction'], paddingTop=top, paddingRight=right, paddingBottom=bottom, paddingLeft=left,
            gridColumnCount=conversion.get('grid_columns'), gridRowCount=conversion.get('grid_rows'), gridColumnGap=conversion.get('column_gap'), gridRowGap=conversion.get('row_gap'), minWidth=320, primaryAxisAlignItems='MIN')
    return post


class RefactorTests(unittest.TestCase):
    def setUp(self):
        self.source = full_page()
        self.plan = refactor.plan(self.source, 'file123', '0:1')
        self.body = self.plan['refactor']
        conversion, = self.body['auto_layout_conversions']
        conversion.update(min_width=320, primary_axis_align='MIN')

    def test_free_frames_become_the_layout_they_already_look_like(self):
        for name, rects, expected in (
                ('grid', ((10, 10, 40, 40), (60, 10, 40, 40), (10, 70, 40, 40), (60, 70, 40, 40)), {'direction': 'GRID', 'grid_columns': 2, 'grid_rows': 2, 'column_gap': 10, 'row_gap': 20, 'padding': [10, 300, 190, 10], 'ordered_children': ['1:1', '1:2', '1:3', '1:4']}),
                ('names in equal columns', ((10, 10, 40, 40), (110, 10, 70, 40), (10, 70, 55, 40), (110, 70, 60, 40)), {'direction': 'GRID', 'column_gap': 30, 'row_gap': 20}),
                ('a narrow and a wide column', ((16, 16, 40, 40), (72, 16, 200, 40), (16, 76, 40, 40), (72, 76, 200, 40)), {'direction': 'HORIZONTAL', 'wrap': True, 'gap': 16}),
                ('columns that only values share', ((16, 16, 40, 40), (72, 16, 200, 40), (16, 76, 25, 40), (72, 76, 200, 40)), None),
                ('column', ((10, 10, 40, 40), (10, 60, 60, 40)), {'direction': 'VERTICAL', 'gap': 10, 'ordered_children': ['1:1', '1:2'], 'before_places': [['1:0', 0, 0, 400, 300], ['1:1', 10, 10, 40, 40], ['1:2', 10, 60, 60, 40]]}),
                ('centred row', ((24, 12, 40, 40), (80, 16, 100, 32)), {'direction': 'HORIZONTAL', 'gap': 16, 'counter_axis_align': 'CENTER'}),
                ('labels on one bottom line', ((24, 12, 40, 20), (80, 18, 100, 14)), {'direction': 'HORIZONTAL', 'counter_axis_align': 'MAX'}),
                ('uneven gaps', ((24, 12, 40, 40), (80, 12, 60, 40), (300, 12, 90, 40)), None),
                ('indented row', ((16, 16, 300, 24), (40, 56, 240, 40), (16, 112, 200, 24)), None),
                ('rows that wrap', ((16, 16, 100.3, 32), (124.6, 16, 120.3, 32), (253.2, 16, 80, 32), (16, 64, 90, 32)), {'wrap': True, 'gap': 8, 'counter_axis_spacing': 16, 'padding': [16, 67, 204, 16]}),
                ('a short row above a long one', ((16, 16, 60, 32), (16, 64, 90, 32), (118, 64, 60, 32)), None),
                ('stairs', ((0, 0, 40, 40), (200, 60, 40, 40)), None),
                ('a tall neighbour', ((0, 0, 100, 100), (120, 0, 100, 20), (120, 50, 100, 20)), None),
                ('no size', ((0, 0, 40, 40), (0, 60, 0, 40)), None),
                ('overlap', ((0, 0, 40, 40), (20, 20, 40, 40)), None)):
            with self.subTest(name):
                result = refactor.diagnose(boxes(*rects))
                if expected is None:
                    self.assertEqual((result['auto_layout_conversions'], result['skipped_reasons']), ([], [{'frame_id': '1:0', 'reason': 'overlapping-or-irregular'}]))
                else:
                    self.assertEqual({key: result['auto_layout_conversions'][0][key] for key in expected}, expected)
        # A native read counts x and y from the parent, and gives the place on the page in absoluteBoundingBox.
        nested = boxes((24, 12, 40, 40), (80, 12, 100, 40))
        for node, box in zip(nested['nodes'][1:], ((500, 700, 400, 300), (524, 712, 40, 40), (580, 712, 100, 40))):
            node['absoluteBoundingBox'] = dict(zip(('x', 'y', 'width', 'height'), box))
        nested['nodes'][1].update(x=500, y=700)
        self.assertEqual(refactor.diagnose(nested)['auto_layout_conversions'][0]['padding'], [12, 220, 248, 24])
        nested['nodes'][1].update(width=300, height=400)
        self.assertEqual(refactor.diagnose(nested)['auto_layout_conversions'], [])
        masked = refactor.diagnose(boxes((0, 0, 40, 40), (0, 60, 40, 40), isMask=True))
        self.assertEqual(masked['skipped_reasons'], [{'frame_id': '1:0', 'reason': 'contains-mask'}])
        # The last layers of a scrolling screen are fixed, and Auto Layout would sort them.
        fixed = boxes((0, 0, 50, 50), (60, 0, 50, 50))
        fixed['nodes'][1]['look'] = {'numberOfFixedChildren': 1}
        self.assertEqual((refactor.diagnose(fixed)['auto_layout_conversions'], refactor.diagnose(fixed)['skipped_reasons']), ([], [{'frame_id': '1:0', 'reason': 'contains-fixed-layers'}]))
        for sizing in ('FILL', 'FIXED'):
            grouped = boxes((0, 0, 50, 50), (60, 0, 50, 50))
            grouped['nodes'][1]['parentId'] = '5:1'
            grouped['nodes'] += [layer('5:0', kind='GROUP', layoutSizingHorizontal=sizing), layer('5:1', '5:0', 'GROUP')]
            result = refactor.diagnose(grouped)
            self.assertEqual((len(result['auto_layout_conversions']), result['skipped_reasons']), (0, [{'frame_id': '1:0', 'reason': 'inside-a-group-that-fills'}]) if sizing == 'FILL' else (1, []))
        unplaced = boxes((10, 10, 40, 40), (60, 10, 40, 40))
        del unplaced['nodes'][1]['width']
        self.assertEqual(refactor.diagnose(unplaced)['auto_layout_conversions'][0]['padding'], [0, 0, 0, 0])
        self.assertEqual(refactor.diagnose(boxes((10, 10, 40, 40), (60, 10, 40, 40)), max_conversions=0)['auto_layout_conversions'], [])

    def test_only_loose_repeated_paints_become_variables(self):
        def promoted(change=None, kind='RECTANGLE', field='fills'):
            rows = [layer(f'2:{at}', kind=kind, **{field: [paint()]}) for at in range(3)]
            if change:
                change(rows[0])
            return [(row['token_name'], row['scopes']) for row in refactor.diagnose(page(layer('5:0', kind='INSTANCE'), *rows))['variable_promotions']]
        self.assertEqual(promoted(), [('color/surface-1', ['FRAME_FILL', 'SHAPE_FILL'])])
        self.assertEqual(promoted(kind='TEXT'), [('color/ink-1', ['TEXT_FILL'])])
        self.assertEqual(promoted(field='strokes'), [('color/stroke-1', ['STROKE_COLOR'])])
        self.assertEqual(promoted(lambda row: row.update(type='TEXT')), [('color/ink-1', ['TEXT_FILL', 'FRAME_FILL', 'SHAPE_FILL'])])
        for change in (lambda row: row.update(fillStyleId='S:1'), lambda row: row['fills'][0].update(visible=False), lambda row: row['fills'][0].update(opacity=0),
                       lambda row: row['fills'][0].update(boundVariables={'color': {'id': 'V:1'}}), lambda row: row['fills'][0].update(color={'r': 1}), lambda row: row.update(parentId='5:0')):
            self.assertEqual(promoted(change), [])
        spaced = page(*(layer(f'2:{at}', kind='FRAME', layoutMode='HORIZONTAL', itemSpacing=8, boundVariables={'itemSpacing': {'id': 'V:1'}} if at == 0 else {}) for at in range(3)))
        self.assertEqual(refactor.diagnose(spaced)['variable_promotions'], [])

    def test_a_radius_is_bound_at_each_corner(self):
        def cards(alias=None, corners=refactor.CORNERS):
            return page(*(layer(f'2:{at}', kind='FRAME', cornerRadius=8, boundVariables={corner: alias for corner in corners} if alias else {}) for at in range(3)))
        for corners in (refactor.CORNERS, refactor.CORNERS[:1], ('cornerRadius',)):
            self.assertEqual(refactor.diagnose(cards({'id': 'V:user'}, corners))['variable_promotions'], [])
        plan = refactor.plan(cards(), 'file123', '0:1')
        self.assertEqual([row['token_name'] for row in plan['refactor']['variable_promotions']], ['radius/8'])
        variables = [{'id': 'V:1', 'name': 'radius/8'}]
        self.assertEqual(refactor.verify(plan, {**cards({'id': 'V:1'}), 'variables': variables})['errors'], [])
        for wrong in (cards(), cards({'id': 'V:user'}), cards({'id': 'V:1'}, refactor.CORNERS[:3])):
            self.assertEqual(refactor.verify(plan, {**wrong, 'variables': variables})['errors'], [f'unbound-refactored-property: 2:{at}.cornerRadius' for at in range(3)])

    def test_text_with_a_look_that_the_new_style_would_remove_keeps_it(self):
        # Every setting that a text style of Figma has, but not the four that the new style takes from the text.
        settings = json.loads((ROOT / 'library/design-ops/contract.json').read_text())['styleProps'].items()
        reset = {name for name, row in settings if 'TEXT' in row['on']} - {'name', 'description', 'descriptionMarkdown', 'documentationLinks', 'fontName', 'fontSize', 'lineHeight', 'letterSpacing'}
        self.assertGreaterEqual(reset, {'paragraphIndent', 'listSpacing', 'textWrapStyle', 'textCase', 'leadingTrim'})
        layer_settings = {'leadingTrim', 'hangingList', 'hangingPunctuation'}
        for change in (*({name: 'other'} for name in reset), {'boundVariables': {'fontSize': {'id': 'V:user'}}}, {'boundVariables': {'fontFamily': {'id': 'V:user'}}}, {'lineHeight': {'unit': 'PIXELS', 'value': 30}, 'end': 2}):
            with self.subTest(change):
                source = full_page()
                source['nodes'].append(layer('2:4', kind='TEXT', characters='a', textCase='ORIGINAL', textDecoration='NONE', paragraphSpacing=0, **{key: source['nodes'][1][key] for key in ('fontName', 'fontSize', 'lineHeight', 'letterSpacing', 'look')}))
                source = copy.deepcopy(source)
                self.assertEqual(refactor.diagnose(source)['text_style_promotions'][0]['node_ids'], ['2:1', '2:2', '2:3', '2:4'])
                look = source['nodes'][2]['look']
                if set(change) <= layer_settings:
                    look.update(change)
                else:
                    look['runs'].append({**look['runs'][0], **change})
                self.assertEqual(refactor.diagnose(source)['text_style_promotions'][0]['node_ids'], ['2:1', '2:3', '2:4'])
        source = full_page()
        source['nodes'][2]['look']['runs'][0]['boundVariables'] = {'fills': {'id': 'V:user'}}
        self.assertEqual(refactor.diagnose(source)['text_style_promotions'][0]['node_ids'], ['2:1', '2:2', '2:3'])
        # Another weight of the same variable font is another style.
        source['nodes'][2]['fontName'] = {**source['nodes'][2]['fontName'], 'variationSettings': {'wght': 450}}
        self.assertEqual(refactor.diagnose(source)['text_style_promotions'], [])

    def test_a_grid_with_an_automatic_count_stays_on_its_frames(self):
        source = full_page()
        auto = {'pattern': 'COLUMNS', 'alignment': 'MIN', 'sectionSize': 60, 'gutterSize': 24, 'count': None, 'offset': 64, 'visible': True}
        source['nodes'] += [layer(f'5:{at}', kind='FRAME', layoutGrids=[auto]) for at in range(3)]
        styles = refactor.plan(source, 'file123', '0:1')['refactor']['grid_style_promotions']
        self.assertEqual([row['node_ids'] for row in styles], [['3:1', '3:2', '3:3']])

    def test_cards_that_an_instance_cannot_show_are_not_extracted(self):
        def cards(change=lambda rows, at: None):
            nodes = [layer('4:0', kind='FRAME', box=(0, 0, 900, 300), layoutMode='HORIZONTAL')]
            for at in range(3):
                x, card, body = at * 220, f'4:{10 + at}', f'4:{20 + at}'
                rows = {'card': layer(card, '4:0', 'FRAME', (x, 0, 200, 100), fills=[paint()]), 'body': layer(body, card, 'FRAME', (x, 0, 180, 80)),
                        'label': layer(f'4:{30 + at}', card, 'TEXT', (x, 80, 60, 20), characters=f'Card {at}', fills=[paint()]), 'title': layer(f'4:{40 + at}', body, 'TEXT', (x, 0, 60, 20), characters='Title')}
                rows.update({f'dot{dot}': layer(f'4:{50 + dot * 10 + at}', card, box=(x, 0, 8, 8)) for dot in range(6)})
                change(rows, at)
                nodes += rows.values()
            return [row['template_node_id'] for row in refactor.diagnose(page(*nodes))['component_extractions'] if row['template_node_id'] == '4:10']
        self.assertEqual(cards(), ['4:10'])
        for name, change in (
                ('nested text', lambda rows, at: rows['title'].update(characters=f'Title {at}')), ('nested visibility', lambda rows, at: rows['title'].update(visible=at != 1)),
                ('nested size', lambda rows, at: rows['title'].update(width=20 + at * 40)), ('nested fill', lambda rows, at: rows['title'].update(fills=[paint(at / 4)])),
                ('card fill', lambda rows, at: rows['card'].update(fills=[paint(at / 4)])), ('card radius', lambda rows, at: rows['card'].update(cornerRadius=at * 4)),
                ('label fill', lambda rows, at: rows['label'].update(fills=[paint(at / 4)])), ('label case', lambda rows, at: rows['label'].update(textCase=('ORIGINAL', 'UPPER', 'LOWER')[at])),
                ('nested component', lambda rows, at: rows['body'].update(type='INSTANCE', mainComponentId=f'9:{at}')), ('seventh child', lambda rows, at: rows['dot5'].update(fills=[paint(at / 4)])),
                *((f'{row} {field}', lambda rows, at, row=row, field=field, values=values: rows[row].update(look={field: values[at]})) for row, field, values in (
                    ('body', 'place', [[[1, 0, at], [0, 1, 0]] for at in range(3)]), ('card', 'size', [[200 + at, 100] for at in range(3)]), ('dot0', 'vectorNetwork', 'abc'), ('dot0', 'blendMode', 'abc'), ('card', 'strokeBottomWeight', range(3)),
                    ('label', 'runs', [[{'fontSize': 12, 'end': 2}, {'fontSize': 12 + at, 'end': 4}] for at in range(3)]), ('card', 'boundVariables', [{'itemSpacing': {'id': f'V:{at}'}} for at in range(3)]))),
                ('card variable', lambda rows, at: rows['card'].update(boundVariables={'cornerRadius': {'id': f'V:{at}'}})), ('a property that is new in the reading', lambda rows, at: rows['title'].update(wobble=at)),
                ('a text with two styles', lambda rows, at: rows['label'].update(look={'runs': [{'end': 2}, {'end': 6}]})), ('a link in a text', lambda rows, at: rows['label'].update(hyperlink={'type': 'URL', 'value': 'https://example.com'})),
                ('a link to a layer of the card', lambda rows, at: rows['dot0'].update(reactions=[{'actions': [{'type': 'NODE', 'destinationId': f'4:{20 + at}'}]}])),
                ('a text link to the card', lambda rows, at: rows['label'].update(look={'hyperlink': {'type': 'NODE', 'value': f'4:{10 + at}'}})), ('a pattern of the card', lambda rows, at: rows['dot0'].update(fills=[{'type': 'PATTERN', 'sourceNodeId': f'4:{10 + at}'}]))):
            with self.subTest(name):
                self.assertEqual(cards(change), [])
        # The place of a card, a new text and what the run sets again are no reason.
        for name, change in (
                ('place', lambda rows, at: rows['card'].update(x=at, look={'place': [[1, 0, at], [0, 1, 0]], 'constraints': {'horizontal': ('MIN', 'MAX', 'CENTER')[at], 'vertical': 'MIN'}})), ('text', lambda rows, at: rows['label'].update(look={'characters': f'{at}', 'size': [at, 20]})),
                ('layers in a row', lambda rows, at: (rows['card'].update(layoutMode='HORIZONTAL'), rows['dot0'].update(look={'place': [[1, 0, at], [0, 1, 0]]}))), ('filled width', lambda rows, at: rows['card'].update(width=200 + at, look={'layoutSizingHorizontal': 'FILL', 'size': [200 + at, 100]})),
                ('notes and links', lambda rows, at: rows['card'].update(annotations=[{'label': f'{at}'}], reactions=[{'actions': [{'type': 'NODE', 'destinationId': f'9:{at}'}]}]))):
            with self.subTest(name):
                self.assertEqual(cards(change), ['4:10'])

    def test_a_reading_of_an_earlier_version_gives_no_components_and_text_styles_and_says_so(self):
        for node in self.source['nodes']:
            node.pop('look', None)
        result = refactor.diagnose(self.source)
        self.assertEqual((result['component_extractions'], result['text_style_promotions'], result['skipped_reasons']), ([], [], [{'frame_id': '2:1', 'reason': 'old-reading-read-the-page-again'}]))
        self.assertTrue(result['variable_promotions'])

    def test_verify_compares_each_new_instance_with_its_card(self):
        def verified(change, plan=self.plan, receipt=None):
            post = applied(plan, self.source)
            change({node['id']: node for node in post['nodes']})
            return refactor.verify(plan, post, receipt)
        label = 'I9:1;4:21'
        for message, change in (
                ('look', lambda nodes: nodes[label]['look'].update(blendMode='MULTIPLY')), ('visible', lambda nodes: nodes[label].update(visible=True)), ('characters', lambda nodes: nodes[label].update(characters='Other')),
                ('width', lambda nodes: nodes['9:1'].update(width=190)), ('parent', lambda nodes: nodes['9:1'].update(parentId='1:0')), ('layers', lambda nodes: nodes[label].update(parentId='0:1'))):
            with self.subTest(message):
                error, = [row for row in verified(change)['errors'] if row.startswith('card-')]
                self.assertRegex(error, '^card-changed: 4:11: ' + message.replace('look', 'blendMode'))
        old = verified(lambda nodes: nodes['9:1'].pop('look'))
        self.assertEqual(old['errors'], ['old-reading-read-the-page-again: 4:11'])
        # Without the reading of the plan only the hidden card is left. One that fills its row has another width beside the other hidden cards.
        def filled(nodes, **look):
            nodes['4:11']['layoutSizingHorizontal'] = 'FILL'
            nodes['9:1'].update(layoutSizingHorizontal='FILL', width=190)
            nodes[label].update(width=90, look=look)
        self.assertEqual(verified(filled)['errors'], [])
        self.assertEqual(verified(lambda nodes: filled(nodes, blendMode='MULTIPLY'))['errors'], ['card-changed: 4:11: blendMode of 4:21'])
        # A variable of the card must stay. One that the run adds is fine.
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder).resolve() / 'page.json'
            for node in self.source['nodes']:
                if node['id'] in ('4:10', '4:11', '4:12'):
                    node['boundVariables'] = {'itemSpacing': {'id': 'V:user'}}
            source.write_text(json.dumps(self.source))
            plan = refactor.plan(self.source, 'file123', '0:1', readback_path=source)
            self.assertEqual(verified(lambda nodes: nodes['9:1'].update(boundVariables={'itemSpacing': {'id': 'V:user'}, 'width': {'id': 'V:1'}}), plan)['errors'], [])
            # The hidden card lost it too, so only the reading of the plan knows it.
            self.assertEqual(verified(lambda nodes: [nodes[at].update(boundVariables={}) for at in ('4:11', '9:1')], plan)['errors'], ['card-changed: 4:11: boundVariables of 4:11'])
        # A card that the run left alone is no error, and the result names it.
        kept = {'refactor': {'instances': [], 'kept_cards': [{'node_id': '4:11', 'reason': 'An instance would change the place.'}]}}
        result = verified(lambda nodes: nodes['9:1'].update(type='FRAME'), receipt=kept)
        self.assertEqual((result['errors'], result['kept_cards']), ([], kept['refactor']['kept_cards']))
        self.assertEqual(result['pictures_not_compared'], ['4:11', '4:12'])
        pictured = verified(lambda nodes: None, receipt={'refactor': {'pictures': {'4:11': ['a', 'b']}}})
        self.assertEqual((pictured['errors'], pictured['pictures_not_compared']), (['card-picture-changed: 4:11'], ['4:12']))

    def test_auto_layout_may_move_a_card_by_a_little_only(self):
        nodes = {node['id']: node for node in self.source['nodes']}
        nodes['4:0']['layoutMode'] = 'NONE'
        for at in range(3):
            nodes[f'4:{10 + at}']['look']['place'] = [[1, 0, at * 220], [0, 1, 10]]
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder).resolve() / 'page.json'
            source.write_text(json.dumps(self.source))
            plan = refactor.plan(self.source, 'file123', '0:1', readback_path=source)
            for place, errors in (([[1, 0, 222], [0, 1, 10]], []), ([[1, 0, 225], [0, 1, 10]], ['card-changed: 4:11: place']), ([[0, -1, 220], [1, 0, 10]], ['card-changed: 4:11: place'])):
                with self.subTest(place):
                    post = applied(plan, self.source)
                    next(node for node in post['nodes'] if node['id'] == '9:1')['look']['place'] = place
                    self.assertEqual([row for row in refactor.verify(plan, post)['errors'] if row.startswith('card-')], errors)

    def test_two_labels_with_one_name_get_two_properties(self):
        source = full_page()
        for at in range(3):
            source['nodes'].append(layer(f'4:{30 + at}', f'4:{10 + at}', 'TEXT', (at * 220, 450, 100, 20), characters=f'Note {at}'))
        for node in source['nodes']:
            if node.get('parentId') in ('4:10', '4:11', '4:12'):
                node['name'] = 'Label'
        extraction, = refactor.diagnose(source)['component_extractions']
        self.assertEqual([(row['name'], row['type']) for row in extraction['component_properties']], [('Label', 'TEXT'), ('show_Label', 'BOOLEAN'), ('Label_2', 'TEXT')])
        self.assertEqual(extraction['instance_targets'][0]['property_values'], {'Label': 'Card 1', 'show_Label': False, 'Label_2': 'Note 1'})

    def test_a_page_that_got_every_change_passes(self):
        result = refactor.verify(self.plan, applied(self.plan, self.source))
        self.assertEqual((result['passed'], result['errors']), (True, []))
        self.assertEqual({row['kind'] for row in result['checks']}, {'variable-binding', 'component-instance', 'component-property', 'text-style', 'effect-style', 'grid-style', 'auto-layout'})
        self.assertEqual(self.body['text_style_promotions'][0]['lineHeight'], {'unit': 'PIXELS', 'value': 20})
        post = applied(self.plan, self.source)
        post['collections'] = [{'id': 'C:1', 'name': 'Refactored Tokens'}, {'id': 'C:2', 'name': 'Brand'}]
        for variable in post['variables']:
            variable['variableCollectionId'] = 'C:1'
        post['variables'] += [{**variable, 'id': 'old', 'variableCollectionId': 'C:2'} for variable in post['variables']]
        self.assertEqual(refactor.verify(self.plan, post)['errors'], [])

    def test_each_missing_or_different_result_is_named(self):
        def node(identity, **fields):
            return lambda post: next(row for row in post['nodes'] if row['id'] == identity).update(fields)

        def drop(identity):
            return lambda post: post.update(nodes=[row for row in post['nodes'] if row['id'] != identity])
        text_style, effect_style = self.body['text_style_promotions'][0]['style_name'], self.body['effect_style_promotions'][0]['style_name']
        cases = (
            ('missing-promoted-variable: color/ink-1', lambda post: post['variables'].pop(0)), ('missing-bound-node: 2:1', drop('2:1')),
            ('unbound-refactored-property: 2:1.fills', node('2:1', fills=[])), ('unbound-refactored-property: 3:1.itemSpacing', node('3:1', boundVariables={'itemSpacing': []})),
            ('missing-extracted-instance: 4:11', drop('9:1')), ('missing-component-property: 9:1.420', node('9:1', componentProperties={'other': 1})),
            ('missing-promoted-text-style: 2:1', node('2:1', textStyleId='')), ('mismatched-promoted-text-style-name: 2:1', lambda post: next(row for row in post['styles'] if row['name'] == text_style).update(name='Else')),
            ('missing-promoted-effect-style: 2:1', node('2:1', effectStyleId=None)), (f'mismatched-promoted-effect-style-name: {effect_style}', lambda post: next(row for row in post['styles'] if row['name'] == effect_style).update(name='Else')),
            ('mismatched-effect-style-node-effects: 2:1', node('2:1', effects=[{**SHADOW, 'radius': 9}])),
            ('unconverted-autolayout: 1:0', node('1:0', layoutMode='NONE')), ('autolayout-grid-columns-mismatch: 1:0', node('1:0', gridColumnCount=3)), ('autolayout-grid-rows-mismatch: 1:0', node('1:0', gridRowCount=3)),
            ('autolayout-grid-column-gap-mismatch: 1:0', node('1:0', gridColumnGap=0)), ('autolayout-grid-row-gap-mismatch: 1:0', node('1:0', gridRowGap=0)),
            ('autolayout-paddingLeft-mismatch: 1:0', node('1:0', paddingLeft=99)), ('autolayout-primaryAxisAlignItems-mismatch: 1:0', node('1:0', primaryAxisAlignItems='MAX')), ('autolayout-minWidth-mismatch: 1:0', node('1:0', minWidth=1)),
        )
        for message, change in cases:
            with self.subTest(message):
                post = applied(self.plan, self.source)
                change(post)
                result = refactor.verify(self.plan, post)
                self.assertFalse(result['passed'])
                self.assertTrue(any(error.startswith(message) for error in result['errors']), result['errors'])
        for identity in ('2:1', '2:2', '2:3'):
            node(identity, effectStyleId=None)(post)
        self.assertEqual(sum('missing-promoted-effect-style' in error for error in refactor.verify(self.plan, post)['errors']), 3)
        row = {**self.body['auto_layout_conversions'][0], 'direction': 'HORIZONTAL', 'gap': 10, 'counter_axis_spacing': 20, 'wrap': True}
        self.body['auto_layout_conversions'] = [row]
        node('1:0', layoutMode='HORIZONTAL', itemSpacing=1, counterAxisSpacing=1, layoutWrap='NO_WRAP')(post)
        errors = refactor.verify(self.plan, post)['errors']
        for part in ('wrap', 'counter-spacing', 'gap'):
            self.assertIn(f'autolayout-{part}-mismatch: 1:0', errors)

    def test_what_the_readback_does_not_say_is_named_and_does_not_pass(self):
        text_style, effect_style = self.body['text_style_promotions'][0]['style_name'], self.body['effect_style_promotions'][0]['style_name']
        self.body['auto_layout_conversions'][0]['grid_column_sizes'] = [{'type': 'FIXED', 'value': 40}, {'type': 'HUG'}]

        def without(identity, field):
            return lambda post: next(row for row in post['nodes'] if row['id'] == identity).pop(field)

        def without_style(name):
            return lambda post: post.update(styles=[row for row in post['styles'] if row['name'] != name])

        def page():
            post = applied(self.plan, self.source)
            next(row for row in post['nodes'] if row['id'] == '1:0')['gridColumnSizes'] = [{'type': 'FIXED', 'value': 40}, {'type': 'HUG', 'value': 1}]
            return post
        self.assertEqual(refactor.verify(self.plan, page())['status'], 'matched')
        for missing, change in (
                *((f'1:0.{field}', without('1:0', field)) for field in (
                    'gridColumnCount', 'gridRowCount', 'gridColumnGap', 'gridRowGap', 'gridColumnSizes', 'paddingTop', 'primaryAxisAlignItems', 'minWidth')),
                ('9:1.componentProperties', without('9:1', 'componentProperties')), ('2:1.textStyleId', without('2:1', 'textStyleId')),
                ('2:1.effectStyleId', without('2:1', 'effectStyleId')), ('2:1.textStyleId.name', without_style(text_style)),
                (f'{effect_style}.effects', lambda post: next(row for row in post['styles'] if row['name'] == effect_style).pop('effects'))):
            with self.subTest(missing):
                post = page()
                change(post)
                result = refactor.verify(self.plan, post)
                self.assertEqual((result['status'], result['passed'], result['errors']), ('partial', False, []))
                self.assertIn(missing, result['unobserved'])
        post = page()
        next(row for row in post['nodes'] if row['id'] == '1:0')['gridColumnSizes'][0]['value'] = 50
        self.assertEqual(refactor.verify(self.plan, post)['errors'], ['autolayout-gridColumnSizes-mismatch: 1:0'])

    def test_the_plan_of_a_large_page_can_be_prepared(self):
        layers = [layer(f'9:{at}', fills=[paint(at % 3 / 10)], cornerRadius=8, box=(at * 20, 0, 10, 10)) for at in range(600)]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder).resolve() / 'plan.json'
            refactor.plan(page(*layers), 'FILE123', '0:1', out=path)
            self.assertGreater(path.stat().st_size, native_edit.MAX_PLAN_BYTES)
            native_edit.prepare(path, path.with_name('task'))
            self.assertTrue((path.with_name('task') / 'code.js').is_file())

    def test_a_damaged_plan_is_refused_with_the_part_that_is_wrong(self):
        def set_in(key, **fields):
            return lambda body: body[key][0].update(fields)

        def drop_all(body):
            for key in tuple(body):
                if isinstance(body[key], list):
                    body[key] = []
        cases = [('native refactor schema', lambda body: body.update(schema='x')), ('at least one refactor operation', drop_all), ('requires readback_sha256', lambda body: body.pop('readback_sha256'))]
        cases += [(f'Bounded {key} list required', lambda body, key=key: body.update({key: {}})) for key in ('variable_promotions', 'component_extractions', 'auto_layout_conversions', 'text_style_promotions', 'effect_style_promotions', 'grid_style_promotions')]
        cases += [
            ('Invalid variable_promotion entry', set_in('variable_promotions', bindings=[])), ('COLOR value', set_in('variable_promotions', value={'r': 2, 'g': 0, 'b': 0})), ('FLOAT value', set_in('variable_promotions', type='FLOAT', value=-1)),
            ('Invalid variable_promotion binding$', set_in('variable_promotions', bindings=[{'node_id': 'x'}])), ('binding paint_index', set_in('variable_promotions', bindings=[{'node_id': '2:1', 'field': 'fills', 'before': None, 'paint_index': -1}])),
            ('text_style_promotion entry', set_in('text_style_promotions', fontSize=0)), ('effect_style_promotion entry', set_in('effect_style_promotions', node_ids=[])), ('grid_style_promotion entry', set_in('grid_style_promotions', style_name=' ')),
            ('component_extraction entry', set_in('component_extractions', instance_targets=[])), ('component_extraction width', set_in('component_extractions', width=0)),
            ('component_property definition', set_in('component_extractions', component_properties=[{'name': 'a', 'type': 'BOOLEAN', 'child_index': 0, 'default_value': 'yes'}])), ('component_extraction target', set_in('component_extractions', instance_targets=[{'node_id': 'x'}])),
            ('auto_layout_conversion entry', set_in('auto_layout_conversions', direction='DIAGONAL')), ('requires freeform NONE frame', set_in('auto_layout_conversions', ordered_children=['1:1'])),
            ('conversion padding', set_in('auto_layout_conversions', padding=[1, 2])), ('conversion grid_columns', set_in('auto_layout_conversions', grid_columns=0)), ('conversion row_gap', set_in('auto_layout_conversions', row_gap=-1)),
        ]
        for message, change in cases:
            with self.subTest(message):
                body = copy.deepcopy(self.body)
                change(body)
                with self.assertRaisesRegex(ValueError, message):
                    refactor.validate_refactor_plan(body)

    def test_a_restore_names_everything_that_did_not_come_back(self):
        baseline = {**self.source, 'document_inventory': {'styles': [], 'collections': [], 'variables': []}}
        result = {'refactor': {'collection_id': 'C:1'}}
        self.assertEqual(refactor.verify_restore(baseline, baseline, apply_result=result)['file_global_resources'], {'status': 'removed', 'removed': ['collections:C:1'], 'retained_orphans': []})
        for message, identity, fields in (('restore-property-mismatch: 2:1.fontSize', '2:1', {'fontSize': 15}), ('restore-reference-mismatch: 2:1.textStyleId', '2:1', {'textStyleId': 'S:1'}),
                                          ('restore-effects-mismatch: 2:1', '2:1', {'effects': []}), ('restore-effects-mismatch: 2:1', '2:1', {'effects': [{**SHADOW, 'boundVariables': {'color': {'type': 'VARIABLE_ALIAS', 'id': 'V:1'}}}]})):
            current = copy.deepcopy(baseline)
            next(row for row in current['nodes'] if row['id'] == identity).update(fields)
            restored = refactor.verify_restore(baseline, current)
            self.assertEqual((restored['status'], restored['errors']), ('failed', [message]))
        # The rest of the reading counts too: the parent, the order and what only the look says.
        for message, change in (('2:1.look.blendMode', lambda nodes: nodes[1]['look'].update(blendMode='MULTIPLY')), ('2:1.parentId', lambda nodes: nodes[1].update(parentId='1:0')), ('0:1.children', lambda nodes: nodes.append(nodes.pop(1)))):
            current = copy.deepcopy(baseline)
            for node in (*baseline['nodes'], *current['nodes']):
                node['look'] = {'kind': 'x'}
            change(current['nodes'])
            self.assertEqual(refactor.verify_restore(baseline, current)['errors'], [f'restore-property-mismatch: {message}'])
        current = copy.deepcopy(baseline)
        current['nodes'][1]['id'] = '8:8'
        self.assertEqual(refactor.verify_restore(baseline, current)['errors'], ['missing-baseline-node: 2:1', 'restore-extra-node: 8:8'])

    def test_unusable_input_is_refused(self):
        for message, call in (
                ('readback with nodes', lambda: refactor.diagnose({})), ('min_repeat', lambda: refactor.diagnose(self.source, min_repeat=1)),
                ('Valid file_key', lambda: refactor.plan(self.source, 'a/b', '0:1')), ('Valid page_id', lambda: refactor.plan(self.source, 'file123', 'page')),
                ('regular local file', lambda: refactor.plan(self.source, 'file123', '0:1', readback_path='missing.json')), ('Post-apply discovery readback', lambda: refactor.verify(self.plan, {})),
                ('requires baseline', lambda: refactor.verify_restore({}, self.source)), ('requires post-undo', lambda: refactor.verify_restore(self.source, {}))):
            with self.subTest(message), self.assertRaisesRegex(ValueError, message):
                call()

    def test_the_commands_diagnose_plan_and_report_errors(self):
        with tempfile.TemporaryDirectory() as folder:
            source, out = Path(folder).resolve() / 'page.json', Path(folder).resolve() / 'plan.json'
            source.write_text(json.dumps(self.source))

            def run(*args):
                output, errors = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
                    code = refactor.main([str(arg) for arg in args])
                return code, json.loads(output.getvalue() or errors.getvalue())
            code, summary = run('diagnose', '--readback', source)
            self.assertEqual((code, summary['summary']['component_extractions']), (0, 1))
            code, plan = run('plan', '--readback', source, '--file-key', 'file123', '--page-id', '0:1', '--out', out, '--collection-name', 'Brand')
            self.assertEqual((code, plan, plan['refactor']['collection_name'], plan['refactor']['readback_path']), (0, json.loads(out.read_text()), 'Brand', str(source)))
            code, refused = run('plan', '--readback', source, '--file-key', 'a/b', '--page-id', '0:1', '--out', out)
            self.assertEqual((code, refused), (1, {'passed': False, 'error': 'Valid file_key required'}))


if __name__ == '__main__':
    unittest.main()
