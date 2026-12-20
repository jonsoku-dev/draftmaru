/* High-speed, zero-cache Figma native page & incremental delta reader (v2). */
const FAST_READ_SCHEMA = "figma-flow-native-fast-read-v2";
const FAST_DELTA_SCHEMA = "figma-flow-native-fast-delta-v2";
const DEFAULT_CONCURRENCY = 8;

const BASE_FIELDS = [
  "x", "y", "width", "height", "visible", "absoluteBoundingBox", "opacity",
  "fills", "strokes", "effects", "boundVariables", "annotations", "reactions",
  "explicitVariableModes", "resolvedVariableModes", "fillStyleId", "strokeStyleId",
  "annotationCategoryId",
];
const CHILD_LAYOUT_FIELDS = [
  "layoutSizingHorizontal", "layoutSizingVertical",
  "minWidth", "maxWidth", "minHeight", "maxHeight",
];
const CORNER_FIELDS = [
  "cornerRadius", "topLeftRadius", "topRightRadius", "bottomLeftRadius", "bottomRightRadius",
];
const CONTAINER_FIELDS = [
  "layoutMode", "primaryAxisSizingMode", "counterAxisSizingMode", "layoutWrap",
  "primaryAxisAlignItems", "counterAxisAlignItems",
  "paddingTop", "paddingRight", "paddingBottom", "paddingLeft", "itemSpacing",
  "clipsContent", "overflowDirection",
];
const TEXT_FIELDS = [
  "characters", "fontName", "fontSize", "textStyleId", "lineHeight", "letterSpacing",
  "paragraphSpacing", "textCase", "textDecoration", "textAutoResize",
  "textAlignHorizontal", "textAlignVertical",
];
const INSTANCE_FIELDS = ["variantProperties", "componentProperties", "componentPropertyReferences"];
const COMPONENT_FIELDS = ["variantProperties", "componentPropertyDefinitions"];
const COMPONENT_SET_FIELDS = ["componentPropertyDefinitions"];
const PAGE_FIELDS = [
  "visible", "fills", "boundVariables", "annotations", "reactions",
  "explicitVariableModes", "resolvedVariableModes", "flowStartingPoints",
];

const SHAPE_AND_VECTOR_FIELDS = [...BASE_FIELDS, ...CHILD_LAYOUT_FIELDS, ...CORNER_FIELDS];
const TEXT_NODE_FIELDS = [...BASE_FIELDS, ...CHILD_LAYOUT_FIELDS, ...TEXT_FIELDS];
const FRAME_LIKE_FIELDS = [...BASE_FIELDS, ...CHILD_LAYOUT_FIELDS, ...CORNER_FIELDS, ...CONTAINER_FIELDS];

const NODE_TYPE_FIELDS = {
  PAGE: PAGE_FIELDS,
  FRAME: FRAME_LIKE_FIELDS,
  SECTION: FRAME_LIKE_FIELDS,
  GROUP: FRAME_LIKE_FIELDS,
  COMPONENT: [...FRAME_LIKE_FIELDS, ...COMPONENT_FIELDS],
  COMPONENT_SET: [...FRAME_LIKE_FIELDS, ...COMPONENT_SET_FIELDS],
  INSTANCE: [...FRAME_LIKE_FIELDS, ...INSTANCE_FIELDS],
  TEXT: TEXT_NODE_FIELDS,
  RECTANGLE: SHAPE_AND_VECTOR_FIELDS,
  ELLIPSE: SHAPE_AND_VECTOR_FIELDS,
  POLYGON: SHAPE_AND_VECTOR_FIELDS,
  STAR: SHAPE_AND_VECTOR_FIELDS,
  VECTOR: SHAPE_AND_VECTOR_FIELDS,
  BOOLEAN_OPERATION: SHAPE_AND_VECTOR_FIELDS,
  LINE: [...BASE_FIELDS, ...CHILD_LAYOUT_FIELDS],
};
const OPTIONAL_SENIOR_FIELDS = [
  "effectStyleId", "gridStyleId", "layoutGrids", "isExposedInstance",
  "counterAxisSpacing", "gridRowGap", "gridColumnGap",
  "gridRowCount", "gridColumnCount", "gridRowSizes", "gridColumnSizes",
  "layoutPositioning", "strokeWeight",
];
const FALLBACK_FIELDS = SHAPE_AND_VECTOR_FIELDS;
const EMPTY_ANCESTORS = [];

function nativeFastReadSessionSnapshot() {
  return null;
}

function fastClone(value) {
  if (value === null || typeof value !== "object") return value;
  if (Array.isArray(value)) {
    const length = value.length;
    const out = new Array(length);
    for (let i = 0; i < length; i++) {
      const item = value[i];
      out[i] = item === undefined || typeof item === "function" || typeof item === "symbol" ? null : fastClone(item);
    }
    return out;
  }
  const out = {};
  const keys = Object.keys(value);
  for (let i = 0; i < keys.length; i++) {
    const key = keys[i];
    const item = value[key];
    if (item !== undefined && typeof item !== "function" && typeof item !== "symbol") {
      out[key] = fastClone(item);
    }
  }
  return out;
}

async function runBatched(items, worker, concurrency = DEFAULT_CONCURRENCY) {
  if (!items || !items.length) return [];
  const limit = Math.max(1, Math.min(concurrency, items.length));
  const results = new Array(items.length);
  let cursor = 0;
  async function next() {
    while (cursor < items.length) {
      const index = cursor++;
      results[index] = await worker(items[index], index);
    }
  }
  const pool = new Array(limit);
  for (let i = 0; i < limit; i++) pool[i] = next();
  await Promise.all(pool);
  return results;
}

function fieldsForNodeType(nodeType) {
  return NODE_TYPE_FIELDS[nodeType] || FALLBACK_FIELDS;
}

function collectAliases(value, variableIds) {
  if (!value || typeof value !== "object") return;
  if (value.type === "VARIABLE_ALIAS" && typeof value.id === "string") {
    variableIds.add(value.id);
    return;
  }
  if (Array.isArray(value)) {
    for (let i = 0; i < value.length; i++) collectAliases(value[i], variableIds);
    return;
  }
  const values = Object.values(value);
  for (let i = 0; i < values.length; i++) collectAliases(values[i], variableIds);
}

function buildInstanceChildMap(mapping, instanceId) {
  const map = new Map();
  const ambiguous = new Set();
  const childKeys = Array.isArray(mapping?.childKeys) ? mapping.childKeys : [];
  for (let i = 0; i < childKeys.length; i++) {
    const entry = childKeys[i];
    const pathKey = Array.isArray(entry?.path) ? entry.path.join(",") : "";
    if (map.has(pathKey)) ambiguous.add(pathKey);
    else map.set(pathKey, entry.key);
  }
  return {id: instanceId, key: mapping?.key || null, map, ambiguous};
}

function resolveSemanticKeyFromAncestors(node, ancestors) {
  let ownMapping = null;
  if (node.type === "INSTANCE" && typeof node.getPluginData === "function") {
    const raw = node.getPluginData("semanticComponent") || "null";
    try { ownMapping = JSON.parse(raw); }
    catch (_) { throw new Error(`Invalid semanticComponent on ${node.id}`); }
    if (ownMapping) {
      return {semanticKey: ownMapping.key || null, ownEntry: buildInstanceChildMap(ownMapping, node.id)};
    }
  }
  for (let i = ancestors.length - 1; i >= 0; i--) {
    const ancestor = ancestors[i];
    if (ancestor.ambiguous.has(ancestor.pathStr)) {
      throw new Error(`Ambiguous semanticComponent path on ${ancestor.id}`);
    }
    if (ancestor.map.has(ancestor.pathStr)) {
      return {semanticKey: ancestor.map.get(ancestor.pathStr), ownEntry: null};
    }
  }
  const fallback = typeof node.getPluginData === "function" ? (node.getPluginData("semanticKey") || null) : null;
  return {semanticKey: fallback, ownEntry: null};
}

function resolveSemanticKeyFallback(node) {
  const path = [];
  for (let current = node; current; current = current.parent) {
    if (current.type === "INSTANCE" && typeof current.getPluginData === "function") {
      let mapping;
      try { mapping = JSON.parse(current.getPluginData("semanticComponent") || "null"); }
      catch (_) { throw new Error(`Invalid semanticComponent on ${current.id}`); }
      if (mapping) {
        if (!path.length) return mapping.key || null;
        const pathKey = path.join(",");
        const matches = (mapping.childKeys || []).filter(child =>
          (Array.isArray(child?.path) ? child.path.join(",") : "") === pathKey
        );
        if (matches.length > 1) throw new Error(`Ambiguous semanticComponent path on ${current.id}`);
        if (matches.length) return matches[0].key;
      }
    }
    if (current.parent) path.unshift(Array.from(current.parent.children || []).indexOf(current));
  }
  return typeof node.getPluginData === "function" ? (node.getPluginData("semanticKey") || null) : null;
}

function readSingleNode(node, parentId, semanticKey, fields, state, options = {}) {
  const includeTextDetails = options.includeTextDetails !== false;
  const includeComponentDetails = options.includeComponentDetails !== false;
  const includeRaster = options.includeRaster !== false;
  const row = {
    id: node.id,
    parentId,
    type: node.type,
    name: node.name,
    key: semanticKey,
    semanticKey,
    frameKey: typeof node.getPluginData === "function" ? (node.getPluginData("frameKey") || null) : null,
    unavailable_fields: {},
  };

  if (typeof node.getPluginData === "function") {
    const boardMarker = node.getPluginData("designNoteBoard");
    if (boardMarker) {
      try { row.designNoteBoard = JSON.parse(boardMarker); }
      catch (_) { row.designNoteBoard = {status: "invalid", raw: boardMarker}; }
    }
  }

  if (includeTextDetails && node.type === "TEXT" && typeof node.getRangeHyperlink === "function") {
    try {
      state.gettersCalled++;
      const chars = node.characters;
      row.hyperlink = fastClone(node.getRangeHyperlink(0, typeof chars === "string" ? chars.length : 0) || null);
    } catch (error) {
      row.unavailable_fields.hyperlink = error.message || String(error);
    }
  }

  for (let i = 0; i < fields.length; i++) {
    const field = fields[i];
    try {
      state.gettersCalled++;
      const value = node[field];
      if (value === undefined) {
        row.unavailable_fields[field] = !(field in node) ? "unsupported on this node" : "unavailable or mixed";
        continue;
      }
      if (typeof value === "symbol") {
        row.unavailable_fields[field] = "unavailable or mixed";
        continue;
      }
      row[field] = fastClone(value);
      if (field === "boundVariables" || field === "fills" || field === "strokes" || field === "effects") {
        collectAliases(value, state.variableIds);
      } else if (field === "explicitVariableModes" && value && typeof value === "object") {
        for (const colId of Object.keys(value)) {
          if (colId) state.collectionIds.add(colId);
        }
      } else if ((field === "textStyleId" || field === "fillStyleId" || field === "strokeStyleId" || field === "effectStyleId" || field === "gridStyleId")
          && typeof value === "string" && value) {
        state.styleIds.add(value);
      }
    } catch (error) {
      row.unavailable_fields[field] = error.message || String(error);
    }
  }

  for (let i = 0; i < OPTIONAL_SENIOR_FIELDS.length; i++) {
    const field = OPTIONAL_SENIOR_FIELDS[i];
    if (!(field in node)) continue;
    try {
      state.gettersCalled++;
      const value = node[field];
      if (value === undefined || typeof value === "symbol") continue;
      row[field] = fastClone(value);
      if ((field === "effectStyleId" || field === "gridStyleId") && typeof value === "string" && value) {
        state.styleIds.add(value);
      }
    } catch (_) {}
  }

  if (includeRaster && typeof node.getPluginData === "function") {
    try {
      const asset = node.getPluginData("rasterAsset");
      const fills = row.fills !== undefined ? row.fills : node.fills;
      const paint = Array.isArray(fills) && fills.length === 1 && fills[0]?.type === "IMAGE" ? fills[0] : null;
      if (asset && paint) {
        row.rasterAsset = asset;
        if (typeof paint.imageHash !== "string" || !paint.imageHash) throw new Error("native raster image hash unavailable");
        row.rasterImageRef = paint.imageHash;
        if (!state.rasterHashes.has(paint.imageHash)) {
          state.rasterHashes.add(paint.imageHash);
        }
      }
    } catch (error) {
      row.unavailable_fields.rasterImageBytes = error.message || String(error);
    }
  }

  if (includeTextDetails && node.type === "TEXT" && typeof node.getStyledTextSegments === "function") {
    try {
      state.gettersCalled++;
      const segments = node.getStyledTextSegments(["fontSize", "fontName", "textStyleId", "fillStyleId", "boundVariables"]);
      row.textSegments = fastClone(segments);
      for (let i = 0; i < row.textSegments.length; i++) {
        const segment = row.textSegments[i];
        collectAliases(segment.boundVariables, state.variableIds);
        if (typeof segment.textStyleId === "string" && segment.textStyleId) state.styleIds.add(segment.textStyleId);
        if (typeof segment.fillStyleId === "string" && segment.fillStyleId) state.styleIds.add(segment.fillStyleId);
      }
    } catch (error) {
      row.unavailable_fields.textSegments = error.message || String(error);
    }
  }

  if (includeComponentDetails) {
    if (node.type === "INSTANCE") {
      try {
        if ("overrides" in node) {
          state.gettersCalled++;
          row.overrides = fastClone(node.overrides);
        }
      } catch (error) {
        row.unavailable_fields.overrides = error.message || String(error);
      }
      state.instanceTasks.push({node, row});
    } else if (node.type === "COMPONENT") {
      row.componentSetId = node.parent?.type === "COMPONENT_SET" ? node.parent.id : null;
    } else if (node.type === "COMPONENT_SET") {
      row.componentIds = Array.from(node.children || []).filter(child => child.type === "COMPONENT").map(child => child.id);
    }
  }

  const unavailableEntries = Object.entries(row.unavailable_fields);
  for (let i = 0; i < unavailableEntries.length; i++) {
    const [field, reason] = unavailableEntries[i];
    state.unavailableFields.push({nodeId: node.id, field, reason});
  }
  return row;
}

async function resolveDependencies(figma, page, state, options = {}) {
  const concurrency = options.concurrency || DEFAULT_CONCURRENCY;
  const resolveCollections = options.resolvePageCollections !== false;

  await runBatched(state.instanceTasks, async ({node, row}) => {
    try {
      if (typeof node.getMainComponentAsync !== "function") throw new Error("main component API unavailable");
      const main = await node.getMainComponentAsync();
      if (!main) throw new Error("main component unavailable");
      row.mainComponentId = main.id;
      row.componentSetId = main.parent?.type === "COMPONENT_SET" ? main.parent.id : null;
    } catch (error) {
      row.unavailable_fields.mainComponentId = error.message || String(error);
      state.unavailableFields.push({nodeId: node.id, field: "mainComponentId", reason: row.unavailable_fields.mainComponentId});
    }
  }, concurrency);

  const rasterImages = Object.create(null);
  if (state.rasterHashes.size > 0) {
    await runBatched([...state.rasterHashes], async hash => {
      try {
        if (typeof figma.getImageByHash !== "function" || typeof figma.base64Encode !== "function") {
          throw new Error("native raster image read API unavailable");
        }
        const image = figma.getImageByHash(hash);
        if (!image || typeof image.getBytesAsync !== "function") throw new Error("native raster image unavailable");
        rasterImages[hash] = figma.base64Encode(await image.getBytesAsync());
      } catch (error) {
        state.unavailableFields.push({nodeId: null, field: "rasterImageBytes", imageHash: hash, reason: error.message || String(error)});
      }
    }, concurrency);
  }

  const styles = [];
  if (state.styleIds.size > 0) {
    const resolvedStyles = await runBatched([...state.styleIds], async id => {
      try {
        if (typeof figma.getStyleByIdAsync !== "function") throw new Error("native style read API unavailable");
        const style = await figma.getStyleByIdAsync(id);
        if (!style) throw new Error("native style unavailable");
        const row = {id: style.id, type: style.type, name: style.name, unavailable_fields: {}};
        const fields = style.type === "TEXT"
          ? ["fontName", "fontSize", "lineHeight", "letterSpacing", "paragraphSpacing", "paragraphIndent", "textCase", "textDecoration", "boundVariables"]
          : style.type === "PAINT"
            ? ["paints", "boundVariables"]
            : style.type === "EFFECT"
              ? ["effects", "boundVariables"]
              : style.type === "GRID"
                ? ["layoutGrids", "boundVariables"]
                : [];
        for (let i = 0; i < fields.length; i++) {
          const field = fields[i];
          try {
            const value = style[field];
            if (value === undefined || typeof value === "symbol") continue;
            row[field] = fastClone(value);
            collectAliases(value, state.variableIds);
          } catch (error) {
            row.unavailable_fields[field] = error.message || String(error);
            state.unavailableFields.push({styleId: id, field, reason: row.unavailable_fields[field]});
          }
        }
        return row;
      } catch (error) {
        state.unavailableFields.push({styleId: id, field: "style", reason: error.message || String(error)});
        return null;
      }
    }, concurrency);
    for (let i = 0; i < resolvedStyles.length; i++) {
      if (resolvedStyles[i]) styles.push(resolvedStyles[i]);
    }
  }

  if (typeof figma.variables?.getLocalVariableCollectionsAsync !== "function") {
    throw new Error("Native fast read: native variable collection read API unavailable");
  }
  const localCollections = await figma.variables.getLocalVariableCollectionsAsync();
  const localById = new Map();
  for (let i = 0; i < localCollections.length; i++) {
    const collection = localCollections[i];
    localById.set(collection.id, collection);
    if (!resolveCollections) continue;
    let marker = null;
    try { marker = JSON.parse(collection.getPluginData("bloomSemanticTokens") || "null"); }
    catch (_) { continue; }
    if (marker?.pageId === page.id) state.collectionIds.add(collection.id);
  }

  const variables = new Map();
  const collections = new Map();

  while (true) {
    const missingCollections = [];
    for (const id of state.collectionIds) {
      if (!collections.has(id)) missingCollections.push(id);
    }
    if (missingCollections.length > 0) {
      await runBatched(missingCollections, async id => {
        const local = localById.get(id);
        if (!local && typeof figma.variables.getVariableCollectionByIdAsync !== "function") {
          throw new Error(`Native fast read: native collection read API unavailable: ${id}`);
        }
        const collection = local || await figma.variables.getVariableCollectionByIdAsync(id);
        if (!collection || !Array.isArray(collection.modes) || !collection.defaultModeId || !Array.isArray(collection.variableIds)) {
          throw new Error(`Native fast read: native collection unavailable: ${id}`);
        }
        collections.set(id, {
          id,
          name: collection.name,
          modes: fastClone(collection.modes),
          defaultModeId: collection.defaultModeId,
          variableIds: [...collection.variableIds],
        });
        for (let i = 0; i < collection.variableIds.length; i++) {
          state.variableIds.add(collection.variableIds[i]);
        }
      }, concurrency);
    }

    const missingVariables = [];
    for (const id of state.variableIds) {
      if (!variables.has(id)) missingVariables.push(id);
    }
    if (missingVariables.length > 0) {
      await runBatched(missingVariables, async id => {
        if (typeof figma.variables.getVariableByIdAsync !== "function") {
          throw new Error(`Native fast read: native variable read API unavailable: ${id}`);
        }
        const variable = await figma.variables.getVariableByIdAsync(id);
        if (!variable || !variable.valuesByMode || !variable.variableCollectionId) {
          throw new Error(`Native fast read: native variable unavailable: ${id}`);
        }
        const valuesByMode = fastClone(variable.valuesByMode);
        variables.set(id, {
          id: variable.id,
          name: variable.name,
          resolvedType: variable.resolvedType,
          variableCollectionId: variable.variableCollectionId,
          valuesByMode,
          ...(Array.isArray(variable.scopes) ? {scopes: fastClone(variable.scopes)} : {}),
          ...(variable.codeSyntax && typeof variable.codeSyntax === "object" ? {codeSyntax: fastClone(variable.codeSyntax)} : {}),
          ...(typeof variable.hiddenFromPublishing === "boolean" ? {hiddenFromPublishing: variable.hiddenFromPublishing} : {}),
        });
        state.collectionIds.add(variable.variableCollectionId);
        collectAliases(valuesByMode, state.variableIds);
      }, concurrency);
    }

    let more = false;
    for (const id of state.collectionIds) {
      if (!collections.has(id)) { more = true; break; }
    }
    if (!more) {
      for (const id of state.variableIds) {
        if (!variables.has(id)) { more = true; break; }
      }
    }
    if (!more) break;
  }

  return {
    collectionIds: [...collections.keys()],
    collections: [...collections.values()],
    variables: [...variables.values()],
    styles,
    rasterImages,
  };
}

async function collectLocalDocumentInventory(figma) {
  const styles = [];
  const styleGetters = [
    ["getLocalPaintStylesAsync", "PAINT"],
    ["getLocalTextStylesAsync", "TEXT"],
    ["getLocalEffectStylesAsync", "EFFECT"],
    ["getLocalGridStylesAsync", "GRID"],
  ];
  for (const [fnName, styleType] of styleGetters) {
    if (typeof figma?.[fnName] !== "function") continue;
    try {
      const items = await figma[fnName]();
      if (!Array.isArray(items)) continue;
      for (const item of items) {
        if (item && typeof item.id === "string") {
          styles.push({id: item.id, type: item.type || styleType, name: item.name || ""});
        }
      }
    } catch (_) {
      // Optional local inventory API may be unavailable in restricted contexts.
    }
  }
  const collections = [];
  if (typeof figma?.variables?.getLocalVariableCollectionsAsync === "function") {
    try {
      const items = await figma.variables.getLocalVariableCollectionsAsync();
      if (Array.isArray(items)) {
        for (const col of items) {
          if (col && typeof col.id === "string") {
            collections.push({
              id: col.id,
              name: col.name || "",
              modeCount: Array.isArray(col.modes) ? col.modes.length : 0,
              variableIds: Array.isArray(col.variableIds) ? [...col.variableIds] : [],
            });
          }
        }
      }
    } catch (_) {}
  }
  const variables = [];
  if (typeof figma?.variables?.getLocalVariablesAsync === "function") {
    try {
      const items = await figma.variables.getLocalVariablesAsync();
      if (Array.isArray(items)) {
        for (const v of items) {
          if (v && typeof v.id === "string") {
            variables.push({
              id: v.id,
              name: v.name || "",
              resolvedType: v.resolvedType || null,
              variableCollectionId: v.variableCollectionId || null,
            });
          }
        }
      }
    } catch (_) {}
  }
  return {styles, collections, variables};
}

async function readFastPage(figma, page, options = {}) {
  if (nativeFastReadSessionSnapshot() !== null) {
    throw new Error("Native fast read must not serve a stored snapshot");
  }
  if (!page?.id || typeof page.loadAsync !== "function") {
    throw new Error("Native fast read: selected page required");
  }
  await page.loadAsync();

  const state = {
    gettersCalled: 0,
    styleIds: new Set(),
    variableIds: new Set(),
    collectionIds: new Set(),
    instanceTasks: [],
    rasterHashes: new Set(),
    unavailableFields: [],
  };
  const rows = [];

  function walk(node, parentId, ancestors) {
    const {semanticKey, ownEntry} = resolveSemanticKeyFromAncestors(node, ancestors);
    rows.push(readSingleNode(node, parentId, semanticKey, fieldsForNodeType(node.type), state, options));
    const children = node.children;
    if (!children || !children.length) return;
    const baseAncestors = ownEntry ? [...ancestors, {...ownEntry, pathStr: ""}] : ancestors;
    for (let i = 0; i < children.length; i++) {
      let nextAncestors = EMPTY_ANCESTORS;
      if (baseAncestors.length > 0) {
        nextAncestors = new Array(baseAncestors.length);
        const suffix = String(i);
        for (let a = 0; a < baseAncestors.length; a++) {
          const entry = baseAncestors[a];
          nextAncestors[a] = {
            id: entry.id,
            key: entry.key,
            map: entry.map,
            ambiguous: entry.ambiguous,
            pathStr: entry.pathStr ? entry.pathStr + "," + suffix : suffix,
          };
        }
      }
      walk(children[i], node.id, nextAncestors);
    }
  }

  walk(page, page.parent?.id || null, EMPTY_ANCESTORS);
  const deps = await resolveDependencies(figma, page, state, options);
  const includeInventory = options?.includeLocalInventory !== false;
  const documentInventory = includeInventory ? await collectLocalDocumentInventory(figma) : undefined;

  return {
    schema: FAST_READ_SCHEMA,
    pageId: page.id,
    selectedPageIds: [page.id],
    flowStartingPoints: Array.isArray(rows[0]?.flowStartingPoints) ? rows[0].flowStartingPoints : [],
    collectionIds: deps.collectionIds,
    collections: deps.collections,
    variables: deps.variables,
    nodes: rows,
    styles: deps.styles,
    ...(documentInventory !== undefined ? {document_inventory: documentInventory} : {}),
    unavailableFields: state.unavailableFields,
    rasterImages: deps.rasterImages,
    stats: {
      nodesRead: rows.length,
      gettersCalled: state.gettersCalled,
      mode: "full-fast",
    },
  };
}

function belongsToPage(node, page) {
  if (!node || node.removed) return false;
  if (node === page) return true;
  let owner = node.parent;
  while (owner && owner.type !== "PAGE") owner = owner.parent;
  return owner?.id === page.id;
}

async function readFastDelta(figma, page, request) {
  if (nativeFastReadSessionSnapshot() !== null) {
    throw new Error("Native fast read must not serve a stored snapshot");
  }
  const fail = message => { throw new Error(`Native fast read: ${message}`); };
  if (!page?.id || typeof page.loadAsync !== "function") fail("selected page required");
  if (!request || typeof request !== "object") fail("delta request required");
  if (!Array.isArray(request.nodeIds) || !request.nodeIds.length
      || request.nodeIds.some(id => typeof id !== "string" || !id)
      || new Set(request.nodeIds).size !== request.nodeIds.length) {
    fail("unique non-empty nodeIds required");
  }
  if (request.fields !== undefined) {
    if (!Array.isArray(request.fields) || !request.fields.length
        || request.fields.some(field => typeof field !== "string" || !field)
        || new Set(request.fields).size !== request.fields.length) {
      fail("unique non-empty fields required");
    }
  }
  await page.loadAsync();

  const concurrency = request.concurrency || DEFAULT_CONCURRENCY;
  const includeDependencies = request.includeDependencies !== false;
  let resolved;
  if (typeof figma?.getNodeByIdAsync === "function") {
    resolved = await runBatched(
      request.nodeIds,
      id => id === page.id ? Promise.resolve(page) : figma.getNodeByIdAsync(id),
      concurrency,
    );
  } else {
    const byId = new Map([[page.id, page]]);
    const stack = [...(page.children || [])];
    while (stack.length) {
      const item = stack.pop();
      byId.set(item.id, item);
      if (item.children?.length) {
        for (let i = 0; i < item.children.length; i++) stack.push(item.children[i]);
      }
    }
    resolved = request.nodeIds.map(id => byId.get(id) || null);
  }

  const state = {
    gettersCalled: 0,
    styleIds: new Set(),
    variableIds: new Set(),
    collectionIds: new Set(),
    instanceTasks: [],
    rasterHashes: new Set(),
    unavailableFields: [],
  };
  const rows = [];
  const missingNodeIds = [];

  for (let i = 0; i < request.nodeIds.length; i++) {
    const id = request.nodeIds[i];
    const node = resolved[i];
    if (!node || node.id !== id || !belongsToPage(node, page)) {
      missingNodeIds.push(id);
      continue;
    }
    const fields = request.fields || fieldsForNodeType(node.type);
    const semanticKey = resolveSemanticKeyFallback(node);
    rows.push(readSingleNode(node, node.parent?.id || null, semanticKey, fields, state, {
      includeTextDetails: request.fields === undefined,
      includeComponentDetails: includeDependencies,
      includeRaster: includeDependencies,
    }));
  }

  let deps = {collectionIds: [], collections: [], variables: [], styles: [], rasterImages: Object.create(null)};
  if (includeDependencies) {
    deps = await resolveDependencies(figma, page, state, {concurrency, resolvePageCollections: false});
  }

  return {
    schema: FAST_DELTA_SCHEMA,
    pageId: page.id,
    nodeIds: [...request.nodeIds],
    missingNodeIds,
    collectionIds: deps.collectionIds,
    collections: deps.collections,
    variables: deps.variables,
    nodes: rows,
    styles: deps.styles,
    unavailableFields: state.unavailableFields,
    rasterImages: deps.rasterImages,
    stats: {
      nodesRead: rows.length,
      gettersCalled: state.gettersCalled,
      mode: "delta",
    },
  };
}

if (typeof module !== "undefined") {
  module.exports = {
    FAST_READ_SCHEMA,
    FAST_DELTA_SCHEMA,
    NODE_TYPE_FIELDS,
    fastClone,
    runBatched,
    fieldsForNodeType,
    nativeFastReadSessionSnapshot,
    readFastPage,
    readFastDelta,
  };
}
