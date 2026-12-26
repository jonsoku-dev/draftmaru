"""Managed transcript parsing, presentation checks, and human/direct admission."""
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
from urllib.parse import parse_qs, urlsplit

import claude_transcript
import private_io
import workflow
from workflow import Event, Guard, State, VerifiedFact


def _facade():
    import design_directions
    return design_directions


def _parse_question_output(raw_output):
    """Parse structured answers from a request_user_input function_call_output."""
    parsed = raw_output
    if isinstance(parsed, str):
        try:
            parsed = json.loads(parsed)
        except ValueError:
            return []
    pairs = []
    if isinstance(parsed, list):
        for item in parsed:
            if isinstance(item, dict) and isinstance(item.get('questionItemId'), str) and item['questionItemId']:
                ans = item.get('answer')
                if isinstance(ans, str):
                    pairs.append((item['questionItemId'], [ans], item.get('question')))
        return pairs
    if isinstance(parsed, dict):
        source = parsed.get('answers') if isinstance(parsed.get('answers'), dict) else parsed
        for qid, val in source.items():
            if not isinstance(qid, str) or not qid:
                continue
            if isinstance(val, dict) and isinstance(val.get('answers'), list):
                values = [v for v in val['answers'] if isinstance(v, str)]
            elif isinstance(val, list):
                values = [v for v in val if isinstance(v, str)]
            elif isinstance(val, str):
                values = [val]
            else:
                values = []
            if values:
                pairs.append((qid, values, None))
    return pairs


def _correlate_question_answers(questions_by_id, pairs, *, check_question_text=False):
    """Return exact matched label/description/answer texts only for declared questions & options."""
    matched = []
    matched_qids = []
    for qid, values, q_text in pairs:
        q = questions_by_id.get(qid)
        if not isinstance(q, dict):
            continue
        if check_question_text and isinstance(q_text, str) and q_text.strip():
            allowed_prompts = {q.get(k).strip() for k in ('question', 'title') if isinstance(q.get(k), str) and q.get(k).strip()}
            if allowed_prompts and q_text.strip() not in allowed_prompts:
                continue
        options = q.get('options')
        has_options = isinstance(options, list) and any(isinstance(o, dict) for o in options)
        for val in values:
            needle = val.strip()
            if not needle:
                continue
            if has_options:
                for opt in options:
                    if not isinstance(opt, dict):
                        continue
                    label = opt.get('label') if isinstance(opt.get('label'), str) else ''
                    desc = opt.get('description') if isinstance(opt.get('description'), str) else ''
                    if needle in {label.strip(), desc.strip()} - {''}:
                        matched_qids.append(qid)
                        for candidate_text in (needle, label.strip(), desc.strip()):
                            if candidate_text and candidate_text not in matched:
                                matched.append(candidate_text)
                        break
            else:
                matched_qids.append(qid)
                if needle not in matched:
                    matched.append(needle)
    return matched, tuple(dict.fromkeys(matched_qids))


def _picks(pairs, qids):
    return [value.strip() for qid, values, _ in pairs if qid in qids for value in values if value.strip()]


def _stops(message, figma, said=None):
    """The user stops the work, forbids it or leaves out Figma.

    The host wrote the description of an option on a card. There "Do not build dark mode" is no ban of the work, but a plain stop counts."""
    from design_intent import authoring_held, work_banned
    from review_destination import bans_figma
    said = said or message.get('question_picks') or [message['text']]
    return (any(authoring_held(t) for t in [*said, *message.get('question_reply_matches', [])])
            or any(work_banned(t) or figma and bans_figma(t) for t in said))


def _doubtful(said, figma):
    from design_intent import scope_unclear, stop_unclear
    from review_destination import bans_work
    return any(stop_unclear(t) or scope_unclear(t) or figma and bans_work(t) for t in said)


def _require_no_doubt(doubt):
    if doubt:
        raise ValueError(f'This message can mean that the user stops the work or excludes Figma: "{doubt.strip()[:200]}". '
                         'Ask the user once whether to go on with the request. An answer such as "yes" or "go on" clears this, and so does the request or the choice itself')


def _matches_direct_request(message, request):
    needle = request.strip()
    if message.get('question_reply_matches'):
        return any(item.strip() == needle for item in message['question_reply_matches'])
    return message['text'].strip() == needle


_DIRECT_POLICY_RE = re.compile(
    r'\b(?:if|whenever)\s+(?:the\s+)?(?:user|request|brief|direction)\b|(?:workflow|comparison|direction)\s+policy|구체적.{0,8}(?:이면|경우)',
    re.I,
)


# A card can ask about anything, so its question must be the presentation or plainly ask for the choice.
_CHOICE_QUESTION_RE = re.compile(
    r'(?:which|what)\s+(?:exact\s+)?(?:one|direction|candidate|draft|design|concept)(?:\s+(?:'
    r'do\s+you\s+(?:like|prefer|choose|want)(?:\s+(?:best|most))?|'
    r'should\s+(?:i|we)\s+(?:build|use|take|choose|carry\s+forward|(?:go|continue|proceed)\s+with)))?\s*\?|'
    r'(?:어떤|어느)\s*(?:시안|안|방향)(?:으로|을|를)?\s*(?:본제작까지\s*)?(?:진행|선택)\s*(?:할까요|하시겠어요|하시겠습니까)\s*[?？]|'
    r'どの(?:案|方向|デザイン)(?:で|に)(?:進めますか|しますか)\s*[?？]?', re.I)


NOT_A_DIRECT_REQUEST = ('Actual specific design request required; generic continuation is not authority. A direct request asks for one design or names '
                        'a reference, for example "Make one design of the login screen". Ask the user for such a message and keep it in the brief, or use --mode compare')


def _records(path, strict):
    """Each record in Codex form, with the length and the hash of the file up to its end."""
    hasher, offset = hashlib.sha256(), 0
    live = claude_transcript.live_turns(path)
    if live is not None:
        yield {'type': 'session_meta', 'payload': {'id': Path(path).stem}}, offset, hasher
    with Path(path).open('rb') as stream:
        for line in stream:
            offset += len(line)
            hasher.update(line)
            try:
                record = json.loads(line)
            except ValueError:
                if strict:
                    raise ValueError('Incomplete app review history')
                continue
            for item in [record] if live is None else claude_transcript.codex_records(record, live):
                yield item, offset, hasher


def _messages(path, *, app_review=False, include_question_replies=False, check_thread=False):
    calls_by_id = {}
    all_questions_by_id = {}
    thread = os.environ.get('CODEX_THREAD_ID') or os.environ.get('CLAUDE_CODE_SESSION_ID')
    for record, offset, hasher in _records(path, app_review):
        payload = record.get('payload', {})
        if (app_review or check_thread) and record.get('type') == 'session_meta' and thread:
            if payload.get('id') != thread:
                raise ValueError('App approval must belong to this conversation' if app_review else 'Direct authority must belong to this conversation')
        role, text, extra = None, '', {}
        if record.get('type') == 'response_item' and payload.get('type') == 'message':
            role = payload.get('role')
            text = '\n'.join(c.get('text', '') for c in payload.get('content', []) if isinstance(c, dict))
        elif record.get('type') == 'response_item' and payload.get('type') == 'function_call' and payload.get('name', '').split('.')[-1] in ('request_user_input', 'request_user_input_async'):
            role, text = 'assistant', payload.get('arguments', '')
            try:
                arguments = json.loads(text)
            except (TypeError, ValueError):
                arguments = {}
            questions = arguments.get('questions') if isinstance(arguments, dict) and isinstance(arguments.get('questions'), list) else []
            qmap = {}
            for item in questions:
                if isinstance(item, dict) and isinstance(item.get('id'), str) and item['id']:
                    qmap[item['id']] = item
                    all_questions_by_id[item['id']] = item
            call_id = payload.get('call_id')
            if isinstance(call_id, str) and call_id and qmap:
                calls_by_id[call_id] = qmap
        elif record.get('type') == 'response_item' and payload.get('type') == 'function_call_output':
            call_id = payload.get('call_id')
            if isinstance(call_id, str) and call_id in calls_by_id:
                pairs = _parse_question_output(payload.get('output'))
                matched, qids = _correlate_question_answers(calls_by_id[call_id], pairs)
                if matched:
                    role = 'user'
                    text = payload.get('output') if isinstance(payload.get('output'), str) else json.dumps(payload.get('output'), ensure_ascii=False)
                    extra = {'authority_kind': 'request-user-input-reply', 'question_reply_matches': matched,
                             'question_call_id': call_id, 'question_ids': qids, 'question_picks': _picks(pairs, qids),
                             'question_answers': [(calls_by_id[call_id][qid].get('question') or '', values[0].strip())
                                                  for qid, values, _ in pairs if len(values) == 1 and qid in qids]}
        elif record.get('type') == 'event_msg' and payload.get('type') in ('user_message', 'agent_message'):
            role = 'user' if payload['type'] == 'user_message' else 'assistant'
            text = payload.get('message', '')
        if include_question_replies and role == 'user' and not extra:
            wrapped = re.fullmatch(r'<send_user_message_question_reply>\s*(.*?)\s*</send_user_message_question_reply>', text.strip(), re.S)
            if wrapped:
                pairs = _parse_question_output(wrapped.group(1))
                matched, qids = _correlate_question_answers(all_questions_by_id, pairs, check_question_text=True)
                if matched:
                    extra = {'authority_kind': 'request-user-input-reply', 'question_reply_matches': matched,
                             'question_ids': qids, 'question_picks': _picks(pairs, qids)}
                else:
                    role = None
        if role in ('user', 'assistant'):
            item = {'role': role, 'text': text, 'prefix_length': offset, 'prefix_sha256': hasher.hexdigest(),
                    'timestamp': record.get('timestamp'),
                    'tool_call': record.get('type') == 'response_item' and payload.get('type') == 'function_call',
                    'visible_final': record.get('type') == 'response_item' and payload.get('type') == 'message'
                    and role == 'assistant' and payload.get('phase') == 'final_answer'}
            if extra:
                item.update(extra)
            yield item


def _title_choice(candidates, text, *, exact=False):
    """Recognize a leading exact title and a bounded affirmative Korean decision."""
    mentioned = []
    for candidate in candidates:
        names = (candidate['id'], candidate['title'])
        if any(re.search(r'(?<![\w-])' + re.escape(name) + r'(?![A-Za-z0-9_-])', text, re.I) for name in names):
            mentioned.append(candidate)
    if len(mentioned) != 1:
        return None
    candidate = mentioned[0]
    title = re.escape(candidate['title'])
    subject = '(?:' + '|'.join((title, '"' + title + '"', "'" + title + "'", '“' + title + '”', '‘' + title + '’', '「' + title + '」')) + ')'
    decision = (r'(?:선택(?:해\s*줘|해\s*주세요|할게(?:요)?|하겠습니다)|'
                r'(?:본제작(?:까지|으로)?\s*)?진행(?:해\s*줘|해\s*주세요|하자|할게(?:요)?))')
    ending = r'[.!。]?' if exact else r'(?:[.!。]\s*[\s\S]*)?'
    if not re.fullmatch(subject + r'(?:(?:으로|로|을|를)\s*|\s+)' + decision + ending, text):
        return None
    if re.search(r'(?:선택|결정|진행|본제작|제작)[^.!。\n]{0,16}(?:하지\s*(?:마|말)|하지\s*않|보류|취소|나중)', text):
        return None
    if re.search(r'잠깐|보류|취소|아니[,，]|(?:아직|나중)[^.!。\n]{0,12}(?:시작|진행|제작)|둘\s*다|전부\s*(?:같이\s*)?(?:제작|진행)', text):
        return None
    return candidate


def _exact_choice(candidates, text):
    return next((c for c in candidates if re.fullmatch(
        re.escape(c['id']) + r'(?:\s+' + re.escape(c['sha256']) + r')?', text, re.I)), None) or _title_choice(candidates, text, exact=True)


def _questions(arguments):
    """The questions of a card, from the arguments of the call that showed it."""
    try:
        rows = json.loads(arguments)['questions']
    except (KeyError, TypeError, ValueError):
        return []
    return [row['question'] for row in rows if isinstance(row, dict) and isinstance(row.get('question'), str)] if isinstance(rows, list) else []


def _review_time(value):
    if not isinstance(value, str):
        raise ValueError('A dated app review and decision are required')
    stamp = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if stamp.tzinfo is None:
        raise ValueError('Review timestamp needs a timezone')
    return stamp


def _native_presentation(text, candidates, report, observed_at, presented_at):
    """Require labeled links for every candidate in the actual verified native review."""
    if report.get('passed') is not True or not report.get('file_key'):
        return False
    try:
        if _review_time(observed_at) > _review_time(presented_at):
            return False
    except (AttributeError, TypeError, ValueError):
        return False
    visible = re.sub(r'```[\s\S]*?```', '', text).replace('`', '')
    links = re.findall(r'(?<!!)\[([^]\n]+)\]\((https://[^\s<>]+)\)', visible)
    shown = set()
    for label, target in links:
        parsed = urlsplit(target)
        parts = parsed.path.strip('/').split('/')
        if (parsed.hostname not in ('figma.com', 'www.figma.com') or len(parts) < 2 or
                parts[0] not in ('design', 'file') or parts[1] != report['file_key']):
            continue
        nodes = parse_qs(parsed.query).get('node-id', [])
        if len(nodes) != 1:
            continue
        node_id = nodes[0].replace('-', ':')
        for candidate in candidates:
            labels = (candidate['title'], candidate['id'])
            if not any(re.fullmatch(re.escape(name) + r'(?:\s+Figma)?', label.strip(), re.I) for name in labels):
                continue
            if any(row.get('id') == node_id and row.get('key', '').startswith(candidate['id'] + '.')
                   for row in report.get('screens', [])):
                shown.add(candidate['id'])
    return shown == {candidate['id'] for candidate in candidates}


def _compare_prompt(text, data, draft_sha256):
    """Current compare presentation must expose the pinned review and every candidate."""
    visible = re.sub(r'```[\s\S]*?```', '', text).replace('`', '')
    required = [data['review_id'], draft_sha256]
    required.extend(value for candidate in data['candidates'] for value in (candidate['id'], candidate['sha256']))
    required.extend((data['review_surface']['path'], data['comparison_image']['path']))
    return all(value in visible for value in required)


def _persist_admission(path, result, *, replace_identity=None, replace_bytes=None):
    """Create exclusively or replace the exact revoked regular file without following links."""
    path = Path(path)
    if path.is_symlink():
        raise ValueError('Admission endpoint must not be a symlink')
    identity = None
    if replace_identity is not None:
        info = path.lstat()
        identity = (info.st_dev, info.st_ino)
        if not path.is_file() or path.read_bytes() != replace_bytes or identity != replace_identity:
            raise ValueError('Revocation record changed before fresh admission')
    fd, temporary = tempfile.mkstemp(prefix='.' + path.name + '.', dir=path.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as handle:
            json.dump(result, handle, ensure_ascii=False, indent=2)
            handle.write('\n')
            handle.flush()
            os.fsync(handle.fileno())
        if replace_identity is None:
            os.link(temporary, path)
        else:
            info = path.lstat()
            if path.is_symlink() or not path.is_file() or (info.st_dev, info.st_ino) != identity or path.read_bytes() != replace_bytes:
                raise ValueError('Revocation record changed before fresh admission')
            os.replace(temporary, path)
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass


def _app_human(draft, path, expected, *, request=None):
    """Only the current, visible native presentation can authorize app work."""
    from design_intent import later_excluded
    data, manifest = draft['data'], draft['draft']
    report = _facade()._native_review(manifest['path'], data)
    observed = _facade().read(data['native_review']['readback']).get('observed_at')
    candidates = data['candidates']
    instruction = presented = decision = choice = None
    for message in _messages(path, app_review=True, include_question_replies=bool(request)):
        text = message['text'].strip()
        if message['role'] == 'assistant':
            if message['tool_call']:
                presented = None
                # The question of a card can itself present a comparison.
                text = next((q for q in _questions(text) if not request and _compare_prompt(q, data, manifest['sha256'])), None)
            if not (message['visible_final'] or message['tool_call'] and text):
                continue
            # A different final question displaces a pending presentation. A new
            # review also supersedes the decision for the previous presentation.
            presented = None
            if 'figma.com/' not in text and data['review_id'] not in text:
                continue
            decision = None
            if request and not instruction:
                continue
            visible = re.sub(r'```[\s\S]*?```|<!--[\s\S]*?-->|`[^`\n]*figma\.com/[^`\n]*`', '', text)
            if (data['review_id'] in visible and manifest['sha256'] in visible
                    and (request or _compare_prompt(visible, data, manifest['sha256']))
                    and _native_presentation(visible, candidates, report, observed, message['timestamp'])):
                presented = _review_time(message['timestamp'])
                if request and presented < _review_time(instruction['timestamp']):
                    presented = None
            continue
        if request and _matches_direct_request(message, request):
            instruction, presented, decision = message, None, None
            continue
        if message.get('question_reply_matches'):
            if _stops(message, True) or request and any(later_excluded(t) for t in message['question_picks']):
                instruction = presented = decision = None
            answers = [a for q, a in message.get('question_answers', []) if not request and _compare_prompt(q, data, manifest['sha256'])]
            if presented and len(answers) == 1:
                choice = _exact_choice(candidates, answers[0])
                if choice and _review_time(message['timestamp']) >= presented:
                    decision = message
                presented = None
            continue
        if decision and message['text'] == decision['text']:
            # Codex can log one user turn as both an event and a response item.
            continue
        if re.fullmatch(r'(?:(?:진행\s*(?:상황|상태)|현재\s*상태)(?:을|를)?\s*(?:알려\s*(?:줘|주세요))?|'
                        r'(?:계속|알아서)\s*(?:진행)?(?:해\s*(?:줘|주세요)?)?|(?:please\s+)?continue|'
                        r'(?:progress|status)(?:\s+update)?)[.!?。]?', text, re.I):
            continue
        if request and instruction and (_stops(message, True) or later_excluded(text)):
            instruction = presented = None
        decision = None
        if presented is None:
            continue
        if request:
            choice = candidates[0] if re.fullmatch(
                r'(?:(?:이\s*)?(?:시안|디자인)(?:으로|을|를)?\s*확정(?:해\s*(?:줘|주세요)|할게요?|합니다)?|'
                r'(?:I )?approve (?:the |this )?design|(?:the|this) design is (?:final|approved)|'
                r'(?:この)?デザイン(?:を|で)?確定(?:します|して(?:ください|下さい))?)[.!。]?', text, re.I) else None
        else:
            choice = _exact_choice(candidates, text)
        if choice and _review_time(message['timestamp']) >= presented:
            decision = message
        presented = None
    if not decision:
        raise _facade().SelectionRequired('Present the current verified Figma review again, then wait for ' +
                                ('시안 확정, Approve design or デザイン確定' if request else 'one exact candidate selection'))
    answer = instruction or decision
    result = {'path': str(path), 'prefix_length': answer['prefix_length'], 'prefix_sha256': answer['prefix_sha256'],
              'text_sha256': hashlib.sha256(answer['text'].encode()).hexdigest(), 'candidate_id': choice['id']}
    if request:
        result['approval'] = {field: decision[field] for field in ('prefix_length', 'prefix_sha256')}
    if expected is not None and result != expected:
        raise ValueError('App design decision or managed history changed')
    return result, choice


def _human(draft, source, *, expected=None):
    path = Path(source).absolute()
    if not path.resolve().is_relative_to(_facade().user_record_root(path).resolve()) or path.is_symlink() or not path.is_file():
        raise ValueError('Actual managed user-turn evidence required; self-written approval declarations are not admitted')
    data, draft_pin = draft['data'], draft['draft']
    if data.get('mode') == 'direct':
        raise ValueError('A direct review requires admit-direct, not a candidate selection')
    if 'brief' in data and _facade()._app_review(data):
        return _app_human(draft, path, expected)
    from design_intent import goes_on
    figma, doubt, ended = data.get('review_destination') == 'figma', None, ''
    messages = _messages(path)
    presented, answer, recorded, revoked_at = False, None, None, 0
    native_report, native_anchor, observed_at = None, False, None
    actual_questions = set()
    by_id = {c['id'].casefold(): c for c in data['candidates']}

    def shows_figma(text, shown_at):
        nonlocal native_report, observed_at
        if 'figma.com/' not in text or not data.get('native_review'):
            return False
        if native_report is None:
            native_report = _facade()._native_review(draft_pin['path'], data)
            observed_at = _facade().read(data['native_review']['readback']).get('observed_at')
        return _native_presentation(text, data['candidates'], native_report, observed_at, shown_at)

    for message in messages:
        if message['role'] == 'assistant' and message.get('tool_call'):
            try:
                arguments = json.loads(message['text'])
            except (TypeError, ValueError):
                arguments = {}
            if isinstance(arguments, dict):
                if isinstance(arguments.get('question'), str):
                    actual_questions.add(arguments['question'])
                questions = arguments.get('questions', [])
                for item in questions if isinstance(questions, list) else []:
                    if isinstance(item, dict):
                        for key in ('question', 'title'):
                            if isinstance(item.get(key), str):
                                actual_questions.add(item[key])
        compare = data.get('mode') == 'compare'
        if (message['role'] == 'assistant' and data['review_id'] in message['text'] and draft_pin['sha256'] in message['text'] and
                not (compare and data.get('review_destination') == 'figma') and
                (not compare or (message['visible_final'] and _compare_prompt(message['text'], data, draft_pin['sha256'])))):
            presented, native_anchor = True, False
        elif message['role'] == 'assistant' and message['visible_final'] and 'figma.com/' in message['text'] and data.get('review_destination') == 'figma' and data.get('native_review'):
            matches = shows_figma(message['text'], message['timestamp'])
            matches = matches and (not compare or (message['visible_final'] and _compare_prompt(message['text'], data, draft_pin['sha256'])))
            presented, native_anchor = matches, matches
        if message['role'] != 'user':
            continue
        text = message['text'].strip()
        wrapped = re.fullmatch(r'<send_user_message_question_reply>\s*(.*?)\s*</send_user_message_question_reply>', text, re.S)
        said = [value for _, values, _ in _parse_question_output(wrapped.group(1)) for value in values] if wrapped else message.get('question_picks') or [text]
        if text.startswith('<') and not wrapped:  # A note of the host in a user record.
            continue
        # A stop ends the choice wherever it stands. Only a new choice lets the work go on.
        if _stops(message, figma, said):
            revoked_at, answer, doubt, ended = message['prefix_length'], None, None, '; '.join(said)
            continue
        if doubt and any(goes_on(t) for t in said):
            doubt = None
        elif _doubtful(said, figma):
            doubt = '; '.join(said)
        if wrapped:
            try:
                replies = json.loads(wrapped.group(1))
            except ValueError:
                replies = []
            if len(replies) == 1 and isinstance(replies[0], dict):
                question = replies[0].get('question', '')
                if (data['review_id'] in question and draft_pin['sha256'] in question and replies[0].get('questionItemId') and
                        (not compare or (_compare_prompt(question, data, draft_pin['sha256']) and question in actual_questions and
                         (data.get('review_destination') != 'figma' or native_anchor or shows_figma(question, message['timestamp']))))):
                    presented = True
                    text = replies[0].get('answer', '')
                else:
                    continue
            else:
                continue
        elif message.get('question_reply_matches'):
            complete = [a for q, a in message['question_answers'] if (presented or compare and (data.get('review_destination') != 'figma' or shows_figma(q, message['timestamp']))) and (
                _compare_prompt(q, data, draft_pin['sha256']) if compare else data['review_id'] in q and draft_pin['sha256'] in q)]
            # A question that names the review can still ask which candidate to drop.
            prefix = r'^\s*(?:review\s+)?' + re.escape(data['review_id']) + r'\s*[:.,—-]*\s*'
            answers = complete or [a for q, a in message['question_answers'] if presented and _CHOICE_QUESTION_RE.fullmatch(re.sub(prefix, '', q, flags=re.I).strip())]
            if len(answers) != 1:
                continue
            presented, text = True, answers[0]
        if not presented or not isinstance(text, str):
            continue
        if re.search(r'\breselect\b|\brevoke\b|^rework$|\brework\s+(?:the\s+)?(?:directions?|selection)\b|cancel.*selection|선택\s*취소|'
                     r'다시\s*(?:선택|고를)(?!\s*(?:할\s*)?필요\s*없|.{0,4}안\s*해도)(?:할게|하겠|해\s*줘|하자|할래|래|게)|(?:시안|방향)(?:을|를)?\s*다시\s*(?:선택|고르)(?!.{0,6}(?:필요\s*없|안\s*해도))|'
                     r'^(?:reject|none|둘다아니|전부거절)$', text, re.I):
            revoked_at, answer, ended = message['prefix_length'], None, message['text']
            continue
        # Legacy exact IDs remain valid; title prose must be an unambiguous affirmative decision.
        matched = next((c for identity, c in by_id.items() if re.fullmatch(re.escape(identity) + r'(?:\s+' + re.escape(c['sha256']) + r')?', text.strip(), re.I)), None)
        if matched is None:
            matched = _title_choice(data['candidates'], text)
        if matched:
            answer, doubt = dict(message, candidate=matched), None
            if expected and message['prefix_length'] == expected.get('prefix_length'):
                recorded = answer
    if answer is None:
        raise ValueError('No actual exact user selection after current presentation, or choice was revoked. '
                         'Show the whole current selection-prompt.txt' + (' with its Figma links' if data.get('review_destination') == 'figma' else '') +
                         ' in a final message or as the question of a card. Then the user answers with only one candidate id' +
                         (f'. This message ended the last choice: "{ended.strip()[:200]}"' if ended else ''))
    _require_no_doubt(doubt)
    if expected is not None:
        if recorded is None or recorded['prefix_length'] <= revoked_at or answer['candidate']['id'] != recorded['candidate']['id']:
            raise ValueError('Selection was revoked or superseded by a newer actual choice')
        answer = recorded
    result = {'path': str(path), 'prefix_length': answer['prefix_length'], 'prefix_sha256': answer['prefix_sha256'],
              'text_sha256': hashlib.sha256(answer['text'].encode()).hexdigest(), 'candidate_id': answer['candidate']['id']}
    if expected is not None and result != expected:
        raise ValueError('User selection source prefix changed')
    return result, answer['candidate']



def _require_fresh_decision(previous, human):
    if (human['path'] != previous.get('revoked_user_source_path')
            or human['prefix_length'] <= previous['after_user_prefix_length']):
        raise ValueError('A fresh actual user decision in the same conversation is required after revocation')



def _current_instruction(messages, request, figma, expected=None):
    """The last user message that still authorizes the request. A later stop, ban or change ends it."""
    from design_intent import direction_mode, goes_on, later_excluded
    answer = recorded = doubt = None
    ended = ''
    for message in messages:
        if message['role'] != 'user':
            continue
        texts = message.get('question_picks') or [message['text']]
        matches = _matches_direct_request(message, request)  # The caller has checked the scope of the request itself.
        if _stops(message, figma and not matches):
            answer = recorded = doubt = None
            ended = message['text']
        elif matches:
            answer, doubt = message, None
            if expected and message['prefix_length'] == expected.get('prefix_length'):
                recorded = message
        elif any(later_excluded(t) or (mode := direction_mode(t, later=True)['mode']) == 'compare' or mode == 'direct' and not goes_on(t)
                 or re.search(r'\b(?:instead|actually|change)\b|대신|바꿔|수정해', t, re.I) for t in texts):
            answer = recorded = doubt = None
            ended = message['text']
        elif doubt and any(goes_on(t) for t in texts if not t.lstrip().startswith('<')):  # A host note in a user record clears nothing.
            doubt = None
        elif _doubtful(texts, figma):
            doubt = message['text']
    if answer:
        _require_no_doubt(doubt)
    if answer is None or (expected is not None and recorded is None):
        raise ValueError('No actual current managed user instruction matches the literal product request' + (
            f'. This later message ended it: "{ended.strip()[:200]}". To go on with this request, the user sends it again' if ended else ''))
    return recorded if expected is not None else answer


def precheck_direct_authority(brief_path, user_event, *, request_text=None, review_destination=None):
    """Verify direct-design authority before authoring starts."""
    from design_intent import authoring_requested, direction_mode, native_excluded, stop_order
    from review_destination import unclear
    mode, stated, review_destination = None, review_destination, review_destination or 'figma'
    try:
        if review_destination not in ('local', 'figma'):
            raise ValueError('Unsupported review destination: ' + str(review_destination))
        brief = Path(brief_path).absolute()
        if not brief.is_file():
            raise ValueError('Brief file not found: ' + str(brief))
        brief_text = brief.read_text()
        path = Path(user_event).absolute()
        if not path.resolve().is_relative_to(_facade().user_record_root(path).resolve()) or path.is_symlink() or not path.is_file():
            raise ValueError('Actual managed user-turn evidence required; self-written approval declarations are not admitted')
        messages = list(_messages(path, include_question_replies=True, check_thread=True))
        user_messages = [m for m in messages if m['role'] == 'user']
        if request_text is None:
            inferred = None
            for message in reversed(user_messages):
                candidates = message.get('question_reply_matches') or [message['text'].strip()]
                found = next((c.strip() for c in candidates if c.strip() and c.strip() in brief_text and authoring_requested(c) and direction_mode(c)['mode'] == 'direct'), None)
                if found:
                    inferred = found
                    break
            request = inferred if inferred is not None else brief_text.strip()
        else:
            request = request_text
        if not isinstance(request, str) or not request.strip():
            raise ValueError(NOT_A_DIRECT_REQUEST)
        mode = direction_mode(request)['mode']
        if mode != 'compare' and (stop := stop_order(request)):
            raise ValueError(f'This sentence of the request reads as an order to stop: "{stop[:200]}". Ask the user. To go on, the user sends the request in other words')
        if not authoring_requested(request) or mode != 'direct':
            raise ValueError(NOT_A_DIRECT_REQUEST)
        if _DIRECT_POLICY_RE.search(request):
            raise ValueError('A conditional workflow policy is not a product design instruction')
        if stated is None and (doubt := unclear(request)):
            raise ValueError(doubt + ' with --review-destination')
        if review_destination == 'figma' and native_excluded(request):
            raise ValueError('Current user instruction excludes native Figma work')
        if request not in brief_text:
            raise ValueError('Literal direct request must occur in the current brief')
        answer = _current_instruction(user_messages, request, review_destination == 'figma')
        return {
            'passed': True,
            'authority_kind': answer.get('authority_kind', 'direct-user-message'),
            'direction_mode': mode,
            'prefix_length': answer['prefix_length'],
            'prefix_sha256': answer['prefix_sha256'],
            'blocked_reason': None,
        }
    except (OSError, ValueError, TypeError) as exc:
        return {
            'passed': False,
            'authority_kind': None,
            'direction_mode': mode,
            'prefix_length': None,
            'prefix_sha256': None,
            'blocked_reason': str(exc),
        }


def _direct_human(draft, source, *, expected=None):
    """Recognize a literal specific instruction, never manufacture a candidate choice."""
    from design_intent import authoring_requested, direction_mode, native_excluded
    data = draft['data']
    if data.get('mode') != 'direct' or len(data['candidates']) != 1:
        raise ValueError('Direct instruction requires the exact one-direction protocol')
    instruction = data.get('direct_instruction') or {}
    request = instruction.get('request_text')
    if not isinstance(request, str) or not request.strip() or not authoring_requested(request) or direction_mode(request)['mode'] != 'direct':
        raise ValueError(NOT_A_DIRECT_REQUEST)
    if _DIRECT_POLICY_RE.search(request):
        raise ValueError('A conditional workflow policy is not a product design instruction')
    if _facade()._figma_scope(data) and native_excluded(request):
        raise ValueError('Current user instruction excludes native Figma work')
    if request not in _facade().current(data['brief']).read_text():
        raise ValueError('Literal direct request must occur in the current brief')
    candidate = data['candidates'][0]
    anchors = instruction.get('anchors', [])
    roles = {a.get('artifact') for a in anchors}
    if 'brief' not in roles or not roles <= {'brief', 'source', 'reference'}:
        raise ValueError('Direct request needs current brief lineage; source/reference anchors are optional')
    for anchor in anchors:
        role, excerpt = anchor['artifact'], anchor.get('excerpt')
        record = data['brief'] if role == 'brief' else candidate['source'] if role == 'source' else anchor.get('record')
        artifact = _facade().current(record)
        if not artifact.resolve().is_relative_to(Path(data['project_root']).resolve()):
            raise ValueError('Direct instruction reference escapes declared project root')
        if role == 'reference' and excerpt is None:
            continue
        if not isinstance(excerpt, str) or not excerpt.strip() or excerpt not in artifact.read_text():
            raise ValueError('Direct instruction anchor missing from current artifact')
        if role == 'brief' and request not in excerpt:
            raise ValueError('Brief anchor must include the literal actual design request')
    path = Path(source).absolute()
    if not path.resolve().is_relative_to(_facade().user_record_root(path).resolve()) or path.is_symlink() or not path.is_file():
        raise ValueError('Actual managed user-turn evidence required; self-written approval declarations are not admitted')
    if _facade()._app_review(data):
        return _app_human(draft, path, expected, request=request)
    answer = _current_instruction(_messages(path, include_question_replies=True, check_thread=True), request, _facade()._figma_scope(data), expected)
    result = {'path': str(path), 'prefix_length': answer['prefix_length'], 'prefix_sha256': answer['prefix_sha256'],
              'text_sha256': hashlib.sha256(answer['text'].encode()).hexdigest(), 'candidate_id': candidate['id']}
    if expected is not None and result != expected:
        raise ValueError('Direct user instruction or design approval changed')
    return result, candidate


def _require_later_decision(previous, human):
    """A direct admission that a hold or a new review ended gives way only to a later decision."""
    old = previous['human']
    if (human['path'] != old['path'] or human.get('approval', human)['prefix_length'] <= old.get('approval', old)['prefix_length']
            or not any(m['prefix_length'] == old['prefix_length'] and m['prefix_sha256'] == old['prefix_sha256']
                       for m in _messages(old['path'], include_question_replies=True))):
        raise _facade().SelectionRequired('The earlier admission is no longer valid. A new user decision in the same conversation is required')


def _direct_transition(draft, human, candidate):
    data = draft['data']
    def resolver(guard, evidence):
        if guard == Guard.DIRECT_INSTRUCTION_CURRENT:
            return VerifiedFact(guard, candidate['sha256'], human.get('approval', human)['prefix_sha256'], 'human')
        return _facade()._resolver(guard, evidence)
    return workflow.transition(State(data['workflow_state']), Event.ADMIT_DIRECT,
                               evidence={'draft': draft['draft']['path']}, resolver=resolver)


def record_direct_admission(manifest, user_event, out):
    _facade().assert_workflow_sync()
    draft = _facade().validate_draft(manifest)
    human, candidate = _direct_human(draft, user_event)
    stage = _direct_transition(draft, human, candidate)
    out = Path(out).absolute()
    if out != Path(manifest).absolute().parent / 'selection.json':
        raise ValueError('Admission must use current review-owned selection.json endpoint')
    if out.is_symlink():
        raise ValueError('Admission endpoint must not be a symlink')
    previous_bytes = out.read_bytes() if out.exists() else None
    previous_identity = None
    if previous_bytes is not None:
        info = out.lstat()
        if not out.is_file():
            raise ValueError('Admission endpoint must be a regular file')
        previous_identity = (info.st_dev, info.st_ino)
    previous = json.loads(previous_bytes) if previous_bytes is not None else None
    revoked = previous and previous.get('schema') == _facade().REVOCATION_SCHEMA
    if revoked:
        if previous.get('self_path') != str(out) or previous.get('draft') != draft['draft'] or previous.get('workflow_graph_sha256') != workflow.graph_hash():
            raise ValueError('Foreign or stale direct admission revocation')
        _require_fresh_decision(previous, human)
    elif previous:
        try:
            admitted = _facade().require_selected(out)
        except _facade().SelectionRequired:
            if (previous.get('schema') != _facade().DIRECT_ADMISSION_SCHEMA or previous.get('self_path') != str(out)
                    or previous['draft']['path'] != draft['draft']['path']):
                raise
            _require_later_decision(previous, human)
        else:
            if admitted['candidate_sha256'] != candidate['sha256'] or admitted['authority'] != 'direct-user-instruction':
                raise ValueError('Existing admission must be explicitly revoked before replacement')
            return admitted
        history = out.parent / 'history'
        history.mkdir(exist_ok=True)
        private_io.atomic_write(history / (hashlib.sha256(previous_bytes).hexdigest() + '.json'), previous_bytes, mode=0o644)
    result = {'schema': _facade().DIRECT_ADMISSION_SCHEMA, 'authority': 'direct-user-instruction',
              'self_path': str(out), 'draft': draft['draft'], 'packet_sha256': _facade().review_packet_sha256(draft['data']),
              'candidate_id': candidate['id'], 'candidate_sha256': candidate['sha256'], 'human': human,
              'workflow_graph_sha256': workflow.graph_hash(), 'workflow_state': stage.value, 'workflow_symbol': stage.name,
              'review_destination': draft['data']['review_destination'], 'native_review': draft['data'].get('native_review'),
              'authority_boundary': 'Actual managed product instruction; no assertion of a comparative choice. Local source provenance is not cryptographic human authentication.'}
    _facade()._persist_admission(out, result, replace_identity=previous_identity, replace_bytes=previous_bytes)
    return _facade().require_selected(out)

