function reviewPaint(hex) {
  const [r,g,b] = hex.slice(1).match(/../g).map(pair => parseInt(pair,16) / 255);
  return [{type:'SOLID', color:{r,g,b}}];
}

async function platformReview(figma, plan, operation, finish) {
  const graph = plan.platform_review, page = figma.currentPage;
  const marker = 'platformReview_' + graph.id.replace(/-/g, '_');
  const version = graph.sha256 + (graph.large ? ':large' : ':regular');
  const font = {family:'Noto Sans KR', style:'Regular'};
  const items = Object.entries(graph.platforms);
  const original = page.getPluginData(marker);
  const previous = original ? JSON.parse(original) : null;
  const roots = page.children.filter(node => node.getPluginData(marker));
  const scope = () => {
    nativeEditScope(figma, plan);
    designAssert(page.getPluginData(marker) === original, 'Platform baseline changed');
  };
  const desired = (platform, role) => {
    const spec = graph.platforms[platform];
    return role === 'amount' ? Math.round(28 * (graph.large ? spec.large : 1)) : spec.tokens[role].toUpperCase();
  };
  const read = (node, role) => {
    if (role === 'amount') return node.fontSize;
    const paint = node.fills;
    if (!Array.isArray(paint) || paint.length !== 1 || paint[0].type !== 'SOLID' || paint[0].boundVariables?.color ||
        paint[0].visible === false || (paint[0].opacity ?? 1) !== 1 || node.fillStyleId) return null;
    return nativeFirstSolidHex(paint);
  };
  const write = (node, role, value) => {
    if (role === 'amount') node.fontSize = value;
    else node.fills = reviewPaint(value);
  };
  const linked = async records => {
    const observations = [];
    for (const use of records) {
      const instance = await figma.getNodeByIdAsync(use.id);
      const main = instance?.type === 'INSTANCE' ? await instance.getMainComponentAsync() : null;
      observations.push({...use, actual:main?.id || null, linked:main?.id === use.main &&
        instance.parent.id === use.parent && designAncestor(instance, page)});
    }
    return observations;
  };
  const summary = {plan:graph.plan, graph_sha256:graph.sha256, authored:true, present:'unverified',
    evidence:graph.evidence || {}, frames:[], conflicts:[], revalidate:[]};
  if (previous) {
    designAssert(previous.page === page.id && previous.structure === graph.structure &&
      nativeEditEqual(roots.map(node => node.id).sort(), [...previous.roots].sort()), 'Platform structure or root ownership changed');
    summary.frames = previous.frames;
    summary.instances = await linked(previous.instances);
    designAssert(summary.instances.every(row => row.linked), 'Changed main or instance ancestry');
    const fields = [];
    for (const field of previous.fields) {
      const node = await figma.getNodeByIdAsync(field.id);
      designAssert(node && node.parent.id === field.parent && designAncestor(node,page), 'Missing platform field');
      fields.push({node, field, candidate:desired(field.platform,field.role)});
    }
    const compare = () => {
      scope();
      summary.conflicts = [];
      for (const {node,field,candidate} of fields) {
        const current = read(node,field.role);
        if (field.value !== current || (field.role === 'amount' && node.boundVariables?.fontSize)) summary.conflicts.push({...field, current, candidate});
      }
    };
    compare();
    const changes = fields.filter(({field,candidate}) => candidate !== field.value);
    summary.revalidate = [...new Set(changes.map(row => row.field.platform))];
    if (operation === 'apply' && previous.version !== version) {
      designAssert(graph.approved === previous.version.split(':')[0], 'Recheck last approved graph revision');
      if (changes.some(row => row.node.type === 'TEXT')) await figma.loadFontAsync(font);
      compare();
      if (!summary.conflicts.length) {
        const done = [];
        try {
          for (const change of changes) {
            const {node,field,candidate} = change;
            write(node,field.role,candidate);
            done.push(change);
            designAssert(read(node,field.role) === candidate, 'Platform getter differs');
            if (field.role === 'amount') designAssert(node.x + node.width <= node.parent.width, 'Total does not fit');
          }
          scope();
          page.setPluginData(marker,JSON.stringify({...previous,version,
            fields:fields.map(({field,candidate}) => ({...field,value:candidate}))}));
        } catch (error) {
          for (const {node,field,candidate} of done.reverse()) {
            if (read(node,field.role) === candidate) write(node,field.role,field.value);
          }
          throw error;
        }
      }
    }
    summary.fields = fields.map(({node,field,candidate}) => ({...field, current:read(node,field.role),candidate}));
    summary.status = summary.conflicts.length ? 'conflict' : summary.fields.every(row => row.current === row.candidate) ? 'current' : 'pending';
    return finish(summary, nativeLateChanges(changes.map(({node,field}) => ({node, field:field.role, read:() => read(node,field.role)}))));
  }
  designAssert(!roots.length && !graph.approved, 'Review ownership missing');
  if (operation === 'read') return finish({...summary,status:'missing'});
  await figma.loadFontAsync(font);
  scope();
  const created = [], fields = [], instances = [], starts = [];
  let exposed = false, result, changed;
  let x = page.children.map(node => node.absoluteBoundingBox || node).reduce((edge,box) => Math.max(edge,box.x + box.width + 96),0);
  const track = (node,platform,role) => {
    const value = desired(platform,role);
    write(node,role,value);
    designAssert(read(node,role) === value, 'Platform getter differs');
    fields.push({id:node.id,parent:node.parent.id,platform,role,value});
  };
  const text = (parent,value,left,y,size,color) => {
    const node = figma.createText();
    parent.appendChild(node);
    node.fontName = font;
    node.fontSize = size;
    node.characters = value;
    node.x = left;
    node.y = y;
    node.fills = reviewPaint(color);
    return node;
  };
  const frame = (name,y,width,height) => {
    const root = figma.createFrame();
    created.push(root);
    root.setPluginData(marker, name);
    root.name = name;
    root.resize(width,height);
    root.x = x;
    root.y = y;
    return root;
  };
  try {
    for (const [platform,spec] of items) {
      const {tokens,width} = spec, left = spec.layout === 'center' ? 88 : 24;
      const names = {...graph.roles,'1박':'1박','2박':'2박'};
      const library = frame(platform + ' · ' + graph.plan + ' · Components',0,width,478);
      track(library,platform,'surface');
      text(library,graph.plan + ' · ' + platform,24,18,17,tokens.ink);
      const note = text(library,graph.note,24,52,12,tokens.ink);
      note.textAutoResize = 'HEIGHT';
      note.resize(width-48,76);
      track(note,platform,'ink');
      const masters = new Map();
      for (const action of new Set(['edit', ...graph.steps.slice(1).map(step => step.action)])) {
        const main = figma.createComponent();
        library.appendChild(main);
        main.name = platform + '/' + spec.control + '/' + action;
        main.resize(width-2*left,48);
        main.x = left;
        main.y = 126 + masters.size * 62;
        main.cornerRadius = spec.control === 'filter-chip' ? 24 : tokens.radius;
        track(main,platform,'accent');
        const label = text(main,names[action],0,11,16,'#FFFFFF');
        label.x = (main.width-label.width)/2;
        masters.set(action,main);
      }
      const screens = graph.steps.map((step,index) => {
        const root = frame(platform + ' · ' + (index+1) + ' · ' + step.state,530+index*620,width,560);
        track(root,platform,'surface');
        const top = spec.layout === 'safe-area' ? 58 : 32;
        track(text(root,spec.navigation + ' · ' + graph.plan,left,top,14,tokens.ink),platform,'ink');
        track(text(root,names.title,left,top+42,28,tokens.ink),platform,'ink');
        track(text(root,step.state,left,top+108,18,tokens.ink),platform,'ink');
        track(text(root,step.dates,left,top+148,18,tokens.ink),platform,'ink');
        track(text(root,names.summary,left,top+224,16,tokens.ink),platform,'ink');
        const amount = text(root,step.amount,left,top+258,28,tokens.ink);
        track(amount,platform,'ink');
        track(amount,platform,'amount');
        designAssert(amount.width <= width-2*left, 'Total does not fit');
        summary.frames.push({platform,index,id:root.id});
        return root;
      });
      for (const [index,screen] of screens.entries()) {
        const action = graph.steps[index+1]?.action || 'edit';
        const main = masters.get(action);
        const button = main.createInstance();
        screen.appendChild(button);
        button.x = left;
        button.y = 438;
        const to = screens[index+1] || screens[graph.steps.map(step => step.action).lastIndexOf('edit')] || screens[0];
        const reactions = [{trigger:{type:'ON_CLICK'}, actions:[{type:'NODE', navigation:'NAVIGATE',destinationId:to.id,transition:null}]}];
        exposed = true;
        await button.setReactionsAsync(reactions);
        scope();
        designAssert(button.reactions[0]?.actions?.[0]?.destinationId === to.id, 'Missing action');
        instances.push({id:button.id,main:main.id,parent:screen.id});
      }
      starts.push({nodeId:screens[0].id,name:platform + ' · ' + graph.plan});
      x += width + 96;
    }
    changed = nativeLateChanges(created.flatMap(nativeLateTree));
    summary.instances = await linked(instances);
    scope();
    designAssert(summary.instances.every(item => item.linked), 'Missing component link');
    designStarts(page,starts);
    page.setPluginData(marker,JSON.stringify({page:page.id,version,structure:graph.structure,frames:summary.frames,
      roots:created.map(root => root.id),fields,instances}));
    result = {...summary,fields,status:'created',revalidate:Object.keys(graph.platforms)};
  } catch (error) {
    if (exposed) {
      error.rollback_conflicts = created.map(root => ({node_id:root.id,reason:'Inspect partial review after async write'}));
      throw error;
    }
    const owned = new Set(created.map(root => root.id));
    page.flowStartingPoints = page.flowStartingPoints.filter(row => !owned.has(row.nodeId));
    for (const root of created.reverse()) if (root.parent?.id === page.id && root.getPluginData(marker)) root.remove();
    throw error;
  }
  const changedStarts = nativeLateChanges(starts.map(start => designStartRow(page, start.nodeId)));
  return finish(result, () => [...changed(), ...changedStarts()]);
}
