// A layer never gets another color because its color has a CSS variable.
const test = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const { createFakeFigma } = require('./helpers/fake_design_figma.cjs');
const { combinedBridgeSource } = require('./helpers/load_bridge.cjs');

const solid = opacity => ({ type: 'SOLID', color: { r: 0, g: 0, b: 0 }, opacity });

async function bind(wrap = frame => frame) {
  const { figma } = createFakeFigma({});
  const context = vm.createContext({ figma, setTimeout, clearTimeout });
  vm.runInContext(combinedBridgeSource(['web_design.js']), context);
  const tokens = { '--muted': { type: 'color', value: '#000000b8', scopes: ['ALL_FILLS'] }, '--ink': { type: 'color', value: '#000000', scopes: ['ALL_FILLS'] } };
  const bindings = await context.webBindDesignTokens(figma, tokens);
  const frame = wrap(figma.createFrame());
  frame.fills = [solid(1), solid(184 / 255)];
  await context.webBindScreenVariables(figma, frame, bindings);
  return frame.fills.map(paint => [Math.round(paint.opacity * 255), Boolean(paint.boundVariables?.color)]);
}

test('a translucent color keeps its opacity, and an opaque one its variable, when Figma drops the opacity', async () => {
  assert.deepEqual(await bind(), [[255, true], [184, false]]);
});

test('a translucent color keeps its variable when Figma keeps the opacity', async () => {
  // This frame stores its fills as they are written.
  assert.deepEqual(await bind(() => ({ type: 'FRAME', fills: [] })), [[255, true], [184, true]]);
});
