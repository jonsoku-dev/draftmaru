/* native appearance: begin starterCta */
const STARTER_CTA = {
  "frameKey": "little-hands/booking-cta/starter-frame",
  "componentId": "button.bookingCTA",
  "mainKey": "bookingCTA",
  "instanceKeys": [
    "reserve-preview",
    "reserve-login"
  ],
  "semanticToken": "color.action.primary",
  "namespace": "little-hands",
  "seedCollection": "Little Hands · CTA SSOT seed",
  "seedVariable": "starter/little-hands/booking-cta-seed",
  "mainLabel": "예약하기",
  "canvasGap": 96,
  "width": 128,
  "height": 48,
  "paddingX": 22,
  "paddingY": 11,
  "gap": 8,
  "radius": 0,
  "labelSize": 14,
  "framePadding": 20,
  "frameGap": 16,
  "canonicalVariableName": "ssot/little-hands/color/action/primary",
  "familyIds": [
    "field",
    "input",
    "checkbox",
    "radio",
    "table-row",
    "table-cell"
  ]
};
/* native appearance: end starterCta */
/* Idempotently provisions graph-keyed native components under an existing page. */
const NATIVE_PROVISION_SCHEMA = 'figma-flow-starter-cta-provision-v1';
const NATIVE_PROVISION_OWNER = 'figmaFlowStarterCtaProvision';
const NATIVE_PROVISION_FRAME = {width: 420, height: 280};
const NATIVE_FAMILY_PROVISION_SCHEMA = 'figma-flow-component-families-provision-v1';
const NATIVE_FAMILY_CONTRACT_SCHEMA = 'figma-flow-semantic-family-contract-v1';
const NATIVE_ALLOWED_FAMILIES = new Set(STARTER_CTA.familyIds);
const nativeProvisionClone = value => typeof nativeCloneJson === 'function' ? nativeCloneJson(value) : JSON.parse(JSON.stringify(value));

function nativeFamilyProvisionValidate(plan) {
  const p = plan.provision;
  const c = p?.contract;
  if (!p || p.schema !== NATIVE_FAMILY_PROVISION_SCHEMA ||
      'source_graph_path' in p || 'design_source_path' in p || 'readback_path' in p ||
      !/^[a-f0-9]{64}$/.test(p.graph_sha256 || '') || !/^[a-f0-9]{64}$/.test(p.readback_sha256 || '') ||
      ('design_source_sha256' in p && !/^[a-f0-9]{64}$/.test(p.design_source_sha256 || '')) ||
      typeof p.owner_key !== 'string' || !/^[A-Za-z][A-Za-z0-9._:-]{0,119}$/.test(p.owner_key) ||
      p.frame_key !== p.owner_key + '/workbench' || !Array.isArray(p.page_roots) ||
      !p.position || !Number.isFinite(p.position.x) || !Number.isFinite(p.position.y) ||
      !p.workbench_bounds || !Number.isFinite(p.workbench_bounds.width) || p.workbench_bounds.width <= 0 ||
      !Number.isFinite(p.workbench_bounds.height) || p.workbench_bounds.height <= 0 ||
      !c || c.schema !== NATIVE_FAMILY_CONTRACT_SCHEMA || c.version !== 1 || c.mode !== 'additive-family-workbench' ||
      c.ownerKey !== p.owner_key || c.workbench?.frameKey !== p.frame_key ||
      !Number.isFinite(c.workbench?.position?.x) || !Number.isFinite(c.workbench?.position?.y) ||
      !Array.isArray(c.componentSets) || c.componentSets.length < 1 || c.componentSets.length > NATIVE_ALLOWED_FAMILIES.size ||
      c.componentSets.some(cs => !cs || !NATIVE_ALLOWED_FAMILIES.has(cs.family)) ||
      !Array.isArray(c.instances) || c.instances.length < 1)
    throw Error('Invalid or stale NF-01 component families provision plan');
}

function nativeProvisionValidate(plan) {
  if (plan.provision?.schema === NATIVE_FAMILY_PROVISION_SCHEMA) {
    nativeFamilyProvisionValidate(plan);
    return;
  }
  const p = plan.provision;
  if (!p || p.schema !== NATIVE_PROVISION_SCHEMA || !/^[a-f0-9]{64}$/.test(p.graph_sha256) ||
      p.frame_key !== STARTER_CTA.frameKey || p.main_key !== STARTER_CTA.mainKey ||
      JSON.stringify(p.instance_keys) !== JSON.stringify(STARTER_CTA.instanceKeys) ||
      p.seed_collection_name !== STARTER_CTA.seedCollection || p.seed_variable_name !== STARTER_CTA.seedVariable ||
      p.canonical_variable_name !== STARTER_CTA.canonicalVariableName ||
      !Array.isArray(p.page_roots) || !p.position || !Number.isFinite(p.position.x) || !Number.isFinite(p.position.y))
    throw Error('Invalid or stale Starter CTA provision plan');
}

function nativeProvisionSemantic(node) {
  return node.getPluginData('semanticKey') || null;
}

function nativeProvisionRows(page) {
  return page.children.map(node => {
    const box = node.absoluteBoundingBox;
    if (!box || !['x', 'y', 'width', 'height'].every(key => Number.isFinite(box[key])))
      throw Error('Existing page sibling bounds unavailable');
    return {id: node.id, type: node.type, name: node.name, semanticKey: nativeProvisionSemantic(node),
      x: node.x, y: node.y, width: node.width, height: node.height,
      absoluteBoundingBox: {x: box.x, y: box.y, width: box.width, height: box.height}};
  }).sort((a, b) => a.id.localeCompare(b.id));
}

function nativeProvisionOverlap(a, b) {
  return a.x < b.x + b.width && b.x < a.x + a.width && a.y < b.y + b.height && b.y < a.y + a.height;
}

function nativeProvisionPagePreflight(page, plan, existingFrame) {
  const provision = plan.provision;
  const current = nativeProvisionRows(page);
  const currentById = new Map(current.map(row => [row.id, row]));
  for (const expected of provision.page_roots) {
    const actual = currentById.get(expected.id);
    if (!actual || !nativeEditEqual(actual, expected)) throw Error('An admitted page sibling changed after preparation');
  }
  const admitted = new Set(provision.page_roots.map(row => row.id));
  const additions = current.filter(row => row.id !== existingFrame?.id && !admitted.has(row.id));
  const workbench = {...provision.position, ...NATIVE_PROVISION_FRAME};
  if (additions.some(row => nativeProvisionOverlap(row.absoluteBoundingBox, workbench)))
    throw Error('A new page sibling overlaps the admitted CTA workbench location');
  return current;
}

async function nativeProvisionMatches(figma, page, plan, frame, labelUpdates) {
  const p = plan.provision;
  const rows = [page, ...page.findAll(() => true)];
  const keyed = key => rows.filter(node => nativeProvisionSemantic(node) === key);
  const exact = (key, type, parent) => {
    const matches = keyed(key);
    if (matches.length !== 1 || matches[0].type !== type || matches[0].parent !== parent)
      throw Error('Missing, ambiguous, or misplaced native semantic target: ' + key);
    return matches[0];
  };
  if (frame.type !== 'FRAME' || frame.parent !== page || nativeProvisionSemantic(frame) !== p.frame_key)
    throw Error('Owned CTA workbench frame is not on the pinned existing page');
  const marker = JSON.parse(frame.getPluginData(NATIVE_PROVISION_OWNER) || 'null');
  if (!marker || marker.schema !== NATIVE_PROVISION_SCHEMA || marker.page_id !== plan.page_id ||
      marker.frame_key !== p.frame_key || marker.main_key !== p.main_key ||
      JSON.stringify(marker.instance_keys) !== JSON.stringify(p.instance_keys))
    throw Error('CTA workbench ownership marker is missing or belongs to another task');
  if (frame.layoutMode !== 'VERTICAL' || frame.clipsContent !== false || frame.visible === false ||
      frame.width !== NATIVE_PROVISION_FRAME.width || frame.height !== NATIVE_PROVISION_FRAME.height ||
      frame.x !== p.position.x || frame.y !== p.position.y)
    throw Error('Owned CTA workbench frame geometry changed');
  const main = exact(p.main_key, 'COMPONENT', frame);
  if (main.remote === true || main.layoutMode !== 'HORIZONTAL' || main.height !== 48 || main.cornerRadius !== 0 ||
      !Array.isArray(main.fills) || main.fills.length !== 1 || main.fills[0].type !== 'SOLID' ||
      main.fills[0].opacity !== 1 || !nativeEditEqual(main.fills[0].color, p.background_color))
    throw Error('CTA main does not match its declared native component contract');
  const binding = main.fills[0].boundVariables?.color;
  if (!binding || binding.type !== 'VARIABLE_ALIAS' || !binding.id) throw Error('CTA main fill must be bound to an actual local seed or graph color variable');
  const variable = await figma.variables.getVariableByIdAsync(binding.id);
  const collection = variable && await figma.variables.getVariableCollectionByIdAsync(variable.variableCollectionId);
  const owner = collection && JSON.parse(collection.getPluginData('bloomSemanticTokens') || 'null');
  if (!variable || variable.remote || variable.resolvedType !== 'COLOR' ||
      ![p.seed_variable_name, p.canonical_variable_name].includes(variable.name) || collection?.name !== p.seed_collection_name ||
      owner?.pageId !== page.id || owner?.collectionId !== collection.id)
    throw Error('CTA fill variable must belong to the owned page-scoped seed collection');
  const labels = main.findAll(node => node.type === 'TEXT');
  if (labels.length !== 1) throw Error('CTA main requires one actual text child');
  const label = labels[0];
  if (label.characters !== p.labels.main || label.fontName?.family !== 'Hahmlet' || label.fontName?.style !== 'Bold' ||
      label.fontSize !== 14 || !Array.isArray(label.fills) || label.fills.length !== 1 ||
      !nativeEditEqual(label.fills[0].color, p.text_color))
    throw Error('CTA main label differs from the pinned copy or text style');
  const instances = [];
  for (const key of p.instance_keys) {
    const instance = exact(key, 'INSTANCE', frame);
    if ((await instance.getMainComponentAsync())?.id !== main.id)
      throw Error('CTA instance points to a different local main: ' + key);
    const instanceLabel = instance.findOne(node => node.type === 'TEXT');
    if (!instanceLabel) throw Error('CTA instance label missing: ' + key);
    if (instanceLabel.characters !== p.labels[key]) {
      // The first workbench wrote the main's placeholder to both instance labels.
      // Only migrate that exact authored value. Other overrides require review.
      if (!labelUpdates || !p.label_source_sha256 || instanceLabel.characters !== '예약하기')
        throw Error('CTA instance override changed: ' + key);
      labelUpdates.push({key, node: instanceLabel, before: instanceLabel.characters, after: p.labels[key]});
    }
    instances.push({key, id: instance.id, main_component_id: main.id, label: instanceLabel.characters});
  }
  return {frame_id: frame.id, main_id: main.id, instances};
}

function nativeFamilyPagePreflight(page, plan, existingFrame) {
  const p = plan.provision;
  const current = nativeProvisionRows(page);
  const currentById = new Map(current.map(row => [row.id, row]));
  for (const expected of p.page_roots) {
    const actual = currentById.get(expected.id);
    if (!actual || !nativeEditEqual(actual, expected)) throw Error('An admitted page sibling changed after preparation');
  }
  const admitted = new Set(p.page_roots.map(row => row.id));
  const additions = current.filter(row => row.id !== existingFrame?.id && !admitted.has(row.id));
  const wbBox = existingFrame
    ? existingFrame.absoluteBoundingBox
    : {x: p.position.x, y: p.position.y, width: p.workbench_bounds.width, height: p.workbench_bounds.height};
  if (additions.some(row => nativeProvisionOverlap(row.absoluteBoundingBox, wbBox)))
    throw Error('A new page sibling overlaps the admitted component families workbench location');
  return current;
}

function nativeFamilyCollisionCheck(page, contract, existingFrame) {
  const ownedIds = existingFrame
    ? new Set([existingFrame.id, ...existingFrame.findAll(() => true).map(node => node.id)])
    : new Set();
  const reserved = nativeFamilyReservedKeys(contract);
  const ownerPrefix = contract.ownerKey + '/';
  const compOwnerPrefix = 'component.' + ownerPrefix;
  for (const node of page.findAll(() => true)) {
    if (ownedIds.has(node.id)) continue;
    const sk = nativeProvisionSemantic(node);
    if (sk && (reserved.has(sk) || sk.startsWith(ownerPrefix) || sk.startsWith(compOwnerPrefix)))
      throw Error('Component family key collision outside the owned workbench: ' + sk);
  }
}

function nativeFamilyEnrichDiscovery(page, readback, familyPayload) {
  if (!readback || !Array.isArray(readback.nodes)) return;
  const nodeById = new Map(page.findAll(() => true).map(node => [node.id, node]));
  const mappingsByOwner = new Map();
  for (const cs of familyPayload?.componentSets || []) {
    if (!cs || !Array.isArray(cs.propertyMappings)) continue;
    const keyMap = {};
    for (const m of cs.propertyMappings) {
      if (m && typeof m.id === 'string' && typeof m.actualKey === 'string') keyMap[m.id] = m.actualKey;
    }
    if (Object.keys(keyMap).length) {
      if (cs.id) mappingsByOwner.set(cs.id, keyMap);
      if (cs.key) mappingsByOwner.set(cs.key, keyMap);
      if (cs.key) mappingsByOwner.set('component.' + cs.key, keyMap);
    }
  }
  for (const row of readback.nodes) {
    if (row.type !== 'COMPONENT_SET' && !(row.type === 'COMPONENT' && !row.componentSetId)) continue;
    const liveNode = nodeById.get(row.id);
    let parsedMeta = null;
    const rawMeta = liveNode?.getPluginData?.('figmaFlow') || '';
    if (rawMeta) {
      try { parsedMeta = JSON.parse(rawMeta); } catch (_) { parsedMeta = null; }
    }
    const declaredKeys =
      (parsedMeta && typeof parsedMeta.declared_property_keys === 'object' && parsedMeta.declared_property_keys) ||
      mappingsByOwner.get(row.id) ||
      (row.semanticKey ? mappingsByOwner.get(row.semanticKey) : null) ||
      null;
    if (declaredKeys && Object.keys(declaredKeys).length) {
      row.declared_metadata = {
        ...(parsedMeta && typeof parsedMeta === 'object' ? parsedMeta : {}),
        declared_property_keys: nativeProvisionClone(declaredKeys),
      };
    }
  }
}

function nativeFamilyReservedKeys(contract) {
  const reserved = new Set([
    contract.workbench.frameKey,
    contract.workbench.libraryKey,
    contract.workbench.instancesFrameKey,
  ]);
  for (const cs of contract.componentSets) {
    reserved.add(cs.id);
    reserved.add('component.' + cs.id);
    for (const v of cs.variants || []) {
      reserved.add(v.key);
      reserved.add('component.' + v.key);
    }
  }
  for (const inst of contract.instances) reserved.add(inst.key);
  return reserved;
}

function nativeFamilyObservePostFailure(figma, page, plan, contract) {
  try {
    if (figma?.fileKey !== plan.file_key || figma?.currentPage?.id !== plan.page_id || page?.id !== plan.page_id) {
      return {
        inspectable: false,
        workbench_present: null,
        workbench_frame_ids: [],
        residual_owned_node_count: null,
        page_roots_unchanged: null,
      };
    }
    const reserved = nativeFamilyReservedKeys(contract);
    const ownerPrefix = contract.ownerKey + '/';
    const compOwnerPrefix = 'component.' + ownerPrefix;
    const workbenchFrames = [];
    let residualCount = 0;
    for (const node of page.findAll(() => true)) {
      const sk = nativeProvisionSemantic(node);
      let wbMarker = null;
      const rawWb = node.getPluginData?.('figmaFlowFamilyWorkbench') || '';
      if (rawWb) {
        try { wbMarker = JSON.parse(rawWb); } catch (_) { wbMarker = { ownerKey: contract.ownerKey }; }
      }
      let instMarker = null;
      const rawInst = node.getPluginData?.('figmaFlowFamilyInstance') || '';
      if (rawInst) {
        try { instMarker = JSON.parse(rawInst); } catch (_) { instMarker = { key: ownerPrefix }; }
      }
      const isWb = sk === contract.workbench.frameKey || wbMarker?.ownerKey === contract.ownerKey;
      if (isWb) workbenchFrames.push(node.id);
      const isOwned = isWb ||
        Boolean(sk && (reserved.has(sk) || sk.startsWith(ownerPrefix) || sk.startsWith(compOwnerPrefix))) ||
        Boolean(instMarker?.key && String(instMarker.key).startsWith(ownerPrefix));
      if (isOwned) residualCount += 1;
    }
    const wbIdSet = new Set(workbenchFrames);
    const nonWbRoots = nativeProvisionRows(page).filter(row => !wbIdSet.has(row.id));
    const expectedRoots = plan.provision.page_roots;
    const pageRootsUnchanged = nonWbRoots.length === expectedRoots.length &&
      expectedRoots.every((expected, idx) => nativeEditEqual(nonWbRoots[idx], expected));
    return {
      inspectable: true,
      workbench_present: workbenchFrames.length > 0,
      workbench_frame_ids: workbenchFrames,
      residual_owned_node_count: residualCount,
      page_roots_unchanged: pageRootsUnchanged,
    };
  } catch (_) {
    return {
      inspectable: false,
      workbench_present: null,
      workbench_frame_ids: [],
      residual_owned_node_count: null,
      page_roots_unchanged: null,
    };
  }
}

function nativeFamilyAttachFailureReceipt(error, figma, page, plan, contract, state) {
  const messageText = String(error?.message || error);
  const existingCoreConflicts = Array.isArray(error?.rollback_conflicts) ? [...error.rollback_conflicts] : [];
  const internalRollbackIncomplete = /rollback incomplete/i.test(messageText) || existingCoreConflicts.length > 0;
  const obs = nativeFamilyObservePostFailure(figma, page, plan, contract);

  let mutationState;
  let status;
  let applied;
  const conflicts = [...existingCoreConflicts];

  if (!state.coreStarted) {
    mutationState = 'none';
    status = 'failed';
    applied = false;
  } else if (!obs.inspectable) {
    mutationState = 'unknown';
    status = 'unknown';
    applied = null;
    conflicts.push({
      kind: 'post-failure-uninspectable',
      owner_key: contract.ownerKey,
      reason: 'Post-failure page state could not be verified in scope; wrapper skipped duplicate compensation',
    });
  } else if (state.coreCompleted) {
    mutationState = state.applyResult?.status === 'unchanged' && obs.page_roots_unchanged ? 'unknown' : 'partial';
    status = mutationState;
    applied = null;
    conflicts.push({
      kind: 'post-apply-readback-failed',
      owner_key: contract.ownerKey,
      core_status: state.applyResult?.status || null,
      workbench_present: obs.workbench_present,
      residual_owned_node_count: obs.residual_owned_node_count,
      reason: 'Core semantic apply returned before post-apply readback failed; wrapper skipped compensation and retained tree',
    });
  } else if (state.existingFrame) {
    mutationState = internalRollbackIncomplete ? 'partial' : 'unknown';
    status = mutationState;
    applied = null;
    conflicts.push({
      kind: internalRollbackIncomplete ? 'internal-rollback-incomplete' : 'repeat-apply-outcome-uncertain',
      owner_key: contract.ownerKey,
      workbench_present: obs.workbench_present,
      residual_owned_node_count: obs.residual_owned_node_count,
      reason: internalRollbackIncomplete
        ? 'Core semantic runtime reported incomplete internal rollback on existing workbench; wrapper skipped duplicate compensation'
        : 'Core semantic runtime failed during repeat apply on existing workbench; wrapper skipped duplicate compensation',
    });
  } else if (obs.residual_owned_node_count > 0 || !obs.page_roots_unchanged) {
    mutationState = 'partial';
    status = 'partial';
    applied = null;
    conflicts.push({
      kind: 'partial-owned-nodes-retained',
      owner_key: contract.ownerKey,
      workbench_present: obs.workbench_present,
      residual_owned_node_count: obs.residual_owned_node_count,
      page_roots_unchanged: obs.page_roots_unchanged,
      internal_rollback_incomplete: internalRollbackIncomplete,
      reason: 'Residual owned nodes or page root drift observed after core semantic apply failure; wrapper skipped duplicate compensation',
    });
  } else if (internalRollbackIncomplete) {
    mutationState = 'unknown';
    status = 'unknown';
    applied = null;
    conflicts.push({
      kind: 'internal-rollback-incomplete',
      owner_key: contract.ownerKey,
      workbench_present: false,
      residual_owned_node_count: 0,
      page_roots_unchanged: true,
      reason: 'Core semantic runtime reported incomplete internal rollback; wrapper skipped duplicate compensation and classified state as unknown',
    });
  } else {
    mutationState = 'rolled-back';
    status = 'rolled-back';
    applied = false;
  }

  error.rollback_conflicts = conflicts;
  error.readback = {
    schema: 'figma-flow-native-edit-receipt-v1',
    status,
    mutation_state: mutationState,
    fileKey: figma?.fileKey || null,
    pageId: figma?.currentPage?.id || null,
    error: messageText,
    rollback_conflicts: conflicts,
    native_edit: {
      plan_sha256: NATIVE_EDIT_SHA256,
      operation: 'apply',
      applied,
      mutation_state: mutationState,
      wrapper_compensated: false,
      core_started: state.coreStarted,
      core_completed: state.coreCompleted,
      internal_rollback_incomplete: internalRollbackIncomplete,
      observed_post_failure: obs,
    },
  };
  return error;
}

async function nativeFamilyProvisionRun(figma, plan, operation = 'apply') {
  nativeEditValidatePlan(plan);
  nativeFamilyProvisionValidate(plan);
  nativeEditScope(figma, plan);
  const page = await figma.getNodeByIdAsync(plan.page_id);
  if (!page || page.type !== 'PAGE') throw Error('Pinned existing Figma page is unavailable');
  await page.loadAsync();
  nativeEditScope(figma, plan);
  const contract = nativeProvisionClone(plan.provision.contract);
  const foundFrames = page.findAll(node => nativeProvisionSemantic(node) === contract.workbench.frameKey);
  if (foundFrames.length > 1) throw Error('Duplicate component families workbench ownership key');
  const existingFrame = foundFrames[0] || null;
  if (existingFrame && existingFrame.parent !== page)
    throw Error('Owned component families workbench frame is not on the pinned existing page');
  nativeFamilyPagePreflight(page, plan, existingFrame);
  nativeFamilyCollisionCheck(page, contract, existingFrame);

  if (operation === 'read') {
    if (typeof readSemanticComponentFamilies !== 'function')
      throw Error('Core readSemanticComponentFamilies helper is unavailable');
    const familyReadback = await readSemanticComponentFamilies(figma, page, contract);
    nativeEditScope(figma, plan);
    const readback = await nativeEditDiscovery(figma, plan);
    nativeFamilyEnrichDiscovery(page, readback, familyReadback);
    return {
      ...readback,
      component_families: familyReadback,
      native_edit: {
        plan_sha256: NATIVE_EDIT_SHA256,
        applied: false,
        operation: 'read',
        provision: familyReadback,
      },
    };
  }
  if (operation !== 'apply') throw Error('Unsupported native provision operation');
  if (typeof ensureSemanticComponents !== 'function')
    throw Error('Core ensureSemanticComponents helper is unavailable');

  const execState = {
    existingFrame,
    coreStarted: false,
    coreCompleted: false,
    applyResult: null,
  };
  try {
    execState.coreStarted = true;
    const applyResult = await ensureSemanticComponents(figma, page, contract);
    execState.coreCompleted = true;
    execState.applyResult = applyResult;

    nativeEditScope(figma, plan);
    const actualFrames = page.findAll(node => nativeProvisionSemantic(node) === contract.workbench.frameKey);
    if (actualFrames.length !== 1 || actualFrames[0].parent !== page)
      throw Error('Component families workbench postcondition failed; created nodes were retained for review');

    const familyReadback = typeof readSemanticComponentFamilies === 'function'
      ? await readSemanticComponentFamilies(figma, page, contract)
      : null;
    if (familyReadback && familyReadback.status !== 'present')
      throw Error('Component families live getter verification reported absent workbench');
    nativeEditScope(figma, plan);
    const readback = await nativeEditDiscovery(figma, plan);
    nativeFamilyEnrichDiscovery(page, readback, familyReadback || applyResult);
    const idempotent = applyResult?.status === 'unchanged';
    const changed = idempotent
      ? 0
      : (typeof applyResult?.changed === 'number'
        ? applyResult.changed
        : (applyResult?.componentSets?.length || 0) + (applyResult?.instances?.length || 0));
    return {
      ...readback,
      component_families: familyReadback || applyResult,
      native_edit: {
        plan_sha256: NATIVE_EDIT_SHA256,
        applied: true,
        operation: 'apply',
        changed,
        idempotent,
        provision: applyResult,
      },
    };
  } catch (error) {
    // Never perform duplicate wrapper compensation: ensureSemanticComponents owns internal rollback.
    throw nativeFamilyAttachFailureReceipt(error, figma, page, plan, contract, execState);
  }
}

async function nativeProvisionRun(figma, plan, operation = 'apply') {
  if (plan.provision?.schema === NATIVE_FAMILY_PROVISION_SCHEMA) {
    return nativeFamilyProvisionRun(figma, plan, operation);
  }
  nativeEditValidatePlan(plan);
  nativeProvisionValidate(plan);
  nativeEditScope(figma, plan);
  const page = await figma.getNodeByIdAsync(plan.page_id);
  if (!page || page.type !== 'PAGE') throw Error('Pinned existing Figma page is unavailable');
  await page.loadAsync();
  nativeEditScope(figma, plan);
  const foundFrame = page.findAll(node => nativeProvisionSemantic(node) === plan.provision.frame_key);
  if (foundFrame.length > 1) throw Error('Duplicate CTA workbench ownership key');
  const existingFrame = foundFrame[0] || null;
  nativeProvisionPagePreflight(page, plan, existingFrame);
  const keyed = [page, ...page.findAll(() => true)];
  for (const key of [plan.provision.main_key, ...plan.provision.instance_keys]) {
    const matches = keyed.filter(node => nativeProvisionSemantic(node) === key);
    const expectedParent = existingFrame;
    if (matches.length && (!existingFrame || matches.length !== 1 || matches[0].parent !== expectedParent))
      throw Error('CTA key collision outside the owned workbench: ' + key);
  }
  if (operation === 'read') {
    const readback = await nativeEditDiscovery(figma, plan);
    return {...readback, native_edit: {plan_sha256: NATIVE_EDIT_SHA256, applied: false, operation: 'read',
      provision: existingFrame ? await nativeProvisionMatches(figma, page, plan, existingFrame) : null}};
  }
  if (operation !== 'apply') throw Error('Unsupported native provision operation');
  if (existingFrame) {
    const updates = [], written = [];
    let provision = await nativeProvisionMatches(figma, page, plan, existingFrame, updates);
    try {
      if (updates.length) {
        await figma.loadFontAsync({family:'Hahmlet', style:'Bold'});
        nativeEditScope(figma, plan);
        for (const edit of updates) {
          if (edit.node.characters !== edit.before || edit.node.parent?.parent !== existingFrame)
            throw Error('CTA instance changed before label migration: ' + edit.key);
          edit.node.characters = edit.after;
          written.push(edit);
        }
        provision = await nativeProvisionMatches(figma, page, plan, existingFrame);
      }
      const readback = await nativeEditDiscovery(figma, plan);
      return {...readback, native_edit: {plan_sha256: NATIVE_EDIT_SHA256, applied: true, operation: 'apply',
        changed: written.length, provision, idempotent: written.length === 0}};
    } catch (error) {
      for (const edit of written.reverse()) {
        if (!edit.node.removed && edit.node.parent?.parent === existingFrame && edit.node.characters === edit.after)
          edit.node.characters = edit.before;
      }
      throw error;
    }
  }
  nativeProvisionPagePreflight(page, plan, null);
  const font = {family: 'Hahmlet', style: 'Bold'};
  await figma.loadFontAsync(font);
  nativeEditScope(figma, plan);
  nativeProvisionPagePreflight(page, plan, null);
  const cleanup = [];
  let createdCollection, createdSeed, createdFrame, createdMain, createdLabel;
  const createdInstances = [];
  try {
    createdCollection = figma.variables.createVariableCollection(plan.provision.seed_collection_name);
    cleanup.push(() => createdCollection.remove());
    createdSeed = figma.variables.createVariable(plan.provision.seed_variable_name, createdCollection, 'COLOR');
    cleanup.push(() => createdSeed.remove());
    createdSeed.setValueForMode(createdCollection.defaultModeId, {...plan.provision.background_color});
    createdCollection.setPluginData('bloomSemanticTokens', JSON.stringify({pageId: page.id,
      sourceHash: plan.provision.graph_sha256, collectionId: createdCollection.id}));

    createdFrame = figma.createFrame(); cleanup.push(() => createdFrame.remove());
    page.appendChild(createdFrame); createdFrame.name = 'Little Hands · Booking CTA round trip';
    createdFrame.x = plan.provision.position.x; createdFrame.y = plan.provision.position.y;
    createdFrame.resize(NATIVE_PROVISION_FRAME.width, NATIVE_PROVISION_FRAME.height);
    createdFrame.layoutMode = 'VERTICAL'; createdFrame.primaryAxisSizingMode = 'FIXED'; createdFrame.counterAxisSizingMode = 'FIXED';
    createdFrame.primaryAxisAlignItems = 'MIN'; createdFrame.counterAxisAlignItems = 'MIN'; createdFrame.itemSpacing = STARTER_CTA.frameGap;
    createdFrame.paddingTop = STARTER_CTA.framePadding; createdFrame.paddingRight = STARTER_CTA.framePadding; createdFrame.paddingBottom = STARTER_CTA.framePadding; createdFrame.paddingLeft = STARTER_CTA.framePadding;
    createdFrame.fills = []; createdFrame.clipsContent = false;
    createdFrame.setPluginData('semanticKey', plan.provision.frame_key);
    createdFrame.setPluginData(NATIVE_PROVISION_OWNER, JSON.stringify({schema: NATIVE_PROVISION_SCHEMA, page_id: plan.page_id,
      frame_key: plan.provision.frame_key, main_key: plan.provision.main_key, instance_keys: plan.provision.instance_keys,
      source_graph_sha256: plan.provision.graph_sha256, seed_variable_id: createdSeed.id,
      seed_collection_id: createdCollection.id}));

    createdMain = figma.createComponent(); cleanup.push(() => createdMain.remove()); createdFrame.appendChild(createdMain);
    createdMain.name = STARTER_CTA.mainKey + ' · local main'; createdMain.resize(STARTER_CTA.width, STARTER_CTA.height);
    createdMain.layoutMode = 'HORIZONTAL'; createdMain.primaryAxisSizingMode = 'AUTO'; createdMain.counterAxisSizingMode = 'FIXED';
    createdMain.primaryAxisAlignItems = 'CENTER'; createdMain.counterAxisAlignItems = 'CENTER';
    createdMain.paddingTop = STARTER_CTA.paddingY; createdMain.paddingBottom = STARTER_CTA.paddingY; createdMain.paddingLeft = STARTER_CTA.paddingX; createdMain.paddingRight = STARTER_CTA.paddingX; createdMain.itemSpacing = STARTER_CTA.gap;
    createdMain.cornerRadius = STARTER_CTA.radius;
    createdMain.fills = [figma.variables.setBoundVariableForPaint({type: 'SOLID', color: {...plan.provision.background_color}, opacity: 1}, 'color', createdSeed)];
    createdMain.setPluginData('semanticKey', plan.provision.main_key);
    createdLabel = figma.createText(); cleanup.push(() => createdLabel.remove()); createdMain.appendChild(createdLabel);
    createdLabel.name = STARTER_CTA.mainKey + ' label'; createdLabel.fontName = font; createdLabel.fontSize = STARTER_CTA.labelSize; createdLabel.characters = plan.provision.labels.main;
    createdLabel.fills = [{type: 'SOLID', color: {...plan.provision.text_color}, opacity: 1}];
    for (const key of plan.provision.instance_keys) {
      const instance = createdMain.createInstance(); cleanup.push(() => instance.remove()); createdFrame.appendChild(instance);
      createdInstances.push(instance);
      instance.name = key; instance.setPluginData('semanticKey', key);
      const instanceLabel = instance.findOne(node => node.type === 'TEXT');
      if (!instanceLabel) throw Error('Created CTA instance has no visible text override target');
      instanceLabel.characters = plan.provision.labels[key];
    }
  } catch (error) {
    for (const undo of cleanup.reverse()) try { undo(); } catch (_) {}
    throw error;
  }
  nativeEditScope(figma, plan);
  const actualFrame = page.findAll(node => nativeProvisionSemantic(node) === plan.provision.frame_key);
  if (actualFrame.length !== 1) throw Error('CTA workbench postcondition failed; created nodes were retained for review');
  try {
    const provision = await nativeProvisionMatches(figma, page, plan, actualFrame[0]);
    const readback = await nativeEditDiscovery(figma, plan);
    return {...readback, native_edit: {plan_sha256: NATIVE_EDIT_SHA256, applied: true, operation: 'apply',
      changed: 6, provision, idempotent: false}};
  } catch (error) {
    let safe = false;
    try {
      const marker = JSON.parse(createdFrame.getPluginData(NATIVE_PROVISION_OWNER) || 'null');
      const originalIds = new Set(plan.provision.page_roots.map(row => row.id));
      const currentRoots = nativeProvisionRows(page);
      const extras = currentRoots.filter(row => !originalIds.has(row.id));
      const expectedDirect = new Set([createdMain.id, ...createdInstances.map(node => node.id)]);
      const frameChildren = new Set(createdFrame.children.map(node => node.id));
      const mainChildren = new Set(createdMain.children.map(node => node.id));
      const seedStillSole = createdCollection.variableIds.length === 1 && createdCollection.variableIds[0] === createdSeed.id;
      safe = figma.fileKey === plan.file_key && figma.currentPage.id === plan.page_id && createdFrame.parent === page &&
        marker?.schema === NATIVE_PROVISION_SCHEMA && marker.page_id === plan.page_id && marker.frame_key === plan.provision.frame_key &&
        extras.length === 1 && extras[0].id === createdFrame.id && frameChildren.size === expectedDirect.size &&
        [...expectedDirect].every(id => frameChildren.has(id)) && mainChildren.size === 1 && mainChildren.has(createdLabel.id) && seedStillSole &&
        nativeProvisionSemantic(createdMain) === plan.provision.main_key &&
        plan.provision.instance_keys.every((key, index) => nativeProvisionSemantic(createdInstances[index]) === key);
      if (safe) await nativeProvisionMatches(figma, page, plan, createdFrame);
    } catch (_) { safe = false; }
    if (safe) {
      for (const undo of cleanup.reverse()) try { undo(); } catch (_) {}
      error.native_rollback = 'created CTA frame and seed collection removed after failed getter';
    } else {
      error.rollback_conflicts = ['Created CTA frame retained because exact ownership or unchanged children could not be confirmed'];
    }
    throw error;
  }
}
