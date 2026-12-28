"""A broken marketplace that does not hold Draftmaru must not block the startup check."""
import json
import os
import shutil
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import plugin_startup as startup

NAME = 'draftmaru'
LIST = ['codex', 'plugin', 'list']
NO_CATALOG = ['-c', 'features.remote_plugin=false']


def package(root, market, version='1.0.0'):
    (root / '.codex-plugin').mkdir(parents=True)
    for path in (root / 'plugin.json', root / '.codex-plugin/plugin.json'):
        path.write_text(json.dumps({'name': NAME, 'version': version}))
    catalog = root / '.agents/plugins/marketplace.json'
    catalog.parent.mkdir(parents=True)
    catalog.write_text(json.dumps({'name': market, 'plugins': [{'name': NAME, 'source': {'source': 'local', 'path': './'}}]}))
    return root


class Host:
    """Codex as observed in 0.177.4: one broken marketplace fails every list that loads it."""

    def __init__(self, home):
        self.home = home
        self.markets = {}
        self.broken = set()
        self.calls = []

    def add(self, market, source_type='local', installed=True):
        root = package(self.home / 'sources' / market if source_type == 'local'
                       else self.home / '.tmp/marketplaces' / market, market)
        source = {'sourceType': source_type, 'source': str(root) if source_type == 'local' else 'https://company.example/market'}
        self.markets[market] = {'root': str(root), 'source': source, 'installed': installed}
        return package(self.home / 'plugins/cache' / market / NAME / '1.0.0', market)

    def rows(self, market):
        entry = self.markets.get(market)
        if not entry or not entry['installed']:
            return []
        # Codex 0.177.4 reports the plugin folder of a local plugin source in each row.
        path = entry.get('path', entry['root'])
        return [{'pluginId': NAME + '@' + market, 'name': NAME, 'marketplaceName': market, 'version': '1.0.0',
                 'installed': True, 'enabled': entry.get('enabled', True), 'marketplaceSource': entry['source'],
                 **({'source': {'source': 'local', 'path': path}} if path else {})}]

    def __call__(self, args, **_kwargs):
        self.calls.append(args)
        args = [arg for arg in args if arg not in NO_CATALOG]
        failed = subprocess.CompletedProcess(args, 1, b'', b'failed to load marketplace')
        if args == LIST + ['--json']:
            value = None if self.broken else {'installed': [row for market in self.markets for row in self.rows(market)]}
        elif args == ['codex', 'plugin', 'marketplace', 'list', '--json']:
            value = None if self.broken else {'marketplaces': [
                {'name': market, 'root': entry['root'], 'marketplaceSource': entry['source']}
                for market, entry in self.markets.items()]}
        elif args[:4] == LIST + ['--marketplace'] and args[5:] == ['--json']:
            value = None if args[4] in self.broken else {'installed': self.rows(args[4]), 'available': []}
        else:
            raise AssertionError(f'unexpected host command: {args}')
        return failed if value is None else subprocess.CompletedProcess(args, 0, json.dumps(value).encode(), b'')


class MarketplaceScopeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve() / 'codex'
        self.home.mkdir()
        env = patch.dict(os.environ, {'CODEX_HOME': str(self.home), 'CODEX_THREAD_ID': '12345678-abcd-4abc-9abc-123456789abc'})
        env.start()
        self.addCleanup(env.stop)
        self.host = Host(self.home)

    def inventory(self, installed):
        return startup.HostAdapter(runner=self.host, installed_root=installed).inventory()

    def assert_blocked(self, installed, stage='codex-plugin-list'):
        with self.assertRaisesRegex(startup.ExceptionStatus, '^offline-auth-or-host-unavailable$') as raised:
            self.inventory(installed)
        self.assertEqual(raised.exception.diagnostic['stage'], stage)
        self.assertEqual(raised.exception.diagnostic['kind'], 'command-failed')

    def test_unrelated_broken_marketplace_does_not_block_a_healthy_install(self):
        for source_type in ('local', 'git'):
            with self.subTest(source_type=source_type):
                market = 'company-' + source_type
                installed = self.host.add(market, source_type)
                healthy = self.inventory(installed)
                self.host.broken = {'unrelated-local'}
                self.host.calls.clear()
                try:
                    scoped = self.inventory(installed)
                except startup.ExceptionStatus as error:
                    self.fail(f'an unrelated broken marketplace blocked the startup check: {error}')
                self.assertEqual(scoped, healthy)
                self.assertEqual(scoped['marketplace'], market)
                self.assertEqual(scoped['marketplace_root'], self.host.markets[market]['root'])
                self.assertIn(LIST + ['--marketplace', market, '--json'], self.host.calls)
                self.assertFalse(any('unrelated-local' in call for call in self.host.calls))
                self.host.broken = set()
                del self.host.markets[market]

    def test_own_broken_marketplace_still_blocks(self):
        installed = self.host.add('company-local')
        self.host.broken = {'company-local'}
        self.assert_blocked(installed)

    def test_missing_own_install_still_blocks(self):
        installed = self.host.add('company-local', installed=False)
        self.host.broken = {'unrelated-local'}
        with self.assertRaisesRegex(startup.ExceptionStatus, '^ambiguous-installed-package$'):
            self.inventory(installed)

    def test_copy_from_another_marketplace_is_still_ambiguous(self):
        installed = self.host.add('company-local')
        self.host.add('second-local')
        self.host.broken = {'unrelated-local'}
        with self.assertRaisesRegex(startup.ExceptionStatus, '^ambiguous-installed-package$'):
            self.inventory(installed)

    def test_only_a_second_loaded_copy_blocks(self):
        installed = self.host.add('company-local')
        self.host.add('second-local')
        with self.assertRaisesRegex(startup.ExceptionStatus, '^ambiguous-installed-package$') as raised:
            self.inventory(installed)
        self.assertEqual(raised.exception.diagnostic['copies'], [NAME + '@company-local', NAME + '@second-local'])
        self.host.markets['second-local']['enabled'] = False
        (self.home / 'config.toml').write_text('[plugins."draftmaru@second-local"]\nenabled = false\n')
        self.assertEqual(self.inventory(installed)['marketplace'], 'company-local')

    def test_catalog_locations_that_codex_accepts_are_read(self):
        for number, catalog in enumerate(('.agents/plugins/api_marketplace.json', '.claude-plugin/marketplace.json',
                                          '.cursor-plugin/marketplace.json')):
            with self.subTest(catalog=catalog):
                market = f'company-{number}'
                installed = self.host.add(market, 'git')
                root = Path(self.host.markets[market]['root'])
                (root / catalog).parent.mkdir(exist_ok=True)
                (root / '.agents/plugins/marketplace.json').rename(root / catalog)
                self.assertEqual(self.inventory(installed)['marketplace'], market)
                del self.host.markets[market]

    def test_copy_recorded_only_in_host_config_is_still_ambiguous(self):
        installed = self.host.add('company-local')
        self.host.markets['remote-catalog'] = {'root': '', 'source': {'sourceType': 'git', 'source': 'https://company.example/remote'},
                                               'installed': True}
        (self.home / 'config.toml').write_text('[plugins."draftmaru@remote-catalog"]\nenabled = true\n')
        self.host.broken = {'unrelated-local'}
        with self.assertRaisesRegex(startup.ExceptionStatus, '^ambiguous-installed-package$'):
            self.inventory(installed)

    def test_a_malformed_host_config_is_reported_and_not_a_crash(self):
        installed = self.host.add('company-local')
        (self.home / 'config.toml').write_text('broken = [')
        self.host.broken = {'unrelated-local'}
        with self.assertRaisesRegex(startup.ExceptionStatus, '^unsupported-host-response$'):
            self.inventory(installed)

    def test_copy_in_a_broken_marketplace_blocks(self):
        installed = self.host.add('company-local')
        self.host.add('second-local')
        self.host.broken = {'second-local'}
        self.assert_blocked(installed)

    def test_package_outside_the_host_cache_keeps_the_whole_list_failure(self):
        self.host.add('company-local')
        self.host.broken = {'unrelated-local'}
        self.assert_blocked(self.home / 'sources/company-local')
        self.assertEqual(self.host.calls, [['codex', *NO_CATALOG, 'plugin', 'list', '--json']])


class RecordedHost(Host):
    """Codex 0.177.4 as observed: config.toml registers marketplaces and installs, the cache holds
    the install, a Git snapshot keeps its origin, and each row carries the plugin's local source path."""

    def __init__(self, home):
        super().__init__(home)
        self.origins = {}

    def add(self, market, source_type='local', installed=True, root=None, plugin='./', record=True, cache=True):
        root = root or (self.home / 'sources' / market if source_type == 'local' else self.home / '.tmp/marketplaces' / market)
        package(root / plugin, market)
        if plugin != './':
            (root / plugin / '.agents').rename(root / '.agents')
        catalog = root / '.agents/plugins/marketplace.json'
        catalog.write_text(json.dumps({'name': market, 'plugins': [{'name': NAME, 'source': {'source': 'local', 'path': plugin}}]}))
        origin = str(root) if source_type == 'local' else 'https://git.company.example/' + market + '.git'
        self.origins[str(root)] = origin
        self.markets[market] = {'root': str(root), 'source': {'sourceType': source_type, 'source': origin},
                                'installed': installed, 'record': installed and record, 'path': str((root / plugin).resolve())}
        self.write_config()
        if cache:
            return package(self.home / 'plugins/cache' / market / NAME / '1.0.0', market)

    def write_config(self, extra=''):
        lines = []
        for market, entry in self.markets.items():
            lines += [f'[marketplaces.{market}]', f'source_type = "{entry["source"]["sourceType"]}"',
                      f'source = "{entry["source"]["source"]}"']
            if entry['record']:
                lines += [f'[plugins."{NAME}@{market}"]', 'enabled = true']
        (self.home / 'config.toml').write_text('\n'.join(lines) + '\n' + extra)

    def __call__(self, args, **kwargs):
        if args[:1] == ['git']:
            self.calls.append(args)
            cwd = str(kwargs.get('cwd'))
            value = {('config', '--get', 'remote.origin.url'): self.origins.get(cwd),
                     ('rev-parse', '--show-toplevel'): cwd}.get(tuple(args[1:]))
            if value is None:
                return subprocess.CompletedProcess(args, 1, b'', b'')
            return subprocess.CompletedProcess(args, 0, value.encode() + b'\n', b'')
        return super().__call__(args, **kwargs)


class MarketplaceFactTests(MarketplaceScopeTests):
    """Every registered marketplace is asked; a broken one is cleared only by the install cache and config."""

    def setUp(self):
        super().setUp()
        self.host = RecordedHost(self.home)

    def break_unrelated(self, installs=''):
        """Register a broken marketplace, as a deleted local source folder leaves it in Codex 0.177.4."""
        self.host.write_config('[marketplaces.unrelated-local]\nsource_type = "local"\nsource = "/missing"\n' + installs)
        self.host.broken = {'unrelated-local'}

    def test_copy_that_codex_reports_without_any_install_record_is_ambiguous(self):
        installed = self.host.add('company-local')
        self.host.add('second-local', record=False, cache=False)
        self.break_unrelated()
        with self.assertRaisesRegex(startup.ExceptionStatus, '^ambiguous-installed-package$'):
            self.inventory(installed)
        self.assertIn(['codex', *NO_CATALOG, 'plugin', 'list', '--marketplace', 'second-local', '--json'], self.host.calls)

    def test_broken_marketplace_that_may_hold_a_copy_is_named_with_a_fix(self):
        for record, cache in ((True, False), (False, True)):
            with self.subTest(record=record, cache=cache):
                shutil.rmtree(self.home)
                self.home.mkdir()
                self.host.markets.clear()
                installed = self.host.add('company-local')
                self.host.add('second-local', record=record, cache=cache)
                self.host.broken = {'second-local'}
                self.assert_blocked(installed)
                with self.assertRaises(startup.ExceptionStatus) as raised:
                    self.inventory(installed)
                self.assertEqual(raised.exception.diagnostic['marketplaces'], ['second-local'])
                self.assertIn('codex plugin remove draftmaru@second-local', raised.exception.diagnostic['action'])

    def test_registered_broken_marketplace_without_a_copy_is_checked_and_passes(self):
        installed = self.host.add('company-local')
        healthy = self.inventory(installed)
        (self.home / 'plugins/cache/unrelated-local/other-plugin/1.0.0').mkdir(parents=True)
        self.break_unrelated('[plugins."other-plugin@unrelated-local"]\nenabled = true\n')
        self.host.calls.clear()
        self.assertEqual(self.inventory(installed), healthy)
        self.assertIn(['codex', *NO_CATALOG, 'plugin', 'list', '--marketplace', 'unrelated-local', '--json'], self.host.calls)

    def test_marketplace_that_does_not_answer_is_waited_for_only_when_it_may_hold_a_copy(self):
        installed = self.host.add('company-local')
        self.host.add('second-local')
        self.host.markets['second-local']['installed'] = False
        self.break_unrelated()
        waited = {}

        def silent(args, **options):
            if '--marketplace' in args:
                waited[args[-2]] = options['timeout']
                if args[-2] == 'unrelated-local':
                    raise subprocess.TimeoutExpired(args, options['timeout'])
            return self.host(args, **options)
        with self.assertRaisesRegex(startup.ExceptionStatus, '^ambiguous-installed-package$'):  # Codex still loads the second copy.
            startup.HostAdapter(runner=silent, installed_root=installed).inventory()
        self.assertEqual(waited, {'company-local': 120, 'second-local': 120, 'unrelated-local': 5})

    def test_git_marketplace_root_comes_from_the_plugin_path_codex_reports(self):
        snapshot = self.home / 'snapshots/company-git'
        installed = self.host.add('company-git', 'git', root=snapshot, plugin='./plugins/draftmaru')
        healthy = self.inventory(installed)
        self.break_unrelated()
        scoped = self.inventory(installed)
        self.assertEqual(scoped, healthy)
        self.assertEqual(scoped['marketplace_root'], str(snapshot))
        self.assertFalse(any(call[:1] == ['git'] for call in self.host.calls))

    def test_marketplace_root_without_a_matching_catalog_is_not_used(self):
        installed = self.host.add('company-git', 'git')
        self.break_unrelated()
        catalog = self.home / '.tmp/marketplaces/company-git/.agents/plugins/marketplace.json'
        catalog.write_text(json.dumps({'name': 'someone-else', 'plugins': [{'name': NAME, 'source': {'source': 'local', 'path': './'}}]}))
        with self.assertRaisesRegex(startup.ExceptionStatus, '^unknown-source$'):
            self.inventory(installed)

    def test_snapshot_fallback_needs_a_matching_catalog_and_origin(self):
        installed = self.host.add('company-git', 'git')
        self.host.markets['company-git']['path'] = None  # a host row without a local plugin path
        self.break_unrelated()
        snapshot = str(self.home / '.tmp/marketplaces/company-git')
        self.assertEqual(self.inventory(installed)['marketplace_root'], snapshot)
        self.host.origins[snapshot] = 'https://elsewhere.example/other.git'
        with self.assertRaisesRegex(startup.ExceptionStatus, '^unknown-source$'):
            self.inventory(installed)

    def test_copy_left_by_a_removed_marketplace_is_ambiguous(self):
        """Codex 0.177.4 lists no plugin of a removed marketplace, yet loads the copy its config entry and cache keep."""
        for whole_list in ('healthy', 'failing'):
            with self.subTest(whole_list=whole_list):
                shutil.rmtree(self.home)
                self.home.mkdir()
                self.host.markets.clear()
                installed = self.host.add('company-local')
                self.host.add('removed-local')
                self.host.markets['removed-local']['installed'] = False  # no list reports it; config and cache keep it
                self.host.broken = {'unrelated-local'} if whole_list == 'failing' else set()
                with self.assertRaisesRegex(startup.ExceptionStatus, '^ambiguous-installed-package$') as raised:
                    self.inventory(installed)
                self.assertEqual(raised.exception.diagnostic['marketplaces'], ['removed-local'])
                self.assertIn('codex plugin remove draftmaru@removed-local', raised.exception.diagnostic['action'])

    def test_leftover_that_codex_does_not_load_passes(self):
        """A disabled entry, or an entry or cache folder alone, is a copy Codex 0.177.4 neither lists nor loads."""
        installed = self.host.add('company-local')
        healthy = self.inventory(installed)
        (self.home / 'plugins/cache/cache-only/draftmaru/1.0.0').mkdir(parents=True)
        (self.home / 'plugins/cache/disabled/draftmaru/1.0.0').mkdir(parents=True)
        self.host.write_config('[plugins."draftmaru@disabled"]\nenabled = false\n'
                               '[plugins."draftmaru@config-only"]\nenabled = true\n')
        self.assertEqual(self.inventory(installed), healthy)

    def test_dev_checkout_with_unrelated_broken_marketplace_reports_development_checkout(self):
        """A Git checkout outside plugins/cache must report development-checkout, not blame Codex auth."""
        checkout = package(self.home / 'dev-checkout', 'draftmaru-local')
        (checkout / '.git').mkdir()
        def runner(args, **_kwargs):
            return subprocess.CompletedProcess(
                args, 1, b'',
                b'Error: failed to load configured marketplace snapshot(s):\n'
                b'- `other-local` at /private/secret/path: marketplace root does not contain a supported manifest\n')
        host = startup.HostAdapter(runner=runner, installed_root=checkout)
        with self.assertRaisesRegex(startup.ExceptionStatus, '^development-checkout$') as raised:
            host.inventory()
        diagnostic = raised.exception.diagnostic
        self.assertEqual(diagnostic['stage'], 'codex-plugin-list')
        self.assertIn('installed Codex plugin root', diagnostic['action'])
        self.assertIn('broken marketplace', diagnostic['action'])
        self.assertNotIn('/private/secret/path', json.dumps(diagnostic))
        self.assertNotIn('other-local', json.dumps(diagnostic))

    def test_uncached_non_git_root_with_broken_marketplace_explains_marketplace_manifest(self):
        """An uncached non-Git root stays fail-closed but explains broken marketplace manifests without leaking stderr."""
        uncached = package(self.home / 'uncached-copy', 'draftmaru-local')
        def runner(args, **_kwargs):
            return subprocess.CompletedProcess(
                args, 1, b'',
                b'Error: failed to load configured marketplace snapshot(s):\n'
                b'- `other-local` at /private/secret/path: marketplace root does not contain a supported manifest\n')
        host = startup.HostAdapter(runner=runner, installed_root=uncached)
        with self.assertRaisesRegex(startup.ExceptionStatus, '^offline-auth-or-host-unavailable$') as raised:
            host.inventory()
        diagnostic = raised.exception.diagnostic
        self.assertEqual(diagnostic['stage'], 'codex-plugin-list')
        self.assertEqual(diagnostic['kind'], 'command-failed')
        self.assertIn('missing supported manifest', diagnostic['action'])
        self.assertNotIn('/private/secret/path', json.dumps(diagnostic))
        self.assertNotIn('other-local', json.dumps(diagnostic))

    def test_cached_plugin_falls_back_to_scoped_listing_on_whole_host_timeout(self):
        installed = self.host.add('company-local')
        healthy = self.inventory(installed)
        self.break_unrelated()
        original_call = self.host.__call__
        def timeout_whole_host(args, **kwargs):
            if args == ['codex', *NO_CATALOG, 'plugin', 'list', '--json']:
                raise subprocess.TimeoutExpired(args, kwargs.get('timeout', 15))
            return original_call(args, **kwargs)
        adapter = startup.HostAdapter(runner=timeout_whole_host, installed_root=installed)
        scoped = adapter.inventory()
        self.assertEqual(scoped, healthy)

    def test_the_startup_check_does_not_wait_for_the_remote_plugin_catalog(self):
        installed = self.host.add('company-local')
        healthy = self.inventory(installed)
        self.host.add('second-local', installed=False)
        self.break_unrelated()
        (self.home / 'plugins/cache/openai-curated-remote/other-plugin').mkdir(parents=True)
        self.host.calls.clear()
        waited = []

        def runner(args, **kwargs):  # Codex 0.180.0 downloads the catalog for these lists before it answers.
            if NO_CATALOG[1] not in args and (args == LIST + ['--json'] or 'openai-curated-remote' in args):
                waited.append(args)
                raise subprocess.TimeoutExpired(args, kwargs.get('timeout', 15))
            return self.host(args, **kwargs)
        self.assertEqual(startup.HostAdapter(runner=runner, installed_root=installed).inventory(), healthy)
        self.assertEqual(waited, [])
        # Another Codex can refuse the name of the feature, so the lists that must answer go without it.
        for market in ('company-local', 'second-local'):
            self.assertIn(LIST + ['--marketplace', market, '--json'], self.host.calls)

    def test_dev_checkout_with_whole_host_timeout_reports_development_checkout_and_domain(self):
        checkout = package(self.home / 'dev-checkout', 'draftmaru-local')
        (checkout / '.git').mkdir()
        def runner(args, **kwargs):
            raise subprocess.TimeoutExpired(args, kwargs.get('timeout', 15))
        host = startup.HostAdapter(runner=runner, installed_root=checkout)
        with self.assertRaisesRegex(startup.ExceptionStatus, '^development-checkout$') as raised:
            host.inventory()
        diagnostic = raised.exception.diagnostic
        self.assertEqual(diagnostic['domain'], 'codex-host')
        self.assertEqual(diagnostic['retry_scope'], 'installed-plugin-root')
        self.assertIn('installed Codex plugin root', diagnostic['action'])

    def test_startup_receipt_includes_lineage_summary_and_workspace_guidance(self):
        installed = self.host.add('company-local')
        adapter = startup.HostAdapter(runner=self.host, installed_root=installed)
        adapter.inventory = lambda: {
            'installedPath': str(installed),
            'version': '2.3.0',
            'marketplace': 'company-local',
            'authority': 'https://github.com/example-org/draftmaru.git',
            'source_type': 'git',
            'shared': False,
            'enabled': True,
        }
        adapter.candidate = lambda _src, _inv: {
            'version': '2.3.0',
            'bytes': startup.source_bytes(installed),
            'authority': 'https://github.com/example-org/draftmaru.git',
            'tag': 'v2.3.0',
            'sha': 'a' * 40,
        }
        result = startup.ensure(adapter, apply=False, figma_access='allowed', workspace_path=None)
        self.assertIn('lineage_summary', result)
        summary = result['lineage_summary']
        self.assertIn('release_target', summary)
        self.assertIn('installed', summary)
        self.assertIn('server', summary)
        self.assertIn('figma_runtime', summary)
        self.assertEqual(summary['installed']['version'], '2.3.0')
        self.assertIn('--workspace', result.get('guidance', ''))

    def test_stale_task_pin_surfaces_dedicated_reason_and_recovery_command(self):
        import figma_workspace
        installed = self.host.add('company-local')
        ws_root = self.home / 'ws'
        id_file = self.home / 'id.json'
        id_file.write_text('{"id":"12345"}')
        figma_workspace.init(ws_root, id_file)
        plan = self.home / 'edit.json'
        plan.write_text(json.dumps({
            'schema': 'draftmaru-native-edit-plan-v1',
            'file_key': 'FILE123', 'page_id': '1:2',
            'edits': [{'node_id': '3:4', 'field': 'paddingLeft', 'before': 12, 'after': 20}],
        }))
        figma_workspace.prepare(ws_root, 'edit-task', 'Edit', 'native-edit', ['--plan', str(plan)])
        plan.write_text(json.dumps({
            'schema': 'draftmaru-native-edit-plan-v1',
            'file_key': 'FILE123', 'page_id': '1:2',
            'edits': [{'node_id': '3:4', 'field': 'paddingLeft', 'before': 12, 'after': 24}],
        }))
        host = startup.HostAdapter(runner=self.host, installed_root=startup.ROOT)
        with self.assertRaisesRegex(startup.ExceptionStatus, '^stale-prepared-task-inputs$') as raised:
            host.native(ws_root, apply=False)
        diag = raised.exception.diagnostic
        self.assertEqual(diag['task_key'], 'edit-task')
        self.assertIn('current_revision', diag)
        self.assertTrue(diag['changed_pins'])
        self.assertIn('--replace-expected', diag['action'])


if __name__ == '__main__':
    unittest.main()
