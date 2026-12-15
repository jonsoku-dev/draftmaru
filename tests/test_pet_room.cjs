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
    window.addEventListener('message',e=>{
      const m=e.data.pluginMessage;
      if(!m)return;
      const post=v=>frames[0].postMessage({pluginMessage:{workspaceSession:'session',requestId:m.requestId||window.id,...v}},'*');
      if(m.type==='workspace-home-ready')window.id=m.requestId;
      if(m.type==='workspace-home-ready'||m.type==='workspace-control-tick')
        post({type:'workspace-relay-viewer-state',status:'live',file:{key:'test',name:'Sheet'},page:{id:'1:1',name:'Design'},selection:[],locale:'ko'});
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
    })
  }finally{server.closeAllConnections();await new Promise(r=>server.close(r))}
})
