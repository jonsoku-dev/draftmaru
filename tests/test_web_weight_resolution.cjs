const assert = require('node:assert/strict');
const vm = require('node:vm');
const bridge = vm.createContext({});
const { combinedBridgeSource } = require('./helpers/load_bridge.cjs');
vm.runInContext(combinedBridgeSource(['web_design.js']), bridge);
function resolve(weight, styles, kind = 'text') {
  const element = { kind, text: { fontFamily: 'Sample', fontWeight: weight } };
  const available = styles.map(style => ({family: 'Sample', style}));
  const resolved = bridge.webResolveFontMap(available, [{elements: [element]}]);
  return bridge.webFontFor(element, resolved);
}
for (const kind of ['text', 'component']) {
  const result = resolve(800, ['Regular', 'Bold Italic', 'Demi Bold', 'Bold', 'Heavy'], kind);
  assert.equal(result.font.style, 'Heavy', 'missing Extra Bold must retain display weight');
  assert.equal(result.fallback.requested.weight, 800);
  assert.equal(result.fallback.used.style, 'Heavy');
  assert.equal(result.fallback.reason, 'weight-not-installed');
}
assert.equal(resolve('800', ['Regular', 'Italic', 'Bold', 'Medium']).font.style, 'Bold');
assert.equal(resolve(800, ['Light', 'Regular', 'Black', 'Bold']).font.style, 'Black');
assert.equal(resolve(800, ['Bold', 'Black', 'Regular']).font.style, 'Black');
assert.equal(resolve(800, ['Regular', 'Heavy', 'ExtraBold']).fallback, null);
assert.equal(resolve(500, ['Light Italic', 'Regular', 'Semibold']).font.style, 'Regular');
assert.equal(resolve(700, ['Regular', 'Bold Italic', 'Light']).font.style, 'Regular');
assert.equal(resolve(400, ['Bold', 'Regular']).fallback, null);

function japanese(weight, styles, family = 'Hiragino Sans') {
  const element = { kind: 'text', text: { fontFamily: family, fontWeight: weight, characters: '新大阪' } };
  const available = [{family: 'Inter', style: 'Regular'}, ...styles.map(style => ({family, style}))];
  const fonts = bridge.webResolveFontMap(available, [{elements: [element]}]);
  return bridge.webFontFor(element, fonts).font;
}
const hiragino = Array.from({length: 10}, (_, i) => 'W' + i);
assert.equal(japanese(700, hiragino).style, 'W7', 'Hiragino bold substituted a different family');
for (const [weight, style] of [[100, 'W0'], [200, 'W1'], [300, 'W3'], [400, 'W4'], [500, 'W5'], [900, 'W9']]) {
  assert.equal(japanese(weight, hiragino).style, style);
}
assert.equal(japanese(700, ['W3', 'W6', 'W7 Italic']).style, 'W6');
assert.equal(japanese(700, ['W7', 'Bold']).style, 'Bold');
assert.equal(japanese(700, ['W7'], 'Unrelated').family, 'Inter');

// A page font that Figma lacks still keeps its weight in Inter.
const missing = { kind: 'text', text: { fontFamily: 'system-ui', fontWeight: 600 } };
const faces = ['Regular', 'Semi Bold', 'Bold'].map(style => ({ family: 'Inter', style }));
const replaced = bridge.webFontFor(missing, bridge.webResolveFontMap(faces, [{ elements: [missing] }]));
assert.equal(replaced.font.style, 'Semi Bold');
assert.equal(replaced.fallback.reason, 'family-not-installed');

// The first color of a CSS gradient starts at the edge its angle names, also in a wide box.
const box = { type: 'FRAME' };
const along = ([[a, b, c]], x, y) => Math.round((a * x + b * y + c) * 1e6) / 1e6 + 0;
const stops = [{ position: 0, color: '#ff0000' }, { position: 1, color: '#0000ff' }];
const fill = (angle, background) => {
  bridge.webNodePaint(box, { box: { width: 200, height: 50 }, paint: { background, linearGradient: { angle, stops } } });
  return box.fills.at(-1).gradientTransform;
};
assert.deepEqual([along(fill(180), 0, 0), along(fill(180), 1, 1)], [0, 1]);
assert.deepEqual([along(fill(90), 0, 1), along(fill(90), 1, 0)], [0, 1]);
const corner = fill(Math.atan2(50, -200) * 180 / Math.PI);
assert.deepEqual([[0, 0], [1, 0], [0, 1], [1, 1]].map(point => along(corner, ...point)), [0, .5, .5, 1]);
fill(90, '#ffffff');
assert.deepEqual(Array.from(box.fills, paint => paint.type), ['SOLID', 'GRADIENT_LINEAR'], 'the color lies below the gradient');

// The system font has another name in Figma, and families name their slanted faces in different ways.
const face = (family, styles, text) => {
  const element = { kind: 'text', text: { fontFamily: 'system-ui', fontWeight: 400, ...text } };
  const available = [{ family: 'Inter', style: 'Regular' }, { family: 'Inter', style: 'Italic' }, ...styles.map(style => ({ family, style }))];
  const found = bridge.webFontFor(element, bridge.webResolveFontMap(available, [{ elements: [element] }]));
  return [found.font.family, found.font.style, found.fallback?.reason];
};
assert.deepEqual(face('SF Pro', ['Regular', 'Semibold'], { fontWeight: 600 }), ['SF Pro', 'Semibold', 'family-alias']);
assert.deepEqual(face('SF Pro', ['Regular', 'Regular Italic'], { italic: true }), ['SF Pro', 'Regular Italic', 'family-alias']);
assert.deepEqual(face('Other', ['Regular'], { italic: true }), ['Inter', 'Italic', 'family-not-installed']);
assert.deepEqual(face('Arial', ['Regular', 'Bold', 'Bold Italic'], { fontFamily: 'Arial', fontWeight: 700, italic: true }), ['Arial', 'Bold Italic', undefined]);
assert.deepEqual(face('Helvetica', ['Regular', 'Oblique'], { fontFamily: 'Helvetica', italic: true }), ['Helvetica', 'Oblique', undefined]);
assert.deepEqual(face('Menlo', ['Regular'], { fontFamily: 'Menlo', italic: true }), ['Menlo', 'Regular', 'italic-not-installed']);
