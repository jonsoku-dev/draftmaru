import React, {memo, useEffect, useLayoutEffect, useMemo, useRef, useState} from 'react';
import PetPack from '../../library/panel-design/petPack.js';
import {LanguageSelect} from './components.jsx';
import './styles/pets.css';
import CodexPrompt from './CodexPrompt.jsx';

const guest = 'guest';
const ROAM_DELAY_MS = 6500;
const LOG_SPEECH_MS = 5200;
const SELECTION_SPEECH_MS = 3600;
const INTERACT_SPEECH_MS = 3800;
const DRAG_SPEECH_MS = 1300;
const PLAY_DURATION_MS = 5700;
const clamp = (x, a, b) => Math.min(b, Math.max(a,x));
const duration = row => PetPack.actions[row][2].reduce((x,y) => x+y,0);
const jsonFile = value => new Blob([JSON.stringify(value)]);
const tidy = s => typeof s === 'string' ? s.replace(/[\u0000-\u001f\u007f-\u009f\u202a-\u202e\u2066-\u2069]/g,'').trim() : '';
const clean = s => Array.from(tidy(s)).slice(0,12).join('');

function preferences(catalog, saved, extra, room) {
  const pets = [...catalog.first, ...catalog.second];
  if (extra) pets.push({id:guest});
  const names = {};
  for (const {id} of pets) {
    const name = clean(saved?.names?.[id]);
    if (name) names[id] = name;
  }
  for (const {id} of pets) names[id] ||= PetPack.randomName(Object.values(names));
  return {names, active:pets.some(p=>p.id===saved?.active)?saved.active:pets[0].id,
    motion:saved?.motion!==false, speech:saved?.speech!==false, hud:saved?.hud!==false,
    scene:(room && saved?.scene==='custom') || Object.hasOwn(catalog.backgrounds, saved?.scene) ? saved?.scene : 'room'};
}

function useShelf(catalog, channel) {
  const {canSelectLocale, acceptsPet, petRequest} = channel;
  const [shelf,setShelf] = useState(null);
  // Each stored item keeps its own failure, because a failed pack is followed by settings that are saved.
  const [failed,setFailed] = useState({});
  useEffect(()=>{
    if (!canSelectLocale) return;
    let alive = true;
    async function receive(event) {
      const msg=event.data?.pluginMessage;
      if (!acceptsPet(msg)) return;
      const item=['import','remove'].includes(msg.operation)?'extra':msg.operation.replace('clear-','');
      setFailed(items=>({...items,[item]:!msg.ok}));
      if (msg.operation!=='read') return;
      const read = async (key, parse) => {
        if (!msg[key]) return null;
        try {return await parse(jsonFile(msg[key]));}
        catch {if(alive)setFailed(items=>({...items,[key]:true}));return null;}
      };
      const [extra,background,skin]=await Promise.all([
        read('extra',PetPack.parse),read('background',PetPack.scene),read('skin',PetPack.scene)
      ]);
      if (!alive) return;
      const prefs=preferences(catalog,msg.prefs,extra,background);
      setShelf({prefs,extra,background,skin,loaded:msg.ok});
      if (msg.ok && !msg.prefs) petRequest('preferences',prefs);
    }
    window.addEventListener('message', receive);
    petRequest('read');
    return ()=>{alive=false;window.removeEventListener('message',receive);};
  },[canSelectLocale,acceptsPet,petRequest,catalog]);
  function update(change, patches={}) {
    const prefs={...shelf.prefs,...change};
    // After a failed read, these are defaults. Saving them would replace what the user has.
    const save=shelf.loaded?petRequest:()=>{};
    for (const [key,value] of Object.entries(patches)) {
      const op=key==='extra'?(value?'import':'remove'):value?key:'clear-'+key;
      save(op,value);
    }
    save('preferences',prefs);
    setShelf({...shelf,...patches,prefs});
  }
  return {shelf,unsaved:Object.values(failed).includes(true),update};
}

function sprite(pet,row,index) {
  const id=PetPack.actions[row][1][index];
  const packed=pet.id===guest;
  const extra=row>=9;
  const url=packed?(extra?pet.extra:pet.atlas):pet.sheets[Math.floor(id/9)];
  const cols=packed?8:3, rows=packed&&!extra?9:3;
  const x=packed?index:id%3, y=packed?(extra?row-9:row):Math.floor((id%9)/3);
  return {backgroundImage:'url('+url+')', backgroundSize:cols*100+'% '+rows*100+'%',
    backgroundPosition:(x*100/(cols-1))+'% '+(y*100/(rows-1))+'%',
    transform:!packed&&row===2?'scaleX(-1)':'none'};
}

function frameAt(row, time) {
  const lengths=PetPack.actions[row][2];
  const loop=duration(row);
  let t=Math.max(0,time);
  if(row===9 && t>=520)t=520+(t-520)%(loop-520);
  else t%=loop;
  for(let i=0;i<lengths.length;i++){
    if(t<lengths[i])return i;
    t-=lengths[i];
  }
  return 0;
}

// Sample the actual crown on each pose. Boundaries include the ears and tail.
function crown(ctx,x,y,slot,mirror) {
  const {width:w,height:h}=PetPack;
  const data=ctx.getImageData(x*w,y*h,w,h).data;
  const running=slot>=9&&slot<=16;
  const cx=running?(mirror?36:108):slot>=24?92:72;
  const heights=[];
  for(let i=cx-8;i<=cx+8;i++){
    for(let j=0;j<h;j++){
      if(data[(j*w+i)*4+3]>150){heights.push(j);break;}
    }
  }
  const top=heights.sort((a,b)=>a-b)[Math.floor(heights.length/2)]??23;
  return [cx*100/w,clamp(top+3,15,h-16)*100/h];
}
const anchorCache=new WeakMap();
function readAnchors(pet){
  if(anchorCache.has(pet))return anchorCache.get(pet);
  const promise=measureAnchors(pet);
  anchorCache.set(pet,promise);
  return promise;
}
async function measureAnchors(pet){
  const packed=pet.id===guest;
  const sheets=await Promise.all((pet.sheets||[pet.atlas,pet.extra]).map(async src=>{
    const img=new Image();
    img.src=src;
    await img.decode();
    const ctx=PetPack.canvas(img.width,img.height).getContext('2d',{willReadFrequently:true});
    ctx.drawImage(img,0,0);
    return ctx;
  }));
  return PetPack.actions.map(([,slots],row)=>slots.map((slot,i)=>{
    if(packed)return crown(sheets[row<9?0:1],i,row%9,slot,row===2);
    const [x,y]=crown(sheets[Math.floor(slot/9)],slot%3,Math.floor(slot/3)%3,slot,false);
    return [row===2?100-x:x,y];
  }));
}

const EaselSprite = memo(function EaselSprite({color, kind, hasTokens, isGrid, hasStyles}) {
  const fill = color || '#d8c3a5';
  return <svg className="pet-sprite" viewBox="0 0 16 16" shapeRendering="crispEdges" aria-hidden="true">
    <rect x="7" y="1" width="2" height="1" fill="#4b2e45" />
    <rect x="2" y="2" width="12" height="9" fill="#4b2e45" />
    <rect x="3" y="3" width="10" height="7" fill="#fff9ec" />
    <rect x="4" y="4" width="8" height="5" fill={fill} />
    {kind === 'TEXT' && <>
      <rect x="5" y="5" width="6" height="1" fill="#fff9ec" />
      <rect x="7" y="6" width="2" height="2" fill="#fff9ec" />
    </>}
    {(kind === 'COMPONENT' || kind === 'INSTANCE') && <>
      <rect x="7" y="5" width="2" height="1" fill="#fff9ec" />
      <rect x="6" y="6" width="4" height="1" fill="#fff9ec" />
      <rect x="7" y="7" width="2" height="1" fill="#fff9ec" />
    </>}
    {kind && !['TEXT', 'COMPONENT', 'INSTANCE'].includes(kind) && <>
      <rect x="5" y="5" width="2" height="2" fill="#fff9ec" />
      <rect x="8" y="6" width="3" height="2" fill="#ffdf92" />
    </>}
    {hasTokens && <rect x="4" y="4" width="2" height="1" fill="#5165ce" />}
    {isGrid && <rect x="10" y="4" width="2" height="1" fill="#205e52" />}
    {hasStyles && <rect x="10" y="8" width="2" height="1" fill="#a55534" />}
    <rect x="2" y="11" width="12" height="1" fill="#8b5a3c" />
    <rect x="4" y="12" width="2" height="3" fill="#4b2e45" />
    <rect x="10" y="12" width="2" height="3" fill="#4b2e45" />
    <rect x="7" y="12" width="2" height="2" fill="#8b5a3c" />
  </svg>;
});

const LogbookSprite = memo(function LogbookSprite({active, hasError}) {
  return <svg className="pet-sprite" viewBox="0 0 16 16" shapeRendering="crispEdges" aria-hidden="true">
    <rect x="3" y="3" width="10" height="11" fill="#4b2e45" />
    <rect x="4" y="4" width="8" height="9" fill="#5165ce" />
    <rect x="5" y="5" width="6" height="2" fill="#fff1ce" />
    <rect x="5" y="8" width="4" height="1" fill="#ffdf92" />
    <rect x="5" y="10" width="6" height="1" fill="#fff1ce" />
    {active && <>
      <rect x="11" y="1" width="1" height="5" fill="#4b2e45" />
      <rect x="12" y="1" width="3" height="2" fill={hasError ? '#bb4434' : '#ffdf92'} />
    </>}
  </svg>;
});

const getTrophyTier = completed => (completed >= 6 ? 3 : completed >= 3 ? 2 : completed >= 1 ? 1 : 0);

const TrophySprite = memo(function TrophySprite({completed}) {
  const tier = getTrophyTier(completed);
  const cup = tier === 3 ? '#ffdf92' : tier === 2 ? '#e2e6f0' : tier === 1 ? '#d4874b' : '#b68d69';
  return <svg className="pet-sprite" viewBox="0 0 16 16" shapeRendering="crispEdges" aria-hidden="true">
    <rect x="2" y="12" width="12" height="2" fill="#4b2e45" />
    <rect x="3" y="11" width="10" height="1" fill="#8b5a3c" />
    {tier === 0 ? <>
      <rect x="6" y="5" width="4" height="5" fill="#fff9ec" />
      <rect x="7" y="6" width="2" height="3" fill={cup} />
    </> : <>
      <rect x="5" y="3" width="6" height="5" fill="#4b2e45" />
      <rect x="6" y="4" width="4" height="3" fill={cup} />
      <rect x="4" y="4" width="1" height="2" fill={cup} />
      <rect x="11" y="4" width="1" height="2" fill={cup} />
      <rect x="7" y="8" width="2" height="2" fill="#4b2e45" />
      <rect x="6" y="10" width="4" height="1" fill={cup} />
    </>}
    {tier >= 3 && <rect x="7" y="1" width="2" height="2" fill="#ffdf92" />}
  </svg>;
});

const SnackSprite = memo(function SnackSprite({fed}) {
  return <svg className="pet-sprite" viewBox="0 0 16 16" shapeRendering="crispEdges" aria-hidden="true">
    {fed > 0 && <>
      <rect x="5" y="3" width="1" height="2" fill="#fff1ce" />
      <rect x="10" y="2" width="1" height="2" fill="#fff1ce" />
    </>}
    <rect x="4" y="7" width="8" height="2" fill="#ffdf92" />
    <rect x="5" y="6" width="6" height="1" fill="#a55534" />
    <rect x="2" y="9" width="12" height="5" fill="#4b2e45" />
    <rect x="3" y="10" width="10" height="3" fill="#fff1ce" />
    <rect x="4" y="11" width="8" height="1" fill="#205e52" />
  </svg>;
});

const PixelFx = memo(function PixelFx({kind, art}) {
  if (!kind) return null;
  if (kind === 'heart' || kind === 'spark') return <img className="pet-fx" alt="" src={art[kind]}/>;
  if (kind === 'lens') {
    return <svg className="pet-fx" viewBox="0 0 16 16" shapeRendering="crispEdges" aria-hidden="true">
      <rect x="3" y="2" width="6" height="6" fill="#4b2e45" />
      <rect x="4" y="3" width="4" height="4" fill="#a7e6ff" />
      <rect x="5" y="4" width="1" height="1" fill="#fff9ec" />
      <rect x="9" y="8" width="2" height="2" fill="#4b2e45" />
      <rect x="11" y="10" width="3" height="3" fill="#a55534" />
    </svg>;
  }
  if (kind === 'bulb') {
    return <svg className="pet-fx" viewBox="0 0 16 16" shapeRendering="crispEdges" aria-hidden="true">
      <rect x="5" y="2" width="6" height="6" fill="#4b2e45" />
      <rect x="6" y="3" width="4" height="4" fill="#ffdf92" />
      <rect x="7" y="4" width="2" height="2" fill="#fff9ec" />
      <rect x="6" y="8" width="4" height="3" fill="#4b2e45" />
      <rect x="7" y="9" width="2" height="1" fill="#b68d69" />
    </svg>;
  }
  if (kind === 'bolt') {
    return <svg className="pet-fx" viewBox="0 0 16 16" shapeRendering="crispEdges" aria-hidden="true">
      <rect x="8" y="1" width="4" height="3" fill="#ffdf92" />
      <rect x="6" y="4" width="4" height="3" fill="#ffdf92" />
      <rect x="4" y="7" width="7" height="2" fill="#5165ce" />
      <rect x="6" y="9" width="4" height="3" fill="#ffdf92" />
      <rect x="5" y="12" width="3" height="2" fill="#ffdf92" />
    </svg>;
  }
  if (kind === 'check') {
    return <svg className="pet-fx" viewBox="0 0 16 16" shapeRendering="crispEdges" aria-hidden="true">
      <rect x="2" y="2" width="12" height="12" fill="#4b2e45" />
      <rect x="3" y="3" width="10" height="10" fill="#205e52" />
      <rect x="5" y="8" width="2" height="2" fill="#fff1ce" />
      <rect x="7" y="9" width="2" height="2" fill="#fff1ce" />
      <rect x="9" y="6" width="2" height="3" fill="#fff1ce" />
    </svg>;
  }
  if (kind === 'note') {
    return <svg className="pet-fx" viewBox="0 0 16 16" shapeRendering="crispEdges" aria-hidden="true">
      <rect x="6" y="2" width="6" height="2" fill="#4b2e45" />
      <rect x="6" y="4" width="2" height="7" fill="#4b2e45" />
      <rect x="10" y="4" width="2" height="6" fill="#4b2e45" />
      <rect x="3" y="9" width="4" height="3" fill="#a55534" />
      <rect x="8" y="8" width="4" height="3" fill="#a55534" />
    </svg>;
  }
  if (kind === 'sweat') {
    return <svg className="pet-fx" viewBox="0 0 16 16" shapeRendering="crispEdges" aria-hidden="true">
      <rect x="7" y="2" width="2" height="2" fill="#4b2e45" />
      <rect x="6" y="4" width="4" height="3" fill="#5165ce" />
      <rect x="5" y="7" width="6" height="4" fill="#5165ce" />
      <rect x="6" y="8" width="2" height="2" fill="#fff9ec" />
      <rect x="6" y="11" width="4" height="2" fill="#4b2e45" />
    </svg>;
  }
  return null;
});

function focusCapabilities(focus) {
  const autolayout = Boolean(focus?.layoutMode && focus.layoutMode !== 'NONE');
  const component = focus?.type === 'COMPONENT' || focus?.type === 'COMPONENT_SET' || focus?.type === 'INSTANCE';
  const tokens = (focus?.boundVariableCount ?? 0) > 0;
  const styles = Boolean(focus?.hasTextStyle || focus?.hasFillStyle || focus?.hasStrokeStyle || focus?.hasEffectStyle || focus?.hasGridStyle);
  const grid = focus?.layoutMode === 'GRID' || (focus?.layoutGridCount ?? 0) > 0;
  const modes = (focus?.explicitModeCount ?? 0) > 0;
  return {
    autolayout,
    component,
    tokens,
    styles,
    grid,
    easelGrid: grid || focus?.layoutWrap === 'WRAP',
    modes,
  };
}

function formatFocusSpeech(focus, t) {
  if (!focus) return t('relay.pet.say.easelEmpty');
  const name = focus.name || focus.type;
  const notes = [];
  if (focus.layoutMode === 'GRID' || (focus.layoutGridCount ?? 0) > 0) notes.push('GRID');
  else if (focus.layoutMode && focus.layoutMode !== 'NONE') {
    notes.push(focus.layoutWrap === 'WRAP' ? focus.layoutMode + ' WRAP' : focus.layoutMode);
  }
  if ((focus.boundVariableCount ?? 0) > 0) notes.push(t('relay.pet.inspector.varsCount', {count: focus.boundVariableCount}));
  if ((focus.explicitModeCount ?? 0) > 0) notes.push(t('relay.pet.inspector.modesCount', {count: focus.explicitModeCount}));
  if (focus.width !== null && focus.height !== null) {
    const size = focus.width + '×' + focus.height;
    if (notes.length) return t('relay.pet.say.selectSenior', {name, type: focus.type, size, notes: notes.join(' · ')});
    return t('relay.pet.say.selectSized', {name, type: focus.type, size});
  }
  return t('relay.pet.say.selectFocus', {name, type: focus.type});
}

function formatLogSpeech(entry, t, fallbackPage) {
  const target = entry.target || fallbackPage || t('relay.unknown');
  if (entry.phase === 'connect') {
    return {text: t('relay.pet.say.connect', {target}), goal: 49, arrival: 'call', arrivalRow: 3, fx: 'spark'};
  }
  if (entry.phase === 'start') {
    const startMap = {
      inspect: {text: entry.count > 1 ? t('relay.pet.say.startInspectMany', {target, count: entry.count}) : t('relay.pet.say.startInspect', {target}), goal: 29, arrival: 'inspect', arrivalRow: 8, fx: 'lens'},
      'fast-read': {text: t('relay.pet.say.startFastRead', {target}), goal: 29, arrival: 'inspect', arrivalRow: 8, fx: 'bolt'},
      navigate: {text: t('relay.pet.say.startNavigate', {target}), goal: 29, arrival: 'inspect', arrivalRow: 8, fx: 'lens'},
      profile: {text: t('relay.pet.say.startProfile', {target}), goal: 29, arrival: 'inspect', arrivalRow: 8, fx: 'lens'},
      review: {text: t('relay.pet.say.startReview', {target}), goal: 29, arrival: 'inspect', arrivalRow: 8, fx: 'lens'},
      edit: {text: t('relay.pet.say.startEdit', {target}), goal: 22, arrival: 'work', arrivalRow: 7, fx: 'bolt'},
      refactor: {text: t('relay.pet.say.startRefactor', {target}), goal: 22, arrival: 'work', arrivalRow: 7, fx: 'bolt'},
      tokens: {text: t('relay.pet.say.startTokens', {target}), goal: 22, arrival: 'work', arrivalRow: 7, fx: 'bolt'},
      import: {text: t('relay.pet.say.startImport', {target}), goal: 22, arrival: 'work', arrivalRow: 7, fx: 'bolt'},
      sync: {text: t('relay.pet.say.startSync', {target}), goal: 22, arrival: 'work', arrivalRow: 7, fx: 'bolt'},
      overlay: {text: t('relay.pet.say.startOverlay', {target}), goal: 29, arrival: 'work', arrivalRow: 7, fx: 'lens'},
    };
    const matched = startMap[entry.category] || {text: t('relay.pet.working'), goal: 22, arrival: 'work', arrivalRow: 7, fx: 'bolt'};
    return {...matched, holdBusy: true};
  }
  if (entry.phase === 'done') {
    const doneMap = {
      inspect: {text: entry.count > 1 ? t('relay.pet.say.doneInspectMany', {count: entry.count}) : t('relay.pet.say.doneInspect', {target}), goal: 49, arrival: 'celebrate', arrivalRow: 4, fx: 'check'},
      'fast-read': {text: entry.count > 1 ? t('relay.pet.say.doneInspectMany', {count: entry.count}) : t('relay.pet.say.doneInspect', {target}), goal: 49, arrival: 'celebrate', arrivalRow: 4, fx: 'check'},
      navigate: {text: t('relay.pet.say.doneNavigate', {target}), goal: 29, arrival: 'inspect', arrivalRow: 8, fx: 'bulb'},
      profile: {text: t('relay.pet.say.doneProfile', {target}), goal: 49, arrival: 'celebrate', arrivalRow: 4, fx: 'check'},
      review: {text: t('relay.pet.say.doneReview', {target}), goal: 49, arrival: 'celebrate', arrivalRow: 4, fx: 'check'},
      refactor: {text: t('relay.pet.say.doneRefactor', {target}), goal: 49, arrival: 'celebrate', arrivalRow: 4, fx: 'check'},
      tokens: {text: t('relay.pet.say.doneTokens', {target}), goal: 49, arrival: 'celebrate', arrivalRow: 4, fx: 'check'},
      import: {text: t('relay.pet.say.doneImport', {target}), goal: 49, arrival: 'celebrate', arrivalRow: 4, fx: 'check'},
      sync: {text: t('relay.pet.say.doneSync', {target}), goal: 49, arrival: 'celebrate', arrivalRow: 4, fx: 'check'},
      overlay: {text: t('relay.pet.say.doneOverlay'), goal: 49, arrival: 'celebrate', arrivalRow: 4, fx: 'check'},
      edit: {text: t('relay.pet.say.doneEdit', {target}), goal: 49, arrival: 'celebrate', arrivalRow: 4, fx: 'check'},
    };
    return doneMap[entry.category] || {text: t('relay.pet.done'), goal: 49, arrival: 'celebrate', arrivalRow: 4, fx: 'spark'};
  }
  if (entry.phase === 'partial') {
    return {
      text: t('relay.pet.say.partial', {failed: entry.failed || 1, total: entry.total || entry.count || 1}),
      goal: 68, arrival: 'worry', arrivalRow: 5, fx: 'sweat',
    };
  }
  if (entry.phase === 'error') {
    return {text: t('relay.pet.say.error'), goal: 68, arrival: 'worry', arrivalRow: 5, fx: 'sweat'};
  }
  return {text: t('relay.pet.say.retry'), goal: 22, arrival: 'wait', arrivalRow: 6, fx: null};
}

function deriveMilestones({canvas, focus, relayLog, relayStats, seenMilestones, t}) {
  const safeStats = relayStats || {completed: 0, reads: 0, edits: 0, errors: 0};
  const safeLog = Array.isArray(relayLog) ? relayLog : [];
  const caps = focusCapabilities(focus);
  const connected = safeStats.completed > 0 || safeLog.some(item => item.phase === 'connect' || item.phase === 'done');
  const reads = safeStats.reads > 0 || Boolean(canvas?.layerCount);
  const autoLayout = Boolean(seenMilestones?.autolayout) || caps.autolayout;
  const component = Boolean(seenMilestones?.component) || caps.component;
  const applied = new Set(safeLog.filter(item => item.phase === 'done' || item.phase === 'partial').map(item => item.category));
  const edits = safeStats.edits > 0 || ['sync', 'edit', 'refactor', 'tokens', 'import'].some(category => applied.has(category));
  const streak = safeStats.completed >= 3 && safeStats.errors === 0;
  const tokens = Boolean(seenMilestones?.tokens) || caps.tokens || applied.has('tokens') || applied.has('sync');
  const styles = Boolean(seenMilestones?.styles) || caps.styles;
  const grid = Boolean(seenMilestones?.grid) || caps.grid;
  const modes = Boolean(seenMilestones?.modes) || caps.modes;
  return [
    {id: 'connect', achieved: connected, label: t('relay.pet.milestone.connect')},
    {id: 'reads', achieved: reads, label: t('relay.pet.milestone.reads')},
    {id: 'autolayout', achieved: autoLayout, label: t('relay.pet.milestone.autolayout')},
    {id: 'component', achieved: component, label: t('relay.pet.milestone.component')},
    {id: 'edits', achieved: edits, label: t('relay.pet.milestone.edits')},
    {id: 'streak', achieved: streak, label: t('relay.pet.milestone.streak', {count: 3})},
    {id: 'tokens', achieved: tokens, label: t('relay.pet.milestone.tokens')},
    {id: 'styles', achieved: styles, label: t('relay.pet.milestone.styles')},
    {id: 'grid', achieved: grid, label: t('relay.pet.milestone.grid')},
    {id: 'modes', achieved: modes, label: t('relay.pet.milestone.modes')},
  ];
}

function formatLogRow(entry, t, fallbackPage) {
  const target = entry.target || fallbackPage || t('relay.unknown');
  let base;
  if (entry.phase === 'connect') base = t('relay.pet.logItem.connect', {target});
  else if (entry.category === 'inspect' || entry.category === 'fast-read') base = t('relay.pet.logItem.' + entry.category, {target, count: entry.count});
  else if (entry.category === 'relay') base = t('relay.pet.logItem.relay', {target: entry.code || entry.operation || target});
  else base = t('relay.pet.logItem.' + entry.category, {target});
  if (entry.phase === 'partial' && entry.total > 0) {
    return base + ' · ' + t('relay.result.items', {failed: entry.failed, total: entry.total});
  }
  return base;
}

const standing=(row=0, x=49, line=null, ms=0, speech=null, fx=null)=>({
  row,x,line,speech,fx,until:ms?performance.now()+ms:0,start:performance.now()
});
function travel(from,to,arrival,opts={}){
  const goal=clamp(to,19,81);
  const ms=Math.max(290,Math.round(Math.abs(from-goal)*(opts.playUntil?12:15)));
  return {
    ...standing(goal<from?2:1,from,opts.line??null,0,opts.speech??null,opts.fx??null),
    goal,ms,arrival,
    playUntil:opts.playUntil||0,
    arrivalRow:opts.arrivalRow??null,
    arrivalSpeech:opts.arrivalSpeech??null,
    arrivalFx:opts.arrivalFx??null,
    arrivalMs:opts.arrivalMs??0,
    holdBusy:opts.holdBusy===true,
  };
}
function position(action,now){
  const baseX=Number.isFinite(action?.x)?action.x:49;
  if(!action?.ms||!Number.isFinite(action.goal)||!Number.isFinite(action.start))return baseX;
  const u=clamp((now-action.start)/action.ms,0,1);
  const v=u<.15?u*u/.255:u>.85?1-(1-u)*(1-u)/.255:(u-.075)/.85;
  return baseX+(action.goal-baseX)*v;
}

const Portrait = memo(function Portrait({pet,row=0,index=0,skin}) {
  const [anchors,setAnchors]=useState(null);
  useEffect(()=>{
    if(!skin)return;
    let active=true;
    readAnchors(pet).then(points=>{if(active)setAnchors({pet,points});}).catch(()=>{if(active)setAnchors(null);});
    return ()=>{active=false;};
  },[pet,skin]);
  const anchor=anchors?.pet===pet?anchors.points[row][index]:null;
  const frame=useMemo(()=>sprite(pet,row,index),[pet,row,index]);
  return <span className="pet-portrait" aria-hidden="true">
    <span className="pet-fur" style={frame} />
    {skin&&anchor&&<img className="pet-decoration" alt="" src={skin.accessory} style={{left:anchor[0]+'%',top:anchor[1]+'%'}}/>}
  </span>;
});

function useActor({mode, moving, paused, greet, latestLog, focus, pageName, t}) {
  const [action,setAction]=useState(()=>greet?standing(3,49,'greet',duration(3)):standing());
  const [tick,setTick]=useState(()=>performance.now());
  const drag=useRef(null);
  const lastDrag=useRef(-1000);
  const previous=useRef(null);
  const seenLogSeq=useRef(latestLog?.seq||0);
  const seenFocusId=useRef(undefined);
  const roamStep=useRef(0);
  const trickStep=useRef(0);
  const rest=(x=49,speech=null,ms=0,fx=null)=>standing(mode==='busy'?7:mode==='wait'?6:mode==='error'?5:0,x,null,ms,speech,fx);
  function arriveFrom(a) {
    if (a.arrival === 'sleep') return standing(9, a.goal, 'sleep');
    if (a.arrival === 'ball') return {...standing(11, a.goal, 'play', duration(11)), left: a.goal < a.x, playUntil: a.playUntil};
    if (a.arrival === 'call') return standing(a.arrivalRow ?? 3, a.goal, 'come', a.arrivalMs || duration(3), a.arrivalSpeech, a.arrivalFx);
    if (a.arrival === 'inspect') return standing(a.arrivalRow ?? 8, a.goal, null, a.arrivalMs || LOG_SPEECH_MS, a.arrivalSpeech, a.arrivalFx || 'lens');
    if (a.arrival === 'work') return standing(a.arrivalRow ?? 7, a.goal, null, a.holdBusy ? 0 : (a.arrivalMs || LOG_SPEECH_MS), a.arrivalSpeech, a.arrivalFx || 'bolt');
    if (a.arrival === 'celebrate') return standing(a.arrivalRow ?? 4, a.goal, null, a.arrivalMs || LOG_SPEECH_MS, a.arrivalSpeech, a.arrivalFx || 'spark');
    if (a.arrival === 'treat') return standing(a.arrivalRow ?? 10, a.goal, null, a.arrivalMs || INTERACT_SPEECH_MS, a.arrivalSpeech, a.arrivalFx || 'heart');
    if (a.arrival === 'worry') return standing(a.arrivalRow ?? 5, a.goal, null, a.arrivalMs || LOG_SPEECH_MS, a.arrivalSpeech, a.arrivalFx || 'sweat');
    return rest(a.goal, a.arrivalSpeech, a.arrivalMs, a.arrivalFx);
  }
  function moveTo(from, to, arrival, opts = {}) {
    if (!moving) return arriveFrom({...opts, x: from, goal: clamp(to, 19, 81), arrival});
    return travel(from, to, arrival, opts);
  }
  useEffect(()=>{
    const first=previous.current===null;
    const entered=mode!==previous.current;
    previous.current=mode;
    if(first&&greet&&(mode==='idle'||mode==='done'))return;
    setAction(prev=>{
      const activeLog=(prev.until&&performance.now()<prev.until)||Boolean(prev.holdBusy&&mode==='busy')||Boolean(prev.ms&&prev.arrivalSpeech);
      if(activeLog&&entered&&(mode==='busy'||mode==='done'||mode==='wait'||mode==='error'))return prev;
      if(prev.speech&&!entered)return prev;
      return !first&&entered&&mode==='done'?standing(4,49,'done',duration(4),null,'spark'):rest(prev.x);
    });
  },[mode,moving]);
  useEffect(()=>{
    if(!latestLog || latestLog.seq===seenLogSeq.current)return;
    seenLogSeq.current=latestLog.seq;
    const cue=formatLogSpeech(latestLog,t,pageName);
    setAction(prev=>moveTo(prev.x,cue.goal,cue.arrival,{
      arrivalRow:cue.arrivalRow,
      arrivalSpeech:cue.text,
      arrivalFx:cue.fx,
      arrivalMs:cue.holdBusy?0:LOG_SPEECH_MS,
      holdBusy:cue.holdBusy,
      speech:cue.text,
      fx:cue.fx,
    }));
  },[latestLog?.seq,moving,pageName,t]);
  const focusLogSeq=useRef(latestLog?.seq??null);
  useEffect(()=>{
    const nextId=focus?.id||null;
    const nextLogSeq=latestLog?.seq??null;
    const logAdvanced=nextLogSeq!==focusLogSeq.current;
    focusLogSeq.current=nextLogSeq;
    if(seenFocusId.current===undefined){seenFocusId.current=nextId;return;}
    if(!nextId || nextId===seenFocusId.current || mode==='busy')return;
    seenFocusId.current=nextId;
    if(logAdvanced)return;
    const text=formatFocusSpeech(focus,t);
    setAction(prev=>standing(8,prev.x,null,SELECTION_SPEECH_MS,text,'bulb'));
  },[focus?.id,latestLog?.seq,mode,t]);
  useEffect(()=>{
    if(paused||drag.current)return;
    let token,last=0,previousFrame=-1;
    const start=performance.now();
    const frame=now=>{
      if(document.hidden){token=requestAnimationFrame(frame);return;}
      const elapsed=now-action.start;
      if(action.ms&&(!moving||elapsed>=action.ms)){
        setAction(arriveFrom(action));
        return;
      }
      if(action.until&&now>=action.until){
        setAction(moving&&action.playUntil>now?travel(action.x,action.left?78:22,'ball',{playUntil:action.playUntil}):rest(action.x));
        return;
      }
      if((mode==='idle'||mode==='done')&&action.row===0&&!action.speech&&moving&&now-start>ROAM_DELAY_MS){
        const step=roamStep.current++%4;
        if(step===0)setAction(travel(action.x,29,'inspect',{arrivalSpeech:focus?formatFocusSpeech(focus,t):t('relay.pet.say.patrol'),arrivalMs:INTERACT_SPEECH_MS}));
        else if(step===1)setAction(travel(action.x,68,'patrol',{arrivalSpeech:t('relay.pet.say.patrol'),arrivalMs:INTERACT_SPEECH_MS}));
        else if(step===2)setAction(travel(action.x,56,'call',{arrivalRow:3,arrivalSpeech:t('relay.pet.idle'),arrivalMs:duration(3)}));
        else setAction(travel(action.x,31));
        return;
      }
      const index=frameAt(action.row,elapsed);
      if(action.ms?now-last>=24:index!==previousFrame){
        setTick(now);previousFrame=index;last=now;
      }
      if(moving||action.until||action.ms)token=requestAnimationFrame(frame);
    };
    token=requestAnimationFrame(frame);
    return ()=>cancelAnimationFrame(token);
  },[action,mode,moving,paused,focus,t]);
  const x=position(action,tick);
  const elapsed=Math.max(0,tick-action.start);
  const phase=action.ms?Math.min(.999,elapsed/action.ms)*duration(action.row)*Math.max(1,Math.round(Math.abs(action.goal-action.x)/42)):elapsed;
  const index=moving?frameAt(action.row,phase):({3:1,5:2,6:2,8:2,9:2,10:2}[action.row]||0);
  function drop(e) {
    if(e.pointerId!==drag.current?.id)return;
    if(drag.current.moved){
      lastDrag.current=performance.now();
      setAction(standing(6,drag.current.x,'come',DRAG_SPEECH_MS));
    }else setAction(a=>({...a}));
    drag.current=null;
  }
  const handlers={
    onPointerDown(e){
      if(!e.isPrimary||e.button!==0)return;
      e.currentTarget.setPointerCapture(e.pointerId);
      drag.current={id:e.pointerId,x,origin:x,client:e.clientX,width:e.currentTarget.parentElement.clientWidth};
    },
    onPointerMove(e){
      const d=drag.current;
      if(e.pointerId!==d?.id)return;
      const delta=e.clientX-d.client;
      if(!d.moved&&Math.abs(delta)<4)return;
      d.moved=true;
      const to=clamp(d.origin+delta*100/d.width,19,81);
      setAction(standing(to<d.x?2:1,to));d.x=to;
    },
    onPointerUp:drop,onPointerCancel:drop,onLostPointerCapture:drop,
    onClick(e){
      if(e.detail&&performance.now()-lastDrag.current<320)return;
      if(action.row===9){setAction(standing(3,x,'come',920,null,'spark'));return;}
      const step=trickStep.current++%4;
      if(step===0)setAction(standing(10,x,'happy',duration(10),null,'heart'));
      else if(step===1)setAction(standing(4,x,null,INTERACT_SPEECH_MS,t('relay.pet.say.trickJump'),'spark'));
      else if(step===2)setAction(standing(3,x,'greet',duration(3),null,'note'));
      else setAction(standing(8,x,null,INTERACT_SPEECH_MS,focus?formatFocusSpeech(focus,t):t('relay.pet.say.patrol'),'lens'));
    },
    onKeyDown(e){
      if(['ArrowLeft','ArrowRight'].includes(e.key)){
        e.preventDefault();
        if(!e.repeat)setAction(moveTo(x,x+(e.key==='ArrowRight'?20:-20),'call'));
      } else if(e.key==='ArrowUp'){
        e.preventDefault();
        if(!e.repeat)setAction(standing(4,x,null,INTERACT_SPEECH_MS,t('relay.pet.say.trickJump'),'spark'));
      }
    }
  };
  return {x,action,index,handlers,setAction,moveTo};
}

function Actor({pet,name,t,art,skin,mode,paused,moving,speech,attention,guide,greet,canvas,latestLog,stats,pageName,selectionLabel,logCount,onOpen}) {
  const focus=canvas?.focus||null;
  const focusCaps=focusCapabilities(focus);
  const {x,index,action,handlers,setAction,moveTo}=useActor({mode,moving,paused,greet,latestLog,focus,pageName,t});
  const [snacks,setSnacks]=useState(0);
  const fx=action.fx||(action.row===10?'heart':action.row===4?'spark':null);
  const defaultKey=action.line||(mode==='busy'?'working':mode==='done'?'done':'idle');
  const urgentLog=Boolean((latestLog?.phase==='retry'||latestLog?.phase==='error'||latestLog?.phase==='partial')&&action.speech);
  const line=urgentLog?action.speech:(attention||action.speech||t('relay.pet.'+defaultKey,{name}));
  const anchor=clamp(x,30,70);
  const bubbleStyle={left:anchor+'%',bottom:action.row===9?'46%':action.row===4?'68%':action.row===1||action.row===2?'59%':'65%'};
  const player=action.playUntil;
  const hasError=stats.errors>0||mode==='error';
  function inspectEasel() {
    if(Math.abs(x-29)<6&&action.row===8){onOpen('folder');return;}
    const text=formatFocusSpeech(focus,t);
    setAction(moveTo(x,29,'inspect',{arrivalSpeech:text,arrivalFx:'lens',arrivalMs:INTERACT_SPEECH_MS,speech:text,fx:'lens'}));
  }
  function feedTreat() {
    const next=snacks+1;
    setSnacks(next);
    const key=next%2?'snack1':'snack2';
    const text=t('relay.pet.say.'+key);
    setAction(moveTo(x,24,'treat',{arrivalSpeech:text,arrivalFx:next%2?'heart':'note',arrivalMs:INTERACT_SPEECH_MS,speech:text,fx:'heart'}));
  }
  function visitTrophy() {
    if(Math.abs(x-56)<6&&action.row===4){onOpen('trophy');return;}
    const text=stats.completed>0?t('relay.pet.say.trophyCount',{completed:stats.completed}):t('relay.pet.say.trophyZero');
    setAction(moveTo(x,56,'celebrate',{arrivalSpeech:text,arrivalFx:'spark',arrivalMs:INTERACT_SPEECH_MS,speech:text,fx:'spark'}));
  }
  function briefStatus() {
    const text=t('relay.pet.say.briefing',{page:pageName,selection:selectionLabel,completed:stats.completed});
    setAction(standing(8,x,null,INTERACT_SPEECH_MS,text,'bulb'));
  }
  return <>
    <button type="button" className="pet-artifact pet-easel" aria-label={t('relay.pet.easel')}
      data-active={Boolean(focus)||undefined} onClick={inspectEasel}>
      <EaselSprite
        color={focus?.fill}
        kind={focus?.type}
        hasTokens={focusCaps.tokens}
        isGrid={focusCaps.easelGrid}
        hasStyles={focusCaps.styles}
      />
    </button>
    <button type="button" className="pet-artifact pet-trophy" aria-label={t('relay.pet.trophy')}
      data-completed={stats.completed} onClick={visitTrophy}>
      <TrophySprite completed={stats.completed}/>
    </button>
    <button type="button" className="pet-artifact pet-snack" aria-label={t('relay.pet.snack')}
      onClick={feedTreat}>
      <SnackSprite fed={snacks}/>
    </button>
    <button type="button" className="pet-artifact pet-logbook" aria-label={t('relay.pet.logs')}
      data-active={logCount>0||undefined} onClick={()=>onOpen('logs')}>
      <LogbookSprite active={logCount>0} hasError={hasError}/>
      {logCount>0&&<span className="pet-badge">{logCount}</span>}
    </button>
    <button type="button" className="pet-zone pet-ball" aria-label={t('relay.pet.ball')}
      onClick={()=>setAction(moveTo(x,x<50?78:22,'ball',{playUntil:performance.now()+PLAY_DURATION_MS}))}/>
    <button type="button" className="pet-zone pet-bed" aria-label={t('relay.pet.bed')}
      onClick={()=>setAction(action.row===9?standing(3,x,'come',900):moveTo(x,80,'sleep'))}/>
    <button type="button" className="pet-floor" aria-label={t('relay.pet.call')} onClick={e=>{
      const b=e.currentTarget.parentElement.getBoundingClientRect();
      const targetX=e.detail&&b&&Number.isFinite(b.width)&&b.width>0&&Number.isFinite(e.clientX)?(e.clientX-b.left)*100/b.width:49;
      setAction(moveTo(x,targetX,'call'));
    }}/>
    <button type="button" className="pet-actor" {...handlers}
      style={{left:x+'%',bottom:action.row===9?'8%':'14%'}}
      aria-label={name+' · '+t('relay.pet.pet')} aria-keyshortcuts="ArrowLeft ArrowRight ArrowUp"
      data-pose={action.row} data-frame={index} data-mirror={action.left||undefined}>
      <Portrait pet={pet} row={action.row} index={index} skin={skin} />
      <PixelFx kind={fx} art={art}/>
    </button>
    {player>0&&<img className="pet-toy" alt="" src={art.yarn}
      style={{left:(action.ms?x+(action.goal>action.x?11:-11):action.left?13:87)+'%'}}/>}
    {guide?<div className="pet-bubble pet-guide">
      <i className="pet-guide-tail" aria-hidden="true" style={{left:anchor+'%'}}/>
      <p role="status">{guide.say}</p>
      {guide.prompt&&<CodexPrompt hidden prompt={guide.prompt} t={t} onBlocked={()=>onOpen('laptop')}/>}
    </div>:(speech||attention)&&<button type="button" className="pet-bubble" aria-live="polite"
      aria-label={t('relay.pet.brief')} onClick={briefStatus} style={bubbleStyle}>
      {line}
    </button>}
  </>;
}

function Popup({title,close,art,children}) {
  const ref=useRef(null);
  // A layout effect closes the dialog while it is still in the page, so the browser gives focus back to the opener.
  useLayoutEffect(()=>{
    const dialog=ref.current;
    dialog.showModal();
    return ()=>dialog.close();
  },[]);
  return <dialog className="pet-modal" ref={ref} aria-labelledby="pet-panel-title"
    onCancel={e=>{e.preventDefault();close();}} onClick={e=>{if(e.target===ref.current)close();}}>
    <div className="pet-sheet">
      <div className="pet-head"><h2 id="pet-panel-title">{title}</h2>
        <button type="button" aria-label={close.label} onClick={close}><img alt="" src={art.x}/></button>
      </div>
      {children}
    </div>
  </dialog>;
}

function Rename({name,names,save,pet,words}) {
  const [draft,setDraft]=useState(name);
  const kept=clean(draft);
  return <form onSubmit={e=>{e.preventDefault();if(kept)save(kept);}}>
    <label className="pet-entry">
      <Portrait pet={pet}/>
      <input aria-label={words('rename')} maxLength={24} value={draft} placeholder={name}
        onChange={e=>setDraft(e.target.value)} autoComplete="off" />
    </label>
    <p role="status">{kept===tidy(draft)?words('local'):words('kept',{name:kept})}</p>
    <div className="pet-actions">
      <button type="button" onClick={()=>setDraft(PetPack.randomName([...names,draft]))}>{words('shuffle')}</button>
      <button type="submit" disabled={!kept}>{words('save')}</button>
    </div>
  </form>;
}

function useMotion() {
  const [reduced,setReduced]=useState(()=>window.matchMedia('(prefers-reduced-motion: reduce)').matches);
  useEffect(()=>{
    const m=window.matchMedia('(prefers-reduced-motion: reduce)');
    const change=()=>setReduced(m.matches);
    m.addEventListener('change',change);
    return ()=>m.removeEventListener('change',change);
  },[]);
  return reduced;
}

export default function PetRoom({catalog,channel,t,locale,status,headline,attention,guide,suggestions,selection,children,renderDetails}) {
  const {shelf,unsaved,update}=useShelf(catalog,channel);
  const reduced=useMotion();
  const [page,setPage]=useState('');
  const [error,setError]=useState('');
  const [pending,setPending]=useState(null);
  const [reading,setReading]=useState(false);
  const [greetings,greet]=useState(0);
  const version=useRef(0);
  const fileRef=useRef(null);
  const open=next=>{version.current++;setPage(next);setPending(null);setError('');setReading(false);};
  const words=(key,params)=>t('relay.pet.'+key,params);
  const logTimeFormatter=useMemo(()=>new Intl.DateTimeFormat(locale,{hour:'2-digit',minute:'2-digit',second:'2-digit'}),[locale]);
  const {state}=channel;
  const {art,backgrounds}=catalog;
  const unavailable=state.staleSince||state.status==='offline'||state.status==='uncertain';
  const mode=unavailable?'wait':attention?'error':state.status==='busy'?'busy':state.lastResult==='ok'?'done':'idle';
  const prefs=shelf?.prefs;
  const skin=shelf?.skin;
  const active=prefs?.active;
  const showHud=prefs?.hud!==false;
  const canvas=state.canvas||null;
  const focus=canvas?.focus||null;
  const relayLog=Array.isArray(state.relayLog)?state.relayLog:[];
  const relayStats=state.relayStats||{completed:0,reads:0,edits:0,errors:0};
  const [seenMilestones,setSeenMilestones]=useState({autolayout:false,component:false,tokens:false,styles:false,grid:false,modes:false});
  const focusCaps=useMemo(()=>focusCapabilities(focus),[focus]);
  useEffect(()=>{
    if((focusCaps.autolayout&&!seenMilestones.autolayout)||(focusCaps.component&&!seenMilestones.component)
      ||(focusCaps.tokens&&!seenMilestones.tokens)||(focusCaps.styles&&!seenMilestones.styles)
      ||(focusCaps.grid&&!seenMilestones.grid)||(focusCaps.modes&&!seenMilestones.modes)){
      setSeenMilestones(prev=>({
        autolayout:prev.autolayout||focusCaps.autolayout,
        component:prev.component||focusCaps.component,
        tokens:prev.tokens||focusCaps.tokens,
        styles:prev.styles||focusCaps.styles,
        grid:prev.grid||focusCaps.grid,
        modes:prev.modes||focusCaps.modes,
      }));
    }
  },[focusCaps,seenMilestones]);
  const latestLog=relayLog.length?relayLog[relayLog.length-1]:null;
  const milestones=useMemo(()=>deriveMilestones({canvas,focus,relayLog,relayStats,seenMilestones,t}),[canvas,focus,relayLog,relayStats,seenMilestones,t]);
  const achievedMilestones=milestones.filter(item=>item.achieved).length;
  const trophyTier=getTrophyTier(relayStats.completed);
  const pageName=state.page?.name||t('relay.unknown');
  const first=useMemo(()=>shelf?.extra?[...catalog.first,{id:guest,...shelf.extra}]:catalog.first,[catalog,shelf?.extra]);
  const current=[...first,...catalog.second].find(p=>p.id===active);
  const scene=skin?.background||(prefs?.scene==='custom'?shelf.background?.background:backgrounds[prefs?.scene])||backgrounds.room;
  const close=()=>open('');
  close.label=words('close');
  const choose=id=>{update({active:id});greet(n=>n+1);close();};
  const hudFocus=focus
    ? (focus.name||focus.type)+(state.selectionTotal>1?' (+'+(state.selectionTotal-1)+')':'')+(focus.width!==null&&focus.height!==null?' · '+focus.width+'×'+focus.height:'')
    : state.selectionTotal>0 ? t('relay.pet.hudLayers',{count:state.selectionTotal}) : words('hudEmpty');
  const hudText=pageName+' · '+hudFocus;
  function commit(item){
    const {key,data}=item;
    if(key==='extra'){
      const names={...prefs.names};
      names[guest]=PetPack.randomName(Object.values(names));
      update({active:guest,names},{extra:data});
      greet(n=>n+1);
    }else if(key==='background'){
      update({scene:'custom'},{background:data,...(skin?{skin:null}:{})});
    }else update({},{skin:data});
    close();
  }
  async function receiveFile(e){
    const file=e.target.files[0];
    e.target.value='';
    if(!file)return;
    const n=++version.current;
    setReading(true);setError('');
    try{
      const header=new Uint8Array(await file.slice(0,1).arrayBuffer());
      const asset=header[0]===137?null:await PetPack.unpack(file);
      const isPet=asset?.format===PetPack.format;
      const data=isPet?await PetPack.parse(jsonFile(asset)):await PetPack.scene(asset?jsonFile(asset):file);
      if(n!==version.current)return;
      if(isPet&&(data.atlas.length+data.extra.length>catalog.limits.pet||Math.max(data.atlas.length,data.extra.length)>=catalog.limits.pet)) {
        setError('tooLarge');return;
      }
      const key=isPet?'extra':data.accessory?'skin':'background';
      if(key!=='skin'&&shelf[key])setPending({key,data});
      else commit({key,data});
    }catch(e){if(n===version.current)setError(e.tooLarge?'tooLarge':'invalid');}
    finally{if(n===version.current)setReading(false);}
  }
  const load=<button type="button" disabled={reading} onClick={()=>fileRef.current?.click()}>{words('load')}</button>;
  const support=<>
    <input ref={fileRef} hidden type="file" accept=".json,.png,.zip" onChange={receiveFile}/>
    <p className="pet-note" role="status">{words(error||(reading?'pending':'importHint'))}</p>
  </>;
  function petRow(pets){
    return <div className="pet-row">{pets.map(p=>
      <button type="button" className="pet-choice" key={p.id} onClick={()=>choose(p.id)}
        title={prefs.names[p.id]} aria-pressed={active===p.id}>
        <Portrait pet={p} row={3} index={1} skin={skin}/><span>{prefs.names[p.id]}</span>
      </button>)}</div>;
  }
  const options=page==='pets'||page==='backgrounds';
  const popupTitle=words(page);
  return <main className="pet-home" lang={locale} aria-label={t('relay.title')}
    data-still={reduced||!prefs?.motion} data-default={active}>
    <div className="pet-world" style={{backgroundImage:'url('+scene+')'}}>
      <div className="pet-topbar">
        <button type="button" className="pet-sign" data-mode={mode} onClick={()=>open('laptop')}>
          <span role="status">{status}</span>
        </button>
        <div className="pet-hud" data-collapsed={!showHud||undefined}>
          {showHud&&<button type="button" className="pet-hud-chip" onClick={()=>open('folder')} title={hudText}>
            {focus?.fill&&<span className="pet-swatch" style={{backgroundColor:focus.fill}} aria-hidden="true"/>}
            <span className="pet-hud-text">{hudText}</span>
          </button>}
          <button type="button" className="pet-hud-toggle" aria-expanded={showHud}
            aria-label={words(showHud?'hudHide':'hudShow')} disabled={!prefs}
            onClick={()=>prefs&&update({hud:!showHud})}>
            {showHud?'‹':'›'}
          </button>
        </div>
        <div className="pet-tools">
          {['pets','settings'].map(k=><button type="button" key={k} aria-label={words(k)} disabled={!prefs}
            onClick={()=>open(k)}><img alt="" src={art[k]}/></button>)}
        </div>
      </div>
      <button type="button" className="pet-zone pet-laptop" data-busy={mode==='busy'||undefined}
        aria-label={words('laptop')} onClick={()=>open('laptop')}/>
      <button type="button" className="pet-zone pet-folder"
        aria-label={words('folder')} onClick={()=>open('folder')}/>
      {current?<Actor key={active+'-'+greetings} greet={greetings>0} pet={current} name={prefs.names[active]} t={t} art={art} skin={skin}
        paused={Boolean(page)} mode={mode} moving={prefs.motion&&!reduced} speech={prefs.speech}
        attention={attention||(unavailable?headline:'')} guide={guide} canvas={canvas} latestLog={latestLog} stats={relayStats}
        pageName={pageName} selectionLabel={selection} logCount={relayLog.length} onOpen={open} />
        :<span className="pet-bubble pet-loading">{headline}</span>}
      {unsaved&&<span role="alert" className="pet-unsaved">{words('unsaved')}</span>}
    </div>
    {page&&<Popup key={page} art={art} title={popupTitle} close={close}>
      {page==='laptop'&&(renderDetails?renderDetails():children)}
      {page==='folder'&&<>
        <dl className="pet-context">
          <dt>{t('relay.file')}</dt><dd>{state.file?.name||t('relay.unknown')}</dd>
          <dt>{t('relay.page')}</dt><dd>{pageName}</dd>
          <dt>{t('relay.selection.title')}</dt><dd>{selection}</dd>
        </dl>
        {canvas&&(canvas.pageCount!==null||canvas.layerCount!==null||canvas.zoom!==null)&&<div className="pet-doc-badges">
          {(canvas.pageCount!==null||canvas.layerCount!==null)&&<span>{t('relay.pet.inspector.docSummary',{pages:canvas.pageCount??0,layers:canvas.layerCount??0})}</span>}
          {canvas.zoom!==null&&<span>{t('relay.pet.inspector.zoom',{zoom:canvas.zoom})}</span>}
        </div>}
        {suggestions.length>0&&<section className="pet-suggest" aria-label={t('relay.suggest.title')}>
          <h3>{t('relay.suggest.title')}</h3>
          {suggestions.map(message=><CodexPrompt key={message} prompt={message} t={t}/>)}
        </section>}
        {focus&&<section className="pet-inspector-card" aria-label={words('inspector.focus')}>
          <div className="pet-inspector-head">
            <strong>{focus.name||focus.type}</strong>
            <span className="pet-pill">{focus.type}</span>
          </div>
          <dl className="pet-inspector-grid">
            {focus.width!==null&&focus.height!==null&&<><dt>{words('inspector.size')}</dt><dd>{focus.width} × {focus.height}</dd></>}
            {focus.x!==null&&focus.y!==null&&<><dt>{words('inspector.position')}</dt><dd>{focus.x}, {focus.y}</dd></>}
            {focus.fill&&<><dt>{words('inspector.fill')}</dt><dd><span className="pet-swatch" style={{backgroundColor:focus.fill}} aria-hidden="true"/>{focus.fill}</dd></>}
            {focus.stroke&&<><dt>{words('inspector.stroke')}</dt><dd><span className="pet-swatch" style={{backgroundColor:focus.stroke}} aria-hidden="true"/>{focus.stroke}{focus.strokeWeight!=null&&focus.strokeWeight>0?' · '+focus.strokeWeight+'px':''}</dd></>}
            {focus.opacity!==null&&focus.opacity<100&&<><dt>{words('inspector.opacity')}</dt><dd>{focus.opacity}%</dd></>}
            {focus.cornerRadius!==null&&focus.cornerRadius>0&&<><dt>{words('inspector.radius')}</dt><dd>{focus.cornerRadius}</dd></>}
            {focus.layoutMode&&<><dt>{words('inspector.layout')}</dt><dd>{[focus.layoutMode,focus.layoutMode==='GRID'&&focus.gridColumnCount!=null&&focus.gridRowCount!=null?t('relay.pet.inspector.gridValue',{cols:focus.gridColumnCount,rows:focus.gridRowCount}):'',focus.childCount!==null?t('relay.pet.inspector.children',{count:focus.childCount}):''].filter(Boolean).join(' · ')}</dd></>}
            {(focus.layoutWrap==='WRAP'||focus.itemSpacing!==null||focus.counterAxisSpacing!==null||focus.gridColumnGap!=null||focus.gridRowGap!=null)&&<><dt>{words('inspector.spacing')}</dt><dd>{[focus.layoutWrap==='WRAP'?'WRAP':'',focus.itemSpacing!==null?t('relay.pet.inspector.gapValue',{value:focus.itemSpacing}):'',focus.counterAxisSpacing!==null?t('relay.pet.inspector.rowGapValue',{value:focus.counterAxisSpacing}):'',focus.gridColumnGap!=null?t('relay.pet.inspector.colGapValue',{value:focus.gridColumnGap}):'',focus.gridRowGap!=null?t('relay.pet.inspector.rowGapValue',{value:focus.gridRowGap}):''].filter(Boolean).join(' · ')}</dd></>}
            {(focus.layoutSizingHorizontal||focus.layoutSizingVertical)&&<><dt>{words('inspector.sizing')}</dt><dd>{[focus.layoutSizingHorizontal,focus.layoutSizingVertical].filter(Boolean).join(' / ')}</dd></>}
            {focus.fontFamily&&<><dt>{words('inspector.font')}</dt><dd>{[focus.fontFamily,focus.fontStyle,focus.fontSize].filter(Boolean).join(' · ')}</dd></>}
            {((focus.layoutGridCount??0)>0||focus.hasGridStyle)&&<><dt>{words('inspector.grids')}</dt><dd>{[focus.layoutGridCount>0?String(focus.layoutGridCount):'',focus.hasGridStyle?words('inspector.gridStyle'):''].filter(Boolean).join(' · ')}</dd></>}
            {((focus.effectCount??0)>0||focus.hasEffectStyle)&&<><dt>{words('inspector.effects')}</dt><dd>{[focus.effectCount>0?String(focus.effectCount):'',focus.hasEffectStyle?words('inspector.effectStyle'):''].filter(Boolean).join(' · ')}</dd></>}
            {(focus.hasTextStyle||focus.hasFillStyle||focus.hasStrokeStyle)&&<><dt>{words('inspector.styles')}</dt><dd>{[focus.hasTextStyle?words('inspector.textStyle'):'',focus.hasFillStyle?words('inspector.fillStyle'):'',focus.hasStrokeStyle?words('inspector.strokeStyle'):''].filter(Boolean).join(' · ')}</dd></>}
            {((focus.boundVariableCount??0)>0||(focus.explicitModeCount??0)>0)&&<><dt>{words('inspector.tokens')}</dt><dd>{[focus.boundVariableCount>0?t('relay.pet.inspector.varsCount',{count:focus.boundVariableCount}):'',focus.explicitModeCount>0?t('relay.pet.inspector.modesCount',{count:focus.explicitModeCount}):''].filter(Boolean).join(' · ')}</dd></>}
            {((focus.componentPropertyCount??0)>0||focus.variantProperties)&&<><dt>{words('inspector.variants')}</dt><dd>{[focus.componentPropertyCount>0?t('relay.pet.inspector.propsCount',{count:focus.componentPropertyCount}):'',...(focus.variantProperties?Object.entries(focus.variantProperties).map(([k,v])=>k+'='+v):[])].filter(Boolean).join(' · ')}</dd></>}
          </dl>
        </section>}
        {state.selection.length>1&&<ul className="pet-layer-list">
          {state.selection.slice(0,6).map(item=><li key={item.id}><span>{item.name||item.type}</span><small>{item.type}</small></li>)}
        </ul>}
        <div className="pet-actions">
          <button type="button" onClick={()=>open('logs')}>{words('logs')}</button>
          <button type="button" onClick={()=>open('trophy')}>{words('trophy')}</button>
          <button type="button" onClick={()=>open('laptop')}>{words('diagnostics')}</button>
        </div>
      </>}
      {page==='trophy'&&<>
        <p className="pet-log-stats">{t('relay.pet.milestone.summary',{achieved:achievedMilestones,total:milestones.length,tier:trophyTier})}</p>
        <p className="pet-note">{t('relay.pet.logStats',relayStats)}</p>
        <ul className="pet-milestone-list">
          {milestones.map(item=><li key={item.id} className="pet-milestone-row" data-achieved={String(item.achieved)}>
            <span>{item.label}</span>
            <span className="pet-log-phase">{t('relay.pet.milestone.'+(item.achieved?'achieved':'pending'))}</span>
          </li>)}
        </ul>
        <div className="pet-actions">
          <button type="button" onClick={()=>open('logs')}>{words('logs')}</button>
          <button type="button" onClick={()=>open('folder')}>{words('folder')}</button>
        </div>
      </>}
      {page==='logs'&&<>
        <p className="pet-log-stats">{t('relay.pet.logStats',relayStats)}</p>
        {relayLog.length===0?<p className="pet-note">{words('logEmpty')}</p>:
          <ul className="pet-log-list">
            {relayLog.slice().reverse().map(item=><li key={item.seq} className="pet-log-row" data-phase={item.phase}>
              <span className="pet-log-phase">{t('relay.pet.logPhase.'+item.phase)}</span>
              <span className="pet-log-msg">{formatLogRow(item,t,pageName)}</span>
              <time dateTime={item.at}>{Number.isFinite(Date.parse(item.at))?logTimeFormatter.format(new Date(item.at)):''}</time>
            </li>)}
          </ul>}
        <div className="pet-actions">
          <button type="button" onClick={()=>open('trophy')}>{words('trophy')}</button>
          <button type="button" onClick={()=>open('folder')}>{words('folder')}</button>
          <button type="button" onClick={()=>open('laptop')}>{words('diagnostics')}</button>
        </div>
      </>}
      {page==='rename'&&<Rename name={prefs.names[active]} names={Object.values(prefs.names)}
        pet={current} words={words} save={name=>{update({names:{...prefs.names,[active]:name}});greet(n=>n+1);close();}}/>}
      {page==='settings'&&<>
        <button className="pet-scenery" type="button" onClick={()=>open('backgrounds')}>
          <img src={scene} alt=""/>{words('backgrounds')}<span>›</span>
        </button>
        {['motion','speech','hud'].map(k=><button className="pet-toggle" key={k} type="button" role="switch"
          aria-checked={prefs[k]&&!(k==='motion'&&reduced)} disabled={k==='motion'&&reduced}
          onClick={()=>update({[k]:!prefs[k]})}>{words(k)}<span/></button>)}
        <LanguageSelect id="relay-locale" value={state.localePreference??'auto'} onChange={channel.selectLocale} automatic/>
      </>}
      {page==='pets'&&!pending&&<>
        {petRow(first)}{petRow(catalog.second)}
        <div className="pet-actions">
          <button type="button" onClick={()=>open('rename')}>{words('rename')}</button>{load}
          {active===guest&&<button type="button" onClick={()=>{
            const names={...prefs.names};delete names[guest];
            update({active:catalog.first[0].id,names},{extra:null});close();
          }}>{words('remove')}</button>}
        </div>
      </>}
      {page==='backgrounds'&&!pending&&<>
        <div className="pet-scenes">
          {Object.entries({...backgrounds,...(shelf.background?{custom:shelf.background.background}:{})}).map(([id,src])=>
            <button type="button" key={id} aria-pressed={!skin&&prefs.scene===id}
              onClick={()=>{update({scene:id},skin?{skin:null}:{});close();}}>
              <img src={src} alt=""/>{words(id)}
            </button>)}
        </div>
        <div className="pet-actions">
          {load}
          {skin&&<button type="button" onClick={()=>{update({},{skin:null});close();}}>{words('clearSkin')}</button>}
          {shelf.background&&<button type="button" onClick={()=>{
            update({scene:prefs.scene==='custom'?'room':prefs.scene},{background:null});close();
          }}>{words('removeRoom')}</button>}
        </div>
      </>}
      {pending&&<><p>{words('replace')}</p><div className="pet-actions">
        <button type="button" onClick={()=>setPending(null)}>{words('cancel')}</button>
        <button type="button" onClick={()=>commit(pending)}>{words('apply')}</button>
      </div></>}
      {options&&support}
    </Popup>}
  </main>;
}
