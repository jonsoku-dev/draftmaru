"""Seeded properties of the startup decision in tools/plugin_startup.py.

`ensure`/`require` are driven by a deterministic fake host whose every answer
(inventory, release candidate, upstream proof, local clone state, upgrade and
native runtime) is drawn from a seed. The properties hold for every answer:

- --strict-source is never more permissive than the default for the same host.
- status/reason mapping: require reports one of four statuses, and each
  non-blocked status is backed by the codex and native facts it claims.
- check mode and forbidden Figma access never update or write.
- the same host gives the same decision, and a re-run after a successful
  update neither updates again nor reports anything but current or an exception.
"""
import copy
import os
from pathlib import Path
import random
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import plugin_startup as startup

SEEDS = range(2000)
CANONICAL = 'https://github.com/jonsoku-dev/figma-flow'
FORK = 'https://github.com/example-org/figma-flow'
PRIVATE = 'https://git.example.org/design/figma-flow.git'
REASONS = ['unknown-source', 'canonical-release-unavailable', 'no-stable-release',
           'offline-auth-or-host-unavailable', 'dirty-development-source', 'upstream-version-mismatch',
           'upstream-ancestry-unverified', 'installed-bytes-unverified']
STAGES = ['git-release-tags', 'git-release-fetch', 'git-catalog-fetch', 'git-ls-remote', 'catalog-read']
KINDS = ['command-failed', 'command-timeout', 'executable-missing', 'invalid-output']
RUNTIME = {'implementation': 'a' * 64, 'generation': 'b' * 32}
PERMISSIVE = {'blocked': 0, 'ready-unverified-source': 1, 'ready': 2, 'review-ready': 2}
# An update is not permission to work: require blocks until the updated package runs in a new session.
CODEX_PERMISSIVE = {'exception': 0, 'updated': 0, 'update-available': 0, 'source-unverified': 1, 'current': 2}


def failure(rng, reasons=REASONS):
    reason = rng.choice(reasons)
    diagnostic = {'stage': rng.choice(STAGES), 'kind': rng.choice(KINDS)} if rng.random() < 0.7 else None
    return reason, diagnostic


def world(seed):
    """Every host answer for one seed; `None` means the call succeeds."""
    rng = random.Random(seed)
    maybe = lambda chance, reasons=REASONS: failure(rng, reasons) if rng.random() < chance else None
    version = rng.choice(['1.0.0', '1.1.0'])
    authority = rng.choice([CANONICAL, FORK, PRIVATE])
    return {
        'inventory_error': maybe(0.05),
        'inventory': {'version': '1.0.0', 'installedPath': '/installed', 'authority': authority, 'enabled': rng.choice([True, True, True, None, False]),
                      'pin': '1.0.0' if rng.random() < 0.03 else None, 'shared': rng.random() < 0.08,
                      'source_type': rng.choice(['local', 'git', 'url'])},
        'installed_bytes': rng.choice([b'A', b'B']),
        'verify_installed_path_error': maybe(0.05),
        'candidate_error': maybe(0.3),
        'candidate': {'version': version, 'bytes': rng.choice([b'A', b'B']),
                      'authority': authority,
                      'snapshot_marked': rng.random() < 0.1, 'snapshot_proof': rng.random() < 0.1,
                      'canonical': rng.random() < 0.2, 'split_catalog': rng.random() < 0.1},
        'upstream_error': maybe(0.35),
        'upstream': {'status': 'aligned', 'version': version,
                     **({'provenanceMode': 'canonical-review'} if rng.random() < 0.3 else {})},
        'snapshot_install_error': maybe(0.1),
        'registered_target_error': maybe(0.1),
        'own_copy_error': maybe(0.1, ['installed-bytes-unverified']),
        'local_changes': rng.choice([[], [], ['uncommitted-or-untracked'], ['local-commits'], ['local-state-unreadable']]),
        'upgrade': rng.choice(['updated', 'updated', 'returned-exception', 'raise']),
        'native_error': maybe(0.15, ['active-or-uncertain-native-operation', 'native-inputs-unverified']),
        'native': {'status': rng.choice(['files-current', 'files-current', 'update-available', 'exception']),
                   'loaded': rng.choice(['current-self-reported', 'current-self-reported', 'unverified']),
                   'server_online': rng.choice([True, True, False]),
                   'runtime_version': rng.choice(['same', 'same', 'other', 'missing'])},
    }


class FakeHost:
    """A host whose answers come from `world`; upgrades change the installed copy like the real adapter."""

    def __init__(self, answers):
        self.w = copy.deepcopy(answers)
        self.calls = []
        self.recovery = None
        self.file_key = None

    def _raise(self, key):
        if self.w.get(key):
            reason, diagnostic = self.w[key]
            raise startup.ExceptionStatus(reason, diagnostic)

    def inventory(self):
        self.calls.append(('inventory',))
        self._raise('inventory_error')
        return dict(self.w['inventory'])

    def verify_installed_path(self, inventory):
        self.calls.append(('verify_installed_path',))
        self._raise('verify_installed_path_error')

    def candidate(self, source, inventory):
        self.calls.append(('candidate',))
        self._raise('candidate_error')
        return dict(self.w['candidate'])

    def verify_upstream(self, candidate):
        self.calls.append(('verify_upstream',))
        self._raise('upstream_error')
        return dict(self.w['upstream'])

    def verify_snapshot_install(self, path, candidate):
        self.calls.append(('verify_snapshot_install',))
        self._raise('snapshot_install_error')

    def verify_registered_target(self, candidate, inventory):
        self.calls.append(('verify_registered_target',))
        self._raise('registered_target_error')

    def verify_own_copy(self, inventory):
        self.calls.append(('verify_own_copy',))
        self._raise('own_copy_error')

    def local_changes(self, inventory, candidate):
        self.calls.append(('local_changes',))
        return list(self.w['local_changes'])

    def _upgrade(self, name, candidate, inventory):
        self.calls.append((name,))
        if self.w['upgrade'] == 'raise':
            raise startup.ExceptionStatus('update-failed-recovery-required')
        if self.w['upgrade'] == 'returned-exception':
            return {'status': 'exception', 'reason': 'update-failed'}
        self.w['inventory']['version'] = candidate['version']
        self.w['installed_bytes'] = candidate['bytes']
        return {'status': 'updated', 'version': candidate['version']}

    def upgrade(self, candidate, inventory):
        return self._upgrade('upgrade', candidate, inventory)

    def upgrade_shared(self, candidate, inventory):
        return self._upgrade('upgrade_shared', candidate, inventory)

    def upgrade_catalog_plugin(self, candidate, inventory):
        return self._upgrade('upgrade_catalog_plugin', candidate, inventory)

    def native(self, workspace_path, apply, scoped=True):
        self.calls.append(('native', bool(apply)))
        self._raise('native_error')
        native = self.w['native']
        if native['status'] == 'exception':
            return {'status': 'exception', 'reason': 'native-inputs-unverified', 'loaded': 'unverified'}
        runtime = {'same': {'version': self.w['inventory']['version'], **RUNTIME},
                   'other': {'version': '9.9.9', **RUNTIME}, 'missing': None}[native['runtime_version']]
        return {'status': native['status'], 'loaded': native['loaded'], 'server_online': native['server_online'],
                **({'runtime': runtime} if runtime else {})}

    def discard(self):
        self.calls.append(('discard',))

    def writes(self):
        return [call for call in self.calls if call[0].startswith('upgrade') or call == ('native', True)]


class StartupDecisionProperties(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        for name in ('FIGMA_FLOW_CANONICAL_CHECKOUT', 'FIGMA_FLOW_REVIEW_REVISION'):
            os.environ.pop(name, None)
        self.host = None
        bytes_patch = patch.object(startup, 'source_bytes', side_effect=lambda path: self.host.w['installed_bytes'])
        bytes_patch.start()
        self.addCleanup(bytes_patch.stop)

    def run_require(self, seed, **options):
        self.host = FakeHost(world(seed))
        return startup.require(self.host, **options), self.host

    def run_ensure(self, seed, host=None, **options):
        self.host = host or FakeHost(world(seed))
        return startup.ensure(self.host, **options), self.host

    def test_strict_source_is_never_more_permissive_than_the_default(self):
        for seed in SEEDS:
            for access in ('allowed', 'forbidden'):
                options = dict(figma_access=access, workspace_path=Path('/workspace'))
                default, _ = self.run_require(seed, **options)
                strict, _ = self.run_require(seed, strict_source=True, **options)
                with self.subTest(seed=seed, access=access, default=default['status'], strict=strict['status']):
                    self.assertLessEqual(PERMISSIVE[strict['status']], PERMISSIVE[default['status']])
                    self.assertNotEqual(strict['codex'].get('status'), 'source-unverified')
                    self.assertNotEqual(strict['status'], 'ready-unverified-source')
            for apply in (False, True):
                default, _ = self.run_ensure(seed, apply=apply)
                strict, _ = self.run_ensure(seed, apply=apply, strict_source=True)
                with self.subTest(seed=seed, apply=apply, default=default['codex'], strict=strict['codex']):
                    self.assertLessEqual(CODEX_PERMISSIVE[strict['codex']['status']],
                                         CODEX_PERMISSIVE[default['codex']['status']])
                    self.assertNotEqual(strict['codex']['status'], 'source-unverified')

    def test_each_require_status_is_backed_by_the_facts_it_claims(self):
        for seed in SEEDS:
            for strict_source in (False, True):
                result, host = self.run_require(seed, figma_access='allowed', workspace_path=Path('/workspace'),
                                                strict_source=strict_source)
                codex, native = result['codex'], result['native']
                with self.subTest(seed=seed, strict_source=strict_source, status=result['status'], codex=codex):
                    self.assertEqual(result['mode'], 'require')
                    self.assertIn(result['status'], PERMISSIVE)
                    self.assertIn(codex['status'], CODEX_PERMISSIVE)
                    if codex['status'] == 'exception':
                        self.assertIsInstance(codex.get('reason'), str)
                        self.assertTrue(codex['reason'])
                    if codex['status'] == 'source-unverified':
                        self.assertTrue(codex.get('reason') and codex.get('action'))
                    if codex['status'] == 'updated':
                        self.assertEqual((result['status'], result.get('reason')), ('blocked', 'restart-updated-package'))
                    if result['status'] != 'blocked':
                        self.assertIn(codex['status'], {'current', 'source-unverified'})
                        self.assertEqual((native['status'], native['loaded'], native['server_online']),
                                         ('files-current', 'current-self-reported', True))
                        self.assertEqual(native['runtime']['version'], codex['version'])
                    self.assertEqual(result['status'] == 'ready-unverified-source',
                                     result['status'] != 'blocked' and codex['status'] == 'source-unverified')
                    if result['status'] == 'review-ready':
                        self.assertEqual(codex['upstream'].get('provenanceMode'), 'canonical-review')
                    if any(call == ('native', True) for call in host.calls):
                        self.assertIn(codex['status'], {'current', 'updated', 'source-unverified'})

    def test_check_mode_and_forbidden_access_never_write(self):
        for seed in SEEDS:
            for strict_source in (False, True):
                checks = {
                    'check': dict(apply=False, figma_access='allowed', workspace_path=Path('/workspace')),
                    'forbidden-ensure': dict(apply=True, figma_access='forbidden', workspace_path=Path('/workspace')),
                }
                for name, options in checks.items():
                    result, host = self.run_ensure(seed, strict_source=strict_source, **options)
                    with self.subTest(seed=seed, mode=name, strict_source=strict_source):
                        if name == 'check':
                            self.assertFalse([c for c in host.calls if c[0].startswith('upgrade')])
                            self.assertNotEqual(result['codex']['status'], 'updated')
                        else:
                            self.assertFalse([c for c in host.calls if c[0] == 'native'])
                for options in (dict(figma_access='forbidden', workspace_path=Path('/workspace')),
                                dict(figma_access='allowed', workspace_path=None)):
                    result, host = self.run_require(seed, strict_source=strict_source, **options)
                    with self.subTest(seed=seed, require=options):
                        self.assertEqual(host.writes(), [])
                        self.assertEqual(result['status'], 'blocked')

    def test_same_host_gives_the_same_decision_and_an_update_is_not_repeated(self):
        for seed in SEEDS:
            for strict_source in (False, True):
                first, _ = self.run_ensure(seed, apply=False, strict_source=strict_source)
                again, _ = self.run_ensure(seed, apply=False, strict_source=strict_source)
                with self.subTest(seed=seed, strict_source=strict_source, step='check'):
                    self.assertEqual(first, again)
                updated, host = self.run_ensure(seed, apply=True, strict_source=strict_source)
                if updated['codex'].get('status') in {'current', 'source-unverified'}:
                    host.calls.clear()
                    again_apply, host = self.run_ensure(seed, host=host, apply=True, strict_source=strict_source)
                    with self.subTest(seed=seed, strict_source=strict_source, step='idempotent-apply'):
                        self.assertFalse([c for c in host.calls if c[0].startswith('upgrade')])
                        self.assertEqual(again_apply['codex'], updated['codex'])
                    continue
                if updated['codex'].get('status') != 'updated':
                    continue
                host.calls.clear()
                second, host = self.run_ensure(seed, host=host, apply=True, strict_source=strict_source)
                with self.subTest(seed=seed, strict_source=strict_source, step='rerun', second=second['codex']):
                    self.assertFalse([c for c in host.calls if c[0].startswith('upgrade')])
                    self.assertIn(second['codex']['status'], {'current', 'exception'})

    def test_the_generator_reaches_every_require_status(self):
        seen = set()
        for seed in SEEDS:
            for strict_source in (False, True):
                result, _ = self.run_require(seed, figma_access='allowed', workspace_path=Path('/workspace'),
                                             strict_source=strict_source)
                seen.add((result['status'], result['codex']['status']))
        statuses = {status for status, _ in seen}
        self.assertEqual(statuses, set(PERMISSIVE), seen)
        self.assertLessEqual({'current', 'source-unverified', 'updated', 'exception'}, {codex for _, codex in seen})


if __name__ == '__main__':
    unittest.main()
