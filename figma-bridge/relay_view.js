// Viewer commands inspect or navigate the active file without editing design nodes.
function workspaceReadNodeField(node, field, textBudget) {
  try {
    const value = node[field];
    switch (WORKSPACE_PROFILE_POLICY.inspectFields[field]) {
      case 'string':
      case 'text': {
        if (typeof value !== 'string') break;
        const limit = field === 'characters' ? Math.min(200, textBudget.remaining) : 160;
        const excerpt = value.slice(0, limit);
        if (field === 'characters') textBudget.remaining -= excerpt.length;
        return {value:excerpt, truncated:excerpt.length !== value.length};
      }
      case 'number': if (Number.isFinite(value)) return {value}; break;
      case 'boolean': if (typeof value === 'boolean') return {value}; break;
      case 'font':
        if (typeof value?.family === 'string' && typeof value?.style === 'string')
          return {value:{family:value.family.slice(0,120),style:value.style.slice(0,120)}};
        break;
      case 'paints':
        if (Array.isArray(value) && value.length <= 8) {
          return {value:value.map(p => (p && p.type === 'SOLID' && p.color && Number.isFinite(p.color.r) && Number.isFinite(p.color.g) && Number.isFinite(p.color.b))
            ? {type:'SOLID', color:{r:p.color.r,g:p.color.g,b:p.color.b}, opacity:Number.isFinite(p.opacity) ? p.opacity : 1, visible:p.visible !== false}
            : {type:String(p?.type || 'UNKNOWN').slice(0, 32), visible:p?.visible !== false, opacity:Number.isFinite(p?.opacity) ? p.opacity : 1})};
        }
        break;
      case 'grids':
        if (Array.isArray(value) && value.length <= 8) {
          return {value:value.slice(0, 8).map(g => ({
            pattern:typeof g?.pattern === 'string' ? g.pattern.slice(0, 24) : '',
            ...(Number.isInteger(g?.count) ? {count:g.count} : {}),
            ...(Number.isFinite(g?.sectionSize) ? {sectionSize:g.sectionSize} : {}),
            ...(Number.isFinite(g?.gutterSize) ? {gutterSize:g.gutterSize} : {}),
            ...(Number.isFinite(g?.offset) ? {offset:g.offset} : {}),
            ...(typeof g?.alignment === 'string' ? {alignment:g.alignment.slice(0, 24)} : {}),
          }))};
        }
        break;
    }
    return {unavailable:true};
  } catch (_) {
    return {unavailable:true};
  }
}

// Names and text leave Figma without control characters or email addresses.
const workspaceCleanText = (value, length) => String(value || '').slice(0, length + 512).replace(/[\u0000-\u001f\u007f]/g, ' ')
  .replace(/[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}/gi, '[email]').slice(0, length);

function workspaceSelectionInfo(includeText) {
  const page = figma.currentPage;
  const selected = page.selection;
  const nodeId = /^(?:I?[0-9]+:[0-9]+)(?:;[0-9]+:[0-9]+)*$/;
  if (!Array.isArray(selected) || selected.length > WORKSPACE_READ_LIMITS.maxNodes)
    throw Error(`Select at most ${WORKSPACE_READ_LIMITS.maxNodes} layers.`);
  let remainingText = 1000;
  const nodes = selected.map(node => {
    if (!node || typeof node.id !== 'string' || node.id.length > 120 || !nodeId.test(node.id) ||
        typeof node.type !== 'string' || node.type.length > 64 || !/^[A-Z_]+$/.test(node.type) ||
        ['DOCUMENT', 'PAGE'].includes(node.type)) throw Error('The selection holds something that is not a layer.');
    const result = {id: node.id, name: workspaceCleanText(node.name, 120), type: node.type};
    for (const key of ['x', 'y', 'width', 'height']) {
      const value = node[key];
      if (!Number.isFinite(value) || Math.abs(value) > 10000000 || (['width', 'height'].includes(key) && value < 0))
        throw Error('The position or size of a selected layer cannot be read.');
      result[key] = Math.round(value * 100) / 100;
    }
    if (includeText && node.type === 'TEXT' && remainingText > 0) {
      result.textExcerpt = workspaceCleanText(node.characters, Math.min(200, remainingText));
      remainingText -= result.textExcerpt.length;
    }
    return result;
  });
  const fileKey = /^[A-Za-z0-9_-]{1,128}$/.test(figma.fileKey) ? figma.fileKey : null;
  const target = nodes[0]?.id || page.id;
  return {fileKey, page: {id: page.id, name: workspaceCleanText(page.name, 120)}, nodes,
    link: fileKey && nodeId.test(target) ? 'https://www.figma.com/design/' + fileKey + '?node-id=' + encodeURIComponent(target.replace(/:/g, '-')) : null};
}

async function workspaceViewerExecute(task, cmd, checkCurrent) {
  const options = cmd.viewer_options || {};
  const page = figma.currentPage;
  const check = () => {
    checkCurrent();
    if (task.kind !== 'discover' || task.fileKey !== cmd.file_key || task.pageId !== cmd.page_id ||
        figma.fileKey !== cmd.file_key || figma.currentPage.id !== page.id || page.id !== cmd.page_id ||
        task.revision !== cmd.revision || cmd.session_id !== controlRunSession)
      throw Error('Viewer command requires its prepared Design file, page and session.');
  };
  check();
  const receipt = {schema:'figma-flow-viewer-result-v1', operation:cmd.operation, fileKey:cmd.file_key, pageId:page.id};
  if (cmd.operation === 'viewer-history') {
    if (Object.keys(options).length) throw Error('Unexpected history options.');
    return {...receipt, scope:'file', source:'figma-clientStorage', available:!!workspaceStorageKey && !workspaceStorageError,
      locale:workspaceState.locale, history:workspaceState.history.slice(-80)};
  }
  if (cmd.operation === 'viewer-language') {
    if (Object.keys(options).length !== 1 || (options.language !== 'auto' && !workspaceLocales.has(options.language))) throw Error('Unknown viewer language.');
    workspaceState.locale = options.language === 'auto' ? null : options.language;
    const persisted = await workspacePersist();
    check();
    workspaceRelayViewerState();
    return {...receipt, language:workspaceState.locale, storage:persisted ? 'local' : 'session'};
  }
  if (cmd.operation === 'selection-info') {
    if (Object.keys(options).some(key => !['include_text', 'geometry_node_ids', 'inspect_node_ids', 'fields'].includes(key)) ||
        (options.include_text !== undefined && typeof options.include_text !== 'boolean') ||
        (options.geometry_node_ids !== undefined && options.include_text === true)) throw Error('Invalid selection options.');
    const inspecting = options.inspect_node_ids !== undefined;
    const fields = options.fields;
    if (inspecting && (options.geometry_node_ids !== undefined || !Array.isArray(fields) || !fields.length ||
        fields.length > Object.keys(WORKSPACE_PROFILE_POLICY.inspectFields).length ||
        new Set(fields).size !== fields.length || fields.some(f => typeof f !== 'string' ||
        !Object.prototype.hasOwnProperty.call(WORKSPACE_PROFILE_POLICY.inspectFields, f)) ||
        fields.includes('characters') !== (options.include_text === true))) throw Error('Invalid detail fields.');
    if (!inspecting && fields !== undefined) throw Error('Field inspection requires exact node IDs.');
    const ids = inspecting ? options.inspect_node_ids : options.geometry_node_ids;
    const result = ids === undefined ? {...receipt, selection:workspaceSelectionInfo(options.include_text === true)} :
      {...receipt, selection_included:false};
    if (ids !== undefined) {
      if (!Array.isArray(ids) || ids.length < 1 || ids.length > WORKSPACE_READ_LIMITS.maxNodes ||
          ids.some(id => typeof id !== 'string' || id.length > 120 || !/^(?:I?[0-9]+:[0-9]+)(?:;[0-9]+:[0-9]+)*$/.test(id)) ||
          new Set(ids).size !== ids.length) throw Error(`Read 1 to ${WORKSPACE_READ_LIMITS.maxNodes} unique exact Design scene node IDs.`);
      const nodes = [];
      const textBudget = {remaining:1000};
      for (const id of ids) {
        check();
        const node = await figma.getNodeByIdAsync(id);
        check();
        if (!node || node.removed || ['DOCUMENT', 'PAGE'].includes(node.type)) {
          nodes.push({id, status:'missing'});
          continue;
        }
        let owner = node.parent;
        while (owner && owner.type !== 'PAGE') owner = owner.parent;
        if (owner?.id !== page.id) {
          nodes.push({id, status:'missing'});
          continue;
        }
        if (inspecting) {
          const values = {};
          for (const field of fields) values[field] = workspaceReadNodeField(node, field, textBudget);
          nodes.push({id:node.id,type:node.type,status:'observed',fields:values});
          continue;
        }
        const box = node.absoluteBoundingBox;
        const validBox = box && ['x', 'y', 'width', 'height'].every(key => Number.isFinite(box[key])) &&
          box.width >= 0 && box.height >= 0 && ['x', 'y', 'width', 'height'].every(key => Math.abs(box[key]) <= 10000000);
        const rotation = Number.isFinite(node.rotation) ? node.rotation : null;
        nodes.push({id:node.id, name:String(node.name || '').slice(0, 120), type:node.type,
          rotation, status:validBox ? 'observed' : 'unmeasurable',
          absoluteBoundingBox:validBox ? {x:box.x, y:box.y, width:box.width, height:box.height} : null});
      }
      check();
      if (inspecting) result.details = {fields,nodes};
      else result.geometry = {coordinate_space:'page-absolute-axis-aligned', nodes};
    }
    return result;
  }
  if (cmd.operation !== 'select-node' || Object.keys(options).length !== 1 ||
      typeof options.node_id !== 'string' || options.node_id.length > 120 ||
      !/^(?:I?[0-9]+:[0-9]+)(?:;[0-9]+:[0-9]+)*$/.test(options.node_id)) throw Error('Invalid viewer navigation target.');
  const node = await figma.getNodeByIdAsync(options.node_id);
  check();
  if (!node || node.removed || ['DOCUMENT','PAGE'].includes(node.type)) throw Error('Scene node is unavailable.');
  let owner = node.parent;
  while (owner && owner.type !== 'PAGE') owner = owner.parent;
  if (owner?.id !== page.id) throw Error('Node belongs to another page.');
  page.selection = [node];
  figma.viewport.scrollAndZoomIntoView([node]);
  if (page.selection.length !== 1 || page.selection[0].id !== node.id) throw Error('Figma selection was not confirmed.');
  return {...receipt, selected:{id:node.id, name:node.name, type:node.type}};
}
