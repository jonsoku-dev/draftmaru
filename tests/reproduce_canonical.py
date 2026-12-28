"""Run the normal package check against a frozen first-party release fixture."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
import plugin_startup as startup


def check():
    with tempfile.TemporaryDirectory() as temp:
        root=Path(temp).resolve()
        def git(*args):
            return subprocess.check_output(['git','-C',str(root),'-c','user.name=Fixture',
                '-c','user.email=test@example.invalid',*args],text=True).strip()
        git('init','-q','-b','main')
        (root/'.gitignore').write_text('.draftmaru/\n')
        for name in ('plugin.json','.codex-plugin/plugin.json'):
            path=root/name
            path.parent.mkdir(parents=True,exist_ok=True)
            path.write_text(json.dumps({'name':'draftmaru','version':'1.0.0'}))
        descriptor=root/startup.CATALOG
        descriptor.parent.mkdir(parents=True,exist_ok=True)
        entry={'name':'draftmaru','source':{'source':'local','path':'./'}}
        descriptor.write_text(json.dumps(dict(name='draftmaru-local',plugins=[entry])))
        git('add','.')
        git('commit','-qm','fixture')
        git('remote','add','origin',startup.fork_release_policy.CANONICAL_AUTHORITY)
        ref=git('rev-parse','HEAD')
        installed=root/'.draftmaru/codex/plugins/cache/draftmaru-local/draftmaru/1.0.0'
        market=root/'.draftmaru/market'
        git('archive','--output='+str(root/'release.tar'),ref)
        for folder in installed,market:
            folder.mkdir(parents=True)
            shutil.unpack_archive(root/'release.tar',folder)
        (root/'release.tar').unlink()
        def runner(argv,**opts):
            argv=[arg for arg in argv if arg not in ('-c','features.remote_plugin=false')]
            if argv[:3]==['codex','plugin','list']:
                record={'name':'draftmaru','marketplaceName':'draftmaru-local','pluginId':'draftmaru@draftmaru-local',
                        'installed':True,'enabled':True,'version':'1.0.0'}
                data={'installed':[record]}
            elif argv[:3]==['codex','plugin','marketplace']:
                data={'marketplaces':[dict(name='draftmaru-local',root=str(market),
                      marketplaceSource={'sourceType':'local','source':str(market)})]}
            elif 'ls-remote' in argv:
                return subprocess.CompletedProcess(argv,0,f'{ref}\trefs/tags/v1.0.0\n{ref}\trefs/heads/main\n'.encode(),b'')
            elif argv[0]=='git' and 'fetch' not in argv:
                return subprocess.run(argv,**opts)
            else:
                raise ValueError('Unexpected network operation in test')
            return subprocess.CompletedProcess(argv,0,json.dumps(data).encode(),b'')
        original=git('remote','get-url','origin')
        def run(**extra):
            env=dict(PATH=os.environ['PATH'],CODEX_HOME=str(root/'.draftmaru/codex'),
                     DRAFTMARU_CANONICAL_CHECKOUT=str(root),**extra)
            with patch.dict(os.environ,env,clear=True):
                host=startup.HostAdapter(installed_root=installed,runner=runner)
                return startup.ensure(host,apply=False,strict=True)['codex']
        result=run()
        assert result['status']=='current', 'canonical tag checkout and byte-identical registered archive were rejected'
        assert result['upstream']['provenanceMode']=='canonical-release'
        (installed/'extra').write_text('unexpected')
        assert run()['status']!='current'
        (installed/'extra').unlink()
        git('remote','set-url','origin','https://example.invalid/not-the-original')
        assert run()['status']!='current'
        git('remote','set-url','origin',original)
        (market/'plugin.json').write_text('{}')
        assert run()['status']!='current'


if __name__=='__main__':
    check()
