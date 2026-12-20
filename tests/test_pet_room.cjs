const test=require('node:test')
const assert=require('node:assert/strict')
const {createServer}=require('node:http')
const {spawnSync}=require('node:child_process')
const path=require('node:path')

test('published room grants only viewer state, defaults to five pets, and keeps preferences on reopen',async t=>{
  const {chromiumBinary,withChromiumPage,until}=await import('../tools/chromium_pipe.mjs')
  let browser
  try{browser=chromiumBinary()}catch{return t.skip('Chromium unavailable')}
  const html=spawnSync('python3',['-B','-c',
    "import sys;sys.path.insert(0,'tools');from plugin_panel import render_app,registered_home_model;print(render_app('relay',registered_home_model()))"],
    {cwd:path.join(__dirname,'..'),maxBuffer:8*1024*1024})
  assert.equal(html.status,0,String(html.stderr))
  const app=`<!doctype html><body><script>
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
      locale:'ko'
    };
    window.addEventListener('message',e=>{
      const m=e.data.pluginMessage;
      if(!m)return;
      const post=v=>frames[0].postMessage({pluginMessage:{workspaceSession:'session',requestId:m.requestId||window.id,...v}},'*');
      if(m.type==='workspace-home-ready')window.id=m.requestId;
      if(m.type==='workspace-home-ready'||m.type==='workspace-control-tick')
        post({type:'workspace-relay-viewer-state',...window.relayState});
      if(m.type==='workspace-pet'){
        if(m.operation==='preferences')window.preferences=m.value;
        post({type:'workspace-pet-response',operation:m.operation,ok:true,prefs:window.preferences});
      }
    })
    </script><iframe width="400" height="300" src="/relay"></iframe></body>`
  const server=createServer((req,res)=>{
    res.setHeader('Content-Type','text/html;charset=utf-8')
    res.end(req.url==='/relay'?html.stdout:app)
  })
  await new Promise(r=>server.listen(0,'127.0.0.1',r))
  try{
    await withChromiumPage(browser,async({command,evaluate})=>{
      await command('Page.enable')
      const url='http://127.0.0.1:'+server.address().port
      await command('Page.navigate',{url})
      const probe=code=>evaluate('frames[0].eval('+JSON.stringify(code)+')')
      const wait=code=>until(()=>probe(code),Date.now()+9000,code)
      const click=selector=>probe('document.querySelector('+JSON.stringify(selector)+').click();true')
      await until(()=>evaluate('window.preferences?.active'),Date.now()+9000,'host handshake')
      await wait('document.querySelector(".pet-home")?.dataset.default==="bronze"')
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

      // Easel reflects selected fill and triggers layer briefing speech; folder opens full inspector.
      assert.ok(await probe('document.querySelector(".pet-easel rect[fill=\\"#8E3E28\\"]")!=null'))
      await click('.pet-easel')
      await wait('document.querySelector(".pet-bubble")?.textContent.includes("Reserve CTA")')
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

      // Snack bowl and logbook interactions work and logbook shows recorded exchanges.
      await click('.pet-snack')
      await wait('document.querySelector(".pet-bubble")?.textContent.length>0')
      await click('.pet-logbook')
      await wait('document.querySelectorAll(".pet-log-row").length===3')
      assert.match(await probe('document.querySelector(".pet-log-stats").textContent'), /완료 1/)
      await click('.pet-actions button')
      await wait('document.querySelectorAll(".pet-milestone-row").length===10')
      assert.match(await probe('document.querySelector(".pet-log-stats").textContent'), /세션 달성 .* · 트로피 1등급/)
      assert.ok(await probe('document.querySelectorAll(".pet-milestone-row[data-achieved=\\"true\\"]").length >= 4'))
      assert.ok(await probe('document.querySelectorAll(".pet-milestone-row[data-achieved=\\"false\\"]").length >= 1'))
      assert.ok(await probe('document.documentElement.scrollWidth<=innerWidth'))
      await click('.pet-head button')
      await wait('!document.querySelector("dialog.pet-modal")')

      // Milestones for Auto Layout & Component stay latched even after focus moves to a plain frame, and profile speech works.
      await evaluate(`window.relayState={...window.relayState,status:'busy',canvas:{...window.relayState.canvas,focus:{id:'9:9',name:'Plain Box',type:'FRAME',layoutMode:'NONE',width:100,height:100,x:0,y:0,fill:null,stroke:null,opacity:100,childCount:0}},relayLog:[
        ...window.relayState.relayLog,
        {seq:4,at:'2026-12-19T01:31:05.000Z',phase:'start',category:'profile',operation:'profile',target:'Sheet',count:0,total:0,failed:0,code:''}
      ]};true`)
      await wait('document.querySelector(".pet-bubble")?.textContent.includes("Sheet") && document.querySelector(".pet-bubble")?.textContent.includes("프로필")')
      await evaluate(`window.relayState={...window.relayState,status:'live',lastResult:'ok',relayLog:[
        ...window.relayState.relayLog,
        {seq:5,at:'2026-12-19T01:31:06.000Z',phase:'done',category:'profile',operation:'profile',target:'Sheet',count:0,total:0,failed:0,code:''}
      ],relayStats:{completed:2,reads:1,edits:1,errors:0}};true`)
      await wait('document.querySelector(".pet-bubble")?.textContent.includes("프로필 확인 완료")')
      await click('.pet-logbook')
      await wait('document.querySelector(".pet-actions button")!=null')
      await click('.pet-actions button')
      await wait('document.querySelectorAll(".pet-milestone-row").length===10')
      assert.equal(await probe('document.querySelectorAll(".pet-milestone-row")[2]?.dataset.achieved'), 'true')
      assert.equal(await probe('document.querySelectorAll(".pet-milestone-row")[3]?.dataset.achieved'), 'true')
      await click('.pet-head button')
      await wait('!document.querySelector("dialog.pet-modal")')

      // Senior metadata (tokens, styles, grid, modes) latches 10 milestones, refactor/tokens/review telemetry speaks, and retry speech is not masked.
      await evaluate(`window.relayState={...window.relayState,status:'busy',canvas:{...window.relayState.canvas,focus:{
        id:'9:10',name:'Senior Grid',type:'FRAME',layoutMode:'GRID',layoutWrap:'WRAP',itemSpacing:16,counterAxisSpacing:12,
        layoutSizingHorizontal:'FILL',layoutSizingVertical:'HUG',layoutGridCount:1,hasGridStyle:true,effectCount:1,hasEffectStyle:true,
        hasTextStyle:true,hasFillStyle:true,hasStrokeStyle:false,boundVariableCount:2,explicitModeCount:1,componentPropertyCount:2,
        variantProperties:{size:'md'},width:360,height:240,x:0,y:0,fill:'#112233',stroke:null,opacity:100,childCount:4
      }},relayLog:[
        ...window.relayState.relayLog,
        {seq:6,at:'2026-12-19T01:31:07.000Z',phase:'done',category:'refactor',operation:'apply',target:'Senior Grid',count:1,total:0,failed:0,code:''}
      ],relayStats:{completed:3,reads:1,edits:2,errors:0}};true`)
      await wait('document.querySelector(".pet-bubble")?.textContent.includes("리팩토링 완료")')
      await click('.pet-logbook')
      await wait('document.querySelector(".pet-actions button")!=null')
      await click('.pet-actions button')
      await wait('document.querySelectorAll(".pet-milestone-row").length===10')
      for (const idx of [6, 7, 8, 9]) {
        assert.equal(await probe(`document.querySelectorAll(".pet-milestone-row")[${idx}]?.dataset.achieved`), 'true');
      }
      await click('.pet-head button')
      await wait('!document.querySelector("dialog.pet-modal")')
      await click('.pet-folder')
      await wait('document.querySelector(".pet-inspector-card")!=null')
      assert.match(await probe('document.querySelector(".pet-sheet").textContent'), /변수 2[\s\S]*모드 1[\s\S]*속성 2개[\s\S]*size=md/)
      await click('.pet-head button')
      await wait('!document.querySelector("dialog.pet-modal")')
      await evaluate(`window.relayState={...window.relayState,status:'offline',relayLog:[
        ...window.relayState.relayLog,
        {seq:7,at:'2026-12-19T01:31:08.000Z',phase:'retry',category:'relay',operation:'server-unreachable',target:'',count:0,total:0,failed:0,code:'server-unreachable'}
      ]};true`)
      await wait('document.querySelector(".pet-bubble")?.textContent.includes("응답을 기다리고")')

      // Existing pet choice, scene switching, persistence across reload, and laptop diagnostics.
      await click('.pet-tools button')
      await wait('document.querySelectorAll(".pet-choice").length===5')
      assert.deepEqual(await probe('Array.from(document.querySelectorAll(".pet-row"),n=>n.children.length)'),[2,3])
      await click('.pet-row .pet-choice:nth-child(2)')
      await until(()=>evaluate('window.preferences.active==="honey"'),Date.now()+8000,'persist active')
      await click('.pet-tools button:last-child')
      await wait('document.querySelector(".pet-scenery")!=null')
      await click('.pet-scenery')
      await wait('document.querySelectorAll(".pet-scenes button").length===6')
      await click('.pet-scenes button:nth-child(2)')
      await until(()=>evaluate('window.preferences.scene==="coast"'),Date.now()+8000,'persist scene')
      await evaluate("window.id=null;document.querySelector('iframe').src='/relay';true")
      await until(()=>evaluate('!!window.id'),Date.now()+9000,'reloaded')
      await wait('document.querySelector(".pet-home")?.dataset.default==="honey"')
      await click('.pet-laptop')
      await wait('document.querySelector(".relay-context-row strong")?.textContent==="Sheet"')
      assert.ok(await probe('document.documentElement.scrollWidth<=innerWidth'))
      await evaluate("document.querySelector('iframe').width=320;true")
      await wait('innerWidth===320')
      await evaluate("new Promise(r=>frames[0].requestAnimationFrame(()=>frames[0].requestAnimationFrame(()=>r(true))))")
      const narrow = await probe('({sw:document.documentElement.scrollWidth,iw:innerWidth,cw:document.documentElement.clientWidth,worldW:document.querySelector(".pet-world")?.getBoundingClientRect().width,modalW:document.querySelector(".pet-modal")?.getBoundingClientRect().width,sheetSw:document.querySelector(".pet-sheet")?.scrollWidth,sheetCw:document.querySelector(".pet-sheet")?.clientWidth})')
      assert.ok(narrow.sw <= narrow.iw, JSON.stringify(narrow))
    })
  }finally{server.closeAllConnections();await new Promise(r=>server.close(r))}
})
