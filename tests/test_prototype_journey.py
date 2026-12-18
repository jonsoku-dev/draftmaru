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


if __name__ == '__main__':
    unittest.main()
