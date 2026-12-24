const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const bridge = name => fs.readFileSync(path.join(__dirname, '../figma-bridge', name), 'utf8');

async function main() {
  const events = [];
  const task = {key:'sample',revision:'r',kind:'discover',fileKey:'file',model:{session:'s'}};
  const remote = {
    WORKSPACE_PROFILE_POLICY: require('../library/figma-profile/policy.json'),
    figma:{fileKey:'file',currentPage:{id:'0:1'}}, workspaceActive:null, workspaceHomeSession:'home',
    workspaceRecord:(active, operation, status) => events.push({operation,status,executionId:active.executionId}),
    async workspaceOpen() {
      const active = {handler:async()=>{}};
      remote.workspaceActive = active;
      return active;
    },
  };
  vm.runInNewContext(bridge('workspace_control.js'), remote);
  await assert.rejects(remote.controlExecute(task, {
    key:'sample',revision:'r',file_key:'file',page_id:'0:1',claim_id:'1'.repeat(32),
    deadline:Date.now()/1000+20,operation:'read',
  }), /expected native evidence/);
  assert.equal(events.filter(event=>event.status==='failed').length,1,
    'remote validation failure must remain in saved history');
  assert.ok(events[0].executionId);
  assert.equal(events.at(-1).executionId,events[0].executionId);
  console.log('A remote validation failure is recorded once with its actual execution.');
}

main().catch(error=>{console.error(error);process.exitCode=1;});
