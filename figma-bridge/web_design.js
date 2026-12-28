/* native appearance: begin webTabTargets */
const WEB_TAB_TARGETS = {
  "elementKinds": [
    "frame"
  ],
  "componentKeys": [
    "control-button"
  ]
};
/* native appearance: end webTabTargets */
const WEB_DESIGN_KEY = 'draftmaru-web-design-id';
const WEB_DESIGN_HASH = 'draftmaru-web-design-sha256';
const WEB_SCENE_HASH = 'draftmaru-web-scene-fingerprint';
const WEB_COMPONENT_MAIN = 'draftmaru-web-component-main-id';
const WEB_IMAGE_COMPONENT_KEY = 'draftmaru-web-image-component-key';
const WEB_ELEMENT_ID = 'draftmaru-web-element-id';
const WEB_GAP = 'draftmaru-web-gap';
const WEB_TEXT_STYLE = 'draftmaru-web-text-style-v1';
const WEB_SCENE_VERSION = 'draftmaru-web-scene-version';
const WEB_DESKTOP_MIN_WIDTH = 1024;
const WEB_TABLET_MIN_WIDTH = 640;
const WEB_AVAILABLE_FONT_CACHE = new WeakMap();
const webClone = nativeCloneJson;

function webDefaultLayoutGrids(width) {
  return nativeDefaultLayoutGrids(width, {
    desktopMin: WEB_DESKTOP_MIN_WIDTH,
    tabletMin: WEB_TABLET_MIN_WIDTH,
    desktopOffset: 64,
    includeVisibility: true,
  });
}

async function webResolveLayoutGrids(figma, root, screen, graph, styleCache, createdAssets = null) {
  const explicit = Array.isArray(screen?.layout?.layoutGrids);
  if (!explicit && graph?.auto_layout_grids !== true) return;
  const grids = explicit ? webClone(screen.layout.layoutGrids) : webDefaultLayoutGrids(screen.layout.width);
  if (!grids.length) {
    if (explicit) root.layoutGrids = [];
    return;
  }
  const styleName = `Web/Grid/${screen.layout.width >= WEB_DESKTOP_MIN_WIDTH ? 'Desktop-12col' : screen.layout.width >= WEB_TABLET_MIN_WIDTH ? 'Tablet-8col' : 'Mobile-4col'}`;
  await nativeApplyLocalGridStyle(figma, root, grids, styleName, styleCache, createdAssets);
}

// Auto layout is a convenience for later edits. The measured position wins when the two disagree.
function webKeepMeasuredLayout(node, items, width, height) {
  const off = (a, b) => Math.abs(a - b) > 1;
  if (!off(node.width, width) && !off(node.height, height) && !items.some(item => off(item.node.x, item.x) || off(item.node.y, item.y)
      || off(item.node.width, item.width) || off(item.node.height, item.height))) return;
  node.layoutMode = 'NONE';
  node.resize(width, height);
  for (const item of items) {
    if (off(item.node.width, item.width) || off(item.node.height, item.height)) item.node.resize(item.width, item.height);
    item.node.x = item.x; item.node.y = item.y;
  }
}

function webApplyAutoLayoutHints(screen, frames) {
  const hinted = (screen.elements || []).filter(el => el && el.kind === 'frame' && el.layoutHints && !el.mask && !el.paint?.alphaMask && !el.paint?.alphaMasks);
  for (let h = hinted.length - 1; h >= 0; h--) {
    const element = hinted[h];
    const node = frames.get(element.id).frame;
    if (node.layoutMode !== 'NONE') continue;
    const rawKids = node.children;
    if (!Array.isArray(rawKids) || !rawKids.length) continue;
    const items = [];
    let valid = true;
    for (let i = 0; i < rawKids.length; i++) {
      const c = rawKids[i];
      if (!c || c.isMask) { valid = false; break; }
      const cx = c.x, cy = c.y, cw = c.width, ch = c.height;
      if (!Number.isFinite(cx) || !Number.isFinite(cy) || !Number.isFinite(cw) || !Number.isFinite(ch) || cw <= 0 || ch <= 0) {
        valid = false; break;
      }
      items.push({ node: c, x: cx, y: cy, width: cw, height: ch });
    }
    if (!valid) continue;
    const byX = [...items].sort((a, b) => a.x - b.x);
    let overlaps = false;
    for (let i = 0; i < byX.length && !overlaps; i++) {
      const a = byX[i];
      const aRight = a.x + a.width - 1.5;
      for (let j = i + 1; j < byX.length; j++) {
        const b = byX[j];
        if (b.x >= aRight) break;
        if (a.y + a.height - 1.5 > b.y && b.y + b.height - 1.5 > a.y) { overlaps = true; break; }
      }
    }
    if (overlaps) continue;
    const hints = element.layoutHints;
    // A new grid has two columns, and Figma does not remove one that holds a child. One column is a vertical stack.
    const stack = hints.mode === 'GRID' && hints.gridColumns === 1;
    const mode = hints.mode === 'GRID' && !stack ? 'GRID' : (stack || hints.direction === 'VERTICAL' ? 'VERTICAL' : 'HORIZONTAL');
    if (mode === 'HORIZONTAL' && !hints.wrap) {
      let ok = true;
      for (let i = 1; i < byX.length; i++) {
        if (byX[i].x < byX[i - 1].x + byX[i - 1].width - 1.5) { ok = false; break; }
      }
      if (!ok) continue;
      if (byX.some((c, i) => items[i] !== c) && typeof node.appendChild === 'function') for (const c of byX) node.appendChild(c.node);
    } else if (mode === 'VERTICAL') {
      const sorted = [...items].sort((a, b) => a.y - b.y);
      let ok = true;
      for (let i = 1; i < sorted.length; i++) {
        if (sorted[i].y < sorted[i - 1].y + sorted[i - 1].height - 1.5) { ok = false; break; }
      }
      if (!ok) continue;
      if (sorted.some((c, i) => items[i] !== c) && typeof node.appendChild === 'function') for (const c of sorted) node.appendChild(c.node);
    } else if (mode === 'GRID' || hints.wrap) {
      const sorted = [...items].sort((a, b) => Math.abs(a.y - b.y) <= 1.5 ? a.x - b.x : a.y - b.y);
      if (sorted.some((c, i) => items[i] !== c) && typeof node.appendChild === 'function') for (const c of sorted) node.appendChild(c.node);
    }
    const pad = Array.isArray(hints.padding) && hints.padding.length === 4 ? hints.padding : [0, 0, 0, 0];
    const { width, height } = node;
    node.layoutMode = mode;
    // A new auto layout frame hugs its content. An explicit size makes it fixed again.
    node.resize(width, height);
    node.paddingTop = pad[0];
    node.paddingRight = pad[1];
    node.paddingBottom = pad[2];
    node.paddingLeft = pad[3];
    if (mode === 'GRID') {
      if (Number.isInteger(hints.gridColumns) && hints.gridColumns >= 1) node.gridColumnCount = hints.gridColumns;
      if (Number.isInteger(hints.gridRowCount) && hints.gridRowCount >= 1 && 'gridRowCount' in node) node.gridRowCount = hints.gridRowCount;
      node.gridColumnGap = Number.isFinite(hints.columnGap) ? hints.columnGap : (hints.gap || 0);
      node.gridRowGap = Number.isFinite(hints.rowGap) ? hints.rowGap : (hints.gap || 0);
      for (const [hintKey, propKey] of [['gridColumnSizes', 'gridColumnSizes'], ['gridRowSizes', 'gridRowSizes']]) {
        const tracks = hints[hintKey];
        if (!Array.isArray(tracks) || !tracks.length || !(propKey in node)) continue;
        try {
          if (Array.isArray(node[propKey]) && node[propKey].length === tracks.length) {
            for (let ti = 0; ti < tracks.length; ti++) {
              const targetTrack = node[propKey][ti];
              const spec = tracks[ti];
              if (!targetTrack || !spec) continue;
              targetTrack.type = spec.type;
              if (spec.type !== 'HUG' && Number.isFinite(spec.value)) targetTrack.value = spec.value;
            }
          } else {
            node[propKey] = tracks.map(spec => ({ type: spec.type, ...(spec.type !== 'HUG' && Number.isFinite(spec.value) ? { value: spec.value } : {}) }));
          }
        } catch (_) {}
      }
    } else {
      node.itemSpacing = Number.isFinite(hints.gap) ? hints.gap : stack ? hints.rowGap || 0 : 0;
      if (hints.wrap && mode === 'HORIZONTAL') {
        node.layoutWrap = 'WRAP';
        if (Number.isFinite(hints.counterGap)) node.counterAxisSpacing = hints.counterGap;
      }
    }
    if (typeof hints.primaryAxisAlignItems === 'string' && 'primaryAxisAlignItems' in node) node.primaryAxisAlignItems = hints.primaryAxisAlignItems;
    if (typeof hints.counterAxisAlignItems === 'string' && 'counterAxisAlignItems' in node) node.counterAxisAlignItems = hints.counterAxisAlignItems;
    if (Number.isFinite(hints.minWidth)) node.minWidth = hints.minWidth;
    if (Number.isFinite(hints.maxWidth)) node.maxWidth = hints.maxWidth;
    if (Number.isFinite(hints.minHeight) && 'minHeight' in node) node.minHeight = hints.minHeight;
    if (Number.isFinite(hints.maxHeight) && 'maxHeight' in node) node.maxHeight = hints.maxHeight;
    if (typeof hints.layoutSizingHorizontal === 'string' && 'layoutSizingHorizontal' in node) node.layoutSizingHorizontal = hints.layoutSizingHorizontal;
    if (typeof hints.layoutSizingVertical === 'string' && 'layoutSizingVertical' in node) node.layoutSizingVertical = hints.layoutSizingVertical;
    for (let i = 0; i < items.length; i++) items[i].node.layoutPositioning = 'AUTO';
    if (![hints.layoutSizingHorizontal, hints.layoutSizingVertical].some(sizing => sizing === 'HUG' || sizing === 'FILL')) webKeepMeasuredLayout(node, items, width, height);
  }
}

function webColorBucketKey(color, alpha = 1) {
  if (!color || typeof color !== 'object') return null;
  const hex = nativeRgbToHex(color);
  if (!hex) return null;
  const a = Number.isFinite(alpha) ? Math.round(Math.max(0, Math.min(1, alpha)) * 1000) / 1000 : 1;
  return `${hex}@${a}`;
}

function webTokenPlan(cssName, spec) {
  const FORBIDDEN_TOKEN_KEYS = new Set(['__proto__', 'constructor', 'prototype']);
  if (FORBIDDEN_TOKEN_KEYS.has(cssName) || !spec || typeof spec !== 'object' || Array.isArray(spec)) {
    throw Error('Invalid web design token entry: ' + String(cssName));
  }
  const cleanName = cssName.replace(/^--/, '').replace(/-/g, '/');
  if (cleanName.split('/').some(seg => FORBIDDEN_TOKEN_KEYS.has(seg))) {
    throw Error('Unsafe web design token path: ' + cleanName);
  }
  const resolvedType = spec.type === 'color' ? 'COLOR' : (spec.type === 'string' || spec.type === 'fontFamily') ? 'STRING' : 'FLOAT';
  const vbm = spec.valuesByMode || spec.values_by_mode || null;
  const valueFor = mode => {
    const raw = vbm && Object.prototype.hasOwnProperty.call(vbm, mode) ? vbm[mode] : spec.value;
    if (resolvedType === 'COLOR') {
      const parsed = webColor(raw);
      return { ...parsed.color, a: parsed.opacity };
    }
    if (resolvedType === 'STRING' ? typeof raw !== 'string' || !raw.trim() : typeof raw !== 'number' || !Number.isFinite(raw)) {
      throw Error(`Invalid ${resolvedType} web token value for ${cleanName}:${mode}`);
    }
    return raw;
  };
  return { cssName, spec, cleanName, resolvedType, valueFor };
}

// Figma keeps 32-bit numbers, so a stored value is not exactly the one that was set.
function webTokenHolds(variable, token, modes) {
  return variable.resolvedType === token.resolvedType && modes.every(mode => {
    const have = variable.valuesByMode?.[mode.modeId], want = token.valueFor(mode.name);
    if (token.resolvedType === 'COLOR') return webColorBucketKey(have, have?.a) === webColorBucketKey(want, want.a);
    return token.resolvedType === 'STRING' ? have === want : typeof have === 'number' && Math.fround(have) === Math.fround(want);
  });
}

async function webBindDesignTokens(figma, tokens, modes = null, createdAssets = null, graphId = '') {
  if (!tokens || typeof tokens !== 'object' || !Object.keys(tokens).length) return null;
  if (!figma.variables || typeof figma.variables.createVariableCollection !== 'function' || typeof figma.variables.createVariable !== 'function') return null;
  const planned = Object.entries(tokens).map(([cssName, spec]) => webTokenPlan(cssName, spec));
  const existingCollections = typeof figma.variables.getLocalVariableCollectionsAsync === 'function'
    ? await figma.variables.getLocalVariableCollectionsAsync()
    : typeof figma.variables.getLocalVariableCollections === 'function' ? figma.variables.getLocalVariableCollections() : [];
  const allVars = typeof figma.variables.getLocalVariablesAsync === 'function'
    ? await figma.variables.getLocalVariablesAsync()
    : typeof figma.variables.getLocalVariables === 'function' ? figma.variables.getLocalVariables() : [];
  const varsOf = owner => new Map((allVars || []).filter(v => v && v.variableCollectionId === owner.id).map(v => [v.name, v]));
  const desiredModes = Array.isArray(modes) && modes.length ? modes : ['Default'];
  // Layers of earlier imports are bound to their variables. Only a collection where nothing has to change is used again.
  const webCollections = (existingCollections || []).filter(c => c?.name?.startsWith('Web Tokens'));
  let collection = webCollections.find(c => {
    const own = varsOf(c), ownModes = c.modes || [];
    return ownModes.every(mode => desiredModes.includes(mode.name))
      && planned.every(token => !own.has(token.cleanName) || webTokenHolds(own.get(token.cleanName), token, ownModes));
  }) || null;
  const isNewCollection = !collection;
  if (!collection) {
    collection = figma.variables.createVariableCollection(webCollections.length ? `Web Tokens (${graphId})` : 'Web Tokens');
    if (Array.isArray(createdAssets)) createdAssets.push(collection);
  }
  const modeSetup = nativeSetupCollectionModes(collection, desiredModes, { created: isNewCollection, renameSingle: isNewCollection });
  const modeEntries = Array.isArray(collection.modes) && collection.modes.length ? collection.modes : (modeSetup.modes || []);
  const existingVars = isNewCollection ? new Map() : varsOf(collection);
  let count = 0;
  const colorVars = new Map();
  const floatVars = new Map();
  const stringVars = new Map();
  for (const { cssName, spec, cleanName, resolvedType, valueFor } of planned) {
    const scopes = Array.isArray(spec.scopes) && spec.scopes.length
      ? [...spec.scopes]
      : nativeInferVariableScopes(cssName, resolvedType);
    let variable = existingVars.get(cleanName);
    if (!variable) {
      variable = figma.variables.createVariable(cleanName, collection, resolvedType);
      if (!isNewCollection && Array.isArray(createdAssets)) createdAssets.push(variable);
      if (scopes.length && 'scopes' in variable) { try { variable.scopes = scopes; } catch (_) {} }
      for (const modeEntry of modeEntries) variable.setValueForMode(modeEntry.modeId, valueFor(modeEntry.name));
      nativeApplyWebCodeSyntax(variable, `var(${cssName})`);
    }
    if (resolvedType === 'COLOR') {
      const parsed = webColor(spec.value);
      const rgbaKey = webColorBucketKey(parsed.color, parsed.opacity);
      if (rgbaKey) {
        for (const s of scopes) {
          const bk = `${rgbaKey}\0${s}`;
          if (!colorVars.has(bk)) colorVars.set(bk, variable);
        }
      }
    } else if (resolvedType === 'STRING') {
      if (typeof spec.value === 'string' && spec.value) {
        for (const s of scopes) {
          const bk = `${spec.value}\0${s}`;
          if (!stringVars.has(bk)) stringVars.set(bk, variable);
        }
      }
    } else if (Number.isFinite(spec.value)) {
      for (const s of scopes) {
        const bk = `${spec.value}\0${s}`;
        if (!floatVars.has(bk)) floatVars.set(bk, variable);
      }
    }
    count += 1;
  }
  return {
    collectionId: collection.id,
    collection,
    modeFallback: modeSetup.modeFallback || null,
    count,
    colorVars,
    floatVars,
    stringVars,
  };
}

async function webBindScreenVariables(figma, rootFrame, bindings, explicitMode = null, boundTextStyles = null) {
  if (!bindings || !rootFrame) return;
  if (explicitMode && bindings.collection && typeof rootFrame.setExplicitVariableModeForCollection === 'function') {
    const matchedMode = (bindings.collection.modes || []).find(m => m && (m.name === explicitMode || m.modeId === explicitMode));
    if (matchedMode) {
      try { rootFrame.setExplicitVariableModeForCollection(bindings.collection, matchedMode.modeId); } catch (_) {}
    }
  }
  const colorVars = bindings.colorVars;
  const floatVars = bindings.floatVars;
  const stringVars = bindings.stringVars;
  const hasPaintBinder = typeof figma?.variables?.setBoundVariableForPaint === 'function';
  if ((!colorVars || !colorVars.size || !hasPaintBinder) && (!floatVars || !floatVars.size) && (!stringVars || !stringVars.size)) return;
  const lookupColor = (rgbaKey, preferredScopes) => {
    if (!rgbaKey || !colorVars || !colorVars.size) return null;
    for (const s of [...preferredScopes, 'ALL_FILLS']) {
      const hit = colorVars.get(`${rgbaKey}\0${s}`);
      if (hit) return hit;
    }
    return null;
  };
  const lookupFloat = (val, scope) => floatVars ? floatVars.get(`${val}\0${scope}`) || null : null;
  const lookupString = (val, scope) => stringVars ? stringVars.get(`${val}\0${scope}`) || null : null;
  const nodes = [rootFrame, ...(typeof rootFrame.findAll === 'function' ? rootFrame.findAll(() => true) : [])];
  for (const node of nodes) {
    try {
      if (colorVars && colorVars.size && hasPaintBinder) {
        for (const field of ['fills', 'strokes']) {
          const paints = node[field];
          if (!Array.isArray(paints) || !paints.length) continue;
          const scopes = field === 'strokes'
            ? ['STROKE_COLOR']
            : (node.type === 'TEXT' ? ['TEXT_FILL'] : ['FRAME_FILL', 'SHAPE_FILL']);
          let changed = false;
          const next = paints.map(paint => {
            if (!paint || paint.type !== 'SOLID' || paint.visible === false || paint.boundVariables?.color || !paint.color) return paint;
            const rgbaKey = webColorBucketKey(paint.color, paint.opacity ?? 1);
            const variable = lookupColor(rgbaKey, scopes);
            if (!variable) return paint;
            changed = true;
            return nativeBindSolidPaint(figma, paint, variable);
          });
          if (!changed) continue;
          node[field] = next;
          // Figma can drop the opacity of a paint with a variable. Writing it again could apply the alpha of the variable twice, so such a paint keeps its color without the variable.
          const faded = paints.map((paint, index) => paint !== next[index] && Math.abs((node[field][index]?.opacity ?? 1) - (paint.opacity ?? 1)) > 0.001);
          if (faded.includes(true)) node[field] = next.map((paint, index) => faded[index] ? paints[index] : paint);
        }
      }
      if (floatVars && floatVars.size && typeof node.setBoundVariable === 'function') {
        for (const [field, scope] of [
          ['itemSpacing', 'GAP'],
          ['counterAxisSpacing', 'GAP'],
          ['paddingTop', 'GAP'],
          ['paddingRight', 'GAP'],
          ['paddingBottom', 'GAP'],
          ['paddingLeft', 'GAP'],
          ['gridRowGap', 'GAP'],
          ['gridColumnGap', 'GAP'],
          ['cornerRadius', 'CORNER_RADIUS'],
          ['topLeftRadius', 'CORNER_RADIUS'],
          ['topRightRadius', 'CORNER_RADIUS'],
          ['bottomLeftRadius', 'CORNER_RADIUS'],
          ['bottomRightRadius', 'CORNER_RADIUS'],
          ['strokeWeight', 'STROKE_FLOAT'],
          ['minWidth', 'WIDTH_HEIGHT'],
          ['maxWidth', 'WIDTH_HEIGHT'],
          ['minHeight', 'WIDTH_HEIGHT'],
          ['maxHeight', 'WIDTH_HEIGHT'],
        ]) {
          if (field.endsWith('Radius') && field !== 'cornerRadius' && node.boundVariables?.cornerRadius) continue;
          const val = node[field];
          if (typeof val === 'number' && val > 0 && !node.boundVariables?.[field]) {
            const variable = lookupFloat(val, scope);
            if (variable) node.setBoundVariable(field, variable);
          }
        }
      }
      if (node.type === 'TEXT' && typeof node.characters === 'string' && node.characters.length > 0
          && typeof node.setRangeBoundVariable === 'function') {
        const len = node.characters.length;
        const styleBindings = node.textStyleId && boundTextStyles instanceof Map ? boundTextStyles.get(node.textStyleId) : null;
        if (floatVars && floatVars.size && typeof node.fontSize === 'number' && node.fontSize > 0
            && !styleBindings?.fontSize && !node.boundVariables?.fontSize
            && !(typeof node.getRangeBoundVariable === 'function' && node.getRangeBoundVariable(0, len, 'fontSize'))) {
          const fsVar = lookupFloat(node.fontSize, 'FONT_SIZE');
          if (fsVar) {
            await nativeLoadTextNodeFonts(figma, node);
            node.setRangeBoundVariable(0, len, 'fontSize', fsVar);
          }
        }
        if (stringVars && stringVars.size && node.fontName && typeof node.fontName === 'object'
            && !styleBindings?.fontFamily && !node.boundVariables?.fontFamily
            && !(typeof node.getRangeBoundVariable === 'function' && node.getRangeBoundVariable(0, len, 'fontFamily'))) {
          const ffVar = lookupString(node.fontName.family, 'FONT_FAMILY');
          if (ffVar) {
            const extraFonts = [];
            if (typeof ffVar.resolveForConsumer === 'function') {
              try {
                const resolved = ffVar.resolveForConsumer(node)?.value;
                if (typeof resolved === 'string' && resolved && resolved !== node.fontName.family) {
                  extraFonts.push({ family: resolved, style: node.fontName.style || 'Regular' });
                }
              } catch (_) {}
            }
            try { await nativeLoadTextNodeFonts(figma, node, extraFonts); } catch (_) {}
            node.setRangeBoundVariable(0, len, 'fontFamily', ffVar);
          }
        }
      }
    } catch (_) {}
  }
}

async function webApplyTextStyles(figma, rootFrame, textStyleCache, createdAssets = null, tokenBindings = null) {
  const boundStyleMap = new Map();
  if (!rootFrame || typeof figma.createTextStyle !== 'function') return boundStyleMap;
  const textNodes = [
    ...(rootFrame.type === 'TEXT' ? [rootFrame] : []),
    ...(typeof rootFrame.findAll === 'function' ? rootFrame.findAll(n => n && n.type === 'TEXT') : []),
  ];
  const floatVars = tokenBindings?.floatVars || null;
  const stringVars = tokenBindings?.stringVars || null;
  for (const tNode of textNodes) {
    try {
      if (!tNode || typeof tNode.fontName !== 'object' || tNode.fontName === null || typeof tNode.fontName.family !== 'string') continue;
      if (typeof tNode.fontSize !== 'number' || !Number.isFinite(tNode.fontSize) || tNode.fontSize <= 0) continue;
      if (typeof tNode.setTextStyleIdAsync !== 'function' && !('textStyleId' in tNode)) continue;
      const lh = tNode.lineHeight && typeof tNode.lineHeight === 'object' && tNode.lineHeight.unit === 'PIXELS' ? tNode.lineHeight : null;
      const ls = tNode.letterSpacing && typeof tNode.letterSpacing === 'object' && tNode.letterSpacing.unit === 'PIXELS' ? tNode.letterSpacing : null;
      const sizePart = Math.round(tNode.fontSize * 100) / 100;
      const lhPart = lh ? `/lh${Math.round(lh.value * 100) / 100}` : '';
      const lsPart = ls ? `/ls${Math.round(ls.value * 100) / 100}` : '';
      // A style also sets the line of its text, so an underlined text needs a style of its own.
      const line = Object.values(WEB_TEXT_LINES).includes(tNode.textDecoration) ? tNode.textDecoration : null;
      const styleName = `Web/Typography/${tNode.fontName.family}/${tNode.fontName.style}/${sizePart}${lhPart}${lsPart}${line ? '/' + line.toLowerCase() : ''}`;
      const fontSizeVar = floatVars ? (floatVars.get(`${tNode.fontSize}\0FONT_SIZE`) || null) : null;
      const fontFamilyVar = stringVars ? (stringVars.get(`${tNode.fontName.family}\0FONT_FAMILY`) || null) : null;
      const res = await nativeApplyLocalTextStyle(figma, {
        name: styleName,
        namePrefix: 'Web/Typography/',
        fontName: tNode.fontName,
        fontSize: tNode.fontSize,
        ...(lh ? { lineHeight: lh } : {}),
        ...(ls ? { letterSpacing: ls } : {}),
        ...(line ? { textDecoration: line } : {}),
        ...(fontSizeVar ? { fontSizeVar } : {}),
        ...(fontFamilyVar ? { fontFamilyVar } : {}),
      }, textStyleCache, createdAssets);
      if (res?.style) {
        if (typeof res.style.setBoundVariable === 'function') {
          if (fontSizeVar && !res.style.boundVariables?.fontSize) { try { res.style.setBoundVariable('fontSize', fontSizeVar); } catch (_) {} }
          if (fontFamilyVar && !res.style.boundVariables?.fontFamily) { try { res.style.setBoundVariable('fontFamily', fontFamilyVar); } catch (_) {} }
        }
        const styleHasFs = Boolean(res.style.boundVariables?.fontSize || (fontSizeVar && typeof res.style.setBoundVariable === 'function'));
        const styleHasFf = Boolean(res.style.boundVariables?.fontFamily || (fontFamilyVar && typeof res.style.setBoundVariable === 'function'));
        if (styleHasFs || styleHasFf) {
          boundStyleMap.set(res.style.id, { fontSize: styleHasFs, fontFamily: styleHasFf });
        }
        if (typeof tNode.setTextStyleIdAsync === 'function') await tNode.setTextStyleIdAsync(res.style.id);
        else tNode.textStyleId = res.style.id;
      }
    } catch (_) {}
  }
  return boundStyleMap;
}

function webOrganizeComponentSection(figma, page, graph, created) {
  if (graph?.component_library_section !== true || typeof figma.createSection !== 'function') return null;
  const createdComponents = [...created].filter(node => node && node.type === 'COMPONENT' && node.parent?.id === page.id);
  if (!createdComponents.length) {
    return (page.children || []).find(node => node && node.type === 'SECTION' && node.name === 'Web Components') || null;
  }
  let section = (page.children || []).find(node => node && node.type === 'SECTION' && node.name === 'Web Components') || null;
  if (!section) {
    section = figma.createSection();
    created.add(section);
    section.name = 'Web Components';
    section.x = 0;
  }
  // The screens lie below. The section grows upwards, and mains of earlier imports stay where they are.
  const bottom = created.has(section) ? -40 : section.y + section.height;
  let cx = 24, height = created.has(section) ? 200 : section.height;
  for (const node of section.children) cx = Math.max(cx, node.x + node.width + 24);
  for (const comp of createdComponents) {
    section.appendChild(comp);
    comp.x = cx;
    comp.y = 48;
    cx += comp.width + 24;
    height = Math.max(height, comp.height + 72);
  }
  section.resizeWithoutConstraints(Math.max(240, created.has(section) ? 0 : section.width, cx), height);
  section.y = bottom - height;
  return section;
}

function webStableStringify(value) {
  if (value === null || typeof value !== 'object') return JSON.stringify(value);
  if (Array.isArray(value)) return '[' + value.map(webStableStringify).join(',') + ']';
  const keys = Object.keys(value).sort();
  return '{' + keys.map(k => JSON.stringify(k) + ':' + webStableStringify(value[k])).join(',') + '}';
}

async function webSnapshotFileResources(figma, page, design) {
  const entries = new Map();
  const safeCall = async (asyncFn, syncFn) => {
    try {
      if (typeof asyncFn === 'function') return (await asyncFn()) || [];
      if (typeof syncFn === 'function') return syncFn() || [];
    } catch (_) {}
    return [];
  };
  if (figma.variables) {
    const collections = await safeCall(
      figma.variables.getLocalVariableCollectionsAsync?.bind(figma.variables),
      figma.variables.getLocalVariableCollections?.bind(figma.variables),
    );
    for (const c of collections) {
      if (!c?.id) continue;
      entries.set(`collection:${c.id}`, webStableStringify({
        name: c.name || '',
        modes: (Array.isArray(c.modes) ? c.modes : []).map(m => ({ modeId: m.modeId, name: m.name })),
      }));
    }
    const variables = await safeCall(
      figma.variables.getLocalVariablesAsync?.bind(figma.variables),
      figma.variables.getLocalVariables?.bind(figma.variables),
    );
    for (const v of variables) {
      if (!v?.id) continue;
      entries.set(`variable:${v.id}`, webStableStringify({
        name: v.name || '',
        collectionId: v.variableCollectionId || '',
        resolvedType: v.resolvedType || '',
        scopes: Array.isArray(v.scopes) ? [...v.scopes] : [],
        valuesByMode: v.valuesByMode || {},
        codeSyntax: v.codeSyntax || {},
      }));
    }
  }
  const styleGetters = [
    ['GRID', figma.getLocalGridStylesAsync, figma.getLocalGridStyles],
    ['EFFECT', figma.getLocalEffectStylesAsync, figma.getLocalEffectStyles],
    ['TEXT', figma.getLocalTextStylesAsync, figma.getLocalTextStyles],
    ['PAINT', figma.getLocalPaintStylesAsync, figma.getLocalPaintStyles],
  ];
  for (const [kind, asyncGetter, syncGetter] of styleGetters) {
    const styles = await safeCall(asyncGetter?.bind(figma), syncGetter?.bind(figma));
    for (const s of styles) {
      if (!s?.id) continue;
      entries.set(`style:${kind}:${s.id}`, webStableStringify({
        name: s.name || '',
        type: s.type || kind,
        layoutGrids: s.layoutGrids ?? null,
        effects: s.effects ?? null,
        paints: s.paints ?? null,
        fontName: s.fontName ?? null,
        fontSize: s.fontSize ?? null,
        lineHeight: s.lineHeight ?? null,
        letterSpacing: s.letterSpacing ?? null,
      }));
    }
  }
  const owned = webOwnedFrames(page, design);
  return { entries, targetScreens: owned.size };
}

function webDiffResourceAudit(before, after) {
  const created = [];
  const reused_unchanged = [];
  const mutated_existing = [];
  for (const [key, afterSig] of after.entries) {
    if (!before.entries.has(key)) created.push(key);
    else if (before.entries.get(key) === afterSig) reused_unchanged.push(key);
    else mutated_existing.push(key);
  }
  created.sort();
  reused_unchanged.sort();
  mutated_existing.sort();
  return {
    created,
    reused_unchanged,
    mutated_existing,
    target_screens_before: before.targetScreens,
    target_screens_after: after.targetScreens,
  };
}

function webColor(value) {
  const hex = value.slice(1);
  const alpha = hex.length === 8 ? parseInt(hex.slice(6, 8), 16) / 255 : 1;
  return {
    color: {
      r: parseInt(hex.slice(0, 2), 16) / 255,
      g: parseInt(hex.slice(2, 4), 16) / 255,
      b: parseInt(hex.slice(4, 6), 16) / 255,
    },
    opacity: alpha,
  };
}

function webSolid(value) {
  const parsed = webColor(value);
  return { type: 'SOLID', color: parsed.color, opacity: parsed.opacity };
}

function webGradientStops(stops) {
  return stops.map(stop => {
    const value = webColor(stop.color);
    return { position: stop.position, color: { ...value.color, a: value.opacity } };
  });
}

// CSS's default ellipse touches the farthest corner. Figma maps
// normalized layer coordinates into gradient space, centered at (½, ½).
function webRadialGradientPaint({ centerX, centerY, stops,
  radiusX = Math.SQRT2 * Math.max(centerX, 1 - centerX), radiusY = Math.SQRT2 * Math.max(centerY, 1 - centerY) }) {
  const scaleX = 0.5 / radiusX, scaleY = 0.5 / radiusY;
  return { type: 'GRADIENT_RADIAL', gradientTransform: [[scaleX, 0, 0.5 - centerX * scaleX], [0, scaleY, 0.5 - centerY * scaleY]],
    gradientStops: webGradientStops(stops) };
}

function webTextGradientPaint(gradient) {
  const angle = (gradient.angle - 90) * Math.PI / 180;
  const cosine = Math.cos(angle), sine = Math.sin(angle);
  return { type: 'GRADIENT_LINEAR',
    gradientTransform: [[cosine, sine, 0.5 - (cosine + sine) / 2],
      [-sine, cosine, 0.5 + (sine - cosine) / 2]],
    gradientStops: webGradientStops(gradient.stops) };
}

function webValidateSvgReferences(svg) {
  const clipRefs = [...svg.matchAll(/\bclip-path="url\(#([A-Za-z_][A-Za-z0-9_.-]{0,79})\)"/g)].map(match => match[1]);
  const gradientRefs = [...svg.matchAll(/\b(?:fill|stroke)="url\(#([A-Za-z_][A-Za-z0-9_.-]{0,79})\)"/g)].map(match => match[1]);
  const withoutLocalRefs = svg.replace(/\bclip-path="url\(#[A-Za-z_][A-Za-z0-9_.-]{0,79}\)"/g, '')
    .replace(/\b(?:fill|stroke)="url\(#[A-Za-z_][A-Za-z0-9_.-]{0,79}\)"/g, '');
  if (/url\s*\(/i.test(withoutLocalRefs)) throw Error('Unsafe external SVG paint reference');
  const clipIds = [...svg.matchAll(/<clipPath\b[^>]*\bid="([A-Za-z_][A-Za-z0-9_.-]{0,79})"/g)].map(match => match[1]);
  const gradientIds = [...svg.matchAll(/<(?:linearGradient|radialGradient)\b[^>]*\bid="([A-Za-z_][A-Za-z0-9_.-]{0,79})"/g)].map(match => match[1]);
  const allIds = [...clipIds, ...gradientIds];
  if (new Set(allIds).size !== allIds.length || clipRefs.some(id => !clipIds.includes(id))
      || gradientRefs.some(id => !gradientIds.includes(id))) throw Error('Unresolved or duplicate SVG local reference');
}

function webValidate(plan) {
  const design = plan.web_design;
  if (design?.schema !== 'draftmaru-web-design-v1' || !Array.isArray(design.screens) || !design.screens.length) {
    throw Error('Pinned web screen graph required');
  }
  const screenIds = new Set();
  for (const screen of design.screens) {
    if (screenIds.has(screen.id)) throw Error('Duplicate web screen ID');
    screenIds.add(screen.id);
    if (typeof screen.id !== 'string' || !screen.id.startsWith('WEB-') || !screen.layout || !Array.isArray(screen.elements)
        || !Number.isFinite(screen.layout.width) || !Number.isFinite(screen.layout.height)
        || screen.layout.width <= 0 || screen.layout.height <= 0 || screen.layout.width > 32768 || screen.layout.height > 32768) {
      throw Error('Invalid screen node');
    }
    for (const element of screen.elements) {
      const box = element.box;
      if (!['frame', 'text', 'component', 'image', 'video', 'vector', 'annotation'].includes(element.kind)
          || !box || !['x', 'y', 'width', 'height'].every(key => Number.isFinite(box[key]))
          || Math.abs(box.x) > 100000 || Math.abs(box.y) > 100000 || box.width < 0 || box.height < 0
          || box.width > 32768 || box.height > 32768) {
        throw Error('Invalid screen element');
      }
      const tiled = element.objectFit === 'tile' && element.tileScale > 0 && element.tileScale <= 100;
      if (element.kind === 'image' && !tiled && (element.tileScale !== undefined || !['cover', 'contain'].includes(element.objectFit || 'cover'))) throw Error('Unsupported image object fit');
      const paint = element.paint || {};
      if (paint.borderRadius > 1_000_000_000 || paint.borderWidth > 128 || paint.opacity > 1) throw Error('Paint exceeds native frame limits');
      if (paint.radialGradient && !webRadialGeometry(paint.radialGradient)) throw Error('Radial gradient needs a bounded center and radii');
      if (paint.blendMode !== undefined && !WEB_BLEND_MODES.includes(paint.blendMode)) throw Error('Unsupported blend mode');
      if (element.turn !== undefined && (element.kind !== 'image' || !Array.isArray(element.turn) || element.turn.length !== 4
        || element.turn.some(value => !Number.isFinite(value) || Math.abs(value) > 100))) throw Error('Invalid turned image');
      if (paint.cornerRadii !== undefined && (!Array.isArray(paint.cornerRadii) || paint.cornerRadii.length !== 4 || paint.borderRadius !== undefined
        || paint.cornerRadii.some(value => !Number.isFinite(value) || value < 0 || value > 32768))) throw Error('Four bounded corner radii required');
      if (paint.borderSides !== undefined && (!paint.borderSides || Object.keys(paint.borderSides).sort().join(',') !== 'bottom,left,right,top'
        || Object.values(paint.borderSides).some(value => !Number.isFinite(value) || value < 0 || value > 128)
        || !Object.values(paint.borderSides).some(value => value > 0)
        || paint.borderWidth !== undefined || !/^#[\da-f]{6}(?:[\da-f]{2})?$/i.test(paint.borderColor || ''))) throw Error('Invalid directional borders');
      if (paint.borderSideColors !== undefined && (!paint.borderSides || !paint.borderSideColors
        || Object.keys(paint.borderSideColors).sort().join(',') !== 'bottom,left,right,top'
        || Object.entries(paint.borderSideColors).some(([side, value]) => (value === null) !== (paint.borderSides[side] === 0)
          || (value !== null && !/^#[\da-f]{6}(?:[\da-f]{2})?$/i.test(value))))) throw Error('Invalid directional border colors');
      if (paint.effects !== undefined && (!Array.isArray(paint.effects) || paint.effects.length > 8 || paint.effects.some(effect =>
        !effect || !['DROP_SHADOW', 'INNER_SHADOW', 'LAYER_BLUR', 'BACKGROUND_BLUR'].includes(effect.type)
        || ((effect.type === 'LAYER_BLUR' || effect.type === 'BACKGROUND_BLUR') ? Object.keys(effect).sort().join(',') !== 'radius,type' || !Number.isFinite(effect.radius) || effect.radius < 0 || effect.radius > 100
          : Object.keys(effect).sort().join(',') !== 'blur,color,spread,type,x,y'
            || !['x', 'y', 'blur', 'spread'].every(key => Number.isFinite(effect[key]) && Math.abs(effect[key]) <= 1000)
            || effect.blur < 0 || !/^#[\da-f]{6}(?:[\da-f]{2})?$/i.test(effect.color))))) throw Error('Invalid native effects');
      if (paint.alphaMask !== undefined && (!paint.alphaMask || Object.keys(paint.alphaMask).sort().join(',') !== 'angle,stops'
        || ![90, 180].includes(paint.alphaMask.angle) || !Array.isArray(paint.alphaMask.stops)
        || paint.alphaMask.stops.length < 2 || paint.alphaMask.stops.length > 16
        || paint.alphaMask.stops.some((stop, index, stops) => !stop || Object.keys(stop).sort().join(',') !== 'color,position'
          || !Number.isFinite(stop.position) || stop.position < 0 || stop.position > 1
          || (index > 0 && stop.position < stops[index - 1].position)
          || !/^#[\da-f]{6}(?:[\da-f]{2})?$/i.test(stop.color)))) throw Error('Invalid linear alpha mask');
      if (paint.alphaMasks !== undefined && (paint.alphaMask !== undefined || paint.alphaMaskComposite !== 'intersect'
        || !Array.isArray(paint.alphaMasks) || paint.alphaMasks.length < 1 || paint.alphaMasks.length > 8
        || paint.alphaMasks.some(mask => {
          if (!mask || !['linear', 'radial'].includes(mask.kind) || !Array.isArray(mask.stops)
              || mask.stops.length < 2 || mask.stops.length > 16) return true;
          const keys = mask.kind === 'linear' ? 'angle,kind,stops' : `centerX,centerY,kind,${mask.radiusX === undefined ? '' : 'radiusX,radiusY,'}stops`;
          if (Object.keys(mask).sort().join(',') !== keys
              || (mask.kind === 'linear' && ![90, 180].includes(mask.angle))
              || (mask.kind === 'radial' && !webRadialGeometry(mask))) return true;
          return mask.stops.some((stop, index, stops) => !stop || Object.keys(stop).sort().join(',') !== 'color,position'
            || !Number.isFinite(stop.position) || stop.position < 0 || stop.position > 1
            || (index > 0 && stop.position < stops[index - 1].position)
            || !/^#[\da-f]{6}(?:[\da-f]{2})?$/i.test(stop.color));
        }))) throw Error('Invalid intersecting CSS alpha masks');
      if (paint.alphaMaskComposite !== undefined && paint.alphaMasks === undefined) throw Error('CSS mask composite requires explicit mask layers');
      if (element.kind === 'image' && (!element.asset || !/^[a-f0-9]{64}$/.test(element.asset.sha256)
          || !['image/png', 'image/jpeg', 'image/webp'].includes(element.asset.mimeType))) throw Error('Image needs a pinned raster hash and supported MIME type');
      if (element.kind === 'video' && (!element.asset || !/^[a-f0-9]{64}$/.test(element.asset.sha256)
          || !['video/mp4', 'video/webm'].includes(element.asset.mimeType)
          || !element.fallbackAsset || !/^[a-f0-9]{64}$/.test(element.fallbackAsset.sha256)
          || !['image/png', 'image/jpeg', 'image/webp'].includes(element.fallbackAsset.mimeType))) throw Error('Video needs pinned MP4/WebM bytes and a supported raster fallback');
      if (element.kind === 'component' && (typeof element.componentKey !== 'string' || !element.componentKey || element.componentKey.length > 160)) {
        throw Error('Component needs a bounded stable componentKey');
      }
      if (element.componentKey !== undefined && element.kind !== 'component' &&
          (element.kind !== 'image' || typeof element.componentKey !== 'string'
            || !/^[A-Za-z0-9][A-Za-z0-9_.:-]{0,159}$/.test(element.componentKey))) {
        throw Error('Shared image needs a bounded stable componentKey');
      }
      if (element.kind === 'vector' && (!element.svg || element.svg.length > 200000 || /<!|<\?|javascript:/i.test(element.svg))) {
        throw Error('Unsafe SVG vector');
      }
      if (element.kind === 'vector') webValidateSvgReferences(element.svg);
      if (element.kind === 'text' && typeof element.text?.characters !== 'string') throw Error('Text element needs observed characters');
      const text = element.text || {};
      if (text.breakBefore !== undefined && (element.kind !== 'text' || !['space', 'none', 'hard'].includes(text.breakBefore))) {
        throw Error('Invalid captured text break');
      }
      if ((text.italic ?? true) !== true || !['underline', 'line-through', undefined].includes(text.textDecoration)) throw Error('Unsupported text slant or line');
      if (text.letterSpacing !== undefined && !Number.isFinite(text.letterSpacing)) throw Error('Text letter spacing must be finite pixels');
      if (text.paintApproximation !== undefined && (text.paintApproximation !== 'first-gradient-stop'
          || !/^#[\da-f]{6}(?:[\da-f]{2})?$/i.test(text.color || ''))) throw Error('Text gradient approximation needs a visible literal color');
      if (text.linearGradient !== undefined) {
        const gradient = text.linearGradient;
        if (text.color !== undefined || text.paintApproximation !== undefined || !gradient || !Number.isFinite(gradient.angle)
            || !Array.isArray(gradient.stops) || gradient.stops.length < 2 || gradient.stops.length > 16
            || gradient.stops.some((stop, index, stops) => !Number.isFinite(stop.position) || stop.position < 0 || stop.position > 1
              || (index > 0 && stop.position < stops[index - 1].position)
              || !/^#[\da-f]{6}(?:[\da-f]{2})?$/i.test(stop.color))) throw Error('Invalid captured text gradient');
      }
    }
  }
  webValidateImageComponentFamilies(design);
  if ([design.carousel, design.tabs, design.disclosure].filter(value => value !== undefined).length > 1) throw Error('One observed interaction per web design plan');
  if (design.carousel !== undefined) webCarouselValidate(design);
  if (design.tabs !== undefined) webTabsValidate(design);
  if (design.disclosure !== undefined) webDisclosureValidate(design);
  if (design.preview_width !== undefined && (!Number.isInteger(design.preview_width) || design.preview_width < 360 || design.preview_width > 480)) {
    throw Error('Preview width must be between 360 and 480 pixels');
  }
  if (!design.assets || typeof design.assets !== 'object' || Array.isArray(design.assets)) throw Error('Embedded image asset map required');
  const assetHashes = new Set(Object.keys(design.assets));
  for (const screen of design.screens) for (const element of screen.elements) {
    if (element.kind === 'image' && (!assetHashes.has(element.asset.sha256) || typeof design.assets[element.asset.sha256] !== 'string')) {
      throw Error(`Image ${element.id} has no embedded content for its pinned hash`);
    }
    if (element.kind === 'video' && [element.asset.sha256, element.fallbackAsset.sha256].some(hash =>
      !assetHashes.has(hash) || typeof design.assets[hash] !== 'string')) throw Error(`Video ${element.id} has no embedded source or fallback content`);
  }
}

function webValidateImageComponentFamilies(design) {
  const families = new Map();
  for (const screen of design.screens) {
    const byId = new Map(screen.elements.map(element => [element.id, element]));
    for (const element of screen.elements) {
      if (element.kind !== 'image' || element.componentKey === undefined) continue;
      const ancestors = (element.path || []).map(id => {
        const parent = byId.get(id);
        return [parent.box, parent.clipsContent === true, parent.paint || {}];
      });
      const signature = JSON.stringify([element.asset.sha256, element.asset.mimeType, element.objectFit || 'cover',
        element.box.width, element.box.height, element.paint || {}, ancestors]);
      const rows = families.get(element.componentKey) || [];
      rows.push({screenId: screen.id, signature});
      families.set(element.componentKey, rows);
    }
  }
  for (const [key, rows] of families) {
    if (rows.length < 2 || new Set(rows.map(row => row.screenId)).size !== rows.length
        || new Set(rows.map(row => row.signature)).size !== 1) throw Error(`Incompatible shared image family ${key}`);
  }
}

function webCarouselValidate(design) {
  const carousel = design.carousel;
  const fail = () => { throw Error('Invalid graph carousel contract'); };
  if (!carousel || typeof carousel.frameKey !== 'string' || !/^[A-Za-z0-9][A-Za-z0-9_.:-]{0,119}$/.test(carousel.frameKey)
      || !Array.isArray(carousel.states) || carousel.states.length < 2 || carousel.states.length > 16
      || typeof carousel.initialState !== 'string' || (!carousel.wrap || typeof carousel.wrap.manual !== 'boolean' || typeof carousel.wrap.autoplay !== 'boolean')
      || !carousel.autoplay || typeof carousel.autoplay.enabled !== 'boolean'
      || !Number.isInteger(carousel.autoplay.intervalMs) || carousel.autoplay.intervalMs < 1000 || carousel.autoplay.intervalMs > 60000
      || !Array.isArray(carousel.transitions) || !carousel.transitions.length || carousel.transitions.length > 80) fail();
  const screens = new Set(design.screens.map(screen => screen.id));
  const states = new Map(), stateScreens = new Set();
  for (const [index, state] of carousel.states.entries()) {
    if (!state || typeof state.id !== 'string' || !/^[A-Za-z0-9][A-Za-z0-9_.:-]{0,119}$/.test(state.id)
        || !screens.has(state.screenId) || state.index !== index || states.has(state.id) || stateScreens.has(state.screenId)
        || !state.railBounds || !['x','y','width','height'].every(key => Number.isFinite(state.railBounds[key]))
        || state.railBounds.x < 0 || state.railBounds.y < 0 || state.railBounds.width <= 0 || state.railBounds.height <= 0) fail();
    const screen = design.screens.find(item => item.id === state.screenId);
    if (state.railBounds.x + state.railBounds.width > screen.layout.width
        || state.railBounds.y + state.railBounds.height > screen.layout.height) fail();
    states.set(state.id, state);
    stateScreens.add(state.screenId);
  }
  if (!states.has(carousel.initialState)) fail();
  const ids = new Set(), edges = new Set(), triggers = new Set();
  for (const edge of carousel.transitions) {
    if (!edge || typeof edge.id !== 'string' || ids.has(edge.id) || !states.has(edge.from) || !states.has(edge.to)
        || !['next', 'previous', 'swipe_left', 'swipe_right', 'autoplay'].includes(edge.trigger)) fail();
    ids.add(edge.id);
    triggers.add(edge.trigger);
    const key = `${edge.from}/${edge.trigger}`;
    if (edges.has(key)) fail();
    edges.add(key);
  }
  if (triggers.has('autoplay') !== carousel.autoplay.enabled) fail();
  const wrap = carousel.wrap;
  for (const state of states.values()) {
    const i = state.index, next = carousel.states[(i + 1) % carousel.states.length], previous = carousel.states[(i + carousel.states.length - 1) % carousel.states.length];
    const expected = [
      ...(carousel.controls?.nextElementId ? [['next', wrap.manual || i < carousel.states.length - 1 ? next : state]] : []),
      ...(triggers.has('swipe_left') ? [['swipe_left', wrap.manual || i < carousel.states.length - 1 ? next : state]] : []),
      ...(carousel.controls?.previousElementId ? [['previous', wrap.manual || i > 0 ? previous : state]] : []),
      ...(triggers.has('swipe_right') ? [['swipe_right', wrap.manual || i > 0 ? previous : state]] : []),
    ];
    if ((!carousel.controls?.nextElementId && edges.has(`${state.id}/next`))
        || (!carousel.controls?.previousElementId && edges.has(`${state.id}/previous`))) fail();
    for (const [trigger, target] of expected) if (!edges.has(`${state.id}/${trigger}`)
        || !carousel.transitions.some(edge => edge.from === state.id && edge.trigger === trigger && edge.to === target.id)) fail();
    if (carousel.autoplay.enabled && (!edges.has(`${state.id}/autoplay`)
        || !carousel.transitions.some(edge => edge.from === state.id && edge.trigger === 'autoplay'
          && edge.to === (wrap.autoplay || i < carousel.states.length - 1 ? next.id : state.id)))) fail();
  }
  if (carousel.controls !== undefined && (!carousel.controls || Object.keys(carousel.controls).some(key =>
    !['nextElementId', 'previousElementId'].includes(key)) || Object.values(carousel.controls).some(value => typeof value !== 'string'))) fail();
  if (carousel.controls?.nextElementId && carousel.controls.nextElementId === carousel.controls.previousElementId) fail();
  for (const elementId of Object.values(carousel.controls || {})) {
    if (carousel.states.some(state => !design.screens.find(screen => screen.id === state.screenId).elements.some(element => element.id === elementId))) fail();
  }
}

function webTabsValidate(design) {
  const tabs = design.tabs;
  const fail = () => { throw Error('Invalid graph tabs contract'); };
  const key = /^[A-Za-z0-9][A-Za-z0-9_.:-]{0,119}$/;
  if (!tabs || !key.test(tabs.frameKey || '') || !Array.isArray(tabs.states) || tabs.states.length < 2 || tabs.states.length > 16
      || !Array.isArray(tabs.transitions) || !tabs.transitions.length || tabs.transitions.length > 80) fail();
  const screens = new Map(design.screens.map(screen => [screen.id, screen]));
  const states = new Map();
  for (const [index, state] of tabs.states.entries()) {
    if (!state || !key.test(state.id || '') || state.index !== index || states.has(state.id) || !screens.has(state.screenId)
        || [...states.values()].some(other => other.screenId === state.screenId)) fail();
    states.set(state.id, state);
  }
  if (!states.has(tabs.initialState)) fail();
  const ids = new Set(), controls = new Set();
  for (const edge of tabs.transitions) {
    if (!edge || !key.test(edge.id || '') || ids.has(edge.id) || !states.has(edge.from) || !states.has(edge.to) || edge.from === edge.to
        || edge.trigger !== 'click' || edge.observed !== true || controls.has(edge.from + '/' + edge.controlElementId)
        || !screens.get(states.get(edge.from).screenId).elements.some(element => element.id === edge.controlElementId
          && (WEB_TAB_TARGETS.elementKinds.includes(element.kind) || (element.kind === 'component' && WEB_TAB_TARGETS.componentKeys.includes(element.componentKey)))
          && element.box.x >= 0 && element.box.y >= 0 && element.box.width > 0 && element.box.height > 0
          && element.box.x + element.box.width <= screens.get(states.get(edge.from).screenId).layout.width + 1
          && element.box.y + element.box.height <= screens.get(states.get(edge.from).screenId).layout.height + 1)) fail();
    ids.add(edge.id);
    controls.add(edge.from + '/' + edge.controlElementId);
  }
}

function webDisclosureValidate(design) {
  const disclosure = design.disclosure;
  const fail = () => { throw Error('Invalid graph disclosure contract'); };
  const key = /^[A-Za-z0-9][A-Za-z0-9_.:-]{0,119}$/;
  const validKey = value => typeof value === 'string' && key.test(value);
  if (!disclosure || typeof disclosure !== 'object' || Array.isArray(disclosure)) fail();
  const {items} = disclosure;
  if (!validKey(disclosure.frameKey) || disclosure.mode !== 'single-collapsible'
      || !Array.isArray(items) || items.length < 2 || items.length > 16
      || items.some(item => typeof item !== 'string' || !item.trim().length || item.length > 160)
      || !Array.isArray(disclosure.states) || disclosure.states.length < 2 || disclosure.states.length > 16
      || !Array.isArray(disclosure.transitions) || !disclosure.transitions.length || disclosure.transitions.length > 80) fail();
  const itemsSet = new Set(items);
  if (itemsSet.size !== items.length) fail();
  const screens = new Map(design.screens.map(screen => [screen.id, screen]));
  const states = new Map(), stateScreens = new Set(), expandedItems = new Set();
  for (const [index, state] of disclosure.states.entries()) {
    if (!state || typeof state !== 'object' || !validKey(state.id) || state.index !== index || states.has(state.id)
        || typeof state.screenId !== 'string' || !screens.has(state.screenId) || stateScreens.has(state.screenId)
        || typeof state.label !== 'string' || !state.label.trim().length || state.label.length > 160
        || (state.expandedItem !== null && !itemsSet.has(state.expandedItem)) || expandedItems.has(state.expandedItem)) fail();
    if (state.expandedItem !== null) {
      if (state.label !== state.expandedItem || typeof state.answerSha256 !== 'string' || !/^[a-f0-9]{64}$/.test(state.answerSha256)) fail();
    } else if (state.answerSha256 !== null) fail();
    states.set(state.id, state);
    stateScreens.add(state.screenId);
    expandedItems.add(state.expandedItem);
  }
  if (typeof disclosure.initialState !== 'string' || !states.has(disclosure.initialState)) fail();
  const ids = new Set(), controls = new Set(), itemClicks = new Set();
  const outgoing = new Map([...states.keys()].map(id => [id, []]));
  for (const edge of disclosure.transitions) {
    if (!edge || typeof edge !== 'object' || !validKey(edge.id) || ids.has(edge.id)
        || typeof edge.from !== 'string' || typeof edge.to !== 'string'
        || !states.has(edge.from) || !states.has(edge.to) || edge.from === edge.to
        || edge.trigger !== 'click' || edge.observed !== true || typeof edge.itemLabel !== 'string' || !itemsSet.has(edge.itemLabel)
        || typeof edge.controlElementId !== 'string') fail();
    const srcExp = states.get(edge.from).expandedItem, dstExp = states.get(edge.to).expandedItem;
    if (edge.action === 'open') {
      if (srcExp !== null || dstExp !== edge.itemLabel || edge.autoClosedItem !== null) fail();
    } else if (edge.action === 'close') {
      if (srcExp !== edge.itemLabel || dstExp !== null || edge.autoClosedItem !== null) fail();
    } else if (edge.action === 'switch') {
      if (srcExp === null || srcExp === edge.itemLabel || dstExp !== edge.itemLabel || edge.autoClosedItem !== srcExp) fail();
    } else fail();
    const controlKey = edge.from + '/' + edge.controlElementId, clickKey = edge.from + '\0' + edge.itemLabel;
    if (controls.has(controlKey) || itemClicks.has(clickKey)) fail();
    const sourceScreen = screens.get(states.get(edge.from).screenId), layout = sourceScreen.layout;
    if (!sourceScreen.elements.some(element => element.id === edge.controlElementId && element.kind === 'frame'
        && element.box.x >= 0 && element.box.y >= 0 && element.box.width > 0 && element.box.height > 0
        && element.box.x + element.box.width <= layout.width + 1 && element.box.y + element.box.height <= layout.height + 1)) fail();
    ids.add(edge.id);
    controls.add(controlKey);
    itemClicks.add(clickKey);
    outgoing.get(edge.from).push(edge.to);
  }
  const reached = new Set([disclosure.initialState]), queue = [disclosure.initialState];
  while (queue.length) {
    for (const next of outgoing.get(queue.pop())) if (!reached.has(next)) { reached.add(next); queue.push(next); }
  }
  if (reached.size !== states.size) fail();
}

function webNavigationReaction(destinationId, input, intervalMs) {
  const type = input === 'autoplay' ? 'AFTER_TIMEOUT' : input.startsWith('swipe_') ? 'ON_DRAG' : 'ON_CLICK';
  return { trigger: type === 'AFTER_TIMEOUT' ? {type, timeout: intervalMs / 1000} : {type},
    actions: [{type: 'NODE', destinationId, navigation: 'NAVIGATE',
      transition: type === 'ON_DRAG' ? {type: 'PUSH', direction: input === 'swipe_left' ? 'LEFT' : 'RIGHT',
        matchLayers: false, easing: {type: 'EASE_OUT'}, duration: 0.3} : null,
      resetScrollPosition: true}] };
}

// Persisted plugin-data key shared by carousel drag and tab click hotspots.
const WEB_HOTSPOT = 'draftmaru-carousel-hotspot';

function webCarouselRoutes(carousel, state, frames) {
  const rail = state.railBounds, half = Math.round(rail.width / 2);
  return carousel.transitions.filter(edge => edge.from === state.id).map(edge => {
    const dst = frames.get(edge.to);
    const reactions = edge.from !== edge.to && dst ? [webNavigationReaction(dst.id, edge.trigger, carousel.autoplay.intervalMs)] : [];
    if (edge.trigger === 'autoplay') return {kind:'timer', edge, reactions};
    if (edge.trigger === 'next' || edge.trigger === 'previous') {
      return {kind:'control', edge, reactions, elementId:carousel.controls[edge.trigger + 'ElementId']};
    }
    const left = edge.trigger === 'swipe_right', side = left ? 'left' : 'right';
    return {kind:'hotspot', edge, reactions, side, name:'Drag ' + side + ' · ' + state.id, key:carousel.frameKey + '/' + state.id + '/swipe-' + side,
      x:rail.x + (left ? 0 : half), y:rail.y, width:left ? half : rail.width - half, height:rail.height};
  });
}

// The browser swaps the panel without an animation, so each observed click navigates instantly. Figma timed out
// setting a reaction on a tab nested deep in a captured page, so the click lives on a top-level hotspot over its box.
function webTabsRoutes(tabs, state, frames, design) {
  const screen = design.screens.find(item => item.id === state.screenId);
  return tabs.transitions.filter(edge => edge.from === state.id).map(edge => {
    const dst = frames.get(edge.to), box = screen.elements.find(element => element.id === edge.controlElementId).box;
    const label = tabs.states.find(item => item.id === edge.to).label;
    return {kind:'hotspot', edge, name:'Click · ' + label, key:tabs.frameKey + '/' + state.id + '/' + edge.id,
      x:box.x, y:box.y, width:box.width, height:box.height, reactions:dst ? [webNavigationReaction(dst.id, 'click')] : []};
  });
}

function webDisclosureRoutes(disclosure, state, frames, design) {
  const screen = design.screens.find(item => item.id === state.screenId);
  return disclosure.transitions.filter(edge => edge.from === state.id).map(edge => {
    const dst = frames.get(edge.to), box = screen.elements.find(element => element.id === edge.controlElementId).box;
    const verb = edge.action === 'close' ? 'Close' : edge.action === 'switch' ? 'Switch' : 'Open';
    return {kind:'hotspot', edge, name:(verb + ' · ' + edge.itemLabel).slice(0, 100), key:disclosure.frameKey + '/' + state.id + '/' + edge.id,
      x:box.x, y:box.y, width:box.width, height:box.height, reactions:dst ? [webNavigationReaction(dst.id, 'click')] : []};
  });
}

// One observed state graph per plan. The plugin-data keys stay per kind so 0.33 carousel frames keep reading as current.
const WEB_INTERACTIONS = {
  carousel: {groupKey:'draftmaruCarouselKey', stateKey:'draftmaruCarouselState', flowName:'Carousel', routes:webCarouselRoutes},
  tabs: {groupKey:'draftmaruTabsKey', stateKey:'draftmaruTabsState', flowName:'Tabs', routes:webTabsRoutes},
  disclosure: {groupKey:'draftmaruDisclosureKey', stateKey:'draftmaruDisclosureState', flowName:'FAQ', routes:webDisclosureRoutes},
};

function webInteraction(design) {
  const kind = Object.keys(WEB_INTERACTIONS).find(name => design[name] !== undefined);
  return kind ? {kind, contract:design[kind], ...WEB_INTERACTIONS[kind]} : null;
}

function webInteractionFrames(page, design, contract) {
  const byKey = new Map(page.children.map(node => [node.getPluginData(WEB_DESIGN_KEY), node]));
  return new Map(contract.states.map(state => [state.id, byKey.get(design.graph_id + '/' + state.screenId)]));
}

// Compare the interaction fields we author. The editor also supplies legacy aliases and optional defaults.
function webReactionComparable(reactions) {
  return reactions.map(r => ({type:r.trigger?.type, timeout:r.trigger?.timeout ?? null,
    actions:(r.actions || []).map(a => ({type:a.type, navigation:a.navigation, destination:a.destinationId,
      reset:a.resetScrollPosition ?? true, transition:a.transition ? {type:a.transition.type,
        direction:a.transition.direction, easing:a.transition.easing?.type, duration:Math.round(a.transition.duration * 1000),
        matchLayers:a.transition.matchLayers ?? false} : null}))}));
}

function webInteractionTarget(frame, route) {
  if (route.kind === 'timer') return frame;
  const nodes = route.kind === 'control'
    ? frame.findAll(n => n.getPluginData(WEB_ELEMENT_ID) === route.elementId)
    : frame.children.filter(n => n.getPluginData(WEB_HOTSPOT) === route.key);
  return nodes.length === 1 ? nodes[0] : null;
}

function webInteractionRead(figma, plan) {
  const design = plan.web_design, interaction = webInteraction(design);
  if (!interaction) return null;
  const {contract, routes: routesFor} = interaction;
  const frames = webInteractionFrames(figma.currentPage, design, contract);
  const states = contract.states.map(state => {
    const frame = frames.get(state.id);
    const result = {state_id:state.id, screen_id:state.screenId, frame_id:frame?.id || null,
      title:state.label || design.screens.find(s => s.id === state.screenId).title, status:frame?'current':'missing',
      reactions:[], hotspots:[], controls:[]};
    if (!frame) return result;
    const routes = routesFor(contract, state, frames, design);
    if (frame.getPluginData(interaction.stateKey) !== state.id
        || frame.getPluginData(interaction.groupKey) !== contract.frameKey
        || frame.children.filter(n => n.getPluginData(WEB_HOTSPOT)).length !== routes.filter(r => r.kind==='hotspot').length
        || (!routes.some(r=>r.kind==='timer') && frame.reactions?.length)) result.status='changed';
    for (const route of routes) {
      const node = webInteractionTarget(frame, route);
      const actual = node?.reactions || [];
      const entry = {edge_id:route.edge.id, node_id:node?.id || null, input:route.edge.trigger,
        trigger:actual[0]?.trigger?.type || null, timeout:actual[0]?.trigger?.timeout ?? null,
        destination_id:actual[0]?.actions?.[0]?.destinationId || null, transition:actual[0]?.actions?.[0]?.transition || null,
        boundary:route.edge.from === route.edge.to, status:'current'};
      if (!node || JSON.stringify(webReactionComparable(actual)) !== JSON.stringify(webReactionComparable(route.reactions))) entry.status='changed';
      if (route.kind === 'hotspot') {
        Object.assign(entry, {...(route.side ? {side:route.side} : {}),x:node?.x,y:node?.y,width:node?.width,height:node?.height});
        if (!node || node.type!=='FRAME' || node.visible===false || node.opacity!==0 || node.children.length
            || ['x','y','width','height'].some(k => Math.abs(entry[k]-route[k])>.01)) entry.status='changed';
        result.hotspots.push(entry);
      } else if (route.kind === 'control') {
        result.controls.push({...entry, element_id:route.elementId});
      } else result.reactions.push(entry);
      if (entry.status!=='current') result.status='changed';
    }
    return result;
  });
  const initial = frames.get(contract.initialState);
  const start = (figma.currentPage.flowStartingPoints || []).find(point => point.nodeId===initial?.id);
  return {frame_key:contract.frameKey,status:states.every(s=>s.status==='current')&&start?'current':states.some(s=>s.status==='missing')?'missing':'changed',
    initial_state:contract.initialState,flow_start_node_id:initial?.id || null,
    flow_start:{node_id:start?.nodeId || null,name:start?.name || null,status:start?'current':'missing'},
    states,...(contract.autoplay ? {autoplay:webClone(contract.autoplay),wrap:webClone(contract.wrap)} : {})};
}

async function webInteractionApply(figma, plan, created) {
  const page=figma.currentPage, design=plan.web_design, interaction=webInteraction(design);
  if (!interaction) return null;
  const {contract, routes: routesFor} = interaction;
  const frames=webInteractionFrames(page,design,contract);
  const before=webInteractionRead(figma,plan);
  // Only newly authored state frames can receive listeners. Existing edits remain inspectable.
  for (const state of before.states) {
    if (!created.has(state.frame_id) && state.status!=='current')
      throw Error('Prototype interaction changed on '+state.screen_id+'; preserving the edited frame');
  }
  const initial=frames.get(contract.initialState);
  if (!created.has(initial.id) && before.flow_start.status!=='current') throw Error('Prototype flow start changed; preserving its current configuration');
  for (const state of contract.states) {
    const frame=frames.get(state.id);
    if (!created.has(frame.id)) continue;
    for (const route of routesFor(contract,state,frames,design)) {
      let node;
      if (route.kind==='hotspot') {
        node=figma.createFrame();frame.appendChild(node);node.name=route.name;
        node.resize(route.width,route.height);node.x=route.x;node.y=route.y;node.fills=[];node.strokes=[];node.opacity=0;
        node.setPluginData(WEB_HOTSPOT,route.key);
        if (route.side) node.setPluginData('draftmaru-carousel-side',route.side);
      } else node=webInteractionTarget(frame,route);
      if (!node) throw Error('Missing prototype source for '+route.edge.id);
      // At a physical boundary, staying put is represented by the absence of a navigation reaction.
      if (route.reactions.length) {
        try { await node.setReactionsAsync(route.reactions); }
        catch (error) { throw Error('Figma rejected '+state.id+'/'+route.edge.trigger+': '+String(error.message||error)); }
      }
    }
    frame.setPluginData(interaction.groupKey,contract.frameKey);frame.setPluginData(interaction.stateKey,state.id);
  }
  if (!(page.flowStartingPoints || []).some(start=>start.nodeId===initial.id)) {
    page.flowStartingPoints=[...(page.flowStartingPoints || []),{nodeId:initial.id,name:contract.label || interaction.flowName+' · '+contract.frameKey}];
  }
  const observed=webInteractionRead(figma,plan);
  if (observed.status!=='current') throw Error('Native prototype interactions differ after linking: '+JSON.stringify(observed).slice(0,900));
  return observed;
}

function webSceneValue(node, includeTextStyle = true, includeMaskState = true) {
  const plain = value => {
    try { return JSON.parse(JSON.stringify(value)); }
    catch (_) { return String(value); }
  };
  const paints = value => Array.isArray(value) ? value.map(paint => ({
    type: paint.type, color: plain(paint.color), opacity: paint.opacity, visible: paint.visible, videoHash: paint.videoHash,
    blendMode: paint.blendMode, scaleMode: paint.scaleMode, imageHash: paint.imageHash,
    imageTransform: plain(paint.imageTransform), rotation: paint.rotation, filters: plain(paint.filters),
    gradientStops: plain(paint.gradientStops), gradientTransform: plain(paint.gradientTransform),
  })) : null;
  const scene = {
    type: node.type,
    name: node.name,
    x: node.x,
    y: node.y,
    width: node.width,
    height: node.height,
    opacity: node.opacity,
    visible: node.visible,
    locked: node.locked,
    rotation: node.rotation,
    fills: paints(node.fills),
    strokes: paints(node.strokes),
    effects: plain(node.effects),
    strokeWeight: node.strokeWeight,
    // Per-side weights only when they differ, so uniform strokes keep their earlier fingerprint.
    ...(typeof node.strokeWeight !== 'number' && typeof node.strokeTopWeight === 'number'
      ? { strokeSides: [node.strokeTopWeight, node.strokeRightWeight, node.strokeBottomWeight, node.strokeLeftWeight] } : {}),
    strokeAlign: node.strokeAlign,
    cornerRadius: node.cornerRadius,
    corners: ['topLeftRadius','topRightRadius','bottomLeftRadius','bottomRightRadius'].map(key => node[key]),
    boundVariables: plain(node.boundVariables),
    fillStyleId: node.fillStyleId,
    strokeStyleId: node.strokeStyleId,
    effectStyleId: node.effectStyleId,
    clipsContent: node.clipsContent,
    // Preserve the key order of unversioned snapshots when mask state is included.
    ...(includeMaskState === 'unversioned' ? { isMask: node.isMask, maskType: node.maskType } : {}),
    webComponentMainId: node.getPluginData?.(WEB_COMPONENT_MAIN) || null,
    layoutMode: node.layoutMode,
    paddingLeft: node.paddingLeft,
    paddingRight: node.paddingRight,
    paddingTop: node.paddingTop,
    paddingBottom: node.paddingBottom,
  };
  if (includeMaskState === true) {
    scene.isMask = node.isMask;
    scene.maskType = node.maskType;
  }
  if (includeTextStyle) scene.webTextStyle = node.getPluginData?.(WEB_TEXT_STYLE) || null;
  if (node.type === 'TEXT') {
    scene.characters = node.characters;
    scene.fontName = typeof node.fontName === 'object' ? node.fontName : String(node.fontName);
    scene.fontSize = typeof node.fontSize === 'number' ? node.fontSize : null;
    scene.fontStyle = node.fontStyle;
    scene.textStyleId = node.textStyleId;
    scene.lineHeight = plain(node.lineHeight);
    scene.letterSpacing = plain(node.letterSpacing);
    scene.textAlignHorizontal = node.textAlignHorizontal;
    scene.textAlignVertical = node.textAlignVertical;
    scene.textAutoResize = node.textAutoResize;
    scene.textTruncation = node.textTruncation;
    scene.textDecoration = node.textDecoration;
    scene.textCase = node.textCase;
    scene.paragraphIndent = node.paragraphIndent;
    scene.paragraphSpacing = node.paragraphSpacing;
    scene.leadingTrim = node.leadingTrim;
    if (typeof node.getStyledTextSegments === 'function') {
      scene.textSegments = node.getStyledTextSegments([
        'fontName','fontSize','fills','textDecoration','letterSpacing','lineHeight','textCase','boundVariables',
      ]).map(segment => ({
        start: segment.start, end: segment.end, fontName: plain(segment.fontName), fontSize: segment.fontSize,
        fills: paints(segment.fills), textDecoration: segment.textDecoration, letterSpacing: plain(segment.letterSpacing),
        lineHeight: plain(segment.lineHeight), textCase: segment.textCase, boundVariables: plain(segment.boundVariables),
      }));
    }
  }
  if ('children' in node) scene.children = node.children.filter(child => child.getPluginData?.(WEB_HOTSPOT) === '')
    .map(child => webSceneValue(child, includeTextStyle, includeMaskState));
  return scene;
}

// An import checks a frame six times, and mostly nothing changed. Comparing two texts takes far less time than the digest of one.
let webLastScene = { source: null, hash: null };
function webSceneHash(node, includeTextStyle = true, includeMaskState = true) {
  const scene = webSceneValue(node, includeTextStyle, includeMaskState);
  // Since version 3, the place of the frame belongs to the person who arranges the page.
  if (node.getPluginData(WEB_SCENE_VERSION) === '3') scene.x = scene.y = null;
  const source = JSON.stringify(scene);
  if (source === webLastScene.source) return webLastScene.hash;
  const states = [2166136261, 2246822519, 3266489917, 668265263];
  for (let index = 0; index < source.length; index++) {
    const code = source.charCodeAt(index);
    for (let state = 0; state < states.length; state++) {
      states[state] = Math.imul(states[state] ^ (code + state * 31), 16777619 + state * 2) >>> 0;
    }
  }
  webLastScene = { source, hash: `${source.length}:${states.map(value => value.toString(16).padStart(8, '0')).join('')}` };
  return webLastScene.hash;
}

function webSceneMatches(node) {
  const stored = node.getPluginData(WEB_SCENE_HASH);
  if (['2', '3'].includes(node.getPluginData(WEB_SCENE_VERSION))) {
    return stored === webSceneHash(node) || stored === webSceneHash(node, false);
  }
  // Unversioned imports can still carry the current exact scene digest. This
  // proves the mask state itself before trying older digests that omit masks.
  if (stored === webSceneHash(node) || stored === webSceneHash(node, true, 'unversioned')) return true;
  if (node.findAll(candidate => candidate.isMask === true).length) return false;
  return stored === webSceneHash(node, true, false) || stored === webSceneHash(node, false, false);
}

function webNodePaint(node, element) {
  const paint = element.paint || {};
  if (paint.radialGradient) {
    const fill = webRadialGradientPaint(paint.radialGradient);
    node.fills = paint.background ? [webSolid(paint.background), fill] : [fill];
  }
  else if (paint.linearGradient) {
    // CSS draws the line through the center, as long as the box is in that direction. Figma counts both sides of the box as 1.
    const { angle, stops } = paint.linearGradient, { width, height } = element.box;
    const sine = Math.sin(angle * Math.PI / 180), cosine = Math.cos(angle * Math.PI / 180);
    const length = Math.abs(width * sine) + Math.abs(height * cosine);
    const row = (x, y) => [x / length, y / length, 0.5 - (x + y) / (2 * length)];
    const fill = { ...webTextGradientPaint({ angle, stops }),
      gradientTransform: [row(width * sine, -height * cosine), row(width * cosine, height * sine)] };
    node.fills = paint.background ? [webSolid(paint.background), fill] : [fill];
  }
  else if (paint.background) node.fills = [webSolid(paint.background)];
  else if (node.type === 'RECTANGLE' || node.type === 'FRAME' || node.type === 'COMPONENT') node.fills = [];
  webStrokes(node, paint);
  webCorners(node, paint, element.box);
  if (Number.isFinite(paint.opacity)) node.opacity = paint.opacity;
  if (paint.blendMode) node.blendMode = paint.blendMode;
  if (Array.isArray(paint.effects)) node.effects = webNativeEffects(paint.effects);
}

// One radius for all corners, or four from the top left clockwise.
function webCorners(node, paint, box) {
  if (paint.cornerRadii) [node.topLeftRadius, node.topRightRadius, node.bottomRightRadius, node.bottomLeftRadius] = paint.cornerRadii;
  else if (Number.isFinite(paint.borderRadius)) node.cornerRadius = Math.min(paint.borderRadius, box.width / 2, box.height / 2);
}

function webStrokes(node, paint) {
  if (paint.borderColor && paint.borderWidth > 0) {
    node.strokes = [webSolid(paint.borderColor)];
    node.strokeWeight = paint.borderWidth;
  } else if (paint.borderColor && paint.borderSides && !(paint.borderSideColors && node.type === 'FRAME')) {
    // A CSS border sits inside the border box, one side at a time.
    node.strokes = [webSolid(paint.borderColor)];
    node.strokeAlign = 'INSIDE';
    node.strokeTopWeight = paint.borderSides.top;
    node.strokeRightWeight = paint.borderSides.right;
    node.strokeBottomWeight = paint.borderSides.bottom;
    node.strokeLeftWeight = paint.borderSides.left;
  }
}

// Unequal solid side colors: one fill per painted edge inside the border box, beneath the frame's content.
function webBorderEdges(figma, frame, element, created) {
  const sides = element.paint?.borderSides, colors = element.paint?.borderSideColors;
  if (!sides || !colors || frame.type !== 'FRAME') return;
  const { width, height } = element.box;
  const middle = Math.max(0, height - sides.top - sides.bottom);
  const edges = { top: [0, 0, width, sides.top], right: [width - sides.right, sides.top, sides.right, middle],
    bottom: [0, height - sides.bottom, width, sides.bottom], left: [0, sides.top, sides.left, middle] };
  for (const side of ['top', 'right', 'bottom', 'left']) {
    if (!colors[side] || !(sides[side] > 0)) continue;
    const [x, y, w, h] = edges[side];
    const edge = figma.createRectangle();
    created.add(edge);
    edge.name = `Border ${side} · ${element.id}`;
    edge.resize(Math.max(0.01, w), Math.max(0.01, h));
    edge.x = x; edge.y = y;
    edge.fills = [webSolid(colors[side])];
    edge.strokes = [];
    edge.setPluginData(WEB_ELEMENT_ID, `${element.id}:border:${side}`);
    frame.appendChild(edge);
  }
}

function webNativeEffects(effects) {
  return effects.map(effect => (effect.type === 'LAYER_BLUR' || effect.type === 'BACKGROUND_BLUR')
    ? { type: effect.type, blurType: 'NORMAL', radius: effect.radius, visible: true }
    : { type: effect.type, offset: { x: effect.x, y: effect.y }, radius: effect.blur, spread: effect.spread,
      color: { ...webColor(effect.color).color, a: webColor(effect.color).opacity }, blendMode: 'NORMAL', visible: true });
}

function webImagePaint(node, element) {
  const paint = element.paint || {};
  webCorners(node, paint, element.box);
  if (Number.isFinite(paint.opacity)) node.opacity = paint.opacity;
  if (paint.blendMode) node.blendMode = paint.blendMode;
  if (Array.isArray(paint.effects)) node.effects = webNativeEffects(paint.effects);
  webStrokes(node, paint);
}

// The names that a page gives to the font of the system, and that font in Figma.
const WEB_FONT_ALIASES = { geistsans: ['geist'], systemui: ['sfpro', 'segoeui'], applesystem: ['sfpro'], blinkmacsystemfont: ['sfpro', 'segoeui'] };

function webFontStyle(text) {
  const upright = webUprightStyle(text);
  return !text.italic ? upright : upright === 'Regular' ? 'Italic' : `${upright} Italic`;
}

function webUprightStyle(text) {
  return ({ 100: 'Thin', 200: 'Extra Light', 300: 'Light', 400: 'Regular', 500: 'Medium',
    600: 'Semi Bold', 700: 'Bold', 800: 'Extra Bold', 900: 'Black' })[Number(text.fontWeight)] || 'Regular';
}

// Only compare explicit upright faces. A missing display weight is not a request for Regular.
function webNearestUpright(available, family, requested, fontKey) {
  const weights = {thin:100, extralight:200, ultralight:200, light:300, regular:400, normal:400,
    medium:500, semibold:600, demibold:600, bold:700, extrabold:800, ultrabold:800, heavy:800, black:900};
  const target = weights[fontKey(requested)];
  // Hiragino Sans exposes W0–W9 instead of named faces on macOS.
  const numbered = family === 'hiraginosans';
  if (!target || (target === 400 && !numbered)) return null;
  if (numbered) Object.assign(weights, {w0:100, w1:200, w2:250, w3:300, w4:400,
    w5:500, w6:600, w7:700, w8:800, w9:900});
  let best = null;
  for (const font of available) {
    if (fontKey(font.family) !== family) continue;
    const style = fontKey(font.style);
    if (!Object.prototype.hasOwnProperty.call(weights, style)) continue;
    const value = weights[style];
    const rank = 2 * Math.abs(value - target) + (target >= 600 ? -1 : 1) * Math.sign(value - target);
    if (!best || rank < best.rank || (rank === best.rank && style < best.style)) {
      best = { font, rank, style };
    }
  }
  return best?.font || null;
}

function webResolveFontMap(available, screens) {
  if (!Array.isArray(available) || available.length > 20000) throw Error('Figma font list exceeds the bounded typography verification limit');
  const requests = new Map();
  for (const screen of screens) for (const element of screen.elements) {
    if (element.kind !== 'text' && !(element.kind === 'component' && element.text) && element.kind !== 'annotation') continue;
    const text = element.kind === 'annotation' ? { fontFamily: 'Inter', fontWeight: 400 } : element.text;
    const family = text.fontFamily || 'Inter';
    const style = webFontStyle(text);
    const key = `${family}\0${style}`;
    if (!requests.has(key)) requests.set(key, { family, style, upright: webUprightStyle(text), key, requestedWeight: text.fontWeight ?? 400 });
  }
  const resolved = new Map();
  const fontKey = value => String(value).normalize('NFKC').toLowerCase().replace(/[\s_-]/g, '');
  for (const request of requests.values()) {
    const family = fontKey(request.family);
    const italic = request.style !== request.upright;
    const face = (name, style) => available.find(font => fontKey(font.family) === name && fontKey(font.style) === fontKey(style));
    // SF Pro says "Regular Italic", Helvetica says "Oblique".
    const wanted = name => face(name, request.style)
      || (italic && (face(name, `${request.upright} Italic`) || face(name, request.style.replace('Italic', 'Oblique')))) || null;
    const nearest = name => wanted(name) || (italic && face(name, request.upright))
      || webNearestUpright(available, name, request.upright, fontKey) || face(name, 'Regular');
    const resolvedFamily = (WEB_FONT_ALIASES[family] || []).find(name => available.some(font => fontKey(font.family) === name)) || family;
    const exact = wanted(family), alias = resolvedFamily !== family && wanted(resolvedFamily);
    const fallback = exact || alias || nearest(family) || nearest(resolvedFamily) || nearest('inter')
      || available.find(font => fontKey(font.style) === 'regular');
    if (!fallback) throw Error('No regular native font is available');
    const exactWeight = [100, 200, 300, 400, 500, 600, 700, 800, 900].includes(Number(request.requestedWeight));
    const sameFamily = [family, resolvedFamily].includes(fontKey(fallback.family));
    resolved.set(request.key, { font: fallback, fallback: exact && exactWeight ? null : {
      requested: { family: request.family, weight: request.requestedWeight, ...(italic ? { italic } : {}) }, used: fallback,
      reason: !sameFamily ? 'family-not-installed' : exact ? 'weight-without-named-style' : alias ? 'family-alias'
        : italic && fontKey(fallback.style) === fontKey(request.upright) ? 'italic-not-installed' : 'weight-not-installed',
    } });
  }
  return resolved;
}

async function webAvailableFonts(figma) {
  if (WEB_AVAILABLE_FONT_CACHE.has(figma)) return WEB_AVAILABLE_FONT_CACHE.get(figma);
  const rows = await figma.listAvailableFontsAsync();
  if (!Array.isArray(rows) || rows.length > 20000
      || rows.some(row => !row?.fontName || typeof row.fontName.family !== 'string' || typeof row.fontName.style !== 'string')) {
    throw Error('Figma font list exceeds the bounded typography verification limit');
  }
  const fonts = rows.map(row => row.fontName);
  WEB_AVAILABLE_FONT_CACHE.set(figma, fonts);
  return fonts;
}

async function webResolveFonts(figma, screens) {
  if (!screens.length) return new Map();
  for (;;) {
    const available = await webAvailableFonts(figma);
    const resolved = webResolveFontMap(available, screens);
    await Promise.all([...resolved.values()].map(row => figma.loadFontAsync(row.font)));
    const blank = await webBlankFamilies(figma, [...resolved.values()].map(row => row.font));
    if (!blank.size) return resolved;
    WEB_AVAILABLE_FONT_CACHE.set(figma, available.filter(font => !blank.has(font.family)));
  }
}

async function webTextSample(figma, measure) {
  const sample = figma.createText();
  try {
    sample.name = 'Draftmaru · font measurement';
    sample.x = -100000;
    return await measure(sample);
  } finally { sample.remove(); }
}

// Figma can list and load a font, such as SF Pro, and still draw nothing with it. Such text would be invisible.
async function webBlankFamilies(figma, fonts) {
  const blank = new Set();
  for (const font of fonts) {
    if (blank.has(font.family)) continue;
    // One sample per font: a text keeps its old width when only the font changes.
    const empty = await webTextSample(figma, async sample => {
      sample.fontName = font;
      sample.characters = 'Ag';
      sample.textAutoResize = 'WIDTH_AND_HEIGHT';
      const nothing = () => sample.height > 0 && sample.width === 0;
      for (const start = Date.now(); nothing() && Date.now() - start < WEB_FONT_WAIT.arrive;) {
        await new Promise(resolve => setTimeout(resolve, WEB_FONT_WAIT.step));
        sample.characters = sample.characters === 'Ag' ? 'Ago' : 'Ag';
      }
      return nothing();
    });
    if (empty) blank.add(font.family);
  }
  return blank;
}

// Another font has other letter widths, so words would run into their neighbors. One letter spacing for each font and size
// brings the lines back to the width that the browser measured, and texts of one size still share one style.
async function webFitTracking(figma, screens, fonts) {
  const runs = new Map();
  for (const screen of screens) for (const element of screen.elements) {
    if (!element.text || !['text', 'component'].includes(element.kind)) continue;
    const loaded = webFontFor(element, fonts), { characters, fontSize } = element.text;
    if (!loaded.fallback || loaded.fallback.requested.family === loaded.font.family) continue;
    if (!(fontSize > 0) || !/^[\u0020-\u024f\u2010-\u2027]{4,}$/.test(characters)) continue;
    // The box of a placeholder or a submit label is the whole field, and that of a wrapped label holds several lines.
    if (/-(?:placeholder|label)$/.test(element.id) || (element.kind === 'component' && !element.props?.labelBox)
      || webLabelBounds(element).height > (element.text.lineHeight || fontSize * 1.5) * 1.5) continue;
    if (!runs.has(loaded)) runs.set(loaded, new Map());
    if (!runs.get(loaded).has(fontSize)) runs.get(loaded).set(fontSize, []);
    runs.get(loaded).get(fontSize).push({ characters: characters.trim(), spacing: element.text.letterSpacing || 0, width: webLabelBounds(element).width });
  }
  for (const [loaded, sizes] of runs) for (const [fontSize, lines] of sizes) {
    await webTextSample(figma, sample => {
      // First the font: a new text has Inter Regular, and Figma accepts no words in a font that is not loaded.
      sample.fontName = loaded.font;
      sample.fontSize = fontSize;
      let missing = 0, letters = 0;
      for (const line of lines.sort((a, b) => b.characters.length - a.characters.length).slice(0, 40)) {
        sample.letterSpacing = { unit: 'PIXELS', value: line.spacing };
        sample.characters = line.characters;
        sample.textAutoResize = 'WIDTH_AND_HEIGHT';
        missing += line.width - sample.width;
        letters += line.characters.length;
      }
      const limit = fontSize * 0.08, tracking = Math.round(Math.max(-limit, Math.min(limit, missing / letters)) * 100) / 100;
      if (tracking) (loaded.tracking ||= loaded.fallback.letter_spacing = {})[fontSize] = tracking;
    });
  }
}

// The spacing was measured on Latin lines, so Korean or Japanese lines keep their own.
function webTracking(text, loaded) {
  return /(?![\u0000-\u024f\u1e00-\u1eff])\p{L}/u.test(text.characters || '') ? undefined : loaded.tracking?.[text.fontSize];
}

function webLetterSpacing(text, tracking) {
  const spacing = Number.isFinite(text.letterSpacing) ? text.letterSpacing : null;
  return tracking ? Math.round(((spacing || 0) + tracking) * 100) / 100 : spacing;
}

function webFontFor(element, fonts) {
  const text = element.kind === 'annotation' ? { fontFamily: 'Inter', fontWeight: 400 } : element.text;
  return fonts.get(`${text.fontFamily || 'Inter'}\0${webFontStyle(text)}`);
}

const WEB_FONT_WAIT = {step: 50, calm: 250, arrive: 400}; // As DESIGN_OPS_FONT_WAIT; the two scripts run apart.
// Loading a face does not finish fallback shaping for e.g. ₩ or mixed scripts.
// Render a fixed-size sample before measuring any auto-sized production nodes.
async function webPrimeGlyphs(figma, plan, screens, fonts) {
  const runs = new Map();
  for (const screen of screens) for (const element of screen.elements) {
    if (!element.text?.characters || !['text', 'component'].includes(element.kind)) continue;
    const font = webFontFor(element, fonts).font;
    for (const glyph of element.text.characters) {
      if (glyph.charCodeAt(0) < 128) continue;
      if (!runs.has(font)) runs.set(font, new Set());
      runs.get(font).add(glyph);
    }
  }
  if (!runs.size) return;
  const page = figma.currentPage;
  const deadline = Date.now() + 30000;
  for (const [font, glyphs] of runs) {
    const chars = [...glyphs];
    for (let i = 0; i < chars.length; i += 512) {
      nativeEditScope(figma, plan);
      const remaining = deadline - Date.now();
      const timeout = 'Timed out rendering native glyphs before layout';
      if (remaining <= 0) throw Error(timeout);
      const sample = figma.createText();
      let baseline;
      try {
        page.appendChild(sample);
        sample.name = 'Draftmaru · font measurement';
        sample.fontName = font;
        sample.fontSize = 14;
        sample.textAutoResize = 'NONE';
        sample.resize(1024, 320);
        sample.characters = chars.slice(i, i + 512).join('');
        sample.x = -100000;
        sample.locked = true;
        baseline = webSceneHash(sample);
        await webBounded(sample.exportAsync({format:'PNG', constraint:{type:'SCALE', value:0.25}}), remaining, timeout);
        // The export does not wait for the font of letters that this font lacks. It usually arrives within 140 ms, sometimes in steps.
        if (Array.isArray(sample.fillGeometry) && /[^\u0000-\u024f\u2000-\u206f\u20ac\u2122]/.test(sample.characters)) {
          const drawn = () => sample.fillGeometry.map(shape => shape.data.length).join();
          const start = Date.now();
          for (let last = drawn(), changed = start; Date.now() - changed < WEB_FONT_WAIT.calm || Date.now() - start < WEB_FONT_WAIT.arrive;) {
            if (Date.now() >= deadline) throw Error(timeout);
            await new Promise(resolve => setTimeout(resolve, WEB_FONT_WAIT.step));
            const next = drawn();
            if (next !== last) {last = next; changed = Date.now();}
          }
        }
      } finally {
        if (baseline && (sample.removed || sample.parent !== page || webSceneHash(sample) !== baseline)) {
          throw Error('Font sample changed during measurement. Aborted without overwriting it.');
        }
        sample.remove();
      }
    }
  }
}

const WEB_TEXT_LINES = { underline: 'UNDERLINE', 'line-through': 'STRIKETHROUGH' };

function webTextNode(figma, element, fonts, fallbackReport, layoutDrifts, created) {
  const text = element.text || {};
  const loaded = webFontFor(element, fonts);
  if (loaded.fallback) fallbackReport.push({ element_id: element.id, ...loaded.fallback });
  const node = figma.createText();
  created.add(node);
  node.fontName = loaded.font;
  node.characters = text.characters || '';
  if (Number.isFinite(text.fontSize) && text.fontSize > 0) node.fontSize = text.fontSize;
  if (Number.isFinite(text.lineHeight) && text.lineHeight > 0) node.lineHeight = { unit: 'PIXELS', value: text.lineHeight };
  const tracking = webTracking(text, loaded), spacing = webLetterSpacing(text, tracking);
  if (spacing !== null) node.letterSpacing = { unit: 'PIXELS', value: spacing };
  if (text.textDecoration) node.textDecoration = WEB_TEXT_LINES[text.textDecoration];
  const align = { left: 'LEFT', center: 'CENTER', right: 'RIGHT', justified: 'JUSTIFIED' }[String(text.textAlign || text.textAlignHorizontal || 'left').toLowerCase()];
  if (align) node.textAlignHorizontal = align;
  if (element.kind === 'component') node.textAlignVertical = 'CENTER';
  const color = text.color || element.paint?.color;
  if (text.linearGradient) node.fills = [webTextGradientPaint(text.linearGradient)];
  else if (color) node.fills = [webSolid(color)];
  if (text.paintApproximation === 'first-gradient-stop') {
    fallbackReport.push({ element_id: element.id, type: 'text-gradient', status: 'solid-color-fallback', reason: 'The captured CSS text gradient was unsupported; using its first gradient stop.' });
  }
  node.textAutoResize = 'WIDTH_AND_HEIGHT';
  node.setPluginData(WEB_TEXT_STYLE, webTextStyleRecord(element, loaded.font, tracking));
  if (element.kind === 'component') {
    const observedWidth = webLabelBounds(element).width;
    const difference = node.width - observedWidth;
    if (Math.abs(difference) > 1) layoutDrifts.push({ element_id: element.id, observed_width: observedWidth, native_width: node.width, drift: difference });
  }
  return node;
}

function webTextAlignment(element) {
  return String(element.text?.textAlign || element.text?.textAlignHorizontal || 'left').toLowerCase();
}

function webLabelBounds(element) {
  return element.props?.labelBox || { x: 0, y: 0, width: element.box.width, height: element.box.height };
}

// A browser centers the text of every button, but flex or padding can still put the label elsewhere. The measured place wins.
function webControlAlignment(element) {
  const alignment = webTextAlignment(element), { x, width } = webLabelBounds(element);
  const after = element.box.width - x - width;
  if (alignment !== 'center' || Math.abs(x - after) <= 2) return alignment;
  return x < after ? 'left' : 'right';
}

function webComponentFamily(element, fonts) {
  const bounds = webLabelBounds(element);
  const alignment = webControlAlignment(element);
  const horizontal = alignment === 'center' ? 0 : alignment === 'right'
    ? element.box.width - bounds.x - bounds.width : bounds.x;
  const verticalOffset = bounds.y + bounds.height / 2 - element.box.height / 2;
  const vertical = Math.abs(verticalOffset) <= 1 ? 'CENTER' : verticalOffset < 0 ? 'MIN' : 'MAX';
  const verticalPadding = vertical === 'MIN' ? bounds.y : vertical === 'MAX' ? element.box.height - bounds.y - bounds.height : 0;
  const text = element.text || {};
  const loaded = element.text ? webFontFor(element, fonts)?.font : null;
  const paint = element.paint || {};
  const textColor = text.color || paint.color || null;
  return JSON.stringify({
    componentKey: element.componentKey,
    height: element.box.height,
    layout: [alignment, Number(horizontal.toFixed(2)), vertical, Number(verticalPadding.toFixed(2)),
      Number(bounds.height.toFixed(2))],
    typography: element.text ? {
      fontFamily: loaded?.family || text.fontFamily || 'Inter',
      fontStyle: loaded?.style || webFontStyle(text),
      fontSize: Number.isFinite(text.fontSize) ? text.fontSize : null,
      fontWeight: Number.isFinite(Number(text.fontWeight)) ? Number(text.fontWeight) : 400,
      lineHeight: Number.isFinite(text.lineHeight) ? text.lineHeight : null,
      letterSpacing: Number.isFinite(text.letterSpacing) ? text.letterSpacing : null,
      textAlign: webTextAlignment(element),
      color: textColor,
      gradient: text.linearGradient || null,
      requestedFamily: text.fontFamily || 'Inter',
      ...(text.textDecoration ? { textDecoration: text.textDecoration } : {}),
    } : null,
    paint: {
      background: paint.background || null,
      borderColor: paint.borderColor || null,
      borderWidth: paint.borderWidth || 0,
      ...(paint.borderSides ? { borderSides: paint.borderSides, borderSideColors: paint.borderSideColors || null } : {}),
      borderRadius: paint.borderRadius || 0,
      ...(paint.cornerRadii ? { cornerRadii: paint.cornerRadii } : {}),
      opacity: paint.opacity ?? 1,
      radialGradient: paint.radialGradient || null,
      // A slanted gradient depends on the shape of the box, so another shape needs its own component.
      ...(paint.linearGradient ? { linearGradient: paint.linearGradient,
        ...(paint.linearGradient.angle % 90 ? { ratio: element.box.width / element.box.height } : {}) } : {}),
      effects: paint.effects || [],
      ...(paint.blendMode ? { blendMode: paint.blendMode } : {}),
    },
  });
}

function webConfigureComponent(node, element) {
  if (!element.text) return;
  const alignment = webControlAlignment(element);
  const bounds = webLabelBounds(element);
  node.layoutMode = 'HORIZONTAL';
  node.primaryAxisSizingMode = 'FIXED';
  node.counterAxisSizingMode = 'FIXED';
  node.primaryAxisAlignItems = alignment === 'center' ? 'CENTER' : alignment === 'right' ? 'MAX' : 'MIN';
  node.counterAxisAlignItems = Math.abs(bounds.y + bounds.height / 2 - element.box.height / 2) <= 1
    ? 'CENTER' : bounds.y < element.box.height / 2 ? 'MIN' : 'MAX';
  node.paddingLeft = alignment === 'left' ? bounds.x : 0;
  node.paddingRight = alignment === 'right' ? element.box.width - bounds.x - bounds.width : 0;
  node.paddingTop = node.counterAxisAlignItems === 'MIN' ? bounds.y : 0;
  node.paddingBottom = node.counterAxisAlignItems === 'MAX' ? element.box.height - bounds.y - bounds.height : 0;
  node.itemSpacing = 0;
}

// A family belongs to this graph on this page. The first occurrence hosts its
// editable main. Later screens override only the label and their own geometry.
function webPrepareControls(figma, screens, existing, fonts, created) {
  const families = new Map();
  const controls = new Map();
  if (screens.every(screen => existing.has(screen.id))) return controls;
  const library = new Map(figma.currentPage.children.filter(node => node.type === 'SECTION').flatMap(section => section.children)
    .filter(node => node.type === 'COMPONENT').map(node => [node.id, node]));
  for (const screen of screens) {
    const frame = existing.get(screen.id);
    if (!frame) continue;
    const originals = new Map(frame.findAll(node => node.type === 'COMPONENT' || library.has(node.getPluginData(WEB_COMPONENT_MAIN)))
      .map(node => [node.getPluginData(WEB_ELEMENT_ID), library.get(node.getPluginData(WEB_COMPONENT_MAIN)) || node]));
    for (const element of screen.elements) {
      if (element.kind !== 'component' || !originals.has(element.id)) continue;
      const family = webComponentFamily(element, fonts), main = originals.get(element.id);
      // An earlier import may have used another font for this label. Then the new screen gets a main of its own.
      const used = element.text && main.findAll(node => node.type === 'TEXT')[0]?.fontName, font = element.text && webFontFor(element, fonts).font;
      if (used && (used.family !== font.family || used.style !== font.style)) continue;
      if (!families.has(family)) families.set(family, main);
    }
  }
  for (const screen of screens) {
    if (existing.has(screen.id)) continue;
    for (const element of screen.elements) {
      if (element.kind !== 'component') continue;
      const family = webComponentFamily(element, fonts);
      const main = families.get(family);
      if (main) {
        controls.set(element, {main});
        continue;
      }
      const node = figma.createComponent();
      created.add(node);
      node.name = (element.name || element.text?.characters || element.label || element.kind).slice(0, 100);
      const fallbacks = [], drifts = [];
      webConfigureComponent(node, element);
      node.resize(Math.max(0.01, element.box.width), Math.max(0.01, element.box.height));
      webNodePaint(node, element);
      if (element.text) {
        const label = webTextNode(figma, element, fonts, fallbacks, drifts, created);
        label.name = 'label';
        node.appendChild(label);
        label.layoutSizingHorizontal = 'HUG';
        label.layoutSizingVertical = 'HUG';
      }
      families.set(family, node);
      controls.set(element, {node, fallbacks, drifts});
    }
  }
  return controls;
}

function webPlaceControl(control, element, fonts, fallbacks, drifts, created) {
  if (control.node) {
    fallbacks.push(...control.fallbacks);
    drifts.push(...control.drifts);
    return control.node;
  }
  const instance = control.main.createInstance();
  created.add(instance);
  instance.setPluginData(WEB_COMPONENT_MAIN, control.main.id);
  webCreateTextOverride(instance, element, fonts, fallbacks, drifts);
  return instance;
}

function webCreateElement(figma, element, fallbackReport, assets, videos, imageMains = new Map()) {
  if (element.kind === 'frame') return figma.createFrame();
  if (element.kind === 'image') {
    if (element.componentKey) {
      const main = imageMains.get(element.componentKey);
      if (main) {
        const instance = main.createInstance();
        instance.setPluginData(WEB_COMPONENT_MAIN, main.id);
        instance.setPluginData(WEB_IMAGE_COMPONENT_KEY, element.componentKey);
        return instance;
      }
      const node = figma.createComponent();
      node.setPluginData(WEB_IMAGE_COMPONENT_KEY, element.componentKey);
      node.fills = [{ type: 'IMAGE', imageHash: assets[element.asset.sha256], scaleMode: element.objectFit === 'contain' ? 'FIT' : 'FILL' }];
      imageMains.set(element.componentKey, node);
      return node;
    }
    const node = figma.createRectangle();
    node.fills = [{ type: 'IMAGE', imageHash: assets[element.asset.sha256], ...(element.objectFit === 'tile' ? { scaleMode: 'TILE', scalingFactor: element.tileScale }
      : { scaleMode: element.objectFit === 'contain' ? 'FIT' : 'FILL' }) }];
    return node;
  }
  if (element.kind === 'video') {
    const video = videos[element.asset.sha256];
    const node = figma.createRectangle();
    node.fills = video.mode === 'native'
      ? [{ type: 'VIDEO', videoHash: video.videoHash, scaleMode: element.objectFit === 'contain' ? 'FIT' : 'FILL' }]
      : [{ type: 'IMAGE', imageHash: assets[element.fallbackAsset.sha256], scaleMode: element.objectFit === 'contain' ? 'FIT' : 'FILL' }];
    if (video.mode === 'fallback') fallbackReport.push({ element_id: element.id, type: 'video', status: 'poster-fallback', reason: video.reason });
    return node;
  }
  const node = figma.createNodeFromSvg(element.svg);
  node.clipsContent = true; // A browser clips an SVG at its box.
  return node;
}

// The names of the CSS blend modes in Figma.
const WEB_BLEND_MODES = ['MULTIPLY', 'SCREEN', 'OVERLAY', 'DARKEN', 'LIGHTEN', 'COLOR_DODGE', 'COLOR_BURN', 'HARD_LIGHT', 'SOFT_LIGHT',
  'DIFFERENCE', 'EXCLUSION', 'HUE', 'SATURATION', 'COLOR', 'LUMINOSITY', 'LINEAR_DODGE'];

// The center lies inside the box, or both radii say how far the colors reach.
function webRadialGeometry(gradient) {
  const sized = gradient.radiusX !== undefined || gradient.radiusY !== undefined;
  return ['centerX', 'centerY'].every(key => Number.isFinite(gradient[key]) && gradient[key] >= (sized ? -100 : 0) && gradient[key] <= (sized ? 100 : 1))
    && (!sized || ['radiusX', 'radiusY'].every(key => gradient[key] > 0 && gradient[key] <= 100));
}

const WEB_TEXT_EDGE_TOL = 0.5;
const WEB_TEXT_ALIGN_TOL = 4;

function webIndexSiblingsByParent(elements) {
  const groups = new Map();
  for (const el of elements) {
    const path = el.path || [];
    const owner = path[path.length - 1];
    if (!groups.has(owner)) groups.set(owner, []);
    groups.get(owner).push(el);
  }
  const index = new Map();
  for (const [owner, list] of groups) {
    list.sort((a, b) => a.box.y - b.box.y);
    const maxBottom = new Array(list.length);
    let running = -Infinity;
    for (let i = 0; i < list.length; i++) {
      running = Math.max(running, list[i].box.y + list[i].box.height);
      maxBottom[i] = running;
    }
    index.set(owner, { list, maxBottom });
  }
  return index;
}

function webTextSlot(element, parentElement, screen, measured, siblingIndex) {
  const parent = parentElement?.box || { x: 0, width: screen.layout.width };
  const box = element.box;
  const left = box.x - parent.x, right = left + box.width;
  if (left < 0 || right > parent.width + 0.01) return null;
  let min = 0, max = parent.width, hardMin = 0, hardMax = parent.width;
  let before = left, after = parent.width - right;
  const following = [];
  const { list, maxBottom } = siblingIndex.get(parentElement?.id);
  let start = 0, end = list.length;
  while (start < end) {
    const mid = (start + end) >> 1;
    if (maxBottom[mid] <= box.y) start = mid + 1;
    else end = mid;
  }
  for (let i = start; i < list.length; i++) {
    const sibling = list[i];
    if (sibling === element) continue;
    const other = sibling.box;
    if (other.y >= box.y + box.height) break;
    if (other.y + other.height <= box.y) continue;
    const peer = measured?.get(sibling) || null;
    const inParentPeer = peer && other.x >= parent.x && other.x + other.width <= parent.x + parent.width + 0.01;
    if (other.x + other.width <= box.x) {
      const edge = other.x + other.width - parent.x;
      before = Math.min(before, box.x - other.x - other.width);
      min = Math.max(min, edge);
      if (!peer) hardMin = Math.max(hardMin, edge);
    } else if (other.x >= box.x + box.width) {
      const edge = other.x - parent.x;
      after = Math.min(after, other.x - box.x - box.width);
      max = Math.min(max, edge);
      if (inParentPeer) following.push(peer);
      if (!peer) hardMax = Math.min(hardMax, edge);
    }
  }
  // A tick between two equally spaced labels has its own center. Its left
  // neighbor's measured advance is a collision limit, not a new origin.
  const centeredRun = following.length && before < left - hardMin && after < hardMax - right
    && Math.round(Math.abs(before - after) * 100) <= 1;
  return { min, max, hardMin, hardMax, before, after, following, center: centeredRun ? left + box.width / 2 : undefined };
}

function webAnchorX(slot, left, width, fontSize) {
  if (!slot) return left;
  if (slot.columnX !== undefined) return slot.columnX;
  const spare = slot.max - slot.min - width;
  if (spare < 0) return left;
  const inset = Math.max(0, Math.min(slot.before, slot.after, spare / 2));
  if (slot.before < 2 * slot.after && Math.abs(slot.before - slot.after) > 0.01
      && Math.min(slot.before, spare - slot.before) >= fontSize / 2) {
    return left;
  }
  return Math.max(slot.min + inset, Math.min(left, slot.max - width - inset));
}

function webFitTextX(slot, alignment, x, width, fontSize) {
  if (!slot) return x;
  const hardMin = slot.hardMin ?? slot.min;
  const hardMax = slot.hardMax ?? slot.max;
  const hardLast = hardMax - width;
  if (alignment !== 'left' && alignment !== 'start') {
    if (hardLast < hardMin) {
      slot.reason = 'Native text is wider than the space between adjacent elements.';
      return hardMin;
    }
    return Math.max(hardMin, Math.min(hardLast, x));
  }
  if (slot.columnX !== undefined) {
    return hardLast < hardMin ? hardMin : Math.max(hardMin, Math.min(hardLast, slot.columnX));
  }
  const anchor = webAnchorX(slot, x, width, fontSize);
  if (slot.center !== undefined && width <= slot.max - slot.min) {
    const centered = hardLast < hardMin ? hardMin : Math.max(hardMin, Math.min(hardLast, slot.center - width / 2));
    if (Math.abs(centered - anchor) <= WEB_TEXT_ALIGN_TOL) return centered;
  }
  if (slot.max - width < slot.min) {
    if (hardLast < hardMin) {
      slot.reason = 'Native text is wider than the space between adjacent elements.';
      return hardMin;
    }
    return Math.max(hardMin, Math.min(hardLast, x));
  }
  return anchor;
}

// Only the numbered ranges of one captured DOM text node share a wrap boundary.
function webReflowText(lines) {
  const first = lines[0].element;
  if (lines.length < 2 || !['left', 'start'].includes(webTextAlignment(first))) return;
  if (lines.some(({ slot }) => !slot || slot.columnX !== undefined)) return;
  // Figma rounds widths up, and a replaced font is never exact. A line that is only this much wider keeps the captured break.
  const fits = ({ node, slot, element }) => node.width <= Math.min(slot.max - slot.min,
    Math.max(slot.max - slot.min - slot.before - Math.min(slot.before, slot.after), element.box.width + WEB_TEXT_ALIGN_TOL)) + 0.01;
  if (lines.every(fits)) return;
  const style = JSON.stringify(webTextStyleSpec(first));
  if (lines.some(({ element }, i) => element.paint || !element.id.endsWith('-t' + (i + 1))
      || (i > 0 && element.text.breakBefore !== 'space')
      || element.box.x !== first.box.x || !first.text.lineHeight
      || Math.abs(element.box.y - first.box.y - i * first.text.lineHeight) > 1
      || JSON.stringify(webTextStyleSpec(element)) !== style
      || /[^\S ]|^ | $|  /.test(element.text.characters))) {
    for (const line of lines) {
      if (!fits(line)) line.slot.reason = 'The captured text boundary or style does not allow safe reflow.';
    }
    return;
  }
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    if (fits(line)) continue;
    const original = line.node.characters;
    while (!fits(line)) {
      const text = line.node.characters;
      const split = text.lastIndexOf(' ');
      if (split < 1 || i + 1 === lines.length) {
        for (const { node, element, slot } of lines) {
          node.characters = element.text.characters;
          slot.reason = 'Captured lines cannot keep their insets at the native text width.';
        }
        return;
      }
      line.node.characters = text.slice(0, split);
    }
    const next = lines[i + 1].node;
    next.characters = original.slice(line.node.characters.length + 1) + ' ' + next.characters;
  }
}

function webOverlap1D(a, aw, b, bw) {
  return Math.min(a + aw, b + bw) - Math.max(a, b);
}

function webCompareSourceOrder(a, b, axis) {
  const size = axis === 'x' ? 'width' : 'height';
  const diff = (a.box[axis] + a.box[size] / 2) - (b.box[axis] + b.box[size] / 2);
  if (Math.abs(diff) > 1e-6) return diff;
  const startDiff = a.box[axis] - b.box[axis];
  if (Math.abs(startDiff) > 1e-6) return startDiff;
  return a.element.id < b.element.id ? -1 : a.element.id > b.element.id ? 1 : 0;
}

function webFindOverlaps(items) {
  if (items.length < 2) return [];
  const xs = new Set(), ys = new Set();
  for (const it of items) { xs.add(it.x); ys.add(it.y); }
  const axis = ys.size >= xs.size ? 'y' : 'x';
  const sizeKey = axis === 'y' ? 'height' : 'width';
  const otherAxis = axis === 'y' ? 'x' : 'y';
  const otherSize = axis === 'y' ? 'width' : 'height';
  const ordered = [...items].sort((a, b) => a[axis] - b[axis]);
  const pairs = [];
  for (let i = 0; i < ordered.length; i++) {
    const a = ordered[i];
    const end = a[axis] + a.node[sizeKey];
    for (let j = i + 1; j < ordered.length; j++) {
      const b = ordered[j];
      if (end - b[axis] <= WEB_TEXT_EDGE_TOL) break;
      if (webOverlap1D(a[otherAxis], a.node[otherSize], b[otherAxis], b.node[otherSize]) <= WEB_TEXT_EDGE_TOL) continue;
      if (webOverlap1D(a.box.x, a.box.width, b.box.x, b.box.width) > WEB_TEXT_EDGE_TOL
          && webOverlap1D(a.box.y, a.box.height, b.box.y, b.box.height) > WEB_TEXT_EDGE_TOL) continue;
      pairs.push([a, b]);
    }
  }
  return pairs;
}

function webSolveAxisComponent(compItems, compEdges, axis, tol, relaxed = false, checkOnly = false, pinOverflow = false) {
  const minKey = relaxed ? (axis === 'x' ? 'edgeMinX' : 'edgeMinY') : (axis === 'x' ? 'minX' : 'minY');
  const maxKey = relaxed ? (axis === 'x' ? 'edgeMaxX' : 'edgeMaxY') : (axis === 'x' ? 'maxX' : 'maxY');
  const targetKey = axis === 'x' ? 'x0' : 'y0';
  const sizeKey = axis === 'x' ? 'width' : 'height';
  const topo = [...compItems].sort((a, b) => webCompareSourceOrder(a, b, axis));
  const lo = new Map(), hi = new Map(), baseLo = new Map(), baseHi = new Map();
  const outEdges = new Map(), inEdges = new Map();
  for (const it of topo) {
    const l = it[minKey];
    const u = pinOverflow ? Math.max(l, it[maxKey]) : it[maxKey];
    if (l > u + 1e-9) return checkOnly ? false : null;
    lo.set(it, l);
    hi.set(it, u);
    baseLo.set(it, l);
    baseHi.set(it, u);
    outEdges.set(it, []);
    inEdges.set(it, []);
  }
  for (const edge of compEdges) {
    outEdges.get(edge[0]).push(edge[1]);
    inEdges.get(edge[1]).push(edge[0]);
  }
  for (const a of topo) {
    const req = lo.get(a) + a.node[sizeKey] - tol;
    for (const b of outEdges.get(a)) lo.set(b, Math.max(lo.get(b), req));
  }
  for (let i = topo.length - 1; i >= 0; i--) {
    const b = topo[i];
    const limit = hi.get(b) + tol;
    for (const a of inEdges.get(b)) hi.set(a, Math.min(hi.get(a), limit - a.node[sizeKey]));
  }
  for (const it of topo) {
    if (lo.get(it) > hi.get(it) + 1e-9) return checkOnly ? false : null;
  }
  if (checkOnly) return true;
  const pos = new Map();
  for (const it of topo) pos.set(it, Math.max(lo.get(it), Math.min(hi.get(it), it[targetKey])));
  const passes = Math.min(12, Math.max(4, compEdges.length * 2));
  for (let pass = 0; pass < passes; pass++) {
    let changed = false;
    for (const [a, b] of compEdges) {
      const excess = pos.get(a) + a.node[sizeKey] - tol - pos.get(b);
      if (excess <= 1e-9) continue;
      const leftRoom = pos.get(a) - lo.get(a);
      const rightRoom = hi.get(b) - pos.get(b);
      const moveA = Math.min(leftRoom, Math.max(excess / 2, excess - rightRoom));
      const moveB = Math.min(rightRoom, excess - moveA);
      if (moveA > 1e-9) { pos.set(a, pos.get(a) - moveA); changed = true; }
      if (moveB > 1e-9) { pos.set(b, pos.get(b) + moveB); changed = true; }
    }
    if (!changed) break;
  }
  for (const a of topo) {
    const req = pos.get(a) + a.node[sizeKey] - tol;
    for (const b of outEdges.get(a)) {
      if (pos.get(b) < req) pos.set(b, Math.min(hi.get(b), req));
    }
  }
  for (const it of topo) {
    pos.set(it, Math.max(baseLo.get(it), Math.min(baseHi.get(it), pos.get(it))));
  }
  return pos;
}

function webMinimizeComponentOverlap(compItems, compEdges, axis) {
  const minKey = axis === 'x' ? 'edgeMinX' : 'edgeMinY';
  const sizeKey = axis === 'x' ? 'width' : 'height';
  let hiTol = WEB_TEXT_EDGE_TOL;
  for (const [a, b] of compEdges) {
    hiTol = Math.max(hiTol, a.node[sizeKey], a[minKey] + a.node[sizeKey] - b[minKey]);
  }
  let loTol = 0;
  for (let step = 0; step < 30; step++) {
    const mid = (loTol + hiTol) / 2;
    if (webSolveAxisComponent(compItems, compEdges, axis, mid, true, true, true)) hiTol = mid;
    else loTol = mid;
  }
  return webSolveAxisComponent(compItems, compEdges, axis, hiTol, true, false, true);
}

function webSolveAxisGraph(adj, outMap, axis) {
  const visited = new Set();
  const solved = new Map();
  const strictFailed = new Set();
  const relaxedFailed = new Set();
  const relaxedMoved = new Set();
  for (const start of adj.keys()) {
    if (visited.has(start)) continue;
    const compItems = [start], compEdges = [];
    visited.add(start);
    for (let head = 0; head < compItems.length; head++) {
      const cur = compItems[head];
      for (const edge of outMap.get(cur)) compEdges.push(edge);
      for (const nxt of adj.get(cur)) {
        if (!visited.has(nxt)) { visited.add(nxt); compItems.push(nxt); }
      }
    }
    let result = webSolveAxisComponent(compItems, compEdges, axis, 0)
      || webSolveAxisComponent(compItems, compEdges, axis, WEB_TEXT_EDGE_TOL);
    if (result) {
      for (const [it, value] of result) solved.set(it, value);
      continue;
    }
    for (const it of compItems) strictFailed.add(it);
    result = webSolveAxisComponent(compItems, compEdges, axis, 0, true)
      || webSolveAxisComponent(compItems, compEdges, axis, WEB_TEXT_EDGE_TOL, true);
    if (result) {
      for (const [it, value] of result) {
        solved.set(it, value);
        relaxedMoved.add(it);
      }
      continue;
    }
    for (const it of compItems) relaxedFailed.add(it);
    result = webMinimizeComponentOverlap(compItems, compEdges, axis);
    if (result) {
      for (const [it, value] of result) {
        solved.set(it, value);
        relaxedMoved.add(it);
      }
    }
  }
  return { solved, strictFailed, relaxedFailed, relaxedMoved };
}

function webTryEdgeDisplacement(adj, outMap, failed, pair, axis, relaxed = false) {
  const [a, b] = pair;
  if (failed.has(a) || failed.has(b)) return null;
  const minKey = relaxed ? (axis === 'x' ? 'edgeMinX' : 'edgeMinY') : (axis === 'x' ? 'minX' : 'minY');
  const maxKey = relaxed ? (axis === 'x' ? 'edgeMaxX' : 'edgeMaxY') : (axis === 'x' ? 'maxX' : 'maxY');
  const sizeKey = axis === 'x' ? 'width' : 'height';
  if (a[minKey] > a[maxKey] + 1e-9 || b[minKey] > b[maxKey] + 1e-9
      || a[minKey] + a.node[sizeKey] - b[maxKey] > WEB_TEXT_EDGE_TOL + 1e-9) return null;
  const visited = new Set([a, b]);
  const compItems = [a, b];
  const compEdges = [pair];
  for (let head = 0; head < compItems.length; head++) {
    const cur = compItems[head];
    const outs = outMap.get(cur);
    if (outs) for (const edge of outs) compEdges.push(edge);
    const nbrs = adj.get(cur);
    if (nbrs) {
      for (const nxt of nbrs) {
        if (!visited.has(nxt)) { visited.add(nxt); compItems.push(nxt); }
      }
    }
  }
  const result = webSolveAxisComponent(compItems, compEdges, axis, 0, relaxed)
    || webSolveAxisComponent(compItems, compEdges, axis, WEB_TEXT_EDGE_TOL, relaxed);
  if (!result) return null;
  const targetKey = axis === 'x' ? 'x0' : 'y0';
  let total = 0;
  for (const [it, val] of result) total += Math.abs(val - it[targetKey]);
  return total;
}

function webResolveParentOverlaps(items) {
  if (items.length < 2) return;
  const xAdj = new Map(), xOut = new Map(), xSeen = new Set();
  const yAdj = new Map(), yOut = new Map(), ySeen = new Set();
  let xStrictFailed = new Set(), yStrictFailed = new Set();
  let xRelaxedFailed = new Set(), yRelaxedFailed = new Set();
  let xRelaxedMoved = new Set(), yRelaxedMoved = new Set();
  const addEdge = (adj, outMap, seen, a, b, axis) => {
    const pair = webCompareSourceOrder(a, b, axis) <= 0 ? [a, b] : [b, a];
    const key = pair[0].element.id + '\0' + pair[1].element.id;
    if (seen.has(key)) return false;
    seen.add(key);
    const [u, v] = pair;
    if (!adj.has(u)) { adj.set(u, []); outMap.set(u, []); }
    if (!adj.has(v)) { adj.set(v, []); outMap.set(v, []); }
    adj.get(u).push(v);
    adj.get(v).push(u);
    outMap.get(u).push(pair);
    return true;
  };
  const applySolved = () => {
    const xRes = webSolveAxisGraph(xAdj, xOut, 'x');
    const yRes = webSolveAxisGraph(yAdj, yOut, 'y');
    xStrictFailed = xRes.strictFailed;
    yStrictFailed = yRes.strictFailed;
    xRelaxedFailed = xRes.relaxedFailed;
    yRelaxedFailed = yRes.relaxedFailed;
    xRelaxedMoved = xRes.relaxedMoved;
    yRelaxedMoved = yRes.relaxedMoved;
    for (const it of items) {
      it.x = xRes.solved.has(it) ? xRes.solved.get(it) : it.x0;
      it.y = yRes.solved.has(it) ? yRes.solved.get(it) : it.y0;
    }
  };
  const maxIter = Math.min(32, items.length * 2);
  for (let iter = 0; iter < maxIter; iter++) {
    const colliding = webFindOverlaps(items);
    if (!colliding.length) break;
    let added = false;
    const diagonals = [];
    for (const [a, b] of colliding) {
      const sepX = webOverlap1D(a.box.x, a.box.width, b.box.x, b.box.width) <= WEB_TEXT_EDGE_TOL;
      const sepY = webOverlap1D(a.box.y, a.box.height, b.box.y, b.box.height) <= WEB_TEXT_EDGE_TOL;
      if (sepX && !sepY) {
        if (addEdge(xAdj, xOut, xSeen, a, b, 'x')) added = true;
      } else if (sepY && !sepX) {
        if (addEdge(yAdj, yOut, ySeen, a, b, 'y')) added = true;
      } else if (sepX && sepY) {
        diagonals.push([a, b]);
      }
    }
    if (added) {
      applySolved();
      continue;
    }
    for (const [a, b] of diagonals) {
      const pairX = webCompareSourceOrder(a, b, 'x') <= 0 ? [a, b] : [b, a];
      const pairY = webCompareSourceOrder(a, b, 'y') <= 0 ? [a, b] : [b, a];
      let costX = webTryEdgeDisplacement(xAdj, xOut, xStrictFailed, pairX, 'x', false);
      let costY = webTryEdgeDisplacement(yAdj, yOut, yStrictFailed, pairY, 'y', false);
      if (costX === null && costY === null) {
        costX = webTryEdgeDisplacement(xAdj, xOut, xRelaxedFailed, pairX, 'x', true);
        costY = webTryEdgeDisplacement(yAdj, yOut, yRelaxedFailed, pairY, 'y', true);
      }
      if (costX !== null && (costY === null || costX <= costY)) {
        if (addEdge(xAdj, xOut, xSeen, a, b, 'x')) added = true;
      } else if (costY !== null) {
        if (addEdge(yAdj, yOut, ySeen, a, b, 'y')) added = true;
      }
    }
    if (!added) break;
    applySolved();
  }
  for (const it of items) {
    if ((xRelaxedMoved.has(it) && Math.abs(it.x - it.x0) > 0.01)
        || (yRelaxedMoved.has(it) && Math.abs(it.y - it.y0) > 0.01)) {
      it.relaxedMoved = true;
    }
  }
}

function webLayoutText(measured, screen, layoutDrifts, layoutAdjustments) {
  const siblingIndex = webIndexSiblingsByParent(screen.elements);
  const groups = new Map(), columns = new Map();
  for (const [element, line] of measured) {
    line.slot = webTextSlot(element, line.parent, screen, measured, siblingIndex);
    const { slot, parent, node } = line;
    if (parent && slot?.min > 0 && slot.max === parent.box.width
        && ['left', 'start'].includes(webTextAlignment(element)) && node.width <= slot.max - slot.min) {
      const x = element.box.x - parent.box.x;
      const key = JSON.stringify([parent.path, element.box.x, parent.box.x, slot.min, slot.max, webTextStyleSpec(element)]);
      if (!columns.has(key)) columns.set(key, { x, lines: [] });
      const column = columns.get(key);
      column.x = Math.min(column.x, webFitTextX(slot, 'left', x, node.width, node.fontSize));
      column.lines.push(line);
    }
    const match = /^(el-\d+-\d+)-t(\d+)$/.exec(element.id);
    if (!match) continue;
    const key = JSON.stringify([element.path, match[1]]);
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(line);
  }
  for (const column of columns.values()) {
    if (column.lines.some(line => line.parent !== column.lines[0].parent)) {
      for (const line of column.lines) line.slot.columnX = column.x;
    }
  }
  for (const group of groups.values()) webReflowText(group);

  const byParent = new Map();
  const placed = [];
  for (const line of measured.values()) {
    const { node, element, parent, slot } = line;
    const box = element.box;
    const parentX = parent?.box.x || 0, parentY = parent?.box.y || 0;
    const parentW = parent?.box.width ?? screen.layout.width;
    const parentH = parent?.box.height ?? screen.layout.height;
    const left = box.x - parentX, top = box.y - parentY;
    const right = parentW - left - box.width, bottom = parentH - top - box.height;
    const allowL = Math.max(0, -left), allowR = Math.max(0, -right);
    const allowT = Math.max(0, -top), allowB = Math.max(0, -bottom);
    const alignment = webTextAlignment(element);
    const drift = node.width - box.width;
    const startX = left - (alignment === 'center' ? drift / 2 : alignment === 'right' ? drift : 0);
    const singleLine = node.height > 0 && !/[\r\n]/.test(node.characters);

    let x0, expectedX;
    if (slot) {
      x0 = webFitTextX(slot, alignment, startX, node.width, element.text.fontSize);
      expectedX = (alignment === 'left' || alignment === 'start')
        ? webAnchorX(slot, startX, node.width, element.text.fontSize) : startX;
    } else {
      expectedX = startX;
      const overMinX = allowL > 0 ? -allowL : 0, overMaxX = parentW + allowR - node.width;
      x0 = overMinX <= overMaxX ? Math.max(overMinX, Math.min(overMaxX, startX)) : overMinX;
    }

    const rawY = singleLine ? top + (box.height - node.height) / 2 : top;
    const edgeMinY = allowT > 0 ? -allowT : 0, edgeMaxY = parentH + allowB - node.height;
    const expectedY = singleLine ? Math.min(parentH - node.height, Math.max(0, rawY)) : top;
    let y0;
    if (singleLine) {
      y0 = edgeMinY <= edgeMaxY ? Math.max(edgeMinY, Math.min(edgeMaxY, rawY)) : rawY;
    } else if (edgeMinY <= edgeMaxY && (rawY < edgeMinY || rawY > edgeMaxY)) {
      const clampedY = Math.max(edgeMinY, Math.min(edgeMaxY, rawY));
      y0 = Math.min(top, bottom) < -0.01 || Math.abs(clampedY - expectedY) <= WEB_TEXT_ALIGN_TOL ? clampedY : rawY;
    } else {
      y0 = rawY;
    }

    const edgeMinX = slot ? Math.max(allowL > 0 ? -allowL : 0, slot.hardMin ?? slot.min) : (allowL > 0 ? -allowL : 0);
    const edgeMaxX = (slot ? Math.min(parentW + allowR, slot.hardMax ?? slot.max) : parentW + allowR) - node.width;
    const alignCheckX = Math.min(left, right) >= -0.01 && parentW - node.width >= 0;
    const alignCheckY = Math.min(top, bottom) >= -0.01 && parentH - node.height >= 0;
    const item = {
      line, element, node, box, slot, parentW, parentH, left, top, drift,
      allowL, allowR, allowT, allowB, expectedX, expectedY, alignCheckX, alignCheckY,
      x0, y0, x: x0, y: y0,
      edgeMinX, edgeMaxX, edgeMinY, edgeMaxY,
      minX: alignCheckX ? Math.max(edgeMinX, expectedX - WEB_TEXT_ALIGN_TOL) : edgeMinX,
      maxX: alignCheckX ? Math.min(edgeMaxX, expectedX + WEB_TEXT_ALIGN_TOL) : edgeMaxX,
      minY: alignCheckY ? Math.max(edgeMinY, expectedY - WEB_TEXT_ALIGN_TOL) : edgeMinY,
      maxY: alignCheckY ? Math.min(edgeMaxY, expectedY + WEB_TEXT_ALIGN_TOL) : edgeMaxY,
      relaxedMoved: false,
      reason: slot?.reason || null,
    };
    placed.push(item);
    const parentKey = parent?.id || '';
    if (!byParent.has(parentKey)) byParent.set(parentKey, []);
    byParent.get(parentKey).push(item);
  }

  for (const items of byParent.values()) {
    webResolveParentOverlaps(items);
    for (const [a, b] of webFindOverlaps(items)) {
      a.reason = a.reason || 'Native text overlaps an adjacent text layer within the available space.';
      b.reason = b.reason || 'Native text overlaps an adjacent text layer within the available space.';
    }
  }

  for (const it of placed) {
    const { node, element, box, slot, parentW, parentH, left, top, drift } = it;
    node.x = it.x + 0;
    node.y = it.y + 0;
    let reason = it.reason;
    if (!reason && (-node.x > it.allowL + WEB_TEXT_EDGE_TOL || node.x + node.width - parentW > it.allowR + WEB_TEXT_EDGE_TOL)) {
      reason = 'Native text is wider than the space between adjacent elements.';
    }
    if (!reason && (-node.y > it.allowT + WEB_TEXT_EDGE_TOL || node.y + node.height - parentH > it.allowB + WEB_TEXT_EDGE_TOL)) {
      reason = 'Native text is taller than the available vertical space.';
    }
    if (!reason && ((it.alignCheckX && Math.abs(node.x - it.expectedX) > WEB_TEXT_ALIGN_TOL)
        || (it.alignCheckY && Math.abs(node.y - it.expectedY) > WEB_TEXT_ALIGN_TOL))) {
      reason = 'Native text cannot fit inside its bounds without losing alignment.';
    }
    if (!reason && it.relaxedMoved) {
      reason = 'Native text moved to avoid overlapping an adjacent text layer.';
    }
    if (!reason && slot && slot.before > 0 && slot.after > 0
        && Math.min(node.x - slot.min, slot.max - node.x - node.width) < Math.min(slot.before, slot.after, element.text.fontSize / 2) - 0.01) {
      reason = 'Native text leaves insufficient space on one side.';
    }
    const adjustment = { element_id: element.id, offset_x: node.x - left, offset_y: node.y - top };
    if (reason) adjustment.reason = reason;
    if (node.characters !== undefined && node.characters !== element.text.characters) adjustment.reflowed = true;
    if (Math.abs(drift) > 1 || adjustment.reason || adjustment.reflowed) {
      layoutDrifts.push({ ...adjustment, observed_width: box.width, native_width: node.width, drift });
    } else if (Math.abs(adjustment.offset_y) > 0.01 || Math.abs(adjustment.offset_x) > 0.01) {
      layoutAdjustments.push(adjustment);
    }
  }
}

function webPosition(node, element, parentElement) {
  const box = element.box;
  node.x = box.x - (parentElement?.box.x || 0);
  node.y = box.y - (parentElement?.box.y || 0);
  node.resize(Math.max(0.01, box.width), Math.max(0.01, box.height));
}

function webCreateTextOverride(instance, element, fonts, fallbackReport, layoutDrifts) {
  if (!element.text) return;
  const labels = instance.findAll(node => node.type === 'TEXT');
  if (labels.length !== 1) throw Error('Repeated component must expose exactly one text label for override');
  const loaded = webFontFor(element, fonts);
  if (loaded.fallback) fallbackReport.push({ element_id: element.id, ...loaded.fallback });
  labels[0].characters = element.text.characters || '';
  // The main sets the spacing. An earlier import fitted it to other lines, or 4.0.0 did not fit it at all.
  const kept = loaded.fallback && labels[0].letterSpacing;
  const tracking = kept?.unit === 'PIXELS' ? kept.value - (element.text.letterSpacing || 0) : undefined;
  webVerifyTextTypography(labels[0], element, { ...loaded.font, tracking });
  labels[0].setPluginData(WEB_TEXT_STYLE, webTextStyleRecord(element, loaded.font, tracking));
  const observedWidth = webLabelBounds(element).width;
  const difference = labels[0].width - observedWidth;
  if (Math.abs(difference) > 1) layoutDrifts.push({ element_id: element.id, observed_width: observedWidth, native_width: labels[0].width, drift: difference });
}

function webTextStyleSpec(element) {
  const text = element.text || {};
  const spec = {
    fontFamily: text.fontFamily || 'Inter', fontStyle: webFontStyle(text),
    fontSize: Number.isFinite(text.fontSize) ? text.fontSize : null,
    fontWeight: Number.isFinite(Number(text.fontWeight)) ? Number(text.fontWeight) : 400,
    lineHeight: Number.isFinite(text.lineHeight) ? text.lineHeight : null,
    letterSpacing: Number.isFinite(text.letterSpacing) ? text.letterSpacing : null,
    textAlignHorizontal: ({ left: 'LEFT', center: 'CENTER', right: 'RIGHT', justified: 'JUSTIFIED',
      start: 'LEFT', end: 'RIGHT' })[String(text.textAlign || text.textAlignHorizontal || 'left').toLowerCase()] || 'LEFT',
    color: text.color || element.paint?.color || null,
  };
  if (text.linearGradient) spec.linearGradient = text.linearGradient;
  if (text.textDecoration) spec.textDecoration = text.textDecoration;
  if (text.paintApproximation) spec.paintApproximation = text.paintApproximation;
  return spec;
}

function webTextStyleRecord(element, font, tracking) {
  return JSON.stringify({ schema: 1, element_id: element.id, requested: webTextStyleSpec(element),
    native_font: { family: font.family, style: font.style, ...(tracking ? { tracking } : {}) } });
}

function webStoredTextFont(textNode, element) {
  const raw = textNode.getPluginData(WEB_TEXT_STYLE);
  if (!raw) return null;
  let record;
  try { record = JSON.parse(raw); }
  catch (_) { throw Error(`Stored component text style metadata is invalid for ${element.id}`); }
  if (!record || record.schema !== 1 || record.element_id !== element.id
      || JSON.stringify(record.requested) !== JSON.stringify(webTextStyleSpec(element))
      || typeof record.native_font?.family !== 'string' || typeof record.native_font?.style !== 'string') {
    throw Error(`Stored component text style metadata differs from the canonical graph for ${element.id}`);
  }
  return record.native_font;
}

function webVerifyTextTypography(textNode, element, expectedFont) {
  if (!textNode.characters.length) return;
  const start = 0, end = textNode.characters.length;
  const font = textNode.getRangeFontName(start, end);
  if (font === figma.mixed || font.family !== expectedFont.family || font.style !== expectedFont.style) {
    throw Error(`Imported component text font differs from the captured typography for ${element.id}`);
  }
  const expectedText = element.text || {};
  if (Number.isFinite(expectedText.fontSize)) {
    const fontSize = textNode.getRangeFontSize(start, end);
    if (fontSize === figma.mixed || Math.abs(fontSize - expectedText.fontSize) > 0.01) {
      throw Error(`Imported component text size differs from the captured typography for ${element.id}`);
    }
  }
  if (Number.isFinite(expectedText.lineHeight) && expectedText.lineHeight > 0) {
    const lineHeight = textNode.getRangeLineHeight(start, end);
    if (lineHeight === figma.mixed || lineHeight.unit !== 'PIXELS'
        || Math.abs(lineHeight.value - expectedText.lineHeight) > 0.01) {
      throw Error(`Imported component text line height differs from the captured typography for ${element.id}`);
    }
  }
  if (expectedText.textDecoration && textNode.textDecoration !== WEB_TEXT_LINES[expectedText.textDecoration]) {
    throw Error(`Imported text line differs from the captured typography for ${element.id}`);
  }
  const spacing = webLetterSpacing(expectedText, expectedFont.tracking);
  if (spacing !== null) {
    if (typeof textNode.getRangeLetterSpacing !== 'function') {
      throw Error(`Native text letter spacing cannot be read for ${element.id}`);
    }
    const letterSpacing = textNode.getRangeLetterSpacing(start, end);
    if (letterSpacing === figma.mixed || !letterSpacing || typeof letterSpacing !== 'object'
        || letterSpacing.unit !== 'PIXELS' || typeof letterSpacing.value !== 'number'
        || !Number.isFinite(letterSpacing.value)
        || Math.abs(letterSpacing.value - spacing) > 0.01) {
      throw Error(`Imported text letter spacing differs from the captured typography for ${element.id}`);
    }
  }
  const color = expectedText.color || element.paint?.color;
  if (expectedText.linearGradient) {
    const actual = textNode.getRangeFills(start, end);
    const gradient = actual === figma.mixed ? null : actual.find(paint => paint.type === 'GRADIENT_LINEAR');
    const expected = webTextGradientPaint(expectedText.linearGradient);
    const transformMatches = Array.isArray(gradient?.gradientTransform) && gradient.gradientTransform.length === 2
      && expected.gradientTransform.every((row, i) => Array.isArray(gradient.gradientTransform[i])
        && row.every((value, j) => Math.abs(value - gradient.gradientTransform[i][j]) <= 0.001));
    if (!gradient || gradient.gradientStops?.length !== expected.gradientStops.length
        || gradient.gradientStops.some((stop, index) => Math.abs(stop.position - expected.gradientStops[index].position) > 0.001
          || Math.abs(stop.color.r - expected.gradientStops[index].color.r) > 0.001
          || Math.abs(stop.color.g - expected.gradientStops[index].color.g) > 0.001
          || Math.abs(stop.color.b - expected.gradientStops[index].color.b) > 0.001
          || Math.abs((stop.color.a ?? 1) - expected.gradientStops[index].color.a) > 0.001)
        || !transformMatches) {
      throw Error(`Imported text gradient differs from the captured CSS gradient for ${element.id}`);
    }
  } else if (color) {
    const actual = textNode.getRangeFills(start, end);
    const solid = actual === figma.mixed ? null : actual.find(paint => paint.type === 'SOLID');
    const expected = webColor(color);
    if (!solid || Math.abs(solid.color.r - expected.color.r) > 0.001
        || Math.abs(solid.color.g - expected.color.g) > 0.001
        || Math.abs(solid.color.b - expected.color.b) > 0.001
        || Math.abs((solid.opacity ?? 1) - expected.opacity) > 0.001) {
      throw Error(`Imported component text fill differs from the captured typography for ${element.id}`);
    }
  }
  const expectedAlignment = ({ left: 'LEFT', center: 'CENTER', right: 'RIGHT', justified: 'JUSTIFIED',
    start: 'LEFT', end: 'RIGHT' })[
    String(expectedText.textAlign || expectedText.textAlignHorizontal || 'left').toLowerCase()];
  if (expectedAlignment && textNode.textAlignHorizontal !== expectedAlignment) {
    throw Error(`Imported component text alignment differs from the captured typography for ${element.id}`);
  }
}

async function webVerifyScreenTypography(figma, plan, frame, screen) {
  if (!Array.isArray(screen.elements) || screen.elements.length > 5000) {
    throw Error(`Typography verification scope is invalid for ${screen.id}`);
  }
  const elementsById = new Map();
  for (const node of frame.findAll(child => Boolean(child.getPluginData(WEB_ELEMENT_ID)))) {
    const elementId = node.getPluginData(WEB_ELEMENT_ID);
    if (elementsById.has(elementId)) throw Error(`Duplicate owned element ID ${elementId} in ${screen.id}`);
    elementsById.set(elementId, node);
  }
  const checks = [];
  for (const element of screen.elements) {
    if (element.kind !== 'text' && !(element.kind === 'component' && element.text)) continue;
    const owned = elementsById.get(element.id);
    if (!owned) throw Error(`Owned text element ${element.id} is missing from ${screen.id}`);
    let textNode = owned;
    if (element.kind === 'component') {
      const labels = owned.findAll(node => node.type === 'TEXT');
      if (labels.length !== 1) throw Error(`Component label count differs from the graph for ${element.id}`);
      textNode = labels[0];
    }
    if (textNode.type !== 'TEXT') throw Error(`Owned text element ${element.id} changed native type`);
    const nativeFont = webStoredTextFont(textNode, element);
    if (nativeFont) {
      webVerifyTextTypography(textNode, element, nativeFont);
      continue;
    }
    const requested = webTextStyleSpec(element);
    const length = textNode.characters.length;
    const observedFont = length ? textNode.getRangeFontName(0, length) : null;
    if (observedFont && observedFont !== figma.mixed
        && observedFont.family === requested.fontFamily && observedFont.style === requested.fontStyle) {
      webVerifyTextTypography(textNode, element,
        { family: requested.fontFamily, style: requested.fontStyle });
    } else {
      checks.push({ textNode, element });
    }
  }
  if (checks.length) {
    const fonts = webResolveFontMap(await webAvailableFonts(figma),
      [{ elements: checks.map(check => check.element) }]);
    nativeEditScope(figma, plan);
    for (const check of checks) {
      const expected = webFontFor(check.element, fonts);
      if (!expected) throw Error(`No verified native font is available for ${check.element.id}`);
      webVerifyTextTypography(check.textNode, check.element, expected.font);
    }
  }
}

function webCreateMaskWrapper(figma, element, created, content) {
  const masks = element.paint.alphaMasks || (element.paint.alphaMask ? [{ kind: 'linear', ...element.paint.alphaMask }] : []);
  let host = content || null;
  for (const [index, maskData] of masks.entries()) {
    const wrapper = figma.createFrame();
    created.add(wrapper);
    wrapper.name = `${index === 0 ? 'Mask wrapper' : `Mask wrapper ${index + 1}`} · ${element.id}`;
    wrapper.fills = [];
    wrapper.layoutMode = 'NONE';
    wrapper.clipsContent = false;
    wrapper.resize(element.box.width, element.box.height);
    const mask = figma.createRectangle();
    created.add(mask);
    mask.name = `Alpha mask ${index + 1} · ${element.id}`;
    mask.x = 0; mask.y = 0;
    mask.resize(element.box.width, element.box.height);
    mask.fills = [maskData.kind === 'radial' ? webRadialGradientPaint(maskData) : { type: 'GRADIENT_LINEAR',
      gradientTransform: maskData.angle === 180 ? [[0, 1, 0], [-1, 0, 1]] : [[1, 0, 0], [0, 1, 0]], gradientStops: webGradientStops(maskData.stops) }];
    mask.strokes = [];
    mask.isMask = true;
    mask.maskType = 'ALPHA';
    mask.setPluginData(WEB_ELEMENT_ID, `${element.id}:mask:${index + 1}`);
    wrapper.appendChild(mask);
    host = wrapper;
    if (content) {
      content.x = 0; content.y = 0;
      wrapper.appendChild(content);
    }
    // The next mask wraps the previous mask plus its content.
    content = wrapper;
  }
  return host;
}

// Figma rounds natural line heights up. Only give that fraction of a pixel to
// a transparent wrapper when the extra strip is empty and inside its owner.
function webFitLineWrapper(row, element, node, frames, screen) {
  if (!row || row.clipsContent || Object.keys(row.paint || {}).length || /[\r\n]/.test(node.characters)) return row;
  const box = row.box, height = node.height;
  if (!(height > box.height && height - box.height < 1 && height === Math.ceil(element.text.lineHeight))
      || Math.abs(element.text.lineHeight - box.height) > 0.02
      || element.box.y < box.y || element.box.y + element.box.height > box.y + box.height) return row;
  const owner = row.path?.[row.path.length - 1];
  const bounds = frames.get(owner)?.element.box || { y: 0, height: screen.layout.height };
  const bottom = box.y + height;
  if (bottom > bounds.y + bounds.height) return row;
  for (const peer of screen.elements) {
    if (peer.id === row.id || peer.path?.[peer.path.length - 1] !== owner) continue;
    const other = peer.box;
    if (other.x < box.x + box.width && other.x + other.width > box.x
        && other.y < bottom && other.y + other.height > box.y + box.height) return row;
  }
  return { ...row, box: { ...box, height } };
}

function webGapMain(figma) {
  return figma.currentPage.findAll(node => {
    if (node.type !== 'COMPONENT' || !node.getPluginData(WEB_GAP)) return false;
    const labels = node.findAll(child => child.type === 'TEXT');
    return labels.length === 1 && !labels[0].hasMissingFont;
  })[0] || null;
}

// The user may give the shared mark another font. Its words can be changed only after that font is loaded.
async function webLoadGapFonts(figma, screens) {
  const main = screens.some(screen => screen.elements.some(element => element.kind === 'annotation')) && webGapMain(figma);
  if (!main) return;
  const label = main.findAll(child => child.type === 'TEXT')[0];
  const fonts = label.fontName?.family ? [label.fontName] : label.getRangeAllFontNames(0, label.characters.length);
  await Promise.all(fonts.map(font => figma.loadFontAsync(font)));
}

// Marks what the import could not bring over. The first one on the page is the main component of all others.
function webGapNode(figma, element, main, fonts, created) {
  const node = main ? main.createInstance() : figma.createComponent();
  created.add(node);
  if (main) node.setPluginData(WEB_COMPONENT_MAIN, main.id);
  else {
    node.layoutMode = 'HORIZONTAL';
    node.primaryAxisSizingMode = node.counterAxisSizingMode = 'FIXED';
    node.primaryAxisAlignItems = node.counterAxisAlignItems = 'CENTER';
    node.clipsContent = true;
    // Half clear, because a chat widget can lie unseen over the whole page.
    node.fills = [webSolid('#ffe3f180')];
    node.strokes = [webSolid('#a3004f')];
    node.strokeWeight = 1;
    node.strokeAlign = 'INSIDE';
    node.dashPattern = [6, 4];
    const label = figma.createText();
    created.add(label);
    label.name = 'label';
    label.fontName = webFontFor(element, fonts).font;
    label.fontSize = 12;
    label.fills = [webSolid('#a3004f')];
    label.textAutoResize = 'WIDTH_AND_HEIGHT';
    node.appendChild(label);
  }
  const label = node.findAll(child => child.type === 'TEXT')[0];
  // An icon has no room for words. There the layer name tells the reason.
  label.visible = [`Not imported: ${element.label || element.id}`, 'Not imported'].some(words => {
    label.characters = words;
    return label.width + 12 <= element.box.width && label.height + 4 <= element.box.height;
  });
  return node;
}

function webCreateScreen(figma, screen, graph, created, baselines, fonts, x, images, videos, imageMains,
                         controls = webPrepareControls(figma, [screen], new Map(), fonts, created)) {
  const fallbackReport = [];
  const layoutDrifts = [];
  const layoutAdjustments = [];
  const root = figma.createFrame();
  created.add(root);
  root.name = screen.title || screen.id;
  root.resize(screen.layout.width, screen.layout.height);
  root.x = x;
  root.y = 0;
  root.clipsContent = true;
  root.layoutMode = 'NONE';
  root.fills = screen.layout.background ? [webSolid(screen.layout.background)] : [];
  root.setPluginData(WEB_DESIGN_KEY, `${graph.graph_id}/${screen.id}`);
  root.setPluginData(WEB_DESIGN_HASH, graph.graph_sha256);
  root.setPluginData(WEB_SCENE_VERSION, '3');
  figma.currentPage.appendChild(root);

  const frameElements = screen.elements.filter(element => element.kind === 'frame');
  const frames = new Map();
  for (const element of frameElements) {
    const frame = webCreateElement(figma, element, fallbackReport, graph.assets, videos, imageMains);
    created.add(frame);
    frame.clipsContent = element.clipsContent === true;
    frame.layoutMode = 'NONE';
    webNodePaint(frame, element);
    webBorderEdges(figma, frame, element, created);
    let host = frame;
    if (element.paint?.alphaMask || element.paint?.alphaMasks) host = webCreateMaskWrapper(figma, element, created, frame);
    frames.set(element.id, {frame, host, element});
  }

  const measured = new Map();
  for (const element of screen.elements) {
    if (element.kind !== 'text') continue;
    const path = element.path || [];
    const owner = frames.get(path[path.length - 1]);
    const node = webTextNode(figma, element, fonts, fallbackReport, layoutDrifts, created);
    if (owner) owner.element = webFitLineWrapper(owner.element, element, node, frames, screen);
    measured.set(element, { element, node, owner });
  }
  for (const line of measured.values()) line.parent = line.owner?.element;
  webLayoutText(measured, screen, layoutDrifts, layoutAdjustments);

  const gaps = new Map((screen.coverage?.omissions || []).map(row => [row.elementId, { element_id: row.elementId, label: row.reason }]));
  for (const element of screen.elements) if (element.kind === 'annotation') gaps.set(element.id, { element_id: element.id, label: element.label || element.id });
  let gapMain = screen.elements.some(element => element.kind === 'annotation') ? webGapMain(figma) : null;
  for (const element of screen.elements) {
    const path = element.path || [];
    const owner = frames.get(path[path.length - 1]);
    const parentElement = owner?.element;
    const parent = owner?.frame || root;
    const node = element.kind === 'frame' ? frames.get(element.id).frame
      : element.kind === 'component'
      ? webPlaceControl(controls.get(element), element, fonts, fallbackReport, layoutDrifts, created)
      : element.kind === 'text' ? measured.get(element).node
      : element.kind === 'annotation'
      ? webGapNode(figma, element, gapMain, fonts, created)
      : webCreateElement(figma, element, fallbackReport, images, videos, imageMains);
    created.add(node);
    node.setPluginData(WEB_ELEMENT_ID, element.id);
    const label = element.name || (element.kind === 'text' ? node.characters : element.text?.characters) || element.label || element.kind;
    node.name = label.slice(0, 100) + ' · ' + element.id;
    const gap = gaps.get(element.id);
    if (gap) {
      gap.node_id = node.id;
      node.setPluginData(WEB_GAP, JSON.stringify(gap));
      if (element.kind === 'annotation') { node.name = `Not imported: ${gap.label.slice(0, 80)} · ${element.id}`; gapMain ||= node; }
      else node.name = `${label.slice(0, 30)} · ${element.id} · not imported: ${gap.label.slice(0, 60)}`;
    }
    if (element.kind === 'frame' && element.paint?.borderSideColors && (element.paint.borderRadius > 0 || element.paint.cornerRadii)) fallbackReport.push({ element_id: element.id,
      type: 'border-colors', status: 'square-edge-approximation', reason: 'Separate edge fills do not follow the rounded corners.' });
    if (element.kind !== 'frame' && element.paint?.borderSideColors) fallbackReport.push({ element_id: element.id, type: 'border-colors',
      status: 'widest-color-fallback', reason: 'Separate edge colors apply to frames; this layer uses its widest border color.' });
    if ((element.kind === 'image' && node.type !== 'INSTANCE') || element.kind === 'video') webImagePaint(node, element);
    else if (element.kind === 'vector' && element.paint) {
      if (Number.isFinite(element.paint.opacity)) node.opacity = element.paint.opacity;
      if (element.paint.blendMode) node.blendMode = element.paint.blendMode;
      if (element.paint.effects) node.effects = webNativeEffects(element.paint.effects);
    }
    if (element.kind !== 'text') {
      const placed = element.kind === 'frame' ? frames.get(element.id).element : element;
      webPosition(node, placed, parentElement);
      if (element.turn) {
        // A picture turns or mirrors around its center.
        const [a, b, c, d] = element.turn, { width, height } = element.box;
        node.relativeTransform = [[a, c, node.x + (width - a * width - c * height) / 2], [b, d, node.y + (height - b * width - d * height) / 2]];
      }
    }
    if (element.kind === 'frame') {
      const record = frames.get(element.id);
      if (record.host !== node) {
        record.host.x = node.x; record.host.y = node.y;
        node.x = 0; node.y = 0;
      }
      (parentElement ? frames.get(parentElement.id).frame : root).appendChild(record.host);
    } else if (element.paint?.alphaMask || element.paint?.alphaMasks) {
      const x = node.x, y = node.y;
      const host = webCreateMaskWrapper(figma, element, created, node);
      host.x = x; host.y = y;
      parent.appendChild(host);
    }
    else parent.appendChild(node);
  }
  webApplyAutoLayoutHints(screen, frames);
  const sceneHash = webSceneHash(root);
  root.setPluginData(WEB_SCENE_HASH, sceneHash);
  baselines.set(root, sceneHash);
  return {
    screen_id: screen.id,
    frame_id: root.id,
    reused: false,
    editable: true,
    editable_node_count: root.findAll(node => ['TEXT', 'RECTANGLE', 'FRAME', 'INSTANCE', 'COMPONENT'].includes(node.type)).length,
    fallbacks: fallbackReport,
    layout_drifts: layoutDrifts,
    layout_adjustments: layoutAdjustments,
    unsupported: [...gaps.values()],
    gradients: screen.elements.filter(element => ['frame', 'component'].includes(element.kind)).flatMap(element => [element.paint?.radialGradient, element.paint?.linearGradient].filter(Boolean)
      .map(gradient => ({ element_id: element.id, stop_count: gradient.stops.length }))),
    viewport: { width: screen.layout.width, height: screen.layout.height },
  };
}

// The applied range and whether the lowest captured text actually sits inside the native frame.
function webCoverage(frame, screen) {
  const coverage = screen?.coverage;
  if (!coverage) return undefined;
  const last = coverage.lastText;
  let status = null;
  if (last) {
    const node = frame.findAll(item => item.getPluginData(WEB_ELEMENT_ID) === last.elementId)[0];
    let y = 0, cursor = node;
    while (cursor && cursor !== frame) { y += cursor.y; cursor = cursor.parent; }
    if (!node || cursor !== frame || node.visible === false) status = 'missing';
    else if (y >= frame.height || y + node.height <= 0) status = 'outside-viewport';
    else status = y + node.height <= frame.height + 1 ? 'verified' : 'partially-visible';
  }
  // A text that crosses the edge of the captured area is cut on the page too, so nothing is lost.
  const lost = { missing: 'last captured text is not inside the Figma frame', 'outside-viewport': 'last captured text is outside the Figma frame',
    'partially-visible': last?.bottom > coverage.height ? null : 'last captured text is cut by the Figma frame' }[status];
  const reasons = lost ? [...coverage.reasons, lost] : coverage.reasons;
  return { requested_extent: coverage.requestedExtent, extent: coverage.extent, height: frame.height,
    complete: coverage.complete && !lost, reasons, last_text: last ? { element_id: last.elementId, status } : null };
}

function webNoteLayers(node, layers) {
  layers.set(node.id, new Set(node.findAll(() => true).map(({ id }) => id)));
}

function webRollback(created, baselines, synchronousFailure, layers = new Map()) {
  const roots = [...created].filter(node => {
    let parent = node.parent;
    while (parent) {
      if (created.has(parent)) return false;
      parent = parent.parent;
    }
    return true;
  });
  const conflicts = [];
  const neededMains = new Set();
  let unknownOwner = false;
  function preserve(root) {
    conflicts.push(root.id);
    try {
      for (const item of root.findAll?.(n => n.type === 'INSTANCE') || []) {
        neededMains.add(item.getPluginData(WEB_COMPONENT_MAIN));
      }
    } catch (_) {
      unknownOwner = true;
    }
  }
  // Dependents are created after their mains. Walk backwards so preserved
  // instances retain the originals they reference, including transitive ones.
  for (const node of roots.reverse()) {
    try {
      const noted = layers.get(node.id);
      // Styles are still being bound, so the scene says nothing yet. A layer that nobody here drew does.
      if (synchronousFailure && noted && node.findAll(({ id }) => !noted.has(id)).length) {
        preserve(node);
        continue;
      }
      if (!synchronousFailure && (unknownOwner || neededMains.has(node.id) || !baselines.has(node) || webSceneHash(node) !== baselines.get(node)
          || (neededMains.size && node.findAll(n => neededMains.has(n.id)).length))) {
        preserve(node);
        continue;
      }
      node.remove();
    } catch (_) {
      preserve(node);
    }
  }
  return conflicts;
}

async function webBounded(promise, timeoutMs, message) {
  let timer;
  try {
    return await Promise.race([
      promise,
      new Promise((_, reject) => { timer = setTimeout(() => reject(Error(message)), timeoutMs); }),
    ]);
  } finally {
    clearTimeout(timer);
  }
}

function webPreviewNeedsWarmup(screen, receiptScreen, videos) {
  return !receiptScreen.reused && screen.elements.some(element => element.kind === 'image'
    || (element.kind === 'video' && videos[element.asset.sha256]?.mode === 'fallback'));
}

async function webExportPreview(frame, scale, warmup) {
  const options = { format: 'PNG', constraint: { type: 'SCALE', value: scale } };
  const deadline = Date.now() + 45_000;
  const render = () => {
    const remaining = deadline - Date.now();
    const message = 'Figma did not finish the requested screen preview export';
    if (remaining <= 0) throw Error(message);
    return webBounded(frame.exportAsync(options), remaining, message);
  };
  if (warmup) await render();
  return render();
}

async function webResolveImages(figma, plan, screens) {
  const imageHashes = new Set(screens.flatMap(screen => screen.elements.flatMap(element =>
    element.kind === 'image' ? [element.asset.sha256]
      : element.kind === 'video' ? [element.fallbackAsset.sha256] : [])));
  const resolved = {};
  for (const hash of imageHashes) {
    nativeEditScope(figma, plan);
    const bytes = figma.base64Decode(plan.web_design.assets[hash]);
    const image = figma.createImage(bytes);
    const stored = figma.getImageByHash(image.hash);
    if (!stored || typeof stored.getSizeAsync !== 'function') throw Error(`Native image ${hash} is unavailable for decode verification`);
    const size = await webBounded(stored.getSizeAsync(), 10_000, `Timed out decoding native image ${hash}`);
    nativeEditScope(figma, plan);
    if (!size || !Number.isFinite(size.width) || !Number.isFinite(size.height) || size.width <= 0 || size.height <= 0) {
      throw Error(`Native image ${hash} decoded to invalid dimensions`);
    }
    resolved[hash] = image.hash;
  }
  return resolved;
}

async function webResolveVideos(figma, plan, screens) {
  const resolved = {};
  for (const element of screens.flatMap(screen => screen.elements.filter(item => item.kind === 'video'))) {
    nativeEditScope(figma, plan);
    let error = null;
    try {
      const video = await webBounded(figma.createVideoAsync(figma.base64Decode(plan.web_design.assets[element.asset.sha256])),
        30_000, `Timed out creating native video ${element.id}`);
      if (!video || typeof video.hash !== 'string' || !video.hash) throw Error('Figma returned no video hash');
      const check = typeof figma.getVideoByHash === 'function' ? figma.getVideoByHash(video.hash) : video;
      if (!check || check.hash !== video.hash) throw Error('Native video hash readback failed');
      if (typeof check.getSizeAsync === 'function') {
        const size = await webBounded(check.getSizeAsync(), 10_000, `Timed out decoding native video ${element.id}`);
        if (!size || !Number.isFinite(size.width) || !Number.isFinite(size.height) || size.width <= 0 || size.height <= 0) {
          throw Error('Native video decoded to invalid dimensions');
        }
      }
      resolved[element.asset.sha256] = { mode: 'native', videoHash: video.hash };
    } catch (cause) {
      error = String(cause?.message || cause).slice(0, 240);
      const fallback = plan.web_design.assets[element.fallbackAsset.sha256];
      if (!fallback) throw Error(`Video ${element.id} failed and has no pinned frame fallback`);
      resolved[element.asset.sha256] = { mode: 'fallback', reason: error };
    }
    nativeEditScope(figma, plan);
  }
  return resolved;
}

async function webVerifyInstanceMains(figma, plan, frame) {
  nativeEditScope(figma, plan);
  const owners = new Map();
  const instances = frame.findAll(node => node.type === 'INSTANCE');
  const checks = instances.map(async instance => {
    const expected = instance.getPluginData(WEB_COMPONENT_MAIN);
    // The main of a gap mark can lie in an older import, and the user may restyle or delete it.
    if (expected && instance.getPluginData(WEB_GAP)) return { instance_id: instance.id, main_id: expected };
    if (!expected || typeof instance.getMainComponentAsync !== 'function') throw Error('Imported instance main identity is not pinned');
    const main = await webBounded(instance.getMainComponentAsync(), 10_000, 'Timed out reading an imported instance main');
    if (!main || main.id !== expected) throw Error(`Imported instance ${instance.id} resolves to a different local main`);
    let owner = main;
    while (owner && owner.parent?.id !== figma.currentPage.id) owner = owner.parent;
    if (!owner || main.type !== 'COMPONENT') throw Error('Imported instance main is detached');
    // The scene of the frame shows a change to a main in the component section.
    const section = owner.type === 'SECTION' && main.parent.id === owner.id;
    if (owner.id !== frame.id && !section) owners.set(owner.id, owner);
    const imageFamily = instance.getPluginData(WEB_IMAGE_COMPONENT_KEY);
    const mainFamily = main.getPluginData(WEB_IMAGE_COMPONENT_KEY);
    if (imageFamily !== mainFamily) {
      throw Error(`Imported image instance ${instance.id} resolves to a different component family`);
    }
    return { instance_id: instance.id, main_id: main.id, ...(section ? {section_id: owner.id} : {}), ...(imageFamily ? {component_key: imageFamily} : {}) };
  });
  const result = await Promise.all(checks);
  nativeEditScope(figma, plan);
  for (const owner of owners.values()) {
    if (owner.parent?.id !== figma.currentPage.id ||
        owner.getPluginData(WEB_DESIGN_HASH) !== plan.web_design.graph_sha256 ||
        !owner.getPluginData(WEB_DESIGN_KEY).startsWith(plan.web_design.graph_id + '/') ||
        !webSceneMatches(owner)) throw Error('Imported instance main owner changed');
  }
  return result;
}

async function webRead(figma, plan) {
  nativeEditScope(figma, plan);
  const owned = webOwnedFrames(figma.currentPage, plan.web_design);
  const screens = await Promise.all(plan.web_design.screens.map(async screen => {
    const frame = owned.get(screen.id);
    if (!frame) return { screen_id: screen.id, status: 'missing', frame_id: null, editable_node_count: 0 };
    const hashMatches = frame.getPluginData(WEB_DESIGN_HASH) === plan.web_design.graph_sha256;
    const sceneMatches = webSceneMatches(frame);
    let componentMains = [];
    try {
      componentMains = await webVerifyInstanceMains(figma, plan, frame);
      await webVerifyScreenTypography(figma, plan, frame, screen);
    }
    catch (error) {
      return { screen_id: screen.id, status: 'changed', frame_id: frame.id,
        error: `${String(error.message || error)}. Existing frame was preserved; use a new graph ID for a corrected import.` };
    }
    return {
      screen_id: screen.id,
      status: hashMatches && sceneMatches ? 'current' : 'changed',
      frame_id: frame.id,
      editable_node_count: frame.findAll(node => ['TEXT', 'RECTANGLE', 'FRAME', 'INSTANCE', 'COMPONENT'].includes(node.type)).length,
      viewport: { width: frame.width, height: frame.height },
      scene_fingerprint: frame.getPluginData(WEB_SCENE_HASH),
      component_mains: componentMains,
    };
  }));
  nativeEditScope(figma, plan);
  return { schema: 'draftmaru-web-design-receipt-v1', graph_id: plan.web_design.graph_id, graph_sha256: plan.web_design.graph_sha256, screens,
    ...webInteractionReceipt(figma, plan) };
}

function webLateChanges(figma, plan, receipts) {
  // A person may open another page meanwhile.
  const page = figma.currentPage, frame = id => page.children.find(node => node.id === id);
  const links = () => webInteractionRead({ currentPage: page }, plan), noted = links();
  return nativeLateChanges([
    ...receipts.map(({ frame_id }) => frame(frame_id)).map(node => ({ node, field: 'screen', read: () => node.parent.id === page.id && webSceneMatches(node) })),
    ...receipts.filter(({ reused }) => !reused).flatMap(({ frame_id }) => nativeLateTree(frame(frame_id))).filter(({ node }) => !node.getPluginData(WEB_HOTSPOT)),
    ...(noted ? [...noted.states.map(({ frame_id }, at) => ({ node: frame(frame_id), field: 'prototype', read: () => links().states[at] })),
      { node: frame(noted.flow_start_node_id), field: 'flowStartingPoints', read: () => links().flow_start }] : []),
  ]);
}

function webInteractionReceipt(figma, plan) {
  const interaction = webInteraction(plan.web_design);
  return interaction ? {[interaction.kind]: webInteractionRead(figma, plan)} : {};
}

function webOwnedFrames(page, design) {
  const keys = new Map(design.screens.map(s => [design.graph_id + '/' + s.id, s.id]));
  const owned = new Map();
  for (const node of page.children) {
    const id = keys.get(node.getPluginData(WEB_DESIGN_KEY));
    if (!id) continue;
    if (owned.has(id)) throw Error('Duplicate web screen owner: ' + id);
    owned.set(id, node);
  }
  return owned;
}

async function webCheckOwners(figma, plan, snapshot) {
  const owned = webOwnedFrames(figma.currentPage, plan.web_design);
  const current = new Map();
  for (const screen of plan.web_design.screens) {
    const frame = owned.get(screen.id);
    const before = snapshot?.get(screen.id);
    if (snapshot && frame?.id !== before?.id) throw Error('Web screen changed during font preparation: ' + screen.id);
    if (!frame) continue;
    const scene = webSceneHash(frame);
    if (frame.getPluginData(WEB_DESIGN_HASH) !== plan.web_design.graph_sha256 ||
        !webSceneMatches(frame) || (before && scene !== before.scene)) {
      throw Error(`Owned frame ${screen.id} changed; preserving its current editable scene`);
    }
    current.set(screen.id, {id: frame.id, scene});
    await webVerifyInstanceMains(figma, plan, frame);
    try { await webVerifyScreenTypography(figma, plan, frame, screen); }
    catch (error) {
      throw Error(`Owned frame ${screen.id} text style differs from the canonical graph; preserving it. Use a new graph ID to create a corrected frame. ${String(error.message || error)}`);
    }
  }
  return current;
}

async function webApply(figma, plan) {
  webValidate(plan);
  nativeEditScope(figma, plan);
  const page = figma.currentPage;
  const receipts = [];
  const created = new Set();
  const baselines = new Map();
  const layers = new Map();
  const imageMains = new Map();
  const createdAssets = [];
  let synchronousFailure = true;
  let totalPreviewBytes = 0;
  let interactionReadback = null;
  let changed = () => [];
  let stage = "preparing the screen";
  try {
    const resourcesBefore = await webSnapshotFileResources(figma, page, plan.web_design);
    const existingByScreen = await webCheckOwners(figma, plan);
    const newScreens = plan.web_design.screens.filter(screen => !existingByScreen.has(screen.id));
    const [fonts, images, videos] = await Promise.all([
      webResolveFonts(figma, newScreens.length ? plan.web_design.screens : []),
      webResolveImages(figma, plan, newScreens),
      webResolveVideos(figma, plan, newScreens),
    ]);
    nativeEditScope(figma, plan);
    await webPrimeGlyphs(figma, plan, newScreens, fonts);
    await webFitTracking(figma, newScreens, fonts);
    await webLoadGapFonts(figma, newScreens);
    nativeEditScope(figma, plan);
    await webCheckOwners(figma, plan, existingByScreen);
    nativeEditScope(figma, plan);
    const owned = webOwnedFrames(page, plan.web_design);
    let rightEdge = 0;
    for (const node of page.children) {
      const bounds = node.absoluteBoundingBox;
      rightEdge = Math.max(rightEdge, bounds ? bounds.x + bounds.width : node.x + node.width);
    }
    for (const screen of plan.web_design.screens) {
      const owner = owned.get(screen.id), previous = existingByScreen.get(screen.id);
      if (owner?.id !== previous?.id || (owner && webSceneHash(owner) !== previous.scene)) {
        throw Error('Web screen changed before component preparation: ' + screen.id);
      }
    }
    const webTokenBindings = newScreens.length && await webBindDesignTokens(
      figma,
      plan.web_design.web_tokens,
      plan.web_design.web_token_modes,
      createdAssets,
      plan.web_design.graph_id,
    );
    const controls = webPrepareControls(figma, plan.web_design.screens, owned, fonts, created);
    for (const control of controls.values()) if (created.has(control?.node)) webNoteLayers(control.node, layers);
    const gridStyleCache = new Map();
    const effectStyleCache = new Map();
    const textStyleCache = new Map();
    for (const control of controls.values()) {
      if (control?.node) {
        const ctrlElementEffects = Array.isArray(control.node.effects) && control.node.effects.length ? control.node.effects : null;
        if (ctrlElementEffects && !control.node.effectStyleId) {
          await nativeApplyLocalEffectStyle(figma, control.node, ctrlElementEffects, `Web/Effect/${ctrlElementEffects[0]?.type || 'EFFECT'}/${ctrlElementEffects.length}layer`, effectStyleCache, createdAssets);
        }
        const boundControlTextStyles = await webApplyTextStyles(figma, control.node, textStyleCache, createdAssets, webTokenBindings);
        await webBindScreenVariables(figma, control.node, webTokenBindings, null, boundControlTextStyles);
      }
    }
    const sectionNode = webOrganizeComponentSection(figma, page, plan.web_design, created);
    if (sectionNode) {
      if (created.has(sectionNode)) webNoteLayers(sectionNode, layers);
      // The mains stay in the section, and every screen gets an instance.
      for (const [element, control] of controls) {
        if (!control.node) continue;
        controls.set(element, {main: control.node});
        baselines.set(control.node, webSceneHash(control.node));
      }
      if (created.has(sectionNode)) baselines.set(sectionNode, webSceneHash(sectionNode));
    }
    for (const screen of plan.web_design.screens) {
      const existing = owned.get(screen.id);
      if (existing) {
        receipts.push({
          screen_id: screen.id,
          frame_id: existing.id,
          reused: true,
          editable: true,
          editable_node_count: existing.findAll(node => ['TEXT', 'RECTANGLE', 'FRAME', 'INSTANCE', 'COMPONENT'].includes(node.type)).length,
          fallbacks: [],
          unsupported: [],
          gradients: [],
          viewport: { width: existing.width, height: existing.height },
        });
        continue;
      }
      const x = rightEdge > 0 ? rightEdge + 160 : 0;
      rightEdge = x + screen.layout.width;
      stage = "creating " + screen.id;
      const receiptItem = webCreateScreen(figma, screen, plan.web_design, created, baselines, fonts, x, images, videos, imageMains, controls);
      const createdFrame = page.children.find(node => node.id === receiptItem.frame_id);
      if (createdFrame) {
        webNoteLayers(createdFrame, layers);
        await webResolveLayoutGrids(figma, createdFrame, screen, plan.web_design, gridStyleCache, createdAssets);
        const effectTargets = screen.elements.filter(el => Array.isArray(el?.paint?.effects) && el.paint.effects.length);
        if (effectTargets.length) {
          const elementsById = new Map();
          const allNodes = typeof createdFrame.findAll === 'function' ? createdFrame.findAll(() => true) : [];
          for (const n of [createdFrame, ...allNodes]) {
            const eid = n && typeof n.getPluginData === 'function' ? n.getPluginData(WEB_ELEMENT_ID) : '';
            if (eid && !elementsById.has(eid)) elementsById.set(eid, n);
          }
          for (const element of effectTargets) {
            const target = elementsById.get(element.id);
            if (target) {
              const effects = webNativeEffects(element.paint.effects);
              const effectType = effects[0]?.type || element.paint.effects[0]?.type || 'EFFECT';
              await nativeApplyLocalEffectStyle(figma, target, effects, `Web/Effect/${effectType}/${effects.length}layer`, effectStyleCache, createdAssets);
            }
          }
        }
        const boundScreenTextStyles = await webApplyTextStyles(figma, createdFrame, textStyleCache, createdAssets, webTokenBindings);
        await webBindScreenVariables(figma, createdFrame, webTokenBindings, screen.layout?.explicit_mode || null, boundScreenTextStyles);
        const finalHash = webSceneHash(createdFrame);
        createdFrame.setPluginData(WEB_SCENE_HASH, finalHash);
        baselines.set(createdFrame, finalHash);
      }
      receipts.push(receiptItem);
    }
    synchronousFailure = false;
    const receipt = {schema:'draftmaru-web-design-receipt-v1',graph_id:plan.web_design.graph_id,
      graph_sha256:plan.web_design.graph_sha256,screens:receipts};
    stage = "linking prototype states";
    interactionReadback = await webInteractionApply(figma, plan, new Set(receipts.filter(s => !s.reused).map(s => s.frame_id)));
    changed = webLateChanges(figma, plan, receipts);
    stage = "reading native nodes";
    const readback = await webBounded(nativeEditDiscovery(figma, plan), 30_000, 'Timed out during actual native discovery');
    nativeEditScope(figma, plan);
    for (const screen of receipts) {
      const frame = page.children.find(node => node.id === screen.frame_id);
      if (!frame || frame.type !== 'FRAME' || frame.getPluginData(WEB_DESIGN_KEY) !== `${plan.web_design.graph_id}/${screen.screen_id}`
          || frame.getPluginData(WEB_DESIGN_HASH) !== plan.web_design.graph_sha256
          || !webSceneMatches(frame)) {
        throw Error(`Actual editable frame readback failed for ${screen.screen_id}`);
      }
      await webVerifyScreenTypography(figma, plan,
        frame, plan.web_design.screens.find(item => item.id === screen.screen_id));
      screen.editable_node_count = frame.findAll(node => ['TEXT', 'RECTANGLE', 'FRAME', 'INSTANCE', 'COMPONENT'].includes(node.type)).length;
      if (screen.editable_node_count === 0) throw Error(`No editable native descendants in ${screen.screen_id}`);
      screen.component_mains = await webVerifyInstanceMains(figma, plan, frame);
      const coverage = webCoverage(frame, plan.web_design.screens.find(item => item.id === screen.screen_id));
      if (coverage) screen.coverage = coverage;
      const gradientIds = new Set(screen.gradients.map(gradient => gradient.element_id));
      const gradientNodes = gradientIds.size ? frame.findAll(node => gradientIds.has(node.getPluginData(WEB_ELEMENT_ID))) : [];
      for (const gradient of screen.gradients) {
        const matches = gradientNodes.filter(node => node.getPluginData(WEB_ELEMENT_ID) === gradient.element_id);
        if (matches.length !== 1 || !matches[0].fills?.some(fill => fill.type.startsWith('GRADIENT_') && fill.gradientStops?.length === gradient.stop_count)) {
          throw Error(`Actual gradient paint readback failed for ${gradient.element_id}`);
        }
      }
      if (plan.web_design.preview_width) {
        const requestedWidth = plan.web_design.preview_width;
        const maxPixels = 5_000_000;
        const scale = Math.min(requestedWidth / frame.width, Math.sqrt(maxPixels / (frame.width * frame.height)));
        const sourceScreen = plan.web_design.screens.find(item => item.id === screen.screen_id);
        const bytes = await webExportPreview(frame, scale, webPreviewNeedsWarmup(sourceScreen, screen, videos));
        totalPreviewBytes += bytes.length;
        if (bytes.length > 8_000_000 || totalPreviewBytes > 8_000_000) throw Error(`Previews exceed the private 8 MB total limit at ${screen.screen_id}`);
        screen.preview = {
          mimeType: 'image/png',
          width: Math.round(frame.width * scale),
          height: Math.round(frame.height * scale),
          data: figma.base64Encode(bytes),
        };
      }
    }
    nativeEditScope(figma, plan);
    for (const screen of receipts) {
      const frame = page.children.find(node => node.id === screen.frame_id);
      if (!frame || !webSceneMatches(frame)) throw Error(`Frame changed during preview export: ${screen.screen_id}`);
    }
    const resourcesAfter = await webSnapshotFileResources(figma, page, plan.web_design);
    const resource_audit = webDiffResourceAudit(resourcesBefore, resourcesAfter);
    const section_node_id = sectionNode?.id || null;
    return { receipt: {...receipt, resource_audit, section_node_id, ...(interactionReadback ? webInteractionReceipt(figma, plan) : {})}, readback, changed };
  } catch (error) {
    if (webInteraction(plan.web_design)) error = Error(stage + ": " + String(error.message || error));
    const late = changed();
    if (late.length) throw nativeLateError(figma, late, true, String(error.message || error));
    error.webDesignRollbackConflicts = webRollback(created, baselines, synchronousFailure, layers);
    // A frame that stays needs its variables and styles.
    if (!error.webDesignRollbackConflicts.length) for (const asset of createdAssets.reverse()) {
      try { asset?.remove?.(); } catch (_) {}
    }
    error.rollback_conflicts = error.webDesignRollbackConflicts.map(id => ({ node_id: id, reason: 'Changed after creation; preserved during rollback' }));
    throw error;
  }
}
