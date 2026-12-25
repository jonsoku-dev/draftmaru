#!/usr/bin/env python3
"""Plan the rounds of the improvement loop and decide how it goes on. docs/improvement-loop.md describes the loop.

improvement_loop.py plan --coverage F --out P   write the plan of the next round to P and print the arguments for its workflow
                                                (F comes from coverage_check.py --json)
improvement_loop.py record F            store the result of a round, after its commits are on this branch
improvement_loop.py lesson TEXT         answer the signals of the last round: what you changed in the loop, or why nothing
improvement_loop.py status              print what was found, and: continue, done, redesign or stopped
improvement_loop.py restart TEXT        after "redesign": why the attempt did not end, and what is different now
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
# An area is finished when each of its files was read and this many rounds in a row found nothing major in it.
QUIET_ROUNDS = 2
# These limits end every loop: after MAX_ROUNDS an attempt ends, and after MAX_ATTEMPTS the loop does.
MAX_ROUNDS = 6
MAX_ATTEMPTS = 3
FIX_ATTEMPTS = 2  # After so many dropped fixes a finding is deferred.
FEW_FILES = 5  # So many unread files always fit in the next round, also when the last round added them.
LOOP_FILES = ('tools/improvement_loop.py', 'docs/improvement-loop.md', '.claude/workflows/improvement-round.js')
# dropped: a real defect, but its fix broke something. The next round tries it again.
OUTCOMES = ('fixed', 'dropped', 'rejected', 'deferred')
SEVERITIES = ('major', 'minor')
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
    return json.loads(path.read_bytes()) if path.is_file() else {'attempt': 1, 'earlier': [], 'rounds': []}


def findings(number, *outcomes):
    return [row for area in number['areas'].values() for row in area['findings'] if row['outcome'] in outcomes]


def open_areas(state, files):
    """The areas that are not finished, with their unread files. A reviewer read each change, so a fix does not make a file unread."""
    result = {}
    for area, paths in files.items():
        mine = [number['areas'][area] for number in state['rounds'] if area in number['areas']]
        read = {path for item in mine for path in item['read']}
        unread = [path for path in paths if path not in read]
        loud = [any(row['outcome'] in ('fixed', 'dropped') and row['severity'] == 'major' for row in item['findings']) for item in mine[-QUIET_ROUNDS:]]
        if unread or len(loud) < QUIET_ROUNDS or any(loud):
            result[area] = unread
    return result


def decide(state, files):
    rounds, still = state['rounds'], open_areas(state, files)
    if not still:
        return 'done', f'Every file was read, and {QUIET_ROUNDS} rounds in a row found nothing major in any area.'
    problem = ''
    if len(rounds) >= MAX_ROUNDS:
        problem = f'{MAX_ROUNDS} rounds did not finish: ' + ', '.join(still)
    elif len(rounds) >= 2 and all(findings(number, 'dropped') and len(findings(number, 'dropped')) >= len(findings(number, 'fixed')) for number in rounds[-2:]):
        problem = 'Two rounds in a row broke as much as they fixed.'
    elif len(rounds) >= 2 and all(number['failed'] and len(number['failed']) >= len(number['areas']) for number in rounds[-2:]):
        problem = 'Two rounds in a row gave no result for half of the areas.'
    if problem:
        return ('stopped' if state['attempt'] >= MAX_ATTEMPTS else 'redesign'), problem
    return 'continue', f'Round {len(rounds) + 1} of at most {MAX_ROUNDS}, attempt {state["attempt"]} of at most {MAX_ATTEMPTS}. Still open: ' + ', '.join(still)


def signals(state, files):
    """What the numbers of the last round say about the loop itself, not about the product."""
    if not state['rounds']:
        return []
    number, result = state['rounds'][-1], []
    reported, dropped, fixed = findings(number, *OUTCOMES), findings(number, 'dropped'), findings(number, 'fixed')
    if len(findings(number, 'rejected')) * 2 > len(reported):
        result.append('More than half of the findings were not real. Make "What counts" or the find prompt stricter.')
    if dropped and len(dropped) * 3 >= len(dropped) + len(fixed):
        result.append('A third or more of the fixes broke something. Change the fix prompt.')
    if number['failed']:
        result.append('No result for ' + ', '.join(number['failed']) + '. Split these areas or shorten their task.')
    before = open_areas({**state, 'rounds': state['rounds'][:-1]}, files)
    slow = [area for area, unread in open_areas(state, files).items() if area in number['areas'] and len(unread) > FEW_FILES and len(unread) * 2 > len(before.get(area, unread))]
    if slow:
        result.append('More than half of the unread files are still unread in ' + ', '.join(slow) + '. Split these areas.')
    return result


def known(state):
    """Earlier findings by area, each with its last outcome. A finding whose fixes failed too often is deferred, so nobody tries it forever."""
    latest, drops, result = {}, {}, {}
    for row in state['earlier'] + [{**row, 'area': area} for number in state['rounds'] for area, item in number['areas'].items() for row in item['findings']]:
        entry = {key: row[key] for key in ('title', 'file', 'outcome', 'reason', 'commit', 'repair') if key in row}
        same = (row['title'], row['file'])
        if row['outcome'] == 'dropped':
            drops[same] = drops.get(same, 0) + 1
            if drops[same] >= FIX_ATTEMPTS:
                entry.update(outcome='deferred', reason=f'{drops[same]} fixes broke something, the last one: {row["reason"]}')
        latest[same] = row['area'], entry
    for area, entry in latest.values():
        result.setdefault(area, []).append(entry)
    return result


def plan(root, coverage):
    state, files = load(root), area_files(root)
    decision, reason = decide(state, files)
    if decision != 'continue':
        raise SystemExit(f'{decision}: {reason}')
    if signals(state, files) and not state['rounds'][-1].get('lesson'):
        raise SystemExit('Answer the signals of the last round first, with: improvement_loop.py lesson TEXT\n' + '\n'.join(signals(state, files)))
    lens, earlier = list(LENSES)[len(state['rounds']) % len(LENSES)], known(state)
    return {
        'round': len(state['rounds']) + 1, 'commit': git(root, 'rev-parse', 'HEAD'), 'lens': lens, 'focus': LENSES[lens],
        'areas': {area: {'known': earlier.get(area, []),
                         'files': [{'path': path, 'read_before': path not in unread, 'untested_lines': coverage.get(path, {}).get('missing', '')} for path in files[area]]}
                  for area, unread in open_areas(state, files).items()},
    }


def checked(root, result):
    """Refuse a result that would count as progress or as quiet without saying what happened."""
    if not isinstance(result['failed'], list) or not result['areas'] and not result['failed']:
        raise ValueError('A round needs the areas with a result and the list of failed areas')
    for area, item in result['areas'].items():
        if area not in dict(AREAS) or not isinstance(item['read'], list):
            raise ValueError(f'Unknown area or no list of read files: {area}')
        item['read'] = [path.removeprefix(f'{root}/') for path in item['read']]
        for row in item['findings']:
            if row['outcome'] not in OUTCOMES or row['severity'] not in SEVERITIES or not row['title'] or not row['file'] or not row['reason']:
                raise ValueError(f'A finding needs title, file, reason, a severity of {SEVERITIES} and an outcome of {OUTCOMES}: {row}')
    return {key: result[key] for key in ('commit', 'failed', 'areas')}


def forget_rounds(state):
    """Start the rounds again. What was fixed is in the code; what was not fixed stays known."""
    return state['earlier'] + [{**row, 'area': area} for number in state['rounds'] for area, item in number['areas'].items()
                               for row in item['findings'] if row['outcome'] != 'fixed']


def restarted(root, state, files, text):
    decision, reason = decide(state, files)
    if decision != 'redesign':
        raise SystemExit(f'Only a loop that needs a redesign restarts. This one says {decision}: {reason}')
    if not git(root, 'diff', '--name-only', state['rounds'][0]['commit'], 'HEAD', '--', *LOOP_FILES):
        raise SystemExit('Nothing in the loop changed since this attempt began, so it would end the same way. Change and commit one of: ' + ', '.join(LOOP_FILES))
    return {'attempt': state['attempt'] + 1, 'earlier': forget_rounds(state), 'rounds': [],
            'attempts': [*state.get('attempts', []), {'ended': reason, 'redesign': text}]}


def report(state, files):
    rows = [f'attempt {index} ended: {item["ended"]} Redesign: {item["redesign"]}' for index, item in enumerate(state.get('attempts', []), 1)]
    rows += [f'round {index}: ' + ', '.join(f'{len(findings(number, outcome))} {outcome}' for outcome in OUTCOMES)
             + (f'. Lesson: {number["lesson"]}' if number.get('lesson') else '') for index, number in enumerate(state['rounds'], 1)]
    rows += [f'deferred: {row["file"]}: {row["title"]} ({row["reason"][:200]})' for items in known(state).values() for row in items if row['outcome'] == 'deferred']
    rows += [f'signal: {text}' for text in signals(state, files) if not state['rounds'][-1].get('lesson')]
    return '\n'.join([*rows, ': '.join(decide(state, files))])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest='command', required=True)
    planner = commands.add_parser('plan')
    planner.add_argument('--coverage', type=Path, required=True)
    planner.add_argument('--out', type=Path, required=True)
    commands.add_parser('record').add_argument('result', type=Path)
    commands.add_parser('lesson').add_argument('text')
    commands.add_parser('status')
    commands.add_parser('restart').add_argument('text')
    commands.add_parser('reset')
    args = parser.parse_args(argv)
    if args.command == 'plan':
        result = plan(ROOT, json.loads(args.coverage.read_bytes()))
        args.out.write_text(json.dumps(result, indent=1), encoding='utf-8')
        print(json.dumps({**result, 'plan': str(args.out.resolve()), 'areas': list(result['areas'])}))
        return 0
    state, files = load(ROOT), area_files(ROOT)
    if args.command == 'record':
        state['rounds'].append(checked(ROOT, json.loads(args.result.read_bytes())))
    elif args.command == 'lesson':
        state['rounds'][-1]['lesson'] = args.text
    elif args.command == 'restart':
        state = restarted(ROOT, state, files, args.text)
    elif args.command == 'reset':
        state = {'attempt': 1, 'earlier': forget_rounds(state), 'rounds': []}
    if args.command != 'status':
        atomic_write_json(ROOT / STATE, state)
    print(report(state, files))
    return 0


if __name__ == '__main__':
    sys.exit(main())
