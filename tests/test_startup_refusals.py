"""What the startup check refuses, and what it tells the user, when a host answer, a file or a package is not as expected."""
import concurrent.futures
import contextlib
import errno
import io
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

from tests.test_plugin_startup import package, startup, workspace
import figma_control

MARKET, NAME = 'company-private', startup.NAME
ORIGIN = 'https://company.example/private/plugin'
SHA = 'a' * 40


def done(args, value=b'', code=0, stderr=b''):
    return subprocess.CompletedProcess(args, code, value if isinstance(value, bytes) else json.dumps(value).encode(), stderr)


class Fixture(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.home = self.root / 'codex-home'
        self.home.mkdir()
        self.enterContext(patch.dict(os.environ, {
            'CODEX_HOME': str(self.home), 'XDG_STATE_HOME': str(self.root / 'state'), 'HOME': str(self.root),
            'CODEX_THREAD_ID': '12345678-abcd-4abc-9abc-123456789abc'}))
        self.market = package(self.root / 'market')
        self.installed = package(self.home / 'plugins/cache' / MARKET / NAME / '1.0.0')
        self.calls = []
        self.source = {'sourceType': 'local', 'source': str(self.market)}
        self.rows = [{'pluginId': f'{NAME}@{MARKET}', 'name': NAME, 'marketplaceName': MARKET, 'version': '1.0.0',
                      'installed': True, 'enabled': True}]
        self.markets = [{'name': MARKET, 'root': str(self.market), 'marketplaceSource': self.source}]
        # The fake release repository: what each Git command answers.
        self.release = package(self.root / 'release', '1.1.0')
        self.answers = {'ls-remote': f'{SHA}\trefs/tags/v1.1.0\n'.encode(), 'rev-parse': SHA.encode(), 'config': ORIGIN.encode(),
                        'status': b'', 'ls-tree': b''}

    def run_host(self, args, **options):
        """A host that has ``codex`` and ``git``; an answer that is an exception is raised, a number is a failing exit."""
        self.calls.append(args)
        if args[0] == 'git' and options.get('cwd') and (Path(options['cwd']) / '.git/HEAD').is_file():
            return subprocess.run(args, **options)
        if args[0] == 'codex':
            args = [arg for arg in args if arg not in ('-c', 'features.remote_plugin=false')]
            if args[1:3] == ['plugin', 'list']:
                return done(args, {'installed': self.rows})
            if args[1:4] == ['plugin', 'marketplace', 'list']:
                return done(args, {'marketplaces': self.markets})
            return self.codex(args, options)
        name = next((word for word in args[1:] if word in ('remote', 'ls-remote', 'rev-parse', 'config', 'status', 'ls-tree', 'archive',
                                                           'cat-file', 'init', 'fetch', 'rev-list')))
        answer = self.answers.get(name, b'')
        if callable(answer):
            answer = answer(args)
        if name == 'archive' and not answer:
            stream = io.BytesIO()
            with tarfile.open(fileobj=stream, mode='w') as archive:
                archive.add(self.release, arcname='.')
            answer = stream.getvalue()
        return done(args, b'', answer, b'fatal: refused') if isinstance(answer, int) else done(args, answer)

    def codex(self, args, options):
        raise AssertionError(f'The host was changed: {args}')

    def make_clone(self):
        """Turn the marketplace folder into what Codex keeps of a Git marketplace: a clone that names its source as origin."""
        for args in (['init', '-q'], ['remote', 'add', 'origin', ORIGIN], ['add', '-A'], ['commit', '-qm', 'v1.0.0']):
            subprocess.run(['git', '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid', '-c', 'commit.gpgsign=false', *args],
                           cwd=self.market, check=True, capture_output=True)

    def host(self, **options):
        host = startup.HostAdapter(runner=self.run_host, installed_root=self.installed, **options)
        self.addCleanup(host.discard)
        return host

    @contextlib.contextmanager
    def refused(self, reason, **diagnostic):
        with self.assertRaises(startup.ExceptionStatus) as raised:
            yield raised
        self.assertEqual(str(raised.exception), reason)
        for key, value in diagnostic.items():
            self.assertEqual(raised.exception.diagnostic[key], value)

    def catalog(self, folder, **change):
        path = folder / startup.CATALOG
        value = json.loads(path.read_text())
        value.update(change)
        path.write_text(json.dumps(value))

    def record(self, path, **value):
        workspace.atomic(path, workspace.encode(value))


class HostCommands(Fixture):
    def test_every_command_failure_has_its_own_kind(self):
        def answer(value):
            def runner(args, **_):
                if isinstance(value, Exception):
                    raise value
                return value
            return startup.HostAdapter(runner=runner, installed_root=self.installed)
        gone = self.root / 'gone'
        with self.refused('offline-auth-or-host-unavailable', kind='working-directory-missing', stage='git-local-status'):
            answer(FileNotFoundError(2, 'No such file', str(gone))).git('status', stage='git-local-status', cwd=gone)
        with self.refused('offline-auth-or-host-unavailable', kind='command-unavailable'):
            answer(PermissionError(13, 'denied')).command(['codex'])
        for stderr, words in ((b'Error: Not logged in', 'Sign in'), (b'unexpected', 'inspect configured marketplaces')):
            with self.refused('offline-auth-or-host-unavailable', exit_code=1) as raised:
                answer(done([], code=1, stderr=stderr)).command(['codex'], stage='codex-plugin-add')
            self.assertIn(words, raised.exception.diagnostic['action'])
        for reply in (b'[]', b'not json', b'\xff'):
            with self.subTest(reply), self.refused('unsupported-host-response'):
                answer(done([], reply)).command(['codex'])

    def test_unreadable_codex_config(self):
        (self.home / 'config.toml').write_text('[broken')
        with self.refused('unsupported-host-response'):
            self.host().inventory()


class Inventory(Fixture):
    def broken_lists(self):
        """Both whole-host lists fail, so each marketplace is asked on its own."""
        def run(args, **options):
            if args[0] == 'codex' and '--marketplace' not in args:
                return done(args, code=1, stderr=b'failed to load marketplace')
            return self.run_host(args, **options)
        host = self.host()
        host.runner = run
        return host

    def test_registration_that_does_not_name_one_package(self):
        for change, reason in (
                (lambda: self.rows[0].update(pluginId='other@' + MARKET), 'ambiguous-installed-package'),
                (lambda: self.rows[0].update(marketplaceName='../up'), 'ambiguous-installed-package'),
                (lambda: self.rows[0].update(version='2.0.0'), 'installed-version-unverified'),
                (lambda: self.rows.clear(), 'ambiguous-installed-package'),
                (lambda: self.markets.clear(), 'unknown-source'),
                (lambda: self.catalog(self.market, name='other'), 'unknown-source'),
                (lambda: self.catalog(self.market, plugins=[]), 'unknown-source')):
            rows, markets, catalog = json.loads(json.dumps(self.rows)), list(self.markets), (self.market / startup.CATALOG).read_bytes()
            change()
            with self.subTest(reason), self.refused(reason):
                self.host().inventory()
            self.rows[:], self.markets[:] = rows, markets
            (self.market / startup.CATALOG).write_bytes(catalog)
        self.assertEqual(self.host().inventory()['marketplace'], MARKET)

    def test_config_entry_with_an_unsafe_marketplace_name(self):
        (self.home / 'plugins/cache/bad name' / NAME).mkdir(parents=True)
        (self.home / 'config.toml').write_text(f'[plugins."{NAME}@bad name"]\nenabled = true\n')
        with self.refused('ambiguous-installed-package'):
            self.host().inventory()
        with self.refused('ambiguous-installed-package'):
            self.broken_lists().inventory()

    def test_scoped_listing_skips_folders_that_cannot_hold_this_package(self):
        (self.home / 'plugins/cache/not a market').mkdir()
        self.rows[0]['marketplaceSource'] = self.source
        found = self.broken_lists().inventory()
        self.assertEqual((found['marketplace'], found['marketplace_root']), (MARKET, str(self.market)))
        self.assertFalse(any('not a market' in call for call in self.calls))

    def test_scoped_listing_needs_its_own_readable_cache_folder(self):
        moved = self.home / 'plugins/cache' / MARKET / 'other-plugin/1.0.0'
        shutil.copytree(self.installed, moved)
        host = self.broken_lists()
        host.installed_root = moved
        with self.refused('offline-auth-or-host-unavailable', stage='codex-plugin-list'):
            host.inventory()
        with patch.object(Path, 'iterdir', side_effect=PermissionError), self.refused('unsupported-host-response'):
            self.broken_lists().inventory()

    def test_unreadable_cache_counts_as_a_copy(self):
        host = self.host()
        folder = self.root / 'file'
        folder.write_text('')
        self.assertTrue(host.cached_copy(folder))  # NotADirectoryError: nothing proves that the copy is gone
        self.assertFalse(host.cached_copy(self.root / 'empty'))

    def test_git_marketplace_snapshot_must_be_a_clone_of_its_source(self):
        self.rows[0]['marketplaceSource'] = {'sourceType': 'git', 'source': ORIGIN}
        self.answers['rev-parse'] = 128
        with self.refused('unknown-source', stage='codex-marketplace-root'):
            self.broken_lists().inventory()

    def test_release_receipt_gives_the_origin_only_when_it_fits(self):
        receipt = self.market / '.draftmaru-source.json'
        good = dict(schema='draftmaru-startup-source-v1', authority=ORIGIN + '.git', tag='v1.0.0', sha=SHA)
        self.record(receipt, **good)
        found = self.host().inventory()
        self.assertEqual((found['authority'], found['release_provenance']), (ORIGIN, True))
        for change in (dict(schema='other'), dict(extra=1), dict(tag='v2.0.0'), dict(tag=1), dict(sha='short'), dict(authority='file:///x')):
            self.record(receipt, **{**good, **change})
            with self.subTest(change), self.refused('unknown-source'):
                self.host().inventory()

    def test_recovery_record_must_match_the_restored_bytes(self):
        self.record(self.root / 'recovery.json', schema='draftmaru-startup-recovery-v1', name=NAME, version='1.0.0', marketplace=MARKET,
                    source_type='local', recovery_source=str(self.market), authority=ORIGIN,
                    source_sha256=workspace.digest(workspace.encode(startup.source_bytes(self.market))))
        self.assertEqual(self.host().inventory()['authority'], ORIGIN)
        (self.market / 'runtime.py').write_text('changed later')
        with self.refused('unknown-source'):
            self.host().inventory()

    def test_local_clone_without_a_usable_origin_stays_unverified(self):
        (self.market / '.git').mkdir()
        for answer, origin in ((ORIGIN.encode(), ORIGIN), (1, None), (b'file:///private/clone', None)):
            self.answers['config'] = answer
            with self.subTest(origin):
                self.assertEqual(self.host().inventory()['authority'], origin)

    def test_development_checkout_is_not_an_install(self):
        self.installed = package(self.root / 'checkout')
        (self.installed / '.git').mkdir()
        with self.refused('development-checkout'):
            self.host().inventory()

    def test_unreadable_update_record_keeps_the_users_ref(self):
        config = {'marketplaces': {MARKET: {'ref': 'v1.0.0'}}}
        record = self.root / 'state' / NAME / 'plugin-updates/recovery-1/recovery.json'
        record.parent.mkdir(parents=True)
        record.write_text('{}')
        host = self.host()
        self.assertEqual(host.user_ref(MARKET, ORIGIN, config), 'v1.0.0')
        self.record(record, marketplace=MARKET, authority=ORIGIN, candidate_source=str(self.market))
        self.assertIsNone(host.user_ref(MARKET, ORIGIN, config))

    def test_installed_path(self):
        host = self.host()
        row = {'marketplace': MARKET, 'version': '1.0.0'}
        host.verify_installed_path(row)
        host.verify_installed_path({**row, 'host_installed_path': str(self.installed)})
        for change in ({'host_installed_path': 'relative'}, {'host_installed_path': 1}, {'host_installed_path': str(self.market)},
                       {'version': '2.0.0'}):
            with self.subTest(change), self.refused('installed-path-unverified'):
                host.verify_installed_path({**row, **change})
        with patch.dict(os.environ, CODEX_HOME='relative'), self.refused('installed-path-unverified'):
            host.verify_installed_path(row)
        (self.home / 'plugins/cache' / MARKET).rename(self.root / 'elsewhere')
        (self.home / 'plugins/cache' / MARKET).symlink_to(self.root / 'elsewhere')
        with self.refused('installed-path-unverified'):
            host.verify_installed_path(row)


class OrganizationCatalog(Fixture):
    """A catalog that names the package in another repository is read again from its own Git source."""

    def setUp(self):
        super().setUp()
        self.entry = {'name': NAME, 'version': '1.1.0',
                      'source': {'source': 'git-subdir', 'url': ORIGIN, 'path': 'plugin', 'ref': 'v1.1.0', 'sha': SHA}}
        self.remote = {'name': MARKET, 'plugins': [self.entry]}
        self.answers['cat-file'] = lambda args: (str(len(json.dumps(self.remote))).encode() if '-s' in args
                                                 else json.dumps(self.remote).encode())
        self.registered = {'marketplace': MARKET, 'marketplace_root': str(self.market), 'registered_source': ORIGIN,
                           'source_type': 'git', 'catalog_entry': self.entry, 'package_source': self.entry['source'],
                           'version': '1.0.0', 'authority': ORIGIN, 'installedPath': str(self.installed)}

    def fetched(self):
        return next(call for call in self.calls if 'fetch' in call)[-1]

    def test_catalog_and_configured_ref(self):
        config = self.home / 'config.toml'
        for text, ref in ((None, 'HEAD'), ('', 'HEAD'), (f'source_type = "git"\nsource = "{ORIGIN}.git"\nref = "stable"', 'stable')):
            if text is not None:
                config.write_text(f'[marketplaces.{MARKET}]\n{text}\n' if text else '')
            self.calls.clear()
            with self.subTest(text):
                self.assertEqual(self.host().verified_catalog_entry(self.registered), self.entry)
                self.assertEqual(self.fetched(), ref)
        with self.refused('registered-catalog-unverified'):
            self.host().verified_catalog_entry({**self.registered, 'marketplace_ref': 'other'})
        for text in ('source_type = "local"', 'source_type = "git"\nsource = "https://elsewhere.example/x"'):
            config.write_text(f'[marketplaces.{MARKET}]\n{text}\n')
            with self.subTest(text), self.refused('registered-catalog-unverified'):
                self.host().verified_catalog_entry(self.registered)

    def test_catalog_refusals(self):
        for change in ({'source_type': 'npm'}, {'marketplace_ref': '--upload-pack=x'}, {'marketplace_ref': 1},
                       {'source_type': 'local', 'registered_source': str(self.root)}):
            with self.subTest(change), self.refused('registered-catalog-unverified'):
                self.host().verified_catalog_entry({**self.registered, **change})
        self.assertFalse(any('fetch' in call for call in self.calls))
        for change in ({'name': 'other'}, {'plugins': []}, {'plugins': [dict(self.entry, version='1.2.0')]}, {'note': 'x' * startup.CATALOG_BYTES}):
            before = dict(self.remote)
            self.remote.update(change)
            with self.subTest(list(change)), self.refused('registered-catalog-unverified'):
                self.host().verified_catalog_entry(self.registered)
            self.remote.clear()
            self.remote.update(before)

    def test_package_folder_named_by_a_catalog(self):
        host = self.host()
        self.assertEqual(host.catalog_subpath(self.entry['source']), Path('plugin'))
        self.assertEqual(host.catalog_subpath({'source': 'url', 'url': ORIGIN}), Path('.'))
        for change in ({'path': None}, {'path': 'a\\b'}, {'path': '.'}, {'path': '/etc'}, {'path': '../x'}, {'path': 'a/.git'}, {'token': 'x'}):
            with self.subTest(change), self.refused('unsupported-catalog-source'):
                host.catalog_subpath({**self.entry['source'], **change})

    def test_release_of_a_split_package(self):
        subdir = self.root / 'repository/plugin'
        shutil.copytree(self.release, subdir)
        self.release = subdir.parent
        with patch.object(startup.fork_release_policy, 'snapshot_marker', return_value=False):
            candidate = self.host().candidate(None, self.registered)
            self.assertEqual((candidate['version'], candidate['package_path'], candidate['git_source']), ('1.1.0', 'plugin', False))
            package(subdir, '1.0.9')
            with self.refused('release-manifest-mismatch'):
                self.host().candidate(None, self.registered)

    def test_own_copy_of_a_moving_reference_is_unknown(self):
        host = self.host()
        self.assertIsNone(host.own_copy({**self.registered, 'package_source': {'source': 'url', 'url': ORIGIN, 'ref': 'main'}}))
        self.assertEqual(self.calls, [])


class Release(Fixture):
    def setUp(self):
        super().setUp()
        self.inventory = {'marketplace': MARKET, 'marketplace_root': str(self.market), 'registered_source': str(self.market),
                          'source_type': 'local', 'package_source': {'source': 'local', 'path': './'}, 'version': '1.0.0',
                          'authority': ORIGIN, 'installedPath': str(self.installed), 'shared': False}

    def candidate(self, **change):
        return self.host().candidate(None, {**self.inventory, **change})

    def test_release_must_offer_the_registered_package(self):
        self.assertEqual(self.candidate()['version'], '1.1.0')
        entry = {'name': NAME, 'source': {'source': 'local', 'path': './'}}
        for change, inventory, reason in (
                (dict(name='other'), {}, 'release-marketplace-mismatch'), (dict(plugins=[]), {}, 'release-marketplace-mismatch'),
                (dict(plugins=[dict(entry, source='./')]), {}, 'release-marketplace-mismatch'),
                (dict(plugins=[dict(entry, source={'source': 'local', 'path': '../x'})]), {}, 'release-marketplace-mismatch'),
                (dict(plugins=[entry, {'name': 'second'}]), {}, 'release-marketplace-mismatch'),
                ({}, dict(shared=True, package_source={'source': 'local', 'path': './plugins/x'}), 'release-marketplace-mismatch')):
            before = (self.release / startup.CATALOG).read_bytes()
            self.catalog(self.release, **change)
            with self.subTest(change=change, inventory=inventory), self.refused(reason):
                self.candidate(**inventory)
            (self.release / startup.CATALOG).write_bytes(before)
        package(self.release, '1.2.0')
        with self.refused('release-manifest-mismatch'):
            self.candidate()
        self.answers['rev-parse'] = b'b' * 40
        with self.refused('release-changed-during-check'):
            self.candidate()

    def test_archive_with_a_link_is_not_unpacked(self):
        (self.release / 'link').symlink_to('/etc/hosts')
        with self.refused('unsafe-source'):
            self.candidate()

    def test_development_source_of_another_repository(self):
        self.answers['config'] = b'https://elsewhere.example/x'
        with self.refused('source-authority-mismatch'):
            self.host().candidate(self.market, self.inventory)
        with self.refused('source-authority-mismatch'):
            self.host(authority_url='https://token:secret@host.example/x').candidate(None, self.inventory)

    def test_organization_snapshot_needs_its_own_git_checkout(self):
        self.answers['ls-tree'] = b'100644 blob ' + SHA.encode() + b'\tmarker'
        with self.refused('snapshot-organization-unverified'):
            self.candidate()
        (self.market / '.git').mkdir()
        found = self.candidate()
        self.assertEqual((found['snapshot_marked'], found['registered_git_root']), (True, self.market))
        self.assertEqual(json.loads(found['source_receipt'])['tag'], 'v1.1.0')
        (self.release / '.draftmaru-source.json').write_text('{}')
        with self.refused('snapshot-source-receipt-conflict'):
            self.candidate()

    def test_local_changes_in_a_clone(self):
        host = self.host()
        self.assertEqual(host.local_changes(self.inventory, {}), [])
        (self.market / '.git').mkdir()
        for answers, expected in (({'status': b' M a'}, ['uncommitted-or-untracked']), ({'status': 128}, ['local-state-unreadable']),
                                  ({'rev-list': b'2'}, ['local-commits']), ({'rev-list': b'0'}, [])):
            with self.subTest(answers), patch.dict(self.answers, answers):
                self.assertEqual(host.local_changes(self.inventory, {'release_commits': []}), expected)
        self.assertEqual(host.local_changes(self.inventory, {'release_commits': [SHA]}), [])

    def test_registered_target_must_hold_the_release(self):
        host = self.host()
        entry = {'name': NAME, 'source': {'source': 'local', 'path': './'}}
        good = {'marketplace_entry': entry, 'bytes': startup.source_bytes(self.market)}
        host.verify_registered_target(good, self.inventory)
        for change, inventory, words in (({'bytes': {}}, {}, 'registered local'), ({'bytes': {}}, {'source_type': 'git'}, 'marketplace upgrade')):
            with self.refused('registered-marketplace-target-stale') as raised:
                host.verify_registered_target({**good, **change}, {**self.inventory, **inventory})
            self.assertIn(words, raised.exception.diagnostic['action'])
        with self.refused('registered-marketplace-target-stale'):
            host.verify_registered_target({**good, 'split_catalog': True, 'marketplace_entry': {'name': NAME}}, self.inventory)


class SnapshotRepository(Fixture):
    """An organization snapshot may keep .git only when it is the exact registered commit."""

    def setUp(self):
        super().setUp()
        self.git = self.market / '.git'
        self.candidate = {'git_source': True, 'sha': SHA, 'registered_git_root': self.market, 'source_receipt': b'{}',
                          'snapshot_evidence': {}, 'snapshot_proof': {'organization': ORIGIN, 'version': '1.0.0', 'commit': SHA, 'tag': 'v1.0.0'}}
        self.fields = [str(self.git), str(self.market), str(self.git), SHA]
        self.answers['rev-parse'] = lambda _: '\n'.join(self.fields).encode()
        self.enterContext(patch.object(startup.fork_release_policy, 'organization_identity', lambda value: value))

    def check(self):
        return self.host().snapshot_git_metadata(self.market, self.candidate)

    def test_clone(self):
        self.assertFalse(self.check())
        self.git.mkdir()
        self.assertTrue(self.check())
        for index, value in ((1, str(self.root)), (3, 'b' * 40), (0, str(self.root / 'other'))):
            before = self.fields[index]
            self.fields[index] = value
            with self.subTest(index), self.refused('installed-snapshot-repository-unverified'):
                self.check()
            self.fields[index] = before
        self.answers['config'] = b'https://elsewhere.example/x'
        with self.refused('installed-snapshot-repository-unverified'):
            self.check()
        self.git.rmdir()
        self.git.symlink_to(self.root)
        with self.refused('installed-snapshot-repository-unverified'):
            self.check()

    def test_worktree_pointer_and_back_link(self):
        common = self.root / 'main/.git'
        folder = common / 'worktrees/market'
        folder.mkdir(parents=True)
        self.fields[0], self.fields[2] = str(folder), str(common)
        self.git.write_text(f'gitdir: {folder}\n')
        (folder / 'gitdir').write_text(f'{self.git}\n')
        self.assertEqual(self.check(), f'gitdir: {folder}\n'.encode())
        for path, text in ((self.git, f'gitdir: {self.root}\n'), (folder / 'gitdir', f'{self.root}/.git\n')):
            before = path.read_text()
            path.write_text(text)
            with self.subTest(path.name), self.refused('installed-snapshot-repository-unverified'):
                self.check()
            path.write_text(before)

    def test_installed_bytes_must_repeat_the_proof(self):
        for proof, refused in ((self.candidate['snapshot_proof'], False), ({}, True)):
            with patch.object(startup.fork_release_policy, 'snapshot_proof', return_value=proof) as prove, \
                    (self.refused('installed-snapshot-unverified') if refused else contextlib.nullcontext()):
                self.host().verify_snapshot_install(self.market, self.candidate)
            self.assertEqual(prove.call_args.kwargs, {'source_receipt': b'{}', 'git_metadata': False})


class Updates(Fixture):
    """Every refusal happens before the host is asked to remove or add anything."""

    def setUp(self):
        super().setUp()
        self.inventory = {'marketplace': MARKET, 'marketplace_root': str(self.market), 'registered_source': str(self.market),
                          'source_type': 'local', 'package_source': {'source': 'local', 'path': './'}, 'version': '1.0.0',
                          'authority': ORIGIN, 'installedPath': str(self.installed), 'shared': False}
        self.offer = {'version': '1.1.0', 'tag': 'v1.1.0', 'authority': ORIGIN, 'path': str(self.release),
                      'bytes': startup.source_bytes(self.release)}

    def upgrade(self, offer=(), **change):
        return self.host().upgrade({**self.offer, **dict(offer)}, {**self.inventory, **change})

    def install(self, args, _):
        """A Codex that does what it is asked."""
        return done(args, {'pluginId': f'{NAME}@{MARKET}', 'name': NAME, 'marketplaceName': MARKET, 'version': '1.1.0',
                           'installedPath': str(self.release)})

    def test_refusals_before_any_change(self):
        for offer, change, reason in (
                ({}, {'shared': True}, 'shared-marketplace'), ({}, {'user_ref': 'v1.0.0'}, 'explicit-version-pin'),
                ({'snapshot_marked': True}, {}, 'snapshot-local-update-requires-registered-git'),
                ({'version': '9.0.0'}, {}, 'release-manifest-mismatch'), ({}, {'source_type': 'npm'}, 'source-recovery-unverified'),
                ({'bytes': {}}, {}, 'source-changed-before-update'), ({}, {'source_type': 'git'}, 'exact-git-recovery-unavailable')):
            with self.subTest(reason), self.refused(reason):
                self.upgrade(offer, **change)
        for folder in (self.market, self.installed):
            self.catalog(folder, name='renamed')
        with self.refused('source-recovery-unverified'):
            self.upgrade()
        for folder in (self.market, self.installed):
            self.catalog(folder, name=MARKET)
            (folder / 'compiler.key').write_text('')
        with self.refused('private-workspace-in-package'):
            self.upgrade()
        self.assertEqual([path.name for path in (self.root / 'state' / NAME / 'plugin-updates').iterdir()], ['.workspace.lock'])

    def test_git_marketplace_must_be_clean_and_from_the_same_origin(self):
        (self.market / '.git').mkdir()
        with patch.dict(self.answers, status=b' M runtime.py'), self.refused('source-recovery-unverified'):
            self.upgrade(source_type='git')
        with patch.dict(self.answers, config=b'https://elsewhere.example/x'), self.refused('source-authority-mismatch'):
            self.upgrade(source_type='git')

    def test_the_record_that_codex_adds_to_its_clone_is_not_a_change(self):
        self.make_clone()
        self.codex = self.install
        for folder in (self.market, self.installed):
            (folder / startup.HOST_RECORD).write_text('{"source_type":"git"}')
        self.assertEqual(self.upgrade(source_type='git')['status'], 'updated')
        for folder in (self.market, self.installed):
            (folder / 'mine.py').write_text('')
        with self.refused('source-recovery-unverified') as raised:
            self.upgrade(source_type='git')
        self.assertIn('quick_setup.py --update', raised.exception.diagnostic['action'])

    def test_a_url_rule_of_git_does_not_change_the_origin(self):
        """With insteadOf, Git may use SSH for an address that Codex and the clone hold as HTTPS."""
        self.make_clone()
        self.codex = self.install
        with patch.dict(os.environ, GIT_CONFIG_COUNT='1', GIT_CONFIG_KEY_0='url.git@company.example:.insteadOf',
                        GIT_CONFIG_VALUE_0='https://company.example/'):
            self.assertEqual(self.host().candidate(self.market, self.inventory)['version'], '1.1.0')
            self.assertEqual(self.upgrade(source_type='git')['status'], 'updated')
        # The other way round: the clone holds the SSH address, and a rule makes it the HTTPS address of the source.
        subprocess.run(['git', 'remote', 'set-url', 'origin', 'git@company.example:private/plugin'], cwd=self.market, check=True)
        with self.refused('source-authority-mismatch'):
            self.host().candidate(self.market, self.inventory)
        with patch.dict(os.environ, GIT_CONFIG_COUNT='1', GIT_CONFIG_KEY_0='url.https://company.example/.insteadOf',
                        GIT_CONFIG_VALUE_0='git@company.example:'):
            self.assertEqual(self.host().candidate(self.market, self.inventory)['version'], '1.1.0')

    def test_git_update_and_a_failed_recovery(self):
        """A source receipt gives the exact commit to go back to; when even that fails, the user gets both folders."""
        for folder in (self.market, self.installed):
            self.record(folder / '.draftmaru-source.json', schema='draftmaru-startup-source-v1', authority=ORIGIN, tag='v1.0.0', sha=SHA)
        changes = []

        def fail(args, _):
            changes.append(args[1:-1])
            return done(args, code=1)
        self.codex = fail
        host = self.host()
        with self.refused('update-failed-recovery-required', stage='codex-plugin-remove'):
            host.upgrade(self.offer, {**self.inventory, 'source_type': 'git'})
        self.assertEqual(host.recovery['original_ref'], SHA)
        self.assertEqual(changes, [['plugin', 'remove', f'{NAME}@{MARKET}'], ['plugin', 'marketplace', 'remove', MARKET],
                                   ['plugin', 'marketplace', 'add', host.recovery['recovery_source']]])
        for name in ('recovery_source', 'candidate_source'):
            self.assertTrue((Path(host.recovery[name]) / 'runtime.py').is_file())

    def kept_copies(self):
        return sorted(path.name for path in (self.root / 'state' / NAME / 'plugin-updates').glob('*-*'))

    def test_repeated_failed_updates_keep_only_the_copy_that_the_marketplace_uses(self):
        adds = []

        def codex(args, _):
            if args[1:4] == ['plugin', 'marketplace', 'add']:
                adds.append(args[4])
            if args[1:3] == ['plugin', 'add']:
                return done(args, {'pluginId': f'{NAME}@{MARKET}', 'installedPath': str(self.installed)}) if len(adds) % 2 == 0 else done(args, code=1)
            return done(args, {})
        self.codex = codex
        root = self.market
        for _ in range(3):
            host = self.host()
            with self.refused('update-failed-restored-original', stage='codex-plugin-add'):
                host.upgrade(self.offer, {**self.inventory, 'marketplace_root': str(root)})
            root = Path(adds[-1])
            self.assertEqual(host.recovery['recovery_source'], str(root))
            self.assertEqual(startup.source_bytes(root), startup.source_bytes(self.market))
            self.assertEqual(self.kept_copies(), [root.parent.name])

    def test_an_update_that_is_stopped_puts_the_removed_plugin_back(self):
        """Ctrl+C, a closed terminal and a timeout of the host come while the plugin is removed, and again during the restore."""
        for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            with self.subTest(number.name):
                changes = []

                def codex(args, _):
                    changes.append(args[1:-1])
                    if len(changes) >= 3:
                        os.kill(os.getpid(), number)
                    return done(args, {'pluginId': f'{NAME}@{MARKET}', 'installedPath': str(self.installed)})
                self.codex = codex
                host = self.host()
                host.inventory, host.candidate, host.verify_upstream = lambda: self.inventory, lambda *_: self.offer, lambda _: {}
                stopped = Mock(side_effect=KeyboardInterrupt('not handled'))
                before = signal.signal(number, stopped)
                try:
                    result = startup.ensure(host, strict_source=True)['codex']
                    self.assertIs(signal.getsignal(number), stopped)
                finally:
                    signal.signal(number, before)
                self.assertEqual((result['reason'], result['diagnostic']['kind']), ('update-failed-restored-original', 'interrupted'))
                self.assertIn('quick_setup.py --update', result['diagnostic']['action'])
                self.assertEqual(changes[3:], [['plugin', 'marketplace', 'remove', MARKET],
                                               ['plugin', 'marketplace', 'add', host.recovery['recovery_source']], ['plugin', 'add', f'{NAME}@{MARKET}']])

    def test_a_full_disk_leaves_no_copy_and_is_named(self):
        real = shutil.copytree

        def copytree(source, target, *args, **options):
            real(source, target, *args, **options)
            if Path(source) == self.release:
                raise shutil.Error([(str(source), str(target), str(OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))))])
        host = self.host()
        host.inventory = lambda: self.inventory
        host.candidate = lambda *_: self.offer
        host.verify_upstream = lambda _: {'status': 'aligned'}
        with patch.object(shutil, 'copytree', copytree):
            result = startup.ensure(host, strict_source=True)['codex']
        self.assertEqual(result['reason'], 'disk-full')
        self.assertIn('Free some space', result['diagnostic']['action'])
        self.assertEqual(self.kept_copies(), [])

    def test_a_catalog_update_that_changed_nothing_keeps_no_copy(self):
        self.codex = lambda args, _: done(args, code=1)
        host = self.host()
        host.inventory = lambda: {**self.inventory, 'enabled': True}
        host.verify_installed_path = host.verify_registered_target = lambda *_: None
        with self.refused('offline-auth-or-host-unavailable'):
            host.upgrade_catalog_plugin(self.offer, self.inventory)
        self.assertIsNone(host.recovery)
        self.assertEqual(self.kept_copies(), [])

    def test_a_second_check_waits_and_takes_what_the_first_one_installed(self):
        both, changes = threading.Barrier(2), []

        def codex(args, _):
            changes.append(args[1:3])
            if args[1:3] == ['plugin', 'remove']:
                with contextlib.suppress(threading.BrokenBarrierError):
                    both.wait(1)  # Without a lock, the second check is here too.
                shutil.rmtree(self.installed)
            if args[1:3] != ['plugin', 'add']:
                return done(args, {})
            folder = self.installed.with_name('1.1.0')
            shutil.copytree(self.release, folder)
            return done(args, {'pluginId': f'{NAME}@{MARKET}', 'name': NAME, 'marketplaceName': MARKET, 'version': '1.1.0', 'installedPath': str(folder)})
        self.codex = codex
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            results = [run.result() for run in [pool.submit(self.upgrade) for _ in range(2)]]
        self.assertEqual([(value['status'], value['installedPath']) for value in results], [('updated', str(self.installed.with_name('1.1.0')))] * 2)
        self.assertEqual(changes, [['plugin', 'remove'], ['plugin', 'marketplace'], ['plugin', 'marketplace'], ['plugin', 'add']])

    def test_recovery_that_restores_other_bytes_is_not_a_recovery(self):
        broken = package(self.root / 'broken')
        (broken / 'runtime.py').write_text('damaged')

        def answer(args, _):
            if args[1:3] == ['plugin', 'add']:
                return done(args, {'pluginId': f'{NAME}@{MARKET}', 'installedPath': str(broken)})
            return done(args, {})
        self.codex = answer
        with self.refused('update-failed-recovery-required'):
            self.upgrade()

        def missing(args, _):
            return done(args, {'pluginId': f'{NAME}@{MARKET}'} if args[1:3] == ['plugin', 'add'] else {})
        self.codex = missing
        with self.refused('update-failed-recovery-required'):
            self.upgrade()

    def test_kept_copy_must_equal_its_source(self):
        with self.refused('retained-source-unverified'):
            self.host().retain(self.market, 'recovery-', {})
        with patch.dict(os.environ, XDG_STATE_HOME='relative'), self.refused('private-state-unverified'):
            self.host().retain(self.market, 'recovery-', {})

    def test_reported_install_must_be_the_requested_package(self):
        good = {'pluginId': f'{NAME}@{MARKET}', 'name': NAME, 'marketplaceName': MARKET, 'version': '1.1.0', 'installedPath': str(self.release)}
        self.assertEqual(self.host().verify_install(good, self.offer, self.inventory), self.release)
        for change in ({'pluginId': 'x'}, {'version': '1.0.0'}, {'installedPath': None}):
            with self.subTest(change), self.refused('installed-package-unverified'):
                self.host().verify_install({**good, **change}, self.offer, self.inventory)

    def shared(self, **change):
        return self.host().upgrade_shared({**self.offer, 'descriptor_sha256': workspace.digest((self.release / startup.CATALOG).read_bytes())},
                                          {**self.inventory, 'source_type': 'git', 'shared': True, **change})

    def test_shared_marketplace_refusals(self):
        with self.refused('shared-marketplace-config-unverified'):
            self.shared()
        (self.home / 'config.toml').write_text(f'[marketplaces.{MARKET}]\nsource_type = "git"\nsource = "{ORIGIN}"\n')
        with self.refused('shared-marketplace-ref-or-source-unverified'):
            self.shared(marketplace_ref='v1.0.0')
        for source in ('./', {'source': 'url'}, {'source': 'local', 'path': '../x'}, {'source': 'local', 'path': ''}):
            with self.subTest(source), self.refused('release-marketplace-mismatch'):
                self.shared(package_source=source)

        reply = {}

        def refresh(args, options):
            self.assertIn('upgrade', args)
            stage = Path(options['env']['CODEX_HOME'])
            self.assertNotEqual(stage, self.home)
            return done(args, {'selectedMarketplaces': [MARKET], 'errors': [], 'upgradedRoots': [str(stage / 'x')], **reply})
        self.codex = refresh
        for change in ({'errors': ['offline']}, {'selectedMarketplaces': []}, {'upgradedRoots': []}, {'upgradedRoots': [str(self.root)]}):
            reply = change
            with self.subTest(change), self.refused('shared-marketplace-refresh-unverified'):
                self.shared()

    def test_catalog_update_stops_when_the_registration_moved(self):
        self.markets[0]['marketplaceSource'] = {'sourceType': 'git', 'source': 'https://elsewhere.example/x'}
        with self.refused('registered-marketplace-target-stale'):
            self.host().upgrade_catalog_plugin({**self.offer, 'marketplace_entry': {}}, {**self.inventory, 'source_type': 'git'})


class NativeWorkspace(Fixture):
    def setUp(self):
        super().setUp()
        self.space = self.root / 'workspace'
        manifest = self.root / 'manifest.json'
        manifest.write_text('{"id":"12345"}')
        workspace.init(self.space, manifest)
        self.real = startup.HostAdapter()

    def test_another_installed_package_checks_its_own_files(self):
        def run(args, **options):
            self.calls.append((args[1:], options['timeout']))
            return done(args, {'status': 'files-current'})
        host = startup.HostAdapter(runner=run, installed_root=self.installed)
        self.assertEqual(host.native(self.space, True), {'status': 'files-current'})
        host.native(self.space, False)
        script = ['-B', str(self.installed / 'tools/plugin_startup.py'), 'native', '--workspace', str(self.space), '--figma-access', 'allowed']
        self.assertEqual(self.calls, [(script, 1800), ([*script, '--read-only'], 1800)])

    def test_scope_and_request_refusals(self):
        self.real.file_key = '../bad'
        with self.refused('invalid-native-file-scope'):
            self.real.native(self.space, False)
        self.real.file_key = None
        requests = self.space / '.control/requests'
        requests.mkdir(parents=True, mode=0o700)
        requests.parent.chmod(0o700)
        self.record(requests / 'a.json', schema='other')
        with self.assertRaisesRegex(ValueError, 'Invalid private control request'):
            self.real.native(self.space, False)

    def test_review_covers_one_file(self):
        workspace.prepare(self.space, 'read', 'Read', 'discover', ['--file-key', 'fixturefile', '--page-id', '12:1'])
        self.real.review_file = workspace.digest(b'fixturefile')
        self.assertEqual(self.real.native(self.space, False)['status'], 'files-current')
        self.real.review_file = workspace.digest(b'otherfile')
        with self.refused('review-task-outside-approved-file'):
            self.real.native(self.space, False)
        # A direction review has no file until it runs.
        catalogue = workspace.current(self.space)
        for row in catalogue['tasks']:
            row['fileKey'] = None
        with patch.object(workspace, 'current', return_value=catalogue):
            self.assertEqual(self.real.native(self.space, False)['status'], 'files-current')

    def test_open_plugin_with_an_older_runtime(self):
        expected = workspace.current(self.space)['runtime']
        current = {**figma_control.readiness(), 'expected_native': expected, 'native_status': 'unverified'}
        for live, action in ((current, 'Reopen the SAME'), ({**current, 'version': '0.9'}, 'tools/quick_setup.py')):
            with self.subTest(action=action), patch.object(self.real, '_probe_live_runtime', return_value=live):
                result = self.real.native(self.space, False)
                self.assertEqual((result['loaded'], result['server_online'], result['server_version']), ('unverified', True, live['version']))
                self.assertIn(action, result['action'])


class Command(Fixture):
    """The command line, its messages and its exit codes."""

    def main(self, *args, adapter=None):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                patch.object(startup, 'HostAdapter', **({'return_value': adapter} if adapter else {'side_effect': AssertionError('No host')})):
            try:
                code = startup.main([str(arg) for arg in args])
            except SystemExit as stop:
                code = stop.code
        return code, out.getvalue(), err.getvalue()

    def test_only_a_bundled_tool_can_follow_require(self):
        for args, words in ((['check', '--', 'tools/graph.py'], 'Use require --'), (['require', '--'], 'Use require --'),
                            (['require', '--', '/bin/ls'], 'Choose a bundled tool'), (['require', '--', 'tools/../x.py'], 'Choose a bundled tool'),
                            (['require', '--', 'tests/test_graph.py'], 'Choose a bundled tool'), (['require', '--', 'tools/a.sh'], 'Choose a bundled tool'),
                            (['require', '--', 'tools/absent.py'], 'missing or has an unsafe path')):
            with self.subTest(args):
                code, _, error = self.main(*args)
                self.assertEqual(code, 2)
                self.assertIn(words, error)

    def ready(self, mode=None, status='current'):
        result = {'status': status, 'version': '1.0.0', 'reason': 'x'}
        native = {'status': 'files-current', 'loaded': 'current-self-reported', 'server_online': True,
                  'runtime': {'version': '1.0.0', 'implementation': 'a' * 64, 'generation': 'b' * 32}}
        return patch.object(startup, 'require', return_value={
            'status': 'review-ready' if mode else 'ready', 'codex': result, 'native': native})

    def test_ready_check_starts_the_tool_with_its_arguments(self):
        for suffix, runner in (('.py', [sys.executable, '-B']), ('.mjs', ['node'])):
            path = min((startup.ROOT / 'tools').glob('*' + suffix))
            name = 'tools/' + path.name
            with self.ready(), patch.object(startup.subprocess, 'run', return_value=done([], code=7)) as run:
                self.assertEqual(self.main('require', '--', name, '--flag', adapter=Mock())[0], 7)
            self.assertEqual(run.call_args.args[0], [*runner, str(path), '--flag'])
        tool = ['require', '--', name]
        with self.ready(), patch.object(startup.subprocess, 'run', side_effect=FileNotFoundError):
            code, _, error = self.main(*tool, adapter=Mock())
        self.assertEqual((code, 'Cannot start the bundled tool' in error), (1, True))
        with self.ready(mode='review'), patch.object(startup.subprocess, 'run', side_effect=AssertionError('started')):
            code, out, _ = self.main(*tool, adapter=Mock())
        self.assertEqual((code, json.loads(out)['reason']), (1, 'review-use-scoped-workspace-only'))

    def test_blocked_native_state_adds_the_setup_guidance(self):
        import figma_control
        blocked = {'status': 'blocked', 'codex': {'status': 'current'}, 'native': {}}
        for ready, expected in ((False, 'open-figma'), (True, None)):
            with patch.object(startup, 'require', return_value=dict(blocked)), patch.object(
                    figma_control, 'setup_status', return_value={'ready_for_work': ready, 'next_action': 'open-figma', 'guidance': 'Open it'}):
                code, out, _ = self.main('require', '--workspace', self.root, '--figma-access', 'allowed', adapter=Mock())
            self.assertEqual((code, json.loads(out).get('next_action')), (1, expected))

    def test_native_command(self):
        code, _, _ = self.main('native', '--workspace', self.root)
        self.assertEqual(code, 'native requires explicit allowed Figma access and workspace')
        args = ('native', '--workspace', self.root, '--figma-access', 'allowed', '--read-only')
        for effect, reason in ((startup.ExceptionStatus('legacy-task-requires-admission'), 'legacy-task-requires-admission'),
                               (ValueError('private text'), 'native-inputs-or-ownership-unverified')):
            adapter = Mock()
            adapter.native.side_effect = effect
            code, out, _ = self.main(*args, adapter=adapter)
            self.assertEqual((code, json.loads(out)), (0, {'status': 'exception', 'reason': reason, 'loaded': 'unverified'}))
            adapter.native.assert_called_once_with(self.root, False)
        adapter = Mock()
        adapter.native.return_value = {'status': 'files-current'}
        self.assertEqual(json.loads(self.main(*args, adapter=adapter)[1]), {'status': 'files-current'})

    def test_repair_command_names_the_host_that_installed_it(self):
        cache = Path('plugins/cache') / MARKET / NAME / '1.0.0'
        for root, words in ((self.home / cache, f'`codex plugin add {NAME}@{MARKET}`'),
                            (self.root / '.claude' / cache, f'`claude plugin install {NAME}@{MARKET}`'),
                            (self.root / 'copy', 'with the tool that installed it')):
            with self.subTest(root), patch.object(startup, 'ROOT', root):
                self.assertIn(words, startup.repair_action())

    def test_incomplete_package_gives_one_message_instead_of_a_traceback(self):
        copy = self.root / 'copy'
        shutil.copytree(startup.ROOT / 'tools', copy / 'tools', ignore=shutil.ignore_patterns('__pycache__', 'node_modules'))
        (copy / 'tools/fork_release_policy.py').unlink()
        reply = subprocess.run([sys.executable, '-B', str(copy / 'tools/plugin_startup.py'), 'check'], capture_output=True, text=True)
        self.assertNotIn('Traceback', reply.stderr)
        result = json.loads(reply.stdout)
        self.assertEqual((result['reason'], result['missing']), ('package-file-missing', str(copy / 'tools/fork_release_policy.py')))
        for error in (ValueError('a real fault'), FileNotFoundError(2, 'x', '/elsewhere')):
            with patch.object(sys, '__excepthook__') as hook, contextlib.redirect_stdout(io.StringIO()) as out:
                startup.report_missing_file(type(error), error, None)
            hook.assert_called_once()
            self.assertEqual(out.getvalue(), '')
        for path, error in ((startup.ROOT / 'library/absent.json', FileNotFoundError(2, 'x', str(startup.ROOT / 'library/absent.json'))),
                            (startup.ROOT / 'tools/absent/part.py', ModuleNotFoundError(name='absent.part'))):
            with contextlib.redirect_stdout(io.StringIO()) as out:
                startup.report_missing_file(type(error), error, None)
            self.assertEqual(json.loads(out.getvalue())['missing'], str(path))


class Decisions(Fixture):
    def test_source_address_and_package_identity(self):
        for value in (None, '', 'https://host.example:port/x', 'https://host.example:99999/x', 'http://host.example/x', 'https://user@host.example/x'):
            with self.subTest(value), self.refused('unknown-source'):
                startup.authority(value)
        self.assertEqual(startup.authority('https://Host.example:8443/x.git'), 'https://host.example:8443/x')
        self.assertFalse(startup.canonical_source('not an address'))
        for text in ('[]', json.dumps({'name': 'Bad Name', 'version': '1.0.0'}), json.dumps({'name': NAME, 'version': '9.9.9'})):
            (self.market / 'plugin.json').write_text(text)
            with self.subTest(text), self.refused('package-identity-mismatch'):
                startup.package_identity(self.market)

    def test_file_that_becomes_a_link_or_cannot_be_read(self):
        opened = os.open

        def swap(path, flags, *args):
            if str(path).endswith('runtime.py'):
                os.unlink(path)
                os.symlink('/etc/hosts', path)
            return opened(path, flags, *args)
        with patch.object(startup.os, 'open', swap), self.refused('unsafe-source'):
            startup.source_bytes(self.market)
        with patch.object(startup.os, 'open', side_effect=PermissionError(13, 'denied')), self.assertRaises(PermissionError):
            startup.source_bytes(self.installed)

    def test_named_pipe_in_a_package_is_ignored(self):
        os.mkfifo(self.market / 'pipe')
        self.assertNotIn('pipe', startup.source_bytes(self.market))

    def test_access_policy_and_recovery_scope(self):
        with self.assertRaisesRegex(ValueError, 'Explicit Figma access policy'):
            startup.ensure(Mock(), figma_access='maybe')
        with self.assertRaisesRegex(ValueError, 'recovery read cannot update'):
            startup.require_current(self.root, apply=True, recovery_scope=('a', '1:1'))
        with patch.object(startup, 'require', side_effect=lambda adapter, **options: (adapter.recovery_scope, adapter.file_key, options)):
            self.assertEqual(startup.require_current(self.root, recovery_scope=('a', '1:1'), file_key='a'),
                             (('a', '1:1'), 'a', {'apply': False, 'figma_access': 'allowed', 'workspace_path': self.root}))

    def test_faults_are_reported_without_their_text(self):
        adapter = Mock(recovery={'recovery_source': 'kept'})
        adapter.inventory.side_effect = startup.ExceptionStatus('unknown-source')
        adapter.discard.side_effect = OSError('busy')
        result = startup.ensure(adapter)
        self.assertEqual(result['codex'], {'status': 'exception', 'reason': 'unknown-source', 'recovery': {'recovery_source': 'kept'}})
        adapter = Mock(recovery=None, discard=None)
        adapter.inventory.return_value = {'enabled': True}
        adapter.native.side_effect = OSError('/private/path')
        result = startup.ensure(adapter, figma_access='allowed', workspace_path=self.root)
        self.assertEqual(result['codex']['reason'], 'native-ownership-or-inputs-unverified')
        self.assertNotIn('/private/path', json.dumps(result))

    def test_native_fault_after_a_verified_package(self):
        inventory = {'enabled': True, 'version': '1.0.0', 'authority': ORIGIN, 'installedPath': str(self.installed), 'marketplace': MARKET}
        adapter = Mock(recovery=None, discard=None)
        adapter.inventory.return_value = inventory
        adapter.candidate.return_value = {'version': '1.0.0', 'authority': ORIGIN, 'bytes': startup.source_bytes(self.installed)}
        adapter.native.side_effect = OSError('/private/path')
        result = startup.ensure(adapter, strict=True, figma_access='allowed', workspace_path=self.root)
        self.assertEqual(result['codex']['status'], 'current')
        self.assertEqual(result['native'], {'status': 'exception', 'reason': 'native-inputs-or-ownership-unverified', 'loaded': 'unverified'})


if __name__ == '__main__':
    unittest.main()
