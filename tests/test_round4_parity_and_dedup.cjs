#!/usr/bin/env node
'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.join(__dirname, '..');
const { combinedBridgeSource, loadBridgeContext } = require('./helpers/load_bridge.cjs');

test('Round 4 JS: graph_token_sync consumerModeOf repair & explicit instanceSwap guards', async () => {
  const ctx = vm.createContext({
    GRAPH_SYNC_SCHEMA: 'figma-flow-graph-token-sync-v1',
  });
  vm.runInContext(combinedBridgeSource(['graph_token_sync.js']), ctx);

  // 1) Explicit instanceSwap guard on bind & literal restore
  const dummyNode = { id: '9:1', type: 'INSTANCE', width: 100, height: 40 };
  assert.throws(
    () => ctx.graphSyncBindField({}, dummyNode, 'instanceSwap', { id: 'v:1' }),
    /component property swap/
  );
  assert.throws(
    () => ctx.graphSyncRestoreLiteral(dummyNode, 'instanceSwap', 'comp-a'),
    /component property swap/
  );

  // 2) Multi-mode consumer repair uses consumerModeOf(node) instead of default mode
  const vars = new Map();
  const rootVar = {
    id: 'root-space',
    name: 'p/space/md',
    resolvedType: 'FLOAT',
    variableCollectionId: 'col-1',
    valuesByMode: { 'mode-light': 12, 'mode-dark': 24 },
    setValueForMode(modeId, next) { this.valuesByMode[modeId] = next; },
  };
  const semVar = {
    id: 'sem-space',
    name: 's/card/pad',
    resolvedType: 'FLOAT',
    variableCollectionId: 'col-1',
    valuesByMode: {
      'mode-light': { type: 'VARIABLE_ALIAS', id: 'root-space' },
      'mode-dark': { type: 'VARIABLE_ALIAS', id: 'root-space' },
    },
    setValueForMode(modeId, next) { this.valuesByMode[modeId] = next; },
  };
  vars.set(rootVar.id, rootVar);
  vars.set(semVar.id, semVar);

  const comp = {
    id: 'comp-1',
    type: 'COMPONENT',
    width: 120,
    height: 48,
    _pad: 20, // detached value before repair (matching repair.before_value)
    _bound: null,
    resolvedVariableModes: { 'col-1': 'mode-dark' },
    get paddingLeft() {
      return this._bound ? rootVar.valuesByMode['mode-dark'] : this._pad;
    },
    set paddingLeft(v) { this._pad = v; this._bound = null; },
    get boundVariables() {
      return this._bound ? { paddingLeft: this._bound } : {};
    },
    setBoundVariable(field, variable) {
      assert.equal(field, 'paddingLeft');
      this._bound = variable ? { type: 'VARIABLE_ALIAS', id: variable.id } : null;
    },
    getPluginData() { return ''; },
    findAll() { return []; },
    async exportAsync() { return new Uint8Array([1]); },
  };
  const inst = {
    id: 'inst-1',
    type: 'INSTANCE',
    width: 120,
    height: 48,
    _bound: { type: 'VARIABLE_ALIAS', id: 'sem-space' },
    resolvedVariableModes: { 'col-1': 'mode-dark' },
    get paddingLeft() { return rootVar.valuesByMode['mode-dark']; },
    get boundVariables() { return { paddingLeft: this._bound }; },
    getPluginData() { return ''; },
    findAll() { return []; },
    async getMainComponentAsync() { return comp; },
    async exportAsync() { return new Uint8Array([1]); },
  };
  let marker = '';
  const page = {
    id: 'page-1',
    async loadAsync() {},
    findAll(fn) { return [comp, inst].filter(fn); },
    getPluginData() { return marker; },
    setPluginData(_k, v) { marker = v; },
  };
  const col = {
    id: 'col-1',
    defaultModeId: 'mode-light',
    modes: [{ modeId: 'mode-light' }, { modeId: 'mode-dark' }],
    variableIds: ['root-space', 'sem-space'],
    getPluginData() { return JSON.stringify({ pageId: 'page-1', collectionId: 'col-1' }); },
  };
  const figma = {
    fileKey: 'file-1',
    currentPage: page,
    variables: {
      async getVariableByIdAsync(id) { return vars.get(id) || null; },
      async getVariableCollectionByIdAsync(id) { return id === 'col-1' ? col : null; },
    },
  };
  const plan = {
    schema: 'figma-flow-graph-token-sync-v1',
    graph_sha256: 'b'.repeat(64),
    file_key: 'file-1',
    page_id: 'page-1',
    collection_id: 'col-1',
    mode_id: 'mode-light',
    pairing: true,
    tokens: [{
      key: 's/card/pad',
      type: 'FLOAT',
      value: 16,
      before: 12,
      values_by_mode: { 'mode-light': 16, 'mode-dark': 24 },
      variable_name: 's/card/pad',
      variable_id: 'sem-space',
      root_variable_id: 'root-space',
      alias_chain: ['sem-space', 'root-space'],
    }],
    components: [{
      id: 'card',
      main_keys: ['comp-1'],
      instance_keys: ['inst-1'],
      properties: { paddingLeft: 's/card/pad' },
    }],
    repair_bindings: [{
      node_id: 'comp-1',
      field: 'paddingLeft',
      token: 's/card/pad',
      before_variable_id: null,
      before_value: 20,
    }],
  };

  // Should validate consumer values in mode-dark (24) without failing against default mode-light (12)
  const report = await ctx.graphTokenSync(figma, plan, 'apply');
  assert.equal(comp.boundVariables.paddingLeft.id, 'sem-space');
  assert.equal(rootVar.valuesByMode['mode-light'], 16);
  assert.equal(report.components[0].consumers.find(c => c.node_id === 'comp-1').classification, 'canonical');
});

test('Round 4 JS: web_design binds TextStyle typography without detaching TEXT nodes & applies grid tracks', async () => {
  const ctx = loadBridgeContext(['web_design.js'], {});
  let styleSeq = 0;
  const textStyles = [];
  const createdAssets = [];
  const rangeBindCalls = [];

  const textNode = {
    id: 't:1',
    type: 'TEXT',
    x: 12,
    y: 12,
    width: 160,
    height: 26,
    characters: 'Pricing',
    fontSize: 18,
    fontName: { family: 'Plus Jakarta Sans', style: 'SemiBold' },
    lineHeight: { unit: 'PIXELS', value: 26 },
    letterSpacing: { unit: 'PIXELS', value: -0.2 },
    fills: [{ type: 'SOLID', color: { r: 0.1, g: 0.1, b: 0.1 }, visible: true, opacity: 1 }],
    boundVariables: {},
    textStyleId: '',
    getRangeAllFontNames() { return [this.fontName]; },
    setRangeBoundVariable(_s, _e, field, v) { rangeBindCalls.push({ field, id: v?.id }); },
    setBoundVariable(field, v) { this.boundVariables[field] = { type: 'VARIABLE_ALIAS', id: v.id }; },
    async setTextStyleIdAsync(id) { this.textStyleId = id; },
    findAll() { return []; },
  };
  const gridFrame = {
    id: 'f:grid',
    type: 'FRAME',
    x: 0,
    y: 0,
    width: 600,
    height: 300,
    layoutMode: 'NONE',
    gridColumnCount: 1,
    gridRowCount: 1,
    gridColumnSizes: [],
    gridRowSizes: [],
    boundVariables: {},
    children: [textNode],
    findAll(pred) { return [textNode].filter(pred); },
    setBoundVariable(field, v) { this.boundVariables[field] = { type: 'VARIABLE_ALIAS', id: v.id }; },
  };
  const figma = {
    createTextStyle() {
      const ts = {
        id: `ts:${++styleSeq}`,
        name: '',
        fontName: null,
        fontSize: 0,
        boundVariables: {},
        setBoundVariable(field, v) { this.boundVariables[field] = { type: 'VARIABLE_ALIAS', id: v.id }; },
      };
      textStyles.push(ts);
      return ts;
    },
    async getLocalTextStylesAsync() { return textStyles; },
    variables: {
      setBoundVariableForPaint(paint, _f, v) {
        return { ...paint, boundVariables: { color: { type: 'VARIABLE_ALIAS', id: v.id } } };
      },
    },
  };

  const fsVar = { id: 'var:fs18' };
  const ffVar = { id: 'var:ffJakarta' };
  const tokenBindings = {
    colorVars: new Map(),
    floatVars: new Map([['18\0FONT_SIZE', fsVar]]),
    stringVars: new Map([['Plus Jakarta Sans\0FONT_FAMILY', ffVar]]),
  };

  const boundStyleMap = await ctx.webApplyTextStyles(figma, gridFrame, new Map(), createdAssets, tokenBindings);
  assert.equal(textStyles.length, 1);
  assert.equal(textStyles[0].boundVariables.fontSize.id, 'var:fs18');
  assert.equal(textStyles[0].boundVariables.fontFamily.id, 'var:ffJakarta');
  assert.equal(textNode.textStyleId, textStyles[0].id);

  await ctx.webBindScreenVariables(figma, gridFrame, tokenBindings, null, boundStyleMap);
  assert.equal(textNode.textStyleId, textStyles[0].id);
  assert.equal(rangeBindCalls.length, 0, 'TEXT node must not overwrite TextStyle font bindings and detach');

  ctx.webApplyAutoLayoutHints(
    gridFrame,
    {
      elements: [{
        id: 'f:grid',
        kind: 'frame',
        box: { x: 0, y: 0, width: 600, height: 300 },
        layoutHints: {
          mode: 'GRID',
          gridColumns: 2,
          gridRowCount: 2,
          gridColumnSizes: [{ type: 'FIXED', value: 240 }, { type: 'FLEX' }],
          gridRowSizes: [{ type: 'HUG' }, { type: 'FIXED', value: 120 }],
          columnGap: 16,
          rowGap: 12,
        },
      }],
    },
    new Map([['f:grid', gridFrame]])
  );
  assert.equal(gridFrame.layoutMode, 'GRID');
  assert.equal(gridFrame.gridColumnCount, 2);
  assert.equal(gridFrame.gridRowCount, 2);
  assert.deepEqual(JSON.parse(JSON.stringify(gridFrame.gridColumnSizes)), [
    { type: 'FIXED', value: 240 },
    { type: 'FLEX' },
  ]);
  assert.deepEqual(JSON.parse(JSON.stringify(gridFrame.gridRowSizes)), [
    { type: 'HUG' },
    { type: 'FIXED', value: 120 },
  ]);
});

test('Round 4 JS: native_style_token_helpers isolates TextStyle cache keys & solid/page helpers', async () => {
  const helpers = require('../figma-bridge/native_style_token_helpers.js');
  let seq = 0;
  const styles = [];
  const figma = {
    createTextStyle() {
      const s = {
        id: `s:${++seq}`,
        name: '',
        fontName: null,
        fontSize: 0,
        boundVariables: {},
        setBoundVariable(field, v) { this.boundVariables[field] = { type: 'VARIABLE_ALIAS', id: v.id }; },
      };
      styles.push(s);
      return s;
    },
    async getLocalTextStylesAsync() { return styles; },
  };
  const cache = new Map();
  const base = {
    name: 'Web/Typography/Body',
    fontName: { family: 'Inter', style: 'Regular' },
    fontSize: 16,
    lineHeight: { unit: 'PIXELS', value: 24 },
    letterSpacing: { unit: 'PIXELS', value: 0 },
  };
  const r1 = await helpers.nativeApplyLocalTextStyle(figma, base, cache);
  const r2 = await helpers.nativeApplyLocalTextStyle(figma, { ...base, fontName: { family: 'Inter', style: 'Bold' } }, cache);
  const r3 = await helpers.nativeApplyLocalTextStyle(figma, { ...base, lineHeight: { unit: 'PIXELS', value: 28 } }, cache);
  const r4 = await helpers.nativeApplyLocalTextStyle(figma, { ...base, fontSizeVar: { id: 'v:16' } }, cache);
  const r5 = await helpers.nativeApplyLocalTextStyle(figma, { ...base }, cache);
  assert.equal(new Set([r1.style.id, r2.style.id, r3.style.id, r4.style.id]).size, 4);
  assert.equal(r5.reused, true);
  assert.equal(r5.style.id, r1.style.id);

  // expectedFontSizeVarId without actual fontSizeVar must not cache under the bound key
  const uncached = await helpers.nativeApplyLocalTextStyle(figma, {
    ...base,
    name: 'PendingStyle',
    expectedFontSizeVarId: 'v:expected',
  }, cache);
  assert.equal(uncached.reused, false);
  assert.equal(
    cache.has(['PendingStyle', 16, 'Inter', 'Regular', 'PIXELS:24', 'PIXELS:0', 'v:expected', ''].join('\0')),
    false
  );

  const solid = helpers.nativeFirstSolidColor([
    { type: 'SOLID', visible: false, color: { r: 0, g: 0, b: 0 } },
    { type: 'SOLID', visible: true, opacity: 0.5, color: { r: 1, g: 0, b: 0 } },
  ]);
  assert.deepEqual(solid, { r: 1, g: 0, b: 0, opacity: 0.5 });
  assert.equal(helpers.nativeFirstSolidHex([{ type: 'SOLID', visible: true, color: { r: 0, g: 1, b: 0 } }]), '#00FF00');

  const page = { id: '0:1', type: 'PAGE' };
  const child = { id: '2:1', parent: { id: '1:1', parent: page } };
  const cycle = { id: '3:1' };
  cycle.parent = cycle;
  assert.equal(helpers.nativeNodeBelongsToPage(child, page), true);
  assert.equal(helpers.nativeNodeBelongsToPage(cycle, page), false);
});

test('Round 4 JS: native_refactor copies Section/styles/boundVariables/INSTANCE_SWAP & restores Stage 4 GRID undo', async () => {
  const ctx = loadBridgeContext(['native_refactor.js'], {
    NATIVE_EDIT_SHA256: 'b'.repeat(64),
    nativeEditScope() {},
    nativeEditDiscovery: async () => ({ schema: 'figma-flow-graph-native-discovery-v1', fileKey: 'f-ref', page_id: '0:1', nodes: [], variables: [] }),
  });
  const createdSections = [];
  let seq = 0;

  const spacingVar = { id: 'var:gap', name: 'gap/sm' };
  const templateChild = {
    id: 'tpl:swap-slot',
    type: 'INSTANCE',
    name: 'IconSlot',
    x: 0,
    y: 0,
    width: 16,
    height: 16,
    clone() {
      return { ...this, id: `clone:${++seq}` };
    },
  };
  const tplFrame = {
    id: 'tpl:1',
    type: 'FRAME',
    name: 'ActionCard',
    x: 0,
    y: 0,
    width: 160,
    height: 80,
    fills: [{ type: 'SOLID', visible: true, opacity: 1, color: { r: 1, g: 1, b: 1 } }],
    effectStyleId: 'es:card',
    gridStyleId: 'gs:card',
    boundVariables: { itemSpacing: { type: 'VARIABLE_ALIAS', id: 'var:gap' } },
    effects: [{ type: 'DROP_SHADOW', radius: 4 }],
    children: [templateChild],
    getPluginData() { return ''; },
    setPluginData() {},
  };
  const targetFrame = {
    id: 'tgt:1',
    type: 'FRAME',
    name: 'ActionCardCopy',
    x: 200,
    y: 0,
    width: 160,
    height: 80,
    visible: true,
    children: [],
    getPluginData() { return ''; },
    setPluginData() {},
  };
  const gridChild = {
    id: 'gc:1',
    type: 'RECTANGLE',
    x: 12,
    y: 16,
    width: 100,
    height: 40,
    resize(w, h) { this.width = w; this.height = h; },
  };
  let throwOnSecondGrid = false;
  let colSizes = [{ type: 'FIXED', value: 120 }];
  const gridConvFrame = {
    id: 'grid:1',
    type: 'FRAME',
    name: 'GridBlock',
    x: 0,
    y: 120,
    width: 320,
    height: 200,
    layoutMode: 'NONE',
    paddingTop: 0,
    paddingRight: 0,
    paddingBottom: 0,
    paddingLeft: 0,
    itemSpacing: 0,
    gridColumnCount: 1,
    gridRowCount: 1,
    gridColumnGap: 0,
    gridRowGap: 0,
    get gridColumnSizes() { return colSizes; },
    set gridColumnSizes(v) { colSizes = v; },
    gridRowSizes: [{ type: 'HUG' }],
    children: [gridChild],
    appendChild(c) { if (!this.children.includes(c)) this.children.push(c); c.parent = this; },
    getPluginData() { return ''; },
    setPluginData() {},
  };
  const failFrame = {
    id: 'fail:1',
    type: 'FRAME',
    name: 'FailTrigger',
    children: [],
    get layoutMode() { return 'NONE'; },
    set layoutMode(_v) { if (throwOnSecondGrid) throw new Error('boom-stage4'); },
    getPluginData() { return ''; },
    setPluginData() {},
  };

  const addedProps = [];
  const page = {
    id: '0:1',
    type: 'PAGE',
    children: [tplFrame, targetFrame, gridConvFrame, failFrame],
    appendChild(c) { if (!this.children.includes(c)) this.children.push(c); c.parent = this; },
    insertChild(idx, c) { this.children.splice(idx, 0, c); c.parent = this; },
    findOne(pred) { return this.children.find(pred) || null; },
    getPluginData() { return ''; },
    setPluginData() {},
  };
  targetFrame.parent = page;
  tplFrame.parent = page;
  gridConvFrame.parent = page;
  failFrame.parent = page;
  const byId = new Map(page.children.map(n => [n.id, n]));
  byId.set(page.id, page);

  const figma = {
    fileKey: 'f-ref',
    currentPage: page,
    variables: {
      async getVariableByIdAsync(id) { return id === 'var:gap' ? spacingVar : null; },
      createVariableCollection() { throw new Error('unused'); },
      createVariable() { throw new Error('unused'); },
    },
    createSection() {
      const sec = {
        id: `sec:${++seq}`,
        type: 'SECTION',
        name: '',
        x: 0,
        y: 0,
        children: [],
        appendChild(c) { this.children.push(c); c.parent = this; },
        resizeWithoutConstraints(w, h) { this.width = w; this.height = h; },
        remove() { page.children = page.children.filter(c => c !== sec); },
      };
      createdSections.push(sec);
      return sec;
    },
    createComponent() {
      const comp = {
        id: `comp:${++seq}`,
        type: 'COMPONENT',
        name: '',
        x: 0,
        y: 0,
        width: 0,
        height: 0,
        children: [],
        boundVariables: {},
        async setEffectStyleIdAsync(id) { this.effectStyleId = id; },
        async setGridStyleIdAsync(id) { this.gridStyleId = id; },
        setBoundVariable(f, v) { this.boundVariables[f] = { type: 'VARIABLE_ALIAS', id: v.id }; },
        resize(w, h) { this.width = w; this.height = h; },
        appendChild(c) { this.children.push(c); c.parent = this; },
        createInstance() {
          return {
            id: `inst:${++seq}`,
            type: 'INSTANCE',
            x: 0,
            y: 0,
            width: comp.width,
            height: comp.height,
            children: comp.children.map(c => ({ ...c })),
            resize(w, h) { this.width = w; this.height = h; },
            setProperties(p) { this.propsSet = p; },
            setPluginData() {},
            getPluginData() { return ''; },
          };
        },
        remove() {},
      };
      return comp;
    },
    combineAsVariants(comps, parent) {
      if (parent && Array.isArray(parent.children)) {
        parent.children = parent.children.filter(c => !comps.includes(c));
      }
      const cs = {
        id: `set:${++seq}`,
        type: 'COMPONENT_SET',
        name: '',
        children: comps,
        width: comps[0].width,
        height: comps[0].height,
        addComponentProperty(name, type, defaultVal, opts) {
          addedProps.push({ name, type, defaultVal, opts });
          return `${name}#swap`;
        },
        remove() { if (parent) parent.children = parent.children.filter(c => c !== cs); },
      };
      parent.appendChild(cs);
      return cs;
    },
    async getNodeByIdAsync(id) { return byId.get(id) || null; },
    async loadFontAsync() {},
  };

  const plan = {
    schema: 'figma-flow-native-edit-plan-v1',
    file_key: 'f-ref',
    page_id: '0:1',
    refactor: {
      schema: 'figma-flow-native-refactor-v1',
      readback_sha256: 'c'.repeat(64),
      collection_name: 'Refactored Tokens',
      variable_promotions: [],
      component_extractions: [{
        component_name: 'Refactored/Card',
        template_node_id: 'tpl:1',
        width: 160,
        height: 80,
        component_properties: [{
          name: 'icon',
          type: 'INSTANCE_SWAP',
          default_value: 'comp:icon-a',
          child_index: 0,
          preferred_values: [{ type: 'COMPONENT', key: 'icon-a' }],
        }],
        instance_targets: [{ node_id: 'tgt:1', x: 200, y: 0, width: 160, height: 80, text_overrides: [] }],
      }],
      auto_layout_conversions: [{
        frame_id: 'grid:1',
        direction: 'GRID',
        grid_columns: 2,
        grid_rows: 1,
        column_gap: 12,
        row_gap: 8,
        padding: [8, 8, 8, 8],
        grid_column_sizes: [{ type: 'FIXED', value: 150 }, { type: 'FLEX' }],
        grid_row_sizes: [{ type: 'FIXED', value: 180 }],
        ordered_children: ['gc:1'],
      }],
    },
  };

  const res = await ctx.nativeRefactorRun(figma, plan, 'apply');
  assert.equal(createdSections.length, 1);
  assert.equal(createdSections[0].type, 'SECTION');
  const setComp = createdSections[0].children[0].children[0];
  assert.equal(setComp.effectStyleId, 'es:card');
  assert.equal(setComp.gridStyleId, 'gs:card');
  assert.equal(setComp.boundVariables.itemSpacing.id, 'var:gap');
  assert.equal(addedProps[0].type, 'INSTANCE_SWAP');
  assert.deepEqual(JSON.parse(JSON.stringify(addedProps[0].opts)), {
    preferredValues: [{ type: 'COMPONENT', key: 'icon-a' }],
  });
  assert.equal(gridConvFrame.layoutMode, 'GRID');
  assert.equal(gridConvFrame.gridColumnCount, 2);

  // Now simulate Stage 4 failure on a second conversion & verify NONE undo restores child geometry
  throwOnSecondGrid = true;
  gridConvFrame.layoutMode = 'NONE';
  gridChild.resize(100, 40);
  gridChild.x = 12;
  gridChild.y = 16;
  const failPlan = {
    ...plan,
    refactor: {
      ...plan.refactor,
      component_extractions: [],
      auto_layout_conversions: [
        ...plan.refactor.auto_layout_conversions,
        { frame_id: 'fail:1', direction: 'HORIZONTAL', gap: 8, padding: [0, 0, 0, 0], ordered_children: [] },
      ],
    },
  };
  await assert.rejects(() => ctx.nativeRefactorRun(figma, failPlan, 'apply'), /boom-stage4/);
  assert.equal(gridConvFrame.layoutMode, 'NONE');
  assert.equal(gridChild.x, 12);
  assert.equal(gridChild.y, 16);
  assert.equal(gridChild.width, 100);
  assert.equal(gridChild.height, 40);
});

test('Round 4 JS: direction_review accepts strokes COLOR bindings and augments readDraft variables', async () => {
  const drPage = {
    id: '0:1',
    type: 'PAGE',
    children: [],
    pluginData: {},
    getPluginData(k) { return this.pluginData[k] || ''; },
    setPluginData(k, v) { this.pluginData[k] = String(v); },
    findAll() { return []; },
    loadAsync: async () => {},
  };
  const liveVar = {
    id: 'v:live',
    scopes: ['STROKE_COLOR'],
    codeSyntax: { WEB: 'var(--border-brand)' },
    hiddenFromPublishing: true,
  };
  const drFigma = {
    fileKey: 'file-dr',
    showUI() {},
    ui: { postMessage() {} },
    currentPage: drPage,
    variables: {
      async getVariableByIdAsync(id) { return id === 'v:live' ? liveVar : null; },
    },
    async getStyleByIdAsync() { return null; },
  };
  const ctx = vm.createContext({
    figma: drFigma,
    __html__: '',
    SELECTED_PRODUCTION: false,
    DRAFT: {
      packet_sha256: 'pkt',
      instance_sha256: 'inst',
      layout_sha256: '0'.repeat(64),
      layout_pin: 'pin',
      prepared_target: null,
      fileKey: 'file-dr',
      candidate_pins: {},
      boundary: 'review',
      candidates: [],
    },
  });
  vm.runInContext(
    combinedBridgeSource(['native_semantic_read.js', 'direction_review.js']),
    ctx
  );

  // 1) declareDraftFoundations accepts strokes for COLOR
  const added = [];
  ctx.declareDraftFoundations({
    id: 'cand-1',
    graph: {
      design_foundations: {
        roles: [{ kind: 'color', token: 'border/brand', value: '#334D66' }],
      },
    },
    foundationBindings: [{
      type: 'COLOR',
      token: 'border/brand',
      value: { r: 0.2, g: 0.3, b: 0.4 },
      bindings: [{ key: 'card.1', field: 'strokes', paintIndex: 0 }],
    }],
  }, (name, type, value) => added.push({ name, type, value }));
  assert.equal(added.length, 1);
  assert.equal(added[0].name, 'cand-1/border/brand');

  // 2) readDraft augments raw.variables with scopes, codeSyntax, hiddenFromPublishing
  ctx.readNativeSemantics = async () => ({
    schema: 'figma-flow-native-read-v1',
    fileKey: 'file-dr',
    pageId: drPage.id,
    nodes: [{ id: drPage.id, type: 'PAGE', parentId: null, children: [] }],
    variables: [{ id: 'v:live', name: 'cand-1/border/brand', resolvedType: 'COLOR' }],
    collections: [],
    styles: [],
  });
  const readback = await ctx.readDraft(drPage);
  assert.deepEqual(JSON.parse(JSON.stringify(readback.variables[0].scopes)), ['STROKE_COLOR']);
  assert.deepEqual(JSON.parse(JSON.stringify(readback.variables[0].codeSyntax)), { WEB: 'var(--border-brand)' });
  assert.equal(readback.variables[0].hiddenFromPublishing, true);
});

test('Round 4 JS: workspaceRelayCanvas dedups boundVariableCount, reads COMPONENT_SET & GRID focus', async () => {
  const host = fs.readFileSync(path.join(ROOT, 'figma-bridge/workspace_host.js'), 'utf8');
  const profilePolicy = JSON.parse(fs.readFileSync(path.join(ROOT, 'library/figma-profile/policy.json'), 'utf8'));
  const panelContracts = JSON.parse(fs.readFileSync(path.join(ROOT, 'library/panel-design/contracts.json'), 'utf8'));
  const activityContract = JSON.parse(fs.readFileSync(path.join(ROOT, 'specs/workspace-activity/graph.json'), 'utf8'))
    .nodes.find(n => n.id === 'CONTRACT-ACTIVITY-01');
  const readLimits = JSON.parse(fs.readFileSync(path.join(ROOT, 'library/figma-profile/read-limits.json'), 'utf8'));

  const page = { id: '0:1', type: 'PAGE', children: [], selection: [] };
  const figma = {
    fileKey: 'f-ws',
    ui: { postMessage() {} },
    currentPage: page,
    on() {},
    editorType: 'figma',
    mode: 'default',
    apiVersion: '1.0.0',
    root: { name: 'Doc', children: [page] },
    viewport: { zoom: 1, scrollAndZoomIntoView() {} },
    showUI() {},
  };
  const ctx = vm.createContext({
    figma,
    __html__: 'HOME',
    WORKSPACE_RELAY_VIEWER: true,
    WORKSPACE_PROFILE_POLICY: profilePolicy,
    WORKSPACE_READ_LIMITS: readLimits,
    WORKSPACE_PANEL_CONTRACTS: panelContracts,
    WORKSPACE_ACTIVITY_CONTRACT: activityContract,
    FLOW_LOCALES: ['ko', 'en', 'ja'],
    WORKSPACE_CHAT_UI: '<html></html>',
    WORKSPACE_CHAT_CONFIG: { url: 'http://127.0.0.1:1', token: '0'.repeat(64) },
    FLOW_TASKS: [],
    WorkspaceChat: { open() { return { handle() {}, close() {} }; } },
    workspaceTaskFigma: () => figma,
  });
  vm.runInContext(host, ctx);

  const setNode = {
    id: '2:10',
    name: 'Button',
    type: 'COMPONENT_SET',
    width: 320,
    height: 160,
    x: 0,
    y: 0,
    layoutMode: 'GRID',
    gridColumnCount: 3,
    gridRowCount: 2,
    gridColumnGap: 16,
    gridRowGap: 12,
    strokeWeight: 1.5,
    fills: [{ type: 'SOLID', visible: true, color: { r: 1, g: 1, b: 1 }, boundVariables: { color: { type: 'VARIABLE_ALIAS', id: 'v:bg' } } }],
    strokes: [],
    effects: [{ type: 'DROP_SHADOW', radius: 4, boundVariables: { radius: { type: 'VARIABLE_ALIAS', id: 'v:rad' } } }],
    layoutGrids: [{ pattern: 'COLUMNS', count: 12, boundVariables: { gutterSize: { type: 'VARIABLE_ALIAS', id: 'v:gut' } } }],
    boundVariables: {
      fills: [{ type: 'VARIABLE_ALIAS', id: 'v:bg' }],
      itemSpacing: { type: 'VARIABLE_ALIAS', id: 'v:gap' },
    },
    componentPropertyDefinitions: {
      Size: { type: 'VARIANT', defaultValue: 'md' },
      State: { type: 'VARIANT', defaultValue: 'default' },
    },
    children: [],
  };
  const canvas = ctx.workspaceRelayCanvas(page, [setNode]);
  assert.equal(canvas.focus.boundVariableCount, 4, 'fills must not be double-counted alongside itemSpacing + effects + layoutGrids');
  assert.equal(canvas.focus.componentPropertyCount, 2);
  assert.deepEqual(JSON.parse(JSON.stringify(canvas.focus.variantProperties)), { Size: 'md', State: 'default' });
  assert.equal(canvas.focus.gridColumnCount, 3);
  assert.equal(canvas.focus.gridRowCount, 2);
  assert.equal(canvas.focus.gridColumnGap, 16);
  assert.equal(canvas.focus.gridRowGap, 12);
  assert.equal(canvas.focus.strokeWeight, 1.5);
});

test('Round 4 JS: relay_view summarizes non-SOLID paints & device_overlay delegates/inspects senior fields', () => {
  const profilePolicy = JSON.parse(fs.readFileSync(path.join(ROOT, 'library/figma-profile/policy.json'), 'utf8'));
  const relaySrc = fs.readFileSync(path.join(ROOT, 'figma-bridge/relay_view.js'), 'utf8');
  const relayCtx = vm.createContext({ WORKSPACE_PROFILE_POLICY: profilePolicy });
  vm.runInContext(relaySrc, relayCtx);

  const readPaints = relayCtx.workspaceReadNodeField({
    fills: [
      { type: 'SOLID', color: { r: 0.2, g: 0.4, b: 0.6 }, visible: true, opacity: 1 },
      { type: 'GRADIENT_LINEAR', visible: true, opacity: 0.8 },
    ],
  }, 'fills', { remaining: 500 });
  assert.equal(readPaints.unavailable, undefined);
  assert.deepEqual(JSON.parse(JSON.stringify(readPaints.value)), [
    { type: 'SOLID', color: { r: 0.2, g: 0.4, b: 0.6 }, opacity: 1, visible: true },
    { type: 'GRADIENT_LINEAR', visible: true, opacity: 0.8 },
  ]);

  const ovCtx = loadBridgeContext(['device_overlay.js'], {});
  const page = { id: '0:1', type: 'PAGE' };
  const frame = {
    id: '10:2',
    name: 'SeniorCard',
    type: 'FRAME',
    x: 16,
    y: 24,
    width: 320,
    height: 180,
    parent: page,
    strokeWeight: 2,
    layoutMode: 'VERTICAL',
    layoutWrap: 'WRAP',
    layoutSizingHorizontal: 'FILL',
    layoutSizingVertical: 'HUG',
    textStyleId: 'ts:body',
    effectStyleId: 'es:elevated',
    gridStyleId: 'gs:8px',
    fills: [{ type: 'SOLID', visible: true, opacity: 0.9, color: { r: 1, g: 0.5, b: 0 }, boundVariables: { color: { type: 'VARIABLE_ALIAS', id: 'v:c' } } }],
    strokes: [],
    boundVariables: {
      fills: [{ type: 'VARIABLE_ALIAS', id: 'v:c' }],
      itemSpacing: { type: 'VARIABLE_ALIAS', id: 'v:s' },
    },
    getPluginData() { return ''; },
  };
  page.selection = [frame];
  assert.equal(ovCtx._pageOwnsNode(page, frame), true);
  assert.deepEqual(JSON.parse(JSON.stringify(ovCtx._colorSummary(frame.fills))), { r: 1, g: 0.5, b: 0, a: 0.9 });

  const inspected = ovCtx.collectSelectionInspect({}, page);
  assert.equal(inspected.items.length, 1);
  assert.equal(inspected.items[0].strokeWeight, 2);
  assert.equal(inspected.items[0].layoutMode, 'VERTICAL');
  assert.equal(inspected.items[0].layoutWrap, 'WRAP');
  assert.equal(inspected.items[0].layoutSizingHorizontal, 'FILL');
  assert.equal(inspected.items[0].layoutSizingVertical, 'HUG');
  assert.equal(inspected.items[0].textStyleId, 'ts:body');
  assert.equal(inspected.items[0].effectStyleId, 'es:elevated');
  assert.equal(inspected.items[0].gridStyleId, 'gs:8px');
  assert.equal(inspected.items[0].boundVariableCount, 2);
});
