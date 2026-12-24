"""Use one edited transport contract for the native requester and the authenticated Python receiver."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
DRIVER = r"""
const fs=require('node:fs'), http=require('node:http'), vm=require('node:vm'), assert=require('node:assert/strict');
const d=JSON.parse(fs.readFileSync(0,'utf8')), routes=[];
function postLoopback(url, options) {
  const endpoint = new URL(url);
  assert.equal(endpoint.hostname, 'localhost');
  routes.push(endpoint.pathname);
  return new Promise((resolve, reject) => {
    const request = http.request({
      hostname: '127.0.0.1', port: endpoint.port, method: options.method,
      path: endpoint.pathname, agent: false,
      headers: {...options.headers, Host: endpoint.host, 'Content-Length': Buffer.byteLength(options.body)},
    }, response => {
      const chunks = [];
      response.on('data', chunk => chunks.push(chunk));
      response.on('error', reject);
      response.on('end', () => resolve(new Response(Buffer.concat(chunks), {
        status: response.statusCode, headers: response.headers,
      })));
    });
    request.on('error', reject);
    request.setTimeout(5000, () => request.destroy(new Error('Fixture loopback connection timed out')));
    request.end(options.body);
  });
}
const ctx=require('./tests/helpers/panel_fetch.cjs')(vm.createContext({WORKSPACE_PROFILE_POLICY:d.policy,WORKSPACE_CONTROL_CONFIG:d.config,setTimeout,clearTimeout,
  fetch:postLoopback}));
vm.runInContext(fs.readFileSync('figma-bridge/workspace_transport.js','utf8'),ctx);
(async()=>{
  const body={...d.claim,status:'ok',readback_json:d.raw};
  await assert.rejects(ctx.controlRequest('result',body,false), /limit/);
  await assert.rejects(ctx.controlRequest('result',{...body,readback_json:'x'.repeat(520)},true), /limit/);
  await ctx.controlRequest('result',body,true);
  assert.deepEqual(routes,['/control/result-large']);
})().catch(e=>{console.error(e.message);process.exitCode=1});
"""
PROBE = """
import faulthandler,json,sys,subprocess
from pathlib import Path
from test_figma_control import ControlTests,control
def phase(label):
    print(label, file=sys.stderr, flush=True)

f=ControlTests()
faulthandler.dump_traceback_later(30)
try:
    phase('Preparing the signed Design fixture')
    f.setUp()
    phase('Starting the loopback receiver and claiming its read task')
    server=f.start_server()
    f.enqueue()
    claim=f.claim()
    payload={k:claim[k] for k in ('id','claim_id','session_id','file_key','page_id','revision')}
    raw=json.dumps({'title':'가'*32},ensure_ascii=False)
    try:
        control.result(f.root,dict(payload,status='ok',readback_json=raw))
    except ValueError as exc:
        assert 'bounded JSON' in str(exc)
    else:
        raise AssertionError('Ordinary server path admitted an oversized receipt')
    cfg=control.config(f.root)
    packet=dict(policy=control.PROFILE_POLICY,config=dict(url='http://localhost:'+str(server.server_port),token=cfg['token']),claim=payload,raw=raw)
    phase('Sending the bounded read result')
    subprocess.run(['node','-e',sys.argv[1]],input=json.dumps(packet),text=True,check=True,timeout=15)
    phase('Checking the persisted receipt')
    receipt=control.status(f.root)
    assert receipt['state']=='ok'
    assert Path(receipt['readback']).read_bytes()==raw.encode()
finally:
    phase('Closing the fixture receiver')
    try:
        f.doCleanups()
    finally:
        faulthandler.cancel_dump_traceback_later()
"""


class TransportAuthorityTests(unittest.TestCase):
    def test_changed_read_budget_reaches_both_ends_of_an_actual_local_result(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            for directory in ('tools','skills','figma-bridge','library','specs/workspace-activity','panel-ui/src','tests/fixtures'):
                shutil.copytree(ROOT/directory,root/directory,ignore=shutil.ignore_patterns('node_modules','__pycache__','.DS_Store'))
            shutil.copyfile(ROOT/'plugin.json',root/'plugin.json')
            shutil.copyfile(ROOT/'LICENSE',root/'LICENSE')
            shutil.copytree(ROOT/'.codex-plugin',root/'.codex-plugin')
            shutil.copyfile(ROOT/'tests/test_figma_control.py',root/'tests/test_figma_control.py')
            shutil.copytree(ROOT/'tests/helpers',root/'tests/helpers',ignore=shutil.ignore_patterns('__pycache__'))
            p=root/'library/figma-profile/policy.json'
            policy=json.loads(p.read_bytes())
            policy['controlTransport'].update(normal={'bodyBytes':2048,'readbackBytes':32},largeRead={'bodyBytes':4096,'readbackBytes':512})
            p.write_text(json.dumps(policy))
            env=dict(os.environ,PYTHONPATH=os.pathsep.join(str(root/i) for i in ('tests','tools')),PYTHONDONTWRITEBYTECODE='1')
            try:
                result = subprocess.run([sys.executable,'-B','-c',PROBE,DRIVER], cwd=root,
                                        capture_output=True, text=True, env=env, timeout=95)
            except subprocess.TimeoutExpired as error:
                diagnostic = (error.stderr or b'').decode('utf-8', 'replace')
                self.fail('Hosted fixture exceeded its setup/cleanup budget:\n' + diagnostic[-5000:])
            self.assertEqual(result.returncode, 0, result.stderr)


if __name__=='__main__':
    unittest.main()
