/* design-ops values: contract tables, references, comparison, and variable-bound paints, effects, grids and fonts. */
const DESIGN_OPS_RESULT_SCHEMA = 'figma-flow-design-ops-result-v1';
const DESIGN_OPS_KEY = 'figma-flow-key';
// The id of the layer that got the key. A copy made by hand takes the key along, but not this id.
const DESIGN_OPS_KEY_OWNER = 'figma-flow-key-owner';
// On a page: the ids of its keyed components and screens, to find them after a move to another page.
const DESIGN_OPS_KEY_INDEX = 'figma-flow-key-index';
const DESIGN_OPS_SVG_KEY = 'figma-flow-svg';
// The key of a frame that became a component with a key of its own; both names lead to the component.
const DESIGN_OPS_SOURCE_KEY = 'figma-flow-key-source';
const DESIGN_OPS_RECEIPTS = 'figma-flow-design-ops-receipts';
const DESIGN_OPS_FONT_SECONDS = 10;
const DESIGN_OPS_FETCH_SECONDS = 20;
const DESIGN_OPS_DEFAULT_FONT = {family: 'Inter', style: 'Regular'};
const DESIGN_OPS_NAME = /^[A-Za-z][A-Za-z0-9_./-]{0,79}$/;
const DESIGN_OPS_NODE_ID = /^I?-?\d+:-?\d+(;-?\d+:-?\d+)*$/;
let designOpsTablesCache = null;

function designOpsTables() {
  if (designOpsTablesCache && designOpsTablesCache.contract === DESIGN_OPS_CONTRACT) return designOpsTablesCache;
  const contract = DESIGN_OPS_CONTRACT;
  const order = names => new Map(names.map((name, index) => [name, index]));
  const styleNames = Object.keys(contract.styleProps).filter(name => !['name', 'fontName'].includes(name));
  const rangeNames = Object.keys(contract.textRangeProps).filter(name => !['textStyle', 'fillStyle', 'fills', 'fontName', 'bind'].includes(name));
  designOpsTablesCache = {
    contract, ops: contract.ops, props: contract.props, styleProps: contract.styleProps, ranges: contract.textRangeProps,
    propOrder: order(Object.keys(contract.props)),
    // A style is renamed first and gets its font before the metrics that depend on it; the table itself is alphabetical.
    styleOrder: order(['name', 'fontName', ...styleNames, 'bind']),
    // A range style overwrites its fields, so it goes first; a raw range write drops a variable, so bind goes last.
    rangeOrder: order(['textStyle', 'fontName', 'fills', 'fillStyle', ...rangeNames, 'bind']),
    nodeBind: new Set(contract.bindable.node), textBind: new Set(contract.bindable.text),
  };
  return designOpsTablesCache;
}

function designOpsError(code, message, target) {
  const error = Error(message);
  error.designOpsCode = code;
  if (target !== undefined) error.designOpsTarget = target;
  return error;
}

function designOpsOrdered(props, order) {
  return Object.keys(props).sort((a, b) => order.get(a) - order.get(b));
}

const designOpsHas = (object, key) => Object.prototype.hasOwnProperty.call(object, key);
const designOpsIsObject = value => value !== null && typeof value === 'object' && !Array.isArray(value);
const designOpsIsText = node => node.type === 'TEXT' || node.type === 'TEXT_PATH';

/* A call that Figma never answers, for a font, a library or an image, must not hold the plugin. */
function designOpsWithin(work, seconds) {
  if (typeof setTimeout !== 'function') return work;
  let timer = null;
  const stop = () => { if (typeof clearTimeout === 'function') clearTimeout(timer); };
  const limit = new Promise((_, reject) => { timer = setTimeout(() => reject(Error(`no answer in ${Math.round(seconds)} s`)), seconds * 1e3); });
  return Promise.race([work, limit]).then(value => { stop(); return value; }, error => { stop(); throw error; });
}

/* Time that is left for reads; the answer has to leave before the plan ends. */
function designOpsSecondsLeft(ctx) {
  const {expires_at: end} = ctx.plan || {};
  return Math.max(3, typeof end === 'number' ? end - Date.now() * 0.001 - 5 : DESIGN_OPS_LIMITS.defaultTimeoutSeconds);
}

/* A mutable JSON copy. figma.mixed (a symbol) and functions become undefined and never reach JSON. */
function designOpsPlain(value) {
  if (value === null || typeof value !== 'object') {
    return typeof value === 'symbol' || typeof value === 'function' ? undefined : value;
  }
  if (Array.isArray(value)) return value.map(designOpsPlain);
  const result = {};
  for (const key of Object.keys(value)) {
    const item = designOpsPlain(value[key]);
    if (item !== undefined) result[key] = item;
  }
  return result;
}

/* Every field of wanted is present in actual. Figma adds defaults and stores 32-bit floats. */
function designOpsMatches(wanted, actual) {
  if (wanted === null || wanted === undefined || wanted === '') return actual === null || actual === undefined || actual === '';
  if (typeof wanted === 'number') return typeof actual === 'number' && Math.abs(wanted - actual) <= 0.002 + Math.abs(wanted) * 1e-5;
  if (typeof wanted !== 'object') return wanted === actual;
  if (actual === null || typeof actual !== 'object') return false;
  if (Array.isArray(wanted)) {
    return Array.isArray(actual) && wanted.length === actual.length && wanted.every((item, index) => designOpsMatches(item, actual[index]));
  }
  // A bound field shows whatever its variable resolves to, so only the binding itself is compared.
  const bound = wanted.boundVariables || {};
  const covered = key => bound[key] || (key === 'offset' && (bound.offsetX || bound.offsetY));
  return Object.keys(wanted).every(key => covered(key) || designOpsMatches(wanted[key], actual[key]));
}

function designOpsSame(left, right) { return designOpsMatches(left, right) && designOpsMatches(right, left); }

/* What Figma fills in by itself; a stored value that has more than this differs from a request that does not name it. */
const DESIGN_OPS_FILLED_IN = {visible: true, opacity: 1, a: 1, blendMode: 'NORMAL', spread: 0, showShadowBehindNode: false};

/* The value is already there, so writing it would change nothing: closer than a read-back, and with nothing extra. */
function designOpsHolds(wanted, actual) {
  if (typeof wanted === 'number' && typeof actual === 'number') return Math.abs(wanted - actual) <= 1e-6 * Math.max(1, Math.abs(wanted));
  if (Array.isArray(wanted)) return Array.isArray(actual) && wanted.length === actual.length && wanted.every((item, index) => designOpsHolds(item, actual[index]));
  if (!designOpsIsObject(wanted) || !designOpsIsObject(actual)) return designOpsMatches(wanted, actual);
  // A bound field shows whatever its variable resolves to.
  const bound = wanted.boundVariables || {}, covered = key => bound[key] || (key === 'offset' && (bound.offsetX || bound.offsetY));
  return Object.keys(wanted).every(key => covered(key) || designOpsHolds(wanted[key], actual[key]))
    // Figma adds the axes of a named style of a variable font.
    && Object.keys(actual).every(key => designOpsHas(wanted, key) || key === 'variationSettings' || actual[key] === DESIGN_OPS_FILLED_IN[key] || (designOpsIsObject(actual[key]) && !Object.keys(actual[key]).length));
}

/* Figma returns an annotation label as Markdown, as plain text or as both, and can escape characters in it. */
function designOpsSameAnnotations(wanted, actual) {
  const bare = text => String(text || '').replace(/[\\*_`~#>[\]()!+-]/g, '').replace(/\s+/g, ' ').trim();
  return Array.isArray(wanted) && Array.isArray(actual) && wanted.length === actual.length && wanted.every((row, index) => {
    const {label, labelMarkdown, ...rest} = row, found = actual[index], text = bare(labelMarkdown || label);
    return [found.labelMarkdown, found.label].some(item => bare(item) === text) && designOpsMatches(rest, found);
  });
}

const designOpsFits = (name, wanted, actual) => name === 'annotations' ? designOpsSameAnnotations(wanted, actual) : designOpsMatches(wanted, actual);

/* References: a string, or the {$ref} / {$var} / {$style} object form. */
function designOpsRefText(value) {
  if (typeof value === 'string') return value;
  if (designOpsIsObject(value)) for (const key of ['$ref', '$var', '$style']) if (typeof value[key] === 'string') return value[key];
  return null;
}

/* "card/Icon" is a layer inside "card". A name can hold slashes itself, so the longest known start counts. */
function designOpsPathStart(text, known) {
  for (let at = text.lastIndexOf('/'); at > 0; at = text.lastIndexOf('/', at - 1)) if (known(text.slice(0, at))) return text.slice(0, at);
  return null;
}

function designOpsPathNode(ctx, ref) {
  const start = designOpsPathStart(ref, name => ctx.names.has(name) || ctx.nodes.has(name));
  if (start === null) return undefined;
  const top = designOpsNode(ctx, start), wanted = ref.slice(start.length), rows = [];
  const visit = (node, path) => { for (const child of node.children || []) { const at = `${path}/${child.name}`; rows.push([at, child]); visit(child, at); } };
  visit(top, '');
  const found = rows.filter(([path]) => path.endsWith(wanted)), exact = found.filter(([path]) => path === wanted), fits = exact.length === 1 ? exact : found;
  if (fits.length === 1) return fits[0][1];
  throw fits.length ? designOpsError('ambiguous-ref', `${fits.length} layers in "${start}" fit "${wanted.slice(1)}": ${fits.slice(0, 8).map(([path, node]) => `${node.id} ${path.slice(1)}`).join(', ')}`, ref)
    : designOpsError('unknown-ref', `"${start}" has no layer "${wanted.slice(1)}"; it has ${rows.slice(0, 20).map(([path]) => path.slice(1)).join(', ') || 'no layers'}`, ref);
}

function designOpsNode(ctx, ref, optional) {
  if (ref === 'page') return ctx.page;
  const entry = ctx.names.get(ref);
  if (entry && entry.kind !== 'node') throw designOpsError('wrong-ref-kind', `"${ref}" is a ${entry.kind}, not a node`, ref);
  const node = entry ? entry.value : ctx.nodes.get(ref) || (typeof ref === 'string' ? designOpsPathNode(ctx, ref) : undefined);
  if (!node || node.removed) {
    if (optional) return null;
    throw designOpsError(node ? 'removed-node' : 'unknown-ref', node ? `"${ref}" was removed by an earlier operation` : `Node "${ref}" was not found`, ref);
  }
  return node;
}

function designOpsTargets(ctx, op) {
  return (op.targets !== undefined ? op.targets : [op.target]).map(ref => designOpsNode(ctx, ref));
}

function designOpsLookup(ctx, value, spec) {
  const text = designOpsRefText(value);
  const entry = ctx.names.get(text);
  if (entry && entry.kind === spec.kind && (!spec.accept || spec.accept(entry.value))) return entry.value;
  if (entry && spec.kind !== 'variable') throw designOpsError('wrong-ref-kind', `"${text}" is a ${entry.kind}, not a ${spec.kind}`, text);
  const byId = spec.byId.get(text);
  if (byId) return byId;
  const found = (spec.byName.get(text) || []).filter(item => !spec.accept || spec.accept(item));
  if (found.length === 1) return found[0];
  if (found.length) throw designOpsError('ambiguous-ref', `${found.length} ${spec.kind}s are named "${text}": ${found.slice(0, 5).map(item => item.id).join(', ')}`, text);
  const hint = spec.hint ? spec.hint(text) : [];
  throw designOpsError('unknown-ref', `No ${spec.kind} "${text}"${hint.length ? `; did you mean ${hint.slice(0, 5).map(item => `"${item}"`).join(', ')}` : ''}`, text);
}

function designOpsVariable(ctx, value) {
  return designOpsLookup(ctx, value, {
    kind: 'variable', byId: ctx.variablesById, byName: ctx.variablesByName,
    hint: text => [...ctx.variablesByName.keys()].filter(name => name.endsWith('/' + text.split('/').pop())),
  });
}

function designOpsStyle(ctx, value, type) {
  return designOpsLookup(ctx, value, {
    kind: 'style', byId: ctx.stylesById, byName: ctx.stylesByName,
    accept: type ? style => designOpsStyleKind(style) === type : null,
    hint: text => [...ctx.stylesByName.keys()].filter(name => name.split('/').pop() === text.split('/').pop()),
  });
}

function designOpsCollection(ctx, value) {
  return designOpsLookup(ctx, value, {kind: 'collection', byId: ctx.collectionsById, byName: ctx.collectionsByName});
}

const designOpsStyleKind = style => style.type === 'CUSTOM_ANIMATION' ? 'ANIMATION' : style.type;

function designOpsMode(collection, value) {
  const byId = collection.modes.find(mode => mode.modeId === value);
  if (byId) return byId.modeId;
  const found = collection.modes.filter(mode => mode.name === value);
  if (found.length === 1) return found[0].modeId;
  throw designOpsError(found.length ? 'ambiguous-ref' : 'unknown-ref',
    `Collection "${collection.name}" has ${found.length || 'no'} mode "${value}"; its modes are ${collection.modes.map(mode => `"${mode.name}"`).join(', ')}`, value);
}

/* {$ref} becomes the id of whatever the name stands for, or the stored value (property key, motion id). */
function designOpsRefValue(ctx, ref) {
  if (ref === 'page') return ctx.page.id;
  const entry = ctx.names.get(ref);
  if (entry) return designOpsIsObject(entry.value) || typeof entry.value === 'object' ? entry.value.id : entry.value;
  for (const index of [ctx.nodes, ctx.stylesById, ctx.variablesById, ctx.collectionsById]) if (index.has(ref)) return index.get(ref).id;
  throw designOpsError('unknown-ref', `Nothing is named "${ref}"`, ref);
}

function designOpsAlias(ctx, value) { return ctx.figma.variables.createVariableAlias(designOpsVariable(ctx, value)); }

/* Deep copy of a wire value with every reference object replaced by the id, hash or alias that Figma wants. */
function designOpsResolve(ctx, value, key) {
  if (Array.isArray(value)) return value.map(item => designOpsResolve(ctx, item, key));
  if (!designOpsIsObject(value)) return value;
  if (designOpsHas(value, '$ref')) {
    if (key === 'variableCollectionId') return designOpsCollection(ctx, value).id;
    // Preferred values name a component by its key, not by its id.
    return key === 'key' ? designOpsNode(ctx, value.$ref).key : designOpsRefValue(ctx, value.$ref);
  }
  if (designOpsHas(value, '$style')) return designOpsStyle(ctx, value).id;
  if (designOpsHas(value, '$var')) return key === 'variableId' ? designOpsVariable(ctx, value).id : designOpsAlias(ctx, value);
  for (const name of ['$image', '$video']) {
    if (designOpsHas(value, name)) {
      const hash = ctx.media.get(value[name]);
      if (!hash) throw designOpsError('unknown-ref', `No asset "${value[name]}"`, value[name]);
      return hash;
    }
  }
  const result = {};
  for (const name of Object.keys(value)) result[name] = designOpsResolve(ctx, value[name], name);
  return result;
}

const designOpsVarRef = value => designOpsIsObject(value) && designOpsHas(value, '$var');

function designOpsVariableOf(ctx, value, type) {
  const variable = designOpsVariable(ctx, value);
  if (variable.resolvedType !== type) {
    throw designOpsError('variable-type', `Variable "${variable.name}" is ${variable.resolvedType}; this field needs ${type}`, designOpsRefText(value));
  }
  return variable;
}

/* The colour the variable has here. Figma can draw the literal of a bound paint when the document is drawn again, so it must be the right one. */
function designOpsVariableColor(ctx, variable, node) {
  let value = null;
  try { value = variable.resolveForConsumer(node || ctx.page).value; } catch (_) { [value] = Object.values(variable.valuesByMode || {}); }
  return value && value.r !== undefined ? {r: value.r, g: value.g, b: value.b, a: value.a === undefined ? 1 : value.a} : {r: 0, g: 0, b: 0, a: 1};
}

function designOpsPaint(ctx, paint, node) {
  if (!designOpsIsObject(paint) || typeof paint.type !== 'string') throw designOpsError('invalid-value', 'A paint must be an object with a type');
  if (paint.type === 'SOLID') {
    const {color, ...rest} = paint;
    const result = designOpsResolve(ctx, rest);
    if (designOpsVarRef(color)) {
      const variable = designOpsVariableOf(ctx, color, 'COLOR');
      const {r, g, b} = designOpsVariableColor(ctx, variable, node);
      return ctx.figma.variables.setBoundVariableForPaint({...result, color: {r, g, b}}, 'color', variable);
    }
    const {a, ...rgb} = color || {};
    if (a !== undefined && a !== 1) result.opacity = a * (result.opacity === undefined ? 1 : result.opacity);
    return {...result, color: rgb};
  }
  if (paint.type.startsWith('GRADIENT_')) {
    const {gradientStops, ...rest} = paint;
    return {
      gradientTransform: [[1, 0, 0], [0, 1, 0]], ...designOpsResolve(ctx, rest),
      gradientStops: (gradientStops || []).map(stop => {
        if (!designOpsVarRef(stop.color)) return {...stop, color: {a: 1, ...stop.color}};
        const variable = designOpsVariableOf(ctx, stop.color, 'COLOR');
        return {position: stop.position, color: designOpsVariableColor(ctx, variable, node), boundVariables: {color: ctx.figma.variables.createVariableAlias(variable)}};
      }),
    };
  }
  const result = designOpsResolve(ctx, paint);
  if (paint.type === 'IMAGE' || paint.type === 'VIDEO') return {scaleMode: 'FILL', ...result};
  return result;
}

const designOpsPaints = (ctx, paints, node) => paints.map(paint => designOpsPaint(ctx, paint, node));

/* Figma drops the opacity of a paint that gets its variable with this write, and keeps it when the same paints are written again. */
const designOpsWriteTwice = paints => paints.some(paint => paint.type === 'SOLID' && (paint.boundVariables || {}).color && paint.opacity !== undefined && paint.opacity !== 1);

function designOpsEffect(ctx, effect, node) {
  const bound = [];
  const take = (holder, name, field, fallback) => {
    if (!holder || !designOpsVarRef(holder[name])) return;
    bound.push([field, designOpsVariableOf(ctx, holder[name], field === 'color' ? 'COLOR' : 'FLOAT')]);
    holder[name] = fallback;
  };
  const copy = {...effect};
  // The typings list a blend mode for noise, and Figma refuses it.
  if (copy.type === 'NOISE') delete copy.blendMode;
  if (copy.offset) copy.offset = {...copy.offset};
  take(copy, 'color', 'color', designOpsVarRef(copy.color) ? designOpsVariableColor(ctx, designOpsVariable(ctx, copy.color), node) : null);
  take(copy, 'radius', 'radius', 0);
  take(copy, 'spread', 'spread', 0);
  take(copy.offset, 'x', 'offsetX', 0);
  take(copy.offset, 'y', 'offsetY', 0);
  const shadow = copy.type === 'DROP_SHADOW' || copy.type === 'INNER_SHADOW';
  const defaults = {visible: true, ...(shadow ? {blendMode: 'NORMAL', offset: {x: 0, y: 0}, spread: 0} : {}), ...(copy.type === 'DROP_SHADOW' ? {showShadowBehindNode: false} : {}),
    ...(copy.type.endsWith('_BLUR') ? {blurType: 'NORMAL'} : {})};
  let result = {...defaults, ...designOpsResolve(ctx, copy)};
  if (result.color && result.color.a === undefined) result.color = {...result.color, a: 1};
  // The answer of Figma loses the spread and other fields that it was given, so only the bindings are taken from it.
  for (const [field, variable] of bound) result = {...result, boundVariables: {...result.boundVariables, ...designOpsPlain(ctx.figma.variables.setBoundVariableForEffect(result, field, variable)).boundVariables}};
  return result;
}

function designOpsGrid(ctx, grid) {
  const bound = [], copy = {...grid};
  for (const field of ['sectionSize', 'count', 'offset', 'gutterSize']) {
    if (!designOpsVarRef(copy[field])) continue;
    bound.push([field, designOpsVariableOf(ctx, copy[field], 'FLOAT')]);
    copy[field] = 1;
  }
  let result = designOpsResolve(ctx, copy);
  for (const [field, variable] of bound) result = ctx.figma.variables.setBoundVariableForLayoutGrid(result, field, variable);
  return result;
}

/* Reading a reaction gives both action and actions; writing takes actions only. */
function designOpsReactionInput(reactions) {
  return reactions.map(({action, ...rest}) => ({...rest, actions: rest.actions || (action ? [action] : [])}));
}

function designOpsReactions(ctx, reactions) {
  return designOpsReactionInput(designOpsResolve(ctx, reactions)).map(reaction => ({...reaction, actions: reaction.actions.map(item => {
    const collection = item.type === 'SET_VARIABLE_MODE' && item.variableModeId ? ctx.collectionsById.get(item.variableCollectionId) : null;
    return collection ? {...item, variableModeId: designOpsMode(collection, item.variableModeId)} : item;
  })}));
}

/* Reading an annotation gives label and labelMarkdown; writing accepts only one of them. */
function designOpsAnnotations(annotations) {
  return annotations.map(({label, ...rest}) => rest.labelMarkdown ? rest : label === undefined ? rest : {...rest, label});
}

const designOpsFontKey = font => `${font.family}\u0000${font.style || ''}\u0000${font.variationSettings ? JSON.stringify(font.variationSettings) : ''}`;
const designOpsFontReady = (ctx, font) => ctx.fonts.get(designOpsFontKey(font)) === true;

function designOpsLoadFont(ctx, font) {
  const key = designOpsFontKey(font);
  if (ctx.fonts.has(key)) return ctx.fonts.get(key);
  const work = designOpsWithin(ctx.figma.loadFontAsync(designOpsPlain(font)), Math.min(DESIGN_OPS_FONT_SECONDS, designOpsSecondsLeft(ctx))).then(() => true, error => String(error && error.message || error)).then(result => {
    ctx.fonts.set(key, result);
    return result;
  });
  ctx.fonts.set(key, work);
  return work;
}

/* Loads in parallel and returns the fonts that failed. */
async function designOpsLoadFonts(ctx, fonts) {
  const unique = [...new Map(fonts.filter(Boolean).map(font => [designOpsFontKey(font), font])).values()];
  if (unique.every(font => designOpsFontReady(ctx, font))) return [];
  const results = await Promise.all(unique.map(font => designOpsLoadFont(ctx, font)));
  return unique.filter((_, index) => results[index] !== true);
}

async function designOpsFontError(ctx, font, target) {
  let styles = [];
  try {
    if (!ctx.availableFonts) ctx.availableFonts = await ctx.figma.listAvailableFontsAsync();
    styles = ctx.availableFonts.map(item => item.fontName).filter(name => name.family === font.family).map(name => name.style);
  } catch (_) { /* the load failure below is the answer; the hint is optional */ }
  return designOpsError('font-unavailable', `Font "${font.family}${font.style ? '/' + font.style : ''}" could not be loaded (${await ctx.fonts.get(designOpsFontKey(font))})`
    + (styles.length ? `; available styles: ${styles.slice(0, 24).join(', ')}` : '; the family is not available here'), target);
}

function designOpsTextFonts(node) {
  if (node.characters.length) return node.getRangeAllFontNames(0, node.characters.length).map(designOpsPlain);
  return typeof node.fontName === 'symbol' ? [] : [designOpsPlain(node.fontName)];
}

/* Every font under a node, for instance text properties, scaling and flattening. findAllWithCriteria refuses the type TEXT_PATH. */
function designOpsSubtreeFonts(node) {
  const texts = designOpsIsText(node) ? [node] : typeof node.findAll === 'function' ? node.findAll(designOpsIsText) : [];
  return texts.flatMap(designOpsTextFonts);
}

/* A font family can differ by mode. Only the family in use here must load; the others are reported. */
async function designOpsNeedFamilies(ctx, variable, node, target) {
  let used = null;
  if (node && typeof variable.resolveForConsumer === 'function') { try { used = variable.resolveForConsumer(node).value; } catch (_) { used = null; } }
  const families = [used, ...Object.values(variable.valuesByMode || {})].filter(name => name && typeof name === 'string').map(family => ({family}));
  const failed = await designOpsLoadFonts(ctx, families), fatal = used ? failed.find(font => font.family === used) : failed.length && failed.length === new Set(families.map(font => font.family)).size ? failed[0] : null;
  if (fatal) throw await designOpsFontError(ctx, fatal, target);
  for (const font of failed) designOpsWarn(ctx, 'font-unavailable', target, `The font family "${font.family}" of another mode of ${variable.name} is not available here`);
}

/* A value of a variable or a mode can redraw text anywhere in the file. Figma names the font that it misses and changes nothing. */
async function designOpsRetryFonts(ctx, work) {
  for (let last = null; ;) {
    try { return work(); }
    catch (error) {
      const found = /family: "([^"]+)", style: "([^"]+)"/.exec(String(error && error.message || error));
      if (!found || found[0] === last || (await designOpsLoadFonts(ctx, [{family: found[1], style: found[2]}])).length) throw error;
      [last] = found;
    }
  }
}

async function designOpsNeedFonts(ctx, fonts, target) {
  const failed = await designOpsLoadFonts(ctx, fonts);
  if (failed.length) throw await designOpsFontError(ctx, failed[0], target);
}
