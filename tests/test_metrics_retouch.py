"""Quality evidence is derived from the accepted native result, not from edit activity."""
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import figma_control as control
import figma_workspace as workspace


@unittest.skipUnless(os.name == 'posix', 'Private workspaces require POSIX')
class RetouchReceiptTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name) / 'workspace'
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from metrics_hub_cleanup import register_metrics_hub_cleanup
        register_metrics_hub_cleanup(self, self.root)
        assigned = Path(directory.name) / 'assigned.json'
        assigned.write_text('{"id":"12345"}')
        workspace.init(self.root, assigned)
        plan = Path(directory.name) / 'edit.json'
        plan.write_text(json.dumps({
            'schema': 'figma-flow-native-edit-plan-v1', 'file_key': 'fixturefile', 'page_id': '12:1',
            'edits': [{'node_id': '3:4', 'field': 'paddingLeft', 'before': 12, 'after': 20}],
        }))
        prepared = workspace.prepare(self.root, 'retouch', 'Apply fixture', 'native-edit', ['--plan', str(plan)])
        control.enable(self.root, 49198)
        control.enqueue(self.root, 'retouch', 'apply', 'fixturefile', '12:1', prepared['revision'], 120)
        claim = control.poll(self.root, {'session_id': 'plugin-session-1', 'file_key': 'fixturefile',
                                        'page_id': '12:1', 'runtime': workspace.current(self.root)['runtime']})['operation']
        self.payload = {key: claim[key] for key in ('id', 'claim_id', 'session_id', 'file_key', 'page_id', 'revision')}

    def accept(self, readback, *, state='ok', repeat=False, operations=True):
        body = {**self.payload, 'status': state}
        if readback is not None:
            body['readback_json'] = json.dumps(readback)
        hub = Mock()
        hub.source_enabled.side_effect = lambda source: source == 'quality' or operations
        with patch.object(control, 'get_metrics_hub', return_value=hub):
            self.assertTrue(control.result(self.root, body)['accepted'])
            if repeat:
                self.assertTrue(control.result(self.root, body)['accepted'])
        return [item.args for item in hub.emit_local_event.call_args_list]

    @staticmethod
    def web(*screens):
        return {'schema': 'figma-flow-web-screen-discovery-v1', 'fileKey': 'fixturefile', 'pageId': '12:1',
                'native_edit': {'applied': True, 'operation': 'apply'},
                'web_design': {'schema': 'figma-flow-web-design-receipt-v1', 'screens': list(screens)}}

    def test_accepted_partial_receipt_is_classified_once_without_private_fields(self):
        screen = {'frame_id': '3:4', 'coverage': {'complete': False, 'last_text': {'status': 'missing'}},
                  'unsupported': [{'label': 'Unsupported SVG pattern with personal document text'}],
                  'fallbacks': [{'label': 'private layer name'}]}
        signal = self.accept(self.web(screen, screen), repeat=True, operations=False)
        self.assertIn(('figma_flow_retouch_checks_total', {'operation': 'apply', 'outcome': 'needs-retouch'}),
                      signal, 'accepted partial web results must produce one local retouch check')
        self.assertEqual(len(signal), 5)
        self.assertEqual({labels['reason'] for name, labels in signal if name.endswith('_issues_total')},
                         {'web-bottom-missing', 'web-partial-coverage', 'web-svg-omission', 'web-visual-fallback'})
        self.assertNotIn('private', json.dumps(signal))
        self.assertNotIn('3:4', json.dumps(signal))

    def test_complete_verified_coverage_is_measured_without_assuming_edit_intent(self):
        screen = {'coverage': {'complete': True, 'last_text': {'status': 'verified'}}}
        signal = self.accept(self.web(screen))
        self.assertEqual(signal, [('figma_flow_retouch_checks_total', {'operation': 'apply', 'outcome': 'verified'})])

    def test_accepted_result_without_quality_evidence_is_unknown(self):
        signal = self.accept({'actual': 'No web proof in this result'})
        self.assertEqual(signal, [('figma_flow_retouch_checks_total', {'operation': 'apply', 'outcome': 'unknown'})])

    def test_unconfirmed_execution_is_unknown_and_an_investigation_candidate(self):
        signal = self.accept(None, state='error')
        self.assertEqual(signal, [
            ('figma_flow_retouch_checks_total', {'operation': 'apply', 'outcome': 'unknown'}),
            ('figma_flow_retouch_issues_total', {'operation': 'apply', 'reason': 'native-unconfirmed', 'stage': 'native'}),
        ])
