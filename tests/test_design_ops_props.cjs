/* Every property of the design-ops contract, on every node type it names, is applied, read back and rolled back by the journal alone. */
const test = require('node:test');
const assert = require('node:assert/strict');
const {createFakeFigma, differences, runOps, CONTRACT} = require('./helpers/fake_design_figma.cjs');

const RED = {type: 'SOLID', color: {r: 1, g: 0, b: 0}};
const PNG = Buffer.from([0x89, 0x50, 0x4e, 0x47, 13, 10, 26, 10]).toString('base64');
const TYPES = [...new Set(Object.values(CONTRACT.props).flatMap(spec => spec.on))].sort();

/* One node of the wanted type inside a parent with the wanted layout, plus the styles, variables and neighbours that values refer to. */
async function scene(type, layout) {
  const fake = createFakeFigma(), {figma, page} = fake;
  await figma.loadFontAsync({family: 'Inter', style: 'Regular'});
  const wall = figma.createFrame();
  wall.name = 'Wall'; wall.resize(400, 300); wall.x = 50; wall.y = 20;
  const other = figma.createRectangle();
  wall.appendChild(other);
  let node;
  if (type === 'PAGE') node = page;
  else if (type === 'GROUP') { const a = figma.createRectangle(); wall.appendChild(a); node = figma.group([a], wall); }
  else if (type === 'TRANSFORM_GROUP') { const a = figma.createRectangle(); wall.appendChild(a); node = figma.transformGroup([a], wall, 1, [{type: 'REPEAT', repeatType: 'LINEAR', count: 2, unitType: 'RELATIVE', offset: 1, axis: 'HORIZONTAL'}]); }
  else if (type === 'BOOLEAN_OPERATION') { const a = figma.createRectangle(), b = figma.createEllipse(); wall.appendChild(a); wall.appendChild(b); node = figma.union([a, b], wall); }
  else if (type === 'COMPONENT_SET') { const a = figma.createComponent(), b = figma.createComponent(); a.name = 'State=Off'; b.name = 'State=On'; node = figma.combineAsVariants([a, b], page); }
  else if (type === 'INSTANCE') { const main = figma.createComponent(), inner = figma.createRectangle(); main.appendChild(inner); node = main.createInstance(); }
  else if (type === 'SLOT') { const main = figma.createComponent(); node = main.createSlot(); if (layout === 'flow') main.layoutMode = 'HORIZONTAL'; if (layout === 'grid') { main.layoutMode = 'GRID'; main.gridRowCount = 3; main.gridColumnCount = 3; main.resize(400, 300); } }
  else if (type === 'TEXT_PATH') { const path = figma.createVector(); path.vectorPaths = [{windingRule: 'NONZERO', data: 'M 0 0 L 80 40'}]; node = figma.createTextPath(path, 0, 0); node.characters = 'Along'; }
  else node = figma[{TEXT: 'createText', RECTANGLE: 'createRectangle', ELLIPSE: 'createEllipse', LINE: 'createLine', POLYGON: 'createPolygon', STAR: 'createStar', VECTOR: 'createVector', SLICE: 'createSlice', FRAME: 'createFrame', SECTION: 'createSection', COMPONENT: 'createComponent'}[type]]();
  if (type === 'TEXT') node.characters = 'Hello world';
  if (type === 'VECTOR') node.vectorPaths = [{windingRule: 'NONZERO', data: 'M 0 0 L 80 40 L 0 40 Z'}];
  if (type !== 'PAGE' && type !== 'SECTION' && type !== 'SLOT' && node.parent.id !== wall.id) wall.appendChild(node);
  if (['FRAME', 'COMPONENT', 'SLOT'].includes(type)) {
    const child = figma.createRectangle(), stretched = figma.createRectangle();
    node.appendChild(child); node.appendChild(stretched);
    child.x = 7; child.y = 9; child.resize(20, 20);
    stretched.x = 40; stretched.constraints = {horizontal: 'STRETCH', vertical: 'MAX'};
    node.resize(120, 80);
  }
  if (type !== 'PAGE' && type !== 'SLOT' && type !== 'SECTION') {
    if (layout === 'flow') { wall.layoutMode = 'HORIZONTAL'; wall.itemSpacing = 10; wall.primaryAxisSizingMode; wall.resize(400, 300); }
    if (layout === 'grid') { wall.layoutMode = 'GRID'; wall.gridRowCount = 3; wall.gridColumnCount = 3; wall.resize(400, 300); }
  }
  const collection = figma.variables.createVariableCollection('Theme'), dark = collection.addMode('Dark');
  const make = (name, kind, value) => { const item = figma.variables.createVariable(name, collection, kind); item.setValueForMode(collection.defaultModeId, value); return item; };
  make('color/accent', 'COLOR', {r: 0, g: 0, b: 1, a: 1}); make('size/m', 'FLOAT', 24); make('flag/on', 'BOOLEAN', true); make('copy/title', 'STRING', 'Bound'); make('font/family', 'STRING', 'Inter'); make('font/style', 'STRING', 'Regular');
  for (const word of ['Paint', 'Text', 'Effect', 'Grid']) figma[`create${word}Style`]().name = `Kit/${word}`;
  (await figma.getLocalPaintStylesAsync())[0].paints = [RED];
  fake.unloadFonts();
  fake.clearUndo();
  return {fake, node, id: node.id === page.id ? 'page' : node.id, wall, other, dark, collection};
}

const CASES = {
  name: 'Renamed', characters: 'Changed text', fontName: {family: 'Inter', style: 'Bold'}, lineHeight: {unit: 'PIXELS', value: 20}, letterSpacing: {unit: 'PERCENT', value: 4},
  gridRowCount: 4, gridColumnCount: 5, gridRowSizes: [{type: 'FIXED', value: 40}, {type: 'FLEX', value: 1}], gridColumnSizes: [{type: 'FLEX', value: 1}, {type: 'FIXED', value: 30}],
  opacity: 0.4, innerRadius: 0.5, pointCount: 6, cornerSmoothing: 0.6, layoutGrow: 1, gridCell: [2, 2], gridRowSpan: 2, gridColumnSpan: 2, scaleFactor: 2, rotation: 30,
  constraints: {horizontal: 'MAX', vertical: 'CENTER'}, relativeTransform: [[1, 0, 33], [0, 1, 44]],
  fills: [RED, {type: 'GRADIENT_LINEAR', gradientStops: [{position: 0, color: {$var: 'Theme/color/accent'}}, {position: 1, color: {r: 1, g: 1, b: 1, a: 0}}]}],
  strokes: [{type: 'SOLID', color: {$var: 'Theme/color/accent'}, opacity: 0.5}], backgrounds: [RED], prototypeBackgrounds: [RED],
  effects: [{type: 'DROP_SHADOW', color: {$var: 'Theme/color/accent'}, offset: {x: 0, y: {$var: 'Theme/size/m'}}, radius: 8}, {type: 'LAYER_BLUR', radius: 4}],
  layoutGrids: [{pattern: 'COLUMNS', alignment: 'STRETCH', count: 12, gutterSize: {$var: 'Theme/size/m'}, offset: 16}],
  textStyle: {$style: 'Kit/Text'}, fillStyle: {$style: 'Kit/Paint'}, strokeStyle: {$style: 'Kit/Paint'}, effectStyle: {$style: 'Kit/Effect'}, gridStyle: {$style: 'Kit/Grid'},
  annotations: [{labelMarkdown: '**Note**', properties: [{type: 'width'}]}], arcData: {startingAngle: 0, endingAngle: 3, innerRadius: 0.5}, dashPattern: [4, 2],
  complexStrokeProperties: {type: 'BRUSH', brushType: 'STRETCH', brushName: 'HEIST', direction: 'FORWARD'}, variableWidthStrokeProperties: {widthProfile: 'WEDGE'},
  devStatus: {type: 'READY_FOR_DEV', description: 'Ship it'}, documentationLinks: [{uri: 'https://example.com/docs'}], exportSettings: [{format: 'PNG', constraint: {type: 'SCALE', value: 2}, suffix: '@2x'}],
  guides: [{axis: 'X', offset: 10}], hyperlink: {type: 'URL', value: 'https://example.com'}, handleMirroring: 'ANGLE', strokeCap: 'ROUND', strokeJoin: 'BEVEL', scene3d: {perspective: 800, preserve3d: true},
  textDecorationColor: {value: RED}, textDecorationOffset: {unit: 'PIXELS', value: 2}, textDecorationThickness: {unit: 'PIXELS', value: 1}, textPathStartData: {segment: 0, position: 0.5},
  transform3d: {type: 'FIXED_ORDER', translateZ: 0, rotateX: 10, rotateY: 0, rotateZ: 0}, transformOrigin: {x: {unit: 'PERCENT', value: 0}, y: {unit: 'PERCENT', value: 0}},
  transformModifiers: [{type: 'REPEAT', repeatType: 'LINEAR', count: 5, unitType: 'RELATIVE', offset: 1, axis: 'VERTICAL'}],
  vectorNetwork: {vertices: [{x: 0, y: 0}, {x: 30, y: 10}], segments: [{start: 0, end: 1}], regions: []}, vectorPaths: [{windingRule: 'NONZERO', data: 'M 0 0 L 12 12'}],
  modes: {Theme: 'Dark'},
};
const FLOW_CHILD = ['layoutPositioning', 'layoutSizingHorizontal', 'layoutSizingVertical', 'layoutGrow', 'layoutAlign', 'minWidth', 'maxWidth', 'minHeight', 'maxHeight'];
const GRID_CHILD = ['gridCell', 'gridRowSpan', 'gridColumnSpan', 'gridChildHorizontalAlign', 'gridChildVerticalAlign'];

function layoutFor(name) { return FLOW_CHILD.includes(name) ? 'flow' : GRID_CHILD.includes(name) ? 'grid' : 'none'; }

/* Properties that only mean something together with another one. */
function propsFor(name, type, value, s) {
  if (type === 'SLOT' && value === 'GRID') return null;
  if (name === 'layoutWrap' && value === 'WRAP') return {layoutMode: 'HORIZONTAL', layoutWrap: value};
  if (name === 'counterAxisAlignItems') return {layoutMode: 'HORIZONTAL', counterAxisAlignItems: value};
  if (/^grid(Row|Column)(Count|Sizes)$/.test(name)) return {layoutMode: 'GRID', [name]: value};
  if (/^(min|max)(Width|Height)$|^layoutPositioning$|^layoutSizing/.test(name) && (type === 'SLOT' || type === 'SECTION')) return value === 'FILL' || value === 'ABSOLUTE' ? null : {layoutMode: 'VERTICAL', [name]: value};
  if (name.startsWith('layoutSizing') && value === 'HUG' && type !== 'TEXT') return CONTRACT.props.layoutMode.on.includes(type) ? {layoutMode: 'VERTICAL', [name]: value} : null;
  if (name === 'reactions') return {reactions: [{trigger: {type: 'ON_CLICK'}, actions: [{type: 'NODE', destinationId: s.wall.id, navigation: 'NAVIGATE', transition: null}, {type: 'SET_VARIABLE_MODE', variableCollectionId: {$ref: 'Theme'}, variableModeId: 'Dark'}]}]};
  if (name === 'flowStartingPoints') return {flowStartingPoints: [{nodeId: s.wall.id, name: 'Start'}]};
  if (/^textDecoration./.test(name) && value !== null) return {textDecoration: 'UNDERLINE', [name]: value};
  if (name === 'maxLines' && value !== null) return {textAutoResize: 'HEIGHT', textTruncation: 'ENDING', maxLines: value};
  return {[name]: value};
}

function sample(name) {
  if (Object.hasOwn(CASES, name)) return [CASES[name]];
  const spec = CONTRACT.props[name];
  if (spec.value === 'enum') return spec.enum;
  if (spec.value === 'boolean') return [true, false];
  if (spec.value === 'number') return [17];
  if (spec.value === 'string') return ['Some text'];
  return [null];
}

const covers = (wanted, actual) => wanted === null ? actual === null || actual === '' : typeof wanted === 'number' ? Math.abs(wanted - actual) < 1e-3
  : typeof wanted !== 'object' ? wanted === actual : actual !== null && typeof actual === 'object' && Object.keys(wanted).every(key => covers(wanted[key], actual[key]));
const BREAK = target => ({op: 'text-edit', target, edits: [{replace: 'never in the text', with: ''}]});

/* A text whose edit fails while the batch runs, after everything before it was applied. */
async function breaker(fake) {
  await fake.figma.loadFontAsync({family: 'Inter', style: 'Regular'});
  const text = fake.figma.createText();
  text.characters = 'Break here';
  fake.unloadFonts();
  fake.clearUndo();
  return BREAK(text.id);
}

/* Runs the operation with a failure behind it, then alone. Returns every problem instead of stopping at the first. */
async function check(s, op, where, problems) {
  const stop = await breaker(s.fake), before = s.fake.serialize();
  // Figma's own undo is switched off, so only the journal can restore the document. An instance may keep an override, which only undo removes.
  const instance = s.node.type === 'INSTANCE';
  s.fake.breakUndo = !instance;
  const failed = await runOps(s.fake, [op, stop]);
  if (failed.status !== 'rolled-back' || failed.failed.code !== 'text-not-found' || (!instance && failed.rollback.strategy !== 'journal')) problems.push(`${where}: ${failed.status} ${JSON.stringify(failed.failed)} ${JSON.stringify(failed.rollback)}`);
  problems.push(...differences(s.fake.serialize(), before).map(text => `${where} not restored ${text}`));
  const done = await runOps(s.fake, [op]);
  if (done.status !== 'applied' || done.mismatches.length) problems.push(`${where}: ${done.status} ${JSON.stringify(done.failed)} ${JSON.stringify(done.mismatches)}`);
  return done;
}

const SKIPPED = ['bind', 'componentPropertyReferences'];
for (const type of TYPES) {
  test(`${type}: every property is applied and rolled back`, async () => {
    const problems = [], seen = new Set();
    for (const [name, spec] of Object.entries(CONTRACT.props)) {
      if (!spec.on.includes(type) || SKIPPED.includes(name)) continue;
      for (const value of spec.nullable ? [...sample(name), null] : sample(name)) {
        const s = await scene(type, layoutFor(name)), props = propsFor(name, type, value, s), where = `${type}.${name}=${JSON.stringify(value)}`.slice(0, 90);
        if (!props) continue;
        await check(s, {op: 'set', target: s.id, props}, where, problems);
        if (['number', 'string', 'boolean', 'enum'].includes(spec.value) && !covers(value, s.node[name])) problems.push(`${where} reads ${String(s.node[name])}`);
        seen.add(name);
      }
    }
    assert.deepEqual(problems, []);
    const missed = Object.keys(CONTRACT.props).filter(name => CONTRACT.props[name].on.includes(type) && !SKIPPED.includes(name) && !seen.has(name));
    assert.deepEqual(missed, []);
  });
}

test('every bindable field is bound, unbound and rolled back on each node type that has it', async () => {
  const names = {characters: 'copy/title', visible: 'flag/on', fontFamily: 'font/family', fontStyle: 'font/style'}, problems = [];
  for (const type of TYPES.filter(item => item !== 'PAGE')) {
    const text = type === 'TEXT' || type === 'TEXT_PATH';
    for (const field of [...CONTRACT.bindable.node, ...(text ? CONTRACT.bindable.text : [])]) {
      if (!CONTRACT.props[field] ? !text : !CONTRACT.props[field].on.includes(type)) continue;
      const s = await scene(type, /^(min|max)/.test(field) ? 'flow' : 'none'), where = `${type} bind ${field}`;
      await check(s, {op: 'set', target: s.id, props: {bind: {[field]: {$var: `Theme/${names[field] || 'size/m'}`}}}}, where, problems);
      if (!Object.keys(s.node.boundVariables).length) problems.push(`${where}: nothing is bound`);
      await check(s, {op: 'set', target: s.id, props: {bind: {[field]: null}}}, `${where} to nothing`, problems);
      if (Object.keys(s.node.boundVariables).length) problems.push(`${where}: still bound`);
    }
  }
  assert.deepEqual(problems, []);
});

test('image, video, pattern and shader paints get their media before the first write', async () => {
  const s = await scene('FRAME', 'none');
  const fills = [{type: 'IMAGE', imageHash: {$image: 'photo'}, scaleMode: 'FIT'}, {type: 'VIDEO', videoHash: {$video: 'clip'}}, {type: 'PATTERN', sourceNodeId: {$ref: 'tile'}, tileType: 'RECTANGULAR', scalingFactor: 1, spacing: {x: 0, y: 0}, horizontalAlignment: 'START'}, {type: 'SHADER', id: 'shader:grain'}];
  const result = await runOps(s.fake, [{op: 'create', as: 'tile', type: 'RECTANGLE'}, {op: 'set', target: s.id, props: {fills}}], {assets: {photo: {kind: 'image', base64: PNG}, clip: {kind: 'video', base64: PNG}}});
  assert.equal(result.status, 'applied', JSON.stringify(result.failed));
  assert.deepEqual(result.mismatches, []);
  assert.equal(s.node.fills[0].imageHash, 'image-1');
  assert.equal(s.node.fills[2].sourceNodeId, result.refs.tile.id);
});

test('component property references are written, moved to another property and rolled back on each node type that has them', async () => {
  const problems = [];
  for (const type of CONTRACT.props.componentPropertyReferences.on) {
    const s = await scene(type, 'none'), text = type === 'TEXT' || type === 'TEXT_PATH', instance = type === 'INSTANCE';
    let card = s.node.parent;
    await s.fake.figma.loadFontAsync({family: 'Inter', style: 'Regular'});
    if (type !== 'SLOT') { card = s.fake.figma.createComponent(); card.appendChild(s.wall); }
    const field = text ? 'characters' : instance ? 'mainComponent' : 'visible', kind = {characters: 'TEXT', mainComponent: 'INSTANCE_SWAP', visible: 'BOOLEAN'}[field];
    const first = {TEXT: 'A', INSTANCE_SWAP: instance && (await s.node.getMainComponentAsync()).id, BOOLEAN: true}[kind];
    const one = card.addComponentProperty('One', kind, first), two = card.addComponentProperty('Two', kind, first);
    s.node.componentPropertyReferences = {[field]: one};
    await check(s, {op: 'set', target: s.id, props: {componentPropertyReferences: {[field]: 'Two'}}}, `${type}.${field}`, problems);
    if (s.node.componentPropertyReferences[field] !== two) problems.push(`${type}.${field} reads ${JSON.stringify(s.node.componentPropertyReferences)}`);
  }
  assert.deepEqual(problems, []);
});

/* The tests below repeat what the real Figma did to a settings screen. */
test('a shadow keeps its spread when a variable colours it', async () => {
  const fake = createFakeFigma(), shade = fake.figma.variables.createVariable('shade', fake.figma.variables.createVariableCollection('Colours'), 'COLOR');
  const result = await runOps(fake, [{op: 'create', type: 'FRAME', as: 'box', props: {effects: [{type: 'DROP_SHADOW', color: {$var: 'Colours/shade'}, offset: {x: 2, y: 4}, radius: 5, spread: 3}]}}]);
  assert.deepEqual([result.status, result.mismatches], ['applied', []]);
  const [effect] = (await fake.figma.getNodeByIdAsync(result.refs.box.id)).effects;
  assert.deepEqual([effect.spread, effect.radius, effect.offset, effect.showShadowBehindNode, effect.boundVariables.color.id], [3, 5, {x: 2, y: 4}, false, shade.id]);
});

test('paths are written before the size and before the caps and joins of their points', async () => {
  const fake = createFakeFigma(), props = {strokeCap: 'ROUND', strokeJoin: 'ROUND', width: 40, height: 40, vectorPaths: [{windingRule: 'NONE', data: 'M 0 0 L 12 12 M 12 0 L 0 12'}]};
  const result = await runOps(fake, [{op: 'create', type: 'VECTOR', as: 'cross', props}]);
  assert.deepEqual([result.status, result.mismatches], ['applied', []]);
  const node = await fake.figma.getNodeByIdAsync(result.refs.cross.id);
  assert.deepEqual([node.strokeCap, node.strokeJoin, node.width, node.height], ['ROUND', 'ROUND', 40, 40]);
});

test('a swapped part of fixed size that keeps the old size is reported, and one that hugs is not', async () => {
  const part = (as, props) => ({op: 'create', type: 'COMPONENT', as, props: {name: as, ...props}});
  const run = async wide => {
    const fake = createFakeFigma();
    return runOps(fake, [
      part('small', {width: 24, height: 24}), part('wide', wide), part('row', {layoutMode: 'HORIZONTAL', width: 200, height: 40}),
      {op: 'create', type: 'INSTANCE', as: 'end', parent: 'row', component: 'small'},
      {op: 'prop-add', target: 'row', name: 'End', type: 'INSTANCE_SWAP', default: 'small', apply: [{target: 'end', field: 'mainComponent'}]},
      {op: 'create', type: 'INSTANCE', as: 'use', component: 'row'},
      {op: 'instance-props', target: 'use', values: {End: 'wide'}},
    ]);
  };
  const fixed = await run({width: 40, height: 24});
  assert.equal(fixed.status, 'applied', JSON.stringify(fixed.failed));
  assert.deepEqual(fixed.warnings.map(row => row.code), ['swap-kept-size']);
  assert.deepEqual((await run({width: 28, height: 24})).warnings || [], [], 'a picture of nearly the same shape');
  const hugs = await run({layoutMode: 'HORIZONTAL', layoutSizingHorizontal: 'HUG', layoutSizingVertical: 'HUG', minWidth: 40, minHeight: 24});
  assert.deepEqual([hugs.status, hugs.warnings || []], ['applied', []]);
});

test('a paint with a variable keeps its opacity and carries the colour of the variable', async () => {
  const fake = createFakeFigma(), {variables} = fake.figma, home = variables.createVariableCollection('Colours'), mode = home.modes[0].modeId;
  const raw = variables.createVariable('raw', home, 'COLOR'), role = variables.createVariable('role', home, 'COLOR');
  raw.setValueForMode(mode, {r: 1, g: 1, b: 1, a: 1});
  role.setValueForMode(mode, variables.createVariableAlias(raw));
  const paint = [{type: 'SOLID', color: {$var: 'Colours/role'}, opacity: .4}];
  const result = await runOps(fake, [{op: 'create', type: 'FRAME', as: 'box', props: {fills: paint, strokes: paint}}, {op: 'style-create', kind: 'PAINT', name: 'Veil', as: 'veil', props: {paints: paint}}]);
  assert.deepEqual([result.status, result.mismatches], ['applied', []]);
  const box = await fake.figma.getNodeByIdAsync(result.refs.box.id), style = await fake.figma.getStyleByIdAsync(result.refs.veil.id);
  for (const [stored] of [box.fills, box.strokes, style.paints]) assert.deepEqual([stored.opacity, stored.color], [.4, {r: 1, g: 1, b: 1}]);
});

test('a named style of a variable font is not a change when the document runs again', async () => {
  const fontName = {family: 'Noto Sans KR', style: 'Bold'}, fake = createFakeFigma({fonts: [{family: 'Inter', style: 'Regular'}, {...fontName, variationSettings: {wght: 700}}]});
  const ops = [{op: 'style-create', kind: 'TEXT', name: 'Title', ifExists: 'update', props: {fontName}}, {op: 'create', type: 'TEXT', key: 'title', props: {fontName, characters: 'Hi'}}];
  await runOps(fake, ops);
  const again = await runOps(fake, ops);
  assert.deepEqual([again.status, again.warnings, again.mismatches], ['applied', [], []]);
});

test('a limit of lines, a scaled layer and an ungrouped layer read back as they are', async () => {
  const fake = createFakeFigma(), square = {type: 'RECTANGLE', props: {width: 20, height: 20, x: 5, y: 5, cornerRadius: 4}};
  const result = await runOps(fake, [
    {op: 'create', type: 'TEXT', as: 'note', props: {characters: 'One two three four', textAutoResize: 'HEIGHT', width: 40, maxLines: 2, textTruncation: 'ENDING'}},
    {op: 'create', as: 'big', ...square},
    {op: 'rescale', target: 'big', scale: 2},
    {op: 'create', type: 'FRAME', as: 'holder', props: {x: 200, y: 40}}, {op: 'create', parent: 'holder', ...square},
    {op: 'ungroup', target: 'holder'},
  ]);
  assert.deepEqual([result.status, result.failed, result.mismatches], ['applied', null, []]);
  assert.equal((await fake.figma.getNodeByIdAsync(result.refs.note.id)).maxLines, 2);
});

test('a renamed property is not reported on the layers that follow it', async () => {
  const fake = createFakeFigma(), result = await runOps(fake, [
    {op: 'create', type: 'COMPONENT', as: 'button'}, {op: 'create', type: 'TEXT', as: 'label', parent: 'button', props: {characters: 'Save'}},
    {op: 'prop-add', target: 'button', name: 'Label', type: 'TEXT', default: 'Save', apply: [{target: 'label', field: 'characters'}]},
    {op: 'prop-edit', target: 'button', name: 'Label', value: {name: 'Text', defaultValue: 'Go'}},
  ]);
  assert.deepEqual([result.status, result.mismatches, (await fake.figma.getNodeByIdAsync(result.refs.label.id)).characters], ['applied', [], 'Go']);
});

test('an instance that the batch made and detached leaves no trace of its old id', async () => {
  const fake = createFakeFigma(), ops = [{op: 'create', type: 'COMPONENT', as: 'part'}, {op: 'create', type: 'INSTANCE', component: 'part', as: 'use'}, {op: 'instance-detach', target: 'use', as: 'free'}];
  const failed = await runOps(fake, [...ops, {op: 'create', type: 'TEXT', as: 'note'}, {op: 'text-edit', target: 'note', edits: [{replace: 'never', with: ''}]}]);
  assert.deepEqual([failed.status, failed.rollback.conflicts, fake.page.children.length], ['rolled-back', [], 0]);
  const done = await runOps(fake, ops);
  assert.deepEqual([done.status, done.warnings, done.deleted], ['applied', [], []]);
});

test('a part keeps its colour when it is set to the component it already shows', async () => {
  const fake = createFakeFigma(), red = {r: 1, g: 0, b: 0}, result = await runOps(fake, [
    {op: 'create', type: 'COMPONENT', as: 'icon'}, {op: 'create', type: 'RECTANGLE', parent: 'icon', props: {name: 'Stroke'}},
    {op: 'create', type: 'COMPONENT', as: 'button'}, {op: 'create', type: 'INSTANCE', component: 'icon', parent: 'button', as: 'part', props: {name: 'Icon'}},
    {op: 'set', target: 'part/Stroke', props: {fills: [{type: 'SOLID', color: red}]}},
    {op: 'prop-add', target: 'button', name: 'Icon', type: 'INSTANCE_SWAP', default: 'icon', apply: [{target: 'part', field: 'mainComponent'}]},
    {op: 'create', type: 'INSTANCE', component: 'button', as: 'use'},
    {op: 'instance-props', target: 'use', values: {Icon: 'icon'}},
  ]);
  assert.deepEqual([result.status, result.failed], ['applied', null]);
  const [part] = (await fake.figma.getNodeByIdAsync(result.refs.use.id)).children;
  assert.deepEqual([part.name, part.children[0].fills[0].color], ['Icon', red]);
});

test('a noise effect goes to Figma without the blend mode that it refuses', async () => {
  const fake = createFakeFigma(), noise = {type: 'NOISE', noiseType: 'MONOTONE', noiseSize: 1, density: 0.5, color: {r: 0, g: 0, b: 0, a: 0.25}, visible: true};
  const result = await runOps(fake, [{op: 'create', type: 'RECTANGLE', as: 'paper', props: {effects: [{...noise, blendMode: 'NORMAL'}]}}]);
  assert.deepEqual([result.status, result.mismatches], ['applied', []]);
  assert.deepEqual((await fake.figma.getNodeByIdAsync(result.refs.paper.id)).effects, [noise]);
});
