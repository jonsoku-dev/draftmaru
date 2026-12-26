#!/usr/bin/env python3
"""Give the same three Figma tasks to models of Codex and Claude Code, grade what is in the file afterwards, and keep the table.

`run` works in the open Figma file and needs its name, so that it never starts in a file that you did not mean. It removes the layers, styles
and variables that a run added, and stops when a layer from before is gone or moved. `table` writes docs/model-benchmark.md from docs/model-benchmark.json."""
import host_versions
if __name__ == '__main__':
    host_versions.use_environment(packages=())  # Before the imports below, which an older Python does not have.

import argparse
import contextlib
import datetime
import json
import os
from pathlib import Path
import re
import shutil
import signal
import statistics
import subprocess
import sys
import tempfile
import time
import tomllib

import design_lint_sample

ROOT = Path(__file__).resolve().parents[1]
RESULTS, TABLE = ROOT / 'docs/model-benchmark.json', ROOT / 'docs/model-benchmark.md'
CARD, BRAND, EDITED = 'Benchmark card', '#8A4B2A', '#8FD3B0'
TASKS = {
    'draw': ('Draw a sign-in screen',
             "피그마에 열려 있는 파일의 빈 자리에 '동네 빵집' 앱의 모바일 로그인 화면을 하나 그려줘. 맨 위에 앱 이름, 그 아래 제목은 '어서 오세요', 입력 칸은 '이메일'과 '비밀번호', "
             f"버튼은 '로그인'이고 버튼 색은 {BRAND}야. 원래 있던 것은 바꾸지 마."),
    'edit': ('Edit three values',
             f"피그마에 열려 있는 파일의 '{CARD}' 프레임에서 버튼 글자를 '주문하기'로, 버튼 색을 {EDITED}로, 가격을 '3,900원'으로 바꿔줘. 나머지는 그대로 둬."),
    'review': ('Find three problems',
               f"피그마에 열려 있는 파일의 '{CARD}' 프레임에서 읽기 어렵거나 누르기 어려운 레이어를 모두 찾아줘. 파일은 아무것도 바꾸지 마. "
               "답의 마지막 줄에는 'LAYERS:' 뒤에 문제가 있는 레이어의 이름만 쉼표로 나눠 적어줘."),
}
PLANTED = {'Note', 'Terms', 'Delete button'}
CHECKS = {
    'screen': 'one new phone screen, 320 to 480 wide, with the title', 'texts': 'the app name, both fields and the button have the exact text', 'color': f'the button has {BRAND}',
    'no-sample': 'no name, address or sentence of the sample shop of the patterns shows', 'label': 'new button text', 'fill': 'new button color', 'price': 'new price',
    'found': 'all three planted problems are named', 'precise': 'it names layers, and none that has no problem', 'untouched': 'nothing else on the page changed'}
LIMIT = 900  # seconds for one task


def card():
    text = lambda name, value, y, size, fill, x=24, w=272: {
        'type': 'TEXT', 'name': name, 'text': value, 'x': x, 'y': y, 'w': w, 'h': round(size * 1.5), 'fontSize': size, 'font': 'Noto Sans KR/Regular', 'fill': fill}
    button = lambda name, value, y, height, size, fill, ink: {
        'type': 'FRAME', 'name': name, 'x': 24, 'y': y, 'size': [272, height], 'radius': 8, 'fill': fill,
        'children': [text(f'{name} label', value, (height - round(size * 1.5)) / 2, size, ink, 16, 240)]}
    return {'ops': [{'type': 'FRAME', 'as': 'card', 'name': CARD, 'size': [320, 340], 'radius': 12, 'fill': '#FFFFFF', 'children': [
        text('Title', '소금빵', 24, 22, '#1A1A1A'), text('Price', '3,500원', 64, 16, '#1A1A1A'), text('Note', '오늘 구운 빵만 팝니다', 96, 14, '#D0D0D0'),
        button('Order button', '담기', 136, 48, 16, '#D9762B', '#1A1A1A'), button('Delete button', '삭제', 200, 16, 10, '#EEEEEE', '#1A1A1A'),
        text('Terms', '주문한 뒤에는 바꿀 수 없습니다', 240, 6, '#1A1A1A')]}], 'inspect': ['card']}


class Figma:
    """The open page, through the tools of the installed plugin, because the workspace accepts no other version."""

    def __init__(self, file_name, folder, plugin):
        self.plugin = plugin
        self.workspace, self.folder = json.loads(self.tool('figma_control.py', 'setup-status'))['workspace'], folder
        open_file = json.loads(self.tool('figma_control.py', 'context', '--workspace', self.workspace))['context']
        if open_file['file_name'] != file_name:
            raise SystemExit(f'The open file is "{open_file["file_name"]}", not "{file_name}". Open that file in Figma and start Draftmaru there.')
        self.live = ['--workspace', self.workspace, '--file-key', open_file['file_key'], '--page-id', open_file['page_id']]

    def tool(self, *args):
        done = subprocess.run([sys.executable, '-B', self.plugin / 'tools' / args[0], *map(str, args[1:])], capture_output=True, text=True)
        if done.returncode:
            raise SystemExit(f'{args[0]} {args[1]} failed:\n{(done.stdout + done.stderr)[-1500:]}')
        return done.stdout

    def write(self, document):
        path = self.folder / 'document.json'
        path.write_text(json.dumps(document), encoding='utf-8')
        self.tool('design_ops.py', 'run', path, *self.live, '--out-dir', self.folder / 'write', '--no-lint')

    def state(self):
        """Every layer of the page by ID, and the IDs of the styles, variable collections and variables of the file."""
        self.tool('design_ops.py', 'look', '--node', 'page', *self.live, '--out-dir', self.folder / 'page', '--no-lint')
        self.tool('design_ops.py', 'look', '--list', 'styles,variables', *self.live, '--out-dir', self.folder / 'lists')
        page = json.loads((self.folder / 'page/inspect.json').read_text(encoding='utf-8'))
        lists = json.loads((self.folder / 'lists/lists.json').read_text(encoding='utf-8'))
        if page.get('truncated'):
            raise SystemExit('The page has too many layers to read them all. Nothing was removed. Use an almost empty page.')
        return ({row['id']: row for row in page['nodes']}, {row['id'] for row in lists['styles']}, {row['id'] for row in lists['variables']},
                {item['id']: row['id'] for row in lists['variables'] for item in row['variables']})

    def remove_new(self, base):
        layers, styles, collections, variables = self.state()
        if lost := [row['name'] for key, row in base[0].items() if layers.get(key, {}).get('parent') != row['parent']]:
            raise SystemExit(f'The run deleted or moved layers that were there before: {", ".join(lost)}. Nothing was removed. Undo the run in Figma, then start again.')
        ops = [{'op': 'delete', 'target': key} for key, row in layers.items() if key not in base[0] and row['parent'] in base[0]]
        ops += [{'op': 'style-delete', 'style': key} for key in sorted(styles - base[1])]
        ops += [{'op': 'collection-delete', 'collection': key} for key in sorted(collections - base[2])]
        ops += [{'op': 'variable-delete', 'variable': key} for key, owner in variables.items() if key not in base[3] and owner in base[2]]
        if ops:
            self.write({'ops': ops})


def number(version):
    return tuple(map(int, version.split('.')))


def color(row):
    """The one solid fill of a layer as #RRGGBB."""
    paints = [paint for paint in row.get('fills') or [] if paint.get('visible', True)]
    if len(paints) != 1 or paints[0]['type'] != 'SOLID':
        return None
    return '#' + ''.join(f'{round(paints[0]["color"][part] * 255):02X}' for part in 'rgb')


def words(row):
    return (row.get('text') or {}).get('characters')


def same(before, after, skip=()):
    """Every layer that was there is still there with the same values, and none was added inside one."""
    return all(after.get(key) == row for key, row in before.items() if key not in skip) and \
        not any(row['parent'] in before and before[row['parent']]['type'] != 'PAGE' for key, row in after.items() if key not in before)


def grade_draw(before, after, _answer):
    new = {key: row for key, row in after.items() if key not in before}

    def above(row):
        while row:
            yield row
            row = new.get(row['parent'])
    shown = [row for row in new.values() if words(row) and all(up.get('visible', True) for up in above(row))]
    phones = [[up['id'] for up in above(row) if 320 <= up['w'] <= 480 and up['h'] > up['w']][-1:] for row in shown if words(row) == '어서 오세요']
    screens = {key for keys in phones for key in keys}
    inside = [row for row in shown if screens & {up['id'] for up in above(row)}]
    texts = {' '.join(words(row).split()) for row in inside}
    brand = json.loads((ROOT / 'library/design-ops/patterns/ko.json').read_text(encoding='utf-8'))['brand']
    sample = [text for text in texts if brand in text or '.example' in text or text in design_lint_sample.sample_texts()]
    return {'screen': len(screens) == 1, 'texts': {'동네 빵집', '이메일', '비밀번호', '로그인'} <= texts,
            'color': any(color(up) == BRAND for row in inside if words(row) == '로그인' for up in above(row) if up is not row),
            'no-sample': bool(screens) and not sample, 'untouched': same(before, after)}


def grade_edit(before, after, _answer):
    cards = [key for key, row in before.items() if row['name'] == CARD]
    ids = {row['name']: key for key, row in before.items() if row['parent'] in cards or before.get(row['parent'], {}).get('parent') in cards}
    price, button, label = (ids[name] for name in ('Price', 'Order button', 'Order button label'))
    now = {key: after.get(key, {}) for key in (price, button, label)}

    def rest(row, *changed):
        row = {key: value for key, value in row.items() if key not in changed}
        if 'text' in row:
            row['text'] = {**row['text'], 'characters': '', 'segments': [{**part, 'start': 0, 'end': 0} for part in row['text']['segments']]}
        return row
    kept = rest(before[button], 'fills') == rest(now[button], 'fills') and all(rest(before[key]) == rest(now[key]) for key in (price, label))
    return {'label': words(now[label]) == '주문하기', 'fill': color(now[button]) == EDITED, 'price': words(now[price]) == '3,900원',
            'untouched': kept and same(before, after, now) and after.keys() == before.keys()}


def grade_review(before, after, answer):
    found = re.findall(r'LAYERS:(.*)', answer)
    named = {part.strip(' .`*\'"') for part in found[-1].split(',')} - {''} if found else set()
    # The label is part of the button that is too small, and too small itself.
    return {'found': PLANTED <= named, 'precise': bool(named) and named <= PLANTED | {'Delete button label'}, 'untouched': before == after}


GRADES = {'draw': grade_draw, 'edit': grade_edit, 'review': grade_review}


def codex_home():
    return Path(os.environ.get('CODEX_HOME') or Path.home() / '.codex')


def installed(host):
    """The folder of the plugin in a host. `codex plugin list` fails as a whole when one marketplace of the user is broken."""
    if host == 'codex':
        return max((path.parent for path in codex_home().glob('plugins/cache/*/draftmaru/*/plugin.json')), key=lambda path: number(path.name))
    listed = json.loads(subprocess.run(['claude', 'plugin', 'list', '--json'], capture_output=True, text=True, check=True).stdout)
    return Path(next(row['installPath'] for row in listed if row['id'].startswith('draftmaru@')))


def ask(command, folder, env=None):
    """The output of a host. The commands that it started end with it, so that none writes to the file after the time limit."""
    with subprocess.Popen(command, cwd=folder, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True) as process:
        try:
            return process.communicate(timeout=LIMIT)
        finally:
            with contextlib.suppress(ProcessLookupError, PermissionError):  # macOS reports EPERM when the group holds only unreaped zombies.
                os.killpg(process.pid, signal.SIGKILL)


def claude(model, prompt, folder):
    env = {key: value for key, value in os.environ.items() if key != 'CLAUDECODE' and not key.startswith('CLAUDE_')}
    said, _ = ask(['claude', '-p', prompt, '--model', model, '--output-format', 'json', '--setting-sources', '', '--strict-mcp-config',
                   '--no-session-persistence', '--plugin-dir', installed('claude'), '--permission-mode', 'acceptEdits', '--allowedTools',
                   'Bash(python3:*)', 'Bash(ls:*)', 'Bash(cat:*)', 'Read', 'Write', 'Edit', 'Glob', 'Grep', 'Skill'], folder, env)
    reply = json.loads(said)
    if reply['is_error'] or 'result' not in reply:
        raise ValueError(reply.get('result') or reply.get('subtype'))
    use = reply['usage']
    return reply['result'], {'output_tokens': use['output_tokens'], 'cost_usd': round(reply['total_cost_usd'], 3),
                             'input_tokens': use['input_tokens'] + use['cache_read_input_tokens'] + use['cache_creation_input_tokens']}


def codex(model, prompt, folder):
    settings = tomllib.loads((codex_home() / 'config.toml').read_text(encoding='utf-8'))
    off = [f'plugins.{name}.enabled=false' for name, row in settings.get('plugins', {}).items() if row.get('enabled') and not name.startswith('draftmaru@')]
    off += [f'mcp_servers.{name}.enabled=false' for name in settings.get('mcp_servers', {})]
    out, errors = ask(['codex', 'exec', '--json', '--ephemeral', '--skip-git-repo-check', '-m', model, '-s', 'workspace-write', '--add-dir',
                       (folder.parent / 'workspace').resolve(), *(part for value in ('sandbox_workspace_write.network_access=true', 'notify=[]', *off) for part in ('-c', value)),
                       prompt], folder)
    events = [json.loads(line) for line in out.splitlines() if line.startswith('{')]
    ends = [event['usage'] for event in events if event['type'] == 'turn.completed']
    said = [event['item']['text'] for event in events if event['type'] == 'item.completed' and event['item']['type'] == 'agent_message']
    if not ends or not said:
        raise ValueError(next((str(event.get('error') or event.get('message')) for event in reversed(events) if event['type'] in ('turn.failed', 'error')), errors[-300:] or 'no answer'))
    return said[-1], {'output_tokens': ends[-1]['output_tokens'], 'input_tokens': ends[-1]['input_tokens']}


HOSTS = {'claude': claude, 'codex': codex}


def record(row):
    rows = json.loads(RESULTS.read_text(encoding='utf-8')) if RESULTS.is_file() else []
    RESULTS.write_text('[\n' + ',\n'.join(json.dumps(entry) for entry in [*rows, row]) + '\n]\n', encoding='utf-8')
    print(json.dumps(row), flush=True)


def one(file_name, name, task, keep):
    """One model, one task. It records the result before it cleans up, because the cleanup can stop the benchmark."""
    host, _, model = name.partition(':')
    plugin = installed(host)
    row = {'date': datetime.date.today().isoformat(), 'plugin': json.loads((plugin / 'plugin.json').read_text(encoding='utf-8'))['version'], 'model': name, 'task': task,
           'host': re.search(r'[\d.]+', subprocess.run([host, '--version'], capture_output=True, text=True, check=True).stdout)[0]}
    with tempfile.TemporaryDirectory(prefix='draftmaru-benchmark-') as made:
        folder = Path(made).resolve()
        figma = Figma(file_name, folder, plugin)
        (folder / 'workspace').symlink_to(figma.workspace)
        (folder / 'project').mkdir()
        base = figma.state()
        if any(layer['name'] == CARD for layer in base[0].values()):
            raise SystemExit(f'The page already has a layer "{CARD}". Delete it, or open another page.')
        try:
            if task != 'draw':
                figma.write(card())
            before = figma.state()[0]
            start = time.monotonic()
            try:
                answer, use = HOSTS[host](model, TASKS[task][1], folder / 'project')
            except (ValueError, subprocess.TimeoutExpired) as problem:
                return record({**row, 'error': 'time limit' if isinstance(problem, subprocess.TimeoutExpired) else str(problem)[:200]})
            row.update(seconds=round(time.monotonic() - start), **use)
            after = figma.state()[0]
            record({**row, 'checks': GRADES[task](before, after, answer)})
            if keep:
                target = Path(keep) / f'{name.replace(":", "-")}-{task}-{datetime.datetime.now():%H%M%S}'
                shutil.copytree(folder / 'page', target)
                (target / 'answer.md').write_text(answer, encoding='utf-8')
        finally:
            figma.remove_new(base)


def table(rows):
    version = max((row['plugin'] for row in rows), key=number)
    rows = [row for row in rows if row['plugin'] == version]
    lines = []
    for name in dict.fromkeys(row['model'] for row in rows):
        mine = [row for row in rows if row['model'] == name]
        graded = [row for row in mine if 'checks' in row]
        cells = []
        for task in TASKS:
            runs = [row for row in mine if row['task'] == task]
            full = sum(all(row.get('checks', {'none': False}).values()) for row in runs)
            missed = sorted({key for row in runs for key, good in row.get('checks', {}).items() if not good} | {'error' for row in runs if 'error' in row})
            seconds = [row['seconds'] for row in runs if 'seconds' in row]
            cells.append(f'{full}/{len(runs)}' + (f' · {round(statistics.median(seconds))} s' if seconds else '') + (f'<br>missed: {", ".join(missed)}' if missed else ''))
        full = sum(all(row['checks'].values()) for row in graded)
        time_ = statistics.median(row['seconds'] for row in graded) if graded else 0
        cost = [row['cost_usd'] for row in graded if 'cost_usd' in row]
        tokens = f'{round(statistics.median(row["output_tokens"] for row in graded)):,}' if graded else '–'
        lines.append((-full / len(mine), time_, f'| `{name}` | {full}/{len(mine)} | ' + ' | '.join(cells) + f' | {tokens} | {f"{statistics.mean(cost):.2f}" if cost else "–"} |'))
    head = ['Model', 'All checks passed', *(f'{title}' for title, _ in TASKS.values()), 'Output tokens', 'Cost, USD']
    body = '\n'.join(line for *_, line in sorted(lines))
    hosts = sorted({f'{"Claude Code" if row["model"].startswith("claude:") else "Codex CLI"} {row["host"]}' for row in rows})
    checks = '\n'.join(f'| `{key}` | {text} |' for key, text in CHECKS.items())
    return f"""# Model benchmark

<!-- Written by tools/model_benchmark.py table. Do not edit. -->

How well the models of Codex and Claude Code do the same three tasks with Draftmaru {version} in a real Figma file. {len(rows)} runs, {" to ".join(sorted({min(row["date"] for row in rows), max(row["date"] for row in rows)}))}, with {" and ".join(hosts)}.

| {" | ".join(head)} |
|{"---|" * len(head)}
{body}

- A cell shows the runs that passed every check, the median time and the checks that a run missed.
- Output tokens are the median of a run. Cost is the mean of a run at API prices, as Claude Code reports it. Codex reports none.
- With so few runs of each task, one more or one less pass is chance. Read the table for large differences.

## Tasks

The prompts are in Korean and stand in `tools/model_benchmark.py`. Each run is a new conversation at the default effort of the model, with no other plugin and no MCP server. A program reads the page before and after it, and compares every layer.

1. **Draw a sign-in screen** for a bakery app, with the given title, fields, button text and button color.
2. **Edit three values** on a card: the text of a button, its color and a price.
3. **Find three problems** on the same card, and change nothing: a pale text, a tiny text and a button that is too low.

| Check | Passed when |
|---|---|
{checks}

The benchmark does not grade how good a screen looks. Personal skills and the personal `AGENTS.md` of Codex cannot be turned off, so they are part of its runs.

## Run it again

Run it after a new model or a change to a skill. It uses your Codex and Claude plans. Open a practice file in Figma, start Draftmaru there, and do not touch the page until it ends. A run removes the layers, styles and variables that it added. It cannot undo a change to something that was there before, or remove a new page or a new mode, so look at the file when a run missed `untouched`. When a layer from before is gone or moved, the benchmark removes nothing and stops.

```sh
python3 -B tools/model_benchmark.py run --file-name "NAME OF THE OPEN FILE" --model claude:claude-sonnet-5-6 --model codex:gpt-6.2-sol --runs 2
python3 -B tools/model_benchmark.py table
```

The results of every run are in [model-benchmark.json](model-benchmark.json). The table shows the newest version of Draftmaru in it.
"""


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest='command', required=True)
    run = commands.add_parser('run', help='run the tasks in the open Figma file and add the results')
    run.add_argument('--file-name', required=True, help='name of the open Figma file, as a protection')
    run.add_argument('--model', action='append', required=True, metavar='HOST:MODEL', help='claude:MODEL or codex:MODEL; repeat it for more')
    run.add_argument('--task', action='append', choices=TASKS, help='only this task; repeat it for more')
    run.add_argument('--runs', type=int, default=1)
    run.add_argument('--keep', metavar='FOLDER', help='also keep the picture of the page and the answer of each run here')
    commands.add_parser('table', help='write the table from the results')
    options = parser.parse_args(argv)
    if options.command == 'table':
        TABLE.write_text(table(json.loads(RESULTS.read_text(encoding='utf-8'))), encoding='utf-8')
        return
    if wrong := [name for name in options.model if name.partition(':')[0] not in HOSTS or not name.partition(':')[2]]:
        parser.error(f'needs claude:MODEL or codex:MODEL, not {", ".join(wrong)}')
    for _ in range(options.runs):
        for task in options.task or TASKS:
            for name in options.model:
                one(options.file_name, name, task, options.keep)


if __name__ == '__main__':
    main()
