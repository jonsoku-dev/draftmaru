#!/usr/bin/env node
const assert = require('node:assert/strict');
const test = require('node:test');
const vm = require('node:vm');

const { combinedBridgeSource } = require('./helpers/load_bridge.cjs');
const { createFakeFigma, differences } = require('./helpers/fake_design_figma.cjs');
const refactorSrc = combinedBridgeSource(['native_refactor.js']);

function buildHarness({ failOnAutoLayout = false } = {}) {
  let seq = 0;
  const collections = [];
  const variables = [];
  const nodesById = new Map();

  const makeNode = props => {
    const node = {
      children: [],
      boundVariables: {},
      pluginData: {},
      visible: true,
      getPluginData(k) { return this.pluginData[k] || ''; },
      setPluginData(k, v) { this.pluginData[k] = v; },
      getPluginDataKeys() { return Object.keys(this.pluginData); },
      resizeWithoutConstraints(width, height) { Object.assign(this, { width, height }); },
      setBoundVariable(field, v) {
        if (!v) delete this.boundVariables[field];
        else this.boundVariables[field] = { type: 'VARIABLE_ALIAS', id: v.id };
      },
      appendChild(child) {
        if (child.parent && child.parent !== this && Array.isArray(child.parent.children)) {
          child.parent.children = child.parent.children.filter(c => c !== child);
        }
        if (!this.children.includes(child)) this.children.push(child);
        else {
          this.children = this.children.filter(c => c !== child);
          this.children.push(child);
        }
        child.parent = this;
      },
      insertChild(idx, child) {
        if (child.parent && Array.isArray(child.parent.children)) {
          child.parent.children = child.parent.children.filter(c => c !== child);
        }
        this.children.splice(idx, 0, child);
        child.parent = this;
      },
      clone() {
        const { children, parent, ...own } = this;
        const cloned = makeNode({ ...own, id: `clone:${++seq}`, children: [], pluginData: { ...this.pluginData } });
        for (const child of children) cloned.appendChild(child.clone());
        return cloned;
      },
      remove() {
        this.removed = true;
        if (this.parent && Array.isArray(this.parent.children)) {
          this.parent.children = this.parent.children.filter(c => c !== this);
        }
      },
      findOne(pred) {
        for (const c of this.children) {
          if (pred(c)) return c;
          const hit = c.findOne?.(pred);
          if (hit) return hit;
        }
        return null;
      },
      ...props,
    };
    if (node.id) nodesById.set(node.id, node);
    return node;
  };

  const page = makeNode({ id: '0:1', type: 'PAGE', name: 'Messy' });
  const toolbar = makeNode({
    id: '1:0', type: 'FRAME', name: 'Toolbar', x: 24, y: 24, width: 320, height: 64,
    paddingTop: 0, paddingRight: 0, paddingBottom: 0, paddingLeft: 0, itemSpacing: 0,
    fills: [{ type: 'SOLID', visible: true, opacity: 1, color: { r: 1, g: 1, b: 1 } }],
    cornerRadius: 12,
  });
  let rawLayoutMode = 'NONE';
  Object.defineProperty(toolbar, 'layoutMode', {
    get() { return rawLayoutMode; },
    set(val) {
      if (failOnAutoLayout && val !== 'NONE') throw new Error('Simulated Auto Layout failure');
      rawLayoutMode = val;
    },
  });
  const btnA = makeNode({ id: '1:1', type: 'RECTANGLE', name: 'BtnA', x: 40, y: 36, width: 100, height: 40 });
  const btnB = makeNode({ id: '1:2', type: 'RECTANGLE', name: 'BtnB', x: 156, y: 36, width: 100, height: 40 });
  toolbar.appendChild(btnA);
  toolbar.appendChild(btnB);
  page.appendChild(toolbar);

  const section = makeNode({ id: '3:0', type: 'FRAME', name: 'Section', layoutMode: 'NONE', x: 24, y: 120, width: 600, height: 200 });
  const card1 = makeNode({ id: '3:10', type: 'FRAME', name: 'Card', layoutMode: 'NONE', x: 40, y: 140, width: 180, height: 100, fills: [{ type: 'SOLID', visible: true, opacity: 1, color: { r: 1, g: 1, b: 1 } }] });
  card1.appendChild(makeNode({ id: '3:20', type: 'TEXT', name: 'Title', x: 56, y: 156, width: 120, height: 24, characters: 'Card 1' }));
  const card2 = makeNode({ id: '3:11', type: 'FRAME', name: 'Card', layoutMode: 'NONE', x: 240, y: 140, width: 180, height: 100, fills: [{ type: 'SOLID', visible: true, opacity: 1, color: { r: 1, g: 1, b: 1 } }] });
  card2.appendChild(makeNode({ id: '3:21', type: 'TEXT', name: 'Title', x: 256, y: 156, width: 120, height: 24, characters: 'Card 2' }));
  section.appendChild(card1);
  section.appendChild(card2);
  page.appendChild(section);

  const figma = {
    fileKey: 'file123',
    currentPage: page,
    getNodeByIdAsync: async id => nodesById.get(id) || null,
    createFrame: () => makeNode({ id: `f:${++seq}`, type: 'FRAME', layoutMode: 'NONE' }),
    createComponentFromNode: comp => Object.assign(comp, { type: 'COMPONENT', createInstance() {
      return Object.assign(comp.clone(), { type: 'INSTANCE', x: 0, y: 0 });
    } }),
    combineAsVariants(comps, parent) {
      const set = makeNode({ id: `cs:${++seq}`, type: 'COMPONENT_SET' });
      parent.appendChild(set);
      for (const c of comps) set.appendChild(c);
      return set;
    },
    variables: {
      getLocalVariableCollectionsAsync: async () => collections,
      getLocalVariablesAsync: async () => variables,
      createVariableCollection(name) {
        const col = {
          id: `vc:${++seq}`, name, defaultModeId: 'm:1', pluginData: {},
          setPluginData(k, v) { this.pluginData[k] = v; },
          remove() { const idx = collections.indexOf(col); if (idx >= 0) collections.splice(idx, 1); },
        };
        collections.push(col);
        return col;
      },
      createVariable(name, col, type) {
        const v = {
          id: `v:${++seq}`, name, variableCollectionId: col.id, resolvedType: type, valuesByMode: {},
          scopes: [], codeSyntax: {},
          setVariableCodeSyntax(p, expr) { this.codeSyntax[p] = expr; },
          setValueForMode(mId, val) { this.valuesByMode[mId] = val; },
          remove() { const idx = variables.indexOf(v); if (idx >= 0) variables.splice(idx, 1); },
        };
        variables.push(v);
        return v;
      },
      setBoundVariableForPaint: (paint, field, variable) => ({ ...paint, boundVariables: { [field]: { type: 'VARIABLE_ALIAS', id: variable.id } } }),
    },
  };

  const ctx = {
    Map, Set, Array, Object, Math, JSON, Error, setTimeout, clearTimeout,
    NATIVE_EDIT_SHA256: 'b'.repeat(64),
    nativeEditScope() {},
    readNativeExpertReadback: async () => ({}), nativeEditDiscovery: async () => ({ schema: 'draftmaru-graph-native-discovery-v1', fileKey: 'file123', page_id: '0:1', nodes: [], variables: [] }),
  };
  vm.runInNewContext(refactorSrc, ctx);
  return { figma, ctx, page, toolbar, card1, card2, collections, variables, makeNode };
}

function makePlan() {
  return {
    schema: 'draftmaru-native-edit-plan-v1',
    file_key: 'file123',
    page_id: '0:1',
    refactor: {
      schema: 'draftmaru-native-refactor-v1',
      readback_sha256: 'c'.repeat(64),
      collection_name: 'Refactored Tokens',
      variable_promotions: [{
        token_name: 'color/surface-1',
        type: 'COLOR',
        value: { r: 1, g: 1, b: 1, a: 1 },
        scopes: ['FRAME_FILL'],
        code_syntax: 'var(--color-surface-1)',
        bindings: [{ node_id: '1:0', field: 'fills', paint_index: 0, before: { r: 1, g: 1, b: 1, a: 1 } }],
      }],
      component_extractions: [{
        component_name: 'Refactored/Card_1',
        template_node_id: '3:10',
        width: 180,
        height: 100,
        instance_targets: [{ node_id: '3:11', x: 240, y: 140, width: 180, height: 100, text_overrides: ['Card 2'] }],
      }],
      auto_layout_conversions: [{
        frame_id: '1:0',
        before_layout_mode: 'NONE',
        direction: 'HORIZONTAL',
        padding: [12, 16, 12, 16],
        gap: 16,
        ordered_children: ['1:1', '1:2'],
      }],
    },
  };
}

test('native_refactor supports dry-run read, staged apply, and complete undo rollback on failure', async () => {
  const plan = makePlan();

  // 1) Dry-run read mutates nothing
  const h1 = buildHarness();
  const readRes = await h1.ctx.nativeRefactorRun(h1.figma, plan, 'read');
  assert.equal(readRes.native_edit.applied, false);
  assert.equal(readRes.refactor.dry_run, true);
  assert.equal(h1.toolbar.layoutMode, 'NONE');
  assert.equal(h1.collections.length, 0);

  // 2) Full apply creates scoped variables, ComponentSet + instance with override, and Horizontal Auto Layout
  const applyRes = await h1.ctx.nativeRefactorRun(h1.figma, plan, 'apply');
  assert.equal(applyRes.native_edit.applied, true);
  assert.equal(h1.toolbar.layoutMode, 'HORIZONTAL');
  assert.equal(h1.toolbar.itemSpacing, 16);
  assert.equal(h1.toolbar.fills[0].boundVariables.color.id, h1.variables[0].id);
  assert.equal(h1.variables[0].codeSyntax.WEB, 'var(--color-surface-1)');
  assert.equal(applyRes.refactor.instances.length, 1);
  assert.equal(h1.card2.visible, false);

  // 3) Mid-apply failure rolls back all collections, variables, instances, and card visibility
  const h2 = buildHarness({ failOnAutoLayout: true });
  await assert.rejects(() => h2.ctx.nativeRefactorRun(h2.figma, plan, 'apply'), /Simulated Auto Layout failure/);
  assert.equal(h2.collections.length, 0);
  assert.equal(h2.variables.length, 0);
  assert.equal(h2.card2.visible, true);
  assert.equal(h2.toolbar.fills[0].boundVariables, undefined);
});

test('native_refactor loads mixed/object fonts, applies sparse {index, characters} overrides, and skips empty Refactored Tokens collection', async () => {
  const h = buildHarness();
  const loadedFonts = [];
  const mixedSym = Symbol('mixed');
  h.figma.mixed = mixedSym;
  h.figma.loadFontAsync = async font => { loadedFonts.push(font); };

  h.card1.children = [];
  const tKeep = h.makeNode({
    id: '3:20', type: 'TEXT', name: 'Keep', x: 56, y: 156, width: 120, height: 24,
    characters: 'Keep Me', fontName: { family: 'Inter', style: 'Regular' },
  });
  const tBadge = h.makeNode({
    id: '3:21', type: 'TEXT', name: 'Badge', x: 56, y: 184, width: 120, height: 24,
    characters: 'Badge A', fontName: mixedSym,
    getRangeFontName: () => ({ family: 'Inter', style: 'Bold' }),
  });
  h.card1.appendChild(tKeep);
  h.card1.appendChild(tBadge);
  h.card2.children = [];
  h.card1.children.forEach(text => h.card2.appendChild(text.clone()));
  h.card2.children[1].characters = 'Badge B';

  const plan = {
    schema: 'draftmaru-native-edit-plan-v1',
    file_key: 'file123',
    page_id: '0:1',
    refactor: {
      schema: 'draftmaru-native-refactor-v1',
      readback_sha256: 'd'.repeat(64),
      collection_name: 'Refactored Tokens',
      variable_promotions: [],
      component_extractions: [{
        component_name: 'Refactored/Card_1',
        template_node_id: '3:10',
        width: 180,
        height: 100,
        instance_targets: [{
          node_id: '3:11',
          x: 240,
          y: 140,
          width: 180,
          height: 100,
          text_overrides: [{ index: 1, characters: 'Badge B' }],
        }],
      }],
      auto_layout_conversions: [],
    },
  };

  const applyRes = await h.ctx.nativeRefactorRun(h.figma, plan, 'apply');
  assert.equal(applyRes.native_edit.applied, true);
  assert.equal(h.collections.length, 0);
  assert.equal(loadedFonts.length, 1);
  assert.deepEqual({ ...loadedFonts[0] }, { family: 'Inter', style: 'Bold' });
  assert.equal(applyRes.refactor.instances.length, 1);
  const inst = h.page.findOne(n => n.type === 'INSTANCE');
  assert.ok(inst);
  assert.equal(inst.getPluginData('refactorTargetKey'), '3:11');
  const instTexts = inst.children.filter(c => c.type === 'TEXT');
  assert.equal(instTexts[0].characters, 'Keep Me');
  assert.equal(instTexts[1].characters, 'Badge B');
});

test('native_refactor copies frame properties to mainComp, loads multi-font getRangeAllFontNames, supports wrap/sizing, and resolves VariableAlias on rollback', async () => {
  const h = buildHarness();
  const prevVar = { id: 'v:prev', name: 'color/prev' };
  const boundHistory = [];
  Object.assign(h.toolbar, { layoutWrap: 'NO_WRAP', counterAxisSpacing: 0, minWidth: null, layoutSizingHorizontal: 'HUG' });
  h.toolbar.fills = [{ type: 'SOLID', color: { r: 1, g: 1, b: 1 }, boundVariables: { color: { type: 'VARIABLE_ALIAS', id: 'v:prev' } } }];
  h.card1.strokes = [{ type: 'SOLID', color: { r: 0.2, g: 0.2, b: 0.2 } }];
  h.card1.strokeWeight = 2;
  h.card1.cornerRadius = 12;
  h.card1.effects = [{ type: 'DROP_SHADOW', radius: 6 }];
  h.card1.clipsContent = true;

  const loadedFonts = [];
  const mixedSym = Symbol('mixed');
  h.figma.mixed = mixedSym;
  h.figma.loadFontAsync = async font => { loadedFonts.push(font); };
  h.card1.children = [];
  h.card1.appendChild(h.makeNode({
    id: '3:30', type: 'TEXT', name: 'Multi', x: 56, y: 156, width: 120, height: 24,
    characters: 'Hello World', fontName: mixedSym,
    getRangeAllFontNames: () => [{ family: 'Inter', style: 'Regular' }, { family: 'Inter', style: 'Bold' }, { family: 'Inter', style: 'Regular' }],
  }));

  h.figma.variables.getVariableByIdAsync = async id => (id === 'v:prev' ? prevVar : null);
  h.figma.variables.setBoundVariableForPaint = (paint, field, variable) => {
    boundHistory.push(variable);
    return { ...paint, boundVariables: variable ? { [field]: { type: 'VARIABLE_ALIAS', id: variable.id } } : {} };
  };

  const { fills, strokes, strokeWeight, cornerRadius, effects, clipsContent } = h.card1;
  Object.assign(h.card2, { fills, strokes, strokeWeight, cornerRadius, effects, clipsContent, children: [] });
  h.card2.appendChild(Object.assign(h.card1.children[0].clone(), { characters: 'Updated Multi' }));

  // Apply wrapped horizontal auto-layout + senior sizing props + inferred scopes/codeSyntax
  const planOk = makePlan();
  delete planOk.refactor.variable_promotions[0].scopes;
  delete planOk.refactor.variable_promotions[0].code_syntax;
  planOk.refactor.component_extractions[0].instance_targets[0].text_overrides = [{ index: 0, characters: 'Updated Multi' }];
  planOk.refactor.auto_layout_conversions[0].wrap = true;
  planOk.refactor.auto_layout_conversions[0].counter_axis_spacing = 12;
  planOk.refactor.auto_layout_conversions[0].min_width = 200;
  planOk.refactor.auto_layout_conversions[0].sizing_horizontal = 'FIXED';

  const ctx = { Map, Set, Array, Object, Math, JSON, Error, NATIVE_EDIT_SHA256: 'e'.repeat(64), nativeEditScope() {}, readNativeExpertReadback: async () => ({}), nativeEditDiscovery: async () => ({ nodes: [], variables: [] }) };
  vm.runInNewContext(refactorSrc, ctx);
  const res = await ctx.nativeRefactorRun(h.figma, planOk, 'apply');
  assert.equal(res.native_edit.applied, true);
  assert.equal(loadedFonts.length, 2);
  assert.equal(h.toolbar.layoutWrap, 'WRAP');
  assert.equal(h.toolbar.counterAxisSpacing, 12);
  assert.equal(h.toolbar.minWidth, 200);
  const mainComp = h.page.findOne(n => n.type === 'COMPONENT');
  assert.equal(mainComp.cornerRadius, 12);
  assert.equal(mainComp.strokeWeight, 2);
  assert.equal(mainComp.clipsContent, true);
  assert.equal(h.variables[0].codeSyntax.WEB, 'var(--color-surface-1)');

  // Failure on Stage 3 rolls back Stage 1 fills array and scalar cornerRadius alias via getVariableByIdAsync('v:prev')
  const hFail = buildHarness({ failOnAutoLayout: true });
  hFail.toolbar.fills = [{ type: 'SOLID', color: { r: 1, g: 1, b: 1 }, boundVariables: { color: { type: 'VARIABLE_ALIAS', id: 'v:prev' } } }];
  hFail.toolbar.boundVariables = { cornerRadius: { type: 'VARIABLE_ALIAS', id: 'v:prev' } };
  const resolvedIds = [];
  hFail.figma.variables.getVariableByIdAsync = async id => {
    resolvedIds.push(id);
    return id === 'v:prev' ? prevVar : null;
  };
  hFail.figma.variables.setBoundVariableForPaint = (paint, field, variable) => ({
    ...paint, boundVariables: variable ? { [field]: { type: 'VARIABLE_ALIAS', id: variable.id } } : {},
  });
  const failPlan = makePlan();
  failPlan.refactor.variable_promotions.push({
    token_name: 'space/radius-12',
    type: 'FLOAT',
    value: 12,
    bindings: [{ node_id: '1:0', field: 'cornerRadius', before: 12 }],
  });
  const ctxFail = { Map, Set, Array, Object, Math, JSON, Error, NATIVE_EDIT_SHA256: 'f'.repeat(64), nativeEditScope() {}, readNativeExpertReadback: async () => ({}), nativeEditDiscovery: async () => ({ nodes: [], variables: [] }) };
  vm.runInNewContext(refactorSrc, ctxFail);
  await assert.rejects(() => ctxFail.nativeRefactorRun(hFail.figma, failPlan, 'apply'), /Simulated Auto Layout failure/);
  assert.equal(hFail.toolbar.fills[0].boundVariables.color.id, 'v:prev');
  assert.equal(hFail.toolbar.boundVariables.cornerRadius.id, 'v:prev');
  assert.ok(resolvedIds.includes('v:prev'));
});

test('native_refactor refuses a variable of an earlier refactor with another value before it writes', async () => {
  const plan = makePlan();
  const h = buildHarness();
  await h.ctx.nativeRefactorRun(h.figma, plan, 'apply');
  const again = buildHarness();
  again.collections.push(...h.collections);
  again.variables.push(...h.variables);
  await again.ctx.nativeRefactorRun(again.figma, plan, 'apply');
  assert.equal(again.toolbar.fills[0].boundVariables.color.id, h.variables[0].id);

  const other = buildHarness();
  other.collections.push(...h.collections);
  other.variables.push(...h.variables);
  const color = { r: 0.9, g: 0.2, b: 0.1 };
  other.toolbar.fills = [{ type: 'SOLID', color }];
  Object.assign(plan.refactor.variable_promotions[0], { value: { ...color, a: 1 } });
  plan.refactor.variable_promotions[0].bindings[0].before = { ...color, a: 1 };
  for (const operation of ['read', 'apply']) {
    await assert.rejects(() => other.ctx.nativeRefactorRun(other.figma, plan, operation), /color\/surface-1 in Refactored Tokens already has another value.*--collection-name/);
  }
  assert.equal(other.toolbar.fills[0].boundVariables, undefined);
  assert.equal(other.variables.length, 1);
});

test('native_refactor keeps the order of cards that become instances in a frame that gets Auto Layout', async () => {
  const h = buildHarness();
  const section = h.card1.parent;
  section.appendChild(h.makeNode({ id: '3:12', type: 'RECTANGLE', name: 'Last', x: 440, y: 140, width: 180, height: 100 }));
  const plan = makePlan();
  plan.refactor.auto_layout_conversions = [{ frame_id: '3:0', before_layout_mode: 'NONE', direction: 'HORIZONTAL', ordered_children: ['3:10', '3:11', '3:12'] }];
  await h.ctx.nativeRefactorRun(h.figma, plan, 'apply');
  assert.deepEqual(section.children.filter(node => node.visible).map(node => node.getPluginData('refactorTargetKey') || node.id), ['3:10', '3:11', '3:12']);
});

/** A page in the strict fake. Layers are [name, x, y, width, height, characters or child layers]. */
async function strictPage(layers) {
  const fake = createFakeFigma(), { figma, page } = fake, nodes = {};
  await figma.loadFontAsync({ family: 'Inter', style: 'Regular' });
  const add = (parent, [name, x, y, width, height, content]) => {
    const node = typeof content === 'string' ? figma.createText() : content ? figma.createFrame() : figma.createRectangle();
    parent.appendChild(node);
    if (typeof content === 'string') node.characters = content; else node.resize(width, height);
    Object.assign(node, { name, x, y });
    nodes[name] = node;
    if (Array.isArray(content)) content.forEach(child => add(node, child));
  };
  layers.forEach(layer => add(page, layer));
  const look = (node = page) => (node.children || []).filter(child => child.visible).map(child => [child.name, child.x, child.y, child.width, child.height, ...(child.type === 'TEXT' ? [child.characters] : look(child))]);
  const run = ({ variables = [], extractions = [], layouts = [], ...styles }) => {
    const plan = makePlan();
    Object.assign(plan.refactor, styles);
    plan.page_id = page.id;
    plan.refactor.variable_promotions = variables.map(({ frame, field, before }) => ({ token_name: 'space/token', type: 'FLOAT', value: before, bindings: [{ node_id: nodes[frame].id, field, before }] }));
    plan.refactor.component_extractions = extractions.map(({ template, targets, ...rest }) => ({
      component_name: `Refactored/${template}`, template_node_id: nodes[template].id, width: nodes[template].width, height: nodes[template].height,
      instance_targets: targets.map(({ name, ...values }) => ({ node_id: nodes[name].id, text_overrides: [], ...values })), ...rest,
    }));
    plan.refactor.auto_layout_conversions = layouts.map(({ frame, children, ...rest }) => ({ frame_id: nodes[frame].id, before_layout_mode: 'NONE', ordered_children: children.map(name => nodes[name].id), ...rest }));
    return buildHarness().ctx.nativeRefactorRun(figma, plan, 'apply');
  };
  return { fake, figma, page, nodes, look, run };
}

test('native_refactor loads the font of every text that it moves before it changes the page', async () => {
  const nav = () => strictPage([['Nav', 0, 0, 300, 60, [['Home', 16, 16, 0, 0, 'Home'], ['About', 120, 16, 0, 0, 'About']]]]);
  const plan = { layouts: [{ frame: 'Nav', direction: 'HORIZONTAL', padding: [16, 0, 0, 16], gap: 75, children: ['Home', 'About'] }] };
  const h = await nav();
  h.fake.unloadFonts();
  await h.run(plan);
  assert.equal(h.nodes.Nav.layoutMode, 'HORIZONTAL');

  h.fake.unloadFonts();
  await h.run({ variables: [{ frame: 'Nav', field: 'itemSpacing', before: 75 }] });
  assert.ok(h.nodes.Nav.boundVariables.itemSpacing);

  const missing = await nav();
  missing.fake.unloadFonts();
  const before = missing.look();
  const writes = missing.fake.calls.writes;
  missing.figma.loadFontAsync = async font => { throw Error(`The font "${font.family} ${font.style}" could not be loaded`); };
  await assert.rejects(() => missing.run(plan), /Nothing was changed\. Cannot move the text "Home" \(.+\): The font "Inter Regular" could not be loaded/);
  assert.deepEqual([missing.look(), missing.fake.calls.writes], [before, writes]);
});

test('native_refactor keeps the title of each card when the tags in it became instances first', async () => {
  const card = at => [`Card ${at}`, at * 220, 20, 200, 120, [[`New ${at}`, 12, 12, 52, 24, [[`N${at}`, 6, 4, 0, 0, 'New']]], [`Sale ${at}`, 72, 12, 52, 24, [[`S${at}`, 6, 4, 0, 0, 'New']]], [`Title ${at}`, 12, 60, 0, 0, `Title ${at}`]]];
  const h = await strictPage([['List', 0, 0, 900, 400, [0, 1, 2].map(card)]]);
  const { refactor } = await h.run({ extractions: [
    { template: 'New 0', targets: ['Sale 0', 'New 1', 'Sale 1', 'New 2', 'Sale 2'].map(name => ({ name })) },
    { template: 'Card 0', component_properties: [{ name: 'Title', type: 'TEXT', child_index: 2, default_value: 'Title 0' }],
      targets: [1, 2].map(at => ({ name: `Card ${at}`, property_values: { Title: `Title ${at}` }, text_overrides: [{ index: 0, characters: `Title ${at}` }] })) },
  ] });
  const titles = h.nodes.List.children.filter(node => node.type === 'INSTANCE').map(node => node.children.map(child => child.type === 'TEXT' ? child.characters : child.visible));
  assert.deepEqual(titles.sort(), [[true, true, 'Title 1'], [true, true, 'Title 2']]);
  assert.equal(refactor.instances.length, 7);
});

test('native_refactor gives each new component its own place in a section beside the design, also in a later run', async () => {
  const cards = (name, y, width) => [0, 1, 2].map(at => [`${name} ${at}`, 20, y + at * 120, width, 100, [[`${name} box ${at}`, 12, 12, 24, 24]]]);
  const layers = [['Screen', -300, 0, 1500, 1200, [...cards('Wide', 20, 700), ...cards('Tile', 400, 160), ...cards('Row', 800, 900)]]];
  const extract = name => ({ template: `${name} 0`, targets: [1, 2].map(at => ({ name: `${name} ${at}` })) });
  const h = await strictPage(layers);
  const section = () => h.page.children.find(node => node.name === 'Refactored Components');
  const check = names => {
    const boxes = section().children.map(node => node.absoluteBoundingBox), { x, y, width, height } = section().absoluteBoundingBox;
    assert.deepEqual(section().children.map(node => node.name), names.map(name => `Refactored/${name} 0`));
    assert.ok(boxes.every(box => box.x >= x && box.y >= y && box.x + box.width <= x + width && box.y + box.height <= y + height));
    assert.ok(boxes.every((box, at) => !at || box.y >= boxes[at - 1].y + boxes[at - 1].height));
    assert.ok(x + width < -300);
  };
  await h.run({ extractions: [extract('Tile'), extract('Wide')] });
  check(['Tile', 'Wide']);
  await h.run({ extractions: [extract('Row')] });
  check(['Tile', 'Wide', 'Row']);
  // A section that the user moved to the right of the design stays there, also when another screen lies further to the right.
  for (const more of [[], [['Next', 4000, 0, 1500, 1200, []]]]) {
    const moved = await strictPage([...layers, ...more]);
    const place = () => moved.page.children.find(node => node.name === 'Refactored Components');
    await moved.run({ extractions: [extract('Tile')] });
    place().x = 1300;
    await moved.run({ extractions: [extract('Row')] });
    assert.deepEqual([place().x, place().width, place().children.map(node => node.absoluteBoundingBox.x)], [1300, 980, [1340, 1340]]);
  }
  // The user can also put the design and the components into one section.
  const wrapped = await strictPage(layers);
  await wrapped.run({ extractions: [extract('Tile')] });
  const all = wrapped.page.children.slice(), around = wrapped.figma.createSection(), left = Math.min(...all.map(node => node.x)) - 100;
  around.name = 'Checkout';
  around.x = left; around.y = -100; around.resizeWithoutConstraints(3000, 1500);
  for (const node of all) { const { x, y } = node; around.appendChild(node); node.x = x - left; node.y = y + 100; }
  await wrapped.run({ extractions: [extract('Row')] });
  const inside = around.children.find(node => node.name === 'Refactored Components').absoluteBoundingBox;
  assert.ok(inside.x + inside.width < -300);
  assert.deepEqual(await brokenApplies(layers, { extractions: [extract('Tile'), extract('Wide')] }), []);
  // The section can be there already, and then keeps its size when a step fails.
  assert.deepEqual(await brokenApplies([...layers, ['Refactored Components', -500, 0, 100, 100, [['Old', 0, 0, 50, 50]]]], { extractions: [extract('Wide')] }), []);
});

test('native_refactor keeps the size of a frame that gets Auto Layout, so that its rows wrap', async () => {
  const tags = ['Tags', 0, 0, 300, 120, [['t0', 16, 16, 100, 32], ['t1', 128, 16, 120, 32], ['t2', 16, 64, 90, 32], ['t3', 118, 64, 60, 32]]];
  const h = await strictPage([tags, ['Outer', 0, 200, 500, 200, [['Inner', 0, 0, 500, 200, [['a', 0, 0, 40, 40], ['b', 0, 60, 40, 40]]]]]]);
  Object.assign(h.nodes.Outer, { layoutMode: 'VERTICAL' });
  h.nodes.Outer.resize(500, 200);
  h.nodes.Inner.layoutSizingHorizontal = 'FILL';
  const before = h.look();
  await h.run({ layouts: [
    { frame: 'Tags', direction: 'HORIZONTAL', wrap: true, padding: [16, 40, 24, 16], gap: 12, counter_axis_spacing: 16, children: ['t0', 't1', 't2', 't3'] },
    { frame: 'Inner', direction: 'VERTICAL', padding: [0, 0, 0, 0], gap: 20, children: ['a', 'b'] },
  ] });
  assert.deepEqual(h.look(), before);
  assert.deepEqual([h.nodes.Inner.layoutSizingHorizontal, h.nodes.Inner.layoutSizingVertical], ['FILL', 'FIXED']);
});

/** Fails each write in turn, and returns how the page then differs from the page before. */
test('native_refactor leaves a card alone when an instance would look different, and leaves no unused component', async () => {
  const cards = [0, 1, 2, 3].map(at => [`Card ${at}`, at * 220, 0, 200, 120, [[`Box ${at}`, 12, 12, 24, 24], [`Title ${at}`, 12, 60, 0, 0, 'Title']]]);
  const plain = value => JSON.parse(JSON.stringify(value)), layers = [['List', 0, 0, 900, 200, cards]], plan = names => ({ extractions: [{ template: 'Card 0', targets: names.map(name => ({ name })) }] });
  // Someone changes a card after the plan, in a way that an earlier plan did not compare.
  const changes = {
    'place of "Box 2"': box => { box.x += 9; }, 'cornerRadius of "Box 2"': box => { box.topLeftRadius = 5; }, 'blendMode of "Box 2"': box => { box.blendMode = 'MULTIPLY'; }, 'strokeWeight of "Box 2"': box => { box.strokeBottomWeight = 4; },
    'boundVariables of "Box 2"': (box, { variables }) => box.setBoundVariable('topLeftRadius', variables.createVariable('corner', variables.createVariableCollection('Own'), 'FLOAT')),
    'reactions of "Box 2"': box => box.setReactionsAsync([{ trigger: { type: 'ON_CLICK' }, actions: [{ type: 'BACK' }] }]),
  };
  for (const [what, change] of Object.entries(changes)) {
    const h = await strictPage(layers);
    await change(h.nodes['Box 2'], h.figma);
    const before = h.nodes['Card 2'].children.map(node => [node.id, node.x, node.width]);
    const { refactor } = plain(await h.run(plan(['Card 1', 'Card 2', 'Card 3'])));
    assert.deepEqual(refactor.instances.map(row => row.source_target), [h.nodes['Card 1'].id, h.nodes['Card 3'].id]);
    assert.equal(refactor.kept_cards.length, 1);
    assert.equal(refactor.kept_cards[0].node_id, h.nodes['Card 2'].id);
    assert.match(refactor.kept_cards[0].reason, new RegExp(`An instance would change the ${what}`));
    assert.deepEqual([h.nodes['Card 2'].visible, h.nodes['Card 2'].children.map(node => [node.id, node.x, node.width])], [true, before]);
    assert.deepEqual(h.nodes.List.children.filter(node => node.visible).map(node => [node.type, node.name]), [['FRAME', 'Card 0'], ['INSTANCE', 'Card 1'], ['FRAME', 'Card 2'], ['INSTANCE', 'Card 3']]);
  }

  // The values agree, but the picture does not.
  const h = await strictPage(layers), before = h.fake.serialize();
  h.fake.picture = node => node.type === 'INSTANCE' ? 1 : 0;
  const { refactor } = plain(await h.run(plan(['Card 1', 'Card 2'])));
  assert.deepEqual([refactor.instances, refactor.kept_cards.map(row => row.reason)], [[], Array(2).fill('The picture of the instance differs from the card.')]);
  assert.deepEqual(differences(h.fake.serialize(), before), []);

  // A section of the user with the same name stays, also when it is empty.
  const own = await strictPage([...layers, ['Refactored Components', -500, 0, 100, 100, []]]);
  own.fake.picture = h.fake.picture;
  await own.run(plan(['Card 1']));
  assert.equal(own.nodes['Refactored Components'].removed, false);

  // Without a picture the values decide, and the receipt does not claim a comparison.
  const blind = await strictPage(layers);
  const drawn = plain(await blind.run(plan(['Card 1'])));
  blind.fake.breakExport = true;
  const undrawn = plain(await blind.run(plan(['Card 2'])));
  assert.deepEqual([drawn, undrawn].map(({ refactor }) => Object.keys(refactor.pictures)), [[blind.nodes['Card 1'].id], []]);

  // A prototype starts at a frame of the page by its id.
  const flow = await strictPage(layers);
  flow.page.flowStartingPoints = [{ nodeId: flow.nodes['Card 1'].id, name: 'Start' }];
  const started = plain(await flow.run(plan(['Card 1', 'Card 2']))).refactor;
  assert.deepEqual([started.kept_cards, started.instances.length], [[{ node_id: flow.nodes['Card 1'].id, reason: 'A prototype flow starts at this card.' }], 1]);
});

test('native_refactor takes the last pictures after the last step, so a later change shows in them', async () => {
  const cards = [0, 1, 2, 3].map(at => [`Card ${at}`, at * 220, 0, 200, 120, [[`Box ${at}`, 12, 12, 24, 24], [`Dot ${at}`, 12, 48, 24, 24]]]), layers = [['List', 0, 0, 900, 200, cards]];
  const plan = { extractions: [{ template: 'Card 0', targets: ['Card 1', 'Card 2'].map(name => ({ name })) }], layouts: [{ frame: 'List', direction: 'HORIZONTAL', padding: [0, 40, 0, 0], gap: 20, children: ['Card 0', 'Card 1', 'Card 2', 'Card 3'] }] };
  const h = await strictPage(layers);
  h.fake.picture = node => node.id !== h.nodes['Card 2'].id && node.type === 'INSTANCE' && h.nodes.List.layoutMode === 'HORIZONTAL' ? 7 : 0;
  const { refactor } = await h.run(plan), pairs = Object.values(refactor.pictures);
  assert.deepEqual([refactor.instances.length, refactor.kept_cards.length, pairs.length, pairs.every(([before, after]) => before !== after)], [2, 0, 2, true]);
  // Half a pixel draws other edges and says nothing about the card.
  const half = await strictPage(layers);
  half.nodes['Card 1'].x += 0.5;
  assert.deepEqual(Object.keys((await half.run(plan)).refactor.pictures), [half.nodes['Card 2'].id]);
});

test('native_refactor keeps the fixed layers of a scrolling screen fixed', async () => {
  const layers = [0, 1, 2].map(at => [`Screen ${at}`, at * 500, 0, 400, 800, [[`Content ${at}`, 0, 0, 400, 700], [`Tab bar ${at}`, 0, 740, 400, 60, [[`Home ${at}`, 10, 10, 40, 40]]], [`Button ${at}`, 340, 600, 48, 48, [[`Plus ${at}`, 12, 12, 24, 24]]]]]);
  const prepare = ({ nodes }) => [0, 1, 2].forEach(at => Object.assign(nodes[`Screen ${at}`], { overflowDirection: 'VERTICAL', numberOfFixedChildren: 2 }));
  const plan = { extractions: ['Tab bar', 'Button'].map(name => ({ template: `${name} 0`, targets: [1, 2].map(at => ({ name: `${name} ${at}` })) })) };
  const h = await strictPage(layers);
  prepare(h);
  assert.equal((await h.run(plan)).refactor.instances.length, 4);
  for (const at of [0, 1, 2]) {
    const screen = h.nodes[`Screen ${at}`];
    assert.deepEqual(screen.children.slice(-screen.numberOfFixedChildren).map(node => [node.name, node.visible]), [[`Tab bar ${at}`, true], [`Button ${at}`, true]]);
  }
  assert.deepEqual(await brokenApplies(layers, plan, prepare), []);
  const before = h.fake.serialize();
  await assert.rejects(() => h.run({ layouts: [{ frame: 'Screen 0', direction: 'VERTICAL', padding: [0, 0, 0, 0], gap: 0, children: ['Content 0', 'Tab bar 0'] }] }), /Nothing was changed\. Auto Layout would change which layers of "Screen 0"/);
  assert.deepEqual(differences(h.fake.serialize(), before), []);
});

test('native_refactor gives no style to a layer that someone changed after the plan', async () => {
  const shadow = { type: 'DROP_SHADOW', color: { r: 0, g: 0, b: 0, a: 0.25 }, offset: { x: 0, y: 4 }, radius: 4, spread: 0, visible: true, blendMode: 'NORMAL' }, grid = { pattern: 'GRID', sectionSize: 8 };
  const plan = nodes => ({
    text_style_promotions: [{ style_name: 'Refactored/Type/Inter_12_1', fontName: { family: 'Inter', style: 'Regular' }, fontSize: 12, lineHeight: { unit: 'AUTO' }, letterSpacing: { unit: 'PERCENT', value: 0 }, node_ids: [nodes.Text.id] }],
    effect_style_promotions: [{ style_name: 'Refactored/Effect/DROP_SHADOW_1', effects: [shadow], node_ids: [nodes.Frame.id] }],
    grid_style_promotions: [{ style_name: 'Refactored/Grid/GRID_1', layoutGrids: [grid], node_ids: [nodes.Frame.id] }],
  });
  for (const [name, change] of [
    ['', () => {}], ['Text', ({ Text }) => { Text.paragraphIndent = 24; }], ['Text', ({ Text }) => { Text.setRangeFontSize(0, 1, 14); }], ['Text', ({ Text }) => { Text.textWrapStyle = 'BALANCE'; }], ['Text', ({ Text }) => { Text.leadingTrim = 'CAP_HEIGHT'; }],
    ['Frame', ({ Frame }) => { Frame.effects = [{ ...shadow, radius: 9 }]; }], ['Frame', ({ Frame }) => { Frame.layoutGrids = [grid, { pattern: 'GRID', sectionSize: 40 }]; }],
  ]) {
    const h = await strictPage([['Frame', 0, 0, 300, 200, [['Text', 10, 10, 0, 0, 'Some words']]]]);
    Object.assign(h.nodes.Frame, { effects: [shadow], layoutGrids: [grid] });
    change(h.nodes);
    const before = h.fake.serialize();
    if (!name) {
      await h.run(plan(h.nodes));
      assert.ok(h.nodes.Text.textStyleId && h.nodes.Frame.effectStyleId && h.nodes.Frame.gridStyleId);
      continue;
    }
    await assert.rejects(() => h.run(plan(h.nodes)), new RegExp(`Nothing was changed\\. The new style would change "${name}"`));
    assert.deepEqual(differences(h.fake.serialize(), before), []);
  }
});

test('native_refactor does not take back a move that someone made after the reading', async () => {
  const layers = [['Nav', 40, 40, 400, 60, [['a', 16, 16, 40, 20], ['b', 72, 16, 40, 20]]]];
  const layout = { frame: 'Nav', direction: 'HORIZONTAL', padding: [16, 0, 0, 16], gap: 16, children: ['a', 'b'] };
  for (const [reason, change] of [
    [null, ({ nodes }) => { nodes.Nav.x = 900; }],
    [/^Nothing was changed\. "b" \(.+\) has another place or size than in the reading/, ({ nodes }) => { nodes.b.x = 300; }],
    [/^Nothing was changed\. "Nav" \(.+\) has another place or size/, ({ nodes }) => { nodes.Nav.resize(500, 60); }],
    [/^Nothing was changed\. "c" \(.+\) has another place or size/, ({ figma, nodes }) => { const c = figma.createRectangle(); nodes.Nav.appendChild(c); c.name = 'c'; }],
    [/^Nothing was changed\. "Nav" \(.+\) has fewer layers/, ({ nodes }) => { nodes.a.visible = false; }],
  ]) {
    const h = await strictPage(layers), { nodes } = h;
    const before_places = ['Nav', 'a', 'b'].map(name => [nodes[name].id, nodes[name].x, nodes[name].y, nodes[name].width, nodes[name].height]);
    change(h);
    const before = h.fake.serialize(), run = () => h.run({ layouts: [{ ...layout, before_places }] });
    if (!reason) { await run(); assert.equal(nodes.Nav.layoutMode, 'HORIZONTAL'); continue; }
    await assert.rejects(run, error => reason.test(error.message) && /Read the page and plan again\.$/.test(error.message));
    assert.deepEqual(differences(h.fake.serialize(), before), []);
  }
});

test('native_refactor does not take over the settings that a frame kept from an earlier Auto Layout', async () => {
  const layers = [['Card', 0, 0, 200, 100, [['a', 10, 10, 40, 20], ['b', 10, 42, 60, 20]]]];
  const h = await strictPage(layers), { variables } = h.figma, space = variables.createVariable('gap', variables.createVariableCollection('Own'), 'FLOAT');
  space.setValueForMode(Object.keys(space.valuesByMode)[0], 12);
  h.nodes.Card.setBoundVariable('itemSpacing', space);
  Object.assign(h.nodes.Card, { counterAxisAlignItems: 'CENTER', primaryAxisAlignItems: 'MAX' });
  await h.run({ layouts: [{ frame: 'Card', direction: 'VERTICAL', padding: [10, 0, 0, 10], gap: 12, children: ['a', 'b'] }] });
  assert.deepEqual(h.look()[0].slice(5), [['a', 10, 10, 40, 20], ['b', 10, 42, 60, 20]]);
  // The variable already has the measured gap.
  assert.equal(h.nodes.Card.boundVariables.itemSpacing?.id, space.id);
});

async function brokenApplies(layers, plan, prepare = () => {}) {
  const left = [];
  for (let at = 1; ; at += 1) {
    const h = await strictPage(layers);
    prepare(h);
    const before = h.fake.serialize();
    h.fake.failAtWrite = h.fake.calls.writes + at;
    try { await h.run(plan); return left; } catch (error) {
      assert.match(error.message, /injected failure/);
      assert.deepEqual([...error.rollback_conflicts], []);
      left.push(...differences(h.fake.serialize(), before).map(change => `${error.message} (write ${at}): ${change}`));
    }
  }
}

test('native_refactor puts a frame back as it was when a layout step fails, and reports what it could not put back', async () => {
  const layers = [['Tags', 0, 0, 300, 120, [['t0', 16, 16, 100, 32], ['t1', 128, 16, 120, 32], ['t2', 16, 64, 90, 32]]], ['Nav', 0, 300, 300, 60, [['Home', 16, 16, 0, 0, 'Home'], ['About', 120, 20, 0, 0, 'About']]]];
  const plan = { layouts: [
    { frame: 'Tags', direction: 'HORIZONTAL', wrap: true, padding: [16, 40, 24, 16], gap: 12, counter_axis_spacing: 16, counter_axis_align: 'CENTER', min_width: 200, children: ['t0', 't1', 't2'] },
    { frame: 'Nav', direction: 'VERTICAL', padding: [16, 0, 0, 16], gap: 75, children: ['About', 'Home'] },
  ] };
  assert.deepEqual(await brokenApplies(layers, plan), []);

  const h = await strictPage(layers);
  h.fake.failFrom = h.fake.calls.writes + 8;
  await assert.rejects(() => h.run(plan), error => /injected failure/.test(error.message) && error.rollback_conflicts.length > 0 && /injected failure/.test(error.rollback_conflicts[0]));
});

test('native_refactor keeps the variables on the size of a frame that gets Auto Layout, also when a step fails', async () => {
  const bind = ({ figma, nodes }) => {
    const collection = figma.variables.createVariableCollection('Size');
    for (const [field, value] of [['width', 300], ['height', 60]]) {
      const variable = figma.variables.createVariable(field, collection, 'FLOAT');
      variable.setValueForMode(collection.defaultModeId, value);
      nodes.Bar.setBoundVariable(field, variable);
    }
  };
  // Auto Layout first hugs the boxes without a gap. That is smaller than the first frame, and exactly as wide as the second.
  const row = [['a', 16, 14, 40, 32], ['b', 72, 14, 40, 32]], rows = [['a', 16, 8, 100, 20], ['b', 132, 8, 100, 20], ['c', 16, 32, 68, 20]];
  for (const [boxes, layout] of [[row, { padding: [14, 188, 14, 16] }], [rows, { padding: [8, 16, 8, 16], wrap: true, counter_axis_spacing: 4 }]]) {
    const layers = [['Bar', 0, 0, 300, 60, boxes]];
    const plan = { layouts: [{ frame: 'Bar', direction: 'HORIZONTAL', gap: 16, children: boxes.map(([name]) => name), ...layout }] };
    const h = await strictPage(layers);
    bind(h);
    const [before, links] = [h.look(), h.nodes.Bar.boundVariables];
    await h.run(plan);
    assert.deepEqual(h.look(), before);
    assert.deepEqual(h.nodes.Bar.boundVariables, links);
    assert.deepEqual(Object.keys(links).sort(), ['height', 'width']);
    assert.deepEqual(await brokenApplies(layers, plan, bind), []);
  }
});

test('native_refactor keeps the variables of an earlier refactor on a frame when a second one fails', async () => {
  const fields = ['cornerRadius', 'itemSpacing', 'paddingTop'];
  const bind = ({ figma, nodes }) => {
    const collection = figma.variables.createVariableCollection('Refactored Tokens');
    const variable = figma.variables.createVariable('space/token', collection, 'FLOAT');
    variable.setValueForMode(collection.defaultModeId, 8);
    nodes.Bar.layoutMode = 'HORIZONTAL';
    for (const field of fields) nodes.Bar.setBoundVariable(field, variable);
  };
  const plan = { variables: fields.map(field => ({ frame: 'Bar', field, before: 8 })) };
  assert.deepEqual(await brokenApplies([['Bar', 0, 0, 300, 60, [['a', 16, 14, 40, 32]]]], plan, bind), []);
});

test('native_refactor keeps the whole look of a card in its component, but not what belongs to one card', async () => {
  const card = at => [`Card ${at}`, at * 200, 0, 160, 80, [[`Fill ${at}`, 0, 0, 40, 20], [`Text ${at}`, 0, 30, 0, 0, 'Same']]];
  const layers = [['List', 0, 0, 900, 400, [0, 1, 2].map(card)], ['Icons', 0, 500, 900, 100, [0, 1, 2].map(at => [`Icon ${at}`, at * 200, 0, 24, 24])]];
  const look = {
    strokes: [{ type: 'SOLID', color: { r: 0, g: 0, b: 0 } }], opacity: 0.5, blendMode: 'MULTIPLY', strokeAlign: 'OUTSIDE', dashPattern: [4, 4], strokeTopWeight: 0, strokeBottomWeight: 2,
    cornerSmoothing: 0.6, layoutMode: 'HORIZONTAL', strokesIncludedInLayout: true, itemReverseZIndex: true,
  };
  const prepare = ({ figma, nodes }) => {
    for (const at of [0, 1, 2]) {
      Object.assign(nodes[`Card ${at}`], look, { layoutAlign: at ? 'INHERIT' : 'STRETCH' });
      nodes[`Card ${at}`].resize(160, 80);
      nodes[`Fill ${at}`].layoutSizingHorizontal = 'FILL';
      nodes[`Card ${at}`].setPluginData('semanticKey', `card-${at}`);
      nodes[`Card ${at}`].annotations = [{ label: `Note ${at}` }];
      const group = figma.group([nodes[`Icon ${at}`]], nodes.Icons);
      Object.assign(group, { opacity: 0.4, blendMode: 'SCREEN' });
      nodes[`Group ${at}`] = group;
    }
  };
  const plan = { extractions: ['Card', 'Group'].map(name => ({ template: `${name} 0`, targets: [1, 2].map(at => ({ name: `${name} ${at}` })) })) };
  const h = await strictPage(layers);
  prepare(h);
  const kept = [...Object.keys(look), 'width', 'height'];
  const read = node => [...kept.map(field => node[field]), node.children.map(child => [child.width, child.height])];
  const before = read(h.nodes['Card 0']);
  await h.run(plan);
  const [cards, icons] = [h.nodes.List, h.nodes.Icons].map(list => list.children.filter(node => node.type === 'INSTANCE'));
  assert.deepEqual(cards.map(read), [before, before]);
  assert.deepEqual(cards.map(node => node.layoutAlign), ['INHERIT', 'INHERIT']);
  assert.deepEqual(icons.map(node => [node.opacity, node.blendMode, node.fills]), [[0.4, 'SCREEN', []], [0.4, 'SCREEN', []]]);
  assert.deepEqual(h.page.findAll(node => node.type === 'COMPONENT').map(node => [node.getPluginDataKeys(), node.annotations]), [[[], []], [[], []]]);
  assert.deepEqual(await brokenApplies(layers, plan, prepare), []);
});

test('native_refactor leaves no new layer on the page when a component step fails', async () => {
  const card = at => [`Card ${at}`, at * 220, 20, 200, 120, [[`Box ${at}`, 12, 12, 40, 40], [`Title ${at}`, 12, 60, 0, 0, `Title ${at}`]]];
  const plan = { extractions: [{ template: 'Card 0', component_properties: [{ name: 'Title', type: 'TEXT', child_index: 1, default_value: 'Title 0' }],
    targets: [1, 2].map(at => ({ name: `Card ${at}`, property_values: { Title: `Title ${at}` } })) }] };
  assert.deepEqual(await brokenApplies([['List', 0, 0, 900, 400, [0, 1, 2].map(card)]], plan), []);
});

test('native_refactor moves a layer that someone put in the new section to the page when a later step fails', async () => {
  const cards = [0, 1, 2].map(at => [`Card ${at}`, at * 220, 0, 200, 120, [[`Box ${at}`, 12, 12, 24, 24], [`Dot ${at}`, 12, 48, 24, 24]]]);
  const h = await strictPage([['List', 0, 0, 900, 200, cards]]);
  let mine, place;
  h.fake.picture = node => {
    if (node.type === 'INSTANCE' && !mine) {
      mine = h.figma.createRectangle();
      h.page.children.find(layer => layer.name === 'Refactored Components').appendChild(mine);
      Object.assign(mine, { name: 'Mine', x: 30, y: 50 });
      place = mine.absoluteTransform;
      h.fake.failAtWrite = h.fake.calls.writes + 1;
    }
    return 0;
  };
  await assert.rejects(h.run({ extractions: [{ template: 'Card 0', targets: ['Card 1', 'Card 2'].map(name => ({ name })) }] }), error => /injected failure/.test(error.message) && error.rollback_conflicts.some(text => /"Mine"/.test(text)));
  assert.deepEqual(h.page.children.map(node => node.name).sort(), ['List', 'Mine']);
  assert.deepEqual(mine.absoluteTransform, place);
});

test('native_refactor keeps the layers of a group where they are when it becomes an instance', async () => {
  const item = at => [[`Icon ${at}`, 100 + at * 200, 120, 24, 24], [`Label ${at}`, 132 + at * 200, 126, 80, 12]];
  const h = await strictPage([['Screen', 50, 60, 900, 400, [0, 1, 2].flatMap(item)]]);
  for (const at of [0, 1, 2]) h.nodes[`Group ${at}`] = h.figma.group([h.nodes[`Icon ${at}`], h.nodes[`Label ${at}`]], h.nodes.Screen);
  h.nodes['Group 0'].rotation = 90;
  const places = () => h.nodes.Screen.children.filter(child => child.visible).map(group => [group, ...group.children].map(({ absoluteBoundingBox: box }) => [box.x, box.y, box.width, box.height].map(value => Math.round(value))));
  const before = places();
  await h.run({ extractions: [{ template: 'Group 0', targets: [{ name: 'Group 1' }, { name: 'Group 2' }] }] });
  assert.deepEqual(places(), before);
});

test('native_refactor gives every layer of a grid its own cell, also when some became instances', async () => {
  const cards = [0, 1, 2, 3, 4, 5].map(at => [`Card ${at}`, 16 + (at % 2) * 92, 16 + Math.floor(at / 2) * 60, 80, 40, [[`Box ${at}`, 4, 4, 20, 20]]]);
  const layers = [['Grid', 0, 0, 204, 192, [['Hidden', 5, 5, 10, 10], ...cards]]];
  const layout = { frame: 'Grid', direction: 'GRID', grid_columns: 2, grid_rows: 3, padding: [16, 16, 16, 16], column_gap: 12, row_gap: 20, children: cards.map(([name]) => name) };
  const plan = { extractions: [{ template: 'Card 0', targets: [1, 2, 3, 4, 5].map(at => ({ name: `Card ${at}` })) }], layouts: [layout] };
  for (const { grid_rows, ...rest } of [layout, { ...layout, grid_rows: undefined }]) {
    const h = await strictPage(layers);
    h.nodes.Hidden.visible = false;
    const places = () => h.nodes.Grid.children.filter(child => child.visible).map(child => [child.x, child.y]);
    const before = places();
    await h.run({ ...plan, layouts: [{ ...rest, ...(grid_rows ? { grid_rows } : {}) }] });
    assert.deepEqual([places(), h.nodes.Grid.gridRowCount, h.nodes.Grid.gridColumnCount], [before, 3, 2]);
  }
  // Here the seventh layer is visible, as if someone added it after the plan.
  assert.deepEqual(await brokenApplies(layers, { layouts: [layout] }), []);
});

test('native_refactor puts an instance exactly where the card was: absolute, stretched, rotated or in its grid cell', async () => {
  const card = (name, x, y, width, height) => [name, x, y, width, height, [[`Dot ${name}`, 4, 4, 10, 10]]];
  const three = (name, x, y, width, height) => [0, 1, 2].map(at => card(`${name} ${at}`, x(at), y(at), width, height));
  const badges = three('Badge', () => 0, () => 0, 40, 20);
  const layers = [
    ...badges.map((badge, at) => [`Box ${at}`, at * 300, 0, 200, 150, [[`Image ${at}`, 0, 0, 200, 60 + at * 20], badge, [`Line ${at}`, 0, 0, 100, 20]]]),
    ['List', 0, 300, 300, 200, three('Row', () => 0, () => 0, 200, 20)],
    ['Free', 0, 600, 900, 300, three('Turned', at => 100 + at * 200, () => 120, 160, 80)],
    ['Grid', 0, 1000, 420, 240, [...three('Cell', () => 0, () => 0, 100, 60), ['Wide', 0, 0, 100, 60, [['Dot Wide', 4, 4, 10, 10]]]]],
  ];
  const prepare = ({ nodes }) => {
    for (const at of [0, 1, 2]) {
      Object.assign(nodes[`Box ${at}`], { layoutMode: 'VERTICAL', itemSpacing: 8 });
      nodes[`Box ${at}`].resize(200, 150);
      Object.assign(nodes[`Badge ${at}`], { layoutPositioning: 'ABSOLUTE', x: 150, y: 10, constraints: { horizontal: 'MAX', vertical: 'MIN' } });
      nodes[`Turned ${at}`].rotation = 90;
    }
    nodes.List.layoutMode = 'VERTICAL';
    nodes.List.resize(300, 200);
    [0, 1, 2].forEach(at => { nodes[`Row ${at}`].layoutSizingHorizontal = 'FILL'; });
    Object.assign(nodes.Grid, { layoutMode: 'GRID', gridRowCount: 3, gridColumnCount: 3 });
    nodes.Grid.resize(420, 240);
    nodes.Wide.setGridChildPosition(2, 0);
    nodes['Cell 1'].setGridChildPosition(2, 2);
    nodes['Cell 2'].setGridChildPosition(1, 1);
    nodes.Wide.gridColumnSpan = 2;
    nodes.Wide.layoutSizingHorizontal = 'FILL';
  };
  const others = name => [1, 2].map(at => ({ name: `${name} ${at}` }));
  const plan = { extractions: [...['Badge', 'Row', 'Turned'].map(name => ({ template: `${name} 0`, targets: others(name) })), { template: 'Cell 0', targets: [...others('Cell'), { name: 'Wide' }] }] };
  const h = await strictPage(layers);
  prepare(h);
  const places = () => ['Box 0', 'Box 1', 'Box 2', 'List', 'Free', 'Grid'].map(name => h.nodes[name].children.filter(child => child.visible).map(child =>
    [child.relativeTransform, child.width, child.height, child.constraints, child.layoutPositioning, child.layoutSizingHorizontal, child.gridRowAnchorIndex, child.gridColumnAnchorIndex, child.gridColumnSpan]));
  const before = places();
  await h.run(plan);
  assert.deepEqual(places(), before);
  assert.deepEqual(await brokenApplies(layers, plan, prepare), []);
});
