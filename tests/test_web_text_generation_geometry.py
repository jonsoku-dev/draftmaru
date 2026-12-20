"""End-to-end generation-to-review geometry checks.

Runs the real `figma-bridge/web_design.js` (`webCreateScreen`) inside Node `vm`
with controlled native text dimensions, projects the produced layers with the
same parent-relative geometry fields as `figma-bridge/native_edit.js`, and
evaluates them with unmodified `tools/flow_text_geometry.inspect_text_geometry`
and `tools/design_actions.py inspect-flow --require-text-geometry`.
"""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'tools'), str(ROOT / 'tests')]
from flow_text_geometry import inspect_text_geometry
from test_flow_inspection import write_flow

BRIDGE_PATH = ROOT / 'figma-bridge/web_design.js'

NODE_HARNESS = r"""
const assert = require('node:assert/strict');
const fs = require('node:fs');
const { performance } = require('node:perf_hooks');
const vm = require('node:vm');

const bridge = vm.createContext({});
vm.runInContext(fs.readFileSync(process.argv[1], 'utf8') + '\n' + fs.readFileSync(process.argv[2], 'utf8'), bridge);

const { screen, native } = JSON.parse(fs.readFileSync(0, 'utf8'));
const original = structuredClone(screen);

let nextId = 1;
function layer(type) {
  const data = new Map();
  return {
    id: `n:${nextId++}`,
    type,
    parent: null,
    children: [],
    x: 0,
    y: 0,
    width: 0,
    height: 0,
    fills: [],
    effects: [],
    isMask: false,
    appendChild(child) {
      child.parent = this;
      this.children.push(child);
    },
    findAll(predicate) {
      return this.children.flatMap(child => [child, ...child.findAll(predicate)]).filter(predicate);
    },
    setPluginData(key, value) { data.set(key, value); },
    getPluginData(key) { return data.get(key) || ''; },
    resize(w, h) { this.width = w; this.height = h; },
  };
}

const page = layer('PAGE');
const textElements = screen.elements.filter(el => el.kind === 'text');
let seq = 0;
const figma = {
  currentPage: page,
  createFrame: () => layer('FRAME'),
  createRectangle: () => layer('RECTANGLE'),
  createComponent: () => layer('COMPONENT'),
  createText: () => {
    const node = layer('TEXT');
    const el = textElements[seq++];
    const metric = (el && native[el.id]) || {};
    let chars = '';
    Object.defineProperty(node, 'characters', {
      get() { return chars; },
      set(v) { chars = v; },
      enumerable: true,
    });
    Object.defineProperty(node, 'width', {
      get() {
        if (metric.byChars && metric.byChars[chars] !== undefined) return metric.byChars[chars];
        return metric.width ?? (el ? el.box.width : 50);
      },
      set(_) {},
      enumerable: true,
    });
    Object.defineProperty(node, 'height', {
      get() { return metric.height ?? (el ? el.box.height : 20); },
      set(_) {},
      enumerable: true,
    });
    return node;
  },
};

const fonts = bridge.webResolveFontMap([
  { family: 'Example', style: 'Regular' },
  { family: 'Example', style: 'Bold' },
  { family: 'Inter', style: 'Regular' },
  { family: 'Hiragino Sans', style: 'W4' },
  { family: 'Noto Sans KR', style: 'Regular' },
], [screen]);

const startedAt = performance.now();
const receipt = bridge.webCreateScreen(
  figma,
  screen,
  { graph_id: 'g-text-layout', graph_sha256: 'a'.repeat(64) },
  new Set(),
  new Map(),
  fonts,
  0,
);
const elapsedMs = performance.now() - startedAt;

assert.deepEqual(screen, original, 'webCreateScreen must not mutate input screen');

const [root] = page.children;
const members = {};
const texts = {};
for (const node of [root, ...root.findAll(() => true)]) {
  let elementId = node.getPluginData('figma-flow-web-element-id') || null;
  if (!elementId && node.type === 'TEXT' && ['COMPONENT', 'INSTANCE'].includes(node.parent?.type)) {
    elementId = node.parent.getPluginData('figma-flow-web-element-id') || null;
  }
  members[node.id] = {
    id: node.id,
    parentId: node.parent ? node.parent.id : null,
    type: node.type,
    elementId,
    x: node.x,
    y: node.y,
    width: node.width,
    height: node.height,
  };
  if (node.type === 'TEXT' && elementId) {
    texts[elementId] = {
      characters: node.characters,
      fontSize: node.fontSize,
      textAutoResize: node.textAutoResize,
      x: node.x,
      y: node.y,
      width: node.width,
      height: node.height,
    };
  }
}

process.stdout.write(JSON.stringify({ rootId: root.id, members, texts, receipt, elapsedMs }));
"""


def text_el(el_id, characters, x, y, width, height, *,
            align='left', parent='card', font='Example', size=14, line_height=21):
    text = {
        'characters': characters,
        'fontFamily': font,
        'fontSize': size,
        'textAlignHorizontal': align,
    }
    if line_height is not None:
        text['lineHeight'] = line_height
    return {
        'kind': 'text',
        'id': el_id,
        'path': [parent] if parent else [],
        'box': {'x': x, 'y': y, 'width': width, 'height': height},
        'text': text,
    }


def card_screen(elements, *, width=400, height=90, card_x=0, card_y=0):
    card = {
        'kind': 'frame',
        'id': 'card',
        'path': [],
        'box': {'x': card_x, 'y': card_y, 'width': width, 'height': height},
    }
    return {
        'id': 'WEB-text-layout',
        'title': 'Synthetic Text Layout',
        'layout': {'width': card_x + width, 'height': card_y + height},
        'elements': [card, *elements],
    }


def generate_and_inspect(screen, native, *, timeout=30):
    proc = subprocess.run(
        ['node', '-e', NODE_HARNESS, str(ROOT / 'figma-bridge/native_style_token_helpers.js'), str(BRIDGE_PATH)],
        input=json.dumps({'screen': screen, 'native': native}),
        capture_output=True,
        text=True,
        check=True,
        timeout=timeout,
    )
    out = json.loads(proc.stdout)
    geometry = inspect_text_geometry(screen, out['rootId'], out['members'])
    return out, geometry


def drift_reasons(receipt):
    return {row['element_id']: row['reason']
            for row in receipt['layout_drifts'] if row.get('reason')}


class WebTextGenerationGeometryTests(unittest.TestCase):
    def assert_preserved_text(self, screen, out):
        for el in screen['elements']:
            if el['kind'] != 'text':
                continue
            rendered = out['texts'][el['id']]
            self.assertEqual(rendered['characters'], el['text']['characters'])
            self.assertEqual(rendered['fontSize'], el['text']['fontSize'])
            self.assertEqual(rendered['textAutoResize'], 'WIDTH_AND_HEIGHT')

    # --- Baseline already-passing cases (regression guards) ---

    def test_shorter_and_equal_widths_keep_alignment_across_alignments_and_scripts(self):
        cases = [
            ('shorter_left_latin', [text_el('a', 'Short', 16, 12, 100, 16, align='left')],
             {'a': {'width': 70, 'height': 16}}),
            ('shorter_center_korean', [text_el('a', '짧은 제목', 150, 12, 100, 16, align='center', font='Noto Sans KR')],
             {'a': {'width': 72, 'height': 16}}),
            ('shorter_right_japanese', [text_el('a', '小計', 280, 12, 100, 16, align='right', font='Hiragino Sans')],
             {'a': {'width': 64, 'height': 16}}),
            ('equal_mixed_currency', [
                text_el('a', '₩12,500', 20, 12, 80, 16, align='left', font='Noto Sans KR'),
                text_el('b', '¥3,400', 280, 12, 80, 16, align='right', font='Hiragino Sans'),
            ], {'a': {'width': 80, 'height': 16}, 'b': {'width': 80, 'height': 16}}),
        ]
        for name, els, native in cases:
            with self.subTest(case=name):
                screen = card_screen(els)
                out, geom = generate_and_inspect(screen, native)
                self.assert_preserved_text(screen, out)
                self.assertEqual(geom['status'], 'current', geom)

    def test_single_center_and_right_small_edge_overflow_clamps_cleanly(self):
        cases = [
            ('center_near_right', card_screen([text_el('a', 'Total', 320, 12, 60, 16, align='center')]),
             {'a': {'width': 106, 'height': 16}}),
            ('right_near_left', card_screen([text_el('a', '¥999,999', 10, 12, 100, 16, align='right', font='Hiragino Sans')], width=120),
             {'a': {'width': 113, 'height': 16}}),
        ]
        for name, screen, native in cases:
            with self.subTest(case=name):
                out, geom = generate_and_inspect(screen, native)
                self.assert_preserved_text(screen, out)
                self.assertEqual(geom['status'], 'current', geom)

    # --- Solvable defects reproduced on unmodified HEAD ---

    def test_left_label_widening_toward_measured_right_sibling_recedes_without_pushing_peer(self):
        a = text_el('a', 'Billing amount', 40, 12, 100, 16, align='left', line_height=21)
        b = text_el('b', '$42.00', 150, 12, 60, 16, align='left', line_height=21)
        native = {'a': {'width': 140, 'height': 21}, 'b': {'width': 60, 'height': 21}}
        for order in ([a, b], [b, a]):
            screen = card_screen(order)
            out, geom = generate_and_inspect(screen, native)
            self.assert_preserved_text(screen, out)
            self.assertEqual(geom['status'], 'current', geom)
            self.assertAlmostEqual(out['texts']['a']['x'], 5, places=2)
            self.assertAlmostEqual(out['texts']['b']['x'], 150, places=2)

    def test_left_label_widening_near_sibling_without_touching_does_not_shove_peer(self):
        screen = card_screen([
            text_el('a', '결제 항목', 20, 12, 100, 16, align='left', font='Noto Sans KR'),
            text_el('b', '₩18,000', 140, 12, 80, 16, align='left', font='Noto Sans KR'),
        ])
        out, geom = generate_and_inspect(screen, {'a': {'width': 118, 'height': 20}, 'b': {'width': 80, 'height': 20}})
        self.assert_preserved_text(screen, out)
        self.assertEqual(geom['status'], 'current', geom)
        self.assertAlmostEqual(out['texts']['b']['x'], 140, places=2)

    def test_left_widening_toward_right_aligned_currency_keeps_right_peer_anchored(self):
        screen = card_screen([
            text_el('a', '결제 예정 금액', 20, 12, 100, 16, align='left', font='Noto Sans KR'),
            text_el('b', '₩45,000', 140, 12, 180, 16, align='right', font='Noto Sans KR'),
        ], width=350)
        out, geom = generate_and_inspect(screen, {'a': {'width': 126, 'height': 16}, 'b': {'width': 180, 'height': 16}})
        self.assert_preserved_text(screen, out)
        self.assertEqual(geom['status'], 'current', geom)
        self.assertAlmostEqual(out['texts']['b']['x'], 140, places=2)

    def test_centered_siblings_share_shift_within_alignment_tolerance(self):
        screen = card_screen([
            text_el('a', '중앙 제목 확장', 100, 20, 80, 20, align='center', font='Noto Sans KR'),
            text_el('b', '보조 라벨', 200, 20, 80, 20, align='center', font='Noto Sans KR'),
        ], width=350, height=80)
        out, geom = generate_and_inspect(screen, {'a': {'width': 132, 'height': 20}, 'b': {'width': 80, 'height': 20}})
        self.assert_preserved_text(screen, out)
        self.assertEqual(geom['status'], 'current', geom)
        self.assertLessEqual(out['texts']['a']['x'] + 132, out['texts']['b']['x'] + 0.01)

    def test_right_aligned_japanese_currency_widening_left_shares_shift_with_left_label(self):
        screen = card_screen([
            text_el('a', '合計金額', 16, 12, 100, 16, align='left', font='Hiragino Sans'),
            text_el('b', '¥1,234,567', 130, 12, 180, 16, align='right', font='Hiragino Sans'),
        ], width=350)
        out, geom = generate_and_inspect(screen, {'a': {'width': 100, 'height': 16}, 'b': {'width': 200, 'height': 16}})
        self.assert_preserved_text(screen, out)
        self.assertEqual(geom['status'], 'current', geom)
        self.assertLessEqual(out['texts']['a']['x'] + 100, out['texts']['b']['x'] + 0.01)

    def test_right_aligned_siblings_separate_when_trailing_currency_widens_left(self):
        screen = card_screen([
            text_el('a', '₩12,000', 40, 12, 80, 16, align='right', font='Noto Sans KR'),
            text_el('b', '₩1,234,500', 130, 12, 100, 16, align='right', font='Noto Sans KR'),
        ], width=350)
        # a right=120 -> 40..120; b right=230, w=116 -> start=114..230 (6px overlap with a)
        out, geom = generate_and_inspect(screen, {'a': {'width': 80, 'height': 16}, 'b': {'width': 116, 'height': 16}})
        self.assert_preserved_text(screen, out)
        self.assertEqual(geom['status'], 'current', geom)
        self.assertLessEqual(out['texts']['a']['x'] + 80, out['texts']['b']['x'] + 0.01)

    def test_three_sibling_horizontal_chain_resolves_simultaneously(self):
        screen = card_screen([
            text_el('a', 'Alpha', 20, 12, 80, 16, align='center'),
            text_el('b', 'Beta', 110, 12, 80, 16, align='center'),
            text_el('c', 'Gamma', 200, 12, 80, 16, align='center'),
        ], width=350)
        # a center=60 w=104 -> 8..112; b center=150 w=86 -> 107..193; c center=240 w=96 -> 192..288
        out, geom = generate_and_inspect(screen, {
            'a': {'width': 104, 'height': 16},
            'b': {'width': 86, 'height': 16},
            'c': {'width': 96, 'height': 16},
        })
        self.assert_preserved_text(screen, out)
        self.assertEqual(geom['status'], 'current', geom)

    def test_two_left_siblings_mutual_squeeze_resolves_within_tolerance(self):
        screen = card_screen([
            text_el('a', 'Left A', 20, 12, 100, 16, align='left'),
            text_el('b', 'Right B', 130, 12, 100, 16, align='left'),
        ], width=260)
        out, geom = generate_and_inspect(screen, {'a': {'width': 130, 'height': 16}, 'b': {'width': 126, 'height': 16}})
        self.assert_preserved_text(screen, out)
        self.assertEqual(geom['status'], 'current', geom)
        self.assertLessEqual(out['texts']['a']['x'] + 130, out['texts']['b']['x'] + 0.01)

    def test_vertical_stack_with_taller_native_line_box_separates_within_tolerance(self):
        a = text_el('top', '제목 텍스트', 20, 20, 100, 16, align='left', font='Noto Sans KR', line_height=None)
        b = text_el('bot', '부제목 텍스트', 20, 38, 100, 16, align='left', font='Noto Sans KR', line_height=None)
        native = {'top': {'width': 100, 'height': 26}, 'bot': {'width': 100, 'height': 26}}
        for order in ([a, b], [b, a]):
            screen = card_screen(order, height=120)
            out, geom = generate_and_inspect(screen, native)
            self.assert_preserved_text(screen, out)
            self.assertEqual(geom['status'], 'current', geom)
            self.assertLessEqual(out['texts']['top']['y'] + 26, out['texts']['bot']['y'] + 0.01)

    def test_diagonal_siblings_overlapping_after_width_and_line_height_growth_separate_vertically(self):
        screen = card_screen([
            text_el('a', 'Header', 20, 10, 100, 14, align='left', line_height=22),
            text_el('b', 'Value', 124, 25, 100, 14, align='left', line_height=22),
        ], width=350, height=80)
        out, geom = generate_and_inspect(screen, {'a': {'width': 130, 'height': 22}, 'b': {'width': 100, 'height': 22}})
        self.assert_preserved_text(screen, out)
        self.assertEqual(geom['status'], 'current', geom)

    def test_source_overhang_does_not_grow_additional_overflow(self):
        cases = [
            ('overhang_center_left', card_screen([text_el('a', 'Clipped', -4, 12, 100, 16, align='center')], width=350),
             {'a': {'width': 120, 'height': 16}}),
            ('overhang_left_right_edge', card_screen([text_el('a', 'Clipped', 260, 12, 92, 16, align='left')], width=350),
             {'a': {'width': 104, 'height': 16}}),
        ]
        for name, screen, native in cases:
            with self.subTest(case=name):
                out, geom = generate_and_inspect(screen, native)
                self.assert_preserved_text(screen, out)
                self.assertEqual(geom['status'], 'current', geom)

    # --- Unsolvable cases: review MUST still fail AND receipt MUST record reason ---

    def test_unsolvable_centered_collision_still_fails_review_and_reports_reason(self):
        screen = card_screen([
            text_el('a', 'Wide centered title', 100, 12, 120, 16, align='center'),
            text_el('b', 'Trailing', 228, 12, 72, 16, align='left'),
        ], width=400, height=90)
        out, geom = generate_and_inspect(screen, {'a': {'width': 228, 'height': 16}, 'b': {'width': 72, 'height': 16}})
        self.assert_preserved_text(screen, out)
        self.assertEqual(geom['status'], 'failed')
        reasons = drift_reasons(out['receipt'])
        self.assertTrue('a' in reasons or 'b' in reasons, out['receipt']['layout_drifts'])
        self.assertIn('a', reasons)
        self.assertIn('b', reasons)

    def test_unsolvable_korean_centered_collision_fails_review_with_reason(self):
        screen = card_screen([
            text_el('a', '가운데 한국어 제목', 100, 12, 100, 16, align='center', font='Noto Sans KR'),
            text_el('b', '오른쪽 항목', 212, 12, 70, 16, align='center', font='Noto Sans KR'),
        ], width=400, height=90)
        out, geom = generate_and_inspect(screen, {'a': {'width': 150, 'height': 16}, 'b': {'width': 84, 'height': 16}})
        self.assert_preserved_text(screen, out)
        self.assertEqual(geom['status'], 'failed')
        reasons = drift_reasons(out['receipt'])
        self.assertIn('a', reasons)
        self.assertIn('b', reasons)

    def test_unsolvable_vertical_stack_in_tight_parent_fails_review_with_reason(self):
        screen = card_screen([
            text_el('top', '제목', 20, 2, 100, 16, align='left', font='Noto Sans KR', line_height=None),
            text_el('bot', '부제목', 20, 20, 100, 16, align='left', font='Noto Sans KR', line_height=None),
        ], width=400, height=40)
        out, geom = generate_and_inspect(screen, {'top': {'width': 100, 'height': 26}, 'bot': {'width': 100, 'height': 26}})
        self.assert_preserved_text(screen, out)
        self.assertEqual(geom['status'], 'failed')
        self.assertTrue(any(f['issue'] == 'text_overlap' for f in geom['findings']))
        reasons = drift_reasons(out['receipt'])
        self.assertIn('top', reasons)
        self.assertIn('bot', reasons)

    def test_unsolvable_taller_than_parent_and_wider_than_parent_fail_with_reason(self):
        tall_screen = card_screen([text_el('a', 'Tall', 20, 4, 100, 16, align='left', line_height=28)], width=200, height=22)
        out_t, geom_t = generate_and_inspect(tall_screen, {'a': {'width': 100, 'height': 28}})
        self.assert_preserved_text(tall_screen, out_t)
        self.assertEqual(geom_t['status'], 'failed')
        self.assertIn('a', drift_reasons(out_t['receipt']))

        wide_screen = card_screen([text_el('a', '¥999,999,999', 10, 12, 100, 16, align='right', font='Hiragino Sans')], width=120)
        out_w, geom_w = generate_and_inspect(wide_screen, {'a': {'width': 140, 'height': 16}})
        self.assert_preserved_text(wide_screen, out_w)
        self.assertEqual(geom_w['status'], 'failed')
        self.assertIn('a', drift_reasons(out_w['receipt']))

        narrow_pair = card_screen([
            text_el('a', 'Long one', 8, 12, 100, 16, align='left'),
            text_el('b', 'Long two', 116, 12, 100, 16, align='left'),
        ], width=224)
        out_n, geom_n = generate_and_inspect(narrow_pair, {'a': {'width': 130, 'height': 16}, 'b': {'width': 120, 'height': 16}})
        self.assert_preserved_text(narrow_pair, out_n)
        self.assertEqual(geom_n['status'], 'failed')
        reasons_n = drift_reasons(out_n['receipt'])
        self.assertIn('a', reasons_n)
        self.assertIn('b', reasons_n)

    # --- Preservation controls ---

    def test_preservation_controls_source_overlap_different_parents_and_source_overhang(self):
        # 1. Source overlap is preserved (never falsely flagged or forcibly moved apart)
        overlap_screen = card_screen([
            text_el('a', 'Badge', 20, 12, 80, 16, align='left'),
            text_el('b', 'Over', 80, 12, 80, 16, align='left'),
        ], width=350)
        out1, geom1 = generate_and_inspect(overlap_screen, {'a': {'width': 88, 'height': 16}, 'b': {'width': 80, 'height': 16}})
        self.assert_preserved_text(overlap_screen, out1)
        self.assertEqual(geom1['status'], 'current', geom1)

        # 2. Different parents are independent
        diff_parent = {
            'id': 'WEB-diff-parent',
            'title': 'Different Parents',
            'layout': {'width': 350, 'height': 100},
            'elements': [
                {'kind': 'frame', 'id': 'p1', 'path': [], 'box': {'x': 0, 'y': 0, 'width': 200, 'height': 60}},
                {'kind': 'frame', 'id': 'p2', 'path': [], 'box': {'x': 150, 'y': 0, 'width': 200, 'height': 60}},
                text_el('a', 'Left parent', 80, 12, 100, 16, align='center', parent='p1'),
                text_el('b', 'Right parent', 160, 12, 100, 16, align='center', parent='p2'),
            ],
        }
        out2, geom2 = generate_and_inspect(diff_parent, {'a': {'width': 140, 'height': 16}, 'b': {'width': 100, 'height': 16}})
        self.assert_preserved_text(diff_parent, out2)
        self.assertEqual(geom2['status'], 'current', geom2)

        # 3. Source overhang (x = -20) is preserved
        overhang_screen = card_screen([
            text_el('crop', 'Overflow', -20, 12, 340, 16, align='left'),
        ], width=350)
        out3, geom3 = generate_and_inspect(overhang_screen, {'crop': {'width': 370, 'height': 16}})
        self.assert_preserved_text(overhang_screen, out3)
        self.assertEqual(out3['texts']['crop']['x'], -20)
        self.assertEqual(geom3['status'], 'current', geom3)

    # --- CLI inspect-flow --require-text-geometry integration ---

    def test_design_actions_inspect_flow_cli_reflects_solvable_and_unsolvable_generation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            graph_path, read = write_flow(root, kind='plain')
            source = json.loads(graph_path.read_bytes())
            screen0 = source['nodes'][0]
            # Replace screen 0 with a real generated screen containing solvable left-widening pair
            card = {'kind': 'frame', 'id': 's1-card', 'path': [], 'box': {'x': 0, 'y': 0, 'width': 400, 'height': 90}}
            a = text_el('s1-a', 'Billing amount', 40, 12, 100, 16, align='left', parent='s1-card', line_height=21)
            b = text_el('s1-b', '$42.00', 150, 12, 60, 16, align='left', parent='s1-card', line_height=21)
            screen0['layout'] = {'width': 400, 'height': 90}
            screen0['elements'] = [card, a, b]
            # Keep any remaining screens minimal with one clean text node
            outputs = []
            out0, _ = generate_and_inspect(screen0, {'s1-a': {'width': 140, 'height': 21}, 's1-b': {'width': 60, 'height': 21}})
            outputs.append((screen0, out0))
            for idx, scr in enumerate(source['nodes'][1:], 2):
                c = {'kind': 'frame', 'id': f's{idx}-card', 'path': [], 'box': {'x': 0, 'y': 0, 'width': 400, 'height': 90}}
                t = text_el(f's{idx}-a', 'Done', 20, 12, 60, 16, align='left', parent=f's{idx}-card', line_height=21)
                scr['layout'] = {'width': 400, 'height': 90}
                scr['elements'] = [c, t]
                out_i, _ = generate_and_inspect(scr, {f's{idx}-a': {'width': 60, 'height': 21}})
                outputs.append((scr, out_i))

            graph_path.write_text(json.dumps(source))
            digest = hashlib.sha256(graph_path.read_bytes()).hexdigest()
            read['graph_sha256'] = read['web_design']['graph_sha256'] = digest
            read['nodes'] = []
            graph_id = read['web_design']['graph_id']
            for idx, (scr, out) in enumerate(outputs):
                key = f"{graph_id}/{scr['id']}"
                read['web_design']['screens'][idx].update(
                    frame_id=f'{idx+1}:{out["rootId"]}',
                    editable_node_count=out['receipt']['editable_node_count'],
                    viewport=out['receipt']['viewport'],
                )
                id_map = {nid: f'{idx+1}:{nid}' for nid in out['members']}
                for nid, m in out['members'].items():
                    row = dict(m, id=id_map[nid],
                               parentId=id_map[m['parentId']] if m['parentId'] in id_map else read['pageId'],
                               screenKey=key)
                    read['nodes'].append(row)
            read_path = root / 'read.json'
            read_path.write_text(json.dumps(read))
            cli = subprocess.run(
                [sys.executable, '-B', str(ROOT / 'tools/design_actions.py'), 'inspect-flow',
                 '--graph', str(graph_path), '--readback', str(read_path), '--require-text-geometry'],
                capture_output=True, text=True, timeout=30,
            )
            self.assertEqual(cli.returncode, 0, cli.stdout + cli.stderr)
            report = json.loads(cli.stdout)
            self.assertEqual(report['screens'][0]['text_geometry']['status'], 'current')

            # Now replace screen 0 with an unsolvable tight vertical collision and confirm CLI still fails (exit 1)
            v_top = text_el('s1-v1', '제목', 20, 2, 100, 16, align='left', parent='s1-card', font='Noto Sans KR', line_height=None)
            v_bot = text_el('s1-v2', '부제목', 20, 20, 100, 16, align='left', parent='s1-card', font='Noto Sans KR', line_height=None)
            card_tight = {'kind': 'frame', 'id': 's1-card', 'path': [], 'box': {'x': 0, 'y': 0, 'width': 400, 'height': 40}}
            screen0['layout'] = {'width': 400, 'height': 40}
            screen0['elements'] = [card_tight, v_top, v_bot]
            out_bad, _ = generate_and_inspect(screen0, {'s1-v1': {'width': 100, 'height': 26}, 's1-v2': {'width': 100, 'height': 26}})
            self.assertIn('s1-v1', drift_reasons(out_bad['receipt']))
            self.assertIn('s1-v2', drift_reasons(out_bad['receipt']))
            outputs[0] = (screen0, out_bad)
            graph_path.write_text(json.dumps(source))
            digest = hashlib.sha256(graph_path.read_bytes()).hexdigest()
            read['graph_sha256'] = read['web_design']['graph_sha256'] = digest
            read['nodes'] = []
            for idx, (scr, out) in enumerate(outputs):
                key = f"{graph_id}/{scr['id']}"
                read['web_design']['screens'][idx].update(
                    frame_id=f'{idx+1}:{out["rootId"]}',
                    editable_node_count=out['receipt']['editable_node_count'],
                    viewport=out['receipt']['viewport'],
                )
                id_map = {nid: f'{idx+1}:{nid}' for nid in out['members']}
                for nid, m in out['members'].items():
                    row = dict(m, id=id_map[nid],
                               parentId=id_map[m['parentId']] if m['parentId'] in id_map else read['pageId'],
                               screenKey=key)
                    read['nodes'].append(row)
            read_path.write_text(json.dumps(read))
            cli_bad = subprocess.run(
                [sys.executable, '-B', str(ROOT / 'tools/design_actions.py'), 'inspect-flow',
                 '--graph', str(graph_path), '--readback', str(read_path), '--require-text-geometry'],
                capture_output=True, text=True, timeout=30,
            )
            self.assertEqual(cli_bad.returncode, 1, cli_bad.stdout + cli_bad.stderr)
            report_bad = json.loads(cli_bad.stdout)
            self.assertEqual(report_bad['screens'][0]['text_geometry']['status'], 'failed')
            self.assertIn('text_overlap', report_bad['screens'][0]['issues'])

    # --- Review round 1 regressions: centeredRun anchor, overhanging peer, 1500-label perf ---

    def test_equally_spaced_left_label_shrinking_keeps_anchor_instead_of_misaligning(self):
        screen = card_screen([
            text_el('t0', 'Left item', 8, 65, 107, 16, align='left', line_height=16),
            text_el('t1', 'Middle label', 127, 65, 82, 16, align='left', line_height=16),
            text_el('t2', 'Right', 221, 65, 54, 16, align='right', line_height=None),
            text_el('t3', 'Tail', 275, 67, 52, 16, align='center', line_height=None),
        ], width=320, height=120, card_x=0, card_y=30)
        native = {
            't0': {'width': 108, 'height': 16},
            't1': {'width': 70, 'height': 16},
            't2': {'width': 55, 'height': 17},
            't3': {'width': 53, 'height': 17},
        }
        out, geom = generate_and_inspect(screen, native)
        self.assert_preserved_text(screen, out)
        self.assertEqual(geom['status'], 'current', geom)
        self.assertAlmostEqual(out['texts']['t1']['x'], 127, places=2)

    def test_equally_spaced_left_label_widening_beyond_slot_never_fails_without_reason(self):
        # Adjacent labels with equal 2px gaps on both sides (not chart ticks); t1 widens +9px.
        screen = card_screen([
            text_el('t0', 'Left', 40, 20, 60, 16, align='left', line_height=16),
            text_el('t1', 'Mid', 102, 20, 50, 16, align='left', line_height=16),
            text_el('t2', 'Right', 154, 20, 60, 16, align='left', line_height=16),
        ], width=300, height=80)
        out, geom = generate_and_inspect(screen, {
            't0': {'width': 60, 'height': 16},
            't1': {'width': 59, 'height': 16},
            't2': {'width': 60, 'height': 16},
        })
        self.assert_preserved_text(screen, out)
        # Solvable: t0 shifts left up to -4, t1 stays within ±4, t2 shifts right up to +4.
        self.assertEqual(geom['status'], 'current', geom)

        # Unsolvable tightening (+18px on t1): review must fail AND layout_drifts must record reason.
        out_bad, geom_bad = generate_and_inspect(screen, {
            't0': {'width': 60, 'height': 16},
            't1': {'width': 68, 'height': 16},
            't2': {'width': 60, 'height': 16},
        })
        self.assert_preserved_text(screen, out_bad)
        self.assertEqual(geom_bad['status'], 'failed')
        self.assertIn('t1', drift_reasons(out_bad['receipt']))

    def test_shrinking_overhanging_text_peer_frees_space_for_adjacent_label(self):
        # t0 overhangs left edge of parent (-10..90) and shrinks to native width 80 (-10..70).
        # t1 is right-aligned (96..196) and widens to 116 (desired 80..196), fitting cleanly without colliding.
        screen = card_screen([
            text_el('t0', 'Overhang', -10, 12, 100, 16, align='left', line_height=16),
            text_el('t1', 'Right value', 96, 12, 100, 16, align='right', line_height=16),
        ], width=240, height=60)
        out, geom = generate_and_inspect(screen, {
            't0': {'width': 80, 'height': 16},
            't1': {'width': 116, 'height': 16},
        })
        self.assert_preserved_text(screen, out)
        self.assertEqual(geom['status'], 'current', geom)
        self.assertAlmostEqual(out['texts']['t1']['x'], 80, places=2)

    def test_large_single_parent_1500_labels_completes_within_time_bound(self):
        cols = 15
        count = 1500
        pw = 4 + cols * 60 + 40
        ph = 4 + ((count + cols - 1) // cols) * 18 + 40
        aligns = ('left', 'center', 'right')
        elements = []
        native = {}
        for i in range(count):
            el_id = f't{i}'
            elements.append(text_el(
                el_id, f'Item {i}', 4 + (i % cols) * 60, 4 + (i // cols) * 18, 56, 16,
                align=aligns[i % 3], line_height=None,
            ))
            native[el_id] = {'width': 62, 'height': 21}
        screen = card_screen(elements, width=pw, height=ph)
        out, _ = generate_and_inspect(screen, native, timeout=60)
        self.assertLess(out['elapsedMs'], 5000, f"webCreateScreen took {out['elapsedMs']:.1f} ms for 1,500 labels")
        self.assertEqual(len(out['texts']), count)
        self.assertTrue(len(drift_reasons(out['receipt'])) > 0)

    # --- Overlap-over-alignment priority regressions (post-1.11.2 real Figma findings) ---

    def test_three_column_row_avoids_overlap_beyond_alignment_tolerance_inside_parent(self):
        screen = card_screen([
            text_el('t0', 'Column A', 33, 10, 58.36, 22, align='left', size=15, line_height=22),
            text_el('t1', 'Column B', 93.36, 10, 83.44, 22, align='left', size=15, line_height=22),
            text_el('t2', 'Column C', 178.8, 10, 102.2, 22, align='left', size=15, line_height=22),
        ], width=375, height=66, card_x=20, card_y=0)
        native = {
            't0': {'width': 75, 'height': 29},
            't1': {'width': 105, 'height': 29},
            't2': {'width': 120, 'height': 29},
        }
        out, geom = generate_and_inspect(screen, native)
        self.assert_preserved_text(screen, out)
        issues = [f['issue'] for f in geom['findings']]
        self.assertNotIn('text_overlap', issues, geom)
        self.assertNotIn('text_overflow', issues, geom)
        self.assertEqual(geom['status'], 'failed', geom)
        self.assertIn('text_misaligned', issues, geom)
        reasons = drift_reasons(out['receipt'])
        by_index = {i: el['id'] for i, el in enumerate(screen['elements'], 1)}
        for finding in geom['findings']:
            self.assertIn(by_index[finding['element']], reasons, out['receipt']['layout_drifts'])

    def test_four_column_grid_avoids_overlap_beyond_alignment_tolerance_inside_parent(self):
        screen = card_screen([
            text_el('t0', 'Col 1', 33, 10, 45, 22, align='left', size=15, line_height=22),
            text_el('t1', 'Col 2', 78, 10, 45, 22, align='left', size=15, line_height=22),
            text_el('t2', 'Col 3', 123, 10, 45, 22, align='left', size=15, line_height=22),
            text_el('t3', 'Col 4', 168, 10, 45, 22, align='left', size=15, line_height=22),
        ], width=375, height=66, card_x=20, card_y=0)
        native = {f't{i}': {'width': 60, 'height': 29} for i in range(4)}
        out, geom = generate_and_inspect(screen, native)
        self.assert_preserved_text(screen, out)
        issues = [f['issue'] for f in geom['findings']]
        self.assertNotIn('text_overlap', issues, geom)
        self.assertNotIn('text_overflow', issues, geom)
        self.assertEqual(geom['status'], 'failed', geom)
        self.assertIn('text_misaligned', issues, geom)
        reasons = drift_reasons(out['receipt'])
        by_index = {i: el['id'] for i, el in enumerate(screen['elements'], 1)}
        for finding in geom['findings']:
            self.assertIn(by_index[finding['element']], reasons, out['receipt']['layout_drifts'])

    def test_no_room_inside_parent_stays_within_bounds_and_minimizes_overlap(self):
        # 2-item tight parent: 130 + 120 = 250 > 224 -> minimum possible overlap is 26px, 0 overflow.
        pair_screen = card_screen([
            text_el('a', 'Long label one', 8, 12, 100, 16, align='left'),
            text_el('b', 'Long label two', 116, 12, 100, 16, align='left'),
        ], width=224, height=60)
        out2, geom2 = generate_and_inspect(pair_screen, {'a': {'width': 130, 'height': 16}, 'b': {'width': 120, 'height': 16}})
        self.assert_preserved_text(pair_screen, out2)
        issues2 = [f['issue'] for f in geom2['findings']]
        self.assertNotIn('text_overflow', issues2, geom2)
        self.assertIn('text_overlap', issues2, geom2)
        self.assertEqual(geom2['status'], 'failed')
        self.assertGreaterEqual(out2['texts']['a']['x'], 0)
        self.assertLessEqual(out2['texts']['b']['x'] + 120, 224 + 0.01)
        overlap2 = next(f['overlap_x'] for f in geom2['findings'] if f['issue'] == 'text_overlap')
        self.assertLessEqual(overlap2, 26.05)
        reasons2 = drift_reasons(out2['receipt'])
        self.assertIn('a', reasons2)
        self.assertIn('b', reasons2)

        # 3-item tight parent: 100 * 3 = 300 > 240 -> minimum max pairwise overlap is 30px, 0 overflow.
        trio_screen = card_screen([
            text_el('a', 'Item A', 10, 12, 70, 16, align='left'),
            text_el('b', 'Item B', 85, 12, 70, 16, align='left'),
            text_el('c', 'Item C', 160, 12, 70, 16, align='left'),
        ], width=240, height=60)
        out3, geom3 = generate_and_inspect(trio_screen, {k: {'width': 100, 'height': 16} for k in ('a', 'b', 'c')})
        self.assert_preserved_text(trio_screen, out3)
        issues3 = [f['issue'] for f in geom3['findings']]
        self.assertNotIn('text_overflow', issues3, geom3)
        self.assertIn('text_overlap', issues3, geom3)
        overlaps3 = [f['overlap_x'] for f in geom3['findings'] if f['issue'] == 'text_overlap']
        self.assertLessEqual(max(overlaps3), 30.05)
        reasons3 = drift_reasons(out3['receipt'])
        for k in ('a', 'b', 'c'):
            self.assertIn(k, reasons3)

    def test_centered_collision_with_parent_room_trades_alignment_for_zero_overlap(self):
        screen = card_screen([
            text_el('a', 'Wide centered title', 100, 12, 120, 16, align='center'),
            text_el('b', 'Trailing', 228, 12, 72, 16, align='left'),
        ], width=400, height=90)
        out, geom = generate_and_inspect(screen, {'a': {'width': 228, 'height': 16}, 'b': {'width': 72, 'height': 16}})
        self.assert_preserved_text(screen, out)
        issues = [f['issue'] for f in geom['findings']]
        self.assertNotIn('text_overlap', issues, geom)
        self.assertNotIn('text_overflow', issues, geom)
        self.assertEqual(geom['status'], 'failed', geom)
        self.assertIn('text_misaligned', issues, geom)
        reasons = drift_reasons(out['receipt'])
        by_index = {i: el['id'] for i, el in enumerate(screen['elements'], 1)}
        for finding in geom['findings']:
            self.assertIn(by_index[finding['element']], reasons, out['receipt']['layout_drifts'])


if __name__ == '__main__':
    unittest.main()
