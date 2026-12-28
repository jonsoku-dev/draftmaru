/* design-ops nodes: saved prior state, property writes, tree operations and text. */
const DESIGN_OPS_POSITION = ['x', 'y', 'rotation', 'relativeTransform'];
const DESIGN_OPS_SIZE = ['width', 'height', 'textAutoResize', 'layoutSizingHorizontal', 'layoutSizingVertical', 'layoutGrow', 'layoutAlign',
  'layoutPositioning', 'minWidth', 'maxWidth', 'minHeight', 'maxHeight'];
const DESIGN_OPS_SIZE_STATE = ['layoutPositioning', 'minWidth', 'maxWidth', 'minHeight', 'maxHeight', 'size', 'textAutoResize',
  'layoutSizingHorizontal', 'layoutSizingVertical', 'layoutGrow', 'layoutAlign', 'relativeTransform'];
const DESIGN_OPS_LAYOUT = ['layoutMode', 'layoutWrap', 'paddingTop', 'paddingRight', 'paddingBottom', 'paddingLeft', 'itemSpacing', 'counterAxisSpacing',
  'primaryAxisAlignItems', 'counterAxisAlignItems', 'counterAxisAlignContent', 'strokesIncludedInLayout', 'itemReverseZIndex'];
const DESIGN_OPS_GRID_LAYOUT = ['gridAutoTracks', 'gridItemsPositioning', 'gridRowCount', 'gridColumnCount', 'gridRowSizes', 'gridColumnSizes', 'gridRowGap', 'gridColumnGap'];
const DESIGN_OPS_CORNERS = ['topLeftRadius', 'topRightRadius', 'bottomRightRadius', 'bottomLeftRadius'];
const DESIGN_OPS_SIDES = ['strokeTopWeight', 'strokeRightWeight', 'strokeBottomWeight', 'strokeLeftWeight'];
const DESIGN_OPS_SEALED_PROPS = ['x', 'y', 'relativeTransform', 'constraints', 'layoutPositioning', 'gridCell'];
const DESIGN_OPS_GROUPS = ['GROUP', 'BOOLEAN_OPERATION', 'TRANSFORM_GROUP'];
// Order matters: a style first, then raw values, because writing a raw value on a styled range detaches the style.
const DESIGN_OPS_SEGMENT_SETTERS = [['fontName', 'FontName'], ['fontSize', 'FontSize'], ['textCase', 'TextCase'], ['lineHeight', 'LineHeight'],
  ['letterSpacing', 'LetterSpacing'], ['textDecoration', 'TextDecoration'], ['textDecorationStyle', 'TextDecorationStyle'],
  ['textDecorationOffset', 'TextDecorationOffset'], ['textDecorationThickness', 'TextDecorationThickness'],
  ['textDecorationColor', 'TextDecorationColor'], ['textDecorationSkipInk', 'TextDecorationSkipInk'], ['listOptions', 'ListOptions'],
  ['listSpacing', 'ListSpacing'], ['indentation', 'Indentation'], ['paragraphIndent', 'ParagraphIndent'], ['paragraphSpacing', 'ParagraphSpacing'],
  ['textWrapStyle', 'TextWrapStyle'], ['hyperlink', 'Hyperlink'], ['fills', 'Fills']];
const DESIGN_OPS_SEGMENT_FIELDS = [...DESIGN_OPS_SEGMENT_SETTERS.map(row => row[0]), 'textStyleId', 'fillStyleId', 'boundVariables', 'openTypeFeatures'];
const DESIGN_OPS_TEXT_STATE = ['size', 'textAutoResize', 'layoutSizingHorizontal', 'layoutSizingVertical', 'textAlignHorizontal', 'textAlignVertical',
  'textTruncation', 'maxLines', 'leadingTrim', 'hangingPunctuation', 'hangingList', 'name', 'autoRename', 'bound:characters'];
const DESIGN_OPS_EMPTY_TEXT_STATE = ['fontName', 'fontSize', 'textCase', 'lineHeight', 'letterSpacing', 'textDecoration', 'paragraphIndent',
  'paragraphSpacing', 'listSpacing', 'textWrapStyle', 'fills', 'hyperlink', 'style:textStyleId', 'style:fillStyleId'];

/* ---- saved state ---- */
function designOpsBoundId(holder, field) {
  const bound = holder.boundVariables;
  let alias = bound && bound[field];
  if (Array.isArray(alias)) alias = alias[0];
  return alias ? alias.id : null;
}

/* "bound:opacity" is the variable on opacity, "style:fillStyleId" a style id, "mode:<collection>" an explicit mode. */
function designOpsFieldParts(field) {
  const at = field.indexOf(':');
  return at < 0 ? [field, null] : [field.slice(0, at), field.slice(at + 1)];
}

function designOpsReadField(node, field) {
  if (field === 'size') return [node.width, node.height];
  if (field === 'gridCell') return [node.gridRowAnchorIndex, node.gridColumnAnchorIndex];
  if (field === 'locksAspect') return !!node.targetAspectRatio;
  if (field === 'reactions') return designOpsReactionInput(designOpsPlain(node.reactions) || []);
  if (field === 'annotations') return designOpsAnnotations(designOpsPlain(node.annotations) || []);
  const [kind, name] = designOpsFieldParts(field);
  if (kind === 'style') return designOpsPlain(node[name]) || '';
  if (kind === 'bound') return designOpsBoundId(node, name);
  if (kind === 'mode') return (node.explicitVariableModes || {})[name] || null;
  return designOpsPlain(node[field]);
}

/* Figma still answers for a removed variable or collection when asked by id. Only the lists tell that it is gone. */
async function designOpsFindCollection({figma}, id) {
  const item = await figma.variables.getVariableCollectionByIdAsync(id);
  return !item || item.remote || (await figma.variables.getLocalVariableCollectionsAsync()).some(row => row.id === id) ? item : null;
}

async function designOpsFindVariable({figma}, id) {
  const item = await figma.variables.getVariableByIdAsync(id);
  if (!item || item.remote) return item;
  const home = await figma.variables.getVariableCollectionByIdAsync(item.variableCollectionId);
  return home && home.variableIds.includes(id) ? item : null;
}

async function designOpsVariableById(ctx, id) {
  if (!ctx.variablesById.has(id)) ctx.variablesById.set(id, await designOpsFindVariable(ctx, id));
  return ctx.variablesById.get(id);
}

async function designOpsCollectionById(ctx, id) {
  if (!ctx.collectionsById.has(id)) ctx.collectionsById.set(id, await designOpsFindCollection(ctx, id));
  return ctx.collectionsById.get(id);
}

async function designOpsWriteField(ctx, node, field, value) {
  if (field === 'size') return designOpsSetSize(node, value[0], value[1]);
  if (field === 'gridCell') return node.setGridChildPosition(value[0], value[1]);
  if (field === 'locksAspect') return value ? node.lockAspectRatio() : node.unlockAspectRatio();
  if (field === 'reactions') return node.setReactionsAsync(value);
  if (field === 'vectorNetwork') return node.setVectorNetworkAsync(value);
  if (field === 'fills' && typeof node.setFillsAsync === 'function') return node.setFillsAsync(value);
  if (field === 'strokes' && typeof node.setStrokesAsync === 'function') return node.setStrokesAsync(value);
  const [kind, name] = designOpsFieldParts(field);
  if (kind === 'style') return node[`set${name[0].toUpperCase()}${name.slice(1)}Async`](value);
  if (kind === 'bound') return node.setBoundVariable(name, value ? await designOpsVariableById(ctx, value) : null);
  if (kind === 'mode') {
    const collection = await designOpsCollectionById(ctx, name);
    return value ? node.setExplicitVariableModeForCollection(collection, value) : node.clearExplicitVariableModeForCollection(collection);
  }
  node[field] = value === undefined ? null : value;
}

/* Writes only what differs, and repeats: resize resets sizing, a raw value drops its binding, a wrap mode gates other fields. */
async function designOpsRestoreFields(ctx, node, state) {
  let error = null;
  for (let pass = 0; pass < 5; pass += 1) {
    let changed = false;
    for (const field of Object.keys(state)) {
      if (designOpsSame(state[field], designOpsReadField(node, field))) continue;
      changed = true;
      try { await designOpsWriteField(ctx, node, field, state[field]); } catch (caught) { error = caught; }
    }
    if (!changed) return;
  }
  const open = Object.keys(state).filter(field => !designOpsSame(state[field], designOpsReadField(node, field)));
  if (open.length) throw Error(`${open.join(', ')} did not return to the saved value${error ? ': ' + error.message : ''}`);
}

const designOpsFieldsHold = (node, state) => Object.keys(state).every(field => designOpsSame(state[field], designOpsReadField(node, field)));

function designOpsSaveFields(node, fields) {
  const state = {};
  for (const field of fields) {
    if (field === 'size' || field.includes(':') || field === 'locksAspect' || field === 'gridCell' || field in node) {
      const value = designOpsReadField(node, field);
      if (value !== undefined) state[field] = value;
    }
  }
  return state;
}

/* The content of an instance is sealed, except inside its slots. */
function designOpsSealed(node) {
  if (!node.id.startsWith('I')) return false;
  for (let at = node.parent; at; at = at.parent) {
    if (at.type === 'SLOT') return false;
    if (at.type === 'INSTANCE') return true;
  }
  return false;
}

const designOpsSealedParent = parent => parent.type === 'INSTANCE' || (parent.type !== 'SLOT' && designOpsSealed(parent));

/* One step back. `read` gives the state that the step restores; it is stamped right after the operation, so that a rollback can tell
   what the batch wrote from what someone else changed since. `states` lists saved fields per layer, `prior` is a single saved value. */
function designOpsJournal(ctx, entry) {
  // A layer that got a new id in this batch is gone after the undo that brings back the old one; there is nothing to restore on it.
  if (!ctx.renewed.has(entry.target)) ctx.journal.push(Object.assign(entry, {step: ctx.step}));
}

const designOpsReadEntry = async entry => { try { return entry.read && await entry.read(); } catch (_) { return undefined; } };

async function designOpsStamp(ctx) {
  for (const node of ctx.fresh.splice(0)) designOpsInside(node, ctx.older).forEach(id => ctx.parts.add(id));
  for (let at = ctx.journal.length - 1; at >= 0 && ctx.journal[at].step === ctx.step; at -= 1) {
    const entry = ctx.journal[at];
    if (entry.read) {
      entry.after = await designOpsReadEntry(entry);
      entry.placed = (entry.states || []).map(([node]) => node.removed || designOpsPlaced(ctx, node));
    }
  }
}

/* An operation that only Figma undo reverts also changes instances, texts and places that were saved earlier. So the edits up to then are
   looked for before it, and the older entries get a second stamp after it. */
async function designOpsStampOlder(ctx) {
  for (const entry of ctx.journal) if (entry.read && entry.after && entry.step < ctx.step && !ctx.created.has(entry.target)) entry.late = {step: ctx.step, row: await designOpsReadEntry(entry)};
}

/* From here on only the undo of Figma can take the current operation back; the report names it when that is not possible. */
function designOpsNeedUndo(ctx, why) {
  ctx.undoStep = ctx.step;
  if (ctx.permanent.some(row => row.step === ctx.step)) return;
  const {op, index} = ctx.now, refs = [...(op.targets || []), op.target, op.style, op.variable, op.collection, op.category].map(designOpsRefText).filter(Boolean);
  const label = ref => { const node = ref === 'page' ? ctx.page : ctx.nodes.get(ref); try { return node ? `"${node.name}" (${node.id})` : `"${ref}"`; } catch (_) { return `"${ref}"`; } };
  ctx.permanent.push({step: ctx.step, index, op: op.op, why, name: designOpsFew(refs, label)});
}

/* Fields that are one thing to the user: a raw value, its style and its variable. */
const DESIGN_OPS_FIELD_ROOTS = {'style:fillStyleId': 'fills', backgrounds: 'fills', 'style:strokeStyleId': 'strokes', 'style:effectStyleId': 'effects', 'style:gridStyleId': 'layoutGrids',
  relativeTransform: 'position', descriptionMarkdown: 'description', autoRename: 'name'};
const designOpsFieldKey = (id, field) => `${id} ${DESIGN_OPS_FIELD_ROOTS[field] || field.replace(/^(bound:|bind\.)/, '')}`;

/* Auto layout, a group, a component or a layer of the batch decides the position and size of this one; so does the text of a text. */
function designOpsPlaced(ctx, node) {
  for (let at = node.parent; at; at = at.parent) if (ctx.created.has(at.id)) return true;
  const {parent} = node, holds = item => designOpsHasFlow(item) || DESIGN_OPS_GROUPS.includes(item.type);
  return designOpsIsText(node) || node.type === 'INSTANCE' || node.id.startsWith('I') || holds(node) || !parent || holds(parent);
}

const DESIGN_OPS_UNSCALED = ['name', 'visible', 'opacity', 'fills', 'style:fillStyleId', 'strokes', 'style:strokeStyleId'];
const DESIGN_OPS_STYLE_OF = {fills: 'style:fillStyleId', strokes: 'style:strokeStyleId', effects: 'style:effectStyleId', layoutGrids: 'style:gridStyleId'};

/* A change of this saved field says nothing about other people: the batch can have caused it without writing the field. */
function designOpsIndirect(ctx, node, field, after, placed) {
  if (after[DESIGN_OPS_STYLE_OF[field]] || after['bound:' + field]) return true;
  if ((field === 'name' && node.autoRename) || field === 'gridCell') return true;
  if (field === 'visible' && Object.keys(node.componentPropertyReferences || {}).length) return true;
  if (!DESIGN_OPS_UNSCALED.includes(field) && ctx.scaled.has(node.id)) return true;
  return placed && (/^bound:(width|height)$/.test(field) || (DESIGN_OPS_SIZE_STATE.includes(field) && !/^(min|max)/.test(field)));
}

function designOpsMarkScaled(ctx, node) {
  ctx.scaled.add(node.id);
  for (const child of node.children || []) designOpsMarkScaled(ctx, child);
}

/* Of a text, what comes from a style or a variable follows changes of that style or variable. */
function designOpsWords(value, scaled) {
  return {characters: value.characters, segments: scaled ? [] : value.segments.map(segment => {
    const row = {...segment}, bound = Object.keys(segment.boundVariables || {}).length;
    if (segment.textStyleId || bound) for (const name of DESIGN_OPS_STYLED) delete row[name];
    if (segment.fillStyleId) delete row.fills;
    return row;
  })};
}

/* A layer inside `node` that the batch did not make. */
function designOpsForeign(ctx, node) {
  return !!node.children && node.children.some(child => !(ctx.parts.has(child.id) || ctx.created.has(child.id) || ctx.renewed.has(child.id)) || (child.type !== 'INSTANCE' && designOpsForeign(ctx, child)));
}

/* The ids of the layers inside, without those that `except` holds and what is in them. */
const designOpsInside = (node, except = new Set()) => node.removed ? [] : (node.children || []).filter(child => !except.has(child.id)).flatMap(child => [child.id, ...(child.type === 'INSTANCE' ? [] : designOpsInside(child, except))]);

/* Finds what someone else changed since the batch wrote it, before anything is taken back. From the newest entry to the oldest, each
   field has to hold what the entry left: for the newest entry that is the current value, for an older one the value that the next
   entry found. ctx.kept says up to which entry the value of a field belongs to someone else. */
async function designOpsFindEdits(ctx) {
  const next = new Map(), swapped = new Set(), instances = ctx.journal.some(entry => ['instance properties', 'main component'].includes(entry.what));
  for (let at = ctx.journal.length - 1; at >= 0; at -= 1) {
    const entry = ctx.journal[at], {after, step} = entry;
    // Later writes to a new layer are not saved, so they cannot be told from those of others.
    if (!entry.read || !after || ctx.created.has(entry.target)) continue;
    // An operation that only Figma undo reverts can have changed these since the first stamp; the second stamp counts then.
    const unsure = step < ctx.undoStep, late = unsure && entry.late && entry.late.step === ctx.undoStep ? entry.late.row : null;
    let now;
    const test = async (id, field, prior, first, second, current, skip, moved, shape = value => value) => {
      const key = `${id} ${field}`, newer = next.get(key), stamped = moved ? second : first;
      next.set(key, {step, value: prior});
      // Two entries of one operation: only the end of the operation was stamped.
      if (skip || (newer && (newer.step === step || (moved && newer.step <= ctx.undoStep)))) return;
      const found = newer ? newer.value : current(now || (now = await designOpsReadEntry(entry) || {states: []}));
      if (found === undefined || stamped === undefined || designOpsSame(shape(found), shape(prior)) || designOpsSame(shape(found), shape(stamped))) return;
      const kept = designOpsFieldKey(id, field);
      if (!ctx.kept.has(kept)) ctx.kept.set(kept, {at, target: id, what: field, message: 'someone else changed it while the batch ran, so that value was kept'});
    };
    for (const [index, [node, id, state]] of (entry.states || []).entries()) {
      // Every row but the first is a layer inside the target, saved because its size follows the target.
      const odd = index > 0 || node.removed, moved = unsure && !odd && (node.type === 'INSTANCE' || id.startsWith('I') || designOpsIsText(node));
      for (const field of Object.keys(state)) {
        const skip = odd || designOpsIndirect(ctx, node, field, after.states[index], entry.placed[index]);
        const read = row => ((row && row.states[index]) || {})[field];
        await test(id, field, state[field], read(after), read(late), read, skip, moved || (unsure && field === 'relativeTransform'));
      }
    }
    if (!designOpsHas(entry, 'prior')) continue;
    const [text] = entry.what === 'text' ? entry.states[0] : [];
    const skip = entry.loose || (entry.what === 'instance properties' && swapped.has(entry.target))
      || (text && (text.removed || (instances && text.id.startsWith('I')) || Object.keys(text.componentPropertyReferences || {}).length > 0));
    if (entry.what === 'main component') swapped.add(entry.target);
    await test(entry.target, entry.what, entry.prior, after.value, late ? late.value : undefined, row => row.value, skip, unsure && DESIGN_OPS_NODE_ID.test(entry.target), text && !skip ? value => designOpsWords(value, ctx.scaled.has(text.id)) : undefined);
  }
}

/* Takes what belongs to someone else out of the entry at this place, and says whether nothing is left to restore. */
function designOpsKeepUser(ctx, entry, at) {
  const mine = (id, field) => { const row = ctx.kept.get(designOpsFieldKey(id, field)); return !row || row.at < at; };
  for (const [, id, state] of entry.states || []) for (const field of Object.keys(state)) if (!mine(id, field)) delete state[field];
  if (!entry.inside) return designOpsHas(entry, 'prior') && !mine(entry.target, entry.what);
  if (entry.inside.removed || !designOpsForeign(ctx, entry.inside)) return false;
  // The batch put these layers here, and their old place is gone; removing this one would remove them.
  if (!designOpsForeign({...ctx, created: new Set([...ctx.created.keys(), ...ctx.older])}, entry.inside)) return true;
  ctx.kept.set(designOpsFieldKey(entry.target, 'create'), {at, target: entry.target, what: 'create', message: 'a layer that the batch did not make is inside it, so it was kept'});
  return true;
}

function designOpsHasFlow(node) { return !!node.layoutMode && node.layoutMode !== 'NONE'; }

/* Children whose own size can follow a parent resize; only these need their geometry saved. */
function designOpsResizingChildren(parent) {
  if (!parent.children || parent.type === 'PAGE' || parent.type === 'SECTION') return [];
  const flow = designOpsHasFlow(parent), group = DESIGN_OPS_GROUPS.includes(parent.type);
  return parent.children.filter(child => {
    if (group) return true;
    if (flow) return child.layoutSizingHorizontal === 'FILL' || child.layoutSizingVertical === 'FILL';
    const rule = child.constraints;
    return !rule || rule.horizontal !== 'MIN' || rule.vertical !== 'MIN';
  }).flatMap(child => [child, ...designOpsResizingChildren(child)]);
}

const designOpsReadStates = (states, value) => ({
  states: states.map(([node, , state]) => node.removed ? {} : Object.fromEntries(Object.keys(state).map(field => [field, designOpsReadField(node, field)]))), value,
});

function designOpsSaveNode(ctx, node, fields, children) {
  const state = designOpsSaveFields(node, fields);
  const rows = (children || []).filter(child => !ctx.created.has(child.id)).map(child => [child, child.id, designOpsSaveFields(child, DESIGN_OPS_SIZE_STATE)]);
  const states = [[node, node.id, state], ...rows];
  designOpsJournal(ctx, {
    target: node.id, what: Object.keys(state).join(','), states, read: () => designOpsReadStates(states),
    undo: async () => {
      // A hugging parent has its old size only when its children do, and a filling child only when its parent does.
      if (rows.length) for (const [item, , saved] of states) if (!item.removed) await designOpsRestoreFields(ctx, item, saved).catch(() => null);
      for (const [item, , saved] of states) if (!item.removed) await designOpsRestoreFields(ctx, item, saved);
    },
    check: () => states.every(([item, , saved]) => !item.removed && designOpsFieldsHold(item, saved)),
  });
}

/* Writing the old value back can leave an override behind, which would hide later changes of the component. Only Figma undo removes it. */
function designOpsWatchOverrides(ctx, node) {
  let top = node.type === 'INSTANCE' ? node : null;
  if (node.id.startsWith('I')) for (let at = node.parent; at; at = at.parent) if (at.type === 'INSTANCE') top = at;
  if (!top || ctx.created.has(top.id) || ctx.watched.has(top.id)) return;
  ctx.watched.add(top.id);
  const prior = designOpsOverrides(top);
  designOpsJournal(ctx, {target: top.id, what: 'overrides', undo: async () => { throw Error('an override is left on the instance'); }, check: () => !top.removed && designOpsSame(prior, designOpsOverrides(top))});
}

/* What is saved of a node. It stays valid only for one operation and while nothing else was saved: values depend on parents and children, so
   a step back must find the node as it was at that moment, not as it was at the start of the batch. */
function designOpsSaved(ctx, node) {
  let saved = ctx.captured.get(node.id);
  if (!saved || saved.at !== ctx.journal.length || saved.step !== ctx.step) ctx.captured.set(node.id, saved = {fields: new Set(), text: false, at: ctx.journal.length, step: ctx.step});
  return saved;
}

/* Saves what a property write can disturb. */
function designOpsCapture(ctx, node, props) {
  if (ctx.created.has(node.id)) return;
  designOpsWatchOverrides(ctx, node);
  const {textBind, nodeBind} = designOpsTables(), text = designOpsIsText(node);
  const names = Object.keys(props).flatMap(name => name === 'bind' ? Object.keys(props.bind) : [name]);
  const spec = DESIGN_OPS_CONTRACT.props;
  const saved = designOpsSaved(ctx, node), done = saved.fields;
  const fields = new Set();
  const add = (...list) => list.forEach(field => { if (!done.has(field)) { done.add(field); fields.add(field); } });
  let children = [];
  for (const name of names) {
    if (text && ((spec[name] && spec[name].font && name !== 'textAutoResize') || textBind.has(name) || ['fills', 'fillStyle', 'hyperlink', 'autoRename'].includes(name))) {
      designOpsCaptureText(ctx, node);
    } else if (DESIGN_OPS_POSITION.includes(name)) add('relativeTransform');
    else if (DESIGN_OPS_LAYOUT.includes(name) || DESIGN_OPS_GRID_LAYOUT.includes(name)) {
      if (!done.has('layoutMode')) children = [...(node.children || [])];
      const own = ['gridAutoTracks', 'gridItemsPositioning', 'gridRowGap', 'gridColumnGap'].includes(name) ? [name] : [];
      add(...DESIGN_OPS_LAYOUT, ...(node.layoutMode === 'GRID' ? DESIGN_OPS_GRID_LAYOUT : own), ...DESIGN_OPS_SIZE_STATE);
      if (nodeBind.has(name)) add('bound:' + name);
    } else if (DESIGN_OPS_SIZE.includes(name)) {
      if (!done.has('size')) children = designOpsResizingChildren(node);
      add(...DESIGN_OPS_SIZE_STATE);
      if (nodeBind.has(name)) add('bound:' + name);
    } else if (name === 'gridCell' || name === 'gridRowSpan' || name === 'gridColumnSpan') add('gridCell', 'gridRowSpan', 'gridColumnSpan');
    else if (name === 'cornerRadius' || DESIGN_OPS_CORNERS.includes(name)) {
      if ('topLeftRadius' in node) add(...DESIGN_OPS_CORNERS, ...DESIGN_OPS_CORNERS.map(field => 'bound:' + field), 'bound:cornerRadius');
      else if (typeof node.cornerRadius === 'symbol') add('vectorNetwork');
      else add('cornerRadius', 'bound:cornerRadius');
    } else if (name === 'strokeWeight' || DESIGN_OPS_SIDES.includes(name)) {
      if ('strokeTopWeight' in node) add(...DESIGN_OPS_SIDES, ...DESIGN_OPS_SIDES.map(field => 'bound:' + field), 'bound:strokeWeight');
      else add('strokeWeight', 'bound:strokeWeight');
    } else if (name === 'fills' || name === 'fillStyle' || (name === 'backgrounds' && 'fillStyleId' in node)) add('fills', 'style:fillStyleId');
    else if (name === 'strokes' || name === 'strokeStyle') add('strokes', 'style:strokeStyleId');
    else if (name === 'effects' || name === 'effectStyle') add('effects', 'style:effectStyleId');
    else if (name === 'layoutGrids' || name === 'gridStyle') add('layoutGrids', 'style:gridStyleId');
    else if (['strokeCap', 'strokeJoin', 'handleMirroring'].includes(name) && typeof node[name] === 'symbol') add('vectorNetwork');
    else if (name === 'vectorNetwork' || name === 'vectorPaths') add('vectorNetwork', ...DESIGN_OPS_SIZE_STATE);
    else if (name === 'description' || name === 'descriptionMarkdown') add('descriptionMarkdown', 'description');
    else if (name === 'name' && text) add('name', 'autoRename');
    else if (name === 'modes') for (const ref of Object.keys(props.modes)) add('mode:' + designOpsCollection(ctx, ref).id);
    else {
      add(name);
      if (nodeBind.has(name)) add('bound:' + name);
      const prior = node[name];
      if (name === 'transform3d' && prior && prior.type === 'FREEFORM') designOpsNeedUndo(ctx, 'a freeform 3D transform cannot be written back');
      if (name === 'complexStrokeProperties' && prior && prior.brushName === 'CUSTOM') designOpsNeedUndo(ctx, 'a custom brush cannot be written back');
    }
  }
  if (fields.size) { designOpsSaveNode(ctx, node, fields, children); saved.at = ctx.journal.length; }
}

function designOpsSegments(node, fields, start, end) {
  try { return designOpsPlain(start === undefined ? node.getStyledTextSegments(fields) : node.getStyledTextSegments(fields, start, end)); }
  catch (error) {
    // An older Figma rejects the whole call for one unknown field.
    if (fields.length < 2) throw error;
    const known = fields.filter(field => { try { node.getStyledTextSegments([field], 0, 1); return true; } catch (_) { return false; } });
    if (known.length === fields.length || !known.length) throw error;
    return designOpsPlain(start === undefined ? node.getStyledTextSegments(known) : node.getStyledTextSegments(known, start, end));
  }
}

function designOpsCaptureText(ctx, node) {
  if (ctx.created.has(node.id)) return;
  designOpsWatchOverrides(ctx, node);
  const saved = designOpsSaved(ctx, node);
  if (saved.text) return;
  saved.text = true;
  const characters = node.characters;
  const segments = characters.length ? designOpsSegments(node, DESIGN_OPS_SEGMENT_FIELDS) : [];
  const state = designOpsSaveFields(node, characters.length ? DESIGN_OPS_TEXT_STATE : [...DESIGN_OPS_EMPTY_TEXT_STATE, ...DESIGN_OPS_TEXT_STATE]);
  if (designOpsTextFonts(node).some(font => !designOpsFontReady(ctx, font))) designOpsNeedUndo(ctx, 'the original font of a text is not available');
  if (segments.some(segment => Object.keys(segment.openTypeFeatures || {}).length)) designOpsNeedUndo(ctx, 'OpenType features can be read but not written');
  const read = () => ({characters: node.characters, segments: node.characters.length ? designOpsSegments(node, DESIGN_OPS_SEGMENT_FIELDS) : []});
  const holds = () => node.characters === characters && designOpsSame(segments, read().segments), states = [[node, node.id, state]];
  designOpsJournal(ctx, {
    target: node.id, what: 'text', prior: {characters, segments}, states, read: () => designOpsReadStates(states, read()),
    undo: async () => {
      if (!holds()) await designOpsRestoreText(ctx, node, characters, segments);
      await designOpsRestoreFields(ctx, node, state);
    },
    check: () => !node.removed && holds() && designOpsFieldsHold(node, state),
  });
  saved.at = ctx.journal.length;
}

async function designOpsRestoreText(ctx, node, characters, segments) {
  if (node.characters !== characters) node.characters = characters;
  for (const segment of segments) {
    const {start, end} = segment;
    const differs = field => {
      const now = designOpsSegments(node, [field], start, end);
      return now.length !== 1 || !designOpsSame(segment[field], now[0][field]);
    };
    if (!segment.textStyleId && differs('textStyleId')) await node.setRangeTextStyleIdAsync(start, end, '');
    if (!segment.fillStyleId && differs('fillStyleId')) await node.setRangeFillStyleIdAsync(start, end, '');
    for (const [field, setter] of DESIGN_OPS_SEGMENT_SETTERS) {
      const value = segment[field];
      if (value === undefined || (value === null && field !== 'hyperlink') || !differs(field)) continue;
      node['setRange' + setter](start, end, value);
    }
    if (segment.textStyleId && differs('textStyleId')) await node.setRangeTextStyleIdAsync(start, end, segment.textStyleId);
    if (segment.fillStyleId && differs('fillStyleId')) await node.setRangeFillStyleIdAsync(start, end, segment.fillStyleId);
    const now = designOpsSegments(node, ['boundVariables'], start, end);
    for (const field of designOpsTables().textBind) {
      const wanted = segment.boundVariables && segment.boundVariables[field] ? segment.boundVariables[field].id : null;
      if (now.every(row => (row.boundVariables && row.boundVariables[field] ? row.boundVariables[field].id : null) === wanted)) continue;
      node.setRangeBoundVariable(start, end, field, wanted ? await designOpsVariableById(ctx, wanted) : null);
    }
  }
}

/* ---- property writes ---- */
function designOpsSetSize(node, width, height) {
  const size = [Math.max(0.01, width), node.type === 'LINE' ? 0 : Math.max(0.01, height)];
  if (node.type === 'COMPONENT_SET' || (node.type === 'SECTION' && typeof node.resize !== 'function')) node.resizeWithoutConstraints(...size);
  else node.resize(...size);
}

/* resize() turns both axes to FIXED and stops text from growing; keep whatever the caller did not ask to change. */
function designOpsResize(node, props) {
  const horizontal = node.layoutSizingHorizontal, vertical = node.layoutSizingVertical, auto = node.textAutoResize;
  designOpsSetSize(node, props.width === undefined ? node.width : props.width, props.height === undefined ? node.height : props.height);
  if (node.type === 'TEXT') {
    if (props.textAutoResize !== undefined) return;
    const next = props.height !== undefined ? 'NONE' : auto === 'NONE' || auto === 'TRUNCATE' ? auto : 'HEIGHT';
    if (node.textAutoResize !== next) node.textAutoResize = next;
    return;
  }
  if (props.width === undefined && props.layoutSizingHorizontal === undefined && horizontal && horizontal !== 'FIXED') node.layoutSizingHorizontal = horizontal;
  if (props.height === undefined && props.layoutSizingVertical === undefined && vertical && vertical !== 'FIXED') node.layoutSizingVertical = vertical;
}

function designOpsRequire(holder, member, target) {
  if (typeof holder[member] !== 'function') throw designOpsError('unsupported-in-this-figma', `This Figma version has no ${member}`, target);
}

/* Records the last value asked for, so that verification compares the end state only. */
function designOpsWant(ctx, node, prop, value) {
  let row = ctx.wanted.get(node.id);
  if (!row) ctx.wanted.set(node.id, row = {node, props: new Map()});
  const drop = names => names.forEach(name => row.props.delete(name));
  if (prop === 'fillStyle' && value) drop(['fills', 'backgrounds']);
  if (prop === 'fills') drop(['fillStyle']);
  if (prop === 'strokeStyle' && value) drop(['strokes']);
  if (prop === 'strokes') drop(['strokeStyle']);
  if (prop === 'effectStyle' && value) drop(['effects']);
  if (prop === 'effects') drop(['effectStyle']);
  if (prop === 'gridStyle' && value) drop(['layoutGrids']);
  if (prop === 'layoutGrids') drop(['gridStyle']);
  if (prop === 'textStyle' && value) drop(['fontName', 'fontSize', 'lineHeight', 'letterSpacing', 'textCase', 'paragraphSpacing', 'paragraphIndent', 'textDecoration']);
  if (prop === 'cornerRadius') drop(DESIGN_OPS_CORNERS);
  if (prop === 'strokeWeight') drop(DESIGN_OPS_SIDES);
  if (DESIGN_OPS_CORNERS.includes(prop)) drop(['cornerRadius']);
  if (DESIGN_OPS_SIDES.includes(prop)) drop(['strokeWeight']);
  if (prop === 'relativeTransform') drop(['x', 'y', 'rotation']);
  if (['x', 'y', 'rotation'].includes(prop)) drop(['relativeTransform']);
  const bound = row.props.get('bind');
  if (prop === 'bind') drop(Object.keys(value));
  else if (bound && bound[prop]) delete bound[prop];
  row.props.set(prop, prop === 'bind' || prop === 'modes' ? {...row.props.get(prop), ...value} : value);
  const text = ctx.ranges.get(node.id);
  if (text) for (const name of prop === 'bind' ? Object.keys(value).map(field => 'bind.' + field) : [prop]) designOpsDropSpans(text, name, 0, Infinity);
}

/* ---- text ranges to read back ---- */
const DESIGN_OPS_STYLED = ['fontName', 'fontSize', 'textCase', 'lineHeight', 'letterSpacing', 'textDecoration', 'paragraphIndent', 'paragraphSpacing', 'listSpacing', 'textWrapStyle'];

/* What a write replaces: a style and its fields, a raw value and its variable. */
function designOpsReplaces(name) {
  const field = name.replace(/^bind\./, ''), faces = ['bind.fontFamily', 'bind.fontStyle', 'bind.fontWeight'];
  if (name === 'textStyle') return ['textStyle', ...DESIGN_OPS_STYLED, ...DESIGN_OPS_STYLED.map(item => 'bind.' + item), ...faces];
  if (name === 'fills' || name === 'fillStyle') return ['fills', 'fillStyle'];
  if (name === 'fontName') return ['textStyle', 'fontName', ...faces];
  if (faces.includes(name)) return ['textStyle', 'fontName', name];
  return [...(DESIGN_OPS_STYLED.includes(field) ? ['textStyle'] : []), field, 'bind.' + field];
}

function designOpsDropSpans(row, name, start, end) {
  const gone = designOpsReplaces(name);
  row.spans = row.spans.flatMap(span => !gone.includes(span.name) || span.end <= start || span.start >= end ? [span]
    : [{...span, end: start}, {...span, start: end}].filter(rest => rest.start < rest.end));
}

function designOpsWantRange(ctx, node, start, end, name, value) {
  let row = ctx.ranges.get(node.id);
  if (!row || row.text !== node.characters) ctx.ranges.set(node.id, row = {node, text: node.characters, spans: []});
  designOpsDropSpans(row, name, start, end);
  row.spans.push({name, start, end, value});
  const whole = start === 0 && end === node.characters.length ? ctx.wanted.get(node.id) : null;
  if (!whole) return;
  // A range over the whole text also replaces what an earlier operation asked of the layer.
  const gone = designOpsReplaces(name), bound = whole.props.get('bind');
  for (const item of gone) { whole.props.delete(item); if (bound && item.startsWith('bind.')) delete bound[item.slice(5)]; }
}

function designOpsForget(ctx, node, names) {
  for (const {id} of node.findAll ? [node, ...node.findAll(() => true)] : [node]) {
    const row = ctx.wanted.get(id), text = ctx.ranges.get(id);
    if (row) for (const name of names || [...row.props.keys()]) row.props.delete(name);
    if (text) text.spans = text.spans.filter(span => names && !names.includes(span.name));
  }
}

const designOpsForgetGeometry = (ctx, node) => designOpsForget(ctx, node, [...DESIGN_OPS_POSITION, 'width', 'height', 'gridCell', 'fontSize']);

function designOpsPropertyOwner(node) {
  for (let at = node.parent; at; at = at.parent) {
    if (at.type === 'COMPONENT') return at.parent && at.parent.type === 'COMPONENT_SET' ? at.parent : at;
  }
  return null;
}

/* Component properties other than variants carry a "#id" suffix; a bare name must match exactly one of them. */
function designOpsPropertyKey(definitions, name) {
  if (designOpsHas(definitions, name)) return name;
  const found = Object.keys(definitions).filter(key => key.includes('#') && key.slice(0, key.lastIndexOf('#')) === name);
  if (found.length === 1) return found[0];
  throw designOpsError(found.length ? 'ambiguous-property' : 'unknown-property',
    `${found.length || 'No'} component property "${name}"; available: ${Object.keys(definitions).map(key => key.replace(/#-?\d+:-?\d+$/, '')).join(', ') || 'none'}`, name);
}

function designOpsReferences(ctx, node, value) {
  if (!value) return value === undefined ? null : value;
  const owner = designOpsPropertyOwner(node), result = {};
  for (const field of Object.keys(value)) {
    const key = designOpsResolve(ctx, value[field]);
    result[field] = key && !/#-?\d+:-?\d+$/.test(key) && owner ? designOpsPropertyKey(owner.componentPropertyDefinitions, key) : key;
  }
  return result;
}

async function designOpsBind(ctx, node, field, value, props) {
  const variable = value === null ? null : designOpsVariable(ctx, value);
  if (variable && field === 'fontFamily') await designOpsNeedFamilies(ctx, variable, node, node.id);
  // Figma notes the variable of a side that hugs or fills, but does not use its size. The other side keeps its sizing.
  const sizing = variable && {width: 'layoutSizingHorizontal', height: 'layoutSizingVertical'}[field];
  if (sizing && !props[sizing] && node[sizing] && node[sizing] !== 'FIXED') node[sizing] = 'FIXED';
  node.setBoundVariable(field, variable);
  return variable ? variable.id : null;
}

/* Writes one property and returns the resolved value, or a promise of it. */
function designOpsWriteProp(ctx, node, name, value, props) {
  switch (name) {
    case 'textStyle': case 'fillStyle': case 'strokeStyle': case 'effectStyle': case 'gridStyle': {
      const spec = DESIGN_OPS_CONTRACT.props[name];
      designOpsRequire(node, spec.setter, node.id);
      const style = value === null ? null : designOpsStyle(ctx, value, spec.style);
      return Promise.resolve(node[spec.setter](style ? style.id : '')).then(() => style ? style.id : null);
    }
    case 'fills': case 'strokes': {
      const paints = designOpsPaints(ctx, value, node), setter = name === 'fills' ? 'setFillsAsync' : 'setStrokesAsync';
      if (paints.some(paint => paint.type === 'PATTERN')) {
        designOpsRequire(node, setter, node.id);
        return node[setter](paints).then(() => paints);
      }
      node[name] = paints;
      if (designOpsWriteTwice(paints)) node[name] = paints;
      return paints;
    }
    case 'backgrounds': case 'prototypeBackgrounds': return node[name] = designOpsPaints(ctx, value, node);
    case 'effects': return node.effects = value.map(effect => designOpsEffect(ctx, effect, node));
    case 'layoutGrids': return node.layoutGrids = value.map(grid => designOpsGrid(ctx, grid));
    case 'textDecorationColor': {
      const paint = value && designOpsIsObject(value.value) ? {value: designOpsPaint(ctx, value.value, node)} : value;
      return node[name] = paint;
    }
    case 'reactions': {
      const reactions = designOpsReactions(ctx, value);
      designOpsRequire(node, 'setReactionsAsync', node.id);
      return node.setReactionsAsync(reactions).then(() => reactions);
    }
    case 'vectorNetwork': {
      const network = designOpsResolve(ctx, value);
      if (network.regions) network.regions = network.regions.map(region => region.fills ? {...region, fills: designOpsPaints(ctx, region.fills, node)} : region);
      return node.setVectorNetworkAsync(network).then(() => network);
    }
    case 'annotations': return node.annotations = designOpsAnnotations(designOpsResolve(ctx, value));
    case 'componentPropertyReferences': return node[name] = designOpsReferences(ctx, node, value);
    case 'characters':
      // Writing the same text again would flatten its range styles.
      if (node.characters !== value) node.characters = value;
      return value;
    case 'gridCell':
      // At its new cell the layer can only be as wide as it will be; a wider one is written after the cell.
      for (const span of ['gridRowSpan', 'gridColumnSpan']) if (props[span] < node[span]) node[span] = props[span];
      if (node.gridRowAnchorIndex !== value[0] || node.gridColumnAnchorIndex !== value[1]) node.setGridChildPosition(value[0], value[1]);
      return value;
    case 'gridRowCount': case 'gridColumnCount':
      if (props.gridAutoTracks === 'NONE' && node.gridAutoTracks === 'ROWS') node.gridAutoTracks = 'NONE';
      node[name] = value;
      return value;
    case 'gridRowSizes': case 'gridColumnSizes': {
      const [sizing, edge] = name === 'gridColumnSizes' ? ['layoutSizingHorizontal', 'width'] : ['layoutSizingVertical', 'height'];
      // A FLEX track is invalid while the container hugs that axis, and the requested size is only written later.
      if (value.some(track => track.type === 'FLEX') && node[sizing] === 'HUG' && (props[edge] !== undefined || (props[sizing] && props[sizing] !== 'HUG'))) node[sizing] = 'FIXED';
      node[name] = value;
      return value;
    }
    case 'layoutSizingHorizontal':
      // Text that grows sideways ignores FILL.
      if (value === 'FILL' && node.type === 'TEXT' && node.textAutoResize === 'WIDTH_AND_HEIGHT' && props.textAutoResize === undefined) node.textAutoResize = 'HEIGHT';
      node[name] = value;
      return value;
    case 'modes': return (async () => {
      const result = {};
      for (const ref of Object.keys(value)) {
        const collection = designOpsCollection(ctx, ref);
        const mode = value[ref] === null ? null : designOpsMode(collection, designOpsRefText(value[ref]));
        if (mode === null) node.clearExplicitVariableModeForCollection(collection);
        else await designOpsRetryFonts(ctx, () => node.setExplicitVariableModeForCollection(collection, mode));
        result[collection.id] = mode;
      }
      return result;
    })();
    case 'bind': return (async () => {
      const result = {};
      for (const field of Object.keys(value)) result[field] = await designOpsBind(ctx, node, field, value[field], props);
      return result;
    })();
    default: {
      const spec = DESIGN_OPS_CONTRACT.props[name];
      if (!(name in node)) throw designOpsError('unsupported-in-this-figma', `This Figma version has no ${name} on ${node.type}`, node.id);
      return node[name] = spec.value === 'json' ? designOpsResolve(ctx, value) : value;
    }
  }
}

/* Outside auto layout Figma takes no sizing mode of a text; there the text box itself grows with the words. */
function designOpsTextBox(node, props) {
  const {layoutSizingHorizontal: wide, layoutSizingVertical: high, ...rest} = props;
  if (node.type !== 'TEXT' || (wide !== 'HUG' && high !== 'HUG') || (node.parent && designOpsHasFlow(node.parent))) return props;
  const grows = wide === 'HUG' || (wide === undefined && props.width === undefined && node.textAutoResize === 'WIDTH_AND_HEIGHT');
  return {textAutoResize: grows ? 'WIDTH_AND_HEIGHT' : 'HEIGHT', ...rest};
}

/* The styles and variables that hold a value of the layer. */
function designOpsTies(node) {
  const ties = new Map(), bound = node.boundVariables || {};
  for (const [field, prop] of [['textStyleId', 'textStyle'], ['fillStyleId', 'fillStyle'], ['strokeStyleId', 'strokeStyle'], ['effectStyleId', 'effectStyle'], ['gridStyleId', 'gridStyle']]) {
    if (typeof node[field] === 'string' && node[field]) ties.set(prop, node[field]);
  }
  for (const field of Object.keys(bound)) if (field !== 'componentProperties' && designOpsBoundId(node, field)) ties.set(field, designOpsBoundId(node, field));
  return ties;
}

/* A raw value takes the place of a style or a variable without a word; the caller did not ask for that. */
async function designOpsNoteUntied(ctx, node, before, props) {
  if (!before.size) return;
  const after = designOpsTies(node), {props: specs, textBind} = designOpsTables(), asked = {...props, ...props.bind};
  for (const [name, id] of before) {
    const style = specs[name] && specs[name].value === 'styleRef';
    if (after.has(name) || designOpsHas(asked, name) && (style || (props.bind && designOpsHas(props.bind, name)))) continue;
    if (!style && ((name === 'fills' && props.fillStyle) || (name === 'strokes' && props.strokeStyle) || (name === 'effects' && props.effectStyle) || (textBind.has(name) && props.textStyle))) continue;
    const item = style ? ctx.stylesById.get(id) || await ctx.figma.getStyleByIdAsync(id) : await designOpsVariableById(ctx, id);
    const key = `${name} ${id}`, row = ctx.untied.get(key) || {style, name, label: item ? item.name : id, nodes: []};
    row.nodes.push(node.id);
    ctx.untied.set(key, row);
  }
}

async function designOpsApplyProps(ctx, node, given) {
  if (!given) return;
  const props = designOpsTextBox(node, given), before = ctx.created.has(node.id) ? new Map() : designOpsTies(node);
  designOpsCapture(ctx, node, props);
  ctx.touched.set(node.id, node);
  if (['x', 'y', 'relativeTransform'].some(name => props[name] !== undefined)) ctx.loose.delete(node.id);
  let sized = false;
  for (const name of designOpsOrdered(props, designOpsTables().propOrder)) {
    try {
      if (name === 'width' || name === 'height') {
        if (!sized) designOpsResize(node, props);
        sized = true;
        designOpsWant(ctx, node, name, props[name]);
        continue;
      }
      let written = designOpsWriteProp(ctx, node, name, props[name], props);
      if (written && typeof written.then === 'function') written = await written;
      designOpsWant(ctx, node, name, written);
    } catch (error) {
      if (!error.designOpsCode) error.message = `${name}: ${error.message}`;
      throw error;
    }
  }
  await designOpsNoteUntied(ctx, node, before, props);
}

/* ---- tree ---- */
/* Final index, whatever a move inside the same parent does to the positions. */
function designOpsInsert(ctx, parent, node, index) {
  const same = node.parent && node.parent.id === parent.id, count = parent.children.length, groups = designOpsGroupsAbove([node]);
  designOpsPutIn(parent, node, index, same, count);
  designOpsNoteLost(ctx, groups);
}

function designOpsPutIn(parent, node, index, same, count) {
  if (index === undefined || index === null || index >= (same ? count - 1 : count)) { parent.appendChild(node); return; }
  parent.insertChild(index, node);
  if (same) {
    const now = parent.children.findIndex(child => child.id === node.id);
    if (now !== index) parent.insertChild(index + (index - now), node);
  }
}

/* Figma removes a group together with its last layer. */
function designOpsGroupsAbove(nodes) {
  const groups = new Map();
  for (const node of nodes) for (let at = node.parent; at && [...DESIGN_OPS_GROUPS, 'COMPONENT_SET'].includes(at.type); at = at.parent) groups.set(at.id, at);
  return groups;
}

function designOpsNoteLost(ctx, groups) { for (const [id, group] of groups) if (group.removed) designOpsGone(ctx, id); }

function designOpsMultiply(a, b) {
  return [0, 1].map(row => [0, 1, 2].map(col => a[row][0] * b[0][col] + a[row][1] * b[1][col] + (col === 2 ? a[row][2] : 0)));
}

function designOpsInvert(m) {
  const [[a, c, e], [b, d, f]] = m, det = a * d - b * c;
  return [[d / det, -c / det, (c * f - d * e) / det], [-b / det, a / det, (b * e - a * f) / det]];
}

/* x and y count from the nearest frame-like container, not from a group. */
function designOpsPlaceAt(node, absolute) {
  let base = node.parent;
  while (base && DESIGN_OPS_GROUPS.includes(base.type)) base = base.parent;
  if (node.parent && designOpsHasFlow(node.parent) && node.layoutPositioning !== 'ABSOLUTE') return;
  node.relativeTransform = base && base.absoluteTransform ? designOpsMultiply(designOpsInvert(base.absoluteTransform), absolute) : absolute;
}

function designOpsSavePlace(ctx, node) {
  // A new layer goes back too: the layers next to it are counted from it, and older layers inside it must not be in its new parent
  // when that is scaled back.
  const plain = node.type === 'PAGE' || (ctx.created.has(node.id) && !designOpsForeign(ctx, node));
  const parent = node.parent, index = parent.children.findIndex(child => child.id === node.id);
  const state = plain ? {} : designOpsSaveFields(node, DESIGN_OPS_SIZE_STATE);
  if (parent.layoutMode === 'GRID' && !plain) Object.assign(state, designOpsSaveFields(node, ['gridCell', 'gridRowSpan', 'gridColumnSpan']));
  // A group disappears with its last child and cannot be written back.
  if ([...DESIGN_OPS_GROUPS, 'COMPONENT_SET'].includes(parent.type) && parent.children.length === 1) designOpsNeedUndo(ctx, 'a group lost its last child');
  if (!ctx.created.has(node.id)) ctx.older.add(node.id);
  const states = [[node, node.id, state]];
  designOpsJournal(ctx, {
    target: node.id, what: 'parent', prior: parent.id, states, read: () => designOpsReadStates(states, node.parent.id),
    undo: async () => {
      designOpsInsert(ctx, parent, node, index);
      await designOpsRestoreFields(ctx, node, state);
    },
    check: () => !node.removed && !!node.parent && node.parent.id === parent.id && parent.children.findIndex(child => child.id === node.id) === index && designOpsFieldsHold(node, state),
  });
}

/* Layers that one operation puts into a new one. Each goes back to its own index: the lowest first, and with the new layer behind them all. */
function designOpsSavePlaces(ctx, nodes) {
  const at = node => node.parent.children.findIndex(child => child.id === node.id);
  for (const node of [...nodes].sort((a, b) => at(b) - at(a))) designOpsSavePlace(ctx, node);
}

function designOpsStepAside(ctx, node) {
  const last = () => node.removed || node.parent.children[node.parent.children.length - 1].id === node.id;
  designOpsJournal(ctx, {target: node.id, what: 'place', undo: async () => node.parent.appendChild(node), check: last});
}

function designOpsGone(ctx, id) {
  if (!ctx.created.delete(id) && !ctx.parts.has(id) && !ctx.deleted.includes(id)) { ctx.deleted.push(id); designOpsNeedUndo(ctx, 'a layer that was there before is gone'); }
  ctx.touched.delete(id);
}

function designOpsMade(ctx, op, node, journal) {
  ctx.created.set(node.id, node);
  ctx.touched.set(node.id, node);
  ctx.nodes.set(node.id, node);
  ctx.fresh.push(node);
  if (journal !== false) {
    designOpsJournal(ctx, {
      target: node.id, what: 'create', inside: node,
      undo: async () => { if (!node.removed) node.remove(); },
      check: () => node.removed,
    });
  }
  if (op.as) ctx.names.set(op.as, {kind: 'node', value: node});
  return node;
}

/* The sibling given by before or after, or the plain index. */
function designOpsIndexOf(ctx, op, parent, node) {
  const ref = op.before !== undefined ? op.before : op.after;
  if (ref === undefined) return op.index;
  const anchor = designOpsNode(ctx, ref);
  if (!anchor.parent || anchor.parent.id !== parent.id) throw designOpsError('not-a-sibling', `"${ref}" is not a child of the target parent`, ref);
  const rest = parent.children.filter(child => child.id !== node.id);
  return rest.findIndex(child => child.id === anchor.id) + (op.after !== undefined ? 1 : 0);
}

const DESIGN_OPS_FACTORIES = {
  FRAME: 'createFrame', SECTION: 'createSection', COMPONENT: 'createComponent', TEXT: 'createText', RECTANGLE: 'createRectangle', ELLIPSE: 'createEllipse',
  LINE: 'createLine', POLYGON: 'createPolygon', STAR: 'createStar', VECTOR: 'createVector', SLICE: 'createSlice', PAGE: 'createPage', PAGE_DIVIDER: 'createPageDivider',
};

function designOpsCreate(ctx, op) {
  const {figma} = ctx;
  if (op.type === 'SVG') {
    const node = figma.createNodeFromSvg(op.svg);
    if (op.key) designOpsMarkSvg(node, op.svg);
    return node;
  }
  if (op.type === 'INSTANCE') return designOpsMain(ctx, op.component).createInstance();
  if (op.type === 'TEXT_PATH') {
    designOpsRequire(figma, 'createTextPath');
    const vector = designOpsNode(ctx, op.vector);
    const {id} = vector;
    if (!ctx.created.has(id)) designOpsNeedUndo(ctx, 'the vector became a text path');
    const node = figma.createTextPath(vector, op.segment, op.offset);
    if (vector.removed) designOpsGone(ctx, id);
    return node;
  }
  const factory = DESIGN_OPS_FACTORIES[op.type];
  designOpsRequire(figma, factory);
  return op.type === 'PAGE_DIVIDER' && op.props && op.props.name ? figma[factory](op.props.name) : figma[factory]();
}

function designOpsTextHash(text) {
  let hash = 5381;
  for (let index = 0; index < text.length; index += 1) hash = ((hash * 33) ^ text.charCodeAt(index)) >>> 0;
  return `${text.length}:${hash}`;
}

/* Which picture the frame shows, and which layers inside it came with the picture. */
function designOpsMarkSvg(node, svg) { node.setPluginData(DESIGN_OPS_SVG_KEY, [designOpsTextHash(svg), ...node.children.map(child => child.id)].join(' ')); }

/* A component, or the default variant of a set. */
function designOpsMain(ctx, ref) {
  const node = ctx.components.get(ref) || designOpsNode(ctx, ref);
  if (node.type === 'COMPONENT_SET') return node.defaultVariant;
  if (node.type !== 'COMPONENT') throw designOpsError('not-a-component', `"${ref}" is a ${node.type}`, ref);
  return node;
}

/* An earlier run made this node: bring it to the requested state instead of making a second one. */
async function designOpsReuse(ctx, op, node, parent) {
  const [hash, ...shapes] = op.type === 'SVG' ? node.getPluginData(DESIGN_OPS_SVG_KEY).split(' ') : [];
  if (op.type === 'SVG' && hash !== designOpsTextHash(op.svg)) {
    designOpsNeedUndo(ctx, 'the content of an SVG was replaced');
    await designOpsWitness(ctx, node.id, 'children', () => node.children.map(child => child.id));
    const next = ctx.figma.createNodeFromSvg(op.svg), props = op.props || {}, mine = [...next.children];
    // Layers that someone added to the picture stay, on top of the new one.
    const old = node.children.filter(child => !shapes.length || shapes.includes(child.id)), gone = old.map(child => child.id), kept = node.children.filter(child => !gone.includes(child.id));
    for (const child of old) { const ids = [child.id, ...designOpsInside(child)]; child.remove(); ids.forEach(id => designOpsGone(ctx, id)); }
    // An axis without a size of its own takes the one of the new picture; then the new shapes scale to the frame, as they do on a first run.
    const free = names => !names.some(name => props[name] !== undefined || (props.bind || {})[name]), size = {};
    if (free(['width', 'layoutSizingHorizontal'])) size.width = next.width;
    if (free(['height', 'layoutSizingVertical'])) size.height = next.height;
    if (Object.keys(size).length) designOpsResize(node, size);
    designOpsSetSize(next, node.width, node.height);
    mine.forEach((child, index) => node.insertChild(index, child));
    next.remove();
    ctx.fresh.push(...mine);
    mine.forEach(child => ctx.parts.add(child.id));
    node.setPluginData(DESIGN_OPS_SVG_KEY, [designOpsTextHash(op.svg), ...mine.map(child => child.id)].join(' '));
    if (kept.length) designOpsWarn(ctx, 'layers-kept', node.id, `${kept.length} layers that did not come with the old picture of "${op.key}" stay on top of the new one: ${kept.slice(0, 10).map(child => `${child.id} "${child.name}"`).join(', ')}`);
  }
  if (op.type === 'INSTANCE') {
    const source = ctx.components.get(op.component) || designOpsNode(ctx, op.component), main = designOpsMain(ctx, op.component), now = await node.getMainComponentAsync();
    // A set stands for any of its variants; the one that is chosen on the instance stays.
    const chosen = now && source.type === 'COMPONENT_SET' && now.parent && now.parent.id === source.id;
    if (!chosen && (!now || now.id !== main.id)) await designOpsSwap(ctx, node, main);
  }
  if (op.parent !== undefined && node.type !== 'PAGE' && !ctx.standing.has(node.id) && (node.parent.id !== parent.id || designOpsMisplaced(ctx, op, parent, node))) {
    const index = designOpsSpot(ctx, op, parent, node);
    designOpsSavePlace(ctx, node);
    designOpsInsert(ctx, parent, node, index);
  }
  designOpsAgain(ctx, op, node);
}

/* Where a layer belongs when its document runs again: right after the layer that the document has before it. */
function designOpsSpot(ctx, op, parent, node) {
  if (op.index !== undefined || op.parent === undefined || !ctx.settled.has(parent.id)) return op.index;
  const rest = parent.children.filter(child => child.id !== node.id), place = id => rest.findIndex(child => child.id === id), at = place(ctx.previous.get(parent.id));
  if (at >= 0) return at + 1;
  if (ctx.previous.has(parent.id)) return undefined;
  const following = ctx.rows.slice(ctx.step).filter(row => row.op.op === 'create' && row.op.parent === op.parent && ctx.keyed.has(row.op.key)).map(row => place(ctx.keyed.get(row.op.key).id)).find(index => index >= 0);
  return following;
}

function designOpsMisplaced(ctx, op, parent, node) {
  const place = id => parent.children.findIndex(child => child.id === id), at = place(node.id);
  return op.index === undefined ? place(ctx.previous.get(parent.id)) > at : op.index !== at;
}

/* The operation finds its result in the file. */
function designOpsAgain(ctx, op, node) {
  if (op.as) ctx.names.set(op.as, {kind: 'node', value: node});
  ctx.nodes.set(node.id, node);
  ctx.touched.set(node.id, node);
  ctx.reused.push(op.as || op.key);
  // Only a copy of the original is left, or the layer got a new id; from now on this one answers for the key.
  if (node.getPluginData(DESIGN_OPS_KEY) && node.getPluginData(DESIGN_OPS_KEY_OWNER) !== node.id) {
    designOpsSaveValue(ctx, node.id, 'key owner', () => node.getPluginData(DESIGN_OPS_KEY_OWNER), text => node.setPluginData(DESIGN_OPS_KEY_OWNER, text));
    node.setPluginData(DESIGN_OPS_KEY_OWNER, node.id);
  }
}

function designOpsSetKey(ctx, node, key) {
  node.setPluginData(DESIGN_OPS_KEY, key);
  node.setPluginData(DESIGN_OPS_KEY_OWNER, node.id);
  ctx.keyed.set(key, node);
}

/* Puts a node that Figma made somewhere else under the requested parent, without moving it on the page. */
function designOpsAdopt(ctx, node, parent, index) {
  const absolute = designOpsPlain(node.absoluteTransform);
  if (node.parent && node.parent.id === parent.id && index === undefined) return;
  designOpsInsert(ctx, parent, node, index);
  if (absolute) designOpsPlaceAt(node, absolute);
}

function designOpsHome(ctx, op, sibling) { return op.parent !== undefined ? designOpsNode(ctx, op.parent) : sibling.parent; }

function designOpsFind(text, range) {
  const found = [];
  for (let at = text.indexOf(range); at !== -1 && range.length; at = text.indexOf(range, at + range.length)) found.push(at);
  return found;
}

/* One place, unless the caller names an occurrence; a silent edit of the wrong word is worse than a refusal. */
function designOpsOccurrences(node, wanted, occurrence) {
  const found = designOpsFind(node.characters, wanted);
  if (!found.length) throw designOpsError('text-not-found', `The text does not contain "${wanted.slice(0, 60)}"`, node.id);
  if (occurrence === 'all') return found;
  if (occurrence === undefined && found.length > 1) {
    throw designOpsError('ambiguous-match', `"${wanted.slice(0, 60)}" occurs ${found.length} times; give occurrence 1-${found.length} or "all"`, node.id);
  }
  const at = found[(occurrence || 1) - 1];
  if (at === undefined) throw designOpsError('text-not-found', `"${wanted.slice(0, 60)}" occurs ${found.length} times, not ${occurrence}`, node.id);
  return [at];
}

async function designOpsWriteRange(ctx, node, start, end, props) {
  const {ranges, rangeOrder} = designOpsTables();
  if (!Number.isInteger(start) || !Number.isInteger(end) || start < 0 || end <= start || end > node.characters.length) {
    throw designOpsError('range-out-of-bounds', `Range ${start}-${end} is outside a text of ${node.characters.length} characters`, node.id);
  }
  for (const name of designOpsOrdered(props, rangeOrder)) {
    const value = props[name], setter = ranges[name];
    designOpsRequire(node, setter, node.id);
    if (name === 'bind') {
      for (const field of Object.keys(value)) {
        const variable = value[field] === null ? null : designOpsVariable(ctx, value[field]);
        node.setRangeBoundVariable(start, end, field, variable);
        designOpsWantRange(ctx, node, start, end, 'bind.' + field, variable && variable.id);
      }
      continue;
    }
    const written = name === 'textStyle' || name === 'fillStyle' ? (value === null ? '' : designOpsStyle(ctx, value, name === 'textStyle' ? 'TEXT' : 'PAINT').id)
      : name === 'fills' ? designOpsPaints(ctx, value, node)
        : name === 'textDecorationColor' && designOpsIsObject(value.value) ? {value: designOpsPaint(ctx, value.value, node)} : designOpsResolve(ctx, value);
    await node[setter](start, end, written);
    designOpsWantRange(ctx, node, start, end, name, written);
  }
}

/* Figma can replace a layer when it enters a slot of an instance; the old handle fails on the next write then. */
function designOpsRetake(ctx, op, parent, node) {
  if (parent.type !== 'SLOT' || !parent.id.startsWith('I')) return node;
  const {id} = node, now = parent.children.find(child => child.id === id) || parent.children[op.index === undefined ? parent.children.length - 1 : op.index];
  if (now.id !== id) for (const map of [ctx.created, ctx.touched, ctx.nodes]) map.delete(id);
  return designOpsMade(ctx, op, now);
}

/* Something new made of layers that had no position yet has none either. */
const designOpsLoose = (ctx, nodes) => nodes.every(node => ctx.loose.has(node.id));

const DESIGN_OPS_NODE_HANDLERS = {
  async create(ctx, op) {
    const page = op.type === 'PAGE' || op.type === 'PAGE_DIVIDER';
    const parent = page ? ctx.figma.root : designOpsNode(ctx, op.parent === undefined ? 'page' : op.parent);
    const old = op.key ? ctx.keyed.get(op.key) : null;
    if (old && !old.removed) {
      await designOpsReuse(ctx, op, old, parent);
      if (!page) ctx.previous.set(old.parent.id, old.id);
      // Inside its component set the set decides where a variant lies.
      const {x, y, ...rest} = op.props || {};
      return designOpsApplyProps(ctx, old, ctx.standing.has(old.id) ? rest : op.props);
    }
    let node = designOpsMade(ctx, op, designOpsCreate(ctx, op));
    if (page) await designOpsLoadPage(node);
    // A text path takes the place of its vector, so it moves only when a parent is named.
    if (page ? op.index !== undefined : op.type !== 'TEXT_PATH' || op.parent !== undefined) designOpsInsert(ctx, parent, node, page ? op.index : designOpsSpot(ctx, op, parent, node));
    if (!page) {
      node = designOpsRetake(ctx, op, parent, node);
      ctx.previous.set(parent.id, node.id);
      if (parent.type === 'PAGE' && op.type !== 'TEXT_PATH') ctx.loose.add(node.id);
    }
    if (op.key) designOpsSetKey(ctx, node, op.key);
    // An instance can inherit the key of its component and would then answer for it.
    else if (op.type === 'INSTANCE' && node.getPluginData(DESIGN_OPS_KEY)) node.setPluginData(DESIGN_OPS_KEY, '');
    await designOpsApplyProps(ctx, node, op.props);
  },
  async set(ctx, op) {
    for (const node of designOpsTargets(ctx, op)) {
      if (op.expect && !ctx.created.has(node.id)) {
        // The person at the screen can have changed the layer since the check. Values that this batch has changed itself say nothing.
        const written = ctx.wanted.get(node.id), after = field => ({...(DESIGN_OPS_STYLE_OF[field] ? {[DESIGN_OPS_STYLE_OF[field]]: designOpsReadField(node, DESIGN_OPS_STYLE_OF[field])} : {}), ['bound:' + field]: designOpsBoundId(node, field)});
        designOpsCheckExpect(ctx, node, op.expect, name => (written && written.props.size > 0) || [...DESIGN_OPS_POSITION, ...DESIGN_OPS_SIZE].includes(name) || designOpsIndirect(ctx, node, name, after(name), true));
      }
      await designOpsApplyProps(ctx, node, op.props);
    }
  },
  async move(ctx, op) {
    const parent = designOpsNode(ctx, op.parent), nodes = designOpsTargets(ctx, op), ids = new Set(nodes.map(node => node.id));
    // The layers land side by side, in the given order, before the one that is to follow them.
    const rest = parent.children.filter(child => !ids.has(child.id)), ref = op.before !== undefined ? op.before : op.after;
    let next = op.index === undefined ? undefined : rest[op.index];
    if (ref !== undefined) {
      const at = rest.findIndex(child => child.id === designOpsNode(ctx, ref).id);
      if (at < 0) throw designOpsError('not-a-sibling', `"${ref}" is not another child of the target parent`, ref);
      next = rest[at + (op.after !== undefined ? 1 : 0)];
    }
    for (const node of nodes) {
      const absolute = op.keepPosition ? designOpsPlain(node.absoluteTransform) : null;
      designOpsSavePlace(ctx, node);
      designOpsInsert(ctx, parent, node, next && parent.children.filter(child => child.id !== node.id).findIndex(child => child.id === next.id));
      designOpsForgetGeometry(ctx, node);
      if (absolute) designOpsPlaceAt(node, absolute);
      ctx.touched.set(node.id, node);
    }
  },
  async 'page-move'(ctx, op) {
    const {root} = ctx.figma, node = designOpsNode(ctx, op.target), index = designOpsIndexOf(ctx, op, root, node);
    designOpsSavePlace(ctx, node);
    designOpsInsert(ctx, root, node, index);
    ctx.touched.set(node.id, node);
  },
  async clone(ctx, op) {
    const old = op.key ? ctx.keyed.get(op.key) : null;
    if (old && !old.removed) { await designOpsReuse(ctx, op, old, op.parent === undefined ? old.parent : designOpsNode(ctx, op.parent)); return designOpsApplyProps(ctx, old, op.props); }
    const source = designOpsNode(ctx, op.target), node = designOpsMade(ctx, op, source.clone());
    if (node.type === 'PAGE') await designOpsLoadPage(node);
    else {
      const parent = op.parent === undefined && designOpsSealed(source) ? ctx.page : designOpsHome(ctx, op, source);
      const beside = op.parent === undefined && op.index === undefined ? parent.children.findIndex(child => child.id === source.id) + 1 : op.index;
      designOpsInsert(ctx, parent, node, beside);
      if (designOpsLoose(ctx, [source])) ctx.loose.add(node.id);
      if (parent.id === source.parent.id && !designOpsHasFlow(parent)) node.relativeTransform = designOpsPlain(source.relativeTransform);
    }
    // Keys name one node; the copies must not answer for the originals.
    const keyed = typeof node.findAllWithCriteria === 'function' ? node.findAllWithCriteria({pluginData: {keys: [DESIGN_OPS_KEY, DESIGN_OPS_SOURCE_KEY]}}) : [];
    for (const copy of [node, ...keyed]) for (const name of [DESIGN_OPS_KEY, DESIGN_OPS_SOURCE_KEY, DESIGN_OPS_KEY_OWNER]) if (copy.getPluginData(name) && !designOpsSealed(copy)) copy.setPluginData(name, '');
    if (op.key) designOpsSetKey(ctx, node, op.key);
    await designOpsApplyProps(ctx, node, op.props);
  },
  async delete(ctx, op) {
    for (const ref of op.targets || [op.target]) {
      const node = designOpsNode(ctx, ref, true);
      if (!node) continue; // it went with an earlier delete
      if (node.id === ctx.figma.currentPage.id) throw designOpsError('current-page', 'The open page cannot be deleted', node.id);
      const ids = [node.id, ...designOpsInside(node)], groups = designOpsGroupsAbove([node]);
      node.remove();
      ids.forEach(id => designOpsGone(ctx, id));
      designOpsNoteLost(ctx, groups);
    }
  },
  async group(ctx, op) { return designOpsCombine(ctx, op, (nodes, parent, index) => ctx.figma.group(nodes, parent, index)); },
  async flatten(ctx, op) {
    await designOpsFontsArrive(ctx, designOpsTargets(ctx, op)); // Letters that are still blank would be lost.
    return designOpsCombine(ctx, op, (nodes, parent, index) => ctx.figma.flatten(nodes, parent, index));
  },
  async boolean(ctx, op) { return designOpsCombine(ctx, op, (nodes, parent, index) => ctx.figma[op.operation.toLowerCase()](nodes, parent, index)); },
  async 'transform-group'(ctx, op) {
    designOpsRequire(ctx.figma, 'transformGroup');
    return designOpsCombine(ctx, op, (nodes, parent, index) => ctx.figma.transformGroup(nodes, parent, index === undefined ? parent.children.filter(child => !nodes.some(node => node.id === child.id)).length : index, op.modifiers));
  },
  async ungroup(ctx, op) {
    const node = designOpsNode(ctx, op.target), id = node.id;
    for (const child of ctx.figma.ungroup(node)) { ctx.nodes.set(child.id, child); ctx.touched.set(child.id, child); designOpsForgetGeometry(ctx, child); }
    designOpsGone(ctx, id);
  },
  async 'outline-stroke'(ctx, op) {
    const source = designOpsNode(ctx, op.target);
    await designOpsFontsArrive(ctx, [source]);
    const node = source.outlineStroke();
    if (!node) throw designOpsError('no-stroke', 'The node has no stroke to outline', source.id);
    designOpsMade(ctx, op, node);
    designOpsAdopt(ctx, node, source.parent, source.parent.children.filter(child => child.id !== node.id).findIndex(child => child.id === source.id) + 1);
    await designOpsApplyProps(ctx, node, op.props);
  },
  async rescale(ctx, op) {
    for (const node of designOpsTargets(ctx, op)) {
      const children = [node, ...(typeof node.findAll === 'function' ? node.findAll(designOpsIsText) : [])];
      const fonts = children.filter(designOpsIsText);
      // A layer made in this batch can hold layers that were there before, so its scale is taken back too.
      designOpsWatchOverrides(ctx, node);
      const state = designOpsSaveFields(node, DESIGN_OPS_SIZE_STATE);
      const sizes = fonts.filter(text => typeof text.fontSize === 'number').map(text => [text, text.fontSize]);
      // Strokes, radii and effects deep inside scale too; an unchanged size does not prove that nothing changed.
      let back = false;
      node.rescale(op.scale);
      designOpsMarkScaled(ctx, node);
      designOpsJournal(ctx, {
        target: node.id, what: 'scale',
        undo: async () => { if (!back) node.rescale(1 / op.scale); back = true; await designOpsRestoreFields(ctx, node, state); },
        check: () => (back || ctx.undone) && !node.removed && designOpsFieldsHold(node, state) && sizes.every(([text, size]) => designOpsSame(text.fontSize, size)),
      });
      designOpsForget(ctx, node, ['bind', ...Object.keys(DESIGN_OPS_CONTRACT.props).filter(name => !DESIGN_OPS_UNSCALED.includes(name))]);
      ctx.touched.set(node.id, node);
    }
  },
  async 'aspect-lock'(ctx, op) {
    for (const node of designOpsTargets(ctx, op)) {
      designOpsRequire(node, 'lockAspectRatio', node.id);
      if (!ctx.created.has(node.id)) designOpsSaveNode(ctx, node, ['locksAspect']);
      if (op.locked) node.lockAspectRatio();
      else node.unlockAspectRatio();
      ctx.touched.set(node.id, node);
    }
  },
  async 'reorder-tracks'(ctx, op) {
    const node = designOpsNode(ctx, op.target), method = op.axis === 'ROWS' ? 'reorderRows' : 'reorderColumns';
    designOpsRequire(node, method, node.id);
    const sizes = op.axis === 'ROWS' ? 'gridRowSizes' : 'gridColumnSizes', read = () => [designOpsPlain(node[sizes]), node.children.map(child => [child.id, child.gridRowAnchorIndex, child.gridColumnAnchorIndex])];
    const prior = read();
    let moves = [];
    if (!ctx.created.has(node.id)) {
      // Links the sizes to those that an earlier operation of the batch wrote; the step below puts them back.
      designOpsSaveNode(ctx, node, [sizes]);
      designOpsJournal(ctx, {
        target: node.id, what: 'track order', prior, read: () => ({value: read()}), check: () => !node.removed && designOpsSame(prior, read()),
        undo: async () => {
          const order = prior[0].map((_, index) => index);
          for (const {from, to} of moves) order[to] = from;
          order.forEach((_, index) => { const at = order.indexOf(index); if (at !== index) { node[method]({fromIndices: [at], insertionIndex: index}); order.splice(index, 0, ...order.splice(at, 1)); } });
        },
      });
    }
    // "to" counts the tracks as they are before the move, like the API.
    moves = node[method]({fromIndices: Array.isArray(op.from) ? op.from : [op.from], insertionIndex: op.to});
    // The sizes and cells that this batch asked for have moved with their tracks.
    for (const [id, name] of [[node.id, sizes], ...node.children.map(child => [child.id, 'gridCell'])]) if (ctx.wanted.has(id)) ctx.wanted.get(id).props.delete(name);
    ctx.touched.set(node.id, node);
  },
  async 'text-range'(ctx, op) {
    const node = designOpsNode(ctx, op.target);
    designOpsCaptureText(ctx, node);
    ctx.touched.set(node.id, node);
    for (const range of op.ranges) {
      const spans = range.match === undefined ? [[range.start, range.end]]
        : designOpsOccurrences(node, range.match, range.occurrence).map(at => [at, at + range.match.length]);
      for (const [start, end] of spans) await designOpsWriteRange(ctx, node, start, end, range.props);
    }
  },
  async 'text-edit'(ctx, op) {
    const node = designOpsNode(ctx, op.target);
    designOpsCaptureText(ctx, node);
    ctx.touched.set(node.id, node);
    for (const edit of op.edits) {
      if (edit.insert !== undefined) node.insertCharacters(edit.at === undefined ? node.characters.length : edit.at, edit.insert, ...(edit.style ? [edit.style] : []));
      else if (edit.delete !== undefined) node.deleteCharacters(edit.delete[0], edit.delete[1]);
      else {
        // From the end, so that earlier positions stay right. The new text takes the style of the text it replaces.
        for (const at of designOpsOccurrences(node, edit.replace, edit.occurrence).reverse()) {
          if (edit.with) node.insertCharacters(at, edit.with, 'AFTER');
          node.deleteCharacters(at + (edit.with || '').length, at + (edit.with || '').length + edit.replace.length);
        }
      }
    }
    const row = ctx.wanted.get(node.id);
    if (row) row.props.delete('characters');
  },
};

async function designOpsCombine(ctx, op, combine) {
  const nodes = designOpsTargets(ctx, op), parent = designOpsHome(ctx, op, nodes[0]), sources = nodes.map(node => [node, node.id, designOpsInside(node)]);
  const groups = designOpsGroupsAbove(nodes), loose = parent.type === 'PAGE' && designOpsLoose(ctx, nodes);
  // Without an index the result takes the place of the topmost source, as in the editor: just under the layer above it.
  const top = Math.max(...nodes.map(node => parent.children.findIndex(child => child.id === node.id)));
  const above = op.index === undefined && top >= 0 ? parent.children[top + 1] : undefined;
  // Flattening ends the layers; the other operations only move them.
  const flat = op.op === 'flatten';
  if (!flat) designOpsSavePlaces(ctx, nodes);
  const node = designOpsMade(ctx, op, combine(nodes, parent, op.index), !flat);
  if (!flat) designOpsStepAside(ctx, node);
  designOpsNoteLost(ctx, groups);
  for (const [source, id, inside] of sources) {
    if (source.removed) [id, ...inside].forEach(gone => designOpsGone(ctx, gone));
    else { designOpsForgetGeometry(ctx, source); ctx.touched.set(id, source); }
  }
  if (above) designOpsInsert(ctx, parent, node, parent.children.filter(child => child.id !== node.id).findIndex(child => child.id === above.id));
  if (loose) ctx.loose.add(node.id);
  await designOpsApplyProps(ctx, node, op.props);
}
