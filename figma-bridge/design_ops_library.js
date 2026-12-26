/* design-ops library: components, instances, slots, styles, variables, motion, annotations and file-level operations. */
const DESIGN_OPS_STYLE_KINDS = {PAINT: 'Paint', TEXT: 'Text', EFFECT: 'Effect', GRID: 'Grid', ANIMATION: 'CustomAnimation'};

/* ---- name indexes ---- */
function designOpsIndexAdd(index, name, item) {
  const list = index.get(name);
  if (list) list.push(item);
  else index.set(name, [item]);
}

function designOpsIndexDrop(index, name, item) {
  const list = (index.get(name) || []).filter(other => other.id !== item.id);
  if (list.length) index.set(name, list);
  else index.delete(name);
}

function designOpsAddStyle(ctx, style) { ctx.stylesById.set(style.id, style); designOpsIndexAdd(ctx.stylesByName, style.name, style); }
function designOpsAddCollection(ctx, collection) { ctx.collectionsById.set(collection.id, collection); designOpsIndexAdd(ctx.collectionsByName, collection.name, collection); }
function designOpsAddVariable(ctx, variable) {
  const collection = ctx.collectionsById.get(variable.variableCollectionId);
  ctx.variablesById.set(variable.id, variable);
  if (collection) designOpsIndexAdd(ctx.variablesByName, `${collection.name}/${variable.name}`, variable);
}

function designOpsRenameStyle(ctx, style, name) {
  designOpsIndexDrop(ctx.stylesByName, style.name, style);
  style.name = name;
  designOpsIndexAdd(ctx.stylesByName, name, style);
}

function designOpsRenameVariable(ctx, variable, name) {
  const collection = ctx.collectionsById.get(variable.variableCollectionId), prefix = collection ? collection.name + '/' : '';
  designOpsIndexDrop(ctx.variablesByName, prefix + variable.name, variable);
  variable.name = name;
  if (collection) designOpsIndexAdd(ctx.variablesByName, prefix + name, variable);
}

function designOpsRenameCollection(ctx, collection, name) {
  const variables = [...ctx.variablesById.values()].filter(variable => variable && variable.variableCollectionId === collection.id);
  for (const variable of variables) designOpsIndexDrop(ctx.variablesByName, `${collection.name}/${variable.name}`, variable);
  designOpsIndexDrop(ctx.collectionsByName, collection.name, collection);
  collection.name = name;
  designOpsIndexAdd(ctx.collectionsByName, name, collection);
  for (const variable of variables) designOpsIndexAdd(ctx.variablesByName, `${name}/${variable.name}`, variable);
}

/* Saves one value of a style, variable or collection. */
function designOpsSaveValue(ctx, target, what, read, write, loose) {
  const prior = designOpsPlain(read()), now = () => designOpsPlain(read());
  if (ctx.updating && !loose && !ctx.overwrote.has(`${target} ${what}`)) ctx.overwrote.set(`${target} ${what}`, {item: ctx.updating, what, prior});
  designOpsJournal(ctx, {target, what, prior, loose, read: () => ({value: now()}), undo: async () => { if (!designOpsSame(prior, now())) await write(prior); }, check: () => designOpsSame(prior, now())});
}

function designOpsChange(ctx, target, what, read, write, value) {
  if (designOpsHolds(value, designOpsPlain(read()))) return undefined;
  designOpsSaveValue(ctx, target, what, read, write);
  return write(value);
}

/* What "ifExists" makes of an item that the file already has under this name: nothing found makes a new one. */
function designOpsExisting(ctx, op, kind, found) {
  if (!found.length) return null;
  if (op.ifExists === undefined || op.ifExists === 'error') throw designOpsError('already-exists', `The ${kind} "${op.name}" already exists (${found[0].id || found[0]}); give "ifExists": "update" or "reuse"`, op.name);
  if (found.length > 1) throw designOpsError('ambiguous-ref', `${found.length} ${kind}s are named "${op.name}": ${found.slice(0, 5).map(item => item.id || item).join(', ')}`, op.name);
  ctx.reused.push(op.as || op.name);
  return found[0];
}

/* "ifExists": "update" can hit an item that someone else named the same; what it had before is reported. */
async function designOpsUpdating(ctx, item, work) {
  ctx.updating = item;
  try { return await work(); } finally { ctx.updating = null; }
}

const DESIGN_OPS_NAMED = {
  'style-create': (ctx, op) => (ctx.stylesByName.get(op.name) || []).filter(style => designOpsStyleKind(style) === op.kind),
  'collection-create': (ctx, op) => (ctx.collectionsByName.get(op.name) || []).filter(collection => !collection.isExtension),
  'collection-extend': (ctx, op) => {
    const text = designOpsRefText(op.collection), base = text.startsWith('key:') ? null : designOpsCollection(ctx, op.collection);
    // The parent of an extended library collection is known by its id only, so there the name decides.
    return (ctx.collectionsByName.get(op.name) || []).filter(collection => collection.isExtension && (!base || collection.parentVariableCollectionId === base.id));
  },
  'variable-create': (ctx, op) => {
    const collection = designOpsCollection(ctx, op.collection), found = (ctx.variablesByName.get(`${collection.name}/${op.name}`) || []).filter(item => item.variableCollectionId === collection.id);
    const other = op.type && found.find(item => item.resolvedType !== op.type);
    if (other) throw designOpsError('already-exists', `The variable "${op.name}" already exists as a ${other.resolvedType}, not a ${op.type}`, op.name);
    return found;
  },
};

function designOpsRemovable(ctx, target, item, exists) {
  ctx.made.add(target);
  designOpsJournal(ctx, {target, what: 'create', undo: async () => { if (await exists()) item.remove(); }, check: async () => !await exists()});
}

/* ---- styles ---- */
async function designOpsApplyStyleProps(ctx, style, props) {
  const made = ctx.madeStyles.has(style.id), order = designOpsTables().styleOrder;
  const kind = designOpsStyleKind(style);
  const capture = (what, read, write, loose) => { if (!made) designOpsSaveValue(ctx, style.id, what, read, write, loose); };
  const kept = field => !!props.bind && !!props.bind[field] && designOpsVariable(ctx, props.bind[field]).id === designOpsBoundId(style, field);
  for (const name of designOpsOrdered(props, order)) {
    const value = props[name];
    if (name === 'bind') {
      for (const field of Object.keys(value)) {
        if (!made && (value[field] === null ? !designOpsBoundId(style, field) : kept(field))) continue;
        // Binding overwrites the raw value, so both are saved; the raw value is written back first.
        const raw = field === 'fontFamily' || field === 'fontStyle' || field === 'fontWeight' ? 'fontName' : field;
        capture('bind.' + field, () => designOpsBoundId(style, field), async id => style.setBoundVariable(field, id ? await designOpsVariableById(ctx, id) : null));
        capture(raw, () => style[raw], prior => { style[raw] = prior; }, true);
        await designOpsBindStyle(ctx, style, field, value[field]);
      }
      continue;
    }
    if (!(name in style)) throw designOpsError('unsupported-in-this-figma', `A ${kind} style has no ${name} here`, style.id);
    if (name === 'name') {
      if (style.name === value) continue;
      capture('name', () => style.name, prior => designOpsRenameStyle(ctx, style, prior));
      designOpsRenameStyle(ctx, style, value);
      continue;
    }
    const next = name === 'paints' ? designOpsPaints(ctx, value) : name === 'effects' ? value.map(effect => designOpsEffect(ctx, effect))
      : name === 'layoutGrids' ? value.map(grid => designOpsGrid(ctx, grid)) : designOpsResolve(ctx, value);
    const bound = (name === 'fontName' ? ['fontFamily', 'fontStyle', 'fontWeight'] : designOpsTables().textBind.has(name) ? [name] : []).filter(field => designOpsBoundId(style, field));
    // A raw value drops a variable that this operation would only bind again.
    if (!made && bound.every(kept) && ((bound.length && name !== 'fontName') || designOpsHolds(next, designOpsPlain(style[name])))) continue;
    const alias = designOpsTables().textBind.has(name) ? designOpsBoundId(style, name) : null;
    if (alias) capture('bind.' + name, () => designOpsBoundId(style, name), async id => style.setBoundVariable(name, id ? await designOpsVariableById(ctx, id) : null));
    if (name === 'description') capture('descriptionMarkdown', () => style.descriptionMarkdown, prior => { style.descriptionMarkdown = prior; });
    capture(name, () => style[name], prior => { style[name] = prior; });
    style[name] = next;
    if (name === 'paints' && designOpsWriteTwice(next)) style[name] = next;
  }
}

async function designOpsBindStyle(ctx, style, field, value) {
  const variable = value === null ? null : designOpsVariable(ctx, value);
  if (variable && field === 'fontFamily') await designOpsNeedFamilies(ctx, variable, null, style.id);
  style.setBoundVariable(field, variable);
}

/* ---- variables ---- */
/* A document that does not know the kind of the variable gives a text that reads as a colour in both forms. */
function designOpsVariableValue(ctx, variable, value) {
  if (designOpsIsObject(value) && designOpsHas(value, '$text')) return variable.resolvedType === 'COLOR' ? value.$color : value.$text;
  return designOpsIsObject(value) ? designOpsResolve(ctx, value) : value;
}

function designOpsVariableModes(collection, values) {
  const result = new Map();
  if (designOpsHas(values, '*')) for (const mode of collection.modes) result.set(mode.modeId, values['*']);
  for (const name of Object.keys(values)) if (name !== '*') result.set(name.includes(':') && !collection.modes.some(mode => mode.name === name) ? name : designOpsMode(collection, name), values[name]);
  return result;
}

async function designOpsVariableProps(ctx, variable, op, made) {
  const id = variable.id;
  const change = (what, read, write, value) => made ? write(value) : designOpsChange(ctx, id, what, read, write, value);
  if (op.name !== undefined && !made) change('name', () => variable.name, name => designOpsRenameVariable(ctx, variable, name), op.name);
  if (op.values) {
    const collection = await designOpsCollectionById(ctx, variable.variableCollectionId);
    const write = mode => next => designOpsRetryFonts(ctx, () => variable.setValueForMode(mode, next));
    for (const [mode, value] of designOpsVariableModes(collection, op.values)) {
      const known = designOpsHas(variable.valuesByMode, mode);
      const extended = known ? null : [...ctx.collectionsById.values()].find(item => item && item.isExtension && item.modes.some(row => row.modeId === mode));
      if (extended && designOpsHolds(designOpsVariableValue(ctx, variable, value), designOpsPlain(((extended.variableOverrides || {})[variable.id] || {})[mode]))) continue;
      if (extended) designOpsSaveOverride(ctx, variable, extended, mode);
      ctx.filled.delete(`${id} ${mode}`);
      if (extended) await write(mode)(designOpsVariableValue(ctx, variable, value));
      else await change('value ' + mode, () => variable.valuesByMode[mode], write(mode), designOpsVariableValue(ctx, variable, value));
    }
    // Figma fills the other modes with white, 0 or an empty text, which breaks the screens that use them.
    const given = made ? designOpsVariableModes(collection, op.values) : new Map(), [first] = given.values();
    if (given.size) for (const mode of collection.modes) if (!given.has(mode.modeId)) {
      await write(mode.modeId)(designOpsVariableValue(ctx, variable, first));
      ctx.filled.set(`${id} ${mode.modeId}`, {collection: collection.name, variable: variable.name, mode: mode.name});
    }
  }
  if (op.scopes !== undefined && (made || [...op.scopes].sort().join() !== [...variable.scopes].sort().join())) change('scopes', () => variable.scopes, next => { variable.scopes = next; }, op.scopes);
  if (op.description !== undefined) change('description', () => variable.description, next => { variable.description = next; }, op.description);
  if (op.hidden !== undefined) change('hidden', () => variable.hiddenFromPublishing, next => { variable.hiddenFromPublishing = next; }, op.hidden);
  if (op.codeSyntax) {
    for (const platform of Object.keys(op.codeSyntax)) {
      const write = text => text ? variable.setVariableCodeSyntax(platform, text) : variable.removeVariableCodeSyntax(platform);
      change('codeSyntax ' + platform, () => variable.codeSyntax[platform] || null, write, op.codeSyntax[platform]);
    }
  }
  if (op.clearOverrides) designOpsClearOverrides(ctx, variable, op.clearOverrides);
}

function designOpsSaveOverride(ctx, variable, collection, mode) {
  const read = () => ((collection.variableOverrides || {})[variable.id] || {})[mode];
  const prior = designOpsPlain(read());
  designOpsJournal(ctx, {
    target: variable.id, what: 'override ' + mode, prior, read: () => ({value: designOpsPlain(read())}),
    undo: async () => prior === undefined ? variable.removeOverrideForMode(mode) : designOpsRetryFonts(ctx, () => variable.setValueForMode(mode, prior)),
    check: () => designOpsSame(prior, designOpsPlain(read())),
  });
}

/* clearOverrides names modes of extended collections: mode ids or "Collection/Mode"; true clears every override. */
function designOpsClearOverrides(ctx, variable, wanted) {
  const extensions = [...ctx.collectionsById.values()].filter(item => item && item.isExtension);
  const modes = extensions.flatMap(collection => collection.modes.map(mode => ({collection, mode})));
  const list = wanted === true
    ? modes.filter(({collection, mode}) => designOpsHas((collection.variableOverrides || {})[variable.id] || {}, mode.modeId))
    : wanted.map(name => {
      const found = modes.filter(({collection, mode}) => mode.modeId === name || `${collection.name}/${mode.name}` === name || (mode.name === name));
      if (found.length !== 1) throw designOpsError(found.length ? 'ambiguous-ref' : 'unknown-ref', `${found.length || 'No'} extended mode is named "${name}"`, name);
      return found[0];
    });
  for (const {collection, mode} of list) {
    designOpsSaveOverride(ctx, variable, collection, mode.modeId);
    variable.removeOverrideForMode(mode.modeId);
  }
}

/* ---- structure changes that replace ids ---- */
/* Detaching or converting a node can give it and its ancestors new ids. Known nodes are found again by their position. */
function designOpsRemap(ctx, top, change) {
  const parent = top.parent, at = parent.children.findIndex(child => child.id === top.id), known = [];
  for (const [ref, node] of [...ctx.nodes, ...[...ctx.names].filter(([, entry]) => entry.kind === 'node').map(([name, entry]) => [name, entry.value])]) {
    if (!node || node.removed) continue;
    const path = [];
    let walk = node;
    while (walk && walk.id !== top.id && walk.parent) { const id = walk.id; path.unshift(walk.parent.children.findIndex(child => child.id === id)); walk = walk.parent; }
    if (walk && walk.id === top.id) known.push([ref, node, node.id, path]);
  }
  const result = change();
  for (const [ref, node, id, path] of known) {
    if (!node.removed) continue;
    let next = parent.children[at];
    for (const index of path) next = next && next.children && next.children[index];
    if (!next) continue;
    if (ctx.names.has(ref) && ctx.names.get(ref).kind === 'node') ctx.names.set(ref, {kind: 'node', value: next});
    if (ctx.nodes.has(ref)) ctx.nodes.set(ref, next);
    ctx.nodes.set(next.id, next);
    ctx.renewed.add(next.id);
    const wanted = ctx.wanted.get(id), ranges = ctx.ranges.get(id);
    if (ranges) { ctx.ranges.delete(id); ctx.ranges.set(next.id, {...ranges, node: next}); }
    if (wanted) { ctx.wanted.delete(id); ctx.wanted.set(next.id, {...wanted, node: next}); }
    if (ctx.touched.delete(id)) ctx.touched.set(next.id, next);
    if (ctx.created.delete(id)) ctx.created.set(next.id, next);
    // Nobody knows the old id of a layer that this batch made.
    if (!ctx.created.has(next.id) && !ctx.renamedIds.has(id)) { ctx.renamedIds.add(id); designOpsWarn(ctx, 'id-changed', id, `Node ${id} is now ${next.id}`); }
  }
  return result;
}

function designOpsWarn(ctx, code, target, message) {
  if (ctx.warnings.length < 100) ctx.warnings.push({code, target: target === undefined ? null : target, message});
}

function designOpsAny(ctx, ref) {
  const entry = ctx.names.get(designOpsRefText(ref));
  return entry && typeof entry.value === 'object' ? entry.value : designOpsNode(ctx, ref);
}

async function designOpsSwap(ctx, node, main) {
  if (!ctx.created.has(node.id)) {
    const prior = await node.getMainComponentAsync(), values = designOpsInstanceValues(node), overrides = designOpsOverrides(node);
    designOpsJournal(ctx, {
      target: node.id, what: 'main component', prior: prior.id, read: async () => ({value: (await node.getMainComponentAsync()).id}),
      undo: async () => {
        node.swapComponent(prior);
        designOpsRestoreValues(node, values);
      },
      check: async () => (await node.getMainComponentAsync()).id === prior.id && designOpsSame(values, designOpsInstanceValues(node)) && designOpsSame(overrides, designOpsOverrides(node)),
    });
  }
  node.swapComponent(main);
  designOpsForgetGeometry(ctx, node);
  ctx.touched.set(node.id, node);
}

function designOpsOverrides(node) {
  const rows = designOpsPlain(node.overrides) || [];
  return rows.map(row => `${row.id}:${[...row.overriddenFields].sort().join()}`).sort();
}

function designOpsInstanceValues(node) {
  const result = {}, all = node.componentProperties;
  for (const key of Object.keys(all)) {
    if (all[key].type === 'SLOT') continue;
    const alias = all[key].boundVariables && all[key].boundVariables.value;
    result[key] = alias ? designOpsPlain(alias) : all[key].value;
  }
  return result;
}

function designOpsRestoreValues(node, values) {
  const now = designOpsInstanceValues(node), open = {};
  for (const key of Object.keys(values)) if (designOpsHas(now, key) && !designOpsSame(now[key], values[key])) open[key] = values[key];
  if (Object.keys(open).length) node.setProperties(open);
}

/* A component id for an INSTANCE_SWAP value: a name of this batch, a node id or a library key. */
/* A part inside an instance keeps its size when a swap property puts a part of fixed size there, and nothing can resize it. */
async function designOpsWarnSwaps(ctx, node, keys) {
  if (!keys.length) return;
  for (const part of node.findAll(child => child.type === 'INSTANCE' && keys.includes((child.componentPropertyReferences || {}).mainComponent))) {
    const main = await part.getMainComponentAsync();
    // A picture of nearly the same shape is cropped a little, which is what it is for.
    const off = main && Math.abs(part.width * main.height - part.height * main.width);
    if (main && part.layoutSizingHorizontal !== 'HUG' && part.layoutSizingHorizontal !== 'FILL' && off > main.width && (off > part.width * main.height / 4 || main.findAllWithCriteria({types: ['TEXT']}).length)) {
      designOpsWarn(ctx, 'swap-kept-size', part.id, `"${main.name}" is ${main.width} by ${main.height} but keeps the ${part.width} by ${part.height} of the part it replaced; give the component HUG sizing with minWidth and minHeight, so that it brings its own size`);
    }
  }
}

function designOpsSwapValue(ctx, value) {
  const text = designOpsRefText(value);
  return ctx.components.has(text) || ctx.names.has(text) || ctx.nodes.has(text) ? designOpsMain(ctx, text).id : designOpsResolve(ctx, value);
}

/* ---- motion ---- */
function designOpsMotionField(field) { return typeof field === 'string' ? {type: 'PROPERTY', name: field} : field; }

function designOpsMotionTrack(node, field) {
  const tracks = designOpsPlain(node.manualKeyframeTracks) || {};
  if (field.type === 'PROPERTY') return tracks[field.name];
  const row = (tracks[field.collection] || {})[field.index];
  if (!row) return undefined;
  if (field.propertyId !== undefined) return (row.properties || {})[field.propertyId];
  return field.field === undefined ? row : row[field.field];
}

/* A custom style of the file, or one of the styles Figma ships, by name or id. */
function designOpsAnimation(ctx, value) {
  const text = designOpsRefText(value);
  const entry = ctx.names.get(text);
  if (entry && entry.kind === 'style') return {id: entry.value.id, custom: true};
  const shipped = ctx.figma.motion && typeof ctx.figma.motion.figmaAnimationStyles === 'function' ? ctx.figma.motion.figmaAnimationStyles() : [];
  const found = shipped.filter(style => style.styleId === text || style.name === text);
  if (found.length === 1) return {id: found[0].styleId, custom: false};
  try { return {id: designOpsStyle(ctx, value, 'ANIMATION').id, custom: true}; }
  catch (error) {
    if (error.designOpsCode === 'unknown-ref' && shipped.length) error.message += `; Figma animations: ${shipped.map(style => style.name).slice(0, 24).join(', ')}`;
    throw error;
  }
}

async function designOpsCategory(ctx, value) {
  const text = designOpsRefText(value), entry = ctx.names.get(text);
  if (entry && entry.kind === 'annotationCategory') return entry.value;
  const all = await ctx.figma.annotations.getAnnotationCategoriesAsync();
  const found = all.filter(item => item.id === text || item.label === text);
  if (found.length !== 1) throw designOpsError(found.length ? 'ambiguous-ref' : 'unknown-ref', `${found.length || 'No'} annotation category "${text}"`, text);
  return found[0];
}

function designOpsSaveTrack(ctx, node, field) {
  if (ctx.created.has(node.id)) return;
  const prior = designOpsMotionTrack(node, field), part = [field.name, field.collection, field.index, field.propertyId, field.field].filter(value => value !== undefined).join(' ');
  designOpsJournal(ctx, {
    target: node.id, what: 'motion track ' + part, prior, read: () => ({value: designOpsMotionTrack(node, field)}),
    undo: async () => prior ? node.applyManualKeyframeTrack(field, prior) : node.removeManualKeyframeTrack(field),
    check: () => designOpsSame(prior, designOpsMotionTrack(node, field)),
  });
}

function designOpsMadeStyle(ctx, op, style) {
  ctx.madeStyles.add(style.id);
  designOpsAddStyle(ctx, style);
  if (op.as) ctx.names.set(op.as, {kind: 'style', value: style});
  designOpsRemovable(ctx, style.id, style, async () => !!await ctx.figma.getStyleByIdAsync(style.id));
}

function designOpsMadeCollection(ctx, op, collection) {
  designOpsAddCollection(ctx, collection);
  if (op.as) ctx.names.set(op.as, {kind: 'collection', value: collection});
  designOpsRemovable(ctx, collection.id, collection, async () => !!await designOpsFindCollection(ctx, collection.id));
}

/* Copies of the source lie at 0,0 after combineAsVariants, on top of each other. */
function designOpsLayVariants(set, grid) {
  const variants = [...set.children], columns = Math.max(1, grid.columns || Math.ceil(Math.sqrt(variants.length)));
  const gap = Array.isArray(grid.gap) ? grid.gap : [grid.gap === undefined ? 24 : grid.gap, grid.gap === undefined ? 24 : grid.gap];
  const pad = Array.isArray(grid.padding) ? grid.padding : [0, 1, 2, 3].map(() => grid.padding === undefined ? 24 : grid.padding);
  const [top, right, bottom, left] = pad.length === 2 ? [pad[0], pad[1], pad[0], pad[1]] : pad;
  const widths = [], heights = [];
  variants.forEach((node, index) => {
    const column = index % columns, row = Math.floor(index / columns);
    widths[column] = Math.max(widths[column] || 0, node.width);
    heights[row] = Math.max(heights[row] || 0, node.height);
  });
  const offsets = (sizes, start, space) => sizes.map((_, index) => start + sizes.slice(0, index).reduce((sum, size) => sum + size + space, 0));
  const xs = offsets(widths, left, gap[1]), ys = offsets(heights, top, gap[0]);
  variants.forEach((node, index) => { node.x = xs[index % columns]; node.y = ys[Math.floor(index / columns)]; });
  set.resizeWithoutConstraints(xs[xs.length - 1] + widths[widths.length - 1] + right, ys[ys.length - 1] + heights[heights.length - 1] + bottom);
}

function designOpsAddMode(ctx, collection, name) {
  const id = collection.addMode(name);
  designOpsJournal(ctx, {
    target: collection.id, what: 'mode ' + name,
    undo: async () => { if (collection.modes.some(mode => mode.modeId === id)) collection.removeMode(id); },
    check: () => !collection.modes.some(mode => mode.modeId === id),
  });
}

/* The set that holds all of these components already. */
function designOpsSetOf(nodes) {
  const {parent} = nodes[0];
  return parent && parent.type === 'COMPONENT_SET' && nodes.every(node => node.parent && node.parent.id === parent.id) ? parent : null;
}

/* Saves the values of a component property that the operation is about to replace. A name that goes back gives the property its old key again. */
function designOpsSaveProperty(ctx, node, key, value) {
  if (ctx.created.has(node.id)) return {key};
  const read = () => node.componentPropertyDefinitions, prior = designOpsPlain(read()), state = {key}, name = key.includes('#') ? key.slice(0, key.lastIndexOf('#')) : key;
  const back = Object.fromEntries(Object.keys(value).map(field => [field, field === 'name' ? name : prior[key][field]]).map(([field, old]) => [field, old === undefined ? {preferredValues: [], description: ''}[field] : old]));
  designOpsJournal(ctx, {
    target: node.id, what: 'component properties', prior, read: () => ({value: designOpsPlain(read())}),
    undo: async () => { node.editComponentProperty(state.key, back); }, check: () => !node.removed && designOpsSame(prior, designOpsPlain(read())),
  });
  return state;
}

/* Brings a component property that is already there to the requested default and options. */
async function designOpsUpdateProperty(ctx, node, key, value, options) {
  const now = node.componentPropertyDefinitions[key], open = {};
  if (value !== undefined && !designOpsHolds(value, designOpsPlain(now.defaultValue))) open.defaultValue = value;
  for (const name of Object.keys(options || {})) if (!designOpsHolds(options[name], designOpsPlain(now[name]) || {preferredValues: [], description: ''}[name])) open[name] = options[name];
  if (!Object.keys(open).length) return;
  if (now.type === 'TEXT') await designOpsNeedFonts(ctx, designOpsSubtreeFonts(node), node.id);
  designOpsSaveProperty(ctx, node, key, open);
  node.editComponentProperty(key, open);
}

/* The style, or the folder, that comes right before this one in the same folder; null for the first. */
function designOpsStyleBefore(list, target, folder) {
  const name = folder ? target : target.name, home = name.slice(0, name.lastIndexOf('/') + 1), rows = list.map(style => ({style, rest: style.name.startsWith(home) ? style.name.slice(home.length) : null}));
  const first = list.findIndex(style => folder ? style.name.startsWith(name + '/') : style.id === target.id), near = rows.slice(0, first).filter(({rest}) => rest !== null && rest.includes('/') === folder).pop();
  return !near ? null : folder ? home + near.rest.split('/')[0] : near.style;
}

/* The order of the styles and of the folders inside each folder. Moving one kind says nothing about its place among the other. */
function designOpsStyleOrder(list) {
  const levels = {};
  for (const {id, name} of list) {
    const parts = name.split('/').slice(0, -1);
    parts.forEach((_, at) => { const level = levels[`folders of ${parts.slice(0, at).join('/')}`] ||= []; if (!level.includes(parts[at])) level.push(parts[at]); });
    (levels[`styles of ${parts.join('/')}`] ||= []).push(id);
  }
  return levels;
}

const DESIGN_OPS_LIBRARY_HANDLERS = {
  async 'component-from'(ctx, op) {
    const source = designOpsNode(ctx, op.target);
    if (ctx.again.has(source.id)) { designOpsAgain(ctx, op, source); return designOpsApplyProps(ctx, source, op.props); }
    const loose = ctx.loose.delete(source.id);
    designOpsInside(source).forEach(id => ctx.older.add(id));
    const {id} = source, key = source.getPluginData(DESIGN_OPS_KEY), node = designOpsRemap(ctx, source, () => ctx.figma.createComponentFromNode(source));
    if (source.removed) ctx.ended.add(id);
    designOpsMade(ctx, op, node, false);
    if (loose) ctx.loose.add(node.id);
    // The frame may carry a key of its own; the next run looks for both.
    if (op.key && key) node.setPluginData(DESIGN_OPS_SOURCE_KEY, key);
    if (op.key || key) designOpsSetKey(ctx, node, op.key || key);
    designOpsForgetGeometry(ctx, node);
    await designOpsApplyProps(ctx, node, op.props);
  },
  async variants(ctx, op) {
    const nodes = designOpsTargets(ctx, op), loose = !op.props || !op.props.layoutMode || op.props.layoutMode === 'NONE';
    const old = (op.key && ctx.keyed.get(op.key)) || designOpsSetOf(nodes);
    if (old) {
      designOpsAgain(ctx, op, old);
      if (op.key && old.getPluginData(DESIGN_OPS_KEY) !== op.key) { designOpsSaveValue(ctx, old.id, 'key', () => old.getPluginData(DESIGN_OPS_KEY), text => old.setPluginData(DESIGN_OPS_KEY, text)); designOpsSetKey(ctx, old, op.key); }
      if (loose) designOpsSaveNode(ctx, old, DESIGN_OPS_SIZE_STATE, [...old.children]);
      for (const node of nodes) if (node.parent.id !== old.id) { designOpsSavePlace(ctx, node); old.appendChild(node); designOpsForgetGeometry(ctx, node); ctx.touched.set(node.id, node); }
      if (loose) designOpsLayVariants(old, op.grid || {});
      return designOpsApplyProps(ctx, old, op.props);
    }
    const parent = designOpsHome(ctx, op, nodes[0]);
    const place = parent.id === nodes[0].parent.id ? [nodes[0].x, nodes[0].y] : null, unplaced = parent.type === 'PAGE' && designOpsLoose(ctx, nodes);
    // Figma can give a component the name of a variant when it enters a set, and the set takes over the properties of the components.
    for (const node of nodes) if (!ctx.created.has(node.id)) {
      designOpsSaveNode(ctx, node, ['name']);
      if (Object.keys(node.componentPropertyDefinitions).length) { await designOpsWitness(ctx, node.id, 'component properties', () => node.componentPropertyDefinitions); designOpsNeedUndo(ctx, 'a component with properties became a variant'); }
    }
    designOpsSavePlaces(ctx, nodes);
    const set = designOpsMade(ctx, op, ctx.figma.combineAsVariants(nodes, parent, op.index));
    designOpsStepAside(ctx, set);
    if (op.key) designOpsSetKey(ctx, set, op.key);
    for (const node of nodes) { designOpsForgetGeometry(ctx, node); ctx.touched.set(node.id, node); }
    if (loose) designOpsLayVariants(set, op.grid || {});
    if (place) [set.x, set.y] = place;
    if (unplaced) ctx.loose.add(set.id);
    await designOpsApplyProps(ctx, set, op.props);
  },
  async 'prop-add'(ctx, op) {
    const node = designOpsNode(ctx, op.target), all = node.componentPropertyDefinitions;
    const old = designOpsExisting(ctx, op, 'component property', Object.keys(all).filter(name => name === op.name || (name.includes('#') && name.slice(0, name.lastIndexOf('#')) === op.name)));
    if (old && all[old].type !== op.type) throw designOpsError('already-exists', `The component property "${op.name}" is a ${all[old].type}, not a ${op.type}`, op.name);
    const fallback = {BOOLEAN: true, TEXT: '', SLOT: ''}[op.type];
    let value = op.default === undefined ? fallback : op.type === 'INSTANCE_SWAP' ? designOpsSwapValue(ctx, op.default) : designOpsResolve(ctx, op.default);
    if (value === undefined && !old) throw designOpsError('missing-default', `A ${op.type} property needs a default`, op.target);
    if (op.type === 'TEXT' && op.apply) await designOpsNeedFonts(ctx, op.apply.flatMap(row => designOpsTextFonts(designOpsNode(ctx, row.target))), op.target);
    const options = op.options && designOpsResolve(ctx, op.options);
    if (op.type === 'VARIANT' && !old) {
      await designOpsWitness(ctx, node.id, 'variant properties', () => node.componentPropertyDefinitions);
      // Figma writes the new property into the name of every variant.
      for (const child of node.children) if (!ctx.created.has(child.id)) designOpsSaveNode(ctx, child, ['name']);
    }
    // Figma takes the default of a variant property from the variants.
    if (old && op.ifExists === 'update' && op.type !== 'VARIANT') await designOpsUpdateProperty(ctx, node, old, op.default === undefined ? undefined : value, options);
    const key = old || node.addComponentProperty(op.name, op.type, value, ...(options ? [options] : []));
    // The API cannot delete a variant property.
    if (old) ctx.touched.set(node.id, node);
    else if (op.type === 'VARIANT') designOpsNeedUndo(ctx, 'a variant property was added');
    else {
      designOpsJournal(ctx, {
        target: node.id, what: 'property ' + key,
        undo: async () => { if (!node.removed && designOpsHas(node.componentPropertyDefinitions, key)) node.deleteComponentProperty(key); },
        check: () => node.removed || !designOpsHas(node.componentPropertyDefinitions, key),
      });
    }
    if (op.as) ctx.names.set(op.as, {kind: 'property', value: key, owner: node});
    ctx.touched.set(node.id, node);
    for (const row of op.apply || []) {
      const layer = designOpsNode(ctx, row.target);
      if ((layer.componentPropertyReferences || {})[row.field] === key) continue;
      const props = {componentPropertyReferences: {...designOpsPlain(layer.componentPropertyReferences), [row.field]: key}};
      await designOpsApplyProps(ctx, layer, props);
    }
  },
  async 'prop-edit'(ctx, op) {
    const node = designOpsNode(ctx, op.target), key = designOpsPropertyOf(ctx, node, op.name), definition = node.componentPropertyDefinitions[key];
    const value = designOpsResolve(ctx, op.value || {});
    if (op.value && op.value.defaultValue !== undefined && definition.type === 'INSTANCE_SWAP') value.defaultValue = designOpsSwapValue(ctx, op.value.defaultValue);
    if (definition.type === 'TEXT' && value.defaultValue !== undefined) await designOpsNeedFonts(ctx, designOpsSubtreeFonts(node), node.id);
    const saved = designOpsSaveProperty(ctx, node, key, value), next = node.editComponentProperty(key, value);
    saved.key = next;
    // A rename gives the property a new key.
    for (const entry of ctx.names.values()) if (entry.kind === 'property' && entry.value === key && entry.owner.id === node.id) entry.value = next;
    // The layers of the property follow its new name and default.
    designOpsForget(ctx, node, ['componentPropertyReferences', 'characters', 'visible']);
    ctx.touched.set(node.id, node);
  },
  async 'prop-delete'(ctx, op) {
    const node = designOpsNode(ctx, op.target);
    node.deleteComponentProperty(designOpsPropertyOf(ctx, node, op.name));
    ctx.touched.set(node.id, node);
  },
  async 'instance-swap'(ctx, op) {
    const main = designOpsMain(ctx, op.component);
    for (const node of designOpsTargets(ctx, op)) await designOpsSwap(ctx, node, main);
  },
  async 'instance-props'(ctx, op) {
    for (const node of designOpsTargets(ctx, op)) {
      const current = node.componentProperties, values = {}, swaps = [];
      let text = false;
      for (const name of Object.keys(op.values)) {
        const entry = ctx.names.get(name);
        const key = entry && entry.kind === 'property' ? entry.value : designOpsPropertyKey(current, name), type = current[key] && current[key].type;
        if (type === 'SLOT') throw designOpsError('slot-property', `"${name}" is a slot; put layers into the slot instead`, node.id);
        text = text || type === 'TEXT';
        values[key] = type === 'INSTANCE_SWAP' ? designOpsSwapValue(ctx, op.values[name]) : designOpsResolve(ctx, op.values[name]);
        // Figma resets the colours and the name of a part when the component it already shows is set again.
        if (type === 'INSTANCE_SWAP' && values[key] === current[key].value && !(current[key].boundVariables || {}).value) delete values[key];
        else if (type === 'INSTANCE_SWAP') swaps.push(key);
      }
      if (text) await designOpsNeedFonts(ctx, designOpsSubtreeFonts(node), node.id);
      if (!ctx.created.has(node.id)) {
        const prior = designOpsInstanceValues(node), overrides = designOpsOverrides(node);
        designOpsJournal(ctx, {
          target: node.id, what: 'instance properties', prior, read: () => ({value: designOpsInstanceValues(node)}),
          undo: async () => designOpsRestoreValues(node, prior),
          check: () => designOpsSame(prior, designOpsInstanceValues(node)) && designOpsSame(overrides, designOpsOverrides(node)),
        });
      }
      if (Object.keys(values).length) node.setProperties(values);
      await designOpsWarnSwaps(ctx, node, swaps);
      ctx.touched.set(node.id, node);
    }
  },
  async 'instance-detach'(ctx, op) {
    const source = designOpsNode(ctx, op.target);
    let top = source;
    for (let at = source.parent; at; at = at.parent) if (at.type === 'INSTANCE') top = at;
    const {id} = source, made = ctx.created.has(id), home = top.parent, spot = home.children.findIndex(child => child.id === top.id), old = [top.id, ...designOpsInside(top)];
    old.forEach(item => ctx.older.add(item));
    const node = designOpsRemap(ctx, top, () => source.detachInstance()), now = home.children[spot];
    // The instances around it are detached with it.
    if (now.id !== top.id) { ctx.ended.add(old[0]); ctx.parts.add(now.id); }
    ctx.fresh.push(now);
    if (node.id !== id && !made) designOpsGone(ctx, id);
    if (ctx.loose.delete(id)) ctx.loose.add(node.id);
    designOpsMade(ctx, op, node, false);
  },
  async 'instance-reset'(ctx, op) {
    for (const node of designOpsTargets(ctx, op)) {
      if (typeof node.removeOverrides === 'function') node.removeOverrides();
      else node.resetOverrides();
      designOpsForget(ctx, node);
      ctx.touched.set(node.id, node);
    }
  },
  async 'slot-create'(ctx, op) {
    const owner = designOpsNode(ctx, op.target), old = op.key && ctx.keyed.get(op.key);
    if (old) { designOpsAgain(ctx, op, old); return designOpsApplyProps(ctx, old, op.props); }
    designOpsRequire(owner, 'createSlot', owner.id);
    const before = Object.keys(owner.componentPropertyDefinitions), node = owner.createSlot();
    const key = Object.keys(owner.componentPropertyDefinitions).find(name => !before.includes(name));
    designOpsJournal(ctx, {
      target: owner.id, what: 'slot property',
      undo: async () => { if (key && !owner.removed && designOpsHas(owner.componentPropertyDefinitions, key)) owner.deleteComponentProperty(key); },
      check: () => owner.removed || !key || !designOpsHas(owner.componentPropertyDefinitions, key),
    });
    designOpsMade(ctx, op, node);
    if (op.key) designOpsSetKey(ctx, node, op.key);
    ctx.touched.set(owner.id, owner);
    await designOpsApplyProps(ctx, node, op.props);
  },
  async 'slot-reset'(ctx, op) {
    const node = designOpsNode(ctx, op.target);
    designOpsRequire(node, 'resetSlot', node.id);
    node.resetSlot();
    designOpsInside(node).forEach(id => ctx.parts.add(id));
    ctx.touched.set(node.id, node);
  },
  async 'style-create'(ctx, op) {
    const factory = op.kind === 'ANIMATION' ? 'createCustomAnimationStyle' : `create${DESIGN_OPS_STYLE_KINDS[op.kind]}Style`;
    const old = designOpsExisting(ctx, op, `${op.kind} style`, DESIGN_OPS_NAMED[op.op](ctx, op));
    if (old) {
      if (op.as) ctx.names.set(op.as, {kind: 'style', value: old});
      return op.ifExists === 'update' ? designOpsUpdating(ctx, `style "${old.name}"`, () => designOpsApplyStyleProps(ctx, old, op.props || {})) : undefined;
    }
    designOpsRequire(ctx.figma, factory);
    const style = ctx.figma[factory]();
    designOpsMadeStyle(ctx, op, style);
    designOpsRenameStyle(ctx, style, op.name);
    await designOpsApplyStyleProps(ctx, style, op.props || {});
  },
  async 'style-set'(ctx, op) {
    const style = designOpsStyle(ctx, op.style);
    if (style.remote) throw designOpsError('remote-item', `Style "${style.name}" belongs to a library`, op.style);
    await designOpsApplyStyleProps(ctx, style, op.props);
  },
  async 'style-delete'(ctx, op) {
    const style = designOpsStyle(ctx, op.style), id = style.id;
    designOpsIndexDrop(ctx.stylesByName, style.name, style);
    style.remove();
    ctx.stylesById.delete(id);
    ctx.deletedItems.push(id);
  },
  async 'style-move'(ctx, op) {
    const kind = DESIGN_OPS_STYLE_KINDS[op.kind], folder = op.folder !== undefined, method = `moveLocal${kind}${folder ? 'Folder' : 'Style'}After`;
    designOpsRequire(ctx.figma, method);
    const after = op.after === undefined || op.after === null ? null : folder ? op.after : designOpsStyle(ctx, op.after, op.kind);
    const target = folder ? op.folder : designOpsStyle(ctx, op.style, op.kind), read = () => ctx.figma[`getLocal${kind}StylesAsync`](), list = await read(), prior = designOpsStyleOrder(list), before = designOpsStyleBefore(list, target, folder);
    designOpsJournal(ctx, {
      target: folder ? null : target.id, what: folder ? `order of the style folder "${op.folder}"` : 'style order',
      undo: async () => ctx.figma[method](target, before),
      check: async () => designOpsSame(prior, designOpsStyleOrder(await read())),
    });
    ctx.figma[method](target, after);
  },
  async 'collection-create'(ctx, op) {
    const old = designOpsExisting(ctx, op, 'collection', DESIGN_OPS_NAMED[op.op](ctx, op));
    if (old) {
      if (op.as) ctx.names.set(op.as, {kind: 'collection', value: old});
      if (op.ifExists !== 'update') return;
      for (const name of op.modes || []) if (!old.modes.some(mode => mode.name === name)) designOpsAddMode(ctx, old, name);
      if (op.hidden !== undefined) designOpsChange(ctx, old.id, 'hidden', () => old.hiddenFromPublishing, value => { old.hiddenFromPublishing = value; }, op.hidden);
      return;
    }
    const collection = ctx.figma.variables.createVariableCollection(op.name);
    designOpsMadeCollection(ctx, op, collection);
    (op.modes || []).forEach((name, index) => index ? collection.addMode(name) : collection.renameMode(collection.modes[0].modeId, name));
    if (op.hidden !== undefined) collection.hiddenFromPublishing = op.hidden;
  },
  async 'collection-extend'(ctx, op) {
    const text = designOpsRefText(op.collection), old = designOpsExisting(ctx, op, 'extended collection', DESIGN_OPS_NAMED[op.op](ctx, op));
    if (old) { if (op.as) ctx.names.set(op.as, {kind: 'collection', value: old}); return; }
    let collection;
    if (text.startsWith('key:')) {
      designOpsRequire(ctx.figma.variables, 'extendLibraryCollectionByKeyAsync');
      collection = await ctx.figma.variables.extendLibraryCollectionByKeyAsync(text.slice(4), op.name);
    } else {
      const base = designOpsCollection(ctx, op.collection);
      designOpsRequire(base, 'extend');
      collection = base.extend(op.name);
    }
    designOpsMadeCollection(ctx, op, collection);
  },
  async 'collection-set'(ctx, op) {
    const collection = designOpsCollection(ctx, op.collection);
    if (op.name !== undefined) designOpsChange(ctx, collection.id, 'name', () => collection.name, name => designOpsRenameCollection(ctx, collection, name), op.name);
    if (op.hidden !== undefined) designOpsChange(ctx, collection.id, 'hidden', () => collection.hiddenFromPublishing, value => { collection.hiddenFromPublishing = value; }, op.hidden);
  },
  async 'collection-delete'(ctx, op) {
    const collection = designOpsCollection(ctx, op.collection), id = collection.id;
    const inside = [...collection.variableIds];
    designOpsIndexDrop(ctx.collectionsByName, collection.name, collection);
    collection.remove();
    ctx.collectionsById.delete(id);
    ctx.deletedItems.push(id, ...inside);
  },
  async 'mode-add'(ctx, op) {
    const collection = designOpsCollection(ctx, op.collection);
    if (!designOpsExisting(ctx, op, 'mode', collection.modes.filter(mode => mode.name === op.name).map(mode => mode.modeId))) designOpsAddMode(ctx, collection, op.name);
  },
  async 'mode-rename'(ctx, op) {
    const collection = designOpsCollection(ctx, op.collection), id = designOpsMode(collection, op.mode);
    designOpsChange(ctx, collection.id, 'mode name ' + id, () => collection.modes.find(mode => mode.modeId === id).name, name => collection.renameMode(id, name), op.name);
  },
  async 'mode-remove'(ctx, op) {
    const collection = designOpsCollection(ctx, op.collection);
    collection.removeMode(designOpsMode(collection, op.mode));
  },
  async 'variable-create'(ctx, op) {
    const collection = designOpsCollection(ctx, op.collection), old = designOpsExisting(ctx, op, 'variable', DESIGN_OPS_NAMED[op.op](ctx, op));
    if (old) {
      if (op.as) ctx.names.set(op.as, {kind: 'variable', value: old});
      return op.ifExists === 'update' ? designOpsUpdating(ctx, `variable "${collection.name}/${old.name}"`, () => designOpsVariableProps(ctx, old, {...op, name: undefined}, false)) : undefined;
    }
    const variable = ctx.figma.variables.createVariable(op.name, collection, op.type);
    designOpsAddVariable(ctx, variable);
    if (op.as) ctx.names.set(op.as, {kind: 'variable', value: variable});
    designOpsRemovable(ctx, variable.id, variable, async () => !!await designOpsFindVariable(ctx, variable.id));
    await designOpsVariableProps(ctx, variable, op, true);
  },
  async 'variable-set'(ctx, op) {
    const variable = designOpsVariable(ctx, op.variable);
    if (variable.remote && Object.keys(op).some(key => !['op', 'variable', 'values', 'clearOverrides'].includes(key))) throw designOpsError('remote-item', `Variable "${variable.name}" belongs to a library`, op.variable);
    await designOpsVariableProps(ctx, variable, op, false);
  },
  async 'variable-delete'(ctx, op) {
    const variable = designOpsVariable(ctx, op.variable), id = variable.id, collection = ctx.collectionsById.get(variable.variableCollectionId);
    if (collection) designOpsIndexDrop(ctx.variablesByName, `${collection.name}/${variable.name}`, variable);
    variable.remove();
    ctx.variablesById.delete(id);
    ctx.deletedItems.push(id);
  },
  async 'motion-track'(ctx, op) {
    const field = designOpsMotionField(op.field), track = designOpsResolve(ctx, op.track);
    for (const node of designOpsTargets(ctx, op)) {
      designOpsRequire(node, 'applyManualKeyframeTrack', node.id);
      designOpsSaveTrack(ctx, node, field);
      node.applyManualKeyframeTrack(field, track);
      ctx.touched.set(node.id, node);
    }
  },
  async 'motion-track-remove'(ctx, op) {
    for (const node of designOpsTargets(ctx, op)) {
      designOpsRequire(node, 'removeManualKeyframeTrack', node.id);
      const field = designOpsMotionField(op.field), row = !ctx.created.has(node.id) && node.timelines[0];
      // A layer loses its timeline with its last track, so the duration goes back after the track.
      if (row) designOpsSaveValue(ctx, node.id, 'timeline duration', () => (node.timelines[0] || {}).duration, value => { if (node.timelines.length) node.setTimelineDuration(node.timelines[0].id, value); });
      designOpsSaveTrack(ctx, node, field);
      node.removeManualKeyframeTrack(field);
      ctx.touched.set(node.id, node);
    }
  },
  async 'motion-apply'(ctx, op) {
    const style = designOpsAnimation(ctx, op.style), config = op.config ? designOpsResolve(ctx, op.config) : undefined;
    designOpsTargets(ctx, op).forEach((node, index) => {
      designOpsRequire(node, 'applyAnimationStyle', node.id);
      const settings = style.custom ? {...config, type: 'CUSTOM'} : config, id = settings ? node.applyAnimationStyle(style.id, settings) : node.applyAnimationStyle(style.id);
      designOpsJournal(ctx, {
        target: node.id, what: 'motion style',
        undo: async () => { if (!node.removed && node.animationStyles.some(row => row.id === id)) node.removeAnimationStyle(id); },
        check: () => node.removed || !node.animationStyles.some(row => row.id === id),
      });
      if (op.as && !index) ctx.names.set(op.as, {kind: 'motion', value: id});
      ctx.touched.set(node.id, node);
    });
  },
  async 'motion-unapply'(ctx, op) {
    const node = designOpsNode(ctx, op.target), entry = ctx.names.get(designOpsRefText(op.id));
    designOpsRequire(node, 'removeAnimationStyle', node.id);
    node.removeAnimationStyle(entry ? entry.value : op.id);
    ctx.touched.set(node.id, node);
  },
  async 'motion-duration'(ctx, op) {
    const node = designOpsNode(ctx, op.target);
    designOpsRequire(node, 'setTimelineDuration', node.id);
    // A timeline made in this batch has no known id yet, so its position is accepted too.
    const timeline = Number.isInteger(op.timeline) ? node.timelines[op.timeline] : node.timelines.find(row => row.id === op.timeline);
    if (!timeline) throw designOpsError('unknown-ref', `The node has no timeline "${op.timeline}"; it has ${node.timelines.map(row => row.id).join(', ') || 'none'}`, node.id);
    const {id} = timeline, read = () => (node.timelines.find(row => row.id === id) || {}).duration;
    designOpsChange(ctx, node.id, 'timeline duration', read, value => { if (read() !== undefined) node.setTimelineDuration(id, value); }, op.duration);
    ctx.touched.set(node.id, node);
  },
  async 'motion-entry-add'(ctx, op) {
    const style = designOpsStyle(ctx, op.style, 'ANIMATION');
    designOpsRequire(style, 'addAnimationEntryAsync', style.id);
    const config = op.config || {}, rest = Object.keys(config).filter(key => key !== 'props');
    if (rest.length) throw designOpsError('unsupported-in-this-figma', `An animation entry takes props only, not ${rest.join(', ')}`, style.id);
    const props = {...config.props, ...op.props};
    const entry = await style.addAnimationEntryAsync(designOpsAnimation(ctx, op.animation).id, designOpsResolve(ctx, props));
    designOpsJournal(ctx, {
      target: style.id, what: 'animation entry', undo: async () => style.removeAnimationEntry(entry.id), check: () => style.removed || !style.animationEntries.some(row => row.id === entry.id),
    });
    if (op.as) ctx.names.set(op.as, {kind: 'motion', value: entry.id});
  },
  async 'motion-entry-remove'(ctx, op) {
    const style = designOpsStyle(ctx, op.style, 'ANIMATION'), entry = ctx.names.get(designOpsRefText(op.id));
    designOpsRequire(style, 'removeAnimationEntry', style.id);
    style.removeAnimationEntry(entry ? entry.value : op.id);
  },
  async 'annotation-category'(ctx, op) {
    let category;
    if (op.category !== undefined) {
      category = await designOpsCategory(ctx, op.category);
      designOpsChange(ctx, category.id, 'label', () => category.label, value => category.setLabel(value), op.label);
      designOpsChange(ctx, category.id, 'color', () => category.color, value => category.setColor(value), op.color);
    } else {
      category = await ctx.figma.annotations.addAnnotationCategoryAsync({label: op.label, color: op.color});
      const {id} = category;
      designOpsRemovable(ctx, id, category, async () => !!await ctx.figma.annotations.getAnnotationCategoryByIdAsync(id));
    }
    if (op.as) ctx.names.set(op.as, {kind: 'annotationCategory', value: category});
  },
  async 'annotation-category-delete'(ctx, op) {
    const category = await designOpsCategory(ctx, op.category);
    if (category.isPreset) throw designOpsError('preset-category', `"${category.label}" is a built-in category`, category.id);
    ctx.deletedItems.push(category.id);
    category.remove();
  },
  async 'dev-resource-add'(ctx, op) { return designOpsResource(ctx, op, (node, rows) => {
    if (rows.some(row => row.url === op.url)) throw designOpsError('duplicate-resource', `The node already links ${op.url}`, node.id);
    return op.name === undefined ? node.addDevResourceAsync(op.url) : node.addDevResourceAsync(op.url, op.name);
  }); },
  async 'dev-resource-edit'(ctx, op) { return designOpsResource(ctx, op, (node, rows) => {
    if (!rows.some(row => row.url === op.url)) throw designOpsError('unknown-ref', `The node has no dev resource ${op.url}`, node.id);
    return node.editDevResourceAsync(op.url, {...(op.name === undefined ? {} : {name: op.name}), ...(op.newUrl === undefined ? {} : {url: op.newUrl})});
  }); },
  async 'dev-resource-delete'(ctx, op) { return designOpsResource(ctx, op, (node, rows) => {
    if (!rows.some(row => row.url === op.url)) throw designOpsError('unknown-ref', `The node has no dev resource ${op.url}`, node.id);
    return node.deleteDevResourceAsync(op.url);
  }); },
  async 'data-set'(ctx, op) {
    const holder = designOpsAny(ctx, op.target), text = op.value === null ? '' : typeof op.value === 'string' ? op.value : JSON.stringify(op.value);
    designOpsChange(ctx, holder.id, `shared data ${op.namespace}/${op.key}`, () => holder.getSharedPluginData(op.namespace, op.key), value => holder.setSharedPluginData(op.namespace, op.key, value || ''), text);
    if (holder.type !== undefined && holder.parent !== undefined) ctx.touched.set(holder.id, holder);
  },
  async thumbnail(ctx, op) {
    const {figma} = ctx, prior = await figma.getFileThumbnailNodeAsync(), node = op.target === null ? null : designOpsNode(ctx, op.target);
    designOpsJournal(ctx, {
      target: node && node.id, what: 'file thumbnail', prior: (prior || {}).id || '', read: async () => ({value: ((await figma.getFileThumbnailNodeAsync()) || {}).id || ''}), undo: async () => figma.setFileThumbnailNodeAsync(prior),
      check: async () => ((await figma.getFileThumbnailNodeAsync()) || {}).id === (prior || {}).id,
    });
    await figma.setFileThumbnailNodeAsync(node);
  },
  async 'version-save'(ctx, op) {
    await (op.description === undefined ? ctx.figma.saveVersionHistoryAsync(op.title) : ctx.figma.saveVersionHistoryAsync(op.title, op.description));
    ctx.savedVersion = true;
  },
  async select(ctx, op) {
    const nodes = op.targets.map(ref => designOpsNode(ctx, ref)), pages = [...new Map(nodes.map(node => designOpsPageOf(node)).map(page => [page.id, page])).values()];
    if (pages.length > 1) throw designOpsError('several-pages', 'A selection holds layers of one page', op.targets[0]);
    const [page = ctx.page] = pages, open = page.id === ctx.figma.currentPage.id;
    page.selection = nodes;
    if (op.textRange) page.selectedTextRange = {node: nodes[0], start: op.textRange.start, end: op.textRange.end};
    if (!open) designOpsWarn(ctx, 'page-not-open', page.id, `The selection is set on page "${page.name}", which is not the open page`);
    if (op.zoom && nodes.length && open) ctx.figma.viewport.scrollAndZoomIntoView(nodes);
  },
};

function designOpsPropertyOf(ctx, node, name) {
  const entry = ctx.names.get(designOpsRefText(name));
  return entry && entry.kind === 'property' ? entry.value : designOpsPropertyKey(node.componentPropertyDefinitions, designOpsRefText(name));
}

/* Dev resources are read back and put in the earlier state one by one, whatever the operation was. */
async function designOpsResource(ctx, op, change) {
  const node = designOpsNode(ctx, op.target);
  const read = async () => (await node.getDevResourcesAsync()).map(({url, name}) => ({url, name}));
  const prior = await read();
  await change(node, prior);
  designOpsJournal(ctx, {
    target: node.id, what: 'dev resources', prior, read: async () => ({value: await read()}),
    undo: async () => {
      const now = await read();
      for (const row of now) if (!prior.some(item => item.url === row.url)) await node.deleteDevResourceAsync(row.url);
      for (const row of prior) {
        const match = now.find(item => item.url === row.url);
        if (!match) await node.addDevResourceAsync(row.url, row.name);
        else if (match.name !== row.name) await node.editDevResourceAsync(row.url, {name: row.name});
      }
    },
    check: async () => { const now = await read(); return now.length === prior.length && prior.every(row => now.some(item => designOpsSame(item, row))); },
  });
  ctx.touched.set(node.id, node);
}

/* ---- after the last operation ---- */
const DESIGN_OPS_PLACE_GAP = 100;

/* A new screen without x and y would lie at 0,0 on top of the work that is there. */
function designOpsPlaceLoose(ctx) {
  const free = new Map();
  for (const id of ctx.loose) {
    const node = ctx.created.get(id);
    if (!node || node.removed || !node.parent || node.parent.type !== 'PAGE') continue;
    const page = node.parent;
    if (!free.has(page.id)) {
      const taken = page.children.filter(child => !ctx.loose.has(child.id) && typeof child.width === 'number').map(child => child.absoluteBoundingBox || child);
      free.set(page.id, taken.length ? {x: Math.max(...taken.map(box => box.x + box.width)) + DESIGN_OPS_PLACE_GAP, y: Math.min(...taken.map(box => box.y))} : {x: 0, y: 0});
    }
    const spot = free.get(page.id);
    node.x = spot.x;
    node.y = spot.y;
    spot.x += node.width + DESIGN_OPS_PLACE_GAP;
  }
}

/* Screens share main components, so one with an instance belongs to another screen. Without an answer it counts as used. */
async function designOpsInUse(ctx, node) {
  const mains = node.type === 'COMPONENT' ? [node] : typeof node.findAllWithCriteria === 'function' ? node.findAllWithCriteria({types: ['COMPONENT']}) : [];
  const seconds = Math.min(DESIGN_OPS_FETCH_SECONDS, designOpsSecondsLeft(ctx));
  try { return (await Promise.all(mains.map(main => designOpsWithin(main.getInstancesAsync(), seconds)))).some(found => found.length); } catch (_) { return true; }
}

/* Keyed layers that an earlier run made inside a layer of this document, and that the document no longer has. */
async function designOpsNoteLeft(ctx) {
  const mine = new Set([...ctx.keyed.values()].map(node => node.id)), again = [...ctx.keyed.values()].filter(node => !node.removed && !ctx.created.has(node.id) && node.children);
  const filled = new Set(ctx.rows.filter(({op}) => op.parent !== undefined && op.key !== undefined && ctx.keyed.has(op.key)).map(({op}) => (ctx.keyed.get(op.key).parent || {}).id));
  // A document that has only the layer itself changes its values; one that also builds what is around it says that nothing is inside.
  const parents = again.filter(parent => parent.type !== 'PAGE' && (filled.has(parent.id) || parent.parent && mine.has(parent.parent.id)));
  const absent = parents.flatMap(parent => parent.children.filter(child => !mine.has(child.id) && !ctx.created.has(child.id) && child.getPluginData(DESIGN_OPS_KEY_OWNER) === child.id));
  const used = await Promise.all(absent.map(child => designOpsInUse(ctx, child))), left = absent.filter((_, at) => !used[at]);
  if (left.length) designOpsWarn(ctx, 'not-in-document', left[0].id, `${left.length} layers of an earlier run are not in this document and were left in place: ${designOpsFew(left, child => `${child.id} "${child.name}"`)}. Delete the ones that you no longer want`);
}

function designOpsFew(rows, text) { return rows.slice(0, 20).map(text).join(', ') + (rows.length > 20 ? ` and ${rows.length - 20} more` : ''); }

function designOpsSettle(ctx) {
  designOpsPlaceLoose(ctx);
  const short = value => { const text = JSON.stringify(value === undefined ? null : value); return text.length > 80 ? text.slice(0, 77) + '...' : text; };
  const filled = [...ctx.filled.values()], groups = new Map();
  for (const row of filled) designOpsIndexAdd(groups, row.collection, row);
  for (const [name, rows] of groups) designOpsWarn(ctx, 'mode-value-copied', null, `Variables of "${name}" had no value for every mode, so the first given value was copied: ${designOpsFew(rows, row => `${row.variable} (${row.mode})`)}`);
  const changed = [...ctx.overwrote.values()];
  if (changed.length) designOpsWarn(ctx, 'updated-existing', null, `${changed.length} values of items that were already in the file changed: ${designOpsFew(changed, row => `${row.item} ${row.what} was ${short(row.prior)}`)}`);
  for (const row of ctx.untied.values()) {
    designOpsWarn(ctx, row.style ? 'style-detached' : 'binding-removed', row.nodes[0], `A raw value took the place of the ${row.style ? 'style' : 'variable'} "${row.label}" on ${row.name} of ${designOpsFew(row.nodes, id => id)}; to keep it, change the ${row.style ? 'style' : 'variable'} or use another ${row.style ? '{"$style"}' : '{"$var"}'}`);
  }
  // The compiler knows the layout of new layers only; Figma keeps the value and shows nothing of it.
  const idle = [...ctx.wanted.values()].filter(({node, props}) => !node.removed && node.layoutMode === 'GRID' && ['itemSpacing', 'counterAxisSpacing'].some(name => (props.get(name) ?? (props.get('bind') || {})[name] ?? null) !== null));
  if (idle.length) designOpsWarn(ctx, 'gap-on-grid', idle[0].node.id, `itemSpacing and counterAxisSpacing change nothing on a grid; set gridRowGap and gridColumnGap on ${designOpsFew(idle, ({node}) => `${node.id} "${node.name}"`)}`);
}
