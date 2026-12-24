"""Present a Claude Code conversation as the Codex records that directions_transcript.py checks.

Only what a person sent counts as a user turn: a typed message, a message typed while Claude worked, or an answer on a question
card. Notices, other sessions, scheduled prompts, summaries, hook text and subagents do not. A turn that was rewound is left out.
"""
import json
from pathlib import Path


def _records(path):
    with Path(path).open('rb') as stream:
        for line in stream:
            try:
                record = json.loads(line)
            except ValueError:
                continue
            if isinstance(record, dict):
                yield record


def live_turns(path):
    """The IDs of the records that the conversation still holds, or None when Claude Code did not write this file."""
    parents, last = {}, None
    for record in _records(path):
        if 'payload' in record or not isinstance(record.get('uuid'), str) or not record.get('sessionId') or record.get('isSidechain'):
            continue
        last = record['uuid']
        # A compaction starts a new chain. The last message it kept is always in the file; the logical parent often is not.
        kept = (record.get('compactMetadata') or {}).get('preservedSegment') or {}
        parents[last] = record.get('parentUuid') or kept.get('tailUuid') or record.get('logicalParentUuid')
    if last is None:
        return None
    live = set()
    while last and last not in live:
        live.add(last)
        last = parents.get(last)
    return live


def _text(content):
    if isinstance(content, str):
        return content
    blocks = [block.get('text') or '' for block in content or [] if isinstance(block, dict) and block.get('type') == 'text']
    return '\n'.join(text for text in blocks if not text.lstrip().startswith('<system-reminder>'))


def _message(role, content, phase=None):
    return {'type': 'message', 'role': role, 'phase': phase, 'content': [{'text': _text(content)}]}


def _payloads(record):
    kind, message = record.get('type'), record.get('message') or {}
    content = message.get('content')
    blocks = [block for block in content if isinstance(block, dict)] if isinstance(content, list) else []
    if kind == 'attachment':
        sent = record.get('attachment') or {}
        if sent.get('type') == 'queued_command' and (sent.get('origin') or {}).get('kind') == 'human':
            yield _message('user', sent.get('prompt'))
    elif kind == 'assistant':
        for block in blocks:
            if block.get('type') == 'text':
                yield _message('assistant', [block], 'final_answer' if message.get('stop_reason') == 'end_turn' else None)
            elif block.get('type') == 'tool_use' and block.get('name') == 'AskUserQuestion':
                questions = (block.get('input') or {}).get('questions')
                asked = [{**row, 'id': row.get('question')} for row in questions if isinstance(row, dict)] if isinstance(questions, list) else []
                yield {'type': 'function_call', 'name': 'request_user_input', 'call_id': block.get('id'),
                       'arguments': json.dumps({'questions': asked}, ensure_ascii=False)}
    elif kind == 'user':
        result = next((block for block in blocks if block.get('type') == 'tool_result'), None)
        if result is not None:
            reply = record.get('toolUseResult')
            if isinstance(reply, dict) and isinstance(reply.get('answers'), dict) and not result.get('is_error'):
                yield {'type': 'function_call_output', 'call_id': result.get('tool_use_id'),
                       'output': json.dumps({'answers': reply['answers']}, ensure_ascii=False)}
        elif record.get('turnOrigin') == 'human' and not record.get('isMeta') and not record.get('isCompactSummary'):
            yield _message('user', content)


def codex_records(record, live):
    """The Codex form of one line of the file. Most lines have none."""
    if record.get('uuid') in live:
        for payload in _payloads(record):
            yield {'type': 'response_item', 'timestamp': record.get('timestamp'), 'payload': payload}
