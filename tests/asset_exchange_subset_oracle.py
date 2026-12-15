#!/usr/bin/env python3
"""Frozen oracle: a subset export applies through an unchanged mapping with honest per-target results.

Synthetic native bytes go through the real control store and CLI under a private XDG root.
"""
import base64
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from test_env import private_test_config  # noqa: E402

SVG = b'<svg xmlns="http://www.w3.org/2000/svg" width="80" height="60" viewBox="0 0 80 60"><path d="M0 0H80V60H0Z" fill="#123456"/></svg>'
OTHER = SVG.replace(b'#123456', b'#345678')
CLAIM = ('id', 'claim_id', 'session_id', 'file_key', 'page_id', 'revision')


def main(directory):
    import figma_control as control
    import figma_workspace as workspace
    import schema_ids

    sha = workspace.digest
    space = directory / 'workspace'
    (directory / 'assigned.json').write_text('{"id":"12345"}')
    workspace.init(space, directory / 'assigned.json')
    control.enable(space, 49198)

    def export(task, items, failed=()):
        plan = directory / f'{task}.json'
        plan.write_bytes(workspace.encode({'schema': schema_ids.ID['nativeEditPlan'], 'file_key': 'fixturefile',
                                           'page_id': '12:1', 'asset_exchange': {
                                               'mode': 'export', 'selection': 'current', 'items': items}}))
        plan_sha = sha(plan.read_bytes())
        revision = workspace.prepare(space, task, 'Export fixture assets', 'native-edit', ['--plan', str(plan)],
                                     project='cards', infer_thread=False)['revision']
        rows = [{**item, 'status': 'error', 'stage': 'export', 'reason': 'Node is not exportable'}
                if item['filename'] in failed else
                {**item, 'status': 'ok', 'bytes_base64': base64.b64encode(SVG).decode(),
                 'layer_size': {'width': 80, 'height': 60}, 'metadata': {}} for item in items]
        readback = {'schema': schema_ids.ID['assetReadback'], 'mode': 'export', 'fileKey': 'fixturefile',
                    'pageId': '12:1', 'plan_sha256': plan_sha, 'items': rows,
                    'native_edit': {'applied': False, 'operation': 'read', 'plan_sha256': plan_sha}}
        request = control.enqueue(space, task, 'read', 'fixturefile', '12:1', revision, 60)
        claim = control.poll(space, {'session_id': 'oracle', 'file_key': 'fixturefile', 'page_id': '12:1',
                                     'runtime': workspace.current(space)['runtime']})['operation']
        payload = {field: claim[field] for field in CLAIM}
        payload.update(status='ok', readback_json=json.dumps(readback) + '\n')
        assert control.result(space, payload)['accepted'], 'fixture export was not accepted'
        return task, revision, request['id']

    def cli(command, receipt, *args):
        task, revision, operation = receipt
        return subprocess.run(
            [sys.executable, '-B', str(ROOT / 'tools/asset_exchange.py'), command, '--workspace', str(space),
             '--operation-id', operation, '--task', task, '--file-key', 'fixturefile', '--page-id', '12:1',
             '--expected-revision', revision, *args], capture_output=True, text=True, check=False, timeout=30)

    project = directory / 'two-cards'
    (project / 'assets').mkdir(parents=True)
    a, b = project / 'assets/a.svg', project / 'assets/b.svg'
    a.write_bytes(OTHER)
    b.write_bytes(OTHER)
    consumers = [
        {'id': 'card-a', 'filename': 'hero.svg', 'path': 'assets/a.svg', 'baseline_sha256': sha(OTHER)},
        {'id': 'card-b', 'filename': 'second.svg', 'path': 'assets/b.svg', 'baseline_sha256': sha(OTHER)},
    ]

    def mapping(*rows):
        (project / 'cards.json').write_bytes(workspace.encode({
            'schema': 'figma-flow-asset-consumers-v1', 'consumers': list(rows)}))
        return ['--project', str(project), '--mapping', 'cards.json']

    def select(*keys):
        return [*mapping(*consumers), *(arg for key in keys for arg in ('--select', key))]

    def report(result, code):
        assert result.returncode == code, f'expected exit {code}, got {result.returncode}: {result.stderr.strip()}'
        return json.loads(result.stdout)

    subset = export('hero-only', [{'node_id': '2:1', 'filename': 'hero.svg', 'format': 'SVG'}])
    preview = cli('preview', subset, *select('card-a'))
    assert preview.returncode == 0, ('subset export preview rejected the unchanged mapping: '
                                     + preview.stderr.strip())
    shown = report(preview, 0)
    assert shown['summary'] == {
        'items': {'total': 1, 'ok': 1, 'error': 0, 'outcome': 'complete'},
        'inputs': {'total': 2, 'available': 1, 'error': 0, 'absent': 1},
        'targets': {'total': 1, 'succeeded': 1, 'conflict': 0, 'error': 0, 'outcome': 'complete'},
    }, f'preview summary lacks explicit counts: {shown.get("summary")}'
    ready = shown['targets'][0]
    assert (ready['status'], ready['before_sha256'], ready['after_sha256'], ready['current_sha256'],
            ready['desired_sha256']) == ('ready', sha(OTHER), sha(OTHER), sha(OTHER), sha(SVG)), \
        f'preview hashes are not the observed disk state: {ready}'

    absent = report(cli('preview', subset, *select('card-a', 'card-b')), 2)
    missing = absent['targets'][1]
    assert (missing['id'], missing['status'], missing['stage']) == ('card-b', 'error', 'select-input'), \
        f'absent selected input is not distinguished from an export error: {missing}'
    assert absent['summary']['targets'] == {'total': 2, 'succeeded': 1, 'conflict': 0, 'error': 1,
                                            'outcome': 'partial'}, 'partial selection is not counted'

    for row, fragment in (({'path': '../b.svg'}, 'without traversal'),
                          ({'path': 'assets/b.png'}, 'matching its format'),
                          ({'filename': '../second.svg'}, 'matching its format')):
        refused = cli('index', subset, *mapping(consumers[0], {**consumers[1], **row}))
        assert refused.returncode == 2 and fragment in refused.stderr, \
            f'unsafe unselected row {row} was not refused: {refused.stderr.strip()}'

    reviewed = ['--reviewed-sha256', shown['reviewed_sha256']]
    wrong = cli('apply', subset, *select('card-a'), '--reviewed-sha256', '0' * 64)
    assert wrong.returncode == 2 and 'Apply requires the preview SHA' in wrong.stderr, \
        f'apply did not fail on the review SHA: {wrong.stderr.strip()}'
    written = report(cli('apply', subset, *select('card-a'), *reviewed), 0)['targets'][0]
    assert (written['status'], written['before_sha256'], written['after_sha256'], written['current_sha256']) == (
        'written', sha(OTHER), sha(SVG), sha(SVG)) and sha(a.read_bytes()) == sha(SVG), \
        f'written target does not report the verified replacement: {written}'
    again = report(cli('apply', subset, *select('card-a'), *reviewed), 0)['targets'][0]
    assert (again['status'], again['before_sha256'], again['after_sha256'], again['current_sha256']) == (
        'unchanged', sha(SVG), sha(SVG), sha(SVG)), f'unchanged target hashes differ: {again}'
    assert b.read_bytes() == OTHER, 'unselected consumer changed'

    a.unlink()
    created = {**consumers[0], 'baseline_sha256': None}
    flags = [*mapping(created, consumers[1]), '--select', 'card-a']
    review = report(cli('preview', subset, *flags), 0)['reviewed_sha256']
    made = report(cli('apply', subset, *flags, '--reviewed-sha256', review), 0)['targets'][0]
    assert (made['status'], made['before_sha256'], made['after_sha256'], made['current_sha256']) == (
        'written', None, sha(SVG), sha(SVG)), f'created target does not report its verified bytes: {made}'

    a.write_bytes(OTHER)
    os.link(a, project / 'linked.svg')
    review = report(cli('preview', subset, *select('card-a')), 2)['reviewed_sha256']
    linked = report(cli('apply', subset, *select('card-a'), '--reviewed-sha256', review), 2)['targets'][0]
    assert (linked['status'], linked['before_sha256'], linked['after_sha256']) == (
        'conflict', sha(OTHER), sha(OTHER)) and 'hard link' in linked.get('reason', ''), \
        f'hard-link conflict lacks its concrete reason: {linked}'
    assert a.read_bytes() == OTHER and (project / 'linked.svg').read_bytes() == OTHER, 'hard-linked bytes changed'

    pair = export('pair', [{'node_id': '2:1', 'filename': 'hero.svg', 'format': 'SVG'},
                           {'node_id': '2:2', 'filename': 'second.svg', 'format': 'SVG'}], failed={'second.svg'})
    indexed = report(cli('index', pair), 0)
    assert indexed['summary'] == {
        'items': {'total': 2, 'ok': 1, 'error': 1, 'outcome': 'partial'},
        'targets': {'total': 0, 'succeeded': 0, 'conflict': 0, 'error': 0, 'outcome': 'none'},
    }, f'index without mapping lacks explicit counts: {indexed.get("summary")}'
    out = directory / 'saved'
    out.mkdir()
    saved = report(cli('save', pair, '--out', str(out)), 2)
    failure = saved['targets'][1]
    assert (failure['status'], failure['stage'], failure['reason']) == (
        'error', 'export', 'Node is not exportable'), f'save target lost the export stage and reason: {failure}'
    assert saved['summary']['targets']['outcome'] == 'partial', 'partial save is not marked partial'
    print('asset exchange subset oracle passed')


if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from metrics_hub_cleanup import close_metrics_hub
    with private_test_config() as xdg, tempfile.TemporaryDirectory() as folder:
        os.environ['XDG_CONFIG_HOME'] = xdg
        root = Path(folder).resolve()
        try:
            main(root)
        finally:
            close_metrics_hub(root / 'workspace')
