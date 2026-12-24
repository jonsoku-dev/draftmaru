"""Verify CLI docs/skills match real parsers, dynamic_plan schemas, and JS read envelopes."""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / 'tools'
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import dynamic_plan


class CliDocsAndSchemaParityTests(unittest.TestCase):
    def _help_text(self, *cmd: str) -> str:
        proc = subprocess.run(
            [sys.executable, '-B', *cmd, '--help'],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, f'{cmd} --help failed: {proc.stderr}')
        return proc.stdout + proc.stderr

    def test_skill_md_uses_readback_not_stale_discovery_flag(self):
        skill = (ROOT / 'skills' / 'draftmaru' / 'SKILL.md').read_text(encoding='utf-8')
        self.assertNotIn('--discovery', skill)
        self.assertIn('figma_refactor.py plan --readback', skill)
        help_out = self._help_text('tools/figma_refactor.py', 'plan')
        for flag in ('--readback', '--file-key', '--page-id', '--out'):
            self.assertIn(flag, help_out)

    def test_documented_flags_exist_in_real_parsers(self):
        checks = {
            ('tools/figma_control.py', 'setup-status'): ('--workspace',),
            ('tools/figma_control.py', 'plan-run'): ('--workspace', '--kind', '--file-key', '--page-id', '--payload-json', '--payload-file', '--timeout', '--persist'),
            ('tools/figma_workspace.py', 'init'): ('--workspace', '--id-from', '--new-id', '--alias'),
            ('tools/figma_workspace.py', 'refresh'): ('--workspace', '--alias'),
            ('tools/figma_workspace.py', 'prepare'): ('--preview', '--replace-expected', '--input-record'),
            ('tools/figma_refactor.py', 'diagnose'): ('--readback',),
            ('tools/figma_refactor.py', 'verify'): ('--plan', '--readback'),
            ('tools/figma_refactor.py', 'verify-restore'): ('--baseline', '--readback', '--plan'),
            ('tools/prototype_journey.py', 'compile'): ('--input', '--start-flow-id', '--out'),
            ('tools/figma_live_accept.py', 'check-env'): ('--workspace', '--expect-alias', '--expect-port', '--expect-generation', '--expect-disconnected', '--wait-disconnected'),
            ('tools/figma_live_accept.py', 'verify-evidence'): ('--report', '--require-all'),
            ('tools/figma_live_accept.py', 'seal-round'): (),
            ('tools/figma_live_accept.py', 'summarize'): (),
            ('tools/design_ops.py', 'check'): ('FILE',),
            ('tools/design_ops.py', 'compile'): ('FILE', '--out'),
            ('tools/design_ops.py', 'run'): ('--workspace', '--file-key', '--page-id', '--out-dir', '--timeout', '--profile', '--dry-run'),
            ('tools/design_ops.py', 'look'): ('--node', '--outline', '--render', '--list', '--reconcile'),
            ('tools/design_ops.py', 'catalog'): ('--group',),
            ('tools/design_craft.py', 'theme'): ('--brand', '--script'),
            ('tools/design_craft.py', 'ops'): ('--brand', '--script', '--prefix'),
            ('tools/design_craft.py', 'check-contrast'): (),
            ('tools/design_kit.py', 'build'): ('--brand', '--script', '--prefix'),
            ('tools/design_patterns.py', 'build'): ('--brand', '--script', '--width', '--mode', '--content', '--prefix'),
            ('tools/design_preview.py',): ('--out', '--node', '--lint', '--profile', '--html-only'),
            ('tools/design_lint.py', 'lint'): ('--profile', '--theme', '--fix-out', '--ignore'),
            ('tools/plugin_startup.py',): ('--workspace', '--figma-access'),
            ('tools/device_review_studio.py', 'serve'): ('--workspace', '--report', '--port'),
            ('skills/draftmaru/scripts/trace_report.py',): ('--serve',),
            ('skills/python-modular-architecture/scripts/audit_python_architecture.py',): ('--root', '--max-lines', '--check', '--json'),
        }
        for cmd, flags in checks.items():
            with self.subTest(cmd=cmd):
                help_out = self._help_text(*cmd)
                for flag in flags:
                    self.assertIn(flag, help_out, f'Missing {flag} in {cmd} --help')

        with tempfile.TemporaryDirectory() as tmp:
            sample = Path(tmp) / 'clean.md'
            sample.write_text('# Clean sample\n', encoding='utf-8')
            proc = subprocess.run(
                [sys.executable, '-B', 'tools/publish_guard.py', 'files', str(sample)],
                cwd=ROOT,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_docs_reference_valid_commands_without_stale_dynamic_kinds(self):
        guide = (ROOT / 'docs' / 'guide.md').read_text(encoding='utf-8')
        self.assertIn('resolve-port-conflict', guide)
        self.assertIn('--expect-disconnected', guide)
        self.assertIn('--wait-disconnected', guide)
        self.assertIn('prepare --preview', guide)
        self.assertIn('publish_guard.py files', guide)
        self.assertNotRegex(guide, r'--kind\s+read-modes\b')
        self.assertNotRegex(guide, r'--kind\s+asset-export\b')

    def test_the_update_steps_by_hand_name_the_way_out_of_a_fixed_release(self):
        """Every version of the startup check fixes a GitHub install to the release that it installed."""
        lines = (ROOT / 'docs' / 'installation.md').read_text(encoding='utf-8').splitlines()
        row, = [line for line in lines if line.startswith('| A. GitHub marketplace | `codex plugin marketplace upgrade')]
        self.assertNotRegex(row, r'startup check of \d')
        self.assertIn('(#updates)', row)

    def test_dynamic_plan_payload_schema_contracts(self):
        self.assertEqual(
            dynamic_plan.ALLOWED_KINDS,
            frozenset({'fast-read', 'delta-read', 'selection-inspect', 'device-overlay', 'token-preview', 'design-ops', 'design-look'}),
        )
        dynamic_plan.validate_kind_payload('fast-read', {})
        dynamic_plan.validate_kind_payload('delta-read', {'nodeIds': ['1:2']})
        with self.assertRaisesRegex(ValueError, 'nodeIds'):
            dynamic_plan.validate_kind_payload('delta-read', {})
        with self.assertRaisesRegex(ValueError, 'nodeIds'):
            dynamic_plan.validate_kind_payload('delta-read', {'nodeIds': []})
        dynamic_plan.validate_kind_payload('token-preview', {'nodeId': '1:2'})
        dynamic_plan.validate_kind_payload('token-preview', {'allowActiveSelection': True})
        with self.assertRaisesRegex(ValueError, 'nodeId'):
            dynamic_plan.validate_kind_payload('token-preview', {})
        with self.assertRaisesRegex(ValueError, 'Unsupported dynamic plan kind'):
            dynamic_plan.validate_kind_payload('read-modes', {})
        with self.assertRaisesRegex(ValueError, 'disabled'):
            dynamic_plan.validate_kind_payload('asset-export', {})

    def test_js_fast_read_bridge_exports_expected_envelopes(self):
        script = r"""
const fastRead = require(process.argv[1]);
const overlay = require(process.argv[2]);
const node = {
  id: '1:2',
  name: 'Title',
  type: 'TEXT',
  visible: true,
  characters: 'Hello',
  x: 0, y: 0, width: 100, height: 24,
  absoluteBoundingBox: { x: 0, y: 0, width: 100, height: 24 },
  boundVariables: {},
  explicitVariableModes: {},
  resolvedVariableModes: {},
  getPluginData() { return ''; },
};
const page = {
  id: '0:1',
  name: 'Home',
  type: 'PAGE',
  children: [node],
  selection: [node],
  async loadAsync() {},
  findAll() { return [node]; },
  findOne(fn) { return fn(node) ? node : null; },
};
node.parent = page;
const figma = {
  fileKey: 'FILE_TEST',
  currentPage: page,
  variables: {
    async getLocalVariableCollectionsAsync() { return []; },
    async getLocalVariablesAsync() { return []; },
    async getVariableByIdAsync() { return null; },
    async getVariableCollectionByIdAsync() { return null; },
  },
  async getLocalTextStylesAsync() { return []; },
  async getLocalPaintStylesAsync() { return []; },
  async getLocalEffectStylesAsync() { return []; },
  async getLocalGridStylesAsync() { return []; },
  async getNodeByIdAsync(id) { return id === page.id ? page : (id === node.id ? node : null); },
};
(async () => {
  const full = await fastRead.readFastPage(figma, page);
  const delta = await fastRead.readFastDelta(figma, page, { nodeIds: ['1:2'] });
  const inspect = overlay.collectSelectionInspect(page);
  const modes = await overlay.readVariableModes(figma, page, '1:2');
  console.log(JSON.stringify({
    fullKeys: Object.keys(full).sort(),
    deltaKeys: Object.keys(delta).sort(),
    inspectKeys: Object.keys(inspect).sort(),
    modesKeys: Object.keys(modes).sort(),
  }));
})().catch(err => { console.error(err); process.exit(1); });
"""
        proc = subprocess.run(
            ['node', '-e', script,
             str(ROOT / 'figma-bridge' / 'native_fast_read.js'),
             str(ROOT / 'figma-bridge' / 'device_overlay.js')],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        data = json.loads(proc.stdout)
        self.assertIn('nodes', data['fullKeys'])
        self.assertIn('styles', data['fullKeys'])
        self.assertIn('variables', data['fullKeys'])
        self.assertIn('nodes', data['deltaKeys'])
        self.assertIn('nodeIds', data['deltaKeys'])
        self.assertIn('items', data['inspectKeys'])
        self.assertIn('count', data['inspectKeys'])
        self.assertIn('explicitVariableModes', data['modesKeys'])
        self.assertIn('resolvedVariableModes', data['modesKeys'])
        self.assertIn('nodeId', data['modesKeys'])


if __name__ == '__main__':
    unittest.main()
