import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import design_evidence
import figma_control as control
import figma_workspace as workspace
import native_edit


class PrototypeRecovery(unittest.TestCase):
    def test_checked_history_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            directory = control.state_dir(root)
            edge = dict(action='BACK', source='1:3', frame='1:2', target=None, before=[])
            flow = dict(key='demo', label='Demo', frames=['1:2'], start='1:2', actions=[edge])
            plan = dict(schema=native_edit.PLAN_SCHEMA, file_key='demo', page_id='1:1', prototype_flow=flow)
            original = root / 'original.json'
            workspace.atomic(original, workspace.encode(plan))
            pin = workspace.digest(original.read_bytes())
            row = dict(key='old', kind='native-edit', fileKey='demo', pageId='1:1',
                       generator_args=['--plan', str(original)], input_pins={'--plan':pin})
            ids = [str(i)*32 for i in range(3)]
            observed = [dict(trigger=dict(type='ON_CLICK'), actions=[dict(type='BACK')])]
            for i, oid in enumerate(ids):
                mode, state = ('apply','error') if i == 1 else ('read','ok')
                data = dict(fileKey='demo', pageId='1:1')
                payload = dict(id=oid, claim_id='9'*32, session_id='signed-session',
                               file_key='demo', page_id='1:1', revision='c'*64)
                if mode == 'apply':
                    data.update(status='failed', error='Reaction getter differs')
                    payload['error'] = data['error']
                else:
                    data.update(native_edit=dict(plan_sha256=pin, operation='read', applied=False),
                                prototype_flow=dict(actions=[dict(source='1:3', reactions=observed if i else [])]))
                path = directory / 'readbacks' / (oid+'.json')
                raw = json.dumps(data)
                workspace.atomic(path, raw.encode())
                digest = workspace.digest(json.dumps(dict(payload, status=state, readback_json=raw),
                                                     sort_keys=True, separators=(',',':')).encode())
                control.save(directory, dict(payload, key='old', operation=mode, state=state, readback=str(path),
                                             phase_events=[dict(phase='native-started')], result_payload_sha256=digest,
                                             created_at=i*2, completed_at=i*2+1))
            flow['recovery'] = dict(zip(('before','failed','after'),ids))
            with patch.object(workspace, 'current', return_value=dict(tasks=[row])):
                native_edit.validate_plan(plan)
                self.assertEqual(design_evidence.recovery_reactions(root, plan), observed)
                for change in (dict(before=ids[2]), dict(failed=ids[0]), dict(after=ids[0])):
                    with patch.dict(flow['recovery'], change), self.assertRaises(ValueError):
                        design_evidence.recovery_reactions(root, plan)
                with patch.dict(edge, source='1:4'), self.assertRaises(ValueError):
                    design_evidence.recovery_reactions(root, plan)
                with patch.dict(flow, recovery={'observed': observed}), self.assertRaises(ValueError):
                    native_edit.validate_plan(plan)
                workspace.atomic(path, b'{}')
                with self.assertRaisesRegex(ValueError, 'modified readback'):
                    design_evidence.recovery_reactions(root, plan)
