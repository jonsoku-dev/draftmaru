/* native appearance: begin editPolicy */
const EDIT_POLICY = {
  "maxEdits": 32,
  "fields": [
    "fontSize",
    "fontFamily",
    "paddingLeft",
    "paddingRight",
    "backgroundColor",
    "color",
    "borderRadius"
  ]
};
/* native appearance: end editPolicy */
/* Data-only native mutation. The canonical graph is never read or changed here. */
const nativeEditReceiptSchema = 'draftmaru-native-edit-receipt-v1';
const nativeEditFields = new Set(EDIT_POLICY.fields);
const nativeEditClone = nativeCloneJson;
// Desktop stores FLOAT operands in binary32. An epsilon can merge adjacent values.
function nativeEditFloatEqual(a, b) {
  if (typeof a !== 'number' || typeof b !== 'number') return false;
  const stored = Math.fround(a);
  return Number.isFinite(stored) && stored === Math.fround(b);
}
function nativeEditJobEqual(job, a, b) {
  return job.variable?.resolvedType === 'FLOAT' ? nativeEditFloatEqual(a, b) : nativeEditEqual(a, b);
}
function nativeEditEqual(a,b) {
  if(a&&b&&['r','g','b'].every(key=>typeof a[key]==='number'&&typeof b[key]==='number')&&[a,b].every(value=>Object.keys(value).every(key=>['r','g','b','a'].includes(key))))return ['r','g','b','a'].every(key=>Math.abs((a[key]??1)-(b[key]??1))<0.000001);
  if(typeof a==='number'&&typeof b==='number')return Number.isFinite(a)&&Number.isFinite(b)&&Math.abs(a-b)<0.000001;
  if(a&&b&&typeof a==='object'&&typeof b==='object'){
    const left=Object.keys(a).sort(),right=Object.keys(b).sort();return JSON.stringify(left)===JSON.stringify(right)&&left.every(key=>nativeEditEqual(a[key],b[key]));
  }
  return a===b;
}
function nativeEditScope(figma,plan) {
  if(figma.fileKey!==plan.file_key||figma.currentPage?.id!==plan.page_id)throw Error('Wrong native edit file or page');
}
const nativeEditRefusal='Native edit changes only a declared local main component on this page and the text in it. Change this layer with tools/design_ops.py run';
function nativeEditOwner(node,plan,mainId) {
  let main=null,page=null;
  for(let current=node;current;current=current.parent){
    if(current.type==='INSTANCE')throw Error('Native edit cannot mutate instance overrides. Change this layer with tools/design_ops.py run');
    if(current.type==='COMPONENT'){
      if(main)throw Error('Nested component targets are not admitted');
      main=current;
    }
    if(current.type==='PAGE'){page=current;break;}
  }
  if(page?.id!==plan.page_id||!main||main.remote===true||main.id!==(mainId||node.id))throw Error(nativeEditRefusal);
  return main;
}
function nativeEditValue(node,field) {
  if(field==='backgroundColor'||field==='color'){
    const fills=node.fills;
    if(!Array.isArray(fills)||fills.length!==1||fills[0].type!=='SOLID'||fills[0].visible===false)throw Error('Single visible SOLID native fill required');
    return {...fills[0].color,a:fills[0].opacity??1};
  }
  if(field==='fontFamily'){
    if(!node.fontName||typeof node.fontName==='symbol'||typeof node.fontName.family!=='string')throw Error('Uniform existing native font required');
    return node.fontName.family;
  }
  const value=node[field==='borderRadius'?'cornerRadius':field];
  if(typeof value!=='number'||!Number.isFinite(value))throw Error('Finite uniform native property required');
  if(field==='borderRadius'&&['topLeftRadius','topRightRadius','bottomLeftRadius','bottomRightRadius'].some(key=>node[key]!==value))throw Error('Uniform native corners required');
  return value;
}
const nativeEditFontFields=['fontName','fontSize','textDecoration','letterSpacing','lineHeight','paragraphIndent','paragraphSpacing','leadingTrim','listSpacing','textCase'];
const nativeEditTextBindings=['fontFamily','fontSize','fontStyle','fontWeight','letterSpacing','lineHeight','paragraphSpacing','paragraphIndent'];
function nativeEditRaw(job) {
  if(job.variable)return nativeEditClone(job.variable.valuesByMode[job.edit.mode_id]);
  const node=job.node,field=job.edit.field;
  if(field==='backgroundColor'||field==='color'){
    if(node.fillStyleId!==undefined&&(typeof node.fillStyleId!=='string'||node.fillStyleId!==''))throw Error('Style-backed or mixed native fill cannot be edited');
    return {fills:nativeEditClone(node.fills),fillStyleId:node.fillStyleId??''};
  }
  if(field.startsWith('font')){
    if(typeof node.textStyleId!=='string')throw Error('Uniform text style identity required');
    const profile={},bindings={};
    for(const key of nativeEditFontFields)if(key in node){if(typeof node[key]==='symbol'||node[key]===undefined)throw Error('Mixed or unavailable typography cannot be edited');profile[key]=nativeEditClone(node[key]);}
    for(const key of nativeEditTextBindings){const binding=node.getRangeBoundVariable(0,node.characters.length,key);if(typeof binding==='symbol')throw Error('Mixed typography binding cannot be edited');if(binding)bindings[key]=nativeEditClone(binding);}
    return {styleId:node.textStyleId||'',profile,bindings};
  }
  const keys=field==='borderRadius'?(node.boundVariables?.cornerRadius?['cornerRadius']:['topLeftRadius','topRightRadius','bottomLeftRadius','bottomRightRadius']):[field];
  return {value:nativeEditValue(node,field),bindings:Object.fromEntries(keys.map(key=>[key,nativeEditClone(node.boundVariables?.[key]||null)]))};
}
function nativeEditValid(value,field) {
  if(field==='fontFamily')return typeof value==='string'&&value.trim()===value&&value.length>0&&value.length<=200&&!/[,;:{}\\"'<>/\u0000-\u001f\u0085]/.test(value);
  if(field==='backgroundColor'||field==='color')return value&&typeof value==='object'&&!Array.isArray(value)&&Object.keys(value).every(key=>['r','g','b','a'].includes(key))&&['r','g','b'].every(key=>typeof value[key]==='number'&&Number.isFinite(value[key])&&value[key]>=0&&value[key]<=1)&&(value.a===undefined||value.a===1);
  return typeof value==='number'&&Number.isFinite(value)&&value>=0&&(field!=='fontSize'||value>0);
}
function nativeEditValidatePlan(plan) {
  if(plan?.schema!==NATIVE_EDIT_PLAN_SCHEMA||typeof plan.file_key!=='string'||typeof plan.page_id!=='string')throw Error('Explicit scoped native edit plan required');
  if (plan.asset_exchange && ['export', 'place', 'find'].includes(plan.asset_exchange.mode)) return;
  if (plan.adoption || plan.theme || plan.prototype_flow || plan.platform_review || plan.component_lab) {
    if (Object.keys(plan).length !== 4 || typeof designBindings !== 'function') throw Error('Expected compiled design plan');
    return;
  }
  if(plan.provision){nativeFamilyProvisionValidate(plan);return;}
  if(plan.web_design){webValidate(plan);return;}
  if(plan.specifications){nativeSpecificationValidate(plan);return;}
  if(plan.graph_review){graphReviewValidate(plan);return;}
  if(plan.refactor){nativeRefactorValidate(plan);return;}
  const variable=plan.variableedit,edits=plan.edits;
  if(Boolean(variable)===Boolean(edits))throw Error('Choose node edits or one existing variable edit');
  if(variable){if(!variable.variable_id||!variable.mode_id||!('before'in variable)||!('after'in variable))throw Error('Exact existing variable/mode and values required');return;}
  if(!Array.isArray(edits)||!edits.length||edits.length>EDIT_POLICY.maxEdits)throw Error('Bounded declared edits required');
  const seen=new Set(),fontNodes=new Set();
  for(const edit of edits){
    const key=edit.node_id+'|'+edit.field,text=['fontSize','fontFamily','color'].includes(edit.field);
    if(!edit.node_id||!nativeEditFields.has(edit.field)||seen.has(key)||text!==('main_id'in edit)||(text&&!edit.main_id)||!nativeEditValid(edit.before,edit.field)||!nativeEditValid(edit.after,edit.field))throw Error('Unsupported, duplicate or invalid native edit');
    seen.add(key);if(edit.field.startsWith('font')){if(fontNodes.has(edit.node_id))throw Error('Only one font edit per text node per transaction');fontNodes.add(edit.node_id);}
  }
}
async function nativeEditDiscovery(figma,plan) {
  nativeEditScope(figma,plan);
  const page=await figma.getNodeByIdAsync(plan.page_id);
  if(page?.type!=='PAGE')throw Error('Declared native page missing');
  if (plan.web_design?.readback_scope === 'screens') {
    const requested = new Set(plan.web_design.screens.map(screen => plan.web_design.graph_id + '/' + screen.id));
    const nodes = [];
    for (const root of page.children) {
      const screenKey = root.getPluginData(WEB_DESIGN_KEY);
      if (!requested.has(screenKey)) continue;
      for (const node of [root, ...root.findAll(() => true)]) {
        const fills = Array.isArray(node.fills) ? node.fills : [];
        let elementId = node.getPluginData(WEB_ELEMENT_ID) || null;
        if (!elementId && node.type === 'TEXT' && ['COMPONENT', 'INSTANCE'].includes(node.parent?.type)) {
          elementId = node.parent.getPluginData(WEB_ELEMENT_ID) || null;
        }
        const row = {
          id: node.id, parentId: node.parent.id, screenKey, type: node.type,
          elementId, width: node.width, height: node.height,
          fillTypes: fills.map(fill => fill.type),
          effectTypes: (node.effects || []).map(effect => effect.type),
          isMask: node.isMask === true,
        };
        for (const field of row.type === 'TEXT' ? ['x', 'y', 'fontSize'] : ['x', 'y']) {
          try {
            const value = node[field];
            if (Number.isFinite(value)) row[field] = value;
          } catch (_) {
            // Each optional getter can fail independently.
          }
        }
        if (row.type === 'TEXT') {
          try {
            const length = node.characters.length;
            const measured = length ? node.getRangeLetterSpacing(0, length) : null;
            if (measured === figma.mixed) row.letterSpacing = { unit: 'MIXED' };
            else if (measured && ['PIXELS', 'PERCENT'].includes(measured.unit) && Number.isFinite(measured.value)) {
              row.letterSpacing = { unit: measured.unit, value: measured.value };
            }
          } catch (_) {
            // A failed getter supplies no observation; other layers can still be read.
          }
        }
        nodes.push(row);
      }
    }
    nativeEditScope(figma, plan);
    return {schema: 'draftmaru-web-screen-discovery-v1', fileKey: figma.fileKey, pageId: page.id,
      graph_sha256: plan.web_design.graph_sha256, readback_scope: 'screens',
      nodes, observed_at: new Date().toISOString()};
  }
  const result=requireFullNativeRead(await readNativeSemantics(figma,page));
  const objects=new Map([page,...page.findAll(()=>true)].map(node=>[node.id,node]));
  const cloneVal=nativeCloneJson;
  for(const row of result.nodes){
    const node=objects.get(row.id);if(!node)continue;
    for(const field of ['strokeWeight','layoutGrids','gridStyleId','effectStyleId','layoutWrap','counterAxisSpacing','gridRowGap','gridColumnGap','gridRowCount','gridColumnCount','layoutSizingHorizontal','layoutSizingVertical','minWidth','maxWidth','minHeight','maxHeight']){
      if(field in node&&typeof node[field]!=='symbol'&&row[field]===undefined){
        try{row[field]=cloneVal(node[field]);}catch(_){}
      }
    }
    if(node.type==='TEXT'&&node.characters.length){const families=[...new Set(node.getRangeAllFontNames(0,node.characters.length).map(font=>font.family))];if(families.length===1)row.nativeFontFamily=families[0];const bound=node.getRangeBoundVariable(0,node.characters.length,'fontFamily');if(typeof bound==='symbol')throw Error('Mixed native family binding');row.boundVariables={...row.boundVariables,fontFamily:bound||undefined};}
    if(node!==page)row.look=nativeLayerLook(node,row);
  }
  if(typeof figma.variables?.getVariableByIdAsync==='function'){
    for(const variable of result.variables||[]){
      if(!variable||!variable.id)continue;
      try{
        const nativeVar=await figma.variables.getVariableByIdAsync(variable.id);if(!nativeVar)continue;
        if(Array.isArray(nativeVar.scopes)&&!Array.isArray(variable.scopes))variable.scopes=cloneVal(nativeVar.scopes);
        if(nativeVar.codeSyntax&&typeof nativeVar.codeSyntax==='object'&&!variable.codeSyntax)variable.codeSyntax=cloneVal(nativeVar.codeSyntax);
        if(typeof nativeVar.hiddenFromPublishing==='boolean'&&variable.hiddenFromPublishing===undefined)variable.hiddenFromPublishing=nativeVar.hiddenFromPublishing;
      }catch(_){}
    }
  }
  const collections=[];
  for(const collection of result.collections){const native=await figma.variables.getVariableCollectionByIdAsync(collection.id);collections.push({...collection,owner:JSON.parse(native.getPluginData('bloomSemanticTokens')||'null')});}
  const styles=[];
  for(const [fnName,styleType] of [['getLocalPaintStylesAsync','PAINT'],['getLocalTextStylesAsync','TEXT'],['getLocalEffectStylesAsync','EFFECT'],['getLocalGridStylesAsync','GRID']]){
    if(typeof figma?.[fnName]!=='function')continue;
    try{const items=await figma[fnName]();if(Array.isArray(items))for(const item of items)if(item?.id)styles.push({id:item.id,type:item.type||styleType,name:item.name||''});}catch(_){}
  }
  const invCollections=[];
  if(typeof figma?.variables?.getLocalVariableCollectionsAsync==='function'){
    try{const items=await figma.variables.getLocalVariableCollectionsAsync();if(Array.isArray(items))for(const c of items)if(c?.id)invCollections.push({id:c.id,name:c.name||'',modeCount:Array.isArray(c.modes)?c.modes.length:0,variableIds:Array.isArray(c.variableIds)?[...c.variableIds]:[]});}catch(_){}
  }
  const invVariables=[];
  if(typeof figma?.variables?.getLocalVariablesAsync==='function'){
    try{const items=await figma.variables.getLocalVariablesAsync();if(Array.isArray(items))for(const v of items)if(v?.id)invVariables.push({id:v.id,name:v.name||'',resolvedType:v.resolvedType||null,variableCollectionId:v.variableCollectionId||null});}catch(_){}
  }
  nativeEditScope(figma,plan);
  return {...result,schema:'draftmaru-graph-native-discovery-v1',fileKey:figma.fileKey,pageId:page.id,allowed_page_ids:[page.id],collections,document_inventory:{styles,collections:invCollections,variables:invVariables},graphSSOT:JSON.parse(page.getPluginData('graphSSOT')||'null'),observed_at:new Date().toISOString()};
}
function nativeEditPageBindings(page) {
  const ids=new Set();
  const aliases=value=>{
    if(!value||typeof value!=='object')return;
    if(value.type==='VARIABLE_ALIAS'){
      if(typeof value.id!=='string'||!value.id)throw Error('Invalid actual page variable alias');
      ids.add(value.id);
    }else for(const child of Object.values(value))aliases(child);
  };
  for(const node of [page,...page.findAll(()=>true)]){
    let owner=node;while(owner&&owner.type!=='PAGE')owner=owner.parent;
    if(owner?.id!==page.id)throw Error('Variable consumer is outside the admitted page');
    aliases(node.boundVariables);
    for(const field of ['fills','strokes','effects'])if(Array.isArray(node[field]))aliases(node[field]);
    if(node.type==='TEXT'&&node.characters.length){
      if(typeof node.getRangeBoundVariable==='function')for(const field of nativeEditTextBindings)aliases(node.getRangeBoundVariable(0,node.characters.length,field));
      if(typeof node.getStyledTextSegments==='function')for(const segment of node.getStyledTextSegments(['boundVariables','fills'])){aliases(segment.boundVariables);aliases(segment.fills);}
    }
  }
  return ids;
}
async function nativeEditVariableScope(figma,page,target) {
  const variables=new Map(),pending=[...nativeEditPageBindings(page)];
  const referenced=value=>{
    if(!value||typeof value!=='object')return [];
    if(value.type==='VARIABLE_ALIAS')return [value.id];
    return Object.values(value).flatMap(referenced);
  };
  while(pending.length){
    const id=pending.pop();if(variables.has(id))continue;
    const variable=await figma.variables.getVariableByIdAsync(id);
    if(!variable)throw Error('Actual page binding variable is unavailable');
    variables.set(id,variable);pending.push(...referenced(variable.valuesByMode));
  }
  return ()=>{
    const used=new Set(),todo=[...nativeEditPageBindings(page)];
    while(todo.length){
      const id=todo.pop();if(used.has(id))continue;
      const variable=variables.get(id);if(!variable)throw Error('Actual page variable binding scope changed during preflight');
      used.add(id);todo.push(...referenced(variable.valuesByMode));
    }
    if(!used.has(target))throw Error('Variable is not used by an actual binding on the admitted page');
  };
}
async function nativeEditStage(figma,plan) {
  nativeEditValidatePlan(plan);nativeEditScope(figma,plan);
  const jobs=[];
  if(plan.variableedit){
    const edit=plan.variableedit;await nativeEditDiscovery(figma,plan);
    const checkBindingScope=await nativeEditVariableScope(figma,figma.currentPage,edit.variable_id);
    checkBindingScope();
    const variable=await figma.variables.getVariableByIdAsync(edit.variable_id);
    const collection=variable&&await figma.variables.getVariableCollectionByIdAsync(variable.variableCollectionId);
    if(!variable||variable.remote||!collection?.modes.some(mode=>mode.modeId===edit.mode_id)||!Object.prototype.hasOwnProperty.call(variable.valuesByMode,edit.mode_id))throw Error('Existing local variable and collection mode required');
    const field=variable.resolvedType==='COLOR'?'backgroundColor':variable.resolvedType==='STRING'?'fontFamily':variable.resolvedType==='FLOAT'?'paddingLeft':null;
    if(!field||!nativeEditValid(edit.before,field)||!nativeEditValid(edit.after,field))throw Error('Unsupported typed variable value');
    jobs.push({edit,variable,checkBindingScope,before:nativeEditRaw({edit,variable})});
  }else{
    for(const edit of plan.edits){
      const node=await figma.getNodeByIdAsync(edit.node_id);
      if(!node)throw Error('Declared native node missing: '+edit.node_id);
      nativeEditOwner(node,plan,edit.main_id);
      if(edit.main_id?node.type!=='TEXT':node.type!=='COMPONENT')throw Error(nativeEditRefusal);
      const job={edit,node,bindingVariables:new Map()};job.before=nativeEditRaw(job);
      const bindings=job.before.bindings||{};
      for(const binding of Object.values(bindings))if(binding){if(binding.type!=='VARIABLE_ALIAS'||typeof binding.id!=='string')throw Error('Uniform existing variable alias required');const variable=await figma.variables.getVariableByIdAsync(binding.id);if(!variable)throw Error('Existing binding variable missing');job.bindingVariables.set(binding.id,variable);}
      if(edit.field.startsWith('font')){
        if(job.before.styleId){
          job.sourceStyle=await figma.getStyleByIdAsync(job.before.styleId);
          if(job.sourceStyle?.type!=='TEXT')throw Error('Existing source text style unavailable');
          job.styleBefore={profile:Object.fromEntries(Object.keys(job.before.profile).map(key=>[key,nativeEditClone(job.sourceStyle[key])])),bindings:nativeEditClone(job.sourceStyle.boundVariables||{})};
        }
        if(typeof node.fontName!=='object')throw Error('Uniform source font required');
        const available=await figma.listAvailableFontsAsync();
        const rawFonts=[node.fontName,...node.getRangeAllFontNames(0,node.characters.length)];
        if(edit.field==='fontFamily'){job.afterFont={family:edit.after,style:node.fontName.style};rawFonts.push(job.afterFont);}
        const checked=[];
        for(const font of rawFonts){
          if(checked.some(item=>item.family===font.family&&item.style===font.style))continue;
          if(!available.some(({fontName})=>fontName.family===font.family&&fontName.style===font.style))throw Error('Required existing native font unavailable: '+font.family+' '+font.style);
          checked.push(font);
        }
        await nativeLoadTextNodeFonts(figma,node,job.afterFont?[job.afterFont]:[]);
      }
      jobs.push(job);
    }
  }
  nativeEditScope(figma,plan);
  for(const job of jobs){job.checkBindingScope?.();if(job.node)nativeEditOwner(job.node,plan,job.edit.main_id);const observed=job.variable?job.variable.valuesByMode[job.edit.mode_id]:nativeEditValue(job.node,job.edit.field);if(!nativeEditJobEqual(job,observed,job.edit.before)||!nativeEditJobEqual(job,nativeEditRaw(job),job.before))throw Error('Native before-value drift after preflight awaits');job.observedBefore=nativeEditClone(observed);if(job.sourceStyle){const live={profile:Object.fromEntries(Object.keys(job.before.profile).map(key=>[key,nativeEditClone(job.sourceStyle[key])])),bindings:nativeEditClone(job.sourceStyle.boundVariables||{})};if(!nativeEditEqual(live,job.styleBefore))throw Error('Source text style changed during preflight');}}
  return jobs;
}
function nativeEditWrite(job) {
  const {edit,node,variable}=job;
  if(variable){variable.setValueForMode(edit.mode_id,nativeEditClone(edit.after));return;}
  if(edit.field==='backgroundColor'||edit.field==='color'){
    const paint=nativeEditClone(node.fills[0]),{a=1,...color}=edit.after;
    if(paint.boundVariables){delete paint.boundVariables.color;if(!Object.keys(paint.boundVariables).length)delete paint.boundVariables;}
    node.fills=[{...paint,color,opacity:a}];return;
  }
  if(edit.field.startsWith('font')){
    node.setRangeBoundVariable(0,node.characters.length,edit.field,null);
    if(edit.field==='fontFamily')node.fontName=job.afterFont;else node.fontSize=edit.after;return;
  }
  for(const key of Object.keys(job.before.bindings))node.setBoundVariable(key,null);
  node[edit.field==='borderRadius'?'cornerRadius':edit.field]=edit.after;
}
function nativeEditRemovedLinks(job) {
  const {before,written}=job;
  if(job.variable)return [];
  const ids=before.fills?[before.fills[0].boundVariables?.color?.id]
    :[...Object.entries(before.bindings).filter(([key,binding])=>binding?.id!==written.bindings[key]?.id).map(([,binding])=>binding?.id),
      written.styleId!==before.styleId&&before.styleId];
  return [...new Set(ids.filter(Boolean))];
}
async function nativeEditRestore(job,figma,plan) {
  const {node,variable,edit,before}=job;
  if(variable){variable.setValueForMode(edit.mode_id,nativeEditClone(before));return;}
  if(before.fills){node.fills=nativeEditClone(before.fills);return;}
  if(edit.field.startsWith('font')){
    if(node.textStyleId!==before.styleId){if(!before.styleId)throw Error('Cannot safely restore a detached source text style');await node.setTextStyleIdAsync(before.styleId);if(figma.fileKey!==plan.file_key)throw Error('File changed during rollback await');nativeEditStillOwned(job,plan);const assigned=nativeEditRaw(job);if(!nativeEditEqual(assigned.profile,job.styleBefore.profile)||!nativeEditEqual(assigned.bindings,job.styleBefore.bindings)||assigned.styleId!==before.styleId)throw Error('Source style changed during rollback await');}
    for(const [key,value]of Object.entries(before.profile))node[key]=nativeEditClone(value);
    for(const key of nativeEditTextBindings)node.setRangeBoundVariable(0,node.characters.length,key,before.bindings[key]?job.bindingVariables.get(before.bindings[key].id):null);
  }else{node[edit.field==='borderRadius'?'cornerRadius':edit.field]=before.value;for(const[key,binding]of Object.entries(before.bindings))node.setBoundVariable(key,binding?job.bindingVariables.get(binding.id):null);}
}
const nativeEditMoved='The layer is no longer in its main component on this page. It was not fully restored and can still have the new value. Read the page again before another edit';
function nativeEditStillOwned(job,plan) {
  if(job.node)try{nativeEditOwner(job.node,plan,job.edit.main_id);}catch(_){throw Error(nativeEditMoved);}
}
function nativeEditConflict(job, reason) {
  const links = reason === nativeEditMoved && job.written ? nativeEditRemovedLinks(job).filter(id => id !== job.node.textStyleId) : [];
  let observed = null;
  try { observed = job.variable ? nativeEditClone(job.variable.valuesByMode[job.edit.mode_id]) : nativeEditValue(job.node, job.edit.field); }
  catch (_) {}
  return {node_id:job.edit.node_id,variable_id:job.edit.variable_id,field:job.edit.field,before:job.edit.before,after:job.edit.after,observed,reason,plan_sha256:NATIVE_EDIT_SHA256,...(links.length?{removed_links:links}:{})};
}
async function runNativeEdit(figma,plan,operation='apply',deadline) {
  nativeEditValidatePlan(plan);nativeEditScope(figma,plan);
  if (plan.adoption || plan.theme || plan.prototype_flow || plan.platform_review || plan.component_lab) {
    if (!['read','apply'].includes(operation)) throw Error('Unsupported design operation');
    const kind = Object.keys(plan).find(name => !['schema','file_key','page_id'].includes(name));
    const run = {adoption:designBindings, theme:designTheme, prototype_flow:designPrototype,
      platform_review:typeof platformReview === 'function' && platformReview,
      component_lab:typeof componentLab === 'function' && componentLab}[kind];
    const finish = async (result, changed = () => []) => {
      const readback = await nativeEditDiscovery(figma, plan);
      const outcome = {...readback, [kind]:result, native_edit:{plan_sha256:NATIVE_EDIT_SHA256, operation,
        applied:operation === 'apply' && result.status !== 'conflict'}};
      if (operation === 'apply' && result.status === 'conflict') {
        const error = Error('Manual changes preserved. Compare approved, current and candidate fields.');
        error.readback = outcome;
        throw error;
      }
      const late = operation === 'apply' ? changed() : [];
      // The prototype flow undoes its own clicks.
      if (late.length) throw nativeLateError(figma, late, kind !== 'prototype_flow');
      return outcome;
    };
    return run(figma, plan, operation, finish);
  }
  if (plan.asset_exchange) {
    const mode = plan.asset_exchange.mode;
    if (operation !== 'read' && (operation !== 'apply' || mode === 'export')) {
      throw Error('Export is read-only; use the prepared asset operation.');
    }
    const scopedPlan = deadline ? {...plan, executionDeadline: deadline * 1000} : plan;
    const items = mode === 'export' ? await assetExport(figma, scopedPlan) : await assetPlace(figma, scopedPlan, operation);
    nativeEditScope(figma, plan);
    return {schema: ASSET_READBACK_SCHEMA, fileKey: plan.file_key, pageId: plan.page_id,
      plan_sha256: NATIVE_EDIT_SHA256, mode, items,
      native_edit: {plan_sha256: NATIVE_EDIT_SHA256, applied: operation === 'apply', operation}};
  }
  if(plan.provision)return nativeFamilyProvisionRun(figma,plan,operation);
  if(plan.refactor)return nativeRefactorRun(figma,plan,operation);
  if (plan.web_design) {
    if (operation === 'read') {
      const readback = await nativeEditDiscovery(figma, plan);
      return {
        ...readback,
        web_design: await webRead(figma, plan),
        native_edit: { plan_sha256: NATIVE_EDIT_SHA256, applied: false, operation: 'read' },
      };
    }
    if (operation !== 'apply') throw Error('Unsupported web design operation');
    const result = await webApply(figma, plan);
    const expertReadback = plan.include_expert_readback
      ? await readNativeExpertReadback(figma, figma.currentPage)
      : null;
    const late = result.changed();
    if (late.length) throw nativeLateError(figma, late);
    return {
      ...result.readback,
      ...(expertReadback ? { expert_readback: expertReadback } : {}),
      web_design: result.receipt,
      native_edit: {
        plan_sha256: NATIVE_EDIT_SHA256,
        applied: true,
        operation: 'apply',
        changed: result.receipt.screens.some(screen => !screen.reused),
      },
    };
  }
  if(plan.graph_review){
    if(operation==='read'){
      const review=graphReviewRead(figma,plan),readback=await nativeEditDiscovery(figma,plan);
      return {...readback,graph_review:review,native_edit:{plan_sha256:NATIVE_EDIT_SHA256,applied:false,operation:'read'}};
    }
    let review=null;
    if(operation==='apply')try{
      review=await graphReviewApply(figma,plan);
      const changed=nativeLateChanges(review.unchanged?[]:nativeLateTree(figma.currentPage.children.find(node=>node.id===review.board_id))),readback=await nativeEditDiscovery(figma,plan),late=changed();
      if(late.length)throw nativeLateError(figma,late);
      return {...readback,graph_review:review,native_edit:{plan_sha256:NATIVE_EDIT_SHA256,applied:true,operation:'apply',changed:!review.unchanged}};
    }catch(error){
      if(review&&!review.unchanged&&!error.rollback_conflicts?.length)error.rollback_conflicts=[{node_id:review.board_id,reason:'The board was drawn and stays on the page. Reading the page after it failed'}];
      let existing=null;try{existing=graphReviewRead(figma,plan);}catch(_){}
      error.readback={schema:'draftmaru-graph-review-v1',status:error.rollback_conflicts?.length?'rollback-conflict':'rolled-back',operation:'apply',graph_id:plan.graph_review.projection.id,existing_board:existing,error:String(error.message||error),rollback_conflicts:error.rollback_conflicts||[],...(error.readback?.native_edit?{native_edit:error.readback.native_edit}:{})};
      throw error;
    }
    throw Error('Unsupported graph review operation');
  }
  if(operation==='read'){
    const readback=await nativeEditDiscovery(figma,plan);
    const expertReadback = plan.include_expert_readback
      ? await readNativeExpertReadback(figma, figma.currentPage)
      : null;
    return {...readback,...(expertReadback ? {expert_readback: expertReadback} : {}),native_edit:{plan_sha256:NATIVE_EDIT_SHA256,applied:false,operation:'read'}};
  }
  if(operation!=='apply')throw Error('Unsupported native edit operation');
  if(plan.specifications){
    let result;
    try{result=await nativeSpecificationApply(figma,plan);const readback=await nativeEditDiscovery(figma,plan);result.assertAfter();return {...readback,native_edit:{plan_sha256:NATIVE_EDIT_SHA256,applied:true,operation:'apply',changed:result.changed}};}
    catch(error){
      try{await result?.rollback?.();}catch(rollback){error.rollback_conflicts=[...(error.rollback_conflicts||[]),String(rollback.message||rollback)];}
      if(!error.readback)try{error.readback=await nativeEditDiscovery(figma,plan);error.readback.native_edit={plan_sha256:NATIVE_EDIT_SHA256,applied:false,operation:'apply'};error.readback.specification_error=String(error.message||error);error.readback.rollback_conflicts=error.rollback_conflicts||[];}catch(discovery){error.specification_error=String(discovery.message||discovery);}
      throw error;
    }
  }
  const jobs=await nativeEditStage(figma,plan),written=[];
  try{
    for(const job of jobs){nativeEditScope(figma,plan);job.checkBindingScope?.();if(job.node)nativeEditOwner(job.node,plan,job.edit.main_id);if(!nativeEditJobEqual(job,nativeEditRaw(job),job.before))throw Error('Native edit target drifted before mutation');written.push(job);try{nativeEditWrite(job);}finally{job.written=nativeEditRaw(job);}const actual=job.variable?job.variable.valuesByMode[job.edit.mode_id]:nativeEditValue(job.node,job.edit.field);if(!nativeEditJobEqual(job,actual,job.edit.after))throw Error('Native setter getter differs from requested value');}
    const readback=await nativeEditDiscovery(figma,plan);
    const expertReadback = plan.include_expert_readback
      ? await readNativeExpertReadback(figma, figma.currentPage)
      : null;
    nativeEditScope(figma,plan);
    for(const job of written){
      nativeEditStillOwned(job,plan);
      if(!nativeEditJobEqual(job,nativeEditRaw(job),job.written))throw Error('Native target changed during actual discovery');
    }
    return {...readback,...(expertReadback ? {expert_readback: expertReadback} : {}),native_edit:{plan_sha256:NATIVE_EDIT_SHA256,applied:true,operation:'apply',operations:jobs.map(job=>({...job.edit,before_observed:job.observedBefore,after_observed:job.variable?nativeEditClone(job.variable.valuesByMode[job.edit.mode_id]):nativeEditValue(job.node,job.edit.field),...(nativeEditRemovedLinks(job).length?{removed_links:nativeEditRemovedLinks(job)}:{})}))}};
  }catch(error){
    const conflicts=[];
    for(const job of written.reverse())try{nativeEditStillOwned(job,plan);if(figma.fileKey!==plan.file_key||!nativeEditJobEqual(job,nativeEditRaw(job),job.written)){conflicts.push(nativeEditConflict(job,'Changed externally; not overwritten'));continue;}await nativeEditRestore(job,figma,plan);if(!nativeEditJobEqual(job,nativeEditRaw(job),job.before))throw Error('Restored getters differ');}catch(rollback){conflicts.push(nativeEditConflict(job,String(rollback.message||rollback)));}
    error.rollback_conflicts=conflicts;error.readback={schema:nativeEditReceiptSchema,status:conflicts.length?'rollback-conflict':'rolled-back',fileKey:figma.fileKey,pageId:figma.currentPage?.id,native_edit:{plan_sha256:NATIVE_EDIT_SHA256,applied:false,operation:'apply',operations:written.map(job=>{let observed;try{observed=job.variable?nativeEditClone(job.variable.valuesByMode[job.edit.mode_id]):nativeEditValue(job.node,job.edit.field);}catch(_){observed=null;}return{node_id:job.edit.node_id,field:job.edit.field,variable_id:job.edit.variable_id,mode_id:job.edit.mode_id,observed};})},error:String(error.message||error),rollback_conflicts:conflicts};throw error;
  }
}
if(typeof NATIVE_EDIT_PLAN!=='undefined'&&typeof figma!=='undefined'){
  figma.showUI(__html__,/* flow-window nativeEdit */ {width: 520, height: 640, themeColors: true});let nativeEditBusy=false;
  figma.ui.onmessage=async message=>{
    if(nativeEditBusy||!['read','apply'].includes(message?.type)||message.session!==NATIVE_EDIT_SESSION)return;
    nativeEditBusy=true;figma.ui.postMessage({session:NATIVE_EDIT_SESSION,state:'busy',operation:message.type});
    try{figma.ui.postMessage({session:NATIVE_EDIT_SESSION,operation:message.type,readback:await runNativeEdit(figma,NATIVE_EDIT_PLAN,message.type,message.deadline)});}
    catch(error){figma.ui.postMessage({session:NATIVE_EDIT_SESSION,operation:message.type,error:String(error.message||error),readback:error.readback||{schema:nativeEditReceiptSchema,status:'failed',fileKey:figma.fileKey,pageId:figma.currentPage?.id,error:String(error.message||error)},rollback_conflicts:error.rollback_conflicts||[]});}
    finally{nativeEditBusy=false;}
  };
}
