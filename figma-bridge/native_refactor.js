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

/* A card with all its layers. A layer that an instance replaced in this run lies hidden next to it and does not count. */
function nativeRefactorLook(node, replaced = new Map(), inside = false) {
  // The run sets the notes and the links of the card itself again, but not those of its layers.
  const own = inside ? nativeUnusual(field => node[field], { annotations: [], reactions: [] }) : {};
  return { ...nativeLayerLook(node), ...own, name: node.name, children: (node.children || []).filter(layer => !replaced.has(layer.id)).map(layer => nativeRefactorLook(layer, replaced, true)) };
}

/* What nobody sees but the card has: a lock and the settings of an export. */
function nativeRefactorKeep(from, to, replaced) {
  for (const f of ['locked', 'exportSettings']) if (from[f] !== undefined && JSON.stringify(from[f]) !== JSON.stringify(to[f])) to[f] = nativeCloneJson(from[f]);
  (from.children || []).filter(layer => !replaced.has(layer.id)).forEach((layer, at) => to.children?.[at] && nativeRefactorKeep(layer, to.children[at], replaced));
}

/* The first thing that differs between two looks, or nothing. */
function nativeRefactorDifference(before, after, at = '') {
  if (typeof before === 'number' && typeof after === 'number') return nativeNumClose(before, after, 0.002) ? '' : at;
  if (!before || !after || typeof before !== 'object' || typeof after !== 'object') return before === after ? '' : at;
  for (const key of new Set([...Object.keys(before), ...Object.keys(after)])) {
    if (key === 'name') continue;
    const layer = key === 'children' ? '' : before.kind ? `${key} of "${before.name}"` : at;
    const found = nativeRefactorDifference(before[key], after[key], layer || at || key);
    if (found) return found;
  }
  return '';
}

/* True when a new style with only these values changes nothing else in the text: Figma resets every other text setting. */
function nativeRefactorFitsStyle(node, promo) {
  const { runs = [], leadingTrim, hangingList, hangingPunctuation } = nativeLayerLook(node), wanted = nativeUnusual(field => promo[field], NATIVE_LOOK_USUAL_TEXT);
  return !leadingTrim && !hangingList && !hangingPunctuation && runs.every(({ fills, fillStyleId, end, boundVariables = {}, ...run }) => Object.keys(boundVariables).every(field => field === 'fills') && !nativeRefactorDifference(wanted, run));
}

/* The picture of a layer, or null when nobody sees the layer or Figma gives none in the time that is left. */
async function nativeRefactorPicture(node, until) {
  if (typeof node.exportAsync !== 'function' || Date.now() >= until) return null;
  for (let at = node; at; at = at.parent) if (at.visible === false) return null;
  let timer;
  try {
    // A part of a pixel in the place draws other edges, so only pictures with the same part can be compared.
    const part = (node.absoluteTransform || []).map(line => Math.round((line[2] - Math.floor(line[2])) * 100) % 100);
    return await Promise.race([node.exportAsync({ format: 'PNG' }).then(bytes => ({ part: String(part), digest: nativeLookDigest([...bytes]) })), new Promise(done => { timer = setTimeout(done, until - Date.now(), null); })]);
  } catch (_) {
    return null;
  } finally {
    clearTimeout(timer);
  }
}

/* The digests before and after, or nothing when one is missing or the two cannot be compared. */
const nativeRefactorPair = (before, after) => before && after && before.part === after.part ? [before.digest, after.digest] : null;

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
  const styleTargets = async (promos, kind, type) => {
    const resolved = [];
    for (const promo of promos) {
      const nodes = [];
      for (const nid of promo.node_ids) {
        const node = await figma.getNodeByIdAsync(nid);
        if (!node || node.removed || (type && node.type !== type)) throw Error(`Missing refactor ${kind} style target node: ${nid}`);
        nodes.push(node);
      }
      resolved.push({ promo, nodes });
    }
    return resolved;
  };
  const resolvedTextPromos = await styleTargets(textStylePromos, 'text', 'TEXT');
  const resolvedEffectPromos = await styleTargets(effectStylePromos, 'effect');
  const resolvedGridPromos = await styleTargets(gridStylePromos, 'grid', 'FRAME');
  // The person may have changed a layer after the reading, and the style would replace that change.
  const drifted = [
    ...resolvedTextPromos.flatMap(({ promo, nodes }) => nodes.filter(node => !nativeRefactorFitsStyle(node, promo))),
    ...resolvedEffectPromos.flatMap(({ promo, nodes }) => nodes.filter(node => nativeStyleValueKey(node.effects) !== nativeStyleValueKey(promo.effects))),
    ...resolvedGridPromos.flatMap(({ promo, nodes }) => nodes.filter(node => nativeStyleValueKey(node.layoutGrids) !== nativeStyleValueKey(promo.layoutGrids))),
  ];
  if (drifted.length) throw Error(`Nothing was changed. The new style would change "${drifted[0].name}" (${drifted[0].id}). Read the page and plan again.`);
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
    if (frame.numberOfFixedChildren) throw Error(`Nothing was changed. Auto Layout would change which layers of "${frame.name}" (${frame.id}) stay fixed. Read the page and plan again.`);
    // An earlier plan has no places. The frame itself may stand somewhere else.
    const places = new Map((conv.before_places || []).map(([id, ...place]) => [id, place])), left = new Set(places.keys());
    const moved = places.size && [frame, ...(frame.children || []).filter(layer => layer.visible !== false)].find(layer => {
      const place = left.delete(layer.id) && places.get(layer.id);
      return !place || ['x', 'y', 'width', 'height'].some((f, at) => (layer !== frame || at > 1) && Number.isFinite(place[at]) && !nativeRefactorClose(layer[f], place[at]));
    });
    if (moved || left.size) throw Error(`Nothing was changed. ${moved ? `"${moved.name}" (${moved.id}) has another place or size` : `"${frame.name}" (${frame.id}) has fewer layers`} than in the reading. Read the page and plan again.`);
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

  const cards = resolvedExtractions.flatMap(({ targets }) => targets.map(({ node }) => node));
  const takePictures = async (current = card => card) => {
    const until = Date.now() + 7000, found = new Map();
    for (const card of cards) found.set(card.id, await nativeRefactorPicture(current(card), until));
    return found;
  };
  const picturesBefore = await takePictures();
  const flowStarts = new Set((page.flowStartingPoints || []).map(start => start.nodeId));

  const undo = [];
  let lateChanges = () => [], refactor;
  // Figma puts each new layer on the page at once, so its way back is there before the next step can fail.
  const keptLayers = [];
  const remove = node => {
    const kept = nativeKeepOthers(page, [node]);
    if (kept) keptLayers.push(kept);
    node.remove();
  };
  const removeOnFailure = (node, inside) => { nativeDrew(node, inside); undo.push(() => { if (!node.removed) remove(node); }); return node; };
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
          // Figma keeps the variable of a radius at each corner, and a written value cuts it off.
          const names = b.field === 'cornerRadius' ? ['cornerRadius', 'topLeftRadius', 'topRightRadius', 'bottomRightRadius', 'bottomLeftRadius'] : [b.field];
          const prevIds = names.map(name => [name, node.boundVariables?.[name]?.id]).filter(([, id]) => id);
          undo.push(async () => {
            node.setBoundVariable(b.field, null);
            node[b.field] = prevVal;
            for (const [name, id] of prevIds) {
              const prevVar = varsById.get(id) || await api.getVariableByIdAsync(id);
              if (prevVar) node.setBoundVariable(name, prevVar);
            }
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
    const ownFrame = !compFrame;
    if (ownFrame && resolvedExtractions.length) {
      compFrame = removeOnFailure(typeof figma.createSection === 'function' ? figma.createSection() : figma.createFrame());
      page.appendChild(compFrame);
      compFrame.name = 'Refactored Components';
      compFrame.x = Math.min(0, ...page.children.filter(node => node.id !== compFrame.id).map(node => (node.absoluteBoundingBox || node).x)) - 80 - compFrame.width;
      compFrame.y = 0;
      try { compFrame.fills = []; } catch (_) {}
    }
    const createdInstances = [];
    const keptCards = [];
    const instanceOf = new Map(), drawn = [];
    const picturesUntil = Date.now() + 7000;
    const undoTo = async mark => { for (; undo.length > mark; undo.pop()) await undo[undo.length - 1](); };
    for (const { ext, template, targets } of resolvedExtractions) {
      const beforeComponent = undo.length;
      const instancesBefore = createdInstances.length;
      // The copy keeps the whole look of the card. A layer that an earlier extraction replaced lies hidden next to its instance.
      const replaced = template.children.map(layer => instanceOf.has(layer.id));
      const source = removeOnFailure(template.clone(), true);
      [...source.children].filter((layer, at) => replaced[at]).forEach(layer => layer.remove());
      // The layers of a group count their place from the page, so the group has to be at its start.
      Object.assign(source, { relativeTransform: [[1, 0, 0], [0, 1, 0]], layoutGrow: 0, layoutAlign: 'INHERIT' });
      let mainComp;
      if (template.type === 'GROUP') {
        // A group is only its layers and a few effects, so they go into an empty component.
        mainComp = removeOnFailure(figma.createComponent());
        mainComp.resize(source.width, source.height);
        mainComp.fills = [];
        mainComp.clipsContent = false;
        for (const f of ['opacity', 'blendMode', 'effects']) mainComp[f] = nativeCloneJson(source[f]);
        if (source.effectStyleId) await mainComp.setEffectStyleIdAsync(source.effectStyleId);
        for (const layer of [...source.children]) mainComp.appendChild(layer);
      } else mainComp = removeOnFailure(figma.createComponentFromNode(source), true);
      // The identity, the notes and the links belong to this one card.
      for (const key of mainComp.getPluginDataKeys()) mainComp.setPluginData(key, '');
      if (mainComp.annotations?.length) mainComp.annotations = [];
      if (mainComp.reactions?.length) await mainComp.setReactionsAsync([]);
      const top = Math.max(0, ...compFrame.children.map(node => node.y + node.height)) + 40;
      compFrame.appendChild(mainComp);
      mainComp.name = ext.component_name || 'RefactoredComponent';
      // A nested card that became an instance is copied with the mark that names its card.
      for (const layer of mainComp.findAll?.(node => node.type === 'INSTANCE') || []) if (layer.getPluginData?.('refactorTargetKey')) layer.setPluginData('refactorTargetKey', '');
      const mainKids = [...mainComp.children];
      let compSet = null;
      if (typeof figma.combineAsVariants === 'function') {
        mainComp.name = 'Variant=default';
        compSet = removeOnFailure(figma.combineAsVariants([mainComp], compFrame));
        compSet.name = ext.component_name;
      }
      Object.assign(compSet || mainComp, { x: 40, y: top });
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
        if (flowStarts.has(node.id)) {
          keptCards.push({ node_id: tgt.node_id, reason: 'A prototype flow starts at this card.' });
          continue;
        }
        const beforeCard = undo.length;
        const look = nativeRefactorLook(node, instanceOf);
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
        inst.name = node.name;
        inst.relativeTransform = relativeTransform;
        if (constraints) inst.constraints = constraints;
        // What belongs to this one card, and not to the component.
        nativeRefactorKeep(node, inst, instanceOf);
        if (node.devStatus) inst.devStatus = nativeCloneJson(node.devStatus);
        if (node.annotations?.length) inst.annotations = nativeCloneJson(node.annotations).map(({ label, ...note }) => note.labelMarkdown ? note : { label, ...note });
        if (node.reactions?.length) await inst.setReactionsAsync(nativeCloneJson(node.reactions).map(({ action, ...reaction }) => reaction));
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
        const { visible } = node;
        undo.push(() => {
          node.visible = visible;
          if (typeof parent.insertChild !== 'function') return;
          parent.insertChild(insertIndex, node);
          // A move up inside one parent counts the layer itself too, so it can end one place too low.
          const at = parent.children.findIndex(child => child.id === node.id);
          if (at !== insertIndex) parent.insertChild(2 * insertIndex - at, node);
        });
        node.visible = false;
        // Figma counts the fixed layers of a scrolling screen from the top, so the hidden card goes to the bottom.
        if (typeof parent.insertChild === 'function') parent.insertChild(0, node);
        // The card may have changed after the plan, and Figma may not pass everything on to an instance.
        const lost = nativeRefactorDifference(look, nativeRefactorLook(inst));
        const pair = lost ? null : nativeRefactorPair(picturesBefore.get(node.id), await nativeRefactorPicture(inst, picturesUntil));
        if (lost || (pair && pair[0] !== pair[1])) {
          await undoTo(beforeCard);
          keptCards.push({ node_id: tgt.node_id, reason: lost ? `An instance would change the ${lost}.` : 'The picture of the instance differs from the card.' });
          continue;
        }
        instanceOf.set(tgt.node_id, inst);
        createdInstances.push({ source_target: tgt.node_id, instance_id: inst.id, main_id: mainComp.id, component_set_id: compSet?.id || null });
      }
      if (createdInstances.length === instancesBefore) await undoTo(beforeComponent);
      else drawn.push(compSet || mainComp);
    }
    if (ownFrame && compFrame && !createdInstances.length) {
      remove(compFrame);
    } else if (createdInstances.length) {
      // The section grows down and to the left, away from the design on its right. It grows to the right when it would cover something on its left.
      const { x, width, height } = compFrame;
      const right = Math.max(width, ...compFrame.children.map(node => node.x + node.width + 40)), bottom = Math.max(height, ...compFrame.children.map(node => node.y + node.height + 40));
      undo.push(() => { compFrame.resizeWithoutConstraints(width, height); compFrame.x = x; });
      compFrame.resizeWithoutConstraints(right, bottom);
      const box = node => node.absoluteBoundingBox || node, at = box(compFrame), left = at.x + width - right;
      const covers = compFrame.parent.children.filter(node => node.id !== compFrame.id).map(box).some(other => other.x < at.x + width && other.x + other.width > left && other.y < at.y + bottom && other.y + other.height > at.y);
      if (!covers) compFrame.x = x + width - right;
    }

    // Stage 4: Freeform frames -> Auto Layout / GRID
    for (const { conv, frame } of resolvedLayouts) {
      const { width, height, layoutSizingHorizontal, layoutSizingVertical } = frame;
      const scalars = ['paddingTop', 'paddingRight', 'paddingBottom', 'paddingLeft', 'itemSpacing', 'counterAxisSpacing', 'primaryAxisAlignItems', 'counterAxisAlignItems', 'gridColumnGap', 'gridRowGap', 'minWidth', 'maxWidth', 'minHeight', 'maxHeight']
        .filter(f => frame[f] !== undefined).map(f => [f, frame[f]]);
      const put = (node, f, value) => { if (node[f] !== value) node[f] = value; };
      const variables = [];
      for (const f of ['width', 'height', ...scalars.map(([name]) => name)]) {
        const id = frame.boundVariables?.[f]?.id, variable = id && await figma.variables.getVariableByIdAsync(id);
        if (variable) variables.push([f, variable]);
      }
      // A resize or a new value cuts the variable off.
      const putVariables = names => {
        for (const [f, variable] of variables) if (names.includes(f) && frame.boundVariables?.[f]?.id !== variable.id) frame.setBoundVariable(f, variable);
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
        putVariables(['width', 'height']);
        put(frame, 'layoutSizingHorizontal', layoutSizingHorizontal);
        put(frame, 'layoutSizingVertical', layoutSizingVertical);
      });
      undo.push(() => { frame.layoutMode = 'NONE'; });
      for (const [f, value] of scalars) undo.push(() => { put(frame, f, value); putVariables([f]); });
      const ordered = conv.ordered_children.map(cid => instanceOf.get(cid) || (frame.children || []).find(c => c.id === cid)).filter(Boolean);
      for (const child of ordered) frame.appendChild(child);
      const pad = conv.padding || [0, 0, 0, 0];
      ['paddingTop', 'paddingRight', 'paddingBottom', 'paddingLeft'].forEach((f, at) => put(frame, f, pad[at] || 0));
      frame.layoutMode = conv.direction;
      // Auto Layout starts to hug the layers. The frame keeps its size, and only a fixed width can wrap.
      // It also ends the hugging, so it runs when the size is still the same: the gap would widen the frame.
      if (typeof frame.resize === 'function') frame.resize(width, height);
      putVariables(['width', 'height']);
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
        if ('gridColumnGap' in frame) put(frame, 'gridColumnGap', conv.column_gap ?? conv.gap ?? 0);
        if ('gridRowGap' in frame) put(frame, 'gridRowGap', conv.row_gap ?? conv.gap ?? 0);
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
        put(frame, 'itemSpacing', conv.gap || 0);
        if (conv.wrap === true && conv.direction === 'HORIZONTAL' && 'layoutWrap' in frame) {
          frame.layoutWrap = 'WRAP';
          if (Number.isFinite(conv.counter_axis_spacing) && 'counterAxisSpacing' in frame) {
            put(frame, 'counterAxisSpacing', conv.counter_axis_spacing);
          }
        }
      }
      // A frame that had Auto Layout before keeps the settings of that time.
      put(frame, 'primaryAxisAlignItems', conv.primary_axis_align || 'MIN');
      put(frame, 'counterAxisAlignItems', conv.counter_axis_align || 'MIN');
      if ('layoutSizingHorizontal' in frame) frame.layoutSizingHorizontal = conv.sizing_horizontal || layoutSizingHorizontal;
      if ('layoutSizingVertical' in frame) frame.layoutSizingVertical = conv.sizing_vertical || layoutSizingVertical;
      for (const [planKey, figmaKey] of [['min_width', 'minWidth'], ['max_width', 'maxWidth'], ['min_height', 'minHeight'], ['max_height', 'maxHeight']]) {
        if (Number.isFinite(conv[planKey]) && figmaKey in frame) put(frame, figmaKey, conv[planKey]);
      }
    }

    // Only what this run wrote. A new style or a changed style value shows in the texts and frames that use it.
    const bound = (node, { field, paint_index = 0 }) => field === 'fills' || field === 'strokes' ? node[field][paint_index].boundVariables?.color?.id
      : (field === 'cornerRadius' ? ['cornerRadius', 'topLeftRadius', 'topRightRadius', 'bottomRightRadius', 'bottomLeftRadius'] : [field]).map(name => node.boundVariables?.[name]?.id);
    // A value that a style or a variable gives belongs to that style or variable. The link to it stays in the look.
    const given = { fillStyleId: ['fills'], strokeStyleId: ['strokes'], effectStyleId: ['effects'], gridStyleId: ['layoutGrids'],
      textStyleId: ['fontName', 'fontSize', 'lineHeight', 'letterSpacing', 'textCase', 'textDecoration', 'paragraphSpacing', 'paragraphIndent', 'listSpacing', 'hangingPunctuation', 'hangingList', 'leadingTrim'] };
    // Figma links each corner, each side and each part of a font, but the look also has their common value.
    const shown = field => /Radius$/.test(field) ? 'cornerRadius' : /^stroke.*Weight$/.test(field) ? 'strokeWeight' : /^font(Family|Style|Weight)$/.test(field) ? 'fontName' : field;
    const own = look => {
      const gone = new Set([...Object.keys(given).filter(id => look[id]).flatMap(id => given[id]), ...Object.keys(look.boundVariables || {}).flatMap(field => [field, shown(field)])]);
      return Object.fromEntries(Object.entries(look).filter(([field]) => !gone.has(field)));
    };
    // Sizes and places follow from the layers around, such as a new layer in the same Auto Layout. The points of an icon follow its size.
    const settled = (node, inside) => {
      const { place, size, vectorNetwork, runs, ...look } = nativeLayerLook(node);
      if (inside !== true) delete look.layoutSizingHorizontal, delete look.layoutSizingVertical;
      if (runs) delete look.fills;
      return [own(look), runs?.map(own), ...['locked', 'exportSettings', 'annotations', 'reactions', 'devStatus'].map(field => node[field]), (node.children || []).map(child => settled(child, true))];
    };
    const layoutFields = conv => Object.fromEntries(['layoutMode', 'paddingTop', 'paddingRight', 'paddingBottom', 'paddingLeft', 'primaryAxisAlignItems', 'counterAxisAlignItems', 'layoutSizingHorizontal', 'layoutSizingVertical',
      ...(conv.direction === 'GRID' ? ['gridRowCount', 'gridColumnCount', 'gridRowGap', 'gridColumnGap', ...(conv.grid_row_sizes?.length ? ['gridRowSizes'] : []), ...(conv.grid_column_sizes?.length ? ['gridColumnSizes'] : [])]
        : ['itemSpacing', ...(conv.wrap === true && conv.direction === 'HORIZONTAL' ? ['layoutWrap', 'counterAxisSpacing'] : [])]),
      ...[['min_width', 'minWidth'], ['max_width', 'maxWidth'], ['min_height', 'minHeight'], ['max_height', 'maxHeight']].filter(([key]) => Number.isFinite(conv[key])).map(([, field]) => field)].map(field => [field, null]));
    const styled = (promos, field, read) => promos.flatMap(({ nodes }) => nodes.map(node => ({ node, field, read: () => read(node) })));
    lateChanges = nativeLateChanges([
      ...resolvedBindings.map(({ b, node }) => ({ node, field: b.field, read: () => bound(node, b) || null })),
      ...ref.variable_promotions.map(({ token_name }) => existingVars.get(token_name)).filter(variable => !existingVarsList.includes(variable))
        .map(variable => ({ variable_id: variable.id, field: variable.name, read: () => variable.valuesByMode[collection.defaultModeId] })),
      ...styled(resolvedTextPromos, 'textStyleId', node => [node.textStyleId, node.fontName, node.fontSize, node.lineHeight, node.letterSpacing]),
      ...styled(resolvedEffectPromos, 'effectStyleId', node => [node.effectStyleId, node.effects]),
      ...styled(resolvedGridPromos, 'gridStyleId', node => [node.gridStyleId, node.layoutGrids]),
      ...[...drawn, ...instanceOf.values()].map(node => ({ node, field: node.type.toLowerCase(), read: () => settled(node) })),
      ...cards.filter(card => instanceOf.has(card.id)).map(node => ({ node, field: 'visible', read: () => node.visible })),
      ...resolvedLayouts.map(({ conv, frame }) => {
        const planned = new Set(conv.ordered_children.map(id => instanceOf.get(id)?.id || id));
        return { node: frame, field: 'layoutMode', read: () => [nativeUnusual(field => frame[field], layoutFields(conv)),
          frame.children.filter(child => planned.has(child.id)).map(child => [child.id, ...(conv.direction === 'GRID' ? [child.gridRowAnchorIndex, child.gridColumnAnchorIndex] : [])])] };
      }),
    ]);
    // Every step is done, so these are the pictures that the person gets.
    const picturesAfter = await takePictures(card => instanceOf.get(card.id) || card);
    const pictures = Object.fromEntries(cards.map(({ id }) => [id, nativeRefactorPair(picturesBefore.get(id), picturesAfter.get(id))]).filter(([, pair]) => pair));

    refactor = {
      schema: NATIVE_REFACTOR_SCHEMA,
      collection_id: collection ? collection.id : null,
      text_styles: promotedTextStyleIds,
      effect_styles: promotedEffectStyleIds,
      grid_styles: promotedGridStyleIds,
      instances: createdInstances,
      kept_cards: keptCards,
      pictures,
      auto_layout_frames: resolvedLayouts.map(({ conv }) => conv.frame_id),
    };
    const readback = await nativeEditDiscovery(figma, plan);
    const expertReadback = await readNativeExpertReadback(figma, page);
    if (lateChanges().length) throw null;
    return {
      ...readback,
      expert_readback: expertReadback,
      refactor,
      native_edit: { plan_sha256: NATIVE_EDIT_SHA256, applied: true, operation: 'apply' },
    };
  } catch (error) {
    // The way back would overwrite what the person has just changed.
    const late = lateChanges();
    if (late.length) {
      const conflict = nativeLateError(figma, late, true, error ? String(error.message || error) : '');
      conflict.readback.refactor = refactor;
      throw conflict;
    }
    error.rollback_conflicts = [];
    for (const restore of undo.reverse()) {
      try { await restore(); } catch (conflict) { error.rollback_conflicts.push(String(conflict?.message || conflict)); }
    }
    error.rollback_conflicts.push(...keptLayers);
    throw error;
  }
}
