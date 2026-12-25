/*
 * Random pages with repeated cards on the fake Figma, for tests/test_invariants_refactor.py.
 *   {"seeds": [...]}                 -> the reading of each page
 *   {"runs": [{"seed", "plan"}]}     -> what the refactor of each page did, without and with a failure
 * The check reads every property of the design-ops contract itself, and uses no list of the refactor.
 */
const {loadBridgeContext} = require('./load_bridge.cjs');
const {createFakeFigma, differences} = require('./fake_design_figma.cjs');
const CONTRACT = require('../../library/design-ops/contract.json');

const context = loadBridgeContext(['native_semantic_read', 'native_edit', 'native_refactor'], {NATIVE_EDIT_SHA256: 'a'.repeat(64), NATIVE_EDIT_PLAN_SCHEMA: 'draftmaru-native-edit-plan-v1', setTimeout, clearTimeout});
const fast = loadBridgeContext(['native_fast_read']);
const plain = value => JSON.parse(JSON.stringify(value));

function random(seed) {
  let state = seed + 1;
  const next = () => { state = state + 0x6D2B79F5 | 0; let t = Math.imul(state ^ state >>> 15, 1 | state); t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) / 4294967296; };
  const below = count => Math.floor(next() * count);
  return {below, pick: list => list[below(list.length)], chance: part => next() < part};
}

const solid = (r, g = 0.4, b = 0.2) => ({type: 'SOLID', color: {r, g, b}});
const shadow = radius => ({type: 'DROP_SHADOW', color: {r: 0, g: 0, b: 0, a: 0.25}, offset: {x: 0, y: 4}, radius, spread: 0, visible: true, blendMode: 'NORMAL'});
const square = side => ({vertices: [{x: 0, y: 0}, {x: side, y: 0}, {x: 10, y: 14}], segments: [{start: 0, end: 1}, {start: 1, end: 2}, {start: 2, end: 0}], regions: []});

/* One way in which a layer can differ. Figma refuses some of them for some layers, and then the layer stays the same. */
const CHANGES = {
  place: node => { node.x += 7; }, small_place: node => { node.y += 0.5; }, size: node => node.resize(node.width + 5, node.height + 3), turn: node => { node.rotation = 30; },
  opacity: node => { node.opacity = 0.5; }, blend: node => { node.blendMode = 'MULTIPLY'; }, mask: node => { node.isMask = true; }, hidden: node => { node.visible = false; },
  fill: node => { node.fills = [solid(0.9)]; }, stroke: node => { node.strokes = [solid(0.3)]; }, one_side: node => { node.strokes = [solid(0.3)]; node.strokeBottomWeight = 3; }, dash: node => { node.dashPattern = [4, 2]; }, stroke_align: node => { node.strokeAlign = 'OUTSIDE'; },
  radius: node => { node.cornerRadius = 9; }, one_corner: node => { node.topLeftRadius = 11; }, smooth: node => { node.cornerSmoothing = 0.6; }, shadow: node => { node.effects = [shadow(12)]; }, clip: node => { node.clipsContent = !node.clipsContent; },
  icon: node => node.setVectorNetworkAsync(square(9)), grid: node => { node.layoutGrids = [{pattern: 'GRID', sectionSize: 10}]; }, constraints: node => { node.constraints = {horizontal: 'MAX', vertical: 'SCALE'}; },
  gap: node => { node.itemSpacing += 3; }, padding: node => { node.paddingTop += 2; }, align: node => { node.counterAxisAlignItems = 'CENTER'; }, direction: node => { node.layoutMode = 'VERTICAL'; }, no_layout: node => { node.layoutMode = 'NONE'; },
  absolute: node => { node.layoutPositioning = 'ABSOLUTE'; }, fill_width: node => { node.layoutSizingHorizontal = 'FILL'; }, minimum: node => { node.minWidth = 12; }, ratio: node => node.lockAspectRatio(),
  text: node => { node.characters = 'Another text'; }, text_size: node => { node.fontSize = 17; }, text_part: node => node.setRangeFills(0, 2, [solid(0.8)]), text_part_font: node => node.setRangeFontName(0, 2, {family: 'Inter', style: 'Bold'}),
  text_case: node => { node.textCase = 'UPPER'; }, underline: node => { node.textDecoration = 'UNDERLINE'; }, line: node => { node.lineHeight = {unit: 'PIXELS', value: 24}; }, list: node => { node.setRangeListOptions(0, 2, {type: 'ORDERED'}); },
  indent: node => { node.paragraphIndent = 9; }, list_gap: node => { node.listSpacing = 6; }, balance: node => { node.textWrapStyle = 'BALANCE'; },
  link: node => node.setRangeHyperlink(0, 3, {type: 'URL', value: 'https://example.com'}), text_link: (node, file, made) => node.setRangeHyperlink(0, 3, {type: 'NODE', value: file.cards.find(card => card !== made).id}), text_align: node => { node.textAlignHorizontal = 'RIGHT'; }, text_box: node => { node.textAutoResize = 'NONE'; node.resize(90, 30); }, trim: node => { node.leadingTrim = 'CAP_HEIGHT'; },
  bound_radius: (node, file) => node.setBoundVariable('topLeftRadius', file.number), bound_width: (node, file) => node.setBoundVariable('width', file.number), bound_gap: (node, file) => node.setBoundVariable('itemSpacing', file.number), bound_size: (node, file) => node.setBoundVariable('fontSize', file.number),
  bound_color: (node, file) => { node.fills = [file.figma.variables.setBoundVariableForPaint(solid(0.1, 0.1, 0.1), 'color', file.color)]; }, mode: (node, file) => node.setExplicitVariableModeForCollection(file.collection, file.collection.modes[0].modeId),
  effect_style: (node, file) => node.setEffectStyleIdAsync(file.effect.id), fill_style: (node, file) => node.setFillStyleIdAsync(file.paint.id),
  click: (node, file) => node.setReactionsAsync([{trigger: {type: 'ON_CLICK'}, actions: [{type: 'NODE', destinationId: file.target.id, navigation: 'NAVIGATE', transition: null}]}]), note: node => { node.annotations = [{labelMarkdown: 'Check this'}]; },
  locked: node => { node.locked = true; }, exported: node => { node.exportSettings = [{format: 'PNG', suffix: '@2x'}]; }, removed: (node, file, made) => { if (node !== made && node.parent.children.length > 1) node.remove(); }, renamed: node => { node.name = 'Renamed'; },
};

async function buildPage(seed) {
  const fake = createFakeFigma(), {figma, page} = fake, {below, pick, chance} = random(seed), vars = figma.variables;
  for (const style of ['Regular', 'Bold']) await figma.loadFontAsync({family: 'Inter', style});
  figma.fileKey = 'randomcards';
  const collection = vars.createVariableCollection('Own');
  const file = {figma, collection, number: vars.createVariable('Eight', collection, 'FLOAT'), color: vars.createVariable('Ink', collection, 'COLOR'), effect: figma.createEffectStyle(), paint: figma.createPaintStyle(), target: figma.createFrame(), cards: []};
  collection.addMode('Dark');
  collection.modes.forEach(({modeId}) => { file.number.setValueForMode(modeId, 8); file.color.setValueForMode(modeId, {r: 0.1, g: 0.1, b: 0.1}); });
  Object.assign(file.effect, {name: 'Raised', effects: [shadow(3)]});
  Object.assign(file.paint, {name: 'Paper', paints: [solid(0.7)]});
  Object.assign(file.target, {name: 'Next', x: 3000});

  const width = 150 + below(4) * 10, height = 130 + below(3) * 10, inner = pick(['NONE', 'NONE', 'HORIZONTAL', 'VERTICAL']), group = inner === 'NONE' && chance(0.25), hug = chance(0.4), color = 0.2 + below(5) / 10, parts = 1 + below(4), row = chance(0.4);
  // All cards of a page start the same, so the layers come from the seed and not from the running numbers.
  const add = (parent, node, name, x, y) => { parent.appendChild(node); Object.assign(node, {name, x, y}); return node; };
  const text = characters => Object.assign(figma.createText(), {characters});
  const card = async (parent, at) => {
    const frame = add(parent, figma.createFrame(), 'Card', 0, 0);
    frame.resize(width, height);
    Object.assign(frame, {fills: [solid(color)], cornerRadius: 6, clipsContent: false});
    add(frame, text(`Title ${at}`), 'Title', 10, 8);
    if (parts > 0) { const box = add(frame, figma.createRectangle(), 'Box', 10, 34); box.resize(30, 20); box.fills = [solid(0.5)]; }
    if (parts > 1) { const icon = add(frame, figma.createVector(), 'Icon', 60, 34); await icon.setVectorNetworkAsync(square(20)); }
    if (parts > 2) {
      const tag = add(frame, figma.createFrame(), 'Tag', 10, 64);
      tag.resize(60, 24);
      add(tag, text('New'), 'Tag text', 4, 4);
      if (chance(0.5)) Object.assign(tag, {layoutMode: 'HORIZONTAL', paddingLeft: 6, itemSpacing: 4});
    }
    if (row) {
      const line = add(frame, figma.createFrame(), 'Row', 10, 94);
      line.resize(100, 24);
      for (const x of [4, 34]) add(line, figma.createRectangle(), 'Dot', x, 4).resize(20, 12);
    }
    if (inner !== 'NONE') {
      Object.assign(frame, {layoutMode: inner, itemSpacing: 8, paddingLeft: 8, paddingTop: 8});
      if (hug) frame.layoutSizingHorizontal = 'HUG'; else frame.resize(width, height);
    }
    if (!group) return frame;
    const made = figma.group(frame.children.slice(), parent);
    frame.remove();
    return Object.assign(made, {name: 'Card'});
  };
  const screens = 1 + below(2);
  for (let screen = 0; screen < screens; screen += 1) {
    const list = add(page, figma.createFrame(), 'Screen', screen * 1500, 0), outer = pick(['NONE', 'NONE', 'HORIZONTAL', 'GRID']), count = 4 + below(3);
    list.resize(1400, 500);
    const cards = [];
    for (let at = 0; at < count; at += 1) {
      const made = await card(list, at);
      // A free place that is no even row stays free, and an even row gets Auto Layout.
      Object.assign(made, {x: 20 + at * 220, y: 20 + (screen ? at % 2 * 33 : 0)});
      cards.push(made);
    }
    if (outer === 'HORIZONTAL') { Object.assign(list, {layoutMode: outer, itemSpacing: 12}); list.resize(1400, 500); }
    if (outer === 'GRID') { list.layoutMode = outer; list.gridColumnCount = count; list.gridRowCount += 1; for (const row of [list.gridRowCount - 1, 0]) cards.forEach((made, at) => made.setGridChildPosition(row, at)); list.gridRowCount = 1; list.resize(1400, 500); }
    // The last layers of a scrolling screen stay where they are.
    if (chance(0.4)) Object.assign(list, {overflowDirection: 'VERTICAL', numberOfFixedChildren: 1 + below(2)});
    file.cards = cards;
    for (const made of cards) {
      for (let left = chance(0.55) ? 1 + below(2) : 0; left > 0; left -= 1) {
        const node = pick([made, made, ...made.findAll(() => true)]), change = pick(Object.keys(CHANGES));
        try { await CHANGES[change](node, file, made); } catch (error) { if (!/^in |not extensible|not a function/.test(error.message)) throw error; }
      }
    }
  }
  figma.commitUndo();
  return {fake, figma, page};
}

/* ---- what is on the page ---- */
// A name, an identity or a setting of the editor. The other names are another way to read a property that is in the list.
const UNSEEN = ['name', 'autoRename', 'expanded', 'gridCell', 'layoutAlign', 'layoutGrow', 'relativeTransform', 'rotation', 'backgrounds', 'isExposedInstance', 'componentPropertyReferences', 'description', 'descriptionMarkdown', 'documentationLinks', 'bind', 'modes', 'textStyle', 'vectorPaths', 'sectionContentsHidden'];
const FIELDS = Object.entries(CONTRACT.props).filter(([name]) => !UNSEEN.includes(name)).map(([name, item]) => item.reads || name).concat('boundVariables', 'explicitVariableModes', 'textStyleId', 'absoluteTransform');
const SEGMENTS = [...Object.keys(CONTRACT.textRangeProps).filter(name => !['textStyle', 'fillStyle', 'bind'].includes(name)), 'textStyleId', 'fillStyleId', 'boundVariables'];

function seen(node, replaced) {
  const found = {id: node.id, name: node.name, layers: (node.children || []).filter(layer => !replaced.has(layer.id)).map(layer => seen(layer, replaced))};
  for (const field of FIELDS) if (field in node) found[field] = typeof node[field] === 'symbol' ? 'mixed' : node[field] ?? null;
  if (node.type === 'TEXT' && node.characters) found.segments = node.getStyledTextSegments(SEGMENTS);
  if (node.type === 'GROUP') found.clipsContent = false;
  if (node.numberOfFixedChildren) found.fixed = node.children.slice(-node.numberOfFixedChildren).filter(layer => layer.visible).map(layer => layer.id);
  return plain(found);
}

/* The new variables and styles stand beside the values. Nothing else may be different. */
function lost(before, after, at) {
  if (typeof before === 'number' && typeof after === 'number') return Math.abs(before - after) < 0.01 ? [] : [`${at}: ${before} -> ${after}`];
  if (!before || !after || typeof before !== 'object' || typeof after !== 'object') return before === after || (/StyleId$/.test(at) && !before) ? [] : [`${at}: ${JSON.stringify(before)} -> ${JSON.stringify(after)}`];
  if (Array.isArray(before) && before.length !== after.length) return [`${at}: ${before.length} -> ${after.length}`];
  return Object.keys(before).flatMap(key => lost(before[key], after[key], `${at}.${key}`));
}

// What a frame gets with Auto Layout. The plan promises that its layers move by 2 px at most.
const LAYOUT = /^(layout|padding|primaryAxis|counterAxis|itemSpacing|grid(Row|Column)|gridAuto|gridItems|min|max|itemReverse|strokesIncluded)/;
function pageChanges(before, after, converted, sources, moved = 0) {
  const found = [], own = converted.includes(before.id), depth = moved + (own ? 2.01 : 0);
  const skip = key => ['id', 'name', 'layers', 'fixed', 'absoluteTransform', 'x', 'y'].includes(key) || (own && LAYOUT.test(key)) || (moved && /^(constraints|layoutPositioning|layoutSizing|grid(Child|Row|Column))/.test(key));
  // A spacing that shows nothing without Auto Layout gives way to the measured one, also when a variable holds it.
  if (own) for (const field of Object.keys(before.boundVariables)) if (LAYOUT.test(field) && before[field] !== after[field]) delete before.boundVariables[field];
  for (const field of Object.keys(before)) if (!skip(field)) found.push(...lost(before[field], after[field], `${before.name}.${field}`));
  // The place on the page, so that a moved parent counts too.
  for (const [row, column] of [0, 1].flatMap(r => [0, 1, 2].map(c => [r, c]))) {
    const change = Math.abs(before.absoluteTransform[row][column] - after.absoluteTransform[row][column]);
    if (change > (column === 2 ? 0.01 + moved : 0.001)) found.push(`${before.name}.place: ${before.absoluteTransform[row][column]} -> ${after.absoluteTransform[row][column]}`);
  }
  const source = layer => sources.get(layer.id) || layer.id, inside = !before.id.startsWith('I') && after.layers.some(layer => before.layers.some(old => old.id === source(layer)));
  if (`${before.fixed}` !== `${after.fixed?.map(id => source({id}))}`) found.push(`${before.name}: other layers stay fixed when the screen scrolls`);
  if (before.layers.length !== after.layers.length) return [...found, `${before.name}: ${before.layers.length} -> ${after.layers.length} layers`];
  before.layers.forEach((layer, at) => {
    const next = inside && own ? after.layers.find(item => source(item) === layer.id) : after.layers[at];
    if (!next || (inside && source(next) !== layer.id)) found.push(`${layer.name}: not at its place in the order`);
    else found.push(...pageChanges(layer, next, converted, sources, depth));
  });
  return found;
}

/* The picture of a layer: a number from what is drawn. */
const DRAWN = ['width', 'height', 'opacity', 'effects', 'fills', 'cornerRadius', 'topLeftRadius', 'cornerSmoothing', 'clipsContent', 'vectorNetwork', 'textAlignHorizontal', 'leadingTrim'];
const LINES = ['strokes', 'strokeAlign', 'dashPattern', 'strokeTopWeight', 'strokeBottomWeight'];
function picture(root) {
  const [[a, c, e], [b, d, f]] = root.absoluteTransform, k = a * d - b * c;
  const drawn = layer => {
    const at = layer.absoluteTransform, x = at[0][2] - e, y = at[1][2] - f, fields = [...DRAWN, ...(layer.strokes?.length ? LINES : [])];
    return [(d * x - c * y) / k, (a * y - b * x) / k, fields.map(key => layer[key] && layer[key].length !== 0 ? [key, layer[key]] : 0), layer.type === 'TEXT' ? layer.getStyledTextSegments(SEGMENTS) : (layer.children || []).filter(inner => inner.visible).map(drawn)];
  };
  // One order of the keys, and no variable, style or link: they draw nothing themselves.
  const text = JSON.stringify(drawn(root), (key, value) => typeof value === 'number' ? Math.round(value * 50) / 50 + 0
    : value && typeof value === 'object' && !Array.isArray(value) ? Object.entries(value).filter(([name]) => !/^boundVariables$|StyleId$|^hyperlink$/.test(name)).sort(([one], [two]) => one < two ? -1 : 1) : value);
  let sum = 7;
  for (let at = 0; at < text.length; at += 1) sum = (sum * 31 + text.charCodeAt(at)) % 65521;
  return sum % 251;
}

/* A link opens a layer that still shows. */
function deadLinks({page}, shown) {
  const targets = new Set([...JSON.stringify(shown).matchAll(/"(?:type":"NODE","value|destinationId)":"([^"]+)"/g)].map(([, id]) => id));
  return page.findAll(node => targets.has(node.id) && !node.visible).map(node => `a link opens the hidden ${node.name}`);
}

const readPage = ({figma, page}) => context.nativeEditDiscovery(figma, {file_key: figma.fileKey, page_id: page.id}).then(plain);

/* A reading of the workspace and one of the native edit must say the same about each layer. */
async function readerProblems({figma, page}, reading) {
  const looks = new Map(plain((await fast.readFastPage(figma, page)).nodes).map(row => [row.id, row.look]));
  return reading.nodes.flatMap(row => differences(row.look ?? null, looks.get(row.id) ?? null).map(change => `readers: ${row.id}${change}`));
}

async function check({seed, plan}) {
  const file = await buildPage(seed), {fake, figma, page} = file, before = fake.serialize(), shown = page.children.map(node => seen(node, new Map())), start = fake.calls.writes, dead = deadLinks(file, shown);
  fake.picture = picture;
  const result = plain(await context.nativeRefactorRun(figma, plan, 'apply')), writes = fake.calls.writes - start, problems = [];
  const {instances, auto_layout_frames: converted} = result.refactor;
  const replaced = new Map(instances.map(row => [row.source_target, row])), sources = new Map(instances.map(row => [row.instance_id, row.source_target]));
  const now = page.children.filter(node => node.name !== 'Refactored Components').map(node => seen(node, replaced));
  shown.forEach((node, at) => problems.push(...pageChanges(node, now[at], converted, sources)));
  problems.push(...deadLinks(file, shown).filter(link => !dead.includes(link)));
  // The reading that the guide asks for after a run.
  const after = plain(await fast.readFastPage(figma, page));
  figma.triggerUndo();
  problems.push(...differences(before, fake.serialize()).map(change => `undo: ${change}`));
  const restored = await readPage(file);
  problems.push(...await readerProblems(file, restored));
  const {below} = random(seed + 7919);
  for (const step of writes ? [1, writes, ...Array.from({length: 4}, () => 1 + below(writes))] : []) {
    const broken = await buildPage(seed), clean = broken.fake.serialize();
    broken.fake.failAtWrite = broken.fake.calls.writes + step;
    try {
      await context.nativeRefactorRun(broken.figma, plan, 'apply');
    } catch (error) {
      if (!/injected failure/.test(error.message)) throw error;
      problems.push(...[...error.rollback_conflicts].map(text => `write ${step}: conflict ${text}`), ...differences(clean, broken.fake.serialize()).map(change => `write ${step} of ${writes}: ${change}`));
    }
  }
  return {seed, problems, result, after, restored};
}

async function main(input) {
  if (input.seeds) return Promise.all(input.seeds.map(async seed => readPage(await buildPage(seed))));
  const done = [];
  for (const run of input.runs) done.push(await check(run));
  return done;
}
if (require.main === module) main(JSON.parse(require('node:fs').readFileSync(0, 'utf8'))).then(output => process.stdout.write(JSON.stringify(output)));
