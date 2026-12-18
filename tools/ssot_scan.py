#!/usr/bin/env python3
"""Find hardcoded values that bypass their single source of truth (SSoT).

Rules, owners, scope and reviewed exceptions live in ``tools/ssot-scan.json``.
Known debt is ratcheted in ``tools/ssot-baseline.json``: ``check`` fails when a
rule/path/key count grows beyond the baseline *and* when the baseline still
allows debt that has been removed, so fixed debt cannot silently return.

Python is analysed with ``ast`` (docstrings ignored). JavaScript/JSX is analysed
with a small line-bounded lexer that drops comments and keeps string, template,
regex, number, identifier and punctuation tokens.
"""
from __future__ import annotations

import argparse
import ast
from collections import Counter, defaultdict, deque
from dataclasses import dataclass, asdict
import fnmatch
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
CONFIG = Path('tools/ssot-scan.json')
CONFIG_SCHEMA = 'figma-flow-ssot-scan-v1'
BASELINE_SCHEMA = 'figma-flow-ssot-baseline-v1'

# Detector vocabulary (what a finding *is*), not product configuration.
_HOST_RE = re.compile(r'(?:^|//|\\/\\/)(?:localhost|127\.0\.0\.1|127\\\.0\\\.0\\\.1)(?=$|[:/\\])')
_URL_PORT_RE = re.compile(r'(?:localhost|127\.0\.0\.1|127\\\.0\\\.0\\\.1):\d{2,5}\b')
_FLAG_PORT_RE = re.compile(r'--(?:[a-z]+-)*port[ =]\d{2,5}\b')
_ROUTE_RE = re.compile(r'^/control/[a-z][a-z-]*$')
_PORT_NAME_RE = re.compile(r'(?:^|_)port$', re.I)
_NET_CALLS = frozenset({'HTTPConnection', 'HTTPSConnection', 'urlopen', 'create_connection'})
_JS_COMPARE = frozenset({'<', '>', '<=', '>=', '==', '!=', '===', '!=='})
_JS_REGEX_PREV_WORDS = frozenset({'return', 'typeof', 'case', 'do', 'else', 'in', 'of', 'new', 'delete',
                                  'void', 'throw', 'instanceof', 'yield', 'await'})
# Longest operator first; any other character is its own token.
_JS_PUNCT_RE = re.compile('|'.join(map(re.escape, sorted([
    '>>>=', '...', '===', '!==', '**=', '<<=', '>>=', '>>>', '&&=', '||=', '??=',
    '=>', '==', '!=', '<=', '>=', '&&', '||', '??', '?.', '++', '--', '+=', '-=', '*=',
    '/=', '%=', '&=', '|=', '^=', '**', '<<', '>>'], key=len, reverse=True))) + '|.', re.S)
_JS_NUMBER_RE = re.compile(r'0[xX][0-9a-fA-F_]+n?|0[bB][01_]+n?|0[oO][0-7_]+n?|'
                           r'(?:\d[\d_]*(?:\.[\d_]*)?|\.\d[\d_]*)(?:[eE][+-]?\d+)?n?')
_JS_IDENT_RE = re.compile(r'[A-Za-z_$][A-Za-z0-9_$]*')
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

_JS_SCAN_RE = re.compile(
    r'/(?:/[^\n]*|\*[\s\S]*?(?:\*/|\Z))?'
    r'|"(?:\\.|[^"\\\n])*"?'
    r"|'(?:\\.|[^'\\\n])*'?"
    r'|`'
    r'|>(?:>>=?|>=?|=)?'
    r'|<(?:<=?|=)?'
    r'|=(?:==?|>)'
    r'|!==?'
    r'|\bset(?:Timeout|Interval)\b'
)
_JS_SKIP_WS_COM_RE = re.compile(r'(?:[ \t\r\f\v\n]+|//[^\n]*|/\*[\s\S]*?(?:\*/|\Z))*')

_AST_LEAF_TYPES = frozenset({
    ast.Constant, ast.Name, ast.Load, ast.Store, ast.Del,
    ast.Pass, ast.Break, ast.Continue,
    ast.Import, ast.ImportFrom, ast.Global, ast.Nonlocal, ast.alias,
    ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod, ast.Pow,
    ast.LShift, ast.RShift, ast.BitOr, ast.BitXor, ast.BitAnd, ast.MatMult,
    ast.And, ast.Or, ast.Not, ast.Invert, ast.UAdd, ast.USub,
    ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE,
    ast.Is, ast.IsNot, ast.In, ast.NotIn,
})
_AST_BODY_TYPES = frozenset({
    ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef,
    ast.If, ast.For, ast.AsyncFor, ast.While, ast.With, ast.AsyncWith,
    ast.Try, ast.ExceptHandler, ast.match_case,
} | ({ast.TryStar} if hasattr(ast, 'TryStar') else set()))
_AST_SKIP_FIELDS = frozenset({
    'ctx', 'op', 'ops', 'id', 'attr', 'name', 'arg', 'asname',
    'module', 'level', 'is_async', 'simple', 'conversion', 'kind',
    'type_comment', 'names',
})
_AST_CHILD_FIELDS: dict[type, tuple[str, ...]] = {}
_AST_SCAN_TYPES = frozenset({
    ast.Call, ast.Compare, ast.FunctionDef, ast.AsyncFunctionDef, ast.Assign, ast.AnnAssign,
})
_POP_OWNER = object()


@dataclass(frozen=True)
class Finding:
    rule: str
    path: str
    line: int
    key: str
    message: str

    @property
    def bucket(self) -> str:
        return f'{self.rule}|{self.path}|{self.key}'


# --------------------------------------------------------------------------- config

def load_config(root: Path = ROOT) -> dict:
    data = json.loads((root / CONFIG).read_bytes())
    if data.get('schema') != CONFIG_SCHEMA:
        raise ValueError('Unknown SSoT scan configuration schema')
    rules = data.get('rules')
    if not isinstance(rules, dict) or not rules:
        raise ValueError('SSoT scan configuration needs rules')
    for rule_id, rule in rules.items():
        if not isinstance(rule, dict) or not isinstance(rule.get('message'), str):
            raise ValueError(f'Rule {rule_id} needs a message')
    for entry in data.get('allow', []):
        if set(entry) != {'rule', 'path', 'key', 'reason'} or not entry['reason'].strip():
            raise ValueError('Every reviewed exception needs rule, path, key and a reason')
        if entry['rule'] not in rules:
            raise ValueError(f'Exception references unknown rule {entry["rule"]}')
    return data


def _listed_files(root: Path) -> list[str]:
    if (root / '.git').exists():
        try:
            raw = subprocess.check_output(['git', 'ls-files', '-co', '--exclude-standard', '-z'],
                                          cwd=root, stderr=subprocess.DEVNULL)
            return sorted({name.decode() for name in raw.split(b'\0') if name})
        except (OSError, subprocess.SubprocessError):
            pass
    skip = {'.git', 'node_modules', '__pycache__', '.figma-flow'}
    return sorted(path.relative_to(root).as_posix() for path in root.rglob('*')
                  if path.is_file() and not skip & set(path.relative_to(root).parts))


def _compile_globs(patterns) -> re.Pattern | None:
    if not patterns:
        return None
    return re.compile('|'.join(fnmatch.translate(pattern) for pattern in patterns))


def _literal_prefix(pattern: str) -> str | None:
    """Return a safe leading literal prefix for fullmatch prefiltering, or None if unsafe."""
    depth = 0
    in_class = False
    i = 0
    n = len(pattern)
    while i < n:
        ch = pattern[i]
        if ch == '\\':
            i += 2
            continue
        if in_class:
            if ch == ']':
                in_class = False
        elif ch == '[':
            in_class = True
        elif ch == '(':
            depth += 1
        elif ch == ')' and depth:
            depth -= 1
        elif ch == '|' and depth == 0:
            return None
        i += 1
    meta = set('\\[]().*+?{}^$|')
    end = 0
    while end < n and pattern[end] not in meta:
        end += 1
    if end < n and pattern[end] in '?*{':
        end = max(0, end - 1)
    return pattern[:end] if end else None


def scoped_files(root: Path, config: dict) -> dict[str, list[str]]:
    scope = config['scope']
    excluded_re = _compile_globs(scope.get('exclude', []))
    py_re = _compile_globs(scope.get('python', []))
    js_re = _compile_globs(scope.get('javascript', []))
    excluded_match = excluded_re.match if excluded_re is not None else None
    py_match = py_re.match if py_re is not None else None
    js_match = js_re.match if js_re is not None else None
    result = {'python': [], 'javascript': []}
    root_prefix = str(root) + os.sep
    lstat = os.lstat
    is_reg = stat.S_ISREG
    for name in _listed_files(root):
        if excluded_match is not None and excluded_match(name) is not None:
            continue
        if py_match is not None and py_match(name) is not None:
            language = 'python'
        elif js_match is not None and js_match(name) is not None:
            language = 'javascript'
        else:
            continue
        try:
            st = lstat(root_prefix + name)
        except OSError:
            continue
        if is_reg(st.st_mode):
            result[language].append(name)
    return result


# --------------------------------------------------------------------------- python

def _survey(tree: ast.AST) -> tuple[list, set[int], dict[int, set]]:
    """One pass in ``ast.walk`` order: every node, the docstring constants, and what each function contains."""
    nodes, docstrings, contents = [], set(), {}
    todo = deque([(tree, ())])
    while todo:
        node, owners = todo.popleft()
        nodes.append(node)
        if isinstance(node, ast.Constant):
            if owners and type(node.value) in (int, float) and node.value == 0o600:
                for owner in owners:
                    owner.add('private-mode')
            continue
        body = getattr(node, 'body', None)
        if isinstance(body, list):
            for statement in body:
                if (isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Constant)
                        and isinstance(statement.value.value, str)):
                    docstrings.add(id(statement.value))
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                owners += (contents.setdefault(id(node), set()),)
        elif owners and isinstance(node, ast.Call):
            found = {'net'} if _is_net_call(node) else set()
            if (_call_name(node) in ('replace', 'rename') and isinstance(node.func, ast.Attribute)
                    and isinstance(node.func.value, ast.Name) and node.func.value.id == 'os'):
                found.add('os-replace')
            for owner in owners if found else ():
                owner.update(found)
        for field in node._fields:
            value = getattr(node, field, None)
            if isinstance(value, ast.AST):
                todo.append((value, owners))
            elif isinstance(value, list):
                todo.extend((item, owners) for item in value if isinstance(item, ast.AST))
    return nodes, docstrings, contents


def _number(node) -> int | float | None:
    if isinstance(node, ast.Constant) and type(node.value) in (int, float):
        return node.value
    return None


def _call_name(node: ast.Call) -> str | None:
    if isinstance(node.func, ast.Name):
        return node.func.id
    if isinstance(node.func, ast.Attribute):
        return node.func.attr
    return None


def _is_net_call(node) -> bool:
    if not isinstance(node, ast.Call):
        return False
    name = _call_name(node)
    if name in _NET_CALLS or name == 'settimeout':
        return True
    return (name == 'open' and isinstance(node.func, ast.Attribute)
            and isinstance(node.func.value, ast.Name) and 'opener' in node.func.value.id.lower())


def _fmt(value) -> str:
    return str(int(value)) if isinstance(value, float) and value.is_integer() else str(value)


def _vocabulary(root: Path, spec: dict, *, pre_parsed: dict[str, tuple[bytes, ast.AST]] | None = None) -> tuple[set[str], tuple[int, int] | None]:
    """Read vocabulary values from their owning Python assignment (the SSoT)."""
    owner = root / spec['owner']
    if not owner.is_file():
        return set(), None
    raw = owner.read_bytes()
    tree = ast.parse(raw, filename=spec['owner'])
    if pre_parsed is not None:
        pre_parsed[spec['owner']] = (raw, tree)
    for node in tree.body:
        targets = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AnnAssign) else []
        if not any(isinstance(t, ast.Name) and t.id == spec['symbol'] for t in targets) or node.value is None:
            continue
        values = set()
        for element in getattr(node.value, 'elts', []):
            if isinstance(element, ast.Constant) and isinstance(element.value, str):
                values.add(element.value)
            elif isinstance(element, ast.Dict) and spec.get('field'):
                for key, value in zip(element.keys, element.values):
                    if (isinstance(key, ast.Constant) and key.value == spec['field']
                            and isinstance(value, ast.Constant) and isinstance(value.value, str)):
                        values.add(value.value)
        return values - set(spec.get('ignoreValues', [])), (node.lineno, node.end_lineno)
    return set(), None


def _survey_scan(tree: ast.AST) -> tuple[list, set[int], dict[int, set]]:
    """Fast stack-based survey collecting only nodes inspected by scan_python."""
    relevant, docstrings, contents = [], set(), {}
    owners: list[set] = []
    stack: list = [tree]
    pop = stack.pop
    append = stack.append
    append_rel = relevant.append
    Constant = ast.Constant
    Expr = ast.Expr
    Call = ast.Call
    FunctionDef = ast.FunctionDef
    AsyncFunctionDef = ast.AsyncFunctionDef
    Attribute = ast.Attribute
    Name = ast.Name
    AST = ast.AST
    leaf_types = _AST_LEAF_TYPES
    scan_types = _AST_SCAN_TYPES
    body_types = _AST_BODY_TYPES
    fields_cache = _AST_CHILD_FIELDS
    skip_fields = _AST_SKIP_FIELDS
    net_calls = _NET_CALLS
    POP = _POP_OWNER
    while stack:
        node = pop()
        if node is POP:
            owners.pop()
            continue
        cls = type(node)
        if cls is Constant:
            val = node.value
            val_type = type(val)
            if val_type is str:
                if id(node) not in docstrings:
                    append_rel(node)
            elif owners and (val_type is int or val_type is float) and val == 0o600:
                for owner in owners:
                    owner.add('private-mode')
            continue
        if cls in scan_types:
            append_rel(node)
        if cls in leaf_types:
            continue
        if cls in body_types:
            for statement in node.body:
                if type(statement) is Expr:
                    sv = statement.value
                    if type(sv) is Constant and type(sv.value) is str:
                        docstrings.add(id(sv))
            if cls is FunctionDef or cls is AsyncFunctionDef:
                owner_set: set[str] = set()
                contents[id(node)] = owner_set
                append(POP)
                owners.append(owner_set)
        elif owners and cls is Call:
            func = node.func
            ft = type(func)
            if ft is Name:
                cname = func.id
                if cname in net_calls or cname == 'settimeout':
                    for owner in owners:
                        owner.add('net')
            elif ft is Attribute:
                cname = func.attr
                if cname in net_calls or cname == 'settimeout':
                    for owner in owners:
                        owner.add('net')
                elif cname == 'open' and type(func.value) is Name and 'opener' in func.value.id.lower():
                    for owner in owners:
                        owner.add('net')
                if cname in ('replace', 'rename') and type(func.value) is Name and func.value.id == 'os':
                    for owner in owners:
                        owner.add('os-replace')
        fields = fields_cache.get(cls)
        if fields is None:
            fields = tuple(f for f in cls._fields if f not in skip_fields)
            fields_cache[cls] = fields
        nd = node.__dict__
        for field in fields:
            value = nd.get(field)
            if value is None:
                continue
            vtype = type(value)
            if vtype is list:
                for item in value:
                    if isinstance(item, AST):
                        append(item)
            elif isinstance(value, AST):
                append(value)
    return relevant, docstrings, contents


def scan_python(name: str, source: bytes, rules: dict, vocabularies: list, *,
                parsed: dict[str, ast.AST] | None = None,
                parsed_paths: set[str] | frozenset[str] | None = None,
                tree: ast.AST | None = None,
                schema_re: re.Pattern | None = None,
                schema_prefix: str | None = None,
                vocab_union: set[str] | frozenset[str] | None = None) -> tuple[list[Finding], list[tuple]]:
    findings: list[Finding] = []
    schema_hits: list[tuple] = []
    if tree is None:
        try:
            tree = ast.parse(source, filename=name)
        except SyntaxError as error:
            return [Finding('parse-error', name, error.lineno or 1, 'syntax', 'File could not be parsed')], []
    if parsed is not None and (parsed_paths is None or name in parsed_paths):
        parsed[name] = tree
    nodes, docstrings, contents = _survey_scan(tree)
    minimum = rules.get('inline-limit', {}).get('minimum', 1000)
    if schema_re is None and 'schema-id-spread' in rules:
        schema_pat = rules['schema-id-spread']['pattern']
        schema_re = re.compile(schema_pat)
        schema_prefix = _literal_prefix(schema_pat)
    if vocab_union is None and vocabularies:
        vocab_union = frozenset().union(*(v['values'] for v in vocabularies))
    lines = None

    def add(rule, node, key):
        if rule in rules:
            findings.append(Finding(rule, name, getattr(node, 'lineno', 1), key, rules[rule]['message']))

    def based(node) -> bool:
        # Hex/octal/binary literals are code points or bit masks (same as the JS lexer).
        nonlocal lines
        if lines is None:
            lines = source.decode('utf-8', errors='replace').splitlines()
        line = lines[node.lineno - 1] if 0 < getattr(node, 'lineno', 0) <= len(lines) else ''
        return line[node.col_offset:node.col_offset + 2].lower() in ('0x', '0o', '0b')

    Constant = ast.Constant
    Call = ast.Call
    Compare = ast.Compare
    FunctionDef = ast.FunctionDef
    AsyncFunctionDef = ast.AsyncFunctionDef
    Assign = ast.Assign
    AnnAssign = ast.AnnAssign
    host_search = _HOST_RE.search
    url_port_finditer = _URL_PORT_RE.finditer
    flag_port_finditer = _FLAG_PORT_RE.finditer
    route_match = _ROUTE_RE.match
    schema_fullmatch = schema_re.fullmatch if schema_re is not None else None
    for node in nodes:
        cls = type(node)
        if cls is Constant:
            text = node.value
            if 'localhost' in text or '127' in text:
                match = host_search(text)
                if match:
                    add('loopback-literal', node, match.group(0).lstrip('/\\'))
                if ':' in text:
                    for hit in url_port_finditer(text):
                        add('port-literal', node, hit.group(0).rsplit(':', 1)[-1])
            if 'port' in text and '--' in text:
                for hit in flag_port_finditer(text):
                    add('port-literal', node, re.search(r'\d+$', hit.group(0)).group(0))
            if text.startswith('/control/') and route_match(text):
                add('control-route-literal', node, text)
            if schema_fullmatch is not None and (schema_prefix is None or text.startswith(schema_prefix)):
                if schema_fullmatch(text):
                    schema_hits.append((text, node.lineno))
            if vocab_union and text in vocab_union:
                for vocabulary in vocabularies:
                    values, span = vocabulary['values'], vocabulary['span']
                    if text in values and not (vocabulary['owner'] == name and span and span[0] <= node.lineno <= span[1]):
                        add('vocabulary-literal', node, f'{vocabulary["id"]}:{text}')
        elif cls is Call:
            call = _call_name(node)
            if _is_net_call(node):
                exprs = [kw.value for kw in node.keywords if kw.arg == 'timeout']
                if call == 'settimeout':
                    exprs += node.args[:1]
                for expr in exprs:
                    for inner in ast.walk(expr):
                        value = _number(inner)
                        if value is not None and value > 0:
                            add('network-timeout-literal', inner, _fmt(value))
            if call == 'add_argument' and any(isinstance(a, ast.Constant) and isinstance(a.value, str)
                                               and a.value.startswith('--') and _PORT_NAME_RE.search(a.value.replace('-', '_'))
                                               for a in node.args):
                for kw in node.keywords:
                    value = _number(kw.value)
                    if kw.arg == 'default' and isinstance(value, int) and value > 0:
                        add('port-literal', kw.value, str(value))
            if call == 'read' and node.args:
                value = _number(node.args[0])
                if isinstance(value, int) and value >= minimum:
                    add('inline-limit', node.args[0], str(value))
        elif cls is Compare:
            for operand in (node.left, *node.comparators):
                value = _number(operand)
                if value is not None and not isinstance(value, bool) and abs(value) >= minimum and not based(operand):
                    add('inline-limit', operand, _fmt(value))
        elif cls is FunctionDef or cls is AsyncFunctionDef:
            positional = [*node.args.posonlyargs, *node.args.args]
            pairs = list(zip(positional[len(positional) - len(node.args.defaults):], node.args.defaults))
            pairs += [(a, d) for a, d in zip(node.args.kwonlyargs, node.args.kw_defaults) if d is not None]
            has_net = 'net' in contents[id(node)]
            for arg, default in pairs:
                value = _number(default)
                if value is None or isinstance(value, bool):
                    continue
                if _PORT_NAME_RE.search(arg.arg) and isinstance(value, int) and value > 0:
                    add('port-literal', default, str(value))
                if arg.arg == 'timeout' and has_net and value > 0:
                    add('network-timeout-literal', default, _fmt(value))
            if contents[id(node)] >= {'private-mode', 'os-replace'}:
                add('private-atomic-writer', node, node.name)
        elif cls is Assign or cls is AnnAssign:
            targets = node.targets if cls is Assign else [node.target]
            value = _number(node.value) if node.value is not None else None
            if isinstance(value, int) and 1024 <= value <= 65535 and any(
                    isinstance(t, ast.Name) and 'PORT' in t.id.upper() for t in targets):
                add('port-literal', node.value, str(value))
    return findings, schema_hits


# --------------------------------------------------------------------------- javascript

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
        c = text[i]
        if c == '`':
            j, depth = i + 1, 0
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
            append(('tmpl', text[i + 1:min(j, n)], line))
            line += text.count('\n', i, min(j, n))
            i = j + 1
        elif c == '/':
            if regex_allowed():
                j, in_class = i + 1, False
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
                        break
                    j += 1
                if j < n and text[j] == '/':
                    k = j + 1
                    while k < n and text[k].isalpha():
                        k += 1
                    append(('re', text[i + 1:j], line))
                    i = k
                else:
                    append(('p', '/', line))
                    i += 1
            elif text.startswith('/=', i):
                append(('p', '/=', line))
                i += 2
            else:
                append(('p', '/', line))
                i += 1
        elif c in '\'"':
            j = i + 1
            while j < n and text[j] != c and text[j] != '\n':
                j += 2 if text[j] == '\\' else 1
            append(('str', text[i + 1:min(j, n)], line))
            i = j + 1 if j < n and text[j] == c else j
        elif c.isspace():
            i += 1
        elif c.isalpha() or c in '_$':
            m = _JS_IDENT_RE.match(text, i)
            if m is not None:
                append(('id', m.group(0), line))
                i = m.end()
            else:
                append(('p', c, line))
                i += 1
        else:
            op = _JS_PUNCT_RE.match(text, i).group(0)
            append(('p', op, line))
            i += len(op)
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
            if match is None:
                tok_k, tok_v, tok_p = 'p', tail[pos], k + pos
                pos += 1
                continue
            group = match.lastgroup
            if group == 'id':
                tok_k, tok_v, tok_p = 'id', match.group(), k + pos
            elif group == 'num':
                tok_k, tok_v, tok_p = 'num', match.group(), k + pos
            elif group == 'op':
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
            c = text[i]
            tok_pos = i
            if c == '`':
                j, td = i + 1, 0
                while j < n:
                    ch = text[j]
                    if ch == '\\':
                        j += 2
                        continue
                    if td == 0 and ch == '`':
                        break
                    if text.startswith('${', j):
                        td += 1
                        j += 2
                        continue
                    if ch == '}' and td:
                        td -= 1
                    j += 1
                k, v = 'tmpl', text[i + 1:min(j, n)]
                i = j + 1
            elif c == '/':
                allowed = (prev_k is None) or (prev_k == 'p' and prev_v not in (')', ']', '}')) \
                    or (prev_k == 'id' and prev_v in regex_prev)
                if allowed:
                    j, in_class = i + 1, False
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
                            break
                        j += 1
                    if j < n and text[j] == '/':
                        kk = j + 1
                        while kk < n and text[kk].isalpha():
                            kk += 1
                        k, v = 're', text[i + 1:j]
                        i = kk
                    else:
                        k, v = 'p', '/'
                        i += 1
                elif text.startswith('/=', i):
                    k, v = 'p', '/='
                    i += 2
                else:
                    k, v = 'p', '/'
                    i += 1
            elif c in '\'"':
                j = i + 1
                while j < n and text[j] != c and text[j] != '\n':
                    j += 2 if text[j] == '\\' else 1
                k, v = 'str', text[i + 1:min(j, n)]
                i = j + 1 if j < n and text[j] == c else j
            elif c.isspace():
                i += 1
                continue
            elif c.isalpha() or c in '_$':
                ident = _JS_IDENT_RE.match(text, i)
                if ident is not None:
                    k, v = 'id', ident.group(0)
                    i = ident.end()
                else:
                    k, v = 'p', c
                    i += 1
            else:
                v = _JS_PUNCT_RE.match(text, i).group(0)
                k = 'p'
                i += len(v)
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


def scan_javascript(name: str, text: str, rules: dict, *,
                    schema_re: re.Pattern | None = None,
                    schema_prefix: str | None = None) -> tuple[list[Finding], list[tuple]]:
    findings: list[Finding] = []
    schema_hits: list[tuple] = []
    minimum = rules.get('inline-limit', {}).get('minimum', 1000)
    if schema_re is None and 'schema-id-spread' in rules:
        schema_pat = rules['schema-id-spread']['pattern']
        schema_re = re.compile(schema_pat)
        schema_prefix = _literal_prefix(schema_pat)
    has_loopback = 'loopback-literal' in rules
    has_port = 'port-literal' in rules
    has_route = 'control-route-literal' in rules
    has_timer = 'timer-literal' in rules
    has_limit = 'inline-limit' in rules
    schema_fullmatch = schema_re.fullmatch if schema_re is not None else None

    def add(rule, line, key):
        if rule in rules:
            findings.append(Finding(rule, name, line, key, rules[rule]['message']))

    line_pos = 0
    line_num = 1

    def line_at(offset: int) -> int:
        nonlocal line_pos, line_num
        if offset >= line_pos:
            line_num += text.count('\n', line_pos, offset)
            line_pos = offset
            return line_num
        return text.count('\n', 0, offset) + 1

    host_search = _HOST_RE.search
    url_port_finditer = _URL_PORT_RE.finditer
    route_match = _ROUTE_RE.match

    def check_literal(kind: str, value: str, offset: int) -> None:
        if 'localhost' in value or '127' in value:
            if has_loopback:
                match = host_search(value)
                if match:
                    add('loopback-literal', line_at(offset), match.group(0).replace('\\', '').lstrip('/'))
            if kind != 're' and has_port and ':' in value:
                for hit in url_port_finditer(value):
                    add('port-literal', line_at(offset), hit.group(0).rsplit(':', 1)[-1])
        if kind != 're':
            if has_route and value.startswith('/control/') and route_match(value):
                add('control-route-literal', line_at(offset), value)
            if kind == 'str' and schema_fullmatch is not None:
                if (schema_prefix is None or value.startswith(schema_prefix)) and schema_fullmatch(value):
                    schema_hits.append((value, line_at(offset)))

    n = len(text)
    pos = 0
    seg_start = 0
    pending_slice: tuple[int, int] | None = None
    prev_kind: str | None = None
    prev_val: str | None = None
    prev_pos = -1
    seen_limit_nums: set[int] = set()
    regex_prev = _JS_REGEX_PREV_WORDS
    compare_ops = _JS_COMPARE
    scan_finditer = _JS_SCAN_RE.finditer
    skip_ws_com = _JS_SKIP_WS_COM_RE.match
    num_start = _JS_NUMBER_RE.match

    def resolve_prev(s: int):
        nonlocal prev_kind, prev_val, prev_pos, pending_slice
        if seg_start < s:
            j = s - 1
            while j >= seg_start and text[j] in ' \t\r\f\v\n':
                j -= 1
            if j >= seg_start:
                pending_slice = None
                return _last_js_code_token(text, seg_start, j + 1, prev_kind, prev_val, prev_pos)
        if pending_slice is not None:
            ps, pe = pending_slice
            pending_slice = None
            prev_kind, prev_val, prev_pos = _last_js_code_token(text, ps, pe, prev_kind, prev_val, prev_pos)
        return prev_kind, prev_val, prev_pos

    while pos < n:
        jumped = False
        for match in scan_finditer(text, pos):
            s = match.start()
            e = match.end()
            c = text[s]
            if c == '"' or c == "'":
                if e - s >= 2 and text[e - 1] == c:
                    if text[e - 2] != '\\':
                        val = text[s + 1:e - 1]
                    else:
                        bs = 0
                        idx = e - 2
                        while idx > s and text[idx] == '\\':
                            bs += 1
                            idx -= 1
                        val = text[s + 1:e - 1] if bs % 2 == 0 else text[s + 1:e]
                else:
                    val = text[s + 1:e]
                check_literal('str', val, s)
                pending_slice = None
                prev_kind, prev_val, prev_pos = 'str', val, s
                seg_start = e
                continue
            if c == '/':
                if e - s > 1:
                    # Comment (`//...` or `/*...*/`)
                    if seg_start < s and text[seg_start:s].strip():
                        pending_slice = (seg_start, s)
                    seg_start = e
                    continue
                pk, pv, _ = resolve_prev(s)
                allowed = (pk is None) or (pk == 'p' and pv not in (')', ']', '}')) \
                    or (pk == 'id' and pv in regex_prev)
                if allowed:
                    j, in_class = s + 1, False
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
                            break
                        j += 1
                    if j < n and text[j] == '/':
                        k = j + 1
                        while k < n and text[k].isalpha():
                            k += 1
                        val = text[s + 1:j]
                        check_literal('re', val, s)
                        pending_slice = None
                        prev_kind, prev_val, prev_pos = 're', val, s
                        pos = k
                        seg_start = pos
                        jumped = True
                        break
                    pending_slice = None
                    prev_kind, prev_val, prev_pos = 'p', '/', s
                    seg_start = e
                    continue
                if text.startswith('/=', s):
                    pending_slice = None
                    prev_kind, prev_val, prev_pos = 'p', '/=', s
                    pos = s + 2
                    seg_start = pos
                    jumped = True
                    break
                pending_slice = None
                prev_kind, prev_val, prev_pos = 'p', '/', s
                seg_start = e
                continue
            if c == '`':
                j, depth = s + 1, 0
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
                val = text[s + 1:min(j, n)]
                check_literal('tmpl', val, s)
                pending_slice = None
                prev_kind, prev_val, prev_pos = 'tmpl', val, s
                pos = j + 1
                seg_start = pos
                jumped = True
                break
            if c == 's':
                if has_timer and (s == 0 or text[s - 1] != '$') and (e == n or text[e] != '$'):
                    after_pos = skip_ws_com(text, e).end()
                    if after_pos < n and text[after_pos] == '(':
                        hit = _js_timer_last_arg(text, after_pos)
                        if hit is not None:
                            number = _js_number(hit[0])
                            if number:
                                add('timer-literal', line_at(hit[1]), _fmt(number))
                pending_slice = None
                prev_kind, prev_val, prev_pos = 'id', text[s:e], s
                seg_start = e
                continue
            op = text[s:e]
            if op in compare_ops and has_limit:
                j = s - 1
                while j >= seg_start and text[j] in ' \t\r\f\v\n':
                    j -= 1
                if j >= seg_start:
                    cj = text[j]
                    if cj.isdigit() or cj in '._':
                        pk, pv, pp = _last_js_code_token(text, seg_start, j + 1, prev_kind, prev_val, prev_pos)
                        if pk == 'num' and pp not in seen_limit_nums:
                            number = _js_number(pv)
                            if number is not None and number >= minimum:
                                seen_limit_nums.add(pp)
                                add('inline-limit', line_at(pp), _fmt(number))
                elif pending_slice is not None or prev_kind == 'num':
                    pk, pv, pp = resolve_prev(s)
                    if pk == 'num' and pp not in seen_limit_nums:
                        number = _js_number(pv)
                        if number is not None and number >= minimum:
                            seen_limit_nums.add(pp)
                            add('inline-limit', line_at(pp), _fmt(number))
                k = e
                while k < n and text[k] in ' \t\r\f\v\n':
                    k += 1
                if k < n and text[k] == '/':
                    k = skip_ws_com(text, k).end()
                if k < n and (text[k].isdigit() or text[k] == '.'):
                    nm = num_start(text, k)
                    if nm is not None and k not in seen_limit_nums:
                        number = _js_number(nm.group())
                        if number is not None and number >= minimum:
                            seen_limit_nums.add(k)
                            add('inline-limit', line_at(k), _fmt(number))
            pending_slice = None
            prev_kind, prev_val, prev_pos = 'p', op, s
            seg_start = e
        if not jumped:
            break
    return findings, schema_hits


# --------------------------------------------------------------------------- scan

def scan(root: Path = ROOT, config: dict | None = None, *,
         parsed: dict[str, ast.AST] | None = None,
         parsed_paths: set[str] | frozenset[str] | None = None) -> list[Finding]:
    root = Path(root)
    config = config or load_config(root)
    rules = config['rules']
    pre_parsed: dict[str, tuple[bytes, ast.AST]] = {}
    vocabularies = []
    for spec in rules.get('vocabulary-literal', {}).get('vocabularies', []):
        values, span = _vocabulary(root, spec, pre_parsed=pre_parsed)
        if not values:
            raise ValueError(f'Vocabulary {spec["id"]} has no values in {spec["owner"]}:{spec["symbol"]}')
        vocabularies.append({**spec, 'values': values, 'span': span})
    vocab_union = frozenset().union(*(v['values'] for v in vocabularies)) if vocabularies else frozenset()
    spread = rules.get('schema-id-spread')
    schema_re = re.compile(spread['pattern']) if spread else None
    schema_prefix = _literal_prefix(spread['pattern']) if spread else None
    files = scoped_files(root, config)
    findings: list[Finding] = []
    schema_index: dict[str, list[tuple[str, int]]] = defaultdict(list)
    for name in files['python']:
        cached = pre_parsed.pop(name, None)
        if cached is not None:
            raw_bytes, cached_tree = cached
        else:
            raw_bytes, cached_tree = (root / name).read_bytes(), None
        found, hits = scan_python(name, raw_bytes, rules, vocabularies,
                                  parsed=parsed, parsed_paths=parsed_paths, tree=cached_tree,
                                  schema_re=schema_re, schema_prefix=schema_prefix, vocab_union=vocab_union)
        findings += found
        for value, line in hits:
            schema_index[value].append((name, line))
    for name in files['javascript']:
        found, hits = scan_javascript(name, (root / name).read_text(encoding='utf-8', errors='replace'), rules,
                                      schema_re=schema_re, schema_prefix=schema_prefix)
        findings += found
        for value, line in hits:
            schema_index[value].append((name, line))
    mirrors = list(config.get('mirrors', []))
    if spread:
        registry = load_schema_registry(root, spread) if spread.get('registry') else {}
        for value, hits in schema_index.items():
            entry = registry.get(value)
            if entry is not None:
                # Registered IDs: Python imports schema_ids; non-importing runtimes keep verified mirrors.
                for path, line in hits:
                    if path.endswith('.py'):
                        findings.append(Finding('schema-id-spread', path, line, value,
                                                f'Registered schema ID; use schema_ids.ID[{entry["name"]!r}].'))
                    else:
                        findings.append(Finding('schema-id-spread', path, line, value, spread['message']))
            elif len({path for path, _ in hits}) > spread.get('maxFiles', 1):
                findings += [Finding('schema-id-spread', path, line, value, spread['message']) for path, line in hits]
        for value, entry in registry.items():
            if entry['mirrors']:
                mirrors.append({'rule': 'schema-id-spread', 'key': value, 'paths': entry['mirrors'],
                                'source': f'{spread["registry"]}#/ids/{entry["name"]}/id'})
    allowed = {(a['rule'], a['path'], a['key']) for a in config.get('allow', [])}
    owners = {rule_id: set(rule.get('owners', [])) for rule_id, rule in rules.items()}
    findings = [f for f in findings if f.path not in owners.get(f.rule, ()) and (f.rule, f.path, f.key) not in allowed]
    findings = apply_mirrors(root, mirrors, findings)
    return sorted(findings, key=lambda f: (f.rule, f.path, f.line, f.key))


HARD_RULES = frozenset({'mirror-drift', 'mirror-stale', 'parse-error'})


def resolve_source(root: Path, source: str, *, _cache: dict[str, object] | None = None):
    """Resolve ``path#/json/pointer`` against a repository JSON file."""
    path, _, pointer = source.partition('#')
    if _cache is not None and path in _cache:
        value = _cache[path]
    else:
        value = json.loads((root / path).read_bytes())
        if _cache is not None:
            _cache[path] = value
    for part in [p.replace('~1', '/').replace('~0', '~') for p in pointer.split('/')[1:]]:
        value = value[int(part)] if isinstance(value, list) else value[part]
    return value


def apply_mirrors(root: Path, mirrors: list, findings: list[Finding]) -> list[Finding]:
    """Suppress declared copies in runtimes that cannot import the SSoT, after verifying them.

    A mirror whose SSoT value differs from its key reports ``mirror-drift``; a declared path
    that no longer contains the copy reports ``mirror-stale``. Both fail ``check`` regardless
    of the baseline.
    """
    by_bucket: dict[tuple[str, str, str], list[Finding]] = defaultdict(list)
    for finding in findings:
        by_bucket[(finding.rule, finding.path, finding.key)].append(finding)
    claimed: Counter[tuple[str, str, str]] = Counter()
    suppressed: set[tuple[str, str, str]] = set()
    extra: list[Finding] = []
    source_cache: dict[str, object] = {}
    for mirror in mirrors:
        if set(mirror) - {'rule', 'key', 'paths', 'source', 'name'} or not mirror.get('paths'):
            raise ValueError(f'Invalid mirror declaration: {mirror}')
        try:
            value = resolve_source(root, mirror['source'], _cache=source_cache)
        except (OSError, KeyError, IndexError, ValueError):
            value = None
        expected = value if isinstance(value, str) else _fmt(value) if type(value) in (int, float) else None
        anchor = mirror['source'].partition('#')[0]
        if expected != mirror['key']:
            extra.append(Finding('mirror-drift', anchor, 1, f'{mirror["rule"]}:{mirror["key"]}',
                                 f'Mirror source {mirror["source"]} is {value!r}; update the declared copies and the mirror key.'))
            continue
        for path in mirror['paths']:
            bucket = (mirror['rule'], path, mirror['key'])
            claimed[bucket] += 1
            if len(by_bucket.get(bucket, ())) < claimed[bucket]:
                extra.append(Finding('mirror-stale', path, 1, f'{mirror["rule"]}:{mirror["key"]}',
                                     f'Declared mirror of {mirror["source"]} no longer appears here; remove the declaration.'))
            else:
                suppressed.add(bucket)
    return [f for f in findings if (f.rule, f.path, f.key) not in suppressed] + extra


def load_schema_registry(root: Path, spread: dict) -> dict[str, dict]:
    data = json.loads((root / spread['registry']).read_bytes())
    if data.get('schema') != 'figma-flow-schema-id-registry-v1' or not isinstance(data.get('ids'), dict):
        raise ValueError('Unknown schema ID registry')
    pattern = re.compile(spread['pattern'])
    result = {}
    for name, entry in data['ids'].items():
        if (not isinstance(entry, dict) or set(entry) - {'id', 'mirrors', 'description'}
                or not isinstance(entry.get('id'), str) or not pattern.fullmatch(entry['id'])
                or not isinstance(entry.get('mirrors', []), list) or entry['id'] in result):
            raise ValueError(f'Invalid schema ID registry entry {name}')
        result[entry['id']] = {'name': name, 'mirrors': list(entry.get('mirrors', []))}
    return result


def counts(findings) -> dict[str, int]:
    return dict(sorted(Counter(f.bucket for f in findings).items()))


def load_baseline(root: Path, config: dict) -> dict[str, int]:
    path = root / config['baseline']
    if not path.is_file():
        return {}
    data = json.loads(path.read_bytes())
    if data.get('schema') != BASELINE_SCHEMA or not isinstance(data.get('entries'), dict):
        raise ValueError('Unknown SSoT baseline schema')
    return {key: int(value) for key, value in data['entries'].items()}


def compare(findings, baseline: dict[str, int]) -> dict:
    current = counts(findings)
    grown = {k: (baseline.get(k, 0), v) for k, v in current.items() if v > baseline.get(k, 0)}
    stale = {k: (v, current.get(k, 0)) for k, v in baseline.items() if current.get(k, 0) < v}
    return {'current': current, 'grown': grown, 'stale': stale}


def check(root: Path = ROOT, *, parsed: dict[str, ast.AST] | None = None,
          parsed_paths: set[str] | frozenset[str] | None = None) -> list[dict]:
    """Return maintenance findings: new debt beyond the baseline and resolved-but-unlocked debt."""
    root = Path(root)
    config = load_config(root)
    findings = scan(root, config, parsed=parsed, parsed_paths=parsed_paths)
    result = compare(findings, load_baseline(root, config))
    problems = []
    by_bucket = defaultdict(list)
    for finding in findings:
        by_bucket[finding.bucket].append(finding)
    for finding in findings:
        if finding.rule in HARD_RULES:
            problems.append({'path': finding.path, 'line': finding.line,
                             'message': f'[ssot:{finding.rule}] {finding.key}: {finding.message}'})
    for bucket, (allowed, found) in result['grown'].items():
        if bucket.split('|', 1)[0] in HARD_RULES:
            continue
        for finding in by_bucket[bucket]:
            problems.append({'path': finding.path, 'line': finding.line,
                             'message': f'[ssot:{finding.rule}] {finding.key}: {finding.message} '
                                        f'({found} found, baseline allows {allowed})'})
    for bucket, (allowed, found) in result['stale'].items():
        problems.append({'path': config['baseline'], 'line': 1,
                         'message': f'[ssot:baseline] {bucket} dropped from {allowed} to {found}; '
                                    'lock it in with `python3 -B tools/ssot_scan.py baseline --write`.'})
    return problems


def write_baseline(root: Path, *, allow_growth: bool = False) -> dict:
    config = load_config(root)
    findings = scan(root, config)
    result = compare(findings, load_baseline(root, config))
    hard = [f for f in findings if f.rule in HARD_RULES]
    if hard:
        raise ValueError('Fix mirror/parse problems before writing a baseline: '
                         + ', '.join(f'{f.path}:{f.rule}:{f.key}' for f in hard))
    if result['grown'] and not allow_growth:
        raise ValueError('New SSoT debt found; fix it or rerun with --allow-growth after review: '
                         + ', '.join(sorted(result['grown'])))
    path = root / config['baseline']
    raw = (json.dumps({'schema': BASELINE_SCHEMA, 'entries': result['current']}, indent=2,
                      ensure_ascii=False) + '\n').encode()
    fd, temporary = tempfile.mkstemp(prefix='.' + path.name + '-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(raw)
        os.chmod(temporary, 0o644)
        Path(temporary).replace(path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    return {'entries': len(result['current']), 'findings': len(findings),
            'removed': len(result['stale']), 'added': len(result['grown'])}


def summary(root: Path = ROOT) -> dict:
    config = load_config(root)
    findings = scan(root, config)
    baseline = load_baseline(root, config)
    result = compare(findings, baseline)
    rules = defaultdict(lambda: {'findings': 0, 'files': set(), 'new': 0})
    for finding in findings:
        row = rules[finding.rule]
        row['findings'] += 1
        row['files'].add(finding.path)
    for bucket, (allowed, found) in result['grown'].items():
        rules[bucket.split('|', 1)[0]]['new'] += found - allowed
    return {'schema': 'figma-flow-ssot-summary-v1', 'findings': len(findings),
            'new': sum(r['new'] for r in rules.values()), 'stale_buckets': len(result['stale']),
            'rules': {rule: {'findings': row['findings'], 'files': len(row['files']), 'new': row['new']}
                      for rule, row in sorted(rules.items())}}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest='command', required=True)
    listing = commands.add_parser('scan', help='List every finding (baselined or not)')
    listing.add_argument('--json', action='store_true')
    listing.add_argument('--rule')
    listing.add_argument('--path', help='fnmatch pattern for repository-relative paths')
    commands.add_parser('summary', help='Counts per rule, including new debt beyond the baseline')
    commands.add_parser('check', help='Fail on new debt or on resolved debt not yet removed from the baseline')
    baseline = commands.add_parser('baseline', help='Rewrite the ratchet baseline from the current scan')
    baseline.add_argument('--write', action='store_true', required=True)
    baseline.add_argument('--allow-growth', action='store_true',
                          help='Accept new debt (requires review; prefer fixing it)')
    args = parser.parse_args(argv)
    try:
        if args.command == 'scan':
            findings = [f for f in scan(ROOT) if (not args.rule or f.rule == args.rule)
                        and (not args.path or fnmatch.fnmatchcase(f.path, args.path))]
            if args.json:
                print(json.dumps([asdict(f) for f in findings], ensure_ascii=False, indent=2))
            else:
                for f in findings:
                    print(f'{f.path}:{f.line}: [{f.rule}] {f.key}')
                print(f'{len(findings)} finding(s)', file=sys.stderr)
            return 0
        if args.command == 'summary':
            print(json.dumps(summary(ROOT), ensure_ascii=False, indent=2))
            return 0
        if args.command == 'check':
            problems = check(ROOT)
            for item in problems:
                print(f"{item['path']}:{item['line']}: {item['message']}", file=sys.stderr)
            return int(bool(problems))
        print(json.dumps(write_baseline(ROOT, allow_growth=args.allow_growth)))
        return 0
    except (OSError, ValueError) as error:
        parser.exit(1, f'ssot_scan: {error}\n')


if __name__ == '__main__':
    raise SystemExit(main())
