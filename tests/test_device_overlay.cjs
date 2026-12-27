'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const OVERLAY_PATH = path.resolve(__dirname, '..', 'figma-bridge', 'device_overlay.js');
const overlaySource = fs.readFileSync(OVERLAY_PATH, 'utf8');
const overlay = require(OVERLAY_PATH);

function makeFakeFigma() {
  let nextId = 100;
  const registry = new Map();

  function makeNode(type, extra = {}) {
    const id = extra.id || `99:${nextId++}`;
    const pluginData = new Map();
    const children = [];
    const node = {
      id,
      type,
      name: extra.name || type,
      x: extra.x || 0,
      y: extra.y || 0,
      width: extra.width || 100,
      height: extra.height || 40,
      visible: true,
      parent: extra.parent || null,
      children,
      fills: extra.fills || [],
      strokes: [],
      strokeWeight: 0,
      clipsContent: false,
      characters: extra.characters,
      fontSize: extra.fontSize,
      cornerRadius: extra.cornerRadius,
      resolvedVariableModes: extra.resolvedVariableModes || null,
      explicitVariableModes: extra.explicitVariableModes || null,
      resize(w, h) {
        this.width = w;
        this.height = h;
      },
      appendChild(child) {
        child.parent = this;
        this.children.push(child);
      },
      setPluginData(k, v) {
        pluginData.set(k, String(v));
      },
      getPluginData(k) {
        return pluginData.get(k) || '';
      },
      remove() {
        if (this.parent && Array.isArray(this.parent.children)) {
          const idx = this.parent.children.indexOf(this);
          if (idx >= 0) {
            this.parent.children.splice(idx, 1);
          }
        }
        registry.delete(this.id);
      }
    };
    registry.set(id, node);
    return node;
  }

  const page = makeNode('PAGE', { id: '0:1', name: 'Checkout Page' });
  page.selection = [];

  const targetFrame = makeNode('FRAME', {
    id: '10:20',
    name: 'CheckoutScreen',
    x: 40,
    y: 80,
    width: 390,
    height: 844,
    fills: [{ type: 'SOLID', color: { r: 1, g: 1, b: 1 }, opacity: 1 }],
    resolvedVariableModes: { 'Collection:Theme': 'mode:dark' },
    explicitVariableModes: { 'Collection:Theme': 'mode:dark' }
  });
  const ctaButton = makeNode('TEXT', {
    id: '10:21',
    name: 'Primary CTA',
    x: 20,
    y: 700,
    width: 350,
    height: 52,
    characters: '결제하기',
    fontSize: 16,
    fills: [{ type: 'SOLID', color: { r: 1, g: 1, b: 1 }, opacity: 1 }]
  });
  ctaButton.setPluginData('semanticKey', 'cta.pay');
  targetFrame.appendChild(ctaButton);
  page.appendChild(targetFrame);

  const foreignNode = makeNode('FRAME', { id: '55:1', name: 'Other Page Frame' });

  const scrolled = [];
  const viewportState = {
    center: { x: 0, y: 0 },
    bounds: { x: 0, y: 0, width: 1000, height: 800 },
    zoom: 1,
  };
  const figmaApi = {
    viewport: {
      get center() { return viewportState.center; },
      get bounds() { return viewportState.bounds; },
      get zoom() { return viewportState.zoom; },
      scrollAndZoomIntoView(nodes) {
        scrolled.push(...nodes.map((n) => n.id));
        const n = nodes[0];
        if (n) {
          viewportState.center = { x: n.x + n.width / 2, y: n.y + n.height / 2 };
          viewportState.bounds = { x: n.x - 50, y: n.y - 50, width: n.width + 100, height: n.height + 100 };
          viewportState.zoom = 1.5;
        }
      }
    },
    createFrame() {
      return makeNode('FRAME');
    },
    createRectangle() {
      return makeNode('RECTANGLE');
    },
    createEllipse() {
      return makeNode('ELLIPSE');
    },
    createImage(bytes) {
      return { hash: 'img-' + String(bytes.length) };
    },
    async getNodeByIdAsync(id) {
      return registry.get(id) || null;
    }
  };

  return { figmaApi, page, targetFrame, ctaButton, foreignNode, scrolled };
}

async function runTests() {
  // 1. Pure Figma-sandbox VM check (no Node/browser globals).
  const sandboxCtx = vm.createContext({ Math, JSON, Number, String, Boolean, Array, Object, Error, module: { exports: {} } });
  vm.runInContext(overlaySource, sandboxCtx);
  assert.equal(sandboxCtx.module.exports.SCHEMA_DEVICE_OVERLAY, overlay.SCHEMA_DEVICE_OVERLAY);

  const { figmaApi, page, targetFrame, ctaButton, foreignNode, scrolled } = makeFakeFigma();
  const targetSnapshotBefore = JSON.stringify({
    id: targetFrame.id,
    x: targetFrame.x,
    y: targetFrame.y,
    width: targetFrame.width,
    height: targetFrame.height,
    children: targetFrame.children.map((c) => c.id),
    fills: targetFrame.fills
  });

  // 2. Place overlay next to targetFrame without modifying targetFrame.
  const placed1 = await overlay.dispatchDeviceOverlayPlan(figmaApi, page, {
    action: 'place',
    targetFrameId: '10:20',
    label: 'iOS 16 Pro · dark',
    runId: 'ios-16-dark',
    deviceWidth: 390,
    deviceHeight: 844,
    screenshotBytes: new Uint8Array([1, 2, 3, 4]),
    issues: [
      { code: 'color-drift', verdict: 'fix-required', bounds: [20, 700, 370, 752] },
      { code: 'size-drift', verdict: 'platform-variance', bounds: [20, 120, 200, 160] }
    ]
  });
  assert.equal(placed1.action, 'place');
  assert.equal(placed1.pinsPlaced, 2);
  assert.equal(placed1.removedPrior, 0);
  assert.equal(placed1.bounds.x, 40 + 390 + 64);
  assert.equal(placed1.source_frame_immutable, true);
  assert.equal(typeof placed1.targetFrameDigest, 'string');
  assert.ok(placed1.targetFrameDigest.length > 0);
  assert.equal(page.children.length, 2);

  // 3. Re-placing replaces prior overlay idempotently (no clutter).
  const placed2 = await overlay.placeDeviceOverlay(figmaApi, page, {
    targetFrameId: '10:20',
    label: 'iOS 16 Pro · dark v2',
    issues: [{ code: 'approved-item', verdict: 'approved', bounds: [20, 700, 370, 752] }]
  });
  assert.equal(placed2.removedPrior, 1);
  assert.equal(placed2.source_frame_immutable, true);
  assert.equal(placed2.targetFrameDigest, placed1.targetFrameDigest);
  assert.equal(page.children.length, 2);

  // 4. Toggle visibility affects ONLY overlay nodes.
  const toggled = await overlay.dispatchDeviceOverlayPlan(figmaApi, page, {
    action: 'toggle',
    targetFrameId: '10:20',
    visible: false
  });
  assert.equal(toggled.updated, 1);
  assert.equal(toggled.visible, false);
  assert.equal(toggled.source_frame_immutable, true);
  assert.equal(toggled.targetFrameDigest, placed1.targetFrameDigest);
  assert.equal(page.children[1].visible, false);
  assert.equal(targetFrame.visible, true);

  // 5. Clear removes overlay losslessly; targetFrame remains byte-for-byte identical.
  const cleared = await overlay.dispatchDeviceOverlayPlan(figmaApi, page, {
    action: 'clear',
    targetFrameId: '10:20'
  });
  assert.equal(cleared.removed, 1);
  assert.equal(cleared.source_frame_immutable, true);
  assert.equal(cleared.targetFrameDigest, placed1.targetFrameDigest);
  assert.equal(page.children.length, 1);
  assert.equal(
    JSON.stringify({
      id: targetFrame.id,
      x: targetFrame.x,
      y: targetFrame.y,
      width: targetFrame.width,
      height: targetFrame.height,
      children: targetFrame.children.map((c) => c.id),
      fills: targetFrame.fills
    }),
    targetSnapshotBefore
  );

  // 6. Jump to discrepancy verifies active page ownership and scrolls viewport.
  const jumped = await overlay.dispatchDeviceOverlayPlan(figmaApi, page, { action: 'jump', nodeId: ctaButton.id });
  assert.equal(jumped.nodeId, '10:21');
  assert.equal(jumped.selectionChanged, true);
  assert.equal(jumped.viewportChanged, true);
  assert.deepEqual(jumped.before.selectionIds, []);
  assert.deepEqual(jumped.after.selectionIds, ['10:21']);
  assert.equal(jumped.before.viewport.zoom, 1);
  assert.equal(jumped.after.viewport.zoom, 1.5);
  assert.deepEqual(jumped.targetBounds, { x: 20, y: 700, width: 350, height: 52 });
  assert.deepEqual(scrolled, ['10:21']);
  assert.equal(page.selection[0].id, '10:21');

  await assert.rejects(
    () => overlay.jumpToDiscrepancy(figmaApi, page, foreignNode.id),
    /outside active Design page/
  );

  // 7. Selection inspect & variable mode reading.
  const inspected = await overlay.dispatchDeviceOverlayPlan(figmaApi, page, { action: 'selection-inspect' });
  assert.equal(inspected.count, 1);
  assert.equal(inspected.items[0].semanticKey, 'cta.pay');

  const modes = await overlay.dispatchDeviceOverlayPlan(figmaApi, page, {
    action: 'read-modes',
    targetFrameId: '10:20'
  });
  assert.equal(modes.resolvedVariableModes['Collection:Theme'], 'mode:dark');

  // 8. dispatchV2DynamicPlan dispatches overlay, selection-inspect, and token-preview cleanly.
  const v2Sel = await overlay.dispatchV2DynamicPlan(figmaApi, page, { kind: 'selection-inspect', payload: {} });
  assert.equal(v2Sel.action, 'selection-inspect');
  const v2Tok = await overlay.dispatchV2DynamicPlan(figmaApi, page, { kind: 'token-preview', payload: { targetFrameId: '10:20' } });
  assert.equal(v2Tok.action, 'read-modes');
  const v2Ov = await overlay.dispatchV2DynamicPlan(figmaApi, page, {
    kind: 'device-overlay',
    payload: { action: 'toggle', targetFrameId: '10:20', visible: true }
  });
  assert.equal(v2Ov.action, 'toggle');

  // 9. A frame inside a section keeps the overlay next to it on the page.
  targetFrame.absoluteBoundingBox = { x: 5040, y: 3080, width: 390, height: 844 };
  const nested = await overlay.placeDeviceOverlay(figmaApi, page, { targetFrameId: '10:20' });
  assert.deepEqual({ x: nested.bounds.x, y: nested.bounds.y }, { x: 5040 + 390 + 64, y: 3080 });

  // A layer that a person put on the overlay stays on the page when the overlay is replaced or cleared.
  for (const act of [() => overlay.placeDeviceOverlay(figmaApi, page, { targetFrameId: '10:20' }), () => overlay.dispatchV2DynamicPlan(figmaApi, page, { kind: 'device-overlay', payload: { action: 'clear', targetFrameId: '10:20' } })]) {
    const now = await overlay.placeDeviceOverlay(figmaApi, page, { targetFrameId: '10:20', issues: [{ code: 'diff', bounds: [0, 0, 20, 20] }] });
    const container = page.children.find(child => child.id === now.overlayNodeId);
    const note = Object.assign(figmaApi.createRectangle(), { name: 'My note', x: 12, y: 80 });
    container.appendChild(note);
    const count = page.children.length;
    await act();
    assert.ok(!page.children.includes(container));
    assert.deepEqual([note.parent === page, note.x, note.y], [true, container.x + 12, container.y + 80]);
    assert.equal(page.children.length, act.toString().includes('clear') ? count : count + 1, 'only the note moves out');
    note.remove();
  }

  // 10. The color of a layer is its top visible fill, which Figma lists last.
  const solid = (r, more) => ({ type: 'SOLID', color: { r, g: 0, b: 0 }, ...more });
  targetFrame.fills = [solid(0.1), solid(1), solid(0.5, { visible: false })];
  page.selection = [targetFrame];
  assert.deepEqual(overlay.collectSelectionInspect(page).items[0].fillColor, { r: 1, g: 0, b: 0, a: 1 });

  console.log('test_device_overlay: PASS');
}

runTests().catch((err) => {
  console.error(err);
  process.exit(1);
});
