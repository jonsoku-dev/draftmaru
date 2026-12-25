#!/usr/bin/env python3
"""Stop personal paths, secrets, private terms, internal records and unknown accounts from leaving this machine.

  publish_guard.py tree                      scan the staged tree (or the files on disk without Git) and the docs bundle
  publish_guard.py push REMOTE URL < refs    pre-push: check the push account, then every pushed commit and tag
  publish_guard.py commits RANGE             scan the commits in RANGE and their author emails
  publish_guard.py accounts add|remove OWNER/REPO LOGIN

Home paths and token formats are checked everywhere. Emails, private terms, internal record paths and
the push account are maintainer checks: they run only for a github.com repository listed in
.github/push-accounts.json, so forks, mirrors, ZIP copies and non-GitHub remotes skip them.
"""
from collections import Counter
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
ALLOW_FILE = 'tools/publish-guard-allow.json'
ACCOUNTS_FILE = '.github/push-accounts.json'
ZERO = '0' * 40
GH_HELP = 'gh auth login 후 다시 푸시'
DOCS_BUNDLE = 'library/docs-site'
SKIPPED_DIRS = {'.git', 'node_modules', '.venv', '__pycache__', '.draftmaru', '.local'}

DENIED_PATHS = (
    (re.compile(r'^docs/llm-wiki/', re.IGNORECASE), 'internal wiki'),
    (re.compile(r'^release/reviews/', re.IGNORECASE), 'release review record'),
    (re.compile(r'(^|/)[^/]*roadmap[^/]*/', re.IGNORECASE), 'roadmap folder'),
    (re.compile(r'^\.(specify|ael|design-gate)/', re.IGNORECASE), 'enforcement tooling'),
    (re.compile(r'^specs/[^/]+/(plan|tasks|research|quickstart|request|requirements)\.md$', re.IGNORECASE), 'agent plan or task document'),
    (re.compile(r'(^|/)\.(local|draftmaru)/', re.IGNORECASE), 'local workspace state'),
    (re.compile(r'^(evidence|captures|receipts)/', re.IGNORECASE), 'local evidence or capture folder'),
    (re.compile(r'(^|/)visual-review-images/', re.IGNORECASE), 'review capture folder'),
)
HOME_PATH = re.compile(r'(?:/Users/|/home/|[A-Za-z]:(?:\\Users\\|\\\\Users\\\\))([\w][\w.-]*)')
# Each pattern carries the literal text every match of it contains, so a file or line without that text skips the regex.
HOME_MARKS = (b'/Users/', b'/home/', b':\\Users\\', b':\\\\Users\\\\')
TOKENS = (
    (re.compile(r'\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{30,}|\bgithub_pat_[A-Za-z0-9_]{30,}'), 'GitHub token',
     (b'ghp_', b'gho_', b'ghu_', b'ghs_', b'ghr_', b'github_pat_')),
    (re.compile(r'\bAKIA[0-9A-Z]{16}\b'), 'AWS access key', (b'AKIA',)),
    (re.compile(r'-----BEGIN [A-Z ]*PRIVATE KEY(?: BLOCK)?-----'), 'private key', (b'PRIVATE KEY-----', b'PRIVATE KEY BLOCK-----')),
    (re.compile(r'\bxox[abposr]-[A-Za-z0-9-]{10,}'), 'Slack token', (b'xox',)),
    (re.compile(r'\bsk-(?:ant-|proj-)?[A-Za-z0-9_-]{32,}'), 'API secret key', (b'sk-',)),
    (re.compile(r'\bfigd_[A-Za-z0-9_-]{20,}'), 'Figma token', (b'figd_',)),
    (re.compile(r'\bAIza[0-9A-Za-z_-]{35}(?![0-9A-Za-z_-])'), 'Google API key', (b'AIza',)),
)
REMOTE = re.compile(r'^(?:(?P<scheme>[a-z+]+)://(?:[^@/]+@)?(?P<host>[^/:]+)(?::\d+)?/|(?:[^@/:]+@)?(?P<alias>[^:/]+):)'
                    r'(?P<owner>[^/]+)/(?P<repo>[^/]+?)(?:\.git)?/?$')


class Blocked(Exception):
    pass


def git(*args, input=None, check=True):
    try:
        result = subprocess.run(['git', *args], cwd=ROOT, input=input, capture_output=True, check=False)
    except OSError as error:
        raise Blocked(f'git is not available: {error}') from None
    if check and result.returncode:
        raise Blocked(f'git {" ".join(args)} failed: {result.stderr.decode(errors="replace").strip()}')
    return result.stdout


def in_git_checkout():
    try:
        return git('rev-parse', '--is-inside-work-tree', check=False).strip() == b'true'
    except Blocked:
        return False


def gh(*args):
    if not shutil.which('gh'):
        return None
    result = subprocess.run(['gh', *args], cwd=ROOT, capture_output=True, text=True, check=False)
    return result.stdout.strip() if result.returncode == 0 else None


def read_json(relative):
    path = ROOT / relative
    return json.loads(path.read_text(encoding='utf-8')) if path.is_file() else {}


def load_allow():
    data = read_json(ALLOW_FILE)
    return {name.lower() for name in data.get('placeholderNames', [])}, Counter((row['file'], row['line']) for row in data.get('tokens', []))


def private_terms():
    raw = os.environ.get('PUBLISH_GUARD_TERMS')
    if raw is None:
        path = Path.home() / '.config/draftmaru/guard-terms'
        raw = path.read_text(encoding='utf-8') if path.is_file() else None
    if raw is None:
        return None
    return [term.strip().lower() for term in raw.splitlines() if term.strip() and not term.lstrip().startswith('#')]


def _remote_repo_with_scheme(url):
    match = REMOTE.match(url.strip())
    if not match:
        raise Blocked(f'Cannot read OWNER/REPO from the push URL {url!r}.')
    host = (match['host'] or match['alias']).rstrip('.').lower()
    return match['scheme'], host, match['owner'], match['repo']


def resolves_to_github(host, *, allow_ssh_config=True):
    clean = host.rstrip('.').lower()
    if clean in ('github.com', 'www.github.com', 'ssh.github.com'):
        return True
    if not allow_ssh_config or not shutil.which('ssh'):
        return False
    result = subprocess.run(['ssh', '-G', host], capture_output=True, text=True, check=False)
    return any(line.lower() in ('hostname github.com', 'hostname ssh.github.com') for line in result.stdout.splitlines())


def guarded_repos():
    return {name.lower(): {login.lower() for login in logins} for name, logins in read_json(ACCOUNTS_FILE).items()}


def guarded_slug(url, repos=None):
    """OWNER/REPO when URL is a github.com repository listed in the accounts file, else None."""
    try:
        scheme, host, owner, repo = _remote_repo_with_scheme(url)
    except Blocked:
        return None
    slug = f'{owner}/{repo}'.lower()
    guarded = guarded_repos() if repos is None else repos
    allow_ssh = scheme in (None, 'ssh', 'git+ssh')
    return slug if slug in guarded and resolves_to_github(host, allow_ssh_config=allow_ssh) else None


def checkout_is_guarded(in_git=None, repos=None):
    guarded = guarded_repos() if repos is None else repos
    if not guarded or not (in_git_checkout() if in_git is None else in_git):
        return False
    urls = git('config', '--get-regexp', r'^remote\..*\.(push)?url$', check=False).decode().splitlines()
    return any(guarded_slug(line.split(None, 1)[-1], repos=guarded) for line in urls)


def hooks_reminder():
    """The hooks-off warning for maintainers; None anywhere else, including without Git."""
    try:
        repos = guarded_repos()
        if not repos:
            return None
        if git('config', 'core.hooksPath', check=False).decode().strip() == '.githooks':
            return None
        if not checkout_is_guarded(repos=repos):
            return None
    except Blocked:
        return None
    return 'the leak-check hooks are off. Turn them on with `git config core.hooksPath .githooks`.'


_MARK_RE_CACHE = {}
_TOKEN_BYTES_RE_CACHE = {}
_UTF8_DOTTED_I = b'\xc4\xb0'
_UTF8_KELVIN = b'\xe2\x84\xaa'
_STANDARD_HOME_MARKS = HOME_MARKS
_HOME_SEARCH_MARKS = (b'/Users/', b'/home/', b'Users\\')
_UNIX_HOME_BYTES_RE = re.compile(rb'/(?:Users|home)/[\w\x80-\xff]', re.ASCII)
_WIN_HOME_BYTES_RE = re.compile(rb'[A-Za-z]:(?:\\Users\\|\\\\Users\\\\)[\w\x80-\xff]', re.ASCII)
# UTF-16 and UTF-32 put NUL bytes between ASCII characters, so no mark above is in the bytes of such a file.
_WIDE_BOMS = ((b'\xff\xfe\0\0', 'utf-32-le'), (b'\0\0\xfe\xff', 'utf-32-be'), (b'\xff\xfe', 'utf-16-le'), (b'\xfe\xff', 'utf-16-be'))
_WIDE_READINGS = (
    ('utf-16-le', 0), ('utf-16-be', 0),
    ('utf-32-le', 0), ('utf-32-be', 0),
    ('utf-16-le', 1), ('utf-16-be', 1),
    ('utf-32-le', 1), ('utf-32-be', 1),
    ('utf-32-le', 2), ('utf-32-be', 2),
    ('utf-32-le', 3), ('utf-32-be', 3),
)


def _wide_marks(marks):
    """Each mark as UTF-16 and as UTF-32 spell it, in either byte order and from any offset."""
    return [gap.join(bytes([byte]) for byte in mark) for mark in marks for gap in (b'\0', b'\0\0\0')]


def _wide_candidates(data, marked, find_terms):
    """Candidate (UTF-8 copy, home, tokens, found) readings of `data` as UTF-16 or UTF-32 that match a rule."""
    if data.startswith(b'\xff\xfe\0\0'):
        # UTF-16-LE BOM followed by a leading NUL scalar starts with the same 4 bytes as UTF-32-LE BOM.
        bom_readings = (('utf-32-le', 4), ('utf-16-le', 2))
    else:
        bom_readings = ()
        for bom, codec in _WIDE_BOMS[1:]:
            if data.startswith(bom):
                bom_readings = ((codec, len(bom)),)
                break
    readings = tuple(dict.fromkeys(bom_readings + _WIDE_READINGS))
    candidates = []
    for codec, start in readings:
        view = data[start:].decode(codec, errors='replace').encode('utf-8', errors='replace')
        home, tokens, _mark_hit = marked(view)
        found = find_terms(view)
        if home or tokens or found:
            candidates.append((view, home, tokens, found))
    return tuple(candidates)


def _wide_terms_regex(terms):
    if not terms:
        return None
    if any(not term.isascii() for term in terms):
        return re.compile(rb'\x00')
    branches = []
    for term in terms:
        chars = [re.escape(ch.encode('ascii')) for ch in term]
        if len(chars) == 1:
            branches.append(b'(?:\x00' + chars[0] + b'|' + chars[0] + b'\x00)')
        else:
            for gap in (b'\x00', b'\x00\x00\x00'):
                branches.append(gap.join(chars))
    return re.compile(b'(?i:' + b'|'.join(branches) + b')', re.ASCII)


def _trie_bytes_regex(marks):
    tree = {}
    for mark in sorted(set(marks)):
        if not mark:
            continue
        node = tree
        for byte in mark:
            node = node.setdefault(byte, {})
        node[None] = True
    if not tree:
        return re.compile(rb'(?!)')

    def emit(node):
        if None in node:
            return b''
        children = sorted((byte, child) for byte, child in node.items() if byte is not None)
        singles, others = [], []
        for byte, child in children:
            if None in child:
                singles.append(byte)
            else:
                others.append((byte, child))
        parts = []
        if len(singles) > 1:
            escaped = b''.join(
                b'\\' + bytes([byte]) if byte in b'\\-[]^' else bytes([byte])
                for byte in singles
            )
            parts.append(b'[' + escaped + b']')
        elif len(singles) == 1:
            parts.append(re.escape(bytes([singles[0]])))
        for byte, child in others:
            prefix = [byte]
            cur = child
            while len(cur) == 1 and None not in cur:
                next_byte, next_cur = next(iter(cur.items()))
                prefix.append(next_byte)
                cur = next_cur
            parts.append(re.escape(bytes(prefix)) + emit(cur))
        return parts[0] if len(parts) == 1 else b'(?:' + b'|'.join(parts) + b')'

    return re.compile(emit(tree))


def _token_bytes_regex(pattern):
    key = (pattern.pattern, pattern.flags)
    if key in _TOKEN_BYTES_RE_CACHE:
        return _TOKEN_BYTES_RE_CACHE[key]
    raw = pattern.pattern
    if raw.isascii() and (pattern.flags & ~re.UNICODE) == 0 and not any(
        token in raw for token in (r'\w', r'\d', r'\s', r'\W', r'\D', r'\S')
    ):
        compiled = re.compile(raw.replace(r'\b', '').encode('ascii'))
    else:
        compiled = None
    _TOKEN_BYTES_RE_CACHE[key] = compiled
    return compiled


def _mark_regex(home_marks, token_entries, extra_marks=()):
    """Two byte patterns: every mark in its plain or its wide spelling, and the wide spellings alone."""
    key = (home_marks, tuple(entry[2] for entry in token_entries), extra_marks)
    compiled = _MARK_RE_CACHE.get(key)
    if compiled is None:
        all_marks = list(_HOME_SEARCH_MARKS if home_marks == _STANDARD_HOME_MARKS else home_marks)
        for entry in token_entries:
            all_marks.extend(entry[2])
        wide = _wide_marks(all_marks)
        compiled = _trie_bytes_regex([*all_marks, *extra_marks, *wide]), _trie_bytes_regex(wide)
        _MARK_RE_CACHE[key] = compiled
    return compiled


def _scan_utf8_case_windows(data, needle, candidate_terms, max_len, already_found):
    remaining = [term for term in candidate_terms if term not in already_found]
    if not remaining:
        return []
    pos = data.find(needle)
    if pos == -1:
        return []
    pad = max_len * 3 + 4
    needle_len = len(needle)
    data_len = len(data)
    windows = []
    while pos != -1:
        start = pos - pad if pos > pad else 0
        end = pos + needle_len + pad
        if end > data_len:
            end = data_len
        if windows and start <= windows[-1][1]:
            if end > windows[-1][1]:
                windows[-1] = (windows[-1][0], end)
        else:
            windows.append((start, end))
        pos = data.find(needle, pos + needle_len)
    extra = []
    for start, end in windows:
        chunk = data[start:end].decode('utf-8', errors='replace').lower()
        still = []
        for term in remaining:
            if term in chunk:
                extra.append(term)
            else:
                still.append(term)
        if not still:
            break
        remaining = still
    return extra


def _read_blob_map(entries):
    """entries: [(path, blob id)] -> {blob id: bytes} in one git cat-file process."""
    if not entries:
        return {}
    unique = []
    first_path = {}
    for path, blob in entries:
        if blob not in first_path:
            first_path[blob] = path
            unique.append(blob)
    out = git('cat-file', '--batch', input=''.join(f'{blob}\n' for blob in unique).encode())
    contents, at = {}, 0
    for blob in unique:
        path = first_path[blob]
        try:
            header_end = out.index(b'\n', at)
            parts = out[at:header_end].split()
            if len(parts) != 3 or parts[1] != b'blob':
                raise ValueError('not a blob')
            size = int(parts[2])
        except (ValueError, IndexError):
            raise Blocked(f'Cannot read blob {blob} for {path}.') from None
        contents[blob] = out[header_end + 1:header_end + 1 + size]
        at = header_end + 2 + size
    return contents


def read_blobs(entries):
    """entries: [(path, blob id)] -> [(path, bytes)] in one git cat-file process."""
    contents = _read_blob_map(entries)
    return [(path, contents[blob]) for path, blob in entries]


def disk_files(top, skip=()):
    files = []
    for directory, folders, names in os.walk(top):
        kept_folders = []
        for name in sorted(folders):
            if name in SKIPPED_DIRS:
                continue
            path = Path(directory, name)
            relative = path.relative_to(ROOT).as_posix()
            if path.is_symlink():
                if relative not in skip:
                    files.append((relative, os.readlink(path).encode('utf-8', 'surrogateescape')))
            else:
                kept_folders.append(name)
        folders[:] = kept_folders
        for name in sorted(names):
            path = Path(directory, name)
            relative = path.relative_to(ROOT).as_posix()
            if relative in skip:
                continue
            if path.is_symlink():
                files.append((relative, os.readlink(path).encode('utf-8', 'surrogateescape')))
            elif path.is_file():
                files.append((relative, path.read_bytes()))
    return files


def staged_files(in_git=None):
    if not (in_git_checkout() if in_git is None else in_git):
        return disk_files(ROOT)
    rows = git('ls-files', '-s', '-z').decode().split('\0')
    entries = [(row.split('\t', 1)[1], row.split()[1]) for row in rows if row and not row.startswith('160000')]
    if not entries:  # copied, untracked, into a larger repository
        return disk_files(ROOT)
    bundle = ROOT / DOCS_BUNDLE
    extra = disk_files(bundle, {path for path, _ in entries}) if bundle.is_dir() else []
    return read_blobs(entries) + extra


def commits_files(commits):
    """commits: [sha, ...] -> {sha: [(path, bytes), ...]} in two git processes."""
    if not commits:
        return {}
    rows = git(
        'diff-tree', '--stdin', '-r', '-z', '--root', '--relative', '--diff-filter=AMRCT', '-m',
        input=''.join(f'{commit}\n' for commit in commits).encode(),
    ).decode().split('\0')
    by_commit = {commit: {} for commit in commits}
    current, index = None, 0
    while index < len(rows) - 1:
        row = rows[index]
        if not row.startswith(':'):
            current = row.split()[0]
            by_commit.setdefault(current, {})
            index += 1
            continue
        meta = row.split()
        renamed = meta[-1][:1] in 'RC'
        path = rows[index + 2] if renamed else rows[index + 1]
        if meta[1] != '160000' and current is not None:
            by_commit[current][path] = meta[3]
        index += 3 if renamed else 2
    ordered = {commit: sorted(by_commit[commit].items()) for commit in commits}
    contents = _read_blob_map([item for commit in commits for item in ordered[commit]])
    return {
        commit: [(path, contents[blob]) for path, blob in ordered[commit]]
        for commit in commits
    }


def _prepare_scan(terms, guarded):
    terms = terms if guarded else None
    home_marks_str = tuple(mark.decode() for mark in HOME_MARKS)
    token_entries = tuple(
        (pattern, label, marks, tuple(mark.decode() for mark in marks), _token_bytes_regex(pattern))
        for pattern, label, marks in TOKENS
    )
    ascii_terms = tuple(term.encode('ascii') for term in terms) if terms and all(term.isascii() for term in terms) else None
    i_terms = tuple(term for term in terms if term.endswith('i')) if ascii_terms is not None else ()
    k_terms = tuple(term for term in terms if 'k' in term) if ascii_terms is not None else ()
    max_i_len = max((len(term) for term in i_terms), default=0)
    max_k_len = max((len(term) for term in k_terms), default=0)
    extra_marks = ((_UTF8_DOTTED_I,) if i_terms else ()) + ((_UTF8_KELVIN,) if k_terms else ())
    mark_re, wide_re = _mark_regex(HOME_MARKS, token_entries, extra_marks)
    wide_terms_re = _wide_terms_regex(terms)
    denied = DENIED_PATHS if guarded else ()
    standard_home_marks = HOME_MARKS == _STANDARD_HOME_MARKS
    return (
        terms, home_marks_str, token_entries, mark_re, wide_re, wide_terms_re, ascii_terms,
        i_terms, k_terms, max_i_len, max_k_len, denied, standard_home_marks,
    )


def _scan_with_plan(files, allow, plan, content_cache):
    names, token_lines = allow
    token_budget = dict(token_lines) if isinstance(token_lines, dict) else {key: 1 for key in token_lines}
    (
        terms, home_marks_str, token_entries, mark_re, wide_re, wide_terms_re, ascii_terms,
        i_terms, k_terms, max_i_len, max_k_len, denied, standard_home_marks,
    ) = plan
    findings = []

    def marked(data):
        """(home, tokens, mark_hit): the home path and token checks that a byte search says `data` may trip."""
        home = False
        tokens = []
        mark_hit = mark_re.search(data) is not None
        if mark_hit:
            if standard_home_marks:
                if (b'/Users/' in data or b'/home/' in data) and _UNIX_HOME_BYTES_RE.search(data) is not None:
                    home = True
                elif (b':\\Users\\' in data or b':\\\\Users\\\\' in data) and _WIN_HOME_BYTES_RE.search(data) is not None:
                    home = True
            else:
                home = any(mark in data for mark in HOME_MARKS)
            for pattern, label, byte_marks, str_marks, bytes_re in token_entries:
                if len(byte_marks) == 1:
                    hit = byte_marks[0] in data
                else:
                    hit = any(mark in data for mark in byte_marks)
                if hit and (bytes_re is None or bytes_re.search(data) is not None):
                    tokens.append((pattern, label, str_marks))
        return home, tuple(tokens), mark_hit

    def find_terms(data, decoded_text=None):
        if ascii_terms is not None:
            lower_bytes = data.lower()
            found_list = [term for term, bterm in zip(terms, ascii_terms) if bterm in lower_bytes]
            if b'\xc4' in data or b'\xe2' in data:
                if i_terms:
                    found_list.extend(_scan_utf8_case_windows(data, _UTF8_DOTTED_I, i_terms, max_i_len, found_list))
                if k_terms:
                    found_list.extend(_scan_utf8_case_windows(data, _UTF8_KELVIN, k_terms, max_k_len, found_list))
            return tuple(found_list)
        if terms:
            raw_text = data.decode('utf-8', errors='replace') if decoded_text is None else decoded_text
            lowered = raw_text.lower()
            return tuple(term for term in terms if term in lowered)
        return ()

    def report_lines(path, text, home, tokens, found, *, sink=None, budget=None):
        out_list = findings if sink is None else sink
        cur_budget = token_budget if budget is None else budget
        for number, line in enumerate(text.splitlines(), 1):
            if home:
                for mark in home_marks_str:
                    if mark in line:
                        for match in HOME_PATH.finditer(line):
                            if match.group(1).rstrip('.').lower() not in names:
                                out_list.append(f'{path}:{number}: personal home path `{match.group(0)}`. Use a relative path or a placeholder such as /Users/example-designer.')
                        break
            for pattern, label, marks in tokens:
                for mark in marks:
                    if mark in line:
                        for _match in pattern.finditer(line):
                            remaining = cur_budget.get((path, number), 0)
                            if remaining > 0:
                                cur_budget[(path, number)] = remaining - 1
                            else:
                                out_list.append(f'{path}:{number}: {label}. Delete it and rotate it; a synthetic test value goes in {ALLOW_FILE} as file and line.')
                        break
            if found:
                lower_line = line.lower()
                for term in found:
                    if term in lower_line:
                        out_list.append(f'{path}:{number}: private term. Replace it with a neutral name.')
                        break

    for path, data in files:
        for pattern, label in denied:
            if pattern.search(path):
                findings.append(f'{path}: {label} must not be published. Remove it with `git rm --cached {path}`; .gitignore keeps it local.')
        for pattern, label, _byte_marks, str_marks, _bytes_re in token_entries:
            if any(mark in path for mark in str_marks) and pattern.search(path):
                findings.append(f'{path}: {label} in file name. Rename the file and rotate it.')
        if terms:
            lower_path = path.lower()
            for term in terms:
                if term in lower_path:
                    findings.append(f'{path}: the file name contains a private term. Rename the file.')
                    break
        cached = content_cache.get(id(data)) if content_cache is not None else None
        text = None
        if cached is None:
            home, tokens, mark_hit = marked(data)
            if ascii_terms is not None:
                found = find_terms(data)
            elif terms:
                text = data.decode('utf-8', errors='replace')
                found = find_terms(data, decoded_text=text)
            else:
                found = ()
            # Home paths, tokens, and private terms are also read from UTF-16 or UTF-32 text.
            check_wide = b'\0' in data and (
                (mark_hit and wide_re.search(data) is not None)
                or (wide_terms_re is not None and wide_terms_re.search(data) is not None)
            )
            wide = _wide_candidates(data, marked, find_terms) if check_wide else ()
            if content_cache is not None:
                content_cache[id(data)] = (home, tokens, found, wide)
        else:
            home, tokens, found, wide = cached
        if home or tokens or found:
            report_lines(path, data.decode('utf-8', errors='replace') if text is None else text, home, tokens, found)
        if wide:
            for view, view_home, view_tokens, view_found in wide:
                trial_findings = []
                trial_budget = dict(token_budget)
                report_lines(
                    path,
                    view.decode('utf-8'),
                    view_home,
                    view_tokens,
                    view_found,
                    sink=trial_findings,
                    budget=trial_budget,
                )
                if trial_findings:
                    findings.extend(trial_findings)
                    token_budget = trial_budget
                    break
    return findings


def scan(files, terms, allow, guarded):
    plan = _prepare_scan(terms, guarded)
    content_cache = {} if isinstance(files, (list, tuple)) else None
    return _scan_with_plan(files, allow, plan, content_cache)


def account():
    raw = gh('api', 'user')
    if not raw:
        raise Blocked(f'Cannot read the GitHub login with gh (missing, logged out or offline). Run {GH_HELP}.')
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        data = None
    login = data.get('login') if isinstance(data, dict) else None
    raw_id = data.get('id') if isinstance(data, dict) else None
    if isinstance(raw_id, bool):
        raw_id = None
    user_id = str(raw_id).strip() if isinstance(raw_id, (int, str)) else ''
    if not isinstance(login, str) or not login.strip() or not user_id:
        raise Blocked(f'Cannot read the GitHub login with gh (missing, logged out or offline). Run {GH_HELP}.')
    return login.strip(), user_id


def allowed_emails(login=None, user_id=None):
    emails = {line.strip().lower() for line in git('config', '--get-all', 'draftmaru.allowedEmail', check=False).decode().splitlines() if line.strip()}
    emails |= {line.strip().lower() for line in os.environ.get('PUBLISH_GUARD_EMAILS', '').splitlines() if line.strip()}
    if login:
        emails |= {f'{user_id}+{login}@users.noreply.github.com'.lower(), f'{login}@users.noreply.github.com'.lower()}
    return emails


_COMMIT_LOG_FORMAT = '--format=%H%x00%ae%x00%ce%x00%an%n%cn%x00%B'


def _parse_commit_info(raw):
    if raw.endswith(b'\0'):
        raw = raw[:-1]
    parts = raw.split(b'\0') if raw else []
    if len(parts) % 5 != 0:
        raise Blocked('Cannot parse commit metadata from git log.')
    order = []
    info = {}
    for index in range(0, len(parts), 5):
        sha = parts[index].decode('ascii')
        author_email = parts[index + 1].decode('utf-8', errors='replace')
        committer_email = parts[index + 2].decode('utf-8', errors='replace')
        authors = parts[index + 3]
        message = parts[index + 4]
        metadata = []
        if message:
            metadata.append(('<commit-message>', message))
        if authors:
            metadata.append(('<commit-author>', authors))
        order.append(sha)
        info[sha] = (author_email, committer_email, metadata)
    return order, info


def load_commit_info(commits):
    """Read author/committer emails, names, and commit messages for all commits in one git call."""
    if not commits:
        return {}
    raw = git(
        'log', '--no-walk=unsorted', '--stdin', '-z', _COMMIT_LOG_FORMAT,
        input=''.join(f'{commit}\n' for commit in commits).encode(),
    )
    _order, info = _parse_commit_info(raw)
    for commit in commits:
        if commit not in info:
            raise Blocked(f'Cannot read metadata for commit {commit}.')
    return info


def load_range_commit_info(rev_range):
    """Read commits and metadata for a revision range in one git log call."""
    return _parse_commit_info(git('log', '--reverse', '-z', _COMMIT_LOG_FORMAT, rev_range))


def check_emails(commits, emails, commit_info=None):
    emails = emails | {'noreply@github.com'}
    info = load_commit_info(commits) if commit_info is None else commit_info
    findings = []
    for commit in commits:
        author, committer, _metadata = info[commit]
        for role, email in (('author', author), ('committer', committer)):
            if email.lower() not in emails:
                findings.append(f'{commit[:12]}: {role} email is not allowed. Use your GitHub noreply address or run `git config --local --add draftmaru.allowedEmail <address>`, then amend the commit.')
    return findings


def check_account(slug, login, repos=None):
    owner = slug.split('/')[0]
    guarded = guarded_repos() if repos is None else repos
    if login.lower() == owner or login.lower() in guarded[slug]:
        return []
    if gh('api', f'orgs/{owner}/members/{login}') is not None:
        return []
    return [f'gh is logged in as {login}, which may not push to {slug}. Run `gh auth switch` to the owner, or register the login with `tools/publish_guard.py accounts add {slug} {login}`.']


def pushed_refs(lines):
    """[(local sha, remote sha)] from the lines that Git gives to pre-push. The local name can hold spaces, as in HEAD@{1 hour ago}."""
    refs = []
    for line in filter(None, map(str.strip, lines)):
        parts = line.rsplit(None, 3)
        if len(parts) != 4:
            raise Blocked(f'Cannot read the pushed ref {line!r}.')
        if parts[1] != ZERO:
            refs.append((parts[1], parts[3]))
    return refs


def pushed_commits(remote, lines):
    commits = []
    seen = set()
    for local_sha, remote_sha in pushed_refs(lines):
        known = ['--not', f'--remotes={remote}'] if remote_sha == ZERO else [f'^{remote_sha}']
        for sha in git('rev-list', '--reverse', local_sha, *known).decode().split():
            if sha not in seen:
                seen.add(sha)
                commits.append(sha)
    return commits


def unreleased_main(lines):
    """Codex installs from main. A main that is ahead of its release has the same version with other code, and stops the users of that release."""
    findings = []
    for line in filter(None, map(str.strip, lines)):
        _name, sha, ref, _old = line.rsplit(None, 3)
        if ref != 'refs/heads/main' or sha == ZERO:
            continue
        try:
            tag = 'v' + json.loads(git('show', f'{sha}:.codex-plugin/plugin.json'))['version']
        except (Blocked, subprocess.CalledProcessError, ValueError, KeyError):
            continue
        released = subprocess.run(['git', 'rev-parse', '--verify', '--quiet', f'refs/tags/{tag}^{{commit}}'], capture_output=True, text=True, cwd=ROOT).stdout.strip()
        if released != sha:
            findings.append(f'{sha[:12]} main: not the release {tag}. Push it to another branch, and move main together with the tag of the next version.')
    return findings


def _read_tree_entries(tree_sha):
    rows = git('ls-tree', '-r', '-z', tree_sha).decode('utf-8', errors='surrogateescape').split('\0')
    entries = []
    for row in rows:
        if not row:
            continue
        meta, path = row.split('\t', 1)
        parts = meta.split()
        if len(parts) >= 3 and parts[0] != '160000' and parts[1] == 'blob':
            entries.append((f'<tag-tree:{path}>', parts[2]))
    if not entries:
        return []
    contents = _read_blob_map(entries)
    return [(label, contents[blob]) for label, blob in entries]


def pushed_tags(lines):
    """[(sha, [(name, bytes), ...], tagger_email)]: metadata and non-commit targets of pushed refs/tags."""
    pending, seen, tags = list(dict.fromkeys(sha for sha, _remote in pushed_refs(lines))), set(), []
    while pending:
        seen.update(pending)
        out, at, pointed = git('cat-file', '--batch', input=''.join(f'{sha}\n' for sha in pending).encode()), 0, []
        for sha in pending:
            try:
                header_end = out.index(b'\n', at)
                _name, kind, size = out[at:header_end].split()
                size = int(size)
            except ValueError:
                raise Blocked(f'Cannot read pushed object {sha}.') from None
            body = out[header_end + 1:header_end + 1 + size]
            at = header_end + 2 + size
            if kind == b'blob':
                tags.append((sha, [('<tag-blob>', body)], None))
                continue
            if kind == b'tree':
                tree_meta = _read_tree_entries(sha)
                if tree_meta:
                    tags.append((sha, tree_meta, None))
                continue
            if kind != b'tag':
                continue
            head, _, message = body.partition(b'\n\n')
            fields = dict(row.split(b' ', 1) for row in head.split(b'\n') if b' ' in row)
            raw_tagger = fields.get(b'tagger', b'')
            tagger_scan = raw_tagger
            tagger_email = None
            if b' <' in raw_tagger and b'>' in raw_tagger.split(b' <', 1)[1]:
                before_ts, _ = raw_tagger.rsplit(b'>', 1)
                tagger_scan = before_ts + b'>'
                tagger_email = before_ts.rsplit(b' <', 1)[1].decode('utf-8', errors='replace')
            meta = [(name, data) for name, data in (('<tag-message>', message), ('<tag-tagger>', tagger_scan)) if data]
            target = fields.get(b'object', b'').decode('ascii', errors='replace')
            target_type = fields.get(b'type')
            if target_type == b'tag' and target not in seen and target not in pointed:
                pointed.append(target)
            elif target_type in (b'blob', b'tree') and target:
                if target_type == b'blob':
                    blob_data = _read_blob_map([('<tag-blob>', target)]).get(target)
                    if blob_data is not None:
                        meta.append(('<tag-blob>', blob_data))
                else:
                    meta.extend(_read_tree_entries(target))
            tags.append((sha, meta, tagger_email))
        pending = pointed
    return tags


def check_tag_emails(tags, emails):
    emails = emails | {'noreply@github.com'}
    findings = []
    for sha, _meta, tagger_email in tags:
        if tagger_email is not None and tagger_email.lower() not in emails:
            findings.append(
                f'{sha[:12]}: tagger email is not allowed. Use your GitHub noreply address or run `git config --local --add draftmaru.allowedEmail <address>`, then recreate the tag.'
            )
    return findings


def scan_tags(tags, terms, allow, guarded):
    if not tags:
        return []
    plan = _prepare_scan(terms, guarded)
    return [f'{sha[:12]} {finding}' for sha, metadata, _email in tags for finding in _scan_with_plan(metadata, allow, plan, None)]


def scan_commits(commits, terms, allow, guarded, commit_info=None):
    if not commits:
        return []
    info = load_commit_info(commits) if commit_info is None else commit_info
    files_by_commit = commits_files(commits)
    plan = _prepare_scan(terms, guarded)
    content_cache = {}
    findings = []
    for commit in commits:
        _author, _committer, metadata = info[commit]
        findings += [
            f'{commit[:12]} {finding}'
            for finding in _scan_with_plan(files_by_commit[commit] + metadata, allow, plan, content_cache)
        ]
    return findings


def report(findings, notes):
    for note in notes:
        print(f'publish_guard: {note}', file=sys.stderr)
    for finding in findings:
        print(f'publish_guard: {finding}', file=sys.stderr)
    if findings:
        print(f'publish_guard: blocked by {len(findings)} finding(s). Fix them, then retry.', file=sys.stderr)
        return 1
    print('publish_guard: clean')
    return 0


def edit_accounts(action, target, login):
    if not re.fullmatch(r'[^/\s]+/[^/\s]+', target):
        raise Blocked('Give the repository as OWNER/REPO.')
    path = ROOT / ACCOUNTS_FILE
    table = read_json(ACCOUNTS_FILE)
    key = next((name for name in table if name.lower() == target.lower()), target)
    logins = [name for name in table.get(key, []) if name.lower() != login.lower()]
    if action == 'add':
        logins.append(login)
    if logins:
        table[key] = logins
    else:
        table.pop(key, None)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(table, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    print(f'{ACCOUNTS_FILE}: {key} = {logins}')
    return 0


def maintainer_notes(guarded, terms):
    if not guarded:
        return ['maintainer checks skipped: this is not a github.com repository listed in ' + ACCOUNTS_FILE]
    if terms is None:
        return ['private terms skipped: set PUBLISH_GUARD_TERMS or ~/.config/draftmaru/guard-terms']
    return []


def main(argv, stdin=sys.stdin):
    command = argv[0] if argv else ''
    allow = load_allow()
    terms = private_terms()
    try:
        if command == 'tree' and len(argv) == 1:
            in_git = in_git_checkout()
            guarded = checkout_is_guarded(in_git=in_git)
            notes = maintainer_notes(guarded, terms) + ([] if in_git else ['no Git checkout: scanned the files on disk'])
            return report(scan(staged_files(in_git=in_git), terms, allow, guarded), notes)
        if command == 'push' and len(argv) == 3:
            repos = guarded_repos()
            slug = guarded_slug(argv[2], repos=repos)
            findings = []
            login = user_id = None
            if slug:
                login, user_id = account()
                findings += check_account(slug, login, repos=repos)
            pushed = stdin.read().splitlines()
            commits = pushed_commits(argv[1], pushed)
            commit_info = load_commit_info(commits)
            tags = pushed_tags(pushed)
            if slug:
                findings += unreleased_main(pushed)
                emails = allowed_emails(login, user_id)
                findings += check_emails(commits, emails, commit_info=commit_info)
                findings += check_tag_emails(tags, emails)
            findings += scan_commits(commits, terms, allow, bool(slug), commit_info=commit_info)
            findings += scan_tags(tags, terms, allow, bool(slug))
            return report(findings, maintainer_notes(bool(slug), terms))
        if command == 'commits' and len(argv) == 2:
            guarded = checkout_is_guarded()
            notes = maintainer_notes(guarded, terms)
            commits, commit_info = load_range_commit_info(argv[1])
            findings = scan_commits(commits, terms, allow, guarded, commit_info=commit_info)
            emails = allowed_emails() if guarded else set()
            if emails:
                findings += check_emails(commits, emails, commit_info=commit_info)
            elif guarded:
                notes.append('author emails skipped: set PUBLISH_GUARD_EMAILS or draftmaru.allowedEmail')
            return report(findings, notes)
        if command == 'files' and len(argv) >= 2:
            guarded = checkout_is_guarded()
            notes = maintainer_notes(guarded, terms)
            files_to_scan = []
            image_exts = {'.png', '.jpg', '.jpeg', '.webp', '.gif'}
            for raw_arg in argv[1:]:
                p = Path(raw_arg)
                if not p.is_file() or p.is_symlink():
                    raise Blocked(f'{raw_arg}: expected an existing regular file.')
                if p.suffix.lower() in image_exts:
                    notes.append(f'{raw_arg}: image file bytes are scanned for text markers only; visually redact URL bars, file keys, and home paths before sharing.')
                files_to_scan.append((raw_arg, p.read_bytes()))
            return report(scan(files_to_scan, terms, allow, guarded), notes)
        if command == 'accounts' and len(argv) == 4 and argv[1] in ('add', 'remove'):
            return edit_accounts(argv[1], argv[2], argv[3])
    except Blocked as error:
        return report([str(error)], [])
    print(__doc__.strip(), file=sys.stderr)
    return 2


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1:]))
