"""End-to-end tests for Verification Companion Studio, daemon v2 RPC handlers, overlay JS, and feature routes."""
from __future__ import annotations

import asyncio
import base64
from contextlib import redirect_stderr, redirect_stdout
import hashlib
import io
import json
from pathlib import Path
import secrets
import signal
import struct
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))

import blob_store
import design_device_diff
import device_review_studio
import daemon_rpc
import figma_control
import figma_daemon
import figma_feature
import figma_workspace
import local_endpoint
import schema_ids


def _png_bytes() -> bytes:
    row = b'\x00' + bytes((37, 99, 235, 255)) * 8
    raw = zlib.compress(row * 8)

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack('!I', len(data)) + tag + data + struct.pack('!I', zlib.crc32(tag + data) & 0xFFFFFFFF)

    return b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('!IIBBBBB', 8, 8, 8, 6, 0, 0, 0)) + chunk(b'IDAT', raw) + chunk(b'IEND', b'')


def _ws_handshake_and_run_plugin(ws_port: int, token: str, runtime: dict, plan_log: list[dict], stop_event: threading.Event):
    async def client_task():
        reader, writer = await asyncio.open_connection(local_endpoint.BIND_HOST, ws_port)
        key = base64.b64encode(secrets.token_bytes(16)).decode('ascii')
        req = (
            f'GET {local_endpoint.WS_CONTROL_ROUTE} HTTP/1.1\r\n'
            f'Host: {local_endpoint.host_header(ws_port)}\r\n'
            f'Origin: {local_endpoint.ORIGIN_HOST}\r\n'
            'Upgrade: websocket\r\n'
            'Connection: Upgrade\r\n'
            f'Sec-WebSocket-Key: {key}\r\n'
            f'Sec-WebSocket-Protocol: draftmaru-v2, bearer.{token}\r\n'
            'Sec-WebSocket-Version: 13\r\n\r\n'
        )
        # Note: use https://www.figma.com Origin just like Figma desktop sandbox iframe.
        req = req.replace(f'Origin: {local_endpoint.ORIGIN_HOST}', 'Origin: https://www.figma.com')
        writer.write(req.encode('ascii'))
        await writer.drain()
        await reader.readuntil(b'\r\n\r\n')

        def mask_frame(opcode: int, payload: bytes) -> bytes:
            m = secrets.token_bytes(4)
            head = bytearray([0x80 | opcode])
            n = len(payload)
            if n < 126:
                head.append(0x80 | n)
            elif n <= 0xFFFF:
                head.append(0x80 | 126)
                head.extend(struct.pack('!H', n))
            else:
                head.append(0x80 | 127)
                head.extend(struct.pack('!Q', n))
            head.extend(m)
            return bytes(head) + bytes(b ^ m[i & 3] for i, b in enumerate(payload))

        hello = json.dumps({
            'type': 'session:hello',
            'session_id': 'sess-studio-e2e',
            'file_key': 'FILEKEYDEMO',
            'page_id': '0:1',
            'runtime': runtime,
        }).encode('utf-8')
        writer.write(mask_frame(0x1, hello))
        await writer.drain()

        while not stop_event.is_set():
            try:
                head = await asyncio.wait_for(reader.readexactly(2), timeout=0.2)
            except asyncio.TimeoutError:
                continue
            except asyncio.IncompleteReadError:
                break
            opcode = head[0] & 0x0F
            length = head[1] & 0x7F
            if length == 126:
                length = struct.unpack('!H', await reader.readexactly(2))[0]
            elif length == 127:
                length = struct.unpack('!Q', await reader.readexactly(8))[0]
            data = await reader.readexactly(length)
            if opcode == 0x8:
                break
            if opcode != 0x1:
                continue
            msg = json.loads(data.decode('utf-8'))
            if msg.get('type') == 'plan:dispatch':
                plan = msg['plan']
                plan_log.append(plan)
                reply = json.dumps({
                    'type': 'plan:result',
                    'plan_id': plan['plan_id'],
                    'status': 'ok',
                    'result': {'action': (plan.get('payload') or {}).get('action'), 'nodeId': (plan.get('payload') or {}).get('nodeId')},
                }).encode('utf-8')
                writer.write(mask_frame(0x1, reply))
                await writer.drain()
        writer.close()

    asyncio.run(client_task())


class DeviceReviewStudioTest(unittest.TestCase):
    def test_studio_html_escapes_untrusted_text_and_csp(self):
        report = {
            'name': '<script>alert(1)</script>',
            'figma_file_key': 'FILE123',
            'figma_page_id': '0:1',
            'figma_frame_id': '10:20',
            'figma_revision': 'a' * 64,
            'graph_sha256': 'b' * 64,
            'diffs': [
                {
                    'run_id': 'ios</script><img onerror=alert(1)>',
                    'platform': 'ios',
                    'figma_frame_id': '10:20',
                    'status': 'failed',
                    'counts': {'fix-required': 1, 'platform-variance': 0, 'approved': 0},
                    'issues': [{'layer': 'tokens-style', 'code': 'color-drift', 'fingerprint': 'fp1', 'figma_node_id': '10:21', 'verdict': 'fix-required'}],
                }
            ],
        }
        rendered = device_review_studio.render_studio_html(report)
        self.assertIn("Content-Security-Policy", rendered)
        self.assertNotIn('<script>alert(1)</script>', rendered)
        self.assertNotIn('</script><img onerror=alert(1)>', rendered)
        self.assertIn('&lt;script&gt;alert(1)&lt;/script&gt;', rendered)

    def test_studio_daemon_and_feature_routes_end_to_end(self):
        # 1. All 5 feature routes resolve without collisions.
        expected_routes = [
            ('device farm', 'device-farm'),
            ('멀티 디바이스', 'device-farm'),
            ('design device diff', 'design-device-diff'),
            ('시안 구현 대조', 'design-device-diff'),
            ('prototype journey', 'prototype-journey'),
            ('프로토타입 여정', 'prototype-journey'),
            ('verification studio', 'verification-studio'),
            ('검수 스튜디오', 'verification-studio'),
            ('live token preview', 'live-token-preview'),
            ('라이브 토큰 프리뷰', 'live-token-preview'),
        ]
        for query, want_id in expected_routes:
            res = figma_feature.route(query)
            self.assertEqual(res['status'], 'routed', f'Failed query {query}: {res}')
            self.assertEqual(res['routes'][0]['id'], want_id)

        # 2. Live daemon + WS plugin + Verification Studio HTTP bridge end-to-end flow.
        png = _png_bytes()
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            ws = base / 'ws'
            assigned = base / 'assigned.json'
            assigned.write_text('{"id": "12345"}', encoding='utf-8')
            figma_workspace.init(ws, assigned)
            figma_control.enable(ws, local_endpoint.DEFAULT_PORTS['control'])
            figma_workspace.prepare(
                ws, 'v2-demo', 'V2 Demo', 'discover', ['--file-key', 'FILEKEYDEMO', '--page-id', '0:1'],
            )
            runtime = figma_workspace.current(ws)['runtime']

            daemon_loop = asyncio.new_event_loop()
            daemon_ready = threading.Event()
            daemon_holder: dict = {}

            def run_daemon():
                asyncio.set_event_loop(daemon_loop)
                d = figma_daemon.DraftmaruDaemon(ws, port=0)
                meta = daemon_loop.run_until_complete(d.start())
                daemon_holder['daemon'] = d
                daemon_holder['meta'] = meta
                daemon_ready.set()
                daemon_loop.run_forever()
                daemon_loop.run_until_complete(d.stop())
                daemon_loop.close()

            d_thread = threading.Thread(target=run_daemon, daemon=True)
            d_thread.start()
            self.assertTrue(daemon_ready.wait(timeout=5))
            meta = daemon_holder['meta']
            sock_path = Path(meta['socket_path'])

            stop_plugin = threading.Event()
            dispatched_plans: list[dict] = []
            p_thread = threading.Thread(
                target=_ws_handshake_and_run_plugin,
                args=(meta['ws_port'], daemon_holder['daemon']._token, runtime, dispatched_plans, stop_plugin),
                daemon=True,
            )
            p_thread.start()

            try:
                # Wait briefly for WS plugin hello handshake
                for _ in range(40):
                    sessions = daemon_rpc.rpc_call(sock_path, 'sessions.list', {})['sessions']
                    if sessions:
                        break
                    threading.Event().wait(0.05)
                self.assertEqual(len(sessions), 1)

                put_res = blob_store.put_blob(ws, png, media_type='image/png')
                report = {
                    'name': 'Checkout Verification',
                    'figma_file_key': 'FILEKEYDEMO',
                    'figma_page_id': '0:1',
                    'figma_frame_id': '10:20',
                    'figma_revision': 'a' * 64,
                    'graph_sha256': 'b' * 64,
                    'diffs': [
                        {
                            'run_id': 'ios-main',
                            'platform': 'ios',
                            'figma_frame_id': '10:20',
                            'device_screenshot_sha256': put_res['sha256'],
                            'tree_observed': True,
                            'status': 'failed',
                            'counts': {'fix-required': 1, 'platform-variance': 0, 'approved': 0},
                            'issues': [
                                {
                                    'layer': 'tokens-style',
                                    'code': 'color-drift',
                                    'fingerprint': 'fp-color-1',
                                    'figma_node_id': '10:21',
                                    'verdict': 'fix-required',
                                    'bounds': [10, 10, 80, 40],
                                }
                            ],
                        }
                    ],
                }
                studio = device_review_studio.DeviceReviewStudioServer(ws, report, daemon_socket=sock_path)
                info = studio.start()
                try:
                    # Fetch HTML & Blob
                    page = urlsplit(info['url']).path
                    conn = local_endpoint.connect(info['port'])
                    conn.request('GET', page, None, {'Host': local_endpoint.host_header(info['port'])})
                    html_resp = conn.getresponse()
                    self.assertEqual(html_resp.status, 200)
                    self.assertIn('Content-Security-Policy', dict(html_resp.getheaders()))
                    html_resp.read()
                    conn.close()

                    conn = local_endpoint.connect(info['port'])
                    conn.request('GET', f"{page}api/blob/{put_res['sha256']}", None, {'Host': local_endpoint.host_header(info['port'])})
                    blob_resp = conn.getresponse()
                    self.assertEqual(blob_resp.status, 200)
                    self.assertEqual(blob_resp.read(), png)
                    conn.close()

                    # Jump to Figma node & place canvas overlay via live daemon WS
                    headers = {
                        'Host': local_endpoint.host_header(info['port']),
                        'Authorization': 'Bearer ' + info['token'],
                        'Content-Type': 'application/json',
                    }
                    conn = local_endpoint.connect(info['port'])
                    conn.request('POST', '/api/jump', json.dumps({'node_id': '10:21'}).encode('utf-8'), headers)
                    jump_res = json.loads(conn.getresponse().read().decode('utf-8'))
                    conn.close()
                    self.assertTrue(jump_res['ok'])
                    self.assertEqual(jump_res['daemon']['result']['nodeId'], '10:21')

                    conn = local_endpoint.connect(info['port'])
                    conn.request('POST', '/api/overlay', json.dumps({'action': 'place', 'target_frame_id': '10:20'}).encode('utf-8'), headers)
                    overlay_res = json.loads(conn.getresponse().read().decode('utf-8'))
                    conn.close()
                    self.assertTrue(overlay_res['ok'])
                    self.assertEqual(len(dispatched_plans), 2)
                    self.assertTrue(all(p['kind'] == 'device-overlay' for p in dispatched_plans))

                    # Record waiver verdict and verify persisted JSON
                    conn = local_endpoint.connect(info['port'])
                    conn.request('POST', '/api/verdict', json.dumps({
                        'fingerprint': 'fp-color-1',
                        'status': 'approved',
                        'reason': 'Optical match confirmed',
                    }).encode('utf-8'), headers)
                    verdict_res = json.loads(conn.getresponse().read().decode('utf-8'))
                    conn.close()
                    self.assertEqual(verdict_res['verdict']['status'], 'approved')
                    self.assertIn('fp-color-1', design_device_diff.load_verdicts(ws))

                    # Generate & verify sign-off via daemon RPC
                    conn = local_endpoint.connect(info['port'])
                    conn.request('POST', '/api/signoff', json.dumps({'notes': 'Signed in studio'}).encode('utf-8'), headers)
                    receipt = json.loads(conn.getresponse().read().decode('utf-8'))
                    conn.close()
                    verified = daemon_rpc.rpc_call(sock_path, 'diff.verify_signoff', {'receipt': receipt})
                    self.assertTrue(verified['verified'])

                    # Exercise remaining v2 daemon RPC handlers on live UDS socket
                    fplan = daemon_rpc.rpc_call(sock_path, 'farm.plan', {
                        'manifest': {
                            'schema': schema_ids.ID['deviceMatrix'],
                            'targets': [{'id': 'ios-1', 'platform': 'ios', 'device': 'SIM-1'}],
                            'steps': [{'action': 'capture', 'checks': {}}],
                        }
                    })
                    self.assertEqual(fplan['run_count'], 1)
                    jres = daemon_rpc.rpc_call(sock_path, 'journey.compile', {
                        'figma_doc': {'roots': [{'id': '10:20', 'type': 'FRAME', 'name': 'Home', 'children': []}]}
                    })
                    self.assertEqual(jres['schema'], schema_ids.ID['prototypeJourney'])
                    tprev = daemon_rpc.rpc_call(sock_path, 'tokens.preview', {
                        'patch': {'tokens': {'color.primary': '#2563EB'}, 'changed_count': 1},
                        'formats': ['css'],
                    })
                    self.assertIn('css', tprev['artifacts'])
                finally:
                    studio.stop()
            finally:
                stop_plugin.set()
                p_thread.join(timeout=2)
                daemon_loop.call_soon_threadsafe(daemon_loop.stop)
                d_thread.join(timeout=5)

    def test_live_http_control_poll_dynamic_plan_and_studio_fallback_with_assembled_code_js(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            ws = base / 'ws'
            assigned = base / 'assigned.json'
            assigned.write_text('{"id": "12345"}', encoding='utf-8')
            figma_workspace.init(ws, assigned)
            figma_control.enable(ws, local_endpoint.DEFAULT_PORTS['control'])

            settings = figma_control.config(ws)
            httpd = local_endpoint.LoopbackHTTPServer((local_endpoint.BIND_HOST, 0), figma_control.Handler)
            httpd.workspace = ws
            httpd.token = settings['token']
            try:
                settings['port'] = int(httpd.server_port)
                figma_workspace.atomic(ws / 'control.json', figma_workspace.encode(settings))
                figma_workspace.refresh(ws)
                manifest = json.loads((ws / 'manifest.json').read_text(encoding='utf-8'))
                code_path = ws / manifest['main']
                self.assertTrue(code_path.is_file())

                srv_thread = threading.Thread(target=httpd.serve_forever, daemon=True)
                srv_thread.start()

                runner_js = r"""
const fs = require('node:fs');
const vm = require('node:vm');
const readline = require('node:readline');

const codePath = process.argv[1];
const panelFetch = require(process.argv[2]);
const storage = new Map();
let nextNode = 200;
function makeNode(type) {
  const node = {
    id: '20:' + (nextNode++),
    type,
    name: '',
    x: 0,
    y: 0,
    width: 100,
    height: 100,
    visible: true,
    fills: [],
    strokes: [],
    strokeWeight: 1,
    children: [],
    pluginData: {},
    setPluginData(k, v) { this.pluginData[k] = v; },
    getPluginData(k) { return this.pluginData[k] || ''; },
    resize(w, h) { this.width = w; this.height = h; },
    appendChild(c) { c.parent = this; this.children.push(c); },
    remove() {
      if (this.parent && Array.isArray(this.parent.children)) {
        this.parent.children = this.parent.children.filter(c => c !== this);
      }
    },
  };
  return node;
}
const page = {
  id: '1:1',
  name: 'Checkout Page',
  type: 'PAGE',
  children: [],
  selection: [],
  async loadAsync() {},
  appendChild(c) { c.parent = this; this.children.push(c); },
  getPluginData() { return ''; },
};
const hero = makeNode('FRAME');
hero.id = '10:1';
hero.name = 'Checkout Frame';
hero.x = 40;
hero.y = 80;
hero.width = 390;
hero.height = 844;
hero.fills = [{ visible: true, type: 'SOLID', color: { r: 1, g: 1, b: 1 }, opacity: 1 }];
page.appendChild(hero);

function findById(node, id) {
  if (!node) return null;
  if (node.id === id) return node;
  for (const child of node.children || []) {
    const found = findById(child, id);
    if (found) return found;
  }
  return null;
}

let jumped = [];
const figma = {
  fileKey: 'designfile1',
  pluginId: '12345',
  editorType: 'figma',
  mode: 'default',
  apiVersion: '1.0.0',
  command: 'default',
  currentUser: { id: 'designer-1', name: 'Designer' },
  root: { name: 'Checkout Doc' },
  currentPage: page,
  clientStorage: {
    async getAsync(k) { return storage.get(k); },
    async setAsync(k, v) { storage.set(k, v); },
  },
  ui: { postMessage() {} },
  showUI() {},
  on() {},
  off() {},
  async getNodeByIdAsync(id) { return findById(page, id); },
  createFrame: () => makeNode('FRAME'),
  createRectangle: () => makeNode('RECTANGLE'),
  createEllipse: () => makeNode('ELLIPSE'),
  variables: { async getLocalVariableCollectionsAsync() { return []; } },
  viewport: { scrollAndZoomIntoView(nodes) { jumped = nodes.map(n => n.id); } },
};

const env = {
  figma,
  __html__: 'HOME',
  console,
  fetch,
  setTimeout,
  clearTimeout,
  setInterval,
  clearInterval,
};
vm.createContext(panelFetch(env));
vm.runInContext(fs.readFileSync(codePath, 'utf8'), env, { filename: codePath });

let running = true;
async function pollLoop() {
  await env.workspaceControlTick();
  while (running) {
    await new Promise(r => setTimeout(r, 10));
    await env.workspaceControlTick();
  }
}
pollLoop().catch(err => {
  console.error(err);
  process.exitCode = 1;
});
process.stdout.write(JSON.stringify({ ready: true }) + '\n');
readline.createInterface({ input: process.stdin }).on('line', line => {
  const msg = JSON.parse(line);
  if (msg.cmd === 'state') {
    process.stdout.write(JSON.stringify({
      childIds: page.children.map(c => c.id),
      selection: page.selection.map(n => n.id),
      jumped,
    }) + '\n');
  } else if (msg.cmd === 'stop') {
    running = false;
    process.exit(0);
  }
});
"""
                proc = subprocess.Popen(
                    ['node', '-e', runner_js, str(code_path), str(ROOT / 'tests/helpers/panel_fetch.cjs')],
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                )
                try:
                    ready_line = proc.stdout.readline()
                    self.assertEqual(json.loads(ready_line)['ready'], True)

                    # Wait until the assembled plugin polls in and becomes current-self-reported.
                    deadline = threading.Event()
                    ready_ok = False
                    for _ in range(100):
                        if figma_control.native_state(ws, file_key='designfile1', page_id='1:1')['native_status'] == 'current-self-reported':
                            ready_ok = True
                            break
                        deadline.wait(0.05)
                    self.assertTrue(ready_ok, 'assembled code.js plugin never became current-self-reported')

                    # 1. Zero-reopen fast-read & delta-read via HTTP control polling
                    fast = figma_control.run_dynamic_plan(
                        ws, kind='fast-read', file_key='designfile1', page_id='1:1', payload={},
                    )
                    self.assertEqual(fast['state'], 'ok')
                    self.assertEqual(fast['result']['schema'], 'draftmaru-native-fast-read-v2')
                    self.assertTrue(any(n['id'] == '10:1' for n in fast['result']['nodes']))

                    delta = figma_control.run_dynamic_plan(
                        ws, kind='delta-read', file_key='designfile1', page_id='1:1', payload={'nodeIds': ['10:1']},
                    )
                    self.assertEqual(delta['state'], 'ok')
                    self.assertEqual(delta['result']['schema'], 'draftmaru-native-fast-delta-v2')
                    self.assertEqual([n['id'] for n in delta['result']['nodes']], ['10:1'])

                    cli_run = subprocess.run(
                        [
                            sys.executable, '-B', str(ROOT / 'tools' / 'figma_control.py'),
                            'plan-run', '--workspace', str(ws),
                            '--kind', 'delta-read',
                            '--file-key', 'designfile1',
                            '--page-id', '1:1',
                            '--payload-json', json.dumps({'nodeIds': ['10:1']}),
                        ],
                        capture_output=True, text=True, timeout=15, check=True,
                    )
                    cli_data = json.loads(cli_run.stdout)
                    self.assertEqual(cli_data['state'], 'ok')
                    self.assertEqual(cli_data['result']['nodes'][0]['name'], 'Checkout Frame')

                    # 2. DeviceReviewStudioServer falls back to HTTP control-poll when no daemon is running
                    report = {
                        'name': 'Checkout Fallback',
                        'figma_file_key': 'designfile1',
                        'figma_page_id': '1:1',
                        'figma_frame_id': '10:1',
                        'figma_revision': 'a' * 64,
                        'graph_sha256': 'b' * 64,
                        'diffs': [],
                    }
                    studio = device_review_studio.DeviceReviewStudioServer(ws, report)
                    info = studio.start()
                    try:
                        headers = {
                            'Host': local_endpoint.host_header(info['port']),
                            'Authorization': 'Bearer ' + info['token'],
                            'Content-Type': 'application/json',
                        }
                        conn = local_endpoint.connect(info['port'])
                        conn.request('POST', '/api/overlay', json.dumps({
                            'action': 'place',
                            'target_frame_id': '10:1',
                            'label': 'iPhone 16 Pro',
                            'issues': [{'code': 'color-drift', 'verdict': 'fix-required', 'bounds': [0, 0, 120, 40]}],
                        }).encode('utf-8'), headers)
                        place_res = json.loads(conn.getresponse().read().decode('utf-8'))
                        conn.close()
                        self.assertTrue(place_res['ok'], place_res)
                        self.assertEqual(place_res['daemon']['transport'], 'control-poll')
                        overlay_id = place_res['daemon']['readback']['overlayNodeId']

                        conn = local_endpoint.connect(info['port'])
                        conn.request('POST', '/api/jump', json.dumps({'node_id': '10:1'}).encode('utf-8'), headers)
                        jump_res = json.loads(conn.getresponse().read().decode('utf-8'))
                        conn.close()
                        self.assertTrue(jump_res['ok'], jump_res)
                        self.assertEqual(jump_res['daemon']['readback']['nodeId'], '10:1')

                        proc.stdin.write(json.dumps({'cmd': 'state'}) + '\n')
                        proc.stdin.flush()
                        page_state = json.loads(proc.stdout.readline())
                        self.assertIn(overlay_id, page_state['childIds'])
                        self.assertEqual(page_state['selection'], ['10:1'])
                        self.assertEqual(page_state['jumped'], ['10:1'])
                    finally:
                        studio.stop()
                finally:
                    try:
                        proc.stdin.write(json.dumps({'cmd': 'stop'}) + '\n')
                        proc.stdin.flush()
                    except OSError:
                        pass
                    for stream in (proc.stdin, proc.stdout, proc.stderr):
                        if stream is not None:
                            try:
                                stream.close()
                            except OSError:
                                pass
                    proc.wait(timeout=5)
            finally:
                httpd.shutdown()
                httpd.server_close()

    def test_daemon_rpc_rejects_oversized_socket_path_and_studio_serve_cli_and_feature_export(self):
        long_sock = Path('/tmp') / ('a' * 105) / 'daemon.sock'
        with self.assertRaisesRegex(ValueError, r'100'):
            daemon_rpc.resolve_socket_path('/tmp/ws', socket_path=long_sock)

        diff_route = figma_feature.route('design device diff')
        cmds = '\n'.join(diff_route['routes'][0]['next_steps'])
        self.assertIn('asset_exchange', cmds)

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            ws = base / 'ws'
            assigned = base / 'assigned.json'
            assigned.write_text('{"id": "12345"}', encoding='utf-8')
            figma_workspace.init(ws, assigned)
            report_path = base / 'report.json'
            report_path.write_text(json.dumps({
                'name': 'Serve Smoke',
                'figma_file_key': 'FILE123',
                'figma_page_id': '0:1',
                'figma_frame_id': '10:20',
                'figma_revision': 'a' * 64,
                'graph_sha256': 'b' * 64,
                'diffs': [],
            }), encoding='utf-8')
            proc = subprocess.Popen(
                [
                    sys.executable, '-B', str(ROOT / 'tools' / 'device_review_studio.py'),
                    'serve', '--workspace', str(ws), '--report', str(report_path), '--port', '0',
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            try:
                line = proc.stdout.readline()
                if not line.strip():
                    proc.terminate()
                    proc.wait(timeout=5)
                    self.fail(proc.stderr.read())
                info = json.loads(line)
                self.assertTrue(info['url'].startswith('http://'))
                conn = local_endpoint.connect(info['port'])
                conn.request('GET', urlsplit(info['url']).path, None, {'Host': local_endpoint.host_header(info['port'])})
                resp = conn.getresponse()
                self.assertEqual(resp.status, 200)
                resp.read()
                conn.close()
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    proc.wait(timeout=5)
                if proc.stdout is not None:
                    proc.stdout.close()
                if proc.stderr is not None:
                    proc.stderr.close()


PAGE_JS = r"""
const input = JSON.parse(require('fs').readFileSync(0, 'utf8'));
const element = () => ({style: {}, children: [], textContent: '', appendChild(child) { this.children.push(child); }, getAttribute: () => '0'});
const byId = {'studio-state': {textContent: input.state}};
for (const name of input.ids) byId[name] = Object.defineProperty(element(), 'textContent', {
  get() { return this.text || ''; }, set(value) { this.text = value; this.children = []; }});
byId['view-mode'].value = 'side-by-side';
byId['blend-range'].value = '30';
global.document = {getElementById: name => byId[name], createElement: element, querySelectorAll: () => []};
global.fetch = async () => ({ok: input.status === 200, status: input.status, json: async () => input.reply});
eval(input.script);
const row = () => byId['issues-body'].children[0].children;
const pictures = {};
for (const mode of input.modes) {
  byId['view-mode'].value = mode; byId['view-mode'].onchange();
  pictures[mode] = byId['visual-stage'].children[0].children.map(({src, style}) => ({src, style}));
}
(async () => {
  const messages = [];
  const buttons = [...row()[4].children.map((_, n) => () => row()[4].children[n].onclick()), ...['btn-place-overlay', 'btn-clear-overlay', 'btn-signoff'].map(name => () => byId[name].onclick())];
  for (const press of input.press ? buttons : []) {
    byId['status-msg'].textContent = ''; press(); await new Promise(setImmediate);
    messages.push(byId['status-msg'].textContent);
  }
  console.log(JSON.stringify({pictures, messages, badge: input.press ? row()[3].children[0].textContent : null}));
})();
"""


class StudioPageTests(unittest.TestCase):
    def page(self, status=200, reply=None, press=False, modes=()):
        report = {'figma_screenshot_sha256': 'a' * 64, 'device_screenshot_sha256': 'b' * 64,
                  'issues': [{'fingerprint': 'f', 'figma_node_id': '1:3', 'verdict': 'fix-required'}]}
        text = device_review_studio.render_studio_html(report)
        state, script = (text.split(tag, 1)[1].split('</script>', 1)[0] for tag in ('type="application/json">', '<script>\n'))
        ids = ['visual-stage', 'view-mode', 'blend-range', 'issues-body', 'status-msg', 'btn-place-overlay', 'btn-clear-overlay', 'btn-signoff']
        run = subprocess.run(['node', '-e', PAGE_JS], text=True, capture_output=True, timeout=30, input=json.dumps(
            {'state': state, 'script': script, 'ids': ids, 'status': status, 'reply': reply, 'press': press, 'modes': modes}))
        self.assertEqual(run.returncode, 0, run.stderr)
        return json.loads(run.stdout)

    def test_a_refused_request_is_shown_and_changes_nothing(self):
        seen = self.page(400, {'error': 'disk full'}, press=True)
        self.assertEqual((seen['badge'], seen['messages']), ('fix-required', ['disk full'] * 6))
        self.assertEqual(self.page(200, {'ok': True}, press=True)['badge'], 'platform-variance')

    def test_every_view_compares_the_device_with_the_design(self):
        seen = self.page(modes=('side-by-side', 'swipe', 'onion'))['pictures']
        for mode, pictures in seen.items():
            self.assertEqual([picture['src'][:10] for picture in pictures], ['api/blob/a', 'api/blob/b'], mode)
        self.assertEqual(seen['swipe'][1]['style']['clipPath'], 'inset(0 70% 0 0)')
        self.assertEqual(seen['onion'][1]['style']['opacity'], '0.3')


class StudioRequestTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        (self.base / 'assigned.json').write_text('{"id": "12345"}')
        self.ws = self.base / 'ws'
        figma_workspace.init(self.ws, self.base / 'assigned.json')
        self.sha = blob_store.put_blob(self.ws, _png_bytes(), media_type='image/png')['sha256']

    def serve(self, report):
        studio = device_review_studio.DeviceReviewStudioServer(self.ws, report, token='t' * 64)
        info = studio.start()
        self.port, self.page = info['port'], urlsplit(info['url']).path
        self.addCleanup(studio.stop)

    def ask(self, method, path, body=None, **headers):
        connection = local_endpoint.connect(self.port)
        try:
            connection.request(method, path, body, {'Host': local_endpoint.host_header(self.port), 'Authorization': 'Bearer ' + 't' * 64, **headers})
            reply = connection.getresponse()
            return reply.status, reply.read()
        finally:
            connection.close()

    def test_requests_that_are_refused(self):
        self.serve({'name': 'Checkout', 'issues': []})
        limit = device_review_studio._studio_max_body_bytes()
        for method, path, body, headers, status, error in (
                ('GET', '/', None, {'Host': 'example.test'}, 403, 'forbidden-host'), ('POST', '/', None, {'Host': 'example.test'}, 403, 'forbidden-host'),
                ('GET', '/other', None, {}, 404, 'not-found'), ('POST', '/other', b'{}', {}, 404, 'not-found'),
                ('GET', self.page + 'api/blob/../x', None, {}, 400, 'invalid-blob-digest'), ('GET', self.page + 'api/blob/' + '0' * 64, None, {}, 404, 'blob-not-found'),
                ('POST', '/api/jump', b'{}', {'Authorization': 'Bearer x'}, 401, 'unauthorized'),
                ('POST', '/api/jump', None, {'Content-Length': str(limit + 1)}, 413, 'payload-too-large'),
                ('POST', '/api/jump', b'{', {}, 400, 'invalid-json'), ('POST', '/api/jump', b'\xff', {}, 400, 'invalid-json'),
                ('POST', '/api/jump', b'[]', {}, 400, 'invalid-json'), ('POST', '/api/verdict', b'', {'Content-Length': '-1'}, 400, "'fingerprint'"),
                ('POST', '/api/signoff', b'{}', {}, 400,
                 'The report has no figma_file_key, figma_page_id, figma_revision, graph_sha256. Add what is missing to the Figma frame file and run compare again.')):
            with self.subTest(method=method, path=path, error=error):
                found, raw = self.ask(method, path, body, **headers)
                self.assertEqual((found, json.loads(raw)), (status, {'error': error}))

    def test_page_and_pictures_need_the_printed_address(self):
        """Another account on this computer sees the port, but not the address that serve prints."""
        self.serve({'name': 'Secret product', 'issues': [], 'device_screenshot_sha256': self.sha})
        for path in ('/', '/?a=1', '/api/blob/' + self.sha, self.page[:-1], self.page[:-2] + '/'):
            with self.subTest(path=path):
                status, raw = self.ask('GET', path)
                self.assertEqual((status, json.loads(raw)), (404, {'error': 'not-found'}))
        status, raw = self.ask('GET', self.page)
        self.assertEqual(status, 200)
        # The page names its pictures relative to its own address.
        self.assertIn(f'"device_src": "api/blob/{self.sha}"'.encode(), raw)
        self.assertEqual(self.ask('GET', self.page + 'api/blob/' + self.sha), (200, _png_bytes()))

    def test_decisions_count_for_the_sign_off_and_after_a_reload(self):
        issues = [{'fingerprint': name, 'verdict': 'fix-required'} for name in ('a', 'b')]
        report = {'figma_file_key': 'KEY', 'figma_page_id': '0:1', 'figma_revision': 'r1', 'graph_sha256': 'g1', 'platform': 'web',
                  'tree_observed': True, 'status': 'failed', 'counts': {'fix-required': 2}, 'issues': issues}
        self.serve(report)
        for name, gate in (('a', 'blocked'), ('b', 'approved')):
            self.assertEqual(self.ask('POST', '/api/verdict', json.dumps({'fingerprint': name, 'status': 'approved'}).encode())[0], 200)
            receipt = json.loads(self.ask('POST', '/api/signoff', b'{}')[1])
            self.assertEqual(receipt['release_gate'], gate)
        self.assertEqual((receipt['targets'][0]['status'], receipt['targets'][0]['counts']['approved']), ('passed', 2))
        path, page = self.base / 'report.json', self.base / 'page.html'
        path.write_text(json.dumps(report))
        self.assertEqual(self.main('render', '--workspace', self.ws, '--report', path, '--out', page)[0], 0)
        for text in (self.ask('GET', self.page)[1].decode(), page.read_text()):
            self.assertEqual(text.count('"verdict": "approved"'), 2)

    def test_a_target_names_what_was_not_observed(self):
        for report in ({'platform': 'ios', 'status': 'passed', 'tree_observed': False}, {'platform': 'ios', 'status': 'unverified', 'unobserved': [{'code': 'view-tree', 'how': 'Use "agent_port"'}]}):
            page = device_review_studio.render_studio_html({'issues': [], **report})
            self.assertIn('ios · unverified · Fix 0 / Var 0', page)
            self.assertIn('Not observed: view-tree', page)
        self.assertIn('title="Use &quot;agent_port&quot;"', page)

    def test_a_comparison_has_what_the_page_needs(self):
        node = {'id': '1:3', 'text': 'Pay', 'bounds': [0, 0, 100, 40]}
        frame = {'id': '1:2', 'nodes': [node], 'screen': [8, 8], 'screenshot_sha256': self.sha, 'fileKey': 'designfile1', 'pageId': '1:1',
                 'figma_revision': 'r1', 'graph_sha256': 'g1'}
        device = {'platform': 'web', 'nodes': [{'index': 0, **node}], 'screen': [8, 8], 'screenshot_sha256': self.sha}
        report = design_device_diff.compare_design_and_device(self.ws, figma_frame=frame, device_observation=device)
        self.serve(report)
        page = self.ask('GET', self.page)[1].decode()
        for side in ('figma', 'device'):
            self.assertIn(f'"{side}_src": "api/blob/{self.sha}"', page)
        with patch.object(figma_control, 'run_dynamic_plan', return_value={'state': 'ok', 'plan_id': 'p'}) as control:
            self.assertEqual(self.ask('POST', '/api/jump', b'{"node_id":"1:3"}')[0], 200)
        self.assertEqual((control.call_args.kwargs['file_key'], control.call_args.kwargs['page_id']), ('designfile1', '1:1'))
        status, raw = self.ask('POST', '/api/signoff', b'{}')
        self.assertEqual((status, json.loads(raw)['release_gate']), (200, 'approved'))
        saved, = (self.ws / 'signoffs').iterdir()
        self.assertEqual(json.loads(saved.read_text()), json.loads(raw))
        self.assertIn(f'signoffs/{saved.name} in', StudioPageTests().page(200, json.loads(raw), press=True)['messages'][-1])

    def test_buttons_name_what_the_report_lacks(self):
        self.serve({'issues': [], 'figma_page_id': '1:1'})
        for path in ('/api/jump', '/api/overlay'):
            status, raw = self.ask('POST', path, b'{"node_id":"1:3"}')
            self.assertEqual((status, json.loads(raw)['error']),
                             (400, 'The report has no figma_file_key. Add what is missing to the Figma frame file and run compare again.'))

    def test_overlay_falls_back_and_explains_a_plan_that_did_not_run(self):
        self.serve({'figma_file_key': 'designfile1', 'figma_page_id': '1:1'})
        plan = {'state': 'expired'}
        with patch.object(daemon_rpc, 'resolve_socket_path', return_value=self.base), \
                patch.object(daemon_rpc, 'rpc_call', side_effect=ConnectionError('stopped')) as daemon, \
                patch.object(figma_control, 'run_dynamic_plan', return_value=plan) as control:
            status, raw = self.ask('POST', '/api/jump', b'{"node_id":"10:1"}')
        self.assertEqual((status, json.loads(raw)), (400, {'error': 'Dynamic plan expired'}))
        self.assertEqual(daemon.call_args.args[1], 'overlay.dispatch')
        self.assertEqual(control.call_args.kwargs['payload'], {'action': 'jump', 'nodeId': '10:1'})

    def test_the_overlay_button_places_the_boxes_of_a_dense_screen(self):
        def png(height, color):
            return design_device_diff.encode_png_rgba(39, height, bytes(color) * 39 * height)
        report = design_device_diff.compare_design_and_device(
            None, figma_frame={'id': '10:1', 'width': 390, 'height': 840, 'nodes': [{'id': '10:2', 'semantic_id': 'pay', 'x': 20, 'y': 700, 'width': 350, 'height': 52}]},
            device_observation={'platform': 'ios', 'density': 3, 'screen': [1170, 2520], 'nodes': [{'index': 0, 'id': 'pay', 'bounds': [60, 2100, 1110, 2196]}]},
            figma_png=png(84, (0, 0, 0, 255)), device_png=png(84, (255, 255, 255, 255)))
        self.serve({**report, 'figma_file_key': 'designfile1', 'figma_page_id': '1:1'})
        # Runs the script of the page with the least a document needs, and prints what the button sends.
        click = '''const page = require('node:fs').readFileSync(0, 'utf8'), nodes = {};
            const node = () => ({style: {}, value: '', appendChild() {}, getAttribute: () => '0'});
            const text = (from) => page.split(from)[1].split('</script>')[0];
            globalThis.document = {getElementById: (id) => nodes[id] ||= node(), createElement: node, querySelectorAll: () => []};
            document.getElementById('studio-state').textContent = text('type="application/json">');
            globalThis.fetch = async (url, options) => { console.log(options.body); return {json: () => ({})}; };
            (0, eval)(text('<script>'));
            nodes['btn-place-overlay'].onclick();'''
        body = subprocess.run(['node', '-e', click], input=self.ask('GET', self.page)[1], capture_output=True, check=True).stdout
        with patch.object(daemon_rpc, 'resolve_socket_path', return_value=self.base), patch.object(daemon_rpc, 'rpc_call', return_value={}) as daemon:
            self.assertEqual(self.ask('POST', '/api/overlay', body)[0], 200)
        payload = daemon.call_args.args[2]['payload']
        self.assertEqual((payload['deviceWidth'], payload['deviceHeight']), (1170, 2520))
        self.assertEqual({row['code']: row['bounds'] for row in payload['issues']},
                         {'size-drift': [60, 2100, 1110, 2196], 'visual-regression': [0, 0, 1170, 2520]})

    def main(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = device_review_studio.main([str(arg) for arg in args])
        return code, out.getvalue(), err.getvalue()

    def test_standalone_page_carries_its_pictures(self):
        report, page = self.base / 'report.json', self.base / 'new/page.html'
        gone = hashlib.sha256(b'gone').hexdigest()
        report.write_text(json.dumps({'issues': [], 'platform': 'ios <!--<script>', 'device_screenshot_sha256': self.sha,
                                      'visual': {'heatmap_sha256': gone}}))
        picture = 'data:image/png;base64,' + base64.b64encode(_png_bytes()).decode()
        for args, shown in ((('--workspace', self.ws), True), ((), False)):
            code, out, _ = self.main('render', '--report', report, '--out', page, *args)
            self.assertEqual((code, json.loads(out)), (0, {'status': 'rendered', 'out': str(page)}))
            text = page.read_text()
            self.assertEqual(picture in text, shown)
            self.assertNotIn('api/blob/', text)
            self.assertNotIn('<!--<script>', text)
        report.write_text('[]')
        code, _, error = self.main('render', '--report', report, '--out', page)
        self.assertEqual((code, error), (2, 'device-review-studio: Verification studio requires a report object\n'))

    def test_serve_stops_on_keyboard_interrupt(self):
        report = self.base / 'report.json'
        report.write_text('{}')
        with subprocess.Popen([sys.executable, '-B', str(ROOT / 'tools/device_review_studio.py'), 'serve', '--workspace', str(self.ws),
                               '--report', str(report)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as process:
            port = json.loads(process.stdout.readline())['port']
            process.send_signal(signal.SIGINT)
            self.assertEqual((process.wait(10), process.stderr.read()), (0, ''))
        with self.assertRaises(OSError):
            local_endpoint.connect(port).request('GET', '/')


if __name__ == '__main__':
    unittest.main()
