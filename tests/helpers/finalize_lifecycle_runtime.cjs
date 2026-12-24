// Real published host + HTTP, with no Figma mutations or browser/native claims.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const panelFetch = require('./panel_fetch.cjs');
const [mode, filename] = process.argv.slice(2);

async function main() {
  const calls = [];
  const lifetime = new AbortController();
  const figma = {fileKey:'fixturefile', currentPage:{id:'12:1'},
    ui:{postMessage(){}}, showUI(){},
    clientStorage:{getAsync:async()=>({locale:'ko',history:[]}), setAsync:async()=>{}}};
  const context = vm.createContext({figma, __html__:'<html></html>', console,
    setTimeout, clearTimeout, fetch:async(url, options)=>{
      const route = String(url).split('/').at(-1); calls.push(route);
      const response = await fetch(url, {...options, signal:lifetime.signal});
      if (mode !== 'expired' || route !== 'poll') return response;
      const body = await response.json();
      if (body.operation) body.operation.deadline = Date.now()/1000 - 1;
      return {ok:response.ok,status:response.status,json:async()=>body};
    }});
  vm.runInContext(fs.readFileSync(filename, 'utf8'), panelFetch(context));
  await figma.ui.onmessage({type:'workspace-home-ready',locale:'ko',requestId:'history-oracle'});
  if (mode === 'stale') vm.runInContext("workspaceTasks.get('discovery').revision = 'stale-oracle'", context);
  try {
    await context.workspaceControlTick();
    assert.ok(calls.includes('poll'), 'oracle must traverse real authenticated poll');
    assert.ok(!calls.includes('native-started'), `${mode} preflight rejection must not claim native dispatch`);
  } finally {
    // The real editor destroys the plugin on close. Release its chained poll in this standalone host.
    lifetime.abort();
  }
}
main().catch(error=>{console.error(error);process.exitCode=1;});
