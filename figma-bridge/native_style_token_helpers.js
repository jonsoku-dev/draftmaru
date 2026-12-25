/* Shared style, token, color, and multi-mode helpers for Figma Design bridge runtimes. */
function nativeCloneJson(value) {
  return value !== undefined ? JSON.parse(JSON.stringify(value)) : value;
}

function nativeNumClose(a, b, tol = 1e-5) {
  return typeof a === 'number' && typeof b === 'number'
    && Number.isFinite(a) && Number.isFinite(b) && Math.abs(a - b) <= tol;
}

function nativeColorClose(a, b, tol = 0.01, alphaTol = 0.02) {
  if (!a || !b || typeof a !== 'object' || typeof b !== 'object') return false;
  if (!['r', 'g', 'b'].every(k => nativeNumClose(a[k], b[k], tol))) return false;
  const aa = a.a === undefined ? 1 : a.a;
  const ba = b.a === undefined ? 1 : b.a;
  return nativeNumClose(aa, ba, alphaTol);
}

function nativeNormalizeCssVarName(raw) {
  if (typeof raw === 'string' && raw.trim().startsWith('var(')) return raw.trim();
  const slug = String(raw || '').replace(/[^A-Za-z0-9_-]+/g, '-').replace(/^-+|-+$/g, '').toLowerCase();
  return slug ? `var(--${slug})` : null;
}

function nativeApplyWebCodeSyntax(variable, rawName) {
  if (!variable || typeof variable.setVariableCodeSyntax !== 'function') return;
  const expr = nativeNormalizeCssVarName(rawName);
  if (expr) {
    try { variable.setVariableCodeSyntax('WEB', expr); } catch (_) {}
  }
}

function nativeInferVariableScopes(name, type, fieldOrContext = null) {
  const scopes = new Set();
  const label = String(name || '');
  const fields = new Set();
  let hasTextNode = false;
  let hasStrokeJob = false;
  let hasFillJob = false;

  if (typeof fieldOrContext === 'string' && fieldOrContext) {
    fields.add(fieldOrContext);
    if (fieldOrContext === 'strokes' || fieldOrContext === 'borderColor' || fieldOrContext === 'border-color') hasStrokeJob = true;
    else if (fieldOrContext === 'color') hasTextNode = true;
    else if (fieldOrContext === 'fills' || fieldOrContext === 'background') hasFillJob = true;
  } else if (fieldOrContext instanceof Set) {
    for (const f of fieldOrContext) fields.add(String(f));
    if (fields.has('color')) hasTextNode = true;
    if (fields.has('borderColor') || fields.has('border-color') || fields.has('strokes')) hasStrokeJob = true;
    if (fields.has('background') || fields.has('fills')) hasFillJob = true;
  } else if (Array.isArray(fieldOrContext)) {
    for (const job of fieldOrContext) {
      if (!job || !job.field) continue;
      fields.add(job.field);
      if (job.field === 'strokes' || job.field === 'borderColor' || job.field === 'border-color') hasStrokeJob = true;
      else if (job.field === 'color' || (job.field === 'fills' && job.node?.type === 'TEXT')) hasTextNode = true;
      else if (job.field === 'fills' || job.field === 'background') hasFillJob = true;
    }
  }

  if (type === 'COLOR') {
    if (hasStrokeJob) scopes.add('STROKE_COLOR');
    if (hasTextNode) scopes.add('TEXT_FILL');
    if (hasFillJob) { scopes.add('FRAME_FILL'); scopes.add('SHAPE_FILL'); }
    if (!scopes.size) {
      if (/stroke|border|line|divider/i.test(label)) scopes.add('STROKE_COLOR');
      if (/ink|text|foreground|\bfg\b|font/i.test(label)) scopes.add('TEXT_FILL');
      if (/bg|background|surface|paper|brand|accent|primary|canvas|panel/i.test(label)) {
        scopes.add('FRAME_FILL');
        scopes.add('SHAPE_FILL');
      }
      if (!scopes.size) {
        scopes.add('FRAME_FILL');
        scopes.add('SHAPE_FILL');
        scopes.add('TEXT_FILL');
        scopes.add('STROKE_COLOR');
      }
    }
  } else if (type === 'FLOAT') {
    const cornerFields = ['cornerRadius', 'topLeftRadius', 'topRightRadius', 'bottomLeftRadius', 'bottomRightRadius', 'borderRadius', 'border-radius', 'radius'];
    const gapFields = ['paddingTop', 'paddingRight', 'paddingBottom', 'paddingLeft', 'itemSpacing', 'counterAxisSpacing', 'gridRowGap', 'gridColumnGap', 'padding', 'padding-inline', 'padding-block', 'gap', 'row-gap', 'column-gap', 'counter-gap', 'margin'];
    const sizeFields = ['width', 'height', 'minWidth', 'maxWidth', 'minHeight', 'maxHeight', 'min-width', 'max-width', 'min-height', 'max-height'];
    if (cornerFields.some(f => fields.has(f))) scopes.add('CORNER_RADIUS');
    for (const f of fields) {
      if (gapFields.includes(f) || f.startsWith('padding')) scopes.add('GAP');
    }
    if (sizeFields.some(f => fields.has(f))) scopes.add('WIDTH_HEIGHT');
    if (fields.has('strokeWeight') || fields.has('strokeTopWeight') || fields.has('strokeRightWeight') || fields.has('strokeBottomWeight') || fields.has('strokeLeftWeight') || fields.has('borderWidth') || fields.has('border-width')) scopes.add('STROKE_FLOAT');
    if (fields.has('opacity')) scopes.add('OPACITY');
    if (fields.has('fontSize') || fields.has('font-size')) scopes.add('FONT_SIZE');
    if (fields.has('lineHeight') || fields.has('line-height')) scopes.add('LINE_HEIGHT');
    if (fields.has('letterSpacing') || fields.has('letter-spacing')) scopes.add('LETTER_SPACING');
    if (fields.has('paragraphSpacing') || fields.has('paragraph-spacing')) scopes.add('PARAGRAPH_SPACING');
    if (!scopes.size) {
      if (/radius|corner|round/i.test(label)) scopes.add('CORNER_RADIUS');
      else if (/space|spacing|gap|pad|margin/i.test(label)) scopes.add('GAP');
      else if (/width|height/i.test(label)) scopes.add('WIDTH_HEIGHT');
      else if (/stroke.?weight|border.?width/i.test(label)) scopes.add('STROKE_FLOAT');
      else if (/opacity|alpha/i.test(label)) scopes.add('OPACITY');
      else if (/line.?height|leading/i.test(label)) scopes.add('LINE_HEIGHT');
      else if (/letter.?spacing|tracking/i.test(label)) scopes.add('LETTER_SPACING');
      else if (/type|font.?size|^font/i.test(label)) scopes.add('FONT_SIZE');
    }
  } else if (type === 'STRING') {
    if (fields.has('fontFamily') || /font|family/i.test(label)) scopes.add('FONT_FAMILY');
    else scopes.add('TEXT_CONTENT');
  }
  return [...scopes];
}

function nativeSetupCollectionModes(collection, desiredModes, options = {}) {
  const modes = Array.isArray(desiredModes) ? desiredModes.filter(m => typeof m === 'string' && m.trim()) : [];
  const created = options.created === true;
  const wantMultiMode = modes.length > 1;
  let modeFallback = null;
  if (!wantMultiMode && Array.isArray(collection.modes) && collection.modes.length > 1) {
    if (!modes.length) {
      // Existing multi-mode collection without explicit requested mode subset can reuse existing modes cleanly.
      return {
        wantMultiMode: true,
        modeFallback: null,
        defaultModeId: collection.defaultModeId,
        modes: collection.modes,
      };
    }
  }
  if (wantMultiMode && !created && Array.isArray(collection.modes) && collection.modes.length === 1) {
    modeFallback = 'starter-single-mode';
  }
  if (wantMultiMode && created) {
    if (typeof collection.renameMode === 'function') collection.renameMode(collection.defaultModeId, modes[0]);
    for (const extraMode of modes.slice(1)) {
      try {
        if (typeof collection.addMode === 'function') collection.addMode(extraMode);
      } catch (err) {
        if (/Limited to \d+ modes/i.test(String(err))) {
          modeFallback = 'starter-single-mode';
          break;
        }
        throw err;
      }
    }
  } else if (options.renameSingle && modes.length === 1 && collection.modes?.length === 1 && typeof collection.renameMode === 'function') {
    try { collection.renameMode(collection.defaultModeId, modes[0]); } catch (_) {}
  }
  return {
    wantMultiMode,
    modeFallback,
    defaultModeId: collection.defaultModeId,
    modes: Array.isArray(collection.modes) && collection.modes.length
      ? collection.modes
      : [{ modeId: collection.defaultModeId, name: modes[0] }],
  };
}

function nativeDefaultLayoutGrids(width, options = {}) {
  if (!Number.isFinite(width) || width <= 0) return [];
  const desktopMin = options.desktopMin ?? 1024;
  const tabletMin = options.tabletMin ?? 640;
  const desktopOffset = options.desktopOffset ?? 64;
  const includeVisibility = options.includeVisibility === true;
  const makePair = (count, gutterSize, offset) => includeVisibility
    ? [
        { pattern: 'COLUMNS', alignment: 'STRETCH', count, gutterSize, offset, visible: true },
        { pattern: 'GRID', sectionSize: 8, visible: false },
      ]
    : [
        { pattern: 'COLUMNS', alignment: 'STRETCH', count, gutterSize, offset },
        { pattern: 'GRID', sectionSize: 8 },
      ];
  if (width >= desktopMin) return makePair(12, 24, desktopOffset);
  if (width >= tabletMin) return makePair(8, 20, 32);
  return makePair(4, 16, 16);
}

// Figma returns a saved style with 32-bit numbers and with these defaults filled in, so both sides are compared without them.
// The type definitions name `false` for showShadowBehindNode, but Figma saves `true` when it is left out.
const NATIVE_STYLE_DEFAULTS = { visible: true, blendMode: 'NORMAL', spread: 0, showShadowBehindNode: true, blurType: 'NORMAL' };
const NATIVE_GRID_COLOR = '{"a":0.10000000149011612,"b":0,"g":0,"r":1}';
function nativeStyleValueKey(value) {
  return JSON.stringify(value, (_key, item) => {
    if (typeof item === 'number') return Math.fround(item);
    if (!item || typeof item !== 'object' || Array.isArray(item)) return item;
    return Object.fromEntries(Object.keys(item).sort().filter(key => item[key] !== NATIVE_STYLE_DEFAULTS[key]
      && !(key === 'boundVariables' && !Object.keys(item[key] || {}).length)
      && !(key === 'color' && 'pattern' in item && nativeStyleValueKey(item[key]) === NATIVE_GRID_COLOR)).map(key => [key, item[key]]));
  });
}

// False when someone changed the style in a way that the signature of a text style does not name.
function nativePlainTextStyle(style) {
  return (style.textCase ?? 'ORIGINAL') === 'ORIGINAL' && (style.leadingTrim ?? 'NONE') === 'NONE' && (style.textWrapStyle ?? 'AUTO') === 'AUTO'
    && !style.paragraphSpacing && !style.paragraphIndent && !style.listSpacing && !style.hangingPunctuation && !style.hangingList
    && Object.keys(style.boundVariables || {}).every(field => field === 'fontSize' || field === 'fontFamily');
}

async function nativeApplyLocalGridStyle(figma, frame, grids, styleName, styleCache, createdStyles = null) {
  if (!frame || typeof frame !== 'object') return { style: null, reused: false };
  if (!Array.isArray(grids) || !grids.length) {
    if (Array.isArray(grids) && 'layoutGrids' in frame) {
      try { frame.layoutGrids = []; } catch (_) {}
    }
    return { style: null, reused: false };
  }
  let sig;
  try {
    sig = nativeStyleValueKey(grids);
  } catch (_) {
    return { style: null, reused: false };
  }
  const hasStyleName = typeof styleName === 'string' && styleName.trim().length > 0;
  const cacheKey = (hasStyleName ? styleName : '') + '\0' + sig;
  if (hasStyleName && grids.every(g => g && typeof g === 'object') && typeof figma.createGridStyle === 'function' && (typeof frame.setGridStyleIdAsync === 'function' || 'gridStyleId' in frame)) {
    try {
      let style = styleCache && (styleCache.get(cacheKey) || styleCache.get(sig));
      let reused = Boolean(style);
      if (!style) {
        if (styleCache && !styleCache.get('__gridLoaded__')) {
          const existing = typeof figma.getLocalGridStylesAsync === 'function'
            ? await figma.getLocalGridStylesAsync()
            : typeof figma.getLocalGridStyles === 'function' ? figma.getLocalGridStyles() : [];
          for (const s of existing || []) {
            if (s && s.name) styleCache.set(s.name + '\0' + nativeStyleValueKey(s.layoutGrids), s);
          }
          styleCache.set('__gridLoaded__', true);
          style = styleCache.get(cacheKey);
          reused = Boolean(style);
        } else if (!styleCache) {
          const existing = typeof figma.getLocalGridStylesAsync === 'function'
            ? await figma.getLocalGridStylesAsync()
            : typeof figma.getLocalGridStyles === 'function' ? figma.getLocalGridStyles() : [];
          style = (existing || []).find(s => s && s.name === styleName && nativeStyleValueKey(s.layoutGrids) === sig) || null;
          reused = Boolean(style);
        }
        if (!style) {
          style = figma.createGridStyle();
          if (Array.isArray(createdStyles)) createdStyles.push(style);
          style.name = styleName;
          style.layoutGrids = grids;
        }
        if (styleCache) styleCache.set(cacheKey, style);
      }
      if (typeof frame.setGridStyleIdAsync === 'function') await frame.setGridStyleIdAsync(style.id);
      else frame.gridStyleId = style.id;
      return { style, reused };
    } catch (_) {
      // Fallback cleanly to direct layoutGrids assignment.
    }
  }
  if ('layoutGrids' in frame) {
    try { frame.layoutGrids = grids; } catch (_) {}
  }
  return { style: null, reused: false };
}

async function nativeApplyLocalTextStyle(figma, spec, styleCache, createdStyles = null) {
  // A style without a letter spacing comes back with 0 %.
  const fmtSpacing = v => (v && typeof v === 'object' && v.unit && v.unit !== 'AUTO' && v.value) ? `${v.unit}:${Math.fround(v.value)}` : '';
  const textStyleSig = (name, fontSize, fontName, lineHeight, letterSpacing, fsVarId, ffVarId, textDecoration) =>
    `${name}\0${Math.fround(fontSize)}\0${fontName?.family || ''}\0${fontName?.style || ''}\0${fmtSpacing(lineHeight)}\0${fmtSpacing(letterSpacing)}\0${fsVarId || ''}\0${ffVarId || ''}\0${textDecoration || 'NONE'}`;
  const reqFsVarId = spec.expectedFontSizeVarId || spec.fontSizeVar?.id || '';
  const reqFfVarId = spec.expectedFontFamilyVarId || spec.fontFamilyVar?.id || '';
  const sig = textStyleSig(spec.name, spec.fontSize, spec.fontName, spec.lineHeight, spec.letterSpacing, reqFsVarId, reqFfVarId, spec.textDecoration);
  if (styleCache && !styleCache.get('__textLoaded__')) {
    styleCache.set('__textLoaded__', true);
    try {
      const existing = typeof figma.getLocalTextStylesAsync === 'function'
        ? await figma.getLocalTextStylesAsync()
        : typeof figma.getLocalTextStyles === 'function' ? figma.getLocalTextStyles() : [];
      for (const ts of existing || []) {
        if (ts && ts.name && nativePlainTextStyle(ts)) {
          const k = textStyleSig(
            ts.name,
            ts.fontSize,
            ts.fontName,
            ts.lineHeight,
            ts.letterSpacing,
            ts.boundVariables?.fontSize?.id || '',
            ts.boundVariables?.fontFamily?.id || '',
            ts.textDecoration,
          );
          if (!spec.namePrefix || ts.name.startsWith(spec.namePrefix)) {
            styleCache.set(k, ts);
          }
        }
      }
    } catch (_) {}
  }
  let style = styleCache ? styleCache.get(sig) : null;
  if (style && reqFsVarId && style.boundVariables?.fontSize?.id !== reqFsVarId) {
    style = null;
  }
  if (style && reqFfVarId && style.boundVariables?.fontFamily?.id !== reqFfVarId) {
    style = null;
  }
  const axes = style?.fontName?.variationSettings, reqAxes = spec.fontName?.variationSettings;
  if (axes && Object.keys(reqAxes || {}).some(axis => Math.fround(axes[axis]) !== Math.fround(reqAxes[axis]))) style = null;
  let reused = Boolean(style);
  if (!style) {
    style = figma.createTextStyle();
    if (Array.isArray(createdStyles)) createdStyles.push(style);
    style.name = spec.name;
    style.fontName = spec.fontName;
    style.fontSize = spec.fontSize;
    if (spec.lineHeight) style.lineHeight = spec.lineHeight;
    if (spec.letterSpacing) style.letterSpacing = spec.letterSpacing;
    if (spec.textDecoration) style.textDecoration = spec.textDecoration;
    if (typeof style.setBoundVariable === 'function') {
      if (spec.fontSizeVar) { try { style.setBoundVariable('fontSize', spec.fontSizeVar); } catch (_) {} }
      if (spec.fontFamilyVar) { try { style.setBoundVariable('fontFamily', spec.fontFamilyVar); } catch (_) {} }
    }
    if (styleCache && (!spec.expectedFontSizeVarId || spec.fontSizeVar)) styleCache.set(sig, style);
    reused = false;
  }
  return { style, reused };
}

async function nativeApplyLocalEffectStyle(figma, node, effects, styleName, styleCache, createdStyles = null) {
  if (!node || typeof node !== 'object') return { style: null, reused: false };
  if (!Array.isArray(effects) || !effects.length) {
    if ('effects' in node) node.effects = effects || [];
    return { style: null, reused: false };
  }
  const sig = `${styleName}\0${nativeStyleValueKey(effects)}`;
  if (typeof figma.createEffectStyle === 'function' && (typeof node.setEffectStyleIdAsync === 'function' || 'effectStyleId' in node)) {
    try {
      let style = styleCache && styleCache.get(sig);
      let reused = Boolean(style);
      if (!style) {
        if (styleCache && !styleCache.get('__effectLoaded__')) {
          const existing = typeof figma.getLocalEffectStylesAsync === 'function'
            ? await figma.getLocalEffectStylesAsync()
            : typeof figma.getLocalEffectStyles === 'function' ? figma.getLocalEffectStyles() : [];
          for (const es of existing || []) {
            if (es && es.name) styleCache.set(`${es.name}\0${nativeStyleValueKey(es.effects || [])}`, es);
          }
          styleCache.set('__effectLoaded__', true);
          style = styleCache.get(sig);
          reused = Boolean(style);
        } else if (!styleCache) {
          const existing = typeof figma.getLocalEffectStylesAsync === 'function'
            ? await figma.getLocalEffectStylesAsync()
            : typeof figma.getLocalEffectStyles === 'function' ? figma.getLocalEffectStyles() : [];
          style = (existing || []).find(es => es && es.name === styleName && nativeStyleValueKey(es.effects || []) === nativeStyleValueKey(effects)) || null;
          reused = Boolean(style);
        }
        if (!style) {
          style = figma.createEffectStyle();
          if (Array.isArray(createdStyles)) createdStyles.push(style);
          style.name = styleName;
          style.effects = effects;
        }
        if (styleCache) styleCache.set(sig, style);
      }
      if (typeof node.setEffectStyleIdAsync === 'function') await node.setEffectStyleIdAsync(style.id);
      else node.effectStyleId = style.id;
      return { style, reused };
    } catch (_) {}
  }
  if ('effects' in node) node.effects = effects;
  return { style: null, reused: false };
}

function nativeHexToRgba(hex) {
  if (typeof hex !== 'string') return null;
  const match = /^#([0-9a-fA-F]{6})([0-9a-fA-F]{2})?$/.exec(hex.trim());
  if (!match) return null;
  const body = match[1];
  const alphaHex = match[2];
  return {
    r: parseInt(body.slice(0, 2), 16) / 255,
    g: parseInt(body.slice(2, 4), 16) / 255,
    b: parseInt(body.slice(4, 6), 16) / 255,
    a: alphaHex ? parseInt(alphaHex, 16) / 255 : 1,
  };
}

function nativeRgbToHex(color) {
  if (!color || typeof color !== 'object') return null;
  if (!['r', 'g', 'b'].every(k => Number.isFinite(color[k]))) return null;
  const ch = v => Math.max(0, Math.min(255, Math.round(Number(v) * 255))).toString(16).padStart(2, '0').toUpperCase();
  return '#' + ch(color.r) + ch(color.g) + ch(color.b);
}

function nativeFirstSolidColor(paints) {
  if (!Array.isArray(paints)) return null;
  for (const p of paints) {
    if (!p || p.type !== 'SOLID' || p.visible === false || !p.color) continue;
    return {
      r: p.color.r,
      g: p.color.g,
      b: p.color.b,
      opacity: typeof p.opacity === 'number' && Number.isFinite(p.opacity) ? p.opacity : 1,
    };
  }
  return null;
}

function nativeFirstSolidHex(paints) {
  const c = nativeFirstSolidColor(paints);
  return c ? nativeRgbToHex(c) : null;
}

function nativeBindSolidPaint(figmaApi, paint, variable) {
  if (!paint || !variable) return paint;
  const vars = figmaApi?.variables;
  if (vars && typeof vars.setBoundVariableForPaint === 'function') {
    return vars.setBoundVariableForPaint(paint, 'color', variable);
  }
  return paint;
}

async function nativeLoadTextNodeFonts(figmaApi, textNode, extraFonts = []) {
  if (!figmaApi || typeof figmaApi.loadFontAsync !== 'function' || !textNode) return [];
  const seen = new Set();
  const candidates = [];
  const pushFont = f => {
    if (!f || typeof f !== 'object' || typeof f.family !== 'string' || typeof f.style !== 'string') return;
    const key = `${f.family}\0${f.style}`;
    if (seen.has(key)) return;
    seen.add(key);
    candidates.push({ family: f.family, style: f.style });
  };
  const len = typeof textNode.characters === 'string' ? textNode.characters.length : 0;
  if (typeof textNode.fontName === 'symbol') {
    if (typeof textNode.getRangeAllFontNames === 'function' && len > 0) {
      for (const f of textNode.getRangeAllFontNames(0, len) || []) pushFont(f);
    }
    if (!candidates.length && typeof textNode.getRangeFontName === 'function') {
      const rf = textNode.getRangeFontName(0, Math.min(1, len));
      if (rf && typeof rf !== 'symbol') pushFont(rf);
    }
  } else {
    pushFont(textNode.fontName);
    if (typeof textNode.getRangeAllFontNames === 'function' && len > 0) {
      for (const f of textNode.getRangeAllFontNames(0, len) || []) pushFont(f);
    }
  }
  for (const extra of extraFonts || []) pushFont(extra);
  for (const font of candidates) {
    await figmaApi.loadFontAsync(font);
  }
  return candidates;
}

if (typeof module !== 'undefined') {
  module.exports = {
    nativeCloneJson,
    nativeNumClose,
    nativeColorClose,
    nativeHexToRgba,
    nativeRgbToHex,
    nativeFirstSolidColor,
    nativeFirstSolidHex,
    nativeBindSolidPaint,
    nativeLoadTextNodeFonts,
    nativeApplyWebCodeSyntax,
    nativeInferVariableScopes,
    nativeSetupCollectionModes,
    nativeDefaultLayoutGrids,
    nativeApplyLocalGridStyle,
    nativeApplyLocalTextStyle,
    nativeApplyLocalEffectStyle,
  };
}
