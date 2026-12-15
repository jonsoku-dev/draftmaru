import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parent))
from reproduce_canonical import check
import canonical_candidate
from plugin_startup import HostAdapter, ROOT, CATALOG, workspace
from fork_release_policy import CANONICAL_AUTHORITY, PolicyError


class FirstParty(unittest.TestCase):
    def test_registered_export(self):
        check()

    def test_candidate_requires_exact_scope_and_ancestry(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            def git(*args):
                return subprocess.check_output(['git','-C',str(root),'-c','user.name=Fixture',
                    '-c','user.email=test@example.invalid',*args],text=True).strip()
            git('init','-q','-b','main')
            git('remote','add','origin',CANONICAL_AUTHORITY)
            (root/'.gitignore').write_text('.figma-flow/\n')
            (root/'file').write_text('first')
            git('add','.')
            git('commit','-qm','stable')
            base=git('rev-parse','HEAD')
            (root/'file').write_text('next')
            git('commit','-qam','candidate')
            pin=git('rev-parse','HEAD')
            market=root/'.figma-flow/market'
            home=root/'.figma-flow/codex'
            target=root/'.figma-flow/review'
            host=HostAdapter()
            host.installed_root=home/'install'
            descriptor=workspace.read(ROOT/CATALOG)['plugins'][0]
            inventory=dict(marketplace_root=str(market),source_type='local',registered_source=str(market),
                version='1.1.0',catalog_entry=descriptor,package_source=descriptor['source'])
            original=host.git
            def dispatch(*args,**kwargs):
                if 'ls-remote' in args:
                    return f'{base}\trefs/heads/main\n{base}\trefs/tags/v1.0.0'
                return original(*args,**kwargs)
            with patch.object(host,'git',dispatch),patch.dict(os.environ,{'CODEX_HOME':str(home)}):
                result=canonical_candidate.verify(host,inventory,root,pin,target)
                self.assertEqual(result['canonical']['provenanceMode'],'canonical-review')
                for revision, selected in [(pin,root/'live'),(base,target),(None,target)]:
                    with self.assertRaises(PolicyError):
                        canonical_candidate.verify(host,inventory,root,revision,selected)
                (root/'file').write_text('local edit')
                with self.assertRaises(PolicyError):
                    canonical_candidate.verify(host,inventory,root,pin,target)
