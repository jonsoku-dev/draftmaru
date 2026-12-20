const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const { combinedBridgeSource } = require('./helpers/load_bridge.cjs');

const source = combinedBridgeSource(['web_design.js']);
const bridge = vm.createContext({});
vm.runInContext(source, bridge);

// Supply native dimensions independently of the DOM range, as Figma does after font loading.
function render(box, native, { align = 'left', width = 350, height = 118, siblings = [] } = {}) {
  const frame = { kind: 'frame', id: 'card', box: { x: 20, y: 195.5, width, height } };
  const text = { characters: '선물 한 개 × 1', fontFamily: 'Example', fontSize: 20, fontWeight: 700,
    lineHeight: native.height, textAlignHorizontal: align, letterSpacing: 0.2 };
  const label = { id: 'label', kind: 'text', path: ['card'], box, text };
  const screen = { id: 'sample', layout: { width: 390, height: 930 }, elements: [frame, label, ...siblings] };
  const font = { family: 'Example', style: 'Bold' };
  const fonts = bridge.webResolveFontMap([font], [screen]);
  function layer(type) {
    const data = new Map();
    return { type, children: [],
      appendChild(node) { this.children.push(node); },
      findAll(predicate) { return this.children.flatMap(node => [node, ...node.findAll(predicate)]).filter(predicate); },
      setPluginData(key, value) { data.set(key, value); },
      getPluginData(key) { return data.get(key) || ''; },
      resize(w, h) { this.width = w; this.height = h; },
    };
  }
  const figma = { currentPage: layer('PAGE'), createFrame: () => layer('FRAME'),
    createText: () => ({ ...layer('TEXT'), ...native }) };
  const receipt = bridge.webCreateScreen(figma, screen, {}, new Set(), new Map(), fonts, 0);
  const [node] = figma.currentPage.findAll(child => child.type === 'TEXT');
  assert.equal(node.characters, text.characters);
  assert.equal(node.fontName, font);
  assert.equal(node.fontSize, text.fontSize);
  assert.equal(node.letterSpacing.value, 0.2);
  assert.equal(node.textAlignHorizontal, align.toUpperCase());
  assert.equal(node.textAutoResize, 'WIDTH_AND_HEIGHT');
  assert.equal(node.width, native.width);
  return { node, drift: receipt.layout_drifts[0] };
}

for (const [x, width, nativeWidth] of [[213.63, 138.38, 161], [271.45, 80.55, 99], [273.13, 78.88, 99]]) {
  test(`wider native label at x=${x} keeps its captured trailing inset`, () => {
    const { node, drift } = render({ x, y: 242.5, width, height: 24 }, { width: nativeWidth, height: 30 });
    assert.equal((node.x + node.width).toFixed(2), (x + width - 20).toFixed(2));
    assert.equal(node.y + node.height / 2, 59);
    assert.equal(drift.observed_width, width);
    assert.equal(drift.native_width, nativeWidth);
    assert.equal(drift.offset_x.toFixed(2), (width - nativeWidth).toFixed(2));
    assert.equal(drift.offset_y, -3);
  });
}

test('a full-height native line stays centered in the tile despite range rounding', () => {
  const { node } = render({ x: 63.22, y: 212.5, width: 12.88, height: 31 }, { width: 15, height: 66 },
    { align: 'center', width: 99.33, height: 66 });
  assert.equal(node.y, 0);
  assert.equal(node.x + node.width / 2, 49.66);
});

test('roomy leading labels and explicitly aligned labels retain their anchors', () => {
  const box = { x: 38, y: 214.5, width: 70, height: 19 };
  const native = { width: 85, height: 23 };
  assert.equal(render(box, native).node.x, 18);
  assert.equal(render(box, native, { align: 'right' }).node.x, 3);
  assert.equal(render(box, native, { align: 'center' }).node.x, 10.5);
});

test('right-edge correction does not move text through a later sibling', () => {
  const sibling = { kind: 'frame', id: 'thumbnail', path: ['card'], box: { x: 38, y: 210, width: 166, height: 82 } };
  const { node } = render({ x: 213.63, y: 242.5, width: 138.38, height: 24 },
    { width: 161, height: 30 }, { siblings: [sibling] });
  assert.ok(node.x >= 184 && node.x + node.width <= 350);
});
