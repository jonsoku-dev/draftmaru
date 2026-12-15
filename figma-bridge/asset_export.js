const assetExportReadWithin = typeof assetBoundedRead !== 'undefined' ? assetBoundedRead : require('./asset_identity.js').assetBoundedRead;
const assetExportParseIdentity = typeof assetRestInstanceIdentity !== 'undefined'
  ? assetRestInstanceIdentity : require('./asset_identity.js').assetRestInstanceIdentity;
/* Read the pinned native asset targets without editing the document. */
const ASSET_EXPORT_LIMITS = typeof ASSET_EXCHANGE_LIMITS !== 'undefined'
  ? ASSET_EXCHANGE_LIMITS.export : require('../library/runtime-limits.json').assetExchange.export;
const ASSET_EXPORT_EXTENSIONS = new Map([
  ['SVG', ['svg']], ['PNG', ['png']], ['JPG', ['jpg', 'jpeg']], ['PDF', ['pdf']],
]);
const ASSET_EXPORT_CONSTRAINTS = ['scale', 'width', 'height'];

function assetExportValidate(exchange) {
  const fields = ['mode', 'selection', 'items'];
  if (!exchange || Object.keys(exchange).length !== fields.length ||
      !fields.every(key => Object.prototype.hasOwnProperty.call(exchange, key)) || exchange.mode !== 'export' ||
      !['ids', 'current'].includes(exchange.selection) ||
      !Array.isArray(exchange.items) || exchange.items.length < 1 || exchange.items.length > ASSET_EXPORT_LIMITS.maxItems) {
    throw Error(`Asset export requires ids or current selection and 1 to ${ASSET_EXPORT_LIMITS.maxItems} pinned items`);
  }

  const filenames = new Set();
  const required = ['node_id', 'filename', 'format'];
  for (const item of exchange.items) {
    if (!item || !required.every(key => Object.prototype.hasOwnProperty.call(item, key)) ||
        Object.keys(item).some(key => !required.includes(key) && !ASSET_EXPORT_CONSTRAINTS.includes(key))) {
      throw Error('Each asset export item needs node_id, filename, and format');
    }
    const {node_id, filename, format} = item;
    if (typeof node_id !== 'string' || node_id.length > 200 || !/^I?\d+:\d+(?:;\d+:\d+)*$/.test(node_id)) {
      throw Error('Asset export requires an exact native node ID');
    }
    const extensions = ASSET_EXPORT_EXTENSIONS.get(format);
    if (!extensions) throw Error('Asset export format must be SVG, PNG, JPG, or PDF');
    if (typeof filename !== 'string' || !/^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,119}$/.test(filename) ||
        !filename.includes('.') || /^(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])$/i.test(filename.split('.')[0]) ||
        !extensions.includes(filename.split('.').pop().toLowerCase()) || filenames.has(filename.toLowerCase())) {
      throw Error('Asset export requires unique portable filenames matching their formats');
    }
    filenames.add(filename.toLowerCase());

    const constraints = ASSET_EXPORT_CONSTRAINTS.filter(key => Object.prototype.hasOwnProperty.call(item, key));
    if (!constraints.length) continue;
    if (constraints.length !== 1 || !['PNG', 'JPG'].includes(format)) {
      throw Error('Only PNG and JPG accept a single scale, width, or height');
    }
    const field = constraints[0];
    const value = item[field];
    if (field === 'scale' ? !Number.isFinite(value) || value <= 0 || value > 4
                          : !Number.isInteger(value) || value < 1 || value > ASSET_EXPORT_LIMITS.maxRasterDimension) {
      throw Error('Asset export sizing constraint is outside supported bounds');
    }
  }
}

function assetExportTarget(node, nodeId, pageId) {
  if (!node || node.id !== nodeId || typeof node.exportAsync !== 'function') {
    throw Error('Asset target unavailable');
  }
  let owner = null;
  for (let ancestor = node; ancestor && !ancestor.removed; ancestor = ancestor.parent) {
    if (ancestor.type === 'PAGE') {
      if (ancestor !== node && ancestor.id === pageId) return owner;
      break;
    }
    if (!owner && ['COMPONENT', 'INSTANCE'].includes(ancestor.type)) owner = ancestor;
  }
  throw Error('Asset target outside the pinned page');
}

function assetExportImageRefs(root) {
  const refs = [];
  const descend = [root];
  let visited = 0;
  let complete = true;
  while (descend.length) {
    const node = descend.pop();
    visited++;
    for (const field of ['fills', 'strokes']) {
      const paints = node[field];
      if (typeof paints === 'symbol') complete = false;
      if (!Array.isArray(paints)) continue;
      for (const [index, paint] of paints.entries()) {
        if (paint.type === 'IMAGE' && typeof paint.imageHash === 'string' && paint.imageHash) {
          if (refs.length === 256) return {refs, complete: false};
          refs.push({node_id: node.id, field, index, image_hash: paint.imageHash});
        }
      }
    }
    const children = node.children || [];
    const remaining = 512 - visited - descend.length;
    if (children.length > remaining) complete = false;
    for (let index = Math.min(children.length, remaining) - 1; index >= 0; index--) {
      descend.push(children[index]);
    }
  }
  return {refs, complete};
}

function assetExportRead(read) {
  try { return read(); }
  catch (_) { return undefined; }
}

function assetExportNodeId(value) {
  return typeof value === 'string' && value.length <= 200 && /^I?\d+:\d+(?:;\d+:\d+)*$/.test(value);
}

function assetExportKey(value) {
  return typeof value === 'string' && /^[A-Za-z0-9_-]{1,128}$/.test(value) ? value : null;
}

function assetExportName(value) {
  if (typeof value === 'string' && value.length <= 512 && !/[\x00-\x1f\x7f]/.test(value)) return value;
}

function assetExportVariantOptions(set) {
  const definitions = set.componentPropertyDefinitions;
  if (!definitions) return undefined;
  const variants = [];
  for (const name of Object.keys(definitions)) {
    const {type, variantOptions} = definitions[name];
    if (type !== 'VARIANT') continue;
    if (variants.length === 16 || assetExportName(name) === undefined ||
        !Array.isArray(variantOptions) || variantOptions.length > 32) return undefined;
    const options = Array.from(variantOptions);
    if (options.some(value => assetExportName(value) === undefined)) return undefined;
    variants.push([name, options]);
  }
  const options = Object.fromEntries(variants);
  if (variants.length && JSON.stringify(options).length <= ASSET_EXPORT_LIMITS.maxMetadataFieldChars / 2) return options;
}

function assetExportNativeMain(main, source) {
  const id = assetExportRead(() => main.id);
  if (!assetExportNodeId(id)) return null;
  const component = {
    id, key: assetExportKey(assetExportRead(() => main.key)),
    name: assetExportName(assetExportRead(() => main.name)), source,
  };
  const remote = assetExportRead(() => main.remote);
  if (typeof remote === 'boolean') component.remote = remote;
  const set = assetExportRead(() => main.parent);
  const setId = assetExportRead(() => set?.type === 'COMPONENT_SET' ? set.id : null);
  if (assetExportNodeId(setId)) {
    component.variant_set = {
      id: setId, key: assetExportKey(assetExportRead(() => set.key)),
      name: assetExportName(assetExportRead(() => set.name)),
      variant_options: assetExportRead(() => assetExportVariantOptions(set)),
    };
  }
  return component;
}

function assetExportMetadata(node, owner, main, mainComponent, mainStatus) {
  const metadata = {node_type: node.type, main_component: null, unavailable_fields: []};
  function observe(field, read) {
    try {
      const value = JSON.stringify(read());
      if (value === undefined || value.length > ASSET_EXPORT_LIMITS.maxMetadataFieldChars) throw Error('Metadata unavailable or oversized');
      metadata[field] = JSON.parse(value);
    } catch (_) {
      metadata.unavailable_fields.push(field);
    }
  }
  if (mainStatus) metadata.main_component_status = mainStatus;
  if (owner && !mainComponent) metadata.unavailable_fields.push('main_component');
  if (mainComponent) observe('main_component', () => mainComponent);
  if (owner) observe('variant_properties', () => owner.variantProperties ?? main?.variantProperties ?? null);
  if (owner?.type === 'INSTANCE') {
    observe('overrides', () => owner.overrides);
    observe('component_properties', () => owner.componentProperties);
  }
  observe('explicit_variable_modes', () => node.explicitVariableModes);
  observe('resolved_variable_modes', () => node.resolvedVariableModes);
  let imageRefsComplete = false;
  observe('image_refs', () => {
    const {refs, complete} = assetExportImageRefs(node);
    imageRefsComplete = complete;
    return refs;
  });
  metadata.image_refs_complete = imageRefsComplete && Object.prototype.hasOwnProperty.call(metadata, 'image_refs');
  return metadata;
}

async function assetExport(figma, plan) {
  const exchange = plan.asset_exchange;
  assetExportValidate(exchange);
  const pinnedIds = new Set(exchange.items.map(item => item.node_id));
  function ensureScope() {
    if (!plan.file_key || !plan.page_id || figma.fileKey !== plan.file_key || figma.currentPage?.id !== plan.page_id) {
      throw Error('Asset export file or page changed');
    }
    if (exchange.selection === 'current') {
      const selection = figma.currentPage.selection;
      if (selection.length !== pinnedIds.size || new Set(selection.map(node => node.id)).size !== pinnedIds.size ||
          selection.some(node => !pinnedIds.has(node.id))) {
        throw Error('Asset export selection differs from the pinned nodes');
      }
    }
  }

  function readWithin(fn, limit) {
    // Leave time to deliver the completed rows before the control request expires.
    const remaining = plan.executionDeadline ? plan.executionDeadline - Date.now() - ASSET_EXPORT_LIMITS.replyReserveMs : limit;
    if (remaining <= 0) throw Error('Asset read deadline reached');
    return assetExportReadWithin(fn, Math.min(limit, remaining));
  }
  const rows = [];
  let remaining = ASSET_EXPORT_LIMITS.maxBase64Chars;
  for (const item of exchange.items) {
    ensureScope();
    const {node_id, filename, format} = item;
    const identity = {node_id, filename, format};
    let stage = 'target';
    let reason = 'Node unavailable or outside the pinned page';
    try {
      const node = await readWithin(() => figma.getNodeByIdAsync(node_id), ASSET_EXPORT_LIMITS.metadataTimeoutMs);
      ensureScope();
      const owner = assetExportTarget(node, node_id, plan.page_id);
      let main = owner;
      let mainComponent = null;
      let mainStatus;
      if (owner?.type === 'INSTANCE') {
        const ownerId = owner.id;
        function ensureOwner() {
          ensureScope();
          const current = assetExportTarget(node, node_id, plan.page_id);
          if (current?.id !== ownerId || current.type !== 'INSTANCE') throw Error('Asset owner changed');
        }
        try {
          main = await readWithin(() => owner.getMainComponentAsync(), ASSET_EXPORT_LIMITS.metadataTimeoutMs);
          if (main === null) mainStatus = 'getter_null';
        } catch (_) {
          main = null;
          mainStatus = 'getter_error';
        }
        ensureOwner();
        if (main) mainComponent = assetExportNativeMain(main, 'native_getter');
        if (mainStatus && ownerId === node_id) {
          let response;
          try { response = await readWithin(() => node.exportAsync({format: 'JSON_REST_V1'}), ASSET_EXPORT_LIMITS.renderTimeoutMs); }
          catch (_) { /* Metadata is optional for the visual export. */ }
          ensureOwner();
          mainComponent = assetExportRead(() => assetExportParseIdentity(response, node_id));
          if (mainComponent) {
            mainStatus = mainStatus === 'getter_null' ? 'rest_recovered_after_null' : 'rest_recovered_after_error';
          }
        }
      } else if (main) {
        mainComponent = assetExportNativeMain(main, 'native_node');
      }

      stage = 'metadata';
      reason = 'Native layer dimensions unavailable';
      const layer_size = {width: node.width, height: node.height};
      if (!Object.values(layer_size).every(value => Number.isFinite(value) && value >= 0)) throw Error(reason);
      const metadata = assetExportMetadata(node, owner, main, mainComponent, mainStatus);
      const settings = {format, contentsOnly: true};
      if (format === 'SVG') settings.svgOutlineText = true;
      const constraint = ASSET_EXPORT_CONSTRAINTS.find(key => Object.prototype.hasOwnProperty.call(item, key));
      if (constraint) settings.constraint = {type: constraint.toUpperCase(), value: item[constraint]};

      stage = 'export';
      reason = 'Figma did not return native asset bytes';
      ensureScope();
      const bytes = await readWithin(() => node.exportAsync(settings), ASSET_EXPORT_LIMITS.renderTimeoutMs);
      ensureScope();
      if (!(bytes instanceof Uint8Array) || bytes.byteLength === 0) throw Error(reason);

      stage = 'target';
      reason = 'Node moved or was removed during export';
      if (assetExportTarget(node, node_id, plan.page_id)?.id !== owner?.id) throw Error(reason);

      stage = 'limit';
      reason = 'Asset exceeds the per-item or aggregate export byte limit';
      const encodedLength = Math.ceil(bytes.byteLength / 3) * 4;
      if (bytes.byteLength > ASSET_EXPORT_LIMITS.maxItemBytes || encodedLength > remaining) throw Error(reason);

      stage = 'encode';
      reason = 'Native asset could not be encoded';
      const bytes_base64 = figma.base64Encode(bytes);
      if (typeof bytes_base64 !== 'string' || bytes_base64.length !== encodedLength) throw Error(reason);
      remaining -= encodedLength;
      rows.push({...identity, status: 'ok', bytes_base64, layer_size, metadata});
    } catch (error) {
      ensureScope();
      if (error?.message === 'Native read timed out') reason = 'Native ' + stage + ' timed out; keep this file open and retry the failed item';
      if (error?.message === 'Asset read deadline reached') reason = 'The batch deadline was reached; retry the remaining items';
      rows.push({...identity, status: 'error', stage, reason});
    }
  }
  return rows;
}

if (typeof module !== 'undefined') module.exports = {assetExport, assetExportValidate};
