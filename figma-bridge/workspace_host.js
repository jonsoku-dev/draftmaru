/* One local plugin entry. Registered task hosts retain their native scope guards. */
const workspaceKinds = new Set(typeof WORKSPACE_PROFILE_POLICY !== 'undefined'
  ? Object.keys(WORKSPACE_PROFILE_POLICY?.taskOperations || {}) : []);
const workspaceTasks = new Map();
for (const task of FLOW_TASKS) {
  if (!task || typeof task.key !== 'string' || !task.key || workspaceTasks.has(task.key) ||
      !workspaceKinds.has(task.kind) || typeof task.run !== 'function') {
    throw Error('Invalid or duplicate registered Draftmaru task');
  }
  workspaceTasks.set(task.key, task);
}
let workspaceActive = null;
const workspaceHomeSession = Date.now().toString(36) + '-' + Math.random().toString(36).slice(2) + '-' + Math.random().toString(36).slice(2);
const workspaceLocales = new Set(FLOW_LOCALES);
const workspaceOperations = new Set();
const workspaceStatuses = new Set();
const workspaceStorageKey = figma.fileKey ? 'figma-flow-workspace-v1:' + figma.fileKey : null;
const workspaceProfileManager = typeof createWorkspaceProfile === 'function' && typeof WORKSPACE_PROFILE_POLICY !== 'undefined'
  ? createWorkspaceProfile(figma, WORKSPACE_PROFILE_POLICY, typeof WORKSPACE_RUNTIME === 'undefined' ? null : WORKSPACE_RUNTIME)
  : null;
let workspaceState = {locale: null, history: []};
let workspaceProfile = null;
let workspaceRelayStatus = 'offline';
let workspaceRelayLastOkAt = null;
let workspaceRelayError = null;
let workspaceRelayLastResult = null;
let workspaceRelayRequestId = null;
const WORKSPACE_RELAY_LOG_MAX = 24;
const WORKSPACE_RELAY_LOG_PHASES = new Set(['connect', 'start', 'done', 'partial', 'error', 'retry']);
const WORKSPACE_RELAY_LOG_CATEGORIES = new Set(['inspect', 'fast-read', 'edit', 'refactor', 'tokens', 'review', 'import', 'sync', 'overlay', 'navigate', 'profile', 'relay']);
let workspaceRelayLogs = [];
let workspaceRelayLogSeq = 0;
let workspaceRelayStats = {completed: 0, reads: 0, edits: 0, errors: 0};
let workspaceScope = {session: '', fileKey: null, pageId: null};
let workspaceScopePromise = null;
const workspaceActivityContract = globalThis.WORKSPACE_ACTIVITY_CONTRACT;
if (!workspaceActivityContract || !Array.isArray(workspaceActivityContract.countedStatuses) || !workspaceActivityContract.pendingStatus) {
  throw Error('Workspace activity contract is unavailable');
}
for (const status of workspaceActivityContract.countedStatuses) {
  if (status !== workspaceActivityContract.pendingStatus) workspaceStatuses.add(status);
}
for (const operation of workspaceActivityContract.recordedOperations) workspaceOperations.add(operation);
function workspaceScrubSecrets(value) {
  if (value === null || value === undefined) return '';
  let text = String(value)
    .replace(/([a-z][a-z0-9+.-]*:\/\/)[^/\s"'<>]+@/gi, '$1')
    .replace(/(?:\/Users\/[^/\s"'<>]+|\/home\/[^/\s"'<>]+|[A-Za-z]:\\Users\\[^\\/\s"'<>]+)/g, '[home]')
    .replace(/([?&](?:access_token|refresh_token|id_token|sync_token|local_sync_token|chat_token|token|api_key|apikey|key|secret|password|capability|bearer|auth)=)[^&#\s"'<>]*/gi, '$1[redacted]')
    .replace(/Bearer\s+[A-Za-z0-9._~+/=-]{6,}/g, 'Bearer [redacted]');
  if (typeof WORKSPACE_CONTROL_CONFIG !== 'undefined' && WORKSPACE_CONTROL_CONFIG && typeof WORKSPACE_CONTROL_CONFIG.token === 'string' && WORKSPACE_CONTROL_CONFIG.token) {
    text = text.split(WORKSPACE_CONTROL_CONFIG.token).join('[redacted]');
  }
  return text;
}
async function workspaceHandleScopeChange() {
  if (workspaceScope.session !== workspaceHomeSession) return false;
  const inScope = () => (figma.fileKey || null) === workspaceScope.fileKey && (figma.currentPage?.id || null) === workspaceScope.pageId;
  if (inScope()) return false;
  if (workspaceScopePromise) return workspaceScopePromise;
  workspaceScopePromise = (async () => {
    for (let attempt = 0; attempt < 3; attempt++) {
      workspaceScope = {session: workspaceHomeSession, fileKey: figma.fileKey || null, pageId: figma.currentPage?.id || null};
      workspaceProfile = null;
      if (workspaceProfileManager) {
        try {workspaceProfile = await workspaceProfileManager.load(workspaceState.locale);} catch (_) {workspaceProfile = null;}
      }
      if (!inScope()) continue;
      workspaceRelayViewerState(workspaceRelayStatus);
      return true;
    }
    return false;
  })().finally(() => {workspaceScopePromise = null;});
  return workspaceScopePromise;
}
let workspaceWrites = Promise.resolve();
let workspaceStorageError = false;
// The language the panel shows while the user has not picked one.
let workspaceAutomaticLocale = null;
async function workspaceLoadState() {
  if (!workspaceStorageKey || !figma.clientStorage) return;
  try {
    const saved = await figma.clientStorage.getAsync(workspaceStorageKey);
    if (!saved || typeof saved !== 'object') return;
    if (workspaceLocales.has(saved.locale)) workspaceState.locale = saved.locale;
    if (Array.isArray(saved.history)) workspaceState.history = saved.history.filter(event =>
      event && typeof event.taskKey === 'string' && event.taskKey.length <= 200 &&
      typeof event.revision === 'string' && event.revision.length <= 128 &&
      workspaceOperations.has(event.operation) && workspaceStatuses.has(event.status) &&
      typeof event.time === 'string' && event.time.length <= 40 && Number.isFinite(Date.parse(event.time))).slice(-80)
      .map(({taskKey, revision, time, operation, status, executionId, carousel}) => ({taskKey, revision, time, operation, status,
        ...(typeof executionId === 'string' && /^[a-z0-9-]{1,80}$/.test(executionId) ? {executionId} : {}),
        ...(workspaceStoredCarousel(carousel) ? {carousel: workspaceStoredCarousel(carousel)} : {})}));
  } catch (_) {workspaceStorageError = true;}
}
function workspaceStoredCarousel(value) {
  if (!value || value.schema !== 'figma-flow-carousel-summary-v1' || !/^[a-f0-9]{64}$/.test(value.graph_sha256 || '')
      || typeof value.graph_id !== 'string' || value.graph_id.length > 120 || typeof value.page_id !== 'string' || value.page_id.length > 64
      || typeof value.file_key !== 'string' || value.file_key.length > 128 || typeof value.frame_key !== 'string' || value.frame_key.length > 120
      || !Array.isArray(value.states) || value.states.length < 2 || value.states.length > 16
      || !Array.isArray(value.edges) || value.edges.length > 80) return null;
  const states = value.states.filter(state => state && ['current','changed','missing'].includes(state.status)
    && [state.state_id,state.screen_id,state.frame_id].every(item => typeof item === 'string' && item.length <= 128))
    .map(state => ({state_id:state.state_id, screen_id:state.screen_id, frame_id:state.frame_id, status:state.status,
      ...(typeof state.title === 'string' && state.title.trim().length <= 160 ? {title:state.title.trim()} : {})}));
  const edges = value.edges.filter(edge => edge && typeof edge.from === 'string' && typeof edge.to === 'string'
    && (['AFTER_TIMEOUT','ON_DRAG','ON_CLICK'].includes(edge.trigger) && typeof edge.destination_id === 'string'
      || edge.trigger === 'NO_NAVIGATION' && edge.boundary === 'stay' && edge.destination_id === null))
      .slice(0,80).map(edge => ({from:edge.from, to:edge.to, trigger:edge.trigger, destination_id:edge.destination_id,
      ...(Number.isFinite(edge.timeout) && edge.timeout >= 0 && edge.timeout <= 60 ? {timeout:edge.timeout} : {}),
      ...(edge.direction === 'LEFT' || edge.direction === 'RIGHT' ? {direction:edge.direction} : {}),
      ...(edge.boundary === 'stay' ? {boundary:'stay'} : {}),
      ...(edge.input === 'swipe_left' || edge.input === 'swipe_right' ? {input:edge.input} : {}),
      ...(edge.edge_id && typeof edge.edge_id === 'string' && edge.edge_id.length <= 120 ? {edge_id:edge.edge_id} : {})}));
  if (states.length !== value.states.length) return null;
  return {schema:value.schema, graph_sha256:value.graph_sha256, graph_id:value.graph_id, file_key:value.file_key, page_id:value.page_id,
    frame_key:value.frame_key, status:['current','changed','missing'].includes(value.status) ? value.status : 'changed',
    initial_state:typeof value.initial_state === 'string' ? value.initial_state : '',
    flow_start_node_id:typeof value.flow_start_node_id === 'string' ? value.flow_start_node_id : '', states, edges};
}
function workspaceCarouselSummary(data, task, pageId) {
  const receipt = data?.web_design, carousel = receipt?.carousel || receipt?.tabs || receipt?.disclosure;
  const actualScreenRead = data?.schema === 'figma-flow-web-screen-discovery-v1' && data.readback_scope === 'screens'
    && Array.isArray(data.nodes) && data.graph_sha256 === receipt?.graph_sha256;
  if (!actualScreenRead || data.fileKey !== figma.fileKey
      || data.pageId !== pageId || task.fileKey !== data.fileKey || task.pageId && task.pageId !== pageId
      || !receipt || !/^[a-f0-9]{64}$/.test(receipt.graph_sha256 || '') || typeof receipt.graph_id !== 'string'
      || carousel?.frame_key === undefined || !Array.isArray(carousel.states)) return null;
  const stateByFrame = new Map(carousel.states.map(state => [state.frame_id, state.state_id]));
  const edges = [];
  for (const state of carousel.states.slice(0,16)) {
    for (const reaction of state.reactions || []) edges.push({from:state.state_id,
      to:stateByFrame.get(reaction.destination_id) || '', trigger:reaction.trigger, destination_id:reaction.destination_id,
      timeout:reaction.timeout, direction:reaction.transition?.direction, edge_id:reaction.edge_id});
    for (const hotspot of state.hotspots || []) {
      if (hotspot.boundary === true) edges.push({from:state.state_id, to:state.state_id, trigger:'NO_NAVIGATION',
        destination_id:null, boundary:'stay', input:hotspot.input, edge_id:hotspot.edge_id});
      else if (hotspot.trigger) edges.push({from:state.state_id,
        to:stateByFrame.get(hotspot.destination_id) || '', trigger:hotspot.trigger, destination_id:hotspot.destination_id,
        timeout:hotspot.timeout, direction:hotspot.transition?.direction, input:hotspot.input, edge_id:hotspot.edge_id});
    }
    for (const control of state.controls || []) if (control.trigger) edges.push({from:state.state_id,
      to:stateByFrame.get(control.destination_id) || '', trigger:control.trigger, destination_id:control.destination_id,
      input:control.input, edge_id:control.edge_id});
  }
  return workspaceStoredCarousel({schema:'figma-flow-carousel-summary-v1', graph_sha256:receipt.graph_sha256,
    graph_id:receipt.graph_id, file_key:data.fileKey, page_id:data.pageId, frame_key:carousel.frame_key,
    status:carousel.status, initial_state:carousel.initial_state, flow_start_node_id:carousel.flow_start_node_id,
    states:carousel.states.slice(0,16), edges:edges.slice(0,80)});
}
function workspaceAttachCarousel(current, data, pageId, operation = 'apply') {
  const summary = workspaceCarouselSummary(data, current.task, pageId);
  if (!summary) return;
  let event = [...workspaceState.history].reverse().find(row => row.taskKey === current.task.key && row.revision === current.task.revision
    && row.executionId === current.executionId);
  if (!event) {
    event = {taskKey:current.task.key, revision:current.task.revision || '', time:new Date().toISOString(), operation, status:'readback', executionId:current.executionId};
    workspaceState.history.push(event);
  }
  event.carousel = summary;
  workspaceState.history = workspaceState.history.slice(-80);
  workspacePersist();
}
async function workspaceSelectCarousel(request) {
  const deadline = request.deadline * 1000;
  const task = workspaceTasks.get(request.taskKey);
  const event = [...workspaceState.history].reverse().find(row => row.taskKey === task?.key && row.revision === task?.revision
    && row.executionId === request.executionId);
  const summary = workspaceStoredCarousel(event?.carousel), state = summary?.states.find(item => item.state_id === summary.initial_state);
  if (!summary || summary.status !== 'current' || !state || state.status !== 'current'
      || !task || task.kind !== 'native-edit' || task.revision !== request.revision
      || summary.file_key !== figma.fileKey || task.fileKey !== summary.file_key || summary.page_id !== task.pageId
      || request.nodeId !== summary.flow_start_node_id || request.stateId !== summary.initial_state)
    throw Error('Carousel readback is stale or outside this prepared task. Run native read again.');
  if (workspaceActive) throw Error('The prepared task session changed. Return to the current file task list.');
  if (figma.currentPage.id !== summary.page_id)
    throw Error('The active Figma page changed before carousel navigation.');
  const page = await figma.getNodeByIdAsync(summary.page_id);
  if (page?.type !== 'PAGE') throw Error('The carousel page is no longer available.');
  await page.loadAsync();
  if (workspaceActive || figma.fileKey !== summary.file_key || figma.currentPage.id !== page.id || Date.now() >= deadline)
    throw Error('The prepared task, deadline or active Figma file/page changed.');
  const frame = await figma.getNodeByIdAsync(summary.flow_start_node_id);
  let owner = frame;
  while (owner && owner.type !== 'PAGE') owner = owner.parent;
  const sourceState = summary.states.find(item => item.state_id === summary.initial_state);
  if (!frame || frame.type !== 'FRAME' || owner?.id !== page.id
      || frame.getPluginData('figma-flow-web-design-id') !== `${summary.graph_id}/${sourceState.screen_id}`
      || frame.getPluginData('figma-flow-web-design-sha256') !== summary.graph_sha256)
    throw Error('The recorded initial frame changed or is unavailable. Run native read again.');
  if (!(page.flowStartingPoints || []).some(start => start.nodeId === frame.id))
    throw Error('The recorded frame is no longer a Figma flow start. Run native read again.');
  figma.currentPage.selection = [frame];
  figma.viewport.scrollAndZoomIntoView([frame]);
  const url = request.action === 'present' ? workspaceCarouselPresentationUrl(summary) : null;
  if (request.action === 'present') {
    if (!url || typeof figma.openExternal !== 'function') throw Error('A verified Figma presentation link is unavailable.');
    figma.openExternal(url);
  }
  // openExternal gives no delivery signal, so the reply carries the same verified URL for Codex.
  return {schema:'figma-flow-carousel-action-v1', operation:request.action === 'present' ? 'carousel-present' : 'carousel-select',
    taskKey:task.key, revision:task.revision, fileKey:summary.file_key, pageId:summary.page_id,
    nodeId:frame.id, executionId:request.executionId, stateId:summary.initial_state,
    ...(url ? {url, presentation:'openExternal-requested'} : {})};
}
function workspaceCarouselPresentationUrl(summary) {
  const safeFile = /^[A-Za-z0-9_-]{1,128}$/.test(summary?.file_key || '');
  const safeId = value => typeof value === 'string' && /^\d+(?:[:-]\d+)$/.test(value);
  if (!safeFile || !safeId(summary.page_id) || !safeId(summary.flow_start_node_id)) return null;
  const page = summary.page_id.replaceAll(':', '-'), node = summary.flow_start_node_id.replaceAll(':', '-');
  return `https://www.figma.com/proto/${summary.file_key}/SaaS?node-id=${node}&starting-point-node-id=${node}&page-id=${page}&scaling=scale-down`;
}
function workspacePersist() {
  if (!workspaceStorageKey || !figma.clientStorage) return Promise.resolve(false);
  const snapshot = JSON.parse(JSON.stringify(workspaceState));
  workspaceWrites = workspaceWrites.catch(() => {}).then(() => figma.clientStorage.setAsync(workspaceStorageKey, snapshot))
    .then(() => true, () => {workspaceStorageError = true; return false;});
  return workspaceWrites;
}
function workspaceRecord(current, operation, status) {
  if (!workspaceCurrent(current) || !workspaceOperations.has(operation) || !workspaceStatuses.has(status)) return;
  workspaceState.history.push({taskKey: current.task.key, revision: current.task.revision || '',
    time: new Date().toISOString(), operation, status, ...(current.executionId ? {executionId: current.executionId} : {})});
  workspaceState.history = workspaceState.history.slice(-80);
  workspacePersist();
}
function workspaceObserve(current, message) {
  if (!message || !current.operation) return;
  if (message.readback?.web_design?.carousel || message.readback?.web_design?.tabs || message.readback?.web_design?.disclosure) workspaceAttachCarousel(current, message.readback, figma.currentPage.id);
  if (message.busy === true || message.state === 'busy' || (message.type === 'busy' && message.value === true)) {
    if (!current.started) workspaceRecord(current, current.operation, 'running');
    current.started = true;
  }
  if (message.type === 'geometry-failure' || message.error || message.readback?.status === 'error' ||
      message.rollback_conflicts?.length || message.readback?.rollback_conflicts?.length ||
      (message.type === 'sync-result' && (message.result?.preview_error || !['baseline','applied','unchanged'].includes(message.result?.status))) ||
      (message.type === 'status' && (message.state === 'error' || /^Error:/.test(message.message || '')))) {
    if (current.outcome !== 'failed') workspaceRecord(current, current.operation, 'failed');
    current.outcome = 'failed';
  } else if (message.type === 'readback' || message.readback) {
    if (!current.outcome) workspaceRecord(current, current.operation, 'readback');
    current.outcome = 'readback';
  } else if (message.type === 'sync-result') {
    const outcome = message.result.status === 'baseline' ? 'baseline' : 'finished';
    if (!current.outcome) workspaceRecord(current, current.operation, outcome);
    current.outcome = outcome;
  }
}
const workspaceCurrent = current => workspaceActive === current;
function workspaceReadPageSelection(page) {
  try {
    const sel = (page || figma.currentPage)?.selection;
    return Array.isArray(sel) ? sel : [];
  } catch (_) {
    return [];
  }
}
function workspaceRelaySelection(rawSelection) {
  const selected = Array.isArray(rawSelection) ? rawSelection : workspaceReadPageSelection();
  const result = [];
  const limit = Math.min(selected.length, WORKSPACE_READ_LIMITS.maxNodes);
  for (let i = 0; i < limit; i++) {
    const node = selected[i];
    try {
      const rawId = node?.id;
      const rawName = node?.name;
      const rawType = node?.type;
      const item = {
        id: typeof rawId === 'string' ? rawId.slice(0, 200) : '',
        name: typeof rawName === 'string' ? rawName.slice(0, 200) : '',
        type: typeof rawType === 'string' ? rawType.slice(0, 80) : '',
      };
      if (item.id && item.type) result.push(item);
    } catch (_) {}
  }
  return result;
}
function workspaceRelaySelectionTotal(rawSelection) {
  return (Array.isArray(rawSelection) ? rawSelection : workspaceReadPageSelection()).length;
}
function workspaceRelayIdentity() {
  try {
    const id = typeof figma.currentUser?.id === 'string' ? figma.currentUser.id : '';
    return id ? id.slice(0, 200) : null;
  } catch (_) {return null;}
}
function workspaceRelayProfile() {
  const profile = workspaceProfile;
  if (!profile) return null;
  const capabilities = {};
  const keys = typeof WORKSPACE_PROFILE_POLICY !== 'undefined' && WORKSPACE_PROFILE_POLICY?.capabilities
    ? Object.keys(WORKSPACE_PROFILE_POLICY.capabilities) : [];
  for (const key of keys) if (typeof profile.capabilities?.[key] === 'boolean') capabilities[key] = profile.capabilities[key];
  return {declared:{plan:profile.declared?.plan || 'unknown',seat:profile.declared?.seat || 'unknown'},
    needsSetup:profile.needsSetup === true, storage:['local','session'].includes(profile.storage)?profile.storage:'session', capabilities};
}
function workspaceRelayDiagnostics() {
  let port = null;
  try {
    const url = typeof WORKSPACE_CONTROL_CONFIG !== 'undefined' ? WORKSPACE_CONTROL_CONFIG?.url : null;
    const match = typeof url === 'string' ? url.match(/:(\d{1,5})(?:\/|$)/) : null;
    if (match) port = match[1];
  } catch (_) {}
  const pluginId = typeof figma !== 'undefined' && typeof figma?.pluginId === 'string' && figma.pluginId ? figma.pluginId.slice(0, 64) : null;
  const generation = typeof WORKSPACE_RUNTIME !== 'undefined' && typeof WORKSPACE_RUNTIME?.generation === 'string' && WORKSPACE_RUNTIME.generation
    ? WORKSPACE_RUNTIME.generation.slice(0, 8) : null;
  const alias = typeof WORKSPACE_ALIAS === 'string' && WORKSPACE_ALIAS ? WORKSPACE_ALIAS.slice(0, 32) : null;
  const reason = typeof workspaceRelayDiagReason === 'string' && workspaceRelayDiagReason ? workspaceRelayDiagReason : null;
  const runtimeStatus = typeof workspaceRelayRuntimeStatus === 'string' && workspaceRelayRuntimeStatus ? workspaceRelayRuntimeStatus : null;
  const code = typeof workspaceRelayDiagnosticCode === 'string' ? workspaceRelayDiagnosticCode : null;
  return {reason, port, pluginId, generation, ...(alias ? {alias} : {}), runtimeStatus, ...(code ? {code} : {})};
}
function workspaceRelaySolidHex(paints) {
  try {
    if (!Array.isArray(paints)) return null;
    for (const paint of paints) {
      if (!paint || paint.type !== 'SOLID' || paint.visible === false || !paint.color) continue;
      const hex = value => Math.max(0, Math.min(255, Math.round(Number(value) * 255))).toString(16).padStart(2, '0').toUpperCase();
      if (['r', 'g', 'b'].every(channel => Number.isFinite(paint.color[channel]))) {
        return '#' + hex(paint.color.r) + hex(paint.color.g) + hex(paint.color.b);
      }
    }
  } catch (_) {}
  return null;
}
function workspaceRelayCanvas(page, rawSelection) {
  let pageCount = null, layerCount = null, zoom = null, focus = null;
  try {
    const rootChildren = figma.root?.children;
    if (Array.isArray(rootChildren)) pageCount = rootChildren.length;
  } catch (_) {}
  const currentPage = page || figma.currentPage;
  try {
    const pageChildren = currentPage?.children;
    if (Array.isArray(pageChildren)) layerCount = pageChildren.length;
  } catch (_) {}
  try {
    const rawZoom = figma.viewport?.zoom;
    if (Number.isFinite(rawZoom) && rawZoom > 0) zoom = Math.max(1, Math.round(rawZoom * 100));
  } catch (_) {}
  const selected = Array.isArray(rawSelection) ? rawSelection : workspaceReadPageSelection(currentPage);
  const limit = Math.min(selected.length, WORKSPACE_READ_LIMITS.maxNodes);
  for (let i = 0; i < limit; i++) {
    const node = selected[i];
    try {
      const rawId = node?.id;
      const rawType = node?.type;
      const rawName = node?.name;
      const id = typeof rawId === 'string' ? rawId.slice(0, 200) : '';
      const type = typeof rawType === 'string' ? rawType.slice(0, 80) : '';
      const name = typeof rawName === 'string' ? rawName.slice(0, 200) : '';
      if (!id || !type) continue;
      let width = null, height = null, x = null, y = null;
      try {
        let rawW = node.width, rawH = node.height, rawX = node.x, rawY = node.y;
        if (!Number.isFinite(rawW) || !Number.isFinite(rawH) || !Number.isFinite(rawX) || !Number.isFinite(rawY)) {
          const box = node.absoluteBoundingBox;
          if (!Number.isFinite(rawW)) rawW = box?.width;
          if (!Number.isFinite(rawH)) rawH = box?.height;
          if (!Number.isFinite(rawX)) rawX = box?.x;
          if (!Number.isFinite(rawY)) rawY = box?.y;
        }
        if (Number.isFinite(rawW) && rawW >= 0) width = Math.round(rawW);
        if (Number.isFinite(rawH) && rawH >= 0) height = Math.round(rawH);
        if (Number.isFinite(rawX)) x = Math.round(rawX);
        if (Number.isFinite(rawY)) y = Math.round(rawY);
      } catch (_) {}
      let fill = null, stroke = null, opacity = null, layoutMode = null, childCount = null;
      let fontFamily = null, fontStyle = null, fontSize = null, cornerRadius = null;
      let layoutWrap = null, itemSpacing = null, counterAxisSpacing = null;
      let gridColumnCount = null, gridRowCount = null, gridColumnGap = null, gridRowGap = null, strokeWeight = null;
      let layoutSizingHorizontal = null, layoutSizingVertical = null;
      let layoutGridCount = 0, hasGridStyle = false;
      let effectCount = 0, hasEffectStyle = false, hasTextStyle = false, hasFillStyle = false, hasStrokeStyle = false;
      let boundVariableCount = 0, explicitModeCount = 0, componentPropertyCount = 0, variantProperties = null;
      try {fill = workspaceRelaySolidHex(node.fills);} catch (_) {}
      try {stroke = workspaceRelaySolidHex(node.strokes);} catch (_) {}
      try {
        const rawOpacity = node.opacity;
        if (Number.isFinite(rawOpacity)) opacity = Math.round(Math.min(1, Math.max(0, rawOpacity)) * 100);
      } catch (_) {}
      try {
        const rawLayout = node.layoutMode;
        if (rawLayout === 'HORIZONTAL' || rawLayout === 'VERTICAL' || rawLayout === 'GRID') layoutMode = rawLayout;
      } catch (_) {}
      try {
        const nodeChildren = node.children;
        if (Array.isArray(nodeChildren)) childCount = nodeChildren.length;
      } catch (_) {}
      try {
        const fontName = node.fontName;
        if (fontName && typeof fontName === 'object') {
          if (typeof fontName.family === 'string') fontFamily = fontName.family.slice(0, 80);
          if (typeof fontName.style === 'string') fontStyle = fontName.style.slice(0, 80);
        }
      } catch (_) {}
      try {
        const rawFontSize = node.fontSize;
        if (Number.isFinite(rawFontSize) && rawFontSize > 0) fontSize = Math.round(rawFontSize * 10) / 10;
      } catch (_) {}
      try {
        const rawCornerRadius = node.cornerRadius;
        if (Number.isFinite(rawCornerRadius) && rawCornerRadius >= 0) cornerRadius = Math.round(rawCornerRadius * 10) / 10;
      } catch (_) {}
      try {
        if (node.layoutWrap === 'WRAP' || node.layoutWrap === 'NO_WRAP') layoutWrap = node.layoutWrap;
        if (Number.isFinite(node.itemSpacing) && node.itemSpacing >= 0) itemSpacing = Math.round(node.itemSpacing * 10) / 10;
        if (Number.isFinite(node.counterAxisSpacing) && node.counterAxisSpacing >= 0) counterAxisSpacing = Math.round(node.counterAxisSpacing * 10) / 10;
        if (layoutMode === 'GRID') {
          if (Number.isInteger(node.gridColumnCount) && node.gridColumnCount >= 0) gridColumnCount = node.gridColumnCount;
          if (Number.isInteger(node.gridRowCount) && node.gridRowCount >= 0) gridRowCount = node.gridRowCount;
          if (Number.isFinite(node.gridColumnGap) && node.gridColumnGap >= 0) gridColumnGap = Math.round(node.gridColumnGap * 10) / 10;
          if (Number.isFinite(node.gridRowGap) && node.gridRowGap >= 0) gridRowGap = Math.round(node.gridRowGap * 10) / 10;
        }
        if (Number.isFinite(node.strokeWeight) && node.strokeWeight >= 0) strokeWeight = Math.round(node.strokeWeight * 10) / 10;
        if (node.layoutSizingHorizontal === 'FIXED' || node.layoutSizingHorizontal === 'HUG' || node.layoutSizingHorizontal === 'FILL') layoutSizingHorizontal = node.layoutSizingHorizontal;
        if (node.layoutSizingVertical === 'FIXED' || node.layoutSizingVertical === 'HUG' || node.layoutSizingVertical === 'FILL') layoutSizingVertical = node.layoutSizingVertical;
      } catch (_) {}
      try {
        if (Array.isArray(node.layoutGrids)) layoutGridCount = node.layoutGrids.length;
        hasGridStyle = Boolean(typeof node.gridStyleId === 'string' && node.gridStyleId);
      } catch (_) {}
      try {
        if (Array.isArray(node.effects)) effectCount = node.effects.length;
        hasEffectStyle = Boolean(typeof node.effectStyleId === 'string' && node.effectStyleId);
        hasTextStyle = Boolean(typeof node.textStyleId === 'string' && node.textStyleId);
        hasFillStyle = Boolean(typeof node.fillStyleId === 'string' && node.fillStyleId);
        hasStrokeStyle = Boolean(typeof node.strokeStyleId === 'string' && node.strokeStyleId);
      } catch (_) {}
      try {
        const bv = node.boundVariables && typeof node.boundVariables === 'object' ? node.boundVariables : null;
        let nodeVars = 0;
        if (bv) {
          for (const bk of Object.keys(bv)) {
            if (bk !== 'fills' && bk !== 'strokes' && bv[bk]) nodeVars += 1;
          }
        }
        let nestedVars = 0;
        for (const paints of [node.fills, node.strokes]) {
          if (!Array.isArray(paints)) continue;
          for (const paint of paints) {
            if (paint && paint.boundVariables && paint.boundVariables.color) nestedVars += 1;
          }
        }
        for (const arrField of [node.effects, node.layoutGrids]) {
          if (!Array.isArray(arrField)) continue;
          for (const item of arrField) {
            if (item && item.boundVariables && typeof item.boundVariables === 'object') {
              nestedVars += Object.keys(item.boundVariables).length;
            }
          }
        }
        if (bv && nestedVars === 0 && ((Array.isArray(bv.fills) && bv.fills.length) || (Array.isArray(bv.strokes) && bv.strokes.length))) {
          nestedVars += (Array.isArray(bv.fills) ? bv.fills.length : 0) + (Array.isArray(bv.strokes) ? bv.strokes.length : 0);
        }
        boundVariableCount = nodeVars + nestedVars;
      } catch (_) {}
      try {
        if (node.explicitVariableModes && typeof node.explicitVariableModes === 'object') {
          explicitModeCount = Object.keys(node.explicitVariableModes).length;
        }
      } catch (_) {}
      try {
        const props = (type === 'COMPONENT' || type === 'COMPONENT_SET' || type === 'INSTANCE') ? (node.componentProperties || node.componentPropertyDefinitions) : null;
        if (props && typeof props === 'object') {
          const keys = Object.keys(props);
          componentPropertyCount = keys.length;
          if (componentPropertyCount > 0) {
            const vp = {};
            let vCount = 0;
            for (const pk of keys) {
              if (vCount >= 6) break;
              const entry = props[pk];
              if (!entry || typeof entry !== 'object' || entry.type !== 'VARIANT') continue;
              const cleanKey = workspaceScrubSecrets(String(pk).split('#')[0]).trim().slice(0, 40);
              const rawVal = typeof entry.value === 'string' ? entry.value : (typeof entry.defaultValue === 'string' ? entry.defaultValue : '');
              const cleanVal = workspaceScrubSecrets(rawVal).trim().slice(0, 40);
              if (cleanKey && cleanVal) {
                vp[cleanKey] = cleanVal;
                vCount++;
              }
            }
            if (vCount > 0) variantProperties = vp;
          }
        }
      } catch (_) {}
      focus = {
        id, name, type, width, height, x, y, fill, stroke,
        ...(strokeWeight !== null ? { strokeWeight } : {}),
        opacity, layoutMode, childCount,
        fontFamily, fontStyle, fontSize, cornerRadius,
        layoutWrap, itemSpacing, counterAxisSpacing,
        ...(gridColumnCount !== null ? { gridColumnCount } : {}),
        ...(gridRowCount !== null ? { gridRowCount } : {}),
        ...(gridColumnGap !== null ? { gridColumnGap } : {}),
        ...(gridRowGap !== null ? { gridRowGap } : {}),
        layoutSizingHorizontal, layoutSizingVertical,
        layoutGridCount, hasGridStyle, effectCount, hasEffectStyle, hasTextStyle, hasFillStyle, hasStrokeStyle,
        boundVariableCount, explicitModeCount, componentPropertyCount, variantProperties,
      };
      break;
    } catch (_) {}
  }
  return {pageCount, layerCount, zoom, focus};
}
function workspaceRelayPushLog(raw) {
  if (!raw || typeof raw !== 'object') return;
  const phase = typeof raw.phase === 'string' && WORKSPACE_RELAY_LOG_PHASES.has(raw.phase) ? raw.phase : '';
  const category = typeof raw.category === 'string' && WORKSPACE_RELAY_LOG_CATEGORIES.has(raw.category) ? raw.category : '';
  if (!phase || !category) return;
  const operation = typeof raw.operation === 'string' ? raw.operation.replace(/[^A-Za-z0-9_-]/g, '').slice(0, 48) : '';
  const target = typeof raw.target === 'string' ? workspaceScrubSecrets(raw.target).trim().slice(0, 80) : '';
  const code = typeof raw.code === 'string' ? raw.code.replace(/[^A-Za-z0-9_-]/g, '').slice(0, 64) : '';
  const count = Number.isInteger(raw.count) && raw.count >= 0 ? raw.count : 0;
  const total = Number.isInteger(raw.total) && raw.total >= 0 ? raw.total : 0;
  const failed = Number.isInteger(raw.failed) && raw.failed >= 0 ? raw.failed : 0;
  const previous = workspaceRelayLogs[workspaceRelayLogs.length - 1];
  if (phase === 'retry' && previous?.phase === 'retry' && previous.code === code) return;
  if (phase === 'done' && category !== 'relay') {
    workspaceRelayStats.completed += 1;
    if (['inspect', 'fast-read', 'navigate', 'review'].includes(category) || (category === 'overlay' && raw.readOnly === true)) workspaceRelayStats.reads += 1;
    else if (['edit', 'refactor', 'tokens', 'import', 'sync', 'overlay'].includes(category)) workspaceRelayStats.edits += 1;
  } else if (phase === 'partial') {
    workspaceRelayStats.completed += 1;
    workspaceRelayStats.edits += 1;
    workspaceRelayStats.errors += 1;
  } else if (phase === 'error') {
    workspaceRelayStats.errors += 1;
  }
  workspaceRelayLogs.push({
    seq: ++workspaceRelayLogSeq,
    at: new Date().toISOString(),
    phase,
    category,
    operation,
    target,
    count,
    total,
    failed,
    code,
  });
  if (workspaceRelayLogs.length > WORKSPACE_RELAY_LOG_MAX) {
    workspaceRelayLogs = workspaceRelayLogs.slice(-WORKSPACE_RELAY_LOG_MAX);
  }
}
function workspaceRelayViewerState(status = workspaceRelayStatus, error = workspaceRelayError) {
  const page = figma.currentPage || null;
  let rawSelection = [];
  if (typeof workspaceReadPageSelection === 'function') {
    rawSelection = workspaceReadPageSelection(page);
  } else {
    try { if (Array.isArray(page?.selection)) rawSelection = page.selection; } catch (_) {}
  }
  const selection = workspaceRelaySelection(rawSelection);
  const selectionTotal = workspaceRelaySelectionTotal(rawSelection);
  figma.ui.postMessage({type:'workspace-relay-viewer-state', workspaceSession:workspaceHomeSession, locale:workspaceState.locale,
    ...(workspaceRelayRequestId ? {requestId:workspaceRelayRequestId} : {}), status,
    file:{key:figma.fileKey || null, name:typeof figma.root?.name === 'string' ? figma.root.name.slice(0, 200) : ''},
    page:{id:page?.id || null, name:typeof page?.name === 'string' ? page.name.slice(0, 200) : ''},
    selection, selectionTotal, selectionTruncated:selectionTotal > selection.length,
    canvas:typeof workspaceRelayCanvas === 'function' ? workspaceRelayCanvas(page, rawSelection) : null,
    relayLog:typeof workspaceRelayLogs !== 'undefined' && Array.isArray(workspaceRelayLogs) ? workspaceRelayLogs.slice() : [],
    relayStats:typeof workspaceRelayStats === 'object' && workspaceRelayStats ? {...workspaceRelayStats} : {completed:0, reads:0, edits:0, errors:0},
    profile:workspaceRelayProfile(), lastOkAt:workspaceRelayLastOkAt,
    lastResult:workspaceRelayLastResult, resultDetail:typeof workspaceRelayResultDetail === 'object' ? workspaceRelayResultDetail : null,
    diagnostics:workspaceRelayDiagnostics(),
    error:typeof error === 'string' ? error.slice(0, 240) : null});
}
function workspaceRelayContext() {
  const page = figma.currentPage || null;
  const rawSelection = workspaceReadPageSelection(page);
  const selection = workspaceRelaySelection(rawSelection);
  const selectionTotal = workspaceRelaySelectionTotal(rawSelection);
  return {session_id:controlRunSession, file_key:figma.fileKey || null, file_name:String(figma.root?.name || '').slice(0, 200),
    page_id:figma.currentPage?.id || null, page_name:String(page?.name || '').slice(0, 200), user_id:workspaceRelayIdentity(), selection,
    selection_total:selectionTotal, selection_truncated:selectionTotal > selection.length,
    profile:workspaceRelayProfile(), locale:workspaceState.locale || workspaceAutomaticLocale};
}
function workspaceTaskFigma() {
  const current = workspaceActive;
  if (!current) throw Error('No registered workspace task is open');
  const assertCurrent = () => {
    if (!workspaceCurrent(current)) throw Error('Workspace task session expired');
    if (current.task.fileKey && current.task.fileKey !== figma.fileKey) throw Error('Workspace task file scope changed');
  };
  const ui = new Proxy({}, {
    get(_target, key) {
      const target = figma.ui;
      if (key === 'onmessage') return current.handler;
      if (key === 'postMessage') return message => {
        if (!workspaceCurrent(current)) return;
        if (typeof message?.busy === 'boolean') current.busy = message.busy;
        else if (message?.type === 'busy' && typeof message.value === 'boolean') current.busy = message.value;
        else if (message?.state === 'busy') current.busy = true;
        else if (message && ('readback' in message || 'error' in message)) current.busy = false;
        workspaceObserve(current, message);
        current.onOutput?.(message);
      };
      const value = Reflect.get(target, key);
      return typeof value === 'function' ? (...args) => {assertCurrent(); return value.apply(target, args);} : value;
    },
    set(target, key, value) {
      assertCurrent();
      if (key !== 'onmessage' || typeof value !== 'function') throw Error('Unsupported task UI assignment');
      current.handler = value;
      return true;
    }
  });
  return new Proxy({}, {
    get(_target, key) {
      const target = figma;
      if (key === 'ui') return ui;
      if (key === 'currentUser') return null;
      const value = Reflect.get(target, key);
      return typeof value === 'function' ? (...args) => {
        assertCurrent();
        // The viewer keeps the window while a prepared task runs.
        if (key === 'showUI') return;
        return value.apply(target, args);
      } : value;
    },
    set() {throw Error('Task cannot replace workspace host state');}
  });
}
function workspaceProfileAllows(operation) {
  if (!workspaceProfileManager) return true;
  if (typeof operation !== 'string' || !operation) return false;
  try { return workspaceProfileManager.allowsOperation(operation) === true; }
  catch (_) { return false; }
}
function workspaceNeedsProfileAdmission(operation) {
  if (!workspaceProfileManager || typeof profileOperationNeedsAdmission !== 'function') return false;
  try { return profileOperationNeedsAdmission(WORKSPACE_PROFILE_POLICY, operation) === true; }
  catch (_) { return false; }
}
async function workspaceProfileAdmit(operation) {
  if (!workspaceProfileManager) return true;
  try {
    if (workspaceNeedsProfileAdmission(operation) && typeof workspaceProfileManager.admitOperation === 'function')
      return await workspaceProfileManager.admitOperation(operation) === true;
    return workspaceProfileAllows(operation);
  } catch (_) { return false; }
}
async function workspaceOpen(task) {
  if (workspaceActive || (task.fileKey && task.fileKey !== figma.fileKey)) return null;
  const current = {task, handler: null, busy: false};
  workspaceActive = current;
  try {
    await task.run();
  } catch (error) {
    workspaceActive = null;
    throw error;
  }
  return workspaceCurrent(current) ? current : null;
}
// Personal artwork never enters the shared file, the relay snapshots or the task journal.
let workspacePetQueue = Promise.resolve();
function workspacePetRequest(message) {
  const {workspaceSession, requestId, operation, fileKey, value} = message;
  const matches = () => workspaceSession === workspaceHomeSession &&
    requestId && requestId === workspaceRelayRequestId && workspaceScope.session === workspaceSession &&
    fileKey === workspaceScope.fileKey && fileKey === (figma.fileKey || null);
  if (!matches() || !['read','preferences','import','remove','background','skin','clear-skin','clear-background'].includes(operation)) return;
  // Saved by 2.x under the earlier product name.
  const key = 'figma-flow.pet.1';
  const validId = id => typeof id === 'string' && /^[a-z0-9-]{1,48}$/.test(id);
  const reply = data => {
    if (matches()) figma.ui.postMessage({type:'workspace-pet-response', workspaceSession, requestId, operation, ...data});
  };
  workspacePetQueue = workspacePetQueue.then(async () => {
    if (!matches()) return;
    const storage = figma.clientStorage;
    if (operation === 'read') {
      const prefs = await storage.getAsync(key);
      const extra = await storage.getAsync(key+'.extra');
      const background = await storage.getAsync(key+'.background');
      const skin = await storage.getAsync(key+'.skin');
      return reply({ok:true, prefs:prefs || null, extra:extra || null, background:background || null, skin:skin || null});
    }
    if (operation === 'preferences') {
      if (!validId(value?.active) || !value.names || typeof value.names !== 'object' ||
          Array.isArray(value.names) || Object.keys(value.names).length > 6 ||
          typeof value.speech !== 'boolean' || typeof value.motion !== 'boolean' ||
          (value.hud !== undefined && typeof value.hud !== 'boolean')) return reply({ok:false});
      const names = {};
      for (const name of Object.keys(value.names)) {
        const label = value.names[name];
        if (!validId(name) || typeof label !== 'string' || !label.trim() || label.length > 48) return reply({ok:false});
        names[name] = label;
      }
      if (!validId(value.scene)) return reply({ok:false});
      await storage.setAsync(key,{names,active:value.active,motion:value.motion,speech:value.speech,scene:value.scene,
        ...(typeof value.hud === 'boolean' ? {hud:value.hud} : {})});
    } else if (operation === 'remove') {
      await storage.deleteAsync(key+'.extra');
    } else if (operation === 'clear-skin' || operation === 'clear-background') {
      await storage.deleteAsync(key+(operation === 'clear-skin'?'.skin':'.background'));
    } else {
      const png = text => typeof text === 'string' && text.length < WORKSPACE_PET_LIMITS.pet &&
        /^data:image\/png;base64,iVBORw0KGgo[A-Za-z0-9+/=]+$/.test(text);
      if (operation === 'import') {
        if (value?.format !== 'figma-flow-pet/1' || !png(value.atlas) || !png(value.extra) ||
            value.atlas.length+value.extra.length > WORKSPACE_PET_LIMITS.pet) return reply({ok:false});
        await storage.setAsync(key+'.extra',{format:value.format,atlas:value.atlas,extra:value.extra});
      } else {
        const skin = operation === 'skin';
        if (!png(value?.background) || value.background.length > WORKSPACE_PET_LIMITS.background ||
            value.format !== (skin?'figma-flow-skin/1':'figma-flow-room/1') ||
            (skin && (!png(value.accessory) || value.accessory.length > WORKSPACE_PET_LIMITS.accessory))) return reply({ok:false});
        const asset = {format:value.format,background:value.background};
        if (skin) asset.accessory = value.accessory;
        await storage.setAsync(key+'.'+operation,asset);
      }
    }
    reply({ok:true});
  }).catch(() => reply({ok:false}));
  return workspacePetQueue;
}
async function workspaceOnMessage(message) {
  if (!message || typeof message !== 'object') return;
  if (message.type === 'workspace-control-response') return controlPanelReply(message);
  await workspaceLoaded;
  if (message.type === 'workspace-pet') return workspacePetRequest(message);
  if (message.type === 'workspace-locale') {
    const automatic = message.locale === 'auto';
    if (message.workspaceSession !== workspaceHomeSession || (!automatic && !workspaceLocales.has(message.locale)) ||
        !workspaceRelayRequestId || message.requestId !== workspaceRelayRequestId || workspaceScope.session !== workspaceHomeSession ||
        message.fileKey !== workspaceScope.fileKey || message.fileKey !== (figma.fileKey || null)) return;
    workspaceState.locale = automatic ? null : message.locale;
    const saved = workspacePersist();
    workspaceRelayViewerState();
    return saved;
  }
  if (message.type === 'workspace-control-tick') {
    if (message.workspaceSession !== workspaceHomeSession) return;
    await workspaceHandleScopeChange();
    if (message.fileKey === figma.fileKey && typeof workspaceControlTick === 'function') await workspaceControlTick();
    return;
  }
  if (message.type !== 'workspace-home-ready' || workspaceActive) return;
  const fileKey = figma.fileKey || null, pageId = figma.currentPage?.id || null;
  workspaceScope = {session: workspaceHomeSession, fileKey, pageId};
  workspaceAutomaticLocale = workspaceLocales.has(message.locale) ? message.locale : null;
  let profile = null;
  if (workspaceProfileManager) {
    try {profile = await workspaceProfileManager.load(workspaceState.locale);} catch (_) {profile = null;}
    if (workspaceActive || (figma.fileKey || null) !== fileKey || (figma.currentPage?.id || null) !== pageId) return;
  }
  workspaceProfile = profile;
  workspaceRelayRequestId = typeof message.requestId === 'string' && /^[A-Za-z0-9_-]{1,160}$/.test(message.requestId)
    ? message.requestId : null;
  workspaceRelayError = null;
  workspaceRelayViewerState();
}
function workspaceInstallHomeListener() {
  figma.ui.onmessage = workspaceOnMessage;
  if (typeof workspaceBindChangePage === 'function') workspaceBindChangePage();
  if (typeof figma !== 'undefined' && typeof figma.on === 'function') {
    let relayPageHandled = false;
    try { figma.on('currentpagechange', () => {
      if (typeof workspaceBindChangePage === 'function') workspaceBindChangePage();
      const changed = (figma.fileKey || null) !== workspaceScope.fileKey
        || (figma.currentPage?.id || null) !== workspaceScope.pageId;
      workspaceHandleScopeChange();
      relayPageHandled = changed;
    }); } catch (_) {}
    try {figma.on('selectionchange', () => {
      if (!workspaceActive && typeof workspaceSampleSelectionChanges === 'function') workspaceSampleSelectionChanges();
      workspaceRelayViewerState();
    });} catch (_) {}
    try {figma.on('currentpagechange', () => {
      if (relayPageHandled) {
        relayPageHandled = false;
        return;
      }
      workspaceRelayViewerState();
    });} catch (_) {}
  }
}
const workspaceLoaded = workspaceLoadState();
workspaceInstallHomeListener();
figma.showUI(__html__, /* flow-window relay */ {width: 400, height: 300, themeColors: true});
