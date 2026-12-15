"""Replay two independent admission failures through the preparer and receiver."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import native_edit
import web_design


def adoption():
    return dict(schema=native_edit.PLAN_SCHEMA, file_key='demo', page_id='1:1', adoption={
        'collection': 'Field Notes', 'modes': {
            name: {'accent': {'$type': 'color', '$value': color},
                   'action': {'$type': 'color', '$value': '{accent}'},
                   'radius': {'$type': 'number', '$value': 8}}
            for name, color in [('Light', '#0064e0'), ('Dark', '#0171e3')]},
        'bindings': [
            dict(main='2:1', node='2:1', instances=['3:1', '4:1'], field='backgroundColor',
                 token='action', before=dict(r=0, g=0, b=0, a=1)),
            dict(main='2:1', node='2:1', instances=['3:1', '4:1'], field='borderRadius',
                 token='radius', before=4)]})


def variables():
    with tempfile.TemporaryDirectory() as directory:
        src = Path(directory) / 'plan.json'
        src.write_text(json.dumps(adoption()))
        try:
            result = native_edit.prepare(src, Path(directory) / 'prepared', '123456789')
        except ValueError as error:
            raise AssertionError('unbound main cannot prepare first binding') from error
        assert result['status'] == 'prepared-not-executed'
        assert json.loads(Path(result['plan']).read_text()) == adoption()


def carousel(drag=False):
    layout = dict(width=320, height=640)
    screens = [dict(id='WEB-' + key, layout=layout, elements=[dict(id='forward'), dict(id='back')])
               for key in 'AB']
    source = dict(url='https://example.test', title='승인 단계', browser='test',
                  viewport=layout, dpr=1, capturedAt='2026-12-15')
    flow = dict(frameKey='release-demo', states=[
        dict(id=key, screenId='WEB-' + key, index=i, railBounds=dict(x=0, y=10, width=320, height=180),
             capture=dict(path=key + '.png', sha256='a' * 64)) for i, key in enumerate('AB')],
        initialState='A', autoplay=dict(enabled=False, intervalMs=2000), wrap=dict(manual=False, autoplay=False),
        source=source, controls=dict(nextElementId='forward', previousElementId='back'), transitions=[])
    triggers = ['next', 'previous'] + (['swipe_left', 'swipe_right'] if drag else [])
    for key in 'AB':
        for trigger in triggers:
            flow['transitions'].append({'id': key + trigger, 'from': key, 'trigger': trigger,
                                        'to': 'B' if trigger in ('next', 'swipe_left') else 'A', 'observed': False})
    return dict(screens=screens, carousel=flow)


def clicks():
    for drag in (False, True):
        design = carousel(drag)
        web_design.validate_carousel(design['carousel'], design['screens'])
        result = subprocess.run(['node', str(ROOT / 'tests/platform_receiver.cjs')],
                                input=json.dumps(design), capture_output=True, text=True)
        if result.returncode and 'Invalid graph carousel contract' in result.stderr:
            raise AssertionError('click-only plan rejected at apply')
        assert result.returncode == 0, result.stderr
        design['screens'].append(dict(id='WEB-board', layout={}, elements=[]))
        web_design.validate_carousel(design['carousel'], design['screens'])
        for bad in ('release demo', '승인'):
            design['carousel']['frameKey'] = bad
            try:
                web_design.validate_carousel(design['carousel'], design['screens'])
            except ValueError as error:
                assert 'frameKey' in str(error)
            else:
                raise AssertionError('unstable key accepted')


if __name__ == '__main__':
    {'clicks': clicks, 'variables': variables}[sys.argv[1]]()
