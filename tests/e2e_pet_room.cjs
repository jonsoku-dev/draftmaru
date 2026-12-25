const test=require('node:test')
const assert=require('node:assert/strict')
const {createServer}=require('node:http')
const {spawnSync}=require('node:child_process')
const path=require('node:path')

function loadRelayHtml(){
  const html=spawnSync('python3',['-B','-c',
    "import sys;sys.path.insert(0,'tools');from plugin_panel import render_app,registered_home_model;print(render_app('relay',registered_home_model()))"],
    {cwd:path.join(__dirname,'..'),maxBuffer:8*1024*1024})
  assert.equal(html.status,0,String(html.stderr))
  return String(html.stdout)
}

// The pet moves by performance.now(). Only a failed wait() moves this clock, so a pose cannot end between a wait and its assertion.
const CLOCK=`<script>{
  let now=performance.now()
  const frame=window.requestAnimationFrame.bind(window)
  performance.now=()=>now
  window.requestAnimationFrame=run=>frame(()=>run(now))
  window.passTime=ms=>{now+=ms;return false}
}</script>`

function makeHostHtml(width,height,failing){
  return `<!doctype html><body><script>
    window.localeEvents = [];
    window.petOperations = [];
    window.failing = ${JSON.stringify(failing)};
    window.relayState = {
      status:'live',
      file:{key:'test',name:'Sheet'},
      page:{id:'1:1',name:'Design'},
      selection:[{id:'4:5',name:'Reserve CTA',type:'INSTANCE'}],
      selectionTotal:1,
      selectionTruncated:false,
      canvas:{
        pageCount:3,layerCount:18,zoom:100,
        focus:{id:'4:5',name:'Reserve CTA',type:'INSTANCE',width:180,height:48,x:24,y:120,fill:'#8E3E28',stroke:null,opacity:100,layoutMode:'HORIZONTAL',childCount:2,fontFamily:'Inter',fontStyle:'SemiBold',fontSize:14,cornerRadius:8}
      },
      relayLog:[
        {seq:1,at:'2026-12-19T01:30:00.000Z',phase:'connect',category:'relay',operation:'connect',target:'Design',count:1,total:0,failed:0,code:''}
      ],
      relayStats:{completed:0,reads:0,edits:0,errors:0},
      locale:'ko',
      localePreference:'auto'
    };
    window.addEventListener('message',e=>{
      const m=e.data.pluginMessage;
      if(!m)return;
      const post=v=>frames[0].postMessage({pluginMessage:{workspaceSession:'session',requestId:m.requestId||window.id,...v}},'*');
      if(m.type==='workspace-home-ready')window.id=m.requestId;
      if(m.type==='workspace-home-ready'||m.type==='workspace-control-tick')
        post({type:'workspace-relay-viewer-state',...window.relayState});
      if(m.type==='workspace-locale'){
        window.localeEvents.push(m.locale);
        window.relayState={...window.relayState,localePreference:m.locale,locale:m.locale==='auto'?'ko':m.locale};
        post({type:'workspace-relay-viewer-state',...window.relayState});
      }
      if(m.type==='workspace-pet'){
        const ok=!window.failing.includes(m.operation);
        if(ok&&m.operation==='preferences')window.preferences=m.value;
        post({type:'workspace-pet-response',operation:m.operation,ok,...(ok?{prefs:window.preferences}:{})});
        window.petOperations.push(m.operation);
      }
    })
    </script><iframe width="${width}" height="${height}" src="/relay"></iframe></body>`
}

async function withRoom(t,width,height,fn,failing=[]){
  const {chromiumBinary,withChromiumPage,until}=await import('../tools/chromium_pipe.mjs')
  let browser
  try{browser=chromiumBinary()}catch{return t.skip('Chromium unavailable')}
  const relayHtml=loadRelayHtml().replace('<head>',()=>'<head>'+CLOCK)
  assert.ok(relayHtml.includes(CLOCK))
  const app=makeHostHtml(width,height,failing)
  const server=createServer((req,res)=>{
    res.setHeader('Content-Type','text/html;charset=utf-8')
    res.end(req.url==='/relay'?relayHtml:app)
  })
  await new Promise(r=>server.listen(0,'127.0.0.1',r))
  try{
    await withChromiumPage(browser,async({command,evaluate})=>{
      await command('Page.enable')
      // A computer that asks for less motion would skip the walk to the ball.
      await command('Emulation.setEmulatedMedia',{features:[{name:'prefers-reduced-motion',value:'no-preference'}]})
      await command('Page.navigate',{url:'http://127.0.0.1:'+server.address().port})
      const probe=code=>evaluate('frames[0].eval('+JSON.stringify(code)+')')
      const wait=code=>until(()=>probe('('+code+')||passTime(100)'),Date.now()+9000,code)
      const click=selector=>probe('document.querySelector('+JSON.stringify(selector)+').click();true')
      await until(()=>evaluate('window.preferences?.active||window.failing.length&&window.petOperations.length'),Date.now()+9000,'host handshake')
      await fn({command,evaluate,probe,wait,click,until})
    })
  }finally{server.closeAllConnections();await new Promise(r=>server.close(r))}
}

test('desktop fixed 400x300 contract exercises pet interactions, reactions, and full preference restoration',async t=>{
  await withRoom(t,400,300,async({evaluate,probe,wait,click,until})=>{
    await wait('document.querySelector(".pet-home")?.dataset.default==="bronze"')
    const initialPrefs=await evaluate('({...window.preferences})')
    const buttons=await evaluate('Object.values(window.preferences.names)')
    assert.equal(new Set(buttons).size,5)

    // Hybrid HUD shows current page, selected layer, dimensions, and fill swatch, and toggles cleanly.
    await wait('document.querySelector(".pet-hud-text")?.textContent.includes("Reserve CTA")')
    assert.match(await probe('document.querySelector(".pet-hud-text").textContent'), /Design.*Reserve CTA.*180×48/)
    assert.ok(await probe('document.querySelector(".pet-hud-chip .pet-swatch")!=null'))
    await click('.pet-hud-toggle')
    await until(()=>evaluate('window.preferences.hud===false'),Date.now()+8000,'collapse hud')
    assert.equal(await probe('document.querySelector(".pet-hud-chip")'), null)
    await click('.pet-hud-toggle')
    await until(()=>evaluate('window.preferences.hud===true'),Date.now()+8000,'expand hud')

    // .pet-actor: trick pose cycle + data-frame tick + .pet-fx + .pet-bubble (click, state, visual).
    const pose0=await probe('document.querySelector(".pet-actor").dataset.pose')
    await click('.pet-actor')
    await wait('document.querySelector(".pet-actor")?.dataset.pose==="10"')
    assert.notEqual(await probe('document.querySelector(".pet-actor").dataset.pose'),pose0)
    assert.ok(await probe('document.querySelector(".pet-actor .pet-fx")!=null'))
    assert.ok(await probe('document.querySelector(".pet-bubble")?.textContent.length>0'))
    const frameBefore=await probe('document.querySelector(".pet-actor").dataset.frame')
    await click('.pet-actor')
    await wait('document.querySelector(".pet-actor")?.dataset.pose==="4"')
    assert.ok(await probe('document.querySelector(".pet-actor .pet-fx")!=null'))
    assert.ok(await probe('document.querySelector(".pet-bubble")?.textContent.length>0'))
    await click('.pet-actor')
    await wait('document.querySelector(".pet-actor")?.dataset.pose==="3"')
    const frameAfter=await probe('document.querySelector(".pet-actor").dataset.frame')
    assert.notEqual(frameAfter,undefined)
    assert.ok(frameBefore!==undefined)
    await click('.pet-actor')
    await wait('document.querySelector(".pet-actor")?.dataset.pose==="8"')
    assert.ok(await probe('document.querySelector(".pet-actor .pet-fx")!=null'))

    // .pet-ball: click -> play pose + .pet-toy visible.
    await click('.pet-ball')
    await wait('document.querySelector(".pet-toy")!=null')
    const ballPose=await probe('document.querySelector(".pet-actor").dataset.pose')
    assert.ok(['1','2'].includes(ballPose),'expected moving play pose, got '+ballPose)
    await wait('document.querySelector(".pet-actor")?.dataset.pose==="11"')
    assert.ok(await probe('document.querySelector(".pet-toy")!=null'))

    // .pet-bed: click -> sleep pose (9), click again -> wake pose (3).
    await click('.pet-bed')
    await wait('document.querySelector(".pet-actor")?.dataset.pose==="9"')
    assert.equal(await probe('document.querySelector(".pet-actor").dataset.pose'),'9')
    await click('.pet-bed')
    await wait('document.querySelector(".pet-actor")?.dataset.pose==="3"')
    assert.equal(await probe('document.querySelector(".pet-actor").dataset.pose'),'3')

    // .pet-snack: click -> snack speech + fed sparkle rects increment.
    const snackRectsBefore=await probe('document.querySelectorAll(".pet-snack svg rect").length')
    await click('.pet-snack')
    await wait('document.querySelectorAll(".pet-snack svg rect").length > '+snackRectsBefore)
    const snackRectsAfter=await probe('document.querySelectorAll(".pet-snack svg rect").length')
    assert.equal(snackRectsAfter,snackRectsBefore+2)
    assert.ok(await probe('document.querySelector(".pet-bubble")?.textContent.length>0'))

    // .pet-easel: reflects selected fill, click triggers briefing speech + lens fx.
    assert.ok(await probe('document.querySelector(".pet-easel rect[fill=\\"#8E3E28\\"]")!=null'))
    await click('.pet-easel')
    await wait('document.querySelector(".pet-bubble")?.textContent.includes("Reserve CTA")')
    assert.ok(await probe('document.querySelector(".pet-actor .pet-fx")!=null'))

    // Folder opens full inspector with dimensions, fill, and font.
    await click('.pet-folder')
    await wait('document.querySelector(".pet-inspector-card")!=null')
    const inspectorText=await probe('document.querySelector(".pet-sheet").textContent')
    assert.match(inspectorText,/Reserve CTA[\s\S]*INSTANCE[\s\S]*180 × 48[\s\S]*#8E3E28[\s\S]*Inter/)
    await click('.pet-head button')
    await wait('!document.querySelector("dialog.pet-modal")')

    // Incoming Codex log events drive log-based speech bubbles, trophy progress, and logbook popup.
    await evaluate(`window.relayState={...window.relayState,status:'busy',relayLog:[
      ...window.relayState.relayLog,
      {seq:2,at:'2026-12-19T01:31:00.000Z',phase:'start',category:'edit',operation:'apply',target:'Reserve CTA',count:1,total:0,failed:0,code:''}
    ]};true`)
    await wait('document.querySelector(".pet-bubble")?.textContent.includes("Reserve CTA") && document.querySelector(".pet-laptop[data-busy]")!=null')
    await evaluate(`window.relayState={...window.relayState,status:'live',lastResult:'ok',relayLog:[
      ...window.relayState.relayLog,
      {seq:3,at:'2026-12-19T01:31:02.000Z',phase:'done',category:'edit',operation:'apply',target:'Reserve CTA',count:1,total:0,failed:0,code:''}
    ],relayStats:{completed:1,reads:0,edits:1,errors:0}};true`)
    await wait('document.querySelector(".pet-bubble")?.textContent.includes("편집 완료") && document.querySelector(".pet-trophy")?.dataset.completed==="1"')

    // Toggle pet active, scene, motion, speech, hud, and #relay-locale, then verify full restoration (원복).
    await click('.pet-tools button')
    await wait('document.querySelectorAll(".pet-choice").length===5')
    assert.deepEqual(await probe('Array.from(document.querySelectorAll(".pet-row"),n=>n.children.length)'),[2,3])
    await click('.pet-row .pet-choice:nth-child(2)')
    await until(()=>evaluate('window.preferences.active==="honey"'),Date.now()+8000,'persist active honey')

    await click('.pet-tools button:last-child')
    await wait('document.querySelector(".pet-scenery")!=null')
    await click('.pet-scenery')
    await wait('document.querySelectorAll(".pet-scenes button").length===6')
    await click('.pet-scenes button:nth-child(2)')
    await until(()=>evaluate('window.preferences.scene==="coast"'),Date.now()+8000,'persist scene coast')

    await click('.pet-tools button:last-child')
    await wait('document.querySelectorAll(".pet-toggle").length===3')
    await click('.pet-toggle:nth-of-type(2)')
    await until(()=>evaluate('window.preferences.motion===false'),Date.now()+8000,'toggle motion off')
    await click('.pet-toggle:nth-of-type(3)')
    await until(()=>evaluate('window.preferences.speech===false'),Date.now()+8000,'toggle speech off')
    await click('.pet-toggle:nth-of-type(4)')
    await until(()=>evaluate('window.preferences.hud===false'),Date.now()+8000,'toggle hud off')
    await probe(`(()=>{const s=document.querySelector('#relay-locale');s.value='en';s.dispatchEvent(new Event('change',{bubbles:true}));return true})()`)
    await until(()=>evaluate('window.relayState.localePreference==="en"'),Date.now()+8000,'switch locale en')

    // Restore (원복) every toggled preference back to defaults.
    await click('.pet-toggle:nth-of-type(2)')
    await until(()=>evaluate('window.preferences.motion===true'),Date.now()+8000,'restore motion')
    await click('.pet-toggle:nth-of-type(3)')
    await until(()=>evaluate('window.preferences.speech===true'),Date.now()+8000,'restore speech')
    await click('.pet-toggle:nth-of-type(4)')
    await until(()=>evaluate('window.preferences.hud===true'),Date.now()+8000,'restore hud')
    await probe(`(()=>{const s=document.querySelector('#relay-locale');s.value='auto';s.dispatchEvent(new Event('change',{bubbles:true}));return true})()`)
    await until(()=>evaluate('window.relayState.localePreference==="auto"'),Date.now()+8000,'restore locale auto')
    await click('.pet-scenery')
    await wait('document.querySelectorAll(".pet-scenes button").length===6')
    await click('.pet-scenes button:nth-child(1)')
    await until(()=>evaluate('window.preferences.scene==='+JSON.stringify(initialPrefs.scene)),Date.now()+8000,'restore scene')
    await click('.pet-tools button')
    await wait('document.querySelectorAll(".pet-choice").length===5')
    await click('.pet-row .pet-choice:nth-child(1)')
    await until(()=>evaluate('window.preferences.active==='+JSON.stringify(initialPrefs.active)),Date.now()+8000,'restore active')

    const restored=await evaluate('({motion:window.preferences.motion,speech:window.preferences.speech,hud:window.preferences.hud,active:window.preferences.active,scene:window.preferences.scene,locale:window.relayState.localePreference})')
    assert.deepEqual(restored,{
      motion:initialPrefs.motion,
      speech:initialPrefs.speech,
      hud:initialPrefs.hud,
      active:initialPrefs.active,
      scene:initialPrefs.scene,
      locale:'auto',
    })
  })
})

test('the trophy shelf counts a change only when it was applied',async t=>{
  await withRoom(t,400,300,async({evaluate,probe,wait,click})=>{
    const log=phase=>evaluate(`window.relayState={...window.relayState,relayLog:[
      {seq:2,at:'2026-12-19T01:31:00.000Z',phase:${JSON.stringify(phase)},category:'tokens',operation:'apply',target:'Reserve CTA',count:1,total:2,failed:1,code:''}
    ]};true`)
    const badges=`['Codex 디자인·토큰 반영','디자인 변수 바인딩'].map(label=>[...document.querySelectorAll('.pet-milestone-row')]
      .find(row=>row.textContent.startsWith(label))?.dataset.achieved).join()`
    for(const [phase,achieved] of [['start','false,false'],['error','false,false'],['partial','true,true'],['done','true,true']]){
      await log(phase)
      await click('.pet-logbook')
      await wait(`document.querySelector('.pet-log-row')?.dataset.phase===${JSON.stringify(phase)}`)
      await click('.pet-actions button')
      await wait('document.querySelector(".pet-milestone-list")!=null')
      assert.equal(await probe(badges),achieved,phase)
      await click('.pet-head button')
      await wait('!document.querySelector("dialog.pet-modal")')
    }
  })
})

test('after a failed read of the saved settings, a click changes only this session',async t=>{
  await withRoom(t,400,300,async({evaluate,wait,click})=>{
    await wait('document.querySelector(".pet-unsaved")!=null&&document.querySelector(".pet-hud-chip")!=null')
    await click('.pet-hud-toggle')
    await wait('!document.querySelector(".pet-hud-chip")')
    await evaluate('new Promise(r=>setTimeout(r,100))')
    assert.deepEqual(await evaluate('window.petOperations'),['read'])
  },['read'])
})

test('the message about an unsaved change goes away once that change is saved',async t=>{
  await withRoom(t,400,300,async({evaluate,probe,wait,click,until})=>{
    const toggle=async failing=>{
      const count=await evaluate(`window.failing=${JSON.stringify(failing)};window.petOperations.length`)
      await click('.pet-hud-toggle')
      await until(()=>evaluate('window.petOperations.length>'+count),Date.now()+9000,'save')
    }
    const alert='document.querySelector(".pet-unsaved")!=null'
    await wait('document.querySelector(".pet-hud-toggle")!=null')
    await toggle(['preferences'])
    await wait(alert)
    await toggle([])
    await wait('!('+alert+')')

    // A background that was not stored stays unsaved, although the settings that follow it are stored.
    await evaluate('window.failing=["background"];true')
    await click('.pet-tools button:last-child')
    await wait('document.querySelector(".pet-scenery")!=null')
    await click('.pet-scenery')
    await wait('document.querySelector("input[type=file]")!=null')
    await probe(`(async()=>{
      const canvas=Object.assign(document.createElement('canvas'),{width:400,height:300})
      canvas.getContext('2d').fillRect(0,0,400,300)
      const files=new DataTransfer(), input=document.querySelector('input[type=file]')
      files.items.add(new File([await new Promise(done=>canvas.toBlob(done))],'room.png',{type:'image/png'}))
      input.files=files.files
      input.dispatchEvent(new Event('change',{bubbles:true}))
      return true
    })()`)
    await until(()=>evaluate('window.petOperations.slice(-2).join()==="background,preferences"'),Date.now()+9000,'save background')
    await wait(alert)
    await toggle([])
    await evaluate('new Promise(r=>setTimeout(r,100))')
    assert.ok(await probe(alert))
  })
})

test('a closed window gives keyboard focus back to the button that opened it',async t=>{
  await withRoom(t,400,300,async({probe,wait,click})=>{
    const cancel=()=>probe('document.querySelector("dialog").dispatchEvent(new Event("cancel",{cancelable:true}));true')
    const buttons='document.querySelectorAll(".pet-tools button:not([disabled])")'
    await wait(buttons+'.length===2')
    for(const [index,inside,close] of [
      [1,[],()=>click('.pet-head button')],
      [1,[],cancel],
      [0,['.pet-actions button'],cancel],
    ]){
      const opener=buttons+'['+index+']'
      await probe(opener+'.focus();'+opener+'.click();true')
      await wait('document.querySelector("dialog")!=null')
      for(const selector of inside)await click(selector)
      if(inside.length)await wait('document.querySelector(".pet-entry")!=null')
      await close()
      await wait('document.querySelector("dialog")==null')
      assert.equal(await probe('document.activeElement==='+opener),true,'opener '+index)
    }
  })
})

test('a room picture that is too large is refused for its size, and a damaged one for its content',async t=>{
  await withRoom(t,400,300,async({probe,wait,click})=>{
    await wait('document.querySelector(".pet-tools button:last-child:not([disabled])")!=null')
    await click('.pet-tools button:last-child')
    await wait('document.querySelector(".pet-scenery")!=null')
    await click('.pet-scenery')
    await wait('document.querySelector("input[type=file]")!=null')
    const picture=(width,height,padding)=>`(async()=>{
      const canvas=Object.assign(document.createElement('canvas'),{width:${width},height:${height}})
      canvas.getContext('2d').fillRect(0,0,${width},${height})
      const files=new DataTransfer(), input=document.querySelector('input[type=file]')
      files.items.add(new File([await new Promise(done=>canvas.toBlob(done)),new Uint8Array(${padding})],'room.png'))
      input.files=files.files
      input.dispatchEvent(new Event('change',{bubbles:true}))
      return true
    })()`
    for(const [message,...size] of [
      ['파일이 너무 커요.',400,300,8*1024*1024],
      ['파일을 확인해 주세요.',160,90,0],
      ['파일이 너무 커요.',4800,3600,0],
    ]){
      await probe(picture(...size))
      await wait('document.querySelector(".pet-note").textContent==='+JSON.stringify(message))
    }
  })
})

test('a pet name that is too long shows the name that is saved, and leaves the typing alone',async t=>{
  await withRoom(t,400,300,async({command,evaluate,probe,wait,click,until})=>{
    const field='document.querySelector(".pet-entry input")'
    const insert=text=>command('Input.insertText',{text})
    const long='Captain Whiskers', kept='저장되는 이름: Captain Whis', local='이 기기에만 저장해요.'
    for(const [name,at,change,shown,note,saved] of [
      ['Captain ',8,()=>insert('Whiskers'),long,kept,'Captain Whis'],
      ['',0,()=>insert(' Captain Whis'),' Captain Whis',local,'Captain Whis'],
      ['Kaptain Whis',0,()=>insert('C'),'CKaptain Whis','저장되는 이름: CKaptain Whi','CKaptain Whi'],
      ['Kaptain Whis',0,async()=>{await insert('C');await probe('document.execCommand("forwardDelete")')},'Captain Whis',local,'Captain Whis'],
      ['Captain Whis',0,async()=>{await insert('X');await probe('document.execCommand("undo")')},'Captain Whis',local,'Captain Whis'],
      ['🐶'.repeat(12),24,()=>insert('A'),'🐶'.repeat(12),local,'🐶'.repeat(12)],
    ]){
      await wait('document.querySelector(".pet-tools button:not([disabled])")!=null')
      await click('.pet-tools button')
      await wait('document.querySelector(".pet-actions button")!=null')
      await click('.pet-actions button')
      await wait(field+'!=null')
      await probe(`${field}.focus();${field}.select();document.execCommand('delete')`)
      if(name)await insert(name)
      await wait(field+'.value==='+JSON.stringify(name))
      await probe(`${field}.setSelectionRange(${at},${at});true`)
      await change()
      await wait(field+'.value==='+JSON.stringify(shown))
      assert.equal(await probe('document.querySelector(".pet-modal form p").textContent'),note)
      await evaluate('window.preferences.names.bronze="";true')
      await click('form button[type=submit]')
      await until(()=>evaluate('window.preferences.names.bronze==='+JSON.stringify(saved)),Date.now()+9000,'save '+saved)
      await wait(field+'==null')
    }
  })
})

test('responsive 320x300 narrow iframe contract has no horizontal overflow across stage, modals, and relay viewer',async t=>{
  await withRoom(t,320,300,async({evaluate,probe,wait,click})=>{
    const raf=()=>evaluate("new Promise(r=>frames[0].requestAnimationFrame(()=>frames[0].requestAnimationFrame(()=>r(true))))")
    const assertNoOverflow=async label=>{
      await raf()
      const m=await probe('({sw:document.documentElement.scrollWidth,iw:innerWidth,cw:document.documentElement.clientWidth,modalW:document.querySelector(".pet-modal")?.getBoundingClientRect().width,sheetSw:document.querySelector(".pet-sheet")?.scrollWidth,sheetCw:document.querySelector(".pet-sheet")?.clientWidth})')
      assert.equal(m.iw,320,label+': expected 320px iframe width')
      assert.ok(m.sw<=m.iw,label+': '+JSON.stringify(m))
    }

    // 1. PetRoom stage (HUD expanded).
    await wait('document.querySelector(".pet-hud-chip")!=null')
    await assertNoOverflow('pet-room-stage-hud-expanded')

    // 2. Inspector modal.
    await click('.pet-folder')
    await wait('document.querySelector(".pet-inspector-card")!=null')
    await assertNoOverflow('inspector-modal')
    await click('.pet-head button')
    await wait('!document.querySelector("dialog.pet-modal")')

    // 3. Settings modal.
    await click('.pet-tools button:last-child')
    await wait('document.querySelector(".pet-scenery")!=null')
    await assertNoOverflow('settings-modal')
    await click('.pet-head button')
    await wait('!document.querySelector("dialog.pet-modal")')

    // 4. Laptop RelayViewer subview.
    await click('.pet-laptop')
    await wait('document.querySelector(".relay-context-row strong")?.textContent==="Sheet"')
    await assertNoOverflow('laptop-relay-viewer')
  })
})

test('a disconnected pet says what to do and copies the matching Codex message',async t=>{
  await withRoom(t,400,300,async({evaluate,probe,wait,click})=>{
    const diagnose=(reason,extra={})=>evaluate(`window.relayState={...window.relayState,status:'offline',diagnostics:{reason:${JSON.stringify(reason)},port:'43180',pluginId:'1234567890',generation:'abcdef12'},...${JSON.stringify(extra)}};true`)
    const bubble="document.querySelector('.pet-guide')?.innerText||''"
    const inside=`(()=>{const w=document.querySelector('.pet-world').getBoundingClientRect();return [...document.querySelectorAll('.pet-guide,.pet-guide .codex-prompt-copy')].every(n=>{const b=n.getBoundingClientRect();return b.width>0&&b.left>=w.left&&b.right<=w.right&&b.top>=document.querySelector('.pet-topbar').getBoundingClientRect().bottom&&b.bottom<=w.bottom})})()`
    assert.equal(await probe(bubble),'','a connected pet shows no connection guide')
    await probe("window.copied=[];document.execCommand=()=>{window.copied.push(getSelection().toString());return true};true")

    for(const [locale,say,sentence] of [
      ['ko','Codex에 보내 주세요','제어 서버(serve)를 실행해'],
      ['en','send it to Codex','run the control server (serve)'],
      ['ja','Codex に送ってください','制御サーバー(serve)を起動して'],
    ]){
      await diagnose('server-unreachable',{locale,localePreference:locale})
      await wait(`(${bubble}).includes(${JSON.stringify(say)})`)
      assert.ok(await probe(inside),locale+' guide stays inside the room and below the top bar')
      await click('.pet-guide .codex-prompt-copy')
      const copied=await probe('window.copied.at(-1)')
      assert.ok(copied.includes(sentence),copied)
      assert.ok(copied.includes('43180')&&copied.includes('1234567890'),copied)
      assert.ok(!/Sheet|Reserve CTA|token/i.test(copied),'the message carries no file, layer or credential: '+copied)
    }

    for(const reason of ['missing-control-config','control-auth-rejected','control-request-rejected','context-mismatch','stale-runtime']){
      await diagnose(reason,{locale:'ko',localePreference:'ko'})
      const last=await probe('window.copied.at(-1)')
      await wait(`((x)=>Boolean(x)&&x!==${JSON.stringify(last)})(document.querySelector('.pet-guide .codex-prompt-hidden')?.textContent)`)
      await click('.pet-guide .codex-prompt-copy')
      const copied=await probe('window.copied.at(-1)')
      assert.ok(copied!==last&&copied.includes('1234567890'),reason+': '+copied)
      assert.ok(await probe(inside),reason+' guide stays inside the room')
    }

    await diagnose('file-key-unavailable')
    await wait(`(${bubble}).includes('다시 열어 주세요')&&!document.querySelector('.codex-prompt-copy')`)
    assert.ok(await probe(inside),'the guide without a message stays inside the room')

    await diagnose('server-unreachable')
    await wait("Boolean(document.querySelector('.pet-guide .codex-prompt-copy'))")
    await probe("document.execCommand=()=>false;true")
    await click('.pet-guide .codex-prompt-copy')
    await wait("document.querySelector('.pet-modal .codex-prompt-text')?.innerText.includes('43180')")
    await click('.pet-modal .codex-prompt-copy')
    await wait("document.querySelector('.pet-modal .codex-prompt [role=status]')?.innerText.includes('직접 복사')")

    await click('.pet-modal .pet-head button')

    const show=extra=>evaluate(`window.relayState={...window.relayState,status:'live',diagnostics:{reason:null,port:'43180',pluginId:'1234567890'},lastResult:null,resultDetail:null,...${JSON.stringify(extra)}};true`)
    await probe("document.execCommand=()=>{window.copied.push(getSelection().toString());return true};true")
    for(const [extra,say,sentence] of [
      [{lastResult:'error',resultDetail:{code:'native-task-failed',message:'secret layer'}},'마지막 작업이 실패했어요','Figma에 남은 변경'],
      [{lastResult:'partial',resultDetail:{failed:2,total:5}},'5개 중 2개가 실패했어요','실패한 항목'],
      [{lastResult:'uncertain'},'작업이 끝났는지 확실하지 않아요','다시 실행하지 말고'],
      [{profile:{needsSetup:true,storage:'session'}},'편집이 제한돼요','profile get'],
    ]){
      await show(extra)
      await wait(`(${bubble}).includes(${JSON.stringify(say)})`)
      assert.ok(await probe(inside),say+' guide stays inside the room')
      await click('.pet-guide .codex-prompt-copy')
      const copied=await probe('window.copied.at(-1)')
      assert.ok(copied.includes(sentence)&&copied.includes('43180')&&!copied.includes('secret layer'),copied)
    }

    await show({profile:null,lastResult:'ok'})
    await wait("!document.querySelector('.pet-guide')&&!document.querySelector('.codex-prompt')")
    await click('.pet-hud-chip')
    await wait("document.querySelectorAll('.pet-suggest .codex-prompt').length===2")
    await click('.pet-suggest .codex-prompt-copy')
    assert.ok((await probe('window.copied.at(-1)')).includes('방금 바꾼 화면을 이미지로'))
    await show({lastResult:null,selection:[],selectionTotal:0})
    await wait("document.querySelectorAll('.pet-suggest .codex-prompt').length===1&&document.querySelector('.pet-suggest').innerText.includes('지금 열린 페이지')")
    assert.ok(await probe('document.documentElement.scrollWidth<=document.documentElement.clientWidth'))
  })
})
