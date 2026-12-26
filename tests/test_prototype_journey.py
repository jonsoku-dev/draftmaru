"""Tests for Prototype-to-Journey compiler and multi-platform spec export."""
from __future__ import annotations

from contextlib import redirect_stderr, redirect_stdout
import io
import json
import sys
from pathlib import Path
import tempfile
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
        # A step that starts on another screen than the last one ended on is reached again from the start.
        self.assertEqual(actions, ['launch', 'tap', 'back', 'launch', 'tap', 'swipe', 'open_url', 'launch', 'tap', 'swipe', 'tap'])
        self.assertEqual(journey['steps'][1]['target'], {'text': '시작하기'})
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
        self.assertEqual(len(plan['steps']), 11)

    def test_flat_nodes_envelope_rejection_export_cli_and_preflight(self):
        flat_doc = {
            'schema': 'draftmaru-native-fast-read-v2',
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
        # Outer CLI control envelope rejection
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


def _link(to=None, trigger='ON_CLICK', **action):
    return {'trigger': {'type': trigger}, 'action': {'type': 'NODE', 'navigation': 'NAVIGATE', 'destinationId': to, **action} if to else action}


def _screen(name, /, *reactions, **node):
    return {'id': name, 'type': 'FRAME', 'name': name, 'children': [{'id': name + ':cta', 'name': 'Next', 'reactions': list(reactions), **node}]}


class PrototypeShapes(unittest.TestCase):
    def steps(self, *roots, **options):
        return prototype_journey.compile_journey({'roots': list(roots)}, **options)['steps']

    def test_each_reaction_becomes_the_matching_action(self):
        # The Plugin API gives BACK and CLOSE as the action type, without a navigation value.
        for reaction, action, target in (
                (_link(type='BACK'), 'back', 'b'), (_link(type='CLOSE'), 'back', 'b'), (_link(type='URL', url='https://example.invalid/a'), 'open_url', 'c'),
                (_link('b', 'MOUSE_DOWN'), 'long_press', 'b'), (_link('b', 'AFTER_TIMEOUT'), 'wait_idle', 'b'), (_link('b', 'ON_DRAG'), 'swipe', 'b'),
                ({'actions': [{'type': 'CONDITIONAL'}]}, 'tap', 'c')):
            with self.subTest(reaction=reaction):
                step = self.steps(_screen('b', _link('c')), _screen('c', reaction))[2]
                self.assertEqual((step['action'], step['target_screen_id']), (action, target))
                self.assertEqual('branch_note' in step, reaction.get('actions') is not None)

    def test_the_way_back_skips_what_the_app_closed(self):
        overlay, swap, back, close = lambda to: _link(to, navigation='OVERLAY'), lambda to: _link(to, navigation='SWAP'), _link(type='BACK'), _link(type='CLOSE')
        for name, screens, target in (
                ('a swapped overlay', [_screen('home', overlay('menu')), _screen('menu', swap('more')), _screen('more', close)], 'home'),
                ('a screen opened from an overlay', [_screen('home', _link('list')), _screen('list', overlay('menu')), _screen('menu', _link('detail')), _screen('detail', back)], 'list'),
                ('a screen opened from two overlays', [_screen('home', overlay('menu')), _screen('menu', overlay('more')), _screen('more', _link('detail')), _screen('detail', back)], 'home'),
                ('a swapped screen', [_screen('splash', _link('login')), _screen('login', swap('home')), _screen('home', back)], 'splash'),
                ('a swapped first screen', [_screen('splash', swap('home')), _screen('home', back)], 'home'),
                ('an open overlay', [_screen('home', overlay('menu')), _screen('menu', close)], 'home')):
            with self.subTest(name):
                last = self.steps(*screens)[-1]
                self.assertEqual((last['action'], last['target_screen_id']), ('back', target))
        # After an overlay leads to the screen under it, the app is on that screen and needs no new start.
        steps = self.steps(_screen('home', overlay('menu')), _screen('menu', _link('home'), overlay('more')), _screen('more'))
        self.assertEqual([(step['action'], step['target_screen_id'], 'replay_of' in step) for step in steps],
                         [('launch', 'home', False), ('tap', 'menu', False), ('tap', 'home', False), ('launch', 'home', True), ('tap', 'menu', True), ('tap', 'more', False)])

    def test_reactions_that_cannot_be_followed_are_left_out(self):
        steps = self.steps(_screen('a', 'broken', _link('b', 'ON_HOVER'), {'action': 'x'}, _link('b'), _link('b'), _link('gone')), _screen('b'))
        self.assertEqual([step['target_screen_id'] for step in steps], ['a', 'b', 'a', 'gone'])
        self.assertEqual(steps[3]['checks']['expect_text'], [])
        self.assertEqual(len(self.steps(_screen('a', _link('b'), _link('c')), _screen('b'), _screen('c'), max_steps=2)), 2)

    def test_a_link_after_a_variable_change_or_in_a_condition_is_followed(self):
        change, link = {'type': 'SET_VARIABLE', 'variableId': 'v'}, _link('b')['action']
        condition = {'type': 'CONDITIONAL', 'conditionalBlocks': [{'condition': {}, 'actions': [change, link]}, {'actions': [_link('c')['action']]}]}
        for actions, branch in (([change, link], False), (['broken', link], False), ([condition], True), ([change, condition], True),
                                ([{'type': 'CONDITIONAL', 'conditionalBlocks': [{'actions': [change]}]}, link], False)):
            # The Plugin API may repeat the first action in the older field.
            for reaction in ({'actions': actions}, {'action': actions[0], 'actions': actions}):
                with self.subTest(reaction=reaction):
                    steps = self.steps(_screen('a', reaction), _screen('b', _link(type='URL', url='https://example.invalid/b')), _screen('c'))
                    self.assertEqual([(step['action'], step['target_screen_id']) for step in steps], [('launch', 'a'), ('tap', 'b'), ('open_url', 'b')])
                    self.assertEqual('branch_note' in steps[1], branch)

    def test_every_step_starts_on_the_screen_that_the_app_shows(self):
        back = _link(type='BACK')
        for roots in ([_screen('a', _link('b'), _link('c')), _screen('b', _link('d')), _screen('c', _link('d')), _screen('d', back, _link('a'))],
                      [_screen('a', _link(type='URL', url='https://example.invalid/a'), _link('b')), _screen('b')],
                      [_screen('a', _link('b'), {'actions': [{'type': 'SET_VARIABLE'}]}), _screen('b', _link('a'))]):
            steps, history = self.steps(*roots), []
            for step in steps:
                if step['action'] == 'launch':
                    history = ['a']
                    continue
                self.assertEqual(step['source_screen_id'], history[-1])
                if step['action'] == 'back':
                    history.pop()
                    self.assertEqual(step['target_screen_id'], history[-1])
                elif step['action'] == 'open_url':
                    history = [None]
                elif step['target_screen_id'] != history[-1]:
                    history.append(step['target_screen_id'])
            self.assertEqual([step['step_id'] for step in steps], [f'step-{index}' for index in range(len(steps))])
        journey = prototype_journey.compile_journey({'roots': [_screen('a', _link('b'), _link('c')), _screen('b'), _screen('c')]})
        self.assertEqual((journey['step_count'], prototype_journey.preflight_journey(journey)['reaction_count']), (4, 2))
        # A step that cannot be reached within the limit is left out together with its way there.
        self.assertEqual(len(self.steps(_screen('a', _link('b'), _link('c')), _screen('b'), _screen('c'), max_steps=3)), 2)

    def test_a_variant_change_stays_on_the_screen_that_holds_the_instance(self):
        menu = {'id': 'menu', 'type': 'INSTANCE', 'name': 'Menu', 'reactions': [_link('open', navigation='CHANGE_TO')]}
        opened = {'id': 'open', 'type': 'COMPONENT', 'name': 'State=Open', 'reactions': [_link('closed', navigation='CHANGE_TO')],
                  'children': [{'id': 'item', 'characters': 'Details', 'reactions': [_link('b')]}, {'id': 'leave', 'characters': 'Leave', 'reactions': [_link(type='BACK')]}]}
        closed = {'id': 'closed', 'type': 'COMPONENT', 'name': 'State=Closed', 'reactions': menu['reactions']}
        variants = {'id': 'set', 'type': 'COMPONENT_SET', 'name': 'Menu', 'children': [closed, opened]}
        screen = _screen('a', _link('b'))
        screen['children'].insert(0, menu)
        for kit in ([variants], [{'id': 'kit', 'type': 'FRAME', 'name': 'Components', 'children': [variants]}]):
            with self.subTest(kit=kit[0]['id']):
                journey = prototype_journey.compile_journey({'roots': [_screen('home', _link('a')), screen, _screen('b'), *kit]})
                self.assertEqual(journey['screen_count'], 3)
                self.assertEqual({step['figma_frame_id'] for step in journey['steps']}, {'home', 'a', 'b'})
                new = [(step['source_screen_id'], step.get('target', {}).get('text'), step['target_screen_id'])
                       for step in journey['steps'] if 'replay_of' not in step]
                self.assertEqual(new, [('home', None, 'home'), ('home', 'Next', 'a'), ('a', 'Menu', 'a'), ('a', 'Next', 'b'),
                                       ('a', 'Menu', 'a'), ('a', 'Details', 'b'), ('a', None, 'home'), ('a', 'Menu', 'a')])
                # The layers of a variant exist only after the step that opens it.
                before = [journey['steps'][index - 1].get('target') for index, step in enumerate(journey['steps']) if step.get('target') == {'text': 'Details'}]
                self.assertEqual(before, [{'text': 'Menu'}])

    def test_a_changed_variant_is_found_by_its_own_text(self):
        inner = {'id': 'inner', 'type': 'FRAME', 'reactions': [_link('on', navigation='CHANGE_TO')], 'children': [{'id': 't', 'type': 'TEXT', 'characters': 'Off'}]}
        for name, text, back in (('Toggle', 'On', {'text': 'On'}), ('id:toggle', 'On', {'id': 'toggle'}), ('Toggle', '', {'text': 'Off'})):
            on = {'id': 'on', 'type': 'COMPONENT', 'name': 'State=On', 'reactions': [_link('off', navigation='CHANGE_TO')], 'children': [{'id': 'v', 'type': 'TEXT', 'characters': text}]}
            screen = {'id': 'a', 'type': 'FRAME', 'name': 'a', 'children': [{'id': 'i', 'type': 'INSTANCE', 'name': name, 'children': [inner]}]}
            with self.subTest(name=name, text=text):
                steps = self.steps(screen, {'id': 'set', 'type': 'COMPONENT_SET', 'name': 'Toggle', 'children': [{'id': 'off', 'type': 'COMPONENT', 'name': 'State=Off'}, on]})
                self.assertEqual([step.get('target') for step in steps], [None, {'text': 'Off'}, back])

    def test_selector_uses_what_the_layer_offers(self):
        for node, selector in (({'testID': 'pay'}, {'id': 'pay'}), ({'text': ' Pay '}, {'text': 'Pay'}), ({}, {'text': 'Next'}), ({'name': ''}, {'id': 'a:cta'})):
            with self.subTest(node=node):
                self.assertEqual(self.steps(_screen('a', _link('b'), **node))[1]['target'], selector)

    def test_a_button_is_found_by_what_the_app_shows(self):
        label = {'id': 'l', 'type': 'TEXT', 'characters': 'Buy now'}
        hidden = {'id': 'h', 'type': 'TEXT', 'characters': 'Old label', 'visible': False}
        for node, selector in (({'name': 'Button/Primary', 'children': [hidden, label]}, {'text': 'Buy now'}), ({'name': 'id:buy', 'children': [label]}, {'id': 'buy'}),
                               ({'name': 'action:buy', 'semanticKey': 'action:buy', 'children': [label]}, {'text': 'Buy now'}),
                               ({'semanticKey': 'action:buy'}, {'id': 'action:buy'})):
            with self.subTest(node=node):
                launch, tap = self.steps(_screen('a', _link('b'), **node))[:2]
                self.assertEqual(tap['target'], selector)
                self.assertEqual((launch['checks']['expect_text'], launch['checks']['expect_id']),
                                 (['Buy now'] if 'children' in node else [], ['buy'] if node.get('name') == 'id:buy' else []))

    def test_a_link_of_a_hidden_layer_gives_no_step(self):
        old = {'id': 'old', 'type': 'FRAME', 'name': 'Button/Old', 'children': [{'id': 'o', 'type': 'TEXT', 'characters': 'Old', 'reactions': [_link('b')]}]}
        for hidden in ({**old, 'visible': False, 'reactions': [_link('b')]}, {**old, 'visible': False}):
            screen = _screen('a', _link('b'), characters='Buy')
            screen['children'].insert(0, hidden)
            self.assertEqual([step.get('target') for step in self.steps(screen, _screen('b'))], [None, {'text': 'Buy'}])

    def test_a_card_is_touched_beside_the_buttons_in_it(self):
        save = {'id': 's', 'type': 'FRAME', 'name': 'Save', 'reactions': [_link('c')], 'children': [{'id': 'st', 'type': 'TEXT', 'characters': 'Save'}]}
        title = {'id': 't', 'type': 'TEXT', 'characters': 'Shoes'}
        for parts, text in (([save, title], 'Shoes'), ([save], 'Save')):
            steps = self.steps(_screen('a', _link('b'), children=parts), _screen('b'), _screen('c'))
            self.assertEqual({step['target_screen_id']: step['target'] for step in steps if 'target' in step}, {'b': {'text': text}, 'c': {'text': 'Save'}})

    def test_a_button_is_told_apart_from_the_same_text_on_the_screen(self):
        def text(value, name='t'):
            return {'id': name + value, 'type': 'TEXT', 'characters': value}

        def button(name, value, *reactions, **node):
            return {'id': name, 'type': 'FRAME', 'name': 'Button', 'reactions': list(reactions), 'children': [text(value, name)], **node}

        def screen(name, *children):
            return {'id': name, 'type': 'FRAME', 'name': name, 'children': list(children)}

        def targets(*roots):
            return [step['target'] for step in self.steps(*roots) if 'target' in step]

        for key in ({}, {'semanticKey': 'signin.submit'}):  # Nothing tells whether the app knows the key, so the place decides.
            self.assertEqual(targets(screen('a', text('Sign in'), button('go', 'Sign in', _link('b'), **key))), [{'text': 'Sign in', 'occurrence': 1}])
        self.assertEqual(targets(screen('a', {**text('Sign in'), 'visible': False}, button('go', 'Sign in', _link('b')))), [{'text': 'Sign in'}])
        rows = [button(f'row{index}', 'Buy', *([_link('b')] if index == 1 else ()), testID='buy') for index in range(3)]
        self.assertEqual(targets(screen('a', *rows)), [{'id': 'buy', 'occurrence': 1}])
        # A page keeps the screen under an overlay, and a phone can leave it out.
        ask = screen('ask', text('Sure?'), button('yes', 'Delete', _link('b')))
        self.assertEqual(targets(screen('a', button('del', 'Delete', _link('ask', navigation='OVERLAY'))), ask), [{'text': 'Delete'}, {'text': 'Delete', 'occurrence': -1}])
        self.assertEqual(targets(screen('a', button('del', 'Delete', _link('ask'))), ask), [{'text': 'Delete'}] * 2)
        # The layers of a variant stand in the place of the instance.
        toggle = {'id': 'i', 'type': 'INSTANCE', 'name': 'Toggle', 'reactions': [_link('on', navigation='CHANGE_TO')], 'children': [text('Off')]}
        on = {'id': 'on', 'type': 'COMPONENT', 'name': 'State=On', 'reactions': [_link('off', navigation='CHANGE_TO')], 'children': [text('On')]}
        self.assertEqual(targets(screen('a', text('On', 'title'), toggle, text('On', 'hint')), {'id': 'set', 'type': 'COMPONENT_SET', 'children': [on]}),
                         [{'text': 'Off'}, {'text': 'On', 'occurrence': 1}])

    def test_start_is_found_in_every_document_form(self):
        start = [{'nodeId': 'b', 'name': 'Second'}]
        a, b = _screen('a'), _screen('b')
        for document in (
                {'page': {'flowStartingPoints': start, 'children': [a, b, ]}}, {'flowStartingPoints': start, 'frames': [{**a, 'children': ['x']}, b]},
                {'flowStartingPoints': start, 'nodes': {'a': {'type': 'FRAME'}, 'b': b, 'c': 1}},
                {'nodes': [{'id': 'p', 'type': 'PAGE', 'flowStartingPoints': start}, 'x', {**a, 'parentId': 'p'}, {**b, 'parentId': 'p'}, {'id': 't', 'type': 'TEXT'}]},
                {'flowStartingPoints': start, 'nodes': [{**a, 'children': [{'id': 'b'}]}, {**b, 'parentId': 'a'}]}):
            with self.subTest(document=document):
                self.assertEqual(prototype_journey.compile_journey(document)['flow_id'], 'b')
        named = {'flowStartingPoints': [{'nodeId': 'a', 'name': 'First'}, *start], 'roots': [a, b]}
        self.assertEqual(prototype_journey.compile_journey(named, start_flow_id='Second')['flow_id'], 'b')
        for document, options, message in ((named, {'start_flow_id': 'Third'}, 'flow start not found: Third'), ({}, {}, 'No flowStartingPoints'),
                                           ([], {}, 'must be an object')):
            with self.assertRaisesRegex(ValueError, message):
                prototype_journey.compile_journey(document, **options)

    def test_frames_in_a_section_stay_separate_screens(self):
        start = [{'nodeId': 'a', 'name': 'Checkout'}]
        frames = [_screen('a', _link('b')), _screen('b', _link('c')), _screen('c')]
        section = {'id': 's', 'type': 'SECTION', 'name': 'Shop', 'children': [{'id': 'inner', 'type': 'SECTION', 'children': frames}]}
        plain = prototype_journey.compile_journey({'flowStartingPoints': start, 'roots': frames})
        self.assertEqual([step['target_screen_id'] for step in plain['steps']], ['a', 'b', 'c'])
        flat = [{'id': 'p', 'type': 'PAGE', 'flowStartingPoints': start}]

        def flatten(node, parent):
            flat.append({**{key: value for key, value in node.items() if key != 'children'}, 'parentId': parent})
            for child in node.get('children', ()):
                flatten(child, node['id'])

        flatten(section, 'p')
        for document in ({'page': {'flowStartingPoints': start, 'children': [section]}}, {'nodes': flat},
                         {'flowStartingPoints': start, 'roots': [section]}, {'flowStartingPoints': start, 'nodes': {'s': section}}):
            with self.subTest(document=list(document)):
                self.assertEqual(prototype_journey.compile_journey(document), plain)
        self.assertEqual(prototype_journey.compile_journey({'roots': [section]})['flow_id'], 'a')

    def test_a_component_kit_in_a_section_is_not_the_start(self):
        screens = [_screen('home', _link('detail')), _screen('detail', _link('home'))]
        button = {'id': 'btn', 'type': 'COMPONENT', 'name': 'Button'}
        variants = {'id': 'set', 'type': 'COMPONENT_SET', 'name': 'Button', 'children': [button]}
        for name, held in (('component', button), ('variants', variants)):
            kit = {'id': 'kit', 'type': 'SECTION', 'name': 'Web Components', 'children': [held]}
            for place, children in (('page', [kit, *screens]), ('section', [kit, {'id': 's', 'type': 'SECTION', 'children': screens}])):
                flat = [{'id': 'p', 'type': 'PAGE'}, *({**node, 'parentId': 'p'} for node in children)]
                for document in ({'page': {'children': children}}, {'nodes': flat}, {'roots': children}):
                    with self.subTest(kit=name, screens=place, document=list(document)):
                        journey = prototype_journey.compile_journey(document)
                        self.assertEqual([step['target_screen_id'] for step in journey['steps']], ['home', 'detail', 'home'])
        self.assertEqual(prototype_journey.compile_journey({'roots': [kit]})['flow_id'], 'btn')

    def test_export_refuses_what_it_cannot_run(self):
        journey = prototype_journey.compile_journey({'roots': [_screen('a')]})
        for value, platform, message in (({}, 'ios', 'Invalid prototype journey schema'), (journey, 'tv', 'Unsupported journey target platform: tv')):
            with self.assertRaisesRegex(ValueError, message):
                prototype_journey.export_platform_spec(value, platform=platform, target_id='x', device='x')
        self.assertNotIn('agent_port', prototype_journey.export_platform_spec(journey, platform='ios', target_id='x', device='x')['targets'][0])


class PrototypeCommands(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def main(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = prototype_journey.main([str(arg) for arg in args])
        return code, json.loads(out.getvalue()) if out.getvalue() else None, err.getvalue()

    def put(self, name, data):
        (self.folder / name).write_text(json.dumps(data))
        return self.folder / name

    def test_compile_export_and_preflight(self):
        source = self.put('figma', {'roots': [_screen('a', _link('b')), _screen('b')]})
        journey = self.folder / 'journey'
        code, compiled, _ = self.main('compile', '--input', source, '--out', journey)
        self.assertEqual((code, json.loads(journey.read_text())), (0, compiled))
        for platform, option, app in (('android', '--package', {'package': 'com.example'}), ('ios', '--bundle-id', {'bundle_id': 'com.example'})):
            code, matrix, _ = self.main('export-spec', '--journey', journey, '--platform', platform, '--target-id', 'x', '--device', 'y', option, 'com.example')
            self.assertEqual((code, matrix['targets'][0]['app']), (0, app))
        code, ready, _ = self.main('preflight', '--input', journey, '--manifest', self.put('matrix', matrix))
        self.assertEqual((code, ready['ok'], ready['reaction_count'], ready['step_count']), (0, True, 1, 2))

        del matrix['targets'][0]['device']
        for document, manifest, issue in ((compiled, matrix, 'Target manifest missing platform or device'), (compiled, {}, 'Invalid target manifest'),
                                          ({'roots': [_screen('a', _link('gone'))]}, None, 'baseline frame IDs are missing'), ({}, None, 'No flowStartingPoints')):
            with self.subTest(issue):
                options = ('--manifest', self.put('matrix', manifest)) if manifest is not None else ()
                code, answer, _ = self.main('preflight', '--input', self.put('input', document), *options)
                self.assertEqual((code, answer['ok']), (1, False))
                self.assertIn(issue, ' '.join(answer['issues']))
        code, _, error = self.main('preflight', '--input', self.put('input', []))
        self.assertEqual((code, error), (2, 'prototype-journey: Figma prototype document must be an object\n'))


if __name__ == '__main__':
    unittest.main()
