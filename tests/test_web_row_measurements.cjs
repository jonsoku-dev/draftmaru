const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const bridge = vm.createContext({});
const { combinedBridgeSource } = require('./helpers/load_bridge.cjs');
vm.runInContext(combinedBridgeSource(['web_design.js']), bridge);

// Independent positions and advances from a six-tick Desktop chart, in screen coordinates.
const parent = { id: 'plot', kind: 'frame', box: { x: 38, y: 173, width: 614.73, height: 262 } };
const positions = [64, 171.61, 279.22, 386.84, 494.45, 602.06];
const labels = positions.map((x, i) => ({
  id: 'tick-' + i, kind: 'text', path: ['plot'],
  box: { x, y: 395, width: i === 5 ? 24.67 : 17.53, height: 16 },
  text: { characters: (i * 2 + 1) + '월', fontSize: 13, lineHeight: 17 },
}));
const measured = new Map(labels.map((element, i) => [element, {
  element, parent, node: { type: 'TEXT', ...element.text, width: i === 5 ? 26 : 19, height: 17 },
}]));
bridge.webLayoutText(measured, { elements: [parent, ...labels] }, [], []);
for (const label of labels.slice(1, -1)) {
  const { node } = measured.get(label);
  const center = node.x + node.width / 2 + parent.box.x;
  const expected = label.box.x + label.box.width / 2;
  assert.ok(Math.abs(center - expected) < 0.01, 'native tick center drifted from the captured axis');
}
