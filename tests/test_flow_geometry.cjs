const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const source = fs.readFileSync(path.join(__dirname, '../figma-bridge/native_edit.js'), 'utf8');
const mixed = Symbol('mixed');

async function readLabel(properties) {
  const page = { id: '1:1', type: 'PAGE' };
  const frame = {
    id: '2:1', parent: page, type: 'FRAME', x: 110, y: -20, width: 320, height: 640,
    getPluginData: key => key === 'screen' ? 'gallery/home' : '',
    findAll: () => [button, label],
  };
  const button = {
    id: '3:1', parent: frame, type: 'INSTANCE', x: 42, y: 30, width: 100, height: 32,
    fontSize: 99, getPluginData: key => key === 'element' ? 'confirm' : '',
  };
  const label = Object.assign(Object.create(properties), {
    id: '4:1', parent: button, type: 'TEXT', name: 'private name', width: 64, height: 18,
    getPluginData: () => '',
    getRangeLetterSpacing: () => ({ unit: 'PIXELS', value: 0.5 }),
  });
  page.children = [frame, { getPluginData: () => 'gallery/other' }];
  const figma = { fileKey: 'file', currentPage: page, mixed, getNodeByIdAsync: async () => page };
  const context = vm.createContext({ WEB_DESIGN_KEY: 'screen', WEB_ELEMENT_ID: 'element' });
  vm.runInContext(source, context);
  const read = await context.nativeEditDiscovery(figma, {
    file_key: 'file', page_id: page.id,
    web_design: { readback_scope: 'screens', graph_id: 'gallery', screens: [{ id: 'home' }] },
  });
  return JSON.parse(JSON.stringify(read.nodes));
}

test('screen READ distinguishes moved labels using parent coordinates and uniform font size', async () => {
  const initial = { x: 0, y: -1.25, fontSize: 14.5, characters: 'private text' };
  const before = await readLabel(initial);
  const after = await readLabel({ ...initial, x: 6.75 });
  assert.deepEqual(before.map(row => [row.id, row.x, row.y]), [
    ['2:1', 110, -20], ['3:1', 42, 30], ['4:1', 0, -1.25],
  ]);
  assert.ok(!('fontSize' in before[1]));
  assert.equal(before[2].fontSize, 14.5);
  assert.equal(before[2].elementId, 'confirm');
  assert.deepEqual(before[2].letterSpacing, { unit: 'PIXELS', value: 0.5 });
  assert.doesNotMatch(JSON.stringify(before), /private|characters|"name"/);
  assert.deepEqual(after[2], { ...before[2], x: 6.75 });
});

test('unavailable screen metrics are omitted independently without losing other observations', async () => {
  const [, , label] = await readLabel({
    get x() { throw Error('unavailable'); }, y: 3,
    get fontSize() { throw Error('unavailable'); }, characters: 'label',
  });
  assert.equal(label.y, 3);
  assert.ok(!('x' in label) && !('fontSize' in label));
  assert.equal(label.letterSpacing.value, 0.5);
  const [, , sizeOnly] = await readLabel({
    get characters() { throw Error('unavailable'); }, fontSize: 16,
  });
  assert.equal(sizeOnly.fontSize, 16);
  assert.ok(!('letterSpacing' in sizeOnly));
  for (const fontSize of [mixed, NaN, Infinity, '14', null, undefined]) {
    const [, , row] = await readLabel({ x: '2', y: -Infinity, fontSize, characters: '' });
    assert.ok(!('x' in row) && !('y' in row) && !('fontSize' in row));
  }
});
