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
