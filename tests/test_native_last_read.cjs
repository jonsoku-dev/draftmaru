/* What someone changes while an operation reads the page after its last write must not be reported as applied, and must stay. */
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {execFileSync} = require('node:child_process');
const {loadBridgeContext} = require('./helpers/load_bridge.cjs');
const {createFakeFigma} = require('./helpers/fake_design_figma.cjs');

const ROOT = path.join(__dirname, '..');
const example = name => JSON.parse(fs.readFileSync(path.join(ROOT, 'examples/platform-design', name)));
const FONT = {family: 'Inter', style: 'Regular'};
const solid = {type: 'SOLID', color: {r: 1, g: 1, b: 1}};
const red = {type: 'SOLID', color: {r: 1, g: 0, b: 0}};
const plain = value => JSON.parse(JSON.stringify(value));

async function world() {
  const fake = createFakeFigma({webImport: true, fonts: [FONT, {family: 'Noto Sans KR', style: 'Regular'}]}), {figma, page} = fake;
  figma.fileKey = 'lastread';
  await figma.loadFontAsync(FONT);
  const collections = [], create = figma.variables.createVariableCollection.bind(figma.variables);
  figma.variables.createVariableCollection = name => { const made = create(name); collections.push(made); return made; };
  const h = {fake, figma, page, during: null, collections};
  const context = loadBridgeContext(['native_edit', 'graph_token_sync', 'design_adoption', 'platform_design', 'component_lab', 'native_graph_review', 'native_refactor'], {
    NATIVE_EDIT_PLAN_SCHEMA: 'plan', NATIVE_EDIT_SHA256: 'a'.repeat(64), setTimeout, clearTimeout, requireFullNativeRead: value => value,
    readNativeExpertReadback: async () => ({}),
    readNativeSemantics: async () => { await h.during?.(); return {nodes: [], collections: [], variables: []}; },
  });
  h.run = plan => context.runNativeEdit(figma, {schema: 'plan', file_key: 'lastread', page_id: page.id, ...plan}, 'apply');
  h.frame = (name, parent = page, place = {}) => { const node = figma.createFrame(); parent.appendChild(node); node.name = name; node.resize(200, 100); return Object.assign(node, {fills: [solid], ...place}); };
  return h;
}

function owned(h, adoption = 'owned') {
  const collection = h.figma.variables.createVariableCollection('Tokens');
  collection.addMode('Dark');
  collection.setPluginData('bloomSemanticTokens', JSON.stringify({adoption, pageId: h.page.id, collectionId: collection.id, variables: {}}));
  return collection;
}

/* Each operation: its plan, an edit of what it wrote, what that edit must leave, an edit beside it, and other edits of what it wrote. */
const OPERATIONS = {
  async theme(h) {
    const node = h.frame('Screen'), collection = owned(h), [light, dark] = collection.modes.map(mode => mode.modeId);
    return {plan: {theme: {frame: node.id, collection_id: collection.id, before: null, after: dark}},
      edit: () => node.setExplicitVariableModeForCollection(collection, light), kept: () => assert.equal(node.explicitVariableModes[collection.id], light),
      beside: () => { node.x = 500; node.name = 'Renamed'; }};
  },
  async adoption(h) {
    const tokens = () => h.collections[0];
    const main = h.figma.createComponent();
    h.page.appendChild(main);
    main.resize(100, 40);
    main.fills = [solid];
    return {plan: {adoption: {collection: 'Tokens', modes: ['Light', 'Dark'], tokens: [{name: 'surface', type: 'COLOR', values: {Light: {r: 1, g: 1, b: 1, a: 1}, Dark: {r: 0, g: 0, b: 0, a: 1}}}],
      bindings: [{main: main.id, node: main.id, field: 'backgroundColor', token: 'surface', before: {r: 1, g: 1, b: 1, a: 1}, instances: []}]}},
      edit: () => { main.fills = [red]; }, kept: async () => { assert.deepEqual(plain(main.fills[0].color), red.color); assert.equal((await h.figma.variables.getLocalVariablesAsync()).length, 1); },
      beside: () => { main.x = 300; main.cornerRadius = 4; tokens().addMode('Brand'); },
      also: [async () => (await h.figma.variables.getLocalVariablesAsync())[0].setValueForMode(tokens().modes[0].modeId, red.color)]};
  },
  async prototype(h) {
    const from = h.frame('One'), to = h.frame('Two', h.page, {x: 300}), button = h.frame('Button', from), other = h.frame('Other', from);
    const back = [{trigger: {type: 'ON_CLICK'}, actions: [{type: 'BACK'}]}];
    const click = source => ({frame: from.id, source: source.id, action: 'NAVIGATE', target: to.id, before: []});
    return {plan: {prototype_flow: {key: 'demo', label: 'Demo', start: from.id, frames: [from.id, to.id], actions: [click(button), click(other)]}},
      edit: () => button.setReactionsAsync(back),
      // This operation takes its other clicks back, and its starting point too.
      kept: () => { assert.equal(button.reactions[0].actions[0].type, 'BACK'); assert.deepEqual([other.reactions.length, h.page.flowStartingPoints.length], [0, 0]); },
      undone: true, beside: () => { button.x = 40; to.name = 'Renamed'; }, also: [() => { h.page.flowStartingPoints = []; }]};
  },
  async 'platform review'(h) {
    const data = example('booking.json');
    for (const platform of Object.values(data.platforms)) platform.tokens = {...data.shared.tokens};
    const title = () => h.page.findOne(node => node.type === 'TEXT' && node.fontSize === 28);
    return {plan: {platform_review: {...data, roles: data.shared.roles, note: data.requirement, large: false, sha256: 'v1', structure: 'fixed', approved: null}},
      edit: () => { title().fills = [red]; }, kept: () => assert.ok(h.page.findOne(node => node.type === 'TEXT' && node.fills[0].color.g === 0)),
      beside: () => { h.page.children[0].x -= 900; h.frame('Mine', h.page, {y: 9000}); }, also: [() => { h.page.flowStartingPoints = []; }]};
  },
  async 'component lab'(h) {
    const color = Object.fromEntries(['accent', 'on-accent', 'background-body', 'background-surface', 'text-primary', 'error', 'on-error'].map((name, at) => [name, {$value: `#1020${at}0`}]));
    const size = {'element-sm': {$value: 28}, 'element-md': {$value: 32}, 'element-lg': {$value: 40}};
    const cell = () => h.page.findOne(node => node.name === 'TableCell' && node.type === 'COMPONENT');
    return {plan: {component_lab: {mapping: example('astryx.json'), modes: {Light: {color, size, radius: {element: {$value: 8}}, spacing: {6: {$value: 24}}}}}},
      edit: () => { cell().fills = [red]; }, kept: () => assert.equal(cell().fills[0].color.r, 1),
      beside: () => { h.page.children[0].y -= 900; h.frame('Mine', h.page, {y: 9000}); }, also: [() => { h.page.flowStartingPoints = []; }, () => h.page.findOne(node => node.type === 'COMPONENT_SET').addComponentProperty('Mine', 'BOOLEAN', true)]};
  },
  async 'graph review'(h) {
    const node = (id, kind) => ({id, kind, type: kind, title: id, detail: '', status: 'observed'});
    const board = () => h.page.children.find(child => child.name.startsWith('Draftmaru'));
    return {plan: {graph_review: {source_graph_sha256: 'b'.repeat(64), projection: {id: 'sample', title: 'Sample', nodes: [node('A', 'requirement'), node('B', 'screen')], edges: [{from: 'A', to: 'B', type: 'shows'}]}}},
      edit: () => { board().children[0].characters = 'Mine'; }, kept: () => assert.equal(board().children[0].characters, 'Mine'),
      beside: () => { board().x += 700; }, also: [() => { board().children[0].fontSize = 40; }, () => { board().opacity = 0.5; }, () => board().remove()]};
  },
};
const card = (h, list, at) => { const node = h.frame(`Card ${at}`, list, {x: at * 220}); const text = h.figma.createText(); node.appendChild(text); text.characters = `Title ${at}`; return node; };
const refactor = (h, parts) => ({refactor: {schema: 'draftmaru-native-refactor-v1', readback_sha256: 'c'.repeat(64), variable_promotions: [], component_extractions: [], auto_layout_conversions: [], ...parts}});
Object.assign(OPERATIONS, {
  async 'refactor: variable'(h) {
    const node = h.frame('Box');
    return {plan: refactor(h, {variable_promotions: [{token_name: 'surface', type: 'COLOR', value: {r: 1, g: 1, b: 1, a: 1}, bindings: [{node_id: node.id, field: 'fills', paint_index: 0, before: {r: 1, g: 1, b: 1, a: 1}}]}]}),
      edit: () => { node.fills = [red]; }, kept: async () => assert.deepEqual([plain(node.fills[0].color), (await h.figma.variables.getLocalVariablesAsync()).length], [red.color, 1]),
      beside: () => { node.x = 70; node.cornerRadius = 3; h.collections[0].addMode('Dark'); },
      also: [async () => (await h.figma.variables.getLocalVariablesAsync())[0].setValueForMode(h.collections[0].modes[0].modeId, red.color)]};
  },
  async 'refactor: text style'(h) {
    const text = h.figma.createText();
    h.page.appendChild(text);
    text.characters = 'Hello';
    const promo = {style_name: 'Body', node_ids: [text.id], fontName: FONT, fontSize: text.fontSize};
    return {plan: refactor(h, {text_style_promotions: [promo]}),
      edit: () => { text.fontSize = 31; }, kept: () => assert.equal(text.fontSize, 31),
      beside: () => { text.characters = 'Another'; text.fills = [red]; }};
  },
  async 'refactor: instance'(h) {
    const list = h.frame('List'), [first, second] = [0, 1].map(at => card(h, list, at)), instance = () => list.children.find(node => node.type === 'INSTANCE');
    list.resize(900, 200);
    return {plan: refactor(h, {component_extractions: [{component_name: 'Card', template_node_id: first.id, width: 200, height: 100, instance_targets: [{node_id: second.id, text_overrides: ['Title 1']}]}]}),
      edit: () => { instance().children[0].characters = 'Mine'; }, kept: () => { assert.equal(instance().children[0].characters, 'Mine'); assert.equal(second.visible, false); },
      beside: () => { instance().x += 9; first.fills = [red]; },
      also: [() => { second.visible = true; }, () => { instance().locked = true; }, () => h.page.findOne(node => node.type === 'COMPONENT_SET' || node.type === 'COMPONENT').remove()]};
  },
  async 'refactor: layout'(h) {
    const bar = h.frame('Bar'), layers = [0, 1].map(at => h.frame(`Item ${at}`, bar, {x: at * 210}));
    bar.resize(420, 100);
    return {plan: refactor(h, {auto_layout_conversions: [{frame_id: bar.id, before_layout_mode: 'NONE', direction: 'HORIZONTAL', padding: [0, 0, 0, 0], gap: 10, ordered_children: layers.map(node => node.id)}]}),
      edit: () => { bar.itemSpacing = 44; }, kept: () => assert.deepEqual([bar.layoutMode, bar.itemSpacing], ['HORIZONTAL', 44]),
      beside: () => { layers[0].fills = [red]; h.frame('New', bar); bar.minWidth = 100; }, also: [() => bar.appendChild(layers[0])]};
  },
  async 'refactor: instance in an Auto Layout'(h) {
    const list = h.frame('List'), cards = [0, 1].map(at => card(h, list, at)), instance = () => list.children.find(node => node.type === 'INSTANCE');
    list.layoutMode = 'HORIZONTAL';
    list.primaryAxisSizingMode = 'FIXED';
    list.resize(900, 200);
    for (const node of cards) node.layoutSizingHorizontal = 'FILL';
    return {plan: refactor(h, {component_extractions: [{component_name: 'Card', template_node_id: cards[0].id, width: cards[0].width, height: 100, instance_targets: [{node_id: cards[1].id, text_overrides: ['Title 1']}]}]}),
      edit: () => { instance().fills = [red]; }, kept: () => assert.equal(instance().fills[0].color.g, 0),
      beside: () => { h.frame('New', list); list.resize(1200, 200); h.page.appendChild(instance()); }};
  },
  async 'refactor: grid'(h) {
    const board = h.frame('Board'), layers = [0, 1, 2, 3].map(at => h.frame(`Cell ${at}`, board, {x: at % 2 * 210, y: Math.floor(at / 2) * 110}));
    board.resize(410, 210);
    return {plan: refactor(h, {auto_layout_conversions: [{frame_id: board.id, before_layout_mode: 'NONE', direction: 'GRID', grid_columns: 2, grid_rows: 2, padding: [0, 0, 0, 0], column_gap: 10, row_gap: 10,
      grid_column_sizes: [{type: 'FIXED', value: 200}, {type: 'FIXED', value: 200}], ordered_children: layers.map(node => node.id)}]}),
      edit: () => { board.gridColumnGap = 33; }, kept: () => assert.equal(board.gridColumnGap, 33),
      beside: () => { layers[0].fills = [red]; }, also: [() => { board.gridColumnSizes = [{type: 'FIXED', value: 120}, {type: 'FIXED', value: 200}]; }]};
  },
  async 'refactor: effect and grid styles'(h) {
    const shadow = {type: 'DROP_SHADOW', visible: true, blendMode: 'NORMAL', color: {r: 0, g: 0, b: 0, a: 0.25}, offset: {x: 0, y: 2}, radius: 4, spread: 0};
    const grid = {pattern: 'GRID', sectionSize: 8, visible: true, color: {r: 1, g: 0, b: 0, a: 0.1}}, node = h.frame('Box', h.page, {effects: [shadow], layoutGrids: [grid]});
    return {plan: refactor(h, {effect_style_promotions: [{style_name: 'Shadow', effects: [shadow], node_ids: [node.id]}], grid_style_promotions: [{style_name: 'Grid', layoutGrids: [grid], node_ids: [node.id]}]}),
      edit: () => { node.effects = []; }, kept: () => assert.equal(node.effects.length, 0),
      beside: () => { node.fills = [red]; }, also: [() => { node.layoutGrids = []; }]};
  },
});

const readbacks = [];
async function conflicts(h, plan, {undone = false, cause = /$/} = {}) {
  let found;
  await assert.rejects(() => h.run(plan), error => {
    assert.match(error.message, /changed while Draftmaru read the page after its last write/);
    assert.match(error.message, cause);
    assert.match(error.message, undone ? /last write\.$/ : /before another edit\.$|The run also failed: \w/);
    assert.equal(/nothing was undone/.test(error.message), !undone);
    const {status, native_edit, rollback_conflicts} = error.readback;
    assert.deepEqual([status, native_edit.applied], ['rollback-conflict', undone ? false : null]);
    assert.ok(rollback_conflicts.length && rollback_conflicts.every(row => row.node_id || row.variable_id));
    assert.deepEqual(plain(error.rollback_conflicts), plain(rollback_conflicts));
    readbacks.push(error.readback);
    found = error;
    return true;
  });
  return found;
}

for (const [name, setup] of Object.entries(OPERATIONS)) {
  test(`${name}: an edit of someone else during the last read is kept and reported`, async () => {
    const h = await world(), {plan, edit, kept, undone} = await setup(h);
    h.during = edit;
    await conflicts(h, plan, {undone});
    await kept();
    for (const at of (await setup(await world())).also?.keys() || []) {
      const other = await world(), {plan: again, also} = await setup(other);
      other.during = also[at];
      await conflicts(other, again, {undone});
    }
  });
  test(`${name}: an edit beside the written values does not count`, async () => {
    const h = await world(), {plan, beside} = await setup(h);
    h.during = beside;
    assert.equal((await h.run(plan)).native_edit.applied, true);
  });
}

test('a layer that is deleted during the last read is reported, and the rest of a refactor stays', async () => {
  const h = await world(), nodes = [h.frame('One'), h.frame('Two', h.page, {x: 300})];
  h.during = () => nodes[0].remove();
  await assert.rejects(() => h.run(refactor(h, {variable_promotions: [{token_name: 'surface', type: 'COLOR', value: {r: 1, g: 1, b: 1, a: 1}, bindings: nodes.map(node => ({node_id: node.id, field: 'fills', before: {r: 1, g: 1, b: 1, a: 1}}))}]})),
    error => { assert.deepEqual(plain(error.rollback_conflicts.map(row => [row.name, row.observed])), [['One', null]]); return true; });
  assert.ok(nodes[1].fills[0].boundVariables.color);
});

test('a graph board that was drawn is not reported as rolled back when the page cannot be read after it', async () => {
  const h = await world(), {plan} = await OPERATIONS['graph review'](h);
  h.during = () => { throw Error('No reading'); };
  await assert.rejects(() => h.run(plan), error => { assert.match(error.message, /No reading/); assert.equal(error.readback.status, 'rollback-conflict'); return true; });
  assert.equal(h.page.children.length, 1);
});

test('a refactor names the failure of the last read too, keeps its result, and goes back only when nobody edited', async () => {
  for (const edited of [true, false]) {
    const h = await world(), {plan, edit} = await OPERATIONS['refactor: instance'](h);
    h.during = () => { if (edited) edit(); throw Error('No reading'); };
    if (edited) assert.equal((await conflicts(h, plan, {cause: /The run also failed: No reading/})).readback.refactor.instances.length, 1);
    else await assert.rejects(() => h.run(plan), /^Error: No reading/);
    assert.equal(h.page.findAll(node => node.type === 'INSTANCE').length, edited ? 1 : 0);
  }
});

test('the values of a reused variable are not part of a refactor', async () => {
  const h = await world(), {plan} = await OPERATIONS['refactor: variable'](h);
  const tokens = h.figma.variables.createVariableCollection('Refactored Tokens'), surface = h.figma.variables.createVariable('surface', tokens, 'COLOR'), dark = tokens.addMode('Dark');
  surface.setValueForMode(tokens.modes[0].modeId, solid.color);
  h.during = () => { for (const mode of [dark, tokens.modes[0].modeId]) surface.setValueForMode(mode, red.color); };
  assert.equal((await h.run(plan)).native_edit.applied, true);
  assert.equal(h.collections.length, 1);
});

test('a value from a style or a variable that was there before is not part of a refactor', async () => {
  const h = await world(), {plan} = await OPERATIONS['refactor: instance'](h), texts = h.page.findAll(node => node.type === 'TEXT');
  const type = h.figma.createTextStyle(), paint = h.figma.createPaintStyle(), tokens = h.figma.variables.createVariableCollection('Mine'), gap = h.figma.variables.createVariable('gap', tokens, 'FLOAT');
  await type.setFontNameAsync?.(FONT);
  Object.assign(type, {name: 'Title', fontSize: 16});
  Object.assign(paint, {name: 'Paper', paints: [solid]});
  for (const text of texts) { await text.setTextStyleIdAsync(type.id); await text.setFillStyleIdAsync(paint.id); }
  for (const text of texts) { await text.parent.setFillStyleIdAsync(paint.id); text.parent.setBoundVariable('opacity', gap); }
  h.during = () => { type.fontSize = 18; paint.paints = [red]; };
  assert.equal((await h.run(plan)).native_edit.applied, true);

  // Figma keeps these links under other names than the value that the layer shows.
  for (const [field, link, type, before, after] of [['cornerRadius', 'topLeftRadius', 'FLOAT', 4, 12], ['strokeWeight', 'strokeTopWeight', 'FLOAT', 2, 5], ['fontFamily', 'fontFamily', 'STRING', FONT.family, 'Noto Sans KR']]) {
    const h = await world(), {plan} = await OPERATIONS['refactor: instance'](h), tokens = h.figma.variables.createVariableCollection('Mine'), token = h.figma.variables.createVariable(field, tokens, type);
    // The simulated Figma does not pass a new value on to the layers, so each layer is linked again.
    const show = (value, nodes) => { token.setValueForMode(tokens.defaultModeId, value); for (const node of nodes) node.setBoundVariable(field, token); };
    await h.figma.loadFontAsync({family: 'Noto Sans KR', style: 'Regular'});
    show(before, h.page.findAll(node => node.type === 'TEXT').map(text => field === 'fontFamily' ? text : text.parent));
    h.during = () => show(after, h.page.findAll(node => node.boundVariables?.[link]));
    assert.equal((await h.run(plan)).native_edit.applied, true, field);
  }
});

test('the prototype flow takes back only its own starting point', async () => {
  for (const renamed of [false, true]) {
    const h = await world(), {plan, edit} = await OPERATIONS.prototype(h), other = h.frame('Mine', h.page, {y: 900});
    const start = plan.prototype_flow.start, names = () => plain(h.page.flowStartingPoints).map(row => row.name);
    h.page.flowStartingPoints = [{nodeId: other.id, name: 'Mine'}];
    h.during = async () => {
      await edit();
      if (renamed) h.page.flowStartingPoints = h.page.flowStartingPoints.map(row => row.nodeId === start ? {...row, name: 'My start'} : row);
    };
    await conflicts(h, plan, {undone: true});
    assert.deepEqual(names(), renamed ? ['Mine', 'My start'] : ['Mine']);
  }
  const h = await world(), {plan, edit} = await OPERATIONS.prototype(h);
  h.page.flowStartingPoints = [{nodeId: plan.prototype_flow.start, name: 'Before'}];
  h.during = edit;
  await conflicts(h, plan, {undone: true});
  assert.deepEqual(plain(h.page.flowStartingPoints).map(row => row.name), ['Before']);

  const again = await world(), repeat = await OPERATIONS.prototype(again);
  await again.run(repeat.plan);
  again.page.flowStartingPoints = [];
  again.during = repeat.edit;
  await conflicts(again, repeat.plan, {undone: true});
  assert.equal(again.page.flowStartingPoints.length, 0);
});

test('a repeated or a recovering prototype flow reports what it cannot confirm without claiming a way back', async () => {
  const h = await world(), {plan, edit} = await OPERATIONS.prototype(h);
  await h.run(plan);
  h.during = edit;
  await assert.rejects(() => h.run(plan), error => { assert.deepEqual([error.readback.status, error.readback.native_edit.applied], ['rollback-conflict', null]); return true; });
  const [orphan] = plan.prototype_flow.actions, node = await h.figma.getNodeByIdAsync(orphan.source), was = plain(node.reactions).map(({trigger, actions}) => ({trigger, actions}));
  node.setPluginData('flowClickOwner', '');
  await node.setReactionsAsync([{trigger: {type: 'ON_CLICK'}, actions: [{type: 'NODE', destinationId: orphan.target, navigation: 'NAVIGATE', transition: null}]}]);
  h.during = () => node.setReactionsAsync(was);
  await assert.rejects(() => h.run({prototype_flow: {...plan.prototype_flow, actions: [orphan], recovery: {observed: plain(node.reactions)}}}),
    error => { assert.match(error.message, /changed while Draftmaru/); assert.equal(error.readback.native_edit.applied, null); return true; });
  assert.equal(node.reactions[0].actions[0].type, 'BACK');
});

test('an update of a platform review watches its values', async () => {
  for (const edited of [true, false]) {
    const h = await world(), {plan} = await OPERATIONS['platform review'](h);
    const first = await h.run(plan), next = plain(plan), title = h.page.findOne(node => node.type === 'TEXT' && node.fontSize === 28);
    Object.assign(next.platform_review, {approved: 'v1', sha256: 'v2'});
    next.platform_review.large = true;
    const field = first.platform_review.fields.find(row => row.role === 'amount' && row.platform === 'web');
    h.during = async () => { if (edited) (await h.figma.getNodeByIdAsync(field.id)).fontSize = 11; else { title.x += 1; (await h.figma.getNodeByIdAsync(first.platform_review.fields.find(row => row.role !== 'amount').id)).fills = [red]; } };
    if (edited) await conflicts(h, next);
    else assert.equal((await h.run(next)).native_edit.applied, true);
  }
});

test('a repeated component lab does not watch the layers that a person added', async () => {
  const h = await world(), {plan} = await OPERATIONS['component lab'](h);
  await h.run(plan);
  const mine = h.frame('Mine', h.page.children[0]);
  h.during = () => { mine.x += 5; };
  assert.equal((await h.run(plan)).native_edit.applied, true);
});

test('a web import that fails before its last write keeps the variables and styles of a frame that a person edited', async () => {
  const importing = async edit => {
    const {figma, page} = createFakeFigma({webImport: true, fonts: [FONT, {family: 'Inter', style: 'Medium'}]});
    figma.fileKey = 'lastread';
    const context = loadBridgeContext(['web_design'], {figma, NATIVE_EDIT_SHA256: 'a'.repeat(64), nativeEditScope: () => {}, nativeEditDiscovery: async () => ({}), setTimeout, clearTimeout});
    const text = (characters, y) => ({id: `text-${y}`, kind: 'text', path: [], box: {x: 20, y, width: 200, height: 24}, text: {characters, fontFamily: 'Inter', fontSize: 16, fontWeight: 400, lineHeight: 24, color: '#111111'}});
    const tab = (id, y) => ({id, kind: 'frame', path: [], box: {x: 20, y, width: 200, height: 40}, paint: {background: '#eeeeee'}});
    const screens = [1, 2].map(at => ({id: `WEB-tabs-${at}`, title: `Tab ${at}`, layout: {width: 390, height: 400, background: '#ffffff'}, elements: [tab('tab-a', 100), tab('tab-b', 160), text(`State ${at}`, 20)]}));
    const click = (from, to, control) => ({id: `edge-${from}`, from: `tab-${from}`, to: `tab-${to}`, trigger: 'click', controlElementId: control, observed: true, evidence: {path: 'a.png', sha256: 'd'.repeat(64)}});
    const web_design = {schema: 'draftmaru-web-design-v1', graph_id: 'kept', graph_sha256: 'a'.repeat(64), assets: {}, web_tokens: {'--ink': {type: 'color', value: '#111111'}}, screens,
      tabs: {frameKey: 'tabs', initialState: 'tab-1', states: screens.map((screen, index) => ({id: `tab-${index + 1}`, screenId: screen.id, index, label: `Tab ${index + 1}`, contentSha256: String(index).repeat(64), capture: {path: 's.png', sha256: 'c'.repeat(64)}})),
        transitions: [click(1, 2, 'tab-b'), click(2, 1, 'tab-a')]}};
    const frames = () => page.children.filter(node => node.type === 'FRAME' && node.getPluginData('draftmaru-web-design-id'));
    const create = figma.createFrame;
    figma.createFrame = () => {
      if (frames().length === 2 && frames()[1].getPluginData('draftmaru-web-scene-fingerprint')) { edit?.(frames()[0]); throw Error('boom'); }
      return create();
    };
    const count = async () => [frames().length, (await figma.getLocalTextStylesAsync()).length > 0, (await figma.variables.getLocalVariablesAsync()).length > 0];
    await assert.rejects(context.webApply(figma, {schema: 'plan', file_key: 'lastread', page_id: page.id, web_design}), /boom/);
    return {frames, count: await count()};
  };
  const kept = await importing(frame => { frame.name = 'Mine'; });
  assert.deepEqual(kept.count, [1, true, true]);
  assert.equal(kept.frames()[0].name, 'Mine');
  assert.ok(kept.frames()[0].findAll(node => node.type === 'TEXT').every(node => node.textStyleId));
  assert.deepEqual((await importing()).count, [0, false, false]);
});

test('the operation detail can show every one of these conflicts', () => {
  assert.ok(readbacks.length > 20);
  const read = "import json, sys; sys.path.insert(0, 'tools'); from figma_control import conflict_detail; [conflict_detail(row) for row in json.load(sys.stdin)]";
  execFileSync('python3', ['-B', '-c', read], {cwd: ROOT, input: JSON.stringify(readbacks), stdio: ['pipe', 'pipe', 'inherit']});
});
