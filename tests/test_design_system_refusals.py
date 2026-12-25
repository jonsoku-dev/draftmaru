"""Every way a design system source can be wrong is refused with the place that is wrong."""
import copy
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from design_system import attach_declared_axes, compile_design, compile_graph_component_families

REVIEW = json.loads((ROOT / 'examples/review-design/design.json').read_text(encoding='utf-8'))
FAMILIES = json.loads((ROOT / 'tests/fixtures/nf01/six-families.json').read_text(encoding='utf-8'))


class Refusals(unittest.TestCase):
    source = REVIEW

    def refuse(self, cases, run=compile_design):
        for name, change, message in cases:
            data = copy.deepcopy(self.source)
            change(data)
            with self.subTest(name), self.assertRaisesRegex(ValueError, message):
                run(data)


class TokenTest(Refusals):
    def compiled(self, kind, value):
        data = copy.deepcopy(REVIEW)
        data['tokens']['extra'] = {'one': {'$type': kind, '$value': value}}
        return compile_design(data)['tokens']['extra.one']['value']

    def test_values_are_kept_in_one_form(self):
        srgb = {'colorSpace': 'srgb', 'components': [1, 0, 0.5]}
        for kind, value, expected in [
                ('color', srgb, '#ff0080'), ('color', {**srgb, 'alpha': 0.5, 'hex': '#ff0080'}, '#ff008080'),
                ('color', {**srgb, 'alpha': 1}, '#ff0080'), ('dimension', {'value': 0.1, 'unit': 'rem'}, '0.1rem'),
                ('dimension', {'value': 1e-7, 'unit': 'px'}, '0.0000001px'), ('number', -2.5, -2.5),
                ('fontFamily', 'Noto Sans KR', 'Noto Sans KR')]:
            with self.subTest(kind=kind, value=value):
                self.assertEqual(self.compiled(kind, value), expected)

    def test_values_outside_the_form(self):
        srgb = {'colorSpace': 'srgb', 'components': [1, 0, 0]}
        for kind, value, message in [
                ('color', {**srgb, 'colorSpace': 'display-p3'}, 'unsupported color value'),
                ('color', {**srgb, 'components': [1, 0]}, 'unsupported color value'),
                ('color', {**srgb, 'hex': 'red'}, 'invalid color fallback'),
                ('color', {**srgb, 'alpha': 2}, 'invalid color components'),
                ('color', {**srgb, 'components': [True, 0, 0]}, 'invalid color components'),
                ('color', 'red', 'invalid color value'),
                ('dimension', {'value': 4, 'unit': 'em'}, 'invalid dimension value'),
                ('dimension', {'value': -4, 'unit': 'px'}, 'invalid dimension value'),
                ('dimension', {'value': math.inf, 'unit': 'px'}, 'invalid dimension value'),
                ('dimension', {'value': 4}, 'invalid dimension value'),
                ('dimension', '-4px', 'invalid dimension value'), ('dimension', 4, 'invalid dimension value'),
                ('number', True, 'invalid number value'), ('number', math.nan, 'invalid number value'),
                ('fontFamily', 'Arial; color:red', 'invalid fontFamily value')]:
            with self.subTest(kind=kind, value=value), self.assertRaisesRegex(ValueError, message + ': extra.one'):
                self.compiled(kind, value)

    def test_structure(self):
        def token(**fields):
            return lambda data: data['tokens']['color']['brand'].update(fields)

        self.refuse([
            ('version', lambda d: d.update(version=True), 'version must be 1'),
            ('no tokens', lambda d: d.pop('tokens'), 'nonempty objects'),
            ('only a description', lambda d: d.update(tokens={'$description': 'Later'}), 'at least one token'),
            ('empty group', lambda d: d['tokens'].update(later={}), 'nonempty objects'),
            ('unknown group type', lambda d: d['tokens']['color'].update({'$type': 'shadow'}), 'invalid group type: color'),
            ('description is a list', lambda d: d['tokens']['color'].update({'$description': []}), 'description must be text'),
            ('token name', lambda d: d['tokens'].update({'2nd': {'$type': 'number', '$value': 1}}), 'invalid token name: 2nd'),
            ('unknown field', token(**{'$extensions': {}}), 'invalid token: color.brand'),
            ('token type', token(**{'$type': 'shadow'}), 'invalid token: color.brand'),
            ('one CSS name twice', lambda d: d['tokens'].update({'color-brand': {'$type': 'number', '$value': 1}}), 'CSS name collision'),
            ('modes not unique', lambda d: d.update(token_modes=['Light', 'Light']), 'invalid token_modes'),
            ('mode with a space', lambda d: d.update(token_modes=['Light ']), 'invalid token_modes'),
            ('no mode', lambda d: d.update(token_modes=[]), 'invalid token_modes'),
            ('values without modes', token(**{'$valuesByMode': {}}), r'invalid token \$valuesByMode: color.brand'),
        ])

    def test_modes(self):
        data = copy.deepcopy(REVIEW)
        data['token_modes'] = ['Light', 'Dark']
        data['tokens']['color']['brand']['$valuesByMode'] = {'Light': '#0044cc', 'Dark': '{palette.pale}'}
        data['screens'][0]['explicit_mode'] = 'Dark'
        design = compile_design(data)
        self.assertEqual(design['tokens']['color.brand']['values_by_mode'], {'Light': '#0044cc', 'Dark': {'alias': 'palette.pale'}})
        self.assertEqual((design['token_modes'], design['screens'][0]['explicit_mode']), (['Light', 'Dark'], 'Dark'))
        for change, message in [
                (lambda d: d['tokens']['color']['brand']['$valuesByMode'].update(Night='#000000'), 'unknown token mode in color.brand: Night'),
                (lambda d: d['tokens']['color']['brand']['$valuesByMode'].update(Dark='{space.card}'), r'color.brand\[Dark\] -> space.card'),
                (lambda d: d['tokens']['color']['brand']['$valuesByMode'].update(Dark='{color.brand}'), 'cyclic alias: color.brand'),
                (lambda d: d['tokens']['color']['brand']['$valuesByMode'].update(Dark='night'), r'color.brand\[Dark\]'),
                (lambda d: d['screens'][0].update(explicit_mode='Night'), 'unknown explicit_mode in SCR-CARDS-LIST: Night'),
                (lambda d: d['screens'][0].update(explicit_mode=' Dark'), 'invalid explicit_mode: SCR-CARDS-LIST')]:
            with self.subTest(message), self.assertRaisesRegex(ValueError, message):
                changed = copy.deepcopy(data)
                change(changed)
                compile_design(changed)


class ComponentTest(Refusals):
    def test_components(self):
        def card(**fields):
            return lambda data: data['components']['card'].update(fields)

        def style(**fields):
            return lambda data: data['components']['card']['variants']['default'].update(fields)

        self.refuse([
            ('none', lambda d: d.update(components={}), 'components and screens are required'),
            ('name', lambda d: d['components'].update({'2 cards': d['components'].pop('card')}), 'invalid component: 2 cards'),
            ('unknown field', card(colour='red'), 'invalid component: card'),
            ('layout', card(layout='DIAGONAL'), 'invalid component layout: card'),
            ('columns', card(grid_columns=0), 'invalid component grid_columns: card'),
            ('wrap', card(wrap='yes'), 'invalid component wrap: card'),
            ('negative width', card(min_width=-1), 'invalid component min_width: card'),
            ('width is a flag', card(max_width=True), 'invalid component max_width: card'),
            ('width order', card(min_width=200, max_width=100), 'invalid component min_width/max_width: card'),
            ('height order', card(min_height=200, max_height=100), 'invalid component min_height/max_height: card'),
            ('effects', card(effects=[{'type': 'GLOW', 'radius': 4}]), r'effects\[0\] type or keys at card'),
            ('no variants', card(variants={}), 'invalid component: card'),
            ('empty usage', card(usage=' '), 'usage description must be source text: card'),
            ('empty variant', card(variants={'default': {}}), 'invalid variant: card.default'),
            ('one class twice', lambda d: d['components'].update({
                'card--big': {'variants': {'on': {'color': 'color.text'}}},
                'card': {'variants': {'big--on': {'color': 'color.text'}}}}), 'component class collision: card--big--on'),
            ('unknown property', style(shadow='color.text'), 'unknown property or token: card.default.shadow'),
            ('unknown token', style(color='color.none'), 'unknown property or token: card.default.color'),
            ('type of a property', style(color='space.card'), 'property type mismatch: card.default.color'),
        ])
        data = copy.deepcopy(REVIEW)
        data['components']['card'].update(layout='GRID', grid_columns=2, wrap=False, min_width=0, max_width=320, min_height=1.5,
                                          usage='One card', effects=[{'type': 'LAYER_BLUR', 'radius': 4}])
        card = compile_design(data)['components']['card']
        self.assertEqual({key: card[key] for key in ('layout', 'grid_columns', 'max_width', 'usage')},
                         {'layout': 'GRID', 'grid_columns': 2, 'max_width': 320, 'usage': 'One card'})

    def combined(self, **fields):
        return lambda data: data['components']['card'].update(cartesian_variants={
            'axes': {'size': ['small', 'large'], 'state': ['rest', 'over']}, **fields})

    def test_combined_variants(self):
        data = copy.deepcopy(REVIEW)
        self.combined(base={'color': 'color.text', 'background': 'color.surface'},
                      axis_styles={'state': {'over': {'background': 'color.brand'}}},
                      overrides={'large_over': {'color': 'color.onBrand'}})(data)
        card = compile_design(data)['components']['card']
        self.assertEqual({name: card['variants'][name] for name in ('small_rest', 'small_over', 'large_over')}, {
            'small_rest': {'color': 'color.text', 'background': 'color.surface'},
            'small_over': {'color': 'color.text', 'background': 'color.brand'},
            'large_over': {'color': 'color.onBrand', 'background': 'color.brand'}})
        self.assertEqual(card['cartesian_axes']['map']['large_rest'], {'size': 'large', 'state': 'rest'})
        self.assertIn('default', card['variants'])
        self.refuse([
            ('no axes', self.combined(axes={}), 'invalid cartesian_variants: card'),
            ('value twice', self.combined(axes={'size': ['small', 'small']}), 'invalid cartesian axis: card.size'),
            ('value name', self.combined(axes={'size': ['2x']}), 'invalid cartesian value: card.size.2x'),
            ('two combinations with one name', self.combined(axes={'a': ['x', 'x_y'], 'b': ['y_z', 'z']}, base={'color': 'color.text'}),
             'cartesian_variants give x_y_z for x \\+ y_z and for x_y \\+ z: card'),
            ('65 combinations', self.combined(axes={'a': [f'v{n}' for n in range(13)], 'b': [f'w{n}' for n in range(5)]}),
             'exceed 64 combinations: card'),
            ('base is a list', self.combined(base=['color']), 'invalid cartesian_variants styles: card'),
            ('variants is a list', lambda d: (self.combined()(d), d['components']['card'].update(variants=['default'])),
             'invalid component: card'),
        ])

    def test_declared_axes(self):
        axes = {'button': {'emphasis': ['primary'], 'tone': ['secondary']}}
        data = copy.deepcopy(REVIEW)
        data['variant_axes'] = axes
        self.assertEqual(compile_design(data)['components']['button']['variant_axes'], axes['button'])
        data['components']['button']['variant_axes'] = data.pop('variant_axes')['button']
        self.assertEqual(compile_design(data)['components']['button']['variant_axes'], axes['button'])
        for value, message in [
                ([], 'variant axes must be declared'), ({'lamp': {'a': ['b']}}, 'existing component: lamp'),
                ({'button': {}}, 'declared values: button'), ({'button': {'2nd': ['primary']}}, 'invalid variant axis: button.2nd'),
                ({'button': {'tone': ['primary', 'primary']}}, 'invalid variant axis: button.tone'),
                ({'button': {'tone': ['loud']}}, 'one existing definition: button.tone.loud'),
                ({'button': {'tone': ['primary'], 'size': ['primary']}}, 'one existing definition: button.size.primary')]:
            with self.subTest(message), self.assertRaisesRegex(ValueError, message):
                attach_declared_axes(copy.deepcopy(REVIEW['components']), value)


class ScreenTest(Refusals):
    def test_screens_and_elements(self):
        def screen(**fields):
            return lambda data: data['screens'][0].update(fields)

        def element(index, **fields):
            return lambda data: data['screens'][0]['elements'][index].update(fields)

        self.refuse([
            ('no trace', screen(trace=[]), 'invalid screen'), ('unknown field', screen(colour='red'), 'invalid screen'),
            ('id twice', lambda d: d['screens'].append(copy.deepcopy(d['screens'][0])), 'invalid screen'),
            ('effects', screen(effects='blur'), 'ordered array: SCR-CARDS-LIST'),
            ('grids', screen(layout_grids=[{'pattern': 'WAVES'}]), 'WAVES|[Gg]rid'),
            ('kind', element(0, kind='video'), 'invalid element in SCR-CARDS-LIST'),
            ('text', element(0, text=None), 'invalid element in SCR-CARDS-LIST'),
            ('heading with a variant', element(0, variant='default'), 'invalid element in SCR-CARDS-LIST'),
            ('empty action', element(3, action_id=''), 'invalid element metadata in SCR-CARDS-LIST'),
            ('id of another element', element(1, id='list-title'), 'duplicate element id: list-title'),
            ('unknown target', element(3, target_screen='SCR-NONE'), 'unknown target screen: SCR-NONE'),
            ('unknown component', element(3, component='lamp'), 'unknown component variant in SCR-CARDS-LIST'),
        ])

    def test_the_page_source_of_an_element(self):
        def source(value):
            return lambda data: data['screens'][0]['elements'][0].update(dom_source=value)

        where = 'SCR-CARDS-LIST.list-title'
        self.refuse([
            ('empty', source({}), f'nonempty object in {where}'),
            ('unknown field', source({'tag': 'h1', 'onclick': 'x', 'href': 'y'}), f'fields in {where}: href, onclick'),
            ('blank', source({'tag': ' '}), f'invalid dom_source.tag in {where}'),
            ('513 letters', source({'selector': 'a' * 513}), f'invalid dom_source.selector in {where}'),
            ('address', source({'selector': 'a[href="HTTPS://example.com"]'}), f'external URL forbidden in {where}.dom_source.selector'),
            ('flag as text', source({'required': 'yes'}), f'dom_source.required must be boolean in {where}'),
        ])
        data = copy.deepcopy(REVIEW)
        source({'tag': 'h1', 'selector': 'a' * 512, 'required': False})(data)
        self.assertEqual(compile_design(data)['screens'][0]['elements'][0]['dom_source']['tag'], 'h1')


class FamilyTest(Refusals):
    source = FAMILIES

    @staticmethod
    def family(identifier, **fields):
        return lambda data: next(row for row in data['componentFamilies'] if row['id'] == identifier).update(fields)

    @staticmethod
    def prop(identifier, which, **fields):
        def change(data):
            family = next(row for row in data['componentFamilies'] if row['id'] == identifier)
            next(row for row in family['properties'] if row['id'] == which).update(fields)
        return change

    def test_declarations(self):
        family = self.family
        self.refuse([
            ('none', lambda d: d.update(componentFamilies=[]), 'nonempty list of at most 32'),
            ('unknown field', family('input', colour='red'), 'invalid componentFamilies entry'),
            ('unknown family', family('input', id='slider'), "unsupported component family: 'slider'"),
            ('family twice', lambda d: d['componentFamilies'].append(copy.deepcopy(d['componentFamilies'][0])), 'duplicate component family: input'),
            ('version', family('input', version=True), 'version must be 1: input'),
            ('component name', family('input', component='2nd'), 'invalid component name for family input'),
            ('one component twice', family('checkbox', component='input'), 'cannot target the same component: input'),
            ('layout', family('input', layout='DIAGONAL'), 'invalid layout for family input'),
            ('required layout', family('field', layout='HORIZONTAL'), 'field requires VERTICAL layout'),
            ('no axes', family('input', axes={}), 'axes required: input'),
            ('empty axis', family('input', axes={'state': []}), 'invalid family axis: input.state'),
            ('value in two axes', family('input', axes={'state': ['default'], 'size': ['default']}), 'family axis value: input.size.default'),
            ('unknown state', family('input', axes={'state': ['melted']}), 'undeclared state value for family input: melted'),
            ('missing variant', family('input', axes={'state': ['default', 'focus']}), 'missing variant combinations on input'),
            ('usage', family('input', usage=''), 'usage must be nonempty text in family input'),
            ('properties as a map', family('input', properties={}), 'at most 32 items: input'),
        ])

    def test_properties(self):
        prop = self.prop
        self.refuse([
            ('unknown field', prop('input', 'value', colour='red'), 'invalid property declaration in family input'),
            ('id', prop('input', 'value', id='2nd'), "invalid property id in family input: '2nd'"),
            ('id twice', prop('field', 'helpText', id='label'), 'duplicate property id in family field: label'),
            ('type', prop('input', 'value', type='COLOR'), 'unsupported property type in family input.value'),
            ('two targets', prop('input', 'value', target='other'), 'invalid targetKey in family input.value'),
            ('name with a hash', prop('input', 'value', name='Value#1'), 'invalid property display name in family input.value'),
            ('name of an axis', prop('input', 'value', name='state'), 'collides with variant axis in family input.value'),
            ('text default', prop('input', 'value', default_value=3), 'TEXT default_value must be string in input.value'),
            ('flag default', prop('field', 'showHelp', default_value='yes'), 'BOOLEAN default_value must be boolean in field.showHelp'),
            ('swap on the label', prop('field', 'control', targetKey='label'), 'targetKey cannot be label in field.control'),
            ('unknown swap family', prop('field', 'control', allowedFamilyIds=['slider']), 'canonical families in field.control'),
            ('a row of fields', prop('table-row', 'firstCell', allowedFamilyIds=['input']), 'can only target table-cell'),
            ('unmapped swap family', lambda d: (d['componentFamilies'].pop(0), d['components'].pop('input')),
             'swap target family input for field.control is unmapped'),
            ('another definition', lambda d: d['components']['input'].update(
                properties={'value': {'type': 'TEXT', 'target': 'label', 'default_value': 'Other'}}),
             'conflicting component property definition for input.value'),
        ])

        def open_swap(data):
            family = next(row for row in data['componentFamilies'] if row['id'] == 'field')
            family['properties'] = [{'id': 'control', 'type': 'INSTANCE_SWAP', 'targetKey': 'field-control'}]

        self.refuse([('nothing to swap in', open_swap, 'field.control requires default_value or mapped allowedFamilyIds')])

    def test_what_is_left_out_gets_the_plain_default(self):
        data = copy.deepcopy(FAMILIES)
        data['screens'][0]['elements'] = [{'kind': 'text', 'text': 'Empty'}]
        for family in data['componentFamilies']:
            for prop in family['properties']:
                prop.pop('default_value', None)
                prop.pop('preferred_values', None)
                if family['id'] == 'table-row':
                    prop.pop('allowedFamilyIds', None)
        data['componentFamilies'][0]['usage'] = 'One line of text'
        del data['components']['input']['usage']
        design = compile_design(data)
        field, row = design['components']['field']['properties'], design['components']['table-row']['properties']
        self.assertEqual(design['components']['input']['properties']['value']['default_value'], 'input')
        self.assertEqual(design['components']['input']['usage'], 'One line of text')
        self.assertEqual((field['helpText']['default_value'], field['showHelp']['default_value']), ('', True))
        self.assertEqual(field['control']['default_value'], {'component': 'input', 'variant': 'default'})
        self.assertIn({'component': 'radio', 'variant': 'selected'}, field['control']['preferred_values'])
        self.assertEqual(row['firstCell']['allowed_components'], ['table-cell'])


class WorkbenchTest(Refusals):
    source = FAMILIES

    def test_refusals(self):
        self.refuse([
            ('not an object', lambda d: None, 'design or graph object'),
        ], run=lambda data: compile_graph_component_families([data]))
        for options, message in [
                ({'owner_key': 'has space'}, 'owner_key must be a bounded identifier'), ({'workbench_name': ' '}, 'workbench_name must be bounded'),
                ({'workbench_name': 'n' * 121}, 'workbench_name must be bounded'), ({'position': {'x': 1}}, 'position must be finite'),
                ({'position': {'x': 1, 'y': math.inf}}, 'position must be finite')]:
            with self.subTest(message), self.assertRaisesRegex(ValueError, message):
                compile_graph_component_families(copy.deepcopy(FAMILIES), **options)
        self.refuse([
            ('no families', lambda d: d.pop('componentFamilies'), 'componentFamilies declaration required'),
            ('unmapped', lambda d: (d.update(componentFamilies=d['componentFamilies'][:1], screens=[
                {'id': 'one', 'title': 'One', 'trace': ['R'], 'elements': [{'kind': 'text', 'text': 'Empty'}]}]),
                d['components'].pop('input'), d['components'].pop('field')), 'must map to concrete components'),
        ], run=compile_graph_component_families)
        with self.assertRaisesRegex(ValueError, 'graph requires componentFamilies'):
            compile_graph_component_families({'version': 1, 'nodes': [], 'edges': []})

        def swap_outside(data):
            data['components']['chip'] = {'variants': {'default': {'color': 'color.ink'}}}
            family = next(row for row in data['componentFamilies'] if row['id'] == 'field')
            family['properties'] = [{'id': 'control', 'type': 'INSTANCE_SWAP', 'targetKey': 'field-control',
                                     'default_value': {'component': 'chip', 'variant': 'default'}}]
            data['screens'][0]['elements'] = [{'kind': 'text', 'text': 'Empty'}]

        self.refuse([('swap outside the families', swap_outside, 'chip must be a declared component family')],
                    run=compile_graph_component_families)

    def test_every_style_reaches_the_component(self):
        data = copy.deepcopy(FAMILIES)
        data['tokens']['space']['rem'] = {'$type': 'dimension', '$value': '2rem'}
        data['components']['input']['variants']['default'] = {
            'background': 'color.accent', 'padding': 'space.xs', 'padding-inline': 'space.md', 'padding-block': 'space.sm', 'gap': 'space.xs',
            'row-gap': 'space.sm', 'column-gap': 'space.md', 'counter-gap': 'space.xs', 'min-width': 'space.rem', 'max-width': 'space.rem',
            'min-height': 'space.sm', 'max-height': 'space.md', 'border-radius': 'radius.sm', 'font-size': 'font.size'}
        made = compile_graph_component_families(data, position={'x': 4, 'y': -8})
        self.assertEqual(made['workbench']['position'], {'x': 4, 'y': -8})
        rows = next(row for row in made['componentSets'] if row['family'] == 'input')['variants']
        style = next(row for row in rows if row['variant'] == 'default')['style']
        self.assertEqual({key: style[key] for key in style if key not in ('background', 'color', 'borderColor')}, {
            'paddingTop': 8, 'paddingBottom': 8, 'paddingLeft': 12, 'paddingRight': 12, 'itemSpacing': 4, 'gridRowGap': 8, 'gridColumnGap': 12,
            'counterAxisSpacing': 4, 'minWidth': 32, 'maxWidth': 32, 'minHeight': 8, 'maxHeight': 12, 'cornerRadius': 4,
            'fontFamily': 'Inter', 'fontSize': 14})

    def test_a_design_that_is_already_compiled_gives_the_same_workbench(self):
        design = compile_design(FAMILIES)
        expected = compile_graph_component_families(copy.deepcopy(FAMILIES))
        self.assertEqual(compile_graph_component_families(design), expected)
        without = {key: value for key, value in design.items() if key not in ('status', 'family_preview')}
        self.assertEqual(compile_graph_component_families(without), expected)
        graph = {'version': 1, 'nodes': [], 'edges': [], 'component_families_design': copy.deepcopy(FAMILIES)}
        self.assertEqual(compile_graph_component_families(graph), expected)


class CommandTest(unittest.TestCase):
    def test_a_missing_input_is_named(self):
        with tempfile.TemporaryDirectory() as folder:
            done = subprocess.run([sys.executable, '-B', str(ROOT / 'tools/design_system.py'), '--input', folder,
                                   '--out', str(Path(folder, 'out'))], text=True, capture_output=True)
            self.assertEqual((done.returncode, done.stdout, done.stderr),
                             (1, '', 'design-system: input must be a regular file\n'))
            self.assertFalse(Path(folder, 'out').exists())


if __name__ == '__main__':
    unittest.main()
