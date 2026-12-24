"""Startup maintenance uses mocked host commands and temporary package/workspace files."""
import io
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import plugin_startup as startup
import figma_control as control
import figma_workspace as workspace


# The original's releases keep this name; a fork under test may use another one.
ORIGINAL_NAME = 'draftmaru'


def package(root, version='1.0.0', name=startup.NAME):
    root.mkdir(parents=True, exist_ok=True)
    (root / '.codex-plugin').mkdir(exist_ok=True)
    for path in (root / 'plugin.json', root / '.codex-plugin/plugin.json'):
        path.write_text(json.dumps({'name':name,'version':version}))
    market = root / '.agents/plugins'
    market.mkdir(parents=True, exist_ok=True)
    (market / 'marketplace.json').write_text(json.dumps({'name':'company-private','plugins':[
        {'name':name,'source':{'source':'local','path':'./'}}]}))
    (root / 'runtime.py').write_text('fixture')
    return root


class StartupTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        # The real Codex home's config and cache must not reach these fake hosts. The thread id is what a Codex session sets.
        state_env = patch.dict(os.environ,{'XDG_STATE_HOME':str(self.root / 'state'), 'CODEX_HOME':str(self.root / 'codex-home'),
                                           'CODEX_THREAD_ID':'12345678-abcd-4abc-9abc-123456789abc'})
        state_env.start()
        self.addCleanup(state_env.stop)
        self.old = package(self.root / 'old')
        self.new = package(self.root / 'new', '1.1.0')
        self.inventory = {'version':'1.0.0','installedPath':str(self.old),'marketplace':'company-private',
            'marketplace_root':str(self.old),'source_type':'local','shared':False,'pin':None,'enabled':True,'authority':'https://company.example/private/plugin'}
        self.candidate = {'version':'1.1.0','authority':self.inventory['authority'],'path':str(self.new),
            'bytes':startup.source_bytes(self.new)}
        make_temp = tempfile.mkdtemp
        def local_temporary(*args, **kwargs):
            if args or 'dir' in kwargs:
                return make_temp(*args,**kwargs)
            return make_temp(dir=self.root,**kwargs)
        temporary_paths = patch.object(startup.tempfile,'mkdtemp',side_effect=local_temporary)
        temporary_paths.start()
        self.addCleanup(temporary_paths.stop)

    def adapter(self):
        """A host that installed from the original, whose releases still update and block."""
        self.inventory['authority'] = self.candidate['authority'] = startup.authority(startup.fork_release_policy.CANONICAL_AUTHORITY)
        adapter = Mock()
        adapter.local_changes.return_value = []
        adapter.verify_upstream.return_value = {'status':'aligned'}
        adapter.inventory.return_value = self.inventory
        adapter.candidate.return_value = self.candidate
        adapter.upgrade.return_value = {'status':'updated','version':'1.1.0'}
        adapter.recovery = None
        return adapter

    def test_cli_reports_redacted_host_failures(self):
        secret = b'private-command-output'
        failures = (
            (FileNotFoundError(secret), 'executable-missing', None),
            (subprocess.TimeoutExpired(['private-command-argument'], 1, stderr=secret), 'command-timeout', None),
            (subprocess.CompletedProcess(['private-command-argument'], 9, stdout=secret, stderr=secret), 'command-failed', 9),
        )
        for mode in ('check', 'ensure'):
            for failure, kind, exit_code in failures:
                with self.subTest(mode=mode, kind=kind):
                    runner = Mock()
                    if isinstance(failure, Exception):
                        runner.side_effect = failure
                    else:
                        runner.return_value = failure
                    host = startup.HostAdapter(runner=runner, installed_root=self.old)
                    output = io.StringIO()
                    with patch.object(startup, 'HostAdapter', return_value=host), patch('sys.stdout', output):
                        self.assertEqual(startup.main([mode]), 0)
                    result = json.loads(output.getvalue())
                    diagnostic = result['codex']['diagnostic']
                    self.assertEqual(diagnostic['stage'], 'codex-plugin-list')
                    self.assertEqual(diagnostic['kind'], kind)
                    self.assertEqual(diagnostic.get('exit_code'), exit_code)
                    self.assertTrue(diagnostic['action'])
                    self.assertNotIn('private-command', output.getvalue())
                    runner.assert_called_once()

    def test_startup_script_classifies_real_subprocess_failures(self):
        bin_dir = self.root / 'bin'
        bin_dir.mkdir()
        child_env = {**os.environ, 'PATH': str(bin_dir)}
        script = Path(startup.__file__)
        codex = bin_dir / 'codex'
        for mode in ('check', 'ensure'):
            with self.subTest(mode=mode):
                codex.unlink(missing_ok=True)
                reply = subprocess.run([sys.executable, '-B', str(script), mode], env=child_env,
                                       capture_output=True, check=True, text=True, timeout=10)
                diagnostic = json.loads(reply.stdout)['codex']['diagnostic']
                self.assertEqual(diagnostic['kind'], 'executable-missing')
                self.assertEqual(diagnostic['stage'], 'codex-plugin-list')
                codex.write_text("#!/bin/sh\necho private-command-output >&2\nexit 9\n")
                codex.chmod(0o700)
                reply = subprocess.run([sys.executable, '-B', str(script), mode], env=child_env,
                                       capture_output=True, check=True, text=True, timeout=10)
                diagnostic = json.loads(reply.stdout)['codex']['diagnostic']
                self.assertEqual(diagnostic['kind'], 'command-failed')
                self.assertEqual(diagnostic['exit_code'], 9)
                self.assertNotIn('private-command-output', reply.stdout + reply.stderr)

    def test_release_source_failure_reports_git_stage(self):
        runner = Mock(side_effect=subprocess.TimeoutExpired(['git', self.inventory['authority']], 1))
        host = startup.HostAdapter(runner=runner, installed_root=self.old)
        host.inventory = Mock(return_value=self.inventory)
        value = startup.ensure(host, apply=False)['codex']
        self.assertEqual(value['diagnostic']['stage'], 'git-release-tags')
        self.assertEqual(value['diagnostic']['kind'], 'command-timeout')
        self.assertNotIn(self.inventory['authority'], json.dumps(value))

    def test_default_ensure_applies_and_forbidden_calls_zero_native_adapters(self):
        adapter = self.adapter()
        result = startup.ensure(adapter, workspace_path=self.root / 'never-touch')
        self.assertEqual(result['codex']['status'], 'updated')
        adapter.upgrade.assert_called_once()
        adapter.native.assert_not_called()
        self.assertFalse((self.root / 'never-touch').exists())
        self.assertEqual(result['native']['reason'], 'figma-access-forbidden')

    def test_check_never_upgrades_and_exact_same_candidate_is_current(self):
        adapter = self.adapter()
        self.assertEqual(startup.ensure(adapter, apply=False)['codex']['status'], 'update-available')
        adapter.upgrade.assert_not_called()
        adapter.candidate.return_value = {**self.candidate, 'version':'1.0.0','bytes':startup.source_bytes(self.old)}
        self.assertEqual(startup.ensure(adapter)['codex']['status'], 'current')
        adapter.upgrade.assert_not_called()

    def test_upgrade_record_that_codex_adds_does_not_make_the_install_differ(self):
        adapter = self.adapter()
        adapter.candidate.return_value = {**self.candidate, 'version':'1.0.0', 'canonical':True, 'bytes':startup.source_bytes(self.old)}
        (self.old / '.codex-marketplace-install.json').write_text('{"source_type":"git"}')
        self.assertEqual(startup.ensure(adapter, apply=False)['codex']['status'], 'current')
        (self.old / 'runtime.py').write_text('changed')
        self.assertNotEqual(startup.ensure(adapter, apply=False)['codex']['status'], 'current')

    def test_pins_shared_source_offline_and_install_failure_are_honest_exceptions(self):
        adapter = self.adapter()
        self.assertEqual(startup.ensure(adapter,pin='1.0.0')['codex']['reason'], 'explicit-version-pin')
        adapter.candidate.assert_not_called()
        self.inventory['shared'] = True
        self.assertEqual(startup.ensure(adapter)['codex']['reason'], 'shared-marketplace')
        self.inventory['shared'] = False
        for reason in ('unknown-source','dirty-development-source','offline-auth-or-host-unavailable'):
            adapter.candidate.side_effect = startup.ExceptionStatus(reason)
            self.assertEqual(startup.ensure(adapter)['codex']['reason'], reason)
        adapter.candidate.side_effect = None
        adapter.upgrade.side_effect = startup.ExceptionStatus('installed-bytes-unverified')
        self.assertEqual(startup.ensure(adapter)['codex']['reason'], 'installed-bytes-unverified')

    def test_unknown_authority_and_other_fork_are_never_selected(self):
        host = startup.HostAdapter(authority_url='https://company.example/private/plugin')
        host.git = Mock(side_effect=['', *['https://other.example/private/plugin'] * 2])
        with self.assertRaisesRegex(startup.ExceptionStatus,'source-authority-mismatch'):
            host.candidate(self.old,self.inventory)
        host = startup.HostAdapter()
        with self.assertRaisesRegex(startup.ExceptionStatus,'unknown-source'):
            host.candidate(self.old,{**self.inventory,'authority':None})
        for uri in ('https://user:secret@company.example/repo','https://company.example/repo?token=secret','file:///tmp/repo'):
            with self.subTest(uri=uri), self.assertRaises(startup.ExceptionStatus):
                startup.authority(uri)

    def test_explicit_authority_requires_installed_provenance(self):
        host = startup.HostAdapter(authority_url=self.inventory['authority'])
        host.git = Mock(side_effect=AssertionError('unexpected network lookup'))
        with self.assertRaisesRegex(startup.ExceptionStatus, 'unknown-source'):
            host.candidate(None, {**self.inventory, 'authority': None})

    def test_require_checks_current_shared_package_and_runtime(self):
        adapter = self.adapter()
        self.inventory['shared'] = True
        adapter.candidate.return_value = {**self.candidate, 'version':'1.0.0', 'bytes':startup.source_bytes(self.old)}
        runtime = {'version':'1.0.0', 'implementation':'a'*64, 'generation':'b'*32}
        online = {'status':'files-current','loaded':'current-self-reported','server_online':True,'runtime':runtime}
        for native, expected in ((online,'ready'), ({**online,'status':'files-updated'},'blocked'),
                                 ({**online,'loaded':'unverified'},'blocked'),
                                 ({**online,'runtime':{**runtime,'version':'0.9.0'}},'blocked')):
            adapter.native.return_value = native
            self.assertEqual(startup.require(adapter, workspace_path=self.root, figma_access='allowed')['status'],expected)
        adapter.candidate.return_value = self.candidate
        result = startup.require(adapter, workspace_path=self.root, figma_access='allowed')
        self.assertEqual(result['status'],'blocked')
        self.assertEqual(result['codex']['reason'],'shared-marketplace')
        adapter.upgrade.assert_not_called()

    def test_strict_update_requires_new_session_and_unknown_enabled_blocks(self):
        adapter = self.adapter()
        adapter.native.return_value = {'status':'files-current','loaded':'current-self-reported',
            'server_online':True,'runtime':{'version':'1.1.0','implementation':'a'*64,'generation':'b'*32}}
        result = startup.require(adapter, figma_access='allowed', workspace_path=self.root)
        self.assertEqual((result['status'], result['reason']), ('blocked','restart-updated-package'))
        del self.inventory['enabled']
        result = startup.require(adapter, figma_access='allowed', workspace_path=self.root)
        self.assertEqual(result['codex']['reason'], 'installed-plugin-not-enabled')

    def test_dirty_source_fails_before_network(self):
        host = startup.HostAdapter()
        host.git = Mock(return_value=' M runtime.py')
        with self.assertRaisesRegex(startup.ExceptionStatus,'dirty-development-source'):
            host.candidate(self.old,self.inventory)
        host.git.assert_called_once()

    def test_host_install_verifies_returned_path_both_manifests_and_all_bytes(self):
        installed = self.root / 'installed'
        def command(args, **_kwargs):
            if args[:3] == ['codex','plugin','add']:
                shutil.copytree(self.new,installed)
                return {'pluginId':startup.NAME + '@company-private','name':startup.NAME,'marketplaceName':'company-private',
                        'version':'1.1.0','installedPath':str(installed)}
            return {}
        host = startup.HostAdapter()
        host.command = Mock(side_effect=command)
        self.assertEqual(host.upgrade(self.candidate,self.inventory)['status'],'updated')
        self.assertTrue((self.old / 'plugin.json').exists())
        (installed / '.codex-plugin/plugin.json').write_text('{"name":"wrong","version":"1.1.0"}')
        host.command.side_effect = lambda args, **kwargs: {'pluginId':startup.NAME + '@company-private','name':startup.NAME,
            'marketplaceName':'company-private','version':'1.1.0','installedPath':str(installed)} if args[:3] == ['codex','plugin','add'] else {}
        with self.assertRaisesRegex(startup.ExceptionStatus,'update-failed-recovery-required'):
            host.upgrade(self.candidate,self.inventory)
        self.assertEqual(host.recovery['old_source'],str(self.old))

    def test_verified_stable_tag_snapshot_preserves_fork_provenance(self):
        stream = io.BytesIO()
        with tarfile.open(fileobj=stream,mode='w') as archive:
            for path in sorted(self.new.rglob('*')):
                if path.is_file():
                    archive.add(path,arcname=str(path.relative_to(self.new)))
        host = startup.HostAdapter()
        tags = 'b'*40+'\trefs/tags/v1.1.0\n'+'a'*40+'\trefs/tags/v1.1.0^{}'
        host.git = Mock(side_effect=['',self.inventory['authority'], tags, 'a'*40])
        host.command = Mock(side_effect=lambda args, **kwargs: stream.getvalue() if 'archive' in args else b'')
        with patch.object(startup.tempfile,'mkdtemp',return_value=str(self.root / 'snapshot')):
            (self.root / 'snapshot').mkdir()
            candidate = host.candidate(self.old,self.inventory)
        self.assertEqual(candidate['version'],'1.1.0')
        provenance = workspace.read(Path(candidate['path']) / '.figma-flow-source.json', private=True)
        self.assertEqual(provenance['authority'],self.inventory['authority'])
        self.assertEqual(candidate['bytes'],startup.source_bytes(candidate['path']))
        self.assertFalse(any(args[0][0] == 'codex' for args in host.command.call_args_list))

    def test_shared_tag_selects_only_registered_plugin_subdirectory(self):
        market = self.root / 'shared'
        plugin = package(market / 'plugins/flow')
        source = {'source':'local', 'path':'./plugins/flow'}
        descriptor = market / '.agents/plugins/marketplace.json'
        descriptor.parent.mkdir(parents=True)
        descriptor.write_text(json.dumps({'name':'company-private', 'plugins':[
            {'name':startup.NAME, 'source':source}, {'name':'another-plugin'}]}))
        stream = io.BytesIO()
        with tarfile.open(fileobj=stream, mode='w') as archive:
            for path in sorted(market.rglob('*')):
                if path.is_file():
                    archive.add(path, arcname=str(path.relative_to(market)))
        host = startup.HostAdapter()
        host.git = Mock(side_effect=['a'*40+'\trefs/tags/v1.0.0', 'a'*40])
        host.command = Mock(side_effect=lambda args, **kwargs: stream.getvalue() if 'archive' in args else b'')
        self.addCleanup(host.discard)
        result = host.candidate(None, {**self.inventory, 'shared':True, 'package_source':source})
        self.assertEqual(result['bytes'], startup.source_bytes(plugin))

    def test_shared_upgrade_installs_only_verified_target_after_scoped_git_refresh(self):
        root = self.root / 'market'
        descriptor = root / '.agents/plugins/marketplace.json'
        descriptor.parent.mkdir(parents=True)
        source = {'source':'local','path':'./plugins/flow'}
        descriptor.write_text(json.dumps({'name':'company-private','plugins':[
            {'name':startup.NAME,'source':source}, {'name':'unrelated'}]}))
        target = root / 'plugins/flow'
        shutil.copytree(self.new, target)
        inventory = {**self.inventory, 'marketplace_root':str(root), 'source_type':'git',
                     'shared':True, 'package_source':source}
        candidate = {**self.candidate, 'descriptor_sha256':workspace.digest(descriptor.read_bytes())}
        config = self.root / 'config.toml'
        config.write_text('[marketplaces.company-private]\nsource_type = "git"\nsource = "'
                          + inventory['authority']+'"\n')
        refresh = ['codex','plugin','marketplace','upgrade','company-private','--json']
        add = ['codex','plugin','add',startup.NAME + '@company-private','--json']
        for scenario in ('success','bytes','descriptor','refresh-error','install-error','pin'):
            host = startup.HostAdapter(installed_root=self.old)
            commands = []
            def command(args, **options):
                if args == refresh:
                    commands.append(args)
                    staged = options['cwd'] / 'market'
                    shutil.copytree(root, staged)
                    if scenario == 'refresh-error':
                        raise startup.ExceptionStatus('offline-auth-or-host-unavailable')
                    return {'selectedMarketplaces':['company-private'],'upgradedRoots':[str(staged)],'errors':[]}
                self.assertEqual(args[0:2], ['codex','-c'])
                self.assertEqual(args[-4:], add[-4:])
                commands.append(add)
                if scenario == 'install-error':
                    raise startup.ExceptionStatus('offline-auth-or-host-unavailable')
                return {'name':startup.NAME,'pluginId':startup.NAME + '@company-private','marketplaceName':'company-private',
                        'version':'1.1.0','installedPath':str(self.new)}
            host.command = command
            expected = dict(candidate)
            if scenario == 'bytes':
                expected['bytes'] = {'wrong':'wrong'}
            if scenario == 'descriptor':
                expected['descriptor_sha256'] = 'wrong'
            if scenario == 'pin':
                config.write_text(config.read_text()+'ref = "v1.0.0"\n')
            with self.subTest(scenario=scenario), patch.dict(os.environ, {'CODEX_HOME':str(self.root)}):
                if scenario == 'success':
                    self.assertEqual(host.upgrade_shared(expected, inventory)['status'], 'updated')
                else:
                    with self.assertRaises(startup.ExceptionStatus):
                        host.upgrade_shared(expected, inventory)
                self.assertEqual(commands, [] if scenario == 'pin' else
                                 [refresh,add] if scenario in {'success','install-error'} else [refresh])

    @unittest.skipUnless(shutil.which('codex') and shutil.which('git'), 'local Codex and Git required')
    def test_installed_codex_upgrades_only_selected_shared_plugin(self):
        repo = self.root / 'git-market'
        market = repo / '.agents/plugins'
        market.mkdir(parents=True)
        names = (startup.NAME,'sibling')
        package(repo)
        for name in names:
            package(repo / 'plugins' / name, name=name)
        rows = [{'name':name,'source':{'source':'local','path':'./plugins/'+name},
                 'category':'Productivity','policy':{'installation':'AVAILABLE','authentication':'ON_INSTALL'}}
                for name in names]
        (market / 'marketplace.json').write_text(json.dumps({'name':'company-test','plugins':rows}))
        authority = 'https://example.invalid/figma-flow-fixture'
        home = self.root / 'codex'
        home.mkdir()
        def run(*args):
            return subprocess.run(args, cwd=repo, check=True, capture_output=True, timeout=30).stdout
        def release(tag):
            run('git','add','.')
            run('git','-c','user.name=Fixture','-c','user.email=test@example.invalid','commit','-qm',tag)
            run('git','tag',tag)
        with patch.dict(os.environ, {'CODEX_HOME':str(home), 'GIT_CONFIG_GLOBAL':os.devnull, 'GIT_CONFIG_NOSYSTEM':'1',
                        'GIT_CONFIG_COUNT':'2',
                        'GIT_CONFIG_KEY_1':'url.'+repo.resolve().as_uri()+'.insteadOf',
                        'GIT_CONFIG_VALUE_1':'https://github.com/jonsoku-dev/draftmaru.git',
                        'GIT_CONFIG_KEY_0':'url.'+repo.resolve().as_uri()+'.insteadOf',
                        'GIT_CONFIG_VALUE_0':authority, 'GIT_ALLOW_PROTOCOL':'file'}):
            run('git','init','-q')
            release('v1.0.0')
            run('codex','plugin','marketplace','add',authority,'--json')
            installed = [json.loads(run('codex','plugin','add',name+'@company-test','--json')) for name in names]
            original, sibling = [Path(row['installedPath']) for row in installed]
            registered_config = (home/'config.toml').read_bytes()
            old_bytes = startup.source_bytes(original)
            sibling_bytes = startup.source_bytes(sibling)
            for path in ('plugin.json','.codex-plugin/plugin.json'):
                (repo/path).write_text(json.dumps({'name':startup.NAME,'version':'1.1.0'}))
            package(repo / 'plugins' / startup.NAME, '1.1.0')
            package(repo / 'plugins/sibling', '1.9.0', name='sibling')
            release('v1.1.0')
            host = startup.HostAdapter(installed_root=original)
            host.native = Mock(return_value={'status':'files-current','loaded':'unverified'})
            # The marketplace is not the original's, so its newer tag is only reported until --strict-source asks for it.
            notice = startup.require(host, workspace_path=self.root, figma_access='allowed')['codex']
            self.assertEqual((notice['reason'], notice['latest_tag']), ('distributor-version', 'v1.1.0'), notice)
            self.assertEqual(startup.source_bytes(original), old_bytes)
            receipt = startup.require(host, workspace_path=self.root, figma_access='allowed', strict_source=True)
            self.assertEqual(receipt.get('reason'), 'restart-updated-package', receipt)
            result = receipt['codex']
            self.assertEqual(result['version'], '1.1.0')
            self.assertEqual(startup.source_bytes(result['installedPath']), startup.source_bytes(repo/'plugins'/startup.NAME))
            self.assertEqual(startup.source_bytes(result['recovery']['recovery_source']), old_bytes)
            self.assertEqual(startup.source_bytes(sibling), sibling_bytes)
            self.assertEqual((home/'config.toml').read_bytes(), registered_config)
            current = json.loads(run('codex','plugin','list','--marketplace','company-test','--json'))
            self.assertEqual({row['name']:row['version'] for row in current['installed']},
                             {startup.NAME:'1.1.0','sibling':'1.0.0'})

            updated = startup.HostAdapter(installed_root=result['installedPath'])
            updated.native = Mock(return_value={'status':'files-current','loaded':'current-self-reported',
                'server_online':True,'runtime':{'version':'1.1.0','implementation':'a'*64,'generation':'b'*32}})
            check = dict(apply=False, workspace_path=self.root, figma_access='allowed')
            self.assertEqual(startup.require(updated, **check)['status'], 'ready-unverified-source')
            stale = startup.require(updated, **check, strict_source=True)
            self.assertEqual(stale['status'], 'blocked')
            self.assertEqual(stale['codex']['reason'], 'registered-marketplace-target-stale')
            self.assertIn('marketplace upgrade company-test', stale['codex']['diagnostic']['action'])
            self.assertEqual(startup.source_bytes(sibling), sibling_bytes)
            run('codex','plugin','marketplace','upgrade','company-test','--json')
            aligned = startup.require(updated, **check)
            self.assertEqual(aligned['status'], 'ready', aligned)
            self.assertEqual(aligned['codex']['marketplace_target'], 'current')
            self.assertEqual(aligned['codex']['upstream'], {'status':'not-required', 'authority':authority})
            opted_in = startup.require(updated, **check, strict_source=True)
            self.assertEqual(opted_in['status'], 'ready', opted_in)
            self.assertEqual(opted_in['codex']['upstream']['version'], '1.1.0')
            copied = self.root / 'extracted-same-version'
            shutil.copytree(result['installedPath'], copied)
            clone = startup.HostAdapter(installed_root=copied)
            clone.native = updated.native
            rejected = startup.require(clone, **check)
            self.assertEqual(rejected['status'], 'blocked')
            self.assertEqual(rejected['codex']['reason'], 'installed-path-unverified')

    def test_required_cli_offline_is_nonzero_and_redacted(self):
        bin_dir = self.root / 'bin'
        bin_dir.mkdir()
        outcome = subprocess.run([sys.executable, '-B', startup.__file__, 'require', '--figma-access',
                                  'allowed', '--workspace', str(self.root)],
                                 env={**os.environ, 'PATH':str(bin_dir)}, capture_output=True, timeout=10)
        self.assertEqual(outcome.returncode, 1)
        receipt = json.loads(outcome.stdout)
        self.assertEqual(receipt['status'], 'blocked')
        self.assertEqual(receipt['codex']['diagnostic']['stage'], 'codex-plugin-list')

    def test_failed_local_upgrade_restores_exact_original_and_never_claims_current(self):
        host = startup.HostAdapter()
        count = 0
        def command(args, **_kwargs):
            nonlocal count
            if args[:3] == ['codex','plugin','add']:
                count += 1
                if count == 1:
                    raise startup.ExceptionStatus('offline-auth-or-host-unavailable')
                return {'pluginId':startup.NAME + '@company-private','installedPath':str(self.old)}
            return {}
        host.command = Mock(side_effect=command)
        with self.assertRaisesRegex(startup.ExceptionStatus,'update-failed-restored-original'):
            host.upgrade(self.candidate,{**self.inventory,'source_type':'local'})
        self.assertEqual(count,2)
        self.assertEqual(host.recovery['old_source'],str(self.old))

    def test_git_upgrade_refuses_before_removal_without_exact_offline_recovery(self):
        host = startup.HostAdapter()
        host.command = Mock(side_effect=AssertionError('Git recovery was not proven before removal'))
        with self.assertRaisesRegex(startup.ExceptionStatus,'exact-git-recovery-unavailable'):
            host.upgrade(self.candidate,{**self.inventory,'source_type':'git'})
        host.command.assert_not_called()
        self.assertTrue((self.old / 'plugin.json').exists())

    def test_independent_snapshot_restores_after_host_removes_original_source(self):
        host = startup.HostAdapter()
        old_bytes = startup.source_bytes(self.old)
        adds = 0
        restore_source = None
        def command(args, **_kwargs):
            nonlocal adds, restore_source
            if args[:4] == ['codex','plugin','marketplace','remove'] and self.old.exists():
                snapshot = Path(host.recovery['recovery_source'])
                self.assertEqual(startup.source_bytes(snapshot),old_bytes)
                self.assertNotEqual(snapshot.resolve(),self.old.resolve())
                shutil.rmtree(self.old)
            if args[:4] == ['codex','plugin','marketplace','add']:
                restore_source = Path(args[4])
            if args[:3] == ['codex','plugin','add']:
                adds += 1
                if adds == 1:
                    raise startup.ExceptionStatus('offline-auth-or-host-unavailable')
                return {'pluginId':startup.NAME + '@company-private','installedPath':str(restore_source)}
            return {}
        host.command = Mock(side_effect=command)
        with self.assertRaisesRegex(startup.ExceptionStatus,'update-failed-restored-original'):
            host.upgrade(self.candidate,self.inventory)
        self.assertFalse(self.old.exists())
        self.assertEqual(startup.source_bytes(restore_source),old_bytes)
        record = workspace.read(restore_source.parent / 'recovery.json',private=True)
        self.assertEqual(record['name'],startup.NAME)
        self.assertEqual(record['authority'],self.inventory['authority'])
        self.assertEqual(record['source_sha256'],workspace.digest(workspace.encode(old_bytes)))

    def test_git_failures_restore_independent_bytes_when_old_cache_is_deleted(self):
        for failure in ('marketplace-add','plugin-add'):
            with self.subTest(failure=failure):
                old = package(self.root / ('git-old-' + failure))
                (old / '.git').mkdir()
                old_bytes = startup.source_bytes(old)
                host = startup.HostAdapter()
                host.git = Mock(side_effect=['',self.inventory['authority'],'a'*40])
                inventory = {**self.inventory,'marketplace_root':str(old),'installedPath':str(old),'source_type':'git'}
                restore_source = None
                def command(args, **_kwargs):
                    nonlocal restore_source
                    if args[:3] == ['codex','plugin','remove'] and old.exists():
                        snapshot = Path(host.recovery['recovery_source'])
                        self.assertEqual(startup.source_bytes(snapshot),old_bytes)
                        shutil.rmtree(old)
                    if args[:4] == ['codex','plugin','marketplace','add']:
                        if args[4] == self.candidate['authority']:
                            if failure == 'marketplace-add':
                                raise startup.ExceptionStatus('offline-auth-or-host-unavailable')
                        else:
                            restore_source = Path(args[4])
                    if args[:3] == ['codex','plugin','add']:
                        if restore_source is None:
                            raise startup.ExceptionStatus('offline-auth-or-host-unavailable')
                        return {'pluginId':startup.NAME + '@company-private','installedPath':str(restore_source)}
                    return {}
                host.command = Mock(side_effect=command)
                with self.assertRaisesRegex(startup.ExceptionStatus,'update-failed-restored-original'):
                    host.upgrade(self.candidate,inventory)
                self.assertFalse(old.exists())
                self.assertEqual(startup.source_bytes(restore_source),old_bytes)
                self.assertEqual(host.recovery['original_source_type'],'git')
                self.assertEqual(host.recovery['restored_source_type'],'local')
                record = workspace.read(restore_source.parent / 'recovery.json',private=True)
                self.assertEqual(record['original_ref'],'a'*40)
                self.assertEqual(record['authority'],self.inventory['authority'])
                inventory_reader = startup.HostAdapter(installed_root=restore_source)
                inventory_reader.command = Mock(side_effect=[{'installed':[{'pluginId':startup.NAME + '@company-private',
                    'name':startup.NAME,'marketplaceName':'company-private','installed':True,'version':'1.0.0'}]},
                    {'marketplaces':[{'name':'company-private','root':str(restore_source),
                        'marketplaceSource':{'sourceType':'local','source':str(restore_source)}}]}])
                recovered = inventory_reader.inventory()
                self.assertEqual(recovered['authority'],self.inventory['authority'])
                self.assertEqual(recovered['source_type'],'local')

    def test_absent_marketplace_cleanup_cannot_skip_verified_snapshot_restore(self):
        for source_type in ('local','git'):
            for corrupt in (False,True):
                with self.subTest(source_type=source_type,corrupt=corrupt):
                    old = package(self.root / ('absent-old-' + source_type + str(corrupt)))
                    if source_type == 'git':
                        (old / '.git').mkdir()
                    old_bytes = startup.source_bytes(old)
                    host = startup.HostAdapter()
                    host.git = Mock(side_effect=['',self.inventory['authority'],'a'*40])
                    state = {'registered':True,'source':old,'absent_removes':0,'snapshot_adds':0}
                    installed = self.root / ('restored-' + source_type + str(corrupt))
                    def command(args, **_kwargs):
                        if args[:4] == ['codex','plugin','marketplace','remove']:
                            if not state['registered']:
                                state['absent_removes'] += 1
                                raise startup.ExceptionStatus('offline-auth-or-host-unavailable')
                            state['registered'] = False
                        if args[:4] == ['codex','plugin','marketplace','add']:
                            snapshot = Path(host.recovery['recovery_source'])
                            if args[4] != str(snapshot):
                                raise startup.ExceptionStatus('offline-auth-or-host-unavailable')
                            state.update(registered=True,source=snapshot)
                            state['snapshot_adds'] += 1
                        if args[:3] == ['codex','plugin','add']:
                            self.assertTrue(state['registered'])
                            shutil.copytree(state['source'],installed)
                            if corrupt:
                                (installed / 'runtime.py').write_text('corrupted')
                            return {'pluginId':startup.NAME + '@company-private','installedPath':str(installed)}
                        return {}
                    host.command = Mock(side_effect=command)
                    reason = 'update-failed-recovery-required' if corrupt else 'update-failed-restored-original'
                    with self.assertRaisesRegex(startup.ExceptionStatus,reason):
                        host.upgrade(self.candidate,{**self.inventory,'source_type':source_type,
                            'marketplace_root':str(old),'installedPath':str(old)})
                    self.assertEqual(state['absent_removes'],1)
                    self.assertEqual(state['snapshot_adds'],1)
                    self.assertEqual(startup.source_bytes(host.recovery['recovery_source']),old_bytes)
                    if corrupt:
                        self.assertNotIn('restored_source_type',host.recovery)
                    else:
                        self.assertEqual(startup.source_bytes(installed),old_bytes)
                        self.assertEqual(host.recovery['restored_source_type'],'local')

    def test_registered_release_and_recovery_survive_disposable_temp_cleanup(self):
        ordinary_temp = self.root / 'ordinary-temp'
        old = package(ordinary_temp / 'old')
        release = package(ordinary_temp / 'release','1.1.0')
        (release / 'runtime.py').chmod(0o700)
        old_bytes, new_bytes = startup.source_bytes(old), startup.source_bytes(release)
        host = startup.HostAdapter()
        host.temporary = ordinary_temp
        registered_source = None
        installed = self.root / 'durable-installed'
        def command(args, **_kwargs):
            nonlocal registered_source
            if args[:4] == ['codex','plugin','marketplace','add']:
                registered_source = Path(args[4])
            if args[:3] == ['codex','plugin','add']:
                shutil.copytree(registered_source,installed)
                return {'pluginId':startup.NAME + '@company-private','name':startup.NAME,
                    'marketplaceName':'company-private','version':'1.1.0','installedPath':str(installed)}
            return {}
        host.command = Mock(side_effect=command)
        result = host.upgrade({**self.candidate,'path':str(release),'bytes':new_bytes},
            {**self.inventory,'marketplace_root':str(old),'installedPath':str(old)})
        host.discard()
        self.assertFalse(ordinary_temp.exists())
        state = self.root / 'state' / host.name / 'plugin-updates'
        recovery = Path(host.recovery['recovery_source'])
        self.assertTrue(registered_source.resolve().is_relative_to(state.resolve()))
        self.assertTrue(recovery.resolve().is_relative_to(state.resolve()))
        self.assertEqual(Path(result['source']),registered_source)
        self.assertEqual(startup.source_bytes(registered_source),new_bytes)
        self.assertEqual(startup.source_bytes(recovery),old_bytes)
        self.assertEqual(startup.source_bytes(installed),new_bytes)
        for path in [state.parent,state,*state.rglob('*')]:
            self.assertEqual(path.stat().st_mode & 0o777,0o700 if path.is_dir() or path.stat().st_mode & 0o100 else 0o600)
        self.assertEqual((registered_source / 'runtime.py').stat().st_mode & 0o777,0o700)

    def test_durable_state_defaults_to_runtime_home_and_rejects_relative_xdg(self):
        host = startup.HostAdapter()
        with patch.dict(os.environ,{'XDG_STATE_HOME':''}), patch.object(startup.Path,'home',return_value=self.root / 'runtime-home'):
            directory, snapshot = host.retain(self.old,'recovery-',startup.source_bytes(self.old))
        expected = self.root / 'runtime-home/.local/state' / host.name / 'plugin-updates'
        self.assertEqual(directory.parent,expected)
        self.assertEqual(startup.source_bytes(snapshot),startup.source_bytes(self.old))
        with patch.dict(os.environ,{'XDG_STATE_HOME':'relative-state'}), patch.object(workspace,'private_dir',
                side_effect=AssertionError('Relative state attempted a filesystem mutation')):
            with self.assertRaisesRegex(startup.ExceptionStatus,'private-state-unverified'):
                host.retain(self.old,'recovery-',startup.source_bytes(self.old))

    def test_read_only_candidate_check_never_creates_retained_state(self):
        self.adapter()  # an install from the original
        host = startup.HostAdapter()
        host.inventory = Mock(return_value=self.inventory)
        host.candidate = Mock(return_value=self.candidate)
        result = startup.ensure(host,apply=False,figma_access='forbidden')
        self.assertEqual(result['codex']['status'],'update-available')
        self.assertFalse((self.root / 'state').exists())

    def test_failed_restore_retains_verified_independent_source(self):
        host = startup.HostAdapter()
        old_bytes = startup.source_bytes(self.old)
        host.command = Mock(side_effect=startup.ExceptionStatus('offline-auth-or-host-unavailable'))
        with self.assertRaisesRegex(startup.ExceptionStatus,'update-failed-recovery-required'):
            host.upgrade(self.candidate,self.inventory)
        self.assertEqual(startup.source_bytes(host.recovery['recovery_source']),old_bytes)

    def test_all_package_exceptions_skip_native_writes_and_forbidden_skips_all_calls(self):
        for phase, reason in (('inventory','unknown-source'),('candidate','offline-auth-or-host-unavailable'),
                              ('candidate','dirty-development-source'),('upgrade','update-failed-recovery-required')):
            for access in ('allowed','forbidden'):
                with self.subTest(phase=phase,reason=reason,access=access):
                    adapter = self.adapter()
                    getattr(adapter,phase).side_effect = startup.ExceptionStatus(reason)
                    result = startup.ensure(adapter,figma_access=access,workspace_path=self.root / 'workspace')
                    self.assertEqual(result['codex']['status'],'exception')
                    self.assertFalse(any(call.args[1] is True for call in adapter.native.call_args_list))
                    if access == 'forbidden':
                        adapter.native.assert_not_called()
        for kind in ('pin','shared','returned-exception'):
            with self.subTest(kind=kind):
                adapter = self.adapter()
                if kind == 'shared':
                    adapter.inventory.return_value = {**self.inventory,'shared':True}
                if kind == 'returned-exception':
                    adapter.upgrade.return_value = {'status':'exception','reason':'update-failed'}
                result = startup.ensure(adapter,pin='1.0.0' if kind == 'pin' else None,
                    figma_access='allowed',workspace_path=self.root / 'workspace')
                self.assertEqual(result['native']['reason'],'package-update-unverified')
                self.assertFalse(any(call.args[1] is True for call in adapter.native.call_args_list))

    def test_only_verified_current_or_updated_admits_native_writes(self):
        for status in ('current','updated'):
            with self.subTest(status=status):
                adapter = self.adapter()
                if status == 'current':
                    adapter.candidate.return_value = {**self.candidate,'version':'1.0.0',
                        'bytes':startup.source_bytes(self.old)}
                adapter.native.return_value = {'status':'files-current','loaded':'unverified'}
                result = startup.ensure(adapter,figma_access='allowed',workspace_path=self.root / 'workspace')
                self.assertEqual(result['codex']['status'],status)
                adapter.native.assert_called_with(self.root / 'workspace',True)

    def test_active_native_preflight_blocks_package_update(self):
        adapter = self.adapter()
        adapter.native.side_effect = startup.ExceptionStatus('active-or-uncertain-native-operation')
        result = startup.ensure(adapter,figma_access='allowed',workspace_path=self.root / 'workspace')
        self.assertEqual(result['codex']['reason'],'native-ownership-or-inputs-unverified')
        adapter.candidate.assert_not_called()
        adapter.upgrade.assert_not_called()

    def load_company_fork(self):
        fork = package(self.root / 'company-fork', name='example-catalog-figma')
        (fork / 'tools').mkdir()
        entrypoint = fork / 'tools/plugin_startup.py'
        shutil.copyfile(startup.__file__,entrypoint)
        spec = importlib.util.spec_from_file_location('company_startup',entrypoint)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module, fork

    def test_invoked_company_fork_targets_only_its_matching_installed_name(self):
        module, fork = self.load_company_fork()
        host = module.HostAdapter()
        self.assertEqual(module.NAME,'example-catalog-figma')
        self.assertEqual(host.name,'example-catalog-figma')
        host.command = Mock(side_effect=[{'installed':[{'pluginId':'example-catalog-figma@company-private',
            'name':'example-catalog-figma','marketplaceName':'company-private','installed':True,'version':'1.0.0'}]},
            {'marketplaces':[{'name':'company-private','root':str(fork),'marketplaceSource':{
                'sourceType':'git','source':'git@company.example:team/example-catalog-figma.git'}}]}])
        inventory = host.inventory()
        self.assertEqual(Path(inventory['installedPath']).resolve(),fork.resolve())
        release = package(self.root / 'company-release','1.1.0','example-catalog-figma')
        installed = self.root / 'company-installed'
        def command(args, **_kwargs):
            if args[:3] == ['codex','plugin','add']:
                shutil.copytree(release,installed)
                return {'pluginId':'example-catalog-figma@company-private','name':'example-catalog-figma',
                    'marketplaceName':'company-private','version':'1.1.0','installedPath':str(installed)}
            return {}
        host.command = Mock(side_effect=command)
        result = host.upgrade({'path':str(release),'version':'1.1.0','bytes':module.source_bytes(release),
            'authority':'ssh://git@company.example/team/example-catalog-figma','tag':'v1.1.0'},{**inventory,'source_type':'local'})
        self.assertEqual(result['status'],'updated')
        targets = [call.args[0][3] for call in host.command.call_args_list if call.args[0][:3] in (
            ['codex','plugin','remove'],['codex','plugin','add'])]
        self.assertEqual(targets,['example-catalog-figma@company-private']*2)

    def test_company_fork_rejects_wrong_candidate_name_before_any_host_mutation(self):
        module, _fork = self.load_company_fork()
        host = module.HostAdapter()
        host.command = Mock(side_effect=AssertionError('Wrong candidate reached host'))
        with self.assertRaisesRegex(module.ExceptionStatus,'package-identity-mismatch'):
            host.upgrade(self.candidate,self.inventory)
        host.command.assert_not_called()
        manifests = self.root / 'company-fork/.codex-plugin/plugin.json'
        manifests.write_text(json.dumps({'name':startup.NAME,'version':'1.0.0'}))
        with self.assertRaisesRegex(module.ExceptionStatus,'package-identity-mismatch'):
            module.package_identity(self.root / 'company-fork')

    def test_recorded_scp_git_authority_normalizes_without_guessing_or_credentials(self):
        expected = 'ssh://git@company.example/TEAM/private-plugin'
        self.assertEqual(startup.authority('git@COMPANY.EXAMPLE:TEAM/private-plugin.git'),expected)
        self.assertEqual(startup.authority('ssh://git@company.example/TEAM/private-plugin.git'),expected)
        for value in ('git@host:team/repo?token=secret','git@host:team/repo#secret',
                      'git:secret@host:team/repo','git@host:../repo','git@host:team/ghp_secret',
                      'ssh://git:secret@host/team/repo','ssh://git@host/team/repo?token=secret',
                      'ssh://git@host/team/github_pat_secret','https:///team/repo'):
            with self.subTest(value=value), self.assertRaises(startup.ExceptionStatus):
                startup.authority(value)

    def test_command_errors_never_return_credentials(self):
        runner = Mock(return_value=subprocess.CompletedProcess([],1,b'token=private',b'Bearer private'))
        host = startup.HostAdapter(runner=runner)
        with self.assertRaisesRegex(startup.ExceptionStatus,'^offline-auth-or-host-unavailable$'):
            host.command(['codex','plugin','list','--json'])

    def test_root_marketplace_git_metadata_requires_actual_install_path(self):
        installed = self.root / 'plugins/cache/company-private' / startup.NAME / '1.0.0'
        installed.parent.mkdir(parents=True)
        shutil.copytree(self.old, installed)
        (installed / '.git').mkdir()
        (self.old / '.git').mkdir()
        row = {'pluginId':startup.NAME + '@company-private', 'name':startup.NAME, 'installed':True,
               'marketplaceName':'company-private', 'version':'1.0.0'}
        market = {'name':'company-private', 'root':str(self.old), 'marketplaceSource':{
            'sourceType':'git', 'source':'https://company.example/market'}}
        with patch.dict(os.environ, {'CODEX_HOME':str(self.root)}):
            for path in (installed, self.old):
                host = startup.HostAdapter(installed_root=path)
                host.command = Mock(side_effect=[{'installed':[row]}, {'marketplaces':[market]}])
                if path == installed:
                    self.assertEqual(host.inventory()['installedPath'], str(installed))
                else:
                    with self.assertRaisesRegex(startup.ExceptionStatus, 'development-checkout'):
                        host.inventory()

    def test_grounded_host_inventory_and_shared_marketplace_exception(self):
        installed = [{'pluginId':startup.NAME + '@company-private','name':startup.NAME,'marketplaceName':'company-private',
            'version':'1.0.0','installed':True}]
        host = startup.HostAdapter(installed_root=self.old)
        host.command = Mock(side_effect=[{'installed':installed,'available':[]},{'marketplaces':[
            {'name':'company-private','root':str(self.old),'marketplaceSource':{'sourceType':'local','source':str(self.old)}}]}])
        self.assertEqual(host.inventory()['installedPath'],str(self.old))
        self.assertIsNone(host.authority_url)

    def test_native_claimed_uncertain_and_legacy_are_exceptions_without_publication(self):
        root = self.root / 'workspace'
        assigned = self.root / 'assigned.json'
        assigned.write_text('{"id":"12345"}')
        workspace.init(root,assigned)
        control = root / '.control/requests'
        (root / '.control').mkdir(mode=0o700)
        control.mkdir(mode=0o700)
        for state in ('claimed','pending','uncertain'):
            workspace.atomic(control / 'request.json',workspace.encode({'schema':'figma-flow-control-v1','state':state}))
            with patch.object(workspace,'publish',side_effect=AssertionError('published active task')):
                result = startup.ensure(self.adapter_for_native(),figma_access='allowed',workspace_path=root)
                with self.assertRaisesRegex(startup.ExceptionStatus,'active-or-uncertain-native-operation'):
                    startup.HostAdapter().native(root,False)
            self.assertEqual(result['native']['status'],'exception')
        (control / 'request.json').unlink()
        prepared = workspace.prepare(root,'read','Read','discover',['--file-key','fixturefile','--page-id','12:1'])
        catalogue = workspace.current(root)
        del catalogue['tasks'][0]['generator_args']
        workspace.publish(root,catalogue)
        with self.assertRaisesRegex(startup.ExceptionStatus,'legacy-task-requires-admission'):
            startup.HostAdapter().native(root,False)

    def test_wrong_serve_build_cannot_attest_loaded_runtime(self):
        from figma_control import readiness
        root = self.root / 'workspace'
        assigned = self.root / 'assigned.json'
        assigned.write_text('{"id":"12345"}')
        workspace.init(root, assigned)
        host = startup.HostAdapter()
        runtime = workspace.current(root)['runtime']
        value = {**readiness(), 'native_status':'current-self-reported',
                 'observed_native':runtime, 'expected_native':runtime}
        host._probe_live_runtime = Mock(return_value=value)
        self.assertEqual(host.native(root, False)['runtime'], runtime)
        for field in ('implementation', 'schema', 'protocol', 'version', 'expected_native'):
            host._probe_live_runtime.return_value = {**value, field:'wrong'}
            result = host.native(root, False)
            self.assertNotIn('runtime', result)
            self.assertTrue(result['action'])

    def test_only_matching_read_scope_can_verify_current_native_during_uncertainty(self):
        root = self.root / 'workspace'
        assigned = self.root / 'assigned.json'
        assigned.write_text('{"id":"12345"}')
        workspace.init(root, assigned)
        requests = root / '.control/requests'
        requests.parent.mkdir(mode=0o700)
        requests.mkdir(mode=0o700)
        record = {'schema':'figma-flow-control-v1', 'state':'uncertain','operation':'apply',
                  'file_key':'fixturefile','page_id':'12:1'}
        request = requests / 'request.json'
        workspace.atomic(request,workspace.encode(record))
        host = startup.HostAdapter()
        for scope in (None, ('fixturefile','12:2')):
            host.recovery_scope = scope
            with self.assertRaisesRegex(startup.ExceptionStatus,'active-or-uncertain'):
                host.native(root,False)
        host.recovery_scope = ('fixturefile','12:1')
        self.assertEqual(host.native(root,False)['status'],'files-current')
        with self.assertRaisesRegex(startup.ExceptionStatus,'active-or-uncertain'):
            host.native(root,True)
        workspace.atomic(request,workspace.encode({**record,'state':'pending'}))
        with self.assertRaisesRegex(startup.ExceptionStatus,'active-or-uncertain'):
            host.native(root,False)

    def test_current_native_checks_respect_independent_file_queues(self):
        root = self.root / 'workspace'
        assigned = self.root / 'assigned.json'
        assigned.write_text('{"id":"12345"}')
        workspace.init(root, assigned)
        requests = root / '.control/requests'
        requests.parent.mkdir(mode=0o700)
        requests.mkdir(mode=0o700)
        host = startup.HostAdapter()
        host.file_key = 'fileA'
        for state in ('pending', 'claimed', 'uncertain'):
            for key in ('fileA', None, 'fileB'):
                with self.subTest(state=state, key=key):
                    request = {'schema':'figma-flow-control-v1','operation':'apply','state':state,'file_key':key}
                    workspace.atomic(requests/'active.json',workspace.encode(request))
                    if key == 'fileB':
                        self.assertEqual(host.native(root,False)['status'], 'files-current')
                    else:
                        with self.assertRaisesRegex(startup.ExceptionStatus,'active-or-uncertain'):
                            host.native(root,False)
                    with self.assertRaisesRegex(startup.ExceptionStatus,'active-or-uncertain'):
                        host.native(root,True)

    def test_native_check_is_read_only_and_replays_stale_task_generators(self):
        root = self.root / 'workspace'
        assigned = self.root / 'assigned.json'
        assigned.write_text('{"id":"12345"}')
        workspace.init(root,assigned)
        workspace.prepare(root,'read','Read','discover',['--file-key','fixturefile','--page-id','12:1'])
        catalogue = workspace.current(root)
        catalogue['tasks'][0]['generator_sha256'] = '0'*64
        workspace.publish(root,catalogue)
        (root / '.workspace.lock').unlink()
        snapshot = {str(p.relative_to(root)):p.read_bytes() for p in root.rglob('*') if p.is_file()}
        host = startup.HostAdapter()
        self.assertEqual(host.native(root,False)['status'],'update-available')
        self.assertEqual(snapshot,{str(p.relative_to(root)):p.read_bytes() for p in root.rglob('*') if p.is_file()})
        self.assertEqual(host.native(root,True)['status'],'files-updated')
        self.assertEqual(workspace.current(root)['tasks'][0]['generator_sha256'], workspace.trusted_sources())

    def batch_workspace(self, name):
        root = self.root / name
        assigned = self.root / f'{name}-assigned.json'
        assigned.write_text('{"id":"12345"}')
        workspace.init(root, assigned)
        first = workspace.prepare(root, 'read-a', 'Read A', 'discover',
            ['--file-key', 'fixturefilea', '--page-id', '12:1'])
        first_task = next(row for row in workspace.current(root)['tasks'] if row['key'] == 'read-a')
        dependency = {'task_key': first_task['key'], 'revision': first_task['revision'],
            'relation': 'uses-output', 'artifact': 'code.js',
            'artifact_sha256': first_task['artifact_hashes']['code.js']}
        workspace.prepare(root, 'read-b', 'Read B', 'discover',
            ['--file-key', 'fixturefileb', '--page-id', '12:2'], depends_on=[dependency])
        workspace.prepare(root, 'read-c', 'Read C', 'discover',
            ['--file-key', 'fixturefilec', '--page-id', '12:3'])
        catalogue = workspace.current(root)
        stale = [{**row, 'generator_sha256': '0' * 64} for row in catalogue['tasks']]
        workspace.publish(root, {**catalogue, 'tasks': stale})
        return root

    def test_a_refresh_after_an_update_leaves_nothing_for_a_second_reopening(self):
        root = self.batch_workspace('refresh')
        result = workspace.refresh(root, alias='Team')
        self.assertEqual((result['alias'], result['tasks']), ('Team', 3))
        self.assertNotIn('stale_tasks', result)
        self.assertEqual({row['generator_sha256'] for row in workspace.current(root)['tasks']}, {workspace.trusted_sources()})
        with patch.object(startup.HostAdapter, '_probe_live_runtime', return_value=None):
            self.assertEqual(startup.HostAdapter().native(root, True)['status'], 'files-current')
        self.assertEqual(workspace.current(root)['generation'], result['generation'])

    def edit_workspace(self, name, keys):
        root, assigned = self.root / name, self.root / f'{name}-assigned.json'
        assigned.write_text('{"id":"12345"}')
        workspace.init(root, assigned)
        plans = {}
        for number, key in enumerate(keys, 1):
            plans[key] = self.root / f'{name}-{key}.json'
            plans[key].write_text(json.dumps({'schema': 'figma-flow-native-edit-plan-v1', 'file_key': 'fixturefile', 'page_id': '12:1',
                                              'edits': [{'node_id': f'13:{number}', 'field': 'paddingLeft', 'before': 12, 'after': 20}]}))
            workspace.prepare(root, key, key, 'native-edit', ['--plan', str(plans[key])], infer_thread=False)
        catalogue = workspace.current(root)
        workspace.publish(root, {**catalogue, 'tasks': [{**row, 'generator_sha256': '0' * 64} for row in catalogue['tasks']]})
        return root, plans

    def test_a_refresh_goes_on_when_the_input_of_a_task_changed_or_is_gone(self):
        root, plans = self.edit_workspace('refresh-kept', ('edited', 'deleted', 'same'))
        plans['edited'].write_text(plans['edited'].read_text().replace('20', '24'))
        plans['deleted'].unlink()
        result = workspace.refresh(root)
        self.assertEqual(result['stale_tasks'], {'edited': 'Its inputs changed', 'deleted': f'An input is missing: {plans["deleted"].resolve()}'})
        self.assertIn('retire', result['action'])
        rows = {row['key']: row for row in workspace.current(root)['tasks']}
        self.assertEqual({key: row['generator_sha256'] == workspace.trusted_sources() for key, row in rows.items()},
                         {'edited': False, 'deleted': False, 'same': True})
        # Other work goes on, and the startup check names the tasks without another reopening.
        with patch.object(startup.HostAdapter, '_probe_live_runtime', return_value=None):
            native = startup.HostAdapter().native(root, True)
        self.assertEqual((native['status'], sorted(native['stale_tasks'])), ('files-current', ['deleted', 'edited']))
        self.assertEqual(workspace.current(root)['generation'], result['generation'])
        self.assertEqual(sorted(control.setup_status(root)['stale_tasks']), ['deleted', 'edited'])
        # A task that was kept cannot be started.
        control.enable(root, 49198)
        with self.assertRaisesRegex(control.ControlDiagnostic, 'Source inputs changed'):
            control.enqueue(root, 'edited', 'apply', 'fixturefile', '12:1', rows['edited']['revision'], 5)
        # A later refresh takes it up again when its input is back, and the other one can be removed.
        plans['edited'].write_text(plans['edited'].read_text().replace('24', '20'))
        self.assertEqual(list(workspace.refresh(root)['stale_tasks']), ['deleted'])
        selection = self.root / 'retire.json'
        selection.write_text(json.dumps({'schema': 'figma-flow-workspace-retirement-v1', 'tasks': [{'key': 'deleted', 'revision': rows['deleted']['revision']}]}))
        workspace.retire(root, selection)
        self.assertNotIn('stale_tasks', workspace.refresh(root))

    def test_a_refresh_keeps_only_the_task_that_this_version_refuses(self):
        root, plans = self.edit_workspace('refresh-refused', ('fine', 'refused'))
        generate = workspace.generate

        def refuse(kind, args, *rest):
            if str(plans['refused'].resolve()) in args:
                raise ValueError('Trusted generator rejected the task')
            return generate(kind, args, *rest)
        with patch.object(workspace, 'generate', side_effect=refuse):
            with self.assertRaisesRegex(startup.ExceptionStatus, '^prepared-tasks-need-refresh$') as raised:
                startup.HostAdapter().native(root, True)
            self.assertIn('refresh --workspace', raised.exception.diagnostic['action'])
            self.assertEqual(workspace.refresh(root)['stale_tasks'], {'refused': 'Trusted generator rejected the task'})
        with patch.object(startup.HostAdapter, '_probe_live_runtime', return_value=None):
            self.assertEqual(startup.HostAdapter().native(root, True)['stale_tasks'], ['refused'])

    @staticmethod
    def workspace_snapshot(root):
        return {str(path.relative_to(root)): ('dir', path.stat().st_mode & 0o777) if path.is_dir()
            else ('file', path.stat().st_mode & 0o777, path.read_bytes()) for path in sorted(root.rglob('*'))}

    def test_native_upgrade_replays_three_tasks_and_publishes_once_without_replacing_backups(self):
        root = self.batch_workspace('batch-replay')
        before = workspace.current(root)
        old_generation = root / '.generations' / before['generation']
        old_generation_code = (old_generation / 'code.js').read_bytes()
        old_tasks = {row['key']: dict(row) for row in before['tasks']}
        old_artifacts = {key: workspace.task_artifacts(root, row) / 'code.js'
            for key, row in old_tasks.items()}
        old_bytes = {key: path.read_bytes() for key, path in old_artifacts.items()}
        old_dependency = old_tasks['read-b']['depends_on'][0]

        new_implementation = 'f' * 64
        with patch.object(workspace, 'trusted_sources', return_value=new_implementation):
            with patch.object(workspace, 'generate', wraps=workspace.generate) as generate, \
                    patch.object(workspace, 'publish', wraps=workspace.publish) as publish:
                result = startup.HostAdapter().native(root, True)
                self.assertEqual(generate.call_count, 3)
                self.assertEqual(publish.call_count, 1)
                self.assertEqual(result['status'], 'files-updated')
                self.assertEqual(result['replayed_tasks'], 3)

        after = workspace.current(root)
        self.assertNotEqual(after['generation'], before['generation'])
        self.assertTrue(old_generation.is_dir())
        self.assertEqual((old_generation / 'code.js').read_bytes(), old_generation_code)
        current_by_key = {row['key']: row for row in after['tasks']}
        for key, row in old_tasks.items():
            self.assertNotEqual(current_by_key[key]['revision'], row['revision'])
            self.assertTrue((root / row['artifact_dir']).is_dir())
            self.assertEqual(old_artifacts[key].read_bytes(), old_bytes[key])
        self.assertEqual(current_by_key['read-b']['depends_on'][0], old_dependency)
        retained = {(row['key'], row['revision']) for row in after['dependency_artifacts']}
        self.assertIn(('read-a', old_dependency['revision']), retained)
        with patch.object(workspace, 'trusted_sources', return_value=new_implementation), \
                patch.object(workspace, 'publish', side_effect=AssertionError('current replay must not publish')):
            self.assertEqual(startup.HostAdapter().native(root, True)['status'], 'files-current')

    def test_native_batch_mid_replay_failure_leaves_catalogue_and_artifacts_unchanged(self):
        root = self.batch_workspace('batch-replay-failure')
        before = self.workspace_snapshot(root)
        calls = 0
        original_generate = workspace.generate

        def fail_second(*args, **kwargs):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise ValueError('injected middle task failure')
            return original_generate(*args, **kwargs)

        with patch.object(workspace, 'trusted_sources', return_value='f' * 64), \
                patch.object(workspace, 'generate', side_effect=fail_second), \
                patch.object(workspace, 'publish', side_effect=AssertionError('failed batch must not publish')):
            with self.assertRaisesRegex(startup.ExceptionStatus, 'prepared-tasks-need-refresh') as raised:
                startup.HostAdapter().native(root, True)
        self.assertEqual(raised.exception.diagnostic['cause'], 'injected middle task failure')
        self.assertEqual(calls, 2)
        self.assertEqual(self.workspace_snapshot(root), before)

    def test_native_batch_publication_failure_puts_the_tasks_back(self):
        root = self.batch_workspace('batch-replay-publication')
        before = self.workspace_snapshot(root)

        def refuse(folder, catalogue, **kwargs):
            workspace.atomic(folder / 'catalogue.json', b'half written')
            raise OSError('disk full')
        with patch.object(workspace, 'trusted_sources', return_value='f' * 64), patch.object(workspace, 'publish', side_effect=refuse):
            with self.assertRaisesRegex(OSError, 'disk full'):
                workspace.replay_batch(root, workspace.current(root), 'f' * 64)
        self.assertEqual(self.workspace_snapshot(root), before)

    def test_native_batch_that_failed_after_its_publication_is_read_back(self):
        root = self.batch_workspace('batch-replay-late-failure')
        publish = workspace.publish

        def fail_late(*args, **kwargs):
            publish(*args, **kwargs)
            raise OSError('directory sync failed')
        with patch.object(workspace, 'trusted_sources', return_value='f' * 64), patch.object(workspace, 'publish', side_effect=fail_late):
            result = workspace.replay_batch(root, workspace.current(root), 'f' * 64)
            committed = workspace.current(root)
        self.assertEqual((result['generation'], result['tasks']), (committed['generation'], len(committed['tasks'])))
        self.assertEqual({row['generator_sha256'] for row in committed['tasks']}, {'f' * 64})

    def test_native_batch_rejects_stale_signed_snapshot_before_generation(self):
        root = self.batch_workspace('batch-replay-cas')
        stale = workspace.current(root)
        changed = workspace.current(root)
        tasks = [dict(row) for row in changed['tasks']]
        tasks[0]['title'] = 'Changed after snapshot'
        workspace.publish(root, {**changed, 'tasks': tasks})
        with patch.object(workspace, 'generate', side_effect=AssertionError('stale snapshot generated')):
            with self.assertRaisesRegex(ValueError, 'Workspace changed before native batch replay'):
                workspace.replay_batch(root, stale, workspace.trusted_sources())
        with patch.object(workspace, 'generate', side_effect=AssertionError('stale source replayed')):
            with self.assertRaisesRegex(ValueError, 'Trusted implementation changed before native batch replay'):
                workspace.replay_batch(root, workspace.current(root), '0' * 64)

    def test_native_uncertainty_uses_authoritative_marker_without_read_only_writes(self):
        empty = {'schema':'figma-flow-control-v1', 'operations':{}}
        cases = [
            ('recovered', 'uncertain', 'import', empty, False),
            ('unresolved', 'completed', 'read', {**empty, 'operations':{'old':{}}}, True),
            ('legacy-read', 'uncertain', 'read', None, False),
            ('legacy-mutation', 'uncertain', 'import', None, True),
            ('pending', 'pending', 'read', empty, True),
            ('claimed', 'claimed', 'read', empty, True),
        ]
        malformed = [[], None, {}, {**empty, 'schema':'wrong'}, {**empty, 'operations':[]},
                     {**empty, 'operations':None}]
        cases.extend((f'malformed-{index}', 'completed', 'read', marker, True)
                     for index, marker in enumerate(malformed))
        for name, state, operation, marker, blocked in cases:
            with self.subTest(name=name):
                root = self.root / name
                assigned = self.root / f'{name}-assigned.json'
                assigned.write_text('{"id":"12345"}')
                workspace.init(root,assigned)
                directory = root / '.control'
                (directory / 'requests').mkdir(mode=0o700,parents=True)
                directory.chmod(0o700)
                workspace.atomic(directory / 'requests/old.json',workspace.encode({
                    'schema':'figma-flow-control-v1', 'state':state, 'operation':operation}))
                if name.startswith('malformed-') or marker is not None:
                    workspace.atomic(directory / 'uncertainty.json',workspace.encode(marker))
                (root / '.workspace.lock').unlink()
                def snapshot():
                    return {str(p.relative_to(root)):p.read_bytes() if p.is_file() else None
                            for p in root.rglob('*')}
                before = snapshot()
                host = startup.HostAdapter()
                if blocked:
                    with self.assertRaises(ValueError):
                        host.native(root,False)
                else:
                    self.assertEqual(host.native(root,False)['status'],'files-current')
                self.assertEqual(snapshot(),before)

    def test_source_bytes_skips_git_rejects_symlinks_and_oversized_files(self):
        root = self.root / 'tree'
        (root / 'sub').mkdir(parents=True)
        (root / 'a.txt').write_bytes(b'alpha')
        (root / 'sub/b.txt').write_bytes(b'beta')
        (root / '.git/objects').mkdir(parents=True)
        (root / '.git/HEAD').write_bytes(b'ref: refs/heads/main\n')
        os.symlink(root / 'a.txt', root / '.git/ignored-link')
        expected = {
            'a.txt': workspace.digest(b'alpha'),
            os.path.join('sub', 'b.txt'): workspace.digest(b'beta'),
        }
        self.assertEqual(startup.source_bytes(root), expected)
        self.assertEqual(startup.source_bytes(self.root / 'missing-dir'), {})
        link = root / 'escape.txt'
        os.symlink(root / 'a.txt', link)
        with self.assertRaises(startup.ExceptionStatus) as ctx:
            startup.source_bytes(root)
        self.assertEqual(str(ctx.exception), 'unsafe-source')
        link.unlink()
        dir_link = root / 'linked-dir'
        os.symlink(root / 'sub', dir_link)
        with self.assertRaises(startup.ExceptionStatus) as ctx:
            startup.source_bytes(root)
        self.assertEqual(str(ctx.exception), 'unsafe-source')
        dir_link.unlink()
        with patch.object(workspace, 'MAX_BYTES', 3):
            with self.assertRaisesRegex(ValueError, 'bounded regular file'):
                startup.source_bytes(root)

    def adapter_for_native(self):
        host = startup.HostAdapter()
        host.inventory = Mock(side_effect=startup.ExceptionStatus('unknown-source'))
        return host
