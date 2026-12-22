'use strict';
// Non-destructive Design canvas verification overlay, discrepancy navigator, and mode reader.
// Mirrors library/schema-ids.json#/ids/deviceOverlayPlan/id.

var SCHEMA_DEVICE_OVERLAY = 'figma-flow-device-overlay-v2';
var PLUGIN_DATA_KEY = 'figmaFlowDeviceOverlay';
var MAX_PINS = 64;
var MAX_SELECTION = 32;
var OVERLAY_GAP = 64;
var HEADER_HEIGHT = 40;
var PIN_SIZE = 18;

var VERDICT_COLORS = {
  'fix-required': { r: 0.937, g: 0.267, b: 0.267 },
  'platform-variance': { r: 0.961, g: 0.62, b: 0.043 },
  approved: { r: 0.133, g: 0.773, b: 0.369 }
};

function _overlayMeta(node) {
  if (!node || typeof node.getPluginData !== 'function') {
    return null;
  }
  var raw = node.getPluginData(PLUGIN_DATA_KEY);
  if (!raw || typeof raw !== 'string') {
    return null;
  }
  try {
    var parsed = JSON.parse(raw);
    if (parsed && parsed.owner === 'figma-flow') {
      return parsed;
    }
  } catch (_err) {
    return null;
  }
  return null;
}

function _pageOwnsNode(page, node) {
  if (typeof nativeNodeBelongsToPage === 'function') {
    return nativeNodeBelongsToPage(node, page);
  }
  var cursor = node;
  while (cursor) {
    if (cursor === page || (page && cursor.id && cursor.id === page.id)) {
      return true;
    }
    cursor = cursor.parent || null;
  }
  return false;
}

function _solidFill(rgb, opacity) {
  if (typeof nativeSolidPaint === 'function') {
    return nativeSolidPaint(rgb, opacity);
  }
  return [{
    type: 'SOLID',
    visible: true,
    opacity: typeof opacity === 'number' ? opacity : 1,
    color: { r: rgb.r, g: rgb.g, b: rgb.b }
  }];
}

function _findOverlayNodes(page, targetFrameId) {
  var out = [];
  if (!page || !Array.isArray(page.children)) {
    return out;
  }
  for (var i = 0; i < page.children.length; i++) {
    var child = page.children[i];
    var meta = _overlayMeta(child);
    if (!meta) {
      continue;
    }
    if (!targetFrameId || meta.targetFrameId === targetFrameId) {
      out.push(child);
    }
  }
  return out;
}

function _frameDigest(frame) {
  if (!frame || typeof frame !== 'object') {
    return null;
  }
  var children = Array.isArray(frame.children) ? frame.children.map(function (c) {
    return {
      id: c && c.id,
      name: c && c.name,
      x: c && c.x,
      y: c && c.y,
      width: c && c.width,
      height: c && c.height,
      visible: c && c.visible
    };
  }) : [];
  var raw = JSON.stringify({
    id: frame.id,
    name: frame.name,
    x: frame.x,
    y: frame.y,
    width: frame.width,
    height: frame.height,
    visible: frame.visible,
    fills: frame.fills || null,
    strokes: frame.strokes || null,
    children: children
  });
  var h = 2166136261;
  for (var i = 0; i < raw.length; i++) {
    h ^= raw.charCodeAt(i);
    h = Math.imul(h, 16777619) >>> 0;
  }
  return ('00000000' + h.toString(16)).slice(-8);
}

function _viewportSnapshot(figmaApi, page) {
  var sel = Array.isArray(page && page.selection) ? page.selection.map(function (n) { return n && n.id; }).filter(Boolean) : [];
  var vp = figmaApi && figmaApi.viewport ? figmaApi.viewport : null;
  var center = vp && vp.center && typeof vp.center === 'object' ? { x: vp.center.x, y: vp.center.y } : null;
  var bounds = vp && vp.bounds && typeof vp.bounds === 'object' ? { x: vp.bounds.x, y: vp.bounds.y, width: vp.bounds.width, height: vp.bounds.height } : null;
  var zoom = vp && typeof vp.zoom === 'number' && Number.isFinite(vp.zoom) ? vp.zoom : null;
  return { selectionIds: sel, viewport: { center: center, bounds: bounds, zoom: zoom } };
}

function _targetBounds(node) {
  if (!node || typeof node !== 'object') {
    return null;
  }
  var ab = node.absoluteBoundingBox;
  if (ab && typeof ab === 'object' && typeof ab.width === 'number' && typeof ab.height === 'number') {
    return { x: ab.x, y: ab.y, width: ab.width, height: ab.height };
  }
  return {
    x: typeof node.x === 'number' ? node.x : 0,
    y: typeof node.y === 'number' ? node.y : 0,
    width: typeof node.width === 'number' ? node.width : 0,
    height: typeof node.height === 'number' ? node.height : 0
  };
}

function _findTargetOnPage(page, targetFrameId) {
  if (!page || !targetFrameId || !Array.isArray(page.children)) {
    return null;
  }
  for (var i = 0; i < page.children.length; i++) {
    if (page.children[i] && page.children[i].id === targetFrameId) {
      return page.children[i];
    }
  }
  return null;
}

async function clearDeviceOverlay(figmaApi, page, targetFrameId) {
  if (!page) {
    return { schema: SCHEMA_DEVICE_OVERLAY, action: 'clear', removed: 0, targetFrameDigest: null, source_frame_immutable: true };
  }
  var targetFrame = targetFrameId ? _findTargetOnPage(page, targetFrameId) : null;
  if (!targetFrame && targetFrameId && figmaApi && typeof figmaApi.getNodeByIdAsync === 'function') {
    targetFrame = await figmaApi.getNodeByIdAsync(targetFrameId);
  }
  var beforeDigest = _frameDigest(targetFrame);
  var matches = _findOverlayNodes(page, targetFrameId);
  var removed = 0;
  for (var i = 0; i < matches.length; i++) {
    if (typeof matches[i].remove === 'function') {
      matches[i].remove();
      removed++;
    }
  }
  var afterDigest = _frameDigest(targetFrame);
  return {
    schema: SCHEMA_DEVICE_OVERLAY,
    action: 'clear',
    targetFrameId: targetFrameId || null,
    removed: removed,
    targetFrameDigest: afterDigest,
    source_frame_immutable: beforeDigest === afterDigest
  };
}

function toggleDeviceOverlay(figmaApi, page, targetFrameId, visible) {
  var targetFrame = targetFrameId ? _findTargetOnPage(page, targetFrameId) : null;
  var beforeDigest = _frameDigest(targetFrame);
  var matches = _findOverlayNodes(page, targetFrameId);
  var nextVisible = Boolean(visible);
  for (var i = 0; i < matches.length; i++) {
    matches[i].visible = nextVisible;
  }
  var afterDigest = _frameDigest(targetFrame);
  return {
    schema: SCHEMA_DEVICE_OVERLAY,
    action: 'toggle',
    targetFrameId: targetFrameId || null,
    visible: nextVisible,
    updated: matches.length,
    targetFrameDigest: afterDigest,
    source_frame_immutable: beforeDigest === afterDigest
  };
}

async function placeDeviceOverlay(figmaApi, page, plan) {
  if (!figmaApi || !page || !plan || typeof plan !== 'object') {
    throw new Error('placeDeviceOverlay requires figma, page, and plan');
  }
  var targetFrameId = String(plan.targetFrameId || '');
  if (!targetFrameId) {
    throw new Error('placeDeviceOverlay requires plan.targetFrameId');
  }
  var targetFrame = await figmaApi.getNodeByIdAsync(targetFrameId);
  if (!targetFrame || !_pageOwnsNode(page, targetFrame)) {
    throw new Error('Target frame was not found on active Design page: ' + targetFrameId);
  }

  // Always replace only Figma Flow owned overlay siblings; targetFrame is never modified.
  var beforeDigest = _frameDigest(targetFrame);
  var prior = _findOverlayNodes(page, targetFrameId);
  var removed = 0;
  for (var i = 0; i < prior.length; i++) {
    if (typeof prior[i].remove === 'function') {
      prior[i].remove();
      removed++;
    }
  }

  var frameW = typeof targetFrame.width === 'number' && Number.isFinite(targetFrame.width) && targetFrame.width > 0 ? targetFrame.width : 390;
  var frameH = typeof targetFrame.height === 'number' && Number.isFinite(targetFrame.height) && targetFrame.height > 0 ? targetFrame.height : 844;
  var label = String(plan.label || 'Device Verify');

  var container = figmaApi.createFrame();
  container.name = '[Figma Flow · Device Verify] ' + label;
  container.x = (typeof targetFrame.x === 'number' && Number.isFinite(targetFrame.x) ? targetFrame.x : 0) + frameW + OVERLAY_GAP;
  container.y = typeof targetFrame.y === 'number' && Number.isFinite(targetFrame.y) ? targetFrame.y : 0;
  container.resize(frameW, frameH + HEADER_HEIGHT);
  container.clipsContent = true;
  container.fills = _solidFill({ r: 0.06, g: 0.09, b: 0.16 }, 1);
  if (typeof container.setPluginData === 'function') {
    container.setPluginData(PLUGIN_DATA_KEY, JSON.stringify({
      owner: 'figma-flow',
      version: 2,
      targetFrameId: targetFrameId,
      runId: String(plan.runId || label)
    }));
  }

  var header = figmaApi.createFrame();
  header.name = 'Verification Header';
  header.x = 0;
  header.y = 0;
  header.resize(frameW, HEADER_HEIGHT);
  header.fills = _solidFill({ r: 0.118, g: 0.161, b: 0.231 }, 1);
  container.appendChild(header);

  var shotRect = figmaApi.createRectangle();
  shotRect.name = 'Captured Device Surface';
  shotRect.x = 0;
  shotRect.y = HEADER_HEIGHT;
  shotRect.resize(frameW, frameH);
  if (plan.screenshotBytes && typeof figmaApi.createImage === 'function') {
    var img = figmaApi.createImage(plan.screenshotBytes);
    shotRect.fills = [{ type: 'IMAGE', scaleMode: 'FIT', imageHash: img.hash }];
  } else {
    shotRect.fills = _solidFill({ r: 0.96, g: 0.97, b: 0.99 }, 0.95);
  }
  container.appendChild(shotRect);

  var rawIssues = Array.isArray(plan.issues) ? plan.issues : [];
  var count = Math.min(rawIssues.length, MAX_PINS);
  var srcW = typeof plan.deviceWidth === 'number' && Number.isFinite(plan.deviceWidth) && plan.deviceWidth > 0 ? plan.deviceWidth : frameW;
  var srcH = typeof plan.deviceHeight === 'number' && Number.isFinite(plan.deviceHeight) && plan.deviceHeight > 0 ? plan.deviceHeight : frameH;
  var scaleX = frameW / srcW;
  var scaleY = frameH / srcH;

  for (var j = 0; j < count; j++) {
    var issue = rawIssues[j] || {};
    var validBounds = Array.isArray(issue.bounds) && issue.bounds.length === 4 && issue.bounds.every(function (v) { return typeof v === 'number' && Number.isFinite(v); });
    var bounds = validBounds ? issue.bounds : [0, 0, frameW, 24];
    var vx1 = Math.max(0, Number(bounds[0]) * scaleX);
    var vy1 = Math.max(0, Number(bounds[1]) * scaleY);
    var bw = Math.max(8, (Number(bounds[2]) - Number(bounds[0])) * scaleX);
    var bh = Math.max(8, (Number(bounds[3]) - Number(bounds[1])) * scaleY);
    var verdict = String(issue.verdict || 'fix-required');
    var color = VERDICT_COLORS[verdict] || VERDICT_COLORS['fix-required'];

    var highlight = figmaApi.createRectangle();
    highlight.name = 'Issue Box #' + String(j + 1) + ' (' + String(issue.code || 'diff') + ')';
    highlight.x = vx1;
    highlight.y = HEADER_HEIGHT + vy1;
    highlight.resize(bw, bh);
    highlight.fills = _solidFill(color, 0.14);
    highlight.strokes = _solidFill(color, 0.95);
    highlight.strokeWeight = 2;
    container.appendChild(highlight);

    var pin = figmaApi.createEllipse ? figmaApi.createEllipse() : figmaApi.createRectangle();
    pin.name = 'Pin #' + String(j + 1);
    pin.x = Math.max(0, vx1 - 4);
    pin.y = Math.max(HEADER_HEIGHT, HEADER_HEIGHT + vy1 - 4);
    pin.resize(PIN_SIZE, PIN_SIZE);
    pin.fills = _solidFill(color, 1);
    container.appendChild(pin);
  }

  page.appendChild(container);
  var afterDigest = _frameDigest(targetFrame);
  return {
    schema: SCHEMA_DEVICE_OVERLAY,
    action: 'place',
    overlayNodeId: container.id,
    targetFrameId: targetFrameId,
    removedPrior: removed,
    pinsPlaced: count,
    bounds: { x: container.x, y: container.y, width: container.width, height: container.height },
    targetFrameDigest: afterDigest,
    source_frame_immutable: beforeDigest === afterDigest
  };
}

async function jumpToDiscrepancy(figmaApi, page, nodeId) {
  if (!figmaApi || !page || !nodeId) {
    throw new Error('jumpToDiscrepancy requires figma, page, and nodeId');
  }
  var node = await figmaApi.getNodeByIdAsync(String(nodeId));
  if (!node || !_pageOwnsNode(page, node)) {
    throw new Error('Target node is missing or outside active Design page: ' + String(nodeId));
  }
  var before = _viewportSnapshot(figmaApi, page);
  var targetBounds = _targetBounds(node);
  page.selection = [node];
  if (figmaApi.viewport && typeof figmaApi.viewport.scrollAndZoomIntoView === 'function') {
    figmaApi.viewport.scrollAndZoomIntoView([node]);
  }
  var after = _viewportSnapshot(figmaApi, page);
  var selectionChanged = JSON.stringify(before.selectionIds) !== JSON.stringify(after.selectionIds);
  var viewportChanged = JSON.stringify(before.viewport) !== JSON.stringify(after.viewport);
  return {
    schema: SCHEMA_DEVICE_OVERLAY,
    action: 'jump',
    nodeId: node.id,
    name: node.name || '',
    before: before,
    after: after,
    targetBounds: targetBounds,
    selectionChanged: selectionChanged,
    viewportChanged: viewportChanged
  };
}

function _colorSummary(paints) {
  if (typeof nativeFirstSolidColor === 'function') {
    var c = nativeFirstSolidColor(paints);
    return c ? { r: c.r, g: c.g, b: c.b, a: c.opacity } : null;
  }
  if (!Array.isArray(paints)) {
    return null;
  }
  for (var i = 0; i < paints.length; i++) {
    var p = paints[i];
    if (p && p.visible !== false && p.type === 'SOLID' && p.color) {
      return { r: p.color.r, g: p.color.g, b: p.color.b, a: typeof p.opacity === 'number' ? p.opacity : 1 };
    }
  }
  return null;
}

function collectSelectionInspect(figmaApi, page) {
  var sel = page && Array.isArray(page.selection) ? page.selection : [];
  var count = Math.min(sel.length, MAX_SELECTION);
  var items = [];
  for (var i = 0; i < count; i++) {
    var node = sel[i];
    if (!node) {
      continue;
    }
    var semantic = '';
    if (typeof node.getPluginData === 'function') {
      semantic = node.getPluginData('semanticKey') || '';
    }
    var bvCount = 0;
    if (node.boundVariables && typeof node.boundVariables === 'object') {
      var bvKeys = Object.keys(node.boundVariables);
      for (var bi = 0; bi < bvKeys.length; bi++) {
        var bKey = bvKeys[bi];
        if (bKey !== 'fills' && bKey !== 'strokes' && node.boundVariables[bKey]) bvCount++;
      }
    }
    var paintLists = [node.fills, node.strokes];
    for (var pi = 0; pi < paintLists.length; pi++) {
      var plist = paintLists[pi];
      if (!Array.isArray(plist)) continue;
      for (var pj = 0; pj < plist.length; pj++) {
        if (plist[pj] && plist[pj].boundVariables && plist[pj].boundVariables.color) bvCount++;
      }
    }
    items.push({
      id: node.id || '',
      name: node.name || '',
      type: node.type || '',
      semanticKey: semantic,
      bounds: {
        x: typeof node.x === 'number' ? node.x : 0,
        y: typeof node.y === 'number' ? node.y : 0,
        width: typeof node.width === 'number' ? node.width : 0,
        height: typeof node.height === 'number' ? node.height : 0
      },
      characters: typeof node.characters === 'string' ? node.characters : undefined,
      fontSize: typeof node.fontSize === 'number' ? node.fontSize : undefined,
      cornerRadius: typeof node.cornerRadius === 'number' ? node.cornerRadius : undefined,
      strokeWeight: typeof node.strokeWeight === 'number' ? node.strokeWeight : undefined,
      layoutMode: typeof node.layoutMode === 'string' ? node.layoutMode : undefined,
      layoutWrap: typeof node.layoutWrap === 'string' ? node.layoutWrap : undefined,
      layoutSizingHorizontal: typeof node.layoutSizingHorizontal === 'string' ? node.layoutSizingHorizontal : undefined,
      layoutSizingVertical: typeof node.layoutSizingVertical === 'string' ? node.layoutSizingVertical : undefined,
      textStyleId: typeof node.textStyleId === 'string' ? node.textStyleId : undefined,
      effectStyleId: typeof node.effectStyleId === 'string' ? node.effectStyleId : undefined,
      gridStyleId: typeof node.gridStyleId === 'string' ? node.gridStyleId : undefined,
      boundVariableCount: bvCount,
      fillColor: _colorSummary(node.fills),
      resolvedVariableModes: node.resolvedVariableModes || null,
      explicitVariableModes: node.explicitVariableModes || null
    });
  }
  return {
    schema: SCHEMA_DEVICE_OVERLAY,
    action: 'selection-inspect',
    count: items.length,
    truncated: sel.length > MAX_SELECTION,
    items: items
  };
}

async function readVariableModes(figmaApi, page, frameId) {
  var target = frameId ? await figmaApi.getNodeByIdAsync(String(frameId)) : (page && page.selection && page.selection[0]);
  if (!target || !_pageOwnsNode(page, target)) {
    throw new Error('Target node for variable mode inspection not found on active page');
  }
  return {
    schema: SCHEMA_DEVICE_OVERLAY,
    action: 'read-modes',
    nodeId: target.id || '',
    name: target.name || '',
    resolvedVariableModes: target.resolvedVariableModes || {},
    explicitVariableModes: target.explicitVariableModes || {}
  };
}

async function dispatchDeviceOverlayPlan(figmaApi, page, plan) {
  var action = String((plan && plan.action) || 'place');
  if (action === 'place') {
    return placeDeviceOverlay(figmaApi, page, plan);
  }
  if (action === 'toggle') {
    return toggleDeviceOverlay(figmaApi, page, plan.targetFrameId, plan.visible !== false);
  }
  if (action === 'clear') {
    return clearDeviceOverlay(figmaApi, page, plan.targetFrameId);
  }
  if (action === 'jump') {
    return jumpToDiscrepancy(figmaApi, page, plan.nodeId);
  }
  if (action === 'selection-inspect') {
    return collectSelectionInspect(figmaApi, page);
  }
  if (action === 'read-modes') {
    return readVariableModes(figmaApi, page, plan.targetFrameId || plan.nodeId);
  }
  throw new Error('Unsupported device overlay action: ' + action);
}

async function dispatchV2DynamicPlan(figmaApi, page, plan) {
  if (!plan || typeof plan !== 'object') {
    throw new Error('dispatchV2DynamicPlan requires a dynamic plan envelope');
  }
  var kind = String(plan.kind || '');
  var payload = plan.payload && typeof plan.payload === 'object' ? plan.payload : {};
  if (kind === 'fast-read') {
    if (typeof readFastPage !== 'function') {
      throw new Error('readFastPage is not loaded in this runtime');
    }
    return readFastPage(figmaApi, page, payload);
  }
  if (kind === 'delta-read') {
    if (typeof readFastDelta !== 'function') {
      throw new Error('readFastDelta is not loaded in this runtime');
    }
    return readFastDelta(figmaApi, page, payload);
  }
  if (kind === 'device-overlay') {
    return dispatchDeviceOverlayPlan(figmaApi, page, payload);
  }
  if (kind === 'selection-inspect') {
    return collectSelectionInspect(figmaApi, page);
  }
  if (kind === 'token-preview') {
    return readVariableModes(figmaApi, page, payload.targetFrameId || payload.nodeId);
  }
  // The batch executor checks plan_id and expires_at itself, so it gets the whole envelope.
  if (kind === 'design-ops') {
    if (typeof runDesignOps !== 'function') {
      throw new Error('runDesignOps is not loaded in this runtime');
    }
    return runDesignOps(figmaApi, page, plan);
  }
  if (kind === 'design-look') {
    if (typeof runDesignLook !== 'function') {
      throw new Error('runDesignLook is not loaded in this runtime');
    }
    return runDesignLook(figmaApi, page, plan);
  }
  throw new Error('Unsupported v2 dynamic plan kind: ' + kind);
}

if (typeof module !== 'undefined' && module.exports) {
  module.exports = {
    SCHEMA_DEVICE_OVERLAY: SCHEMA_DEVICE_OVERLAY,
    PLUGIN_DATA_KEY: PLUGIN_DATA_KEY,
    placeDeviceOverlay: placeDeviceOverlay,
    toggleDeviceOverlay: toggleDeviceOverlay,
    clearDeviceOverlay: clearDeviceOverlay,
    jumpToDiscrepancy: jumpToDiscrepancy,
    collectSelectionInspect: collectSelectionInspect,
    readVariableModes: readVariableModes,
    dispatchDeviceOverlayPlan: dispatchDeviceOverlayPlan,
    dispatchV2DynamicPlan: dispatchV2DynamicPlan
  };
}
