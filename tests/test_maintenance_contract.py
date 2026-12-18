"""Prove lints detect real violations and verify records reflect actual execution."""
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools import maintenance


class MaintenanceContractTests(unittest.TestCase):
    def test_rejects_raw_json_decoders_under_direct_and_module_aliases(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root/'tools').mkdir()
            (root/maintenance.CONTRACT).write_text(json.dumps({
                'schema':'figma-flow-maintenance-v1',
                'graphDecoding':{'tools/read.py':['load_graph']},
            }))
            code = root/'tools/read.py'
            for imported, call in [('import json as wire','wire.loads(raw)'),
                                   ('from json import loads as unmarshal','unmarshal(raw)')]:
                code.write_text(f'{imported}\ndef load_graph(raw):\n    return {call}\n')
                findings = maintenance.graph_decode_findings(root)
                self.assertEqual(len(findings),1)
                self.assertEqual(findings[0]['line'],3)
                self.assertIn('Use graph_document',findings[0]['message'])
            code.write_text('from graph_document import decode_json\ndef load_graph(raw):\n    return decode_json(raw)\n')
            self.assertEqual(maintenance.graph_decode_findings(root),[])

    def test_record_retains_failed_step_and_refuses_output_reuse(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)/'repo'
            root.mkdir()
            (root/'tools').mkdir()
            (root/maintenance.CONTRACT).write_text(json.dumps({
                'schema':'figma-flow-maintenance-v1',
                'profiles':{'cli':[{'id':'probe','argv':['python3','-B','probe.py']}]},
            }))
            (root/'probe.py').write_text('print("observable result")\nraise SystemExit(2)\n')
            out=Path(temp)/'out'
            with patch.object(maintenance,'ROOT',root):
                self.assertEqual(maintenance.verify('cli',out),1)
                with self.assertRaises(FileExistsError):
                    maintenance.verify('cli',out)
            record=json.loads((out/'evidence.json').read_bytes())
            self.assertEqual(record['status'],'incomplete')
            self.assertEqual(record['steps'][0]['status'],'failed')
            self.assertEqual({p.name for p in out.iterdir()}, {'evidence.json'})
            self.assertEqual(record['steps'][0]['output']['sha256'], hashlib.sha256(b'observable result\n').hexdigest())

    def test_ci_and_maintainer_handoff_use_the_declared_evidence_profiles(self):
        from tools import delivery_config
        root = maintenance.ROOT
        output = delivery_config.templates(root)
        self.assertIn('tools/maintenance.py check', output[Path('.github/workflows/test.yml')])
        self.assertIn('tools/maintenance.py verify --profile release', output[Path('.github/workflows/test.yml')])
        self.assertIn('graph-properties', {s['id'] for s in maintenance.policy(root)['profiles']['release']})
        for page in ('CONTRIBUTING.md', 'skills/figma-flow/SKILL.md', '.github/pull_request_template.md'):
            self.assertIn('maintenance-verification.md', (root/page).read_text(), page)


    def test_audit_is_read_only_and_reports_rule_and_comment_locations(self):
        import subprocess
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root/'tools').mkdir()
            (root/maintenance.CONTRACT).write_text(json.dumps({
                'schema':'figma-flow-maintenance-v1','graphDecoding':{},
            }))
            (root/'AGENTS.md').write_text('# Project\n\n## Cleanup\n')
            (root/'tools/probe.py').write_text('# TODO: confirm ownership\nimport json\njson.loads("{}")\n')
            git_env = {**os.environ, 'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_CONFIG_NOSYSTEM': '1'}
            subprocess.run(['git','init','-q',root],check=True,env=git_env)
            subprocess.run(['git','-C',root,'add','AGENTS.md','tools'],check=True,env=git_env)
            before = maintenance.fingerprint(root)
            result=maintenance.audit(root)
            self.assertEqual(maintenance.fingerprint(root),before)
            self.assertIn({'path':'AGENTS.md','line':3,'heading':'Cleanup'},result['rules'])
            self.assertIn({'path':'tools/probe.py','line':1,'hint':'review-possible-workaround'},result['pythonComments'])
            self.assertIn({'path':'tools/probe.py','line':3,'graphFunctions':[]},result['rawDecoderCandidates'])

    def test_check_reuses_parsed_asts_across_ssot_scan_and_graph_decoding(self):
        import ast
        from tools import ssot_scan
        scoped_paths = frozenset(maintenance.policy(maintenance.ROOT)['graphDecoding'])
        parsed = {}
        self.assertEqual(ssot_scan.check(maintenance.ROOT, parsed=parsed, parsed_paths=scoped_paths), [])
        self.assertEqual(set(parsed), scoped_paths)
        expected = maintenance.graph_decode_findings(maintenance.ROOT, parsed=parsed)
        parsed_subset = {name: tree for name, tree in parsed.items() if name != 'skills/figma-flow/scripts/graph.py'}
        orig_parse = ast.parse
        reparsed = []
        def tracking_parse(source, filename='<unknown>', *args, **kwargs):
            reparsed.append(filename)
            return orig_parse(source, filename=filename, *args, **kwargs)
        with patch('ast.parse', side_effect=tracking_parse):
            actual = maintenance.graph_decode_findings(maintenance.ROOT, parsed=parsed_subset)
        self.assertEqual(actual, expected)
        self.assertEqual(reparsed, ['skills/figma-flow/scripts/graph.py'])
        reparsed.clear()
        with patch('ast.parse', side_effect=tracking_parse):
            self.assertEqual(maintenance.graph_decode_findings(maintenance.ROOT, parsed=parsed), expected)
        self.assertEqual(reparsed, [])

    def test_graph_decode_findings_checks_conditional_and_local_imports_only_in_scope(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'tools').mkdir()
            (root / maintenance.CONTRACT).write_text(json.dumps({
                'schema': 'figma-flow-maintenance-v1',
                'graphDecoding': {'tools/read.py': ['load_graph']},
            }))
            code = root / 'tools/read.py'
            code.write_text('if True:\n    import json as wire\ndef load_graph(raw):\n    return wire.loads(raw)\n')
            self.assertEqual([f['line'] for f in maintenance.graph_decode_findings(root)], [4])
            code.write_text('def load_graph(raw):\n    from json import loads as unmarshal\n    return unmarshal(raw)\n')
            self.assertEqual([f['line'] for f in maintenance.graph_decode_findings(root)], [3])
            code.write_text('def other():\n    import json as wire\n    return wire\ndef load_graph(wire):\n    return wire.loads("{}")\n')
            self.assertEqual(maintenance.graph_decode_findings(root), [])


if __name__ == '__main__':
    unittest.main()
