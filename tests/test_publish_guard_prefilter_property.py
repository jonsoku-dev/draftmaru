"""Property: the 1.14.0 literal prefilter in publish_guard.scan never changes findings.

`scan` skips a file or line when it lacks the literal text that every match of a
pattern contains (`HOME_MARKS`, the third value of each `TOKENS` row) and skips
private-term lines when the term is absent from the whole lowered text. The
reference below is the 1.13.0 `scan` body, which ran every regex on every line.
Inputs are seeded so a failure reproduces; samples are assembled at run time so
this file itself passes the guard.
"""
import importlib.util
from pathlib import Path
import random
import unittest

ROOT = Path(__file__).resolve().parents[1]
SEEDS = range(40)
FILES_PER_SEED = 40


def load_guard():
    spec = importlib.util.spec_from_file_location('publish_guard_property', ROOT / 'tools/publish_guard.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


guard = load_guard()


def reference_scan(files, terms, allow, guarded):
    """Unfiltered reference model for publish_guard.scan."""
    names, token_lines = allow
    token_budget = dict(token_lines) if isinstance(token_lines, dict) else {key: 1 for key in token_lines}
    terms = terms if guarded else None
    findings = []
    for path, data in files:
        for pattern, label in guard.DENIED_PATHS if guarded else ():
            if pattern.search(path):
                findings.append(f'{path}: {label} must not be published. Remove it with `git rm --cached {path}`; .gitignore keeps it local.')
        for pattern, label, _marks in guard.TOKENS:
            if pattern.search(path):
                findings.append(f'{path}: {label} in file name. Rename the file and rotate it.')
        if terms and any(term in path.lower() for term in terms):
            findings.append(f'{path}: the file name contains a private term. Rename the file.')
        text = data.decode('utf-8', errors='replace')
        for number, line in enumerate(text.splitlines(), 1):
            for match in guard.HOME_PATH.finditer(line):
                if match.group(1).rstrip('.').lower() not in names:
                    findings.append(f'{path}:{number}: personal home path `{match.group(0)}`. Use a relative path or a placeholder such as /Users/example-designer.')
            for pattern, label, _marks in guard.TOKENS:
                for _match in pattern.finditer(line):
                    remaining = token_budget.get((path, number), 0)
                    if remaining > 0:
                        token_budget[(path, number)] = remaining - 1
                    else:
                        findings.append(f'{path}:{number}: {label}. Delete it and rotate it; a synthetic test value goes in {guard.ALLOW_FILE} as file and line.')
            lowered = line.lower()
            if terms and any(term in lowered for term in terms):
                findings.append(f'{path}:{number}: private term. Replace it with a neutral name.')
    return findings


ALNUM = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789'
U = '_'
TERMS = ['acme', 'secret-team', 'stra\u00dfe', '\u03c3\u03b1\u03c2', 'i\u0307z', 'k\u212aelvin'.lower(), 'na\u00efve', '\u0131d']
NAMES = ['example-designer', 'realname', 'Real.Name.', 'a', 'x-y_z']
BREAKS = ['\n', '\r\n', '\r', '\x0b', '\x0c', '\x1c', '\x1d', '\x1e', '\x85', '\u2028', '\u2029']
NOISE = ['-', ' ', '"', "'", '=', ':', '\\', '/', '.', '_', '\u00ad', '\u0301', '\u03a3', 'A', '\u0130', '\u1e9e',
         '\u00e9', '\u4e2d', '\U0001f600', '\t', 'ghp', 'xox', 'sk', 'AKIA', 'figd', 'AIza', 'Users', 'home']


def body(rng, alphabet, low, high):
    return ''.join(rng.choice(alphabet) for _ in range(rng.randint(low, high)))


def token_samples(rng):
    """One candidate per pattern family; lengths straddle each pattern's minimum."""
    kinds = ['ghp', 'gho', 'ghu', 'ghs', 'ghr']
    return [
        rng.choice(kinds) + U + body(rng, ALNUM, 26, 34),
        'github' + U + 'pat' + U + body(rng, ALNUM + U, 26, 34),
        'AK' + 'IA' + body(rng, ALNUM.upper()[:36], 14, 18),
        '-----BEGIN ' + rng.choice(['', 'RSA ', 'EC ', 'OPEN SSH ']) + 'PRIVATE' + ' KEY-----',
        '-----BEGIN ' + 'PRIVATE' + ' KEY----',
        'xo' + 'x' + rng.choice('abposrz') + '-' + body(rng, ALNUM + '-', 8, 14),
        's' + 'k-' + rng.choice(['', 'ant-', 'proj-']) + body(rng, ALNUM + U + '-', 28, 36),
        'fi' + 'gd' + U + body(rng, ALNUM + U + '-', 18, 24),
        'AI' + 'za' + body(rng, ALNUM + U + '-', 33, 37),
    ]


def home_samples(rng):
    name = rng.choice(NAMES + [body(rng, ALNUM + '._-', 1, 8)])
    return [rng.choice(['/Us' + 'ers/', '/ho' + 'me/', 'C:\\Us' + 'ers\\', 'z:\\Us' + 'ers\\', '/us' + 'ers/']) + name,
            '/Us' + 'ers/' + rng.choice(['', '.', '-', '\u00e9'])]


def random_line(rng):
    parts = []
    for _ in range(rng.randint(0, 6)):
        kind = rng.random()
        if kind < 0.25:
            sample = rng.choice(token_samples(rng))
            parts.append(rng.choice(['', '', 'x', '_', '9']) + sample + rng.choice(['', '', 'x', '_', '!']))
        elif kind < 0.4:
            parts.append(rng.choice(home_samples(rng)))
        elif kind < 0.55:
            term = rng.choice(TERMS)
            parts.append(rng.choice([term, term.upper(), term.title(), term.capitalize()]))
        else:
            parts.append(''.join(rng.choice(NOISE) for _ in range(rng.randint(0, 5))))
    return ''.join(parts)


def random_file(rng, index):
    lines = [random_line(rng) for _ in range(rng.randint(0, 12))]
    text = ''
    for line in lines:
        text += line + rng.choice(BREAKS)
    data = bytearray(text.encode('utf-8'))
    for _ in range(rng.choice([0, 0, 0, 1, 3])):
        at = rng.randint(0, len(data))
        data[at:at] = rng.choice([b'\xff', b'\xe2\x82', b'\xc3', b'\xed\xa0\x80', b'\x80'])
    roll = rng.random()
    if roll < 0.05:
        data[rng.randint(0, len(data)):0] = b'\0'
    elif roll < 0.1:
        data = bytearray(b'a' * 8192) + data + b'\0'
    folder = rng.choice(['', 'docs/', 'docs/llm-wiki/', '.local/', 'specs/x/', 'evidence/', 'acme/'])
    return f'{folder}f{index}.{rng.choice(["md", "py", "json"])}', bytes(data)


class PrefilterMatchesEveryLineScan(unittest.TestCase):
    def test_marks_are_contained_in_every_sample_match(self):
        rng = random.Random(7)
        for _ in range(300):
            for sample in token_samples(rng):
                for pattern, label, marks in guard.TOKENS:
                    for match in pattern.finditer('x ' + sample + ' x'):
                        with self.subTest(label=label, sample=sample):
                            self.assertTrue(any(mark.decode() in match.group(0) for mark in marks))
            for sample in home_samples(rng):
                for match in guard.HOME_PATH.finditer(sample):
                    self.assertTrue(any(mark.decode() in match.group(0) for mark in guard.HOME_MARKS), sample)

    def test_findings_equal_the_unfiltered_scan_on_seeded_random_trees(self):
        compared = matched = 0
        for seed in SEEDS:
            rng = random.Random(seed)
            files = [random_file(rng, index) for index in range(FILES_PER_SEED)]
            terms = rng.sample(TERMS, rng.randint(0, 3)) if rng.random() < 0.8 else None
            names = {name.rstrip('.').lower() for name in rng.sample(NAMES, rng.randint(0, 2))}
            token_lines = {(path, rng.randint(1, 4)) for path, _ in rng.sample(files, 5)}
            for guarded in (False, True):
                expected = reference_scan(files, terms, (names, token_lines), guarded)
                with self.subTest(seed=seed, guarded=guarded):
                    self.assertEqual(guard.scan(files, terms, (names, token_lines), guarded), expected)
                compared += 1
                matched += bool(expected)
        # The generator must actually exercise findings, not only clean input.
        self.assertEqual(matched, compared)

    def test_every_pattern_family_is_hit_by_the_generator(self):
        labels = set()
        for seed in SEEDS:
            rng = random.Random(seed)
            files = [random_file(rng, index) for index in range(FILES_PER_SEED)]
            for finding in reference_scan(files, ['acme'], (set(), set()), True):
                labels.add(finding.split(': ', 1)[1].split('.')[0].split(' `')[0])
        expected = {label for _, label, _ in guard.TOKENS} | {'personal home path', 'private term'}
        self.assertLessEqual(expected, labels)

    def test_ascii_terms_match_unicode_case_folding_windows_and_duplicate_blobs(self):
        # Exercises U+0130 (\xc4\xb0 -> 'i\u0307'), U+212A (\xe2\x84\xaa -> 'k'),
        # combined \u212a\u0130, non-ASCII home usernames, shared blob objects with
        # per-path allowlists, and generator inputs.
        token = 'ghp_' + 'A1' * 18
        shared_token_blob = f'x = 1\ny = "{token}"\n'.encode('utf-8')
        pad = b'\xff\xfe' * 2048
        files = [
            ('dotted-end.bin', pad + 'prefix team\u0130 suffix'.encode('utf-8') + pad),
            ('dotted-mid.bin', pad + 'prefix \u0130tems suffix'.encode('utf-8') + pad),
            ('kelvin.bin', pad + 'prefix \u212aernel suffix'.encode('utf-8') + pad),
            ('combined.bin', pad + 'prefix \u212a\u0130 suffix'.encode('utf-8') + pad),
            ('sk-false.css', b'.task-card { mask-image: none; } /Users/ \n'),
            ('non-ascii-home.txt', ('/Us' + 'ers/\ud64d\uae38\ub3d9/file\nC:\\Us' + 'ers\\\u00e9l\u00e8ve\\x\n').encode('utf-8')),
            ('allowed.py', shared_token_blob),
            ('blocked.py', shared_token_blob),
        ]
        terms = ['teami', 'items', 'kernel', 'ki']
        allow = ({'example-designer'}, {('allowed.py', 2): 1})
        expected = reference_scan(files, terms, allow, True)
        self.assertEqual(guard.scan(files, terms, allow, True), expected)
        # Verify generator input (no id-based cache) matches identically.
        self.assertEqual(guard.scan((item for item in files), terms, allow, True), expected)
        # Ensure the Unicode case-folding, non-ASCII home, and shared-blob findings actually fired.
        self.assertTrue(any('dotted-end.bin:1: private term' in item for item in expected))
        self.assertFalse(any('dotted-mid.bin' in item for item in expected))
        self.assertTrue(any('kelvin.bin:1: private term' in item for item in expected))
        self.assertTrue(any('combined.bin:1: private term' in item for item in expected))
        self.assertFalse(any('sk-false.css' in item for item in expected))
        self.assertTrue(any('non-ascii-home.txt:1: personal home path' in item for item in expected))
        self.assertTrue(any('non-ascii-home.txt:2: personal home path' in item for item in expected))
        self.assertFalse(any('allowed.py' in item for item in expected))
        self.assertTrue(any('blocked.py:2: GitHub token' in item for item in expected))


if __name__ == '__main__':
    unittest.main()
