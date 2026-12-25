#!/usr/bin/env python3
"""Plan the rounds of the improvement loop and decide when it ends. docs/improvement-loop.md describes the loop.

improvement_loop.py plan --coverage F --out P   write the plan of the next round to P and print the arguments for its workflow
                                                (F comes from coverage_check.py --json)
improvement_loop.py record F            store the result of a round, after its commits are on this branch
improvement_loop.py status              print what was found, and: continue, done or pause
improvement_loop.py reset               start a new loop, but keep what earlier loops rejected or deferred
"""
if __name__ == '__main__' and not __package__:
    import host_versions
    host_versions.use_environment(())

import argparse
import json
from pathlib import Path
import re
import subprocess
import sys

from private_io import atomic_write_json

ROOT = Path(__file__).resolve().parents[1]
STATE = '.draftmaru/improvement-loop/state.json'
LENSES = {
    'behavior': 'wrong results: input that a user can give and that gives a wrong result, a crash or a message that does not help; two files that disagree about a format; behavior that the documentation or a message describes differently',
    'failure': 'bad moments: interruption, timeout, retry, two processes at once, a full or read-only disk, malformed or hostile input, and above all the lines that no test runs',
    'simplify': 'less code: code that nothing can reach, a second copy of a function that exists, a layer or option with one user, work done twice. Behavior stays the same',
}
QUIET_ROUNDS = 2
MAX_ROUNDS = 12
# dropped: a real defect, but its fix broke something. The next round tries it again.
OUTCOMES = ('fixed', 'dropped', 'rejected', 'deferred')
CODE = re.compile(r'\.(py|js|cjs|mjs|jsx|css|sh)$')
NOT_OURS = re.compile(r'tests/|vendor/|library/docs-site/|library/figma-recipes/bundled/')
# A file belongs to the first area that matches. The last one takes the rest, so no file is left out.
AREAS = (
    ('examples', r'^(apps|examples)/'),
    ('panel', r'^(panel-ui|claude-status|docs|skills)/|panel|pet|skin'),
    ('web-import', r'/web_|chromium|browser|html_asset|asset_place|asset_ex'),
    ('design-operations', r'design_ops|input_effect|native_style|operation_detail|apply_|component_prop'),
    ('components', r'^library/|refactor|semantic_|component|token|family|owned_|design_system|color|native_provision|native_edit'),
    ('drafts', r'draft|direction|idea|flow_|foundation|design_kit|design_pattern|route_|starter|prototype'),
    ('quality', r'design_|review|audit(?!_log)|alignment|craft|lint'),
    ('control', r'control|daemon|workspace|relay|queue|local_|private|figma_bridge|sync|figma_follow|code\.js|live|serve|change_journal|runtime|profile|dynamic'),
    ('graph-and-devices', r'graph|native|device|specification|handoff|annotation|platform|figma_|api_|framework|snapshot'),
    ('startup-and-checks', ''),
)


def git(root, *args):
    return subprocess.run(['git', '-C', str(root), *args], check=True, capture_output=True, text=True).stdout.strip()


def area_files(root):
    areas = {name: [] for name, _pattern in AREAS}
    for path in git(root, 'ls-files').split('\n'):
        if CODE.search(path) and not NOT_OURS.match(path):
            areas[next(name for name, pattern in AREAS if re.search(pattern, path))].append(path)
    return areas


def load(root):
    path = root / STATE
    return json.loads(path.read_bytes()) if path.is_file() else {'earlier': [], 'rounds': []}


def open_areas(state, files):
    """An area is finished after quiet rounds in a row, when every file was read and no other area changed it since."""
    result = {}
    for area, paths in files.items():
        read, quiet = set(), 0
        for number in state['rounds']:
            mine = number['areas'].get(area)
            changed = set(number['changed']) & set(paths)
            read = (read | set(mine['read'] if mine else ())) - changed
            quiet = 0 if changed or (mine and any(row['outcome'] in ('fixed', 'dropped') for row in mine['findings'])) else quiet + bool(mine)
        unread = [path for path in paths if path not in read]
        if quiet < QUIET_ROUNDS or unread:
            result[area] = unread
    return result


def decide(state, files):
    rounds = state['rounds']
    if not open_areas(state, files):
        return 'done', 'Every file was read and the last rounds found nothing to change.'
    if len(rounds) >= 2 and all(count(number, 'dropped') and count(number, 'dropped') >= count(number, 'fixed') for number in rounds[-2:]):
        return 'pause', 'Two rounds in a row broke as much as they fixed. A person must look at the approach.'
    if len(rounds) >= MAX_ROUNDS:
        return 'pause', f'{MAX_ROUNDS} rounds did not finish the loop. A person must decide whether it goes on.'
    return 'continue', 'Still open: ' + ', '.join(open_areas(state, files))


def count(number, outcome):
    return sum(row['outcome'] == outcome for area in number['areas'].values() for row in area['findings'])


def plan(root, coverage):
    state, files = load(root), area_files(root)
    decision, reason = decide(state, files)
    if decision != 'continue':
        raise SystemExit(f'{decision}: {reason}')
    number = len(state['rounds'])
    lens = list(LENSES)[number % len(LENSES)]
    known = {}
    for row in state['earlier'] + [{**row, 'area': area} for item in state['rounds'] for area, result in item['areas'].items() for row in result['findings']]:
        known.setdefault(row['area'], []).append({key: row[key] for key in ('title', 'file', 'outcome', 'reason')})
    return {
        'round': number + 1, 'commit': git(root, 'rev-parse', 'HEAD'), 'lens': lens, 'focus': LENSES[lens],
        'areas': {area: {'known': known.get(area, []),
                         'files': [{'path': path, 'read_before': path not in unread, 'untested_lines': coverage.get(path, {}).get('missing', '')} for path in files[area]]}
                  for area, unread in open_areas(state, files).items()},
    }


def checked(root, result):
    """Refuse a result that would count as progress or as quiet without saying what happened."""
    for area, item in result['areas'].items():
        if area not in dict(AREAS) or not isinstance(item['read'], list):
            raise ValueError(f'Unknown area or no list of read files: {area}')
        for row in item['findings']:
            if row['outcome'] not in OUTCOMES or not row['title'] or not row['file'] or not row['reason']:
                raise ValueError(f'A finding needs title, file, reason and an outcome of {OUTCOMES}: {row}')
    return {'commit': result['commit'], 'changed': git(root, 'diff', '--name-only', result['commit'], 'HEAD').split('\n'), 'areas': result['areas']}


def report(state, files):
    rows = [f'round {index}: ' + ', '.join(f'{count(number, outcome)} {outcome}' for outcome in OUTCOMES) for index, number in enumerate(state['rounds'], 1)]
    rows += [f'deferred: {row["file"]}: {row["title"]} ({row["reason"]})' for number in state['rounds'] for area in number['areas'].values()
             for row in area['findings'] if row['outcome'] == 'deferred']
    return '\n'.join([*rows, ': '.join(decide(state, files))])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest='command', required=True)
    planner = commands.add_parser('plan')
    planner.add_argument('--coverage', type=Path, required=True)
    planner.add_argument('--out', type=Path, required=True)
    commands.add_parser('record').add_argument('result', type=Path)
    commands.add_parser('status')
    commands.add_parser('reset')
    args = parser.parse_args(argv)
    if args.command == 'plan':
        result = plan(ROOT, json.loads(args.coverage.read_bytes()))
        args.out.write_text(json.dumps(result, indent=1), encoding='utf-8')
        print(json.dumps({**result, 'plan': str(args.out.resolve()), 'areas': list(result['areas'])}))
        return 0
    state = load(ROOT)
    if args.command == 'record':
        state['rounds'].append(checked(ROOT, json.loads(args.result.read_bytes())))
    elif args.command == 'reset':
        state['earlier'] += [{**row, 'area': area} for number in state['rounds'] for area, item in number['areas'].items()
                             for row in item['findings'] if row['outcome'] != 'fixed']
        state['rounds'] = []
    if args.command != 'status':
        atomic_write_json(ROOT / STATE, state)
    print(report(state, area_files(ROOT)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
