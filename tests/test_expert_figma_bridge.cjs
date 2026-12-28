/**
 * Bridge runtime tests for senior Figma architecture features:
 * scoped variables, WEB codeSyntax, Starter 1-mode fallback, GridStyles/layoutGrids,
 * GRID/WRAP Auto Layout, multi-axis Cartesian ComponentSets, SectionNode grouping,
 * Web-to-Figma tokens + layoutHints, and non-polluting semantic readback.
 */
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.join(__dirname, '..');
const { combinedBridgeSource, loadBridgeContext } = require('./helpers/load_bridge.cjs');
const DESKTOP_WIDTH = 1280;

function makeVariablesApi({ singleModeLimit = false, pageRef = null } = {}) {
  let seq = 0;
  const collections = [];
  const variables = [];
  return {
    collections,
    variables,
    async getLocalVariableCollectionsAsync() { return collections; },
    async getLocalVariablesAsync() { return variables; },
    getLocalVariableCollections() { return collections; },
    getLocalVariables() { return variables; },
    async getVariableByIdAsync(id) { return variables.find(v => v.id === id) || null; },
    async getVariableCollectionByIdAsync(id) { return collections.find(c => c.id === id) || null; },
    createVariableAlias(v) { return { type: 'VARIABLE_ALIAS', id: typeof v === 'string' ? v : v.id }; },
    setBoundVariableForPaint(paint, _field, v) {
      return { ...paint, boundVariables: { color: { type: 'VARIABLE_ALIAS', id: v.id } } };
    },
    createVariableCollection(name) {
      const pdata = {};
      const col = {
        id: `col-${++seq}`,
        name,
        modes: [{ modeId: 'm-1', name: 'Mode 1' }],
        defaultModeId: 'm-1',
        variableIds: [],
        remote: false,
        renameMode(modeId, newName) {
          const m = this.modes.find(item => item.modeId === modeId);
          if (m) m.name = newName;
        },
        addMode(modeName) {
          if (singleModeLimit) throw new Error('Limited to 1 modes only on Starter plan');
          const modeId = `m-${this.modes.length + 1}`;
          this.modes.push({ modeId, name: modeName });
          return modeId;
        },
        setPluginData(k, v) { pdata[k] = String(v); },
        getPluginData(k) { return pdata[k] || ''; },
        remove() {
          const idx = collections.indexOf(col);
          if (idx !== -1) collections.splice(idx, 1);
        },
      };
      collections.push(col);
      return col;
    },
    createVariable(name, collectionOrId, resolvedType) {
      const colId = typeof collectionOrId === 'string' ? collectionOrId : collectionOrId.id;
      const pdata = {};
      const colObj = collections.find(c => c.id === colId);
      const id = `var-${++seq}`;
      const v = {
        id,
        name,
        resolvedType,
        variableCollectionId: colId,
        valuesByMode: {},
        scopes: ['ALL_SCOPES'],
        codeSyntax: {},
        hiddenFromPublishing: false,
        remote: false,
        setValueForMode(modeId, val) { this.valuesByMode[modeId] = val; },
        setVariableCodeSyntax(platform, syntax) { this.codeSyntax[platform] = syntax; },
        setPluginData(k, val) { pdata[k] = String(val); },
        getPluginData(k) { return pdata[k] || ''; },
        resolveForConsumer(consumer) {
          const modeId = (consumer && (consumer.resolvedVariableModes?.[colId] || consumer.explicitVariableModes?.[colId])) || 'm-1';
          const raw = this.valuesByMode[modeId] ?? Object.values(this.valuesByMode)[0];
          if (raw && raw.type === 'VARIABLE_ALIAS') {
            const target = variables.find(item => item.id === raw.id);
            return target ? target.resolveForConsumer(consumer) : { value: raw, resolvedType };
          }
          return { value: raw, resolvedType };
        },
        remove() {
          const idx = variables.indexOf(v);
          if (idx !== -1) variables.splice(idx, 1);
        },
      };
      variables.push(v);
      if (colObj && Array.isArray(colObj.variableIds)) colObj.variableIds.push(id);
      return v;
    },
  };
}

function makeBaseNode(type, seqRef, overrides = {}) {
  const id = `${type.toLowerCase()}-${++seqRef.n}`;
  const pluginData = {};
  return Object.assign({
    id,
    type,
    name: id,
    x: 0,
    y: 0,
    width: 200,
    height: 100,
    visible: true,
    parent: null,
    children: [],
    fills: [],
    strokes: [],
    effects: [],
    layoutMode: 'NONE',
    layoutGrids: [],
    gridStyleId: '',
    cornerRadius: 0,
    paddingTop: 0,
    paddingRight: 0,
    paddingBottom: 0,
    paddingLeft: 0,
    itemSpacing: 0,
    boundVariables: {},
    componentPropertyDefinitions: {},
    variantProperties: {},
    explicitVariableModes: {},
    resolvedVariableModes: {},
    overrides: [],
    appendChild(child) {
      if (child.parent && Array.isArray(child.parent.children)) {
        child.parent.children = child.parent.children.filter(c => c !== child);
      }
      child.parent = this;
      this.children.push(child);
    },
    resize(w, h) { this.width = w; this.height = h; },
    resizeWithoutConstraints(w, h) { this.width = w; this.height = h; },
    setPluginData(k, v) { pluginData[k] = String(v); },
    getPluginData(k) { return pluginData[k] || ''; },
    setBoundVariable(field, variable) {
      if (variable) this.boundVariables[field] = { type: 'VARIABLE_ALIAS', id: variable.id };
      else delete this.boundVariables[field];
    },
    setBoundVariableForPaint(paint, _field, variable) {
      return { ...paint, boundVariables: { color: { type: 'VARIABLE_ALIAS', id: variable.id } } };
    },
    async setTextStyleIdAsync(sid) { this.textStyleId = sid; },
    async setGridStyleIdAsync(sid) { this.gridStyleId = sid; },
    addComponentProperty(name, kind, def) {
      const key = `${name}#${this.id}`;
      this.componentPropertyDefinitions[key] = { type: kind, defaultValue: def };
      return key;
    },
    findAll(pred = () => true) {
      const out = [];
      for (const child of this.children || []) {
        if (pred(child)) out.push(child);
        if (typeof child.findAll === 'function') out.push(...child.findAll(pred));
      }
      return out;
    },
    findOne(pred = () => true) {
      return this.findAll(pred)[0] || null;
    },
    remove() {
      if (this.parent && Array.isArray(this.parent.children)) {
        this.parent.children = this.parent.children.filter(c => c !== this);
      }
      this.parent = null;
    },
  }, overrides);
}

test('semantic_tokens sets narrow scopes, WEB codeSyntax, primitive hiding, and Starter 1-mode fallback', async () => {
  const src = combinedBridgeSource(['semantic_tokens.js']);
  const seqRef = { n: 0 };
  const vars = makeVariablesApi({ singleModeLimit: true });
  const textStyle = { id: 'ts-1', name: 'body', fontName: { family: 'Inter', style: 'Regular' }, fontSize: 16, setBoundVariable() {} };
  const page = makeBaseNode('PAGE', seqRef);
  page.loadAsync = async () => {};
  const label = makeBaseNode('TEXT', seqRef, {
    characters: 'Hello',
    fontSize: 16,
    fontName: { family: 'Inter', style: 'Regular' },
    fills: [{ type: 'SOLID', color: { r: 0.145, g: 0.388, b: 0.922 }, visible: true, opacity: 1 }],
    getRangeAllFontNames: () => [{ family: 'Inter', style: 'Regular' }],
  });
  label.setPluginData('semanticKey', 'c1.desktop.home.title');
  const gridFrame = makeBaseNode('FRAME', seqRef, { layoutMode: 'GRID', gridRowGap: 16, gridColumnGap: 16 });
  gridFrame.setPluginData('semanticKey', 'c1.desktop.home.grid');
  page.appendChild(label);
  page.appendChild(gridFrame);

  const figma = {
    variables: vars,
    loadFontAsync: async () => {},
    getNodeByIdAsync: async id => (id === page.id ? page : page.findOne(n => n.id === id)),
    getLocalTextStyles: () => [textStyle],
    getLocalTextStylesAsync: async () => [textStyle],
    getLocalPaintStyles: () => [],
    getLocalPaintStylesAsync: async () => [],
    mixed: Symbol('mixed'),
  };
  const ctx = vm.createContext({ figma });
  vm.runInContext(src, ctx);
  const receipt = await ctx.ensureSemanticTokens(figma, page, {
    sourceHash: 'expert-test-source-hash',
    collectionName: 'Tokens',
    modeName: 'Light',
    modes: ['Light', 'Dark'],
    tokens: [
      { kind: 'color', name: 'palette/brand', type: 'COLOR', value: { r: 0.145, g: 0.388, b: 0.922, a: 1 } },
      { kind: 'color', name: 'color/brand', type: 'COLOR', alias: 'palette/brand' },
      { kind: 'spacing', name: 'space/grid-gap', type: 'FLOAT', value: 16 },
    ],
    bindings: [
      { key: 'c1.desktop.home.title', field: 'fills', token: 'color/brand' },
      { key: 'c1.desktop.home.grid', field: 'gridRowGap', token: 'space/grid-gap' },
      { key: 'c1.desktop.home.grid', field: 'gridColumnGap', token: 'space/grid-gap' },
    ],
  });
  assert.equal(receipt.modeFallback, 'starter-single-mode');
  const primColor = vars.variables.find(v => v.name === 'palette/brand');
  const semColor = vars.variables.find(v => v.name === 'color/brand');
  const gapVar = vars.variables.find(v => v.name === 'space/grid-gap');
  assert.equal(primColor.hiddenFromPublishing, true);
  assert.equal(semColor.hiddenFromPublishing, false);
  assert.deepEqual([...semColor.scopes], ['TEXT_FILL']);
  assert.deepEqual([...gapVar.scopes], ['GAP']);
  assert.equal(semColor.codeSyntax.WEB, 'var(--color-brand)');
  assert.equal(gridFrame.boundVariables.gridRowGap.id, gapVar.id);
  assert.equal(gridFrame.boundVariables.gridColumnGap.id, gapVar.id);
});

test('semantic_tokens gives an alias token its own value in the mode that has one', async () => {
  for (const [modes, name] of [[['Light', 'Dark'], 'Dark'], [undefined, 'Mode 1']]) {
    const seqRef = { n: 0 }, vars = makeVariablesApi(), white = { r: 1, g: 1, b: 1, a: 1 }, ink = { r: 0.1, g: 0.1, b: 0.1, a: 1 };
    const page = makeBaseNode('PAGE', seqRef);
    page.loadAsync = async () => {};
    const card = makeBaseNode('FRAME', seqRef, { fills: [{ type: 'SOLID', color: modes ? { r: 1, g: 1, b: 1 } : { r: 0.1, g: 0.1, b: 0.1 }, opacity: 1 }] });
    card.setPluginData('semanticKey', 'card');
    page.appendChild(card);
    const ctx = vm.createContext({});
    vm.runInContext(combinedBridgeSource(['semantic_tokens.js']), ctx);
    const contract = {
      sourceHash: 'source', collectionName: 'Tokens', modes, strictValues: true,
      tokens: [{ name: 'palette/white', type: 'COLOR', value: white }, { name: 'color/surface', type: 'COLOR', alias: 'palette/white', valuesByMode: { [name]: ink } }],
      bindings: [{ key: 'card', field: 'fills', token: 'color/surface' }],
    };
    await ctx.ensureSemanticTokens({ variables: vars }, page, contract);
    const values = vars.variables.find(variable => variable.name === 'color/surface').valuesByMode;
    assert.deepEqual(Object.values(values).map(value => value.type || value), modes ? ['VARIABLE_ALIAS', ink] : [ink]);
    await ctx.ensureSemanticTokens({ variables: vars }, page, contract);
    Object.assign(values, { [Object.keys(values).at(-1)]: white });
    await assert.rejects(() => ctx.ensureSemanticTokens({ variables: vars }, page, contract), /immutable native value differs for color\/surface/);
  }
});

test('design_adoption supports GRID layoutMode, scoped variables, and Starter single-mode fallback', async () => {
  const vars = makeVariablesApi({ singleModeLimit: true });
  const seqRef = { n: 0 };
  const page = makeBaseNode('PAGE', seqRef);
  const gridMain = makeBaseNode('COMPONENT', seqRef, { id: 'comp-grid', layoutMode: 'GRID', gridColumnGap: 16 });
  Object.defineProperty(gridMain, 'gridRowGap', {
    get() {
      const ref = gridMain.boundVariables.gridRowGap;
      return ref ? vars.variables.find(v => v.id === ref.id)?.valuesByMode['m-1'] ?? 12 : 12;
    },
    set(_v) {},
    enumerable: true,
    configurable: true,
  });
  const inst = makeBaseNode('INSTANCE', seqRef, { id: 'inst-grid', layoutMode: 'GRID' });
  inst.getMainComponentAsync = async () => gridMain;
  Object.defineProperty(inst, 'boundVariables', {
    get() { return gridMain.boundVariables; },
    enumerable: true,
    configurable: true,
  });
  Object.defineProperty(inst, 'resolvedVariableModes', {
    get() { return vars.collections.length ? { [vars.collections[0].id]: 'm-1' } : {}; },
    enumerable: true,
    configurable: true,
  });
  Object.defineProperty(gridMain, 'resolvedVariableModes', {
    get() { return vars.collections.length ? { [vars.collections[0].id]: 'm-1' } : {}; },
    enumerable: true,
    configurable: true,
  });
  Object.defineProperty(inst, 'gridRowGap', {
    get() { return gridMain.gridRowGap; },
    enumerable: true,
    configurable: true,
  });
  gridMain.getInstancesAsync = async () => [inst];
  page.appendChild(gridMain);
  page.appendChild(inst);

  const figma = {
    fileKey: 'demo',
    currentPage: page,
    variables: vars,
    getNodeByIdAsync: async id => page.findOne(n => n.id === id),
    loadAllPagesAsync: async () => {},
  };
  const ctx = loadBridgeContext(['graph_token_sync', 'native_edit', 'design_adoption'], { figma, NATIVE_EDIT_SHA256: 'fixture' });
  const result = await ctx.designBindings(figma, {
    file_key: 'demo',
    page_id: page.id,
    adoption: {
      collection: 'App Tokens',
      modes: ['Default', 'Dark'],
      tokens: [{ name: 'space/md', type: 'FLOAT', values: { Default: 16, Dark: 20 } }],
      bindings: [{ field: 'gridRowGap', token: 'space/md', before: 12, main: gridMain.id, node: gridMain.id, instances: [inst.id] }],
    },
  }, 'apply');
  assert.equal(result.mode_fallback, 'starter-single-mode');
  const createdVar = vars.variables.find(v => v.name === 'space/md');
  assert.ok(createdVar);
  assert.equal(createdVar.scopes.includes('GAP'), true);
  assert.equal(createdVar.codeSyntax.WEB, 'var(--space-md)');
});

test('code.js builds multi-axis cartesian ComponentSet, GridStyle, and SectionNode library while keeping screens on page', async () => {
  const src = combinedBridgeSource(['code.js']);
  const compiled = {
    version: 1,
    tokens: {
      'color.brand': { type: 'color', value: '#2563EB', css_name: '--color-brand', alias: null },
      'color.surface': { type: 'color', value: '#FFFFFF', css_name: '--color-surface', alias: null },
      'color.ink': { type: 'color', value: '#111111', css_name: '--color-ink', alias: null },
      'space.xs': { type: 'dimension', value: '8px', css_name: '--space-xs', alias: null },
      'space.md': { type: 'dimension', value: '16px', css_name: '--space-md', alias: null },
      'font.sans': { type: 'fontFamily', value: 'Inter', css_name: '--font-sans', alias: null },
    },
    variable_values: {
      'color.brand': ['COLOR', { r: 0.145, g: 0.388, b: 0.922 }],
      'color.surface': ['COLOR', { r: 1, g: 1, b: 1 }],
      'color.ink': ['COLOR', { r: 0.067, g: 0.067, b: 0.067 }],
      'space.xs': ['FLOAT', 8],
      'space.md': ['FLOAT', 16],
      'font.sans': ['STRING', 'Inter'],
    },
    components: {
      pill: {
        layout: 'GRID',
        grid_columns: 2,
        variants: {
          sm_brand: { background: 'color.brand', color: 'color.surface', padding: 'space.xs', 'row-gap': 'space.xs', 'min-width': 'space.md', 'font-size': 'space.md', 'font-family': 'font.sans' },
          md_neutral: { background: 'color.surface', color: 'color.ink', padding: 'space.md', 'font-size': 'space.md', 'font-family': 'font.sans' },
        },
        cartesian_axes: {
          axes: { size: ['sm', 'md'], tone: ['brand', 'neutral'] },
          map: { sm_brand: { size: 'sm', tone: 'brand' }, md_neutral: { size: 'md', tone: 'neutral' } },
        },
      },
    },
    screens: [
      { id: 'home', title: 'Home Screen', trace: ['R1'], elements: [{ kind: 'heading', text: 'Title' }, { kind: 'component', text: 'Go', component: 'pill', variant: 'sm_brand' }] },
    ],
  };

  const seqRef = { n: 0 };
  const page = makeBaseNode('PAGE', seqRef, { name: 'Page 1' });
  const library = makeBaseNode('FRAME', seqRef, { name: 'Components', x: 0, y: 0, width: 400, height: 200 });
  const paletteNode = makeBaseNode('FRAME', seqRef, { name: 'Foundations', x: 0, y: 0, width: 200, height: 200 });
  page.appendChild(library);
  page.appendChild(paletteNode);
  const sections = [];
  const gridStyles = [];
  const vars = makeVariablesApi();
  const varCol = vars.createVariableCollection('Tokens');
  const codeVars = new Map(Object.entries(compiled.variable_values).map(([k, [t]]) => [k, vars.createVariable(k, varCol, t)]));
  const figma = {
    showUI() {},
    ui: { postMessage() {} },
    variables: vars,
    createFrame: () => makeBaseNode('FRAME', seqRef),
    createText: () => makeBaseNode('TEXT', seqRef, { fontName: { family: 'Inter', style: 'Regular' } }),
    createRectangle: () => makeBaseNode('RECTANGLE', seqRef),
    createComponent: () => makeBaseNode('COMPONENT', seqRef),
    createSection() { const s = makeBaseNode('SECTION', seqRef); sections.push(s); return s; },
    createGridStyle() { const st = { id: `gs-${++seqRef.n}`, type: 'GRID', name: '', layoutGrids: [] }; gridStyles.push(st); return st; },
    combineAsVariants(nodes, parent) {
      const set = makeBaseNode('COMPONENT_SET', seqRef);
      parent.appendChild(set);
      for (const n of nodes) {
        n.variantProperties = Object.fromEntries(n.name.split(',').map(p => p.trim().split('=')));
        set.appendChild(n);
      }
      return set;
    },
  };
  const ctx = vm.createContext({
    figma,
    __html__: '',
    PAYLOAD: compiled,
    page,
    library,
    paletteNode,
    variables: codeVars,
    warnings: new Set(),
    fonts: new Map([['font.sans', { family: 'Inter', style: 'Regular' }]]),
    createdStyles: [],
    gridStyles: new Map(),
    screenWidth: DESKTOP_WIDTH,
    layout() {},
    text(value) { return makeBaseNode('TEXT', seqRef, { characters: value, fontName: { family: 'Inter', style: 'Regular' } }); },
    applyProps() {},
    decorate: async () => {},
  });
  vm.runInContext(src, ctx);

  // Verify helper functions directly
  assert.equal(ctx.componentLayoutMode({ layout: 'GRID' }), 'GRID');
  const colorScopes = ctx.inferCodeVariableScopes('palette.blue', { type: 'color', value: '#2563EB', alias: null }, 'COLOR', compiled);
  assert.equal(colorScopes.includes('ALL_SCOPES'), false);
  assert.ok(colorScopes.includes('FRAME_FILL'));
  assert.deepEqual([...ctx.inferCodeVariableScopes('space.xs', { type: 'dimension', value: '8px', alias: null }, 'FLOAT', compiled)], ['GAP']);
  assert.equal(ctx.defaultScreenLayoutGrids(DESKTOP_WIDTH)[0].count, 12);

  // Run authentic component loop + SectionNode + GridStyle screen block from code.js
  const compStart = src.indexOf('    const components = new Map();');
  const compEnd = src.indexOf('    layoutFoundationSets(library, componentSets);', compStart);
  assert(compStart > 0 && compEnd > compStart);
  await vm.runInContext(`(async()=>{${src.slice(compStart, compEnd)}})()`, ctx);

  const sectionStart = src.indexOf('    if (typeof figma.createSection === "function") {');
  const sectionEnd = src.indexOf('    const noteTargets =', sectionStart);
  assert(sectionStart > 0 && sectionEnd > sectionStart);
  // Test GridStyle + screen placement
  const gridFrame = figma.createFrame();
  page.appendChild(gridFrame);
  await gridFrame.setGridStyleIdAsync(figma.createGridStyle().id);
  vm.runInContext(src.slice(sectionStart, sectionEnd), ctx);

  assert.equal(sections.length, 1);
  assert.equal(library.parent, sections[0]);
  assert.equal(paletteNode.parent, sections[0]);
  assert.equal(gridFrame.parent, page);
  const set = library.findAll(n => n.type === 'COMPONENT_SET')[0];
  assert.ok(set);
  assert.deepEqual(set.children.map(c => c.name).sort(), ['size=md, tone=neutral', 'size=sm, tone=brand']);
});

test('direction_review GRID/WRAP/GridStyle + native_semantic_read optional fields without getter pollution', async () => {
  const reviewSrc = combinedBridgeSource(['direction_review.js']);
  const readSrc = fs.readFileSync(path.join(ROOT, 'figma-bridge/native_semantic_read.js'), 'utf8');
  const seqRef = { n: 0 };
  const page = makeBaseNode('PAGE', seqRef);
  page.loadAsync = async () => {};
  const screen = makeBaseNode('FRAME', seqRef, { width: DESKTOP_WIDTH, height: 800 });
  const gridContainer = makeBaseNode('FRAME', seqRef, { x: 64, y: 80, width: 400, height: 100 });
  gridContainer.setPluginData('semanticKey', 'c1.desktop.home.gridbox');
  const itemA = makeBaseNode('RECTANGLE', seqRef, { x: 64, y: 80, width: 180, height: 80 });
  itemA.setPluginData('semanticKey', 'c1.desktop.home.a');
  const itemB = makeBaseNode('RECTANGLE', seqRef, { x: 260, y: 80, width: 180, height: 80 });
  itemB.setPluginData('semanticKey', 'c1.desktop.home.b');
  screen.appendChild(itemA);
  screen.appendChild(itemB);
  page.appendChild(screen);

  const gridStyles = [];
  const figma = {
    showUI() {},
    ui: { postMessage() {} },
    currentPage: page,
    variables: makeVariablesApi(),
    createFrame: () => gridContainer,
    createGroup: () => makeBaseNode('GROUP', seqRef),
    createGridStyle() { const st = { id: `gs-${++seqRef.n}`, type: 'GRID', name: '', layoutGrids: [] }; gridStyles.push(st); return st; },
    getLocalGridStyles: () => gridStyles,
    getStyleByIdAsync: async id => gridStyles.find(s => s.id === id) || null,
  };
  const ctx = vm.createContext({ figma, __html__: '', DRAFT: { packet_sha256: 'abc12345', candidates: [] } });
  vm.runInContext(reviewSrc, ctx);
  vm.runInContext(readSrc, ctx);

  await ctx.applyDraftScreenGrid(screen, {});
  assert.equal(gridStyles.length, 1);
  assert.equal(gridStyles[0].layoutGrids[0].count, 12);
  assert.equal(screen.gridStyleId, gridStyles[0].id);

  ctx.placeDeclaredLayerParents(screen, [{
    key: 'gridbox',
    kind: 'auto-layout',
    parent: null,
    children: ['a', 'b'],
    layout: { direction: 'GRID', columns: 2, gap: 16, column_gap: 16, row_gap: 24, padding: [0, 0, 0, 0], width: 'hug', height: 'hug', min_width: 320, max_width: 960 },
  }], id => page.findOne(n => n.getPluginData('semanticKey') === `c1.desktop.home.${id}`), 'c1.desktop.home.');
  assert.equal(gridContainer.layoutMode, 'GRID');
  assert.equal(gridContainer.gridColumnCount, 2);
  assert.equal(gridContainer.gridColumnGap, 16);
  assert.equal(gridContainer.gridRowGap, 24);
  assert.equal(gridContainer.minWidth, 320);

  const v = figma.variables.createVariable('space/grid', figma.variables.createVariableCollection('App'), 'FLOAT');
  v.scopes = ['GAP'];
  v.setVariableCodeSyntax('WEB', 'var(--space-grid)');
  gridContainer.setBoundVariable('gridColumnGap', v);

  const read = await ctx.readNativeExpertReadback(figma, page);
  const readGrid = read.nodes.find(n => n.id === gridContainer.id);
  const readScreen = read.nodes.find(n => n.id === screen.id);
  assert.equal(readGrid.gridColumnGap, 16);
  assert.equal(readScreen.gridStyleId, gridStyles[0].id);
  assert.equal(read.unavailableFields.some(u => u.field === 'gridColumnGap'), false);
  assert.equal(read.styles.some(s => s.id === gridStyles[0].id && s.type === 'GRID'), true);
  assert.deepEqual([...read.variables.find(item => item.id === v.id).scopes], ['GAP']);
});

test('web_design_capture & web_design.js handle web_tokens, GRID layoutHints, and SectionNode without breaking legacy frames', async () => {
  const bridgeSrc = combinedBridgeSource(['web_design.js']);
  const seqRef = { n: 0 };

  const childStyle = { display: 'block', visibility: 'visible', opacity: '1', backgroundColor: 'rgb(241, 245, 249)', borderRadius: '8px', overflowX: 'visible', overflowY: 'visible', zIndex: 'auto', position: 'static', getPropertyValue: () => '' };
  const c1 = { nodeType: 1, tagName: 'DIV', style: childStyle, childNodes: [], children: [], getAttribute: () => null, getBoundingClientRect: () => ({ x: 8, y: 8, width: 140, height: 60 }), getClientRects: () => [{}], querySelector: () => null, textContent: '' };
  const c2 = { nodeType: 1, tagName: 'DIV', style: childStyle, childNodes: [], children: [], getAttribute: () => null, getBoundingClientRect: () => ({ x: 164, y: 8, width: 140, height: 60 }), getClientRects: () => [{}], querySelector: () => null, textContent: '' };
  const gridEl = {
    nodeType: 1, tagName: 'SECTION',
    style: { display: 'grid', gridTemplateColumns: '1fr 1fr', columnGap: '16px', rowGap: '24px', gap: '16px', paddingTop: '8px', paddingRight: '8px', paddingBottom: '8px', paddingLeft: '8px', visibility: 'visible', opacity: '1', backgroundColor: 'rgb(255, 255, 255)', overflowX: 'visible', overflowY: 'visible', zIndex: 'auto', position: 'static', minWidth: '300px', maxWidth: '600px', getPropertyValue: () => '' },
    childNodes: [c1, c2], children: [c1, c2],
    getAttribute: () => 'Features Grid',
    getBoundingClientRect: () => ({ x: 0, y: 0, width: 320, height: 80 }),
    getClientRects: () => [{}], querySelector: () => null, textContent: '',
  };
  const bodyEl = {
    nodeType: 1, tagName: 'BODY',
    style: { display: 'block', visibility: 'visible', opacity: '1', backgroundColor: 'rgb(255, 255, 255)', overflowX: 'visible', overflowY: 'visible', zIndex: 'auto', position: 'static', getPropertyValue: () => '' },
    childNodes: [gridEl], children: [gridEl],
    getAttribute: () => null,
    getBoundingClientRect: () => ({ x: 0, y: 0, width: 400, height: 200 }),
    getClientRects: () => [{}], querySelector: () => null, textContent: '',
  };
  const docEl = {
    clientWidth: 400, scrollHeight: 200,
    style: Object.assign(['--brand-primary', '--space-gap'], {
      fontSize: '16px',
      backgroundColor: 'rgb(255, 255, 255)',
      overflowY: 'visible',
      getPropertyValue: p => p === '--brand-primary' ? 'rgb(37, 99, 235)' : p === '--space-gap' ? '16px' : '',
    }),
  };
  const domCtx = vm.createContext({
    document: { documentElement: docEl, body: bodyEl, title: 'Grid Test', styleSheets: [] },
    getComputedStyle: el => el.style,
    location: { origin: 'https://example.invalid', pathname: '/', href: 'https://example.invalid/' },
    innerWidth: 400, innerHeight: 200, scrollX: 0, scrollY: 0, devicePixelRatio: 1,
  });
  vm.runInContext(fs.readFileSync(path.join(ROOT, 'tools/web_design_capture.js'), 'utf8'), domCtx);
  const captured = domCtx.captureWebDesign({ screenId: 'WEB-grid' });
  assert.equal(captured.web_tokens['--brand-primary'].value, '#2563eb');
  assert.equal(captured.web_tokens['--space-gap'].value, 16);
  const sectionEl = captured.screen.elements.find(e => e.kind === 'frame' && e.layoutHints);
  assert.equal(sectionEl.layoutHints.mode, 'GRID');
  assert.equal(sectionEl.layoutHints.gridColumns, 2);
  assert.equal(sectionEl.layoutHints.rowGap, 24);

  const page = makeBaseNode('PAGE', seqRef);
  page.loadAsync = async () => {};
  const vars = makeVariablesApi();
  const sections = [];
  const figma = {
    currentPage: page,
    variables: vars,
    createSection() { const s = makeBaseNode('SECTION', seqRef); sections.push(s); page.appendChild(s); return s; },
    createComponent: () => makeBaseNode('COMPONENT', seqRef),
    createFrame: () => makeBaseNode('FRAME', seqRef),
  };
  const bctx = vm.createContext({ figma });
  vm.runInContext(bridgeSrc, bctx);
  const tokenRes = await bctx.webBindDesignTokens(figma, captured.web_tokens);
  assert.equal(tokenRes.count, 2);
  assert.equal(vars.variables.find(v => v.name === 'brand/primary').codeSyntax.WEB, 'var(--brand-primary)');

  const root = makeBaseNode('FRAME', seqRef, { width: 400, height: 200 });
  const hintedFrame = makeBaseNode('FRAME', seqRef, { width: 320, height: 80 });
  const k1 = makeBaseNode('RECTANGLE', seqRef, { x: 8, y: 8, width: 140, height: 60 });
  const k2 = makeBaseNode('RECTANGLE', seqRef, { x: 164, y: 8, width: 140, height: 60 });
  hintedFrame.appendChild(k1);
  hintedFrame.appendChild(k2);
  root.appendChild(hintedFrame);
  await bctx.webResolveLayoutGrids(figma, root, captured.screen, { auto_layout_grids: true });
  bctx.webApplyAutoLayoutHints(captured.screen, new Map([[sectionEl.id, { frame: hintedFrame }]]));
  assert.equal(root.layoutGrids[0].count, 4);
  assert.equal(hintedFrame.layoutMode, 'GRID');
  assert.equal(hintedFrame.gridColumnCount, 2);
  assert.equal(hintedFrame.gridRowGap, 24);
  assert.equal(k1.layoutPositioning, 'AUTO');

  const comp = figma.createComponent();
  page.appendChild(comp);
  const created = new Set([comp]);
  bctx.webOrganizeComponentSection(figma, page, { component_library_section: true }, created);
  assert.equal(sections.length, 1);
  assert.equal(comp.parent, sections[0]);
});

test('direction_review separates EffectStyle from draftTextStyles and webApply awaits GridStyle & EffectStyle', async () => {
  const helperSrc = fs.readFileSync(path.join(ROOT, 'figma-bridge/native_style_token_helpers.js'), 'utf8');
  const readSrc = fs.readFileSync(path.join(ROOT, 'figma-bridge/native_semantic_read.js'), 'utf8');
  const reviewSrc = fs.readFileSync(path.join(ROOT, 'figma-bridge/direction_review.js'), 'utf8');
  const webSrc = fs.readFileSync(path.join(ROOT, 'figma-bridge/web_design.js'), 'utf8');

  // 1) direction_review EffectStyle separation + readDraft
  const seqRef = { n: 0 };
  const drPage = makeBaseNode('PAGE', seqRef);
  drPage.loadAsync = async () => {};
  const drBox = makeBaseNode('FRAME', seqRef, { x: 0, y: 0, width: 120, height: 48 });
  drBox.setEffectStyleIdAsync = async sid => { drBox.effectStyleId = sid; };
  drPage.appendChild(drBox);
  const effectStyles = [];
  const textStyle = { id: 'ts-1', type: 'TEXT', name: 'Display', fontName: { family: 'Inter', style: 'Bold' }, fontSize: 24, lineHeight: { unit: 'PIXELS', value: 28 }, boundVariables: {} };
  const drFigma = {
    fileKey: 'file-dr',
    showUI() {},
    ui: { postMessage() {} },
    currentPage: drPage,
    createEffectStyle() { const es = { id: `es-${++seqRef.n}`, type: 'EFFECT', name: '', effects: [] }; effectStyles.push(es); return es; },
    getLocalEffectStylesAsync: async () => effectStyles,
    getStyleByIdAsync: async id => (id === 'ts-1' ? textStyle : effectStyles.find(s => s.id === id) || null),
  };
  const drCtx = vm.createContext({ figma: drFigma, __html__: '', DRAFT: { packet_sha256: 'abc12345', instance_sha256: 'def67890', layout_sha256: '0'.repeat(64), layout_pin: 'pin', prepared_target: null, fileKey: 'file-dr', candidate_pins: {}, boundary: 'review', candidates: [] }, SELECTED_PRODUCTION: false });
  vm.runInContext(helperSrc + '\n' + readSrc + '\n' + reviewSrc, drCtx);
  const ownedEffectStyles = [];
  await drCtx.applyDraftEffectStyle(drBox, [{ x: 0, y: 4, blur: 12, spread: 0, color: '#111827', opacity: 0.25 }], new Map(), 'c1.desktop.btn', ownedEffectStyles);
  assert.equal(ownedEffectStyles.length, 1);
  assert.equal(drBox.effectStyleId, ownedEffectStyles[0].id);
  drCtx.writeDraftJSON(drPage, 'draftTextStyles', ['ts-1']);
  drCtx.writeDraftJSON(drPage, 'draftCanonicalBindings', []);
  drCtx.writeDraftJSON(drPage, 'draftNoteFrames', {});
  drCtx.writeDraftJSON(drPage, 'draftPalettes', {});
  drCtx.readNativeSemantics = async () => ({
    schema: 'draftmaru-native-read-v1',
    fileKey: 'file-dr',
    pageId: drPage.id,
    nodes: [{ id: drBox.id, type: 'FRAME', semantic_id: 'c1.desktop.btn', parentId: drPage.id, children: [] }],
    variables: [],
    collections: [],
    styles: [],
  });
  const draftRead = await drCtx.readDraft(drPage);
  assert.equal(draftRead.textStyles.length, 1);
  assert.equal(draftRead.textStyles[0].id, 'ts-1');

  // 2) webApply awaits GridStyle and EffectStyle creation/binding and updates scene hash afterwards
  const wSeq = { n: 0 };
  const wPage = makeBaseNode('PAGE', wSeq);
  wPage.loadAsync = async () => {};
  const wGridStyles = [];
  const wEffectStyles = [];
  const wFigma = {
    currentPage: wPage,
    fileKey: 'file-web',
    mixed: Symbol('mixed'),
    variables: makeVariablesApi(),
    loadFontAsync: async () => {},
    listAvailableFontsAsync: async () => [{ fontName: { family: 'Inter', style: 'Regular' } }],
    createFrame() {
      const f = makeBaseNode('FRAME', wSeq);
      f.setEffectStyleIdAsync = async sid => { f.effectStyleId = sid; };
      f.setGridStyleIdAsync = async sid => { f.gridStyleId = sid; };
      return f;
    },
    createText() {
      const t = makeBaseNode('TEXT', wSeq);
      t.fontName = { family: 'Inter', style: 'Regular' };
      t.fontSize = 16;
      t.characters = '';
      t.getRangeFontName = () => ({ family: 'Inter', style: 'Regular' });
      return t;
    },
    createGridStyle() { const st = { id: `wgs-${++wSeq.n}`, type: 'GRID', name: '', layoutGrids: [] }; wGridStyles.push(st); return st; },
    getLocalGridStylesAsync: async () => wGridStyles,
    createEffectStyle() { const st = { id: `wes-${++wSeq.n}`, type: 'EFFECT', name: '', effects: [] }; wEffectStyles.push(st); return st; },
    getLocalEffectStylesAsync: async () => wEffectStyles,
  };
  const wCtx = vm.createContext({
    setTimeout,
    clearTimeout,
    figma: wFigma,
    nativeEditScope() {},
    nativeEditDiscovery: async () => ({ schema: 'draftmaru-graph-native-discovery-v1', fileKey: 'file-web', pageId: wPage.id, nodes: [], variables: [] }),
  });
  vm.runInContext(helperSrc + '\n' + fs.readFileSync(path.join(ROOT, 'figma-bridge/native_last_read.js'), 'utf8') + '\n' + webSrc, wCtx);
  const plan = {
    file_key: 'file-web',
    page_id: wPage.id,
    web_design: {
      schema: 'draftmaru-web-design-v1',
      graph_id: 'web-grid-effect',
      graph_sha256: 'a'.repeat(64),
      auto_layout_grids: true,
      assets: {},
      web_tokens: {},
      screens: [{
        id: 'WEB-home',
        title: 'Home',
        layout: { width: 1280, height: 800, background: '#ffffff' },
        elements: [{
          id: 'elevated-card',
          kind: 'frame',
          path: [],
          box: { x: 24, y: 24, width: 320, height: 180 },
          paint: {
            backgroundColor: '#ffffff',
            effects: [{ type: 'DROP_SHADOW', x: 0, y: 4, blur: 12, spread: 0, color: '#000000' }],
          },
        }],
      }],
    },
  };
  const applied = await wCtx.webApply(wFigma, plan);
  assert.equal(applied.receipt.screens.length, 1);
  assert.equal(wGridStyles.length, 1);
  assert.equal(wEffectStyles.length, 1);
  const createdFrame = wPage.children.find(n => n.id === applied.receipt.screens[0].frame_id);
  assert.ok(createdFrame);
  assert.equal(createdFrame.gridStyleId, wGridStyles[0].id);
  const cardNode = createdFrame.findOne(n => n.getPluginData('draftmaru-web-element-id') === 'elevated-card');
  assert.ok(cardNode);
  assert.equal(cardNode.effectStyleId, wEffectStyles[0].id);
  const sceneHashKey = vm.runInContext('WEB_SCENE_HASH', wCtx);
  assert.equal(createdFrame.getPluginData(sceneHashKey), wCtx.webSceneHash(createdFrame));
});

function auditImport() {
  const bridgeSrc = combinedBridgeSource(['web_design.js']);
  const seqRef = { n: 0 };
  const page = makeBaseNode('PAGE', seqRef);
  page.loadAsync = async () => {};
  const vars = makeVariablesApi();
  const gridStyles = [];
  const effectStyles = [];
  const textStyles = [];
  const sections = [];
  const figma = {
    fileKey: 'audit-file',
    currentPage: page,
    variables: vars,
    mixed: Symbol('mixed'),
    createSection() { const s = makeBaseNode('SECTION', seqRef); sections.push(s); page.appendChild(s); return s; },
    createComponent: () => {
      const c = makeBaseNode('COMPONENT', seqRef);
      c.createInstance = () => makeBaseNode('INSTANCE', seqRef, { width: c.width, height: c.height, fills: c.fills, getMainComponentAsync: async () => c });
      page.appendChild(c);
      return c;
    },
    createFrame: () => makeBaseNode('FRAME', seqRef),
    createRectangle: () => makeBaseNode('RECTANGLE', seqRef),
    createText: () => {
      const t = makeBaseNode('TEXT', seqRef, { characters: '', fontName: { family: 'Inter', style: 'Regular' }, fontSize: 16 });
      t.setTextStyleIdAsync = async id => { t.textStyleId = id; };
      return t;
    },
    createGridStyle: () => { const s = { id: 'gs:' + (++seqRef.n), type: 'GRID', name: '', layoutGrids: [], remove() {} }; gridStyles.push(s); return s; },
    createEffectStyle: () => { const s = { id: 'es:' + (++seqRef.n), type: 'EFFECT', name: '', effects: [], remove() {} }; effectStyles.push(s); return s; },
    createTextStyle: () => {
      const s = { id: 'ts:' + (++seqRef.n), type: 'TEXT', name: '', fontName: { family: 'Inter', style: 'Regular' }, fontSize: 16, boundVariables: {}, setBoundVariable(k, v) { this.boundVariables[k] = v; }, remove() {} };
      textStyles.push(s);
      return s;
    },
    getLocalGridStylesAsync: async () => gridStyles,
    getLocalEffectStylesAsync: async () => effectStyles,
    getLocalTextStylesAsync: async () => textStyles,
    getLocalPaintStylesAsync: async () => [],
    listAvailableFontsAsync: async () => [{ fontName: { family: 'Inter', style: 'Regular' } }],
    loadFontAsync: async () => {},
    getNodeByIdAsync: async id => page.findOne(n => n.id === id) || null,
  };
  const ctx = vm.createContext({
    NATIVE_EDIT_SHA256: 'a'.repeat(64),
    setTimeout,
    clearTimeout,
    figma,
    nativeEditScope() {},
    nativeEditDiscovery: async () => ({ schema: 'draftmaru-graph-native-discovery-v1', fileKey: 'audit-file', pageId: page.id, nodes: [], variables: [] }),
  });
  vm.runInContext(bridgeSrc, ctx);
  const plan = {
    schema: 'draftmaru-native-edit-plan-v1',
    file_key: 'audit-file',
    page_id: page.id,
    web_design: {
      schema: 'draftmaru-web-design-v1',
      graph_id: 'audit-graph',
      graph_sha256: 'b'.repeat(64),
      auto_layout_grids: true,
      component_library_section: true,
      assets: {},
      web_tokens: { '--brand-bg': { type: 'color', value: '#112233' } },
      screens: [{
        id: 'WEB-audit',
        title: 'Audit',
        layout: { width: 390, height: 844, background: '#ffffff' },
        elements: [{
          id: 'btn',
          kind: 'component',
          componentKey: 'audit-btn',
          name: 'Button',
          path: [],
          box: { x: 20, y: 20, width: 120, height: 40 },
          props: { label: 'Go' },
          paint: { backgroundColor: '#112233' },
        }],
      }],
    },
  };
  return { ctx, figma, page, vars, sections, plan };
}

test('webApply emits resource_audit and section_node_id and re-apply is idempotent', async () => {
  const { ctx, figma, sections, plan } = auditImport();
  const first = await ctx.webApply(figma, plan);
  assert.ok(first.receipt.resource_audit, 'missing resource_audit');
  assert.ok(first.receipt.resource_audit.created.length > 0);
  assert.deepEqual([...first.receipt.resource_audit.mutated_existing], []);
  assert.equal(first.receipt.resource_audit.target_screens_before, 0);
  assert.equal(first.receipt.resource_audit.target_screens_after, 1);
  assert.equal(first.receipt.section_node_id, sections[0].id);

  const second = await ctx.webApply(figma, plan);
  assert.equal(second.receipt.screens[0].reused, true);
  assert.deepEqual([...second.receipt.resource_audit.created], []);
  assert.deepEqual([...second.receipt.resource_audit.mutated_existing], []);
  assert.ok(second.receipt.resource_audit.reused_unchanged.length > 0);
  assert.equal(second.receipt.resource_audit.target_screens_before, 1);
  assert.equal(second.receipt.resource_audit.target_screens_after, 1);
  assert.equal(second.receipt.section_node_id, sections[0].id);
  assert.equal(sections.length, 1);
});

test('the component section keeps one main for the controls of every screen', async () => {
  const { ctx, figma, page, sections, plan } = auditImport();
  const button = plan.web_design.screens[0].elements[0];
  const screen = (id, ...elements) => ({ ...plan.web_design.screens[0], id, elements });
  const home = screen('WEB-home', button, { ...button, id: 'big', box: { ...button.box, height: 400 } }), about = screen('WEB-about', button);
  const apply = (graph_id, screens) => ctx.webApply(figma, { ...plan, web_design: { ...plan.web_design, graph_id, screens } });
  const mains = () => sections[0].children.map(node => node.id);

  const first = await apply('site-a', [home]);
  assert.equal(first.receipt.section_node_id, sections[0].id);
  assert.deepEqual(sections[0].children.map(node => [node.type, node.name]), [['COMPONENT', 'Button'], ['COMPONENT', 'Button']]);
  assert.deepEqual([...first.receipt.screens[0].component_mains].map(row => [row.main_id, row.section_id]), mains().map(id => [id, sections[0].id]));
  assert.ok(sections[0].children.every(node => node.y + node.height < sections[0].height));
  assert.ok(sections[0].y + sections[0].height < 0, 'the section ends above the screens');

  // The other screen of the same graph uses the same main. The user may move the mains.
  sections[0].children[0].y += 5;
  const kept = mains();
  const second = await apply('site-a', [home, about]);
  assert.deepEqual([...second.receipt.screens].map(row => row.reused), [true, false]);
  assert.deepEqual(mains(), kept);

  // Another site adds its mains beside these.
  await apply('site-b', [about]);
  assert.equal(sections.length, 1);
  const row = [...sections[0].children].sort((a, b) => a.x - b.x);
  assert.equal(row.length, 3);
  assert.ok(row.every((node, index) => !index || node.x >= row[index - 1].x + row[index - 1].width));

  // A failed import leaves no main behind.
  const before = [mains(), page.children.map(node => node.id)];
  ctx.nativeEditDiscovery = async () => { throw Error('lost connection'); };
  await assert.rejects(() => apply('site-c', [home]), error => error.message === 'lost connection' && !error.rollback_conflicts.length);
  assert.deepEqual([mains(), page.children.map(node => node.id)], before);

  // A screen that the user changed in the meantime stays, together with its mains.
  ctx.nativeEditDiscovery = async () => { page.children.at(-1).name = 'Mine'; throw Error('lost connection'); };
  await assert.rejects(() => apply('site-c', [about]), /lost connection/);
  assert.equal(page.children.at(-1).name, 'Mine');
  assert.ok(mains().includes(page.children.at(-1).children[0].getPluginData('draftmaru-web-component-main-id')));
});

test('a second web import leaves the variables of the first one as they are', async () => {
  const { ctx, figma, vars, plan } = auditImport();
  const site = (graph_id, tokens) => ({ ...plan, web_design: { ...plan.web_design, graph_id, web_tokens: tokens } });
  const state = () => JSON.stringify([vars.collections.map(c => [c.id, c.name, c.modes]), vars.variables.map(v => [v.id, v.name, v.valuesByMode])]);
  await ctx.webApply(figma, site('site-a', { '--brand-bg': { type: 'color', value: '#112233' }, '--gap': { type: 'dimension', value: 12.1 } }));
  // Figma keeps 32-bit numbers.
  for (const v of vars.variables) for (const [mode, value] of Object.entries(v.valuesByMode)) {
    v.valuesByMode[mode] = typeof value === 'number' ? Math.fround(value) : Object.fromEntries(Object.entries(value).map(([k, n]) => [k, Math.fround(n)]));
  }
  const before = state();

  await ctx.webApply(figma, site('site-a2', { '--brand-bg': { type: 'color', value: '#112233' }, '--gap': { type: 'dimension', value: 12.1 } }));
  assert.equal(state(), before, 'equal variables are used again');

  const other = await ctx.webApply(figma, site('site-b', { '--brand-bg': { type: 'color', value: '#ff0000' } }));
  assert.deepEqual([...other.receipt.resource_audit.mutated_existing], []);
  assert.deepEqual(vars.variables.filter(v => v.name === 'brand/bg').map(v => ctx.nativeRgbToHex(Object.values(v.valuesByMode)[0])), ['#112233', '#FF0000']);
  assert.deepEqual(vars.collections.map(c => c.name), ['Web Tokens', 'Web Tokens (site-b)']);

  await ctx.webApply(figma, site('site-c', { '--brand-bg': { type: 'number', value: 8 } }));
  assert.deepEqual(vars.variables.filter(v => v.name === 'brand/bg').map(v => v.resolvedType), ['COLOR', 'COLOR', 'FLOAT']);

  const kept = state(), createFrame = figma.createFrame;
  figma.createFrame = () => { throw Error('boom'); };
  await assert.rejects(() => ctx.webApply(figma, site('site-d', { '--brand-bg': { type: 'color', value: '#00ff00' }, '--new': { type: 'number', value: 1 } })), /boom/);
  figma.createFrame = createFrame;
  // The mock keeps the variables of a removed collection; Figma does not.
  vars.variables.splice(0, vars.variables.length, ...vars.variables.filter(v => vars.collections.some(c => c.id === v.variableCollectionId)));
  assert.equal(state(), kept);
});
