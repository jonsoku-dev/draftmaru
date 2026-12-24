"""Scanner for hardcoded values that bypass their SSoT, its ratchet baseline, and the SSoT owners."""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import tempfile
import textwrap
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))

import ssot_scan  # noqa: E402
import local_endpoint  # noqa: E402
import relay_limits  # noqa: E402
import figma_control as control  # noqa: E402

CONFIG = {
    'schema': ssot_scan.CONFIG_SCHEMA,
    'baseline': 'tools/ssot-baseline.json',
    'scope': {'python': ['tools/*.py'], 'javascript': ['bridge/*.js'], 'exclude': ['tools/skip_*.py']},
    'rules': {
        'loopback-literal': {'owners': ['tools/endpoint_owner.py'], 'message': 'loopback'},
        'port-literal': {'owners': ['tools/endpoint_owner.py'], 'message': 'port'},
        'network-timeout-literal': {'owners': [], 'message': 'timeout'},
        'control-route-literal': {'owners': ['tools/endpoint_owner.py'], 'message': 'route'},
        'private-atomic-writer': {'owners': [], 'message': 'writer'},
        'vocabulary-literal': {'owners': [], 'message': 'vocabulary', 'vocabularies': [
            {'id': 'steps', 'owner': 'tools/steps.py', 'symbol': 'STEPS', 'field': 'action', 'ignoreValues': ['ready']}]},
        'timer-literal': {'owners': [], 'message': 'timer'},
        'inline-limit': {'owners': [], 'minimum': 1000, 'message': 'limit'},
        'schema-id-spread': {'owners': [], 'pattern': 'figma-flow-[a-z0-9]+(?:-[a-z0-9]+)*-v[0-9]+',
                             'maxFiles': 1, 'message': 'schema'},
    },
    'allow': [{'rule': 'inline-limit', 'path': 'tools/client.py', 'key': '4096', 'reason': 'reviewed fixture'}],
}

CLIENT = '''
"""Talks to http://localhost:1234 in prose only (docstring is ignored)."""
import http.client
import os
import argparse

SCHEMA = 'figma-flow-fixture-v1'


def call(port, timeout=2.5):
    connection = http.client.HTTPConnection('127.0.0.1', port, timeout=3)
    connection.request('POST', '/control/readiness', b'{}', {'Host': f'localhost:{port}'})
    raw = connection.getresponse().read(65537)
    if len(raw) > 65536 or len(raw) > 4096 or ord('a') >= 0xD800:
        raise ValueError('too large')
    return 'enable-control'


def write(path, raw):
    fd = os.open(path, os.O_CREAT, 0o600)
    os.replace(path, path)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--port', type=int, default=49185)
    return 'python3 tool.py enable --port 43180', 'ready'
'''

OWNER = '''
BIND_HOST = '127.0.0.1'
DRAFT_PORT = 49185
ROUTE = '/control/readiness'
'''

STEPS = '''
STEPS = (
    {'action': 'init-workspace'},
    {'action': 'enable-control'},
    {'action': 'ready'},
)
CONSUMER = 'figma-flow-fixture-v1'
'''

BRIDGE = r'''
// Comments never count: http://localhost:9999 setTimeout(x, 5000) 'figma-flow-fixture-v1'
/* block: '127.0.0.1' */
const ORIGIN = /^http:\/\/localhost:\d+\/$/;
const ratio = total / count / 2;
function f(value, code) {
  if (value.length > 2000) throw Error('limit');
  if (code >= 0xd800 && code < 2048) return 1;
  setTimeout(() => resolve(), 0);
  const timer = setTimeout(() => reject(Error('late')), 15000);
  setTimeout(() => done(), POLICY.timeoutsMs.plugin);
  return fetch('http://localhost:45000' + '/control/poll', {schema: 'figma-flow-fixture-v1'});
}
const template = `${a / b} is not a regex`;
'''


class Fixture:
    def __init__(self, test: unittest.TestCase):
        temp = tempfile.TemporaryDirectory()
        test.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.write('tools/ssot-scan.json', json.dumps(CONFIG))
        self.write('tools/client.py', CLIENT)
        self.write('tools/endpoint_owner.py', OWNER)
        self.write('tools/steps.py', STEPS)
        self.write('tools/skip_me.py', "HOST = 'localhost'\n")
        self.write('bridge/transport.js', BRIDGE)

    def write(self, name: str, text: str):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(text), encoding='utf-8')

    def keys(self, rule: str, path: str | None = None):
        return sorted(f.key for f in ssot_scan.scan(self.root) if f.rule == rule and (path is None or f.path == path))


class DetectorTests(unittest.TestCase):
    def setUp(self):
        self.fx = Fixture(self)

class RatchetTests(unittest.TestCase):
    def setUp(self):
        self.fx = Fixture(self)

class RepositoryTests(unittest.TestCase):
    def test_endpoint_policy_rejects_partial_or_privileged_values(self):
        policy = json.loads((ROOT / 'library/figma-profile/policy.json').read_bytes())
        for mutate in (lambda e: e['timeoutsMs'].pop('probe'),
                       lambda e: e['defaultPorts'].update(control=80),
                       lambda e: e.update(bindHost='example.com'),
                       lambda e: e['timeoutsMs'].update(request=0)):
            broken = json.loads(json.dumps(policy))
            mutate(broken['controlEndpoint'])
            with self.assertRaises(ValueError):
                relay_limits.control_endpoint(broken)

    def test_setup_steps_are_table_driven_and_ordered(self):
        self.assertEqual(control.SETUP_STEPS[0]['action'], 'init-workspace')
        self.assertEqual(control.SETUP_STEPS[-1]['action'], 'ready')
        facts = {'workspace': '/w', 'workspace_initialized': True, 'control_enabled': False}
        step = control.next_setup_step(facts)
        self.assertEqual(step['next_action'], 'enable-control')
        self.assertIn(f"--port {local_endpoint.DEFAULT_PORTS['control']}", step['next_command'])
        done = {'workspace_initialized': True, 'control_enabled': True, 'manifest_synced': True,
                'server_running': True, 'plugin_connected': True, 'uncertain_operations': 0,
                'profile_confirmed': True}
        self.assertEqual(control.next_setup_step(done)['next_action'], 'ready')
        self.assertIsNone(control.next_setup_step(done)['next_command'])
        self.assertEqual(control.next_setup_step({**done, 'uncertain_operations': 2})['next_action'],
                         'reconcile-uncertain')

if __name__ == '__main__':
    unittest.main()
