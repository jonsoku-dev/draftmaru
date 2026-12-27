/* native appearance: begin familyIds */
const NATIVE_FAMILY_IDS = [
  "field",
  "input",
  "checkbox",
  "radio",
  "table-row",
  "table-cell"
];
/* native appearance: end familyIds */
/* Idempotently provisions graph-keyed native components under an existing page. */
const NATIVE_FAMILY_PROVISION_SCHEMA = 'draftmaru-component-families-provision-v1';
const NATIVE_FAMILY_CONTRACT_SCHEMA = 'draftmaru-semantic-family-contract-v1';
const NATIVE_ALLOWED_FAMILIES = new Set(NATIVE_FAMILY_IDS);
const nativeProvisionClone = nativeCloneJson;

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

function nativeFamilyPagePreflight(page, plan, existingFrame) {
  const {position, workbench_bounds, page_roots} = plan.provision;
  const workbench = existingFrame?.absoluteBoundingBox || {...position, width: workbench_bounds.width, height: workbench_bounds.height};
  const current = nativeProvisionRows(page);
  const currentById = new Map(current.map(row => [row.id, row]));
  for (const expected of page_roots) {
    const actual = currentById.get(expected.id);
    if (!actual || !nativeEditEqual(actual, expected)) throw Error('An admitted page sibling changed after preparation');
  }
  const admitted = new Set(page_roots.map(row => row.id));
  const additions = current.filter(row => row.id !== existingFrame?.id && !admitted.has(row.id));
  if (additions.some(row => nativeProvisionOverlap(row.absoluteBoundingBox, workbench)))
    throw Error('A new page sibling overlaps the admitted component families workbench location');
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
    const rawMeta = liveNode?.getPluginData?.('draftmaru') || '';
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
      const rawWb = node.getPluginData?.('draftmaruFamilyWorkbench') || '';
      if (rawWb) {
        try { wbMarker = JSON.parse(rawWb); } catch (_) { wbMarker = { ownerKey: contract.ownerKey }; }
      }
      let instMarker = null;
      const rawInst = node.getPluginData?.('draftmaruFamilyInstance') || '';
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
  const internalRollbackIncomplete = /rollback incomplete/i.test(messageText) || (!state.coreCompleted && existingCoreConflicts.length > 0);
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
    schema: 'draftmaru-native-edit-receipt-v1',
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
    // An update writes a few layers of the workbench. What it leaves alone belongs to the person.
    const before = existingFrame ? nativeLateTree(existingFrame) : [], touched = nativeLateChanges(before);
    const applyResult = await ensureSemanticComponents(figma, page, contract);
    execState.coreCompleted = true;
    execState.applyResult = applyResult;
    const known = new Set(before.map(({ node }) => node.id)), written = new Set(touched().map(row => row.node_id));
    const lateChanges = nativeLateChanges(applyResult?.status === 'unchanged' ? []
      : page.findAll(node => nativeProvisionSemantic(node) === contract.workbench.frameKey).flatMap(nativeLateTree).filter(({ node }) => !known.has(node.id) || written.has(node.id)));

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
    const late = lateChanges();
    if (late.length) throw nativeLateError(figma, late);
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
