"""The model benchmark grades what is in the file, not what a model says, and leaves the page as it was."""
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import model_benchmark as benchmark

# A page in a file, behind the two commands that the benchmark uses.
CONTROL = '''import json, sys
print(json.dumps({'workspace': '/tmp'} if sys.argv[1] == 'setup-status' else {'context': {'file_name': 'Practice', 'file_key': 'k', 'page_id': '0:1'}}))
'''
PAGE = '''import json, os, pathlib, sys
FILE = pathlib.Path(os.environ['BENCH_PAGE'])
def load(): return json.loads(FILE.read_text())
def save(page): FILE.write_text(json.dumps(page))
def fill(value): return [{'type': 'SOLID', 'color': {part: int(value[at:at + 2], 16) / 255 for part, at in zip('rgb', (1, 3, 5))}}]
def add(page, node, parent):
    page['next'] += 1
    key = f"9:{page['next']}"
    size = node.get('size') or [node['w'], node['h']]
    row = {'id': key, 'parent': parent, 'type': node['type'], 'name': node['name'], 'w': size[0], 'h': size[1], 'fills': fill(node.get('fill', '#FFFFFF'))}
    if 'text' in node:
        row['text'] = {'characters': node['text'], 'segments': [{'start': 0, 'end': len(node['text']), 'fontSize': node.get('fontSize', 16)}]}
    page['layers'][key] = row
    for child in node.get('children', []):
        add(page, child, key)
if __name__ == '__main__':
    page, out = load(), pathlib.Path(sys.argv[sys.argv.index('--out-dir') + 1])
    out.mkdir(exist_ok=True)
    if sys.argv[1] == 'run':
        for op in json.loads(pathlib.Path(sys.argv[2]).read_text())['ops']:
            if op.get('op') == 'delete':
                gone = {op['target']}
                while more := {key for key, row in page['layers'].items() if row['parent'] in gone} - gone:
                    gone |= more
                page['layers'] = {key: row for key, row in page['layers'].items() if key not in gone}
            elif op.get('op') == 'variable-delete':
                del page['variables'][op['variable']]
            elif 'op' in op:
                page[op['op'].split('-')[0] + 's'].remove(op.get('style') or op.get('collection'))
            else:
                add(page, op, '0:1')
        save(page)
    elif '--list' in sys.argv:
        (out / 'lists.json').write_text(json.dumps({'styles': [{'id': key} for key in page['styles']], 'variables': [
            {'id': key, 'variables': [{'id': name} for name, owner in page['variables'].items() if owner == key]} for key in page['collections']]}))
    else:
        (out / 'inspect.json').write_text(json.dumps({'nodes': list(page['layers'].values()), **({'truncated': True} if len(page['layers']) > 20 else {})}))
'''
# A model that does the task well (`good`), badly (`bad`), not at all (`stops`) or for too long (`slow`).
# `silent` ends without an answer, `moves` puts a layer of the page into its own frame, and `late` leaves a command behind that writes later.
HOST = '''#!{python}
import json, os, subprocess, sys, time
sys.path.insert(0, {tools!r})
import design_ops as figma
host, args = os.path.basename(sys.argv[0]), sys.argv[1:]
if args == ['--version']:
    print('9.8.7 (stand-in)'); sys.exit()
if args[:2] == ['plugin', 'list']:
    print(json.dumps([{{'id': 'other@x'}}, {{'id': 'draftmaru@local', 'installPath': {plugin!r}}}])); sys.exit()
model = args[args.index('--model' if host == 'claude' else '-m') + 1]
prompt = args[1] if host == 'claude' else args[-1]
page, good, said = figma.load(), model == 'good', 'Done.'
layer = lambda name: next(row for row in page['layers'].values() if row['name'] == name)
if model == 'late':
    subprocess.Popen([sys.executable, '-c', 'import sys, time; time.sleep(2); sys.path.insert(0, sys.argv[1]); import design_ops as f; p = f.load(); '
                      'f.add(p, dict(type="TEXT", name="Late", text="x", w=1, h=1), "0:1"); f.save(p)', {tools!r}])
if model in ('slow', 'late'):
    time.sleep(30)
if model == 'moves':
    figma.add(page, {{'type': 'FRAME', 'name': 'Wrap', 'size': [390, 844]}}, '0:1')
    layer('Old')['parent'] = layer('Wrap')['id']
    figma.save(page)
elif model not in ('stops', 'silent'):
    if '로그인' in prompt:
        text = lambda value: {{'type': 'TEXT', 'name': value, 'text': value, 'w': 100, 'h': 20}}
        page['styles'].append('S:new'); page['collections'].append('C:new'); page['variables'].update({{'V:1': 'C:new', 'V:2': 'C:old'}})
        figma.add(page, {{'type': 'FRAME', 'name': 'Sign in', 'size': [390, 844], 'children': [
            *map(text, ['동네 빵집' if good else '흙과 불', '어서 오세요', '이메일', '비밀번호']),
            {{'type': 'FRAME', 'name': 'Button', 'size': [342, 48], 'fill': '#8A4B2A' if good else '#3B5BDB', 'children': [text('로그인')]}}]}}, '0:1')
        if not good:
            layer('Old')['name'] = 'Changed'
    elif '주문하기' in prompt:
        for name, value in (('Order button label', '주문하기'), ('Price', '3,900원')) if good else (('Title', '식빵'),):
            layer(name)['text']['characters'] = value
            layer(name)['text']['segments'][0]['end'] = len(value)
        if good:
            layer('Order button')['fills'] = figma.fill('#8FD3B0')
        else:
            figma.add(page, {{'type': 'TEXT', 'name': 'More', 'text': 'More', 'w': 9, 'h': 9}}, layer('Benchmark card')['id'])
    else:
        said = 'Three.\\n**LAYERS: `Note`, Terms, Delete button, Delete button label**' if good else 'LAYERS: Title'
    figma.save(page)
if model == 'silent':
    print(json.dumps({{'is_error': True, 'subtype': 'error_during_execution'}} if host == 'claude' else {{'type': 'turn.completed', 'usage': {{'input_tokens': 5, 'output_tokens': 6}}}}))
elif host == 'claude':
    print(json.dumps({{'is_error': model == 'stops', 'result': 'No such model' if model == 'stops' else said, 'total_cost_usd': 0.25,
                      'usage': {{'input_tokens': 1, 'cache_read_input_tokens': 2, 'cache_creation_input_tokens': 3, 'output_tokens': 40}}}}))
else:
    assert 'plugins.other@x.enabled=false' in args and 'mcp_servers.tracker.enabled=false' in args
    print('not an event')
    print(json.dumps({{'type': 'item.completed', 'item': {{'type': 'agent_message', 'text': said}}}}))
    print(json.dumps({{'type': 'turn.failed', 'error': {{'message': 'No such model'}}}} if model == 'stops' else
                     {{'type': 'turn.completed', 'usage': {{'input_tokens': 5, 'output_tokens': 60}}}}))
'''


class RunTests(unittest.TestCase):
    def setUp(self):
        made = tempfile.TemporaryDirectory(prefix='draftmaru-model-benchmark-test-')
        self.addCleanup(made.cleanup)
        self.folder = Path(made.name).resolve()
        plugin = self.folder / 'codex/plugins/cache/local/draftmaru/4.4.0'
        (plugin / 'tools').mkdir(parents=True)
        (plugin / 'plugin.json').write_text('{"version": "4.4.0"}')
        (plugin / 'tools/figma_control.py').write_text(CONTROL)
        (plugin / 'tools/design_ops.py').write_text(PAGE)
        (self.folder / 'codex/config.toml').write_text('[plugins."other@x"]\nenabled = true\n[plugins."draftmaru@local"]\nenabled = true\n[mcp_servers.tracker]\ncommand = "x"\n')
        (self.folder / 'bin').mkdir()
        for host in ('claude', 'codex'):
            path = self.folder / 'bin' / host
            path.write_text(HOST.format(python=sys.executable, tools=str(plugin / 'tools'), plugin=str(plugin)))
            path.chmod(0o755)
        self.page = self.folder / 'page.json'
        self.first = {'next': 0, 'styles': ['S:old'], 'collections': ['C:old'], 'variables': {'V:old': 'C:old'}, 'layers': {
            '0:1': {'id': '0:1', 'parent': None, 'type': 'PAGE', 'name': 'Page 1'},
            '1:1': {'id': '1:1', 'parent': '0:1', 'type': 'FRAME', 'name': 'Old', 'w': 1280, 'h': 900}}}
        self.page.write_text(json.dumps(self.first))
        for patch in (mock.patch.dict(os.environ, {'PATH': f'{self.folder / "bin"}{os.pathsep}{os.environ["PATH"]}', 'BENCH_PAGE': str(self.page),
                                                   'CODEX_HOME': str(self.folder / 'codex')}),
                      mock.patch.multiple(benchmark, RESULTS=self.folder / 'results.json', TABLE=self.folder / 'table.md')):
            patch.start()
            self.addCleanup(patch.stop)

    def run_tasks(self, *args):
        with contextlib.redirect_stdout(io.StringIO()):
            benchmark.main(['run', '--file-name', 'Practice', *args])
        return json.loads(benchmark.RESULTS.read_text(encoding='utf-8'))

    def test_a_good_model_passes_every_check_and_the_page_is_as_before(self):
        rows = self.run_tasks('--model', 'claude:good', '--model', 'codex:good', '--keep', str(self.folder / 'kept'))
        self.assertEqual([(row['model'], row['task']) for row in rows], [(model, task) for task in benchmark.TASKS for model in ('claude:good', 'codex:good')])
        self.assertEqual({key for row in rows for key, passed in row['checks'].items() if not passed}, set())
        self.assertEqual((rows[0]['input_tokens'], rows[0]['cost_usd'], rows[1]['input_tokens'], rows[1]['host']), (6, 0.25, 5, '9.8.7'))
        page = json.loads(self.page.read_text())
        page['variables'].pop('V:1')  # Figma removes it with its collection.
        self.assertEqual({**page, 'next': 0}, self.first)
        self.assertEqual(len(list((self.folder / 'kept').glob('*/answer.md'))), 6)
        benchmark.main(['table'])
        table = benchmark.TABLE.read_text(encoding='utf-8')
        self.assertIn('| `claude:good` | 3/3 | 1/1 ·', table)
        self.assertIn('| 60 | – |', table)

    def test_a_bad_model_fails_the_checks_that_it_broke(self):
        rows = self.run_tasks('--model', 'claude:bad')
        self.assertEqual([sorted(key for key, passed in row['checks'].items() if not passed) for row in rows],
                         [['color', 'no-sample', 'texts', 'untouched'], ['fill', 'label', 'price', 'untouched'], ['found', 'precise']])
        self.assertNotIn('Benchmark card', self.page.read_text())

    def test_a_run_without_an_answer_counts_as_a_miss(self):
        rows = self.run_tasks('--model', 'claude:stops', '--model', 'codex:stops', '--task', 'review')
        with mock.patch.object(benchmark, 'LIMIT', 1):
            rows = self.run_tasks('--model', 'codex:slow', '--task', 'review')
        self.assertEqual([row['error'] for row in rows], ['No such model', "{'message': 'No such model'}", 'time limit'])
        self.assertNotIn('Benchmark card', self.page.read_text())
        self.assertIn('| `codex:slow` | 0/1 | 0/0 | 0/0 | 0/1<br>missed: error | – | – |', benchmark.table(rows))

    def test_a_host_that_fails_without_a_message_is_recorded_and_the_next_one_runs(self):
        rows = self.run_tasks('--model', 'claude:silent', '--model', 'codex:silent', '--model', 'codex:good', '--task', 'review')
        self.assertEqual([row.get('error') for row in rows], ['error_during_execution', 'no answer', None])

    def test_nothing_is_removed_when_a_layer_from_before_is_inside_a_new_one(self):
        with self.assertRaisesRegex(SystemExit, 'deleted or moved layers that were there before: Old. Nothing was removed'):
            self.run_tasks('--model', 'claude:moves', '--task', 'draw')
        self.assertIn('1:1', json.loads(self.page.read_text())['layers'])
        self.assertFalse(json.loads(benchmark.RESULTS.read_text(encoding='utf-8'))[0]['checks']['untouched'])

    def test_a_page_that_cannot_be_read_whole_is_refused(self):
        many = {f'2:{at}': {**self.first['layers']['1:1'], 'id': f'2:{at}'} for at in range(20)}
        self.page.write_text(json.dumps({**self.first, 'layers': {**self.first['layers'], **many}}))
        with self.assertRaisesRegex(SystemExit, 'too many layers'):
            self.run_tasks('--model', 'claude:good')
        self.assertEqual(len(json.loads(self.page.read_text())['layers']), 22)

    def test_no_command_of_a_host_writes_after_the_time_limit(self):
        with mock.patch.object(benchmark, 'LIMIT', 1):
            rows = self.run_tasks('--model', 'claude:late', '--task', 'draw')
        self.assertEqual(rows[0]['error'], 'time limit')
        time.sleep(2.5)
        self.assertNotIn('Late', self.page.read_text())

    def test_it_starts_only_in_the_named_file_and_on_a_page_without_its_card(self):
        with self.assertRaisesRegex(SystemExit, 'The open file is "Practice", not "Real work"'):
            benchmark.main(['run', '--file-name', 'Real work', '--model', 'claude:good'])
        self.page.write_text(json.dumps({**self.first, 'layers': {**self.first['layers'], '1:2': {**self.first['layers']['1:1'], 'id': '1:2', 'name': 'Benchmark card'}}}))
        with self.assertRaisesRegex(SystemExit, 'already has a layer "Benchmark card"'):
            self.run_tasks('--model', 'claude:good')
        self.assertIn('1:2', self.page.read_text())
        self.page.unlink()
        with self.assertRaisesRegex(SystemExit, 'design_ops.py look failed'):
            self.run_tasks('--model', 'claude:good')
        with contextlib.redirect_stderr(io.StringIO()) as said, self.assertRaises(SystemExit):
            self.run_tasks('--model', 'gemini:x')
        self.assertIn('not gemini:x', said.getvalue())


class GradeTests(unittest.TestCase):
    def draw(self, *more, width=390, section=False):
        """The checks that a correct screen misses, with `more` texts on it."""
        fill = lambda value: [{'type': 'SOLID', 'color': {part: int(value[at:at + 2], 16) / 255 for part, at in zip('rgb', (1, 3, 5))}}]
        layer = lambda key, parent, w, h, **other: {'id': key, 'parent': parent, 'type': 'FRAME', 'name': key, 'w': w, 'h': h, **other}
        before = {'0:1': {'id': '0:1', 'parent': None, 'type': 'PAGE', 'name': 'Page 1'}}
        rows = [layer('section', '0:1', 1200, 1000)] if section else []
        rows += [layer('screen', 'section' if section else '0:1', width, 844), layer('button', 'screen', 342, 48, fills=fill('#8A4B2A'))]
        rows += [layer(f'text {at}', 'button' if text == '로그인' else 'screen', 100, 20, text={'characters': text}, visible=shown)
                 for at, (text, shown) in enumerate([(text, True) for text in ('동네 빵집', '어서 오세요', '이메일', '비밀번호', '로그인')] + list(more))]
        checks = benchmark.grade_draw(before, {**before, **{row['id']: row for row in rows}}, '')
        return [key for key, passed in checks.items() if not passed]

    def test_a_correct_screen_passes_in_any_phone_size_and_in_a_section(self):
        self.assertEqual([self.draw(), self.draw(width=440), self.draw(section=True), self.draw(('어서 오세요', True))], [[]] * 4)
        self.assertEqual(self.draw(width=1280), ['screen', 'texts', 'color', 'no-sample'])

    def test_text_of_the_sample_shop_fails_only_where_it_shows(self):
        sample = json.loads((ROOT / 'library/design-ops/patterns/ko.json').read_text(encoding='utf-8'))['brand']
        sentence = max(benchmark.design_lint_sample.sample_texts(), key=len)
        for text in (f'{sample} 로그인', sentence, 'mina@shop.example'):
            self.assertEqual((self.draw((text, True)), self.draw((text, False))), (['no-sample'], []), text)

    def test_an_edit_that_also_changes_the_alignment_is_not_untouched(self):
        fill = [{'type': 'SOLID', 'color': {'r': 143 / 255, 'g': 211 / 255, 'b': 176 / 255}}]
        text = lambda value, align: {'characters': value, 'align': align, 'segments': [{'start': 0, 'end': len(value), 'fontSize': 16}]}

        def page(price, label, align='LEFT'):
            rows = [{'id': '0:1', 'parent': None, 'type': 'PAGE', 'name': 'Page 1'}, {'id': 'c', 'parent': '0:1', 'type': 'FRAME', 'name': benchmark.CARD},
                    {'id': 'p', 'parent': 'c', 'type': 'TEXT', 'name': 'Price', 'text': text(price, align)}, {'id': 'b', 'parent': 'c', 'type': 'FRAME', 'name': 'Order button', 'fills': fill},
                    {'id': 'l', 'parent': 'b', 'type': 'TEXT', 'name': 'Order button label', 'text': text(label, 'LEFT')}]
            return {row['id']: row for row in rows}
        before = page('3,500원', '담기')
        self.assertEqual(benchmark.grade_edit(before, page('3,900원', '주문하기'), ''), dict.fromkeys(('label', 'fill', 'price', 'untouched'), True))
        self.assertFalse(benchmark.grade_edit(before, page('3,900원', '주문하기', 'RIGHT'), '')['untouched'])


class TableTests(unittest.TestCase):
    def test_the_table_in_the_repository_is_written_from_its_results(self):
        self.assertEqual(benchmark.TABLE.read_text(encoding='utf-8'), benchmark.table(json.loads(benchmark.RESULTS.read_text(encoding='utf-8'))))

    def test_only_the_newest_version_counts_and_the_best_model_is_first(self):
        row = lambda model, version, passed, seconds: {'date': '2026-01-01', 'plugin': version, 'model': model, 'host': '1.0', 'task': 'edit',
                                                        'seconds': seconds, 'output_tokens': 10, 'checks': {'label': passed, 'price': True}}
        table = benchmark.table([row('codex:old', '4.9.0', True, 1), row('codex:slow', '4.10.0', True, 90), row('codex:miss', '4.10.0', False, 5), row('claude:fast', '4.10.0', True, 20)])
        self.assertNotIn('codex:old', table)
        self.assertLess(table.index('claude:fast'), table.index('codex:slow'))
        self.assertLess(table.index('codex:slow'), table.index('codex:miss'))
        self.assertIn('0/1 · 5 s<br>missed: label', table)

    def test_the_test_card_is_a_valid_document(self):
        with tempfile.TemporaryDirectory(prefix='draftmaru-model-benchmark-test-') as made:
            path = Path(made) / 'card.json'
            path.write_text(json.dumps(benchmark.card()), encoding='utf-8')
            done = subprocess.run([sys.executable, '-B', ROOT / 'tools/design_ops.py', 'check', path], capture_output=True, text=True)
        self.assertEqual(json.loads(done.stdout)['status'], 'valid', done.stdout)

    def test_a_layer_with_another_fill_has_no_color(self):
        self.assertIsNone(benchmark.color({'fills': [{'type': 'IMAGE'}]}))
        self.assertIn('usage', subprocess.run([sys.executable, '-B', ROOT / 'tools/model_benchmark.py', '--help'], capture_output=True, text=True).stdout)


if __name__ == '__main__':
    unittest.main()
