// Auto layout must never move what the browser measured. The fake file lays frames out the way Figma does.
const test = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const { createFakeFigma } = require('./helpers/fake_design_figma.cjs');
const { combinedBridgeSource } = require('./helpers/load_bridge.cjs');

function layOut(size, hints, boxes) {
  const { figma } = createFakeFigma({});
  const context = vm.createContext({ figma, setTimeout, clearTimeout });
  vm.runInContext(combinedBridgeSource(['web_design.js']), context);
  const frame = figma.createFrame();
  frame.resize(...size);
  const nodes = boxes.map(([x, y, width, height]) => {
    const node = figma.createRectangle();
    node.resize(width, height);
    node.x = x; node.y = y;
    frame.appendChild(node);
    return node;
  });
  context.webApplyAutoLayoutHints({ elements: [{ id: 'f', kind: 'frame', layoutHints: { mode: 'FLEX', direction: 'HORIZONTAL', wrap: false, gap: 0, padding: [0, 0, 0, 0], ...hints } }] },
    new Map([['f', { frame }]]));
  assert.deepEqual([frame.width, frame.height], size);
  assert.deepEqual(nodes.map(node => [node.x, node.y, node.width, node.height]), boxes);
  return frame.layoutMode;
}

test('a centered icon stays centered in an auto layout button', () => {
  assert.equal(layOut([40, 40], { primaryAxisAlignItems: 'CENTER', counterAxisAlignItems: 'CENTER' }, [[10, 10, 20, 20]]), 'HORIZONTAL');
});

test('an icon at the far end of a bar stays there', () => {
  assert.equal(layOut([300, 48], { padding: [0, 12, 0, 12], primaryAxisAlignItems: 'SPACE_BETWEEN', counterAxisAlignItems: 'CENTER' }, [[12, 16, 26, 16], [272, 16, 16, 16]]), 'HORIZONTAL');
});

test('a frame that auto layout would rearrange keeps its measured positions instead', () => {
  assert.equal(layOut([40, 40], {}, [[10, 10, 20, 20]]), 'NONE');
  assert.equal(layOut([200, 40], { gap: 8, counterAxisAlignItems: 'CENTER' }, [[0, 10, 20, 20], [120, 10, 20, 20]]), 'NONE');
  assert.equal(layOut([100, 100], { mode: 'GRID', gridColumns: 2 }, [[4, 4, 20, 20], [70, 30, 20, 20]]), 'NONE');
});

test('a grid with one column becomes a vertical stack', () => {
  // A new grid in Figma has two columns, and Figma refuses to remove one that holds a child.
  assert.equal(layOut([100, 60], { mode: 'GRID', direction: 'GRID', gridColumns: 1, columnGap: 0, rowGap: 10, gap: undefined }, [[0, 0, 100, 20], [0, 30, 100, 30]]), 'VERTICAL');
});
