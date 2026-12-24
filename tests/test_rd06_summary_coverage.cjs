const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const root = path.join(__dirname, '..');
const sourcePath = path.join(root, 'figma-bridge', 'native_semantic_read.js');
const source = fs.readFileSync(sourcePath, 'utf8');
assert.ok(source.includes('figma-flow-native-read-summary-v1'), 'summary profile must name its partial coverage');
assert.ok(source.includes('async function readNativeSemantics(figma, page)'));
const {readNativeSemantics} = require(sourcePath);
const {nativeReadGetterLedger} = require('./helpers/native_read_ledger.cjs');

function node(id) {
  return {
    id, name: id, type: 'RECTANGLE', children: [], width: 12, height: 8, fills: [],
    getPluginData: () => '',
    async loadAsync() {},
    findAll() { return this.children; },
  };
}

(async () => {
  const rect = node('rect');
  const page = node('page');
  page.type = 'PAGE';
  page.children = [rect];
  rect.parent = page;
  const figma = {variables: {getLocalVariableCollectionsAsync: async () => []}};
  const request = {profile: 'summary', nodeIds: ['rect'], fields: ['width']};
  const summary = await readNativeSemantics(figma, page, request);
  assert.equal(summary.schema, 'figma-flow-native-read-summary-v1');
  assert.equal(summary.coverage.profile, 'summary');
  assert.deepEqual(summary.coverage.nodeIds, ['rect']);
  assert.deepEqual(summary.coverage.fields, ['width']);
  assert.equal(summary.coverage.complete, false);
  assert.ok(summary.coverage.omitted.includes('styles'));
  assert.ok(summary.coverage.omitted.includes('variables'));
  assert.ok(summary.coverage.omitted.includes('rasterImages'));
  assert.equal(Object.hasOwn(summary, 'variables'), false);
  assert.equal(Object.hasOwn(summary, 'rasterImages'), false);
  assert.equal(Object.hasOwn(summary, 'styles'), false);
  const full = await readNativeSemantics(figma, page);
  assert.equal(summary.nodes.find(item => item.id === 'rect').width, full.nodes.find(item => item.id === 'rect').width);
  assert.equal(full.nodes.find(item => item.id === 'rect').width, 12);
  assert.ok(Array.isArray(full.variables));
  assert.notEqual(full.schema, 'figma-flow-native-read-summary-v1');
  const fallback = await readNativeSemantics(figma, page, {profile: 'summary', nodeIds: ['rect'], fields: ['fills']});
  assert.notEqual(fallback.schema, 'figma-flow-native-read-summary-v1');
  assert.deepEqual(fallback.nodes.find(item => item.id === 'rect').fills, []);
  const fullLedger = await nativeReadGetterLedger(figma, page);
  const summaryLedger = await nativeReadGetterLedger(figma, page, request);
  assert.ok(fullLedger.getters.includes('rect.fills'));
  assert.ok(!fullLedger.getters.includes('rect.exportAsync'));
  assert.ok(summaryLedger.getters.includes('rect.width'));
  assert.ok(!summaryLedger.getters.includes('rect.fills'));
  assert.ok(summaryLedger.getters.length < fullLedger.getters.length);
  const code = fs.readFileSync(path.join(root, 'figma-bridge/code.js'), 'utf8');
  assert.ok(code.includes('message.type === "native-summary"'));
  assert.ok(code.includes('readNativeSemantics(figma, page, {profile: "summary"'));
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
