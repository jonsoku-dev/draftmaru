#!/usr/bin/env python3
"""Draw and edit in Figma Design with one JSON document of operations.

  check FILE      compile and validate, without Figma
  compile FILE    print the canonical payload
  run FILE        apply it in Figma, then render, inspect and lint the result
  look            read the page: render layers, inspect them, list styles, variables, components
  catalog         every operation and property, with one example each

FILE is a path or "-" for standard input. Smallest document: {"ops": [{"type": "TEXT", "text": "Hello"}]}
Exit codes: 0 done, 1 the document has errors, 2 Figma did not apply it.
"""
from __future__ import annotations

import sys
if __name__ == '__main__':
    sys.dont_write_bytecode = True
    import host_versions
    host_versions.use_environment()

import argparse
import base64
import json
import os
from pathlib import Path
import re
import shlex
import unicodedata

import design_ops_compile as compiler
from design_ops_rules import MAX_ERRORS
import design_ops_sugar as sugar
from design_ops_types import catalog, contract, nearest, typings
from design_ops_values import PROP_RANGES
import private_io

GOOD = frozenset({'applied', 'checked', 'looked'})
SUFFIX = {'PNG': 'png', 'JPG': 'jpg', 'SVG': 'svg', 'PDF': 'pdf', 'MP4': 'mp4', 'WEBM': 'webm', 'GIF': 'gif'}
MAX_FINDINGS = 25
MAX_ROWS = 200
# Names that the kit and the theme give to their own parts.
INNER = ('auto/', 'kit.', 'craft.', 'kit/', 'icon/')
MAX_REFS = 40


def _print(value):
    # Text in Figma can hold half an emoji, which no terminal can print.
    print(json.dumps(value, ensure_ascii=False, indent=1, allow_nan=False).encode('utf-8', 'backslashreplace').decode())


def _load(name):
    """Return ``(document, folder)``. Relative image and theme paths start at the folder of the document."""
    raw = sys.stdin.buffer.read() if name == '-' else Path(name).read_bytes()
    return json.loads(raw), Path.cwd() if name == '-' else Path(name).resolve().parent


# Results -------------------------------------------------------------------------------------------


def _check_out_dir(folder):
    """Refuse a folder that cannot hold the results. After the batch ran it is too late to call the document invalid."""
    existing = next(item for item in (folder.absolute(), *folder.absolute().parents) if item.exists())
    if private_io.has_user_symlink_ancestor(folder):
        message = f'{folder} is or lies below a symlink. Use the real path'
    elif not existing.is_dir():
        message = f'{existing} is a file. Choose a folder'
    elif not os.access(existing, os.W_OK | os.X_OK):
        message = f'{existing} is not writable. Choose another folder'
    else:
        return
    raise compiler.DesignOpsError([{'op': None, 'path': '--out-dir', 'message': message}])


def _write_renders(rows, out_dir):
    """Write the images owner-only and return their rows without base64."""
    result, used = [], set()
    for row in rows:
        # macOS takes both Unicode forms of a name for one file.
        name = re.sub(r'[^\w.-]+', '-', unicodedata.normalize('NFC', str(row.get('name') or row.get('id')))).strip('-.')[:60] or 'render'
        suffix = SUFFIX.get(row.get('format'), 'bin')
        stem, count = name, 1
        while f'{stem}.{suffix}'.lower() in used:
            count += 1
            stem = f'{name}-{count}'
        used.add(f'{stem}.{suffix}'.lower())
        path = out_dir / f'{stem}.{suffix}'
        # A folder that already exists keeps its permissions.
        private_io.atomic_write(path, base64.b64decode(row['base64']), create_parent=not out_dir.exists())
        result.append({'path': str(path), **{key: row[key] for key in ('id', 'width', 'height') if key in row}})
    return result


def _outline(rows):
    """One short line per layer, indented by depth: ``12:3 FRAME "Card" 320x200``."""
    lines = []
    for row in rows:
        size = f" {row['w']:g}x{row['h']:g}" if 'w' in row else ''
        text = f" {json.dumps(row['text'], ensure_ascii=False)}" if 'text' in row else ''
        more = f" (+{row['children']} inside)" if 'children' in row else ''
        lines.append(f"{'  ' * row['depth']}{row['id']} {row['type']} {json.dumps(row['name'], ensure_ascii=False)}{size}{text}"
                     f"{' hidden' if row.get('visible') is False else ''}{more}")
    return lines


def _short(value):
    """One variable or style value as a person writes it."""
    if isinstance(value, dict) and {'r', 'g', 'b'} <= set(value):
        alpha = value.get('a', value.get('opacity', 1))
        return '#' + ''.join(f'{round(value[part] * 255):02X}' for part in 'rgb') + (f'{round(alpha * 255):02X}' if alpha < 1 else '')
    if isinstance(value, dict) and value.get('type') == 'VARIABLE_ALIAS':
        return value['id']
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


def _table(name, rows):
    """One line per item; the file has the rest."""
    if name == 'variables':
        known = {item['id']: f"{group['name']}/{item['name']}" for group in rows for item in group['variables']}
        lines = []
        for group in rows:
            for item in group['variables']:
                values = {mode: _short(value) for mode, value in item['values'].items()}
                values = {mode: f'-> {known[value]}' if value in known else value for mode, value in values.items()}
                same = len(set(values.values())) == 1
                lines.append(f"{group['name']}/{item['name']}: " + (next(iter(values.values())) if same else ', '.join(f'{mode} {value}' for mode, value in values.items())))
            if not group['variables']:
                lines.append(f"{group['name']}: no variables")
        return lines
    if name == 'library-variables':
        return [f"{group['library']} / {group['name']}/{item['name']}: {item['type']} key:{item['key']}" for group in rows for item in group['variables']]
    if name == 'styles':
        def value(row):
            if row['kind'] == 'TEXT':
                high = row.get('lineHeight') or {}
                return f"{row['fontName']['family']} {row['fontName']['style']} {row['fontSize']:g}" + (f"/{high['value']:g}{'%' if high.get('unit') == 'PERCENT' else ''}" if 'value' in high else '')
            return ', '.join(_short({**item['color'], 'opacity': item.get('opacity', 1)}) if isinstance(item, dict) and item.get('type') == 'SOLID' else str(item.get('type', '')).lower()
                             for item in row.get('paints') or row.get('effects') or row.get('layoutGrids') or [])
        return [f"{row['kind']} {row['name']}: {value(row)}".rstrip(': ') for row in rows]
    if name == 'not-imported':
        return [f"{row['id']} {row['element_id']} {row['w']:g}x{row['h']:g} in {json.dumps(row['screen']['name'], ensure_ascii=False)}: {row['reason']}" for row in rows]
    if name in ('components', 'all-components'):
        return [f"{row['id']} {row['type']} {json.dumps(row['name'], ensure_ascii=False)} {row['w']:g}x{row['h']:g}" + (f" on {row['page']}" if 'page' in row else '')
                + (f" ({', '.join(re.sub(r'#-?\d+:-?\d+$', '', key) for key in row['props'])})" if row.get('props') else '') for row in rows]
    return rows


def _own_names(names):
    """The names to print: what the author named, and only the outer ones when there are many."""
    own = [name for name in names if not name.startswith(INNER)]
    if len(own) > MAX_REFS:
        known = set(own)
        own = [name for name in own if not any(name[:at] in known for at, letter in enumerate(name) if letter in '/.')]
    return own[:MAX_REFS]


def _write_json(path, value):
    private_io.atomic_write_json(path, value, create_parent=not path.parent.exists())
    return str(path)


def _write_lists(lists, out_dir):
    result = {'path': _write_json(out_dir / 'lists.json', lists)}
    for name, rows in lists.items():
        lines = _table(name, rows)
        result[name] = lines[:MAX_ROWS] + ([f'... {len(lines) - MAX_ROWS} more in the file'] if len(lines) > MAX_ROWS else [])
    return result


def _lint(result, profile, theme, fix_out=None):
    import design_lint
    found = design_lint.lint_snapshot(result, profile=profile, theme=theme)
    fixes = {}
    if fix_out:
        try:
            fixes['fixes'] = design_lint.write_fixes(found, fix_out)
        except OSError as problem:
            fixes['fixes'] = f'the fixes were not written: {problem}'
    findings = found.pop('findings', [])
    result = {**found, **fixes, 'findings': findings[:MAX_FINDINGS]}
    if len(findings) > MAX_FINDINGS:
        result['more'] = len(findings) - MAX_FINDINGS
    return result


def _completion(result):
    """What is still open before the author may call the work done."""
    steps = [f"open {'the PNG' if result.get('renders') else 'a PNG of the changed layer (look --render)'} and look at the change"]
    if result.get('mismatches'):
        steps.insert(0, 'correct the values under mismatches')
    if result['scope'] == 'screen':
        steps.append('before you call it delivered: the native handoff check in references/local-design-audit.md')
    return {'scope': result['scope'], 'before_done': steps}


def _command(args, *extra, page=None):
    return shlex.join(['python3', '-B', str(Path(__file__).resolve()), 'look', '--workspace', str(args.workspace.resolve()),
                       '--file-key', args.file_key, '--page-id', page or args.page_id, *extra])


def _report(reply, args, *, paths=(), theme=None, lint=True, profile='product', quiet=()):
    """Print a short account of the reply and return the exit code."""
    result = reply.get('result') if isinstance(reply.get('result'), dict) else {}
    status = result.get('status') or reply.get('state') or 'unknown'
    plan_id = result.get('plan_id') or reply.get('plan_id')
    out = {'status': status, 'plan_id': plan_id}
    # Figma counts the operations of the compiled batch, where every nested layer is one; the author knows only the document.
    for row in (*(result.get('warnings') or ()), *(result.get('rollback') or {}).get('conflicts', ())):
        row['message'] = re.sub(r'\bops\[(\d+)\]', lambda at: paths[int(at[1])] if int(at[1]) < len(paths) else at[0], row['message'])
    failed = result.get('failed')
    if failed:
        index = failed.get('index')
        where = {'at': paths[index]} if isinstance(index, int) and 0 <= index < len(paths) else {}
        out['failed'] = {**where, **failed}
        out['safe_to_retry'] = result.get('safe_to_retry')
        if re.search(r'Limited to \d+ modes?', str(failed.get('message'))):
            out['hint'] = ('The plan of this file allows fewer modes in one collection. Build the document again with --single-mode light, '
                           'or run it in a file of a team with a larger plan')
        elif 'related_links' in str(failed.get('message')):
            out['hint'] = 'This file does not allow developer links, which belong to Dev Mode. Leave out the dev-resource operations, or put the link into an annotation'
    if reply.get('error'):
        out['error'] = reply['error']
    if reply.get('page_deleted'):
        out['cleared'] = {'plans': reply['page_deleted'], 'why': 'their page no longer exists, so writes in this file are open again'}

    def save(key, write):
        """A file that cannot be written does not change what Figma did, so the status stays."""
        try:
            out[key] = write()
        except (OSError, ValueError) as problem:
            advice = 'Do not run the document again. Read the layers with look and another --out-dir' if status == 'applied' else 'Use another --out-dir'
            out['output_error'] = f'the result files were not saved: {problem}. {advice}'

    # What needs an answer comes first; long lists go to files, because an agent pays for every line that is printed.
    if result.get('renders'):
        save('renders', lambda: _write_renders(result['renders'], args.out_dir))
    for key in ('mismatches', 'warnings', 'rollback', 'deleted', 'receipt'):
        if result.get(key):
            out[key] = result[key]
    if status == 'applied' and result.get('scope'):
        out['completion'] = _completion({**result, 'renders': out.get('renders')})
    refs, reused = result.get('refs') or {}, result.get('reused') or []
    if named := _own_names(refs):
        out['refs'] = {name: refs[name] for name in named}
    if reused:
        out['reused'] = len(reused)
    if len(refs) > len(out.get('refs', {})) or reused:
        save('all_refs', lambda: {'path': _write_json(args.out_dir / 'refs.json', {'refs': refs, 'reused': reused}), 'refs': len(refs), 'reused': len(reused)})
    lists = {name: rows for name, rows in (result.get('lists') or {}).items() if name not in quiet}
    if lists:
        save('lists', lambda: _write_lists(lists, args.out_dir))
    inspect = result.get('inspect')
    if inspect and inspect.get('outline'):
        out['outline'] = _outline(inspect['outline'])
        if inspect.get('truncated'):
            out['truncated'] = True
    if inspect and inspect.get('nodes'):
        save('inspect', lambda: {'path': _write_json(args.out_dir / 'inspect.json', inspect), 'nodes': len(inspect['nodes']),
                                 **({'truncated': True} if inspect.get('truncated') else {})})
        if lint:
            try:
                out['lint'] = _lint(result, profile, theme, args.fix_out)
            except (ImportError, OSError, ValueError, KeyError, TypeError) as problem:
                out['lint'] = {'error': f'the lint did not run: {type(problem).__name__}: {problem}'}
    if result.get('timing'):
        out['timing'] = result['timing']
    if status not in GOOD and not result and args.command == 'run':
        # Only a lost answer leaves the outcome open; a reported failure is already final.
        if reply.get('state') == 'uncertain' and plan_id:
            out['next'] = 'Figma took the batch but the answer did not arrive. Read the outcome before you run it again: ' + _command(
                args, '--reconcile', plan_id)
        elif reply.get('state') in ('expired', 'pending') and 'claimed' not in (reply.get('phases') or ()):
            out['next'] = ('Figma never took the batch, so nothing changed. Check that the plugin is open on this page and that no other '
                           'batch runs in this file (figma_control.py sessions), then run it again')
    _print(out)
    if status not in GOOD:
        return 2
    # A read without its files can run again. A batch that Figma applied must not.
    return 1 if 'output_error' in out and status != 'applied' else 0


def _dispatch(kind, payload, args):
    import figma_control
    options = {} if args.timeout is None else {'timeout': args.timeout}
    try:
        return figma_control.run_dynamic_plan(args.workspace, kind=kind, file_key=args.file_key, page_id=args.page_id,
                                              payload=payload, **options)
    except (figma_control.ControlDiagnostic, ValueError, OSError) as problem:
        message = str(problem)
        waiting = re.search(r'"reconcile":"([0-9a-f]{32})"', message)
        out = {'status': 'no-result', 'error': message}
        if waiting:
            page = re.search(r'Open page (\S+) in Figma', message)
            other = f'open page {page[1]} in Figma and ' if page and page[1] != args.page_id else ''
            out['next'] = f'First {other}read the outcome of the earlier batch: ' + _command(
                args, '--reconcile', waiting[1], page=page and page[1])
            if other:
                out['if_that_page_was_deleted'] = _command(args, '--list', 'pages')
        _print(out)
        return None


# Commands ------------------------------------------------------------------------------------------


def _errors(problem):
    rows = problem.errors
    _print({'status': 'invalid', 'count': len(rows), 'errors': rows[:MAX_ERRORS]})
    return 1


def _compiled(args, **override):
    document, folder = _load(args.file)
    if isinstance(document, dict):
        document = {**document, **override}
    return document, folder, compiler.compile_document(document, folder)


def check(args):
    _, _, done = _compiled(args)
    payload = done.payload
    names = [op['as'] for op in payload['ops'] if 'as' in op]
    _print({'status': 'valid', 'operations': len(payload['ops']), 'refs': _own_names(names), 'all_refs': len(names),
            'render': [target for row in payload.get('render', []) for target in row.get('screens', [row['target']])], 'warnings': done.warnings})
    return 0


def compile_file(args):
    _, _, done = _compiled(args)
    for row in done.warnings:
        print(f"warning: {row['path']}: {row['message']}", file=sys.stderr)
    if args.out:
        private_io.atomic_write_json(args.out, done.payload)
        print(args.out)
    else:
        _print(done.payload)
    return 0


def run(args):
    document, folder, done = _compiled(args, **({'dryRun': True} if args.dry_run else {}))
    theme = document.get('theme')
    if isinstance(theme, str):
        theme = json.loads((folder / theme).read_bytes())
    for row in done.warnings:
        print(f"warning: {row['path']}: {row['message']}", file=sys.stderr)
    if not args.dry_run:
        _check_out_dir(args.out_dir)
    reply = _dispatch('design-ops', done.payload, args)
    if reply is None:
        return 2
    profile = args.profile or {key: theme[key] for key in ('surface', 'platform') if key in theme} if theme else args.profile or 'product'
    return _report(reply, args, paths=done.paths, theme=theme, lint=not args.no_lint, profile=profile)


def look(args):
    if args.outline is not None and (args.node or args.render):
        raise ValueError('--outline finds layers; read or render them with --node or --render in a second call')
    targets = args.node if args.outline is None else args.outline or ['page']
    inspect = {'targets': targets, **({'depth': args.depth} if args.depth is not None else {}), **({'outline': True} if args.outline is not None else {})} if targets else None
    render = [{'target': target, **({'scale': args.scale} if args.scale else {}), **({'format': args.format} if args.format else {})} for target in args.render or args.node or []]
    names = [name.strip() for name in (args.list or '').split(',') if name.strip()]
    # The lint names a variable for a raw value only when it knows the variables of the file.
    quiet = ['variables'] if args.node and not args.no_lint and 'variables' not in names else []
    payload = compiler.compile_look(render=render, inspect=inspect, reconcile=args.reconcile, lists=[*names, *quiet])
    reply = _dispatch('design-look', payload, args)
    if reply is None:
        return 2
    return _report(reply, args, lint=not args.no_lint, profile=args.profile or 'product', quiet=quiet)


def _signature(name, spec):
    fields = [*spec['req'], *(f'[{field}]' for field in spec['opt'])]
    return f"{name}: {', '.join(fields)}"


def _show_operation(group, name):
    spec, row = contract()['ops'][name], group['ops'][name]
    print(f"{_signature(name, spec)}\n  {row['summary']}")
    for field, values in spec.get('enum', {}).items():
        print(f"  {field}: {' | '.join(values)}")
    if 'on' in spec and len(spec['on']) <= 8:
        print(f"  target: {', '.join(spec['on'])}")
    print('  ' + json.dumps(row['example'], ensure_ascii=False))


def _values(spec):
    if spec['value'] == 'enum':
        return ' | '.join(spec['enum'])
    if spec['value'] == 'styleRef':
        return '{"$style": "Name"} or "Name"'
    if spec['value'] == 'json':
        name = re.sub(r'^(?:Readonly)?Array<(.+)>$|^(.+)\[\]$', lambda match: match[1] or match[2], spec['shape'])
        rows = typings().shapes(name) if re.fullmatch(r'\w+', name) else [name]
        return ('list of ' if name != spec['shape'] else '') + ('\n    ' + '\n    '.join(rows) if len(rows) > 1 else (rows or [name])[0])
    return spec.get('note') or spec['value']


def _show_property(name):
    table = contract()
    spec = table['props'].get(name) or table['styleProps'].get(name)
    if spec is None:
        spec = {'value': 'text range only', 'on': ['text-range']}
    nullable = ' | null' if spec.get('nullable') else ''
    print(f"{name}: {_values(spec)}{nullable}\n  on: {', '.join(spec['on'])}")
    low_high = PROP_RANGES.get(name)
    if low_high:
        print(f"  range: {low_high[0]} to {'any' if low_high[1] is None else low_high[1]}{', whole number' if low_high[2] else ''}")
    if name in table['bindable']['node'] or name in table['bindable']['text']:
        print('  also takes {"$var": "Collection/name"}')
    if name in table['styleProps']:
        print(f"  on styles: {', '.join(table['styleProps'][name]['on'])}")
    if name in table['textRangeProps']:
        print('  also on text ranges')
    if (example := property_example(name, spec)) is not None:
        print('  example: ' + json.dumps({'props': {name: example}}, ensure_ascii=False))
    if spec.get('beta'):
        print('  beta: Figma can still change it')


def property_example(name, spec):
    """One value that the check accepts, or None."""
    known = catalog()['propExamples']
    if name in known:
        return known[name]
    kind = spec['value']
    if kind == 'number':
        low, high, *_ = PROP_RANGES.get(name, (0, None))
        return high / 2 if isinstance(high, int) else max(low, 16 if low < 1 else 2 if low < 3 else 3)
    return {'boolean': True, 'enum': spec.get('enum', [''])[-1], 'string': 'Text', 'styleRef': {'$style': 'Group/Name'}}.get(kind)


def _show_type(name):
    row = catalog()['topics'].get(name, {'text': 'A layer type.', 'example': {'type': name, 'as': name.lower().replace('_', '-')}})
    print(f"{name}: {row['text']}\n  {json.dumps(row['example'], ensure_ascii=False)}")
    if name in contract()['nodeTypes']['creatable'] and name != 'SVG':
        print(f"  properties: {', '.join(key for key, spec in contract()['props'].items() if name in spec['on'])}")


def show_catalog(args):
    groups, table = catalog()['groups'], contract()
    if args.name:
        group = next((row for row in groups if args.name in row['ops']), None)
        if group:
            _show_operation(group, args.name)
        elif args.name in table['props'] or args.name in table['styleProps'] or args.name in table['textRangeProps']:
            _show_property(args.name)
        elif args.name in sugar.SUGAR:
            print(f'{args.name}: {sugar.SUGAR[args.name]}')
        elif args.name in catalog()['topics'] or args.name in table['nodeTypes']['creatable']:
            _show_type(args.name)
        elif typings().named(args.name):
            print('\n'.join([f'{args.name}:', *(f'  {row}' for row in typings().shapes(args.name))]))
        elif args.name in table['excludedProps']:
            print(f"{args.name}: not settable; {table['excludedProps'][args.name]}")
        else:
            options = [*table['ops'], *table['props'], *sugar.SUGAR, *catalog()['topics'], *table['nodeTypes']['creatable']]
            print(f"unknown name {args.name!r}{nearest(args.name, options)}", file=sys.stderr)
            return 1
        return 0
    if args.group:
        chosen = [row for row in groups if row['id'] == args.group]
        for name in chosen[0]['ops']:
            _show_operation(chosen[0], name)
        print(f"properties: {', '.join(chosen[0]['props']) or 'none'}")
        for row in catalog()['uiOnly']:
            if row['group'] == args.group:
                print(f"not possible: {row['feature']}. {row['reason']}")
        return 0
    print('Document: {"ops": [...], "images": {name: path}, "theme": path or object, "render": true | [...], "inspect": true | [...]}')
    print('Refer to layers by id ("12:3"), by an earlier "as" name, as "page" or as "selection" (what the user has selected). Values: {"$var": "Collection/name"}, {"$style": "Name"}, {"$ref": "as"}.')
    print('Short notation: ' + '; '.join(f'{name}: {text}' for name, text in sugar.SUGAR.items()))
    print('Reaction: {"on": "click", "to": "as-or-id", "animate": "smart|dissolve|push-left", "duration": 300, "easing": "ease-out"} (milliseconds; the direction is where the layer moves to, see "catalog animate")')
    print(f"More answers: catalog {' | '.join(catalog()['topics'])}")
    for group in groups:
        print(f"\n{group['title']} (--group {group['id']})")
        for name, row in group['ops'].items():
            print(f"  {_signature(name, table['ops'][name])}\n    {row['summary']}")
        if group['props']:
            print(f"  properties: {', '.join(group['props'])}")
    return 0


def parser():
    root = argparse.ArgumentParser(prog='design_ops.py', description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = root.add_subparsers(dest='command', required=True, metavar='COMMAND')

    def live(command):
        command.add_argument('--workspace', type=Path, required=True, help='private control workspace of the open plugin')
        command.add_argument('--file-key', required=True)
        command.add_argument('--page-id', required=True)
        command.add_argument('--out-dir', type=Path, default=Path('design-ops-out'), help='folder for renders and inspect.json (default: %(default)s)')
        command.add_argument('--timeout', type=float, help='seconds to wait for Figma')
        command.add_argument('--profile', choices=_surfaces(), help='what the lint compares with (default: the theme, else product)')
        command.add_argument('--no-lint', action='store_true', help='skip the craft lint')
        command.add_argument('--fix-out', type=Path, help='write the repairs that can be computed as a document, to check and run next')

    command = commands.add_parser('check', help='compile and validate, without Figma')
    command.add_argument('file', metavar='FILE')
    command.set_defaults(run=check)
    command = commands.add_parser('compile', help='print the canonical payload')
    command.add_argument('file', metavar='FILE')
    command.add_argument('--out', type=Path)
    command.set_defaults(run=compile_file)
    command = commands.add_parser('run', help='apply the document in Figma')
    command.add_argument('file', metavar='FILE')
    live(command)
    command.add_argument('--dry-run', action='store_true', help='resolve everything in Figma but change nothing')
    command.set_defaults(run=run)
    command = commands.add_parser('look', help='render, inspect or list, without changes')
    live(command)
    command.add_argument('--node', nargs='+', metavar='ID', help='inspect and render these layers; "page" is the whole page, "selection" what the user selected')
    command.add_argument('--outline', nargs='*', metavar='ID', help='list id, type, name, size and text of the layers under these (default: page), without rendering')
    command.add_argument('--depth', type=int, help='levels below each --node (default: all) or --outline (default: 3)')
    command.add_argument('--render', nargs='+', metavar='ID', help='render these layers instead')
    command.add_argument('--scale', type=float, help='render scale (default 1)')
    command.add_argument('--format', help='PNG (default), JPG, SVG, PDF; or MP4, WEBM and GIF of an animated frame that lies directly on a page')
    command.add_argument('--list', metavar='NAMES', help='comma separated: styles, variables, library-variables (of the enabled team libraries), components, all-components (every page), not-imported (what a web import could not bring over), pages, animations, shaders, '
                                                         'annotation-categories, fonts, fonts:Family')
    command.add_argument('--reconcile', metavar='PLAN_ID', help='read the outcome of a run whose answer was lost')
    command.set_defaults(run=look)
    command = commands.add_parser('catalog', help='operations and properties with examples')
    command.add_argument('name', nargs='?', metavar='OP|PROPERTY|TYPE', help='for example set, cornerRadius, FRAME, key or animate')
    command.add_argument('--group', choices=[row['id'] for row in catalog()['groups']])
    command.set_defaults(run=show_catalog)
    return root


def _surfaces():
    import design_craft
    return list(design_craft.craft()['profiles']['surface'])


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        return args.run(args)
    except compiler.DesignOpsError as problem:
        return _errors(problem)
    except (OSError, ValueError) as problem:
        _print({'status': 'invalid', 'errors': [{'op': None, 'path': getattr(args, 'file', args.command), 'message': str(problem)}]})
        return 1


if __name__ == '__main__':
    sys.exit(main())
