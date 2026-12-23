#!/usr/bin/env node
const assert = require('node:assert/strict');
const { execFileSync } = require('node:child_process');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const ROOT = path.join(__dirname, '..');
const { combinedBridgeSource, loadBridgeContext } = require('./helpers/load_bridge.cjs');

test('PetRoom focusCapabilities & localized inspector labels across ko/en/ja', () => {
  const petSrc = fs.readFileSync(path.join(ROOT, 'panel-ui/src/PetRoom.jsx'), 'utf8');
  assert.match(petSrc, /function focusCapabilities\(focus\)/);
  assert.match(petSrc, /componentPropertyCount/);
  const relay = JSON.parse(fs.readFileSync(path.join(ROOT, 'figma-bridge/locales/relay.json'), 'utf8'));
  const expectedKeys = [
    'gapValue', 'rowGapValue', 'gridStyle', 'effectStyle',
    'textStyle', 'fillStyle', 'strokeStyle', 'varsCount', 'modesCount', 'propsCount',
  ];
  for (const key of expectedKeys) {
    const fullKey = `relay.pet.inspector.${key}`;
    for (const locale of ['ko', 'en', 'ja']) {
      assert.equal(typeof relay[fullKey]?.[locale], 'string', `Missing ${fullKey}.${locale}`);
      assert.ok(relay[fullKey][locale].length > 0, `Empty ${fullKey}.${locale}`);
    }
  }
});

test('web_design multi-mode variables, STRING fontFamily TextStyles, explicit_mode & rollback', async () => {
  let seq = 0;
  const collections = [];
  const variables = [];
  const textStyles = [];
  const textNode = {
    id: 't:1',
    type: 'TEXT',
    characters: 'Headline',
    fontSize: 16,
    fontName: { family: 'Inter', style: 'Regular' },
    lineHeight: { unit: 'PIXELS', value: 24 },
    letterSpacing: { unit: 'PIXELS', value: 0 },
    fills: [{ type: 'SOLID', color: { r: 0.1, g: 0.2, b: 0.3 }, visible: true, opacity: 1 }],
    boundVariables: {},
    rangeBound: {},
    textStyleId: '',
    getRangeAllFontNames: () => [{ family: 'Inter', style: 'Regular' }],
    getRangeBoundVariable: (_s, _e, f) => textNode.rangeBound[f] || null,
    setRangeBoundVariable: (_s, _e, f, v) => {
      if (v) textNode.rangeBound[f] = { type: 'VARIABLE_ALIAS', id: v.id };
      else delete textNode.rangeBound[f];
    },
    setBoundVariable(field, v) {
      if (v) this.boundVariables[field] = { type: 'VARIABLE_ALIAS', id: v.id };
      else delete this.boundVariables[field];
    },
    setTextStyleIdAsync: async id => { textNode.textStyleId = id; },
    findAll: () => [],
  };
  const rootFrame = {
    id: 'f:1',
    type: 'FRAME',
    fills: [{ type: 'SOLID', color: { r: 1, g: 1, b: 1 }, visible: true, opacity: 1 }],
    itemSpacing: 16,
    minHeight: 400,
    maxHeight: 900,
    boundVariables: {},
    explicitVariableModes: {},
    children: [textNode],
    findAll: pred => [textNode].filter(pred),
    setBoundVariable(field, v) {
      if (v) this.boundVariables[field] = { type: 'VARIABLE_ALIAS', id: v.id };
      else delete this.boundVariables[field];
    },
    setExplicitVariableModeForCollection(col, modeId) {
      this.explicitVariableModes[col.id] = modeId;
    },
  };
  const page = { id: '0:1', type: 'PAGE', children: [rootFrame] };
  const figma = {
    currentPage: page,
    mixed: Symbol('mixed'),
    loadFontAsync: async () => {},
    createTextStyle() {
      const ts = {
        id: `ts:${++seq}`,
        name: '',
        fontName: null,
        fontSize: 0,
        boundVariables: {},
        setBoundVariable(field, v) { this.boundVariables[field] = { type: 'VARIABLE_ALIAS', id: v.id }; },
        remove() { const idx = textStyles.indexOf(ts); if (idx >= 0) textStyles.splice(idx, 1); },
      };
      textStyles.push(ts);
      return ts;
    },
    getLocalTextStylesAsync: async () => textStyles,
    getStyleByIdAsync: async id => textStyles.find(s => s.id === id) || null,
    variables: {
      getLocalVariableCollectionsAsync: async () => collections,
      getLocalVariablesAsync: async () => variables,
      createVariableCollection(name) {
        const col = {
          id: `vc:${++seq}`,
          name,
          defaultModeId: 'm:1',
          modes: [{ modeId: 'm:1', name: 'Mode 1' }],
          variableIds: [],
          renameMode(id, next) { col.modes.find(m => m.modeId === id).name = next; },
          addMode(next) { const mid = `m:${col.modes.length + 1}`; col.modes.push({ modeId: mid, name: next }); return mid; },
          remove() { const i = collections.indexOf(col); if (i >= 0) collections.splice(i, 1); },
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
          setValueForMode(mId, val) { v.valuesByMode[mId] = val; },
          setVariableCodeSyntax(p, expr) { v.codeSyntax[p] = expr; },
          resolveForConsumer: () => ({ resolvedType: type, value: v.valuesByMode[col.defaultModeId] }),
          remove() { const i = variables.indexOf(v); if (i >= 0) variables.splice(i, 1); },
        };
        variables.push(v);
        col.variableIds.push(v.id);
        return v;
      },
      setBoundVariableForPaint: (paint, field, variable) => ({ ...paint, boundVariables: { [field]: { type: 'VARIABLE_ALIAS', id: variable.id } } }),
    },
  };

  const ctx = loadBridgeContext(['web_design.js'], { figma, Map, Set, Array, Object, Math, JSON, Error, RegExp });
  const createdAssets = [];
  const bindings = await ctx.webBindDesignTokens(
    figma,
    {
      '--surface-bg': { type: 'color', value: '#ffffff', valuesByMode: { light: '#ffffff', dark: '#0f172a' }, scopes: ['FRAME_FILL'] },
      '--font-body': { type: 'fontFamily', value: 'Inter', valuesByMode: { light: 'Inter', dark: 'Pretendard' } },
      '--gap-md': { type: 'number', value: 16, valuesByMode: { light: 16, dark: 24 } },
      '--type-md': { type: 'number', value: 16 },
      '--panel-min-height': { type: 'number', value: 400 },
    },
    ['light', 'dark'],
    createdAssets,
  );
  assert.equal(collections[0].modes.map(m => m.name).join(','), 'light,dark');
  assert.equal(variables.find(v => v.name === 'font/body').resolvedType, 'STRING');
  await ctx.webApplyTextStyles(figma, rootFrame, new Map(), createdAssets);
  await ctx.webBindScreenVariables(figma, rootFrame, bindings, 'dark');
  assert.equal(rootFrame.explicitVariableModes[collections[0].id], 'm:2');
  assert.ok(rootFrame.boundVariables.minHeight?.id);
  assert.ok(textNode.rangeBound.fontFamily?.id);
  assert.ok(textNode.rangeBound.fontSize?.id);
  assert.ok(textNode.textStyleId, 'TextStyle assigned to textNode');
  assert.equal(createdAssets.length, 2, 'collection + created textStyle registered for rollback');

  // Verify webNativeEffects supports BACKGROUND_BLUR
  const blurEff = ctx.webNativeEffects([{ type: 'BACKGROUND_BLUR', radius: 12, visible: true }]);
  assert.deepEqual(JSON.parse(JSON.stringify(blurEff)), [{ type: 'BACKGROUND_BLUR', blurType: 'NORMAL', radius: 12, visible: true }]);
});

test('graph_token_sync explicit multi-mode target, values_by_mode & pair migration scopes/hiding', async () => {
  vm.runInThisContext(execFileSync(process.env.PYTHON || 'python3', [
    '-B', '-c',
    'import json,sys; sys.path.insert(0, sys.argv[1]); import graph_sync; sys.stdout.write("var GRAPH_SYNC_SCHEMA = "+json.dumps(graph_sync.SCHEMA)+";")',
    path.join(ROOT, 'tools'),
  ], { encoding: 'utf8' }));
  const { graphTokenSync } = require('../figma-bridge/graph_token_sync.js');

  const vars = new Map();
  const rootVar = {
    id: 'r:1', name: 's/pad', resolvedType: 'FLOAT', variableCollectionId: 'c:1',
    valuesByMode: { 'm:1': 16, 'm:2': 24 }, pluginData: {},
    setValueForMode(mid, val) { this.valuesByMode[mid] = val; },
    getPluginData(k) { return this.pluginData[k] || ''; },
    setPluginData(k, v) { this.pluginData[k] = v; },
  };
  const semVar = {
    id: 's:1', name: 'sem/pad', resolvedType: 'FLOAT', variableCollectionId: 'c:1',
    valuesByMode: { 'm:1': { type: 'VARIABLE_ALIAS', id: 'r:1' }, 'm:2': { type: 'VARIABLE_ALIAS', id: 'r:1' } }, pluginData: {},
    setValueForMode(mid, val) { this.valuesByMode[mid] = val; },
    getPluginData(k) { return this.pluginData[k] || ''; },
    setPluginData(k, v) { this.pluginData[k] = v; },
  };
  vars.set('r:1', rootVar);
  vars.set('s:1', semVar);
  const resolveBound = (node, field, fallback) => {
    const alias = node.boundVariables?.[field];
    if (!alias?.id) return fallback;
    let v = vars.get(alias.id);
    const mId = node.resolvedVariableModes?.['c:1'] || 'm:1';
    for (let i = 0; i < 4 && v; i++) {
      const raw = v.valuesByMode[mId];
      if (raw && raw.type === 'VARIABLE_ALIAS') v = vars.get(raw.id);
      else return raw;
    }
    return fallback;
  };
  const compNode = {
    id: 'n:1', type: 'COMPONENT', width: 100, height: 40,
    get paddingTop() { return resolveBound(this, 'paddingTop', 24); },
    get itemSpacing() { return resolveBound(this, 'itemSpacing', 16); },
    resolvedVariableModes: { 'c:1': 'm:2' },
    boundVariables: { paddingTop: { type: 'VARIABLE_ALIAS', id: 's:1' } },
    setBoundVariable(field, v) { if (v) this.boundVariables[field] = { type: 'VARIABLE_ALIAS', id: v.id }; else delete this.boundVariables[field]; },
    getInstancesAsync: async () => [instNode],
    getPluginData: () => '', findAll: () => [],
    exportAsync: async () => new Uint8Array(),
  };
  const instNode = {
    id: 'n:2', type: 'INSTANCE', width: 100, height: 40,
    get paddingTop() { return resolveBound(this, 'paddingTop', 24); },
    get itemSpacing() { return resolveBound(this, 'itemSpacing', 16); },
    resolvedVariableModes: { 'c:1': 'm:2' },
    boundVariables: { paddingTop: { type: 'VARIABLE_ALIAS', id: 's:1' } },
    setBoundVariable(field, v) { if (v) this.boundVariables[field] = { type: 'VARIABLE_ALIAS', id: v.id }; else delete this.boundVariables[field]; },
    getMainComponentAsync: async () => compNode,
    getPluginData: () => '', findAll: () => [],
    exportAsync: async () => new Uint8Array(),
  };
  let pageMarker = '';
  const page = {
    id: 'p:1',
    loadAsync: async () => {},
    findAll: fn => [compNode, instNode].filter(fn),
    getPluginData: () => pageMarker,
    setPluginData(_k, v) { pageMarker = v; },
  };
  const col = {
    id: 'c:1', defaultModeId: 'm:1',
    modes: [{ modeId: 'm:1', name: 'light' }, { modeId: 'm:2', name: 'dark' }],
    variableIds: ['r:1', 's:1'],
    getPluginData: () => JSON.stringify({ pageId: 'p:1', collectionId: 'c:1' }),
  };
  const figma = {
    fileKey: 'fk', currentPage: page,
    variables: {
      getVariableByIdAsync: async id => vars.get(id) || null,
      getVariableCollectionByIdAsync: async id => (id === 'c:1' ? col : null),
      createVariable(name, c, type) {
        const v = {
          id: `nv:${vars.size + 1}`, name, variableCollectionId: c.id, resolvedType: type,
          valuesByMode: {}, scopes: [], codeSyntax: {}, hiddenFromPublishing: false, pluginData: {},
          setValueForMode(m, val) { this.valuesByMode[m] = val; },
          setVariableCodeSyntax(p, expr) { this.codeSyntax[p] = expr; },
          getPluginData(k) { return this.pluginData[k] || ''; },
          setPluginData(k, v2) { this.pluginData[k] = v2; },
          remove() { vars.delete(this.id); },
        };
        vars.set(v.id, v);
        c.variableIds.push(v.id);
        return v;
      },
      createVariableAlias: v => ({ type: 'VARIABLE_ALIAS', id: v.id }),
      setBoundVariableForPaint: (paint, field, v) => ({ ...paint, boundVariables: { [field]: { type: 'VARIABLE_ALIAS', id: v.id } } }),
    },
  };
  const basePlan = {
    schema: 'figma-flow-graph-token-sync-v1',
    graph_sha256: 'a'.repeat(64),
    file_key: 'fk',
    page_id: 'p:1',
    collection_id: 'c:1',
    pairing: true,
    tokens: [{
      key: 'sem/pad', type: 'FLOAT', value: 28, before: 24,
      variable_name: 'sem/pad', variable_id: 's:1', root_variable_id: 'r:1',
      alias_chain: ['s:1', 'r:1'],
      values_by_mode: { light: 20, dark: 28 },
    }],
    components: [{ id: 'box', main_keys: ['n:1'], instance_keys: ['n:2'], properties: { paddingTop: 'sem/pad' } }],
  };
  await assert.rejects(() => graphTokenSync(figma, basePlan, 'inspect'), /exact local single-mode collection required/);
  const applied = await graphTokenSync(figma, { ...basePlan, mode_name: 'dark' }, 'apply');
  assert.equal(rootVar.valuesByMode['m:1'], 20);
  assert.equal(rootVar.valuesByMode['m:2'], 28);
  assert.equal(applied.tokens[0].resolved, 28);

  // Pair migration via graphTokenSync creates alias + hidden internal root with scopes and multi-mode values
  pageMarker = '';
  compNode.resolvedVariableModes = { 'c:1': 'm:1' };
  instNode.resolvedVariableModes = { 'c:1': 'm:1' };
  const migPlan = {
    schema: 'figma-flow-graph-token-sync-v1',
    graph_sha256: 'b'.repeat(64),
    file_key: 'fk',
    page_id: 'p:1',
    collection_id: 'c:1',
    mode_name: 'light',
    pairing: true,
    system_id: 'ds1',
    namespace: 'ssot/ds1',
    tokens: [{
      key: 'gap/card', type: 'FLOAT', value: 16, create: true,
      variable_name: 'ssot/ds1/gap/card',
      root_variable_name: 'ssot/ds1/prim/gap/card',
      values_by_mode: { light: 16, dark: 24 },
    }],
    components: [{ id: 'box', main_keys: ['n:1'], instance_keys: ['n:2'], properties: { gap: 'gap/card' } }],
    migrations: [
      { token: 'gap/card', node_id: 'n:1', field: 'gap', before_variable_id: null, before_value: 16 },
      { token: 'gap/card', node_id: 'n:2', field: 'gap', before_variable_id: null, before_value: 16 },
    ],
  };
  await graphTokenSync(figma, migPlan, 'apply');
  const createdRoot = [...vars.values()].find(v => v.name === 'ssot/ds1/prim/gap/card');
  const createdAlias = [...vars.values()].find(v => v.name === 'ssot/ds1/gap/card');
  assert.ok(createdRoot && createdAlias);
  assert.equal(createdRoot.hiddenFromPublishing, true);
  assert.equal(createdRoot.valuesByMode['m:2'], 24);
  assert.deepEqual([...createdAlias.scopes], ['GAP']);
  assert.equal(createdAlias.codeSyntax.WEB, 'var(--gap-card)');
});

test('direction_review generalized effects, multi-mode declareDraftToken merge & readDraft style readback', async () => {
  let seq = 0;
  const effectStyles = [];
  const gridStyles = [];
  const textStyles = [];
  const pageData = new Map();
  const screen = { id: '2:1', type: 'FRAME', width: 1280, height: 800, effects: [], layoutGrids: [], getPluginData: () => '', setEffectStyleIdAsync: async id => { screen.effectStyleId = id; }, setGridStyleIdAsync: async id => { screen.gridStyleId = id; } };
  const page = {
    id: '0:1', type: 'PAGE', children: [screen], flowStartingPoints: [],
    loadAsync: async () => {},
    getPluginData: k => pageData.get(k) || '',
    setPluginData: (k, v) => pageData.set(k, v),
    findAll: () => [screen],
  };
  const figma = {
    fileKey: 'fk',
    currentPage: page,
    showUI() {},
    ui: { postMessage() {} },
    createEffectStyle: () => { const s = { id: `es:${++seq}`, type: 'EFFECT', name: '', effects: [] }; effectStyles.push(s); return s; },
    createGridStyle: () => { const s = { id: `gs:${++seq}`, type: 'GRID', name: '', layoutGrids: [] }; gridStyles.push(s); return s; },
    getLocalEffectStylesAsync: async () => effectStyles,
    getLocalGridStylesAsync: async () => gridStyles,
    getStyleByIdAsync: async id => [...effectStyles, ...gridStyles, ...textStyles].find(s => s.id === id) || null,
  };
  const ctx = loadBridgeContext(['native_semantic_read.js', 'direction_review.js'], {
    figma, __html__: '', SELECTED_PRODUCTION: false,
    DRAFT: { packet_sha256: 'a'.repeat(64), instance_sha256: 'b'.repeat(64), layout_sha256: 'c'.repeat(64), layout_pin: 'pin', prepared_target: null, fileKey: 'fk', candidate_pins: {}, boundary: 'review', candidates: [] },
  });
  const tokens = [];
  ctx.declareDraftToken(tokens, 'a/color/bg', 'COLOR', { r: 1, g: 1, b: 1 }, null, { valuesByMode: { light: { r: 1, g: 1, b: 1 }, dark: { r: 0, g: 0, b: 0 } } });
  ctx.declareDraftToken(tokens, 'a/color/bg', 'COLOR', { r: 1, g: 1, b: 1 });
  assert.ok(tokens[0].valuesByMode.dark, 'Re-declaring base token preserves valuesByMode without conflict');

  // preflight checks modes & explicit_mode & generalized effects
  const problems = ctx.preflightDraft({
    modes: ['light', 'dark'],
    candidates: [{
      id: 'c1',
      fonts: { body: { family: 'Inter', style: 'Regular' } },
      prototype: { states: [{ id: 's1', screen: 'SCR-1', title: 'S1' }], bindings: [] },
      control_styles: { desktop: {}, mobile: {} },
      state_layouts: {
        desktop: { s1: { width: 1280, height: 800, bg: 'paper', explicit_mode: 'sepia', layers: [{ id: 'bg', kind: 'rect', x: 0, y: 0, w: 100, h: 100, shadows: [], effects: [] }], control_boxes: {} } },
        mobile: { s1: { width: 390, height: 844, bg: 'paper', explicit_mode: 'dark', effects: [{ type: 'BACKGROUND_BLUR', radius: 10 }], layers: [{ id: 'card', kind: 'rect', x: 0, y: 0, w: 100, h: 100, effects: [{ type: 'INNER_SHADOW', radius: 4, offset: { x: 0, y: 1 }, color: '#000000', opacity: 0.2 }] }], control_boxes: {} } },
      },
    }],
  }, [{ family: 'Inter', style: 'Regular' }]);
  assert.ok(problems.some(m => m.includes('Unknown explicit_mode sepia')));
  assert.ok(problems.some(m => m.includes('at most one of shadows or effects')));
  assert.equal(problems.some(m => m.includes('BACKGROUND_BLUR') || m.includes('INNER_SHADOW')), false);

  const createdEs = [];
  const createdGs = [];
  await ctx.applyDraftEffectStyle(screen, [{ type: 'BACKGROUND_BLUR', radius: 12 }], new Map(), 'screen', createdEs, true);
  await ctx.applyDraftScreenGrid(screen, {}, new Map(), createdGs);
  ctx.writeDraftJSON(page, 'draftEffectStyles', createdEs.map(s => s.id));
  ctx.writeDraftJSON(page, 'draftGridStyles', createdGs.map(s => s.id));
  page.setPluginData('draftModeFallback', 'starter-single-mode');
  ctx.readNativeSemantics = async () => ({ schema: 'r1', fileKey: 'fk', pageId: page.id, nodes: [{ id: screen.id, type: 'FRAME', parentId: page.id, children: [] }], variables: [], collections: [], styles: [] });
  const rb = await ctx.readDraft(page);
  assert.equal(rb.effectStyles.length, 1);
  assert.equal(rb.gridStyles.length, 1);
  assert.equal(rb.modeFallback, 'starter-single-mode');
});

test('native_refactor executes style promotions + componentProperties and rolls back styles completely on failure', async () => {
  const refactorSrc = combinedBridgeSource(['native_refactor.js']);
  function buildWorld({ failAutoLayout = false } = {}) {
    let seq = 0;
    const textStyles = [];
    const effectStyles = [];
    const gridStyles = [];
    const nodes = new Map();
    const mk = props => {
      const n = {
        children: [], boundVariables: {}, pluginData: {}, visible: true,
        getPluginData(k) { return this.pluginData[k] || ''; },
        setPluginData(k, v) { this.pluginData[k] = v; },
        appendChild(c) { c.parent = this; if (!this.children.includes(c)) this.children.push(c); },
        insertChild(i, c) { c.parent = this; this.children.splice(i, 0, c); },
        clone() { return mk({ ...JSON.parse(JSON.stringify({ id: `k:${++seq}`, type: this.type, name: this.name, characters: this.characters, x: this.x, y: this.y, width: this.width, height: this.height, visible: this.visible })), fontName: this.fontName }); },
        remove() { this.removed = true; },
        findOne(pred) { for (const c of this.children) { if (pred(c)) return c; const h = c.findOne?.(pred); if (h) return h; } return null; },
        ...props,
      };
      if (n.id) nodes.set(n.id, n);
      return n;
    };
    const page = mk({ id: '0:1', type: 'PAGE' });
    const t1 = mk({ id: '1:1', type: 'TEXT', name: 'H1', characters: 'A', fontName: { family: 'Inter', style: 'Bold' }, fontSize: 20, textStyleId: '', setTextStyleIdAsync: async id => { t1.textStyleId = id; } });
    const t2 = mk({ id: '1:2', type: 'TEXT', name: 'H2', characters: 'B', fontName: { family: 'Inter', style: 'Bold' }, fontSize: 20, textStyleId: '', setTextStyleIdAsync: async id => { t2.textStyleId = id; } });
    const r1 = mk({ id: '2:1', type: 'RECTANGLE', effects: [{ type: 'DROP_SHADOW', radius: 4, visible: true }], effectStyleId: '', setEffectStyleIdAsync: async id => { r1.effectStyleId = id; } });
    const fGrid = mk({ id: '3:1', type: 'FRAME', layoutMode: 'NONE', layoutGrids: [{ pattern: 'COLUMNS', count: 12, gutterSize: 24, offset: 64 }], gridStyleId: '', setGridStyleIdAsync: async id => { fGrid.gridStyleId = id; } });
    const cardTpl = mk({ id: '4:1', type: 'FRAME', name: 'Card', layoutMode: 'NONE', x: 0, y: 0, width: 120, height: 60 });
    cardTpl.appendChild(mk({ id: '4:2', type: 'TEXT', name: 'Title', characters: 'Default', fontName: { family: 'Inter', style: 'Regular' } }));
    cardTpl.appendChild(mk({ id: '4:3', type: 'RECTANGLE', name: 'Badge', visible: true }));
    const cardDup = mk({ id: '4:10', type: 'FRAME', name: 'Card', layoutMode: 'NONE', x: 140, y: 0, width: 120, height: 60 });
    cardDup.appendChild(mk({ id: '4:11', type: 'TEXT', name: 'Title', characters: 'Override', fontName: { family: 'Inter', style: 'Regular' } }));
    cardDup.appendChild(mk({ id: '4:12', type: 'RECTANGLE', name: 'Badge', visible: false }));
    const parentHolder = mk({ id: '4:0', type: 'FRAME' });
    parentHolder.appendChild(cardTpl);
    parentHolder.appendChild(cardDup);
    const alFrame = mk({ id: '5:1', type: 'FRAME', x: 0, y: 0, width: 200, height: 80 });
    let lm = 'NONE';
    Object.defineProperty(alFrame, 'layoutMode', {
      get: () => lm,
      set: v => { if (failAutoLayout && v !== 'NONE') throw Error('Simulated layout fail'); lm = v; },
    });
    alFrame.appendChild(mk({ id: '5:2', type: 'RECTANGLE', x: 10, y: 10, width: 40, height: 40 }));
    alFrame.appendChild(mk({ id: '5:3', type: 'RECTANGLE', x: 60, y: 10, width: 40, height: 40 }));
    for (const n of [t1, t2, r1, fGrid, parentHolder, alFrame]) page.appendChild(n);

    const figma = {
      currentPage: page,
      fileKey: 'fk',
      getNodeByIdAsync: async id => nodes.get(id) || null,
      loadFontAsync: async () => {},
      createFrame: () => mk({ id: `f:${++seq}`, type: 'FRAME', layoutMode: 'NONE' }),
      createComponent: () => {
        const comp = mk({
          id: `c:${++seq}`, type: 'COMPONENT', resize() {},
          createInstance() {
            const inst = mk({ id: `i:${++seq}`, type: 'INSTANCE', componentProperties: {}, setProperties(u) { for (const [k, val] of Object.entries(u)) this.componentProperties[k] = { type: typeof val === 'boolean' ? 'BOOLEAN' : 'TEXT', value: val }; } });
            for (const ch of comp.children) inst.appendChild(ch.clone());
            return inst;
          },
        });
        return comp;
      },
      combineAsVariants(comps, parent) {
        const set = mk({
          id: `cs:${++seq}`, type: 'COMPONENT_SET', componentPropertyDefinitions: {},
          addComponentProperty(name, type, def) { const key = `${name}#${++seq}:0`; this.componentPropertyDefinitions[key] = { type, defaultValue: def }; return key; },
        });
        parent.appendChild(set);
        for (const c of comps) set.appendChild(c);
        return set;
      },
      createTextStyle: () => { const s = { id: `ts:${++seq}`, type: 'TEXT', remove() { const i = textStyles.indexOf(s); if (i >= 0) textStyles.splice(i, 1); } }; textStyles.push(s); return s; },
      createEffectStyle: () => { const s = { id: `es:${++seq}`, type: 'EFFECT', remove() { const i = effectStyles.indexOf(s); if (i >= 0) effectStyles.splice(i, 1); } }; effectStyles.push(s); return s; },
      createGridStyle: () => { const s = { id: `gs:${++seq}`, type: 'GRID', remove() { const i = gridStyles.indexOf(s); if (i >= 0) gridStyles.splice(i, 1); } }; gridStyles.push(s); return s; },
      getLocalTextStylesAsync: async () => textStyles,
      getLocalEffectStylesAsync: async () => effectStyles,
      getLocalGridStylesAsync: async () => gridStyles,
    };
    const ctx = { Map, Set, Array, Object, Math, JSON, Error, NATIVE_EDIT_SHA256: 'b'.repeat(64), nativeEditScope() {}, readNativeExpertReadback: async () => ({}), nativeEditDiscovery: async () => ({ schema: 'd1', fileKey: 'fk', page_id: '0:1', nodes: [], variables: [] }) };
    vm.runInNewContext(refactorSrc, ctx);
    return { ctx, figma, t1, t2, r1, fGrid, cardTpl, parentHolder, textStyles, effectStyles, gridStyles };
  }

  const plan = {
    schema: 'figma-flow-native-edit-plan-v1',
    file_key: 'fk',
    page_id: '0:1',
    refactor: {
      schema: 'figma-flow-native-refactor-v1',
      readback_sha256: 'a'.repeat(64),
      variable_promotions: [],
      text_style_promotions: [{ style_name: 'Refactored/Type/Inter_20_1', fontName: { family: 'Inter', style: 'Bold' }, fontSize: 20, node_ids: ['1:1', '1:2'] }],
      effect_style_promotions: [{ style_name: 'Refactored/Effect/DROP_SHADOW_1', effects: [{ type: 'DROP_SHADOW', radius: 4, visible: true }], node_ids: ['2:1'] }],
      grid_style_promotions: [{ style_name: 'Refactored/Grid/COLUMNS_1', layoutGrids: [{ pattern: 'COLUMNS', count: 12, gutterSize: 24, offset: 64 }], node_ids: ['3:1'] }],
      component_extractions: [{
        component_name: 'Refactored/Card_1',
        template_node_id: '4:1',
        width: 120,
        height: 60,
        component_properties: [
          { name: 'Title', type: 'TEXT', child_index: 0, default_value: 'Default' },
          { name: 'show_Badge', type: 'BOOLEAN', child_index: 1, default_value: true },
        ],
        instance_targets: [{ node_id: '4:10', property_values: { Title: 'Override', show_Badge: false } }],
      }],
      auto_layout_conversions: [{ frame_id: '5:1', direction: 'HORIZONTAL', padding: [10, 10, 10, 10], gap: 10, ordered_children: ['5:2', '5:3'] }],
    },
  };

  const okWorld = buildWorld({ failAutoLayout: false });
  const res = await okWorld.ctx.nativeRefactorRun(okWorld.figma, plan, 'apply');
  assert.equal(okWorld.t1.textStyleId, okWorld.t2.textStyleId);
  assert.ok(okWorld.r1.effectStyleId);
  assert.ok(okWorld.fGrid.gridStyleId);
  assert.equal(res.refactor.text_styles.length, 1);
  assert.equal(res.refactor.effect_styles.length, 1);
  assert.equal(res.refactor.grid_styles.length, 1);
  const inst = okWorld.parentHolder.children.find(n => n.type === 'INSTANCE');
  assert.ok(inst);
  const propKeys = Object.keys(inst.componentProperties);
  assert.ok(propKeys.some(k => k.startsWith('Title#') && inst.componentProperties[k].value === 'Override'));
  assert.ok(propKeys.some(k => k.startsWith('show_Badge#') && inst.componentProperties[k].value === false));

  // Verify rollback strips newly created styles and restores node style IDs
  const failWorld = buildWorld({ failAutoLayout: true });
  await assert.rejects(() => failWorld.ctx.nativeRefactorRun(failWorld.figma, plan, 'apply'), /Simulated layout fail/);
  assert.equal(failWorld.t1.textStyleId, '');
  assert.equal(failWorld.r1.effectStyleId, '');
  assert.equal(failWorld.fGrid.gridStyleId, '');
  assert.equal(failWorld.textStyles.length, 0);
  assert.equal(failWorld.effectStyles.length, 0);
  assert.equal(failWorld.gridStyles.length, 0);
});
