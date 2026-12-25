const NATIVE_REFACTOR_SCHEMA = 'draftmaru-native-refactor-v1';

function nativeRefactorValidate(plan) {
  const ref = plan?.refactor;
  if (!ref || ref.schema !== NATIVE_REFACTOR_SCHEMA) throw Error('Explicit native refactor schema required');
  if (!Array.isArray(ref.variable_promotions) || !Array.isArray(ref.component_extractions) || !Array.isArray(ref.auto_layout_conversions)) {
    throw Error('Refactor plan requires variable_promotions, component_extractions, and auto_layout_conversions lists');
  }
  const textStyles = ref.text_style_promotions ?? [];
  const effectStyles = ref.effect_style_promotions ?? [];
  const gridStyles = ref.grid_style_promotions ?? [];
  if (!Array.isArray(textStyles) || !Array.isArray(effectStyles) || !Array.isArray(gridStyles)) {
    throw Error('Refactor style promotion fields must be arrays');
  }
  if (!ref.variable_promotions.length && !ref.component_extractions.length && !ref.auto_layout_conversions.length && !textStyles.length && !effectStyles.length && !gridStyles.length) {
    throw Error('Refactor plan requires at least one operation');
  }
}

const nativeRefactorClose = (a, b) => nativeNumClose(a, b, 0.01);

const nativeRefactorColorClose = (a, b) => nativeColorClose(a, b, 0.01, 0.02);

async function nativeRefactorRun(figma, plan, operation = 'apply') {
  nativeRefactorValidate(plan);
  nativeEditScope(figma, plan);
  if (!['read', 'apply'].includes(operation)) throw Error('Unsupported refactor operation');
  const page = await figma.getNodeByIdAsync(plan.page_id);
  if (!page || page.type !== 'PAGE') throw Error('Target refactor page unavailable');
  const ref = plan.refactor;
  const textStylePromos = Array.isArray(ref.text_style_promotions) ? ref.text_style_promotions : [];
  const effectStylePromos = Array.isArray(ref.effect_style_promotions) ? ref.effect_style_promotions : [];
  const gridStylePromos = Array.isArray(ref.grid_style_promotions) ? ref.grid_style_promotions : [];

  // Preflight drift checks on both read (dry-run) and apply.
  const allowedRefactorFields = new Set([
    'fills', 'strokes', 'paddingTop', 'paddingRight', 'paddingBottom', 'paddingLeft',
    'itemSpacing', 'counterAxisSpacing', 'gridRowGap', 'gridColumnGap',
    'cornerRadius', 'minWidth', 'maxWidth', 'minHeight', 'maxHeight',
  ]);
  const resolvedBindings = [];
  for (const promo of ref.variable_promotions) {
    for (const b of promo.bindings) {
      if (!b || typeof b.field !== 'string' || !allowedRefactorFields.has(b.field)) {
        throw Error(`Unsupported refactor field: ${String(b?.field)}`);
      }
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
  const resolvedTextPromos = [];
  for (const tp of textStylePromos) {
    const targets = [];
    for (const nid of tp.node_ids) {
      const node = await figma.getNodeByIdAsync(nid);
      if (!node || node.removed || node.type !== 'TEXT') throw Error(`Missing refactor text style target node: ${nid}`);
      targets.push(node);
    }
    resolvedTextPromos.push({ promo: tp, nodes: targets });
  }
  const resolvedEffectPromos = [];
  for (const ep of effectStylePromos) {
    const targets = [];
    for (const nid of ep.node_ids) {
      const node = await figma.getNodeByIdAsync(nid);
      if (!node || node.removed) throw Error(`Missing refactor effect style target node: ${nid}`);
      targets.push(node);
    }
    resolvedEffectPromos.push({ promo: ep, nodes: targets });
  }
  const resolvedGridPromos = [];
  for (const gp of gridStylePromos) {
    const targets = [];
    for (const nid of gp.node_ids) {
      const node = await figma.getNodeByIdAsync(nid);
      if (!node || node.removed || node.type !== 'FRAME') throw Error(`Missing refactor grid style target node: ${nid}`);
      targets.push(node);
    }
    resolvedGridPromos.push({ promo: gp, nodes: targets });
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
    resolvedExtractions.push({ ext, template, targets, layers: [...(template.children || [])] });
  }
  const resolvedLayouts = [];
  for (const conv of ref.auto_layout_conversions) {
    const frame = await figma.getNodeByIdAsync(conv.frame_id);
    if (!frame || frame.removed || frame.type !== 'FRAME') throw Error(`Missing refactor auto-layout frame: ${conv.frame_id}`);
    if ((frame.layoutMode || 'NONE') !== 'NONE') throw Error(`Frame layoutMode drifted before refactor: ${conv.frame_id}`);
    resolvedLayouts.push({ conv, frame });
  }

  // A token name can stand for another value after an earlier refactor of another page.
  const collectionName = ref.collection_name || 'Refactored Tokens';
  let collection = null;
  let existingVarsList = [];
  if (ref.variable_promotions.length) {
    collection = (await figma.variables.getLocalVariableCollectionsAsync()).find(c => c.name === collectionName) || null;
    existingVarsList = await figma.variables.getLocalVariablesAsync();
  }
  const existingVars = new Map(existingVarsList.filter(v => v.variableCollectionId === collection?.id).map(v => [v.name, v]));
  for (const promo of ref.variable_promotions) {
    const variable = existingVars.get(promo.token_name);
    if (!variable) continue;
    const current = variable.valuesByMode[collection.defaultModeId];
    if (variable.resolvedType !== promo.type || !(promo.type === 'COLOR' ? nativeColorClose(current, promo.value, 0.001, 0.001) : nativeNumClose(current, promo.value, 0.001))) {
      throw Error(`Variable ${promo.token_name} in ${collectionName} already has another value. Plan again with a new --collection-name.`);
    }
  }

  if (operation === 'read') {
    const readback = await nativeEditDiscovery(figma, plan);
    return {
      ...readback,
      refactor: {
        schema: NATIVE_REFACTOR_SCHEMA,
        dry_run: true,
        variable_promotions: ref.variable_promotions.length,
        text_style_promotions: textStylePromos.length,
        effect_style_promotions: effectStylePromos.length,
        grid_style_promotions: gridStylePromos.length,
        component_extractions: ref.component_extractions.length,
        auto_layout_conversions: ref.auto_layout_conversions.length,
      },
      native_edit: { plan_sha256: NATIVE_EDIT_SHA256, applied: false, operation: 'read' },
    };
  }

  // Figma refuses to place, copy or lay out a layer while a font of a text inside it is not loaded.
  const placed = new Set([...resolvedExtractions.flatMap(({ template, targets }) => [template, ...targets.map(({ node }) => node)]), ...resolvedLayouts.map(({ frame }) => frame)]);
  const seenTexts = new Set();
  for (const root of [...placed, ...resolvedBindings.filter(({ b }) => b.field !== 'fills' && b.field !== 'strokes').map(({ node }) => node)]) {
    for (const text of typeof root.findAll === 'function' ? root.findAll(n => n.type === 'TEXT') : []) {
      if (seenTexts.has(text.id)) continue;
      seenTexts.add(text.id);
      try { await nativeLoadTextNodeFonts(figma, text); } catch (error) {
        if (placed.has(root)) throw Error(`Nothing was changed. Cannot move the text "${text.name}" (${text.id}): ${error?.message || error}`);
      }
    }
  }

  const undo = [];
  // Figma puts each new layer on the page at once, so its way back is there before the next step can fail.
  const removeOnFailure = node => { undo.push(() => { if (!node.removed) node.remove(); }); return node; };
  try {
    // Stage 1: Scoped Variable collection + literal bindings (only when promotions exist)
    if (ref.variable_promotions.length) {
      const api = figma.variables;
      if (!collection) {
        collection = api.createVariableCollection(collectionName);
        undo.push(() => { try { collection.remove(); } catch (_) {} });
        collection.setPluginData('bloomSemanticTokens', JSON.stringify({ pageId: page.id, sourceHash: ref.readback_sha256, collectionId: collection.id }));
      }
      const varsById = new Map(existingVarsList.map(v => [v.id, v]));
      const varMap = new Map();
      for (const promo of ref.variable_promotions) {
        let variable = existingVars.get(promo.token_name);
        if (!variable) {
          variable = api.createVariable(promo.token_name, collection, promo.type);
          varsById.set(variable.id, variable);
          undo.push(() => { try { variable.remove(); } catch (_) {} });
          const resolvedScopes = Array.isArray(promo.scopes) && promo.scopes.length
            ? promo.scopes
            : nativeInferVariableScopes(promo.token_name, promo.type, promo.bindings);
          if (resolvedScopes.length && 'scopes' in variable) {
            try { variable.scopes = resolvedScopes; } catch (_) {}
          }
          const rawCodeSyntax = typeof promo.code_syntax === 'string' && promo.code_syntax.trim() ? promo.code_syntax : promo.token_name;
          nativeApplyWebCodeSyntax(variable, rawCodeSyntax);
          variable.setValueForMode(collection.defaultModeId, promo.value);
          existingVars.set(promo.token_name, variable);
        }
        varMap.set(promo.token_name, variable);
      }
      for (const { promo, b, node } of resolvedBindings) {
        const variable = varMap.get(promo.token_name);
        if (b.field === 'fills' || b.field === 'strokes') {
          const beforePaints = nativeCloneJson(node[b.field]);
          undo.push(() => { node[b.field] = beforePaints; });
          const nextPaints = nativeCloneJson(beforePaints);
          const idx = b.paint_index || 0;
          nextPaints[idx] = nativeBindSolidPaint(figma, nextPaints[idx], variable);
          node[b.field] = nextPaints;
        } else {
          const prevVal = node[b.field];
          const prevAlias = node.boundVariables?.[b.field] || null;
          undo.push(async () => {
            const prevVar = prevAlias?.id
              ? (varsById.get(prevAlias.id) || (typeof api.getVariableByIdAsync === 'function' ? await api.getVariableByIdAsync(prevAlias.id) : null))
              : null;
            node.setBoundVariable(b.field, prevVar || null);
            node[b.field] = prevVal;
          });
          node.setBoundVariable(b.field, variable);
        }
      }
    }

    // Stage 2: Promote repeated unstyled typography, effects, and grids to Local Styles (before component cloning so templates inherit styles)
    const createdTextStyles = [];
    const createdEffectStyles = [];
    const createdGridStyles = [];
    const textStyleCache = new Map();
    const effectStyleCache = new Map();
    const gridStyleCache = new Map();
    if (resolvedTextPromos.length || resolvedEffectPromos.length || resolvedGridPromos.length) {
      undo.push(() => {
        for (const s of [...createdTextStyles, ...createdEffectStyles, ...createdGridStyles].reverse()) {
          try { s.remove(); } catch (_) {}
        }
      });
    }
    const promotedTextStyleIds = [];
    for (const { promo, nodes: targets } of resolvedTextPromos) {
      let appliedId = null;
      for (const node of targets) {
        const prevStyleId = node.textStyleId || '';
        undo.push(async () => {
          if (typeof node.setTextStyleIdAsync === 'function') await node.setTextStyleIdAsync(prevStyleId);
          else if ('textStyleId' in node) node.textStyleId = prevStyleId;
        });
        await nativeLoadTextNodeFonts(figma, node, [promo.fontName]);
        const spec = {
          name: promo.style_name,
          fontName: promo.fontName,
          fontSize: promo.fontSize,
          ...(promo.lineHeight ? { lineHeight: promo.lineHeight } : {}),
          ...(promo.letterSpacing ? { letterSpacing: promo.letterSpacing } : {}),
        };
        const applied = await nativeApplyLocalTextStyle(figma, spec, textStyleCache, createdTextStyles);
        if (applied.style) {
          appliedId = applied.style.id;
          if (typeof node.setTextStyleIdAsync === 'function') await node.setTextStyleIdAsync(applied.style.id);
          else node.textStyleId = applied.style.id;
        }
      }
      if (appliedId) promotedTextStyleIds.push({ style_name: promo.style_name, style_id: appliedId });
    }
    const promotedEffectStyleIds = [];
    for (const { promo, nodes: targets } of resolvedEffectPromos) {
      let appliedId = null;
      for (const node of targets) {
        const prevStyleId = node.effectStyleId || '';
        const prevEffects = Array.isArray(node.effects) ? nativeCloneJson(node.effects) : [];
        undo.push(async () => {
          if (typeof node.setEffectStyleIdAsync === 'function') await node.setEffectStyleIdAsync(prevStyleId);
          else if ('effectStyleId' in node) node.effectStyleId = prevStyleId;
          if (!prevStyleId && 'effects' in node) node.effects = prevEffects;
        });
        const applied = await nativeApplyLocalEffectStyle(figma, node, nativeCloneJson(promo.effects), promo.style_name, effectStyleCache, createdEffectStyles);
        if (applied.style) appliedId = applied.style.id;
      }
      if (appliedId) promotedEffectStyleIds.push({ style_name: promo.style_name, style_id: appliedId });
    }
    const promotedGridStyleIds = [];
    for (const { promo, nodes: targets } of resolvedGridPromos) {
      let appliedId = null;
      for (const frame of targets) {
        const prevStyleId = frame.gridStyleId || '';
        const prevGrids = Array.isArray(frame.layoutGrids) ? nativeCloneJson(frame.layoutGrids) : [];
        undo.push(async () => {
          if (typeof frame.setGridStyleIdAsync === 'function') await frame.setGridStyleIdAsync(prevStyleId);
          else if ('gridStyleId' in frame) frame.gridStyleId = prevStyleId;
          if (!prevStyleId && 'layoutGrids' in frame) frame.layoutGrids = prevGrids;
        });
        const applied = await nativeApplyLocalGridStyle(figma, frame, nativeCloneJson(promo.layoutGrids), promo.style_name, gridStyleCache, createdGridStyles);
        if (applied.style) appliedId = applied.style.id;
      }
      if (appliedId) promotedGridStyleIds.push({ style_name: promo.style_name, style_id: appliedId });
    }

    // Stage 3: Extract repeated structures -> Section / ComponentSet / Component + Instances + ComponentProperties
    let compFrame = page.findOne(n => (n.type === 'SECTION' || n.type === 'FRAME') && n.name === 'Refactored Components');
    if (!compFrame && resolvedExtractions.length) {
      compFrame = removeOnFailure(typeof figma.createSection === 'function' ? figma.createSection() : figma.createFrame());
      page.appendChild(compFrame);
      compFrame.name = 'Refactored Components';
      compFrame.x = -560;
      compFrame.y = 0;
      try { compFrame.fills = []; } catch (_) {}
    }
    const createdInstances = [];
    const instanceOf = new Map();
    for (const { ext, template, targets, layers } of resolvedExtractions) {
      const mainComp = removeOnFailure(figma.createComponent());
      compFrame.appendChild(mainComp);
      mainComp.name = ext.component_name || 'RefactoredComponent';
      if (typeof mainComp.resize === 'function') mainComp.resize(ext.width, ext.height);
      if (Array.isArray(template.fills)) mainComp.fills = nativeCloneJson(template.fills);
      if (Array.isArray(template.strokes)) mainComp.strokes = nativeCloneJson(template.strokes);
      for (const copyField of [
        'strokeWeight', 'cornerRadius', 'topLeftRadius', 'topRightRadius', 'bottomLeftRadius', 'bottomRightRadius',
        'clipsContent', 'layoutMode', 'paddingTop', 'paddingRight', 'paddingBottom', 'paddingLeft', 'itemSpacing',
        'layoutWrap', 'counterAxisSpacing', 'primaryAxisAlignItems', 'counterAxisAlignItems',
        'layoutSizingHorizontal', 'layoutSizingVertical', 'minWidth', 'maxWidth', 'minHeight', 'maxHeight',
        'gridColumnCount', 'gridRowCount', 'gridColumnGap', 'gridRowGap', 'layoutGrids',
      ]) {
        if (copyField in template && template[copyField] !== undefined && typeof template[copyField] !== 'symbol') {
          try { mainComp[copyField] = nativeCloneJson(template[copyField]); } catch (_) {}
        }
      }
      if (Array.isArray(template.effects) && template.effects.length) {
        try { mainComp.effects = nativeCloneJson(template.effects); } catch (_) {}
      }
      for (const [styleProp, asyncSetter] of [
        ['fillStyleId', 'setFillStyleIdAsync'],
        ['strokeStyleId', 'setStrokeStyleIdAsync'],
        ['effectStyleId', 'setEffectStyleIdAsync'],
        ['gridStyleId', 'setGridStyleIdAsync'],
      ]) {
        const sid = template[styleProp];
        if (typeof sid === 'string' && sid) {
          try {
            if (typeof mainComp[asyncSetter] === 'function') await mainComp[asyncSetter](sid);
            else if (styleProp in mainComp) mainComp[styleProp] = sid;
          } catch (_) {}
        }
      }
      if (template.boundVariables && typeof template.boundVariables === 'object' && typeof mainComp.setBoundVariable === 'function') {
        for (const [bvField, alias] of Object.entries(template.boundVariables)) {
          if (bvField === 'fills' || bvField === 'strokes' || !alias) continue;
          const aliasObj = Array.isArray(alias) ? alias[0] : alias;
          if (aliasObj?.id) {
            try {
              const boundVar = await figma.variables?.getVariableByIdAsync?.(aliasObj.id);
              if (boundVar) mainComp.setBoundVariable(bvField, boundVar);
            } catch (_) {}
          }
        }
      }
      // An earlier extraction can have put an instance in the place of a layer of this card.
      const mainKids = layers.map(layer => {
        const copy = removeOnFailure((instanceOf.get(layer.id) || layer).clone());
        mainComp.appendChild(copy);
        return copy;
      });
      let compSet = null;
      if (typeof figma.combineAsVariants === 'function') {
        mainComp.name = 'Variant=default';
        compSet = removeOnFailure(figma.combineAsVariants([mainComp], compFrame));
        compSet.name = ext.component_name;
      }
      const propKeyByName = new Map();
      const propOwner = compSet || mainComp;
      if (Array.isArray(ext.component_properties) && ext.component_properties.length && typeof propOwner.addComponentProperty === 'function') {
        for (const prop of ext.component_properties) {
          const child = mainKids[prop.child_index];
          if (!child) continue;
          if (child.type === 'TEXT') await nativeLoadTextNodeFonts(figma, child);
          const propType = prop.type === 'BOOLEAN' ? 'BOOLEAN' : prop.type === 'INSTANCE_SWAP' ? 'INSTANCE_SWAP' : 'TEXT';
          const refField = propType === 'BOOLEAN' ? 'visible' : propType === 'INSTANCE_SWAP' ? 'mainComponent' : 'characters';
          try {
            const propOpts = propType === 'INSTANCE_SWAP' && Array.isArray(prop.preferred_values)
              ? { preferredValues: nativeCloneJson(prop.preferred_values) }
              : undefined;
            const addedKey = propOpts
              ? propOwner.addComponentProperty(prop.name, propType, prop.default_value, propOpts)
              : propOwner.addComponentProperty(prop.name, propType, prop.default_value);
            if (addedKey) {
              child.componentPropertyReferences = { ...(child.componentPropertyReferences || {}), [refField]: addedKey };
              propKeyByName.set(prop.name, addedKey);
            }
          } catch (_) {}
        }
      }
      for (const { tgt, node } of targets) {
        const parent = node.parent;
        if (!parent || !Array.isArray(parent.children)) continue;
        const insertIndex = parent.children.findIndex(child => child.id === node.id);
        // The insert moves the cards of an Auto Layout, so the place of this one is read first.
        const { relativeTransform, constraints, layoutPositioning, gridRowAnchorIndex: row, gridColumnAnchorIndex: column } = node;
        const inGrid = parent.layoutMode === 'GRID' && layoutPositioning !== 'ABSOLUTE';
        const kept = ['layoutSizingHorizontal', 'layoutSizingVertical', ...(inGrid ? ['gridRowSpan', 'gridColumnSpan', 'gridChildHorizontalAlign', 'gridChildVerticalAlign'] : [])].map(f => [f, node[f]]);
        const toCell = layer => { if (parent.gridItemsPositioning !== 'ROW_AUTO_FLOW') layer.setGridChildPosition(row, column); };
        if (inGrid) {
          // A cell holds one layer. The way back runs after the instance is gone.
          undo.push(() => { node.layoutPositioning = 'AUTO'; toCell(node); });
          node.layoutPositioning = 'ABSOLUTE';
        }
        const inst = removeOnFailure(mainComp.createInstance());
        inst.relativeTransform = relativeTransform;
        if (constraints) inst.constraints = constraints;
        if (typeof inst.setPluginData === 'function') {
          inst.setPluginData('refactorTargetKey', tgt.node_id);
          inst.setPluginData('refactorSourceNodeId', ext.template_node_id);
        }
        let appliedViaProperties = false;
        if (tgt.property_values && typeof tgt.property_values === 'object' && propKeyByName.size && typeof inst.setProperties === 'function') {
          const updates = {};
          for (const [pname, pval] of Object.entries(tgt.property_values)) {
            const mappedKey = propKeyByName.get(pname);
            if (mappedKey) updates[mappedKey] = pval;
          }
          if (Object.keys(updates).length) {
            for (const tNode of (inst.children || []).filter(c => c.type === 'TEXT')) await nativeLoadTextNodeFonts(figma, tNode);
            inst.setProperties(updates);
            appliedViaProperties = true;
          }
        }
        if (!appliedViaProperties && Array.isArray(tgt.text_overrides) && tgt.text_overrides.length) {
          const textKids = (inst.children || []).filter(c => c.type === 'TEXT');
          for (let i = 0; i < tgt.text_overrides.length; i++) {
            const entry = tgt.text_overrides[i];
            const idx = entry && typeof entry === 'object' && Number.isInteger(entry.index) ? entry.index : i;
            const nextText = entry && typeof entry === 'object' ? entry.characters : entry;
            if (typeof nextText !== 'string' || idx < 0 || idx >= textKids.length) continue;
            const tNode = textKids[idx];
            await nativeLoadTextNodeFonts(figma, tNode);
            tNode.characters = nextText;
          }
        }
        if (typeof parent.insertChild === 'function' && insertIndex >= 0) parent.insertChild(insertIndex, inst);
        else parent.appendChild(inst);
        if (layoutPositioning === 'ABSOLUTE') {
          inst.layoutPositioning = 'ABSOLUTE';
          inst.relativeTransform = relativeTransform;
        }
        if (inGrid) toCell(inst);
        for (const [f, value] of kept) if (value !== undefined && inst[f] !== value) inst[f] = value;
        const savedNode = node;
        const savedIndex = Math.max(0, insertIndex);
        savedNode.visible = false;
        undo.push(() => {
          savedNode.visible = true;
          if (typeof parent.insertChild === 'function') parent.insertChild(savedIndex, savedNode);
        });
        instanceOf.set(tgt.node_id, inst);
        createdInstances.push({ source_target: tgt.node_id, instance_id: inst.id, main_id: mainComp.id, component_set_id: compSet?.id || null });
      }
    }

    // Stage 4: Freeform frames -> Auto Layout / GRID
    for (const { conv, frame } of resolvedLayouts) {
      const { width, height, layoutSizingHorizontal, layoutSizingVertical } = frame;
      const scalars = ['paddingTop', 'paddingRight', 'paddingBottom', 'paddingLeft', 'itemSpacing', 'counterAxisSpacing', 'primaryAxisAlignItems', 'counterAxisAlignItems', 'gridColumnGap', 'gridRowGap', 'minWidth', 'maxWidth', 'minHeight', 'maxHeight']
        .filter(f => frame[f] !== undefined).map(f => [f, frame[f]]);
      const put = (node, f, value) => { if (node[f] !== value) node[f] = value; };
      const sizeVariables = [];
      for (const f of ['width', 'height']) {
        const id = frame.boundVariables?.[f]?.id, variable = id && await figma.variables.getVariableByIdAsync(id);
        if (variable) sizeVariables.push([f, variable]);
      }
      // A resize cuts the variables off the width and the height.
      const putVariables = () => {
        for (const [f, variable] of sizeVariables) if (frame.boundVariables?.[f]?.id !== variable.id) frame.setBoundVariable(f, variable);
      };
      // The way back runs from the last of these steps to the first: spacing, no Auto Layout, size, layers.
      for (const { child, x, y, w, h } of (frame.children || []).map(c => ({ child: c, x: c.x, y: c.y, w: c.width, h: c.height })).reverse()) {
        undo.push(() => {
          if (child.width !== w || child.height !== h) child.resize(w, h);
          child.x = x; child.y = y;
          frame.appendChild(child);
        });
      }
      undo.push(() => {
        if (frame.width !== width || frame.height !== height) frame.resizeWithoutConstraints(width, height);
        putVariables();
        put(frame, 'layoutSizingHorizontal', layoutSizingHorizontal);
        put(frame, 'layoutSizingVertical', layoutSizingVertical);
      });
      undo.push(() => { frame.layoutMode = 'NONE'; });
      for (const [f, value] of scalars) undo.push(() => put(frame, f, value));
      const ordered = conv.ordered_children.map(cid => instanceOf.get(cid) || (frame.children || []).find(c => c.id === cid)).filter(Boolean);
      for (const child of ordered) frame.appendChild(child);
      const pad = conv.padding || [0, 0, 0, 0];
      frame.paddingTop = pad[0] || 0;
      frame.paddingRight = pad[1] || 0;
      frame.paddingBottom = pad[2] || 0;
      frame.paddingLeft = pad[3] || 0;
      frame.layoutMode = conv.direction;
      // Auto Layout starts to hug the layers. The frame keeps its size, and only a fixed width can wrap.
      // It also ends the hugging, so it runs when the size is still the same: the gap would widen the frame.
      if (typeof frame.resize === 'function') frame.resize(width, height);
      putVariables();
      if (conv.direction === 'GRID') {
        // A layer that someone added after the plan goes to the end.
        const planned = new Set(ordered.map(child => child.id));
        const layers = [...ordered, ...(frame.children || []).filter(c => c.visible !== false && !planned.has(c.id))];
        const columns = conv.grid_columns || 2, rows = Math.max(conv.grid_rows || 0, Math.ceil(layers.length / columns)), above = frame.gridRowCount || 0;
        // A hidden layer, such as a card that an instance replaced, must not hold a cell.
        for (const child of (frame.children || []).filter(c => c.visible === false)) {
          undo.push(() => { child.layoutPositioning = 'AUTO'; });
          child.layoutPositioning = 'ABSOLUTE';
        }
        // A new grid is smaller than the layers need. They first go to new rows below, because Figma refuses a cell that is taken.
        frame.gridRowCount = above + rows;
        frame.gridColumnCount = Math.max(columns, frame.gridColumnCount || 0);
        for (const first of [above, 0]) layers.forEach((child, at) => child.setGridChildPosition?.(first + Math.floor(at / columns), at % columns));
        frame.gridRowCount = rows;
        frame.gridColumnCount = columns;
        if ('gridColumnGap' in frame) frame.gridColumnGap = conv.column_gap ?? conv.gap ?? 0;
        if ('gridRowGap' in frame) frame.gridRowGap = conv.row_gap ?? conv.gap ?? 0;
        for (const [planKey, propKey] of [['grid_column_sizes', 'gridColumnSizes'], ['grid_row_sizes', 'gridRowSizes']]) {
          const tracks = conv[planKey];
          if (!Array.isArray(tracks) || !tracks.length || !(propKey in frame)) continue;
          try {
            if (Array.isArray(frame[propKey]) && frame[propKey].length === tracks.length) {
              for (let ti = 0; ti < tracks.length; ti++) {
                if (frame[propKey][ti] && tracks[ti]) {
                  frame[propKey][ti].type = tracks[ti].type;
                  if (tracks[ti].type !== 'HUG' && Number.isFinite(tracks[ti].value)) frame[propKey][ti].value = tracks[ti].value;
                }
              }
            } else {
              frame[propKey] = tracks.map(t => ({ type: t.type, ...(t.type !== 'HUG' && Number.isFinite(t.value) ? { value: t.value } : {}) }));
            }
          } catch (_) {}
        }
      } else {
        frame.itemSpacing = conv.gap || 0;
        if (conv.wrap === true && conv.direction === 'HORIZONTAL' && 'layoutWrap' in frame) {
          frame.layoutWrap = 'WRAP';
          if (Number.isFinite(conv.counter_axis_spacing) && 'counterAxisSpacing' in frame) {
            frame.counterAxisSpacing = conv.counter_axis_spacing;
          }
        }
      }
      if (typeof conv.primary_axis_align === 'string' && 'primaryAxisAlignItems' in frame) frame.primaryAxisAlignItems = conv.primary_axis_align;
      if (typeof conv.counter_axis_align === 'string' && 'counterAxisAlignItems' in frame) frame.counterAxisAlignItems = conv.counter_axis_align;
      if ('layoutSizingHorizontal' in frame) frame.layoutSizingHorizontal = conv.sizing_horizontal || layoutSizingHorizontal;
      if ('layoutSizingVertical' in frame) frame.layoutSizingVertical = conv.sizing_vertical || layoutSizingVertical;
      for (const [planKey, figmaKey] of [['min_width', 'minWidth'], ['max_width', 'maxWidth'], ['min_height', 'minHeight'], ['max_height', 'maxHeight']]) {
        if (Number.isFinite(conv[planKey]) && figmaKey in frame) frame[figmaKey] = conv[planKey];
      }
    }

    const readback = await nativeEditDiscovery(figma, plan);
    const expertReadback = await readNativeExpertReadback(figma, page);
    return {
      ...readback,
      expert_readback: expertReadback,
      refactor: {
        schema: NATIVE_REFACTOR_SCHEMA,
        collection_id: collection ? collection.id : null,
        text_styles: promotedTextStyleIds,
        effect_styles: promotedEffectStyleIds,
        grid_styles: promotedGridStyleIds,
        instances: createdInstances,
        auto_layout_frames: resolvedLayouts.map(({ conv }) => conv.frame_id),
      },
      native_edit: { plan_sha256: NATIVE_EDIT_SHA256, applied: true, operation: 'apply' },
    };
  } catch (error) {
    error.rollback_conflicts = [];
    for (const restore of undo.reverse()) {
      try { await restore(); } catch (conflict) { error.rollback_conflicts.push(String(conflict?.message || conflict)); }
    }
    throw error;
  }
}
