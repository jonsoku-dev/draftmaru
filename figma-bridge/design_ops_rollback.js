/* design-ops rollback: takes a failed batch back field by field, and uses Figma undo only when that cannot take back anyone else's work. */

/* State that only Figma undo can bring back is still read, so that a failed undo is noticed. */
async function designOpsWitness(ctx, target, what, read) {
  const prior = designOpsPlain(await read());
  designOpsJournal(ctx, {target, what, undo: async () => { throw Error('only the undo of Figma can restore this'); }, check: async () => designOpsSame(prior, designOpsPlain(await read()))});
}

async function designOpsWitnessOp(ctx, op) {
  const {figma} = ctx, name = op.op;
  if (name === 'mode-remove') {
    const collection = designOpsCollection(ctx, op.collection);
    return designOpsWitness(ctx, collection.id, 'modes', async () => ((await figma.variables.getVariableCollectionByIdAsync(collection.id)) || {modes: []}).modes);
  }
  if (name === 'motion-entry-remove') {
    const style = designOpsStyle(ctx, op.style, 'ANIMATION');
    return designOpsWitness(ctx, style.id, 'animation entries', () => style.animationEntries);
  }
  const reads = {
    'prop-delete': node => node.componentPropertyDefinitions, 'motion-unapply': node => node.animationStyles,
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
    if (entry.inside && !waiting.has(row) && !entry.inside.removed && designOpsForeign(ctx, entry.inside)) { waiting.add(row); queue.push(row); continue; }
    if (designOpsKeepUser(ctx, entry, at) || await holds(entry)) continue;
    let message = 'the value differs from the one before the batch';
    try { await entry.undo(); } catch (error) { message = String(error.message || error); }
    // A step can settle an open one: the size of a text returns with its font, which is saved separately.
    const left = [];
    for (const row of open) if (!await holds(row.entry)) left.push(row);
    open = left;
    // A layer or a style of the batch only passes through its old places: what matters is that it is gone in the end.
    const passes = !entry.inside && (ctx.created.has(entry.target) || (ctx.made.has(entry.target) && entry.what !== 'create'));
    if (!passes && !await holds(entry)) open.push({entry, message});
  }
  // Someone deleted a layer that the batch had changed. There is nothing to restore, and undo would take back all of their work.
  if (!ctx.permanent.length) {
    const left = [];
    for (const row of open) {
      const {target, what, holder} = row.entry, gone = target && !ctx.created.has(target) && !await designOpsExists(ctx, target).catch(() => true);
      if (gone) ctx.kept.set(designOpsFieldKey(target, 'removed'), {at: 0, target, what: 'delete', message: 'someone else deleted it while the batch ran, so it stays deleted'});
      else if (holder && holder.removed) ctx.kept.set(designOpsFieldKey(target, 'parent'), {at: 0, target, what, message: 'someone else deleted its old parent while the batch ran, so it stays where it is'});
      else left.push(row);
    }
    open = left;
  }
  return open.map(({entry, message}) => ({target: entry.target, what: entry.what, message}));
}

async function designOpsLeftovers(ctx) {
  const rows = [];
  for (const id of ctx.created.keys()) if (!ctx.prefetched.has(id) && !ctx.kept.has(designOpsFieldKey(id, 'create')) && await designOpsExists(ctx, id)) rows.push({target: id, what: 'create', message: 'a layer made by the batch is still there'});
  for (const id of [...ctx.deleted, ...ctx.deletedItems]) if (!await designOpsExists(ctx, id)) rows.push({target: id, what: 'delete', message: 'a deleted item did not come back'});
  return rows;
}

/* ---- the work of others ---- */
const DESIGN_OPS_DRAWN = ['children', 'absoluteBoundingBox', 'absoluteRenderBounds', 'relativeTransform', 'size', 'fillGeometry', 'strokeGeometry'];

/* The layers of the page, the styles and the variables as they are now. A batch reads them once before it starts, when it may need Figma undo.
   shortcut: exports the whole page, which can take seconds on a page with tens of thousands of layers; ask Figma for a list of changes
   when the Plugin API says which ones the plugin made itself. */
async function designOpsFileState(ctx) {
  const local = designOpsLocal(ctx), items = new Map(), layers = new Map();
  const add = (list, kind, names) => { for (const item of list) items.set(item.id, {name: `${kind} "${item.name}"`, own: Object.fromEntries(names.filter(name => name in item).map(name => [name, designOpsPlain(item[name])]))}); };
  add(await local.styles(), 'style', [...Object.keys(DESIGN_OPS_CONTRACT.styleProps), 'boundVariables', 'animationEntries']);
  add(await local.collections(), 'collection', ['name', 'modes', 'hiddenFromPublishing']);
  add(await local.variables(), 'variable', ['name', 'description', 'valuesByMode', 'scopes', 'codeSyntax', 'hiddenFromPublishing']);
  // The layers come last: after this answer nothing waits before the undo.
  const {document} = await designOpsWithin(ctx.page.exportAsync({format: 'JSON_REST_V1'}), Math.min(DESIGN_OPS_FETCH_SECONDS, designOpsSecondsLeft(ctx)));
  const visit = (row, parent, base, flows) => {
    const own = {...row}, box = row.absoluteBoundingBox, group = DESIGN_OPS_GROUPS.includes(row.type), size = [], children = row.children || [];
    for (const name of DESIGN_OPS_DRAWN) delete own[name];
    // Only what a person sets counts: auto layout, a group and the words of a text give a layer its size and place by themselves.
    const placed = group || (flows && row.layoutPositioning !== 'ABSOLUTE');
    if (box && !group && row.type !== 'TEXT') { if ((row.layoutSizingHorizontal || 'FIXED') === 'FIXED') size.push(box.width); if ((row.layoutSizingVertical || 'FIXED') === 'FIXED') size.push(box.height); }
    layers.set(row.id, {name: row.name, own, parent, children: children.map(child => child.id), size, spot: placed || !box ? null : [box.x - (base ? base.x : 0), box.y - (base ? base.y : 0)]});
    const inner = group ? flows : !!row.layoutMode && row.layoutMode !== 'NONE';
    for (const child of children) visit(child, row.id, group ? base : box, inner);
  };
  visit(document, null, null, false);
  return {items, layers};
}

/* What an operation changes on layers and variables that it does not name. */
const DESIGN_OPS_FOLLOWS = {'prop-delete': ['componentPropertyReferences', 'componentProperties'], 'mode-remove': ['valuesByMode', 'explicitVariableModes'], 'style-delete': ['styles'],
  'variable-delete': ['boundVariables'], 'collection-delete': ['boundVariables', 'explicitVariableModes']};

/* What changed between the two states that is not the work of the batch. `open` lists what the batch left behind. */
function designOpsOthers(ctx, before, after, open) {
  const found = [], stays = new Set(open.map(row => row.target)), mine = id => ctx.created.has(id) || ctx.parts.has(id) || ctx.renewed.has(id) || ctx.ended.has(id) || ctx.deleted.includes(id) || ctx.deletedItems.includes(id);
  const note = (id, name, what) => found.push(`${what} of ${name === undefined ? '' : `"${name}" `}(${id})`);
  // The layers of an instance get other ids or other values when the instance is detached or reset.
  const within = (layers, id, test) => { for (let at = id; at; at = (layers.get(at) || {}).parent) if (test(at)) return true; return false; };
  const follows = new Set(ctx.permanent.flatMap(row => DESIGN_OPS_FOLLOWS[row.op] || []));
  const differs = (left, right) => Object.keys({...left, ...right}).filter(name => !follows.has(name) && !designOpsSame(left[name], right[name]));
  for (const [id, was] of before.layers) {
    if (mine(id) || stays.has(id)) continue;
    const now = after.layers.get(id), held = within(before.layers, id, at => stays.has(at) || (id.startsWith('I') && mine(at)));
    if (held && (!now || id.startsWith('I'))) continue;
    if (!now) { note(id, was.name, 'delete'); continue; }
    const fields = differs(was.own, now.own), order = (list, other) => list.filter(child => other.includes(child)).join();
    if (now.parent !== was.parent && !mine(now.parent) && !mine(was.parent)) fields.push('parent');
    if (order(was.children, now.children) !== order(now.children, was.children)) fields.push('order');
    if (was.size.length === now.size.length && !designOpsSame(was.size, now.size)) fields.push('size');
    if (was.spot && now.spot && !designOpsSame(was.spot, now.spot)) fields.push('position');
    if (fields.length) note(id, was.name, fields.join(', '));
  }
  for (const [id, now] of after.layers) if (!before.layers.has(id) && !mine(id)) note(id, now.name, 'create');
  for (const [id, was] of before.items) {
    if (mine(id) || stays.has(id)) continue;
    const now = after.items.get(id), fields = now ? differs(was.own, now.own) : ['delete'];
    if (fields.length) note(id, was.name, fields.join(', '));
  }
  for (const [id, now] of after.items) if (!before.items.has(id) && !ctx.made.has(id)) note(id, now.name, 'create');
  return found;
}

/* Why the undo of Figma must stay out, or null. It takes back every change since the checkpoint, whoever made it, and nothing tells the
   plugin about changes by others; so the file is compared with its state before the batch, after the journal took back what it can. */
async function designOpsUndoRefusal(ctx, open) {
  if (typeof ctx.figma.triggerUndo !== 'function') return 'this Figma version has no triggerUndo';
  let others = [...ctx.kept.values()].map(({target, what}) => `${what} of (${target})`);
  if (!others.length) {
    if (!ctx.before) return `Figma Flow cannot tell whether someone else worked in the file while the batch ran${ctx.blind ? ` (${ctx.blind})` : ''}`;
    try {
      ctx.local = {};
      const now = await designOpsFileState(ctx);
      if (ctx.paged || ctx.figma.currentPage.id !== ctx.page.id) return 'another page was open while the batch ran, and changes there cannot be seen';
      others = designOpsOthers(ctx, ctx.before, now, open);
    } catch (error) { return `the file could not be compared with its state before the batch (${String(error.message || error)})`; }
  }
  return others.length ? `it would also take back changes by someone else: ${designOpsFew(others, text => text)}` : null;
}

/* ---- the rollback ---- */
async function designOpsUndo(ctx) {
  const changed = [], traces = (await designOpsLeftovers(ctx)).length;
  for (const entry of ctx.journal) if (!await designOpsEntryHolds(entry)) changed.push(entry);
  const refusal = await designOpsUndoRefusal(ctx, ctx.open);
  if (refusal) {
    const stay = ctx.permanent.map(({index, op, name, why}) => `ops[${index}] ${op}${name ? ` of ${name}` : ''}${why === op ? '' : ` (${why})`}`);
    return {refused: true, target: null, what: 'undo', message: `The undo of Figma was not used, because ${refusal}. ${stay.length ? `These operations cannot be taken back one by one, so what they did stays: ${designOpsFew(stay, text => text)}` : 'The rows below stay as they are'}`};
  }
  // An undo with uncommitted changes would also take back the step before the batch, which belongs to the user.
  const step = () => { ctx.figma.commitUndo(); ctx.figma.triggerUndo(); };
  try { step(); } catch (error) { return {target: null, what: 'undo', message: String(error.message || error)}; }
  ctx.undone = true;
  designOpsWarn(ctx, 'undo-used', null, 'The undo of Figma took the batch back. The page, the styles and the variables were compared first, and nobody else had changed them while the batch ran');
  /* Whether Figma went back to the checkpoint. The receipt written before the first operation is gone then, unless undo leaves plugin
     data alone; so the traces of the batch count as well: what was made is gone, what was deleted is back, a changed value is the old one. */
  for (let left = ctx.step; ; left -= 1) {
    if (!designOpsReceipts(ctx.page).some(row => row.plan_id === ctx.plan.plan_id && row.status === 'running')) return null;
    if (!(await designOpsLeftovers(ctx)).length) {
      if (traces) return null;
      for (const entry of changed) if (await designOpsEntryHolds(entry)) return null;
    }
    // Figma commits some changes by itself, such as a new slot, so one batch can be several steps.
    if (!left) break;
    step();
  }
  ctx.undone = false;
  return {target: null, what: 'undo', message: 'Figma did not return to the state before the batch'};
}

async function designOpsRollback(ctx) {
  ctx.open = [...await designOpsRunJournal(ctx), ...await designOpsLeftovers(ctx)];
  const kept = [...ctx.kept.values()].map(({at, ...row}) => row);
  if (!ctx.open.length) return {strategy: 'journal', conflicts: kept.slice(0, 100)};
  const failure = await designOpsUndo(ctx);
  if (!failure) return {strategy: 'undo', conflicts: (await designOpsLeftovers(ctx)).slice(0, 100)};
  const {refused, ...row} = failure;
  return {strategy: refused ? 'journal' : 'undo', conflicts: [row, ...kept, ...ctx.open].slice(0, 100)};
}
