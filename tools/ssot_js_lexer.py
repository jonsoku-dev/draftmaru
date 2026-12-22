"""Pure line-bounded JavaScript/JSX tokenizer helpers for tools/ssot_scan.py."""
from __future__ import annotations

import re

_JS_REGEX_PREV_WORDS = frozenset({'return', 'typeof', 'case', 'do', 'else', 'in', 'of', 'new', 'delete',
                                  'void', 'throw', 'instanceof', 'yield', 'await'})
_JS_NON_SLASH_OPS = '|'.join(re.escape(op) for op in sorted([
    '>>>=', '...', '===', '!==', '**=', '<<=', '>>=', '>>>', '&&=', '||=', '??=',
    '=>', '==', '!=', '<=', '>=', '&&', '||', '??', '?.', '++', '--', '+=', '-=', '*=',
    '%=', '&=', '|=', '^=', '**', '<<', '>>'], key=len, reverse=True))
_JS_MASTER_RE = re.compile(
    r'(?P<ws>[ \t\r\f\v]+)'
    r'|(?P<nl>\n+)'
    r'|(?P<lcom>//[^\n]*)'
    r'|(?P<bcom>/\*[\s\S]*?(?:\*/|\Z))'
    r'|(?P<id>[A-Za-z_$][A-Za-z0-9_$]*)'
    r'|(?P<num>0[xX][0-9a-fA-F_]+n?|0[bB][01_]+n?|0[oO][0-7_]+n?|(?:\d[\d_]*(?:\.[\d_]*)?|\.\d[\d_]*)(?:[eE][+-]?\d+)?n?)'
    r'|(?P<dq>"(?:\\.|[^"\\\n])*")'
    r"|(?P<sq>'(?:\\.|[^'\\\n])*')"
    r'|(?P<op>' + _JS_NON_SLASH_OPS + r'|[^ \t\r\f\v\n\'"`/A-Za-z0-9_$])'
)


def _literal(text: str, i: int, regex_allowed: bool) -> tuple[str, str, int]:
    """Read what `_JS_MASTER_RE` leaves: a template, a quote it cannot close on one line, or a slash."""
    n, c, j = len(text), text[i], i + 1
    if c == '`':
        depth = 0
        while j < n:
            ch = text[j]
            if ch == '\\':
                j += 2
                continue
            if depth == 0 and ch == '`':
                break
            if text.startswith('${', j):
                depth += 1
                j += 2
                continue
            if ch == '}' and depth:
                depth -= 1
            j += 1
        return 'tmpl', text[i + 1:min(j, n)], j + 1
    if c != '/':
        while j < n and text[j] != c and text[j] != '\n':
            j += 2 if text[j] == '\\' else 1
        return 'str', text[i + 1:min(j, n)], j + 1 if j < n and text[j] == c else j
    if regex_allowed:
        in_class = False
        while j < n and text[j] != '\n':
            ch = text[j]
            if ch == '\\':
                j += 2
                continue
            if ch == '[':
                in_class = True
            elif ch == ']':
                in_class = False
            elif ch == '/' and not in_class:
                end = j + 1
                while end < n and text[end].isalpha():
                    end += 1
                return 're', text[i + 1:j], end
            j += 1
    elif text.startswith('/=', i):
        return 'p', '/=', i + 2
    return 'p', '/', i + 1


def js_tokens(text: str) -> list[tuple[str, str, int]]:
    """Tokenize JS/JSX without comments. Strings and regexes never span lines."""
    tokens: list[tuple[str, str, int]] = []
    append = tokens.append
    master_match = _JS_MASTER_RE.match
    i, n, line = 0, len(text), 1

    def regex_allowed():
        if not tokens:
            return True
        kind, value, _ = tokens[-1]
        if kind == 'p':
            return value not in (')', ']', '}')
        return kind == 'id' and value in _JS_REGEX_PREV_WORDS

    while i < n:
        match = master_match(text, i)
        if match is not None:
            group = match.lastgroup
            if group == 'ws' or group == 'lcom':
                i = match.end()
                continue
            if group == 'nl':
                end = match.end()
                line += end - i
                i = end
                continue
            if group == 'id':
                append(('id', match.group(), line))
                i = match.end()
                continue
            if group == 'op':
                append(('p', match.group(), line))
                i = match.end()
                continue
            if group == 'dq' or group == 'sq':
                end = match.end()
                append(('str', text[i + 1:end - 1], line))
                i = end
                continue
            if group == 'num':
                append(('num', match.group(), line))
                i = match.end()
                continue
            # group == 'bcom'
            end = match.end()
            line += text.count('\n', i, end)
            i = end
            continue
        kind, value, end = _literal(text, i, regex_allowed())
        append((kind, value, line))
        line += text.count('\n', i, end)
        i = end
    return tokens


def _js_number(raw: str) -> float | None:
    if raw[:2].lower() in ('0x', '0b', '0o') or raw.endswith('n'):
        return None
    try:
        return float(raw.replace('_', ''))
    except ValueError:
        return None


def _last_js_code_token(text: str, seg_start: int, seg_end: int,
                        prev_kind: str | None, prev_val: str | None, prev_pos: int):
    j = seg_end - 1
    while j >= seg_start and text[j] in ' \t\r\f\v\n':
        j -= 1
    if j < seg_start:
        return prev_kind, prev_val, prev_pos
    c = text[j]
    if c in ')]}':
        return 'p', c, j
    if c.isalnum() or c in '_$.':
        k = j
        while k > seg_start and (text[k - 1].isalnum() or text[k - 1] in '_$.+-'):
            k -= 1
        tail = text[k:j + 1]
        if (tail[0].isalpha() or tail[0] in '_$') and tail.replace('_', '').replace('$', '').isalnum():
            return 'id', tail, k
        if tail.isdigit():
            return 'num', tail, k
        tok_k, tok_v, tok_p = prev_kind, prev_val, prev_pos
        pos = 0
        tlen = len(tail)
        master_match = _JS_MASTER_RE.match
        while pos < tlen:
            match = master_match(tail, pos)
            group = match.lastgroup
            if group == 'id':
                tok_k, tok_v, tok_p = 'id', match.group(), k + pos
            elif group == 'num':
                tok_k, tok_v, tok_p = 'num', match.group(), k + pos
            else:
                tok_k, tok_v, tok_p = 'p', match.group(), k + pos
            pos = match.end()
        return tok_k, tok_v, tok_p
    return 'p', c, j


def _js_timer_last_arg(text: str, open_paren_pos: int) -> tuple[str, int] | None:
    """Scan balanced tokens from `(` of setTimeout/setInterval until its closing `)`."""
    master_match = _JS_MASTER_RE.match
    regex_prev = _JS_REGEX_PREV_WORDS
    n = len(text)
    i = open_paren_pos
    depth = 0
    last_arg_tokens: list[tuple[str, str, int]] | None = None
    prev_k: str | None = None
    prev_v: str | None = None
    while i < n:
        match = master_match(text, i)
        if match is not None:
            group = match.lastgroup
            end = match.end()
            if group in ('ws', 'lcom', 'nl', 'bcom'):
                i = end
                continue
            if group == 'op':
                k, v = 'p', match.group()
            elif group == 'id':
                k, v = 'id', match.group()
            elif group == 'num':
                k, v = 'num', match.group()
            else:
                k, v = 'str', text[i + 1:end - 1]
            tok_pos = i
            i = end
        else:
            allowed = (prev_k is None or prev_k == 'p' and prev_v not in (')', ']', '}')
                       or prev_k == 'id' and prev_v in regex_prev)
            tok_pos = i
            k, v, i = _literal(text, i, allowed)
        prev_k, prev_v = k, v
        if k == 'p' and v in '([{':
            depth += 1
            if depth > 1 and last_arg_tokens is not None:
                last_arg_tokens.append((k, v, tok_pos))
        elif k == 'p' and v in ')]}':
            depth -= 1
            if depth == 0:
                break
            if last_arg_tokens is not None:
                last_arg_tokens.append((k, v, tok_pos))
        elif k == 'p' and v == ',' and depth == 1:
            last_arg_tokens = []
        elif last_arg_tokens is not None:
            last_arg_tokens.append((k, v, tok_pos))
    if last_arg_tokens is not None and len(last_arg_tokens) == 1 and last_arg_tokens[0][0] == 'num':
        return last_arg_tokens[0][1], last_arg_tokens[0][2]
    return None
