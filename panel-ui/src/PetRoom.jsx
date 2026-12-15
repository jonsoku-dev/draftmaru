import React, {useEffect, useMemo, useRef, useState} from 'react';
import PetPack from '../../library/panel-design/petPack.js';
import {LanguageSelect} from './components.jsx';
import './styles/pets.css';

const guest = 'guest';
const ROAM_DELAY_MS = 6500;
const clamp = (x, a, b) => Math.min(b, Math.max(a,x));
const duration = row => PetPack.actions[row][2].reduce((x,y) => x+y,0);
const jsonFile = value => new Blob([JSON.stringify(value)]);
const clean = s => typeof s === 'string' ? Array.from(s.replace(/[\u0000-\u001f\u007f-\u009f\u202a-\u202e\u2066-\u2069]/g,'').trim()).slice(0,12).join('') : '';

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
    motion:saved?.motion!==false, speech:saved?.speech!==false,
    scene:(room && saved?.scene==='custom') || Object.hasOwn(catalog.backgrounds, saved?.scene) ? saved.scene : 'room'};
}

function useShelf(catalog, channel) {
  const {canSelectLocale, acceptsPet, petRequest} = channel;
  const [shelf,setShelf] = useState(null);
  const [unsaved,setUnsaved] = useState(false);
  useEffect(()=>{
    if (!canSelectLocale) return;
    let alive = true;
    async function receive(event) {
      const msg=event.data?.pluginMessage;
      if (!acceptsPet(msg)) return;
      if (!msg.ok) setUnsaved(true);
      if (msg.operation!=='read') return;
      const read = async (file, parse) => {
        if (!file) return null;
        try {return await parse(jsonFile(file));}
        catch {if(alive)setUnsaved(true);return null;}
      };
      const [extra,background,skin]=await Promise.all([
        read(msg.extra,PetPack.parse),read(msg.background,PetPack.scene),read(msg.skin,PetPack.scene)
      ]);
      if (!alive) return;
      const prefs=preferences(catalog,msg.prefs,extra,background);
      setShelf({prefs,extra,background,skin});
      if (msg.ok && !msg.prefs) petRequest('preferences',prefs);
    }
    window.addEventListener('message', receive);
    petRequest('read');
    return ()=>{alive=false;window.removeEventListener('message',receive);};
  },[canSelectLocale,acceptsPet,petRequest,catalog]);
  function update(change, patches={}) {
    const prefs={...shelf.prefs,...change};
    for (const [key,value] of Object.entries(patches)) {
      const op=key==='extra'?(value?'import':'remove'):value?key:'clear-'+key;
      petRequest(op,value);
    }
    petRequest('preferences',prefs);
    setShelf({...shelf,...patches,prefs});
  }
  return {shelf,unsaved,update};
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

const standing=(row=0, x=49, line=null, ms=0)=>({row,x,line,until:ms?performance.now()+ms:0,start:performance.now()});
function travel(from,to,arrival,playUntil=0){
  const goal=clamp(to,19,81);
  const ms=Math.max(290,Math.round(Math.abs(from-goal)*(playUntil?12:15)));
  return {...standing(goal<from?2:1,from),goal,ms,arrival,playUntil};
}
function position(action,now){
  if(!action.ms)return action.x;
  const u=clamp((now-action.start)/action.ms,0,1);
  const v=u<.15?u*u/.255:u>.85?1-(1-u)*(1-u)/.255:(u-.075)/.85;
  return action.x+(action.goal-action.x)*v;
}

function Portrait({pet,row=0,index=0,skin}) {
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
}

function useActor(mode, moving, paused, greet) {
  const [action,setAction]=useState(()=>greet?standing(3,49,'greet',duration(3)):standing());
  const [tick,setTick]=useState(()=>performance.now());
  const drag=useRef(null);
  const lastDrag=useRef(-1000);
  const previous=useRef(null);
  const rest=(x=49)=>standing(mode==='busy'?7:mode==='wait'?6:mode==='error'?5:0,x);
  useEffect(()=>{
    const first=previous.current===null;
    const entered=mode!==previous.current;
    previous.current=mode;
    if(first&&greet&&(mode==='idle'||mode==='done'))return;
    setAction(!first&&entered&&mode==='done'?standing(4,49,'done',duration(4)):rest());
  },[mode,moving]);
  useEffect(()=>{
    if(paused||drag.current)return;
    let token,last=0,previousFrame=-1;
    const start=performance.now();
    const frame=now=>{
      if(document.hidden){token=requestAnimationFrame(frame);return;}
      const elapsed=now-action.start;
      if(action.ms&&(!moving||elapsed>=action.ms)){
        const a=action;
        if(a.arrival==='sleep')setAction(standing(9,a.goal,'sleep'));
        else if(a.arrival==='ball')setAction({...standing(11,a.goal,'play',duration(11)),left:a.goal<a.x,playUntil:a.playUntil});
        else if(a.arrival==='call')setAction(standing(3,a.goal,'come',duration(3)));
        else setAction(rest(a.goal));
        return;
      }
      if(action.until&&now>=action.until){
        setAction(moving&&action.playUntil>now?travel(action.x,action.left?78:22,'ball',action.playUntil):rest(action.x));
        return;
      }
      if((mode==='idle'||mode==='done')&&action.row===0&&moving&&now-start>ROAM_DELAY_MS){
        setAction(travel(action.x,action.x>55?31:68));return;
      }
      const index=frameAt(action.row,elapsed);
      if(action.ms?now-last>=24:index!==previousFrame){
        setTick(now);previousFrame=index;last=now;
      }
      if(moving||action.until)token=requestAnimationFrame(frame);
    };
    token=requestAnimationFrame(frame);
    return ()=>cancelAnimationFrame(token);
  },[action,mode,moving,paused]);
  const x=position(action,tick);
  const elapsed=Math.max(0,tick-action.start);
  const phase=action.ms?Math.min(.999,elapsed/action.ms)*duration(action.row)*Math.max(1,Math.round(Math.abs(action.goal-action.x)/42)):elapsed;
  const index=moving?frameAt(action.row,phase):({3:1,5:2,6:2,8:2,9:2,10:2}[action.row]||0);
  function drop(e) {
    if(e.pointerId!==drag.current?.id)return;
    if(drag.current.moved){
      lastDrag.current=performance.now();
      setAction(standing(6,drag.current.x,'come',1300));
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
      setAction(action.row===9?standing(3,x,'come',920):standing(10,x,'happy',duration(10)));
    },
    onKeyDown(e){
      if(['ArrowLeft','ArrowRight'].includes(e.key)){
        e.preventDefault();
        if(!e.repeat)setAction(travel(x,x+(e.key==='ArrowRight'?20:-20),'call'));
      }
    }
  };
  return {x,action,index,handlers,setAction};
}

function Actor({pet,name,t,art,skin,mode,paused,moving,speech,attention,greet}) {
  const {x,index,action,handlers,setAction}=useActor(mode,moving,paused,greet);
  const line=attention||t('relay.pet.'+(action.line||(mode==='busy'?'working':mode==='done'?'done':'idle')),{name});
  const anchor=clamp(x,30,70);
  const player=action.playUntil;
  return <>
    <button type="button" className="pet-zone pet-ball" aria-label={t('relay.pet.ball')}
      onClick={()=>setAction(travel(x,x<50?78:22,'ball',performance.now()+5700))}/>
    <button type="button" className="pet-zone pet-bed" aria-label={t('relay.pet.bed')}
      onClick={()=>setAction(action.row===9?standing(3,x,'come',900):travel(x,80,'sleep'))}/>
    <button type="button" className="pet-floor" aria-label={t('relay.pet.call')} onClick={e=>{
      const b=e.currentTarget.parentElement.getBoundingClientRect();
      setAction(travel(x,e.detail?(e.clientX-b.left)*100/b.width:49,'call'));
    }}/>
    <button type="button" className="pet-actor" {...handlers}
      style={{left:x+'%',bottom:action.row===9?'8%':'14%'}}
      aria-label={name+' · '+t('relay.pet.pet')} aria-keyshortcuts="ArrowLeft ArrowRight"
      data-pose={action.row} data-frame={index} data-mirror={action.left||undefined}>
      <Portrait pet={pet} row={action.row} index={index} skin={skin} />
      {action.row===10&&<img className="pet-fx" alt="" src={art.heart}/>}
      {action.row===4&&<img className="pet-fx" alt="" src={art.spark}/>}
    </button>
    {player>0&&<img className="pet-toy" alt="" src={art.yarn}
      style={{left:(action.ms?x+(action.goal>action.x?11:-11):action.left?13:87)+'%'}}/>}
    {(speech||attention)&&<button type="button" className="pet-bubble" aria-live="polite"
      onClick={()=>setAction(standing(8,x,'come',duration(8)))}
      style={{left:anchor+'%',bottom:action.row===9?'46%':action.row===4?'68%':action.row===1||action.row===2?'59%':'65%'}}>
      {line}
    </button>}
  </>;
}

function Popup({title,close,art,children}) {
  const ref=useRef(null);
  useEffect(()=>{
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
  return <form onSubmit={e=>{e.preventDefault();if(clean(draft))save(clean(draft));}}>
    <label className="pet-entry">
      <Portrait pet={pet}/>
      <input aria-label={words('rename')} maxLength={24} value={draft} placeholder={name}
        onChange={e=>setDraft(e.target.value)} autoComplete="off" />
    </label>
    <p>{words('local')}</p>
    <div className="pet-actions">
      <button type="button" onClick={()=>setDraft(PetPack.randomName([...names,draft]))}>{words('shuffle')}</button>
      <button type="submit" disabled={!clean(draft)}>{words('save')}</button>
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

export default function PetRoom({catalog,channel,t,locale,status,headline,attention,selection,children}) {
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
  const words=key=>t('relay.pet.'+key);
  const {state}=channel;
  const {art,backgrounds}=catalog;
  const unavailable=state.staleSince||state.status==='offline'||state.status==='uncertain';
  const mode=unavailable?'wait':attention?'error':state.status==='busy'?'busy':state.lastResult==='ok'?'done':'idle';
  const prefs=shelf?.prefs;
  const skin=shelf?.skin;
  const active=prefs?.active;
  const first=useMemo(()=>shelf?.extra?[...catalog.first,{id:guest,...shelf.extra}]:catalog.first,[catalog,shelf?.extra]);
  const current=[...first,...catalog.second].find(p=>p.id===active);
  const scene=skin?.background||(prefs?.scene==='custom'?shelf.background?.background:backgrounds[prefs?.scene])||backgrounds.room;
  const close=()=>open('');
  close.label=words('close');
  const choose=id=>{update({active:id});greet(n=>n+1);close();};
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
    }catch{if(n===version.current)setError('invalid');}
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
  return <main className="pet-home" lang={locale} aria-label={t('relay.title')}
    data-still={reduced||!prefs?.motion} data-default={active}>
    <div className="pet-world" style={{backgroundImage:'url('+scene+')'}}>
      <button type="button" className="pet-sign" data-mode={mode} onClick={()=>open('laptop')}>
        <span role="status">{status}</span>
      </button>
      <div className="pet-tools">
        {['pets','settings'].map(k=><button type="button" key={k} aria-label={words(k)} disabled={!prefs}
          onClick={()=>open(k)}><img alt="" src={art[k]}/></button>)}
      </div>
      {['laptop','folder'].map(k=><button key={k} type="button" className={'pet-zone pet-'+k} aria-label={words(k)}
        onClick={()=>open(k)}/>)}
      {current?<Actor key={active+'-'+greetings} greet={greetings>0} pet={current} name={prefs.names[active]} t={t} art={art} skin={skin}
        paused={Boolean(page)} mode={mode} moving={prefs.motion&&!reduced} speech={prefs.speech}
        attention={attention||(unavailable?headline:'')} />:<span className="pet-bubble pet-loading">{headline}</span>}
      {unsaved&&<span role="alert" className="pet-unsaved">{words('unsaved')}</span>}
    </div>
    {page&&<Popup key={page} art={art} title={words(page)} close={close}>
      {page==='laptop'&&children}
      {page==='folder'&&<>
        <dl className="pet-context">
          <dt>{t('relay.file')}</dt><dd>{state.file?.name||t('relay.unknown')}</dd>
          <dt>{t('relay.page')}</dt><dd>{state.page?.name||t('relay.unknown')}</dd>
          <dt>{t('relay.selection.title')}</dt><dd>{selection}</dd>
        </dl>
        <button type="button" onClick={()=>open('laptop')}>{words('diagnostics')}</button>
      </>}
      {page==='rename'&&<Rename name={prefs.names[active]} names={Object.values(prefs.names)}
        pet={current} words={words} save={name=>{update({names:{...prefs.names,[active]:name}});greet(n=>n+1);close();}}/>}
      {page==='settings'&&<>
        <button className="pet-scenery" type="button" onClick={()=>open('backgrounds')}>
          <img src={scene} alt=""/>{words('backgrounds')}<span>›</span>
        </button>
        {['motion','speech'].map(k=><button className="pet-toggle" key={k} type="button" role="switch"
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
