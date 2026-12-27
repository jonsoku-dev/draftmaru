function designAssert(condition, message) {
  if (!condition) throw Error(message);
}

function designAncestor(node, ancestor) {
  for (let parent = node; parent; parent = parent.parent) if (parent.id === ancestor.id) return true;
  return false;
}

async function designBindings(figma, plan, operation, finish = result => result) {
  const data = plan.adoption, page = figma.currentPage, api = figma.variables;
  const collections = (await api.getLocalVariableCollectionsAsync()).filter(item => item.name === data.collection);
  designAssert(collections.length <= 1, 'Ambiguous collection name');
  let collection = collections[0];
  const created = !collection && operation === 'apply', variables = new Map();
  if (collection) {
    const owner = JSON.parse(collection.getPluginData('bloomSemanticTokens') || 'null');
    designAssert(owner?.pageId === page.id && owner.collectionId === collection.id &&
      owner.adoption === NATIVE_EDIT_SHA256 && !collection.remote, 'Collection ownership or plan changed');
    const modeNames = collection.modes.map(mode => mode.name);
    const expectedModes = owner.modeFallback === 'starter-single-mode' ? data.modes.slice(0, 1) : data.modes;
    designAssert(nativeEditEqual(modeNames, expectedModes), 'Collection modes changed');
    for (const id of collection.variableIds) {
      const variable = await api.getVariableByIdAsync(id);
      designAssert(variable && !variable.remote && variable.variableCollectionId === collection.id &&
        owner.variables[variable.name] === variable.id, 'Owned variable identity changed');
      variables.set(variable.name, variable);
    }
    designAssert(variables.size === data.tokens.length, 'Owned variable count changed');
  }
  const jobs = [], mainInstances = new Map();
  for (const binding of data.bindings) {
    const node = await figma.getNodeByIdAsync(binding.node);
    designAssert(node, 'Missing binding target');
    const main = nativeEditOwner(node, plan, binding.main);
    if (!mainInstances.has(main.id)) mainInstances.set(main.id, await main.getInstancesAsync());
    const instances = mainInstances.get(main.id);
    designAssert(nativeEditEqual(instances.map(item => item.id).sort(), [...binding.instances].sort()) &&
      instances.every(item => designAncestor(item, page)), 'Undeclared instance or page');
    const consumers = instances.map(instance => {
      if (node.id === main.id) return instance;
      const candidates = instance.findAll(child => child.id.endsWith(';' + node.id));
      designAssert(candidates.length === 1, 'Ambiguous inherited layer');
      return candidates[0];
    });
    for (const instance of instances) {
      const source = await instance.getMainComponentAsync();
      designAssert(source?.id === main.id, 'Instance master changed');
    }
    const overrides = consumers.map((target,index) => {
      const fields = binding.field === 'borderRadius'
        ? ['cornerRadius','topLeftRadius','topRightRadius','bottomLeftRadius','bottomRightRadius']
        : [graphSyncNativeField(binding.field)];
      const overridden = instances[index].overrides?.some(row =>
        row.id === target.id && fields.some(field => row.overriddenFields.includes(field)));
      return overridden ? nativeEditClone({actual:graphSyncFieldValue(target,binding.field),
        binding:graphSyncFieldBinding(target,binding.field)?.id || null}) : null;
    });
    jobs.push({node, main, instances, consumers, binding, overrides});
  }
  nativeEditScope(figma, plan);
  for (const {node, binding, main} of jobs) {
    nativeEditOwner(node, plan, main.id);
    const {field, token, before} = binding;
    designAssert((field === 'color') === (node.type === 'TEXT') &&
      ['COMPONENT','FRAME','RECTANGLE','TEXT'].includes(node.type), 'Unsupported binding destination');
    if (field === 'gap' || field.startsWith('padding')) {
      designAssert(['VERTICAL','HORIZONTAL','GRID'].includes(node.layoutMode), 'Auto layout required');
    }
    graphSyncWritable(node, field);
    const bound = graphSyncFieldBinding(node, field);
    designAssert(collection ? bound?.id === variables.get(token)?.id :
      !bound && graphSyncEqual(graphSyncFieldValue(node, field), before), 'Binding or before-value conflict');
  }
  const undo = [], written = [];
  let result;
  const desired = value => value?.alias ? {type: 'VARIABLE_ALIAS', id: variables.get(value.alias).id} : value;
  let modeFallback = null;
  const bindingsByToken = new Map();
  for (const b of data.bindings) {
    let list = bindingsByToken.get(b.token);
    if (!list) { list = []; bindingsByToken.set(b.token, list); }
    list.push(b);
  }
  try {
    if (created) {
      collection = api.createVariableCollection(data.collection);
      undo.push(() => collection.remove());
      modeFallback = nativeSetupCollectionModes(collection, data.modes, { created: true, renameSingle: true }).modeFallback;
      for (const token of data.tokens) {
        const variable = api.createVariable(token.name, collection, token.type);
        const scopes = nativeInferVariableScopes(token.name, token.type, bindingsByToken.get(token.name) || []);
        if (scopes.length && 'scopes' in variable) { try { variable.scopes = scopes; } catch (_) {} }
        nativeApplyWebCodeSyntax(variable, token.name);
        variables.set(token.name, variable);
      }
      for (const token of data.tokens) for (const mode of collection.modes) {
        variables.get(token.name).setValueForMode(mode.modeId, desired(token.values[mode.name]));
      }
      collection.setPluginData('bloomSemanticTokens', JSON.stringify({pageId: page.id, collectionId: collection.id,
        adoption: NATIVE_EDIT_SHA256, ...(modeFallback ? {modeFallback} : {}),
        variables: Object.fromEntries([...variables].map(([key,v]) => [key,v.id]))}));
      for (const {node, binding} of jobs) {
        const {field, token, before} = binding, variable = variables.get(token);
        undo.push(() => {
          graphSyncBindField(figma, node, field, null);
          graphSyncRestoreLiteral(node, field, before);
        });
        graphSyncBindField(figma, node, field, variable);
      }
    }
    nativeEditScope(figma, plan);
    const inventory = data.tokens.map(token => {
      const variable = variables.get(token.name);
      const current = variable?.resolvedType === token.type && collection.modes.every(mode => {
        const actual = variable.valuesByMode[mode.modeId], expected = desired(token.values[mode.name]);
        return token.type === 'FLOAT' && typeof expected === 'number' ?
          nativeEditFloatEqual(actual, expected) : graphSyncEqual(actual, expected);
      });
      if (operation === 'apply') designAssert(current, 'Native variable value conflict');
      return {name:token.name, id:variable?.id || null, type:token.type, values:variable?.valuesByMode, current};
    });
    const consumers = jobs.flatMap(({node, main, instances, consumers, binding, overrides}) =>
      [node, ...consumers].map((target, index) => {
        const variable = variables.get(binding.token), id = graphSyncFieldBinding(target, binding.field)?.id;
        const actual = graphSyncFieldValue(target, binding.field);
        const resolved = variable?.resolveForConsumer(target).value;
        const linked = !!id && id === variable?.id && graphSyncEqual(resolved, actual);
        const override = index > 0 && overrides[index-1];
        if (override) designAssert(nativeEditEqual(override,{actual,binding:id || null}), 'Instance override changed');
        if (operation === 'apply') designAssert(linked || override, 'Native binding or resolution missing');
        if (linked && !override) written.push({node:target, field:binding.field, read:() => graphSyncFieldBinding(target, binding.field)?.id || null});
        return {main:main.id, node:target.id, instance:index ? instances[index-1].id : null, field:binding.field,
          binding:id || null, linked, actual, resolved, override:Boolean(override),
          mode:collection ? target.resolvedVariableModes?.[collection.id] || collection.defaultModeId : null};
      }));
    const verified = inventory.every(row => row.id && row.current) && consumers.every(row => row.linked || row.override);
    const modes = (collection?.modes || []).map(mode => mode.modeId);
    for (const [name, variable] of variables) written.push({variable_id:variable.id, field:name, read:() => modes.map(id => variable.valuesByMode[id])});
    result = {collection_id:collection?.id || null, modes:collection?.modes || [], created,
      ...(modeFallback ? {mode_fallback: modeFallback} : {}),
      live_bindings:verified ? 'verified' : 'pending',
      tokens_resolved:inventory.length, variables_created:created ? variables.size : 0,
      consumers_bound:consumers.filter(row => row.linked).length, inventory, consumers};
  } catch (error) {
    for (const restore of undo.reverse()) {
      try { restore(); } catch (cause) { error.rollback_conflicts = [String(cause)]; break; }
    }
    throw error;
  }
  return finish(result, nativeLateChanges(written));
}

async function designTheme(figma, plan, operation, finish = result => result) {
  const {frame, collection_id, before, after} = plan.theme;
  const collection = await figma.variables.getVariableCollectionByIdAsync(collection_id);
  const node = await figma.getNodeByIdAsync(frame);
  nativeEditScope(figma, plan);
  const owner = JSON.parse(collection?.getPluginData('bloomSemanticTokens') || 'null');
  designAssert(owner?.adoption && owner.collectionId === collection_id && owner.pageId === plan.page_id &&
    node?.type === 'FRAME' && node.parent.id === plan.page_id, 'Owned collection and root frame required');
  const current = () => node.explicitVariableModes[collection_id] ?? null;
  const previous = current();
  if (operation === 'apply' && previous !== after) {
    designAssert(previous === before, 'Frame mode conflict');
    if (after === null) node.clearExplicitVariableModeForCollection(collection);
    else {
      designAssert(collection.modes.some(mode => mode.modeId === after), 'Unknown mode');
      node.setExplicitVariableModeForCollection(collection, after);
    }
    designAssert(current() === after, 'Frame mode readback differs');
  }
  return finish({frame, collection_id, before: previous, actual: current(), resolved:node.resolvedVariableModes[collection_id]},
    nativeLateChanges([{node, field:'explicitVariableModes', read:current}]));
}

function designStarts(page, starts) {
  const existing = page.flowStartingPoints || [];
  const missing = starts.filter(start => !existing.some(point => point.nodeId === start.nodeId));
  if (missing.length) page.flowStartingPoints = [...existing, ...missing];
  designAssert(starts.every(start => page.flowStartingPoints.some(point => point.nodeId === start.nodeId)),
    'Missing prototype start');
  return missing;
}

const designStartRow = (page, id) => ({field:'flowStartingPoints of ' + id, node:page, read:() => page.flowStartingPoints.some(row => row.nodeId === id)});

function designReactionsEqual(actual, expected) {
  function exact(a, b) {
    if (typeof a === 'number' || typeof b === 'number') return nativeEditFloatEqual(a, b);
    if (a === b) return true;
    if (!a || !b || typeof a !== 'object' || typeof b !== 'object' || Array.isArray(a) !== Array.isArray(b)) return false;
    const keys = Object.keys(a);
    return keys.length === Object.keys(b).length && keys.every(key =>
      Object.prototype.hasOwnProperty.call(b, key) && exact(a[key], b[key]));
  }
  function actionValue(value) {
    if (value.type === 'CONDITIONAL' && Array.isArray(value.conditionalBlocks)) {
      return {...value,conditionalBlocks:value.conditionalBlocks.map(block =>
        ({...block,actions:block.actions.map(actionValue)}))};
    }
    if (value.type !== 'NODE' || value.resetVideoPosition !== false) return value;
    const {resetVideoPosition,...explicit} = value;
    return explicit;
  }
  function normalize(rows) {
    return rows.map(row => {
      const {action, ...rest} = row;
      if (!Array.isArray(row.actions) || (action && !exact(action,row.actions[0]))) return row;
      // Desktop mirrors the first action and materializes this optional default.
      return {...rest,actions:row.actions.map(actionValue)};
    });
  }
  return exact(normalize(actual),normalize(expected));
}

async function designPrototype(figma, plan, operation, finish = result => result) {
  const flow = plan.prototype_flow, page = figma.currentPage;
  const frames = new Map(), changes = [];
  for (const id of flow.frames) {
    const frame = await figma.getNodeByIdAsync(id);
    designAssert(frame?.type === 'FRAME' && frame.parent.id === page.id, 'Prototype destinations must be root frames');
    frames.set(id, frame);
  }
  for (const edge of flow.actions) {
    const node = await figma.getNodeByIdAsync(edge.source);
    const goto = destinationId => ({type:'NODE', navigation:'NAVIGATE', destinationId, transition:null});
    let action = edge.target ? {...goto(edge.target),navigation:edge.action} : {type:edge.action};
    if (edge.action === 'SET_VARIABLE' || edge.action === 'CONDITIONAL') {
      const variable = await figma.variables.getVariableByIdAsync(edge.variable);
      designAssert(variable && !variable.remote && variable.resolvedType === 'FLOAT', 'Local numeric variable required');
      const collection = await figma.variables.getVariableCollectionByIdAsync(variable.variableCollectionId);
      const owner = JSON.parse(collection?.getPluginData('bloomSemanticTokens') || 'null');
      designAssert(owner?.adoption && owner.pageId === page.id && owner.collectionId === collection.id &&
        owner.variables[variable.name] === variable.id, 'Prototype variable ownership changed');
      const value = {type:'FLOAT', resolvedType:'FLOAT', value:edge.value};
      const operand = {type:'VARIABLE_ALIAS',resolvedType:'FLOAT',value:{type:'VARIABLE_ALIAS',id:variable.id}};
      action = edge.action === 'SET_VARIABLE' ? {type:'SET_VARIABLE',variableId:variable.id,variableValue:value}
        : {type:'CONDITIONAL',conditionalBlocks:[
          {condition:{type:'EXPRESSION',resolvedType:'BOOLEAN',value:{expressionFunction:'EQUALS',
            expressionArguments:[operand,value]}},actions:[goto(edge.target)]},
          {actions:[goto(edge.otherwise)]}]};
    }
    const next = [...edge.before.filter(row => row.trigger?.type !== 'ON_CLICK'),
      {trigger:{type:'ON_CLICK'}, actions:[action]}];
    changes.push({edge, node, next});
  }
  const ownerKey = 'flowClickOwner', undo = [];
  let started = [];
  const check = ({node, edge}) => {
    nativeEditScope(figma, plan);
    designAssert(node && designAncestor(node, frames.get(edge.frame)) && Array.isArray(node.reactions)
      && [...frames.values()].every(frame => frame.parent.id === page.id), 'Prototype scope changed');
  };
  const checkBefore = job => {
    check(job);
    const {node, edge, next} = job;
    const owner = node.getPluginData(ownerKey);
    if (owner === flow.key && designReactionsEqual(node.reactions, next)) return false;
    designAssert((owner === flow.key || (!owner && !node.reactions.some(row => row.trigger?.type === 'ON_CLICK')))
      && designReactionsEqual(node.reactions, edge.before), 'Unowned or modified reaction');
    return true;
  };
  const restore = async job => {
    check(job);
    const {node, before, next, owner, previous} = job;
    designAssert(node.getPluginData(ownerKey) === owner, 'Reaction owner changed');
    if (!designReactionsEqual(node.reactions, before)) {
      designAssert(designReactionsEqual(node.reactions, next), 'Preserved changed reaction');
      if (flow.recovery) {
        designAssert(designReactionsEqual(node.reactions, flow.recovery.observed), 'Recovery observation changed');
      }
      try { await node.setReactionsAsync(before); } catch (error) {
        if (!designReactionsEqual(node.reactions, before)) throw error;
      }
      check(job);
      designAssert(designReactionsEqual(node.reactions, before), 'Reaction restore differs');
      designAssert(node.getPluginData(ownerKey) === owner, 'Reaction owner changed');
    }
    if (previous !== owner) node.setPluginData(ownerKey, previous);
  };
  const rollback = async jobs => {
    const conflicts = [];
    for (const job of jobs) {
      try { await restore(job); } catch (cause) {
        let observed = null;
        try { observed = nativeEditClone(job.node.reactions); } catch (_) {}
        conflicts.push({node_id:job.edge.source, field:'reactions', before:job.before, after:job.next, observed, reason:String(cause)});
      }
    }
    return conflicts;
  };
  try {
    if (flow.recovery) {
      const job = changes[0];
      designAssert(changes.length === 1 && job.edge.before.length === 0 && flow.recovery.observed?.length,
        'Expected one verified orphan');
      let changed = false;
      if (operation === 'apply') {
        changed = job.node.reactions.length !== 0;
        const conflicts = await rollback([{...job,before:[],owner:'',previous:''}]);
        if (conflicts.length) throw Object.assign(Error('Reaction recovery conflict'), {rollback_conflicts:conflicts});
      }
      check(job);
      return await finish({restored:!job.node.reactions.length, changed, saved:false,
        actions:[{source:job.node.id,frame:job.edge.frame,reactions:job.node.reactions,current:false}]},
        nativeLateChanges([{node:job.node, field:'reactions', read:() => job.node.reactions.length}]));
    }
    if (operation === 'apply') {
      changes.forEach(checkBefore);
      for (const job of changes) {
        if (!checkBefore(job)) continue;
        const {node, next} = job, previous = node.getPluginData(ownerKey);
        // A setter can mutate before rejecting. Do not overwrite a different observed action.
        const pending = {...job, before:nativeEditClone(node.reactions), owner:previous, previous};
        undo.push(pending);
        await node.setReactionsAsync(next);
        check(job);
        designAssert(node.getPluginData(ownerKey) === previous, 'Reaction owner changed');
        designAssert(designReactionsEqual(node.reactions, next), 'Reaction getter differs');
        node.setPluginData(ownerKey, flow.key);
        pending.owner = flow.key;
      }
      changes.forEach(job => designAssert(!checkBefore(job), 'Reaction changed during apply'));
      started = designStarts(page, [{nodeId:flow.start, name:flow.label}]);
    }
    const actions = changes.map(job => {
      check(job);
      const {node, edge, next} = job;
      return {source:node.id, frame:edge.frame, reactions:node.reactions, current:designReactionsEqual(node.reactions, next),
        dismiss:edge.action === 'OVERLAY' ? frames.get(edge.target).overlayBackgroundInteraction : undefined};
    });
    const start = page.flowStartingPoints.find(row => row.nodeId === flow.start);
    const presentation = start && typeof workspaceCarouselPresentationUrl === 'function' ?
      workspaceCarouselPresentationUrl({file_key:plan.file_key,page_id:page.id,flow_start_node_id:start.nodeId}) : null;
    return await finish({actions, presentation, start:start?.nodeId || null, saved:!!start && actions.every(row => row.current),
      launched:false, scenario_verified:false, changed:undo.length > 0},
      nativeLateChanges([designStartRow(page, flow.start), ...changes.map(({node, next}) => ({node, field:'reactions',
        read:() => [node.getPluginData(ownerKey), designReactionsEqual(node.reactions, next)]}))]));
  } catch (error) {
    const conflicts = undo.length ? await rollback(undo.reverse()) : error.rollback_conflicts || [];
    if (undo.length) conflicts.push(...(error.rollback_conflicts || []).filter(row => !conflicts.some(({node_id}) => node_id === row.node_id)));
    const start = started.length && page.flowStartingPoints.find(row => row.nodeId === flow.start);
    if (start && start.name !== flow.label) conflicts.push({node_id:flow.start, field:'flowStartingPoints', before:null, after:flow.label, observed:start.name, reason:'Preserved renamed starting point'});
    else if (start) page.flowStartingPoints = page.flowStartingPoints.filter(row => row.nodeId !== flow.start);
    error.rollback_conflicts = conflicts;
    if (undo.length || started.length || (conflicts.length && !error.readback)) error.readback = {schema:nativeEditReceiptSchema,
      status:conflicts.length ? 'rollback-conflict' : 'rolled-back', fileKey:plan.file_key, pageId:plan.page_id,
      native_edit:{plan_sha256:NATIVE_EDIT_SHA256, operation, applied:false,
        operations:conflicts.map(({node_id, field}) => ({node_id, field, before:null}))},
      error:String(error.message || error), rollback_conflicts:conflicts};
    throw error;
  }
}
