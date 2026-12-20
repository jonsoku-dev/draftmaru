#!/usr/bin/env node
'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const ROOT = path.join(__dirname, '..');
const { loadBridgeContext } = require('./helpers/load_bridge.cjs');

test('Round 5 JS: native_edit rejects NEL \\u0085, alpha null, and non-text main_id', () => {
  const ctx = loadBridgeContext(['native_edit.js'], {
    NATIVE_EDIT_PLAN_SCHEMA: 'figma-flow-native-edit-plan-v1',
  });
  assert.equal(ctx.nativeEditValid('Inter\u0085Bold', 'fontFamily'), false);
  assert.equal(ctx.nativeEditValid({ r: 0, g: 0, b: 0, a: null }, 'color'), false);
  assert.throws(
    () => ctx.nativeEditValidatePlan({
      schema: 'figma-flow-native-edit-plan-v1',
      file_key: 'FileKey123',
      page_id: '1:2',
      edits: [{ node_id: '1:3', main_id: '', field: 'paddingLeft', before: 8, after: 12 }],
    }),
    /Unsupported, duplicate or invalid native edit/
  );
});

test('Round 5 JS: graph_token_sync validates values_by_mode, extra COLOR keys, and NEL component strings', async () => {
  const ctx = loadBridgeContext(['graph_token_sync.js'], {
    GRAPH_SYNC_SCHEMA: 'figma-flow-graph-token-sync-v1',
  });
  assert.throws(
    () => ctx.validateComponentFieldValue('STRING', 'bad\u0085value', 'label'),
    /invalid component field value/
  );
  assert.throws(
    () => ctx.validateComponentFieldValue('COLOR', { r: 0.1, g: 0.2, b: 0.3, extra: 1 }, 'tint'),
    /invalid component field value/
  );

  const collection = {
    id: 'col-1',
    name: 'Tokens',
    defaultModeId: 'mode-1',
    modes: [{ modeId: 'mode-1', name: 'Light' }, { modeId: 'mode-2', name: 'Dark' }],
    variableIds: ['v-1'],
    getPluginData(key) {
      return key === 'bloomSemanticTokens' ? JSON.stringify({ pageId: '1:2', collectionId: 'col-1' }) : '';
    },
  };
  const rootVar = {
    id: 'v-1',
    name: 'space/md',
    resolvedType: 'FLOAT',
    variableCollectionId: 'col-1',
    valuesByMode: { 'mode-1': 8, 'mode-2': 12 },
    setValueForMode() {},
  };
  const page = {
    id: '1:2',
    async loadAsync() {},
    findAll() { return []; },
    getPluginData() { return ''; },
  };
  const figma = {
    fileKey: 'FileKey123',
    currentPage: page,
    variables: {
      async getLocalVariableCollectionsAsync() { return [collection]; },
      async getVariableCollectionByIdAsync(id) { return id === 'col-1' ? collection : null; },
      async getVariableByIdAsync(id) { return id === 'v-1' ? rootVar : null; },
    },
    getNodeByIdAsync: async () => page,
  };
  await assert.rejects(
    () => ctx.graphTokenSync(figma, {
      schema: 'figma-flow-graph-token-sync-v1',
      graph_sha256: 'a'.repeat(64),
      file_key: 'FileKey123',
      page_id: '1:2',
      allowed_page_ids: ['1:2'],
      collection_id: 'col-1',
      mode_id: 'mode-1',
      pairing: true,
      tokens: [{
        key: 'space.md',
        variable_id: 'v-1',
        root_variable_id: 'v-1',
        type: 'FLOAT',
        before: 8,
        value: 12,
        values_by_mode: { Dark: Number.NaN },
      }],
      components: [{ main_id: '1:3' }],
    }, 'apply'),
    /invalid mode value/
  );
});

test('Round 5 JS: semantic_tokens fails closed when perMode alias target is missing', async () => {
  const ctx = loadBridgeContext(['semantic_tokens.js'], {
    console,
  });
  const col = {
    id: 'col-1',
    name: 'Foundations',
    defaultModeId: 'm1',
    modes: [{ modeId: 'm1', name: 'Light' }, { modeId: 'm2', name: 'Dark' }],
    variableIds: [],
    setPluginData() {},
    getPluginData() { return ''; },
    renameMode() {},
    addMode(name) { const id = 'm-' + (this.modes.length + 1); this.modes.push({ modeId: id, name }); return id; },
    remove() {},
  };
  const created = {
    id: 'v-1',
    name: 'semantic/bg',
    resolvedType: 'COLOR',
    variableCollectionId: 'col-1',
    valuesByMode: {},
    setValueForMode(modeId, v) { this.valuesByMode[modeId] = v; },
    setPluginData() {},
    remove() {},
  };
  const figma = {
    variables: {
      async getLocalVariableCollectionsAsync() { return []; },
      async getLocalVariablesAsync() { return []; },
      createVariableCollection() { return col; },
      createVariable() { col.variableIds.push(created.id); return created; },
      createVariableAlias(v) { return { type: 'VARIABLE_ALIAS', id: v.id }; },
      async getVariableByIdAsync() { return null; },
    },
  };
  const node = {
    id: '1:3',
    type: 'RECTANGLE',
    fills: [{ type: 'SOLID', color: { r: 1, g: 1, b: 1 } }],
    getPluginData() { return ''; },
    setBoundVariable() {},
  };
  const page = {
    id: '1:2',
    async loadAsync() {},
    getPluginData() { return ''; },
    setPluginData() {},
    findAll() { return [node]; },
  };
  await assert.rejects(
    () => ctx.ensureSemanticTokens(figma, page, {
      sourceHash: '0'.repeat(64),
      systemId: 'sys1',
      collectionName: 'Foundations',
      modes: ['Light', 'Dark'],
      tokens: [{
        name: 'semantic/bg',
        type: 'COLOR',
        value: { r: 1, g: 1, b: 1, a: 1 },
        valuesByMode: { Dark: { alias: 'missing/target' } },
      }],
      bindings: [{ key: '1:3', field: 'fills', token: 'semantic/bg' }],
    }),
    /missing semantic mode alias/
  );
});

test('Round 5 JS: web_design rejects prototype keys and variable type conflicts', async () => {
  const ctx = loadBridgeContext(['web_design.js'], {});
  const badTokens = JSON.parse('{"__proto__":{"type":"number","value":8}}');
  const col = { id: 'c1', name: 'Web Tokens', defaultModeId: 'm1', modes: [{ modeId: 'm1', name: 'Default' }], variableIds: [] };
  const figma = {
    variables: {
      async getLocalVariableCollectionsAsync() { return []; },
      async getLocalVariablesAsync() { return []; },
      async getLocalVariablesAsync() {
        return [{ id: 'v1', variableCollectionId: 'c1', name: 'space/md', resolvedType: 'STRING', setValueForMode() {} }];
      },
      createVariableCollection() { return col; },
      createVariable() { throw Error('should not create'); },
    },
  };
  await assert.rejects(() => ctx.webBindDesignTokens(figma, badTokens), /Invalid web design token entry/);
  await assert.rejects(
    () => ctx.webBindDesignTokens(figma, { '--space-md': { type: 'number', value: 16 } }),
    /variable type mismatch/
  );
});

test('Round 5 JS: native_style_token_helpers, device_overlay, relay_view, direction_review, native_refactor, and panel bounds guards', async () => {
  const helpers = loadBridgeContext(['native_style_token_helpers.js'], {});
  const cyclic = {};
  cyclic.self = cyclic;
  const cyclicRes = await helpers.nativeApplyLocalGridStyle({}, {}, [cyclic], 'Grid/Test', new Map());
  assert.deepEqual(JSON.parse(JSON.stringify(cyclicRes)), { style: null, reused: false });

  const overlayCtx = loadBridgeContext(['device_overlay.js'], {});
  const createdNodes = [];
  const fakePage = { id: '1:2', type: 'PAGE', children: [], appendChild(n) { this.children.push(n); } };
  const fakeTarget = { id: '1:3', parent: fakePage, x: 0, y: 0, width: 390, height: 844 };
  const mkNode = () => {
    const n = { id: 'x-' + createdNodes.length, name: '', x: 0, y: 0, width: 0, height: 0, resize(w, h) { this.width = w; this.height = h; }, appendChild() {}, setPluginData() {} };
    createdNodes.push(n);
    return n;
  };
  const fakeFigma = {
    async getNodeByIdAsync(id) { return id === '1:3' ? fakeTarget : null; },
    createFrame: mkNode,
    createRectangle: mkNode,
    createEllipse: mkNode,
  };
  await overlayCtx.placeDeviceOverlay(fakeFigma, fakePage, {
    targetFrameId: '1:3',
    issues: [{ code: 'diff', bounds: [Number.NaN, 10, 100, 50] }],
  });
  for (const n of createdNodes) {
    assert.ok(Number.isFinite(n.x) && Number.isFinite(n.y) && Number.isFinite(n.width) && Number.isFinite(n.height));
  }

  const rvCtx = loadBridgeContext(['relay_view.js'], {
    WORKSPACE_PROFILE_POLICY: { inspectFields: { fills: 'paints' } },
  });
  const paintRes = rvCtx.workspaceReadNodeField(
    { fills: [{ type: 'SOLID', color: { r: Number.NaN, g: 0.5, b: 0.5 }, opacity: Number.NaN }] },
    'fills',
    { remaining: 100 }
  );
  assert.equal(paintRes.value[0].type, 'SOLID');
  assert.equal(paintRes.value[0].opacity, 1);
  assert.equal(paintRes.value[0].color, undefined);

  const dirCtx = loadBridgeContext(['direction_review.js'], {
    __html__: '',
    figma: { showUI() {}, ui: {} },
  });
  assert.throws(() => dirCtx.draftFoundationName({ id: 'cand1' }, '   '), /Canonical foundation name required/);
  assert.throws(
    () => dirCtx.declareDraftColorRole({ id: 'cand1', colors: {} }, { token: 'color/accent' }, () => {}),
    /missing hex value/
  );

  const refCtx = loadBridgeContext(['native_edit.js', 'native_refactor.js'], {
    NATIVE_EDIT_PLAN_SCHEMA: 'figma-flow-native-edit-plan-v1',
  });
  await assert.rejects(
    () => refCtx.nativeRefactorRun({
      fileKey: 'FileKey123',
      currentPage: { id: '1:2' },
      async getNodeByIdAsync() { return { id: '1:2', type: 'PAGE' }; },
    }, {
      schema: 'figma-flow-native-edit-plan-v1',
      file_key: 'FileKey123',
      page_id: '1:2',
      refactor: {
        schema: 'figma-flow-native-refactor-v1',
        variable_promotions: [{ token_name: 't', type: 'FLOAT', value: 8, bindings: [{ node_id: '1:3', field: 'constructor', before: 8 }] }],
        component_extractions: [],
        auto_layout_conversions: [],
      },
    }),
    /Unsupported refactor field/
  );

  const hookSrc = fs.readFileSync(path.join(ROOT, 'panel-ui/src/useRelaySnapshot.js'), 'utf8');
  const importLines = hookSrc.split('\n').filter((line) => /^\s*import\s+/.test(line));
  assert.equal(importLines.length, 2, 'useRelaySnapshot must keep exactly 2 imports');
  assert.match(hookSrc, /key !== '__proto__' && key !== 'constructor' && key !== 'prototype'/);

  const petSrc = fs.readFileSync(path.join(ROOT, 'panel-ui/src/PetRoom.jsx'), 'utf8');
  assert.match(petSrc, /Number\.isFinite\(action\?\.x\)/);
  assert.match(petSrc, /b\.width\s*>\s*0\s*&&\s*Number\.isFinite\(e\.clientX\)/);
});
