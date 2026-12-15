"""Controlled relay A/B: queue wait, idle requests, live-change delivery and reconnect gaps.

Runs one repository checkout's real `figma_control.py serve` and real plugin relay scripts
(tests/helpers/relay_poll_plugin.cjs) with a synthetic Figma document. The same seed gives
the same enqueue offsets and payload for every checkout. This is not Figma Desktop evidence.

    python3 -B tests/relay_poll_latency.py --repo BASELINE_CHECKOUT --out baseline.json
    python3 -B tests/relay_poll_latency.py --repo . --out candidate.json
    python3 -B tests/relay_poll_latency.py --check --reads 12 --edits 5 --idle-seconds 5   # regression gate

Figma Desktop A/B (the same file, page, selection and prepared discover task for both checkouts):
    python3 -B tests/relay_poll_latency.py --desktop serve --repo CHECKOUT --workspace WORKSPACE --out polls.jsonl
    python3 -B tests/relay_poll_latency.py --desktop reads --repo CHECKOUT --workspace WORKSPACE --key KEY \
        --file-key FILE_KEY --page-id PAGE_ID --expected-revision REVISION --label NAME --out reads.json
"""
import argparse
import hashlib
import importlib
import json
import os
from pathlib import Path
import random
import signal
import socket
import statistics
import subprocess
import sys
import tempfile
import threading
import time

HERE = Path(__file__).resolve().parent
FILE_KEY, PAGE_ID = 'fixturefile', '12:1'


def free_port():
    with socket.socket() as probe:
        probe.bind(('127.0.0.1', 0))
        return probe.getsockname()[1]


def summary(values):
    values = sorted(values)
    if not values:
        return None
    return {'n': len(values), 'median': round(statistics.median(values), 2), 'mean': round(statistics.fmean(values), 2),
            'p90': round(values[min(len(values) - 1, int(len(values) * .9))], 2), 'max': round(values[-1], 2)}


class Harness:
    def __init__(self, repo, directory, panel_interval_ms):
        self.repo = repo
        sys.path.insert(0, str(repo / 'tools'))
        self.control = importlib.import_module('figma_control')
        self.workspace = importlib.import_module('figma_workspace')
        self.root = directory / 'workspace'
        assigned = directory / 'assigned.json'
        assigned.write_text('{"id":"12345"}')
        self.workspace.init(self.root, assigned)
        self.revision = self.workspace.prepare(self.root, 'discovery', 'Read values', 'discover',
                                               ['--file-key', FILE_KEY, '--page-id', PAGE_ID])['revision']
        self.port = free_port()
        self.control.enable(self.root, self.port)
        self.server = None
        self.start_server()
        settings = self.control.config(self.root)
        plugin_config = {'url': f'http://localhost:{self.port}', 'token': settings['token'],
                         'runtime': self.workspace.current(self.root)['runtime'], 'revision': self.revision,
                         'key': 'discovery', 'fileKey': FILE_KEY, 'pageId': PAGE_ID, 'height': 261,
                         'panelIntervalMs': panel_interval_ms}
        self.plugin = subprocess.Popen(['node', str(HERE / 'helpers/relay_poll_plugin.cjs'), str(repo), json.dumps(plugin_config)],
                                       stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.cursor = None

    def start_server(self):
        self.server = subprocess.Popen([sys.executable, '-B', str(self.repo / 'tools/figma_control.py'), 'serve',
                                        '--workspace', str(self.root)], stdout=subprocess.PIPE, text=True)
        assert json.loads(self.server.stdout.readline())['serving'] is True

    def stop_server(self):
        self.server.send_signal(signal.SIGTERM)
        self.server.wait(10)

    def ask(self, **command):
        self.plugin.stdin.write(json.dumps(command) + '\n')
        self.plugin.stdin.flush()
        return json.loads(self.plugin.stdout.readline())

    def wait_live(self, timeout=30):
        started = time.time()
        while time.time() - started < timeout:
            if self.ask(cmd='stats')['relay_status'] == 'live':
                return time.time() - started
            time.sleep(.05)
        raise RuntimeError('plugin did not reach live relay status')

    def read(self, expected_height):
        request = self.control.enqueue(self.root, 'discovery', 'selection-info', FILE_KEY, PAGE_ID, self.revision, 30,
                                       viewer_options={'include_text': False})
        while request['state'] not in self.control.TERMINAL:
            time.sleep(.01)
            request = self.control.status(self.root, request['id'])
        readback = json.loads(Path(request['readback']).read_text()) if request.get('readback') else None
        return {'state': request['state'], 'height': (readback or {}).get('node', {}).get('height'),
                'expected_height': expected_height, 'claims': 1 if request.get('claim_id') else 0,
                'queue_ms': (request['claimed_at'] - request['created_at']) * 1000,
                'plugin_ms': (request['completed_at'] - request['claimed_at']) * 1000,
                'e2e_ms': (request['completed_at'] - request['created_at']) * 1000}

    def changes(self, timeout):
        value = self.control.change_request(self.root, FILE_KEY, PAGE_ID, cursor=self.cursor, timeout=timeout)
        self.cursor = value['cursor']
        return value

    def emit_and_wait(self, **command):
        received = {}
        def wait():
            value = self.changes(5)
            received.update(value=value, at=time.time())
        thread = threading.Thread(target=wait)
        thread.start()
        time.sleep(.05)  # the change query is now blocked on the journal condition
        emitted = self.ask(cmd='emit', **command)
        thread.join()
        return (received['at'] * 1000 - emitted['emitted_at']), received['value']

    def close(self):
        try:
            self.ask(cmd='stop')
        except Exception:
            self.plugin.kill()
        self.plugin.wait(5)
        if self.server.poll() is None:
            self.stop_server()


def run(repo, *, label, seed, reads, edits, idle_seconds, panel_interval_ms):
    rng = random.Random(seed)
    with tempfile.TemporaryDirectory() as directory:
        harness = Harness(repo, Path(directory), panel_interval_ms)
        try:
            harness.wait_live()
            harness.changes(0)

            harness.ask(cmd='reset')
            time.sleep(idle_seconds)
            idle = harness.ask(cmd='stats')

            harness.ask(cmd='reset')
            read_rows = []
            for _ in range(reads):
                time.sleep(rng.uniform(0, panel_interval_ms / 1000))
                read_rows.append(harness.read(261))
            read_stats = harness.ask(cmd='stats')

            change_ms, duplicate_events, seen = [], 0, set()
            for index in range(edits):
                time.sleep(rng.uniform(0, panel_interval_ms / 1000))
                latency, value = harness.emit_and_wait(offset=index)
                change_ms.append(latency)
                for event in value['events']:
                    duplicate_events += event['seq'] in seen
                    seen.add(event['seq'])

            # Reconnect: overflow the plugin feed while the server is down, then restart it.
            harness.stop_server()
            time.sleep(1.5)
            offline_status = harness.ask(cmd='stats')['relay_status']
            harness.ask(cmd='emit', count=300, offset=1000, height=320)
            restarted = time.time()
            harness.start_server()
            reconnect_s = harness.wait_live()
            recovered = harness.changes(5)
            while True:  # the plugin drains its feed in bounded batches; stop after a quiet window
                more = harness.changes(2.5)
                if not more['events'] and not more['gap']:
                    break
                recovered['events'] += more['events']
                recovered['gap'] = recovered['gap'] or more['gap']
            drained_s = time.time() - restarted
            recovered_seqs = [event['seq'] for event in recovered['events']]
            latest = harness.read(320)
            return {
                'label': label,
                'seed': seed, 'panel_interval_ms': panel_interval_ms,
                'idle': {'seconds': idle_seconds, 'requests': idle['counts'],
                         'poll_per_second': round(idle['counts'].get('poll', 0) / idle_seconds, 3),
                         'max_in_flight_polls': idle['max_in_flight_polls']},
                'reads': {'n': len(read_rows), 'all_ok': all(row['state'] == 'ok' and row['height'] == 261 for row in read_rows),
                          'claims_each': sorted({row['claims'] for row in read_rows}),
                          'queue_ms': summary([row['queue_ms'] for row in read_rows]),
                          'plugin_ms': summary([row['plugin_ms'] for row in read_rows]),
                          'e2e_ms': summary([row['e2e_ms'] for row in read_rows]),
                          'requests': read_stats['counts'], 'max_in_flight_polls': read_stats['max_in_flight_polls']},
                'changes': {'n': edits, 'delivery_ms': summary(change_ms), 'duplicate_events': duplicate_events},
                'reconnect': {'offline_status': offline_status, 'seconds_to_live': round(reconnect_s, 3),
                              'seconds_to_drain_feed': round(drained_s - 2.5, 3),
                              'gap': recovered['gap'], 'events_after_gap': len(recovered_seqs),
                              'duplicate_events': len(recovered_seqs) - len(set(recovered_seqs)),
                              'latest_read': {key: latest[key] for key in ('state', 'height', 'expected_height', 'claims')}},
            }
        finally:
            harness.close()


def desktop_serve(repo, root, out):
    """Run the checkout's real control server for Figma Desktop and log every plugin poll as JSONL."""
    sys.path.insert(0, str(repo / 'tools'))
    control = importlib.import_module('figma_control')
    original, lock = control.poll, threading.Lock()
    def counted(workspace_root, payload):
        started, value = time.time(), None
        try:
            value = original(workspace_root, payload)
            return value
        finally:
            row = {'at': round(started, 3), 'ms': round((time.time() - started) * 1000, 1),
                   'held': isinstance(payload, dict) and 'hold_id' in payload, 'claimed': bool(value and value.get('operation'))}
            with lock, out.open('a') as stream:
                stream.write(json.dumps(row) + '\n')
    control.poll = counted
    control.serve(root)


def desktop_reads(repo, args):
    """Seeded selection-info reads through the checkout's CLI against a running Figma Desktop plugin."""
    rng, rows = random.Random(args.seed), []
    for _ in range(args.reads):
        time.sleep(rng.uniform(0, 1))
        run_args = [sys.executable, '-B', str(repo / 'tools/figma_control.py'), 'run', '--workspace', str(args.workspace),
                    '--key', args.key, '--operation', 'selection-info', '--file-key', args.file_key,
                    '--page-id', args.page_id, '--expected-revision', args.expected_revision, '--timeout', '30']
        value = json.loads(subprocess.run(run_args, capture_output=True, text=True, check=True).stdout)
        readback = Path(value['readback']).read_bytes() if value.get('readback') else b''
        rows.append({'state': value['state'], 'readback_sha256': hashlib.sha256(readback).hexdigest(),
                     'queue_ms': (value['claimed_at'] - value['created_at']) * 1000,
                     'e2e_ms': (value['completed_at'] - value['created_at']) * 1000})
    return {'label': args.label, 'seed': args.seed, 'n': len(rows), 'states': sorted({row['state'] for row in rows}),
            'readback_sha256': sorted({row['readback_sha256'] for row in rows}),
            'queue_ms': summary([row['queue_ms'] for row in rows]), 'e2e_ms': summary([row['e2e_ms'] for row in rows])}


QUEUE_P50_BOUND_MS = 200  # regression bound: baseline 1s tick measured ~440-540 ms, held polls ~15-30 ms


def check(value):
    """Return failed relay invariants; queue p50 is the only bound the 1 s tick baseline is expected to miss."""
    reads, reconnect = value['reads'], value['reconnect']
    expected = {
        'reads succeed with the exact synthetic height': reads['all_ok'] and reads['claims_each'] == [1],
        f'queue p50 < {QUEUE_P50_BOUND_MS} ms (got {reads["queue_ms"]["median"]})': reads['queue_ms']['median'] < QUEUE_P50_BOUND_MS,
        'one plugin poll in flight': value['idle']['max_in_flight_polls'] == 1 and reads['max_in_flight_polls'] == 1,
        f'idle polls <= 1.05/s (got {value["idle"]["poll_per_second"]})': value['idle']['poll_per_second'] <= 1.05,
        'live changes are not duplicated': value['changes']['duplicate_events'] == 0,
        'reconnect reports the overflow gap once': bool(reconnect['gap']) and reconnect['duplicate_events'] == 0,
        'latest read after reconnect returns the new height': reconnect['latest_read']['state'] == 'ok' and reconnect['latest_read']['height'] == 320,
    }
    return [name for name, passed in expected.items() if not passed]


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--desktop', choices=('serve', 'reads'),
                        help='Figma Desktop A/B: serve logs polls to --out; reads drives seeded selection-info reads')
    parser.add_argument('--workspace', type=Path)
    parser.add_argument('--key')
    parser.add_argument('--file-key')
    parser.add_argument('--page-id')
    parser.add_argument('--expected-revision')
    parser.add_argument('--repo', type=Path, default=HERE.parent)
    parser.add_argument('--seed', type=int, default=20261202)
    parser.add_argument('--reads', type=int, default=30)
    parser.add_argument('--edits', type=int, default=20)
    parser.add_argument('--idle-seconds', type=float, default=10)
    parser.add_argument('--panel-interval-ms', type=int, default=1000)
    parser.add_argument('--label', help='commit or checkout name recorded in the result')
    parser.add_argument('--out', type=Path)
    parser.add_argument('--check', action='store_true', help='exit 1 when a relay invariant or the queue p50 bound fails')
    args = parser.parse_args()
    if args.desktop == 'serve':
        return desktop_serve(args.repo.resolve(), args.workspace, args.out)
    if args.desktop == 'reads':
        value = desktop_reads(args.repo.resolve(), args)
        text = json.dumps(value, indent=1, sort_keys=True)
        if args.out:
            args.out.write_text(text + '\n')
        return print(text)
    value = run(args.repo.resolve(), label=args.label, seed=args.seed, reads=args.reads, edits=args.edits,
                idle_seconds=args.idle_seconds, panel_interval_ms=args.panel_interval_ms)
    if args.check:
        value['failed_checks'] = check(value)
    text = json.dumps(value, indent=1, sort_keys=True)
    if args.out:
        args.out.write_text(text + '\n')
    print(text)
    if value.get('failed_checks'):
        raise AssertionError('relay check failed: ' + '; '.join(value['failed_checks']))


if __name__ == '__main__':
    main()
