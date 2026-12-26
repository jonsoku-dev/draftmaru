"""Local synthetic artifact/provenance tests, never visual-quality evidence."""
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
for directory in (ROOT / 'tools', ROOT / 'tests'):
    if str(directory) not in sys.path:
        sys.path.insert(0, str(directory))
import design_critique
import design_directions as d
import design_intent
from workflow import State
from direction_fixture import selected_direction, write

REQUEST = 'Local HTML only. Create one direction for Fixture title and Open the note without comparison.'


def critique(data):
    return {'schema': design_critique.SCHEMA, 'role': 'agent', 'brief': data['brief'],
            'native_layout': data.get('native_layout'), 'draft_content_sha256': d.digest(data['candidates']),
            'warning_dispositions': [], 'candidates': [dict(
                {k: c[k] for k in ('id', 'composition', 'typography', 'interaction')},
                truth_and_notes='The source exposes the reading action and its planned note.',
                candidate_sha256=c['sha256'], artifacts={k: c[k] for k in ('source', 'review', 'product_graph', 'previews')},
                observations=[{'aspect': a, 'artifact': 'source', 'locator': 'Fixture title', 'excerpt': 'Open the note',
                               'observation': {'purpose': 'The reading purpose is expressed by Fixture title and its adjacent open action.',
                                   'content_hierarchy': 'Fixture title occurs before Open the note in the source reading order.',
                                   'typography': 'The title uses the inherited document typography in this structural fixture.',
                                   'layout': 'The main element groups the heading and note action within one reading region.',
                                   'assets': 'The utility reading screen has no decorative imagery in the supplied source.',
                                   'responsive': 'The source content remains identical across the pinned mobile and desktop fixtures.',
                                   'interaction': 'The source script binds its button action to the show handler for the note.'}[a],
                               'reason': 'The reader can identify the note before opening its detail from the action.',
                               'resolution': 'clean'} for a in ('purpose', 'content_hierarchy', 'typography', 'layout', 'assets', 'responsive', 'interaction')])
                for c in data['candidates']]}


def make_direct(f, request=REQUEST, anchors=None):
    old = json.loads(f.manifest.read_text())
    root = f.manifest.parent.parent
    brief = root / 'direct-brief.md'; brief.write_text(('' if request.startswith('Figma') else 'Local HTML only.\n') + request)
    c = old['candidates'][0]
    item = {k: c[k] for k in ('id', 'title', 'composition', 'typography', 'interaction')}
    item.update(source=c['source']['path'], review=c['review']['path'], graph=c['product_graph']['path'],
                previews=[dict(viewport=p['viewport'], width=p['width'], height=p['height'], path=p['file']['path']) for p in c['previews']])
    spec = {'content': old['content'], 'candidates': [item], 'direct_instruction': {'request_text': request,
             'anchors': anchors if anchors is not None else [{'artifact': 'brief', 'excerpt': request}, {'artifact': 'source', 'excerpt': 'Fixture title'}]}}
    result = d.create_draft(old['project_root'], brief, old['research']['path'], spec, root / 'direct', review_destination='figma' if request.startswith('Figma') else 'local', mode='direct')
    manifest = Path(result['manifest']); data = json.loads(manifest.read_text())
    review = write(root / 'direct-critique.json', critique(data))
    d.review_draft(manifest, review)
    return manifest, review


class DirectDesignTests(unittest.TestCase):
    def test_intent_unresolved_specific_and_comparison(self):
        for text, mode in [('Build a nice landing page', 'inspect-context'), (REQUEST, 'direct'),
                           ('Follow the provided design system', 'direct'),
                           ('비교 안 해도 되니 시안 하나만 만들어줘', 'direct'),
                           ("Create one design, don't compare alternatives", 'direct'),
                           ('Compare three directions then wait for my answer', 'compare'),
                           ('No comparison. Wait for my choice', 'compare'),
                           ('Compare two directions without comparing font options', 'compare')]:
            self.assertEqual(design_intent.direction_mode(text)['mode'], mode)

    def test_one_direction_actual_instruction_and_current_hashes(self):
        with tempfile.TemporaryDirectory() as tmp, selected_direction(Path(tmp)) as f:
            manifest, review = make_direct(f)
            self.assertEqual(json.loads(manifest.read_text())['workflow_state'], State.SELECTION_READY.value)
            self.assertFalse((manifest.parent / 'selection-prompt.txt').exists())
            self.assertNotIn('원하는 후보의 ID', (manifest.parent / 'review.html').read_text())
            out = manifest.parent / 'selection.json'
            with self.assertRaises(ValueError):
                d.record_direct_admission(manifest, f.user_event, out)
            with f.user_event.open('a') as stream:
                stream.write(json.dumps({'type': 'event_msg', 'payload': {'type': 'user_message', 'message': REQUEST}}) + '\n')
            selected = d.record_direct_admission(manifest, f.user_event, out)
            self.assertEqual(selected['authority'], 'direct-user-instruction')
            self.assertEqual(json.loads(out.read_text())['schema'], 'draftmaru-direct-design-admission-v1')
            source = Path(selected['candidate']['source']['path']); source.write_text(source.read_text() + 'changed')
            with self.assertRaises(d.SelectionRequired):
                d.require_selected(out)

    def test_short_reference_and_delegated_single_use_brief_lineage_without_source_quote(self):
        for request in ('첨부한 디자인 그대로 만들어줘', '이 화면 그대로', '시안 하나만 알아서 만들어줘', 'Pick one direction for me', 'Design one concept for the homepage.', '시안 하나만 디자인해줘'):
            with self.subTest(request=request), tempfile.TemporaryDirectory() as tmp, selected_direction(Path(tmp)) as f:
                manifest, _ = make_direct(f, request, anchors=[{'artifact': 'brief', 'excerpt': request}])
                with f.user_event.open('a') as stream:
                    stream.write(json.dumps({'type': 'event_msg', 'payload': {'type': 'user_message', 'message': request}}) + '\n')
                selected = d.record_direct_admission(manifest, f.user_event, manifest.parent / 'selection.json')
                self.assertEqual(selected['authority'], 'direct-user-instruction')
                self.assertNotIn(request, d.current(selected['candidate']['source']).read_text())

    def test_stop_and_hold_block_initial_and_cached_direct_authority(self):
        with tempfile.TemporaryDirectory() as tmp, selected_direction(Path(tmp)) as f:
            manifest, _ = make_direct(f)
            with f.user_event.open('a') as stream:
                stream.write(json.dumps({'type': 'event_msg', 'payload': {'type': 'user_message', 'message': REQUEST}}) + '\n')
            out = manifest.parent / 'selection.json'
            d.record_direct_admission(manifest, f.user_event, out)
            admitted_transcript = f.user_event.read_text()
            for hold in ('진행하지 마', '잠깐 기다려', 'Do not proceed', 'Hold off for now'):
                with self.subTest(hold=hold):
                    f.user_event.write_text(admitted_transcript + json.dumps({'type': 'event_msg', 'payload': {'type': 'user_message', 'message': hold}}) + '\n')
                    with self.assertRaises(d.SelectionRequired):
                        d.require_selected(out)
                    with self.assertRaises(ValueError):
                        d._direct_human(d.validate_draft(manifest), f.user_event)
                    draft = d.validate_draft(manifest)
                    draft['data']['direct_instruction']['request_text'] = REQUEST + ' ' + hold
                    with self.assertRaises(ValueError):
                        d._direct_human(draft, f.user_event)
                    self.assertFalse(design_intent.authoring_requested(hold))

    def test_a_request_repeated_after_a_hold_is_admitted_again(self):
        with tempfile.TemporaryDirectory() as tmp, selected_direction(Path(tmp)) as f:
            manifest, review = make_direct(f)
            out = manifest.parent / 'selection.json'

            def say(text):
                with f.user_event.open('a') as stream:
                    stream.write(json.dumps({'type': 'event_msg', 'payload': {'type': 'user_message', 'message': text}}) + '\n')

            say(REQUEST)
            first = d.record_direct_admission(manifest, f.user_event, out)
            held = out.read_bytes()
            say('잠깐 기다려')
            with self.assertRaises(ValueError):
                d.record_direct_admission(manifest, f.user_event, out)
            self.assertEqual(out.read_bytes(), held)
            say(REQUEST)
            for change in ({'self_path': 'elsewhere'}, {'schema': 'foreign'}):
                out.write_text(json.dumps({**json.loads(held), **change}))
                with self.subTest(change=change), self.assertRaises(d.SelectionRequired):
                    d.record_direct_admission(manifest, f.user_event, out)
            out.write_bytes(held)
            again = d.record_direct_admission(manifest, f.user_event, out)
            self.assertGreater(again['human']['prefix_length'], first['human']['prefix_length'])
            self.assertEqual((out.parent / 'history' / (first['selection_sha256'] + '.json')).read_bytes(), held)
            # A changed review needs a decision that is later than the one already used.
            critique_text = json.loads(review.read_text())
            critique_text['candidates'][0]['truth_and_notes'] += ' It was read again.'
            d.review_draft(manifest, write(review.with_name('second-critique.json'), critique_text))
            with self.assertRaisesRegex(d.SelectionRequired, 'A new user decision'):
                d.record_direct_admission(manifest, f.user_event, out)
            say(REQUEST)
            self.assertEqual(d.record_direct_admission(manifest, f.user_event, out)['draft_sha256'], d.pin(manifest)['sha256'])

    def test_urls_are_context_and_do_not_supply_creation_authority(self):
        for request in ('Can you inspect https://example.com?', 'https://example.com 참고만 해줘',
                        'https://example.com', 'https://example.com/create'):
            with self.subTest(request=request), tempfile.TemporaryDirectory() as tmp, selected_direction(Path(tmp)) as f:
                self.assertEqual(design_intent.direction_mode(request)['mode'], 'inspect-context')
                manifest, _ = make_direct(f, request, anchors=[{'artifact': 'brief', 'excerpt': request}])
                with f.user_event.open('a') as stream:
                    stream.write(json.dumps({'type': 'event_msg', 'payload': {'type': 'user_message', 'message': request}}) + '\n')
                with self.assertRaises(ValueError):
                    d.record_direct_admission(manifest, f.user_event, manifest.parent / 'selection.json')
        self.assertTrue(design_intent.authoring_requested('Create a page using https://example.com'))
        self.assertEqual(design_intent.direction_mode('Create a page using https://example.com')['mode'], 'direct')

    def test_later_native_scope_restriction_invalidates_native_authority(self):
        with tempfile.TemporaryDirectory() as tmp, selected_direction(Path(tmp)) as f:
            request = REQUEST.replace('Local HTML only.', 'Figma native draft review.')
            manifest, _ = make_direct(f, request)
            with f.user_event.open('a') as stream:
                stream.write(json.dumps({'type': 'event_msg', 'payload': {'type': 'user_message', 'message': request}}) + '\n')
            admitted_transcript = f.user_event.read_text()
            evidence = write(manifest.parent / 'modeled-native.json', {'evidence': 'test adapter only, not actual native observation'})
            data = json.loads(manifest.read_text())
            data['native_review'] = {'readback': d.pin(evidence)}
            manifest.write_text(json.dumps(data))
            # Only local trusted test adapter stands in for native evidence; no Figma tool is invoked.
            with patch.object(d, '_native_review', return_value={'passed': True}):
                out = manifest.parent / 'selection.json'
                d.record_direct_admission(manifest, f.user_event, out)
                for restriction in ('Figma 사용하지 마. 로컬 작업만 계속해줘.', 'Text-only from now on.', 'Do not use Figma', 'Figma 작업하지 마',
                                    '피그마는 들어가지마 접근하면안돼', '텍스트만으로 진행해'):
                    with self.subTest(restriction=restriction):
                        f.user_event.write_text(admitted_transcript + json.dumps({'type': 'event_msg', 'payload': {'type': 'user_message', 'message': restriction}}) + '\n')
                        with self.assertRaises(d.SelectionRequired):
                            d.require_selected(out)

    def test_native_restriction_targeting_does_not_capture_unrelated_text_edits(self):
        for text in ('설명 텍스트만 바꾸고 Figma 작업은 계속해줘.',
                     'Figma는 유지하고 다른 앱에는 접근하지 마.',
                     'Change the text-only label in Figma.',
                     'Create one design with a text-only label.'):
            with self.subTest(text=text):
                self.assertFalse(design_intent.native_excluded(text))
        self.assertFalse(design_intent.authoring_requested('The one design concept is documented here.'))
        self.assertFalse(design_intent.authoring_requested('시안 하나만 디자인하지 마'))

    def test_a_plain_request_for_one_design_is_direct_in_every_language(self):
        for request in ('I need one design for a login screen.', "I'd like one design for a booking page.", 'Draw one design of a booking page.',
                        'Sketch one concept for a pricing page.', 'Design one login screen for a bakery app.',
                        '로그인 화면 시안 하나만 그려 줘', '로그인 화면 시안 하나만 보여 줘', '로그인 화면이 필요해. 시안은 하나면 돼.',
                        '로그인 화면 한 가지 시안으로 디자인해 줘', '로그인 화면 비교 없이 디자인해 주세요', '로그인 화면 시안 하나 부탁해',
                        'ログイン画面のデザインを1案だけ作ってください', 'ログイン画面のデザインを一つ作成してください', '比較なしでログイン画面をデザインしてください',
                        '既存のデザインシステムに合わせてログイン画面を作ってください', 'https://example.com/ を参考にログイン画面をデザインしてください',
                        '로그인 화면 하나만 디자인해 줘', '로그인 화면 1개만 그려 줘', '로그인 화면 하나만 피그마에 그려 줘', 'ログイン画面を1つFigmaに作ってください', 'ログイン画面を1つデザインしてください', 'ログイン画面を1つだけ作ってください',
                        'I only need one draft of the login screen.', 'Make the login screen. One draft is enough.', 'I need a single login screen design', 'I want one login screen',
                        'Make one design of the nail salon page. Show three designs in the gallery.', '네일샵 화면 시안 하나만 만들어 줘. 추천 디자인 3개를 보여 줘야 해.',
                        'Make one design of a mail app inbox that shows two drafts and a sent mail.',
                        'Follow the attached design and make the order page with 3 designs to choose from.'):
            with self.subTest(request):
                self.assertEqual((design_intent.direction_mode(request)['mode'], design_intent.authoring_requested(request)), ('direct', True))
        for request, mode in (('案を3つ作ってください。1案を選びます', 'compare'), ('Show me two different directions and I pick one design', 'compare'),
                              ('디자인 두 개 보여 줘. 하나 고를게', 'compare'),
                              ('Make three drafts of the login page', 'compare'), ('Use the attached design system and make two designs of the login page', 'compare'),
                              ('로그인 화면 디자인 세 개 만들어 줘', 'compare'), ('Make one design of each idea. Give me the two drafts, I pick', 'compare'),
                              ('Make a gallery page that shows three designs', 'inspect-context'), ('1案目で進めて', 'inspect-context'), ('ログイン画面を作ってください', 'inspect-context')):
            with self.subTest(request):
                self.assertEqual(design_intent.direction_mode(request)['mode'], mode)

    def test_optional_reference_pin_remains_current_after_admission(self):
        with tempfile.TemporaryDirectory() as tmp, selected_direction(Path(tmp)) as f:
            request = '첨부한 디자인 그대로 만들어줘'
            reference = f.manifest.parent.parent / 'reference.txt'
            reference.write_text('A supplied reading utility reference.')
            manifest, _ = make_direct(f, request, anchors=[{'artifact': 'brief', 'excerpt': request},
                {'artifact': 'reference', 'record': d.pin(reference)}])
            with f.user_event.open('a') as stream:
                stream.write(json.dumps({'type': 'event_msg', 'payload': {'type': 'user_message', 'message': request}}) + '\n')
            out = manifest.parent / 'selection.json'
            d.record_direct_admission(manifest, f.user_event, out)
            reference.write_text('Changed reference after admission.')
            with self.assertRaises(d.SelectionRequired):
                d.require_selected(out)

    def test_nonauthoring_policy_comparison_and_wait_requests_cannot_admit_direct(self):
        for request in ('첨부한 디자인 조사만 해줘', '첨부한 디자인 그대로 만들지 마',
                        'Use this design for research only; do not create it',
                        'Compare two directions and wait for my choice',
                        'No comparison. Wait for my choice',
                        'If the user is specific, use one direction without comparison.',
                        '비교 없이 계속해줘'):
            with self.subTest(request=request), tempfile.TemporaryDirectory() as tmp, selected_direction(Path(tmp)) as f:
                manifest, _ = make_direct(f, request, anchors=[{'artifact': 'brief', 'excerpt': request}])
                with f.user_event.open('a') as stream:
                    stream.write(json.dumps({'type': 'event_msg', 'payload': {'type': 'user_message', 'message': request}}) + '\n')
                with self.assertRaises(ValueError):
                    d.record_direct_admission(manifest, f.user_event, manifest.parent / 'selection.json')
                self.assertFalse((manifest.parent / 'selection.json').exists())

    def test_revocation_requires_a_fresh_actual_instruction(self):
        with tempfile.TemporaryDirectory() as tmp, selected_direction(Path(tmp)) as f:
            manifest, _ = make_direct(f)
            out = manifest.parent / 'selection.json'
            def append_request():
                with f.user_event.open('a') as stream:
                    stream.write(json.dumps({'type': 'event_msg', 'payload': {'type': 'user_message', 'message': REQUEST}}) + '\n')
            append_request()
            d.record_direct_admission(manifest, f.user_event, out)
            d.reselect(out)
            with self.assertRaises(ValueError):
                d.record_direct_admission(manifest, f.user_event, out)
            append_request()
            self.assertEqual(d.record_direct_admission(manifest, f.user_event, out)['authority'], 'direct-user-instruction')

    def test_direct_admission_rejects_symlinked_revocation_without_touching_target(self):
        with tempfile.TemporaryDirectory() as tmp, selected_direction(Path(tmp)) as f:
            manifest, _ = make_direct(f)
            out = manifest.parent / 'selection.json'
            def append_request():
                with f.user_event.open('a') as stream:
                    stream.write(json.dumps({'type': 'event_msg', 'payload': {'type': 'user_message', 'message': REQUEST}}) + '\n')
            append_request()
            d.record_direct_admission(manifest, f.user_event, out)
            d.reselect(out)
            target = manifest.parent / 'outside.json'
            target.write_bytes(out.read_bytes())
            original_target = target.read_bytes()
            out.unlink()
            out.symlink_to(target)
            append_request()
            with self.assertRaisesRegex(ValueError, 'symlink'):
                d.record_direct_admission(manifest, f.user_event, out)
            self.assertEqual(target.read_bytes(), original_target)

    def test_revocation_changed_before_atomic_replacement_is_preserved(self):
        with tempfile.TemporaryDirectory() as tmp, selected_direction(Path(tmp)) as f:
            manifest, _ = make_direct(f)
            out = manifest.parent / 'selection.json'
            def append_request():
                with f.user_event.open('a') as stream:
                    stream.write(json.dumps({'type': 'event_msg', 'payload': {'type': 'user_message', 'message': REQUEST}}) + '\n')
            append_request(); d.record_direct_admission(manifest, f.user_event, out); d.reselect(out)
            append_request()
            changed = out.read_bytes() + b' '
            persist = d._persist_admission
            def race(path, result, **kwargs):
                Path(path).write_bytes(changed)
                return persist(path, result, **kwargs)
            with patch.object(d, '_persist_admission', side_effect=race), self.assertRaisesRegex(ValueError, 'changed'):
                d.record_direct_admission(manifest, f.user_event, out)
            self.assertEqual(out.read_bytes(), changed)

    def test_revocation_swapped_to_symlink_before_atomic_replacement_does_not_touch_target(self):
        with tempfile.TemporaryDirectory() as tmp, selected_direction(Path(tmp)) as f:
            manifest, _ = make_direct(f)
            out = manifest.parent / 'selection.json'
            def append_request():
                with f.user_event.open('a') as stream:
                    stream.write(json.dumps({'type': 'event_msg', 'payload': {'type': 'user_message', 'message': REQUEST}}) + '\n')
            append_request(); d.record_direct_admission(manifest, f.user_event, out); d.reselect(out)
            append_request()
            target = manifest.parent / 'external.json'
            target.write_text('keep me')
            original_target = target.read_bytes()
            persist = d._persist_admission
            def race(path, result, **kwargs):
                Path(path).unlink()
                Path(path).symlink_to(target)
                return persist(path, result, **kwargs)
            with patch.object(d, '_persist_admission', side_effect=race), self.assertRaisesRegex(ValueError, 'symlink'):
                d.record_direct_admission(manifest, f.user_event, out)
            self.assertEqual(target.read_bytes(), original_target)

    def test_generic_policy_fake_record_and_mode_tamper_rejected(self):
        with tempfile.TemporaryDirectory() as tmp, selected_direction(Path(tmp)) as f:
            manifest, _ = make_direct(f)
            data = json.loads(manifest.read_text())
            draft = d.validate_draft(manifest)
            for text in ('Continue with this work please.', 'If the user is specific, use one direction without comparison.'):
                draft['data']['direct_instruction']['request_text'] = text
                with self.assertRaises(ValueError):
                    d._direct_human(draft, f.user_event)
            with self.assertRaises(ValueError):
                d._direct_human(d.validate_draft(manifest), write(Path(tmp) / 'fake.json', {'approved': True}))
            data['mode'] = 'compare'; manifest.write_text(json.dumps(data))
            with self.assertRaises(ValueError):
                d.validate_draft(manifest)

    def test_direct_cannot_bypass_native_review(self):
        with tempfile.TemporaryDirectory() as tmp, selected_direction(Path(tmp)) as f:
            native_request = REQUEST.replace('Local HTML only.', 'Figma native draft review.')
            manifest, _ = make_direct(f, native_request)
            with f.user_event.open('a') as stream:
                stream.write(json.dumps({'type': 'event_msg', 'payload': {'type': 'user_message', 'message': native_request}}) + '\n')
            # Trusted gate adapter is exercised and must block without current actual native evidence.
            with patch.object(d, '_native_review', side_effect=ValueError('No current native canvas')) as gate:
                with self.assertRaises(ValueError):
                    d.record_direct_admission(manifest, f.user_event, manifest.parent / 'selection.json')
                gate.assert_called()

    def test_current_critique_absent_stale_generic_and_warning_disposition(self):
        with tempfile.TemporaryDirectory() as tmp, selected_direction(Path(tmp)) as f:
            manifest, _ = make_direct(f)
            data = json.loads(manifest.read_text()); good = critique(data)
            for change in (lambda r: r.pop('schema'), lambda r: r.update(brief={'sha256': 'old'}),
                           lambda r: r['candidates'][0]['observations'][0].update(reason='looks good'),
                           lambda r: r['candidates'][0]['observations'][0].update(excerpt='unknown source excerpt'),
                           lambda r: r['candidates'][0]['artifacts']['previews'][0]['file'].update(sha256='old'),
                           lambda r: r.update(warning_dispositions=[{'warning_sha256': 'unknown', 'reason': 'ignore everything'}])):
                review = copy.deepcopy(good); change(review)
                with self.assertRaises(ValueError):
                    design_critique.validate(data, review, d.current, d.digest)
            visual = copy.deepcopy(good)
            observation = visual['candidates'][0]['observations'][0]
            observation.update(artifact='preview-mobile', locator={'region': [0, 0, 390, 100]})
            self.assertEqual(design_critique.validate(data, visual, d.current, d.digest)['visual_execution'], 'unverified')
            for invalid in (float('nan'), float('inf'), float('-inf')):
                observation['locator']['region'][0] = invalid
                with self.assertRaises(ValueError):
                    design_critique.validate(data, visual, d.current, d.digest)
            observation['locator']['region'][0] = 0
            observation['locator']['region'][2] = 400
            with self.assertRaises(ValueError):
                design_critique.validate(data, visual, d.current, d.digest)
            data['native_layout'] = d.pin(write(Path(tmp) / 'layout.json', {}))
            good['native_layout'] = data['native_layout']
            warning = {'candidate': 'A', 'code': 'no-visual-anchor', 'state': 'reader', 'viewport': 'mobile', 'layer': None}
            with patch('design_quality.run', return_value={'errors': [], 'warnings': [warning]}):
                with self.assertRaises(ValueError):
                    design_critique.validate(data, good, d.current, d.digest)
                good['warning_dispositions'] = [{'warning': warning, 'warning_sha256': d.digest(warning), 'disposition': 'accepted',
                    'reason': 'The reading utility prioritizes note text and requires no decorative hero image.'}]
                self.assertEqual(design_critique.validate(data, good, d.current, d.digest)['visual_quality'], 'unverified')

    def test_critique_refusals_name_the_missing_part(self):
        with tempfile.TemporaryDirectory() as tmp, selected_direction(Path(tmp)) as f:
            manifest, _ = make_direct(f)
            data = json.loads(manifest.read_text())
            data['native_layout'] = d.pin(write(Path(tmp) / 'layout.json', {}))
            warning = {'candidate': 'A', 'code': 'no-visual-anchor', 'state': 'reader', 'viewport': 'mobile', 'layer': None}
            good = critique(data)
            good['warning_dispositions'] = [{'warning': warning, 'warning_sha256': d.digest(warning), 'disposition': 'accepted',
                'reason': 'The reading utility prioritizes note text and requires no decorative hero image.'}]

            def rows(change):
                return lambda r: change(r['candidates'][0]['observations'])
            for change, message in (
                    (lambda r: r.update(candidates=[]), 'every current candidate'),
                    (rows(lambda o: o.pop()), 'needs located purpose'),
                    (rows(lambda o: o[1].update(observation=o[0]['observation'])), 'Repeated generic prose'),
                    (rows(lambda o: o[0].update(excerpt='short')), 'actual artifact locator and excerpt'),
                    (rows(lambda o: o[0].update(artifact='memory')), 'Unknown critique artifact'),
                    (lambda r: r['warning_dispositions'][0].update(reason='No issues'), 'Unsupported heuristic warning disposition'),
                    (lambda r: r['warning_dispositions'][0].update(disposition='fixed'), 'cannot be marked fixed')):
                review = copy.deepcopy(good); change(review)
                with (self.subTest(message=message), patch('design_quality.run', return_value={'errors': [], 'warnings': [warning]}),
                      self.assertRaisesRegex(ValueError, message)):
                    design_critique.validate(data, review, d.current, d.digest)
            with (patch('design_quality.run', return_value={'errors': [{'code': 'overlap'}], 'warnings': []}),
                  self.assertRaisesRegex(ValueError, 'layout errors must be fixed')):
                design_critique.validate(data, good, d.current, d.digest)

    def test_precheck_direct_authority_and_cli(self):
        import os
        import subprocess
        with tempfile.TemporaryDirectory() as tmp, selected_direction(Path(tmp)) as f:
            brief = Path(tmp) / 'brief.md'
            brief.write_text('Brief context.\n' + REQUEST)
            blocked = d.precheck_direct_authority(brief, f.user_event, request_text=REQUEST, review_destination='local')
            self.assertFalse(blocked['passed'])
            self.assertIsNone(blocked['prefix_length'])
            self.assertIsNone(blocked['prefix_sha256'])
            self.assertTrue(blocked['blocked_reason'])
            self.assertEqual(blocked['blocked_reason'], 'No actual current managed user instruction matches the literal product request')
            brief.write_text('Another brief.')
            self.assertEqual(d.precheck_direct_authority(brief, f.user_event, request_text=REQUEST, review_destination='local')['blocked_reason'],
                             'Literal direct request must occur in the current brief')
            brief.write_text('Brief context.\n' + REQUEST)
            for change, reason in ((dict(review_destination='print'), 'Unsupported review destination: print'),
                                   (dict(request_text='   '), 'Actual specific design request required'),
                                   (dict(request_text='continue'), 'Actual specific design request required')):
                refused = d.precheck_direct_authority(brief, f.user_event, **{'request_text': REQUEST, 'review_destination': 'local', **change})
                self.assertEqual((refused['passed'], refused['blocked_reason'][:len(reason)]), (False, reason))
            self.assertIn('Brief file not found', d.precheck_direct_authority(brief.with_name('missing.md'), f.user_event)['blocked_reason'])

            # CLI returns exit 1 when blocked and outputs JSON with required keys
            cli_cmd = [sys.executable, '-B', str(ROOT / 'tools' / 'design_actions.py'),
                       'precheck-direct', '--brief', str(brief), '--user-event', str(f.user_event),
                       '--request-text', REQUEST, '--review-destination', 'local']
            env = dict(os.environ)
            env.pop('CODEX_THREAD_ID', None)
            proc = subprocess.run(cli_cmd, capture_output=True, text=True, env=env)
            self.assertEqual(proc.returncode, 1, proc.stderr)
            payload = json.loads(proc.stdout)
            for key in ('passed', 'authority_kind', 'direction_mode', 'prefix_length', 'prefix_sha256', 'blocked_reason'):
                self.assertIn(key, payload)
            self.assertFalse(payload['passed'])

            # Outside user_record_root() blocked
            outside = write(Path(tmp) / 'outside.jsonl', {'type': 'event_msg', 'payload': {'type': 'user_message', 'message': REQUEST}})
            outside_res = d.precheck_direct_authority(brief, outside, request_text=REQUEST, review_destination='local')
            self.assertFalse(outside_res['passed'])

            # Valid direct turn passes with exit 0
            f.user_event.write_text(
                json.dumps({'type': 'session_meta', 'payload': {'id': 'thread-ok'}}) + '\n' +
                json.dumps({'type': 'event_msg', 'payload': {'type': 'user_message', 'message': REQUEST}}) + '\n'
            )
            with patch.dict(os.environ, {'CODEX_THREAD_ID': 'thread-ok'}):
                ok = d.precheck_direct_authority(brief, f.user_event, request_text=REQUEST, review_destination='local')
                self.assertTrue(ok['passed'], ok)
                self.assertEqual(ok['direction_mode'], 'direct')
                self.assertIsNotNone(ok['prefix_length'])
                self.assertIsNotNone(ok['prefix_sha256'])
                self.assertIsNone(ok['blocked_reason'])
            with patch.dict(os.environ, {'CODEX_THREAD_ID': 'thread-mismatch'}):
                bad_thread = d.precheck_direct_authority(brief, f.user_event, request_text=REQUEST, review_destination='local')
                self.assertFalse(bad_thread['passed'])

            # CLI exit 0 when passed (default --review-destination is figma)
            import io
            from contextlib import redirect_stdout
            import design_actions
            figma_req = REQUEST.replace('Local HTML only.', 'Figma native draft review.')
            figma_brief = Path(tmp) / 'figma-brief.md'
            figma_brief.write_text(figma_req)
            f.user_event.write_text(
                json.dumps({'type': 'session_meta', 'payload': {'id': 'thread-ok'}}) + '\n' +
                json.dumps({'type': 'event_msg', 'payload': {'type': 'user_message', 'message': figma_req}}) + '\n'
            )
            buf = io.StringIO()
            with patch.dict(os.environ, {'CODEX_THREAD_ID': 'thread-ok'}), redirect_stdout(buf):
                rc = design_actions.main(['precheck-direct', '--brief', str(figma_brief), '--user-event', str(f.user_event)])
            self.assertEqual(rc, 0, buf.getvalue())
            self.assertTrue(json.loads(buf.getvalue())['passed'])

            # Revoked turn blocks
            with f.user_event.open('a') as stream:
                stream.write(json.dumps({'type': 'event_msg', 'payload': {'type': 'user_message', 'message': '잠깐 기다려'}}) + '\n')
            with patch.dict(os.environ, {'CODEX_THREAD_ID': 'thread-ok'}):
                revoked = d.precheck_direct_authority(figma_brief, f.user_event, request_text=figma_req)
                self.assertFalse(revoked['passed'])

    def test_request_user_input_correlation_admits_and_rejects_ungrounded(self):
        import os
        for call_name in ('request_user_input', 'request_user_input_async'):
            with self.subTest(call_name=call_name), tempfile.TemporaryDirectory() as tmp, selected_direction(Path(tmp)) as f:
                manifest, _ = make_direct(f)
                brief = Path(json.loads(manifest.read_text())['brief']['path'])
                call = {'type': 'response_item', 'payload': {
                    'type': 'function_call', 'name': call_name, 'call_id': 'call-dir-1',
                    'arguments': json.dumps({'questions': [{
                        'id': 'direction_choice',
                        'question': 'How should we proceed?',
                        'options': [
                            {'label': 'One direct design', 'description': REQUEST},
                            {'label': 'Compare options', 'description': 'Compare two directions'},
                        ],
                    }]}),
                }}
                reply_ok = {'type': 'response_item', 'payload': {
                    'type': 'function_call_output', 'call_id': 'call-dir-1',
                    'output': json.dumps({'answers': {'direction_choice': {'answers': ['One direct design']}}}),
                }}
                f.user_event.write_text(
                    json.dumps({'type': 'session_meta', 'payload': {'id': 'thread-rui'}}) + '\n' +
                    json.dumps(call) + '\n' + json.dumps(reply_ok) + '\n'
                )
                with patch.dict(os.environ, {'CODEX_THREAD_ID': 'thread-rui'}):
                    pre = d.precheck_direct_authority(brief, f.user_event, request_text=REQUEST, review_destination='local')
                    self.assertTrue(pre['passed'], pre)
                    self.assertEqual(pre['authority_kind'], 'request-user-input-reply')
                    out = manifest.parent / 'selection.json'
                    admitted = d.record_direct_admission(manifest, f.user_event, out)
                    self.assertEqual(admitted['authority'], 'direct-user-instruction')

                # Mismatched call_id blocked
                bad_call_id = {'type': 'response_item', 'payload': {
                    'type': 'function_call_output', 'call_id': 'call-other',
                    'output': json.dumps({'answers': {'direction_choice': {'answers': ['One direct design']}}}),
                }}
                f.user_event.write_text(json.dumps(call) + '\n' + json.dumps(bad_call_id) + '\n')
                self.assertFalse(d.precheck_direct_authority(brief, f.user_event, request_text=REQUEST, review_destination='local')['passed'])

                # Ungrounded function_call_output blocked
                f.user_event.write_text(json.dumps(reply_ok) + '\n')
                self.assertFalse(d.precheck_direct_authority(brief, f.user_event, request_text=REQUEST, review_destination='local')['passed'])

                # Unselected / different option blocked
                other_opt = {'type': 'response_item', 'payload': {
                    'type': 'function_call_output', 'call_id': 'call-dir-1',
                    'output': json.dumps({'answers': {'direction_choice': {'answers': ['Compare options']}}}),
                }}
                f.user_event.write_text(json.dumps(call) + '\n' + json.dumps(other_opt) + '\n')
                self.assertFalse(d.precheck_direct_authority(brief, f.user_event, request_text=REQUEST, review_destination='local')['passed'])

                # Fabricated option not in declared options blocked
                fake_opt = {'type': 'response_item', 'payload': {
                    'type': 'function_call_output', 'call_id': 'call-dir-1',
                    'output': json.dumps({'answers': {'direction_choice': {'answers': [REQUEST + ' extra']}}}),
                }}
                f.user_event.write_text(json.dumps(call) + '\n' + json.dumps(fake_opt) + '\n')
                self.assertFalse(d.precheck_direct_authority(brief, f.user_event, request_text=REQUEST, review_destination='local')['passed'])

                # <send_user_message_question_reply> correlated with function_call questions admitted
                wrapped = {'type': 'event_msg', 'payload': {'type': 'user_message',
                    'message': '<send_user_message_question_reply>' + json.dumps([{
                        'questionItemId': 'direction_choice',
                        'question': 'How should we proceed?',
                        'answer': 'One direct design',
                    }]) + '</send_user_message_question_reply>'}}
                f.user_event.write_text(json.dumps(call) + '\n' + json.dumps(wrapped) + '\n')
                pre_wrap = d.precheck_direct_authority(brief, f.user_event, request_text=REQUEST, review_destination='local')
                self.assertTrue(pre_wrap['passed'], pre_wrap)
                self.assertEqual(pre_wrap['authority_kind'], 'request-user-input-reply')

                # Revocation after function_call_output blocks
                f.user_event.write_text(
                    json.dumps(call) + '\n' + json.dumps(reply_ok) + '\n' +
                    json.dumps({'type': 'event_msg', 'payload': {'type': 'user_message', 'message': 'Do not proceed'}}) + '\n'
                )
                self.assertFalse(d.precheck_direct_authority(brief, f.user_event, request_text=REQUEST, review_destination='local')['passed'])

    def test_verify_native_review_reports_manifest_pin_update(self):
        with tempfile.TemporaryDirectory() as tmp, selected_direction(Path(tmp)) as f:
            data = json.loads(f.manifest.read_text())
            data['workflow_state'] = State.NATIVE_REVIEW_PENDING.value
            data['workflow_symbol'] = State.NATIVE_REVIEW_PENDING.name
            data['review_destination'] = 'figma'
            data.pop('native_review', None)
            f.manifest.write_text(json.dumps(data))
            prev_sha = d.pin(f.manifest)['sha256']
            readback = write(Path(tmp) / 'readback.json', {'passed': True})
            with patch.object(d, '_figma_scope', return_value=True), \
                 patch.object(d, '_native_review', return_value={'passed': True, 'screens': [], 'file_key': 'synthetic'}), \
                 patch.object(d, 'validate_draft', return_value={'data': data, 'draft': {'path': str(f.manifest), 'sha256': prev_sha}}), \
                 patch.object(d, '_write_surface', return_value={'review_page': Path(tmp) / 'review.html', 'comparison_image': Path(tmp) / 'cmp.png'}), \
                 patch.object(d, 'pin', side_effect=lambda p: {'path': str(p), 'sha256': 'after-sha' if str(p) == str(f.manifest) else 'other-sha'}), \
                 patch.object(d, 'review_draft', return_value={'manifest': str(f.manifest), 'draft_sha256': 'after-sha', 'workflow_state': State.WAIT_SELECTION.value, 'workflow_symbol': State.WAIT_SELECTION.name}), \
                 patch.object(d.workflow, 'transition', return_value=State.WAIT_SELECTION):
                reviewed = d.verify_native_review(f.manifest, readback)
            self.assertTrue(reviewed['manifest_pin_updated'])
            self.assertEqual(reviewed['previous_draft_sha256'], prev_sha)
            self.assertEqual(reviewed['draft_sha256'], 'after-sha')
            self.assertIn('--replace-expected', reviewed['workspace_note'])


if __name__ == '__main__':
    unittest.main()
