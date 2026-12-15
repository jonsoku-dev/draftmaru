"""The first-party review requires an independent local scope and distinct readiness."""
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'tools'))
import plugin_startup as startup
import canonical_candidate


def exercise():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        home, target = root/'.figma-flow/codex', root/'.figma-flow/qa'
        home.mkdir(mode=0o700, parents=True)
        target.mkdir(mode=0o700)
        adapter = startup.HostAdapter()
        pin = 'a'*40
        adapter.file_key = 'demo'
        entry = {'enabled':True, 'version':'1.0.0', 'installedPath':str(home)}
        review = dict(version='1.0.0', authority='original', bytes={},
                      canonical=dict(provenanceMode='canonical-review',candidate_commit=pin))
        native = dict(status='files-current', loaded='current-self-reported', server_online=True,
                      runtime=dict(version='1.0.0',implementation='a'*64,generation='b'*32))
        def probe():
            return startup.require(adapter, workspace_path=target, figma_access='allowed', apply=False)
        with patch.dict(os.environ, dict(FIGMA_FLOW_CANONICAL_CHECKOUT=str(root),
                FIGMA_FLOW_REVIEW_REVISION=pin, CODEX_HOME=str(home))), \
             patch.object(adapter, 'inventory', return_value=entry), patch.object(adapter, 'verify_installed_path'), \
             patch.object(adapter, 'verify_registered_target'), patch.object(adapter, 'native', return_value=native), \
             patch.object(canonical_candidate, 'verify', return_value=review), patch.object(startup, 'source_bytes', return_value={}):
            assert probe()['status']=='blocked', 'unapproved revision received product readiness'
            approved = dict(revision=pin, workspace=str(target), checkout=str(root),
                            file_sha256=startup.workspace.digest(b'demo'))
            approval = home/'figma-flow-review.json'
            startup.workspace.atomic(approval, startup.workspace.encode(approved))
            assert probe()['status']=='review-ready'
            adapter.file_key='unrelated'
            assert probe()['status']=='blocked'
            adapter.file_key='demo'
            for field in approved:
                startup.workspace.atomic(approval, startup.workspace.encode({**approved,field:'wrong'}))
                assert probe()['status']=='blocked', field
            approval.unlink()
            del os.environ['FIGMA_FLOW_REVIEW_REVISION']
            review['canonical']['provenanceMode']='canonical-release'
            assert probe()['status']=='ready'


if __name__ == '__main__':
    exercise()
