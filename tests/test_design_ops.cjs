/* Behaviour of runDesignOps: one case per operation, rollback from every point of a batch, idempotence, limits and speed. */
const test = require('node:test');
const assert = require('node:assert/strict');
const {createFakeFigma, differences, runOps, CONTRACT, LIMITS} = require('./helpers/fake_design_figma.cjs');

const RED = {type: 'SOLID', color: {r: 1, g: 0, b: 0}};
const REPEAT = [{type: 'REPEAT', repeatType: 'LINEAR', count: 3, unitType: 'RELATIVE', offset: 1, axis: 'HORIZONTAL'}];
const LINKS = [{trigger: {type: 'ON_CLICK'}, actions: [{type: 'BACK'}]}];
const INTER = {family: 'Inter', style: 'Regular'};

/* A small file with one of everything the operations work on. */
async function world() {
  const fake = createFakeFigma(), {figma, page} = fake, w = {fake, figma, page};
  await figma.loadFontAsync(INTER);
  const put = (name, node, parent, x = 0, y = 0) => { node.name = name; if (parent) parent.appendChild(node); if (x || y) { node.x = x; node.y = y; } w[name] = node.id; return node; };
  const wall = put('wall', figma.createFrame(), page, 40, 60);
  wall.resize(600, 400);
  for (const [index, name] of ['a', 'b', 'c'].entries()) put(name, figma.createRectangle(), wall, 10 + index * 120, 15);
  put('ring', figma.createEllipse(), wall, 10, 200).strokes = [RED];
  const text = put('text', figma.createText(), wall, 200, 200);
  text.characters = 'Buy now, buy later';
  text.name = 'Price';
  text.setRangeFills(0, 3, [RED]);
  const pair = put('pair', figma.group([put('p1', figma.createRectangle(), wall, 300, 10), put('p2', figma.createRectangle(), wall, 420, 30)], wall));
  pair.opacity = 0.5;
  const grid = put('grid', figma.createFrame(), page, 700, 0);
  grid.layoutMode = 'GRID'; grid.gridColumnCount = 3; grid.gridColumnSizes = [{type: 'FIXED', value: 10}, {type: 'FIXED', value: 20}, {type: 'FIXED', value: 30}];
  put('cell', figma.createRectangle(), grid);
  const row = put('row', figma.createFrame(), page, 700, 300);
  row.layoutMode = 'HORIZONTAL'; row.itemSpacing = 8; row.paddingLeft = 12;
  put('r1', figma.createRectangle(), row); put('r2', figma.createRectangle(), row);

  const button = put('button', figma.createComponent(), page, 0, 600);
  const label = put('label', figma.createText(), button);
  label.characters = 'Go';
  w.labelKey = button.addComponentProperty('Label', 'TEXT', 'Go');
  w.iconKey = button.addComponentProperty('Icon', 'BOOLEAN', true);
  label.componentPropertyReferences = {characters: w.labelKey, visible: w.iconKey};
  const badge = put('badge', figma.createComponent(), page, 200, 600);
  put('dot', figma.createEllipse(), badge);
  const off = put('off', figma.createComponent(), page), on = put('on', figma.createComponent(), page);
  off.name = 'State=Off'; on.name = 'State=On';
  put('toggle', figma.combineAsVariants([off, on], page));
  const host = put('host', figma.createComponent(), page, 0, 800);
  put('hostSlot', host.createSlot());
  put('use', button.createInstance(), page, 0, 1000);
  put('nest', figma.createFrame(), page, 0, 1200);
  const outer = put('outer', figma.createComponent(), page, 300, 1200);
  put('inner', button.createInstance(), outer);
  const card = put('card', outer.createInstance(), page, 600, 1200);
  w.cardInner = card.children[0].id;
  const holder = put('holder', host.createInstance(), page, 900, 1200);
  w.liveSlot = holder.children[0].id;
  holder.children[0].appendChild(figma.createRectangle());
  put('one', figma.createComponent(), page, 0, 1500); put('two', figma.createComponent(), page, 150, 1500);

  const style = (word, name) => { const item = figma[`create${word}Style`](); item.name = name; return item; };
  const brand = style('Paint', 'Brand/Primary'); brand.paints = [RED];
  style('Paint', 'Brand/Second'); style('Paint', 'Status/Bad'); style('Text', 'Body'); style('Effect', 'Raised'); style('Grid', 'Columns');
  await figma.getNodeByIdAsync(w.a).then(node => node.setFillStyleIdAsync(brand.id));
  const fade = style('CustomAnimation', 'Enter');
  w.entry = (await fade.addAnimationEntryAsync('figma:fade-in', {direction: 'UP'})).id;
  const theme = figma.variables.createVariableCollection('Theme');
  theme.renameMode(theme.modes[0].modeId, 'Light'); w.dark = theme.addMode('Dark'); w.light = theme.modes[0].modeId; w.theme = theme.id; w.themeKey = theme.key;
  const ink = figma.variables.createVariable('color/ink', theme, 'COLOR'); w.ink = ink.id;
  ink.setValueForMode(w.dark, {r: 1, g: 1, b: 1, a: 1});
  w.gap = figma.variables.createVariable('space/m', theme, 'FLOAT').id;
  const child = theme.extend('Brand B'); w.child = child.id; w.childDark = child.modes[1].modeId;
  ink.setValueForMode(w.childDark, {r: 0, g: 0, b: 1, a: 1});
  const node = async name => figma.getNodeByIdAsync(w[name] || name);
  (await node('b')).applyManualKeyframeTrack({type: 'PROPERTY', name: 'OPACITY'}, {keyframes: [{timelinePosition: 0, value: {type: 'FLOAT', value: 0}}, {timelinePosition: 1, value: {type: 'FLOAT', value: 1}}]});
  w.applied = (await node('c')).applyAnimationStyle('figma:bounce');
  await (await node('a')).addDevResourceAsync('https://example.com/spec', 'Spec');
  w.category = (await figma.annotations.addAnnotationCategoryAsync({label: 'Copy', color: 'red'})).id;
  w.node = node;
  fake.unloadFonts();
  fake.clearUndo();
  return w;
}

const ok = (condition, text) => assert.ok(condition, text);
const names = list => list.map(item => item.name);
const at = async (w, name) => { const box = (await w.node(name)).absoluteBoundingBox; return [Math.round(box.x), Math.round(box.y)]; };
const made = (w, result, name) => w.figma.getNodeByIdAsync(result.refs[name].id);
const paintNames = async w => names(await w.figma.getLocalPaintStylesAsync());

/* name of the operation -> [operations, what must be true afterwards] */
const CASES = {
  create: [w => [
    {op: 'create', as: 'panel', type: 'FRAME', parent: w.wall, index: 0, props: {name: 'Panel', layoutMode: 'VERTICAL', itemSpacing: 6, width: 200, layoutSizingVertical: 'HUG', fills: []}},
    {op: 'create', as: 'title', type: 'TEXT', parent: 'panel', props: {characters: 'Hello', fontName: {family: 'Inter', style: 'Bold'}, fontSize: 20, layoutSizingHorizontal: 'FILL'}},
    {op: 'create', as: 'copy', type: 'INSTANCE', component: w.button, parent: 'panel'},
    {op: 'create', as: 'mark', type: 'SVG', svg: '<svg width="16" height="12"><path d="M0 0"/></svg>', parent: 'panel'},
    {op: 'create', as: 'path', type: 'VECTOR', props: {vectorPaths: [{windingRule: 'NONZERO', data: 'M 0 0 L 90 0'}]}},
    {op: 'create', as: 'along', type: 'TEXT_PATH', vector: 'path', segment: 0, offset: 0, props: {characters: 'Curved'}},
    {op: 'create', as: 'more', type: 'PAGE', props: {name: 'More'}}, {op: 'create', type: 'PAGE_DIVIDER'},
    ...['SECTION', 'COMPONENT', 'RECTANGLE', 'ELLIPSE', 'LINE', 'POLYGON', 'STAR', 'SLICE'].map(type => ({op: 'create', as: 'new-' + type, type})),
  ], async (w, r) => {
    const panel = await made(w, r, 'panel'), title = await made(w, r, 'title');
    assert.equal((await w.node('wall')).children[0].id, panel.id);
    assert.deepEqual(names(panel.children), ['Hello', 'button', 'svg']);
    assert.deepEqual([panel.width, title.width, title.layoutSizingHorizontal, title.textAutoResize, title.fontSize], [200, 200, 'FILL', 'HEIGHT', 20]);
    assert.equal(panel.layoutSizingVertical, 'HUG');
    assert.equal((await made(w, r, 'along')).characters, 'Curved');
    assert.ok(!r.refs.path || (await made(w, r, 'path')) === null);
    for (const type of ['SECTION', 'COMPONENT', 'RECTANGLE', 'ELLIPSE', 'LINE', 'POLYGON', 'STAR', 'SLICE']) assert.equal((await made(w, r, 'new-' + type)).type, type);
    assert.equal(w.figma.root.children.length, 3);
  }],
  set: [w => [{op: 'set', targets: [w.a, w.b], props: {opacity: 0.3, fills: [{type: 'SOLID', color: {$var: 'Theme/color/ink'}}]}, expect: {opacity: 1}}], async w => {
    for (const name of ['a', 'b']) { const node = await w.node(name); assert.equal(node.opacity, 0.3); assert.equal(node.fills[0].boundVariables.color.id, w.ink); }
  }],
  move: [w => [{op: 'move', targets: [w.r2, w.a], parent: w.wall, before: w.c, keepPosition: true}], async w => {
    assert.deepEqual(names((await w.node('wall')).children).slice(0, 4), ['b', 'r2', 'a', 'c']);
    assert.deepEqual(await at(w, 'a'), [50, 75]);
  }],
  clone: [w => [{op: 'clone', target: w.pair, as: 'twin', props: {name: 'Twin', x: 5}}], async (w, r) => {
    const twin = await made(w, r, 'twin'), siblings = names((await w.node('wall')).children);
    assert.equal(twin.children.length, 2);
    assert.equal(twin.x, 5);
    assert.equal(siblings[siblings.indexOf('pair') + 1], 'Twin');
  }],
  delete: [w => [{op: 'delete', targets: [w.a, w.pair]}], async (w, r) => { assert.equal(await w.node('a'), null); assert.equal(await w.node('p1'), null); ok(r.deleted.includes(w.a) && r.deleted.includes(w.pair)); }],
  group: [w => [{op: 'group', targets: [w.a, w.r1], parent: w.wall, as: 'g', props: {name: 'Set'}}], async (w, r) => {
    const group = await made(w, r, 'g');
    assert.deepEqual([group.type, group.name, group.children.length, group.parent.id], ['GROUP', 'Set', 2, w.wall]);
    assert.deepEqual([await at(w, 'a'), await at(w, 'r1')], [[50, 75], [712, 300]]);
  }],
  ungroup: [w => [{op: 'ungroup', target: w.pair}], async (w, r) => { assert.equal(await w.node('pair'), null); assert.equal((await w.node('p1')).parent.id, w.wall); assert.deepEqual(await at(w, 'p2'), [460, 90]); ok(r.deleted.includes(w.pair)); }],
  flatten: [w => [{op: 'flatten', targets: [w.a, w.b], as: 'f'}], async (w, r) => { assert.equal((await made(w, r, 'f')).type, 'VECTOR'); assert.equal((await made(w, r, 'f')).width, 220); assert.equal(await w.node('a'), null); }],
  boolean: [w => [{op: 'boolean', targets: [w.a, w.b], operation: 'SUBTRACT', as: 's'}], async (w, r) => { const node = await made(w, r, 's'); assert.deepEqual([node.type, node.booleanOperation, node.children.length], ['BOOLEAN_OPERATION', 'SUBTRACT', 2]); }],
  'outline-stroke': [w => [{op: 'outline-stroke', target: w.ring, as: 'o', props: {name: 'Outline'}}], async (w, r) => { const node = await made(w, r, 'o'); assert.deepEqual([node.type, node.parent.id, node.name], ['VECTOR', w.wall, 'Outline']); assert.deepEqual((({x, y}) => [x, y])(node.absoluteBoundingBox), [50, 260]); ok(await w.node('ring')); }],
  'transform-group': [w => [{op: 'transform-group', targets: [w.a], modifiers: REPEAT, as: 't'}], async (w, r) => { const node = await made(w, r, 't'); assert.equal(node.type, 'TRANSFORM_GROUP'); assert.equal(node.transformModifiers[0].count, 3); }],
  rescale: [w => [{op: 'rescale', target: w.wall, scale: 0.5}], async w => { const wall = await w.node('wall'); assert.deepEqual([wall.width, wall.height, (await w.node('b')).x], [300, 200, 65]); assert.equal((await w.node('text')).fontSize, 6); }],
  'aspect-lock': [w => [{op: 'aspect-lock', targets: [w.a, w.wall], locked: true}], async w => ok((await w.node('a')).targetAspectRatio && (await w.node('wall')).targetAspectRatio)],
  'reorder-tracks': [w => [{op: 'reorder-tracks', target: w.grid, axis: 'COLUMNS', from: [0], to: 3}], async w => { assert.deepEqual((await w.node('grid')).gridColumnSizes.map(track => track.value), [20, 30, 10]); assert.equal((await w.node('cell')).gridColumnAnchorIndex, 2); }],
  'text-range': [w => [{op: 'text-range', target: w.text, ranges: [{match: 'now', props: {fontName: {family: 'Inter', style: 'Bold'}, fontSize: 18}}, {start: 9, end: 12, props: {textDecoration: 'UNDERLINE', textStyle: null}}]}], async w => {
    const text = await w.node('text');
    assert.deepEqual(text.getStyledTextSegments(['fontSize'], 4, 7).map(row => row.fontSize), [18]);
    assert.equal(text.getStyledTextSegments(['textDecoration'], 9, 12)[0].textDecoration, 'UNDERLINE');
    assert.equal(text.characters, 'Buy now, buy later');
  }],
  'text-edit': [w => [{op: 'text-edit', target: w.text, edits: [{replace: 'now', with: 'today'}, {delete: [9, 20]}, {insert: '!', at: 9}]}], async w => {
    const text = await w.node('text');
    assert.equal(text.characters, 'Buy today!');
    assert.deepEqual(text.getStyledTextSegments(['fills'])[0].characters, 'Buy');
    assert.equal(text.name, 'Price');
  }],
  'component-from': [w => [{op: 'component-from', target: w.nest, as: 'k', props: {description: 'Shell'}}], async (w, r) => { const node = await made(w, r, 'k'); assert.deepEqual([node.type, node.name, node.description, node.y], ['COMPONENT', 'nest', 'Shell', 1200]); }],
  variants: [w => [{op: 'set', target: w.one, props: {name: 'Size=S'}}, {op: 'set', target: w.two, props: {name: 'Size=L'}}, {op: 'variants', targets: [w.one, w.two], as: 'v', props: {name: 'Chip'}, grid: {columns: 1, gap: 10, padding: 20}}], async (w, r) => {
    const set = await made(w, r, 'v'), [first, second] = set.children;
    assert.deepEqual([set.type, set.name, set.width, set.height], ['COMPONENT_SET', 'Chip', 140, 250]);
    assert.deepEqual([[first.x, first.y], [second.x, second.y]], [[20, 20], [20, 130]]);
    assert.deepEqual(set.componentPropertyDefinitions.Size.variantOptions, ['S', 'L']);
  }],
  'prop-add': [w => [{op: 'prop-add', target: w.badge, name: 'Dot', type: 'BOOLEAN', default: true, as: 'dotProp', apply: [{target: w.dot, field: 'visible'}]}, {op: 'prop-add', target: w.badge, name: 'Glyph', type: 'INSTANCE_SWAP', default: w.button}], async (w, r) => {
    const definitions = (await w.node('badge')).componentPropertyDefinitions, key = Object.keys(definitions).find(name => name.startsWith('Dot#'));
    assert.equal(r.refs.dotProp.value, key);
    assert.equal((await w.node('dot')).componentPropertyReferences.visible, key);
    ok(Object.keys(definitions).some(name => name.startsWith('Glyph#')));
  }],
  'prop-edit': [w => [{op: 'prop-edit', target: w.button, name: 'Label', value: {name: 'Caption', defaultValue: 'Start'}}], async w => { const all = (await w.node('button')).componentPropertyDefinitions, key = Object.keys(all).find(name => name.startsWith('Caption#')); assert.equal(all[key].defaultValue, 'Start'); assert.equal((await w.node('label')).componentPropertyReferences.characters, key); }],
  'prop-delete': [w => [{op: 'prop-delete', target: w.button, name: 'Icon'}], async w => ok(!Object.keys((await w.node('button')).componentPropertyDefinitions).some(name => name.startsWith('Icon#')))],
  'instance-swap': [w => [{op: 'instance-swap', target: w.use, component: w.badge}], async w => assert.equal((await (await w.node('use')).getMainComponentAsync()).id, w.badge)],
  'instance-props': [w => [{op: 'instance-props', target: w.use, values: {Label: 'Pay', Icon: false}}], async w => { const use = await w.node('use'); assert.equal(use.children[0].characters, 'Pay'); assert.equal(use.children[0].visible, false); assert.equal(use.componentProperties[w.labelKey].value, 'Pay'); }],
  'instance-detach': [w => [{op: 'instance-detach', target: w.cardInner, as: 'free'}, {op: 'set', target: 'free', props: {name: 'Free'}}, {op: 'set', target: w.card, props: {name: 'Card'}}], async (w, r) => {
    const free = await made(w, r, 'free');
    assert.deepEqual([free.type, free.name, free.parent.type, free.parent.name], ['FRAME', 'Free', 'FRAME', 'Card']);
    assert.equal(await w.node('card'), null);
    ok(r.warnings.some(row => row.code === 'id-changed' && row.target === w.card));
  }],
  'instance-reset': [w => [{op: 'set', target: w.use, props: {opacity: 0.2}}, {op: 'instance-reset', target: w.use}], async w => assert.equal((await w.node('use')).opacity, 1)],
  'slot-create': [w => [{op: 'slot-create', target: w.badge, as: 'slot', props: {name: 'Content'}}], async (w, r) => { const slot = await made(w, r, 'slot'); assert.deepEqual([slot.type, slot.parent.id, slot.name], ['SLOT', w.badge, 'Content']); }],
  'slot-reset': [w => [{op: 'create', type: 'ELLIPSE', parent: w.liveSlot}, {op: 'slot-reset', target: w.liveSlot}], async w => assert.equal((await w.node('liveSlot')).children.length, 0)],
  'page-move': [w => [{op: 'create', type: 'PAGE', as: 'cover', props: {name: 'Cover'}}, {op: 'create', type: 'PAGE', as: 'notes'}, {op: 'page-move', target: 'cover', index: 0}, {op: 'page-move', target: 'page', after: 'notes'}], async (w, {refs}) => {
    assert.deepEqual(w.figma.root.children.map(page => page.id), [refs.cover.id, refs.notes.id, w.page.id]);
  }],
  'style-create': [w => [{op: 'style-create', kind: 'TEXT', name: 'Heading', as: 'h', props: {fontName: {family: 'Inter', style: 'Semi Bold'}, fontSize: 28, bind: {letterSpacing: {$var: 'Theme/space/m'}}}}, {op: 'set', target: w.text, props: {textStyle: {$style: 'h'}}},
    {op: 'style-create', kind: 'PAINT', name: 'Brand/Third', props: {paints: [RED]}}, {op: 'style-create', kind: 'EFFECT', name: 'Glow', props: {effects: [{type: 'LAYER_BLUR', radius: 3}]}}, {op: 'style-create', kind: 'GRID', name: 'Rows'}, {op: 'style-create', kind: 'ANIMATION', name: 'Leave'}], async (w, r) => {
    const text = await w.node('text');
    assert.deepEqual([text.fontSize, text.textStyleId], [28, r.refs.h.id]);
    ok((await paintNames(w)).includes('Brand/Third'));
    assert.equal((await w.figma.getLocalEffectStylesAsync()).at(-1).effects[0].radius, 3);
  }],
  'style-set': [w => [{op: 'style-set', style: 'Brand/Primary', props: {name: 'Brand/Main', paints: [{type: 'SOLID', color: {$var: 'Theme/color/ink'}}], description: 'Main'}}], async w => { const [style] = await w.figma.getLocalPaintStylesAsync(); assert.deepEqual([style.name, style.description], ['Brand/Main', 'Main']); assert.equal((await w.node('a')).fills[0].boundVariables.color.id, w.ink); }],
  'style-delete': [w => [{op: 'style-delete', style: 'Status/Bad'}], async w => assert.deepEqual(await paintNames(w), ['Brand/Primary', 'Brand/Second'])],
  'style-move': [w => [{op: 'style-move', kind: 'PAINT', style: 'Brand/Primary', after: 'Brand/Second'}, {op: 'style-move', kind: 'PAINT', folder: 'Status', after: null}], async w => assert.deepEqual(await paintNames(w), ['Status/Bad', 'Brand/Second', 'Brand/Primary'])],
  'collection-create': [w => [{op: 'collection-create', name: 'Density', as: 'd', modes: ['Cosy', 'Dense'], hidden: true}, {op: 'variable-create', collection: 'd', name: 'pad', type: 'FLOAT', values: {Cosy: 12, Dense: 8}}], async (w, r) => { const item = await w.figma.variables.getVariableCollectionByIdAsync(r.refs.d.id); assert.deepEqual([names(item.modes), item.hiddenFromPublishing, item.variableIds.length], [['Cosy', 'Dense'], true, 1]); }],
  'collection-extend': [w => [{op: 'collection-extend', collection: 'Theme', name: 'Brand C', as: 'x'}], async (w, r) => assert.equal((await w.figma.variables.getVariableCollectionByIdAsync(r.refs.x.id)).parentVariableCollectionId, w.theme)],
  'collection-set': [w => [{op: 'collection-set', collection: 'Theme', name: 'Tokens', hidden: true}, {op: 'set', target: w.b, props: {bind: {opacity: {$var: 'Tokens/space/m'}}}}], async w => assert.equal((await w.figma.variables.getVariableCollectionByIdAsync(w.theme)).name, 'Tokens')],
  'collection-delete': [() => [{op: 'collection-delete', collection: 'Brand B'}], async w => assert.equal(await w.figma.variables.getVariableCollectionByIdAsync(w.child), null)],
  'mode-add': [w => [{op: 'mode-add', collection: 'Theme', name: 'Dim'}, {op: 'variable-set', variable: 'Theme/space/m', values: {Dim: 5}}, {op: 'set', target: w.wall, props: {modes: {Theme: 'Dim'}}}], async w => { const theme = await w.figma.variables.getVariableCollectionByIdAsync(w.theme), dim = theme.modes.find(mode => mode.name === 'Dim'); assert.equal((await w.figma.variables.getVariableByIdAsync(w.gap)).valuesByMode[dim.modeId], 5); assert.equal((await w.node('wall')).explicitVariableModes[w.theme], dim.modeId); }],
  'mode-rename': [() => [{op: 'mode-rename', collection: 'Theme', mode: 'Dark', name: 'Night'}], async w => assert.deepEqual(names((await w.figma.variables.getVariableCollectionByIdAsync(w.theme)).modes), ['Light', 'Night'])],
  'mode-remove': [() => [{op: 'mode-remove', collection: 'Theme', mode: 'Dark'}], async w => assert.deepEqual(names((await w.figma.variables.getVariableCollectionByIdAsync(w.theme)).modes), ['Light'])],
  'variable-create': [w => [{op: 'variable-create', collection: 'Theme', name: 'color/link', type: 'COLOR', as: 'link', values: {Light: {r: 0, g: 0, b: 1}, Dark: {$var: 'Theme/color/ink'}}, scopes: ['TEXT_FILL'], description: 'Links', codeSyntax: {WEB: 'var(--link)'}, hidden: true}, {op: 'set', target: w.text, props: {fills: [{type: 'SOLID', color: {$var: 'link'}}]}}], async (w, r) => {
    const item = await w.figma.variables.getVariableByIdAsync(r.refs.link.id);
    assert.deepEqual([item.scopes, item.description, item.codeSyntax, item.hiddenFromPublishing], [['TEXT_FILL'], 'Links', {WEB: 'var(--link)'}, true]);
    assert.deepEqual(item.valuesByMode[w.dark], {type: 'VARIABLE_ALIAS', id: w.ink});
    assert.equal((await w.node('text')).fills[0].boundVariables.color.id, item.id);
  }],
  'variable-set': [() => [{op: 'variable-set', variable: 'Theme/color/ink', name: 'color/text', values: {'*': {r: 0, g: 0, b: 0, a: 1}}, codeSyntax: {ANDROID: 'ink'}, clearOverrides: ['Brand B/Dark']}], async w => { const item = await w.figma.variables.getVariableByIdAsync(w.ink); assert.equal(item.name, 'color/text'); assert.deepEqual(item.valuesByMode[w.dark], {r: 0, g: 0, b: 0, a: 1}); assert.deepEqual((await w.figma.variables.getVariableCollectionByIdAsync(w.child)).variableOverrides, {}); }],
  'variable-delete': [() => [{op: 'variable-delete', variable: 'Theme/space/m'}], async w => assert.equal(await w.figma.variables.getVariableByIdAsync(w.gap), null)],
  'motion-track': [w => [{op: 'motion-track', targets: [w.a, w.b], field: 'OPACITY', track: {keyframes: [{timelinePosition: 0, value: {type: 'FLOAT', value: 0.5}}]}},
    {op: 'set', target: w.a, props: {transform3d: {type: 'FIXED_ORDER', translateZ: 0, rotateX: 0, rotateY: 0, rotateZ: 0}}},
    {op: 'motion-track', target: w.a, field: 'TRANSFORM_3D_ROTATION_Y', track: {keyframes: [{timelinePosition: 1, value: {type: 'FLOAT', value: 180}}]}}], async w => {
    for (const name of ['a', 'b']) assert.equal((await w.node(name)).manualKeyframeTracks.OPACITY.keyframes[0].value.value, 0.5);
    assert.equal((await w.node('a')).manualKeyframeTracks.TRANSFORM_3D_ROTATION_Y.keyframes[0].value.value, 180);
  }],
  'motion-track-remove': [w => [{op: 'motion-track-remove', target: w.b, field: 'OPACITY'}], async w => assert.deepEqual((await w.node('b')).manualKeyframeTracks, {})],
  'motion-apply': [w => [{op: 'motion-apply', target: w.a, style: 'Fade in', config: {duration: 2}, as: 'm'}, {op: 'motion-apply', target: w.b, style: 'Enter'}], async (w, r) => { const [row] = (await w.node('a')).animationStyles; assert.deepEqual([row.styleId, row.duration, row.id], ['figma:fade-in', 2, r.refs.m.value]); assert.equal((await w.node('b')).animationStyles[0].type, 'CUSTOM'); }],
  'motion-unapply': [w => [{op: 'motion-unapply', target: w.c, id: w.applied}], async w => assert.deepEqual((await w.node('c')).animationStyles, [])],
  'motion-duration': [w => [{op: 'motion-duration', target: w.b, timeline: 0, duration: 3}], async w => assert.equal((await w.node('b')).timelines[0].duration, 3)],
  'motion-entry-add': [() => [{op: 'motion-entry-add', style: 'Enter', animation: 'figma:bounce', as: 'e', props: {}}], async w => assert.deepEqual(names((await w.figma.getLocalCustomAnimationStylesAsync())[0].animationEntries), ['Fade in', 'Bounce'])],
  'motion-entry-remove': [w => [{op: 'motion-entry-remove', style: 'Enter', id: w.entry}], async w => assert.deepEqual((await w.figma.getLocalCustomAnimationStylesAsync())[0].animationEntries, [])],
  'annotation-category': [w => [{op: 'annotation-category', label: 'Motion', color: 'violet', as: 'cat'}, {op: 'annotation-category', category: w.category, label: 'Words', color: 'green'}, {op: 'set', target: w.a, props: {annotations: [{label: 'Slow', categoryId: {$ref: 'cat'}}]}}], async (w, r) => { assert.equal((await w.figma.annotations.getAnnotationCategoryByIdAsync(w.category)).label, 'Words'); assert.equal((await w.node('a')).annotations[0].categoryId, r.refs.cat.id); }],
  'annotation-category-delete': [w => [{op: 'annotation-category-delete', category: w.category}], async w => assert.equal(await w.figma.annotations.getAnnotationCategoryByIdAsync(w.category), null)],
  'dev-resource-add': [w => [{op: 'dev-resource-add', target: w.b, url: 'https://example.com/b', name: 'B'}], async w => assert.equal((await (await w.node('b')).getDevResourcesAsync())[0].name, 'B')],
  'dev-resource-edit': [w => [{op: 'dev-resource-edit', target: w.a, url: 'https://example.com/spec', newUrl: 'https://example.com/new', name: 'New'}], async w => assert.deepEqual((await (await w.node('a')).getDevResourcesAsync()).map(({url, name}) => [url, name]), [['https://example.com/new', 'New']])],
  'dev-resource-delete': [w => [{op: 'dev-resource-delete', target: w.a, url: 'https://example.com/spec'}], async w => assert.deepEqual(await (await w.node('a')).getDevResourcesAsync(), [])],
  'data-set': [w => [{op: 'data-set', target: w.a, namespace: 'acme', key: 'role', value: {kind: 'hero'}}, {op: 'collection-create', name: 'Extra', as: 'extra'}, {op: 'data-set', target: 'extra', namespace: 'acme', key: 'v', value: '2'}], async (w, r) => { assert.equal((await w.node('a')).getSharedPluginData('acme', 'role'), '{"kind":"hero"}'); assert.equal((await w.figma.variables.getVariableCollectionByIdAsync(r.refs.extra.id)).getSharedPluginData('acme', 'v'), '2'); }],
  thumbnail: [w => [{op: 'thumbnail', target: w.wall}], async w => assert.equal((await w.figma.getFileThumbnailNodeAsync()).id, w.wall)],
  'version-save': [() => [{op: 'version-save', title: 'Before', description: 'Safe point'}], async w => assert.deepEqual(w.fake.calls.versions, [{title: 'Before', description: 'Safe point'}])],
  select: [w => [{op: 'select', targets: [w.text], zoom: true, textRange: {start: 0, end: 3}}], async w => { assert.deepEqual(w.page.selection.map(node => node.id), [w.text]); assert.deepEqual(w.fake.calls.zoomed, [[w.text]]); assert.equal(w.page.selectedTextRange.end, 3); }],

  // The fields and values that the cases above do not use: "operation: what is different".
  'create: a component set of a team library': [w => { w.fake.library['d'.repeat(40)] = w.toggle; return [{op: 'create', as: 'i', type: 'INSTANCE', component: 'key:' + 'd'.repeat(40)}]; }, async (w, r) => assert.equal((await (await made(w, r, 'i')).getMainComponentAsync()).id, w.off)],
  'set: a collection mode, then none': [w => [{op: 'set', target: w.wall, props: {modes: {Theme: 'Dark'}}}, {op: 'set', target: w.wall, props: {modes: {Theme: null}}}], async w => assert.deepEqual((await w.node('wall')).explicitVariableModes, {})],
  'clone: at an index': [w => [{op: 'clone', target: w.a, index: 0, as: 'twin'}], async (w, r) => assert.equal((await w.node('wall')).children[0].id, r.refs.twin.id)],
  'group: at an index': [w => [{op: 'group', targets: [w.b, w.c], index: 0, as: 'g'}], async (w, r) => assert.equal((await w.node('wall')).children[0].id, r.refs.g.id)],
  'flatten: into another parent': [w => [{op: 'flatten', targets: [w.a, w.b], parent: w.nest, as: 'n', index: 0, props: {name: 'Flat'}}], async w => assert.deepEqual(names((await w.node('nest')).children), ['Flat'])],
  'transform-group: into another parent': [w => [{op: 'transform-group', targets: [w.a], modifiers: REPEAT, parent: w.nest, as: 'n', index: 0, props: {name: 'Row'}}], async w => assert.deepEqual(names((await w.node('nest')).children), ['Row'])],
  ...Object.fromEntries(['UNION', 'INTERSECT', 'EXCLUDE'].map(operation => [`boolean: ${operation}`, [w => [{op: 'boolean', targets: [w.a, w.b], operation, parent: w.nest, as: 'n', index: 0, props: {name: 'Shape'}}], async w => {
    const [shape] = (await w.node('nest')).children;
    assert.deepEqual([shape.name, shape.booleanOperation, names(shape.children)], ['Shape', operation, ['a', 'b']]);
  }]])),
  'rescale: several layers': [w => [{op: 'rescale', targets: [w.a, w.ring], scale: 2}], async w => assert.deepEqual([(await w.node('a')).width, (await w.node('ring')).width], [200, 200])],
  'aspect-lock: open again': [w => [{op: 'aspect-lock', target: w.a, locked: true}, {op: 'aspect-lock', target: w.a, locked: false}], async w => assert.equal((await w.node('a')).targetAspectRatio, null)],
  'reorder-tracks: rows': [w => [{op: 'set', target: w.cell, props: {gridCell: [0, 1]}}, {op: 'set', target: w.grid, props: {gridRowCount: 2, gridRowSizes: [{type: 'FIXED', value: 10}, {type: 'FIXED', value: 20}]}}, {op: 'reorder-tracks', target: w.grid, axis: 'ROWS', from: [0], to: 2}], async w => {
    assert.deepEqual((await w.node('grid')).gridRowSizes.map(track => track.value), [20, 10]);
    assert.equal((await w.node('cell')).gridRowAnchorIndex, 1);
  }],
  'variants: at an index': [w => [{op: 'set', target: w.one, props: {name: 'Size=S'}}, {op: 'set', target: w.two, props: {name: 'Size=L'}}, {op: 'variants', targets: [w.one, w.two], index: 0, as: 'v'}], async (w, r) => assert.equal(w.page.children[0].id, r.refs.v.id)],
  'prop-add: a slot property with its options': [w => [{op: 'prop-add', target: w.badge, name: 'Body', type: 'SLOT', options: {description: 'Any content'}, ifExists: 'error', as: 'body'}], async (w, r) => {
    const property = (await w.node('badge')).componentPropertyDefinitions[r.refs.body.value];
    assert.deepEqual([property.type, property.description], ['SLOT', 'Any content']);
  }],
  'prop-add: the property that is there': [w => [{op: 'prop-add', target: w.button, name: 'Label', type: 'TEXT', ifExists: 'reuse', as: 'label'}, {op: 'set', target: w.label, props: {name: 'Caption'}}], async (w, r) => {
    assert.equal(r.refs.label.value, w.labelKey);
    assert.equal(Object.keys((await w.node('button')).componentPropertyDefinitions).length, 2);
  }],
  'prop-add: a variant property': [w => [{op: 'prop-add', target: w.toggle, name: 'Size', type: 'VARIANT', default: 'M'}], async w => assert.deepEqual(names((await w.node('toggle')).children), ['State=Off, Size=M', 'State=On, Size=M'])],
  'instance-swap: several instances': [w => [{op: 'instance-swap', targets: [w.use, w.inner], component: w.badge}], async w => { for (const name of ['use', 'inner']) assert.equal((await (await w.node(name)).getMainComponentAsync()).id, w.badge); }],
  'instance-props: several instances': [w => [{op: 'instance-props', targets: [w.use, w.inner], values: {Label: 'Pay'}}], async w => { for (const name of ['use', 'inner']) assert.equal((await w.node(name)).children[0].characters, 'Pay'); }],
  'instance-reset: several instances': [w => [{op: 'set', targets: [w.use, w.inner], props: {opacity: 0.2}}, {op: 'instance-reset', targets: [w.use, w.inner]}], async w => { for (const name of ['use', 'inner']) assert.equal((await w.node(name)).opacity, 1); }],
  'page-move: before a page': [w => [{op: 'create', type: 'PAGE', as: 'cover'}, {op: 'page-move', target: 'cover', before: 'page'}], async (w, {refs}) => assert.deepEqual(w.figma.root.children.map(page => page.id), [refs.cover.id, w.page.id])],
  ...Object.fromEntries([['TEXT', 'Text'], ['EFFECT', 'Effect'], ['GRID', 'Grid'], ['ANIMATION', 'CustomAnimation']].map(([kind, word]) => [`style-move: ${kind}`, [
    () => [{op: 'style-create', kind, name: 'Kit/One', ifExists: 'error'}, {op: 'style-create', kind, name: 'Two'}, {op: 'style-move', kind, style: 'Two', after: null}, {op: 'style-move', kind, folder: 'Kit', after: null}],
    async w => assert.deepEqual(names(await w.figma[`getLocal${word}StylesAsync`]()).slice(0, 2), ['Kit/One', 'Two']),
  ]])),
  'collection-create: a new one, then the one that is there': [() => [{op: 'collection-create', name: 'Density', ifExists: 'error'}, {op: 'collection-create', name: 'Theme', ifExists: 'reuse', as: 'theme'}], async (w, r) => assert.equal(r.refs.theme.id, w.theme)],
  'collection-extend: a new one, then the one that is there': [w => [
    {op: 'collection-extend', collection: 'Theme', name: 'Brand C', ifExists: 'error', as: 'c'}, {op: 'collection-extend', collection: 'Theme', name: 'Brand B', ifExists: 'reuse', as: 'b'}, {op: 'collection-extend', collection: 'Theme', name: 'Brand B', ifExists: 'update', as: 'again'},
  ], async (w, r) => { assert.deepEqual([r.refs.b.id, r.refs.again.id], [w.child, w.child]); assert.notEqual(r.refs.c.id, w.child); }],
  'collection-extend: a collection of a team library': [w => [{op: 'collection-extend', collection: 'key:' + w.themeKey, name: 'Brand K', as: 'k'}], async (w, r) => assert.equal((await w.figma.variables.getVariableCollectionByIdAsync(r.refs.k.id)).parentVariableCollectionId, w.theme)],
  'mode-add: a new one, then the one that is there': [() => [{op: 'mode-add', collection: 'Theme', name: 'Dim', ifExists: 'error'}, {op: 'mode-add', collection: 'Theme', name: 'Dim', ifExists: 'update'}], async w => assert.deepEqual(names((await w.figma.variables.getVariableCollectionByIdAsync(w.theme)).modes), ['Light', 'Dark', 'Dim'])],
  'mode-remove: from a collection and its extension': [() => [{op: 'mode-remove', collection: 'Theme', mode: 'Dark'}, {op: 'mode-remove', collection: 'Brand B', mode: 'Dark'}], async w => assert.deepEqual(names((await w.figma.variables.getVariableCollectionByIdAsync(w.child)).modes), ['Light'])],
  'variable-create: every other type': [() => [
    {op: 'variable-create', collection: 'Theme', name: 'copy/title', type: 'STRING', values: {'*': 'Title'}, ifExists: 'error'}, {op: 'variable-create', collection: 'Theme', name: 'show/icon', type: 'BOOLEAN', values: {'*': true}},
    {op: 'variable-create', collection: 'Theme', name: 'motion/ease', type: 'EASING', values: {'*': {type: 'EASE_OUT'}}}, {op: 'variable-create', collection: 'Theme', name: 'motion/time', type: 'TIMING', values: {'*': 0.3}},
    {op: 'variable-create', collection: 'Theme', name: 'space/m', type: 'FLOAT', ifExists: 'reuse', as: 'gap'},
  ], async (w, r) => {
    const all = await w.figma.variables.getLocalVariablesAsync(), value = name => all.find(item => item.name === name).valuesByMode[w.dark];
    assert.deepEqual(['copy/title', 'show/icon', 'motion/ease', 'motion/time'].map(value), ['Title', true, {type: 'EASE_OUT'}, 0.3]);
    assert.equal(r.refs.gap.id, w.gap);
  }],
  'variable-set: what the variable tells other people': [() => [
    {op: 'variable-set', variable: 'Theme/color/ink', scopes: ['TEXT_FILL'], description: 'Body text', hidden: true, codeSyntax: {WEB: '--ink'}}, {op: 'variable-set', variable: 'Theme/color/ink', codeSyntax: {WEB: null}},
  ], async w => { const ink = await w.figma.variables.getVariableByIdAsync(w.ink); assert.deepEqual([ink.scopes, ink.description, ink.hiddenFromPublishing, ink.codeSyntax], [['TEXT_FILL'], 'Body text', true, {}]); }],
  'motion-track-remove: several layers': [w => [{op: 'motion-track', target: w.a, field: 'OPACITY', track: {keyframes: [{timelinePosition: 0, value: {type: 'FLOAT', value: 0}}]}}, {op: 'motion-track-remove', targets: [w.a, w.b], field: 'OPACITY'}], async w => { for (const name of ['a', 'b']) assert.equal((await w.node(name)).timelines.length, 0); }],
  'motion-apply: several layers': [w => [{op: 'motion-apply', targets: [w.a, w.b], style: 'figma:bounce'}], async w => { for (const name of ['a', 'b']) assert.equal((await w.node(name)).animationStyles.length, 1); }],
  'motion-entry-add: with settings': [() => [{op: 'motion-entry-add', style: 'Enter', animation: 'figma:fade-in', config: {props: {direction: 'UP'}}}], async w => assert.deepEqual((await w.figma.getLocalCustomAnimationStylesAsync())[0].animationEntries[1].props, {direction: 'UP'})],
};

const BROKEN = w => ({op: 'text-edit', target: w.text, edits: [{replace: 'never in the text', with: ''}]});

test('there is a case for every operation of the contract', () => assert.deepEqual([...new Set(Object.keys(CASES).map(name => name.split(':')[0]))].sort(), Object.keys(CONTRACT.ops).sort()));

for (const [name, [ops, verify]] of Object.entries(CASES)) {
  const spec = CONTRACT.ops[name.split(':')[0]];
  test(`${name}: does its work, and a later failure takes it back`, async () => {
    const w = await world(), before = w.fake.serialize();
    // Operations marked "last" run at the end, so the failure is the last one of its kind too: a broken write after all others.
    const count = w.fake.calls.writes, probe = await world();
    const done = await runOps(w.fake, ops(w));
    assert.equal(done.status, 'applied', JSON.stringify([done.failed, done.warnings]));
    assert.deepEqual(done.mismatches, []);
    assert.equal(done.applied, ops(w).length);
    await verify(w, done);
    const used = w.fake.calls.writes - count;
    // The same batch again on a fresh copy, broken at each single write in turn.
    assert.deepEqual(probe.fake.serialize(), before);
    for (let at = 0; at < used; at += 1) {
      const fresh = await world();
      fresh.fake.failAtWrite = fresh.fake.calls.writes + at + 1;
      const failed = await runOps(fresh.fake, ops(fresh));
      // The first write is the receipt that opens the batch, the last one the receipt that closes it.
      if (at === 0) { assert.equal(failed.status, 'rejected'); continue; }
      if (at === used - 1) { assert.deepEqual([failed.status, failed.warnings.map(row => row.code).includes('receipt-failed')], ['applied', true]); continue; }
      assert.equal(failed.status, 'rolled-back', `write ${at} of ${used}: ${JSON.stringify([failed.failed, failed.rollback])}`);
      assert.deepEqual(differences(fresh.fake.serialize(), before), [], `write ${at} of ${used} (${failed.rollback.strategy})`);
    }
    if (spec.last || spec.inverse === 'none') return;
    const late = await world(), back = await runOps(late.fake, [...ops(late), BROKEN(late)]);
    assert.equal(back.status, 'rolled-back', JSON.stringify([back.failed, back.rollback]));
    assert.equal(back.failed.code, 'text-not-found');
    assert.deepEqual(differences(late.fake.serialize(), before), [], back.rollback.strategy);
    if (spec.inverse === 'journal' && !['instance-props', 'instance-swap'].includes(name.split(':')[0])) assert.equal(back.rollback.strategy, 'journal');
  });
}
