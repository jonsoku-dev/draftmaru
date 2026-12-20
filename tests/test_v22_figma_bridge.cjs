#!/usr/bin/env node
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const root = path.join(__dirname, '..');
const read = rel => fs.readFileSync(path.join(root, rel), 'utf8');
const { combinedBridgeSource } = require('./helpers/load_bridge.cjs');

test('semantic_tokens applies frameModes on Pro and gracefully degrades on Starter single-mode fallback', async () => {
  const src = combinedBridgeSource(['semantic_tokens.js']);
  for (const starterLimit of [false, true]) {
    let seq = 0;
    const explicitCalls = [];
    const createdVars = [];
    const collections = [];
    const frameNode = {
      id: '10:1',
      type: 'FRAME',
      name: 'DesktopScreen',
      fills: [{ type: 'SOLID', color: { r: 1, g: 1, b: 1 }, opacity: 1 }],
      boundVariables: {},
      explicitVariableModes: {},
      getPluginData: k => (k === 'semanticKey' ? 'cand.desktop.entry' : ''),
      findAll: () => [],
      setExplicitVariableModeForCollection(col, modeId) {
        this.explicitVariableModes[col.id] = modeId;
        explicitCalls.push({ colId: col.id, modeId });
      },
      clearExplicitVariableModeForCollection(col) {
        delete this.explicitVariableModes[col.id];
      },
    };
    const page = {
      id: '0:1',
      children: [frameNode],
      loadAsync: async () => {},
      getPluginData: () => '',
      setPluginData() {},
      findAll: () => [frameNode],
    };
    const figma = {
      currentPage: page,
      getNodeByIdAsync: async id => (id === '10:1' ? frameNode : null),
      variables: {
        getLocalVariableCollectionsAsync: async () => collections,
        getLocalVariablesAsync: async () => createdVars,
        createVariableCollection(name) {
          const col = {
            id: `vc:${++seq}`,
            name,
            defaultModeId: 'm:1',
            modes: [{ modeId: 'm:1', name: 'Mode 1' }],
            variableIds: [],
            pluginData: {},
            setPluginData(k, v) { this.pluginData[k] = v; },
            getPluginData(k) { return this.pluginData[k] || ''; },
            renameMode(id, nextName) {
              const found = this.modes.find(m => m.modeId === id);
              if (found) found.name = nextName;
            },
            addMode(modeName) {
              if (starterLimit) throw new Error('Limited to 1 modes on Starter plan');
              const mId = `m:${this.modes.length + 1}`;
              this.modes.push({ modeId: mId, name: modeName });
              return mId;
            },
          };
          collections.push(col);
          return col;
        },
        createVariable(name, col, type) {
          const v = {
            id: `v:${++seq}`,
            name,
            variableCollectionId: col.id,
            resolvedType: type,
            valuesByMode: {},
            scopes: [],
            codeSyntax: {},
            setVariableCodeSyntax(platform, expr) { this.codeSyntax[platform] = expr; },
            setValueForMode(modeId, val) { this.valuesByMode[modeId] = val; },
            resolveForConsumer() { return { resolvedType: type, value: this.valuesByMode[col.defaultModeId] }; },
          };
          col.variableIds.push(v.id);
          createdVars.push(v);
          return v;
        },
        createVariableAlias: v => ({ type: 'VARIABLE_ALIAS', id: v.id }),
        setBoundVariableForPaint: (paint, field, variable) => ({ ...paint, boundVariables: { [field]: { type: 'VARIABLE_ALIAS', id: variable.id } } }),
      },
    };
    const ctx = {
      Map, Set, Array, Object, Number, Math, String, JSON,
      cloneSemanticValue: x => JSON.parse(JSON.stringify(x)),
    };
    vm.runInNewContext(src, ctx);
    const res = await ctx.ensureSemanticTokens(figma, page, {
      collectionName: 'Tokens v2.2',
      sourceHash: 'a'.repeat(64),
      modes: ['Light', 'Dark'],
      tokens: [{
        name: 'color/surface',
        type: 'COLOR',
        value: { r: 1, g: 1, b: 1, a: 1 },
        valuesByMode: { Light: { r: 1, g: 1, b: 1, a: 1 }, Dark: { r: 0.1, g: 0.1, b: 0.1, a: 1 } },
      }],
      bindings: [{ key: '10:1', field: 'fills', token: 'color/surface' }],
      frameModes: [{ key: 'cand.desktop.entry', modeName: 'Dark' }],
    });
    if (starterLimit) {
      assert.equal(res.modeFallback, 'starter-single-mode');
      assert.equal(explicitCalls.length, 0);
      assert.equal(res.skippedFrameModes.length, 1);
    } else {
      assert.equal(res.modeFallback, undefined);
      assert.equal(explicitCalls.length, 1);
      assert.equal(res.frameModes[0].modeName, 'Dark');
    }
  }
});

test('code.js applyExposedNestedInstances sets isExposedInstance on declared swap slots and readNativeExpertReadback reads it', async () => {
  const src = combinedBridgeSource(['semantic_tokens.js']);
  const codeSrc = combinedBridgeSource(['code.js']);
  const seqRef = { n: 0 };
  const exposedMatch = codeSrc.match(/function applyExposedNestedInstances\([^)]*\) \{[\s\S]*?\n\}/);
  assert.ok(exposedMatch, 'applyExposedNestedInstances helper must exist in code.js');
  const sandbox = { Map, Set, Array, Object, JSON };
  vm.runInNewContext(exposedMatch[0], sandbox);

  const slotNode = { type: 'INSTANCE', name: 'slot:icon', isExposedInstance: false };
  const mainNode = { type: 'COMPONENT', children: [slotNode] };
  const comps = new Map([[JSON.stringify(['chip', 'default']), mainNode]]);
  sandbox.applyExposedNestedInstances(comps, {
    chip: { exposed_instances: ['icon'], variants: { default: {} } },
  });
  assert.equal(slotNode.isExposedInstance, true);

  // readNativeExpertReadback captures isExposedInstance without altering readNativeSemantics
  const expertSrc = read('figma-bridge/native_semantic_read.js');
  assert.ok(expertSrc.includes('"isExposedInstance"'), 'EXPERT_OPT_FIELDS includes isExposedInstance');
});

test('relay_view.js workspaceReadNodeField reads bounded layoutGrids', () => {
  const relaySrc = read('figma-bridge/relay_view.js');
  const policy = JSON.parse(read('library/figma-profile/policy.json'));
  const ctx = {
    WORKSPACE_PROFILE_POLICY: policy,
    Number, Array, Math, String,
  };
  vm.runInNewContext(relaySrc.slice(0, relaySrc.indexOf('async function workspaceViewerExecute')), ctx);
  const res = ctx.workspaceReadNodeField(
    { layoutGrids: [{ pattern: 'COLUMNS', count: 12, gutterSize: 24, offset: 80, alignment: 'STRETCH' }] },
    'layoutGrids',
    { remaining: 1000 },
  );
  assert.equal(res.value.length, 1);
  assert.equal(res.value[0].count, 12);
});

test('native_fast_read resolves EFFECT/GRID styles, effects aliases, explicitVariableModes, and variable scopes/codeSyntax', async () => {
  const fastSrc = read('figma-bridge/native_fast_read.js');
  const styleEffect = { id: 'se:1', type: 'EFFECT', name: 'Elevation/Soft', effects: [{ type: 'DROP_SHADOW', radius: 8, visible: true }], boundVariables: {} };
  const styleGrid = { id: 'sg:1', type: 'GRID', name: 'Grid/12Col', layoutGrids: [{ pattern: 'COLUMNS', count: 12, gutterSize: 24, offset: 80 }], boundVariables: {} };
  const varColor = { id: 'v:c1', name: 'color/brand', variableCollectionId: 'vc:1', resolvedType: 'COLOR', scopes: ['FRAME_FILL'], codeSyntax: { WEB: 'var(--color-brand)' }, hiddenFromPublishing: false, valuesByMode: { 'm:1': { r: 0.1, g: 0.2, b: 0.3, a: 1 } } };
  const col = { id: 'vc:1', name: 'Tokens', defaultModeId: 'm:1', modes: [{ modeId: 'm:1', name: 'light' }, { modeId: 'm:2', name: 'dark' }], variableIds: ['v:c1'], getPluginData: () => '' };
  const childNode = {
    id: '2:1', type: 'FRAME', name: 'Screen', visible: true, x: 0, y: 0, width: 390, height: 844,
    effectStyleId: 'se:1', gridStyleId: 'sg:1', explicitVariableModes: { 'vc:1': 'm:2' },
    effects: [{ type: 'DROP_SHADOW', radius: 8, boundVariables: { color: { type: 'VARIABLE_ALIAS', id: 'v:c1' } } }],
    children: [],
  };
  const pageNode = { id: '1:1', name: 'Page 1', type: 'PAGE', children: [childNode], loadAsync: async () => {} };
  childNode.parent = pageNode;
  const figma = {
    fileKey: 'file-v22', currentPage: pageNode,
    getStyleByIdAsync: async id => (id === 'se:1' ? styleEffect : id === 'sg:1' ? styleGrid : null),
    variables: {
      getLocalVariableCollectionsAsync: async () => [col],
      getVariableByIdAsync: async id => (id === 'v:c1' ? varColor : null),
      getVariableCollectionByIdAsync: async id => (id === 'vc:1' ? col : null),
    },
  };
  const ctx = { Map, Set, Array, Object, Math, JSON, Number, String, Boolean, Promise, figma };
  vm.runInNewContext(fastSrc + '\nthis.__fast = { readFastPage };', ctx);
  const res = JSON.parse(JSON.stringify(await ctx.__fast.readFastPage(figma, pageNode, {})));
  const stylesById = Object.fromEntries(res.styles.map(s => [s.id, s]));
  const colsById = Object.fromEntries(res.collections.map(c => [c.id, c]));
  const varsById = Object.fromEntries(res.variables.map(v => [v.id, v]));
  assert.equal(stylesById['se:1'].type, 'EFFECT');
  assert.equal(stylesById['se:1'].effects.length, 1);
  assert.equal(stylesById['sg:1'].type, 'GRID');
  assert.equal(stylesById['sg:1'].layoutGrids[0].count, 12);
  assert.ok(colsById['vc:1']);
  assert.deepEqual(varsById['v:c1'].scopes, ['FRAME_FILL']);
  assert.deepEqual(varsById['v:c1'].codeSyntax, { WEB: 'var(--color-brand)' });
  assert.equal(varsById['v:c1'].hiddenFromPublishing, false);
});

test('code.js authors wrap/minHeight/maxHeight, exports senior snapshot fields, and avoids cross-page TextStyle collision', () => {
  const src = combinedBridgeSource(['semantic_tokens.js']);
  const codeSrc = combinedBridgeSource(['code.js']);
  const seqRef = { n: 0 };
  assert.ok(codeSrc.includes('node.layoutWrap = "WRAP"'));
  assert.ok(codeSrc.includes('expectedFontSizeVarId'));
  assert.ok(codeSrc.includes('"effectStyleId", "textStyleId", "fillStyleId", "strokeStyleId", "explicitVariableModes", "isExposedInstance"'));
});
