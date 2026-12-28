/* design-ops look: node snapshots, renders, lists and receipts. Nothing here writes to the document. */
const DESIGN_OPS_TEXT_SEGMENT = ['fontSize', 'fontName', 'fontWeight', 'lineHeight', 'letterSpacing', 'textCase', 'textDecoration', 'fills', 'textStyleId',
  'fillStyleId', 'listOptions', 'listSpacing', 'indentation', 'paragraphSpacing', 'paragraphIndent', 'hyperlink', 'boundVariables', 'textDecorationStyle',
  'textDecorationOffset', 'textDecorationThickness', 'textDecorationColor', 'textDecorationSkipInk', 'textWrapStyle', 'openTypeFeatures'];
const DESIGN_OPS_QUIET = {textCase: 'ORIGINAL', textDecoration: 'NONE', textStyleId: '', fillStyleId: '', listSpacing: 0, indentation: 0,
  paragraphSpacing: 0, paragraphIndent: 0, hyperlink: null, textWrapStyle: 'AUTO'};

const DESIGN_OPS_OUTLINE_DEPTH = 3;

const designOpsRound = value => Math.round(value * 1e3) / 1e3;

function designOpsKeep(row, name, value, usual) {
  if (value === undefined || value === null || value === usual) return;
  if (Array.isArray(value) ? !value.length : typeof value === 'object' && !Object.keys(value).length) return;
  row[name] = value;
}

function designOpsSnapshotText(node) {
  const text = {characters: node.characters, align: node.textAlignHorizontal, valign: node.textAlignVertical, autoResize: node.textAutoResize};
  if (node.textTruncation === 'ENDING') text.truncation = 'ENDING';
  designOpsKeep(text, 'maxLines', node.maxLines);
  // Where the letters are in the box: left, top, width, height. A shadow would count too.
  const ink = node.absoluteRenderBounds, at = node.absoluteTransform;
  if (ink && at && !node.effects.length && Math.abs(at[0][0] - 1) < 1e-6 && Math.abs(at[0][1]) < 1e-6) text.ink = [ink.x - at[0][2], ink.y - at[1][2], ink.width, ink.height].map(designOpsRound);
  text.segments = (node.characters.length ? designOpsSegments(node, DESIGN_OPS_TEXT_SEGMENT) : []).map(({characters, ...segment}) => {
    for (const name of Object.keys(DESIGN_OPS_QUIET)) if (segment[name] === DESIGN_OPS_QUIET[name]) delete segment[name];
    if (segment.listOptions && segment.listOptions.type === 'NONE') delete segment.listOptions;
    for (const name of ['boundVariables', 'openTypeFeatures']) if (segment[name] && !Object.keys(segment[name]).length) delete segment[name];
    for (const name of Object.keys(segment)) if (segment[name] === null || (!segment.textDecoration && name.startsWith('textDecoration'))) delete segment[name];
    return segment;
  });
  return text;
}

/* Figma refuses to list the properties of a component set that has an error, for instance two variants with the same values. */
function designOpsReadProperties(ctx, node, field) {
  try { return designOpsPlain(node[field]); }
  catch (error) { ctx.unlisted.set(node.id, {name: node.name, message: String(error && error.message || error)}); return undefined; }
}

/* One row of the flat list. Defaults are left out so that a screen stays small. */
function designOpsSnapshot(ctx, node, late) {
  const row = {id: node.id, parent: node.parent ? node.parent.id : null, type: node.type, name: node.name};
  const keep = (name, value, usual) => designOpsKeep(row, name, value, usual);
  const plain = name => designOpsPlain(node[name]);
  if (node.type !== 'PAGE') {
    for (const [name, field] of [['x', 'x'], ['y', 'y'], ['w', 'width'], ['h', 'height']]) row[name] = designOpsRound(node[field]);
    const at = node.absoluteTransform;
    row.abs = at ? {x: designOpsRound(at[0][2]), y: designOpsRound(at[1][2])} : {x: row.x, y: row.y};
    keep('visible', node.visible, true);
    keep('locked', node.locked, false);
    if (node.opacity !== undefined) keep('opacity', designOpsRound(node.opacity), 1);
    if (node.rotation) row.rotation = designOpsRound(node.rotation);
  }
  if (designOpsHasFlow(node)) {
    const pad = ['paddingTop', 'paddingRight', 'paddingBottom', 'paddingLeft'].map(name => node[name]);
    row.layout = node.layoutMode === 'GRID'
      ? {mode: 'GRID', rows: node.gridRowCount, columns: node.gridColumnCount, rowGap: node.gridRowGap, columnGap: node.gridColumnGap, rowSizes: plain('gridRowSizes'), columnSizes: plain('gridColumnSizes'), pad}
      : {mode: node.layoutMode, gap: node.itemSpacing, pad, primary: node.primaryAxisAlignItems, counter: node.counterAxisAlignItems};
    if (node.layoutWrap === 'WRAP') { row.layout.wrap = true; designOpsKeep(row.layout, 'crossGap', node.counterAxisSpacing); }
  }
  const inFlow = node.parent && designOpsHasFlow(node.parent);
  if ((inFlow || designOpsHasFlow(node)) && (node.layoutSizingHorizontal !== 'FIXED' || node.layoutSizingVertical !== 'FIXED')) row.sizing = {h: node.layoutSizingHorizontal, v: node.layoutSizingVertical};
  if (inFlow && node.layoutPositioning === 'ABSOLUTE') row.absolute = true;
  if (inFlow && node.parent.layoutMode === 'GRID') { row.cell = [node.gridRowAnchorIndex, node.gridColumnAnchorIndex]; if (node.gridRowSpan > 1 || node.gridColumnSpan > 1) row.span = [node.gridRowSpan, node.gridColumnSpan]; }
  if (!inFlow || row.absolute) { const rule = plain('constraints'); if (rule && (rule.horizontal !== 'MIN' || rule.vertical !== 'MIN')) row.constraints = rule; }
  for (const name of ['minWidth', 'maxWidth', 'minHeight', 'maxHeight']) keep(name, node[name]);
  if (node.type !== 'TEXT') keep('fills', plain('fills'));
  else if (typeof node.fills !== 'symbol') keep('fills', plain('fills'));
  if (node.type === 'PAGE') keep('fills', plain('backgrounds'));
  keep('strokes', plain('strokes'));
  if (row.strokes) {
    row.strokeWeight = typeof node.strokeWeight === 'number' ? node.strokeWeight : DESIGN_OPS_SIDES.map(name => node[name]);
    keep('strokeAlign', node.strokeAlign);
    keep('dashPattern', plain('dashPattern'));
  }
  keep('effects', plain('effects'));
  const radius = node.cornerRadius;
  if (typeof radius === 'number') keep('radius', radius, 0);
  else if (radius !== undefined && node.topLeftRadius !== undefined) row.radius = DESIGN_OPS_CORNERS.map(name => node[name]);
  keep('smoothing', node.cornerSmoothing, 0);
  if (node.clipsContent) row.clips = true;
  if (node.blendMode !== 'PASS_THROUGH') keep('blendMode', node.blendMode, 'NORMAL');
  if (node.isMask) row.mask = node.maskType || true;
  keep('overflow', node.overflowDirection, 'NONE');
  keep('exportSettings', plain('exportSettings'));
  if (designOpsIsText(node)) {
    row.text = designOpsSnapshotText(node);
    if (node.hasMissingFont) row.hasMissingFont = true;
  }
  const styles = {};
  for (const [name, field] of [['fill', 'fillStyleId'], ['stroke', 'strokeStyleId'], ['text', 'textStyleId'], ['effect', 'effectStyleId'], ['grid', 'gridStyleId']]) {
    if (typeof node[field] === 'string' && node[field]) styles[name] = node[field];
  }
  keep('styles', styles);
  const bound = {}, aliases = node.boundVariables || {};
  // Paint, effect and grid bindings are already inside their own values.
  for (const name of Object.keys(aliases)) if (!['fills', 'strokes', 'effects', 'layoutGrids', 'textRangeFills', 'componentProperties'].includes(name) && designOpsBoundId(node, name)) bound[name] = designOpsBoundId(node, name);
  keep('bound', bound);
  keep('modes', plain('explicitVariableModes'));
  keep('annotations', plain('annotations'));
  keep('propertyRefs', plain('componentPropertyReferences'));
  if (node.type === 'INSTANCE') {
    const all = designOpsReadProperties(ctx, node, 'componentProperties');
    row.component = all ? {props: Object.fromEntries(Object.keys(all).map(key => [key, all[key].value]))} : {};
    late.push(node.getMainComponentAsync().then(main => {
      if (main) Object.assign(row.component, {main: main.id, mainName: main.name}, main.parent && main.parent.type === 'COMPONENT_SET' ? {setName: main.parent.name} : {});
    }));
  }
  if (node.type === 'COMPONENT_SET' || (node.type === 'COMPONENT' && !(node.parent && node.parent.type === 'COMPONENT_SET'))) keep('props', designOpsReadProperties(ctx, node, 'componentPropertyDefinitions'));
  if (node.reactions && node.reactions.length) row.reactions = designOpsReactionInput(plain('reactions'));
  return row;
}

/* Cut between characters: half an emoji is not valid text and stops the reply. */
function designOpsShorten(text) {
  const letters = text.length > 60 ? Array.from(text) : [];
  return (letters.length > 60 ? letters.slice(0, 57).join('') + '...' : text).replace(/\s+/g, ' ');
}

/* Enough of each layer to find it, at a small part of the size of a snapshot; rows are in tree order. */
function designOpsOutline(roots, depth) {
  const rows = [], deepest = depth === undefined || depth === null ? DESIGN_OPS_OUTLINE_DEPTH : depth, seen = new Set();
  let truncated = false;
  const visit = (node, level) => {
    if (seen.has(node.id) || truncated) return;
    if (rows.length >= DESIGN_OPS_LIMITS.maxInspectNodes) { truncated = true; return; }
    seen.add(node.id);
    const row = {id: node.id, type: node.type, name: node.name, depth: level}, children = node.children || [];
    if (typeof node.width === 'number') Object.assign(row, {w: designOpsRound(node.width), h: designOpsRound(node.height)});
    if (designOpsIsText(node)) row.text = designOpsShorten(node.characters);
    if (node.visible === false) row.visible = false;
    if (children.length && level >= deepest) row.children = children.length;
    rows.push(row);
    if (level < deepest) for (const child of children) visit(child, level + 1);
  };
  for (const root of roots) visit(root, 0);
  return {nodes: [], outline: rows, ...(truncated ? {truncated} : {})};
}

/* The colour that a bound paint shows on this layer, in its mode; Figma does not promise it in the paint itself. */
async function designOpsShownColors(ctx, node, row) {
  const segments = row.text ? row.text.segments : [], paints = [row.fills, row.strokes, ...segments.map(segment => segment.fills)].flatMap(list => list || []);
  for (const paint of paints) {
    const alias = paint.type === 'SOLID' && paint.boundVariables && paint.boundVariables.color;
    if (!alias) continue;
    try {
      const {r, g, b} = (await designOpsVariableById(ctx, alias.id)).resolveForConsumer(node).value;
      if (typeof r === 'number') paint.color = {r, g, b};
    } catch (_) { /* the colour that Figma gave stays */ }
  }
}

async function designOpsInspect(ctx, roots, depth, outline) {
  if (outline) return designOpsOutline(roots, depth);
  const nodes = [], late = [], seen = new Set();
  let truncated = false;
  const visit = (node, left) => {
    if (seen.has(node.id)) return;
    if (nodes.length >= DESIGN_OPS_LIMITS.maxInspectNodes) { truncated = true; return; }
    seen.add(node.id);
    const row = designOpsSnapshot(ctx, node, late);
    nodes.push(row);
    late.push(designOpsShownColors(ctx, node, row));
    if (left > 0 && node.children) for (const child of node.children) { if (truncated) return; visit(child, left - 1); }
  };
  for (const root of roots) visit(root, depth === undefined || depth === null ? Infinity : depth);
  await Promise.all(late);
  return truncated ? {nodes, truncated} : {nodes};
}

/* The highest changed nodes; everything under them is read with them. */
function designOpsRoots(ctx) {
  const live = [...ctx.touched.values()].filter(node => !node.removed && node.type !== 'PAGE'), ids = new Set(live.map(node => node.id));
  return live.filter(node => {
    for (let at = node.parent; at; at = at.parent) if (ids.has(at.id)) return false;
    return true;
  });
}

function designOpsRenderScale(ctx, node, render) {
  const box = node.absoluteRenderBounds || node.absoluteBoundingBox || {width: node.width || 1, height: node.height || 1};
  const wide = Math.max(1, box.width), high = Math.max(1, box.height);
  const scale = render.width ? render.width / wide : render.height ? render.height / high : render.scale || 1;
  const most = Math.sqrt(DESIGN_OPS_LIMITS.maxRenderPixels / (wide * high));
  if (scale <= most) return {scale, wide, high};
  designOpsWarn(ctx, 'render-scaled', node.id, `Rendered at scale ${designOpsRound(most)} instead of ${designOpsRound(scale)} to stay inside the pixel limit`);
  return {scale: most, wide, high};
}

/* The size in a PNG header is exact; other formats report the requested size. */
function designOpsPngSize(bytes) {
  const read = at => ((bytes[at] << 24) | (bytes[at + 1] << 16) | (bytes[at + 2] << 8) | bytes[at + 3]) >>> 0;
  return bytes.length > 24 && bytes[0] === 0x89 && bytes[1] === 0x50 ? {width: read(16), height: read(20)} : null;
}

/* The screen or component that a changed layer is part of. */
function designOpsScreen(node) {
  let at = node;
  while (at.parent && !['PAGE', 'SECTION', 'DOCUMENT'].includes(at.parent.type)) at = at.parent;
  return at;
}

/* Without a request of its own a batch shows each screen that it touched, once. */
function designOpsScreens(ctx, renders) {
  return renders.flatMap(({screens, ...render}) => {
    if (!screens) return [render];
    const found = new Map();
    for (const ref of screens) try { const node = designOpsScreen(designOpsNode(ctx, ref)); found.set(node.id, {...render, target: node.id, node}); } catch (_) { /* deleted or merged by this batch */ }
    return [...found.values()];
  });
}

/* SVG and PDF take no size. A film has its own scales, and Figma makes it only of an animated frame that lies directly on a page. */
function designOpsMovingSettings(render, format) {
  const side = ['width', 'height', 'scale'].find(name => render[name] !== undefined), settings = {format};
  if (!['MP4', 'WEBM', 'GIF'].includes(format)) return settings;
  if (side) settings.constraint = {type: side.toUpperCase(), value: render[side]};
  for (const name of ['fps', 'quality', 'loopCount']) if (render[name] !== undefined) settings[name] = render[name];
  return settings;
}

/* Figma draws letters that a font lacks with another font, and fetches that font only after the text is written. Until it
 * arrives those letters stay blank and one em wide, so sizes and pictures would be wrong, and an export does not wait for it.
 * When measured, fonts for Chinese, Japanese and Korean arrived within 40 to 140 ms, one text can need several, and a look at
 * 900 letters took 50 ms. */
const DESIGN_OPS_FONT_WAIT = {step: 50, calm: 250, arrive: 400, blank: 5000, letters: 2000};
// Latin letters and punctuation are in nearly every font, so most batches do not wait at all. Many fonts lack arrows, stars and the won sign.
const DESIGN_OPS_LATE_LETTERS = /[^\s\u0000-\u024f\u2000-\u206f\u20ac\u2122]/;
// These change what a text shows without touching the text.
const DESIGN_OPS_TEXT_FROM_AFAR = ['prop-add', 'prop-edit', 'style-set', 'variable-set', 'instance-detach'];
async function designOpsFontsArrive(ctx, sources = null) {
  if (typeof setTimeout !== 'function') return;
  const redraws = ({op}) => op.op !== 'move' && !(op.op === 'set' && Object.keys(op.props || {}).every(name => DESIGN_OPS_PAINT_ONLY.includes(name)));
  if (!sources && !ctx.rows.some(redraws)) return;
  let texts = [];
  const blankNow = node => Array.isArray(node.fillGeometry) && !node.fillGeometry.some(shape => shape.data);
  for (const node of new Set([...sources || [], ...ctx.touched.values()])) {
    if (node.removed) continue;
    if (designOpsIsText(node)) texts.push(node);
    else if ((node.type === 'INSTANCE' || (sources && sources.includes(node))) && typeof node.findAllWithCriteria === 'function') texts.push(...node.findAllWithCriteria({types: ['TEXT']}));
  }
  if (sources) {
    // Inside an operation only a text that this batch wrote, or that is blank, can lack letters. One wait covers all of them.
    const waited = ctx.waitedTexts ||= new Map(), due = node => DESIGN_OPS_LATE_LETTERS.test(node.characters) &&
      waited.get(node.id) !== node.characters && (ctx.touched.has(node.id) || blankNow(node));
    const inside = new Set(sources.flatMap(node => [node.id, ...designOpsInside(node)]));
    texts = texts.filter(due);
    if (!texts.some(node => inside.has(node.id))) return;
    for (const node of texts) waited.set(node.id, node.characters);
  }
  // A text that is not looked at, because it is too long or changed from afar, still gets the time in which fonts usually arrive.
  let letters = 0, unseen = !sources && ctx.rows.some(({op}) => DESIGN_OPS_TEXT_FROM_AFAR.includes(op.op) ||
    (['style-create', 'variable-create'].includes(op.op) && op.ifExists === 'update') || (op.props && op.props.modes));
  const fits = node => {
    const fit = letters + node.characters.length <= DESIGN_OPS_FONT_WAIT.letters;
    if (fit) letters += node.characters.length; else unseen = true;
    return fit;
  };
  let waiting = texts.filter(node => DESIGN_OPS_LATE_LETTERS.test(node.characters) && fits(node) && Array.isArray(node.fillGeometry))
    .map(node => ({node, first: null, drawn: null}));
  if (!waiting.length && !unseen) return;
  // The answer still has to leave before the plan ends, so the seconds that every read may take are not used here.
  const start = Date.now(), end = Math.min(DESIGN_OPS_FONT_WAIT.blank, (designOpsSecondsLeft(ctx) - 3) * 1e3);
  let changed = start;
  for (;;) {
    const now = Date.now();
    waiting = waiting.filter(row => !row.node.removed);
    for (const row of waiting) {
      const drawn = row.node.fillGeometry.map(shape => shape.data.length).join();
      if (row.first === null) row.first = drawn;
      else if (drawn !== row.drawn) changed = now;
      row.drawn = drawn;
    }
    const blank = waiting.filter(row => !/[1-9]/.test(row.drawn)), arrived = waiting.every(row => row.drawn !== row.first);
    if (!blank.length && now - changed >= DESIGN_OPS_FONT_WAIT.calm && (arrived || now - start >= DESIGN_OPS_FONT_WAIT.arrive)) return;
    if (now - start >= end) {
      for (const {node} of blank) designOpsWarn(ctx, 'font-late', node.id, 'Figma has not drawn this text yet, so its size and its picture may be wrong; look at it again, or choose a font that has these letters');
      return;
    }
    await new Promise(resolve => setTimeout(resolve, DESIGN_OPS_FONT_WAIT.step));
  }
}

async function designOpsRender(ctx, wanted) {
  let total = 0;
  const renders = designOpsScreens(ctx, wanted), seconds = designOpsSecondsLeft(ctx);
  const rows = await Promise.all(renders.slice(0, DESIGN_OPS_LIMITS.maxRenders).map(async render => {
    let node = null;
    try {
      node = render.node || designOpsNode(ctx, render.target);
      const format = render.format || 'PNG', raster = format === 'PNG' || format === 'JPG';
      if (typeof node.exportAsync !== 'function') throw Error('this node cannot be exported');
      const {scale, wide, high} = raster ? designOpsRenderScale(ctx, node, render) : {scale: render.width ? render.width / node.width : render.height ? render.height / node.height : render.scale || 1, wide: node.width, high: node.height};
      const settings = raster ? {format, constraint: {type: 'SCALE', value: scale}} : designOpsMovingSettings(render, format);
      const bytes = await designOpsWithin(node.exportAsync(settings), seconds);
      const size = (format === 'PNG' && designOpsPngSize(bytes)) || {width: Math.round(wide * scale), height: Math.round(high * scale)};
      return {name: render.name || node.name, id: node.id, format, ...size, bytes: bytes.length, data: bytes};
    } catch (error) {
      designOpsWarn(ctx, 'render-failed', node ? node.id : render.target, String(error.message || error));
      return null;
    }
  }));
  const result = [];
  for (const row of rows) {
    if (!row) continue;
    const {data, ...rest} = row;
    if (total + rest.bytes > DESIGN_OPS_LIMITS.maxRenderBytes) {
      designOpsWarn(ctx, 'render-too-large', rest.id, `The image has ${rest.bytes} bytes and does not fit in the reply; ask for a smaller scale${['MP4', 'WEBM', 'GIF'].includes(rest.format) ? ', fewer frames per second or a lower quality, or export it in Figma' : ''}`);
      continue;
    }
    total += rest.bytes;
    result.push({...rest, base64: ctx.figma.base64Encode(data)});
  }
  if (renders.length > DESIGN_OPS_LIMITS.maxRenders) designOpsWarn(ctx, 'render-limit', null, `Only the first ${DESIGN_OPS_LIMITS.maxRenders} of ${renders.length} renders were made`);
  return result;
}

/* ---- receipts ---- */
function designOpsReceipts(page) {
  try { const rows = JSON.parse(page.getPluginData(DESIGN_OPS_RECEIPTS) || '[]'); return Array.isArray(rows) ? rows : []; }
  catch (_) { return []; }
}

function designOpsWriteReceipt(page, planId, status) {
  const rows = designOpsReceipts(page).filter(row => row.plan_id !== planId);
  rows.push({plan_id: planId, status, time: new Date().toISOString()});
  page.setPluginData(DESIGN_OPS_RECEIPTS, JSON.stringify(rows.slice(-DESIGN_OPS_LIMITS.maxReceipts)));
}

/* ---- lists ---- */
function designOpsListed(ctx, name, found) {
  const most = DESIGN_OPS_LIMITS.maxInspectNodes;
  if (found.length > most) designOpsWarn(ctx, 'list-truncated', null, `The list "${name}" holds only the first ${most} of ${found.length}; one that is missing in the list may be in the file`);
  return found.slice(0, most);
}

const designOpsComponents = page => page.findAllWithCriteria({types: ['COMPONENT', 'COMPONENT_SET']}).filter(node => !(node.parent && node.parent.type === 'COMPONENT_SET'));

function designOpsComponentRows(ctx, name, found) {
  return designOpsListed(ctx, name, found).map(node => {
    const row = {id: node.id, name: node.name, type: node.type, key: node.key, w: designOpsRound(node.width), h: designOpsRound(node.height)};
    designOpsKeep(row, 'description', node.description, '');
    designOpsKeep(row, 'props', designOpsReadProperties(ctx, node, 'componentPropertyDefinitions'));
    if (node.type === 'COMPONENT_SET') row.variants = node.children.map(child => ({id: child.id, name: child.name}));
    return row;
  });
}

const DESIGN_OPS_LISTS = {
  async pages(ctx) { return ctx.figma.root.children.map(page => ({id: page.id, name: page.name})); },
  async styles(ctx) {
    await designOpsLoadStyles(ctx);
    return [...ctx.stylesById.values()].map(style => {
      const kind = designOpsStyleKind(style), row = {id: style.id, name: style.name, kind};
      designOpsKeep(row, 'description', style.description, '');
      if (kind === 'PAINT') row.paints = designOpsPlain(style.paints);
      if (kind === 'EFFECT') row.effects = designOpsPlain(style.effects);
      if (kind === 'GRID') row.layoutGrids = designOpsPlain(style.layoutGrids);
      if (kind === 'TEXT') for (const name of ['fontName', 'fontSize', 'lineHeight', 'letterSpacing', 'textCase', 'textDecoration']) row[name] = designOpsPlain(style[name]);
      return row;
    });
  },
  async variables(ctx) {
    await designOpsLoadVariables(ctx);
    const rows = [...ctx.collectionsById.values()].map(collection => ({
      id: collection.id, name: collection.name, modes: collection.modes.map(mode => ({id: mode.modeId, name: mode.name})), ...(collection.isExtension ? {extends: collection.parentVariableCollectionId} : {}), variables: [],
    }));
    const byId = new Map(rows.map(row => [row.id, row]));
    for (const variable of ctx.variablesById.values()) {
      const row = byId.get(variable.variableCollectionId);
      if (!row) continue;
      const values = {};
      for (const mode of row.modes) if (designOpsHas(variable.valuesByMode, mode.id)) values[mode.name] = designOpsPlain(variable.valuesByMode[mode.id]);
      const item = {id: variable.id, name: variable.name, type: variable.resolvedType, values, scopes: [...variable.scopes]};
      designOpsKeep(item, 'codeSyntax', designOpsPlain(variable.codeSyntax));
      row.variables.push(item);
    }
    return rows;
  },
  async 'library-variables'(ctx) {
    const {teamLibrary} = ctx.figma, within = work => designOpsWithin(work, Math.min(DESIGN_OPS_FETCH_SECONDS, designOpsSecondsLeft(ctx)));
    if (!teamLibrary || typeof teamLibrary.getAvailableLibraryVariableCollectionsAsync !== 'function') throw designOpsError('unsupported-in-this-figma', 'The running plugin cannot read team libraries; publish the plugin again and reopen it, because this needs the permission "teamlibrary" of its manifest', 'library-variables');
    const collections = await within(teamLibrary.getAvailableLibraryVariableCollectionsAsync());
    if (!collections.length) designOpsWarn(ctx, 'no-library-variables', null, 'No library that is enabled for this file has variables. A person enables libraries in Figma, in the Assets panel; a plugin cannot');
    // One library that the user may not read does not hide the others.
    return (await Promise.all(collections.map(async ({key, name, libraryName}) => {
      try { return {library: libraryName, name, key, variables: (await within(teamLibrary.getVariablesInLibraryCollectionAsync(key))).map(item => ({name: item.name, type: item.resolvedType, key: item.key}))}; }
      catch (error) { designOpsWarn(ctx, 'library-unreadable', key, `"${name}" of library "${libraryName}" could not be read: ${String(error && error.message || error)}`); return null; }
    }))).filter(Boolean);
  },
  async components(ctx) {
    return designOpsComponentRows(ctx, 'components', designOpsComponents(ctx.page));
  },
  // What a web import could not bring over, with the reason that the import wrote on the layer.
  async 'not-imported'(ctx) {
    const top = node => node.parent && node.parent.type !== 'PAGE' ? top(node.parent) : node;
    return designOpsListed(ctx, 'not-imported', ctx.page.findAll(node => node.getPluginData('draftmaru-web-gap') !== '')).map(node => {
      const {element_id, label} = JSON.parse(node.getPluginData('draftmaru-web-gap'));
      return {id: node.id, name: node.name, element_id, reason: label, screen: {id: top(node).id, name: top(node).name}, w: designOpsRound(node.width), h: designOpsRound(node.height)};
    });
  },
  async 'all-components'(ctx) {
    const pages = ctx.figma.root.children.filter(page => !page.isPageDivider);
    await Promise.all(pages.map(designOpsLoadPage));
    const found = pages.flatMap(page => designOpsComponents(page).map(node => ({node, page: page.name})));
    return designOpsComponentRows(ctx, 'all-components', found.map(({node}) => node)).map((row, at) => ({...row, page: found[at].page}));
  },
  async animations(ctx) {
    designOpsRequire(ctx.figma.motion || {}, 'figmaAnimationStyles');
    return designOpsPlain(ctx.figma.motion.figmaAnimationStyles());
  },
  async shaders(ctx) { designOpsRequire(ctx.figma, 'listAvailableShaders'); return designOpsPlain(await ctx.figma.listAvailableShaders()); },
  async 'annotation-categories'(ctx) { return (await ctx.figma.annotations.getAnnotationCategoriesAsync()).map(({id, label, color, isPreset}) => ({id, label, color, isPreset})); },
};

async function designOpsList(ctx, name) {
  if (name === 'fonts' || name.startsWith('fonts:')) {
    const fonts = (await ctx.figma.listAvailableFontsAsync()).map(item => item.fontName), family = name.slice(6);
    return family ? fonts.filter(font => font.family.toLowerCase() === family.toLowerCase()).map(font => font.style) : [...new Set(fonts.map(font => font.family))];
  }
  if (!designOpsHas(DESIGN_OPS_LISTS, name)) throw designOpsError('unknown-list', `"${name}" cannot be listed; use ${Object.keys(DESIGN_OPS_LISTS).join(', ')}, fonts or fonts:<family>`, name);
  return DESIGN_OPS_LISTS[name](ctx);
}

async function runDesignLook(figmaApi, page, plan) {
  const ctx = designOpsContext(figmaApi, page, plan), problems = [];
  const result = designOpsResult(ctx, 'looked');
  const clock = designOpsClock(result.timing);
  designOpsUseSelection(ctx, problems);
  if (problems.length) return designOpsReject(ctx, result, problems);
  const {payload} = ctx;
  try {
    const inspect = payload.inspect && payload.inspect !== true ? payload.inspect : null;
    const refs = [...(payload.render || []).flatMap(row => row.screens || [row.target]), ...(inspect ? inspect.targets : [])].map(ref => designOpsPathStart(ref, name => DESIGN_OPS_NODE_ID.test(name)) || ref);
    await designOpsLoadNodes(ctx, refs.filter(ref => ref !== 'page'));
    await designOpsLoadPages(ctx, ctx.nodes.values());
    if (inspect) for (const ref of inspect.targets) designOpsNode(ctx, ref);
    clock('resolve_ms');
    if (payload.list) {
      result.lists = {};
      for (const name of payload.list) result.lists[name] = await designOpsList(ctx, name);
    }
    if (payload.reconcile !== undefined) {
      result.receipt = designOpsReceipts(page).find(row => row.plan_id === payload.reconcile) || {plan_id: payload.reconcile, status: 'absent'};
    }
    if (inspect || payload.inspect === true) result.inspect = await designOpsInspect(ctx, inspect ? inspect.targets.map(ref => designOpsNode(ctx, ref)) : [page], inspect ? inspect.depth : undefined, !!inspect && inspect.outline === true);
    clock('inspect_ms');
    if (payload.render) result.renders = await designOpsRender(ctx, payload.render);
    clock('render_ms');
  } catch (error) {
    result.status = 'rejected';
    result.failed = designOpsFailure(error, null, null);
  }
  return designOpsFinish(ctx, result);
}
