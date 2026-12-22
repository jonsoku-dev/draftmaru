"""Refusals and defaults of the shared native effect, shadow, grid and size-bound rules."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import native_schema

NAN = float('nan')
RGBA = {'r': 0, 'g': 0, 'b': 0, 'a': .5}
DROP = {'type': 'DROP_SHADOW', 'radius': 4, 'offset': {'x': 0, 'y': 2}, 'color': '#112233', 'opacity': .5}
BLUR = {'type': 'LAYER_BLUR', 'radius': 4}


class NativeSchemaTests(unittest.TestCase):
    def test_shadow_refusals_name_the_entry_and_the_layer(self):
        good = {'x': 0, 'y': 2, 'blur': 8, 'spread': 0, 'color': '#112233', 'opacity': .25}
        with self.assertRaisesRegex(ValueError, 'ordered array: card'):
            native_schema.validate_shadows({'x': 0}, 'card')
        for bad in ({'blur': -1}, {'opacity': 1.1}, {'x': NAN}, {'color': 'red'}, {'extra': 1}):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, r'Invalid shadows\[1\] at card'):
                native_schema.validate_shadows([good, {**good, **bad}], 'card')

    def test_effect_refusals_say_which_field_is_wrong(self):
        for base, change, message in (
                (DROP, {'type': 'GLOW'}, 'type or keys'), (DROP, {'glow': 1}, 'type or keys'),
                (DROP, {'radius': -1}, 'radius'), (DROP, {'radius': None}, 'radius'),
                (DROP, {'visible': 1}, 'visible'), (DROP, {'spread': NAN}, 'spread'),
                (DROP, {'blendMode': ''}, 'blendMode'), (DROP, {'showShadowBehindNode': 'yes'}, 'showShadowBehindNode'),
                (DROP, {'offset': {'x': 0}}, 'shadow offset'), (DROP, {'offset': {'x': 0, 'y': NAN}}, 'shadow offset'),
                (DROP, {'color': '#12345'}, 'hex color'), (DROP, {'opacity': 2}, 'opacity'),
                (DROP, {'color': RGBA, 'opacity': -1}, 'opacity'), (DROP, {'color': {'r': 2}}, 'shadow color'),
                (BLUR, {'color': RGBA}, 'blur effect cannot declare shadow fields'),
                (BLUR, {'offset': {'x': 0, 'y': 0}}, 'blur effect cannot declare shadow fields')):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, rf'effects\[0\].*{message}.* at card'):
                native_schema.validate_effects([{**base, **change}], 'card')
        with self.assertRaisesRegex(ValueError, 'ordered array: card'):
            native_schema.validate_effects(DROP, 'card')
        with self.assertRaisesRegex(ValueError, 'shadow color'):
            native_schema.validate_effects([DROP], 'card', allow_hex_color=False)
        # The same effects without the wrong field are accepted, and a partial readback needs no shadow fields.
        native_schema.validate_effects([DROP, {**DROP, 'color': RGBA}, BLUR], 'card')
        native_schema.validate_effects([{'type': 'INNER_SHADOW', 'radius': 1}], 'card', require_shadow_fields=False)

    def test_literal_effects_drop_only_empty_bindings(self):
        self.assertEqual(native_schema.literal_effects_for_style([{**BLUR, 'boundVariables': {}}]), [BLUR])
        for unusable in (None, [], ['blur'], [{**BLUR, 'boundVariables': {'radius': {'id': 'V:1'}}}], [{**BLUR, 'radius': -1}]):
            with self.subTest(unusable=unusable):
                self.assertIsNone(native_schema.literal_effects_for_style(unusable))

    def test_default_grids_follow_the_width_and_need_one(self):
        self.assertEqual(native_schema.normalize_layout_grids(None, 640), native_schema.default_layout_grids(640))
        self.assertEqual([native_schema.default_layout_grids(width)[0]['count'] for width in (1024, 1023, 639)], [12, 8, 4])
        for width in (None, 0, -1, NAN):
            self.assertEqual(native_schema.default_layout_grids(width), [])

    def test_grids_normalize_aliases_and_fixed_alignments(self):
        for entry, expected in (
                ({'size': 4}, {'pattern': 'GRID', 'visible': False, 'sectionSize': 4}),
                ({'pattern': 'grid', 'visible': True}, {'pattern': 'GRID', 'visible': True, 'sectionSize': 8}),
                ({'columns': 3, 'gutter': 10, 'margin': 5},
                 {'pattern': 'COLUMNS', 'visible': True, 'alignment': 'STRETCH', 'count': 3, 'gutterSize': 10, 'offset': 5}),
                ({'pattern': 'rows', 'count': 2, 'alignment': 'min', 'size': 40, 'color': {'r': 1, 'g': 0, 'b': 0, 'a': 1}},
                 {'pattern': 'ROWS', 'visible': True, 'color': {'r': 1.0, 'g': 0.0, 'b': 0.0, 'a': 1.0}, 'alignment': 'MIN',
                  'count': 2, 'gutterSize': 16, 'offset': 0, 'sectionSize': 40})):
            with self.subTest(entry=entry):
                self.assertEqual(native_schema.normalize_layout_grids([entry]), [expected])

    def test_grid_refusals(self):
        for entry, message in (
                ('COLUMNS', 'must be an object'), ({'pattern': 1}, 'pattern must be string'), ({'pattern': 'DOTS'}, 'Unsupported layout_grids pattern: DOTS'),
                ({'count': 1, 'visible': 1}, 'visible must be boolean'), ({'count': 1, 'color': {'r': 1}}, 'normalized r/g/b/a'),
                ({'count': 1, 'color': 'red'}, 'normalized r/g/b/a'), ({'pattern': 'GRID', 'size': 0}, 'sectionSize must be finite'),
                ({'count': 0}, 'positive integer count'), ({'count': 1, 'alignment': 'LEFT'}, 'alignment: LEFT'),
                ({'count': 1, 'gutter': -1}, 'gutterSize and offset'), ({'count': 1, 'offset': NAN}, 'gutterSize and offset'),
                ({'count': 1, 'alignment': 'CENTER'}, 'CENTER requires positive sectionSize')):
            with self.subTest(entry=entry), self.assertRaisesRegex(ValueError, message):
                native_schema.normalize_layout_grids([entry])
        with self.assertRaisesRegex(ValueError, 'must be a list'):
            native_schema.normalize_layout_grids({'count': 1})

    def test_size_bounds(self):
        for bad in (-1, NAN, '10'):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, 'Invalid card minWidth'):
                native_schema.validate_dimension_bounds({'minWidth': bad}, label='card')
        with self.assertRaisesRegex(ValueError, 'minHeight/maxHeight range'):
            native_schema.validate_dimension_bounds({'minHeight': 2, 'maxHeight': 1})
        self.assertIsNone(native_schema.validate_dimension_bounds(None))


if __name__ == '__main__':
    unittest.main()
