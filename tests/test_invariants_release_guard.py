"""Seeded property checks for release tags, the startup decision, the leak guard, test shards, the release ZIP and CI rendering.

Each test states one invariant (its ID opens the docstring) and checks it through public entry points against a
small reference model written here. A `test_counterexample_*` test asserts an invariant that is false today: it is
an expected failure and reports "unexpected success" once the behaviour is fixed. A failing generated case prints
its seed. Leak-shaped probe strings are assembled at run time so this file passes the guard it tests.
"""
import atexit
from collections import Counter
from contextlib import redirect_stderr, redirect_stdout
import hashlib
import io
import itertools
import json
import os
from pathlib import Path
import random
import re
import shutil
import string
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / 'tools'
sys.path.insert(0, str(TOOLS))
import delivery_config
import fork_release_policy as policy
import plugin_startup as startup
import publish_guard
import release_archive
import test_shards

CASES = 200
MAIL = 'fixture' + '@' + 'example.invalid'
STAMP = '2026-01-02T03:04:05+09:00'
FORK = 'https://git.company.example/design/figma-flow.git'
HEX = '0123456789abcdef'
ALNUM = string.ascii_letters + string.digits
LINE_SEPARATOR, ARABIC_NINE, HANGUL_NAME = chr(0x2028), chr(0x669), chr(0xD64D) + chr(0xAE38)
# Home-folder prefixes and token heads, split so that the guard does not read them here.
MAC_HOME, LINUX_HOME, WINDOWS_HOME = '/Us' + 'ers/', '/ho' + 'me/', 'C:\\Us' + 'ers\\'
GITHUB_HEAD, AWS_HEAD, GOOGLE_HEAD = 'gh' + 'p_', 'AK' + 'IA', 'AI' + 'za'


def clean_env(home, **extra):
    """An environment that never reads the real home folder, the user's Git settings or CI variables."""
    return {'PATH': os.environ.get('PATH', os.defpath), 'HOME': str(home), 'XDG_CONFIG_HOME': str(Path(home) / '.config'),
            'GIT_CONFIG_NOSYSTEM': '1', 'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_TERMINAL_PROMPT': '0',
            'GIT_AUTHOR_NAME': 'Fixture', 'GIT_COMMITTER_NAME': 'Fixture', 'GIT_AUTHOR_EMAIL': MAIL,
            'GIT_COMMITTER_EMAIL': MAIL, 'GIT_AUTHOR_DATE': STAMP, 'GIT_COMMITTER_DATE': STAMP, 'TZ': 'UTC', **extra}


def chars(rng, alphabet, low, high=None):
    return ''.join(rng.choice(alphabet) for _ in range(rng.randint(low, high or low)))


class Isolated(unittest.TestCase):
    """Every file lives under one temporary folder; the process environment is replaced for the test."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='figma-flow-invariants-')).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = self.tmp / 'home'
        self.home.mkdir()
        self.env = clean_env(self.home)
        isolation = patch.dict(os.environ, {**self.env, 'CODEX_HOME': str(self.tmp / 'codex'),
                                            'XDG_STATE_HOME': str(self.tmp / 'state')}, clear=True)
        isolation.start()
        self.addCleanup(isolation.stop)

    def git(self, repo, *args, **env):
        return subprocess.run(['git', '-C', str(repo), *args], env={**self.env, **env}, capture_output=True,
                              check=True, timeout=60).stdout.decode().rstrip('\r\n')


# ---------------------------------------------------------------------------------------------------------------
# Release tags: tools/fork_release_policy.py latest_stable, and the startup check that consumes it.

STABLE_NAME = re.compile(r'v?([0-9]+)\.([0-9]+)\.([0-9]+)', re.ASCII)
NOT_STABLE = ('v{}.{}.{}-rc1', 'v{}.{}.{}-beta.2', 'v{}.{}.{}+build5', 'v{}.{}', 'v{}.{}.{}.4', 'V{}.{}.{}',
              'vv{}.{}.{}', 'v-{}.{}.{}', 'v{}.-{}.{}', 'v{}.{}.{}x', 'release-{}.{}.{}', 'v{}_{}_{}', ' v{}.{}.{}',
              'figma-flow-approvals/v{}.{}.{}', 'v{}.{}.{}/final', 'v{}.{}.', '.{}.{}', 'v{}..{}')
NOISE = ('{sha}\tHEAD', '{sha}\trefs/heads/main', '{sha}\trefs/heads/v98.0.0', '{sha}\trefs/pull/7/head',
         '{short}\trefs/tags/v97.0.0', '{upper}\trefs/tags/v96.0.0', 'refs/tags/v95.0.0', '')


def tag_case(seed):
    """Random tags as (name, tag object, commit), and the `git ls-remote` text that lists them in random order."""
    rng = random.Random(seed)
    commits = [chars(rng, HEX, 40) for _ in range(rng.randint(1, 3))]
    tags = {}
    for _ in range(rng.randint(0, 7)):
        numbers = (rng.choice((0, 1, 2, 10, 10 ** 20)), rng.choice((0, 1, 2, 9, 10, 11, 100)), rng.choice((0, 1, 9, 10)))
        name = rng.choice(('v{}.{}.{}', 'v{}.{}.{}', '{}.{}.{}', 'v{:02d}.{}.{}')).format(*numbers)
        commit = rng.choice(commits)
        tags[name] = (chars(rng, HEX, 40) if rng.random() < 0.5 else commit, commit)
    for name in list(tags):  # another spelling of the same version, at the same or another commit
        if rng.random() < 0.35:
            numbers = tuple(int(part) for part in STABLE_NAME.fullmatch(name).groups())
            alias = rng.choice(('v{}.{}.{}', '{}.{}.{}', 'v{:02d}.{}.{}', 'v{}.{:02d}.{}')).format(*numbers)
            tags.setdefault(alias, (rng.choice(commits),) * 2)
    for _ in range(rng.randint(0, 3)):  # high numbers: an accepted malformed tag would win
        name = rng.choice(NOT_STABLE).format(rng.randint(90, 94), rng.randint(0, 11), rng.randint(0, 11))
        tags[name] = (rng.choice(commits),) * 2
    lines = []
    for name, (tag_object, commit) in tags.items():
        lines.append([f'{tag_object}\trefs/tags/{name}'] + ([f'{commit}\trefs/tags/{name}^{{}}'] if tag_object != commit else []))
    for template in rng.sample(NOISE, rng.randint(0, 3)):
        full = chars(rng, HEX, 40)
        lines.append([template.format(sha=full, short=full[:39], upper=full.upper())])
    rng.shuffle(lines)
    return tags, [line for group in lines for line in group], rng


def reference_release(tags, order=int):
    """The written rule: highest three-number version wins; one version at two commits is blocked."""
    stable = {name: tuple(order(part) for part in STABLE_NAME.fullmatch(name).groups())
              for name in tags if STABLE_NAME.fullmatch(name)}
    if not stable:
        return 'no-stable-release'
    top = max(stable.values())
    winners = sorted(name for name in stable if stable[name] == top)
    if len({tags[name][1] for name in winners}) != 1:
        return 'ambiguous-release-tags'
    return {'numbers': top, 'winners': winners, 'sha': tags[winners[0]][1]}


def observed_release(text):
    try:
        return policy.latest_stable(text)
    except policy.PolicyError as error:
        return str(error)


class ReleaseTagInvariants(Isolated):
    def assertFollowsRule(self, tags, text):
        expected, actual = reference_release(tags), observed_release(text)
        if isinstance(expected, str):
            return self.assertEqual(actual, expected)
        self.assertIsInstance(actual, dict, actual)
        self.assertEqual(tuple(int(part) for part in actual['version'].split('.')), expected['numbers'])
        self.assertEqual(actual['sha'], expected['sha'])
        self.assertIn(actual['tag'], expected['winners'])
        self.assertEqual(actual['tag_object'], tags[actual['tag']][0])

    def test_latest_stable_is_the_numeric_maximum_of_three_number_tags(self):
        """R1: latest_stable picks the numerically highest vX.Y.Z or X.Y.Z tag (v1.10.0 beats v1.9.0; a leading
        zero does not change the number), never a prerelease, build, partial, four-part, branch or approval tag,
        and blocks when the highest version is tagged at two commits."""
        differs_from_string_order = 0
        for seed in range(CASES):
            with self.subTest(seed=seed):
                tags, lines, _ = tag_case(seed)
                self.assertFollowsRule(tags, '\n'.join(lines))
                by_text = reference_release(tags, order=str)
                differs_from_string_order += by_text != reference_release(tags)
        # Negative control: a model that compares version parts as text disagrees on these same cases.
        self.assertGreater(differs_from_string_order, 10)

    def test_latest_stable_ignores_listing_order_and_line_endings(self):
        """R2: the chosen version, tag, commit and tag object depend only on the set of listed refs."""
        for seed in range(CASES):
            with self.subTest(seed=seed):
                _, lines, rng = tag_case(seed)
                baseline = observed_release('\n'.join(lines))
                for _ in range(3):
                    shuffled = rng.sample(lines, len(lines))
                    self.assertEqual(observed_release('\n'.join(shuffled)), baseline)
                    self.assertEqual(observed_release('\r\n'.join(shuffled) + '\r\n'), baseline)

    def real_listing(self, extra_tag):
        """`git ls-remote --tags` of a real repository holding v1.0.0 and one more tag on a newer commit."""
        repo = self.tmp / 'origin'
        repo.mkdir()
        self.git(repo, 'init', '-q', '-b', 'main')
        self.git(repo, 'commit', '-q', '--allow-empty', '-m', 'one')
        self.git(repo, 'tag', 'v1.0.0')
        self.git(repo, 'commit', '-q', '--allow-empty', '-m', 'two')
        try:
            self.git(repo, 'tag', extra_tag)
        except subprocess.CalledProcessError:  # a file system that cannot store the name: use the text form
            return self.git(repo, 'ls-remote', '--tags', '.') + '\n' + 'c' * 40 + '\trefs/tags/' + extra_tag
        return self.git(repo, 'ls-remote', '--tags', '.')

    def test_counterexample_tag_name_with_a_line_separator_forges_a_release(self):
        """R3: every release latest_stable reports is one listed ref. Input: tags v1.0.0 and "v99.0.0" followed by
        U+2028 (Git accepts the name). Observed: version 99.0.0, tag v99.0.0, a tag that does not exist. Expected:
        1.0.0. Cause: str.splitlines also cuts at U+2028/U+2029/U+0085. With a no-break space the name
        x<U+2028><40 hex><U+00A0>refs/tags/v99.0.0 also forges the commit. Anyone who may push any tag name can
        make every check see a release that cannot be fetched; startup then runs as ready-unverified-source."""
        listing = self.real_listing('v99.0.0' + LINE_SEPARATOR)
        self.assertEqual(policy.latest_stable(listing)['version'], '1.0.0')

    def test_counterexample_non_ascii_digits_rank_as_a_stable_release(self):
        """R4: only ASCII three-number tags are stable releases. Input: tags v1.0.0 and v<U+0669><U+0669>.0.0
        (Arabic-Indic nines). Observed: version 99.0.0 with that tag. Expected: 1.0.0. Cause: the tag pattern's
        digit class is Unicode-aware. Not reachable without tag push rights to the release source."""
        listing = self.real_listing('v' + ARABIC_NINE * 2 + '.0.0')
        self.assertEqual(policy.latest_stable(listing)['version'], '1.0.0')


# ---------------------------------------------------------------------------------------------------------------
# Startup decision: tools/plugin_startup.py require.

RANK = {'blocked': 0, 'ready-unverified-source': 1, 'ready': 2}
RUNTIME = {'version': '1.0.0', 'implementation': 'a' * 64, 'generation': 'b' * 32}
NATIVE = {'current': {'status': 'files-current', 'loaded': 'current-self-reported', 'server_online': True, 'runtime': RUNTIME},
          'server-offline': {'status': 'files-current', 'loaded': 'unverified', 'server_online': False},
          'other-runtime': {'status': 'files-current', 'loaded': 'current-self-reported', 'server_online': True,
                            'runtime': {**RUNTIME, 'version': '0.9.0'}}}
# The first value of each kind of evidence is the good one.
EVIDENCE = {'gate': ('open', 'disabled', 'path-unverified', 'pinned'),
            'access': ('workspace', 'no-workspace', 'forbidden'),
            'native': tuple(NATIVE),
            'source': ('match', 'unreachable', 'bytes-differ', 'newer', 'refuted'),
            'origin': ('fork', 'original'),
            'strict_source': (False, True),
            'marked': (False, True),
            'lineage': ('aligned', 'unreachable', 'refuted'),
            'target': ('current', 'stale'),
            'clone': ('pristine', 'patched')}
REFUTING = {'gate': EVIDENCE['gate'][1:], 'access': EVIDENCE['access'][1:], 'native': EVIDENCE['native'][1:],
            'lineage': ('refuted',), 'target': ('stale',), 'strict_source': (True,)}


def reference_status(e):
    """CONSTITUTION.md, release verification rule 2, as a decision list."""
    if e['gate'] != 'open' or e['access'] != 'workspace' or e['native'] != 'current':
        return 'blocked'
    unverified = 'blocked' if e['strict_source'] else 'ready-unverified-source'
    if e['source'] == 'unreachable':
        return unverified
    if e['origin'] == 'fork' and not e['marked'] and not e['strict_source']:  # another distributor's releases only inform
        return 'ready' if (e['source'], e['target']) == ('match', 'current') else unverified
    if e['source'] == 'refuted':
        return 'blocked'
    if e['marked'] or e['strict_source'] or e['origin'] == 'original':  # lineage is checked only for these
        if e['lineage'] != 'aligned':
            return unverified if e['lineage'] == 'unreachable' else 'blocked'
    if e['source'] == 'match':
        return 'ready' if e['target'] == 'current' else 'blocked'
    if e['origin'] == 'original' and e['clone'] == 'patched':  # a patched clone of the original is never replaced
        return unverified
    return 'blocked'


def disputed(e):
    """Rows whose status today is what counterexamples S5 and S6 argue against; either answer is admitted."""
    if e['strict_source'] or reference_status({**e, 'source': 'match', 'lineage': 'aligned', 'target': 'current'}) != 'ready':
        return False
    lineage_needed = e['marked'] or e['origin'] == 'original'
    hidden = (lineage_needed and e['lineage'] == 'unreachable' and e['source'] in ('match', 'bytes-differ', 'newer')
              and (e['source'], e['target']) != ('match', 'current'))
    patched = (e['origin'] == 'original' and e['clone'] == 'patched' and e['lineage'] == 'aligned'
               and (e['source'], e['target']) == ('match', 'stale'))
    return hidden or patched


def monotonicity_violations(table):
    """Rows where swapping one good value for a refuting one, or asking for --strict-source, raised the status."""
    found = []
    for key, status in table.items():
        row = dict(key)
        for name, worse_values in REFUTING.items():
            if row[name] != EVIDENCE[name][0]:
                continue
            for worse in worse_values:
                other = table[tuple(sorted({**row, name: worse}.items()))]
                if RANK[other] > RANK[status]:
                    found.append((name, worse, row))
    return found


class Evidence(startup.HostAdapter):
    """A host that answers with the evidence under test. Only release-source Git commands reach `runner`."""

    def __init__(self, installed, runner, facts=None, market=None, **options):
        super().__init__(runner=runner, installed_root=installed, **options)
        self.market = market or installed
        self.facts = {name: values[0] for name, values in EVIDENCE.items()} | (facts or {})
        self.installed_version = '1.0.0'
        self.digests = {path.relative_to(installed).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
                        for path in sorted(installed.rglob('*')) if path.is_file()}

    def inventory(self):
        origin = policy.CANONICAL_AUTHORITY if self.facts['origin'] == 'original' else FORK
        marker = self.installed_root / policy.SNAPSHOT_MARKER  # a marked release installs its marker too
        if self.facts['marked']:
            marker.mkdir(exist_ok=True)
        elif marker.exists():
            marker.rmdir()
        return {'installedPath': str(self.installed_root), 'version': self.installed_version, 'marketplace': 'company',
                'marketplace_root': str(self.market), 'enabled': self.facts['gate'] != 'disabled',
                'authority': startup.authority(origin), 'package_source': {'source': 'local', 'path': './'},
                'shared': False, 'source_type': 'local' if self.facts['origin'] == 'original' else 'git', 'pin': None, 'release_provenance': False}

    def verify_installed_path(self, inventory):
        if self.facts['gate'] == 'path-unverified':
            raise startup.ExceptionStatus('installed-path-unverified')

    def native(self, path, apply, **_scope):
        return json.loads(json.dumps(NATIVE[self.facts['native']]))

    def candidate(self, source, inventory):
        kind = self.facts['source']
        if kind in ('unreachable', 'refuted'):
            return super().candidate(source, inventory)  # the runner fails or lists ambiguous tags
        digests = dict(self.digests)
        if kind == 'bytes-differ':
            digests['plugin.json'] = 'f' * 64
        return {'version': '1.1.0' if kind == 'newer' else '1.0.0', 'authority': inventory['authority'],
                'tag': 'v1.0.0', 'sha': 'c' * 40, 'bytes': digests, 'snapshot_marked': self.facts['marked'],
                'marketplace_entry': {}}

    def verify_upstream(self, candidate):
        if self.facts['lineage'] != 'aligned':
            raise startup.ExceptionStatus('canonical-release-unavailable' if self.facts['lineage'] == 'unreachable'
                                          else 'upstream-ancestry-unverified')
        return {'status': 'aligned'}

    def verify_registered_target(self, candidate, inventory):
        if self.facts['target'] != 'current':
            raise startup.ExceptionStatus('registered-marketplace-target-stale')

    def local_changes(self, inventory, candidate):
        return ['local-commits'] if self.facts['clone'] == 'patched' else []

    def upgrade(self, candidate, inventory):
        return {'status': 'updated', 'version': candidate['version'], 'installedPath': inventory['installedPath']}


def release_source(listing=None, fetched=None):
    """A Git host that lists `listing` (or is unreachable when None) and refuses every fetch."""
    def runner(args, **_options):
        if args[0] != 'git':
            raise AssertionError(f'unexpected host command: {args}')
        if 'ls-remote' in args and listing is not None:
            return subprocess.CompletedProcess(args, 0, listing.encode(), b'')
        if 'init' in args:
            return subprocess.CompletedProcess(args, 0, b'', b'')
        if 'fetch' in args and fetched is not None:
            fetched.append(args[-1])
        return subprocess.CompletedProcess(args, 128, b'', b'fatal: unable to access')
    return runner


AMBIGUOUS = 'a' * 40 + '\trefs/tags/v1.0.0\n' + 'b' * 40 + '\trefs/tags/1.0.0'


class StartupDecisionInvariants(Isolated):
    def setUp(self):
        super().setUp()
        self.installed = self.tmp / 'installed'
        (self.installed / '.codex-plugin').mkdir(parents=True)
        for name in ('plugin.json', '.codex-plugin/plugin.json'):
            (self.installed / name).write_text(json.dumps({'name': startup.NAME, 'version': '1.0.0'}))
        self.workspace = self.tmp / 'workspace'
        self.workspace.mkdir()

    def require(self, host, **options):
        access = host.facts['access']
        return startup.require(host, figma_access='forbidden' if access == 'forbidden' else 'allowed',
                               workspace_path=self.workspace if access == 'workspace' else None,
                               pin='1.0.0' if host.facts['gate'] == 'pinned' else None,
                               strict_source=host.facts['strict_source'], **options)

    def truth_table(self):
        unreachable, refuted = release_source(), release_source(AMBIGUOUS)
        host = Evidence(self.installed, unreachable)
        table = {}
        for values in itertools.product(*EVIDENCE.values()):
            host.facts = dict(zip(EVIDENCE, values))
            host.runner = refuted if host.facts['source'] == 'refuted' else unreachable
            table[tuple(sorted(host.facts.items()))] = self.require(host)['status']
        return table

    def test_require_status_follows_the_written_rule_for_every_combination_of_evidence(self):
        """S1: over all 17,280 combinations of install gate, Figma access, loaded runtime, release source, origin,
        --strict-source, snapshot marker, lineage, registered target and clone state, `require` returns the
        status of the rule in CONSTITUTION.md (32 rows are left to S5 and S6). So: `ready` needs matching bytes
        and every applicable check; an unreachable source or lineage is never `ready`; --strict-source never
        gives ready-unverified-source; a failed gate, runtime, lineage or target, or --strict-source, never
        raises the status."""
        table = self.truth_table()
        self.assertEqual(len(table), 17280)
        wrong = [dict(key) for key, status in table.items()
                 if status not in (('blocked', 'ready-unverified-source') if disputed(dict(key)) else (reference_status(dict(key)),))]
        self.assertEqual(wrong[:3], [])
        self.assertEqual(sum(disputed(dict(key)) for key in table), 32)
        self.assertEqual({status for status in table.values()}, set(RANK))
        for key, status in table.items():
            row = dict(key)
            if status == 'ready':
                self.assertEqual((row['source'], row['target'], row['gate'], row['native']),
                                 ('match', 'current', 'open', 'current'), row)
            if row['strict_source']:
                self.assertNotEqual(status, 'ready-unverified-source', row)
            if row['source'] == 'unreachable' or (row['lineage'] == 'unreachable' and (row['marked'] or row['origin'] == 'original')):
                self.assertNotEqual(status, 'ready', row)
        self.assertEqual(monotonicity_violations(table), [])
        # Negative controls: one optimistic row breaks monotonicity, and a model that trusts an unreachable source differs.
        stale = tuple(sorted({**{name: values[0] for name, values in EVIDENCE.items()}, 'gate': 'disabled', 'target': 'stale'}.items()))
        self.assertEqual(table[stale], 'blocked')
        self.assertTrue(monotonicity_violations({**table, stale: 'ready'}))
        self.assertTrue(any(status != ('ready' if dict(key)['source'] == 'unreachable' else reference_status(dict(key)))
                            for key, status in table.items()))

    def test_startup_asks_for_the_release_the_policy_chooses(self):
        """S2: for any tag listing of a fork, startup reports ambiguous tags and an install newer than the release
        (compared as numbers) without a fetch, and otherwise fetches exactly the tag latest_stable chose; with
        --strict-source all of them are blocked."""
        outcomes = Counter()
        for seed in range(CASES):
            with self.subTest(seed=seed):
                tags, lines, rng = tag_case(seed)
                expected, fetched = reference_release(tags), []
                host = Evidence(self.installed, release_source('\n'.join(lines), fetched))
                installed = rng.choice(((0, 0, 0), (1, 9, 0), (1, 10, 0), (2, 1, 9), (11, 0, 0)))
                host.installed_version = '.'.join(map(str, installed))
                host.facts['source'] = 'refuted'  # any value that runs the real release lookup
                result = self.require(host)
                if expected == 'ambiguous-release-tags':
                    self.assertEqual((result['codex']['status'], result['codex'].get('reason'), fetched),
                                     ('source-unverified', expected, []))
                elif expected == 'no-stable-release':
                    self.assertEqual((result['codex'].get('reason'), fetched), (expected, []))
                elif expected['numbers'] < installed:
                    self.assertEqual((result['codex']['status'], result['codex'].get('reason'), fetched),
                                     ('source-unverified', 'installed-newer-than-release', []))
                else:
                    self.assertEqual(fetched, ['refs/tags/' + policy.latest_stable('\n'.join(lines))['tag']])
                    self.assertIn(fetched[0].removeprefix('refs/tags/'), expected['winners'])
                outcomes[expected if isinstance(expected, str) else expected['numbers'] < installed] += 1
                host.facts['strict_source'] = True
                self.assertEqual(self.require(host)['status'], 'blocked')
        self.assertEqual(len(outcomes), 4, outcomes)  # every branch above was generated

    def test_counterexample_listed_newer_release_is_ignored_when_its_fetch_fails(self):
        """S3: once the original's tag list shows a release newer than the install, startup does not report ready.
        Input: installed 1.0.0, the original whose `git ls-remote --tags` lists v1.1.0, and a failing `git fetch` of
        that tag. Observed: ready-unverified-source with reason offline-auth-or-host-unavailable (exit code 0).
        Expected: blocked, as when the fetch works (update required). The documented pass is for a source that
        cannot be reached; here it was reached and it refuted the install. Reachable through a dropped
        connection between the two commands, or permanently through the forged tag of R3."""
        host = Evidence(self.installed, release_source('c' * 40 + '\trefs/tags/v1.1.0'),
                        {'source': 'refuted', 'origin': 'original'})
        self.assertEqual(self.require(host)['status'], 'blocked')

    def test_counterexample_unreadable_authority_option_runs_as_unverified(self):
        """S4: a source the operator names with --authority is either matched or blocks. Input: the original as
        the recorded source and --authority given with the http scheme. Observed: ready-unverified-source
        (reason unknown-source), although a readable but different --authority is blocked as
        source-authority-mismatch. Expected: blocked. Reachable by a typo in an operator's command line."""
        facts = {'origin': 'original', 'source': 'refuted'}
        other = Evidence(self.installed, release_source(), facts, authority_url=FORK)
        self.assertEqual(self.require(other)['codex'].get('reason'), 'source-authority-mismatch')
        unreadable = Evidence(self.installed, release_source(), facts,
                              authority_url='http' + '://github.com/' + policy.CANONICAL_SLUG)
        self.assertEqual(self.require(unreadable)['status'], 'blocked')

    def test_counterexample_snapshot_marker_hides_a_refuted_install_when_the_original_is_unreachable(self):
        """S5: demanding more proof never raises the status. Input: a damaged install of a fork, so it differs from
        both the fork's release and the copy in its marketplace, while the original cannot be reached for lineage.
        Observed: blocked without the snapshot marker, ready-unverified-source with the
        marker, because the failed lineage lookup discards the fetched release before bytes are compared.
        Expected: blocked in both. The evidence is injected at the adapter boundary; canonical-release-unavailable
        is the reason verify_upstream gives for an unreachable original. Reachable for a marked snapshot on a
        private network without access to the original."""
        facts = {'origin': 'fork', 'source': 'bytes-differ', 'lineage': 'unreachable'}
        market = shutil.copytree(self.installed, self.tmp / 'market')
        (self.installed / 'plugin.json').write_text(json.dumps({'name': startup.NAME, 'version': '1.0.0', 'damaged': True}))
        plain = self.require(Evidence(self.installed, release_source(), {**facts, 'marked': False}, market))['status']
        marked = self.require(Evidence(self.installed, release_source(), {**facts, 'marked': True}, market))['status']
        self.assertEqual(plain, 'blocked')
        self.assertLessEqual(RANK[marked], RANK[plain])

    def test_counterexample_clone_with_own_files_is_blocked_while_its_install_matches_the_release(self):
        """S6: a local clone of the original that holds its own changes runs as ready-unverified-source with
        reason local-changes (GOVERNANCE.md, rule table). Input: real Git; the original at v1.0.0, a clone
        registered as the marketplace, an install equal to the release, then one untracked file in the clone.
        Observed: blocked, registered-marketplace-target-stale, with the advice to reset the clone to the
        release; once the same file is also in the install the status is ready-unverified-source. Expected: not
        blocked in either state. Reachable in normal use: edit the clone before reinstalling from it."""
        original, clone, installed = self.tmp / 'original', self.tmp / 'clone', self.tmp / 'copy'
        (original / '.codex-plugin').mkdir(parents=True)
        (original / '.agents/plugins').mkdir(parents=True)
        for name in ('plugin.json', '.codex-plugin/plugin.json'):
            (original / name).write_text(json.dumps({'name': startup.NAME, 'version': '1.0.0'}))
        (original / '.agents/plugins/marketplace.json').write_text(json.dumps({'name': 'company', 'plugins': [
            {'name': startup.NAME, 'source': {'source': 'local', 'path': './'}}]}))
        self.git(original, 'init', '-q', '-b', 'main')
        self.git(original, 'add', '-A')
        self.git(original, 'commit', '-q', '-m', 'v1.0.0')
        self.git(original, 'tag', '-a', '-m', 'v1.0.0', 'v1.0.0')
        url = policy.CANONICAL_AUTHORITY
        self.env.update({'GIT_ALLOW_PROTOCOL': 'file', 'GIT_CONFIG_COUNT': '2',
                         'GIT_CONFIG_KEY_0': f'url.{original.as_uri()}.insteadOf', 'GIT_CONFIG_VALUE_0': url,
                         'GIT_CONFIG_KEY_1': f'url.{original.as_uri()}.insteadOf', 'GIT_CONFIG_VALUE_1': url.removesuffix('.git')})
        self.git(self.tmp, 'clone', '-q', url, str(clone))
        shutil.copytree(clone, installed, ignore=shutil.ignore_patterns('.git'))
        inventory = {'installedPath': str(installed), 'version': '1.0.0', 'marketplace': 'company', 'enabled': True,
                     'marketplace_root': str(clone), 'registered_source': str(clone), 'authority': startup.authority(url),
                     'package_source': {'source': 'local', 'path': './'}, 'shared': False, 'source_type': 'local',
                     'pin': None, 'release_provenance': False}

        def status():
            host = startup.HostAdapter(installed_root=installed)
            self.addCleanup(host.discard)
            with patch.dict(os.environ, self.env), patch.object(host, 'inventory', return_value=inventory), \
                 patch.object(host, 'verify_installed_path'), patch.object(host, 'native', return_value=NATIVE['current']):
                result = startup.require(host, figma_access='allowed', workspace_path=self.workspace)
            return result['status'], result['codex'].get('reason')

        self.assertEqual(status(), ('ready', None))
        (clone / 'my-tool.py').write_text('mine\n')
        self.assertIn(status()[0], ('ready', 'ready-unverified-source'))


# ---------------------------------------------------------------------------------------------------------------
# Leak guard: tools/publish_guard.py tree and commits.

WORDS = ('alpha', 'bravo', 'canvas', 'delta', 'frame', 'grid', 'layer', 'node', 'panel', 'spacing', 'value', 'width')
TOKEN_CONTEXTS = ('{leak}', '{leak} {fill}', '{fill} {leak}', '{fill} {leak} {fill}', 'export KEY={leak}',
                  'key: "{leak}"', "value = '{leak}'  # {fill}", '{{"{fill}": "{leak}"}}', '- see `{leak}` ({fill})',
                  '<!-- {leak} -->', '\t{leak}\t', 'https://user:{leak}@host.example/{fill}')
PATH_CONTEXTS = TOKEN_CONTEXTS[:-1]
EXTENSIONS = ('.txt', '.md', '.json', '.py', '.ts', '.yml', '.env', '.cfg', '.log', '.svg', '.csv', '')


def make_leak(rng):
    """One planted secret or personal path: (guard label, text, line templates that keep it intact)."""
    kind = rng.randrange(9)
    if kind == 0:
        return 'GitHub token', 'gh' + rng.choice('pousr') + '_' + chars(rng, ALNUM, 30, 44), TOKEN_CONTEXTS
    if kind == 1:
        return 'GitHub token', 'github_' + 'pat_' + chars(rng, ALNUM + '_', 30, 82), TOKEN_CONTEXTS
    if kind == 2:
        return 'AWS access key', AWS_HEAD + chars(rng, string.ascii_uppercase + string.digits, 16), TOKEN_CONTEXTS
    if kind == 3:
        algorithm = rng.choice(('', 'RSA ', 'EC ', 'DSA ', 'OPENSSH ', 'ENCRYPTED '))
        return 'private key', '-----BEGIN ' + algorithm + 'PRIVATE ' + 'KEY-----', TOKEN_CONTEXTS
    if kind == 4:
        return 'Slack token', 'xo' + 'x' + rng.choice('abposr') + '-' + chars(rng, ALNUM + '-', 10, 40), TOKEN_CONTEXTS
    if kind == 5:
        return 'API secret key', 's' + 'k-' + rng.choice(('', 'ant-', 'proj-')) + chars(rng, ALNUM + '_-', 32, 60), TOKEN_CONTEXTS
    if kind == 6:
        return 'Figma token', 'fig' + 'd_' + chars(rng, ALNUM + '_-', 20, 44), TOKEN_CONTEXTS
    if kind == 7:
        return 'Google API key', GOOGLE_HEAD + chars(rng, ALNUM + '_-', 34) + chars(rng, ALNUM, 1), TOKEN_CONTEXTS
    user = chars(rng, ALNUM, 1) + chars(rng, ALNUM + '._-', 0, 12) + chars(rng, ALNUM, 1)
    if rng.random() < 0.3:  # a raw Windows path; its JSON-escaped spelling is counterexample G6
        return 'personal home path', rng.choice('CDcd') + WINDOWS_HOME[1:] + user + '\\Documents\\a.txt', PATH_CONTEXTS[:7] + PATH_CONTEXTS[8:]
    return 'personal home path', rng.choice((MAC_HOME, LINUX_HOME)) + user + rng.choice(('/notes.txt', '/', '')), PATH_CONTEXTS


def planted_file(seed, plants=None):
    """Random text with secrets planted on known lines: (relative path, bytes, {(line number, label)})."""
    rng = random.Random(seed)
    lines = [' '.join(rng.choice(WORDS) for _ in range(rng.randint(1, 8))) for _ in range(rng.randint(1, 12))]
    if seed % 20 == 7:  # a NUL after the first 8 KiB must not hide what follows it
        lines = ['padding ' * 16] * 80 + ['binary \0 marker'] + lines
    expected = set()
    for index in rng.sample(range(len(lines)), min(len(lines), rng.randint(1, 2) if plants is None else plants)):
        if '\0' in lines[index]:
            continue
        label, leak, contexts = make_leak(rng)
        lines[index] = rng.choice(contexts).format(leak=leak, fill=rng.choice(WORDS))
        if seed % 25 == 3:  # a very long line
            lines[index] = 'x ' * 50_000 + lines[index] + ' y' * 50_000
        expected.add((index + 1, label))
    ending = rng.choice(('\n', '\r\n'))
    text = ending.join(lines) + (ending if rng.random() < 0.7 else '')
    folder = rng.choice(('', 'docs/', 'src/deep/er/', 'notes 2/'))
    return f'{folder}file-{seed}{rng.choice(EXTENSIONS)}', text.encode(), expected


WIDE_ENCODINGS = (('utf-16-le', b'\xff\xfe'), ('utf-16-be', b'\xfe\xff'), ('utf-32-le', b'\xff\xfe\0\0'), ('utf-32-be', b'\0\0\xfe\xff'))


def wide_bytes(data, seed):
    """UTF-8 text stored as UTF-16 or UTF-32 instead, in either byte order, with or without a byte order mark."""
    codec, mark = WIDE_ENCODINGS[seed % 4]
    return (mark if seed // 4 % 2 else b'') + data.decode().encode(codec)


class GuardRepo:
    """A throwaway repository with its own copy of the guard, so the guard's root is that repository."""

    _template = None

    @classmethod
    def _ensure_template(cls):
        if cls._template is not None and cls._template[0].is_dir():
            return cls._template
        holder = Path(tempfile.mkdtemp(prefix='figma-flow-guard-template-')).resolve()
        atexit.register(shutil.rmtree, holder, True)
        home = holder / 'home'
        home.mkdir()
        env = clean_env(home)
        root = holder / 'guarded'
        (root / 'tools').mkdir(parents=True)
        shutil.copy(TOOLS / 'publish_guard.py', root / 'tools/publish_guard.py')
        (root / 'tools/publish-guard-allow.json').write_text(json.dumps({'placeholderNames': ['example-designer'], 'tokens': []}))
        for args in (('init', '-q', '-b', 'main'), ('add', '-A'), ('commit', '-q', '--allow-empty', '-m', 'base')):
            subprocess.run(['git', '-C', str(root), *args], env=env, capture_output=True, check=True, timeout=60)
        base = subprocess.run(['git', '-C', str(root), 'rev-parse', 'HEAD'], env=env, capture_output=True, check=True, timeout=60).stdout.decode().rstrip('\r\n')
        cls._template = (root, base)
        return cls._template

    def __init__(self, case, allow=None):
        self.case, self.root = case, case.tmp / 'guarded'
        template_root, template_base = self._ensure_template()
        shutil.copytree(template_root, self.root)
        self.base = template_base
        if allow is not None:
            self.allow(allow)

    def allow(self, table):
        (self.root / 'tools/publish-guard-allow.json').write_text(json.dumps(table))

    def git(self, *args, **env):
        return self.case.git(self.root, *args, **env)

    def write(self, path, data):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data if isinstance(data, bytes) else data.encode())

    def commit(self, message, **env):
        self.git('add', '-A')
        self.git('commit', '-q', '--allow-empty', '-m', message, **env)
        return self.git('rev-parse', 'HEAD')

    @staticmethod
    def _parse_findings(stderr_text):
        findings = set()
        for line in stderr_text.splitlines():
            match = re.fullmatch(r'publish_guard: (?:([0-9a-f]{12}) )?(.+?):(\d+): (personal home path|[A-Za-z ]+)\b.*', line)
            if match:
                findings.add((match[1], match[2], int(match[3]), match[4]))
        return findings

    def guard_cli(self, *args):
        result = subprocess.run([sys.executable, '-B', str(self.root / 'tools/publish_guard.py'), *args], cwd=self.root,
                                env={**self.case.env, 'PYTHONIOENCODING': 'utf-8'}, capture_output=True, encoding='utf-8',
                                errors='replace', timeout=120, check=False)
        return result.returncode, self._parse_findings(result.stderr), result.stdout + result.stderr

    def guard(self, *args):
        stdout, stderr = io.StringIO(), io.StringIO()
        with patch.object(publish_guard, 'ROOT', self.root.resolve()), \
             patch.dict(os.environ, {**self.case.env, 'PYTHONIOENCODING': 'utf-8'}, clear=True), \
             redirect_stdout(stdout), redirect_stderr(stderr):
            code = publish_guard.main(list(args), stdin=io.StringIO(''))
        out_text, err_text = stdout.getvalue(), stderr.getvalue()
        return code, self._parse_findings(err_text), out_text + err_text

    def staged_verdict(self, path, data):
        self.write(path, data)
        self.git('add', '-A')
        return self.guard('tree')[0]


class LeakGuardInvariants(Isolated):
    def test_every_planted_secret_or_home_path_in_a_staged_text_file_is_reported_on_its_line(self):
        """G1: for each of the seven token formats and macOS, Linux and raw Windows home paths, an instance at the
        start, middle or end of any line (plain, JSON, Markdown, shell, code, URL), in any extension and folder,
        with LF or CRLF, with or without a final newline, inside a 100 kB line and after a NUL beyond the first
        8 KiB, is reported by `tree` at exactly its file and line; files without one are not reported."""
        repo = GuardRepo(self)
        expected = set()
        for seed in range(CASES):
            path, data, plants = planted_file(seed)
            repo.write(path, data)
            expected |= {(None, path, line, label) for line, label in plants}
        for seed in range(CASES, CASES + 40):  # negative control: the same generator without a plant
            path, data, _ = planted_file(seed, plants=0)
            repo.write(path, data)
        repo.git('add', '-A')
        code, findings, output = repo.guard_cli('tree')
        self.assertEqual(code, 1, output[-2000:])
        self.assertEqual(findings ^ expected, set())
        self.assertEqual({label for _, _, _, label in expected},
                         {'GitHub token', 'AWS access key', 'private key', 'Slack token', 'API secret key',
                          'Figma token', 'Google API key', 'personal home path'})
        self.assertGreater(len(expected), CASES)

    def test_every_planted_secret_or_home_path_in_utf16_or_utf32_text_is_reported_on_its_line(self):
        """G14: G1 holds for the same generated files stored as UTF-16 or UTF-32, in either byte order, with or
        without a byte order mark (Windows PowerShell redirection writes UTF-16 with one): `tree` reports every
        plant at exactly its file and line, once, and reports no file without a plant. These encodings put NUL
        bytes between the characters, so a search of the file's bytes alone finds none of them."""
        repo = GuardRepo(self)
        expected, forms = set(), Counter()
        for seed in range(CASES):
            path, data, plants = planted_file(seed)
            repo.write(path, wide_bytes(data, seed))
            expected |= {(None, path, line, label) for line, label in plants}
            forms[seed % 8] += bool(plants)
        for seed in range(CASES, CASES + 40):  # negative control: the same generator without a plant
            path, data, _ = planted_file(seed, plants=0)
            repo.write(path, wide_bytes(data, seed))
        repo.git('add', '-A')
        code, findings, output = repo.guard_cli('tree')
        self.assertEqual(code, 1, output[-2000:])
        self.assertEqual(findings ^ expected, set())
        self.assertEqual(output.count(': personal home path') + output.count('. Delete it and rotate it'), len(expected))
        self.assertEqual(len(forms), 8)
        self.assertGreater(min(forms.values()), 10)

    def test_commit_range_reports_what_each_commit_adds_or_modifies(self):
        """G2: `commits RANGE` reports a planted secret for every commit that adds or modifies its file (also a
        new symbolic link whose target is a home path), with that commit's id, even when a later commit removes
        it; commits that only delete or leave it untouched add nothing."""
        repo = GuardRepo(self)
        rng = random.Random(2)
        expected, live = set(), {}
        for step in range(24):
            for _ in range(rng.randint(1, 3)):
                choice = rng.random()
                if live and choice < 0.2:
                    path = rng.choice(sorted(live))
                    (repo.root / path).unlink()
                    del live[path]
                elif choice < 0.3:
                    path = f'link-{step}-{len(live)}'
                    os.symlink(rng.choice((MAC_HOME, LINUX_HOME)) + chars(rng, ALNUM, 3, 9) + '/notes', repo.root / path)
                    live[path] = ('pending', {(1, 'personal home path')})
                else:
                    seed = rng.randrange(10 ** 6)
                    path, data, plants = planted_file(seed, plants=rng.choice((0, 0, 1)))
                    if live and rng.random() < 0.4:  # rewrite an existing file: a modification
                        path = rng.choice(sorted(name for name in live if not name.startswith('link-')) or [path])
                    repo.write(path, data + f'\nrevision {step}'.encode())
                    live[path] = ('pending', plants)
            commit = repo.commit(f'step {step}')
            for path, (state, plants) in list(live.items()):
                if state == 'pending':
                    expected |= {(commit[:12], path, line, label) for line, label in plants}
                    live[path] = ('committed', plants)
        code, findings, output = repo.guard_cli('commits', repo.base + '..HEAD')
        self.assertEqual(findings ^ expected, set(), output[-2000:])
        self.assertEqual(code, 1)
        self.assertGreater(len({commit for commit, *_ in expected}), 5)
        self.assertTrue(any(path.startswith('link-') for _, path, _, _ in expected))

    def test_every_allowed_token_line_of_this_repository_suppresses_a_live_finding(self):
        """G3: each file-and-line entry of tools/publish-guard-allow.json covers a line the guard would report
        today, and nothing else in that file is reported. A stale entry would silently pass whatever real secret
        later lands on that line."""
        allow = json.loads((ROOT / 'tools/publish-guard-allow.json').read_text(encoding='utf-8'))
        entries = {(row['file'], row['line']) for row in allow['tokens']}
        repo = GuardRepo(self, {**allow, 'tokens': []})
        for name in {name for name, _ in entries}:
            repo.write(name, (ROOT / name).read_bytes())
        repo.git('add', '-A')
        reported = {(path, line) for _, path, line, _ in repo.guard('tree')[1]}
        self.assertEqual(reported, entries)
        repo.allow(allow)
        self.assertEqual(repo.guard('tree')[:2], (0, set()))

    def assertStagedFileIsBlocked(self, path, data):
        repo = GuardRepo(self)
        self.assertEqual(repo.guard('tree')[0], 0)
        self.assertEqual(repo.staged_verdict('control.txt', GITHUB_HEAD + 'A1' * 18 + '\n'), 1)  # the guard is live
        repo.git('rm', '-q', '-f', '--cached', 'control.txt')
        (repo.root / 'control.txt').unlink()
        self.assertEqual(repo.staged_verdict(path, data), 1)

    def test_counterexample_token_in_a_file_with_an_early_nul_byte_passes(self):
        """G4: token formats are checked everywhere. Input: a staged file whose bytes are NUL, newline, then a
        GitHub token. Observed: `tree` prints clean. Expected: blocked. Cause: any NUL in the first 8 KiB skips
        the file, so a UTF-16 text file (PowerShell redirection writes one) or a binary that embeds a key
        passes. Reachable in normal use."""
        self.assertStagedFileIsBlocked('settings.txt', b'\0\n' + (GITHUB_HEAD + 'A1' * 18).encode() + b'\n')

    def test_counterexample_pgp_private_key_block_passes(self):
        """G5: private keys are checked everywhere. Input: the armor header of an OpenPGP secret key ("BEGIN PGP
        PRIVATE" + " KEY BLOCK" between five dashes). Observed: clean. Expected: blocked as a private key. Cause:
        the pattern requires the dashes right after KEY. Reachable by exporting a signing key into the tree."""
        self.assertStagedFileIsBlocked('signing.asc', '-----BEGIN PGP ' + 'PRIVATE ' + 'KEY BLOCK-----\n')

    def test_counterexample_json_escaped_windows_home_path_passes(self):
        """G6: home paths are checked everywhere. Input: a JSON file holding a Windows home path, where JSON (like
        a string literal in most languages) writes each backslash twice. Observed: clean. Expected: blocked.
        Cause: the pattern accepts single backslashes only. Reachable: every JSON log or fixture written on
        Windows."""
        self.assertStagedFileIsBlocked('capture.json', json.dumps({'cwd': WINDOWS_HOME + 'realname\\work'}) + '\n')

    def test_counterexample_non_ascii_home_folder_name_passes(self):
        """G7: home paths are checked everywhere. Input: a macOS-style home path whose folder name is two Hangul
        syllables. Observed: clean. Expected: blocked. Cause: the folder name must start with an ASCII letter or
        digit (a leading underscore passes too). Reachable: Windows profile folders named in Korean or Japanese."""
        self.assertStagedFileIsBlocked('notes.md', 'opened ' + MAC_HOME + HANGUL_NAME + '/design.fig\n')

    def test_counterexample_google_key_ending_in_a_hyphen_passes(self):
        """G8: a Google API key is reported whatever its last character. Input: the key head plus 34 letters and a
        final hyphen, inside double quotes. Observed: clean; the same key ending in a letter or underscore is
        blocked. Expected: blocked. Cause: the pattern ends with a word boundary. About 1 key in 64."""
        self.assertStagedFileIsBlocked('config.js', 'const key = "' + GOOGLE_HEAD + 'B' * 34 + '-";\n')

    def test_counterexample_token_as_a_file_name_passes(self):
        """G9: a token is reported whether it is in a file's contents or its name. Input: a staged file named with
        a GitHub token and holding harmless text. Observed: clean. Expected: blocked. Cause: file names are
        matched against private terms and internal paths only. Rare in normal use."""
        self.assertStagedFileIsBlocked(GITHUB_HEAD + 'A1' * 18 + '.txt', 'harmless\n')

    def test_counterexample_second_token_on_an_allowed_line_passes(self):
        """G10: an allow entry excuses one synthetic value, not the line. Input: allow fixture.py line 1, which
        holds a GitHub-format value, then put an AWS-format key on that same line as well. Observed: clean.
        Expected: the AWS key is reported. Cause: the allowlist is keyed by file and line number only. Needs an
        edit of an already allowed line (three lines of one test file today)."""
        repo = GuardRepo(self, {'placeholderNames': ['example-designer'], 'tokens': [{'file': 'fixture.py', 'line': 1}]})
        github, aws = GITHUB_HEAD + 'A1' * 18, AWS_HEAD + 'B2' * 8
        self.assertEqual(repo.staged_verdict('fixture.py', f'a = "{github}"\n'), 0)
        self.assertEqual(repo.staged_verdict('other.py', f'b = "{aws}"\n'), 1)
        repo.git('rm', '-q', '-f', '--cached', 'other.py')
        (repo.root / 'other.py').unlink()
        self.assertEqual(repo.staged_verdict('fixture.py', f'a = "{github}"; b = "{aws}"\n'), 1)

    def test_counterexample_commit_message_is_not_scanned(self):
        """G11: nothing a pushed commit publishes carries a token. Input: an empty commit whose message holds a
        GitHub token. Observed: `commits RANGE` prints clean (a home path in the message, a token as author name
        and an annotated tag's message pass the same way). Expected: blocked. Cause: only changed files are read.
        Reachable: pasting a failing command line into a commit message."""
        repo = GuardRepo(self)
        head = repo.commit('retry with ' + GITHUB_HEAD + 'A1' * 18)
        self.assertEqual(repo.guard('commits', f'{repo.base}..{head}')[0], 1)

    def test_counterexample_commit_that_turns_a_link_into_a_file_is_skipped(self):
        """G12: `commits` reports what `tree` reports for the same content. Input: commit 1 adds a symbolic link,
        commit 2 replaces it with a regular file holding a GitHub token (Git status T, type change). Observed:
        `commits` over commit 2 prints clean while `tree` blocks the same staged file. Expected: blocked. Cause:
        the diff filter lists added, modified, renamed and copied entries only. The reverse change, a file
        turned into a link whose target is a home path, passes the same way."""
        repo = GuardRepo(self)
        os.symlink('README.md', repo.root / 'settings')
        before = repo.commit('add link')
        (repo.root / 'settings').unlink()
        repo.write('settings', GITHUB_HEAD + 'A1' * 18 + '\n')
        repo.git('add', '-A')
        self.assertEqual(repo.guard('tree')[0], 1)
        head = repo.commit('replace link')
        self.assertEqual(repo.guard('commits', f'{before}..{head}')[0], 1)

    def test_counterexample_commit_range_crashes_on_a_submodule_entry(self):
        """G13: `commits` gives a verdict for every commit `tree` accepts. Input: a commit that adds a submodule
        entry (mode 160000). Observed: `tree` prints clean, `commits` exits 1 with a Python traceback
        (IndexError while reading blobs) and no finding. Expected: clean. Cause: only the staged-tree reader
        skips submodule entries. It fails closed, but the pre-push hook then rejects every push holding such a
        commit."""
        repo = GuardRepo(self)
        repo.git('update-index', '--add', '--cacheinfo', '160000,' + 'b' * 40 + ',vendor-module')
        self.assertEqual(repo.guard('tree')[0], 0)
        repo.git('commit', '-q', '-m', 'add module')
        code, _, output = repo.guard('commits', repo.base + '..HEAD')
        self.assertEqual((code, 'Traceback' in output), (0, False), output[-300:])


# ---------------------------------------------------------------------------------------------------------------
# Test shards: tools/test_shards.py.

def loaded_ids(suite):
    return [test.id() for test in iterate(suite)]


def iterate(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from iterate(item)
        else:
            yield item


def partition_violations(select, files):
    """Reasons why `select` does not split `files` into ordered, disjoint, complete and balanced shards."""
    problems = []
    sorted_files = sorted(files)
    order = {path: index for index, path in enumerate(files)}
    for total in range(1, len(files) + 1):
        shards = [select(files, shard, total) for shard in range(1, total + 1)]
        flat = [path for shard in shards for path in shard]
        if sorted(flat) != sorted_files:
            problems.append(f'{total}: union differs or overlaps')
        if any(shard != sorted(shard, key=order.__getitem__) for shard in shards):
            problems.append(f'{total}: order changed')
        if max(map(len, shards)) - min(map(len, shards)) > 1:
            problems.append(f'{total}: unbalanced')
    return problems


class ShardInvariants(Isolated):
    def setUp(self):
        super().setUp()
        path, modules = list(sys.path), set(sys.modules)
        self.addCleanup(lambda: (sys.path.__setitem__(slice(None), path),
                                 [sys.modules.pop(name) for name in set(sys.modules) - modules]))

    def test_shards_partition_any_file_list(self):
        """T1: for any list of distinct files and every total from 1 to its length, shards 1..total are pairwise
        disjoint, cover the list exactly, keep its order and differ in size by at most one; a total above the
        number of files refuses the empty shard instead of running nothing."""
        for seed in range(CASES):
            with self.subTest(seed=seed):
                rng = random.Random(seed)
                files = [Path(f'tests/test_{index}_{chars(rng, string.ascii_lowercase, 1, 6)}.py') for index in range(rng.randint(1, 40))]
                rng.shuffle(files)
                self.assertEqual(partition_violations(test_shards.select_shard_files, files), [])
                with self.assertRaises(ValueError):
                    test_shards.select_shard_files(files, len(files) + 1, len(files) + 1)
        # Negative control: a selector that drops the last file of each shard is noticed.
        self.assertTrue(partition_violations(lambda files, shard, total: test_shards.select_shard_files(files, shard, total)[:-1],
                                             [Path(f'test_{index}.py') for index in range(5)]))

    def generated_tree(self, seed):
        rng = random.Random(seed)
        root = self.tmp / f'tree{seed}'
        folders = [root]
        for index in range(rng.randint(0, 3)):
            folder = rng.choice(folders) / f'pkg_s{seed}_{index}'
            folder.mkdir(parents=True)
            if rng.random() < 0.7:
                (folder / '__init__.py').write_text('')
                folders.append(folder)
            elif rng.random() < 0.5:  # a plain folder: discovery must not enter it
                (folder / f'test_s{seed}_hidden{index}.py').write_text('raise RuntimeError("not a package")\n')
        root.mkdir(exist_ok=True)
        for index in range(rng.randint(1, 6)):
            stem = rng.choice(('test_s{}_{}', 'test_s{}_{}', 'test_s{}_{}', 'helper_s{}_{}', 'test-s{}-{}', 'Test_s{}_{}')).format(seed, index)
            methods = ''.join(f'    def test_m{number}(self): pass\n' for number in range(rng.randint(1, 3)))
            (rng.choice(folders) / (stem + '.py')).write_text('import unittest\nclass C(unittest.TestCase):\n' + methods)
        return root

    def test_shards_load_what_unittest_discover_loads(self):
        """T2: on generated trees (matching and non-matching names, non-identifier stems, nested packages, folders
        without __init__.py) whose test files have distinct names, the test IDs loaded over all shards, for
        every total, are exactly those of unittest.TestLoader().discover, each once."""
        loaded = 0
        for seed in range(CASES):
            with self.subTest(seed=seed):
                root = self.generated_tree(seed)
                expected = Counter(loaded_ids(unittest.TestLoader().discover(str(root))))
                files = test_shards.discover_test_files(root)
                if not expected:
                    self.assertEqual(files, [])
                    continue
                for total in range(1, min(len(files), 3) + 1):
                    ids = Counter()
                    for shard in range(1, total + 1):
                        ids.update(loaded_ids(test_shards.load_shard_suite(root, test_shards.select_shard_files(files, shard, total))))
                    self.assertEqual(ids, expected)
                loaded += sum(expected.values())
        self.assertGreater(loaded, CASES)

    def test_counterexample_same_file_name_in_a_subpackage_is_loaded_twice(self):
        """T3: T2 without the distinct-names condition. Input: test_same.py at the top and nested_pkg/test_same.py
        with nested_pkg/__init__.py. Observed: with one shard nested_pkg.test_same.C.test_nested is loaded twice; with two shards
        it runs in both. Expected: each test once. Cause: a shard loads a file by discovering its folder with
        the file name as the pattern, which also matches in subpackages. Not reachable today: tests/ has no
        subpackage."""
        root = self.tmp / 'same'
        (root / 'nested_pkg').mkdir(parents=True)
        (root / 'nested_pkg/__init__.py').write_text('')
        for folder, method in ((root, 'test_top'), (root / 'nested_pkg', 'test_nested')):
            (folder / 'test_same.py').write_text(f'import unittest\nclass C(unittest.TestCase):\n    def {method}(self): pass\n')
        files = test_shards.discover_test_files(root)
        loaded = loaded_ids(test_shards.load_shard_suite(root, test_shards.select_shard_files(files, 1, 1)))
        self.assertEqual(Counter(loaded), Counter(loaded_ids(unittest.TestLoader().discover(str(root)))))


# ---------------------------------------------------------------------------------------------------------------
# Release ZIP: tools/release_archive.py.

class ArchiveInvariants(Isolated):
    def repository(self, version='1.2.3', files=None):
        repo = self.tmp / 'release'
        (repo / '.codex-plugin').mkdir(parents=True)
        files = {'plugin.json': (json.dumps({'name': 'figma-flow', 'version': version}).encode(), False), **(files or {})}
        files['.codex-plugin/plugin.json'] = files['plugin.json']
        for name, (data, executable) in files.items():
            path = repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            path.chmod(0o755 if executable else 0o644)
        self.git(repo, 'init', '-q', '-b', 'main')
        self.git(repo, 'add', '-A')
        self.git(repo, 'commit', '-q', '-m', 'release')
        return repo, files

    def build(self, repo, name, **env):
        target = self.tmp / name
        with patch.dict(os.environ, env):
            report = release_archive.run(SimpleNamespace(repo=repo, ref='HEAD', archive=target, verify_lineage=False))
        self.assertEqual(report['status'], 'passed')
        return target.read_bytes()

    def members(self, data, name='inspect.zip'):
        path = self.tmp / name
        path.write_bytes(data)
        with ZipFile(path) as archive:
            return {entry.filename.removeprefix(release_archive.PREFIX): (archive.read(entry), bool(entry.external_attr >> 16 & 0o100))
                    for entry in archive.infolist() if not entry.is_dir()}

    def test_archive_is_a_function_of_the_commit_and_holds_exactly_its_files(self):
        """A1: for a commit of 200 generated files (text with LF or CRLF, binary, empty, executable, dotfiles,
        nested folders), the ZIP holds exactly the committed files under the plugin prefix with their bytes and
        executable bit, and is byte-identical when rebuilt from a dirty work tree with untracked and ignored
        files, under another time zone, and from a fresh clone. Another commit gives other bytes."""
        rng = random.Random(1)
        files = {'.gitignore': (b'ignored/\n*.local\n', False)}
        for index in range(CASES):
            folder = rng.choice(('', 'tools/', 'docs/guide/', 'a/b/c/', '.hidden/', 'with space/'))
            kind = rng.randrange(4)
            data = (b'' if kind == 0 else rng.randbytes(rng.randint(1, 400)) if kind == 1 else
                    (rng.choice(('\n', '\r\n')).join(rng.choice(WORDS) for _ in range(rng.randint(1, 30))) + '\n').encode())
            files[f'{folder}{rng.choice(("", "."))}file{index}{rng.choice(EXTENSIONS)}'] = (data, rng.random() < 0.2)
        repo, files = self.repository(files=files)
        first = self.build(repo, 'first.zip')
        self.assertEqual(self.members(first), files)
        (repo / 'untracked.txt').write_text('untracked\n')
        (repo / 'ignored').mkdir()
        (repo / 'ignored/secret.txt').write_text('ignored\n')
        (repo / 'cache.local').write_text('ignored\n')
        (repo / 'plugin.json').write_text('{"dirty": true}')
        self.assertEqual(self.build(repo, 'dirty.zip', TZ='Asia/Tokyo'), first)
        clone = self.tmp / 'clone'
        self.git(self.tmp, 'clone', '-q', str(repo), str(clone))
        self.assertEqual(self.build(clone, 'clone.zip'), first)
        self.git(repo, 'checkout', '-q', '--', 'plugin.json')
        (repo / 'tools/extra.txt').write_text('one more byte\n')
        self.git(repo, 'add', 'tools/extra.txt')
        self.git(repo, 'commit', '-q', '-m', 'next')
        self.assertNotEqual(self.build(repo, 'next.zip'), first)  # negative control

    def test_counterexample_line_ending_setting_changes_the_archive(self):
        """A2: the ZIP bytes depend on the commit only. Input: a commit with notes.txt holding "one" and a line
        feed, built once as is and once with core.autocrlf=true in the builder's own Git settings (the default
        of Git for Windows). Observed: the second ZIP holds a carriage return before the line feed, so its
        digest differs and its files no longer equal the committed blobs. Expected: identical ZIPs. Reachable
        when a release is packaged on Windows."""
        repo, _ = self.repository(files={'notes.txt': (b'one\n', False)})
        settings = self.tmp / 'gitconfig'
        settings.write_text('[core]\n\tautocrlf = true\n')
        self.assertEqual(self.build(repo, 'converted.zip', GIT_CONFIG_GLOBAL=str(settings)), self.build(repo, 'plain.zip'))

    def test_counterexample_local_attributes_drop_a_committed_file(self):
        """A3: the ZIP holds every committed file. Input: the builder's uncommitted .git/info/attributes marks
        notes.txt export-ignore. Observed: status passed and a ZIP without notes.txt. Expected: the file is
        packaged, or the build is blocked. Cause: git archive honours local attributes and nothing compares the
        archive with the commit's tree. Needs a local attributes file; never part of the commit under review."""
        repo, files = self.repository(files={'notes.txt': (b'one\n', False)})
        (repo / '.git/info').mkdir(exist_ok=True)
        (repo / '.git/info/attributes').write_text('notes.txt export-ignore\n')
        self.assertEqual(set(self.members(self.build(repo, 'local.zip'))), set(files))

    def test_counterexample_packaged_prerelease_version_cannot_start(self):
        """A4: a package release_archive accepts is one plugin_startup can identify. Input: both manifests declare
        version 1.2.3-rc.1. Observed: the archive is built with status passed, and plugin_startup's
        package_identity on its contents raises package-identity-mismatch (the installed copy fails the same
        way while importing its startup tool). Expected: one rule for the version in both tools. Only matters
        when a prerelease ZIP is cut."""
        repo, _ = self.repository(version='1.2.3-rc.1')
        try:
            packaged = self.members(self.build(repo, 'prerelease.zip'))
        except ValueError:
            return  # refusing to package it keeps the invariant too
        tree = self.tmp / 'unpacked'
        for name, (data, _) in packaged.items():
            (tree / name).parent.mkdir(parents=True, exist_ok=True)
            (tree / name).write_bytes(data)
        self.assertEqual(startup.package_identity(tree), ('figma-flow', '1.2.3-rc.1'))


# ---------------------------------------------------------------------------------------------------------------
# CI rendering: tools/delivery_config.py.

def unpinned_actions(workflow):
    """Every `uses:` reference that is neither a local path nor pinned to a full commit id."""
    references = re.findall(r'^\s*(?:-\s+)?uses:\s*(\S+)', workflow, re.M)
    return [reference for reference in references
            if not reference.startswith('./') and not re.fullmatch(r'[\w.-]+/[\w./-]+@[0-9a-f]{40}', reference)]


class DeliveryInvariants(Isolated):
    def test_every_action_in_the_rendered_workflows_is_pinned_to_a_commit(self):
        """D1: every `uses:` reference in every workflow rendered from library/delivery is pinned to a 40-digit
        commit id, and there is at least one per workflow."""
        rendered = delivery_config.templates(ROOT)
        self.assertGreaterEqual(len(rendered), 3)
        for path, content in rendered.items():
            with self.subTest(workflow=str(path)):
                self.assertEqual(unpinned_actions(content), [])
                self.assertIn('uses: ', content)
        # Negative control: the same check notices a tag, a branch and a short id.
        probe = 'steps:\n  - uses: actions/cache@v4\n  - name: x\n    uses: owner/tool@main\n  - uses: owner/tool@abc1234\n'
        self.assertEqual(len(unpinned_actions(probe)), 3)

    def test_counterexample_template_can_name_an_action_by_tag(self):
        """D2: delivery_config refuses to render a workflow with an action that is not pinned to a commit id.
        Input: this repository's delivery folder with one extra step, `uses: actions/cache@v4`, written directly
        in test.yml.in. Observed: templates() renders it and check() accepts the written file. Expected:
        ValueError, as for a short id in the actions table. Cause: only the table's values are validated, not
        the templates' literal text. Reachable by any template edit; D1 now catches it for the real templates."""
        graph = json.loads((ROOT / delivery_config.GRAPH).read_bytes())
        shutil.copytree(ROOT / 'library/delivery', self.tmp / 'library/delivery')
        for name in (graph['inputs']['typescript']['source'], graph['inputs']['appCi']['deploymentSource']):
            (self.tmp / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, self.tmp / name)
        template = self.tmp / 'library/delivery/test.yml.in'
        template.write_text(template.read_text(encoding='utf-8') + '      - uses: actions/cache@v4\n', encoding='utf-8')
        with self.assertRaises(ValueError):
            delivery_config.templates(self.tmp)


if __name__ == '__main__':
    unittest.main()
