async function componentLab(figma, plan, operation, finish) {
  const {mapping, modes} = plan.component_lab;
  const page = figma.currentPage, marker = 'flowComponentReview';
  const key = mapping.revision;
  const current = () => page.children.filter(node => node.getPluginData(marker) === key);
  const baseline = page.getPluginData(marker);
  const roots = current(), created = [];
  const value = (group, field) => modes.Light[group][field].$value;
  const paint = name => reviewPaint(value('color', name));
  const inspect = async () => {
    nativeEditScope(figma, plan);
    const stored = JSON.parse(page.getPluginData(marker) || 'null');
    const targets = current();
    designAssert(stored?.revision === key && stored.page === page.id &&
      nativeEditEqual(targets.map(node => node.id).sort(),[...stored.roots].sort()), 'Component scope changed');
    const instances = [], variants = [];
    for (const root of targets) {
      for (const node of root.findAll(n => ['COMPONENT','INSTANCE'].includes(n.type))) {
        if (node.type === 'COMPONENT') {
          const candidates=[];
          const slot = (target,field,token) => candidates.push({node:target.id,field,token,before:graphSyncFieldValue(target,field)});
          const button = /^Variant=(primary|secondary|ghost|destructive), Size=(sm|md|lg), State=/.exec(node.name);
          if (button) {
            slot(node,'height','size/element-'+button[2]);
            slot(node,'borderRadius','radius/element');
            if (button[1] === 'primary') slot(node,'backgroundColor','button/primary');
            if (button[1] === 'destructive') slot(node,'backgroundColor','color/error');
            slot(node.children[0],'color','color/'+(button[1] === 'primary' ? 'on-accent' :
              button[1] === 'destructive' ? 'on-error' : 'text-primary'));
          }
          if (node.name === 'TableRow') {
            slot(node,'gap','spacing/6');
            slot(node,'backgroundColor','color/background-surface');
          }
          variants.push({id:node.id, set:node.parent.id, name:node.name, fields:node.boundVariables,
            binding_candidates:candidates,
            fill:node.fills?.[0]?.boundVariables?.color?.id || null});
        } else {
          const ancestors = [];
          for (let p = node.parent; p && p.id !== root.id; p = p.parent) ancestors.push(p.id);
          instances.push({id:node.id, main:(await node.getMainComponentAsync())?.id, ancestors, root:root.id});
        }
      }
    }
    nativeEditScope(figma, plan);
    const actual = new Set(variants.map(item => item.id));
    designAssert(instances.every(row => actual.has(row.main)) && stored.mains.every(id => actual.has(id)),
      'Missing local master or changed ancestry');
    if (stored.uses) designAssert(nativeEditEqual(instances,stored.uses), 'Component use or nesting changed');
    return {revision:key, interpreted:mapping.interpreted, variants, instances, screens:stored.screens,
      tokens_resolved:true, variables_created:0, consumers_bound:variants.filter(row => row.fill).length,
      live_bindings:'pending-adoption-readback', present:'unverified'};
  };
  if (baseline || roots.length) return finish(await inspect());
  if (operation === 'read') return finish({revision:key,status:'missing'});
  const font = {family:'Noto Sans KR', style:'Regular'};
  await figma.loadFontAsync(font);
  const check = () => {
    nativeEditScope(figma, plan);
    designAssert(page.getPluginData(marker) === baseline, 'Component review changed during preparation');
  };
  check();
  const start = page.children.map(node => node.absoluteBoundingBox || node).reduce((x,box) => Math.max(x,box.x + box.width + 100),0);
  const masters = new Map(), screens = [];
  const frame = (name,x,y,w,h) => {
    const node = figma.createFrame();
    created.push(node);
    node.setPluginData(marker,key);
    node.name=name; node.resize(w,h); node.x=x; node.y=y;
    node.fills = paint('background-body');
    return node;
  };
  const text = (parent, str, x, y, size=14, color='text-primary') => {
    const label = figma.createText();
    parent.appendChild(label);
    label.fontName = font; label.fontSize = size; label.characters = str;
    label.x=x; label.y=y; label.fills=paint(color);
    return label;
  };
  const use = (parent, id, x,y) => {
    const instance = masters.get(id).createInstance();
    parent.appendChild(instance);
    instance.x=x; instance.y=y;
    return instance;
  };
  let exposed = false, result, changed;
  const navigate = async (node,target,navigation='NAVIGATE') => {
    const action = target ? {type:'NODE',navigation,destinationId:target.id,transition:null} : {type:'CLOSE'};
    exposed = true;
    await node.setReactionsAsync([{trigger:{type:'ON_CLICK'}, actions:[action]}]);
    check();
    const actual = node.reactions[0]?.actions?.[0];
    designAssert(actual?.type === action.type && (!target || actual.destinationId === target.id),
      'Prototype getter differs');
  };
  try {
    const board = frame('Astryx · Kyoto · Components',start,0,1460,2080);
    text(board,'Button · ' + key.slice(0,12),32,24,24);
    text(board,'색상과 크기는 코드에서 추출했습니다. 구성과 배치는 예시입니다. 소리와 고급 모션은 검증하지 않았습니다.',32,68);
    const main = (id,w,h) => {
      const node = figma.createComponent();
      board.appendChild(node); node.name=id; node.resize(w,h);
      node.cornerRadius=value('radius','element'); node.fills=paint('background-surface');
      masters.set(id,node);
      return node;
    };
    const variants = [];
    const props = mapping.props;
    for (const variant of props.variant) for (const size of props.size) for (const state of props.state) {
      const height = value('size','element-' + size);
      const node = main([variant,size,state].join('/'),192,height);
      node.name = 'Variant=' + variant + ', Size=' + size + ', State=' + state;
      node.x = 24 + props.variant.indexOf(variant) * 224;
      node.y = 24 + (props.size.indexOf(size) * 3 + props.state.indexOf(state)) * 60;
      node.fills = variant === 'ghost' ? [] : paint(variant === 'primary' ? 'accent' : variant === 'destructive' ? 'error' : 'background-surface');
      node.opacity=state === 'disabled' ? 0.48 : 1;
      const label = text(node,state === 'loading' ? '처리 중' : variant,16,(height-20)/2,13,
        variant === 'primary' ? 'on-accent' : variant === 'destructive' ? 'on-error' : 'text-primary');
      label.name='Label';
      variants.push(node);
    }
    const set = figma.combineAsVariants(variants,board);
    set.name=mapping.export; set.x=32; set.y=110;
    const labelKey = set.addComponentProperty('Label','TEXT','확인');
    for (const node of variants) node.children[0].componentPropertyReferences={characters:labelKey};
    const control = (parent,label,x,y,id='primary/md/default') => {
      const button = use(parent,id,x,y);
      button.setProperties({[labelKey]:label});
      return button;
    };
    let top=120;
    for (const state of ['기본','초점','오류','비활성']) {
      const input=main('Input/'+state,300,44);
      input.x=1000;input.y=top;
      input.strokes=paint(state==='오류'?'error':state==='초점'?'accent':'text-primary');
      input.opacity=state==='비활성'?0.5:1;
      text(input,'여행 메모 · '+state,14,11);
      const field=main('Field/'+state,332,100);
      field.x=1000;field.y=top+60;
      use(field,'Input/'+state,16,12);
      const hint=text(field,'메모를 입력하세요',16,64,13,'error');
      const help=field.addComponentProperty('Help','BOOLEAN',state==='오류');
      hint.componentPropertyReferences={visible:help};
      top+=190;
    }
    const cell=main('TableCell',160,44);cell.x=32;cell.y=860;
    text(cell,'배포 요청',16,11);
    const row=main('TableRow',360,60);row.x=32;row.y=930;
    row.layoutMode='HORIZONTAL';
    row.primaryAxisSizingMode='FIXED';
    row.counterAxisSizingMode='FIXED';
    row.paddingLeft=8;row.paddingRight=8;row.counterAxisAlignItems='CENTER';
    row.itemSpacing=value('spacing','6');
    use(row,'TableCell',8,8);
    const extra=use(row,'TableCell',184,8);
    const selectedMark=text(row,'선택됨',0,0,12,'accent');
    selectedMark.layoutPositioning='ABSOLUTE';selectedMark.x=236;selectedMark.y=20;
    const selected=row.addComponentProperty('Selected','BOOLEAN',false);
    selectedMark.componentPropertyReferences={visible:selected};
    const column=row.addComponentProperty('Column','BOOLEAN',true);
    extra.componentPropertyReferences={visible:column};
    const side=main('SideNav',176,300);side.x=32;side.y=1020;
    text(side,'검토 대기',18,24);text(side,'승인 기록',18,70);
    const shell=main('AppShell',208,340);shell.x=264;shell.y=1020;
    use(shell,'SideNav',16,20);
    const dialog=main('Dialog',380,180);dialog.x=520;dialog.y=1020;
    text(dialog,'배포를 승인할까요?',24,24,20);
    text(dialog,'승인 후 기록에서 확인할 수 있습니다.',24,92);
    for (const family of ['Checkbox','Radio']) {
      const controls=['선택 안 함','선택','비활성'].map((state,index)=>{
        const n=main(family+'/'+state,180,40);
        n.name='State='+state;n.x=24;n.y=24+index*56;
        const glyph=family==='Radio' ? ['○ ','● ','○ '] : ['□ ','■ ','□ '];
        text(n,glyph[index]+state,12,9);
        if (index===2) n.opacity=0.5;
        return n;
      });
      const group=figma.combineAsVariants(controls,board);
      group.name=family;group.x=family==='Radio'?300:32;group.y=1420;
      await navigate(controls[0],controls[1],'CHANGE_TO');
      await navigate(controls[1],controls[0],'CHANGE_TO');
    }
    const states=['기본','초점','오류','비활성'];
    const mobile=states.map((state,index)=>{
      const screen=frame('Kyoto · '+state,start+1540+index*430,0,390,650);
      text(screen,'교토 여행 노트',24,42,24);
      use(screen,'Field/'+state,24,108);
      use(screen,'Checkbox/선택 안 함',24,240);
      use(screen,'Radio/선택 안 함',24,304);
      return screen;
    });
    const desktop=['검토 대기','상세','승인 완료','승인 기록'].map((state,index)=>{
      const screen=frame('Astryx · '+state,start+1540+(index%2)*906,760+Math.floor(index/2)*620,856,560);
      use(screen,'AppShell',24,30);text(screen,state,280,52,28);
      const entry=use(screen,'TableRow',280,126);
      entry.setProperties({[column]:index!==1,[selected]:index===1});
      return screen;
    });
    const overlay=frame('배포 확인',start+3380,760,428,320);
    use(overlay,'Dialog',24,24);
    for (const [index,screen] of mobile.entries()) {
      await navigate(control(screen,'다음 상태',24,428),mobile[(index+1)%mobile.length]);
    }
    await navigate(control(desktop[0],'상세 보기',280,240),desktop[1]);
    await navigate(control(desktop[1],'승인',280,240),overlay,'OVERLAY');
    await navigate(control(overlay,'취소',24,232,'secondary/md/default'),null);
    await navigate(control(overlay,'승인 확정',224,232),desktop[2]);
    await navigate(control(desktop[2],'승인 기록 보기',280,240),desktop[3]);
    await navigate(control(desktop[3],'검토 대기로',280,240),desktop[0]);
    screens.push(...[...mobile,...desktop,overlay].map(n=>({id:n.id,name:n.name})));
    designStarts(page,[mobile[0],desktop[0]].map(n=>({nodeId:n.id,name:n.name})));
    const owner = {revision:key,page:page.id,roots:created.map(n=>n.id),mains:[...masters.values()].map(n=>n.id),screens};
    page.setPluginData(marker,JSON.stringify(owner));
    changed=nativeLateChanges([...created.flatMap(nativeLateTree),...[mobile[0],desktop[0]].map(n=>designStartRow(page,n.id))]);
    result=await inspect();
    page.setPluginData(marker,JSON.stringify({...owner,uses:result.instances}));
  } catch (error) {
    if (exposed) {
      error.rollback_conflicts=created.map(n=>({node_id:n.id,reason:'Inspect partial workbench after async write'}));
      throw error;
    }
    const ids=new Set(created.map(n=>n.id));
    page.flowStartingPoints=page.flowStartingPoints.filter(row=>!ids.has(row.nodeId));
    for (const node of created.reverse()) if (node.parent?.id===page.id && node.getPluginData(marker)===key) node.remove();
    page.setPluginData(marker,baseline);
    throw error;
  }
  return finish(result, changed);
}
