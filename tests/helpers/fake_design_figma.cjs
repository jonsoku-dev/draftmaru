/*
 * A strict stand-in for the Figma Design Plugin API, for design-ops tests.
 *
 * It models the documented rules that bite: async-only access under documentAccess "dynamic-page", unloaded fonts, sizing modes,
 * auto layout, frozen return values, sealed instance layers, property key suffixes and the undo stack.
 * It is not a renderer: text is measured with a fixed character width, components do not push edits to existing instances,
 * and SVG import keeps shapes as boxes.
 */
const fs = require('node:fs');
const path = require('node:path');
const {note, observe, recorded, watched} = require('./observed_api.cjs');

const ROOT = path.resolve(__dirname, '../..');
const CONTRACT = JSON.parse(fs.readFileSync(path.join(ROOT, 'library/design-ops/contract.json'), 'utf8'));
const LIMITS = JSON.parse(fs.readFileSync(path.join(ROOT, 'library/runtime-limits.json'), 'utf8')).designOps;

const GROUPS = ['GROUP', 'BOOLEAN_OPERATION', 'TRANSFORM_GROUP'];
const CORNERS = ['topLeftRadius', 'topRightRadius', 'bottomRightRadius', 'bottomLeftRadius'];
const SIDES = ['strokeTopWeight', 'strokeRightWeight', 'strokeBottomWeight', 'strokeLeftWeight'];
const SEALED = ['x', 'y', 'relativeTransform', 'constraints', 'layoutPositioning'];
const INTER = {family: 'Inter', style: 'Regular'};
const BLACK = [{type: 'SOLID', visible: true, opacity: 1, blendMode: 'NORMAL', color: {r: 0, g: 0, b: 0}, boundVariables: {}}];
const CHAR_DEFAULTS = {
  fontName: INTER, fontSize: 12, textCase: 'ORIGINAL', lineHeight: {unit: 'AUTO'}, letterSpacing: {unit: 'PERCENT', value: 0}, textDecoration: 'NONE',
  textDecorationStyle: null, textDecorationOffset: null, textDecorationThickness: null, textDecorationColor: null, textDecorationSkipInk: null,
  listOptions: {type: 'NONE'}, listSpacing: 0, indentation: 0, paragraphIndent: 0, paragraphSpacing: 0, textWrapStyle: 'AUTO', hyperlink: null,
  fills: BLACK, textStyleId: '', fillStyleId: '', boundVariables: {}, openTypeFeatures: {},
};
const TEXT_STYLE_FIELDS = ['fontName', 'fontSize', 'textCase', 'lineHeight', 'letterSpacing', 'textDecoration', 'paragraphIndent', 'paragraphSpacing', 'listSpacing', 'textWrapStyle'];
const STYLE_DEFAULTS = {
  PAINT: {paints: BLACK}, EFFECT: {effects: []}, GRID: {layoutGrids: []}, ANIMATION: {},
  TEXT: {fontName: INTER, fontSize: 12, textCase: 'ORIGINAL', lineHeight: {unit: 'AUTO'}, letterSpacing: {unit: 'PERCENT', value: 0}, textDecoration: 'NONE',
    paragraphIndent: 0, paragraphSpacing: 0, listSpacing: 0, textWrapStyle: 'AUTO', leadingTrim: 'NONE', hangingList: false, hangingPunctuation: false},
};
const FIELD_DEFAULTS = {
  visible: true, opacity: 1, blendMode: 'PASS_THROUGH', maskType: 'ALPHA', constraints: {horizontal: 'MIN', vertical: 'MIN'}, clipsContent: true, expanded: true,
  strokes: [], fills: [], effects: [], strokeAlign: 'INSIDE', strokeCap: 'NONE', strokeJoin: 'MITER', strokeMiterLimit: 4, dashPattern: [], cornerSmoothing: 0,
  layoutMode: 'NONE', layoutWrap: 'NO_WRAP', counterAxisSpacing: null, primaryAxisAlignItems: 'MIN', counterAxisAlignItems: 'MIN', counterAxisAlignContent: 'AUTO',
  layoutPositioning: 'AUTO', layoutAlign: 'INHERIT', layoutGrow: 0, minWidth: null, maxWidth: null, minHeight: null, maxHeight: null, gridRowSpan: 1, gridColumnSpan: 1,
  gridChildHorizontalAlign: 'AUTO', gridChildVerticalAlign: 'AUTO', gridAutoTracks: 'NONE', gridItemsPositioning: 'MANUAL', overflowDirection: 'NONE',
  textAlignHorizontal: 'LEFT', textAlignVertical: 'TOP', textAutoResize: 'WIDTH_AND_HEIGHT', textTruncation: 'DISABLED', maxLines: null, leadingTrim: 'NONE', autoRename: true,
  arcData: {startingAngle: 0, endingAngle: 6.283185, innerRadius: 0}, innerRadius: 0.382, pointCount: 3, booleanOperation: 'UNION', handleMirroring: 'NONE', scaleFactor: 1,
  complexStrokeProperties: {type: 'BASIC'}, variableWidthStrokeProperties: null, devStatus: null, scene3d: null, transform3d: {type: 'NONE'},
  transformOrigin: {x: {unit: 'PERCENT', value: 50}, y: {unit: 'PERCENT', value: 50}}, componentPropertyReferences: null, textPathStartData: {segment: 0, position: 0},
  backgrounds: [{type: 'SOLID', visible: true, opacity: 1, blendMode: 'NORMAL', color: {r: 0.96, g: 0.96, b: 0.96}, boundVariables: {}}],
};
const ARRAYS = ['annotations', 'exportSettings', 'layoutGrids', 'guides', 'reactions', 'flowStartingPoints', 'prototypeBackgrounds', 'transformModifiers', 'documentationLinks'];
const PAINT_KEYS = {
  SOLID: ['type', 'color', 'visible', 'opacity', 'blendMode', 'boundVariables'],
  GRADIENT: ['type', 'gradientTransform', 'gradientStops', 'visible', 'opacity', 'blendMode'],
  IMAGE: ['type', 'scaleMode', 'imageHash', 'imageTransform', 'scalingFactor', 'rotation', 'filters', 'visible', 'opacity', 'blendMode'],
  VIDEO: ['type', 'scaleMode', 'videoHash', 'videoTransform', 'scalingFactor', 'rotation', 'filters', 'visible', 'opacity', 'blendMode'],
  PATTERN: ['type', 'sourceNodeId', 'tileType', 'scalingFactor', 'spacing', 'horizontalAlignment', 'verticalAlignment', 'visible', 'opacity', 'blendMode'],
  SHADER: ['type', 'id', 'properties', 'visible', 'opacity', 'blendMode'],
};

const clone = value => value === undefined ? undefined : structuredClone(value);
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const multiply = (a, b) => [0, 1].map(r => [0, 1, 2].map(c => a[r][0] * b[0][c] + a[r][1] * b[1][c] + (c === 2 ? a[r][2] : 0)));
const invert = ([[a, c, e], [b, d, f]]) => { const k = a * d - b * c; return [[d / k, -c / k, (c * f - d * e) / k], [-b / k, a / k, (b * e - a * f) / k]]; };
const apply = (m, x, y) => [m[0][0] * x + m[0][1] * y + m[0][2], m[1][0] * x + m[1][1] * y + m[1][2]];
const angle = m => { const value = -Math.atan2(m[1][0], m[0][0]) * 180 / Math.PI; return value === 0 ? 0 : value; };

function freeze(value) {
  if (value && typeof value === 'object' && !Object.isFrozen(value)) { Object.freeze(value); Object.values(value).forEach(freeze); }
  return value;
}

function createFakeFigma(options = {}) {
  const mixed = Symbol('figma.mixed');
  const fail = (where, text) => { throw Error(`in ${where}: ${text}`); };
  const fonts = options.fonts || ['Regular', 'Medium', 'Semi Bold', 'Bold', 'Italic'].map(style => ({family: 'Inter', style})).concat([{family: 'Roboto Mono', style: 'Regular'}]);
  const loadedFonts = new Set(), loadedPages = new Set(), images = new Set(), videos = new Set(), brushes = new Set(), shaders = new Set();
  const shipped = [{styleId: 'figma:fade-in', name: 'Fade in', props: {direction: 'string'}}, {styleId: 'figma:bounce', name: 'Bounce'}];
  const calls = {writes: 0, commitUndo: 0, triggerUndo: 0, loads: 0, versions: [], finds: 0, zoomed: [], exports: 0, states: 0, films: [], imports: []};
  const fake = {calls, mixed, contract: CONTRACT, limits: LIMITS, failAtWrite: null, failFrom: Infinity, modeLimit: 40, breakUndo: false, undoKeepsPluginData: false, breakPages: false, breakState: false, beforeWrite: null, renewInSlots: false, library: {}, libraryCollections: []};
  let doc = {
    nodes: new Map(), styles: new Map(), order: {PAINT: [], TEXT: [], EFFECT: [], GRID: [], ANIMATION: []}, collections: new Map(), variables: new Map(),
    categories: new Map([['cat:dev', {id: 'cat:dev', label: 'Development', color: 'blue', isPreset: true}]]), thumbnail: null,
  };
  let nextId = 1, undoStack = [];
  const keepStep = () => { if (!undoStack.length || image(undoStack.at(-1)) !== image(doc)) undoStack.push(structuredClone(doc)); };
  const listeners = new Set(), session = {page: null, selection: new Map(), range: null};

  /* Every change passes here, so that a test can break any single write. */
  const write = where => {
    // A test can change the document here the way another person would, in the middle of a batch.
    if (fake.beforeWrite) { const edit = fake.beforeWrite; fake.beforeWrite = null; if (!edit(where)) fake.beforeWrite = edit; }
    calls.writes += 1;
    if (fake.failAtWrite === calls.writes || calls.writes >= fake.failFrom) fail(where, 'injected failure');
  };
  const newId = () => `${fake.idPrefix || 1}:${nextId++}`;
  const get = (id, where = 'get') => doc.nodes.get(id) || fail(where, `The node with id "${id}" does not exist`);
  const props = CONTRACT.props;
  // Figma has these members although it refuses the values that the contract therefore does not offer.
  const has = (type, name) => !!props[name] && (props[name].on.includes(type) || name in (CONTRACT.refusedProps[type] || {}));
  const isText = rec => rec.type === 'TEXT' || rec.type === 'TEXT_PATH';
  const canHold = rec => rec.type === 'DOCUMENT' || rec.type === 'INSTANCE' || CONTRACT.nodeTypes.containers.includes(rec.type);

  /* ---- records ---- */
  function defaults(type) {
    const fields = {};
    for (const name of Object.keys(props)) {
      const spec = props[name];
      if (!spec.on.includes(type) || spec.value === 'styleRef' || ['bind', 'modes', 'gridCell', 'width', 'height', 'x', 'y', 'rotation', 'relativeTransform', 'cornerRadius', 'strokeWeight',
        'layoutSizingHorizontal', 'layoutSizingVertical', 'vectorPaths', 'vectorNetwork', 'name', 'gridRowCount', 'gridColumnCount', 'gridRowSizes', 'gridColumnSizes'].includes(name)) continue;
      if (designedForText(type, name)) continue;
      if (Object.hasOwn(FIELD_DEFAULTS, name)) fields[name] = clone(FIELD_DEFAULTS[name]);
      else if (ARRAYS.includes(name)) fields[name] = [];
      else fields[name] = spec.value === 'boolean' ? false : spec.value === 'number' ? 0 : spec.value === 'string' ? '' : null;
    }
    for (const name of ['fillStyleId', 'strokeStyleId', 'effectStyleId', 'gridStyleId']) {
      if (has(type, name.replace('Id', '')) && !(type.startsWith('TEXT') && name === 'fillStyleId')) fields[name] = '';
    }
    if (has(type, 'cornerRadius') && !has(type, 'topLeftRadius')) fields.cornerRadius = 0;
    if (has(type, 'strokeWeight') && !has(type, 'strokeTopWeight')) fields.strokeWeight = 1;
    if (has(type, 'strokeTopWeight')) for (const name of SIDES) fields[name] = 1;
    if (type === 'FRAME' || type === 'SECTION' || type === 'COMPONENT') fields.fills = [{...clone(BLACK[0]), color: {r: 1, g: 1, b: 1}}];
    if (['RECTANGLE', 'ELLIPSE', 'POLYGON', 'STAR'].includes(type)) fields.fills = [{...clone(BLACK[0]), color: {r: 0.85, g: 0.85, b: 0.85}}];
    if (type === 'LINE') fields.strokes = clone(BLACK);
    if (type === 'STAR') fields.pointCount = 5;
    if (has(type, 'layoutMode')) Object.assign(fields, {primaryAxisSizingMode: 'FIXED', counterAxisSizingMode: 'FIXED', gridRowSizes: [], gridColumnSizes: []});
    return fields;
  }
  function designedForText(type, name) { return type.startsWith('TEXT') && (Object.hasOwn(CHAR_DEFAULTS, name) || name === 'characters'); }

  function make(type, name) {
    const rec = {id: newId(), type, name: name || type[0] + type.slice(1).toLowerCase(), parent: null, children: [], f: type === 'DOCUMENT' ? {} : defaults(type), w: 100, h: 100, m: [[1, 0, 0], [0, 1, 0]],
      bound: {}, modes: {}, data: {}, shared: {}, dev: []};
    if (isText(rec)) { Object.assign(rec, {chars: '', cs: [], base: clone(CHAR_DEFAULTS), w: 0, h: 14.4}); }
    if (type === 'LINE') rec.h = 0;
    if (type === 'VECTOR') { rec.network = {vertices: [], segments: [], regions: []}; rec.w = 0; rec.h = 0; }
    if (type === 'COMPONENT' || type === 'COMPONENT_SET') { rec.defs = {}; rec.key = Buffer.from(rec.id.padEnd(20, '.')).toString('hex').slice(0, 40); }
    doc.nodes.set(rec.id, rec);
    return rec;
  }
  function link(rec, parentRec, index) { rec.parent = parentRec.id; parentRec.children.splice(index === undefined ? parentRec.children.length : index, 0, rec.id); }
  const root = make('DOCUMENT', 'Document');
  const kids = rec => rec.children.map(id => get(id));
  const parentOf = rec => rec.parent ? doc.nodes.get(rec.parent) : null;
  const flows = rec => !!rec && !!rec.f.layoutMode && rec.f.layoutMode !== 'NONE';
  const pageOf = rec => { let at = rec; while (at && at.type !== 'PAGE') at = parentOf(at); return at; };
  const under = (rec, visit) => kids(rec).forEach(child => { visit(child); under(child, visit); });

  function sealed(rec) {
    if (!rec.id.startsWith('I')) return false;
    for (let at = parentOf(rec); at; at = parentOf(at)) { if (at.type === 'SLOT') return false; if (at.type === 'INSTANCE') return true; }
    return false;
  }
  const sealedHome = rec => rec.type === 'INSTANCE' || (rec.type !== 'SLOT' && sealed(rec));

  /* ---- geometry ---- */
  const base = rec => { let at = parentOf(rec); while (at && GROUPS.includes(at.type)) at = parentOf(at); return at; };
  /* A group has no box of its own: position and size follow its children. */
  function box(rec) {
    if (!GROUPS.includes(rec.type)) return {m: rec.m, w: rec.w, h: rec.h};
    const turn = rec.turn || [[1, 0, 0], [0, 1, 0]], back = invert(turn), xs = [], ys = [];
    for (const child of kids(rec)) {
      const {m, w, h} = box(child);
      for (const [x, y] of [[0, 0], [w, 0], [0, h], [w, h]]) { const at = apply(back, ...apply(m, x, y)); xs.push(at[0]); ys.push(at[1]); }
    }
    if (!xs.length) return {m: turn, w: 0, h: 0};
    const x = Math.min(...xs), y = Math.min(...ys);
    return {m: multiply(turn, [[1, 0, x], [0, 1, y]]), w: Math.max(...xs) - x, h: Math.max(...ys) - y};
  }
  function bounds(rec) {
    const at = absolute(rec), {w, h} = box(rec), corners = [[0, 0], [w, 0], [0, h], [w, h]].map(([x, y]) => apply(at, x, y));
    const xs = corners.map(item => item[0]), ys = corners.map(item => item[1]), x = Math.min(...xs), y = Math.min(...ys);
    return {x, y, width: Math.max(...xs) - x, height: Math.max(...ys) - y};
  }
  function absolute(rec) { const at = base(rec), own = box(rec).m; return !at || at.type === 'PAGE' || at.type === 'DOCUMENT' ? own : multiply(absolute(at), own); }
  function place(rec, m) {
    if (!GROUPS.includes(rec.type)) { rec.m = m; return; }
    const change = multiply(m, invert(box(rec).m));
    const spin = node => GROUPS.includes(node.type) ? (node.turn = strip(multiply(change, node.turn || [[1, 0, 0], [0, 1, 0]])), kids(node).forEach(spin)) : (node.m = multiply(change, node.m));
    kids(rec).forEach(spin);
    rec.turn = strip(m);
  }
  const strip = m => [[m[0][0], m[0][1], 0], [m[1][0], m[1][1], 0]];

  const clamp = (value, low, high) => Math.max(low === null || low === undefined ? 0 : low, Math.min(high === null || high === undefined ? Infinity : high, value));
  function size(rec, w, h) {
    if (GROUPS.includes(rec.type)) {
      const now = box(rec), sx = w / (now.w || 1), sy = h / (now.h || 1), back = invert(now.m);
      if (Math.abs(sx - 1) < 1e-9 && Math.abs(sy - 1) < 1e-9) return;
      const stretch = node => {
        if (GROUPS.includes(node.type)) { kids(node).forEach(stretch); return; }
        const local = multiply(back, node.m);
        node.m = multiply(now.m, [[local[0][0], local[0][1], local[0][2] * sx], [local[1][0], local[1][1], local[1][2] * sy]]);
        if (node.type === 'TEXT') node.f.textAutoResize = 'NONE';
        size(node, node.w * sx, node.h * sy);
      };
      kids(rec).forEach(stretch);
      return;
    }
    const nw = clamp(w, rec.f.minWidth, rec.f.maxWidth), nh = rec.type === 'LINE' ? 0 : clamp(h, rec.f.minHeight, rec.f.maxHeight);
    if (nw === rec.w && nh === rec.h) return;
    const ow = rec.w, oh = rec.h;
    rec.w = nw; rec.h = nh;
    if (flows(rec)) { arrange(rec); return; }
    if (!has(rec.type, 'constraints') || rec.type === 'SECTION') return;
    for (const child of kids(rec)) {
      const rule = child.f.constraints || {horizontal: 'SCALE', vertical: 'SCALE'}, m = clone(box(child).m);
      const axis = (kind, at, own, before, after) => kind === 'MAX' ? [at + after - before, own] : kind === 'CENTER' ? [at + (after - before) / 2, own]
        : kind === 'STRETCH' ? [at, own + after - before] : kind === 'SCALE' ? [at * after / (before || 1), own * after / (before || 1)] : [at, own];
      const [x, cw] = axis(rule.horizontal, m[0][2], box(child).w, ow, nw), [y, ch] = axis(rule.vertical, m[1][2], box(child).h, oh, nh);
      m[0][2] = x; m[1][2] = y;
      place(child, m);
      size(child, Math.max(0.01, cw), Math.max(0.01, ch));
    }
  }

  /* ---- auto layout ---- */
  const main = rec => rec.f.layoutMode === 'VERTICAL' ? 'V' : 'H';
  function sizing(rec, axis) {
    const parentRec = parentOf(rec);
    if (flows(parentRec) && rec.f.layoutPositioning !== 'ABSOLUTE') {
      if (parentRec.f.layoutMode === 'GRID') { if ((rec.fill || {})[axis]) return 'FILL'; }
      else if (main(parentRec) === axis ? rec.f.layoutGrow === 1 : rec.f.layoutAlign === 'STRETCH') return 'FILL';
    }
    if (rec.type === 'TEXT') return rec.f.textAutoResize === 'WIDTH_AND_HEIGHT' || (axis === 'V' && rec.f.textAutoResize === 'HEIGHT') ? 'HUG' : 'FIXED';
    if (!flows(rec)) return 'FIXED';
    return (rec.f.layoutMode === 'VERTICAL' ? axis === 'V' : axis === 'H') ? hugs(rec.f.primaryAxisSizingMode) : hugs(rec.f.counterAxisSizingMode);
  }
  const hugs = mode => mode === 'AUTO' ? 'HUG' : 'FIXED';

  function measure(rec) {
    if (rec.type !== 'TEXT' || rec.f.textAutoResize === 'NONE' || rec.f.textAutoResize === 'TRUNCATE') return;
    const lines = [[]];
    rec.cs.forEach((style, index) => { if (rec.chars[index] === '\n') lines.push([]); else lines.at(-1).push(style.fontSize * 0.6); });
    const sum = line => line.reduce((total, width) => total + width, 0), high = Math.max(...rec.cs.map(style => style.fontSize), rec.cs.length ? 0 : rec.base.fontSize) * 1.2;
    if (rec.f.textAutoResize === 'WIDTH_AND_HEIGHT') { rec.w = Math.max(0, ...lines.map(sum)); rec.h = lines.length * high; }
    else rec.h = lines.reduce((count, line) => count + Math.max(1, Math.ceil(sum(line) / Math.max(1, rec.w) - 1e-9)), 0) * high;
  }

  function arrange(rec) {
    const inFlow = kids(rec).filter(child => child.f.visible !== false && child.f.layoutPositioning !== 'ABSOLUTE');
    if (rec.f.layoutMode === 'GRID') { arrangeGrid(rec, inFlow); return; }
    const across = main(rec) === 'H', pad = across ? [rec.f.paddingLeft, rec.f.paddingRight, rec.f.paddingTop, rec.f.paddingBottom] : [rec.f.paddingTop, rec.f.paddingBottom, rec.f.paddingLeft, rec.f.paddingRight];
    const long = child => across ? box(child).w : box(child).h, short = child => across ? box(child).h : box(child).w;
    const [mainAxis, crossAxis] = across ? ['H', 'V'] : ['V', 'H'];
    const give = (child, l, s) => { across ? size(child, l, s) : size(child, s, l); if (child.type === 'TEXT') measure(child); };
    const hugMain = rec.f.primaryAxisSizingMode === 'AUTO', hugCross = rec.f.counterAxisSizingMode === 'AUTO', gap = rec.f.itemSpacing;
    const roomMain = (across ? rec.w : rec.h) - pad[0] - pad[1];
    const lines = [[]];
    let used = 0;
    for (const child of inFlow) {
      if (rec.f.layoutWrap === 'WRAP' && !hugMain && lines.at(-1).length && used + gap + long(child) > roomMain) { lines.push([]); used = 0; }
      used += (lines.at(-1).length ? gap : 0) + long(child);
      lines.at(-1).push(child);
    }
    const lineSizes = lines.map(line => {
      const growing = hugMain ? [] : line.filter(child => sizing(child, mainAxis) === 'FILL');
      const taken = line.filter(child => !growing.includes(child)).reduce((sum, child) => sum + long(child), 0) + gap * Math.max(0, line.length - 1);
      growing.forEach(child => give(child, Math.max(0.01, (roomMain - taken) / growing.length), short(child)));
      return Math.max(0, ...line.map(short));
    });
    const between = rec.f.counterAxisSpacing === null ? gap : rec.f.counterAxisSpacing;
    const crossNeed = lineSizes.reduce((sum, value) => sum + value, 0) + between * (lines.length - 1);
    const mainNeed = Math.max(...lines.map(line => line.reduce((sum, child) => sum + long(child), 0) + gap * Math.max(0, line.length - 1)));
    const next = [hugMain ? mainNeed + pad[0] + pad[1] : across ? rec.w : rec.h, hugCross ? crossNeed + pad[2] + pad[3] : across ? rec.h : rec.w];
    rec.w = clamp(across ? next[0] : next[1], rec.f.minWidth, rec.f.maxWidth);
    rec.h = clamp(across ? next[1] : next[0], rec.f.minHeight, rec.f.maxHeight);
    const spaceMain = (across ? rec.w : rec.h) - pad[0] - pad[1], spaceCross = (across ? rec.h : rec.w) - pad[2] - pad[3];
    let cross = pad[2];
    lines.forEach((line, row) => {
      const lineSize = lines.length === 1 ? spaceCross : lineSizes[row], total = line.reduce((sum, child) => sum + long(child), 0);
      const spread = rec.f.primaryAxisAlignItems === 'SPACE_BETWEEN' && line.length > 1 ? (spaceMain - total) / (line.length - 1) : gap;
      const rest = spaceMain - total - spread * Math.max(0, line.length - 1);
      let at = pad[0] + (rec.f.primaryAxisAlignItems === 'CENTER' ? rest / 2 : rec.f.primaryAxisAlignItems === 'MAX' ? rest : 0);
      for (const child of line) {
        if (sizing(child, crossAxis) === 'FILL' && !hugCross) give(child, long(child), Math.max(0.01, lineSize));
        const free = lineSize - short(child), offset = rec.f.counterAxisAlignItems === 'CENTER' ? free / 2 : rec.f.counterAxisAlignItems === 'MAX' ? free : 0;
        const [x, y] = across ? [at, cross + offset] : [cross + offset, at], m = clone(box(child).m);
        m[0][2] = x; m[1][2] = y;
        place(child, m);
        at += long(child) + spread;
      }
      cross += lineSize + between;
    });
  }

  function arrangeGrid(rec, inFlow) {
    const tracks = (list, room, gap) => {
      const flex = list.filter(track => track.type !== 'FIXED'), fixed = list.filter(track => track.type === 'FIXED').reduce((sum, track) => sum + track.value, 0);
      const share = Math.max(0, room - fixed - gap * (list.length - 1)) / (flex.reduce((sum, track) => sum + (track.value || 1), 0) || 1);
      let at = 0;
      return list.map(track => { const own = track.type === 'FIXED' ? track.value : share * (track.value || 1), row = [at, own]; at += own + gap; return row; });
    };
    const columns = tracks(rec.f.gridColumnSizes, rec.w - rec.f.paddingLeft - rec.f.paddingRight, rec.f.gridColumnGap), rows = tracks(rec.f.gridRowSizes, rec.h - rec.f.paddingTop - rec.f.paddingBottom, rec.f.gridRowGap);
    if (inFlow.some(child => !child.cell)) { for (const child of inFlow) if (!child.cell) child.cell = freeCell(rec, inFlow, child); return arrangeGrid(rec, inFlow); }
    for (const child of inFlow) {
      const column = columns[child.cell[1]] || [0, 0], row = rows[child.cell[0]] || [0, 0], m = clone(box(child).m);
      if (child.fill) size(child, child.fill.H ? column[1] : box(child).w, child.fill.V ? row[1] : box(child).h);
      m[0][2] = rec.f.paddingLeft + column[0]; m[1][2] = rec.f.paddingTop + row[0];
      place(child, m);
    }
  }
  function freeCell(rec, inFlow, child) {
    const taken = new Set(inFlow.filter(other => other !== child && other.cell).flatMap(other => Array.from({length: other.f.gridRowSpan}, (_, row) => Array.from({length: other.f.gridColumnSpan}, (__, column) => `${other.cell[0] + row},${other.cell[1] + column}`)).flat()));
    for (let row = 0; row < rec.f.gridRowSizes.length; row += 1) for (let column = 0; column < rec.f.gridColumnSizes.length; column += 1) if (!taken.has(`${row},${column}`)) return [row, column];
    if (rec.f.gridAutoTracks === 'ROWS') { rec.f.gridRowSizes.push({type: 'FLEX', value: 1}); return [rec.f.gridRowSizes.length - 1, 0]; }
    return [Math.max(0, rec.f.gridRowSizes.length - 1), Math.max(0, rec.f.gridColumnSizes.length - 1)];
  }

  /* Layout runs from the changed node up to the page. */
  function settle(rec) {
    if (rec.type === 'TEXT') measure(rec);
    for (let at = rec; at && at.type !== 'PAGE'; at = parentOf(at)) if (flows(at)) arrange(at);
  }

  /* ---- fonts and text ---- */
  const fontKey = font => `${font.family}/${font.style}`;
  function needFont(font, where) {
    if (!loadedFonts.has(fontKey(font))) fail(where, `Cannot write to node with unloaded font "${font.family} ${font.style}". Please call figma.loadFontAsync({ family: "${font.family}", style: "${font.style}" }) and await the returned promise first.`);
  }
  const withAxes = font => { const {variationSettings} = fonts.find(item => fontKey(item) === fontKey(font)) || {}; return {...(variationSettings ? {variationSettings} : {}), ...font}; };
  const needText = (rec, where) => (rec.cs.length ? rec.cs : [rec.base]).forEach(style => needFont(style.fontName, where));
  // Figma lays the text out again, so every text below the layer needs its font, for a move as well as for a write.
  const needInside = (rec, where) => { if (isText(rec)) needText(rec, where); kids(rec).forEach(child => needInside(child, where)); };
  const styleRow = (rec, index) => rec.cs[index] || rec.base;

  function setChar(style, field, value) {
    style[field] = clone(field === 'fontName' ? withAxes(value) : value);
    const bound = {fontName: ['fontFamily', 'fontStyle', 'fontWeight']}[field] || [field];
    bound.forEach(name => delete style.boundVariables[name]);
    if (TEXT_STYLE_FIELDS.includes(field)) style.textStyleId = '';
    if (field === 'fills') style.fillStyleId = '';
  }
  function useStyle(style, item) {
    if (item.kind === 'TEXT') { for (const name of TEXT_STYLE_FIELDS) setChar(style, name, item.f[name]); style.boundVariables = clone(item.bound); style.textStyleId = item.id; }
    else { style.fills = clone(item.f.paints); style.fillStyleId = item.id; }
  }
  function checkRange(rec, start, end, where) {
    if (!Number.isInteger(start) || !Number.isInteger(end) || start < 0 || end <= start || end > rec.chars.length) fail(where, `Range outside of available characters. 'start' must be less than node.characters.length and 'end' must be less than or equal to node.characters.length`);
  }
  function textChanged(rec) { if (rec.f.autoRename) rec.name = rec.chars || 'Text'; settle(rec); mark(rec, 'characters'); }

  /* ---- value checks ---- */
  function checkColor(color, alpha, where) {
    if (!color || typeof color !== 'object') fail(where, 'Expected a colour object');
    for (const key of Object.keys(color)) if (!['r', 'g', 'b', ...(alpha ? ['a'] : [])].includes(key)) fail(where, `Unrecognized key(s) in object: '${key}'`);
    for (const key of ['r', 'g', 'b', ...(alpha ? ['a'] : [])]) if (!(color[key] >= 0 && color[key] <= 1)) fail(where, `Expected ${key} between 0 and 1, received ${color[key]}`);
  }
  function checkAliases(value, where) {
    if (!value || typeof value !== 'object') return;
    if (value.type === 'VARIABLE_ALIAS' && !doc.variables.has(value.id)) fail(where, `Variable ${value.id} does not exist`);
    if (['$var', '$ref', '$style', '$image', '$video'].some(key => Object.hasOwn(value, key))) fail(where, `Unrecognized key(s) in object: '${Object.keys(value)[0]}'`);
    Object.values(value).forEach(item => checkAliases(item, where));
  }
  /* A paint loses its blend mode with a variable, and its opacity unless the paint before it had a variable already. */
  function paintsIn(value, where, asynchronous, before = []) {
    if (!Array.isArray(value)) fail(where, 'Expected array');
    return value.map((paint, index) => {
      const kind = String(paint.type).startsWith('GRADIENT_') ? 'GRADIENT' : paint.type;
      if (!PAINT_KEYS[kind]) fail(where, `Invalid discriminator value ${paint.type}`);
      for (const key of Object.keys(paint)) if (!PAINT_KEYS[kind].includes(key)) fail(where, `Unrecognized key(s) in object: '${key}'`);
      if (kind === 'SOLID') checkColor(paint.color, false, where);
      if (kind === 'GRADIENT') {
        if (!paint.gradientTransform || !(paint.gradientStops || []).length) fail(where, 'Required value missing');
        for (const stop of paint.gradientStops) { checkColor(stop.color, true, where); checkAliases(stop, where); }
      }
      if (kind === 'IMAGE' && !images.has(paint.imageHash)) fail(where, 'Invalid image hash');
      if (kind === 'VIDEO' && !videos.has(paint.videoHash)) fail(where, 'Invalid video hash');
      if (kind === 'PATTERN') { if (!asynchronous) fail(where, 'Pattern paints need setFillsAsync or setStrokesAsync'); get(paint.sourceNodeId, where); }
      if (kind === 'SHADER' && !shaders.has(paint.id)) fail(where, 'The shader is not imported');
      return {visible: true, opacity: 1, blendMode: 'NORMAL', ...clone(paint), ...(kind === 'SOLID' ? {boundVariables: clone(paint.boundVariables || {})} : {}),
        ...(kind === 'SOLID' && (paint.boundVariables || {}).color ? {blendMode: 'NORMAL', ...(((before[index] || {}).boundVariables || {}).color ? {} : {opacity: 1})} : {})};
    });
  }
  function effectsIn(value, where) {
    if (!Array.isArray(value)) fail(where, 'Expected array');
    return value.map(effect => {
      const need = {DROP_SHADOW: ['color', 'offset', 'radius', 'visible', 'blendMode'], INNER_SHADOW: ['color', 'offset', 'radius', 'visible', 'blendMode'], LAYER_BLUR: ['radius', 'visible', 'blurType'], BACKGROUND_BLUR: ['radius', 'visible', 'blurType']}[effect.type] || ['visible'];
      for (const key of need) if (effect[key] === undefined) fail(where, `Required value missing at ${key}`);
      if (effect.type === 'NOISE' && 'blendMode' in effect) fail(where, 'Unrecognized key: "blendMode"');
      if (effect.type.endsWith('SHADOW')) checkColor(effect.color, true, where);
      return clone(effect);
    });
  }
  function gridsIn(value, where) {
    return value.map(grid => { if (!['ROWS', 'COLUMNS', 'GRID'].includes(grid.pattern)) fail(where, 'Invalid grid pattern'); checkAliases(grid, where); return {visible: true, ...clone(grid)}; });
  }
  function reactionsIn(value, where) {
    for (const reaction of value) {
      if (Object.hasOwn(reaction, 'action')) fail(where, 'Use actions instead of action');
      if (!Array.isArray(reaction.actions) || !reaction.trigger) fail(where, 'A reaction needs trigger and actions');
      for (const item of reaction.actions) {
        if (item.type === 'NODE' && item.destinationId !== null && !doc.nodes.has(item.destinationId)) fail(where, `Destination ${item.destinationId} does not exist`);
        if (item.type === 'SET_VARIABLE' && !doc.variables.has(item.variableId)) fail(where, 'The variable does not exist');
        if (item.type === 'SET_VARIABLE_MODE' && !(doc.collections.get(item.variableCollectionId) || {modes: []}).modes.some(mode => mode.modeId === item.variableModeId)) fail(where, 'The mode does not exist');
      }
      checkAliases(reaction, where);
    }
    return value.map(reaction => ({...clone(reaction), action: clone(reaction.actions[0])}));
  }

  /* ---- property access ---- */
  const styleField = {fillStyleId: ['fills', 'paints', 'PAINT'], strokeStyleId: ['strokes', 'paints', 'PAINT'], effectStyleId: ['effects', 'effects', 'EFFECT'], gridStyleId: ['layoutGrids', 'layoutGrids', 'GRID']};
  function defsOwner(rec) { const parentRec = parentOf(rec); return parentRec && parentRec.type === 'COMPONENT_SET' ? parentRec : rec; }
  const variantOf = rec => Object.fromEntries(rec.name.split(',').map(part => part.split('=').map(text => text.trim())));
  function definitions(rec) {
    const result = clone(rec.defs);
    if (rec.type === 'COMPONENT_SET') {
      for (const child of kids(rec)) for (const [name, value] of Object.entries(variantOf(child))) {
        if (!result[name]) result[name] = {type: 'VARIANT', defaultValue: value, variantOptions: []};
        if (!result[name].variantOptions.includes(value)) result[name].variantOptions.push(value);
      }
    }
    return result;
  }
  function instanceProps(rec) {
    const component = get(rec.main), owner = defsOwner(component), all = definitions(owner), result = {};
    for (const [key, item] of Object.entries(all)) {
      const value = item.type === 'VARIANT' ? variantOf(component)[key] : Object.hasOwn(rec.values, key) ? rec.values[key] : item.defaultValue;
      result[key] = value && value.type === 'VARIABLE_ALIAS' ? {type: item.type, value: resolve(value.id), boundVariables: {value: clone(value)}} : {type: item.type, value};
    }
    return result;
  }
  function applyValues(rec) {
    const all = instanceProps(rec);
    const visit = child => {
      const refs = child.f.componentPropertyReferences;
      if (refs) {
        if (refs.visible && all[refs.visible]) child.f.visible = all[refs.visible].value;
        if (refs.characters && all[refs.characters] && isText(child)) { const text = all[refs.characters].value, style = clone(styleRow(child, 0)); child.chars = text; child.cs = [...text].map(() => clone(style)); }
        if (refs.mainComponent && all[refs.mainComponent] && child.type === 'INSTANCE' && child.main !== all[refs.mainComponent].value) { const next = get(all[refs.mainComponent].value); Object.assign(child.f, Object.fromEntries(['layoutMode', 'layoutSizingHorizontal', 'layoutSizingVertical', 'minWidth', 'minHeight'].filter(name => Object.hasOwn(next.f, name)).map(name => [name, clone(next.f[name])]))); fill(child, next); settle(child); }
      }
      if (child.type !== 'INSTANCE') kids(child).forEach(visit);
    };
    kids(rec).forEach(visit);
    under(rec, child => { if (child.type === 'TEXT') measure(child); });
    settle(rec);
  }
  // Where an instance sits is its own; everything else that is written on it or inside it is an override.
  const OWN = [...SEALED, 'rotation', 'locked', 'layoutGrow', 'layoutAlign', 'layoutSizingHorizontal', 'layoutSizingVertical', 'gridCell', 'gridRowSpan', 'gridColumnSpan', 'gridChildHorizontalAlign', 'gridChildVerticalAlign'];
  function mark(rec, field) { if (rec.id.startsWith('I') || (rec.type === 'INSTANCE' && !OWN.includes(field))) { rec.over = rec.over || []; if (!rec.over.includes(field)) rec.over.push(field); } }

  const resolve = id => { const item = doc.variables.get(id), value = item && Object.values(item.values)[0]; return value && value.type === 'VARIABLE_ALIAS' ? resolve(value.id) : value; };
  function bindings(rec) {
    const result = {};
    for (const [name, id] of Object.entries(rec.bound)) result[name] = {type: 'VARIABLE_ALIAS', id};
    if (isText(rec)) for (const name of CONTRACT.bindable.text) { const found = rec.cs.map(style => style.boundVariables[name]).filter(Boolean); if (found.length) result[name] = clone(found.slice(0, 1)); }
    const paint = list => (Array.isArray(list) ? list : []).map(item => item.boundVariables && item.boundVariables.color).filter(Boolean);
    for (const name of ['fills', 'strokes']) if (paint(rec.f[name]).length) result[name] = clone(paint(rec.f[name]));
    return result;
  }

  // "If the text is not underlined, this value will be null."
  const UNDERLINE = {textDecorationStyle: 'SOLID', textDecorationOffset: {unit: 'AUTO'}, textDecorationThickness: {unit: 'AUTO'}, textDecorationColor: {value: 'AUTO'}, textDecorationSkipInk: true};
  function underlined(style) {
    const next = {...style};
    for (const name of Object.keys(UNDERLINE)) next[name] = style.textDecoration !== 'UNDERLINE' ? null : style[name] === null ? UNDERLINE[name] : style[name];
    return next;
  }

  function readField(rec, name) {
    if (isText(rec) && Object.hasOwn(CHAR_DEFAULTS, name)) {
      if (!has(rec.type, name) && !['textStyleId', 'fillStyleId'].includes(name)) return undefined;
      const rows = (rec.cs.length ? rec.cs : [rec.base]).map(underlined);
      return rows.every(row => same(row[name], rows[0][name])) ? clone(rows[0][name]) : mixed;
    }
    if (name === 'cornerRadius' && has(rec.type, 'topLeftRadius')) return CORNERS.every(key => rec.f[key] === rec.f[CORNERS[0]]) ? rec.f[CORNERS[0]] : mixed;
    if (name === 'strokeWeight' && has(rec.type, 'strokeTopWeight')) return SIDES.every(key => rec.f[key] === rec.f[SIDES[0]]) ? rec.f[SIDES[0]] : mixed;
    if (name === 'backgrounds' && has(rec.type, 'fills')) return clone(rec.f.fills);
    if (name === 'gridRowCount') return rec.f.gridRowSizes.length;
    if (name === 'gridColumnCount') return rec.f.gridColumnSizes.length;
    return clone(rec.f[name]);
  }

  const getters = {
    x: rec => box(rec).m[0][2], y: rec => box(rec).m[1][2], width: rec => box(rec).w, height: rec => box(rec).h, relativeTransform: rec => clone(box(rec).m), rotation: rec => angle(box(rec).m),
    layoutSizingHorizontal: rec => sizing(rec, 'H'), layoutSizingVertical: rec => sizing(rec, 'V'), characters: rec => rec.chars, name: rec => rec.name,
    vectorNetwork: rec => clone(rec.network), vectorPaths: rec => rec.network.segments.length ? [{windingRule: 'NONZERO', data: rec.network.vertices.map((at, i) => `${i ? 'L' : 'M'} ${at.x} ${at.y}`).join(' ')}] : [],
  };
  const readOnly = {
    absoluteTransform: rec => clone(absolute(rec)),
    absoluteBoundingBox: bounds,
    absoluteRenderBounds: rec => readOnly.absoluteBoundingBox(rec),
    // With fake.lateFont, letters outside Latin have no outline until that function returns true, like in Figma.
    fillGeometry: rec => isText(rec) && fake.lateFont ? [{windingRule: 'NONZERO', data: 'M0 0Z'.repeat([...rec.chars].filter(letter => letter.trim() && (letter < '\u0250' || fake.lateFont())).length)}] : undefined,
    boundVariables: bindings, explicitVariableModes: rec => clone(rec.modes), resolvedVariableModes: rec => ({...(rec.parent ? doc.nodes.get(rec.parent) && readOnly.resolvedVariableModes(doc.nodes.get(rec.parent)) : {}), ...clone(rec.modes || {})}), hasMissingFont: rec => isText(rec) ? rec.cs.some(style => !fonts.some(font => fontKey(font) === fontKey(style.fontName))) : undefined,
    fontWeight: rec => isText(rec) ? 400 : undefined, targetAspectRatio: rec => has(rec.type, 'width') && rec.type !== 'LINE' && rec.type !== 'SLICE' ? clone(rec.aspect || null) : undefined,
    gridRowAnchorIndex: rec => has(rec.type, 'gridCell') ? (rec.cell ? rec.cell[0] : -1) : undefined, gridColumnAnchorIndex: rec => has(rec.type, 'gridCell') ? (rec.cell ? rec.cell[1] : -1) : undefined,
    key: rec => rec.key, manualKeyframeTracks: rec => clone(rec.tracks || {}), animationStyles: rec => clone(rec.anims || []),
    timelines: rec => (rec.anims || []).length || Object.keys(rec.tracks || {}).length ? [{id: `timeline:${rec.id}`, duration: rec.duration === undefined ? 1 : rec.duration}] : [],
    componentPropertyDefinitions: rec => {
      if (!rec.defs) return undefined;
      if (defsOwner(rec) !== rec) fail('get_componentPropertyDefinitions', 'Can only get component property definitions of a component set or non-variant component');
      if (fake.conflicts === rec.id) fail('get_componentPropertyDefinitions', 'Component set has existing errors');
      return definitions(rec);
    },
    // With fake.conflicts, two variants of that component set have the same values, and Figma does not list its properties.
    componentProperties: rec => {
      if (rec.type !== 'INSTANCE') return undefined;
      if (fake.conflicts === defsOwner(get(rec.main)).id) fail('get_componentProperties', 'Component set for node has existing errors');
      return instanceProps(rec);
    },
    variantProperties: rec => rec.type === 'COMPONENT' && defsOwner(rec) !== rec ? variantOf(rec) : rec.type === 'COMPONENT' ? null : undefined,
    overrides: rec => { if (rec.type !== 'INSTANCE') return undefined; const rows = []; const visit = item => { if (item.over && item.over.length) rows.push({id: item.id, overriddenFields: [...item.over]}); kids(item).forEach(visit); }; visit(rec); return rows; },
    defaultVariant: rec => rec.type === 'COMPONENT_SET' ? handle(rec.children[0]) : undefined, isPageDivider: rec => rec.type === 'PAGE' ? !!rec.divider : undefined,
    mainComponent: rec => rec.type === 'INSTANCE' ? fail('get_mainComponent', 'Cannot call with documentAccess: dynamic-page. Use node.getMainComponentAsync instead.') : undefined,
  };

  function finish(rec, field) { settle(rec); mark(rec, field); }

  const setters = {
    name(rec, value) { rec.name = value; if (isText(rec)) rec.f.autoRename = false; },
    autoRename(rec, value) { rec.f.autoRename = value; if (value) rec.name = rec.chars || 'Text'; },
    x(rec, value) { const m = clone(box(rec).m); m[0][2] = value; place(rec, m); },
    y(rec, value) { const m = clone(box(rec).m); m[1][2] = value; place(rec, m); },
    rotation(rec, value) { const m = box(rec).m, turn = -value * Math.PI / 180; place(rec, [[Math.cos(turn), -Math.sin(turn), m[0][2]], [Math.sin(turn), Math.cos(turn), m[1][2]]]); },
    relativeTransform(rec, value) { place(rec, clone(value)); },
    characters(rec, value) { needText(rec, 'set_characters'); const style = clone(styleRow(rec, 0)); rec.chars = value; rec.cs = Array.from({length: value.length}, () => clone(style)); rec.base = style; delete rec.bound.characters; textChanged(rec); },
    fills(rec, value) { charsOrField(rec, 'fills', paintsIn(value, 'set_fills', false, isText(rec) ? rec.base.fills : rec.f.fills)); if (!isText(rec)) rec.f.fillStyleId = ''; },
    strokes(rec, value) { rec.f.strokes = paintsIn(value, 'set_strokes', false, rec.f.strokes); rec.f.strokeStyleId = ''; },
    backgrounds(rec, value) { const list = paintsIn(value, 'set_backgrounds'); if (has(rec.type, 'fills')) { rec.f.fills = list; rec.f.fillStyleId = ''; } else rec.f.backgrounds = list; },
    prototypeBackgrounds(rec, value) { const list = paintsIn(value, 'set_prototypeBackgrounds'); if (list.some(paint => paint.type !== 'SOLID')) fail('set_prototypeBackgrounds', 'Only solid paints'); rec.f.prototypeBackgrounds = list; },
    effects(rec, value) { rec.f.effects = effectsIn(value, 'set_effects'); rec.f.effectStyleId = ''; },
    layoutGrids(rec, value) { rec.f.layoutGrids = gridsIn(value, 'set_layoutGrids'); rec.f.gridStyleId = ''; },
    cornerRadius(rec, value) { if (has(rec.type, 'topLeftRadius')) CORNERS.forEach(name => { rec.f[name] = value; delete rec.bound[name]; }); else rec.f.cornerRadius = value; },
    strokeWeight(rec, value) { if (has(rec.type, 'strokeTopWeight')) SIDES.forEach(name => { rec.f[name] = value; delete rec.bound[name]; }); else rec.f.strokeWeight = value; },
    layoutMode(rec, value) {
      const was = rec.f.layoutMode;
      if (was === value) return;
      if (value === 'GRID' && rec.type === 'SLOT') fail('set_layoutMode', 'A slot cannot use grid layout');
      rec.f.layoutMode = value;
      if (was === 'GRID') { rec.f.gridRowSizes = []; rec.f.gridColumnSizes = []; }
      if (value === 'NONE' || value === 'GRID') rec.f.layoutWrap = 'NO_WRAP';
      if (value !== 'HORIZONTAL' && rec.f.counterAxisAlignItems === 'BASELINE') rec.f.counterAxisAlignItems = 'MIN';
      if (value === 'NONE') { rec.f.primaryAxisSizingMode = 'FIXED'; rec.f.counterAxisSizingMode = 'FIXED'; kids(rec).forEach(child => { child.f.layoutPositioning = 'AUTO'; delete child.cell; }); }
      else if (value === 'GRID') {
        rec.f.primaryAxisSizingMode = 'FIXED'; rec.f.counterAxisSizingMode = 'FIXED';
        if (!rec.f.gridRowSizes.length) { rec.f.gridRowSizes = [{type: 'FLEX', value: 1}, {type: 'FLEX', value: 1}]; rec.f.gridColumnSizes = [{type: 'FLEX', value: 1}, {type: 'FLEX', value: 1}]; }
      } else if (was === 'NONE' || was === 'GRID') { rec.f.primaryAxisSizingMode = 'AUTO'; rec.f.counterAxisSizingMode = 'FIXED'; kids(rec).forEach(child => { delete child.cell; }); }
    },
    layoutWrap(rec, value) { if (value === 'WRAP' && !['HORIZONTAL', 'VERTICAL'].includes(rec.f.layoutMode)) fail('set_layoutWrap', 'layoutWrap needs layoutMode HORIZONTAL or VERTICAL'); rec.f.layoutWrap = value; },
    counterAxisAlignItems(rec, value) { if (value === 'BASELINE' && rec.f.layoutMode !== 'HORIZONTAL') fail('set_counterAxisAlignItems', 'BASELINE needs layoutMode HORIZONTAL'); rec.f.counterAxisAlignItems = value; },
    gridRowSpan(rec, value) { span(rec, 'gridRowSpan', value); }, gridColumnSpan(rec, value) { span(rec, 'gridColumnSpan', value); },
    gridRowCount(rec, value) { if (rec.f.gridAutoTracks === 'ROWS') fail('set_gridRowCount', 'gridRowCount cannot be set while gridAutoTracks is ROWS'); tracks(rec, 'gridRowSizes', value, 0); }, gridColumnCount(rec, value) { tracks(rec, 'gridColumnSizes', value, 1); },
    gridRowSizes(rec, value) { sizes(rec, 'gridRowSizes', value, 'V'); }, gridColumnSizes(rec, value) { sizes(rec, 'gridColumnSizes', value, 'H'); },
    layoutPositioning(rec, value) { if (value === 'ABSOLUTE' && !flows(parentOf(rec))) fail('set_layoutPositioning', 'Can only set layoutPositioning = ABSOLUTE if the parent node has layoutMode !== NONE'); rec.f.layoutPositioning = value; },
    layoutSizingHorizontal(rec, value) { setSizing(rec, 'H', value); }, layoutSizingVertical(rec, value) { setSizing(rec, 'V', value); },
    layoutGrow(rec, value) { if (value !== 0 && value !== 1) fail('set_layoutGrow', 'must be 0 or 1'); rec.f.layoutGrow = value; },
    textAutoResize(rec, value) { needText(rec, 'set_textAutoResize'); rec.f.textAutoResize = value; },
    // A limit of lines exists only for a truncated text that grows in height.
    textTruncation(rec, value) { rec.f.textTruncation = value; rec.f.maxLines = value === 'ENDING' && rec.f.textAutoResize === 'HEIGHT' ? 1 : null; },
    maxLines(rec, value) { if (rec.f.textTruncation === 'ENDING' && rec.f.textAutoResize === 'HEIGHT') rec.f.maxLines = value; },
    textPathStartData(rec, value) { rec.f.textPathStartData = clone(value); },
    reactions() { fail('set_reactions', 'Cannot call with documentAccess: dynamic-page. Use node.setReactionsAsync instead.'); },
    vectorNetwork() { fail('set_vectorNetwork', 'Cannot call with documentAccess: dynamic-page. Use node.setVectorNetworkAsync instead.'); },
    vectorPaths(rec, value) {
      const vertices = [], segments = [];
      for (const item of value) {
        const numbers = item.data.match(/[MLHVCZ]|-?[\d.]+/g) || [];
        if (/[a-z]/.test(item.data)) fail('set_vectorPaths', 'Relative commands are not supported');
        let start = vertices.length, points = 0;
        for (let i = 0; i < numbers.length; i += 1) {
          if (numbers[i] === 'M') { start = vertices.length; points = 0; continue; }
          if (numbers[i] === 'Z') { segments.push({start: vertices.length - 1, end: start}); continue; }
          if (/[A-Z]/.test(numbers[i])) continue;
          vertices.push({x: Number(numbers[i]), y: Number(numbers[i + 1])}); i += 1;
          if (points) segments.push({start: vertices.length - 2, end: vertices.length - 1});
          points += 1;
        }
      }
      network(rec, {vertices, segments, regions: []});
    },
    annotations(rec, value) { for (const row of value) if (row.label !== undefined && row.labelMarkdown !== undefined) fail('set_annotations', 'Only one of label and labelMarkdown'); rec.f.annotations = value.map(row => row.label === undefined ? {...clone(row), label: row.labelMarkdown} : {...clone(row), labelMarkdown: row.label.replace(/[-*_.!()#]/g, '\\$&')}); },
    flowStartingPoints(rec, value) { value.forEach(row => get(row.nodeId, 'set_flowStartingPoints')); rec.f.flowStartingPoints = clone(value); },
    description(rec, value) { rec.f.description = value; rec.f.descriptionMarkdown = value; },
    descriptionMarkdown(rec, value) { rec.f.descriptionMarkdown = value; rec.f.description = value.replace(/[*_`]/g, ''); },
    componentPropertyReferences(rec, value) {
      let owner = parentOf(rec);
      while (owner && owner.type !== 'COMPONENT') owner = parentOf(owner);
      if (!owner || sealed(rec)) fail('set_componentPropertyReferences', 'Can only set component property references on a layer of a component');
      for (const [field, key] of Object.entries(value || {})) {
        const kind = {visible: 'BOOLEAN', characters: 'TEXT', mainComponent: 'INSTANCE_SWAP'}[field], item = defsOwner(owner).defs[key];
        if (!item || item.type !== kind) fail('set_componentPropertyReferences', `Component property ${key} does not exist or does not fit ${field}`);
        if (field === 'characters' && !isText(rec)) fail('set_componentPropertyReferences', 'characters needs a text layer');
      }
      rec.f.componentPropertyReferences = value && Object.keys(value).length ? clone(value) : value === null ? null : {};
    },
    complexStrokeProperties(rec, value) { if (value.type === 'BRUSH' && !brushes.has(value.brushType)) fail('set_complexStrokeProperties', 'Load the brushes with figma.loadBrushesAsync first'); if (value.brushName === 'CUSTOM') fail('set_complexStrokeProperties', 'A custom brush cannot be set'); rec.f.complexStrokeProperties = clone(value); },
    transform3d(rec, value) { if (value.type === 'FREEFORM') fail('set_transform3d', 'FREEFORM is read-only'); rec.f.transform3d = clone(value); },
    transformModifiers(rec, value) { if (!value.length) fail('set_transformModifiers', 'needs a modifier'); rec.f.transformModifiers = clone(value); },
    explicitVariableModes() { fail('set_explicitVariableModes', 'read-only'); },
    selection(rec, value) { value.forEach(node => { if (pageOf(get(node.id)) !== rec) fail('set_selection', 'The selection of a page can only include nodes in that page'); }); session.selection.set(rec.id, value.map(node => node.id)); },
    selectedTextRange(rec, value) { session.range = {node: value.node.id, start: value.start, end: value.end}; },
  };
  for (const id of Object.keys(styleField).concat('textStyleId')) setters[id] = () => fail(`set_${id}`, `Cannot call with documentAccess: dynamic-page. Use node.set${id[0].toUpperCase()}${id.slice(1)}Async instead.`);

  function charsOrField(rec, name, value) {
    if (!isText(rec)) { rec.f[name] = value; return; }
    setChar(rec.base, name, value);
    rec.cs.forEach(style => setChar(style, name, value));
  }
  function tracks(rec, field, count, cellIndex) {
    if (rec.f.layoutMode !== 'GRID') fail(`set_${field}`, 'needs layoutMode GRID');
    if (kids(rec).some(child => child.cell && child.cell[cellIndex] >= count)) fail(`set_${field}`, 'Cannot remove tracks that hold children');
    while (rec.f[field].length < count) rec.f[field].push({type: 'FLEX', value: 1});
    rec.f[field].length = count;
  }
  /* The cells that a child would take up have to lie in the grid and be free. */
  function checkCells(rec, cell, spans, where) {
    const grid = parentOf(rec), rows = item => [item.cell[0], item.cell[0] + item.f.gridRowSpan], columns = item => [item.cell[1], item.cell[1] + item.f.gridColumnSpan];
    const [top, bottom, left, right] = [cell[0], cell[0] + spans[0], cell[1], cell[1] + spans[1]];
    if (top < 0 || left < 0 || bottom > grid.f.gridRowSizes.length || right > grid.f.gridColumnSizes.length) fail(where, 'The cell is out of bounds');
    if (kids(grid).some(child => child !== rec && child.cell && child.f.layoutPositioning !== 'ABSOLUTE' && rows(child)[0] < bottom && rows(child)[1] > top && columns(child)[0] < right && columns(child)[1] > left)) fail(where, 'The cell is taken');
  }
  function span(rec, field, value) {
    if (rec.cell) checkCells(rec, rec.cell, field === 'gridRowSpan' ? [value, rec.f.gridColumnSpan] : [rec.f.gridRowSpan, value], `set_${field}`);
    rec.f[field] = value;
  }
  function sizes(rec, field, value, axis) {
    if (rec.f.layoutMode !== 'GRID') fail(`set_${field}`, 'needs layoutMode GRID');
    if (value.length !== rec.f[field].length) fail(`set_${field}`, `Expected ${rec.f[field].length} tracks, received ${value.length}`);
    if (value.some(track => track.type === 'FLEX') && sizing(rec, axis) === 'HUG') fail(`set_${field}`, 'FLEX tracks need a container that does not hug');
    rec.f[field] = clone(value);
  }
  function setSizing(rec, axis, value) {
    const parentRec = parentOf(rec), inside = flows(parentRec) && rec.f.layoutPositioning !== 'ABSOLUTE', where = `set_layoutSizing${axis === 'H' ? 'Horizontal' : 'Vertical'}`;
    if (value === 'FILL' && !inside) fail(where, 'FILL can only be set on children of auto-layout frames');
    if (value === 'HUG' && !(rec.type === 'TEXT' ? flows(parentRec) : flows(rec))) fail(where, 'HUG can only be set on auto-layout frames and text children of auto-layout frames');
    if (inside) {
      if (parentRec.f.layoutMode === 'GRID') { rec.fill = {...rec.fill, [axis]: value === 'FILL'}; if (value !== 'FILL') delete rec.fill[axis]; if (!Object.keys(rec.fill).length) delete rec.fill; }
      else if (main(parentRec) === axis) rec.f.layoutGrow = value === 'FILL' ? 1 : 0;
      else if (value === 'FILL') rec.f.layoutAlign = 'STRETCH';
      else if (rec.f.layoutAlign === 'STRETCH') rec.f.layoutAlign = 'INHERIT';
    }
    if (rec.type === 'TEXT') {
      needText(rec, where);
      if (value === 'HUG') rec.f.textAutoResize = axis === 'H' ? 'WIDTH_AND_HEIGHT' : rec.f.textAutoResize === 'WIDTH_AND_HEIGHT' ? 'WIDTH_AND_HEIGHT' : 'HEIGHT';
      else if (axis === 'V') rec.f.textAutoResize = 'NONE';
      else if (rec.f.textAutoResize === 'WIDTH_AND_HEIGHT') rec.f.textAutoResize = 'HEIGHT';
    } else if (flows(rec) && value !== 'FILL') rec.f[(rec.f.layoutMode === 'VERTICAL' ? 'V' : 'H') === axis ? 'primaryAxisSizingMode' : 'counterAxisSizingMode'] = value === 'HUG' ? 'AUTO' : 'FIXED';
    else if (flows(rec)) rec.f[(rec.f.layoutMode === 'VERTICAL' ? 'V' : 'H') === axis ? 'primaryAxisSizingMode' : 'counterAxisSizingMode'] = 'FIXED';
  }
  function network(rec, value) {
    for (const segment of value.segments) if (!value.vertices[segment.start] || !value.vertices[segment.end]) fail('setVectorNetworkAsync', 'A segment names a missing vertex');
    rec.network = clone(value);
    const xs = value.vertices.map(at => at.x), ys = value.vertices.map(at => at.y);
    rec.w = xs.length ? Math.max(...xs) - Math.min(...xs) : 0;
    rec.h = ys.length ? Math.max(...ys) - Math.min(...ys) : 0;
    // Caps, joins and radii live on the vertices, so new paths start without them.
    Object.assign(rec.f, {strokeCap: 'NONE', strokeJoin: 'MITER', cornerRadius: 0, handleMirroring: 'NONE'});
  }

  function writeField(rec, name, value) {
    const where = `set_${name}`, spec = props[name];
    write(where);
    if (sealed(rec) && SEALED.includes(name)) fail(where, 'This property cannot be overridden in an instance');
    if (spec) {
      if (value === undefined) fail(where, `Property "${name}" failed validation: Required value missing`);
      if (value === null && !spec.nullable && name !== 'counterAxisSpacing' && name !== 'devStatus') fail(where, `Property "${name}" failed validation: Expected ${spec.value}, received null`);
      if (value !== null) {
        if (spec.value === 'number' && !Number.isFinite(value)) fail(where, 'Expected number');
        if (spec.value === 'boolean' && typeof value !== 'boolean') fail(where, 'Expected boolean');
        if (spec.value === 'string' && typeof value !== 'string') fail(where, 'Expected string');
        if (spec.value === 'enum' && !spec.enum.includes(value)) fail(where, `Invalid enum value ${value}`);
        checkAliases(value, where);
      }
      if (/^(min|max)(Width|Height)$/.test(name) && value !== null && !flows(rec) && !flows(parentOf(rec))) fail(where, `${name} can only be set on auto-layout nodes and their children`);
      if (/^gridChild|^grid(Row|Column)Span$/.test(name) && !(flows(parentOf(rec)) && parentOf(rec).f.layoutMode === 'GRID')) fail(where, 'needs a grid parent');
      if (isText(rec) && spec.font) { needText(rec, where); if (name === 'fontName') needFont(value, where); }
    }
    delete rec.bound[name];
    if (setters[name]) setters[name](rec, value);
    else if (isText(rec) && Object.hasOwn(CHAR_DEFAULTS, name)) charsOrField(rec, name, value);
    else rec.f[name] = clone(value);
    if (rec.type !== 'PAGE' && rec.type !== 'DOCUMENT') finish(rec, name);
  }

  /* ---- tree ---- */
  function loaded(rec, where) { const page = pageOf(rec); if (page && !loadedPages.has(page.id)) fail(where, `Cannot access children of page "${page.name}" before calling page.loadAsync()`); }
  function insert(rec, index, childRec, where) {
    write(where);
    loaded(rec, where);
    if (childRec.type === 'PAGE' ? rec.type !== 'DOCUMENT' : rec.type === 'DOCUMENT') fail(where, 'Only pages belong to the document');
    if (sealedHome(rec) || sealed(childRec)) fail(where, 'Cannot move node. New parent is an instance or is inside of an instance');
    for (let at = rec; at; at = parentOf(at)) if (at === childRec) fail(where, 'Cannot move a node into itself');
    if (childRec.type !== 'PAGE') needInside(childRec, where);
    if (rec.type === 'COMPONENT_SET' && childRec.type !== 'COMPONENT') fail(where, 'A component set holds only components');
    if (childRec.type === 'SECTION' && !['PAGE', 'SECTION'].includes(rec.type)) fail(where, 'A section can only be in a page or a section');
    if (index < 0 || index > rec.children.length) fail(where, `Index ${index} out of bounds`);
    const old = parentOf(childRec), from = old ? old.children.indexOf(childRec.id) : -1;
    // Moving inside one parent counts the index in the list that still holds the node.
    if (old) old.children.splice(from, 1);
    const at = old === rec && from < index ? index - 1 : index;
    rec.children.splice(at, 0, childRec.id);
    childRec.parent = rec.id;
    if (old !== rec) {
      if (!flows(rec) && childRec.type !== 'PAGE') { childRec.f.layoutPositioning = 'AUTO'; }
      delete childRec.cell; delete childRec.fill;
      if (old) emptied(old);
    }
    if (childRec.type !== 'PAGE') settle(childRec);
    if (rec.type === 'SLOT') mark(rec, 'children');
    // Figma can make the layer again when it enters a slot of an instance; the handle that was passed in is dead then.
    if (fake.renewInSlots && rec.type === 'SLOT' && rec.id.startsWith('I')) {
      const old = childRec.id, id = newId();
      doc.nodes.delete(old);
      childRec.id = id;
      doc.nodes.set(id, childRec);
      rec.children.splice(rec.children.indexOf(old), 1, id);
      kids(childRec).forEach(child => { child.parent = id; });
    }
  }
  function emptied(rec) {
    if ((GROUPS.includes(rec.type) || rec.type === 'COMPONENT_SET') && !rec.children.length) drop(rec);
    else if (rec.type !== 'PAGE' && rec.type !== 'DOCUMENT') settle(rec);
  }
  function drop(rec) {
    kids(rec).forEach(child => { child.parent = null; forget(child); });
    rec.children = [];
    const parentRec = parentOf(rec);
    if (parentRec) parentRec.children.splice(parentRec.children.indexOf(rec.id), 1);
    forget(rec);
    if (parentRec) emptied(parentRec);
  }
  function forget(rec) { kids(rec).forEach(forget); doc.nodes.delete(rec.id); }

  /* Copies a subtree. ids maps an old id to the id of its copy. */
  function copyTree(rec, ids) {
    const copy = clone(rec);
    copy.id = ids(rec.id);
    copy.parent = null;
    delete copy.over;
    copy.children = kids(rec).map(child => { const next = copyTree(child, ids); next.parent = copy.id; return next.id; });
    doc.nodes.set(copy.id, copy);
    return copy;
  }
  /* The layers of an instance are named after the instance and the layer of the component. */
  function fill(rec, component) {
    const prefix = 'I' + rec.id.replace(/^I/, '');
    [...rec.children].forEach(id => forget(get(id)));
    rec.main = component.id;
    rec.over = [];
    rec.children = kids(component).map(child => { const copy = copyTree(child, id => `${prefix};${id.replace(/^I/, '')}`); copy.parent = rec.id; return copy.id; });
    applyValues(rec);
  }
  function instantiate(component) {
    const rec = make('INSTANCE', component.name), keep = ['key', 'defs'];
    Object.assign(rec, {f: {...rec.f, ...clone(component.f)}, w: component.w, h: component.h, data: clone(component.data), bound: clone(component.bound), modes: clone(component.modes), values: {}, scale: 1});
    for (const name of ['description', 'descriptionMarkdown', 'documentationLinks', 'componentPropertyReferences', ...keep]) if (!has('INSTANCE', name)) delete rec.f[name];
    rec.f.componentPropertyReferences = null; rec.f.reactions = [];
    fill(rec, component);
    link(rec, session.page);
    return rec;
  }
  function detach(rec) {
    const above = [];
    for (let at = rec; at; at = parentOf(at)) if (at.type === 'INSTANCE') above.unshift(at);
    let result = null;
    const plainIds = new Map();
    for (const item of above) {
      const current = doc.nodes.has(item.id) ? item : get(plainIds.get(item.id));
      const parentRec = parentOf(current), index = parentRec.children.indexOf(current.id), mapping = new Map();
      const copy = copyTree(current, id => { const next = newId(); mapping.set(id, next); return next; });
      copy.type = 'FRAME'; delete copy.main; delete copy.values; delete copy.f.scaleFactor; delete copy.f.isExposedInstance;
      forget(current);
      parentRec.children[index] = copy.id; copy.parent = parentRec.id;
      for (const [old, next] of mapping) { plainIds.set(old, next); }
      result = copy;
    }
    return result;
  }

  function checkSiblings(nodes, parentNode, where) {
    if (!nodes.length) fail(where, 'First argument must have at least one node');
    const parentRec = get(parentNode.id, where), recs = nodes.map(node => get(node.id, where));
    if (sealedHome(parentRec) || recs.some(sealed)) fail(where, 'Cannot change the layers of an instance');
    return [parentRec, recs];
  }
  /* Gives nodes a new home without moving them on the page. */
  function regroup(type, nodes, parentNode, index, where) {
    write(where);
    const [parentRec, recs] = checkSiblings(nodes, parentNode, where), group = make(type), spots = recs.map(rec => absolute(rec));
    link(group, parentRec, index === undefined ? undefined : Math.min(index, parentRec.children.length));
    recs.sort((a, b) => parentRec.children.indexOf(a.id) - parentRec.children.indexOf(b.id));
    recs.forEach(rec => { const old = parentOf(rec); old.children.splice(old.children.indexOf(rec.id), 1); rec.parent = group.id; group.children.push(rec.id); if (old !== parentRec) emptied(old); });
    const home = base(recs[0]), toHome = home && home.type !== 'PAGE' ? invert(absolute(home)) : [[1, 0, 0], [0, 1, 0]];
    nodes.forEach((node, i) => place(get(node.id), multiply(toHome, spots[i])));
    settle(group);
    return group;
  }

  /* ---- styles ---- */
  const kindOf = item => item.kind === 'ANIMATION' ? 'CUSTOM_ANIMATION' : item.kind;
  function pushStyle(item) {
    for (const rec of doc.nodes.values()) {
      if (isText(rec)) for (const style of [rec.base, ...rec.cs]) if (style.textStyleId === item.id || style.fillStyleId === item.id) useStyle(style, item);
      for (const [id, [field, from]] of Object.entries(styleField)) if (rec.f[id] === item.id && Object.hasOwn(rec.f, field)) rec.f[field] = clone(item.f[from]);
      if (isText(rec) && rec.cs.some(style => style.textStyleId === item.id)) settle(rec);
    }
  }
  function holderData(item, name) {
    const store = item.data || (item.data = {}), sharedStore = item.shared || (item.shared = {});
    return {
      getPluginData: key => store[key] || '', setPluginData: (key, value) => { write('setPluginData'); if (typeof value !== 'string') fail('setPluginData', 'Expected string'); if (Buffer.byteLength(key + value) > 100000) fail('setPluginData', 'The entry is larger than 100 kB'); if (value) store[key] = value; else delete store[key]; },
      getPluginDataKeys: () => Object.keys(store),
      getSharedPluginData: (space, key) => (sharedStore[space] || {})[key] || '',
      setSharedPluginData: (space, key, value) => {
        write('setSharedPluginData');
        if (space.length < 3) fail('setSharedPluginData', 'The namespace must have at least 3 characters');
        if (typeof value !== 'string') fail('setSharedPluginData', 'Expected string');
        sharedStore[space] = {...sharedStore[space], [key]: value};
        if (!value) delete sharedStore[space][key];
        if (!Object.keys(sharedStore[space]).length) delete sharedStore[space];
      },
      getSharedPluginDataKeys: space => Object.keys(sharedStore[space] || {}),
    }[name];
  }
  const DATA_METHODS = ['getPluginData', 'setPluginData', 'getPluginDataKeys', 'getSharedPluginData', 'setSharedPluginData', 'getSharedPluginDataKeys'];

  // Method tables per record; undo replaces the records and so the tables.
  const built = new WeakMap();
  /* A strict object over a record that may disappear and come back with undo. */
  function strict(kind, id, store, read, assign, methods) {
    const live = where => store().get(id) || fail(where, `The ${kind} with id "${id}" does not exist`);
    const label = item => kind === 'node' ? item.type : kind === 'style' ? `${item.kind} style` : item.parent ? 'extended collection' : kind;
    const build = item => { if (!built.has(item)) built.set(item, methods(item)); return built.get(item); };
    return new Proxy({}, {
      get(_, name) {
        if (typeof name === 'symbol') return undefined;
        if (name === 'id') return id;
        if (name === 'removed') return !store().has(id);
        if (name === 'toJSON') return () => ({fake: kind, id});
        if (name === 'then') return undefined;
        const item = live(`get_${name}`);
        if (DATA_METHODS.includes(name)) return recorded(label(item), name, holderData(item, name));
        if (build(item)[name]) return recorded(label(item), name, build(item)[name]);
        const value = read(item, name);
        return typeof value === 'object' && value !== null && !isHandle(value) ? freeze(value) : value;
      },
      set(_, name, value) {
        const item = live(`set_${String(name)}`);
        assign(item, name, value);
        note(label(item), name);
        return true;
      },
      has(_, name) { return ['id', 'removed'].includes(name) || (store().has(id) && (!!build(live('has'))[name] || read(live('has'), name) !== undefined)); },
      deleteProperty() { return fail('delete', 'not possible'); },
    });
  }
  const handles = new WeakSet();
  const isHandle = value => handles.has(value) || Array.isArray(value) && value.some(item => handles.has(item));
  const keep = proxy => { handles.add(proxy); return proxy; };

  // web_design.js compares nodes with === and sets the older names of the sizing fields. Figma takes both; design ops does without.
  const known = options.webImport ? new Map() : null;
  const OLDER = {primaryAxisSizingMode: 'H', counterAxisSizingMode: 'V'};
  function handle(id) {
    if (!known) return newHandle(id);
    if (!known.has(id)) known.set(id, newHandle(id));
    return known.get(id);
  }
  function newHandle(id) {
    return keep(strict('node', id, () => doc.nodes, (rec, name) => {
      if (name === 'type') return rec.type;
      if (name === 'name') return rec.name;
      if (name === 'parent') return rec.parent ? handle(rec.parent) : null;
      if (name === 'children') { if (!canHold(rec)) return undefined; if (rec.type !== 'DOCUMENT') loaded(rec, 'get_children'); return Object.freeze(rec.children.map(handle)); }
      if (readOnly[name]) return rec.type === 'PAGE' && !['explicitVariableModes', 'isPageDivider', 'boundVariables'].includes(name) ? undefined : readOnly[name](rec);
      if (rec.type === 'PAGE' && name === 'selection') return Object.freeze((session.selection.get(rec.id) || []).map(handle));
      if (rec.type === 'PAGE' && name === 'selectedTextRange') return session.range;
      if (/StyleId$/.test(name)) return isText(rec) && ['textStyleId', 'fillStyleId'].includes(name) ? readField(rec, name) : rec.f[name];
      if (!has(rec.type, name) || ['bind', 'modes', 'gridCell'].includes(name) || props[name].value === 'styleRef') return undefined;
      return getters[name] ? getters[name](rec) : readField(rec, name);
    }, (rec, name, value) => {
      if (options.webImport && Object.hasOwn(OLDER, name)) {
        const across = rec.f.layoutMode === 'VERTICAL' ? {H: 'V', V: 'H'}[OLDER[name]] : OLDER[name];
        return setSizing(rec, across, value === 'AUTO' ? 'HUG' : 'FIXED');
      }
      const known = (has(rec.type, name) && !['bind', 'modes', 'gridCell', 'width', 'height'].includes(name) && props[name].value !== 'styleRef')
        || (/StyleId$/.test(name) && readField(rec, name) !== undefined) || (rec.type === 'PAGE' && ['selection', 'selectedTextRange'].includes(name));
      if (!known) throw TypeError(`Cannot add property ${String(name)}, object is not extensible (${rec.type})`);
      writeField(rec, name, value);
    }, rec => methodsOf(rec)));
  }

  function setVariable(rec, field, variable) {
    write('setBoundVariable');
    if (typeof variable === 'string') fail('setBoundVariable', 'Cannot call with documentAccess: dynamic-page. Pass a Variable instead of an id.');
    const item = variable && (doc.variables.get(variable.id) || fail('setBoundVariable', 'The variable does not exist'));
    needInside(rec, 'setBoundVariable');
    const inNode = CONTRACT.bindable.node.includes(field), inText = CONTRACT.bindable.text.includes(field) && isText(rec);
    if (!inText && !(inNode && (field === 'characters' ? isText(rec) : has(rec.type, field)))) fail('setBoundVariable', `Field ${field} cannot be bound on ${rec.type}`);
    if (inText) {
      needText(rec, 'setBoundVariable');
      if (item && field === 'fontFamily' && !fonts.filter(font => font.family === resolve(item.id)).every(font => loadedFonts.has(fontKey(font)))) fail('setBoundVariable', 'unloaded font family');
      [rec.base, ...rec.cs].forEach(style => bindChar(style, field, item));
      settle(rec);
      return;
    }
    const names = field === 'cornerRadius' && has(rec.type, 'topLeftRadius') ? CORNERS : field === 'strokeWeight' && has(rec.type, 'strokeTopWeight') ? SIDES : [field];
    if (item) {
      const wanted = field === 'characters' ? 'STRING' : field === 'visible' ? 'BOOLEAN' : 'FLOAT';
      if (item.type !== wanted) fail('setBoundVariable', `Variable type ${item.type} does not fit ${field}`);
      const value = resolve(item.id);
      if (field === 'characters') { needText(rec, 'setBoundVariable'); setters.characters(rec, String(value)); }
      else if (field === 'width' || field === 'height') {
        // An axis that hugs or fills keeps its size, as in Figma 126.12; the binding is noted all the same.
        if (!(value >= 0.01)) fail('setBoundVariable', `Expected value >= 0.01, received ${value}`);
        const {w, h} = box(rec), axis = field === 'width' ? 'H' : 'V';
        if (!has(rec.type, 'layoutSizingHorizontal') || sizing(rec, axis) === 'FIXED') size(rec, axis === 'H' ? value : w, axis === 'V' ? value : h);
        finish(rec, field);
      }
      else writeField(rec, field, value);
    }
    names.forEach(name => { if (item) rec.bound[name] = item.id; else delete rec.bound[name]; });
    mark(rec, 'boundVariables');
  }
  function bindChar(style, field, item) {
    if (!item) { delete style.boundVariables[field]; return; }
    const value = resolve(item.id), id = style.textStyleId;
    if (field === 'fontFamily') setChar(style, 'fontName', {family: value, style: 'Regular'});
    else if (field === 'lineHeight' || field === 'letterSpacing') setChar(style, field, {unit: 'PIXELS', value});
    else if (Object.hasOwn(CHAR_DEFAULTS, field)) setChar(style, field, value);
    style.boundVariables[field] = {type: 'VARIABLE_ALIAS', id: item.id};
    if (id) style.textStyleId = '';
  }

  function methodsOf(rec) {
    const self = {
      remove() {
        write('remove');
        if (sealed(rec)) fail('remove', 'Removing this node is not allowed');
        if (rec.type === 'PAGE' && (rec.id === session.page.id || root.children.length === 1)) fail('remove', 'Cannot remove the current page');
        drop(rec);
      },
    };
    if (rec.type === 'DOCUMENT' || canHold(rec)) {
      self.appendChild = child => insert(rec, rec.children.length, get(child.id, 'appendChild'), 'appendChild');
      self.insertChild = (index, child) => insert(rec, index, get(child.id, 'insertChild'), 'insertChild');
      const search = visit => { calls.finds += 1; loaded(rec, 'findAll'); under(rec, visit); };
      self.findAll = test => { const found = []; search(child => { const node = handle(child.id); if (!test || test(node)) found.push(node); }); return found; };
      self.findOne = test => self.findAll(test)[0] || null;
      self.findAllWithCriteria = ({types, pluginData}) => {
        const odd = (types || []).find(type => ['TEXT_PATH', 'TRANSFORM_GROUP', 'INTERACTIVE_SLIDE_ELEMENT', 'SLIDE_ROW', 'SLIDE_GRID'].includes(type));
        if (odd) fail('findAllWithCriteria', `Property "criteria" failed validation: Invalid option ${odd}`);
        const found = [];
        search(child => { if ((!types || types.includes(child.type)) && (!pluginData || (pluginData.keys || []).some(key => child.data[key]))) found.push(handle(child.id)); });
        return found;
      };
    }
    if (rec.type === 'DOCUMENT') return self;
    self.clone = () => {
      write('clone');
      const ids = new Map(), copy = copyTree(rec, id => {
        const outer = [...ids].find(([old]) => id.startsWith('I' + old.replace(/^I/, '') + ';'));
        const next = outer ? 'I' + outer[1].replace(/^I/, '') + id.slice(('I' + outer[0].replace(/^I/, '')).length) : newId();
        ids.set(id, next);
        return next;
      });
      if (copy.type === 'SLOT') copy.type = 'FRAME';
      if (copy.key) copy.key = Buffer.from(copy.id.padEnd(20, '.')).toString('hex').slice(0, 40);
      if (rec.type === 'PAGE') { link(copy, root); return handle(copy.id); }
      copy.m = clone(box(rec).m);
      link(copy, session.page);
      return handle(copy.id);
    };
    if (rec.type === 'PAGE') return Object.assign(self, {async loadAsync() { if (fake.breakPages) fail('loadAsync', 'the page could not be loaded'); loadedPages.add(rec.id); }, ...modeMethods(rec), async exportAsync(settings) { return bytesOf(rec, settings); }, ...devMethods(rec)});
    Object.assign(self, modeMethods(rec), devMethods(rec), {
      setBoundVariable: (field, variable) => setVariable(rec, field, variable),
      async exportAsync(settings) { return bytesOf(rec, settings); },
      applyManualKeyframeTrack(field, track) {
        write('applyManualKeyframeTrack');
        if (!track.keyframes.length) fail('applyManualKeyframeTrack', 'needs a keyframe');
        checkAliases(track, 'applyManualKeyframeTrack');
        if (field.type === 'PROPERTY' && field.name.startsWith('TRANSFORM_3D_') && (rec.f.transform3d || {}).type !== 'FIXED_ORDER') fail('applyManualKeyframeTrack', 'needs a FIXED_ORDER transform');
        const row = {id: track.id || `track:${nextId++}`, baseValue: clone(track.baseValue || track.keyframes[0].value), keyframes: track.keyframes.map(frame => ({id: frame.id || `frame:${nextId++}`, easing: {type: 'LINEAR'}, ...clone(frame)}))};
        rec.tracks = rec.tracks || {};
        if (field.type === 'PROPERTY') rec.tracks[field.name] = row;
        else {
          if (!(rec.f[field.collection] || [])[field.index]) fail('applyManualKeyframeTrack', `No ${field.collection}[${field.index}]`);
          const list = rec.tracks[field.collection] || (rec.tracks[field.collection] = {});
          if (field.field) list[field.index] = {...list[field.index], [field.field]: row};
          else if (field.propertyId) list[field.index] = {properties: {...(list[field.index] || {}).properties, [field.propertyId]: row}};
          else list[field.index] = row;
        }
      },
      removeManualKeyframeTrack(field) {
        write('removeManualKeyframeTrack');
        const all = rec.tracks || {};
        if (field.type === 'PROPERTY') { if (!all[field.name]) fail('removeManualKeyframeTrack', 'no such track'); delete all[field.name]; }
        else {
          const list = all[field.collection] || {}, row = list[field.index];
          if (field.field && row) { delete row[field.field]; if (!Object.keys(row).length) delete list[field.index]; }
          else if (field.propertyId && row) { delete row.properties[field.propertyId]; if (!Object.keys(row.properties).length) delete list[field.index]; }
          else delete list[field.index];
          if (!Object.keys(list).length) delete all[field.collection];
        }
        if (!Object.keys(all).length) { delete rec.tracks; if (!(rec.anims || []).length) delete rec.duration; }
      },
      applyAnimationStyle(styleId, config = {}) {
        write('applyAnimationStyle');
        const own = doc.styles.get(styleId), figmaStyle = shipped.find(item => item.styleId === styleId);
        if (!own && !figmaStyle) fail('applyAnimationStyle', `Unknown animation style ${styleId}`);
        if (own && (config.type !== 'CUSTOM' || config.duration !== undefined)) fail('applyAnimationStyle', 'A custom style takes {type: "CUSTOM", timelineOffset}');
        const id = `applied:${nextId++}`;
        rec.anims = [...(rec.anims || []), {id, styleId, name: own ? own.name : figmaStyle.name, type: own ? 'CUSTOM' : 'FIGMA', ...clone(config)}];
        return id;
      },
      removeAnimationStyle(id) { write('removeAnimationStyle'); if (!(rec.anims || []).some(item => item.id === id)) fail('removeAnimationStyle', 'no such style'); rec.anims = rec.anims.filter(item => item.id !== id); if (!rec.anims.length) { delete rec.anims; if (!rec.tracks) delete rec.duration; } },
      setTimelineDuration(id, duration) { write('setTimelineDuration'); if (id !== `timeline:${rec.id}` || !readOnly.timelines(rec).length) fail('setTimelineDuration', 'no such timeline'); if (duration === 1) delete rec.duration; else rec.duration = duration; },
    });
    const resize = (w, h, keepChildren) => {
      write('resize');
      if (!(w >= 0.01) || !(rec.type === 'LINE' ? h === 0 : h >= 0.01)) fail('resize', `Expected value >= 0.01, received ${w} x ${h}`);
      if (rec.type === 'TEXT') { needText(rec, 'resize'); rec.f.textAutoResize = 'NONE'; }
      if (flows(rec)) { rec.f.primaryAxisSizingMode = 'FIXED'; rec.f.counterAxisSizingMode = 'FIXED'; }
      if (flows(parentOf(rec)) && rec.f.layoutPositioning !== 'ABSOLUTE') { rec.f.layoutGrow = 0; if (rec.f.layoutAlign === 'STRETCH') rec.f.layoutAlign = 'INHERIT'; delete rec.fill; }
      delete rec.bound.width; delete rec.bound.height;
      if (keepChildren && !flows(rec)) { rec.w = w; rec.h = h; } else size(rec, w, h);
      if (rec.type === 'VECTOR' && rec.network.vertices.length) {
        const xs = rec.network.vertices.map(at => at.x), ys = rec.network.vertices.map(at => at.y), sx = rec.w / (Math.max(...xs) - Math.min(...xs) || rec.w), sy = rec.h / (Math.max(...ys) - Math.min(...ys) || rec.h);
        rec.network.vertices.forEach(at => { at.x *= sx; at.y *= sy; });
      }
      finish(rec, 'width');
    };
    if (rec.type !== 'COMPONENT_SET') self.resize = (w, h) => resize(w, h, false);
    self.resizeWithoutConstraints = (w, h) => resize(w, h, true);
    if (rec.type !== 'SECTION') {
      self.rescale = scale => {
        write('rescale');
        if (!(scale >= 0.01)) fail('rescale', 'Expected value >= 0.01');
        const texts = [rec]; under(rec, child => texts.push(child));
        texts.filter(isText).forEach(item => needText(item, 'rescale'));
        const m = box(rec).m, grow = item => {
          item.w *= scale; item.h *= scale;
          for (const name of [...CORNERS, ...SIDES, 'cornerRadius', 'strokeWeight', 'itemSpacing', 'paddingTop', 'paddingRight', 'paddingBottom', 'paddingLeft']) if (typeof item.f[name] === 'number') item.f[name] *= scale;
          if (isText(item)) [item.base, ...item.cs].forEach(style => { style.fontSize *= scale; });
          if (item.network) item.network.vertices.forEach(at => { at.x *= scale; at.y *= scale; });
          kids(item).forEach(child => { child.m = clone(child.m); child.m[0][2] *= scale; child.m[1][2] *= scale; grow(child); });
        };
        grow(rec);
        if (GROUPS.includes(rec.type)) place(rec, m);
        finish(rec, 'scale');
      };
    }
    if (readOnly.targetAspectRatio(rec) !== undefined) {
      self.lockAspectRatio = () => { write('lockAspectRatio'); rec.aspect = {x: box(rec).w, y: box(rec).h}; };
      self.unlockAspectRatio = () => { write('unlockAspectRatio'); delete rec.aspect; };
    }
    if (has(rec.type, 'gridCell')) {
      self.setGridChildPosition = (row, column) => {
        write('setGridChildPosition');
        const parentRec = parentOf(rec);
        if (!flows(parentRec) || parentRec.f.layoutMode !== 'GRID') fail('setGridChildPosition', 'needs a grid parent');
        if (parentRec.f.gridItemsPositioning === 'ROW_AUTO_FLOW') fail('setGridChildPosition', 'The grid places its children itself (ROW_AUTO_FLOW)');
        checkCells(rec, [row, column], [rec.f.gridRowSpan, rec.f.gridColumnSpan], 'setGridChildPosition');
        rec.cell = [row, column];
        finish(rec, 'gridCell');
      };
    }
    if (rec.f.gridRowSizes) {
      const reorder = (field, cellIndex, {fromIndices, insertionIndex}) => {
        write('reorderTracks');
        if (rec.f.layoutMode !== 'GRID') fail('reorderTracks', 'needs a grid');
        const order = rec.f[field].map((_, index) => index);
        if (fromIndices.some(index => order[index] === undefined) || insertionIndex < 0 || insertionIndex > order.length) fail('reorderTracks', 'index out of bounds');
        const next = [...order.slice(0, insertionIndex).filter(index => !fromIndices.includes(index)), ...fromIndices, ...order.slice(insertionIndex).filter(index => !fromIndices.includes(index))];
        rec.f[field] = next.map(index => rec.f[field][index]);
        kids(rec).forEach(child => { if (child.cell) child.cell[cellIndex] = next.indexOf(child.cell[cellIndex]); });
        settle(rec);
        return next.map((from, to) => ({from, to}));
      };
      self.reorderRows = value => reorder('gridRowSizes', 0, value);
      self.reorderColumns = value => reorder('gridColumnSizes', 1, value);
    }
    const setStyleId = (idField, kind) => async styleId => {
      write(`set_${idField}`);
      const item = styleId === '' ? null : doc.styles.get(styleId);
      if (styleId !== '' && (!item || item.kind !== kind)) fail(`set_${idField}`, `Style ${styleId} does not exist or has the wrong type`);
      if (isText(rec) && ['textStyleId', 'fillStyleId'].includes(idField)) {
        if (idField === 'textStyleId') { needText(rec, `set_${idField}`); if (item) needFont(item.f.fontName, `set_${idField}`); }
        [rec.base, ...rec.cs].forEach(style => { if (item) useStyle(style, item); else style[idField] = ''; });
      } else { const [field, from] = styleField[idField]; if (item) rec.f[field] = clone(item.f[from]); rec.f[idField] = styleId; }
      finish(rec, idField);
    };
    for (const [prop, spec] of Object.entries(props)) if (spec.value === 'styleRef' && has(rec.type, prop)) self[spec.setter] = setStyleId(spec.reads, spec.style);
    if (has(rec.type, 'fills')) self.setFillsAsync = async value => { write('setFillsAsync'); charsOrField(rec, 'fills', paintsIn(value, 'setFillsAsync', true, isText(rec) ? rec.base.fills : rec.f.fills)); if (!isText(rec)) rec.f.fillStyleId = ''; mark(rec, 'fills'); };
    if (has(rec.type, 'strokes')) self.setStrokesAsync = async value => { write('setStrokesAsync'); rec.f.strokes = paintsIn(value, 'setStrokesAsync', true, rec.f.strokes); rec.f.strokeStyleId = ''; mark(rec, 'strokes'); };
    if (has(rec.type, 'reactions')) self.setReactionsAsync = async value => { write('setReactionsAsync'); rec.f.reactions = reactionsIn(value, 'setReactionsAsync'); mark(rec, 'reactions'); };
    if (rec.type === 'VECTOR') self.setVectorNetworkAsync = async value => { write('setVectorNetworkAsync'); network(rec, value); settle(rec); };
    if (has(rec.type, 'strokeCap')) {
      self.outlineStroke = () => {
        write('outlineStroke');
        if (!rec.f.strokes.length) return null;
        const vector = make('VECTOR', rec.name + ' (Stroke)');
        Object.assign(vector, {w: box(rec).w, h: box(rec).h, m: clone(absolute(rec))});
        vector.f.fills = clone(rec.f.strokes);
        link(vector, session.page);
        return handle(vector.id);
      };
    }
    if (isText(rec)) Object.assign(self, textMethods(rec));
    if (rec.defs) Object.assign(self, componentMethods(rec));
    if (rec.type === 'INSTANCE') Object.assign(self, instanceMethods(rec));
    if (rec.type === 'SLOT') self.resetSlot = () => { write('resetSlot'); if (!rec.id.startsWith('I')) fail('resetSlot', 'only in an instance'); [...rec.children].forEach(id => forget(get(id))); const source = get(rec.id.split(';').pop()); rec.children = kids(source).map(child => { const copy = copyTree(child, id => `${rec.id};${id.replace(/^I/, '')}`); copy.parent = rec.id; return copy.id; }); rec.over = []; settle(rec); };
    return self;
  }

  function modeMethods(rec) {
    const check = (collection, where) => { if (typeof collection === 'string') fail(where, 'Cannot call with documentAccess: dynamic-page. Pass a collection instead of an id.'); return doc.collections.get(collection.id) || fail(where, 'The collection does not exist'); };
    return {
      setExplicitVariableModeForCollection(collection, modeId) { write('setExplicitVariableModeForCollection'); if (rec.type !== 'PAGE') needInside(rec, 'setExplicitVariableModeForCollection'); if (!check(collection, 'setExplicitVariableModeForCollection').modes.some(mode => mode.modeId === modeId)) fail('setExplicitVariableModeForCollection', 'The mode does not exist'); rec.modes[collection.id] = modeId; },
      clearExplicitVariableModeForCollection(collection) { write('clearExplicitVariableModeForCollection'); check(collection, 'clearExplicitVariableModeForCollection'); delete rec.modes[collection.id]; },
    };
  }
  function devMethods(rec) {
    return {
      async getDevResourcesAsync() { return rec.dev.map(row => ({...row, nodeId: rec.id})); },
      async addDevResourceAsync(url, name) { write('addDevResourceAsync'); if (rec.dev.some(row => row.url === url)) fail('addDevResourceAsync', 'exists'); rec.dev.push({url, name: name || url}); },
      async editDevResourceAsync(url, value) { write('editDevResourceAsync'); Object.assign(rec.dev.find(row => row.url === url) || fail('editDevResourceAsync', 'missing'), value); },
      async deleteDevResourceAsync(url) { write('deleteDevResourceAsync'); if (!rec.dev.some(row => row.url === url)) fail('deleteDevResourceAsync', 'missing'); rec.dev = rec.dev.filter(row => row.url !== url); },
    };
  }

  function textMethods(rec) {
    const readable = field => Object.hasOwn(CHAR_DEFAULTS, field) && (rec.type === 'TEXT' || has(rec.type, field) || ['textStyleId', 'fillStyleId', 'boundVariables', 'openTypeFeatures'].includes(field));
    const self = {
      getStyledTextSegments(fields, start = 0, end = rec.chars.length) {
        for (const field of fields) if (field !== 'fontWeight' && !readable(field)) fail('getStyledTextSegments', `Invalid field ${field}`);
        const rows = [];
        for (let index = start; index < end; index += 1) {
          const values = Object.fromEntries(fields.map(field => [field, field === 'fontWeight' ? 400 : clone(underlined(rec.cs[index])[field])])), last = rows.at(-1);
          if (last && same(last.values, values)) { last.end = index + 1; continue; }
          rows.push({start: index, end: index + 1, values});
        }
        return rows.map(row => ({characters: rec.chars.slice(row.start, row.end), start: row.start, end: row.end, ...row.values}));
      },
      getRangeAllFontNames(start, end) { checkRange(rec, start, end, 'getRangeAllFontNames'); return [...new Map(rec.cs.slice(start, end).map(style => [fontKey(style.fontName), clone(style.fontName)])).values()]; },
      getRangeBoundVariable(start, end, field) {
        checkRange(rec, start, end, 'getRangeBoundVariable');
        const found = rec.cs.slice(start, end).map(style => style.boundVariables[field] || null);
        return found.every(item => same(item, found[0])) ? clone(found[0]) : mixed;
      },
      insertCharacters(start, text, side = 'BEFORE') {
        write('insertCharacters'); needText(rec, 'insertCharacters');
        if (start < 0 || start > rec.chars.length) fail('insertCharacters', 'position out of range');
        const from = side === 'BEFORE' ? (start > 0 ? start - 1 : 0) : Math.min(start, Math.max(0, rec.chars.length - 1)), style = styleRow(rec, from);
        rec.cs.splice(start, 0, ...Array.from({length: text.length}, () => clone(style)));
        rec.chars = rec.chars.slice(0, start) + text + rec.chars.slice(start);
        delete rec.bound.characters;
        textChanged(rec);
      },
      deleteCharacters(start, end) { write('deleteCharacters'); needText(rec, 'deleteCharacters'); checkRange(rec, start, end, 'deleteCharacters'); if (end - start === rec.chars.length) rec.base = clone(rec.cs[0]); rec.cs.splice(start, end - start); rec.chars = rec.chars.slice(0, start) + rec.chars.slice(end); delete rec.bound.characters; textChanged(rec); },
      ...Object.fromEntries((options.webImport ? ['fontName', 'fontSize', 'lineHeight', 'letterSpacing', 'fills'] : []).map(field => [`getRange${field[0].toUpperCase()}${field.slice(1)}`,
        (start, end) => { const runs = self.getStyledTextSegments([field], start, end); return runs.length === 1 ? runs[0][field] : mixed; }])),
      setRangeBoundVariable(start, end, field, variable) {
        write('setRangeBoundVariable'); needText(rec, 'setRangeBoundVariable'); checkRange(rec, start, end, 'setRangeBoundVariable');
        if (!CONTRACT.bindable.text.includes(field)) fail('setRangeBoundVariable', `Field ${field} cannot be bound`);
        const item = variable && doc.variables.get(variable.id);
        rec.cs.slice(start, end).forEach(style => bindChar(style, field, item));
        finish(rec, field);
      },
    };
    for (const [prop, setter] of Object.entries(CONTRACT.textRangeProps)) {
      if (prop === 'bind') continue;
      if (prop === 'textStyle' || prop === 'fillStyle') {
        self[setter] = async (start, end, styleId) => {
          write(setter); checkRange(rec, start, end, setter);
          const item = styleId ? doc.styles.get(styleId) || fail(setter, 'The style does not exist') : null;
          if (prop === 'textStyle') { needText(rec, setter); if (item) needFont(item.f.fontName, setter); }
          rec.cs.slice(start, end).forEach(style => { if (item) useStyle(style, item); else style[prop + 'Id'] = ''; });
          finish(rec, prop + 'Id');
        };
      } else if (readable(prop)) {
        self[setter] = (start, end, value) => {
          write(setter); checkRange(rec, start, end, setter);
          if (value === undefined) fail(setter, 'Required value missing');
          if (prop !== 'fills' && prop !== 'hyperlink') needText(rec, setter);
          if (prop === 'fontName') needFont(value, setter);
          const next = prop === 'fills' ? paintsIn(value, setter) : value;
          rec.cs.slice(start, end).forEach(style => setChar(style, prop, next));
          finish(rec, prop);
        };
      }
    }
    return self;
  }

  function componentMethods(rec) {
    const known = (key, where) => { if (defsOwner(rec) !== rec) fail(where, 'Can only change component properties of a component set or non-variant component'); return key === null || Object.hasOwn(definitions(rec), key) || fail(where, `Component property ${key} does not exist`); };
    const add = (name, type, defaultValue, settings, where) => {
      const alias = defaultValue && defaultValue.type === 'VARIABLE_ALIAS';
      if (alias) checkAliases(defaultValue, where);
      if (type === 'INSTANCE_SWAP' && !alias && !doc.nodes.has(defaultValue)) fail(where, 'The default must be the id of a component');
      if (type === 'BOOLEAN' && !alias && typeof defaultValue !== 'boolean') fail(where, 'Expected boolean');
      if (type === 'TEXT' && !alias && typeof defaultValue !== 'string') fail(where, 'Expected string');
      if (type === 'SLOT' && defaultValue !== '') fail(where, 'A slot has no default');
      const key = `${name}#${nextId++}:0`;
      rec.defs[key] = {type, defaultValue: alias ? resolve(defaultValue.id) : defaultValue, ...clone(settings || {}), ...(alias ? {boundVariables: {defaultValue: clone(defaultValue)}} : {})};
      return key;
    };
    const rename = (from, to) => { under(rec, child => { const refs = child.f.componentPropertyReferences; if (!refs) return; for (const field of Object.keys(refs)) if (refs[field] === from) { if (to) refs[field] = to; else delete refs[field]; } if (!Object.keys(refs).length) child.f.componentPropertyReferences = null; }); };
    const self = {
      addComponentProperty(name, type, defaultValue, settings) {
        write('addComponentProperty'); known(null, 'addComponentProperty');
        if (type !== 'VARIANT') return add(name, type, defaultValue, settings, 'addComponentProperty');
        if (rec.type !== 'COMPONENT_SET') fail('addComponentProperty', 'VARIANT needs a component set');
        kids(rec).forEach(child => { child.name += `, ${name}=${defaultValue}`; });
        return name;
      },
      editComponentProperty(key, value) {
        write('editComponentProperty'); known(key, 'editComponentProperty');
        const item = definitions(rec)[key];
        if (item.type === 'VARIANT') { kids(rec).forEach(child => { child.name = child.name.split(',').map(part => part.trim().replace(new RegExp(`^${key}=`), `${value.name || key}=`)).join(', '); }); return value.name || key; }
        const next = value.name ? `${value.name}#${key.split('#').pop()}` : key, {name: _, ...rest} = value;
        rec.defs = Object.fromEntries(Object.entries(rec.defs).map(([old, row]) => old === key ? [next, {...row, ...clone(rest)}] : [old, row]));
        if (next !== key) rename(key, next);
        if (item.type === 'TEXT' && rest.defaultValue !== undefined) under(rec, child => { if ((child.f.componentPropertyReferences || {}).characters === next) setters.characters(child, rest.defaultValue); });
        return next;
      },
      /* Figma commits this change and a new slot by itself. */
      deleteComponentProperty(key) { write('deleteComponentProperty'); known(key, 'deleteComponentProperty'); if (!rec.defs[key]) fail('deleteComponentProperty', 'A variant property cannot be deleted'); delete rec.defs[key]; rename(key, null); keepStep(); },
    };
    if (rec.type === 'COMPONENT') {
      self.createInstance = () => { write('createInstance'); return handle(instantiate(rec).id); };
      self.getInstancesAsync = async () => [...doc.nodes.values()].filter(item => item.type === 'INSTANCE' && item.main === rec.id).map(item => handle(item.id));
      self.createSlot = () => { write('createSlot'); known(null, 'createSlot'); const slot = make('SLOT', 'Slot'); link(slot, rec); add('Slot', 'SLOT', '', null, 'createSlot'); settle(slot); keepStep(); return handle(slot.id); };
    }
    return self;
  }

  function instanceMethods(rec) {
    const reset = () => { write('removeOverrides'); rec.values = {}; const component = get(rec.main); rec.f = {...rec.f, ...clone(Object.fromEntries(Object.entries(component.f).filter(([name]) => Object.hasOwn(rec.f, name) && !['componentPropertyReferences', 'reactions'].includes(name))))}; rec.w = component.w; rec.h = component.h; fill(rec, component); };
    return {
      async getMainComponentAsync() { return handle(rec.main); },
      swapComponent(node) { write('swapComponent'); const component = get(node.id, 'swapComponent'); if (component.type !== 'COMPONENT') fail('swapComponent', 'Expected a component'); const old = instanceProps(rec); rec.values = {}; rec.main = component.id; const now = instanceProps(rec); for (const [key, item] of Object.entries(old)) if (now[key] && now[key].type === item.type && item.type !== 'VARIANT') rec.values[key] = item.value; rec.w = component.w; rec.h = component.h; fill(rec, component); },
      setProperties(values) {
        write('setProperties');
        const all = instanceProps(rec);
        for (const [key, value] of Object.entries(values)) {
          if (!all[key]) fail('setProperties', `Could not find a component property with name: '${key}'`);
          if (all[key].type === 'SLOT') fail('setProperties', 'A slot property cannot be set');
          checkAliases(value, 'setProperties');
        }
        under(rec, child => { if (isText(child) && Object.keys(values).some(key => (child.f.componentPropertyReferences || {}).characters === key)) needText(child, 'setProperties'); });
        const variants = Object.entries(values).filter(([key]) => all[key].type === 'VARIANT');
        if (variants.length) {
          const owner = defsOwner(get(rec.main)), wanted = {...variantOf(get(rec.main)), ...Object.fromEntries(variants)};
          const next = kids(owner).find(child => same(Object.entries(variantOf(child)).sort(), Object.entries(wanted).sort()));
          if (!next) fail('setProperties', 'Unable to find a variant with those property values');
          Object.assign(rec, {w: next.w, h: next.h});
          fill(rec, next);
        }
        for (const [key, value] of Object.entries(values)) {
          if (all[key].type === 'VARIANT') continue;
          /* Figma builds the part again when it is set to the component it already shows: its colours and its name go. */
          if (all[key].type === 'INSTANCE_SWAP' && value === all[key].value) under(rec, child => { if ((child.f.componentPropertyReferences || {}).mainComponent === key) { fill(child, get(value)); child.name = get(value).name; } });
          if (value === definitions(defsOwner(get(rec.main)))[key].defaultValue) delete rec.values[key]; else rec.values[key] = clone(value);
        }
        applyValues(rec);
      },
      detachInstance() { write('detachInstance'); return handle(detach(rec).id); },
      removeOverrides: reset, resetOverrides: reset,
    };
  }

  /* The REST shape of a layer: every field that a person can set, and where the layer is drawn. */
  function restOf(rec) {
    const {parent: _, children: __, w: ___, h: ____, m, turn, data, shared, f, bound, modes, values, base: _____, ...rest} = rec;
    return {...clone(rest), ...clone(f), boundVariables: clone(bound), explicitVariableModes: clone(modes), componentProperties: clone(values), type: rec.type === 'PAGE' ? 'CANVAS' : rec.type, rotation: angle(absolute(rec)), children: kids(rec).map(restOf),
      ...(rec.type === 'PAGE' ? {} : {absoluteBoundingBox: bounds(rec), layoutSizingHorizontal: sizing(rec, 'H'), layoutSizingVertical: sizing(rec, 'V')})};
  }

  function bytesOf(rec, settings = {}) {
    if (settings.format === 'JSON_REST_V1') { calls.states += 1; if (fake.breakState) fail('exportAsync', 'Failed to export node'); return {document: restOf(rec)}; }
    calls.exports += 1;
    if (rec.f.exportBroken || fake.breakExport) fail('exportAsync', 'Failed to export node. This node may not have any visible layers.');
    if (settings.format === 'SVG') return new TextEncoder().encode(`<svg width="${box(rec).w}" height="${box(rec).h}"/>`);
    if (['MP4', 'WEBM', 'GIF'].includes(settings.format)) {
      const animated = item => readOnly.timelines(item).length > 0 || kids(item).some(animated);
      if (rec.type !== 'FRAME' || parentOf(rec).type !== 'PAGE' || !animated(rec)) fail('exportAsync', 'Video export needs a top-level frame with animated content');
      calls.films.push(clone(settings));
      return new Uint8Array(fake.filmBytes || 64);
    }
    const scale = settings.constraint ? settings.constraint.value : 1, bytes = new Uint8Array(64), view = new DataView(bytes.buffer);
    bytes.set(settings.format === 'JPG' ? [0xff, 0xd8, 0xff] : settings.format === 'PDF' ? [0x25, 0x50, 0x44, 0x46] : [0x89, 0x50, 0x4e, 0x47, 13, 10, 26, 10, 0, 0, 0, 13, 0x49, 0x48, 0x44, 0x52]);
    if (!settings.format || settings.format === 'PNG') { view.setUint32(16, Math.round(box(rec).w * scale)); view.setUint32(20, Math.round(box(rec).h * scale)); }
    // The fake draws nothing. A test can say what the picture of a layer shows.
    if (fake.picture) bytes[40] = fake.picture(handle(rec.id));
    return bytes;
  }

  /* ---- style, collection, variable and category objects ---- */
  function styleHandle(id) {
    return keep(strict('style', id, () => doc.styles, (item, name) => {
      if (name === 'type') return kindOf(item);
      if (['name', 'remote', 'key'].includes(name)) return item[name];
      if (name === 'boundVariables') return item.kind === 'TEXT' ? clone(item.bound) : {};
      if (name === 'animationEntries') return item.kind === 'ANIMATION' ? clone(item.entries) : undefined;
      return CONTRACT.styleProps[name] && CONTRACT.styleProps[name].on.includes(item.kind) ? clone(item.f[name]) : undefined;
    }, (item, name, value) => {
      write(`set_${String(name)}`);
      const spec = CONTRACT.styleProps[name], where = `set_${String(name)}`;
      if (!spec || !spec.on.includes(item.kind)) throw TypeError(`Cannot add property ${String(name)}, object is not extensible (${kindOf(item)} style)`);
      if (item.remote) fail(where, 'Cannot write to a remote style');
      if (spec.value === 'enum' && !spec.enum.includes(value)) fail(where, `Invalid enum value ${value}`);
      if (item.kind === 'TEXT' && !['name', 'description', 'descriptionMarkdown', 'documentationLinks'].includes(name)) { needFont(item.f.fontName, where); if (name === 'fontName') needFont(value, where); }
      if (name === 'name') { item.name = value; return; }
      if (name === 'description') item.f.descriptionMarkdown = value;
      if (name === 'descriptionMarkdown') item.f.description = value.replace(/[*_`]/g, '');
      item.f[name] = name === 'paints' ? paintsIn(value, where, false, item.f.paints) : name === 'effects' ? effectsIn(value, where) : name === 'layoutGrids' ? gridsIn(value, where) : clone(name === 'fontName' ? withAxes(value) : value);
      if (item.kind === 'TEXT') for (const field of name === 'fontName' ? ['fontFamily', 'fontStyle', 'fontWeight'] : [name]) delete item.bound[field];
      pushStyle(item);
    }, item => ({
      remove() { write('remove'); for (const rec of doc.nodes.values()) { if (isText(rec)) [rec.base, ...rec.cs].forEach(style => { for (const name of ['textStyleId', 'fillStyleId']) if (style[name] === id) style[name] = ''; }); for (const name of Object.keys(styleField)) if (rec.f[name] === id) rec.f[name] = ''; } doc.styles.delete(id); doc.order[item.kind] = doc.order[item.kind].filter(other => other !== id); },
      ...(item.kind === 'TEXT' ? {setBoundVariable(field, variable) {
        write('setBoundVariable');
        if (!CONTRACT.bindable.text.includes(field)) fail('setBoundVariable', `Field ${field} cannot be bound`);
        needFont(item.f.fontName, 'setBoundVariable');
        if (!variable) { delete item.bound[field]; pushStyle(item); return; }
        const value = resolve(variable.id);
        if (field === 'fontFamily') item.f.fontName = {family: value, style: 'Regular'};
        else if (field === 'lineHeight' || field === 'letterSpacing') item.f[field] = {unit: 'PIXELS', value};
        else if (Object.hasOwn(item.f, field)) item.f[field] = value;
        item.bound[field] = {type: 'VARIABLE_ALIAS', id: variable.id};
        pushStyle(item);
      }} : {}),
      ...(item.kind === 'ANIMATION' ? {
        async addAnimationEntryAsync(styleId, values) { write('addAnimationEntryAsync'); const source = shipped.find(row => row.styleId === styleId) || fail('addAnimationEntryAsync', 'Unknown style'); const entry = {id: `entry:${nextId++}`, styleId, name: source.name, type: 'FIGMA', props: clone(values || {})}; item.entries.push(entry); return clone(entry); },
        removeAnimationEntry(entryId) { write('removeAnimationEntry'); if (!item.entries.some(row => row.id === entryId)) fail('removeAnimationEntry', 'missing'); item.entries = item.entries.filter(row => row.id !== entryId); },
      } : {}),
    })));
  }
  function newStyle(kind, fields = {}) {
    const id = `S:${String(nextId++).padStart(40, '0')},`;
    doc.styles.set(id, {id, kind, name: 'Style', remote: false, key: id.slice(2, 42), f: {description: '', descriptionMarkdown: '', documentationLinks: [], ...clone(STYLE_DEFAULTS[kind])}, bound: {}, entries: [], data: {}, shared: {}, ...fields});
    if (!fields.remote) doc.order[kind].push(id);
    return styleHandle(id);
  }

  /* Figma still answers for a removed variable or collection when asked by id; only the lists no longer have it. */
  const ghosts = new Map();
  const dropVariable = id => { const item = doc.variables.get(id); ghosts.set(id, {id, name: item.name, remote: false, variableCollectionId: item.collection, resolvedType: item.type, valuesByMode: clone(item.values), remove() {}}); doc.variables.delete(id); };
  function collectionHandle(id) {
    return keep(strict('collection', id, () => doc.collections, (item, name) => {
      if (name === 'variableIds') return [...doc.variables.values()].filter(row => row.collection === (item.parent || id)).map(row => row.id);
      if (name === 'defaultModeId') return item.modes[0].modeId;
      if (name === 'isExtension') return !!item.parent;
      if (name === 'parentVariableCollectionId') return item.parent;
      if (name === 'variableOverrides') return item.parent ? clone(item.overrides) : undefined;
      return ['name', 'hiddenFromPublishing', 'remote', 'key', 'modes'].includes(name) ? clone(item[name]) : undefined;
    }, (item, name, value) => { write(`set_${String(name)}`); if (!['name', 'hiddenFromPublishing'].includes(name)) throw TypeError(`Cannot add property ${String(name)}, object is not extensible (collection)`); if (item.remote) fail('set', 'remote'); item[name] = value; }, item => {
      const self = {
        remove() { write('remove'); for (const row of [...doc.variables.values()]) if (row.collection === id) dropVariable(row.id); ghosts.set(id, {id, name: item.name, remote: false, variableIds: [], modes: clone(item.modes), remove() {}}); doc.collections.delete(id); },
        removeMode(modeId) { write('removeMode'); if (item.modes.length === 1) fail('removeMode', 'Cannot remove the last mode'); if (!item.modes.some(mode => mode.modeId === modeId)) fail('removeMode', 'missing'); item.modes = item.modes.filter(mode => mode.modeId !== modeId); for (const row of doc.variables.values()) if (row.collection === id) delete row.values[modeId]; },
        renameMode(modeId, name) { write('renameMode'); (item.modes.find(mode => mode.modeId === modeId) || fail('renameMode', 'missing')).name = name; },
        extend(name) { write('extend'); return collectionHandle(newCollection(name, {parent: id, overrides: {}, modes: item.modes.map(mode => ({modeId: newId(), name: mode.name, parentModeId: mode.modeId}))}).id); },
      };
      if (!item.parent) self.addMode = name => { write('addMode'); if (item.modes.length >= fake.modeLimit) fail('addMode', `Limited to ${fake.modeLimit} modes only`); const mode = {modeId: newId(), name}; item.modes.push(mode); for (const row of doc.variables.values()) if (row.collection === id) row.values[mode.modeId] = clone(row.values[item.modes[0].modeId]); return mode.modeId; };
      else self.removeOverridesForVariable = variable => { write('removeOverridesForVariable'); delete item.overrides[variable.id]; };
      return self;
    }));
  }
  function newCollection(name, fields = {}) {
    const id = `VariableCollectionId:${newId()}`, item = {id, name, hiddenFromPublishing: false, remote: false, key: `ck${nextId}`, modes: [{modeId: newId(), name: 'Mode 1'}], data: {}, shared: {}, ...fields};
    doc.collections.set(id, item);
    return item;
  }

  const VALUE_KIND = {COLOR: value => typeof value === 'object', FLOAT: value => Number.isFinite(value), TIMING: value => Number.isFinite(value), STRING: value => typeof value === 'string', BOOLEAN: value => typeof value === 'boolean', EASING: value => typeof value === 'object'};
  function variableHandle(id) {
    return keep(strict('variable', id, () => doc.variables, (item, name) => name === 'resolvedType' ? item.type : name === 'variableCollectionId' ? item.collection : name === 'valuesByMode' ? clone(item.values)
      : ['name', 'description', 'hiddenFromPublishing', 'remote', 'key', 'scopes', 'codeSyntax'].includes(name) ? clone(item[name]) : undefined,
    (item, name, value) => { write(`set_${String(name)}`); if (!['name', 'description', 'hiddenFromPublishing', 'scopes'].includes(name)) throw TypeError(`Cannot add property ${String(name)}, object is not extensible (variable)`); if (item.remote) fail('set', 'remote'); if (name === 'name' && /[.{}]/.test(value)) fail('set_name', 'invalid variable name'); item[name] = clone(value); }, item => ({
      remove() { write('remove'); dropVariable(id); },
      setValueForMode(modeId, value) {
        write('setValueForMode');
        checkAliases(value, 'setValueForMode');
        for (const rec of doc.nodes.values()) if (isText(rec) && [rec.base, ...rec.cs].some(style => Object.values(style.boundVariables).some(alias => alias.id === id))) needText(rec, 'setValueForMode');
        if (value && value.type === 'VARIABLE_ALIAS' ? doc.variables.get(value.id).type !== item.type : !VALUE_KIND[item.type](value)) fail('setValueForMode', `Mismatched variable resolved type for ${item.type}`);
        const extended = [...doc.collections.values()].find(row => row.parent === item.collection && row.modes.some(mode => mode.modeId === modeId));
        if (extended) { extended.overrides[id] = {...extended.overrides[id], [modeId]: clone(value)}; return; }
        if (!doc.collections.get(item.collection).modes.some(mode => mode.modeId === modeId)) fail('setValueForMode', `Mode ${modeId} does not exist`);
        item.values[modeId] = item.type === 'COLOR' && value.r !== undefined ? {a: 1, ...clone(value)} : clone(value);
      },
      removeOverrideForMode(modeId) { write('removeOverrideForMode'); for (const row of doc.collections.values()) if (row.overrides && row.overrides[id]) { delete row.overrides[id][modeId]; if (!Object.keys(row.overrides[id]).length) delete row.overrides[id]; } },
      setVariableCodeSyntax(platform, value) { write('setVariableCodeSyntax'); if (!['WEB', 'ANDROID', 'iOS'].includes(platform)) fail('setVariableCodeSyntax', 'platform'); item.codeSyntax[platform] = value; },
      removeVariableCodeSyntax(platform) { write('removeVariableCodeSyntax'); delete item.codeSyntax[platform]; },
      resolveForConsumer() { return {value: clone(resolve(id)), resolvedType: item.type}; },
    })));
  }
  const EMPTY = {COLOR: {r: 1, g: 1, b: 1, a: 1}, FLOAT: 0, TIMING: 0, STRING: 'String value', BOOLEAN: false, EASING: {type: 'LINEAR'}};

  function categoryHandle(id) {
    return keep(strict('category', id, () => doc.categories, (item, name) => item[name], () => fail('set', 'read-only'), item => ({
      remove() { write('remove'); if (item.isPreset) fail('remove', 'preset'); doc.categories.delete(id); }, setLabel(value) { write('setLabel'); item.label = value; }, setColor(value) { write('setColor'); item.color = value; },
    })));
  }

  /* ---- figma ---- */
  const create = (type, name) => { write(`create${type}`); const rec = make(type, name); link(rec, session.page); return handle(rec.id); };
  const aliasOf = variable => ({type: 'VARIABLE_ALIAS', id: variable.id});
  const variables = {
    async getVariableByIdAsync(id) { return doc.variables.has(id) ? variableHandle(id) : ghosts.get(id) || null; },
    async getVariableCollectionByIdAsync(id) { return doc.collections.has(id) ? collectionHandle(id) : ghosts.get(id) || null; },
    async getLocalVariablesAsync() { calls.loads += 1; return [...doc.variables.values()].filter(item => !item.remote).map(item => variableHandle(item.id)); },
    async getLocalVariableCollectionsAsync() { return [...doc.collections.values()].filter(item => !item.remote).map(item => collectionHandle(item.id)); },
    createVariableCollection(name) { write('createVariableCollection'); return collectionHandle(newCollection(name).id); },
    async extendLibraryCollectionByKeyAsync(key, name) { write('extendLibraryCollectionByKeyAsync'); const source = [...doc.collections.values()].find(item => item.key === key) || fail('extendLibraryCollectionByKeyAsync', 'missing'); return collectionHandle(source.id).extend(name); },
    createVariable(name, collection, type) {
      write('createVariable');
      if (typeof collection === 'string') fail('createVariable', 'Cannot call with documentAccess: dynamic-page. Pass the collection node instead.');
      if (/[.{}]/.test(name)) fail('createVariable', 'invalid variable name');
      if ([...doc.variables.values()].some(item => item.collection === collection.id && item.name === name)) fail('createVariable', 'duplicate variable name');
      const id = `VariableID:${newId()}`, home = doc.collections.get(collection.id) || fail('createVariable', 'The collection does not exist');
      doc.variables.set(id, {id, name, collection: home.id, type, remote: false, key: `vk${nextId}`, description: '', hiddenFromPublishing: false, scopes: ['ALL_SCOPES'], codeSyntax: {}, values: Object.fromEntries(home.modes.map(mode => [mode.modeId, clone(EMPTY[type])])), data: {}, shared: {}});
      return variableHandle(id);
    },
    createVariableAlias: aliasOf,
    setBoundVariableForPaint(paint, field, variable) { if (paint.type !== 'SOLID' || field !== 'color') fail('setBoundVariableForPaint', 'Only solid colours'); if (variable && variable.resolvedType !== 'COLOR') fail('setBoundVariableForPaint', 'type'); const {boundVariables: _, ...rest} = clone(paint); return freeze({...rest, boundVariables: variable ? {color: aliasOf(variable)} : {}}); },
    setBoundVariableForEffect(effect, field, variable) { const next = clone(effect), value = clone(resolve(variable.id)); if (field === 'offsetX') next.offset.x = value; else if (field === 'offsetY') next.offset.y = value; else next[field] = value; next.boundVariables = {...next.boundVariables, [field]: aliasOf(variable)}; if (field !== 'spread' && Object.hasOwn(next, 'spread')) next.spread = 0; return freeze({...next, showShadowBehindNode: undefined}); },
    setBoundVariableForLayoutGrid(grid, field, variable) { return freeze({...clone(grid), [field]: resolve(variable.id), boundVariables: {...clone(grid.boundVariables), [field]: aliasOf(variable)}}); },
    async importVariableByKeyAsync(key) { calls.imports.push(key); const found = [...doc.variables.values()].find(item => item.key === key); return found ? variableHandle(found.id) : fail('importVariableByKeyAsync', 'could not find'); },
  };
  const figma = {
    mixed, variables, skipInvisibleInstanceChildren: false,
    get root() { return handle(root.id); },
    get currentPage() { return handle(session.page.id); },
    teamLibrary: {
      async getAvailableLibraryVariableCollectionsAsync() { return fake.libraryCollections.map(({key, name, libraryName}) => ({key, name, libraryName})); },
      async getVariablesInLibraryCollectionAsync(key) { return clone(fake.libraryCollections.find(item => item.key === key).variables || fail('getVariablesInLibraryCollectionAsync', 'No access to this library')); },
    },
    set currentPage(_) { fail('set_currentPage', 'Use figma.setCurrentPageAsync'); },
    async setCurrentPageAsync(page) { session.page = get(page.id); loadedPages.add(page.id); [...listeners].forEach(run => run()); },
    on(name, run) { if (name === 'currentpagechange') listeners.add(run); },
    off(name, run) { if (name === 'currentpagechange') listeners.delete(run); },
    viewport: {scrollAndZoomIntoView(nodes) { calls.zoomed.push(nodes.map(node => node.id)); }},
    async getNodeByIdAsync(id) { return doc.nodes.has(id) ? handle(id) : null; },
    getNodeById() { fail('getNodeById', 'Cannot call with documentAccess: dynamic-page. Use figma.getNodeByIdAsync instead.'); },
    async getStyleByIdAsync(id) { return doc.styles.has(id) ? styleHandle(id) : null; },
    createSection: () => create('SECTION', 'Section'), createFrame: () => create('FRAME', 'Frame'), createComponent: () => create('COMPONENT', 'Component'), createText: () => create('TEXT', 'Text'),
    createRectangle: () => create('RECTANGLE', 'Rectangle'), createEllipse: () => create('ELLIPSE', 'Ellipse'), createLine: () => create('LINE', 'Line'), createPolygon: () => create('POLYGON', 'Polygon'),
    createStar: () => create('STAR', 'Star'), createVector: () => create('VECTOR', 'Vector'), createSlice: () => create('SLICE', 'Slice'),
    createPage() { write('createPage'); const rec = make('PAGE', 'Page'); link(rec, root); return handle(rec.id); },
    createPageDivider(name = '---') { write('createPageDivider'); if (!/^[-* ]+$/.test(name)) fail('createPageDivider', 'invalid name'); const rec = make('PAGE', name); rec.divider = true; link(rec, root); return handle(rec.id); },
    createTextPath(node, segment, offset) {
      write('createTextPath');
      const source = get(node.id), rec = make('TEXT_PATH', 'Text'), parentRec = parentOf(source), index = parentRec.children.indexOf(source.id);
      Object.assign(rec, {w: source.w, h: source.h, m: clone(source.m)}); rec.f.textPathStartData = {segment, position: offset};
      drop(source); link(rec, parentRec, index);
      return handle(rec.id);
    },
    createNodeFromSvg(svg) {
      write('createNodeFromSvg');
      if (!/<svg[\s>]/.test(svg)) fail('createNodeFromSvg', 'Failed to import the SVG');
      const rec = make('FRAME', 'svg'); link(rec, session.page); rec.f.fills = [];
      rec.w = Number((svg.match(/\bwidth="([\d.]+)"/) || [0, 24])[1]); rec.h = Number((svg.match(/\bheight="([\d.]+)"/) || [0, 24])[1]);
      for (const tag of svg.match(/<(path|rect|circle|ellipse|polygon|line)\b/g) || []) { const shape = make('VECTOR', tag.slice(1)); shape.w = rec.w; shape.h = rec.h; shape.f.fills = clone(BLACK); shape.f.constraints = {horizontal: 'SCALE', vertical: 'SCALE'}; link(shape, rec); }
      return handle(rec.id);
    },
    createComponentFromNode(node) {
      write('createComponentFromNode');
      const source = get(node.id);
      for (let at = parentOf(source); at; at = parentOf(at)) if (['COMPONENT', 'COMPONENT_SET', 'INSTANCE'].includes(at.type)) fail('createComponentFromNode', 'Cannot create a component inside a component');
      const parentRec = parentOf(source), index = parentRec.children.indexOf(source.id), rec = make('COMPONENT', source.name);
      if (source.type === 'FRAME') {
        Object.assign(rec, {f: {...rec.f, ...clone(source.f)}, w: source.w, h: source.h, m: clone(source.m), data: clone(source.data), shared: clone(source.shared), bound: clone(source.bound), modes: clone(source.modes)});
        rec.children = [...source.children]; rec.children.forEach(id => { get(id).parent = rec.id; }); source.children = [];
        parentRec.children[index] = rec.id; rec.parent = parentRec.id; doc.nodes.delete(source.id);
      } else {
        Object.assign(rec, {w: box(source).w, h: box(source).h, m: clone(box(source).m)}); rec.f.fills = [];
        parentRec.children[index] = rec.id; rec.parent = parentRec.id; source.parent = rec.id; rec.children = [source.id]; place(source, [[1, 0, 0], [0, 1, 0]]);
      }
      return handle(rec.id);
    },
    combineAsVariants(nodes, parentNode, index) {
      write('combineAsVariants');
      const [parentRec, recs] = checkSiblings(nodes, parentNode, 'combineAsVariants');
      if (recs.some(rec => rec.type !== 'COMPONENT')) fail('combineAsVariants', 'All nodes must be components');
      const set = make('COMPONENT_SET', recs[0].name.split('/')[0]);
      set.f.fills = [];
      link(set, parentRec, index);
      recs.forEach(rec => { const old = parentOf(rec); old.children.splice(old.children.indexOf(rec.id), 1); rec.parent = set.id; set.children.push(rec.id); Object.assign(set.defs, rec.defs); rec.defs = {}; rec.m = [[1, 0, 0], [0, 1, 0]]; if (!rec.name.includes('=')) rec.name = `Property 1=${rec.name}`; if (old !== parentRec) emptied(old); });
      set.w = Math.max(...recs.map(rec => rec.w)); set.h = Math.max(...recs.map(rec => rec.h));
      return handle(set.id);
    },
    group: (nodes, parentNode, index) => handle(regroup('GROUP', nodes, parentNode, index, 'group').id),
    transformGroup(nodes, parentNode, index, modifiers) { const rec = regroup('TRANSFORM_GROUP', nodes, parentNode, index, 'transformGroup'); setters.transformModifiers(rec, modifiers); return handle(rec.id); },
    flatten(nodes, parentNode, index) {
      const group = regroup('GROUP', nodes, parentNode, index, 'flatten'), {m, w, h} = box(group), parentRec = parentOf(group), at = parentRec.children.indexOf(group.id), rec = make('VECTOR', 'Vector');
      Object.assign(rec, {m: clone(m), w, h}); rec.f.fills = clone(BLACK); rec.network = {vertices: [{x: 0, y: 0}, {x: w, y: h}], segments: [{start: 0, end: 1}], regions: []};
      forget(group); parentRec.children[at] = rec.id; rec.parent = parentRec.id;
      return handle(rec.id);
    },
    ungroup(node) {
      write('ungroup');
      const rec = get(node.id), parentRec = parentOf(rec), at = parentRec.children.indexOf(rec.id), children = kids(rec), spots = children.map(absolute);
      if (!children.length) fail('ungroup', 'nothing to ungroup');
      parentRec.children.splice(at, 1, ...rec.children);
      children.forEach(child => { child.parent = parentRec.id; });
      doc.nodes.delete(rec.id);
      const home = base(children[0]), toHome = home && home.type !== 'PAGE' ? invert(absolute(home)) : [[1, 0, 0], [0, 1, 0]];
      children.forEach((child, i) => place(child, multiply(toHome, spots[i])));
      children.forEach(settle);
      return children.map(child => handle(child.id));
    },
    base64Encode: bytes => Buffer.from(bytes).toString('base64'), base64Decode: text => new Uint8Array(Buffer.from(text, 'base64')),
    createImage(bytes) { if (!(bytes instanceof Uint8Array)) fail('createImage', 'Expected Uint8Array'); if (bytes[0] !== 0x89 && bytes[0] !== 0xff && bytes[0] !== 0x47) fail('createImage', 'Image type is unsupported'); const hash = `image-${images.size + 1}`; images.add(hash); return {hash}; },
    async createVideoAsync() { const hash = `video-${videos.size + 1}`; videos.add(hash); return {hash}; },
    async loadBrushesAsync(type) { brushes.add(type); },
    async importShaderById(id) { if (id !== 'shader:grain') fail('importShaderById', 'missing'); shaders.add(id); return {id}; },
    async listAvailableShaders() { return [{id: 'shader:grain', name: 'Grain'}]; },
    async loadFontAsync(font) {
      calls.loads += 1;
      const found = fonts.filter(item => item.family === font.family && (font.style === undefined || item.style === font.style));
      if (!found.length) fail('loadFontAsync', `The font "${font.family} ${font.style}" could not be loaded`);
      found.forEach(item => loadedFonts.add(fontKey(item)));
    },
    async listAvailableFontsAsync() { return fonts.map(fontName => ({fontName: clone(fontName)})); },
    async importComponentByKeyAsync(key) { calls.imports.push(key); const id = fake.library[key]; if (!id || get(id).type !== 'COMPONENT') fail('importComponentByKeyAsync', 'could not find a component'); return handle(id); },
    async importComponentSetByKeyAsync(key) { calls.imports.push(key); const id = fake.library[key]; if (!id || get(id).type !== 'COMPONENT_SET') fail('importComponentSetByKeyAsync', 'could not find a component set'); return handle(id); },
    async importStyleByKeyAsync(key) { calls.imports.push(key); const found = [...doc.styles.values()].find(item => item.key === key); return found ? styleHandle(found.id) : fail('importStyleByKeyAsync', 'could not find'); },
    async getFileThumbnailNodeAsync() { return doc.thumbnail ? handle(doc.thumbnail) : null; },
    async setFileThumbnailNodeAsync(node) { write('setFileThumbnailNodeAsync'); doc.thumbnail = node ? node.id : null; },
    async saveVersionHistoryAsync(title, description) { calls.versions.push({title, description}); return {id: `v${calls.versions.length}`}; },
    motion: {figmaAnimationStyles: () => clone(shipped)},
    annotations: {
      async getAnnotationCategoriesAsync() { return [...doc.categories.keys()].map(categoryHandle); },
      async getAnnotationCategoryByIdAsync(id) { return doc.categories.has(id) ? categoryHandle(id) : null; },
      async addAnnotationCategoryAsync({label, color}) { write('addAnnotationCategoryAsync'); const id = `cat:${nextId++}`; doc.categories.set(id, {id, label, color, isPreset: false}); return categoryHandle(id); },
    },
    /* Undo takes back what changed since the last commit and also the step before that commit. */
    commitUndo() { calls.commitUndo += 1; keepStep(); },
    triggerUndo() {
      calls.triggerUndo += 1;
      if (fake.breakUndo) return;
      if (undoStack.length > 1) undoStack.pop();
      if (undoStack.length) restore(structuredClone(undoStack.at(-1)));
    },
  };
  for (const kind of ['union', 'subtract', 'intersect', 'exclude']) figma[kind] = (nodes, parentNode, index) => { const rec = regroup('BOOLEAN_OPERATION', nodes, parentNode, index, kind); rec.f.booleanOperation = kind.toUpperCase(); return handle(rec.id); };
  for (const [kind, word] of [['PAINT', 'Paint'], ['TEXT', 'Text'], ['EFFECT', 'Effect'], ['GRID', 'Grid'], ['ANIMATION', 'CustomAnimation']]) {
    figma[`create${word}Style`] = () => { write(`create${word}Style`); return newStyle(kind); };
    figma[`getLocal${word}StylesAsync`] = async () => { calls.loads += 1; return doc.order[kind].map(styleHandle); };
    figma[`getLocal${word}Styles`] = () => fail(`getLocal${word}Styles`, 'Cannot call with documentAccess: dynamic-page.');
    figma[`moveLocal${word}StyleAfter`] = (node, after) => { write(`moveLocal${word}StyleAfter`); const list = doc.order[kind].filter(id => id !== node.id); list.splice(after ? list.indexOf(after.id) + 1 : 0, 0, node.id); doc.order[kind] = list; };
    figma[`moveLocal${word}FolderAfter`] = (folder, after) => {
      write(`moveLocal${word}FolderAfter`);
      const inside = name => id => doc.styles.get(id).name.startsWith(name + '/'), moved = doc.order[kind].filter(inside(folder)), rest = doc.order[kind].filter(id => !moved.includes(id));
      if (!moved.length) fail(`moveLocal${word}FolderAfter`, 'missing folder');
      rest.splice(after ? rest.findLastIndex(inside(after)) + 1 : 0, 0, ...moved);
      doc.order[kind] = rest;
    };
  }

  // Whether Figma undo also reverts plugin data is not documented, so both are possible here.
  const image = state => JSON.stringify([[...state.nodes.values()].map(rec => fake.undoKeepsPluginData ? {...rec, data: null} : rec), [...state.styles.values()], state.order, [...state.collections.values()], [...state.variables.values()], [...state.categories.values()], state.thumbnail]);
  function restore(state) {
    if (fake.undoKeepsPluginData) for (const [id, rec] of state.nodes) if (doc.nodes.has(id)) rec.data = clone(doc.nodes.get(id).data);
    doc = state; Object.assign(root, doc.nodes.get(root.id)); doc.nodes.set(root.id, root); session.page = doc.nodes.get(session.page.id);
  }

  const first = make('PAGE', 'Page 1');
  link(first, root);
  session.page = first;
  loadedPages.add(first.id);

  /* The whole document in a comparable form. Receipts of the bridge are its own bookkeeping, not part of the design. */
  fake.serialize = () => {
    const round = value => typeof value === 'number' ? Math.round(value * 1e4) / 1e4 + 0 : Array.isArray(value) ? value.map(round) : value && typeof value === 'object' ? Object.fromEntries(Object.entries(value).filter(([, item]) => item !== undefined).sort(([a], [b]) => a < b ? -1 : 1).map(([key, item]) => [key, round(item)])) : value;
    const nodes = [...doc.nodes.values()].map(original => {
      const rec = isText(original) ? {...original, cs: original.cs.map(underlined), base: original.cs.length ? undefined : underlined(original.base)} : original;
      const {'draftmaru-design-ops-receipts': _, ...data} = rec.data; return {...rec, data, over: (rec.over || []).length ? [...rec.over].sort() : undefined, ...(GROUPS.includes(rec.type) ? {w: 0, h: 0, m: 0, turn: rec.turn && Math.abs(angle(rec.turn)) > 1e-6 ? rec.turn : undefined} : {})}; });
    const byId = (a, b) => a.id < b.id ? -1 : 1;
    return round({nodes: nodes.sort(byId), styles: [...doc.styles.values()].sort(byId), order: doc.order, collections: [...doc.collections.values()].sort(byId), variables: [...doc.variables.values()].sort(byId), categories: [...doc.categories.values()].sort(byId), thumbnail: doc.thumbnail});
  };
  fake.newLibraryStyle = (kind, fields) => newStyle(kind, {remote: true, ...fields});
  fake.record = id => doc.nodes.get(id);
  fake.unloadFonts = () => loadedFonts.clear();
  fake.unloadPage = id => loadedPages.delete(id);
  fake.clearUndo = () => { undoStack = [structuredClone(doc)]; };
  return Object.assign(fake, {figma, page: handle(first.id), loadedFonts, undoDepth: () => undoStack.length});
}

const {loadBridgeContext} = require('./load_bridge.cjs');
const FILES = ['design_ops_values', 'design_ops_nodes', 'design_ops_library', 'design_ops_look', 'design_ops_rollback', 'design_ops'];
// The Figma sandbox has timers and Date but no Buffer, TextEncoder, performance or process.
// A short wait of the bridge moves its clock forward instead of taking real time. A test of the waits themselves sets clock.real.
const clock = {real: false};
let ahead = 0;
class BridgeDate extends Date {
  constructor(...args) { super(...(args.length ? args : [BridgeDate.now()])); }
  static now() { return Date.now() + ahead; }
}
function bridgeTimeout(done, ms = 0, ...args) {
  const skip = ms < 1000 && !clock.real;
  return setTimeout(() => { if (skip) ahead += ms; done(...args); }, skip ? 0 : ms);
}
const runtime = loadBridgeContext(FILES, {DESIGN_OPS_CONTRACT: CONTRACT, DESIGN_OPS_LIMITS: LIMITS, Date: BridgeDate, setTimeout: bridgeTimeout, clearTimeout}, {includeHelpers: false});
let plans = 0;

/* Runs one batch the way the bridge does: JSON in, JSON out. */
async function runOps(fake, ops, extra = {}) {
  ahead = 0;
  const {plan, ...payload} = extra, envelope = {plan_id: `plan-${plans += 1}`, expires_at: Date.now() / 1000 + 90, payload: JSON.parse(JSON.stringify({ops, ...payload})), ...plan};
  return JSON.parse(JSON.stringify(await observe(() => runtime.runDesignOps(watched(fake.figma), fake.page, envelope), envelope.payload.ops)));
}
async function look(fake, payload) {
  ahead = 0;
  return JSON.parse(JSON.stringify(await observe(() => runtime.runDesignLook(watched(fake.figma), fake.page, {plan_id: `look-${plans += 1}`, payload: JSON.parse(JSON.stringify(payload))}))));
}

/* The paths at which two documents differ; short enough to read in a test report. */
function differences(actual, expected, at = '', found = []) {
  if (found.length > 12 || Object.is(actual, expected)) return found;
  if (actual && expected && typeof actual === 'object' && typeof expected === 'object') {
    const label = key => { const item = actual[key] || expected[key]; return item && item.id && item.type ? `${item.type}(${item.name})` : key; };
    for (const key of new Set([...Object.keys(actual), ...Object.keys(expected)])) differences(actual[key], expected[key], `${at}/${label(key)}`, found);
  } else found.push(`${at}: ${JSON.stringify(actual)} instead of ${JSON.stringify(expected)}`);
  return found;
}

module.exports = {createFakeFigma, differences, runOps, look, runtime, clock, CONTRACT, LIMITS};
