// The report on the lowest text tells a cut that the page has too from a text that the import lost.
const test = require('node:test');
const assert = require('node:assert/strict');
const { loadBridgeContext } = require('./helpers/load_bridge.cjs');

const { webCoverage } = loadBridgeContext(['web_design.js'], {});
function report(bottom, node) {
  const frame = { height: 900, findAll: match => (node ? [node].filter(match) : []) };
  if (node) Object.assign(node, { parent: frame, getPluginData: () => 'el-1' });
  const { complete, reasons, last_text: last } = webCoverage(frame, { coverage: { requestedExtent: 'viewport', extent: 'viewport', height: 900,
    complete: true, reasons: [], lastText: { elementId: 'el-1', bottom } } });
  return [last.status, complete, reasons.length];
}

test('the last text is verified, partly visible, outside or missing', () => {
  assert.deepEqual(report(880, { y: 860, height: 20 }), ['verified', true, 0]);
  assert.deepEqual(report(900.32, { y: 876.82, height: 25 }), ['partially-visible', true, 0]);
  assert.deepEqual(report(880, { y: 890, height: 20 }), ['partially-visible', false, 1]);
  assert.deepEqual(report(880, { y: 950, height: 20 }), ['outside-viewport', false, 1]);
  assert.deepEqual(report(880, { y: 860, height: 20, visible: false }), ['missing', false, 1]);
  assert.deepEqual(report(880, null), ['missing', false, 1]);
});
