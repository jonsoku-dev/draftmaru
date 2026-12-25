#!/usr/bin/env python3
"""Put one web page into Figma Design as editable layers.

URL is http, https (also localhost) or a local HTML file. A separate browser without your sign-ins opens the page.
Figma loads a new import only when the plugin opens, so the command stops once and asks for that. Run the same command
again to go on; it uses the page that it already read.

Prints one JSON object. Exit codes: 0 done, 1 the page or the input has a problem, 2 Figma does not have the page yet.
"""
from __future__ import annotations

import sys
if __name__ == '__main__':
    sys.dont_write_bytecode = True
    import host_versions
    host_versions.use_environment()

import argparse
import base64
import contextlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import signal
import subprocess
import tempfile
import time
from urllib.parse import urlsplit
from urllib.request import url2pathname
import uuid

import local_endpoint
import private_io
import runtime_limits
import web_design
import web_design_source

TOOLS = Path(__file__).resolve().parent
TASK = 'import-page'  # One task that every import replaces, so that imports do not pile up in the workspace.
WIDTHS = range(320, 3841)
KEEP_SECONDS = 3600  # The same command goes on with a page that it read less than an hour ago.
CAPTURE_SECONDS = 420
APPLY_SECONDS = 300
REOPEN = 'Close Draftmaru in Figma and open it again, then run next_command.'
OUTSIDE = 'If the chat runs commands in a sandbox, run next_command outside of it. The user has to allow that.'
# The capture tells these to its own tools. For the reader they say nothing, or another line says it better.
INTERNAL = {'unsupported content omitted', 'viewport extent requested', 'lazy or unloaded media', 'canvas pixels unavailable',
            'the page has more layers than one screen can hold', 'document exceeds the 32768 px Figma frame height'}


class Stop(Exception):
    """The command ends here: the status, one sentence for the user and more fields for the result."""

    def __init__(self, status, message, **more):
        super().__init__(message)
        self.result = {'status': status, 'message': message, **more}


def page_address(value):
    try:
        if re.match(r'https?://', value, re.I):
            parts = urlsplit(value)
            if not parts.hostname or parts.username or parts.password:
                raise Stop('invalid', 'The address needs a host and no user name or password.')
            return value
        name, state = value, ''
        if re.match('file://', value, re.I):
            name, state = re.fullmatch(r'([^?#]*)(.*)', value, re.S).groups()
            name = url2pathname(urlsplit(name).path)
        path = Path(name).expanduser()
        if path.is_file():
            return path.resolve().as_uri() + state
    except (ValueError, RuntimeError, OSError):  # A broken address, an unknown ~user or a name that is too long.
        pass
    hint = f' Did you mean https://{value}?' if re.match(r'[\w-]+(?:\.[\w-]+)+(?:[/:?]|$)', value) else ''
    raise Stop('invalid', f'{value} is not an http or https address and not a local file.{hint}')


def name_of(url):
    parts = urlsplit(url)
    path = Path(parts.path).stem if parts.scheme == 'file' else parts.path
    return re.sub(r'[^a-z0-9]+', '-', f'{parts.hostname or ""} {path}'.lower()).strip('-')[:40].strip('-') or 'page'


def not_imported(graph, cut=None):
    """What is missing or drawn in another way, in plain words. The largest missing area comes first."""
    screen = next(node for node in graph['nodes'] if node['type'] == 'screen')
    seen = next(node for node in graph['nodes'] if node['type'] == 'reference')
    groups = {}
    for item in screen['elements']:
        if item['kind'] == 'annotation':
            size = item['box']['width'] * item['box']['height']
            row = groups.setdefault(item['label'].removeprefix('unavailable media: '), {'count': 0, 'area': 0, 'box': item['box'], 'top': 0})
            row['count'] += 1
            row['area'] += size
            if size > row['top']:
                row.update(top=size, box=item['box'])
    lines = []
    if cut:
        why = 'Figma allows no taller frame' if cut['height'] == runtime_limits.WEB_DESIGN['maxDimension'] else 'the page has more layers than one import can hold'
        lines.append(((cut['full'] - cut['height']) * screen['layout']['width'], f"the bottom {cut['full'] - cut['height']} of {cut['full']} px, because {why}"))
    for reason, row in groups.items():
        box = row['box']
        lines.append((row['area'], f"{row['count']} {'place' if row['count'] == 1 else 'places'} left empty: {reason} (largest {box['width']:.0f} x {box['height']:.0f} px, "
                      f"{box['y']:.0f} px from the top)"))
    lines = [line for _, line in sorted(lines, key=lambda entry: -entry[0])]
    coverage = screen.get('coverage', {})
    small = {}
    for row in coverage.get('omissions', []):
        if not any(row['reason'] in reason for reason in groups):
            reason = re.sub('^(larger than Figma allows): .*', r'\1', row['reason'])
            small[reason] = small.get(reason, 0) + 1
    lines += [f"{count} small {'part' if count == 1 else 'parts'} left out: {reason}" for reason, count in sorted(small.items(), key=lambda entry: -entry[1])]
    differs = [text for text in dict.fromkeys([*coverage.get('reasons', []), *seen['limitations']])
               if text not in INTERNAL and ' cut outside the screen: ' not in text and not any(text in reason for reason in (*groups, *small))]
    return lines + (['missing or drawn in another way: ' + '; '.join(differs)] if differs else [])


def read_page(args, folder):
    """Read the page in the browser and make the graph. The folder appears only when all of it worked."""
    node = shutil.which('node')
    if node is None:
        raise Stop('invalid', 'Node.js is not installed or not on the PATH. docs/installation.md names the version.')
    name = name_of(args.url)
    folder.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.page-', dir=folder.parent) as temporary:
        new = Path(temporary).resolve() / 'page'
        new.mkdir(mode=0o700)
        command = [node, str(TOOLS / 'import_page_capture.mjs'), '--url', args.url, '--width', str(args.width),
                   '--extent', 'viewport' if args.viewport else 'document', '--id', f'WEB-{name}', '--out', str(new)]
        with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding='utf-8') as browser:
            try:
                printed, problems = browser.communicate(timeout=CAPTURE_SECONDS)
            except BaseException as stopped:
                # It closes Chrome and deletes the profile before it ends.
                browser.terminate()
                try:
                    browser.wait(10)
                except subprocess.TimeoutExpired:
                    browser.kill()
                if isinstance(stopped, subprocess.TimeoutExpired):
                    raise Stop('failed', f'The page did not finish within {CAPTURE_SECONDS // 60} minutes. Try it with --viewport.') from None
                raise
        try:
            found = json.loads(printed)
        except ValueError:
            raise Stop('failed', 'The browser part stopped: ' + (problems.strip().splitlines() or ['no reason given'])[-1][:300]) from None
        if 'blocked' in found:
            raise Stop('blocked', found['blocked'], next_step='Open another page, or save the page as an HTML file in your own browser and import that file.')
        if 'error' in found:
            raise Stop('failed', found['error'][:300], **({'next_step': OUTSIDE} if 'no_browser' in found else {}))
        graph_id = f'page-{name}-{uuid.uuid4().hex[:12]}'
        title = re.sub(r'\s+', ' ', found['title'])[:120]
        try:
            web_design_source.bind_screens([new / 'capture.json'], graph_id, title, new / 'graph.json', new / 'images.json')
        except (ValueError, KeyError, TypeError) as problem:
            raise Stop('failed', f'The page was read, but its layers cannot be made in Figma: {problem}') from problem
        state = {'url': args.url, 'width': args.width, 'viewport': args.viewport, 'read_at': time.time(), 'graph_id': graph_id,
                 **found, 'title': title}
        save(new, state)
        if folder.exists():
            shutil.rmtree(folder)
        new.rename(folder)
    return state


def save(folder, state):
    private_io.atomic_write_json(folder / 'import.json', state)


def kept_page(args, folder):
    """The page that an earlier run of the same command read and did not finish."""
    if folder.exists() and not (folder / 'import.json').exists():
        raise Stop('invalid', f'{folder} holds other files. Choose another --out folder.')
    try:
        state = json.loads((folder / 'import.json').read_bytes())
        json.loads((folder / 'graph.json').read_bytes())
        same = all(state[key] == getattr(args, key) for key in ('url', 'width', 'viewport'))
        return state if same and not state.get('frame') and time.time() - state['read_at'] < KEEP_SECONDS else None
    except (FileNotFoundError, ValueError, KeyError, TypeError):  # Damaged files are read again from the page.
        return None


def no_network(port):
    """A host can run commands in a sandbox that reaches neither the browser nor the local server."""
    if os.environ.get('CODEX_SANDBOX_NETWORK_DISABLED'):
        return True
    try:
        with contextlib.closing(local_endpoint.connect(port, timeout_kind='probe')) as server:
            server.connect()
    except PermissionError:
        return True
    except OSError:
        pass
    return False


def choose_target(control, root, args, state):
    """The one open file and page. Returns ``(file_key, page_id, session)``."""
    rows = [row for row in control.relay_request(root, 'sessions').get('sessions', []) if row.get('file_key') and row.get('page_id')]
    # A window that was just closed stays in the list for some seconds, so the one that spoke last counts.
    rows.sort(key=lambda row: -row['last_poll_age_seconds'])
    rows = list({(row['file_key'], row['page_id']): row for row in rows}.values())
    if not rows:
        raise Stop('action-required', 'Draftmaru is not open in Figma.',
                   next_step='Open the Figma Design file that should get the page, start Draftmaru in it, then run next_command.')
    listed = {'open_files': [{key: row.get(key) for key in ('file_key', 'file_name', 'page_id', 'page_name')} for row in rows]}
    known = state.get('target') or {}
    file_key = args.file_key or (known.get('file_key') if known.get('file_key') in {row['file_key'] for row in rows} else None)
    rows = [row for row in rows if file_key in (None, row['file_key'])]
    if not rows:
        raise Stop('action-required', 'Draftmaru is not open in the file that --file-key names.', **listed,
                   next_step='Open that file in Figma and start Draftmaru in it, then run next_command.')
    if len({row['file_key'] for row in rows}) > 1:
        raise Stop('action-required', 'Draftmaru is open in several Figma files.', **listed,
                   next_step='Run next_command with --file-key and the file_key of the file that should get the page.')
    file_key = rows[0]['file_key']
    page_id = args.page_id or (known.get('page_id') if known.get('file_key') == file_key else None)
    if page_id is None and len({row['page_id'] for row in rows}) > 1:
        raise Stop('action-required', 'Draftmaru is open on several pages of this file.', **listed,
                   next_step='Run next_command with --page-id and the page_id of the page that should get the import.')
    session = next((row for row in rows if row['page_id'] == page_id), rows[0])
    return file_key, page_id or session['page_id'], session


def task_row(control, root):
    row = next((item for item in control.workspace.current(root, repair=False)['tasks'] if item['key'] == TASK), None)
    if row and not any(str(root / '.import-page') in str(value) for value in row.get('generator_args', ())):
        raise Stop('invalid', f'The workspace has another task with the name {TASK}. Give that task another name.')
    return row


def settle(control, root, row, session):
    """An import whose answer was lost blocks every write to its file until a read shows what Figma has."""
    lost = [item for item in control.uncertainties(root / '.control', persist=False)['operations'].values() if item.get('key') == TASK]
    if not lost or row is None or session['native_status'] != 'current-self-reported' or session['file_key'] != row['fileKey']:
        return
    control.run_control_operation(root, TASK, 'read', row['fileKey'], row['pageId'], row['revision'], APPLY_SECONDS,
                                  focus_page=session['page_id'] != row['pageId'])


def prepare(control, root, folder, state, file_key, page_id, row):
    """Publish the import as the one import task. Its files move into the workspace, because every later task needs them there."""
    control.require_work_current(root)
    home = control.workspace.private_dir(root / '.import-page', create=True) / uuid.uuid4().hex
    home.mkdir(mode=0o700)
    try:
        shutil.copy2(folder / 'graph.json', home / 'graph.json')
        shutil.copytree(folder / 'assets', home / 'assets')
        web_design.build_plan(home / 'graph.json', file_key, page_id, home / 'plan.json', readback_scope='screens')
        made = control.workspace.prepare(root, TASK, 'Import a web page', 'native-edit', ['--plan', str(home / 'plan.json')],
                                         replace_expected=row['revision'] if row else None, infer_thread=False)
    except BaseException:
        shutil.rmtree(home)
        raise
    for old in home.parent.iterdir():
        if old != home:
            shutil.rmtree(old)
    catalogue = control.workspace.current(root, repair=False)
    used = {item['artifact_dir'] for item in [*catalogue['tasks'], *catalogue.get('dependency_artifacts', [])]}
    if row and row['artifact_dir'] not in used:
        shutil.rmtree(control.workspace.child(root, row['artifact_dir']))
    state['target'] = {'file_key': file_key, 'page_id': page_id, 'revision': made['revision']}
    save(folder, state)


def picture(control, root, file_key, page_id, frame, out):
    """Render the frame. A picture that is too large for one answer comes at a smaller scale."""
    import design_ops_compile
    limit = control.runtime_limits.LIMITS['designOps']['maxRenderPixels']
    scale = min(1, (limit * .98 / (frame['width'] * frame['height'])) ** .5)
    for factor in (1, .5, .25):
        reply = control.run_dynamic_plan(root, kind='design-look', file_key=file_key, page_id=page_id,
                                         payload=design_ops_compile.compile_look(render=[{'target': frame['id'], 'scale': round(scale * factor, 3)}]))
        rows = (reply.get('result') or {}).get('renders')
        if rows:
            private_io.atomic_write(out / 'figma.png', base64.b64decode(rows[0]['base64']))
            return str(out / 'figma.png')
    return None


def put_into_figma(args, folder, out, state):
    import figma_control as control
    setup = control.setup_status(args.workspace)
    if not (setup['already_configured'] and setup['runtime_current'] and setup['server_running']):
        if setup['control_enabled'] and not setup['server_running'] and no_network(setup['control_port']):
            raise Stop('action-required', 'This command runs in a sandbox and cannot reach Draftmaru.', next_step=OUTSIDE)
        raise Stop('action-required', 'Draftmaru is not ready on this computer.',
                   next_step=setup['guidance'] + (f" ({setup['next_command']})" if setup['next_command'] else '') + ' Then run next_command.')
    root = Path(setup['workspace'])
    try:
        file_key, page_id, session = choose_target(control, root, args, state)
        row = task_row(control, root)
        settle(control, root, row, session)
        target = {'file_key': file_key, 'page_id': page_id, 'revision': row['revision'] if row else None}
        if state.get('target') != target:
            prepare(control, root, folder, state, file_key, page_id, row)
            raise Stop('action-required', 'The page is ready for Figma.', next_step=REOPEN)
        if session['native_status'] != 'current-self-reported':
            raise Stop('action-required', 'The open Draftmaru window does not have the page yet.', next_step=REOPEN)
        value = control.run_control_operation(root, TASK, 'apply', file_key, page_id, row['revision'], APPLY_SECONDS,
                                              focus_page=session['page_id'] != page_id)
        if value['state'] != 'ok':
            why = {'uncertain': 'Figma took the page, but its answer did not arrive.', 'expired': 'Figma did not take the page in time.'}.get(
                value['state'], f"Figma did not make the layers: {value.get('error') or 'no reason given'}")
            raise Stop('uncertain' if value['state'] == 'uncertain' else 'failed', why,
                       next_step='Check that Draftmaru is open in the file, then run next_command. It first reads what Figma has.')
        result = control.workspace.read(value['readback'], private=True, limit=control.MAX_READBACK)
        made = result['web_design']['screens'][0]
        layout = next(node for node in json.loads((folder / 'graph.json').read_bytes())['nodes'] if node['type'] == 'screen')['layout']
        frame = {'id': made['frame_id'], 'width': layout['width'], 'height': layout['height']}
        state['frame'] = {**frame, 'file_key': file_key, 'page_id': page_id}
        save(folder, state)
    except (control.ControlDiagnostic, ValueError) as problem:
        raise Stop('failed', str(problem), next_step='Follow the message, then run next_command. The page does not have to be read again.') from problem
    done = {'status': 'imported', 'frame': state['frame'], 'editable_layers': made['editable_node_count']}
    try:
        done['png'] = picture(control, root, file_key, page_id, frame, out)
    except (control.ControlDiagnostic, ValueError, OSError) as problem:
        done['png'] = None
        done['png_problem'] = str(problem)
    # A second run would import the page a second time, so a missing picture gets its own command.
    done['next_step'] = ('Open the PNG and compare it with browser_png. The new frame stands to the right of the other layers of the page.' if done['png'] else
                         'The frame is in Figma, only its picture is missing: ' + shlex.join([
                             'python3', '-B', str(TOOLS / 'design_ops.py'), 'look', '--workspace', str(root), '--file-key', file_key, '--page-id', page_id,
                             '--render', frame['id'], '--scale', '0.25']))
    return done


def notes(state):
    lines, pictures = [], state['pictures']
    if pictures['density']:
        lines.append(f"The pictures had {pictures['before'] / 1e6:.1f} MB and one import takes 8 MB, so they were scaled down to "
                     f"{pictures['density']:g} pixels for each pixel that the frame shows ({pictures['after'] / 1e6:.1f} MB).")
    if state['cookies']:
        lines.append('The page shows a cookie banner. Draftmaru does not answer it, so the banner is part of the frame.')
    return lines


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('url', metavar='URL')
    parser.add_argument('--width', type=int, default=1440, help=f'width of the browser window, {WIDTHS[0]} to {WIDTHS[-1]} (default: %(default)s)')
    parser.add_argument('--viewport', action='store_true', help='only the first screen, not the whole page')
    parser.add_argument('--workspace', type=Path, help='private workspace (default: the remembered one)')
    parser.add_argument('--file-key', help='Figma file, when Draftmaru is open in several')
    parser.add_argument('--page-id', help='page of that file (default: the open one)')
    parser.add_argument('--out', type=Path, help='folder for the results (default: import-page-out/NAME)')
    parser.add_argument('--dry-run', action='store_true', help='read the page and stop before Figma')
    args = parser.parse_args(argv)
    result, code, command = {}, 1, []
    try:
        if args.width not in WIDTHS:
            raise Stop('invalid', f'--width must be between {WIDTHS[0]} and {WIDTHS[-1]}.')
        args.url = page_address(args.url)
        out = (args.out or Path('import-page-out') / name_of(args.url)).expanduser().absolute()
        if private_io.has_user_symlink_ancestor(out):
            raise Stop('invalid', f'{out} is or lies below a symlink. Use the real path.')
        folder = out / 'page'
        command = ['python3', '-B', str(Path(__file__).resolve()), args.url, '--width', str(args.width), '--out', str(out)]
        command += ['--viewport'] if args.viewport else []
        for option in ('workspace', 'file_key', 'page_id'):
            value = getattr(args, option)
            command += [f"--{option.replace('_', '-')}", str(value.absolute() if option == 'workspace' else value)] if value else []
        kept = kept_page(args, folder)
        state = kept if kept and not args.dry_run else read_page(args, folder)
        graph = json.loads((folder / 'graph.json').read_bytes())
        result = {'title': state['title'], 'address': state['address'], 'browser_png': str(folder / 'page.png'),
                  'not_imported': not_imported(graph, state['cut']), 'notes': notes(state)}
        if args.dry_run:
            done = {'status': 'captured', 'next_step': 'Nothing was sent to Figma. Run next_command within one hour to put this page into Figma.',
                    'next_command': shlex.join(command)}
        else:
            code = 2
            try:
                done = put_into_figma(args, folder, out, state)
            except Stop as stop:
                stop.result.setdefault('next_command', shlex.join(command))
                raise
    except Stop as stop:
        done = stop.result
        if done.get('next_step') == OUTSIDE:
            done['next_command'] = shlex.join(command + (['--dry-run'] if args.dry_run else []))
    except (OSError, ValueError, RuntimeError) as problem:
        done = {'status': 'failed', 'message': private_io.disk_refusal(problem) or str(problem)}
    print(json.dumps({'status': done.pop('status'), **{key: value for key, value in result.items() if key == 'title'}, **done,
                      **{key: value for key, value in result.items() if key != 'title'}}, ensure_ascii=False, indent=1))
    return code if 'message' in done else 0


if __name__ == '__main__':
    # A host that stops the command must not leave the browser and its files behind.
    signal.signal(signal.SIGTERM, lambda number, _: sys.exit(128 + number))
    sys.exit(main())
