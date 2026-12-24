"""The startup check updates only the chosen plugin of a marketplace, with the installed Codex."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import unittest
from unittest.mock import Mock, patch

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / 'tools'), str(Path(__file__).resolve().parent)]
import plugin_startup as startup
import test_plugin_startup
from test_plugin_startup import package


class InstalledCodexTest(unittest.TestCase):
    setUp = test_plugin_startup.StartupTests.setUp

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


if __name__ == "__main__":
    unittest.main()
