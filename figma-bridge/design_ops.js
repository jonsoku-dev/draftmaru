/* design-ops: one checked, reversible batch of Figma Design operations. */
const DESIGN_OPS_MADE_TYPES = {
  group: 'GROUP', flatten: 'VECTOR', boolean: 'BOOLEAN_OPERATION', 'outline-stroke': 'VECTOR', 'transform-group': 'TRANSFORM_GROUP',
  'component-from': 'COMPONENT', variants: 'COMPONENT_SET', 'instance-detach': 'FRAME', 'slot-create': 'SLOT',
};
const designOpsMakesLayer = name => name === 'create' || name === 'clone' || designOpsHas(DESIGN_OPS_MADE_TYPES, name);
// Every target goes into one new layer, so none can hold another one.
const DESIGN_OPS_GATHERING = ['group', 'boolean', 'transform-group', 'variants', 'flatten'];
// Writes that cannot move or redraw a text inside the layer.
const DESIGN_OPS_PAINT_ONLY = ['name', 'opacity', 'blendMode', 'fills', 'fillStyle', 'strokes', 'strokeStyle', 'effects', 'effectStyle', 'cornerRadius', 'locked', 'expanded',
  'clipsContent', 'reactions', 'annotations', 'exportSettings', 'description', 'descriptionMarkdown', 'devStatus', 'x', 'y'];
// These move, remove or consume their targets, which an instance does not allow for its own layers.
const DESIGN_OPS_STRUCTURAL = ['move', 'delete', 'group', 'ungroup', 'flatten', 'boolean', 'transform-group', 'component-from', 'variants', 'reorder-tracks'];

function designOpsContext(figmaApi, page, plan) {
  const maps = ['names', 'nodes', 'components', 'keyed', 'stylesById', 'stylesByName', 'variablesById', 'variablesByName', 'collectionsById',
    'collectionsByName', 'media', 'fonts', 'created', 'touched', 'wanted', 'captured', 'ranges', 'kept', 'filled', 'overwrote', 'previous', 'untied'];
  const ctx = {
    figma: figmaApi, page, plan, payload: designOpsIsObject(plan && plan.payload) ? plan.payload : {}, rows: [], journal: [], undoOnly: null, savedVersion: false,
    deleted: [], deletedItems: [], reused: [], warnings: [], prefetched: new Set(), madeStyles: new Set(), renamedIds: new Set(), renewed: new Set(), watched: new Set(),
    // Keyed results of an earlier run that this batch finds again, those of them that already stand in their component set, and the
    // layers that came along with something the batch made, for instance inside a clone.
    again: new Set(), standing: new Set(), parts: new Set(), scaled: new Set(),
    // Parents that hold a keyed layer of an earlier run, new top-level layers without a position, and whether an existing item is being updated.
    settled: new Set(), loose: new Set(), updating: null, step: 0, undoStep: -1, undone: false,
  };
  for (const name of maps) ctx[name] = new Map();
  return ctx;
}

function designOpsResult(ctx, status) {
  return {
    schema: DESIGN_OPS_RESULT_SCHEMA, plan_id: ctx.plan && ctx.plan.plan_id !== undefined ? ctx.plan.plan_id : null, status, applied: 0, failed: null, safe_to_retry: true,
    refs: {}, touched: [], deleted: [], reused: [], mismatches: [], warnings: [], inspect: {nodes: []}, renders: [], rollback: null,
    timing: {resolve_ms: 0, apply_ms: 0, verify_ms: 0, inspect_ms: 0, render_ms: 0},
  };
}

function designOpsClock(timing) {
  let last = Date.now();
  return name => { const now = Date.now(); timing[name] = now - last; last = now; };
}

function designOpsFinish(ctx, result) {
  result.warnings = ctx.warnings;
  return result;
}

function designOpsFailure(error, index, op) {
  const message = String(error && error.message || error);
  const code = error && error.designOpsCode ? error.designOpsCode : /unloaded font/i.test(message) ? 'font-not-loaded' : 'figma-error';
  const target = error && error.designOpsTarget !== undefined ? error.designOpsTarget : op ? (op.target !== undefined ? designOpsRefText(op.target) : op.targets ? op.targets[0] : op.as || null) : null;
  return {index, op: op ? op.op : null, code, message: message.slice(0, 600), target};
}

/* ---- 1. shape and references ---- */
function designOpsCheckFields(op, spec) {
  if (!spec) throw designOpsError('unknown-op', `Unknown operation "${op && op.op}"`);
  const required = spec.req.map(name => name.split('|')), known = new Set(['op', ...required.flat(), ...spec.opt]);
  for (const names of required) {
    const given = names.filter(name => op[name] !== undefined);
    if (given.length !== 1) throw designOpsError('invalid-shape', `"${op.op}" needs ${given.length ? 'only one of ' : ''}${names.join(' or ')}`);
  }
  for (const name of Object.keys(op)) if (!known.has(name)) throw designOpsError('invalid-shape', `"${op.op}" has no field "${name}"`);
  if (op.children) throw designOpsError('invalid-shape', 'Nested children must be compiled to separate operations');
  for (const name of Object.keys(spec.enum || {})) if (op[name] !== undefined && !spec.enum[name].includes(op[name])) throw designOpsError('invalid-value', `${name} must be one of ${spec.enum[name].join(', ')}`);
  if (op.targets !== undefined && (!Array.isArray(op.targets) || (!op.targets.length && op.op !== 'select') || op.targets.length > DESIGN_OPS_LIMITS.maxTargetsPerOp)) {
    throw designOpsError('invalid-shape', `targets needs 1 to ${DESIGN_OPS_LIMITS.maxTargetsPerOp} references`);
  }
  if (op.as !== undefined && (typeof op.as !== 'string' || !DESIGN_OPS_NAME.test(op.as) || op.as === 'page' || op.as === 'selection')) throw designOpsError('invalid-name', `"${op.as}" is not a usable name`, op.as);
  if (op.op === 'create') {
    const needs = {SVG: ['svg'], INSTANCE: ['component'], TEXT_PATH: ['vector', 'segment', 'offset']}[op.type] || [];
    if (!DESIGN_OPS_CONTRACT.nodeTypes.creatable.includes(op.type)) throw designOpsError('invalid-value', `"${op.type}" cannot be created`);
    for (const name of needs) if (op[name] === undefined) throw designOpsError('invalid-shape', `A ${op.type} needs ${name}`);
  }
}

/* "selection" stands for the layers that are selected when the batch starts. */
function designOpsSelected(ctx, op, spec) {
  const uses = value => designOpsRefText(value) === 'selection', ids = () => {
    const {selection} = ctx.page;
    if (!selection.length) throw designOpsError('empty-selection', 'Nothing is selected on this page', 'selection');
    return selection.map(node => node.id);
  };
  const one = () => {
    const found = ids();
    if (found.length > 1) throw designOpsError('several-selected', `${found.length} layers are selected and this needs one of them: ${found.slice(0, 20).join(', ')}`, 'selection');
    return found[0];
  };
  const next = {...op};
  for (const name of ['parent', 'before', 'after', 'vector', 'component']) if (uses(op[name])) next[name] = one();
  if (Array.isArray(op.targets) && op.targets.some(uses)) next.targets = [...new Set(op.targets.flatMap(item => uses(item) ? ids() : [item]))];
  if (uses(op.target)) {
    if (spec && spec.req.includes('target|targets') && ids().length > 1) { delete next.target; next.targets = ids(); }
    else next.target = one();
  }
  if (Array.isArray(op.apply) && op.apply.some(row => row && uses(row.target))) next.apply = op.apply.map(row => row && uses(row.target) ? {...row, target: one()} : row);
  return next;
}

function designOpsUseSelection(ctx, problems) {
  const {payload} = ctx, specs = designOpsTables().ops, spread = (rows, name) => rows.flatMap(row => {
    if (designOpsRefText(name ? row.target : row) !== 'selection') return [row];
    return designOpsSelected(ctx, {targets: ['selection']}).targets.map(id => name ? {...row, target: id} : id);
  });
  const render = row => Array.isArray(row.screens) ? spread([row], true).slice(0, 1).map(first => ({...first, screens: spread(row.screens, false)})) : spread([row], true);
  const next = {...payload}, guard = (index, op, work) => { try { work(); } catch (error) { problems.push(designOpsFailure(error, index, op)); } };
  if (Array.isArray(payload.ops)) next.ops = payload.ops.map((op, index) => { let row = op; if (designOpsIsObject(op)) guard(index, op, () => { row = designOpsSelected(ctx, op, specs[op.op]); }); return row; });
  if (payload.render) guard(null, null, () => { next.render = payload.render.flatMap(render); });
  if (designOpsIsObject(payload.inspect)) guard(null, null, () => { next.inspect = {...payload.inspect, targets: spread(payload.inspect.targets, false)}; });
  ctx.payload = next;
}

/* Walks the batch once, in the order it will run, and lists everything that has to be fetched. */
function designOpsCollect(ctx, problems) {
  const {ops} = ctx.payload, specs = designOpsTables().ops, rows = ops.map((op, index) => ({op, index}));
  const isLast = row => !!(specs[row.op && row.op.op] || {}).last;
  ctx.rows = [...rows.filter(row => !isLast(row)), ...rows.filter(isLast)];
  const every = new Set(ops.map(op => op && op.as).filter(Boolean)), declared = new Set(), keys = new Set();
  const need = {refs: [], shaders: new Set(), brushes: new Set(), media: new Set(), made: {style: new Set(), variable: new Set(), collection: new Set()}};
  let row = null;
  const ref = (kind, value, type) => {
    const text = designOpsRefText(value);
    if (text === null) throw designOpsError('invalid-value', `A ${kind} reference must be a string`);
    if (declared.has(text)) return;
    if (every.has(text) && !(kind === 'variable' || kind === 'style' || kind === 'collection')) throw designOpsError('forward-ref', `"${text}" is used before the operation that makes it`, text);
    if ((kind === 'node' || kind === 'any') && (text === 'page' || DESIGN_OPS_NODE_ID.test(text))) { if (text !== 'page') need.refs.push({kind: 'node', text, row}); return; }
    if (kind === 'component') { need.refs.push({kind: DESIGN_OPS_NODE_ID.test(text) ? 'node' : 'component', text, row}); return; }
    if (kind === 'node') {
      const start = designOpsPathStart(text, name => every.has(name) || DESIGN_OPS_NODE_ID.test(name));
      if (start !== null) return ref('node', start);
    }
    if (kind === 'node') throw designOpsError('unknown-ref', `"${text}" is neither a node id nor a name declared earlier`, text);
    if (kind === 'any') {
      const by = [['VariableID:', 'variable'], ['VariableCollectionId:', 'collection'], ['S:', 'style']].find(([prefix]) => text.startsWith(prefix));
      if (!by) throw designOpsError('unknown-ref', `Nothing earlier is named "${text}"`, text);
      need.refs.push({kind: by[1], text, row});
      return;
    }
    need.refs.push({kind, text, type, row});
  };
  const walk = (value, key) => {
    if (Array.isArray(value)) { for (const item of value) walk(item, key); return; }
    if (!designOpsIsObject(value)) return;
    if (designOpsHas(value, '$ref')) return ref(key === 'variableCollectionId' ? 'collection' : 'any', value);
    if (designOpsHas(value, '$var')) return ref('variable', value);
    if (designOpsHas(value, '$style')) return ref('style', value);
    for (const name of ['$image', '$video']) {
      if (!designOpsHas(value, name)) continue;
      const asset = (ctx.payload.assets || {})[value[name]];
      if (!asset || asset.kind !== name.slice(1)) throw designOpsError('unknown-ref', `The batch has no ${name.slice(1)} asset "${value[name]}"`, value[name]);
      need.media.add(value[name]);
      return;
    }
    if (value.type === 'SHADER' && typeof value.id === 'string') need.shaders.add(value.id);
    if (value.type === 'BRUSH') need.brushes.add(value.brushType);
    for (const name of Object.keys(value)) walk(value[name], name);
  };
  const props = values => {
    if (values === undefined) return;
    if (!designOpsIsObject(values)) throw designOpsError('invalid-shape', 'props must be an object');
    for (const name of Object.keys(values)) {
      const spec = DESIGN_OPS_CONTRACT.props[name];
      if (spec && spec.value === 'styleRef') { if (values[name] !== null) ref('style', values[name], spec.style); }
      else if (name === 'modes' && designOpsIsObject(values.modes)) for (const collection of Object.keys(values.modes)) ref('collection', collection);
      else if (name === 'textStyle' || name === 'fillStyle') { if (values[name] !== null) ref('style', values[name], name === 'textStyle' ? 'TEXT' : 'PAINT'); }
      else walk(values[name], name);
    }
  };
  const swap = value => { const text = designOpsRefText(value); if (typeof text === 'string' && /^key:[0-9a-f]{40}$/i.test(text)) ref('component', text); else walk(value); };
  for (row of ctx.rows) {
    const {op, index} = row;
    try {
      const spec = specs[op && op.op];
      designOpsCheckFields(op, spec);
      const name = op.op;
      if (name === 'style-move') {
        if (op.style !== undefined) { ref('style', op.style, op.kind); if (op.after) ref('style', op.after, op.kind); }
      } else {
        for (const field of ['parent', 'before', 'after', 'vector']) if (op[field] !== undefined) ref('node', op[field]);
        if (op.target !== undefined && op.target !== null) ref(name === 'data-set' ? 'any' : 'node', op.target);
        for (const target of op.targets || []) ref('node', target);
        if (op.component !== undefined) ref('component', op.component);
        if (op.style !== undefined) ref(name === 'motion-apply' ? 'animation' : 'style', op.style, name.startsWith('motion-entry') ? 'ANIMATION' : undefined);
        if (op.animation !== undefined) ref('animation', op.animation);
        if (op.collection !== undefined && !(name === 'collection-extend' && String(designOpsRefText(op.collection)).startsWith('key:'))) ref('collection', op.collection);
        if (op.variable !== undefined) ref('variable', op.variable);
      }
      for (const target of (op.apply || [])) ref('node', target.target);
      if (name === 'instance-props') for (const value of Object.values(op.values)) swap(value);
      else walk(op.values);
      if (name === 'prop-add' && op.default !== undefined) swap(op.default);
      if (name === 'prop-edit' && op.value && op.value.defaultValue !== undefined) swap(op.value.defaultValue);
      props(op.props);
      props(op.expect);
      for (const range of op.ranges || []) props(range.props);
      for (const field of ['options', 'track', 'config', 'value']) if (name !== 'data-set' && name !== 'prop-edit') walk(op[field], field);
      if (name === 'prop-edit') walk({...op.value, defaultValue: undefined});
      if (op.key !== undefined && designOpsMakesLayer(name)) {
        if (keys.has(op.key)) throw designOpsError('duplicate-key', `Two operations make the key "${op.key}"`, op.key);
        keys.add(op.key);
      }
      if (name === 'style-create') need.made.style.add(op.name);
      if (name === 'style-set' && op.props.name) need.made.style.add(op.props.name);
      if (name.startsWith('variable-') && op.name) need.made.variable.add(op.name);
      if (name.startsWith('collection-') && op.name) need.made.collection.add(op.name);
      if (op.as !== undefined) {
        if (declared.has(op.as)) throw designOpsError('duplicate-name', `"${op.as}" is declared twice`, op.as);
        declared.add(op.as);
      }
    } catch (error) {
      problems.push(designOpsFailure(error, index, op));
      if (op && op.as) declared.add(op.as);
    }
  }
  need.keys = keys;
  row = {index: null, op: null};
  const after = [...(ctx.payload.render || []).flatMap(item => item.screens || [item.target]), ...(designOpsIsObject(ctx.payload.inspect) ? ctx.payload.inspect.targets : [])];
  for (const text of after) try { ref('node', text); } catch (error) { problems.push(designOpsFailure(error, null, null)); }
  return need;
}

/* ---- 2. prefetch ---- */
async function designOpsLoadPage(page) {
  try { if (typeof page.loadAsync === 'function') await designOpsWithin(page.loadAsync(), DESIGN_OPS_FETCH_SECONDS); }
  catch (error) { throw designOpsError('page-not-loaded', `Page "${page.name}" could not be loaded: ${String(error && error.message || error)}`, page.id); }
}

/* Children of another page can only be read or changed after that page is loaded. */
async function designOpsLoadPages(ctx, nodes) {
  const pages = new Map();
  for (const node of nodes) { const page = designOpsPageOf(node); if (page && page.id !== ctx.page.id) pages.set(page.id, page); }
  await Promise.all([...pages.values()].map(designOpsLoadPage));
  return [...pages.values()];
}

async function designOpsLoadNodes(ctx, ids) {
  await Promise.all([...new Set(ids)].map(async id => {
    const node = await ctx.figma.getNodeByIdAsync(id);
    if (node && !node.removed) { ctx.nodes.set(id, node); ctx.prefetched.add(id); }
  }));
}

function designOpsPageOf(node) {
  let at = node;
  while (at && at.type !== 'PAGE') at = at.parent;
  return at || null;
}

async function designOpsLoadStyles(ctx) {
  const {figma} = ctx;
  const lists = await Promise.all(Object.values(DESIGN_OPS_STYLE_KINDS).map(kind => typeof figma[`getLocal${kind}StylesAsync`] === 'function' ? figma[`getLocal${kind}StylesAsync`]() : []));
  for (const style of lists.flat()) if (!ctx.stylesByName.has(style.name) || !ctx.stylesById.has(style.id)) designOpsAddStyle(ctx, style);
}

async function designOpsLoadVariables(ctx) {
  const [collections, variables] = await Promise.all([ctx.figma.variables.getLocalVariableCollectionsAsync(), ctx.figma.variables.getLocalVariablesAsync()]);
  for (const collection of collections) designOpsAddCollection(ctx, collection);
  for (const variable of variables) designOpsAddVariable(ctx, variable);
}

async function designOpsImport(ctx, kind, text) {
  const {figma} = ctx, key = text.slice(4);
  if (kind === 'style') { const style = await figma.importStyleByKeyAsync(key); ctx.stylesById.set(text, style); ctx.stylesById.set(style.id, style); }
  else if (kind === 'variable') { const variable = await figma.variables.importVariableByKeyAsync(key); ctx.variablesById.set(text, variable); ctx.variablesById.set(variable.id, variable); }
  else {
    // A key does not say whether it is a component or a set.
    const node = await figma.importComponentByKeyAsync(key).catch(error => figma.importComponentSetByKeyAsync(key).catch(() => { throw error; }));
    ctx.components.set(text, node);
  }
}

async function designOpsPrefetch(ctx, need, problems) {
  const {figma} = ctx, first = new Map(), names = {style: false, variable: false, collection: false}, jobs = [];
  const seconds = Math.min(DESIGN_OPS_FETCH_SECONDS, designOpsSecondsLeft(ctx));
  const guard = (row, text, code, work) => jobs.push(designOpsWithin(work(), seconds).catch(error => { problems.push({...designOpsFailure(error, row.index, row.op), code, target: text}); }));
  for (const item of need.refs) { const id = `${item.kind}\u0000${item.text}`; if (!first.has(id)) first.set(id, item); }
  const ids = [];
  for (const {kind, text, row} of first.values()) {
    if (kind === 'node') ids.push(text);
    else if (text.startsWith('key:') && kind !== 'collection' && kind !== 'animation') guard(row, text, 'import-failed', () => designOpsImport(ctx, kind, text));
    else if (kind === 'style' && text.startsWith('S:')) guard(row, text, 'unknown-ref', async () => { const style = await figma.getStyleByIdAsync(text); if (style) ctx.stylesById.set(text, style); });
    else if (kind === 'variable' && text.startsWith('VariableID:')) guard(row, text, 'unknown-ref', async () => { const item = await figma.variables.getVariableByIdAsync(text); if (item) ctx.variablesById.set(text, item); });
    else if (kind === 'collection' && text.startsWith('VariableCollectionId:')) guard(row, text, 'unknown-ref', async () => { const item = await figma.variables.getVariableCollectionByIdAsync(text); if (item) ctx.collectionsById.set(text, item); });
    else if (kind === 'animation') names.style = true;
    else if (kind === 'component') problems.push({...designOpsFailure(designOpsError('unknown-ref', `"${text}" is not a component id, a library key or a name declared earlier`, text), row.index, row.op)});
    else names[kind] = true;
  }
  if (ctx.rows.some(({op}) => op.op === 'style-create')) names.style = true;
  if (ctx.rows.some(({op}) => ['collection-create', 'collection-extend', 'variable-create'].includes(op.op))) names.collection = true;
  if (ctx.rows.some(({op}) => op.clearOverrides || (op.op === 'collection-set' && op.name))) names.collection = true;
  if (names.style) jobs.push(designOpsLoadStyles(ctx));
  if (names.variable || names.collection) jobs.push(designOpsLoadVariables(ctx));
  jobs.push(designOpsLoadNodes(ctx, ids));
  const asset = {index: null, op: null};
  for (const name of need.media) {
    guard(asset, name, 'bad-asset', async () => {
      const {kind, base64} = ctx.payload.assets[name], bytes = figma.base64Decode(base64);
      if (!bytes || !bytes.length) throw Error(`Asset "${name}" is empty`);
      if (ctx.payload.dryRun) ctx.media.set(name, 'dry-run');
      else if (kind === 'image') ctx.media.set(name, figma.createImage(bytes).hash);
      else { designOpsRequire(figma, 'createVideoAsync'); ctx.media.set(name, (await figma.createVideoAsync(bytes)).hash); }
    });
  }
  for (const id of need.shaders) guard(asset, id, 'unknown-shader', async () => { designOpsRequire(figma, 'importShaderById'); await figma.importShaderById(id); });
  for (const type of need.brushes) guard(asset, type, 'unsupported-in-this-figma', async () => { designOpsRequire(figma, 'loadBrushesAsync'); await figma.loadBrushesAsync(type); });
  await Promise.all(jobs);
  // Changing the order of pages needs none of their layers.
  const inner = new Set(need.refs.filter(({row}) => !row.op || row.op.op !== 'page-move').map(({text}) => text));
  const pages = await designOpsLoadPages(ctx, [...ctx.nodes].filter(([id]) => inner.has(id)).map(([, node]) => node));
  if (pages.length) designOpsWarn(ctx, 'other-page', pages[0].id, `The batch also uses layers of ${pages.length} page(s) that are not open`);
  if (need.keys.size) await designOpsFindKeys(ctx, need.keys, pages, problems);
  for (const {kind, text, type, row} of need.refs) {
    if (kind !== 'node') continue;
    if (!ctx.nodes.has(text)) problems.push(designOpsFailure(designOpsError('unknown-ref', `Node "${text}" was not found`, text), row.index, row.op));
  }
  const checked = new Set();
  for (const {kind, text, type, row} of need.refs) {
    if (!['style', 'variable', 'collection'].includes(kind) || checked.has(kind + type + text)) continue;
    checked.add(kind + type + text);
    // Names made or renamed by this batch exist only while it runs.
    if (kind === 'variable' ? [...need.made.variable].some(name => text.endsWith('/' + name)) || [...need.made.collection].some(name => text.startsWith(name + '/')) : need.made[kind].has(text)) continue;
    try {
      if (kind === 'style') designOpsStyle(ctx, text, type);
      else if (kind === 'variable') designOpsVariable(ctx, text);
      else designOpsCollection(ctx, text);
    } catch (error) { if (!problems.some(item => item.target === text)) problems.push(designOpsFailure(error, row.index, row.op)); }
  }
}

/* Keys are plugin data on the layers of the plan's page, or of a page that this batch addresses. A keyed frame that an earlier run
   turned into a component, and a component that it put into a set, are found again as they are now. */
async function designOpsFindKeys(ctx, keys, pages, problems) {
  const {figma} = ctx, found = new Map();
  const names = [DESIGN_OPS_KEY, DESIGN_OPS_SOURCE_KEY], now = new Map(), copies = new Map();
  const add = node => { for (const name of names) { const key = node.getPluginData(name); if (keys.has(key)) designOpsIndexAdd(found, key, node); } };
  const wantsPage = ctx.rows.some(({op}) => op.key && (op.type === 'PAGE' || op.type === 'PAGE_DIVIDER'));
  const roots = [ctx.page, ...pages];
  if (wantsPage) {
    figma.root.children.forEach(add);
    for (const page of [...found.values()].flat()) if (!roots.some(item => item.id === page.id)) { await designOpsLoadPage(page); roots.push(page); }
  }
  const skip = figma.skipInvisibleInstanceChildren;
  figma.skipInvisibleInstanceChildren = true;
  const scan = root => root.findAllWithCriteria({pluginData: {keys: names}}).filter(node => !designOpsSealed(node)).forEach(add);
  try {
    roots.forEach(scan);
    for (const node of await designOpsFindMoved(ctx, [...keys].filter(key => !found.has(key)))) {
      if ([...found.values()].flat().some(item => item.id === node.id)) continue;
      add(node);
      if (typeof node.findAllWithCriteria === 'function') scan(node);
      designOpsWarn(ctx, 'moved-to-other-page', node.id, `"${node.name}" was made on this page and is now on page "${designOpsPageOf(node).name}"; it is updated there`);
    }
  } finally { figma.skipInvisibleInstanceChildren = skip; }
  const converted = new Set(ctx.rows.filter(({op}) => op.op === 'component-from').map(({op}) => op.target));
  for (const {op, index} of ctx.rows) {
    if (op.op === 'component-from' && op.key === undefined && now.has(op.target) && now.get(op.target).type === 'COMPONENT') { ctx.again.add(now.get(op.target).id); now.set(op.as, now.get(op.target)); }
    if (op.op === 'variants') designOpsFindStanding(ctx, op, now, found.get(op.key) || []);
    if (op.key === undefined || !designOpsMakesLayer(op.op)) continue;
    const type = op.op === 'clone' ? (ctx.nodes.get(op.target) || {}).type : op.op === 'create' ? {SVG: 'FRAME', PAGE_DIVIDER: 'PAGE'}[op.type] || op.type : DESIGN_OPS_MADE_TYPES[op.op], all = found.get(op.key) || [];
    const fits = node => type === undefined || node.type === type || (type === 'FRAME' && node.type === 'COMPONENT' && converted.has(op.as));
    let same = all.filter(fits);
    // The slots of an instance show the layers of its component, keys included.
    if (same.length > 1 && same.some(node => !node.id.startsWith('I'))) same = same.filter(node => !node.id.startsWith('I'));
    // Someone duplicated the layer in the editor: the first one is still the one that this batch means.
    const own = same.filter(node => node.getPluginData(DESIGN_OPS_KEY_OWNER) === node.id);
    if (same.length > 1 && own.length === 1) { for (const node of same) if (node !== own[0]) copies.set(node.id, node); same = own; }
    // Instances of a keyed component inherit its key.
    const other = all.filter(node => !fits(node) && node.type !== 'INSTANCE');
    if (same.length === 1) {
      const [node] = same;
      ctx.keyed.set(op.key, node);
      ctx.prefetched.add(node.id);
      if (op.as) now.set(op.as, node);
      if (op.op === 'component-from') {
        const source = now.get(op.target) || ctx.nodes.get(op.target);
        ctx.again.add(node.id);
        if (source && source.id !== node.id) problems.push(designOpsFailure(designOpsError('key-in-use', `The key "${op.key}" belongs to component ${node.id}, not to ${source.id}`, op.key), index, op));
        // The id of the frame ended when it became a component.
        else if (!source && DESIGN_OPS_NODE_ID.test(op.target)) ctx.nodes.set(op.target, node);
      }
    } else if (same.length || other.length) {
      problems.push(designOpsFailure(same.length ? designOpsError('ambiguous-key', `${same.length} layers carry the key "${op.key}": ${same.slice(0, 8).map(node => `${node.id} "${node.name}"`).join(', ')}; delete the copies, or address one of them by id and leave out the key`, op.key)
        : designOpsError('key-type-mismatch', `The key "${op.key}" belongs to a ${other[0].type}, not a ${type}`, op.key), index, op));
    }
  }
  for (const node of ctx.keyed.values()) if (node.parent) ctx.settled.add(node.parent.id);
  if (copies.size) {
    const rows = [...copies.values()].filter(node => { for (let at = node.parent; at; at = at.parent) if (copies.has(at.id)) return false; return true; });
    designOpsWarn(ctx, 'copied-key', rows[0].id, `Copies of layers that this batch updates were left alone: ${rows.slice(0, 10).map(node => `${node.id} "${node.name}"`).join(', ')}${rows.length > 10 ? ` and ${rows.length - 10} more` : ''}`);
  }
}

function designOpsKeyIndex(page) {
  try { const rows = JSON.parse(page.getPluginData(DESIGN_OPS_KEY_INDEX) || '{}'); return designOpsIsObject(rows) ? rows : {}; }
  catch (_) { return {}; }
}

/* Keyed components and screens that an earlier run made on this page and that now lie on another one. */
async function designOpsFindMoved(ctx, keys) {
  const index = designOpsKeyIndex(ctx.page);
  const nodes = (await Promise.all(keys.filter(key => designOpsHas(index, key)).map(key => ctx.figma.getNodeByIdAsync(index[key]))))
    .filter(node => node && !node.removed && node.getPluginData(DESIGN_OPS_KEY) && designOpsPageOf(node));
  await designOpsLoadPages(ctx, nodes);
  return nodes;
}

function designOpsWriteKeyIndex(ctx) {
  const index = designOpsKeyIndex(ctx.page), before = JSON.stringify(index);
  // A variant is found through its set.
  for (const [key, node] of ctx.keyed) if (!node.removed && node.parent && node.parent.type !== 'COMPONENT_SET' && node.getPluginData(DESIGN_OPS_KEY) === key && (['PAGE', 'SECTION'].includes(node.parent.type) || ['COMPONENT', 'COMPONENT_SET'].includes(node.type))) { delete index[key]; index[key] = node.id; }
  for (let rows = Object.entries(index).slice(-DESIGN_OPS_LIMITS.maxOps); ; rows = rows.slice(Math.ceil(rows.length / 2))) {
    const after = JSON.stringify(Object.fromEntries(rows));
    // Figma refuses an entry over 100 kB. The oldest keys go then; finished work must not roll back for a list.
    try { if (after !== before) ctx.page.setPluginData(DESIGN_OPS_KEY_INDEX, after); return; }
    catch (error) { if (!rows.length) return designOpsWarn(ctx, 'key-index-failed', ctx.page.id, String(error.message || error)); }
  }
}

/* Variants of an earlier run stay in their set while the operations that made them run again. */
function designOpsFindStanding(ctx, op, now, sets) {
  const nodes = op.targets.map(ref => now.get(ref) || ctx.nodes.get(ref)).filter(Boolean);
  for (const node of nodes) {
    const {parent} = node;
    if (parent && parent.type === 'COMPONENT_SET' && (sets.some(set => set.id === parent.id) || (nodes.length === op.targets.length && designOpsSetOf(nodes)))) ctx.standing.add(node.id);
  }
}

/* Fonts a write needs must load; fonts only a rollback needs may be missing, and Figma undo then takes over. */
async function designOpsPrefetchFonts(ctx, problems) {
  const {props: specs, textBind} = designOpsTables(), wanted = [], spare = [], held = new Map(), scanned = new Set();
  // Figma refuses to place, copy or lay out a layer while a font of a text inside it is not loaded.
  const inside = nodes => { for (const node of nodes) if (node && !scanned.has(node.id)) { scanned.add(node.id); for (const font of designOpsSubtreeFonts(node)) held.set(designOpsFontKey(font), {font, node}); } };
  const main = ref => { const node = ctx.components.get(ref) || real(ref); return node && node.type === 'COMPONENT_SET' ? node.defaultVariant : node; };
  const styleFont = value => { try { return designOpsPlain(designOpsStyle(ctx, value, 'TEXT').fontName); } catch (_) { return null; } };
  const need = (row, fonts) => fonts.filter(Boolean).forEach(font => wanted.push({row, font}));
  const real = ref => ctx.names.has(ref) ? null : ref === 'page' ? null : ctx.nodes.get(ref);
  for (const row of ctx.rows) {
    const {op} = row, {props} = op, refs = op.targets || (op.target === undefined || op.target === null ? [] : [op.target]);
    const nodes = refs.map(real).filter(Boolean), texts = nodes.filter(designOpsIsText);
    if (['create', 'set', 'clone', 'group', 'flatten'].includes(op.op) && props) need(row, [props.fontName, props.textStyle && styleFont(props.textStyle)]);
    if (op.op === 'create' && (op.type === 'TEXT' || op.type === 'TEXT_PATH')) need(row, [DESIGN_OPS_DEFAULT_FONT]);
    if (op.op === 'style-create' && op.kind === 'TEXT') need(row, [DESIGN_OPS_DEFAULT_FONT, props && props.fontName]);
    if (op.op === 'style-set' && Object.keys(props).some(name => name === 'bind' || (specs[name] && specs[name].font))) need(row, [styleFont(op.style), props.fontName]);
    for (const range of op.ranges || []) need(row, [range.props && range.props.fontName, range.props && range.props.textStyle && styleFont(range.props.textStyle)]);
    if (op.op === 'set' || op.op === 'clone' || op.op === 'text-range' || op.op === 'text-edit') {
      const names = props ? Object.keys(props).flatMap(name => name === 'bind' && designOpsIsObject(props.bind) ? Object.keys(props.bind) : [name]) : [];
      const uses = op.op.startsWith('text-') || names.some(name => (specs[name] && specs[name].font) || textBind.has(name) || ['width', 'height', 'layoutSizingHorizontal', 'layoutSizingVertical'].includes(name));
      const replaces = !!props && (!!props.fontName || !!props.textStyle);
      for (const text of texts) for (const font of designOpsTextFonts(text)) if (uses && !replaces) need(row, [font]); else spare.push(font);
    }
    if (op.op === 'rescale') need(row, nodes.flatMap(designOpsSubtreeFonts));
    if (['instance-props', 'instance-swap', 'instance-detach', 'instance-reset', 'move', 'clone', 'ungroup', 'component-from', ...DESIGN_OPS_GATHERING].includes(op.op)) inside(nodes);
    if (op.component !== undefined) inside([main(designOpsRefText(op.component))]);
    if (op.op === 'set' && Object.keys(props).some(name => !DESIGN_OPS_PAINT_ONLY.includes(name))) inside(nodes.filter(node => node.children && node.children.length && (node.type !== 'PAGE' || props.modes)));
    if (designOpsMakesLayer(op.op) && op.key !== undefined && ctx.keyed.has(op.key)) inside([ctx.keyed.get(op.key)].filter(node => node.children && node.children.length));
  }
  const failed = new Set((await designOpsLoadFonts(ctx, [...wanted.map(item => item.font), ...spare, ...[...held.values()].map(item => item.font)])).map(designOpsFontKey));
  if (!failed.size) return;
  for (const [key, {font, node}] of held) if (failed.has(key)) designOpsWarn(ctx, 'font-unavailable', node.id, `The font "${font.family}/${font.style || ''}" of a text in "${node.name}" could not be loaded; Figma can refuse to change that text`);
  for (const {row, font} of wanted) {
    const key = designOpsFontKey(font);
    if (failed.delete(key)) problems.push(designOpsFailure(await designOpsFontError(ctx, font), row.index, row.op));
  }
}

/* ---- 3. preflight: a model of types, parents and auto layout, moved forward operation by operation ---- */
function designOpsCheckValue(name, spec, value, type) {
  const fail = text => { throw designOpsError('invalid-value', `${name} ${text}`); };
  if (value === undefined) return fail('has no value');
  if (value === null) return spec.nullable || spec.shape === 'DevStatus' ? undefined : fail('cannot be null');
  if (spec.value === 'number' && !Number.isFinite(value)) fail('must be a number');
  if (spec.value === 'string' && typeof value !== 'string') fail('must be text');
  if (spec.value === 'boolean' && typeof value !== 'boolean') fail('must be true or false');
  if (spec.value === 'enum' && !spec.enum.includes(value)) fail(`must be one of ${spec.enum.join(', ')}`);
  if (spec.value === 'styleRef' && designOpsRefText(value) === null) fail('needs {"$style": name}');
  if (spec.value === 'modes' && !designOpsIsObject(value)) fail('must be an object');
  if (/Array</.test(spec.shape || '') && !Array.isArray(value)) fail('must be a list');
  if (spec.value === 'bindings') designOpsCheckBind(value, type === 'TEXT' || type === 'TEXT_PATH', true, type);
}

function designOpsCheckBind(value, text, node, type) {
  const {nodeBind, textBind} = designOpsTables();
  if (!designOpsIsObject(value)) throw designOpsError('invalid-value', 'bind must be an object');
  for (const field of Object.keys(value)) {
    if (!((node && nodeBind.has(field)) || (text && textBind.has(field)))) throw designOpsError('invalid-value', `"${field}" cannot be bound to a variable here`);
    const spec = DESIGN_OPS_CONTRACT.props[field];
    if (type && spec && !spec.on.includes(type)) throw designOpsError('invalid-value', `${field} does not exist on ${type}, so it cannot be bound`);
    if (value[field] !== null && !designOpsVarRef(value[field])) throw designOpsError('invalid-value', `bind.${field} needs {"$var": name} or null`);
  }
}

function designOpsPreflight(ctx, problems) {
  const {props: specs, styleProps, ranges} = designOpsTables(), containers = DESIGN_OPS_CONTRACT.nodeTypes.containers;
  const names = new Map(), seen = new Map(), styles = new Map();
  const real = node => {
    if (!node) return null;
    if (!seen.has(node.id)) {
      seen.set(node.id, {type: node.type, flow: node.layoutMode || 'NONE', positioning: node.layoutPositioning, name: node.name, autoTracks: node.gridAutoTracks, autoCells: node.gridItemsPositioning, node, up: undefined});
    }
    return seen.get(node.id);
  };
  const above = item => { if (item.up === undefined) item.up = item.node ? real(item.node.parent) : null; return item.up; };
  // A layer inside something that this batch makes, for instance "button/Icon"; only the run can say what it is.
  const within = ref => {
    const start = typeof ref === 'string' ? designOpsPathStart(ref, name => names.has(name) || ctx.nodes.has(name)) : null;
    return start === null ? null : names.has(start) ? {node: null, up: {node: null, up: null}} : real(designOpsPathNode(ctx, ref));
  };
  const find = ref => names.get(ref) || (ref === 'page' ? real(ctx.page) : ctx.nodes.has(ref) ? real(ctx.nodes.get(ref)) : within(ref));
  const results = new Set(), changesProps = ctx.rows.some(({op}) => op.op === 'prop-edit' || op.op === 'prop-delete');
  const sealedParent = item => !!item && !!item.node && designOpsSealedParent(item.node);
  const checkProps = (item, props, target) => {
    const sealed = !!item.node && designOpsSealed(item.node);
    for (const name of Object.keys(props || {})) {
      const spec = specs[name];
      if (!spec) throw designOpsError('unknown-prop', `There is no property "${name}"`, target);
      if (item.type && !spec.on.includes(item.type)) {
        const refused = (DESIGN_OPS_CONTRACT.refusedProps[item.type] || {})[name];
        throw designOpsError('wrong-receiver', `A ${item.type} has no ${name}${refused ? ': ' + refused : ''}`, target);
      }
      if (sealed && DESIGN_OPS_SEALED_PROPS.includes(name)) throw designOpsError('instance-sublayer', `${name} cannot be changed inside an instance`, target);
      designOpsCheckValue(name, spec, props[name], item.type);
    }
    if (!props) return;
    if (props.layoutMode === 'GRID' && item.type === 'SLOT') throw designOpsError('invalid-value', 'A slot cannot use grid layout', target);
    const flow = props.layoutMode === undefined ? item.flow : props.layoutMode, positioning = props.layoutPositioning === undefined ? item.positioning : props.layoutPositioning;
    const parent = above(item), outside = !parent || parent.flow === 'NONE';
    if (props.name !== undefined) item.name = props.name;
    if (props.gridAutoTracks !== undefined) item.autoTracks = props.gridAutoTracks;
    if (props.gridItemsPositioning !== undefined) item.autoCells = props.gridItemsPositioning;
    if (props.gridRowCount !== undefined && item.autoTracks === 'ROWS') throw designOpsError('automatic-grid', 'gridRowCount cannot be set while gridAutoTracks is ROWS; Figma counts the rows. Set gridAutoTracks to NONE first', target);
    if (props.gridCell !== undefined && parent && parent.autoCells === 'ROW_AUTO_FLOW') throw designOpsError('automatic-grid', 'gridCell cannot be set while the grid uses gridItemsPositioning ROW_AUTO_FLOW; use the order of the layers, or set it to MANUAL first', target);
    if (props.layoutPositioning === 'ABSOLUTE' && outside) throw designOpsError('absolute-needs-auto-layout', 'layoutPositioning ABSOLUTE needs an auto-layout parent', target);
    for (const name of ['layoutSizingHorizontal', 'layoutSizingVertical']) {
      if (props[name] === 'FILL' && (outside || positioning === 'ABSOLUTE')) throw designOpsError('fill-needs-auto-layout', `${name} FILL needs an auto-layout parent and normal flow`, target);
      if (props[name] === 'HUG' && item.type !== 'TEXT' && flow === 'NONE') throw designOpsError('hug-needs-auto-layout', `${name} HUG works on auto-layout frames and text only`, target);
    }
    for (const name of ['minWidth', 'maxWidth', 'minHeight', 'maxHeight']) {
      if (typeof props[name] === 'number' && flow === 'NONE' && outside) throw designOpsError('limit-needs-auto-layout', `${name} works on auto-layout frames and their children only`, target);
    }
    item.flow = flow;
    item.positioning = positioning;
  };
  // A name that the batch frees first can be taken again.
  const frees = ctx.rows.some(({op}) => /^(style|variable|collection)-(set|delete)$/.test(op.op) && (op.name !== undefined || op.op.endsWith('delete') || (op.props && op.props.name !== undefined)));
  for (const {op, index} of ctx.rows) {
    try {
      if (DESIGN_OPS_NAMED[op.op] && (op.ifExists || 'error') === 'error' && !frees && (op.collection === undefined || ctx.collectionsById.has(designOpsRefText(op.collection)) || ctx.collectionsByName.has(designOpsRefText(op.collection)))) {
        designOpsExisting(ctx, op, op.op.slice(0, op.op.indexOf('-')), DESIGN_OPS_NAMED[op.op](ctx, op));
      }
      const refs = op.targets || (op.target === undefined || op.target === null ? [] : [op.target]), targets = op.op === 'data-set' ? [] : refs.map(find);
      refs.forEach((ref, at) => {
        const item = targets[at];
        if (!item) { if (op.op !== 'data-set') throw designOpsError('wrong-ref-kind', `"${ref}" is not a layer`, ref); return; }
        const allowed = DESIGN_OPS_CONTRACT.ops[op.op].on;
        if (allowed && item.type && !allowed.includes(item.type) && !(item.node && ctx.again.has(item.node.id))) throw designOpsError('wrong-receiver', `"${op.op}" does not work on a ${item.type}`, ref);
        if (DESIGN_OPS_STRUCTURAL.includes(op.op) && item.node && designOpsSealed(item.node)) throw designOpsError('instance-sublayer', `"${op.op}" cannot change the layers of an instance`, ref);
        if (op.op === 'prop-add' && item.type === 'COMPONENT' && above(item) && above(item).type === 'COMPONENT_SET') throw designOpsError('variant-component', 'Add the property to the component set, not to one variant', ref);
      });
      const parentRef = op.parent, parent = parentRef === undefined ? null : find(parentRef);
      if (parentRef !== undefined && !parent) throw designOpsError('wrong-ref-kind', `"${parentRef}" is not a layer`, parentRef);
      if (parent && parent.type && !containers.includes(parent.type)) throw designOpsError('not-a-container', `A ${parent.type} cannot hold layers`, parentRef);
      if (sealedParent(parent)) throw designOpsError('instance-sublayer', 'Layers cannot be added to an instance outside its slots', parentRef);
      if (op.expect) for (const item of targets) if (item.node) designOpsCheckExpect(ctx, item.node, op.expect);
      if (DESIGN_OPS_GATHERING.includes(op.op)) {
        const holder = (item, from) => { for (let at = from; at; at = above(at)) if (at === item) return true; return false; };
        targets.forEach((item, at) => {
          if (targets.some(other => other !== item && holder(item, above(other))) || holder(item, parent)) throw designOpsError('cannot-nest', `"${refs[at]}" holds another layer of this operation; "${op.op}" needs layers that lie beside each other`, refs[at]);
        });
      }
      let made = null;
      if (op.op === 'create') {
        const type = {SVG: 'FRAME', PAGE_DIVIDER: 'PAGE'}[op.type] || op.type, old = op.key === undefined ? null : ctx.keyed.get(op.key);
        made = old ? real(old) : {type, flow: op.type === 'INSTANCE' ? undefined : 'NONE', positioning: 'AUTO', node: null, up: type === 'PAGE' ? null : parent || real(ctx.page)};
        if (old && parent) made.up = parent;
        if (op.type === 'TEXT_PATH') results.delete(find(op.vector));
      } else if (op.op === 'clone' && op.key !== undefined && ctx.keyed.has(op.key)) {
        made = real(ctx.keyed.get(op.key));
        if (parent) made.up = parent;
      } else if (op.op === 'clone') {
        const [source] = targets;
        made = {name: source.name, type: source.type === 'SLOT' ? 'FRAME' : source.type, flow: source.flow, positioning: source.positioning, node: null, up: parent || above(source)};
      } else if (op.op === 'component-from' && targets[0].node && ctx.again.has(targets[0].node.id)) [made] = targets;
      else if (DESIGN_OPS_MADE_TYPES[op.op] && op.key !== undefined && ctx.keyed.has(op.key)) {
        made = real(ctx.keyed.get(op.key));
        if (op.op === 'variants') for (const item of targets) item.up = made;
      } else if (DESIGN_OPS_MADE_TYPES[op.op]) {
        const [source] = targets, inside = op.op === 'slot-create' ? source : parent || above(source);
        made = {type: DESIGN_OPS_MADE_TYPES[op.op], flow: op.op === 'component-from' ? source.flow : ['slot-create', 'instance-detach'].includes(op.op) ? undefined : 'NONE',
          positioning: source.positioning, node: null, up: inside};
        if (['group', 'boolean', 'transform-group', 'variants'].includes(op.op)) for (const item of targets) item.up = made;
        // What was inside the source is inside the result now.
        if (['component-from', 'instance-detach'].includes(op.op)) for (const item of targets) item.up = made;
        if (op.op === 'flatten') for (const item of targets) results.delete(item);
      }
      if (op.op === 'variants') made.axes = targets.flatMap(item => String(item.name || '').split(',').map(part => part.split('=')[0].trim()));
      if (made) results.add(made);
      if (op.op === 'prop-add' && (op.ifExists || 'error') === 'error' && !changesProps) {
        const [item] = targets, taken = [...(item.axes || []), ...designOpsPropertyNames(item.node)];
        if (taken.includes(op.name)) throw designOpsError('already-exists', `The component property "${op.name}" already exists${(item.axes || []).includes(op.name) ? ' as a variant property' : ''}; use another name${op.type === 'VARIANT' ? '' : ' or "ifExists"'}`, op.name);
        item.axes = [...(item.axes || []), op.name];
      }
      if (made) checkProps(made, op.props, op.as);
      else if (op.op === 'set') targets.forEach((item, at) => checkProps(item, op.props, refs[at]));
      designOpsCheckCollection(ctx, op);
      if (DESIGN_OPS_CONTRACT.ops[op.op].last) designOpsCheckLast(ctx, op, targets, results, above);
      if (op.op === 'move') {
        for (let at = parent; at; at = above(at)) if (targets.includes(at)) throw designOpsError('cannot-nest', 'A layer cannot be moved into itself', parentRef);
        for (const item of targets) { item.up = parent; if (parent.flow === 'NONE') item.positioning = 'AUTO'; }
      }
      if (made && op.as) names.set(op.as, made);
      if (op.op === 'style-create' || op.op === 'style-set') {
        let kind = op.kind;
        if (op.op === 'style-create') { if (op.as) styles.set(op.as, kind); styles.set(op.name, kind); }
        else kind = styles.get(designOpsRefText(op.style)) || designOpsStyleKind(designOpsStyle(ctx, op.style));
        for (const name of Object.keys(op.props || {})) {
          if (name === 'bind' && kind === 'TEXT') { designOpsCheckBind(op.props.bind, true, false); continue; }
          if (!styleProps[name] || !styleProps[name].on.includes(kind)) throw designOpsError(styleProps[name] ? 'wrong-receiver' : 'unknown-prop', `A ${kind} style has no ${name}`);
          designOpsCheckValue(name, styleProps[name], op.props[name], null);
        }
      }
      for (const range of op.ranges || []) {
        for (const name of Object.keys(range.props || {})) if (!ranges[name]) throw designOpsError('unknown-prop', `A text range has no ${name}`);
        if (range.props && range.props.bind) designOpsCheckBind(range.props.bind, true, false);
      }
    } catch (error) { problems.push(designOpsFailure(error, index, op)); }
  }
}

function designOpsPropertyNames(node) {
  // Figma refuses to list the properties of a component set that has an error.
  try { return Object.keys(node && node.componentPropertyDefinitions || {}).map(key => key.includes('#') ? key.slice(0, key.lastIndexOf('#')) : key); }
  catch (_) { return []; }
}

/* Deletes run last, because only the undo of Figma takes them back. One that hits a result of the batch would remove it unseen. */
function designOpsCheckLast(ctx, op, targets, results, above) {
  const refuse = (what, target) => {
    throw designOpsError('deletes-own-result', `${what} is also made or updated by this batch, and deletes always run last, so the result would be lost. Delete it in a batch of its own first, or change it in place without the delete`, target);
  };
  if (op.op === 'delete') {
    for (const item of targets) if (item.node) for (const result of results) for (let at = result; at; at = above(at)) if (at === item) refuse(`Layer ${item.node.id} "${item.node.name}"`, item.node.id);
    return;
  }
  const found = work => { try { return work(); } catch (_) { return null; } };
  // Names of the batch stand for something new; only what the file has already can be hit by accident.
  const collectionName = ref => {
    const text = designOpsRefText(ref), row = ctx.rows.find(item => item.op.op === 'collection-create' && item.op.as === text), known = row ? null : found(() => designOpsCollection(ctx, ref));
    return row ? row.op.name : known ? known.name : text;
  };
  const makes = (...names) => ctx.rows.map(row => row.op).filter(row => names.includes(row.op));
  if (op.op === 'style-delete') {
    const style = found(() => designOpsStyle(ctx, op.style));
    if (style && makes('style-create').some(row => row.name === style.name && row.kind === designOpsStyleKind(style))) refuse(`The style "${style.name}"`, style.id);
  } else if (op.op === 'variable-delete') {
    const variable = found(() => designOpsVariable(ctx, op.variable)), collection = variable && ctx.collectionsById.get(variable.variableCollectionId);
    if (collection && makes('variable-create').some(row => row.name === variable.name && collectionName(row.collection) === collection.name)) refuse(`The variable "${collection.name}/${variable.name}"`, variable.id);
  } else {
    const collection = found(() => designOpsCollection(ctx, op.collection));
    if (!collection) return;
    if (op.op === 'collection-delete') {
      if (makes('collection-create').some(row => row.name === collection.name) || makes('variable-create', 'mode-add').some(row => collectionName(row.collection) === collection.name)) refuse(`The collection "${collection.name}"`, collection.id);
    } else {
      const mode = (collection.modes.find(row => row.modeId === op.mode) || {name: op.mode}).name;
      if (makes('mode-add').some(row => row.name === mode && collectionName(row.collection) === collection.name) || makes('collection-create').some(row => row.name === collection.name && (row.modes || []).includes(mode))) refuse(`The mode "${collection.name}/${mode}"`, collection.id);
    }
  }
}

/* Another set of tokens can have the same name; its modes tell the two apart. */
function designOpsCheckCollection(ctx, op) {
  if (op.op !== 'collection-create' || op.ifExists !== 'update' || !(op.modes || []).length) return;
  const found = (ctx.collectionsByName.get(op.name) || []).filter(item => !item.isExtension);
  if (found.length !== 1 || ctx.rows.some(row => row.op.op === 'mode-rename')) return;
  const modes = found[0].modes.map(mode => mode.name);
  if (!op.modes.some(name => modes.includes(name))) {
    throw designOpsError('collection-mismatch', `The file already has another collection "${op.name}" with the modes ${modes.join(', ')}, and none of them is ${op.modes.join(' or ')}. Use another name for yours, or rename its modes first`, found[0].id);
  }
}

function designOpsCheckExpect(ctx, node, expect, skip) {
  for (const name of Object.keys(expect)) {
    if (skip && skip(name)) continue;
    const spec = DESIGN_OPS_CONTRACT.props[name];
    if (!spec) throw designOpsError('unknown-prop', `There is no property "${name}"`, node.id);
    let wanted = expect[name];
    if (spec.value === 'styleRef') wanted = wanted === null ? null : designOpsStyle(ctx, wanted, spec.style).id;
    else if (['fills', 'strokes', 'backgrounds'].includes(name)) wanted = designOpsPaints(ctx, wanted, node);
    else if (name === 'effects') wanted = wanted.map(effect => designOpsEffect(ctx, effect));
    else if (name === 'bind') wanted = Object.fromEntries(Object.keys(wanted).map(field => [field, wanted[field] === null ? null : designOpsVariable(ctx, wanted[field]).id]));
    else wanted = designOpsResolve(ctx, wanted);
    const actual = designOpsActual(node, name, wanted);
    if (!designOpsFits(name, wanted, actual)) throw designOpsError('expect-mismatch', `${name} is ${JSON.stringify(actual === undefined ? null : actual).slice(0, 120)}, not the expected value; read the layer again`, node.id);
  }
}

/* ---- 5. verification ---- */
function designOpsActual(node, name, wanted) {
  const spec = DESIGN_OPS_CONTRACT.props[name];
  if (spec.reads) return designOpsPlain(node[spec.reads]);
  if (name === 'gridCell') return designOpsReadField(node, 'gridCell');
  if (name === 'reactions') return designOpsReadField(node, 'reactions');
  if (name === 'bind') {
    const result = {};
    for (const field of Object.keys(wanted)) {
      // Figma stores a uniform radius or stroke binding on each corner or side.
      const parts = field === 'cornerRadius' ? DESIGN_OPS_CORNERS : field === 'strokeWeight' ? DESIGN_OPS_SIDES : [];
      result[field] = designOpsBoundId(node, field) || parts.map(part => designOpsBoundId(node, part)).find(Boolean) || null;
    }
    return result;
  }
  if (name === 'modes') { const all = node.explicitVariableModes || {}; return Object.fromEntries(Object.keys(wanted).map(id => [id, all[id] || null])); }
  return designOpsPlain(node[name]);
}

function designOpsVerify(ctx) {
  const mismatches = [];
  for (const {node, props} of ctx.wanted.values()) {
    if (node.removed) continue;
    for (const [name, wanted] of props) {
      if (mismatches.length >= 100) return mismatches;
      // Figma rewrites paths, so their text differs from what was sent.
      if (name === 'vectorPaths' || name === 'vectorNetwork' || (name === 'scene3d' && node.scene3d === null)) continue;
      if ((name === 'width' || name === 'height') && (node.type === 'LINE' || (node[name === 'width' ? 'layoutSizingHorizontal' : 'layoutSizingVertical'] || 'FIXED') !== 'FIXED')) continue;
      const raw = node[(DESIGN_OPS_CONTRACT.props[name].reads) || name];
      // A mixed value is the work of a later text range.
      if (typeof raw === 'symbol') continue;
      const actual = designOpsActual(node, name, wanted);
      if (designOpsFits(name, wanted, actual)) continue;
      mismatches.push({target: node.id, prop: name, wanted: designOpsPlain(wanted), actual: actual === undefined ? null : actual});
    }
  }
  for (const row of ctx.ranges.values()) {
    if (row.node.removed || row.node.characters !== row.text) continue;
    for (const {name, start, end, value} of row.spans) {
      if (mismatches.length >= 100) return mismatches;
      const actual = designOpsRangeActual(row.node, name, start, end, value);
      if (actual !== undefined) mismatches.push({target: row.node.id, prop: name, range: [start, end], wanted: value, actual});
    }
  }
  return mismatches;
}

/* The first value in the range that is not the wanted one; undefined when all of it is right or cannot be read. */
function designOpsRangeActual(node, name, start, end, wanted) {
  const [kind, bound] = name.split('.'), field = kind === 'bind' ? 'boundVariables' : {textStyle: 'textStyleId', fillStyle: 'fillStyleId'}[name] || name;
  let segments;
  // An older Figma does not know every field here.
  try { segments = designOpsPlain(node.getStyledTextSegments([field], start, end)); } catch (_) { return undefined; }
  for (const segment of segments) {
    const actual = kind === 'bind' ? ((segment.boundVariables || {})[bound] || {id: null}).id : segment[field];
    if (!designOpsMatches(wanted, actual)) return actual === undefined ? null : actual;
  }
  return undefined;
}

/* ---- rollback ---- */
/* State that only Figma undo can bring back is still read, so that a failed undo is noticed. */
async function designOpsWitness(ctx, target, what, read) {
  const prior = designOpsPlain(await read());
  designOpsJournal(ctx, {target, what, undo: async () => { throw Error('only the undo of Figma can restore this'); }, check: async () => designOpsSame(prior, designOpsPlain(await read()))});
}

async function designOpsWitnessOp(ctx, op) {
  const {figma} = ctx, name = op.op;
  if (name === 'style-move') {
    const method = `getLocal${DESIGN_OPS_STYLE_KINDS[op.kind]}StylesAsync`;
    return designOpsWitness(ctx, designOpsRefText(op.style) || op.folder, 'style order', async () => (await figma[method]()).map(style => style.id));
  }
  if (name === 'mode-remove') {
    const collection = designOpsCollection(ctx, op.collection);
    return designOpsWitness(ctx, collection.id, 'modes', async () => ((await figma.variables.getVariableCollectionByIdAsync(collection.id)) || {modes: []}).modes);
  }
  if (name.startsWith('motion-entry')) {
    const style = designOpsStyle(ctx, op.style, 'ANIMATION');
    return designOpsWitness(ctx, style.id, 'animation entries', () => style.animationEntries);
  }
  const reads = {
    'prop-edit': node => node.componentPropertyDefinitions, 'prop-delete': node => node.componentPropertyDefinitions,
    'reorder-tracks': node => node.children.map(child => [child.id, child.gridRowAnchorIndex, child.gridColumnAnchorIndex]),
    'motion-track-remove': node => node.manualKeyframeTracks, 'motion-unapply': node => node.animationStyles,
    'instance-reset': node => [designOpsInstanceValues(node), designOpsOverrides(node)], 'slot-reset': node => node.children.map(child => child.id),
  }[name];
  if (reads) for (const node of designOpsTargets(ctx, op)) if (!ctx.created.has(node.id)) await designOpsWitness(ctx, node.id, name, () => node.removed ? null : reads(node));
}

async function designOpsExists(ctx, id) {
  const {figma} = ctx;
  if (id.startsWith('VariableCollectionId:')) return !!await figma.variables.getVariableCollectionByIdAsync(id);
  if (id.startsWith('VariableID:')) return !!await figma.variables.getVariableByIdAsync(id);
  if (id.startsWith('S:')) return !!await figma.getStyleByIdAsync(id);
  if (!DESIGN_OPS_NODE_ID.test(id)) return !!await figma.annotations.getAnnotationCategoryByIdAsync(id);
  const node = await figma.getNodeByIdAsync(id);
  return !!node && !node.removed;
}

const designOpsEntryHolds = async entry => { try { return !!await entry.check(); } catch (_) { return false; } };

/* Every saved value is the state at the moment it was saved, so each entry is checked right after its own step back, newest first.
   A value that is neither the saved one nor the one the batch left was written by someone else, and stays. */
async function designOpsRunJournal(ctx) {
  const holds = designOpsEntryHolds;
  const queue = ctx.journal.map((entry, at) => ({entry, at})).reverse(), waiting = new Set();
  let open = [];
  await designOpsFindEdits(ctx);
  for (const row of queue) {
    const {entry, at} = row;
    // The layer still holds something that an older step takes out of it first.
    if (entry.inside && !waiting.has(row) && !entry.inside.removed && designOpsForeign(ctx, entry.inside, false)) { waiting.add(row); queue.push(row); continue; }
    if (designOpsKeepUser(ctx, entry, at) || await holds(entry)) continue;
    let message = 'the value differs from the one before the batch';
    try { await entry.undo(); } catch (error) { message = String(error.message || error); }
    // A step can settle an open one: the size of a text returns with its font, which is saved separately.
    const left = [];
    for (const row of open) if (!await holds(row.entry)) left.push(row);
    open = left;
    // A layer of the batch only passes through its old places: what matters is that it is gone in the end.
    if ((entry.inside || !ctx.created.has(entry.target)) && !await holds(entry)) open.push({entry, message});
  }
  // Someone deleted a layer that the batch had changed. There is nothing to restore, and undo would take back all of their work.
  if (!ctx.undoOnly) {
    const left = [];
    for (const row of open) {
      const {target, what, holder} = row.entry, gone = target && !ctx.created.has(target) && !await designOpsExists(ctx, target).catch(() => true);
      if (gone) ctx.kept.set(designOpsFieldKey(target, 'removed'), {at: 0, target, what: 'delete', message: 'someone else deleted it while the batch ran, so it stays deleted'});
      else if (holder && holder.removed) ctx.kept.set(designOpsFieldKey(target, 'parent'), {at: 0, target, what, message: 'someone else deleted its old parent while the batch ran, so it stays where it is'});
      else left.push(row);
    }
    open = left;
  }
  return [...[...ctx.kept.values()].map(({at, ...row}) => row), ...open.map(({entry, message}) => ({target: entry.target, what: entry.what, message}))];
}

/* Figma undo takes back every change since the checkpoint, whoever made it, and nothing tells the plugin about changes by others. */
async function designOpsWarnConcurrent(ctx) {
  await designOpsFindEdits(ctx);
  const rows = [...ctx.kept.values()].map(({target, what}) => [target, what]);
  for (const entry of ctx.journal) if (entry.inside && !entry.inside.removed && designOpsForeign(ctx, entry.inside, true)) rows.push([entry.target, 'the layers inside']);
  for (const [target, what] of rows.slice(0, 20)) designOpsWarn(ctx, 'concurrent-edit', target, `Someone else changed ${what} while the batch ran; the undo of Figma took that back too`);
  ctx.kept.clear();
}

async function designOpsRollback(ctx) {
  const leftovers = async () => {
    const rows = [];
    for (const id of ctx.created.keys()) if (!ctx.prefetched.has(id) && !ctx.kept.has(designOpsFieldKey(id, 'create')) && await designOpsExists(ctx, id)) rows.push({target: id, what: 'create', message: 'a layer made by the batch is still there'});
    for (const id of [...ctx.deleted, ...ctx.deletedItems]) if (!await designOpsExists(ctx, id)) rows.push({target: id, what: 'delete', message: 'a deleted item did not come back'});
    return rows;
  };
  /* Whether Figma went back to the checkpoint. The receipt written before the first operation is gone then, unless undo leaves plugin
     data alone; so the traces of the batch count as well: what was made is gone, what was deleted is back, a changed value is the old one. */
  const undo = async () => {
    if (typeof ctx.figma.triggerUndo !== 'function') return {target: null, what: 'undo', message: 'This Figma version has no triggerUndo'};
    const traces = (await leftovers()).length, changed = [];
    for (const entry of ctx.journal) if (!await designOpsEntryHolds(entry)) changed.push(entry);
    // Without a change there is nothing to undo, and the last step could be one of the user.
    if (!traces && !changed.length) return null;
    if (!tried) await designOpsWarnConcurrent(ctx);
    try { ctx.figma.triggerUndo(); } catch (error) { return {target: null, what: 'undo', message: String(error.message || error)}; }
    ctx.undone = true;
    strategy = 'undo';
    designOpsWarn(ctx, 'undo-used', null, 'The undo of Figma took the batch back. It also takes back whatever you changed by hand in this file while the batch ran; check that work, or redo it');
    if (!designOpsReceipts(ctx.page).some(row => row.plan_id === ctx.plan.plan_id && row.status === 'running')) return null;
    if (!(await leftovers()).length) {
      if (traces) return null;
      for (const entry of changed) if (await designOpsEntryHolds(entry)) return null;
    }
    ctx.undone = false;
    return {target: null, what: 'undo', message: 'Figma did not return to the state before the batch'};
  };
  let strategy = 'journal', conflicts = [], tried = false;
  if (!ctx.undoOnly) {
    conflicts = [...await designOpsRunJournal(ctx), ...await leftovers()];
    // Undo would also take back what someone else changed.
    if (!conflicts.length || ctx.kept.size) return {strategy, conflicts: conflicts.slice(0, 100)};
    tried = true;
  }
  const failure = await undo();
  if (!failure) conflicts = await leftovers();
  else {
    strategy = 'undo';
    // Undo did not reach the checkpoint: restore by hand what can be restored.
    if (!tried) conflicts = [...await designOpsRunJournal(ctx), ...await leftovers()];
    if (conflicts.length) conflicts.unshift(failure);
  }
  return {strategy, conflicts: conflicts.slice(0, 100)};
}

/* ---- the batch ---- */
function designOpsRefs(ctx) {
  const refs = {}, types = {variable: 'VARIABLE', collection: 'COLLECTION', annotationCategory: 'ANNOTATION_CATEGORY'};
  for (const [name, {kind, value}] of ctx.names) {
    if (kind === 'property' || kind === 'motion') { refs[name] = {value}; continue; }
    // Reading anything of a deleted style, variable or layer throws; it has no reference to give.
    try { if (!value.removed) refs[name] = {id: value.id, type: types[kind] || (kind === 'style' ? designOpsStyleKind(value) : value.type)}; } catch (_) { continue; }
  }
  return refs;
}

function designOpsReject(ctx, result, problems) {
  // The first problem is the answer; the others save the caller a round trip each.
  problems.sort((a, b) => (a.index === null ? -1 : a.index) - (b.index === null ? -1 : b.index));
  [result.failed] = problems;
  for (const item of problems.slice(1, 50)) designOpsWarn(ctx, item.code, item.target, item.index === null ? item.message : `ops[${item.index}] ${item.op}: ${item.message}`);
  result.status = 'rejected';
  return designOpsFinish(ctx, result);
}

async function runDesignOps(figmaApi, page, plan) {
  const ctx = designOpsContext(figmaApi, page, plan), result = designOpsResult(ctx, 'rejected'), clock = designOpsClock(result.timing), problems = [];
  const expired = () => typeof plan.expires_at === 'number' && Date.now() * 0.001 >= plan.expires_at;
  designOpsUseSelection(ctx, problems);
  const {payload} = ctx;
  if (!Array.isArray(payload.ops) || !payload.ops.length || payload.ops.length > DESIGN_OPS_LIMITS.maxOps) {
    return designOpsReject(ctx, result, [designOpsFailure(designOpsError('invalid-shape', `A batch needs 1 to ${DESIGN_OPS_LIMITS.maxOps} operations`), null, null)]);
  }
  if (designOpsReceipts(page).some(row => row.plan_id === plan.plan_id && row.status === 'applied')) {
    designOpsReject(ctx, result, [designOpsFailure(designOpsError('already-applied', 'This plan was already applied; its changes are in the file'), null, null)]);
    result.safe_to_retry = false;
    return result;
  }
  try {
    const need = problems.length ? null : designOpsCollect(ctx, problems);
    if (!problems.length) await designOpsPrefetch(ctx, need, problems);
    if (!problems.length) designOpsPreflight(ctx, problems);
    if (!problems.length) await designOpsPrefetchFonts(ctx, problems);
    // Loading took a while; nothing waits between this look at the layers and the first write.
    if (!problems.length) for (const {op, index} of ctx.rows) {
      if (!op.expect) continue;
      try { for (const node of (op.targets || [op.target]).map(ref => ctx.nodes.get(ref)).filter(Boolean)) designOpsCheckExpect(ctx, node, op.expect); } catch (error) { problems.push(designOpsFailure(error, index, op)); }
    }
    if (!problems.length && expired()) problems.push(designOpsFailure(designOpsError('deadline-exceeded', 'The plan expired before the first write'), null, null));
  } catch (error) { problems.push(designOpsFailure(error, null, null)); }
  clock('resolve_ms');
  if (problems.length) return designOpsReject(ctx, result, problems);
  if (payload.dryRun) { result.status = 'checked'; return designOpsFinish(ctx, result); }

  const handlers = {...DESIGN_OPS_NODE_HANDLERS, ...DESIGN_OPS_LIBRARY_HANDLERS}, specs = designOpsTables().ops;
  try {
    figmaApi.commitUndo();
    // One change is certain from here on, so an undo can never reach past the checkpoint into the work of the user.
    designOpsWriteReceipt(page, plan.plan_id, 'running');
  } catch (error) { return designOpsReject(ctx, result, [designOpsFailure(error, null, null)]); }
  // The layers are done at this point; a receipt that cannot be written must not turn that into an error.
  const close = status => {
    try { designOpsWriteReceipt(page, plan.plan_id, status); figmaApi.commitUndo(); } catch (error) { designOpsWarn(ctx, 'receipt-failed', page.id, String(error.message || error)); }
  };
  for (const {op, index} of ctx.rows) {
    ctx.step += 1;
    try {
      if (expired()) throw designOpsError('deadline-exceeded', `The plan expired after ${result.applied} operations`);
      if (specs[op.op].inverse === 'undo') { await designOpsWitnessOp(ctx, op); designOpsNeedUndo(ctx, op.op); }
      await handlers[op.op](ctx, op);
      result.applied += 1;
      await designOpsStamp(ctx);
    } catch (error) { result.failed = designOpsFailure(error, index, op); await designOpsStamp(ctx); break; }
  }
  if (!result.failed) try { designOpsSettle(ctx); designOpsWriteKeyIndex(ctx); } catch (error) { result.failed = designOpsFailure(error, null, null); }
  if (result.failed) {
    result.rollback = await designOpsRollback(ctx);
    const clean = !result.rollback.conflicts.length;
    result.status = clean ? 'rolled-back' : 'rollback-conflict';
    result.safe_to_retry = clean;
    if (ctx.savedVersion) designOpsWarn(ctx, 'version-kept', null, 'The saved version stays in the version history');
    close(result.status);
    if (clean) result.applied = 0;
    else { result.touched = [...ctx.touched.values()].filter(node => !node.removed).map(node => node.id); result.refs = designOpsRefs(ctx); }
    clock('apply_ms');
    return designOpsFinish(ctx, result);
  }
  // The receipt belongs to the same undo step: undoing the batch also takes back the claim that it was applied.
  close('applied');
  clock('apply_ms');
  result.status = 'applied';
  result.safe_to_retry = false;
  result.refs = designOpsRefs(ctx);
  const deleted = [...new Set([...ctx.deleted, ...ctx.deletedItems])];
  result.deleted = deleted.slice(0, DESIGN_OPS_LIMITS.maxTargetsPerOp);
  if (deleted.length > result.deleted.length) designOpsWarn(ctx, 'deleted-more', null, `${deleted.length} items were deleted, counting what was inside them; the list holds the first ${result.deleted.length}`);
  result.reused = ctx.reused;
  // Everything below only reads: a failure here must not be mistaken for a failed batch.
  const read = async (code, work) => { try { await work(); } catch (error) { designOpsWarn(ctx, code, null, String(error.message || error)); } };
  await read('verify-failed', async () => {
    result.touched = [...ctx.touched.values()].filter(node => !node.removed).map(node => node.id);
    result.mismatches = designOpsVerify(ctx);
  });
  clock('verify_ms');
  if (payload.inspect) {
    await read('inspect-failed', async () => {
      const asked = designOpsIsObject(payload.inspect) ? payload.inspect : null;
      result.inspect = await designOpsInspect(ctx, asked ? asked.targets.map(ref => designOpsNode(ctx, ref)) : designOpsRoots(ctx), asked ? asked.depth : undefined, !!asked && asked.outline === true);
    });
  }
  clock('inspect_ms');
  if (payload.render) await read('render-failed', async () => { result.renders = await designOpsRender(ctx, payload.render); });
  clock('render_ms');
  return designOpsFinish(ctx, result);
}
