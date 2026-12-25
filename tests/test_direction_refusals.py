"""Why a direction review, a choice or a production step is refused; isolated fixtures, no real approval."""
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import design_directions as directions
import directions_transcript
from direction_fixture import selected_direction, write
from test_direct_design import critique, make_direct
from workflow import Event, Guard, State

SIGNED = ('id', 'title', 'composition', 'typography', 'interaction', 'source', 'review', 'product_graph', 'previews')


def message(role, text, **fields):
    return {'type': 'response_item', 'payload': {'type': 'message', 'role': role, 'content': [{'type': 'input_text', 'text': text}], **fields}}


class ReviewedDirectionTests(unittest.TestCase):
    """One shared local review with candidates A and B; every case works on a copy of its manifest."""
    @classmethod
    def setUpClass(cls):
        temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temporary.cleanup)
        cls.project = Path(temporary.name).resolve()
        cls.fixture = cls.enterClassContext(selected_direction(cls.project))
        cls.root = cls.fixture.manifest.parent.parent
        cls.data = json.loads(cls.fixture.manifest.read_text())

    def changed(self, candidate, role, name, change):
        """Point one candidate input at an edited copy beside the original."""
        source = Path(candidate[role]['path'])
        target = source.with_name(name)
        target.write_text(change(source.read_text()))
        candidate[role] = directions.pin(target)

    def refused(self, *cases, **options):
        for expected, change in cases:
            data = copy.deepcopy(self.data)
            change(data, data['candidates'][0])
            for item in data['candidates']:
                if item.pop('unsigned', None) is None:
                    item['sha256'] = directions.digest({key: item[key] for key in SIGNED})
            with self.subTest(expected), self.assertRaisesRegex(ValueError, expected):
                directions.validate_draft(self.fixture.manifest, _data=data, **{'require_agent_review': False, **options})

    def test_every_candidate_shows_its_content_notes_palette_and_sizes(self):
        def graph(change):
            def edit(text):
                value = json.loads(text)
                change(value)
                return json.dumps(value)
            return lambda data, item: self.changed(item, 'product_graph', 'changed-graph.json', edit)

        def content(rows):
            return lambda data, item: data.update(content=directions.pin(write(self.root / 'changed-content.json', {'required_text': rows})))
        self.refused(
            ('would be rejected by production', graph(lambda value: value['nodes'][0].update(type='wish'))), ('Draft semantic notes invalid', lambda d, c: self.changed(c, 'review', 'no-notes.html', lambda text: '<p>planned</p>')),
            ('palette/token roles not visibly reviewed', lambda d, c: self.changed(c, 'review', 'no-palette.html', lambda text: text.split('</section>')[0] + '</section>')),
            ('omits shared representative content: Buy a ticket', content(['Fixture title', 'Buy a ticket'])), ('needs at least two actual text anchors', content(['Fixture title'])),
            ('mobile and desktop visible direction artifacts', lambda d, c: c['previews'].pop()), ('raster viewport differs', lambda d, c: c['previews'][0].update(width=391)), ('Invalid comparable direction viewport', lambda d, c: c['previews'][0].update(viewport='desktop') or c['previews'][1].update(viewport='mobile')),
            ('definition/hash changed', lambda d, c: c.update(title='Renamed', unsigned=True)))

    def test_alternatives_differ_in_substance(self):
        def second(**fields):
            return lambda data, item: data['candidates'][1].update({key: copy.deepcopy(item[key]) for key in fields})
        self.refused(
            ('materially distinguish composition', second(typography=1)), ('Cosmetic duplicate source/interaction', second(source=1, review=1)), ('cosmetic direction images', second(previews=1)),
            ('compare requires two or three', lambda d, c: d['candidates'].pop()), ('compare requires two or three', lambda d, c: d.update(mode='panel')), ('literal request basis', lambda d, c: d.update(mode='direct', candidates=[c])),
            ('Explicit local/figma review destination', lambda d, c: d.update(review_destination='web')))

        def wider(data, item):
            from PIL import Image
            path = self.root / 'wide.png'
            Image.new('RGB', (1441, 900), 'black').save(path)
            item['previews'][1].update(width=1441, file=directions.pin(path))
        self.refused(('same representative viewport', wider))

        def damaged(data, item):
            preview = item['previews'][0]
            raw, path = bytearray(Path(preview['file']['path']).read_bytes()), self.root / 'damaged.png'
            raw[60] ^= 255
            path.write_bytes(raw)
            preview.update(file=directions.pin(path))
        self.refused(('The image damaged.png is damaged', damaged))

    def test_the_agent_review_names_every_current_candidate(self):
        original = json.loads(Path(self.data['agent_review']['path']).read_text())

        def review(change):
            def edit(data, item):
                record = copy.deepcopy(original)
                change(record)
                data['agent_review'] = directions.pin(write(self.root / 'changed-review.json', record))
            return edit
        self.refused(('Current concrete agent review', review(lambda r: r.update(role='user'))), ('must inspect every actual direction', review(lambda r: r['candidates'].pop())),
                     ('Generic/stale agent judgement', review(lambda r: r['candidates'][0].update(composition=' '))), require_agent_review=True)
        page = Path(self.data['review_surface']['path'])
        other = page.with_name('other.html')
        other.write_text(page.read_text() + '<p>Approved</p>')
        self.refused(('Displayed review surface differs', lambda d, c: d.update(review_surface=directions.pin(other))), require_agent_review=True)

    def test_a_draft_needs_real_inputs_and_writes_nothing_when_refused(self):
        spec = {'content': self.data['content'], 'candidates': [{**{key: item[key] for key in ('id', 'title', 'composition', 'typography', 'interaction')}, 'source': item['source']['path'], 'review': item['review']['path'], 'graph': item['product_graph']['path'],
                                                                'previews': [{'viewport': p['viewport'], 'width': p['width'], 'height': p['height'], 'path': p['file']['path']} for p in item['previews']]} for item in self.data['candidates']]}
        empty = self.root / 'empty.md'
        empty.write_text(' \n')
        link = self.root / 'link.md'
        link.symlink_to(self.data['brief']['path'])
        layout = write(self.root / 'layout.json', {'candidates': []})
        other = write(self.root / 'other-layout.json', {'candidates': [1]})
        out = self.root / 'refused'
        brief, research = self.data['brief']['path'], self.data['research']['path']
        for expected, arguments, extra, options in (
                ('must stay inside selected project', (brief, research, self.project.parent / 'outside'), {}, {}), ('is a symlink', (link, research, out), {}, {}), ('precedes direction candidates', (brief, empty, out), {}, {}),
                ('Mode must be direct or compare', (brief, research, out), {}, {'mode': 'panel'}), ('differs from exact supplied pin', (brief, research, out), {'native_layout': {'path': str(layout), 'sha256': '0' * 64}}, {}),
                ('target/layout references disagree', (brief, research, out), {'native_layout': str(layout), 'native_target': {'layout': {'path': str(other)}}}, {})):
            with self.subTest(expected), self.assertRaisesRegex(ValueError, expected):
                directions.create_draft(self.project, *arguments[:2], {**spec, **extra}, arguments[2], review_destination='local', **options)
            self.assertFalse(out.exists())
        created = directions.create_draft(self.project, brief, research, {**spec, 'native_target': {'layout': {'path': str(layout)}}}, self.root / 'reviewed', review_destination='local', judgement=self.data['agent_review']['path'])
        self.assertEqual(created['workflow_symbol'], 'WAIT_SELECTION')
        written = json.loads(Path(created['manifest']).read_text())
        self.assertEqual((written['native_layout'], written['native_target']), (directions.pin(layout), {'layout': directions.pin(layout)}))
        write(Path(created['manifest']), {**written, 'workflow_state': 'research', 'workflow_symbol': 'RESEARCH'})
        with self.assertRaisesRegex(ValueError, 'cannot bypass the canonical candidate phase'):
            directions.review_draft(created['manifest'], self.data['agent_review']['path'])

    def test_records_must_be_pinned_and_workflow_files_in_step(self):
        for record, base in (({}, None), ('brief.md', None), ({'path': 'brief.md', 'sha256': ''}, None)):
            with self.subTest(record), self.assertRaisesRegex(ValueError, 'path/hash record|source base'):
                directions.current(record, base)
        with patch('sync_workflow.check', return_value=['drift']), self.assertRaisesRegex(ValueError, 'consumers drift'):
            directions.assert_workflow_sync()

    def test_a_guard_reports_the_branch_that_was_really_declared(self):
        evidence = {'draft': str(self.fixture.manifest), 'selection': str(self.fixture.selection_path)}
        self.assertEqual(directions._resolver(Guard.NON_FIGMA_SCOPE, evidence).authority, 'controller')
        for guard, expected in ((Guard.FIGMA_REVIEW_SCOPE, 'contradicts declared destination'), (Guard.TECHNICAL_SCOPE, 'No trusted executable verifier')):
            with self.subTest(expected), self.assertRaisesRegex(ValueError, expected):
                directions._resolver(guard, evidence)
        concept = directions.pin(self.data['brief']['path'])
        selected = directions.require_selected(self.fixture.selection_path)
        pins = {key: selected[key] for key in ('selection_sha256', 'candidate_sha256', 'workflow_graph_sha256')}
        batch = {'design_selection': {**pins, 'product_graph_sha256': selected['product_graph']['sha256']}, 'concept': concept}
        with self.assertRaisesRegex(ValueError, 'planned batch roles required'):
            directions._resolver(Guard.BATCH_CURRENT, {**evidence, 'batch': batch})

    def test_production_steps_need_every_file_of_their_branch(self):
        selection = self.fixture.selection_path
        admitted = directions.guard_production(selection, event=Event.IMPLEMENT)
        self.assertEqual((admitted['state'], admitted['effect_status']), (State.IMPLEMENTATION.value, 'admitted-not-executed'))
        for expected, options in (('differs from exact user-selected', {'product_graph': self.data['brief']['path']}), ('requires actual reviewed Figma draft', {'event': Event.HANDOFF_NATIVE}),
                                  ('native readback and resolved strict contract', {'event': Event.IMPLEMENT, 'native_readback': 'readback.json'}), ('batch and returned asset files', {'event': Event.IMPLEMENT, 'batch_path': 'batch.json'}),
                                  ('lacks an executable normal verifier', {'event': Event.SELECT})):
            with self.subTest(expected), self.assertRaisesRegex(directions.SelectionRequired, expected):
                directions.guard_production(selection, **options)

    def test_a_native_contract_keeps_the_meaning_of_the_chosen_graph(self):
        selection = self.fixture.selection_path
        readback = write(self.root / 'readback.json', {'pageId': '1:1', 'nodes': []})
        for expected, contract in (('differs from selected immutable design graph', {'annotation_contract': {'product_graph': {}}}), ('foundation meaning differs', {'design_foundations': {'roles': []}}), ('foundation evidence missing', {'page_id': '1:1'})):
            with self.subTest(expected), self.assertRaisesRegex(ValueError, expected):
                directions.verify_native(selection, readback, write(self.root / 'contract.json', contract))

    def test_status_names_what_blocks_the_review(self):
        def status(name, change, **options):
            data = copy.deepcopy(self.data)
            change(data)
            return directions.status(write(self.fixture.manifest.with_name(name), data), **options)['review']
        for blocker, change in (('graph-drift', lambda d: d.update(workflow_graph_sha256='0' * 64)), ('invalid-input', lambda d: d.update(project_root=str(self.project / 'other'))), ('invalid-input', lambda d: d['brief'].update(sha256='short')),
                                ('missing-input', lambda d: d['research'].update(path='gone.md')), ('stale-input', lambda d: d['content'].update(sha256='0' * 64)), ('invalid-review', lambda d: d.update(workflow_state='selected')),
                                ('invalid-review', lambda d: d.update(workflow_state='selection-ready')), ('invalid-native-review', lambda d: d.update(native_review={'readback': d['brief']}))):
            with self.subTest(blocker):
                report = status('blocked.json', change)
                self.assertIn(blocker, report['blockers'])
                self.assertEqual(report['next_action'], 'review-again')
        self.assertIn('invalid-input', status('blocked.json', lambda d: None, readback_path='readback.json')['blockers'])

        def unreviewed(data):
            data.update(workflow_state='selection-ready')
            for role in ('agent_review', 'review_surface', 'comparison_image'):
                data.pop(role)
        self.assertEqual(status('blocked.json', unreviewed)['next_action'], 'review')

        def layouts(data, **fields):
            first = write(self.root / 'status-layout.json', {'candidates': [], **fields})
            second = write(self.root / 'status-other.json', {'candidates': []})
            data.update(native_layout=directions.pin(first), native_target={'layout': directions.pin(second)})
        self.assertIn('invalid-input', status('blocked.json', layouts)['blockers'])
        with self.assertRaisesRegex(ValueError, 'Not a direction review manifest'):
            directions.status(write(self.root / 'foreign.json', {'schema': 'other'}))


class DecisionRefusalTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.project = Path(temporary.name).resolve()
        self.f = self.enterContext(selected_direction(self.project))

    def record(self):
        return directions.record_selection(self.f.manifest, self.f.user_event, self.f.selection_path)

    def test_a_choice_replaces_only_its_own_untouched_record(self):
        selection = json.loads(self.f.selection_path.read_text())
        with self.assertRaisesRegex(ValueError, 'review-owned selection.json endpoint'):
            directions.record_selection(self.f.manifest, self.f.user_event, self.project / 'selection.json')
        for expected, change in (('foreign selection data', {'schema': 'notes-v1'}), ('Foreign/forged prior selection', {'self_path': 'elsewhere'}), ('history was rewritten', {'human': {**selection['human'], 'prefix_sha256': '0' * 64}})):
            write(self.f.selection_path, {**selection, **change})
            with self.subTest(expected), self.assertRaisesRegex(ValueError, expected):
                self.record()
        write(self.f.selection_path, {**selection, 'candidate_sha256': '0' * 64})
        self.assertEqual(self.record()['candidate_id'], 'A')
        self.assertTrue(list((self.f.selection_path.parent / 'history').glob('*.json')))

    def test_only_the_active_record_of_this_project_counts(self):
        selection = json.loads(self.f.selection_path.read_text())
        with self.assertRaisesRegex(directions.SelectionRequired, 'different project'):
            directions.require_selected(self.f.selection_path, self.project / 'other')
        with self.assertRaisesRegex(directions.SelectionRequired, 'user-selected direction required'):
            directions.require_selected(None)
        copied = write(self.project / 'selection.json', {**selection, 'self_path': str(self.project / 'selection.json')})
        with self.assertRaisesRegex(directions.SelectionRequired, 'active review-owned'):
            directions.require_selected(copied)
        for expected, change in (('Archived/copied', {'self_path': 'elsewhere'}), ('Unknown/stale selection', {'workflow_graph_sha256': '0'}), ('exact candidate/hash mismatch', {'candidate_id': 'B'})):
            write(self.f.selection_path, {**selection, **change})
            with self.subTest(expected), self.assertRaisesRegex(directions.SelectionRequired, expected):
                directions.require_selected(self.f.selection_path)
        data = json.loads(self.f.manifest.read_text())
        data.update(workflow_state='selection-ready', workflow_symbol='SELECTION_READY')
        shown = directions._write_surface(data, self.f.manifest.parent)
        write(self.f.manifest, {**data, 'review_surface': directions.pin(shown['review_page']), 'comparison_image': directions.pin(shown['comparison_image'])})
        write(self.f.selection_path, {**selection, 'draft': directions.pin(self.f.manifest)})
        with self.assertRaisesRegex(directions.SelectionRequired, 'no longer admitted'):
            directions.require_selected(self.f.selection_path)
        with self.assertRaisesRegex(ValueError, 'does not admit user selection from this phase'):
            self.record()

    def test_a_direct_request_must_be_literal_current_and_in_the_brief(self):
        manifest, _ = make_direct(self.f)
        draft = directions.validate_draft(manifest)
        with self.assertRaisesRegex(ValueError, 'requires admit-direct'):
            directions._human(draft, self.f.user_event)
        request = draft['data']['direct_instruction']['request_text']
        outside = self.project.parent / (self.project.name + '-reference.md')
        outside.write_text('Reference')
        self.addCleanup(outside.unlink)
        policy = 'Create one direction for Fixture title without comparison. Follow the direction policy.'
        brief = {'artifact': 'brief', 'excerpt': request}
        for expected, change in (
                ('one-direction protocol', lambda d: d.update(mode='compare')), ('Actual specific design request', lambda d: d['direct_instruction'].update(request_text='Continue')), ('conditional workflow policy', lambda d: d['direct_instruction'].update(request_text=policy)),
                ('must occur in the current brief', lambda d: d['direct_instruction'].update(request_text=request + ' Now.')), ('needs current brief lineage', lambda d: d['direct_instruction'].update(anchors=[])),
                ('escapes declared project root', lambda d: d['direct_instruction'].update(anchors=[brief, {'artifact': 'reference', 'record': directions.pin(outside)}])),
                ('anchor missing from current artifact', lambda d: d['direct_instruction'].update(anchors=[{'artifact': 'brief', 'excerpt': 'Absent text'}])), ('must include the literal actual design request', lambda d: d['direct_instruction'].update(anchors=[{'artifact': 'brief', 'excerpt': 'Local HTML only.'}]))):
            changed = copy.deepcopy(draft)
            change(changed['data'])
            with self.subTest(expected), self.assertRaisesRegex(ValueError, expected):
                directions._direct_human(changed, self.f.user_event)
        with self.f.user_event.open('a') as stream:
            stream.write(json.dumps(message('user', request)) + '\n')
        human, _ = directions._direct_human(draft, self.f.user_event)
        with self.assertRaisesRegex(ValueError, 'instruction or design approval changed'):
            directions._direct_human(draft, self.f.user_event, expected={**human, 'text_sha256': '0'})

        out = manifest.parent / 'selection.json'
        with self.assertRaisesRegex(ValueError, 'review-owned selection.json endpoint'):
            directions.record_direct_admission(manifest, self.f.user_event, self.project / 'selection.json')
        out.mkdir()
        with self.assertRaises((ValueError, OSError)):
            directions.record_direct_admission(manifest, self.f.user_event, out)
        out.rmdir()
        admitted = directions.record_direct_admission(manifest, self.f.user_event, out)
        self.assertEqual(directions.record_direct_admission(manifest, self.f.user_event, out), admitted)
        record = json.loads(out.read_text())
        write(out, {**record, 'packet_sha256': '0' * 64})
        with self.assertRaisesRegex(directions.SelectionRequired, 'authority/mode/packet changed'):
            directions.require_selected(out)
        write(out, record)
        directions.reselect(out)
        revoked = json.loads(out.read_text())
        write(out, {**revoked, 'self_path': 'elsewhere'})
        with self.assertRaisesRegex(ValueError, 'Foreign or stale direct admission revocation'):
            directions.record_direct_admission(manifest, self.f.user_event, out)

    def test_the_precheck_explains_why_a_request_is_no_authority(self):
        request = 'Create one direction for the note reader without comparison.'
        brief = self.project / 'brief.md'
        policy = 'Create one direction for the note reader without comparison. Follow the direction policy.'
        native = 'Create one direction for the note reader without comparison. Do not use Figma.'
        brief.write_text('\n'.join((policy, native)))
        self.f.user_event.write_text(json.dumps(message('user', request)) + '\n')
        for expected, arguments in (('Unsupported review destination', {'review_destination': 'web'}), ('Brief file not found', {'brief': self.project / 'gone.md'}), ('generic continuation is not authority', {'request': 'Continue'}), ('generic continuation is not authority', {'request': ' '}),
                                    ('conditional workflow policy', {'request': policy}), ('excludes native Figma work', {'request': native, 'review_destination': 'figma'}), ('must occur in the current brief', {'request': request.replace('note', 'ticket')})):
            result = directions.precheck_direct_authority(arguments.get('brief', brief), self.f.user_event, request_text=arguments.get('request', request), review_destination=arguments.get('review_destination', 'local'))
            with self.subTest(expected):
                self.assertFalse(result['passed'])
                self.assertIn(expected, result['blocked_reason'])


class QuestionReplyTests(unittest.TestCase):
    def test_every_answer_form_of_the_host_is_read(self):
        for output, expected in (('not json', []), (json.dumps({'choice': {'answers': ['A', 1]}}), [('choice', ['A'], None)]), ({'answers': {'choice': ['A', 'B']}}, [('choice', ['A', 'B'], None)]), ({'choice': 'A', '': 'B', 'other': 3}, [('choice', ['A'], None)]),
                                 ([{'questionItemId': 'choice', 'answer': 'A', 'question': 'Which?'}, {'questionItemId': 'choice', 'answer': 1}, 'A'], [('choice', ['A'], 'Which?')]), (7, [])):
            with self.subTest(output=output):
                self.assertEqual(directions_transcript._parse_question_output(output), expected)

    def test_an_answer_counts_only_for_its_own_question_and_options(self):
        questions = {'choice': {'question': 'Which?', 'options': ['A', {'label': 'Poster', 'description': 'One large title'}]}, 'free': {'title': 'Why?'}}
        for pairs, expected in (([('gone', ['Poster'], None)], ([], ())), ([('choice', ['Poster'], 'Another?')], ([], ())), ([('choice', [' ', 'A'], 'Which?')], ([], ())), ([('choice', ['One large title'], 'Which?')], (['One large title', 'Poster'], ('choice',))),
                                ([('free', ['Calm', 'Calm'], 'Why?')], (['Calm'], ('free',)))):
            with self.subTest(pairs=pairs):
                self.assertEqual(directions_transcript._correlate_question_answers(questions, pairs, check_question_text=True), expected)


if __name__ == '__main__':
    unittest.main()
