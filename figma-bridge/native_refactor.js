const NATIVE_REFACTOR_SCHEMA = 'figma-flow-native-refactor-v1';

function nativeRefactorValidate(plan) {
  const ref = plan?.refactor;
  if (!ref || ref.schema !== NATIVE_REFACTOR_SCHEMA) throw Error('Explicit native refactor schema required');
  if (!Array.isArray(ref.variable_promotions) || !Array.isArray(ref.component_extractions) || !Array.isArray(ref.auto_layout_conversions)) {
    throw Error('Refactor plan requires variable_promotions, component_extractions, and auto_layout_conversions lists');
  }
  if (!ref.variable_promotions.length && !ref.component_extractions.length && !ref.auto_layout_conversions.length) {
    throw Error('Refactor plan requires at least one operation');
  }
}

function nativeRefactorClose(a, b) {
  return typeof a === 'number' && typeof b === 'number' && Math.abs(a - b) <= 0.01;
}

function nativeRefactorColorClose(a, b) {
  return a && b && ['r', 'g', 'b'].every(k => Math.abs((a[k] ?? 0) - (b[k] ?? 0)) <= 0.01) && Math.abs((a.a ?? 1) - (b.a ?? 1)) <= 0.02;
}

async function nativeRefactorRun(figma, plan, operation = 'apply') {
  nativeRefactorValidate(plan);
  nativeEditScope(figma, plan);
  if (!['read', 'apply'].includes(operation)) throw Error('Unsupported refactor operation');
  const page = await figma.getNodeByIdAsync(plan.page_id);
  if (!page || page.type !== 'PAGE') throw Error('Target refactor page unavailable');
  const ref = plan.refactor;

  // Preflight drift checks on both read (dry-run) and apply.
  const resolvedBindings = [];
  for (const promo of ref.variable_promotions) {
    for (const b of promo.bindings) {
      const node = await figma.getNodeByIdAsync(b.node_id);
      if (!node || node.removed) throw Error(`Missing refactor variable target node: ${b.node_id}`);
      if (b.field === 'fills' || b.field === 'strokes') {
        const paints = node[b.field];
        const idx = b.paint_index || 0;
        const paint = Array.isArray(paints) ? paints[idx] : null;
        if (!paint || paint.type !== 'SOLID' || !nativeRefactorColorClose({ ...paint.color, a: paint.opacity ?? 1 }, b.before)) {
          throw Error(`Color literal drifted before refactor at ${b.node_id}.${b.field}[${idx}]`);
        }
      } else if (!nativeRefactorClose(node[b.field], b.before)) {
        throw Error(`Numeric literal drifted before refactor at ${b.node_id}.${b.field}`);
      }
      resolvedBindings.push({ promo, b, node });
    }
  }
  const resolvedExtractions = [];
  for (const ext of ref.component_extractions) {
    const template = await figma.getNodeByIdAsync(ext.template_node_id);
    if (!template || template.removed) throw Error(`Missing refactor template node: ${ext.template_node_id}`);
    const targets = [];
    for (const tgt of ext.instance_targets) {
      const node = await figma.getNodeByIdAsync(tgt.node_id);
      if (!node || node.removed) throw Error(`Missing refactor duplicate target node: ${tgt.node_id}`);
      targets.push({ tgt, node });
    }
    resolvedExtractions.push({ ext, template, targets });
  }
  const resolvedLayouts = [];
  for (const conv of ref.auto_layout_conversions) {
    const frame = await figma.getNodeByIdAsync(conv.frame_id);
    if (!frame || frame.removed || frame.type !== 'FRAME') throw Error(`Missing refactor auto-layout frame: ${conv.frame_id}`);
    if ((frame.layoutMode || 'NONE') !== 'NONE') throw Error(`Frame layoutMode drifted before refactor: ${conv.frame_id}`);
    resolvedLayouts.push({ conv, frame });
  }

  if (operation === 'read') {
    const readback = await nativeEditDiscovery(figma, plan);
    return {
      ...readback,
      refactor: {
        schema: NATIVE_REFACTOR_SCHEMA,
        dry_run: true,
        variable_promotions: ref.variable_promotions.length,
        component_extractions: ref.component_extractions.length,
        auto_layout_conversions: ref.auto_layout_conversions.length,
      },
      native_edit: { plan_sha256: NATIVE_EDIT_SHA256, applied: false, operation: 'read' },
    };
  }

  const undo = [];
  try {
    // Stage 1: Scoped Variable collection + literal bindings
    const api = figma.variables;
    const collectionName = ref.collection_name || 'Refactored Tokens';
    const existingCols = (await api.getLocalVariableCollectionsAsync()).filter(c => c.name === collectionName);
    let collection = existingCols[0] || null;
    if (!collection) {
      collection = api.createVariableCollection(collectionName);
      undo.push(() => { try { collection.remove(); } catch (_) {} });
      collection.setPluginData('bloomSemanticTokens', JSON.stringify({ pageId: page.id, sourceHash: ref.readback_sha256, collectionId: collection.id }));
    }
    const existingVars = new Map((await api.getLocalVariablesAsync()).filter(v => v.variableCollectionId === collection.id).map(v => [v.name, v]));
    const varMap = new Map();
    for (const promo of ref.variable_promotions) {
      let variable = existingVars.get(promo.token_name);
      if (!variable) {
        variable = api.createVariable(promo.token_name, collection, promo.type);
        undo.push(() => { try { variable.remove(); } catch (_) {} });
        if (Array.isArray(promo.scopes) && promo.scopes.length && 'scopes' in variable) {
          try { variable.scopes = promo.scopes; } catch (_) {}
        }
        if (typeof variable.setVariableCodeSyntax === 'function' && typeof promo.code_syntax === 'string') {
          try { variable.setVariableCodeSyntax('WEB', promo.code_syntax); } catch (_) {}
        }
        variable.setValueForMode(collection.defaultModeId, promo.value);
        existingVars.set(promo.token_name, variable);
      }
      varMap.set(promo.token_name, variable);
    }
    for (const { promo, b, node } of resolvedBindings) {
      const variable = varMap.get(promo.token_name);
      if (b.field === 'fills' || b.field === 'strokes') {
        const beforePaints = JSON.parse(JSON.stringify(node[b.field]));
        undo.push(() => { node[b.field] = beforePaints; });
        const nextPaints = JSON.parse(JSON.stringify(beforePaints));
        const idx = b.paint_index || 0;
        nextPaints[idx] = api.setBoundVariableForPaint(nextPaints[idx], 'color', variable);
        node[b.field] = nextPaints;
      } else {
        const prevVal = node[b.field];
        const prevAlias = node.boundVariables?.[b.field] || null;
        undo.push(() => { node.setBoundVariable(b.field, prevAlias); node[b.field] = prevVal; });
        node.setBoundVariable(b.field, variable);
      }
    }

    // Stage 2: Extract repeated structures -> ComponentSet / Component + Instances
    let compFrame = page.findOne(n => n.type === 'FRAME' && n.name === 'Refactored Components');
    if (!compFrame && resolvedExtractions.length) {
      compFrame = figma.createFrame();
      page.appendChild(compFrame);
      compFrame.name = 'Refactored Components';
      compFrame.x = -560;
      compFrame.y = 0;
      compFrame.fills = [];
      undo.push(() => { try { compFrame.remove(); } catch (_) {} });
    }
    const createdInstances = [];
    for (const { ext, template, targets } of resolvedExtractions) {
      const mainComp = figma.createComponent();
      compFrame.appendChild(mainComp);
      mainComp.name = ext.component_name || 'RefactoredComponent';
      if (typeof mainComp.resize === 'function') mainComp.resize(ext.width, ext.height);
      if (Array.isArray(template.fills)) mainComp.fills = JSON.parse(JSON.stringify(template.fills));
      for (const child of template.children || []) {
        if (typeof child.clone === 'function') mainComp.appendChild(child.clone());
      }
      let compSet = null;
      if (typeof figma.combineAsVariants === 'function') {
        mainComp.name = 'Variant=default';
        compSet = figma.combineAsVariants([mainComp], compFrame);
        compSet.name = ext.component_name;
        undo.push(() => { try { compSet.remove(); } catch (_) {} });
      } else {
        undo.push(() => { try { mainComp.remove(); } catch (_) {} });
      }
      for (const { tgt, node } of targets) {
        const parent = node.parent;
        if (!parent || !Array.isArray(parent.children)) continue;
        const insertIndex = parent.children.indexOf(node);
        const inst = mainComp.createInstance();
        inst.x = node.x;
        inst.y = node.y;
        if (typeof inst.setPluginData === 'function') {
          inst.setPluginData('refactorTargetKey', tgt.node_id);
          inst.setPluginData('refactorSourceNodeId', ext.template_node_id);
        }
        inst.refactorTargetKey = tgt.node_id;
        if (Array.isArray(tgt.text_overrides) && tgt.text_overrides.length) {
          const textKids = (inst.children || []).filter(c => c.type === 'TEXT');
          for (let i = 0; i < Math.min(textKids.length, tgt.text_overrides.length); i++) {
            textKids[i].characters = tgt.text_overrides[i];
          }
        }
        if (typeof parent.insertChild === 'function' && insertIndex >= 0) parent.insertChild(insertIndex, inst);
        else parent.appendChild(inst);
        const savedNode = node;
        const savedIndex = Math.max(0, insertIndex);
        savedNode.visible = false;
        undo.push(() => {
          savedNode.visible = true;
          try {
            if (typeof parent.insertChild === 'function') parent.insertChild(savedIndex, savedNode);
          } catch (_) {}
          try { inst.remove(); } catch (_) {}
        });
        createdInstances.push({ source_target: tgt.node_id, instance_id: inst.id, main_id: mainComp.id, component_set_id: compSet?.id || null });
      }
    }

    // Stage 3: Freeform frames -> Auto Layout / GRID
    for (const { conv, frame } of resolvedLayouts) {
      const prevMode = frame.layoutMode || 'NONE';
      const prevPad = [frame.paddingTop, frame.paddingRight, frame.paddingBottom, frame.paddingLeft];
      const prevGap = frame.itemSpacing;
      const prevPos = (frame.children || []).map(c => ({ child: c, x: c.x, y: c.y }));
      undo.push(() => {
        frame.layoutMode = prevMode;
        frame.paddingTop = prevPad[0]; frame.paddingRight = prevPad[1];
        frame.paddingBottom = prevPad[2]; frame.paddingLeft = prevPad[3];
        if (prevGap !== undefined) frame.itemSpacing = prevGap;
        for (const p of prevPos) {
          p.child.x = p.x; p.child.y = p.y;
          if (typeof frame.appendChild === 'function') frame.appendChild(p.child);
        }
      });
      const pad = conv.padding || [0, 0, 0, 0];
      frame.paddingTop = pad[0] || 0;
      frame.paddingRight = pad[1] || 0;
      frame.paddingBottom = pad[2] || 0;
      frame.paddingLeft = pad[3] || 0;
      frame.layoutMode = conv.direction;
      if (conv.direction === 'GRID') {
        if ('gridColumnCount' in frame) frame.gridColumnCount = conv.grid_columns || 2;
        if ('gridColumnGap' in frame) frame.gridColumnGap = conv.column_gap ?? conv.gap ?? 0;
        if ('gridRowGap' in frame) frame.gridRowGap = conv.row_gap ?? conv.gap ?? 0;
      } else {
        frame.itemSpacing = conv.gap || 0;
      }
      for (const cid of conv.ordered_children) {
        const child = (frame.children || []).find(c => c.id === cid);
        if (child) frame.appendChild(child);
      }
    }

    const readback = await nativeEditDiscovery(figma, plan);
    return {
      ...readback,
      refactor: {
        schema: NATIVE_REFACTOR_SCHEMA,
        collection_id: collection.id,
        instances: createdInstances,
        auto_layout_frames: resolvedLayouts.map(({ conv }) => conv.frame_id),
      },
      native_edit: { plan_sha256: NATIVE_EDIT_SHA256, applied: true, operation: 'apply' },
    };
  } catch (error) {
    for (const restore of undo.reverse()) {
      try { restore(); } catch (_) {}
    }
    throw error;
  }
}
