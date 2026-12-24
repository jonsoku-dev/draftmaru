"""Design approval from a Claude Code conversation. Synthetic histories in the record format of Claude Code 2.1.358."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'tools'), str(ROOT / 'tests')]
import design_directions as directions
import directions_transcript
from test_app_approval import REQUEST, reviewed

HUMAN = {'turnOrigin': 'human', 'origin': {'kind': 'human'}}


class Chat:
    """Writes one conversation. Each record follows the one before it, unless `after` names another."""

    def __init__(self, path):
        self.path, self.last, self.count = path, None, 0

    def add(self, kind, after=None, **fields):
        self.count += 1
        record = {'parentUuid': after or self.last, 'isSidechain': False, 'type': kind, 'uuid': f'u{self.count}',
                  'timestamp': '2026-12-11T04:00:00Z', 'sessionId': self.path.stem, **fields}
        with self.path.open('a') as stream:
            stream.write(json.dumps(record) + '\n')
        self.last = record['uuid']
        return self.last

    def user(self, text, after=None, **fields):
        return self.add('user', after, message={'role': 'user', 'content': text}, **(fields or HUMAN))

    def assistant(self, text, stop='end_turn'):
        return self.add('assistant', message={'role': 'assistant', 'stop_reason': stop, 'content': [{'type': 'text', 'text': text}]})

    def question(self, question, options, answer, tool='AskUserQuestion', **result):
        asked = [{'question': question, 'options': [{'label': label, 'description': ''} for label in options]}]
        self.add('assistant', message={'role': 'assistant', 'stop_reason': 'tool_use', 'content': [
            {'type': 'tool_use', 'id': f'call{self.count}', 'name': tool, 'input': {'questions': asked}}]})
        self.add('user', message={'role': 'user', 'content': [
            {'type': 'tool_result', 'tool_use_id': f'call{self.count - 1}', 'content': 'answered', **result}]},
            toolUseResult={'questions': asked, 'answers': {question: answer}})


@contextmanager
def chat():
    with reviewed() as (manifest, transcript, out, presentation), patch.dict(os.environ):
        os.environ.pop('CODEX_THREAD_ID', None)
        os.environ['CLAUDE_CODE_SESSION_ID'] = 'claude-session'
        yield Chat(transcript.with_name('claude-session.jsonl')), manifest, out, presentation


class ClaudeTranscriptTests(unittest.TestCase):
    def test_a_person_approves_the_presented_design(self):
        with chat() as (talk, manifest, out, presentation):
            talk.user([{'type': 'text', 'text': '<system-reminder>context</system-reminder>'}, {'type': 'text', 'text': REQUEST}])
            talk.assistant(presentation)
            with self.assertRaises(ValueError):
                directions.record_direct_admission(manifest, talk.path, out)
            talk.user('시안 확정')
            self.assertEqual(directions.record_direct_admission(manifest, talk.path, out)['authority'], 'direct-user-instruction')

    def test_the_request_may_be_an_answer_on_a_question_card(self):
        with chat() as (talk, manifest, out, presentation):
            talk.question('What should I make?', [REQUEST, 'Nothing'], REQUEST)
            talk.assistant(presentation)
            talk.user('시안 확정')
            self.assertTrue(directions.record_direct_admission(manifest, talk.path, out))

    def test_text_that_no_person_sent_approves_nothing(self):
        for name, fields in {'program': {'turnOrigin': 'sdk'}, 'no origin': {'origin': None}, 'hook text': {**HUMAN, 'isMeta': True},
                             'summary': {**HUMAN, 'isCompactSummary': True}, 'subagent': {**HUMAN, 'isSidechain': True},
                             'other session': {'turnOrigin': 'peer', 'origin': {'kind': 'peer'}},
                             'notice': {'turnOrigin': 'task_notification', 'origin': {'kind': 'task-notification'}}}.items():
            with self.subTest(name), chat() as (talk, manifest, out, presentation):
                talk.user(REQUEST)
                talk.assistant(presentation)
                talk.user('시안 확정', **fields)
                with self.assertRaises(ValueError):
                    directions.record_direct_admission(manifest, talk.path, out)
                self.assertFalse(out.exists())

    def test_only_the_answer_of_a_question_card_counts(self):
        for name, change in {'another tool': {'tool': 'mcp__other__ask'}, 'failed call': {'is_error': True}}.items():
            with self.subTest(name), chat() as (talk, manifest, out, presentation):
                talk.question('What should I make?', [REQUEST], REQUEST, **change)
                talk.assistant(presentation)
                talk.user('시안 확정')
                with self.assertRaises(ValueError):
                    directions.record_direct_admission(manifest, talk.path, out)

    def test_a_design_shown_before_more_work_is_not_a_presentation(self):
        with chat() as (talk, manifest, out, presentation):
            talk.user(REQUEST)
            talk.assistant(presentation, stop='tool_use')
            talk.user('시안 확정')
            with self.assertRaises(ValueError):
                directions.record_direct_admission(manifest, talk.path, out)

    def test_a_message_typed_while_claude_works_takes_the_approval_back(self):
        with chat() as (talk, manifest, out, presentation):
            talk.user(REQUEST)
            talk.assistant(presentation)
            talk.user('시안 확정')
            sent = {'type': 'queued_command', 'commandMode': 'prompt', 'prompt': '개발은 보류해줘'}
            talk.add('attachment', attachment=sent)  # A program queued this one.
            self.assertTrue(directions._direct_human(directions.validate_draft(manifest), talk.path))
            talk.add('attachment', attachment={**sent, 'origin': {'kind': 'human'}})
            with self.assertRaises(ValueError):
                directions.record_direct_admission(manifest, talk.path, out)

    def test_a_rewound_approval_does_not_count_and_compaction_keeps_one(self):
        with chat() as (talk, manifest, out, presentation):
            talk.user(REQUEST)
            shown = talk.assistant(presentation)
            talk.user('시안 확정')
            talk.add('system', parentUuid=None, logicalParentUuid=talk.last, subtype='compact_boundary')
            self.assertTrue(directions._direct_human(directions.validate_draft(manifest), talk.path))
            # Claude Code often names a logical parent that it never wrote. The last message it kept is in the file.
            talk.add('system', parentUuid=None, logicalParentUuid='00000000-0000-4000-8000-000000000000', subtype='compact_boundary',
                     compactMetadata={'preservedSegment': {'tailUuid': talk.last}})
            self.assertTrue(directions._direct_human(directions.validate_draft(manifest), talk.path))
            talk.user('현재 상태 알려줘', after=shown)
            with self.assertRaises(ValueError):
                directions.record_direct_admission(manifest, talk.path, out)

    def test_the_approval_belongs_to_this_conversation(self):
        with chat() as (talk, manifest, out, presentation):
            talk.user(REQUEST)
            talk.assistant(presentation)
            talk.user('시안 확정')
            with patch.dict(os.environ, CLAUDE_CODE_SESSION_ID='another'), self.assertRaisesRegex(ValueError, 'this conversation'):
                directions.record_direct_admission(manifest, talk.path, out)

    def test_each_host_has_its_own_record_folder(self):
        home = Path.home()
        self.assertEqual(directions.user_record_root(home / '.claude/projects/app/x.jsonl'), home / '.claude/projects')
        for other in (home / '.codex/sessions/x.jsonl', home / '.claude/projects/../x.jsonl', '/tmp/x.jsonl'):
            self.assertEqual(directions.user_record_root(other), home / '.codex/sessions')

    def test_a_codex_file_is_read_as_before(self):
        with reviewed() as (_, transcript, _, _):
            self.assertEqual([row['role'] for row in directions_transcript._messages(transcript)], ['assistant', 'user', 'user'])


if __name__ == '__main__':
    unittest.main()
