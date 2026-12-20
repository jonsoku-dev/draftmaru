"""Tests for Prototype-to-Journey compiler and multi-platform spec export."""
from __future__ import annotations

import sys
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))

import device_farm
import prototype_journey
import schema_ids


class PrototypeJourneyTest(unittest.TestCase):
    def test_compile_cyclic_prototype_and_export_platform_matrix(self):
        figma_doc = {
            'flowStartingPoints': [{'nodeId': '10:1', 'name': 'Onboarding'}],
            'roots': [
                {
                    'id': '10:1',
                    'type': 'FRAME',
                    'name': 'WelcomeScreen',
                    'children': [
                        {
                            'id': '10:2',
                            'type': 'TEXT',
                            'characters': '시작하기',
                            'semanticKey': 'cta.start',
                            'reactions': [
                                {
                                    'trigger': {'type': 'ON_CLICK'},
                                    'action': {'type': 'NODE', 'navigation': 'NAVIGATE', 'destinationId': '20:1'},
                                }
                            ],
                        }
                    ],
                },
                {
                    'id': '20:1',
                    'type': 'FRAME',
                    'name': 'SignupScreen',
                    'children': [
                        {
                            'id': '20:2',
                            'type': 'TEXT',
                            'characters': '뒤로가기',
                            'semanticKey': 'nav.back',
                            'reactions': [
                                {
                                    'trigger': {'type': 'ON_CLICK'},
                                    'action': {'type': 'NODE', 'navigation': 'BACK'},
                                },
                                {
                                    'trigger': {'type': 'ON_DRAG'},
                                    'action': {'type': 'NODE', 'navigation': 'NAVIGATE', 'destinationId': '30:1'},
                                },
                            ],
                        }
                    ],
                },
                {
                    'id': '30:1',
                    'type': 'FRAME',
                    'name': 'DoneScreen',
                    'children': [
                        {
                            'id': '30:2',
                            'type': 'TEXT',
                            'characters': '약관 보기',
                            'reactions': [
                                {
                                    'trigger': {'type': 'ON_CLICK'},
                                    'action': {'type': 'URL', 'url': 'https://example.invalid/terms'},
                                },
                                {
                                    'trigger': {'type': 'ON_CLICK'},
                                    'action': {'type': 'NODE', 'navigation': 'NAVIGATE', 'destinationId': '10:1'},
                                },
                            ],
                        }
                    ],
                },
            ],
        }
        journey = prototype_journey.compile_journey(figma_doc)
        self.assertEqual(journey['schema'], schema_ids.ID['prototypeJourney'])
        self.assertEqual(journey['flow_id'], '10:1')
        self.assertEqual(journey['screen_count'], 3)
        self.assertEqual(journey['skipped_cycles'], 2)
        actions = [step['action'] for step in journey['steps']]
        self.assertEqual(actions, ['launch', 'tap', 'back', 'swipe', 'open_url', 'tap'])
        self.assertEqual(journey['steps'][1]['target'], {'id': 'cta.start'})
        self.assertEqual(journey['steps'][1]['figma_frame_id'], '20:1')

        manifest = prototype_journey.export_platform_spec(
            journey,
            platform='android',
            target_id='pixel-8',
            device='emulator-5554',
            app={'package': 'com.example.app', 'activity': '.MainActivity'},
            agent_port=45123,
        )
        plan = device_farm.plan_matrix(manifest)
        self.assertEqual(plan['run_count'], 1)
        self.assertEqual(len(plan['steps']), 6)

    def test_flat_nodes_envelope_rejection_export_cli_and_preflight(self):
        import json
        import tempfile
        flat_doc = {
            'schema': 'figma-flow-native-fast-read-v2',
            'pageId': '0:1',
            'flowStartingPoints': [],
            'nodes': [
                {'id': '0:1', 'type': 'PAGE', 'name': 'Main'},
                {'id': '10:1', 'parentId': '0:1', 'type': 'FRAME', 'name': 'HomeScreen'},
                {
                    'id': '10:2', 'parentId': '10:1', 'type': 'TEXT', 'characters': 'Next',
                    'reactions': [{'trigger': {'type': 'ON_CLICK'}, 'action': {'type': 'NODE', 'navigation': 'NAVIGATE', 'destinationId': '20:1'}}],
                },
                {'id': '20:1', 'parentId': '0:1', 'type': 'FRAME', 'name': 'DetailScreen'},
                {'id': '20:2', 'parentId': '20:1', 'type': 'TEXT', 'characters': 'Done'},
            ],
        }
        # M4 outer CLI control envelope rejection
        envelope = {'plan_id': 'a' * 32, 'state': 'ok', 'result': flat_doc}
        with self.assertRaisesRegex(ValueError, r'\.readback|\.result'):
            prototype_journey.compile_journey(envelope)

        # Flat nodes list reconstructed via parentId & PAGE child root frames
        journey = prototype_journey.compile_journey(flat_doc)
        self.assertEqual(journey['flow_id'], '10:1')
        self.assertEqual(journey['screen_count'], 2)
        self.assertEqual([s['action'] for s in journey['steps']], ['launch', 'tap'])
        self.assertEqual(journey['steps'][1]['figma_frame_id'], '20:1')

        with tempfile.TemporaryDirectory() as td:
            doc_path = Path(td) / 'doc.json'
            journey_path = Path(td) / 'journey.json'
            manifest_path = Path(td) / 'matrix.json'
            doc_path.write_text(json.dumps(flat_doc), encoding='utf-8')
            journey_path.write_text(json.dumps(journey), encoding='utf-8')
            code = prototype_journey.main([
                'export-spec',
                '--journey', str(journey_path),
                '--platform', 'web',
                '--target-id', 'web-main',
                '--device', 'chromium',
                '--app-url', 'https://example.invalid/app',
                '--port', '9222',
                '--out', str(manifest_path),
            ])
            self.assertEqual(code, 0)
            manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
            self.assertEqual(manifest['targets'][0]['app']['url'], 'https://example.invalid/app')
            self.assertEqual(manifest['targets'][0]['cdp_port'], 9222)

            pf_res = prototype_journey.preflight_journey(flat_doc, manifest=manifest)
            self.assertTrue(pf_res['ok'])
            self.assertEqual(pf_res['reaction_count'], 1)
            self.assertEqual(pf_res['baseline_frames_present'], True)
            self.assertEqual(len(pf_res['approval_sha256']), 64)
            self.assertEqual(
                prototype_journey.main(['preflight', '--input', str(doc_path), '--manifest', str(manifest_path)]),
                0,
            )


if __name__ == '__main__':
    unittest.main()
