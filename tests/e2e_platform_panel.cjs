const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const {execFileSync} = require('node:child_process');
const {resolve} = require('node:path');

test('the compiled relay distinguishes attached pass, failure and unavailable observations', async () => {
  const {chromiumBinary, withChromiumPage, until} = await import('../tools/chromium_pipe.mjs');
  const html = execFileSync('python3',['-B','-c',
    'import sys;sys.path.insert(0,"tools");from plugin_panel import render_app;print(render_app("relay"))'],
    {cwd:resolve(__dirname,'..'),encoding:'utf8',maxBuffer:32<<20});
  await withChromiumPage(chromiumBinary(),async ({command,evaluate})=>{
    await command('Emulation.setDeviceMetricsOverride',{width:400,height:300,deviceScaleFactor:1,mobile:false});
    const frameId=(await command('Page.getFrameTree')).frameTree.frame.id;
    const listener="<script>addEventListener('message',e=>{if(e.data?.pluginMessage?.type==='workspace-home-ready')window.ready=e.data.pluginMessage.requestId})</script>";
    await command('Page.setDocumentContent',{frameId,html:html.replace('<head>', '<head>'+listener)});
    const requestId=await until(()=>evaluate('window.ready'),Date.now()+5000,'relay startup');
    const msg={type:'workspace-relay-viewer-state',requestId,workspaceSession:'test',status:'live',locale:'ko',
      file:{key:'private',name:'검수용 예시'},page:{id:'1:1',name:'예약 검수'},selection:[],selectionTotal:0,
      lastResult:'ok',resultDetail:{code:'platform-review',message:'10-'}};
    await evaluate("window.postMessage({pluginMessage:"+JSON.stringify(msg)+"},'*')");
    await until(()=>evaluate("document.body.innerText.includes('Android 미검증')"),Date.now()+4000,'missing execution labels');
    assert.match(await evaluate('document.body.innerText'),/Web 통과 · iOS 실패 · Android 미검증/);
    assert.equal(await evaluate('document.documentElement.scrollWidth<=innerWidth'),true);
    if (process.env.FLOW_TEST_PANEL_PNG) {
      const {data}=await command('Page.captureScreenshot',{format:'png'});
      fs.writeFileSync(process.env.FLOW_TEST_PANEL_PNG, Buffer.from(data,'base64'),{flag:'wx'});
    }
  });
});
