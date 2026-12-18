#!/usr/bin/env python3
"""Reproducible Figma Flow v2 Phase 1 benchmark: v1 vs v2 relay, native read, and binary blobs."""
import base64
import hashlib
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'tests'))

import blob_store
import ff_rpc
import figma_control
import figma_workspace
import local_endpoint
import test_figma_daemon as daemon_helpers


def _stats(values_ms: list[float]) -> dict:
    ordered = sorted(values_ms)
    p90 = ordered[min(len(ordered) - 1, int(len(ordered) * 0.9))]
    return {
        'n': len(ordered),
        'median_ms': round(statistics.median(ordered), 3),
        'mean_ms': round(statistics.fmean(ordered), 3),
        'p90_ms': round(p90, 3),
        'min_ms': round(ordered[0], 3),
        'max_ms': round(ordered[-1], 3),
    }


def benchmark_relay_dispatch(iterations: int = 30) -> dict:
    with tempfile.TemporaryDirectory(prefix='ff-bench-') as tmp:
        base = Path(tmp).resolve()
        ws = base / 'ws'
        assigned = base / 'assigned.json'
        assigned.write_text('{"id": "12345"}', encoding='utf-8')
        figma_workspace.init(ws, assigned)
        figma_control.enable(ws, 43195)
        token = figma_control.config(ws)['token']
        rev = figma_workspace.prepare(
            ws, 'bench-read', 'Bench read', 'discover',
            ['--file-key', 'benchfile', '--page-id', '12:1'],
        )['revision']
        runtime = figma_workspace.current(ws)['runtime']

        # Baseline v1: file-backed enqueue + HTTP server poll + HTTP result + status poll.
        server = local_endpoint.LoopbackHTTPServer((local_endpoint.BIND_HOST, 0), figma_control.Handler)
        server.workspace, server.token = ws, token
        port = server.server_port
        srv_thread = threading.Thread(target=server.serve_forever, daemon=True)
        srv_thread.start()
        stop_v1 = threading.Event()
        v1_ready = threading.Event()

        def v1_plugin():
            hold_id = None
            while not stop_v1.is_set():
                try:
                    body = {'session_id': 'v1-plugin', 'file_key': 'benchfile', 'page_id': '12:1', 'runtime': runtime}
                    if hold_id:
                        body['hold_id'] = hold_id
                    reply = local_endpoint.post_json(
                        port, token, '/control/poll', body,
                        limit=1024 * 1024, timeout_kind='request',
                    )
                except OSError:
                    break
                v1_ready.set()
                parsed = json.loads(reply.body)
                if parsed.get('poll_hold'):
                    hold_id = os.urandom(16).hex()
                op = parsed.get('operation')
                if op:
                    local_endpoint.post_json(
                        port, token, '/control/result',
                        {
                            'id': op['id'], 'claim_id': op['claim_id'], 'session_id': 'v1-plugin',
                            'file_key': 'benchfile', 'page_id': '12:1', 'revision': rev,
                            'status': 'ok',
                            'readback_json': '{"schema":"figma-flow-viewer-result-v1","operation":"selection-info"}',
                        },
                        limit=1024 * 1024, timeout_kind='request',
                    )

        v1_thread = threading.Thread(target=v1_plugin, daemon=True)
        v1_thread.start()
        v1_times = []
        try:
            assert v1_ready.wait(5.0)
            for _ in range(iterations):
                t0 = time.perf_counter_ns()
                req = figma_control.enqueue(
                    ws, 'bench-read', 'selection-info', 'benchfile', '12:1', rev, 30,
                    viewer_options={'include_text': False},
                )
                done = figma_control.wait_for_operation(ws, req['id'], 10.0)
                assert done['state'] == 'ok'
                v1_times.append((time.perf_counter_ns() - t0) / 1e6)
        finally:
            stop_v1.set()
            v1_thread.join(timeout=2.0)
            server.shutdown()
            server.server_close()

        # Candidate v2: figma_daemon UDS RPC + WebSocket push plan.dispatch (0 reopen).
        runner = daemon_helpers._DaemonRunner(ws)
        meta = runner.start()
        ws_port = meta['ws_port']
        sock_path = Path(meta['socket_path'])
        _code, _hdrs, ws_conn = daemon_helpers._ws_raw_handshake(
            ws_port, route=local_endpoint.WS_CONTROL_ROUTE,
            host=local_endpoint.host_header(ws_port), auth_token=token,
        )
        daemon_helpers._ws_send_frame(ws_conn, 0x1, json.dumps({
            'type': 'session:hello', 'session_id': 'v2-plugin',
            'file_key': 'benchfile', 'page_id': '12:1', 'runtime': runtime,
        }).encode('utf-8'))
        daemon_helpers._ws_recv_frame(ws_conn)

        def v2_plugin():
            while True:
                try:
                    op, raw, _ = daemon_helpers._ws_recv_frame(ws_conn)
                except (OSError, ConnectionError):
                    break
                if op == 0x8:
                    break
                if op != 0x1:
                    continue
                msg = json.loads(raw.decode('utf-8'))
                if msg.get('type') == 'plan:dispatch':
                    daemon_helpers._ws_send_frame(ws_conn, 0x1, json.dumps({
                        'type': 'plan:result',
                        'plan_id': msg['plan']['plan_id'],
                        'status': 'ok',
                        'readback': {'ok': True},
                    }).encode('utf-8'))

        v2_thread = threading.Thread(target=v2_plugin, daemon=True)
        v2_thread.start()
        v2_times = []
        try:
            for i in range(iterations):
                t0 = time.perf_counter_ns()
                res = ff_rpc.rpc_call(sock_path, 'plan.dispatch', {
                    'kind': 'delta-read',
                    'file_key': 'benchfile',
                    'page_id': '12:1',
                    'payload': {'nodeIds': [f'12:{i + 10}']},
                })
                assert res['status'] == 'ok'
                v2_times.append((time.perf_counter_ns() - t0) / 1e6)
        finally:
            ws_conn.close()
            v2_thread.join(timeout=2.0)
            runner.stop()

    v1_stats = _stats(v1_times)
    v2_stats = _stats(v2_times)
    return {
        'v1_http_file_dispatch': v1_stats,
        'v2_uds_ws_plan_dispatch': v2_stats,
        'speedup_median_x': round(v1_stats['median_ms'] / max(0.001, v2_stats['median_ms']), 2),
    }


def benchmark_native_read(node_count: int = 2000) -> dict:
    script = r"""
const path = require('node:path');
const {performance} = require('node:perf_hooks');
const legacy = require(path.join(process.cwd(), 'figma-bridge/native_semantic_read.js'));
const fast = require(path.join(process.cwd(), 'figma-bridge/native_fast_read.js'));

const count = Number(process.argv[1]);
let getters = 0;
function makeNode(id, type, parent) {
  const obj = {
    id, type, name: id, parent, children: [],
    x: 10, y: 20, width: 100, height: 40, visible: true, opacity: 1,
    absoluteBoundingBox: {x: 10, y: 20, width: 100, height: 40},
    fills: [{type: 'SOLID', color: {r: 0.2, g: 0.3, b: 0.4}}],
    strokes: [], effects: [], boundVariables: {}, annotations: [], reactions: [],
    explicitVariableModes: {}, resolvedVariableModes: {},
    fillStyleId: '', strokeStyleId: '', annotationCategoryId: '',
    getPluginData: () => '',
  };
  if (type === 'TEXT') {
    Object.assign(obj, {
      characters: 'Item label', fontName: {family: 'Inter', style: 'Regular'}, fontSize: 14,
      textStyleId: '', lineHeight: {unit: 'AUTO'}, letterSpacing: {unit: 'PERCENT', value: 0},
      paragraphSpacing: 0, textCase: 'ORIGINAL', textDecoration: 'NONE',
      textAutoResize: 'WIDTH_AND_HEIGHT', textAlignHorizontal: 'LEFT', textAlignVertical: 'TOP',
      getRangeHyperlink: () => null, getStyledTextSegments: () => [],
    });
  } else if (type === 'FRAME') {
    Object.assign(obj, {
      layoutMode: 'VERTICAL', primaryAxisSizingMode: 'AUTO', counterAxisSizingMode: 'FIXED',
      layoutSizingHorizontal: 'FIXED', layoutSizingVertical: 'HUG', layoutWrap: 'NO_WRAP',
      primaryAxisAlignItems: 'MIN', counterAxisAlignItems: 'MIN',
      paddingTop: 8, paddingRight: 8, paddingBottom: 8, paddingLeft: 8, itemSpacing: 8,
      cornerRadius: 8, clipsContent: false, overflowDirection: 'NONE',
    });
  } else {
    Object.assign(obj, {cornerRadius: 4, topLeftRadius: 4, topRightRadius: 4, bottomLeftRadius: 4, bottomRightRadius: 4});
  }
  const tracked = ['x','y','width','height','visible','fills','strokes','characters','fontName','fontSize','layoutMode','paddingTop','cornerRadius'];
  for (const key of tracked) {
    if (!(key in obj)) continue;
    let v = obj[key];
    Object.defineProperty(obj, key, {
      enumerable: true,
      get() { getters++; return v; },
      set(nv) { v = nv; },
    });
  }
  return obj;
}

const page = {
  id: '1:1', type: 'PAGE', name: 'Bench', children: [], parent: null,
  getPluginData: () => '', async loadAsync() {},
  findAll(pred) {
    const out = [];
    const stack = [...this.children];
    while (stack.length) {
      const n = stack.pop();
      if (pred(n)) out.push(n);
      if (n.children.length) stack.push(...n.children);
    }
    return out;
  },
};
const byId = new Map([[page.id, page]]);
const types = ['FRAME', 'TEXT', 'RECTANGLE'];
for (let i = 0; i < count; i++) {
  const n = makeNode('2:' + i, types[i % types.length], page);
  page.children.push(n);
  byId.set(n.id, n);
}
const figma = {
  fileKey: 'bench',
  currentPage: page,
  async getNodeByIdAsync(id) { return byId.get(id) || null; },
  variables: {async getLocalVariableCollectionsAsync() { return []; }},
};

(async () => {
  async function measure(fn) {
    const times = [];
    let lastGetters = 0;
    for (let i = 0; i < 5; i++) {
      getters = 0;
      const t0 = performance.now();
      await fn();
      times.push(performance.now() - t0);
      lastGetters = getters;
    }
    times.sort((a, b) => a - b);
    return {median_ms: Number(times[2].toFixed(3)), getters: lastGetters};
  }
  const v1 = await measure(() => legacy.readNativeSemantics(figma, page));
  const v2Full = await measure(() => fast.readFastPage(figma, page));
  const deltaIds = ['2:0', '2:1', '2:2', '2:3', '2:4'];
  const v2Delta = await measure(() => fast.readFastDelta(figma, page, {nodeIds: deltaIds}));
  console.log(JSON.stringify({
    node_count: count,
    v1_full_read: v1,
    v2_fast_page: v2Full,
    v2_delta_5_nodes: v2Delta,
    full_speedup_x: Number((v1.median_ms / Math.max(0.001, v2Full.median_ms)).toFixed(2)),
    delta_speedup_x: Number((v1.median_ms / Math.max(0.001, v2Delta.median_ms)).toFixed(2)),
    delta_getter_reduction_x: Number((v1.getters / Math.max(1, v2Delta.getters)).toFixed(2)),
  }));
})();
"""
    res = subprocess.run(['node', '-e', script, str(node_count)], cwd=ROOT, capture_output=True, text=True, check=True)
    return json.loads(res.stdout)


def benchmark_binary_blob(size_bytes: int = 2 * 1024 * 1024, repeats: int = 5) -> dict:
    payload = os.urandom(size_bytes)
    digest = hashlib.sha256(payload).hexdigest()

    b64_times = []
    b64_wire_bytes = 0
    for _ in range(repeats):
        t0 = time.perf_counter_ns()
        encoded = base64.b64encode(payload).decode('ascii')
        wire = json.dumps({'bytes_base64': encoded, 'sha256': digest}).encode('utf-8')
        b64_wire_bytes = len(wire)
        decoded = base64.b64decode(json.loads(wire.decode('utf-8'))['bytes_base64'])
        assert len(decoded) == size_bytes
        b64_times.append((time.perf_counter_ns() - t0) / 1e6)

    with tempfile.TemporaryDirectory(prefix='ff-blob-bench-') as tmp:
        base = Path(tmp).resolve()
        ws = base / 'ws'
        assigned = base / 'assigned.json'
        assigned.write_text('{"id": "12345"}', encoding='utf-8')
        figma_workspace.init(ws, assigned)
        figma_control.enable(ws, 43196)
        token = figma_control.config(ws)['token']

        runner = daemon_helpers._DaemonRunner(ws)
        meta = runner.start()
        ws_port = meta['ws_port']
        _code, _hdrs, ws_conn = daemon_helpers._ws_raw_handshake(
            ws_port, route=local_endpoint.WS_CONTROL_ROUTE,
            host=local_endpoint.host_header(ws_port), auth_token=token,
        )
        ws_times = []
        ws_wire_bytes = 0
        try:
            for i in range(repeats):
                # Vary first 4 bytes on each iteration so put_blob exercises actual write vs dedup cleanly.
                sample = i.to_bytes(4, 'big') + payload[4:]
                sample_sha = hashlib.sha256(sample).hexdigest()
                header = json.dumps({'kind': 'blob', 'request_id': f'r{i}', 'media_type': 'image/png', 'sha256': sample_sha}).encode('utf-8')
                frame_body = b'FFBL' + len(header).to_bytes(4, 'big') + header + sample
                ws_wire_bytes = len(frame_body)
                t0 = time.perf_counter_ns()
                daemon_helpers._ws_send_frame(ws_conn, 0x2, frame_body)
                op, ack_raw, _ = daemon_helpers._ws_recv_frame(ws_conn)
                assert op == 0x1 and json.loads(ack_raw.decode('utf-8'))['type'] == 'blob:ack'
                ws_times.append((time.perf_counter_ns() - t0) / 1e6)
            assert blob_store.stat_store(ws)['blobs'] == repeats
        finally:
            ws_conn.close()
            runner.stop()

    return {
        'payload_bytes': size_bytes,
        'v1_base64_json_wire_bytes': b64_wire_bytes,
        'v2_binary_ws_wire_bytes': ws_wire_bytes,
        'wire_overhead_saved_pct': round((1 - ws_wire_bytes / b64_wire_bytes) * 100, 2),
        'v1_base64_json': _stats(b64_times),
        'v2_binary_ws_ingest': _stats(ws_times),
    }


def main() -> int:
    report = {
        'schema': 'figma-flow-v2-phase1-benchmark-v1',
        'relay_dispatch': benchmark_relay_dispatch(),
        'native_read': benchmark_native_read(),
        'binary_blob_transfer': benchmark_binary_blob(),
    }
    print(json.dumps(report, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
