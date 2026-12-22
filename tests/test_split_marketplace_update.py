"""Update a real disposable Codex installation using only its registered catalog."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import unittest
from unittest.mock import patch

from tests import test_split_marketplace as split


@unittest.skipUnless(shutil.which('codex'), 'requires the Codex plugin CLI')
class SplitMarketplaceUpdateTests(unittest.TestCase):
    def test_require_updates_one_private_install_and_restart_admits_it(self):
        fixture = split.SplitMarketplaceTests()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        codex_home = fixture.work / 'real-codex'
        codex_home.mkdir()
        self.enterContext(patch.dict(os.environ, {'CODEX_HOME': str(codex_home),
            'XDG_STATE_HOME': str(fixture.work / 'state'), 'XDG_CONFIG_HOME': str(fixture.work / 'config'),
            'GIT_TERMINAL_PROMPT': '0'}))

        def codex(*args):
            run = subprocess.run(['codex', 'plugin', *args, '--json'], check=True,
                                 timeout=45, capture_output=True, text=True)
            return json.loads(run.stdout)

        for filename in ('plugin.json', '.codex-plugin/plugin.json'):
            path = fixture.plugin / filename
            manifest = json.loads(path.read_bytes())
            manifest['version'] = '0.9.0'
            path.write_text(json.dumps(manifest))
        old_sha = fixture.commit(fixture.plugin)
        fixture.git(fixture.plugin, 'tag', 'v0.9.0')
        fixture.entry['source'].update(sha=old_sha, ref='v0.9.0')
        fixture.entry['version'] = '0.9.0'
        fixture.publish_entry()

        codex('marketplace', 'add', str(fixture.catalog))
        markets_before = codex('marketplace', 'list')['marketplaces']
        self.assertEqual([row['name'] for row in markets_before], ['example-catalog'])
        installed = codex('add', split.startup.NAME + '@example-catalog')
        self.assertEqual(installed['version'], '0.9.0')
        old = Path(installed['installedPath'])
        old_bytes = split.startup.source_bytes(old)

        fixture.entry['source'].update(sha=fixture.release_sha, ref='v1.0.0')
        fixture.entry['version'] = '1.0.0'
        fixture.publish_entry()
        runtime = {'version': '1.0.0', 'implementation': 'a' * 64, 'generation': 'b' * 32}
        native = {'status': 'files-current', 'loaded': 'current-self-reported', 'server_online': True, 'runtime': runtime}
        with patch.object(split.startup.HostAdapter, 'native', return_value=native):
            def require(path):
                return split.startup.require(split.startup.HostAdapter(installed_root=path),
                                             workspace_path=fixture.work, figma_access='allowed')

            updated = require(old)
            self.assertEqual(updated.get('reason'), 'restart-updated-package',
                             f'split catalog update should request a restart: {updated}')
            self.assertEqual((updated['status'], updated['codex']['status']), ('blocked', 'updated'))
            backup = Path(updated['codex']['recovery']['recovery_source'])
            self.assertEqual(split.startup.source_bytes(backup), old_bytes)
            current = Path(updated['codex']['installedPath'])
            self.assertEqual(current.resolve(), (old.parent / '1.0.0').resolve())
            ready = require(current)
            self.assertEqual(ready['status'], 'ready', ready)
            self.assertEqual(ready['codex']['upstream']['candidate_commit'], fixture.release_sha)
            self.assertEqual(ready['codex']['upstream']['approvalCommit'], fixture.approval_sha)
        registered = codex('marketplace', 'list')['marketplaces']
        self.assertEqual([(row['name'], row['root'], row['marketplaceSource']) for row in registered],
                         [(row['name'], row['root'], row['marketplaceSource']) for row in markets_before])
