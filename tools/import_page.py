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
import struct
import subprocess
import tempfile
import threading
import time
from urllib.parse import urlsplit
from urllib.request import url2pathname
import uuid

import local_endpoint
import private_io
import runtime_limits
import web_design
import web_design_canvas_crop
import web_design_source

TOOLS = Path(__file__).resolve().parent
TASK = 'import-page'  # One task that every import replaces, so that imports do not pile up in the workspace.
WIDTHS = range(320, 3841)
HINT = 50_000  # px². Less invisible text is a hint that waits for the mouse.
BLANK = 1500  # px without any content. An ordinary page has no such hole.
KEEP_SECONDS = 3600  # The same command goes on with a page that it read less than an hour ago.
CAPTURE_SECONDS = 420
STOP_SECONDS = 10  # The browser part closes Chrome in this time.
APPLY_SECONDS = 300
OPEN = 'the menu at the top left > Plugins > Development > Draftmaru'
REOPEN = ('Figma loads new content only when the plugin opens. In the Figma file{}, close the Draftmaru window with its X. Open it again: ' + OPEN + '. '
          'Then run next_command. The web page then appears within about a minute as a new frame, to the right of everything on the open page.')
OUTSIDE = 'If the chat runs commands in a sandbox, run next_command outside of it. The user has to allow that.'
# The capture tells these to its own tools. For the reader they say nothing, or another line says it better.
INTERNAL = {'unsupported content omitted', 'internal scroll container content is clipped', 'viewport extent requested', 'lazy or unloaded media', 'canvas pixels unavailable',
            'pictures made smaller to fit into one import'}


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
    host = re.match(r'(localhost|[\w-]+(?=:\d)|\[[\da-f:.]+\]|[\w-]+(?:\.[\w-]+)+)(?::\d+)?(?:[/?#]|$)', value, re.I)
    # Only a public site has a certificate as a rule.
    local = host and re.fullmatch(r'[^.]+|[\d.]+|\[.*|.+\.(?:localhost|local|test|internal)', host[1], re.I)
    hint = f" Did you mean {'http' if local else 'https'}://{value}?" if host else ''
    raise Stop('invalid', f'{value} is not an http or https address and not a local file.{hint}')


def name_of(url):
    parts = urlsplit(url)
    path = Path(parts.path).stem if parts.scheme == 'file' else parts.path
    return re.sub(r'[^a-z0-9]+', '-', f'{parts.hostname or ""} {path}'.lower()).strip('-')[:40].strip('-') or 'page'


def reason_of(gap):
    return re.sub('^(?:unavailable media|canvas pixels unavailable|SVG has no vector form): ', '', gap['label'])


def places(items):
    """One row for each reason: the area, the reason and a text with the number of places and the largest one."""
    groups = {}
    for reason, box in items:
        groups.setdefault(reason, []).append(box)
    for reason, boxes in groups.items():
        boxes.sort(key=lambda box: -box['width'] * box['height'])
        large = boxes[0]
        yield sum(box['width'] * box['height'] for box in boxes), reason, (
            f"{len(boxes)} {'place' if len(boxes) == 1 else 'places'}", f"{reason} ({'' if len(boxes) == 1 else 'largest '}{large['width']:.0f} x {large['height']:.0f} px, "
            f"{large['y']:.0f} px from the top)")


def seen_box(item, frames, layout):
    """The part of a box that its frames leave. An icon from a sheet of pictures is a small window on a large one."""
    box = item['box']
    left, top, right, bottom = box['x'], box['y'], box['x'] + box['width'], box['y'] + box['height']
    for cut in ({'x': 0, 'y': 0, **layout}, *(frames[key] for key in item['path'] if key in frames)):
        left, top = max(left, cut['x']), max(top, cut['y'])
        right, bottom = min(right, cut['x'] + cut['width']), min(bottom, cut['y'] + cut['height'])
    return {'x': left, 'y': top, 'width': max(0, right - left), 'height': max(0, bottom - top)}


def gaps_of(graph):
    """The places that the import leaves empty, each with the box that a reader sees."""
    for screen in graph['nodes']:
        if screen['type'] == 'screen':
            frames = {item['id']: item['box'] for item in screen['elements'] if item.get('clipsContent')}
            for item in screen['elements']:
                if item['kind'] == 'annotation':
                    box = seen_box(item, frames, screen['layout'])
                    if box['width'] and box['height']:
                        yield {**item, 'box': box}


def out_of_sight(rows):
    """What the page holds and does not show: ``(area, line)`` for each kind."""
    for kind, side, other, where in (('down', 'width', 'width', 'a scrolling area'), ('across', 'height', 'height', 'a row that scrolls sideways')):
        found = sorted((row for row in rows if row['kind'] == kind), key=lambda row: -row['missing'] * row['box'][side])
        if found:
            large = found[0]
            line = f"{large['missing']} px of {where} ({large['box'][side]:.0f} px {'wide' if kind == 'down' else 'high'}, {large['box']['y']:.0f} px from the top)"
            yield sum(row['missing'] * row['box'][side] for row in found), f'the hidden {line}' + (f', and the hidden part of {len(found) - 1} more' if found[1:] else '')
    for area, _, (count, text) in places(('text that the page keeps invisible', row['box']) for row in rows if row['kind'] == 'invisible'):
        if area > HINT:
            yield area, f'{count} left out: {text}'


def blank_parts(screen):
    """Large parts of the page with nothing in them, as ``(area, line)``. No other line would tell the reader about these."""
    layout, end = screen['layout'], 0
    spans = sorted((item['box']['y'], item['box']['y'] + item['box']['height']) for item in screen['elements'] if item['kind'] != 'frame')
    for top, bottom in [*spans, (layout['height'], layout['height'])]:
        top = min(top, layout['height'])
        if top - end > BLANK and spans:
            yield (top - end) * layout['width'], f'the page shows nothing from {end:.0f} to {top:.0f} px. Some pages draw such a part only while it is on the screen'
        end = max(end, bottom)


def not_imported(graph, shown=(), unshown=()):
    """What is missing or drawn in another way, in plain words. The largest missing area comes first."""
    screen = next(node for node in graph['nodes'] if node['type'] == 'screen')
    seen = next(node for node in graph['nodes'] if node['type'] == 'reference')
    coverage, layout = screen.get('coverage', {}), screen['layout']
    empty = list(places((reason_of(item), item['box']) for item in gaps_of(graph)))
    groups = [reason for _, reason, _ in empty] + [item['reason'] for item in shown]
    lines = [(area, f'{count} left empty: {text}') for area, _, (count, text) in empty]
    lines += [*out_of_sight(unshown), *blank_parts(screen)]
    limits = {'more than ': 'the page has more layers than one import can hold', 'document exceeds ': 'Figma allows no taller frame'}
    why = next((words for start, words in limits.items() for reason in coverage.get('reasons', []) if reason.startswith(start)), None)
    if why:
        full = coverage['documentHeight'] if coverage['requestedExtent'] == 'document' else seen['viewport']['height']
        missing = round(full - layout['height'])
        lines.append((missing * layout['width'], f'the bottom {missing} of {full} px, because {why}'))
    lines = [line for _, line in sorted(lines, key=lambda entry: -entry[0])]
    small = {}
    for row in coverage.get('omissions', []):
        if not any(row['reason'] in reason for reason in groups):
            reason = re.sub('^(larger than Figma allows): .*', r'\1', row['reason'])
            small[reason] = small.get(reason, 0) + 1
    lines += [f"{count} small {'part' if count == 1 else 'parts'} left out: {reason}" for reason, count in sorted(small.items(), key=lambda entry: -entry[1])]
    differs = [text for text in dict.fromkeys([*coverage.get('reasons', []), *seen['limitations']])
               if text not in INTERNAL and not text.startswith(tuple(limits)) and ' cut outside the screen: ' not in text and not any(text in reason for reason in (*groups, *small))]
    return lines + (['missing or drawn in another way: ' + '; '.join(differs)] if differs else [])


def answer_of(browser, late):
    """The next line from the browser part, or the reason why the page cannot be imported."""
    try:
        found = json.loads(browser.stdout.readline())
    except ValueError:
        if late.finished.is_set():
            raise Stop('failed', f'The page did not finish within {CAPTURE_SECONDS // 60} minutes. Try it with --viewport.') from None
        raise Stop('failed', 'The browser part stopped: ' + (browser.stderr.read().strip().splitlines() or ['no reason given'])[-1][:300]) from None
    if 'blocked' in found:
        raise Stop('blocked', found['blocked'], next_step='Open another page, or save the page as an HTML file in your own browser and import that file.')
    if 'error' in found:
        raise Stop('failed', found['error'][:300], **({'next_step': OUTSIDE} if 'no_browser' in found else {}))
    return found


def make_graph(new, graph_id, title):
    try:
        web_design_source.bind_screens([new / 'capture.json'], graph_id, title, new / 'graph.json', new / 'images.json')
    except (ValueError, KeyError, TypeError) as problem:
        raise Stop('failed', f'The page was read, but its layers cannot be made in Figma: {problem}') from problem
    return json.loads((new / 'graph.json').read_bytes())


def fill_gaps(browser, late, new, graph):
    """Let the browser, which still shows the page, take a picture of each place that has no other form in Figma. Returns these places."""
    gaps = {item['id']: item for item in gaps_of(graph)}
    wanted = sorted(gaps.values(), key=lambda item: -item['box']['width'] * item['box']['height'])
    capture, shown = json.loads((new / 'capture.json').read_bytes()), []
    try:
        print(json.dumps([{key: item[key] for key in ('id', 'box')} for item in wanted]), file=browser.stdin, flush=True)
        taken = answer_of(browser, late)
    except (Stop, OSError):  # The page itself is complete without these pictures.
        taken = []
    for gap in taken:
        shot = new / f'{gap}.png'
        content = shot.read_bytes()
        shot.unlink()
        try:
            place = web_design_canvas_crop.open_place(capture, gap)
        except ValueError:  # A turned picture, or a vector that the graph rules refused.
            continue
        place['box'] = gaps[gap]['box']
        place['paint'] = {}  # The picture shows the element with its border, its corners and its opacity.
        web_design_canvas_crop.fill_place(capture, place, content, struct.unpack('>II', content[16:24]), 'browser-screenshot')
        reason = reason_of(gaps[gap])
        shown.append({'reason': 'a picture whose file could not be read' if reason == 'the browser did not load it' else reason, 'box': gaps[gap]['box']})
    if shown:
        private_io.atomic_write_json(new / 'capture.json', capture)
    return shown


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
        with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding='utf-8') as browser:
            late = threading.Timer(CAPTURE_SECONDS, browser.terminate)
            late.daemon = True
            late.start()
            try:
                found = answer_of(browser, late)
                title = re.sub(r'\s+', ' ', found['title'])[:120]
                graph_id = f'page-{name}-{uuid.uuid4().hex[:12]}'
                graph = make_graph(new, graph_id, title)
                shown = fill_gaps(browser, late, new, graph)
                if shown:
                    (new / 'graph.json').unlink()
                    make_graph(new, graph_id, title)
            except BaseException as problem:
                if isinstance(problem, Stop):  # The browser part ends by itself after a refusal, or when no more questions come.
                    browser.stdin.close()
                    with contextlib.suppress(subprocess.TimeoutExpired):
                        browser.wait(3)
                # It closes Chrome and deletes the profile before it ends.
                browser.terminate()
                try:
                    browser.wait(STOP_SECONDS)
                except subprocess.TimeoutExpired:
                    browser.kill()
                raise
            finally:
                late.cancel()
        state = {'url': args.url, 'width': args.width, 'viewport': args.viewport, 'read_at': time.time(), 'graph_id': graph_id,
                 **found, 'title': title, 'shown': shown, 'unshown': json.loads((new / 'capture.json').read_bytes()).get('unshown', [])}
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
        same = 'unshown' in state and all(state[key] == getattr(args, key) for key in ('url', 'width', 'viewport'))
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
                   next_step=f'In Figma, open the Design file that should get the page. Start Draftmaru in it: {OPEN}. Leave its window open and run next_command.')
    listed = {'open_files': [{key: row.get(key) for key in ('file_key', 'file_name', 'page_id', 'page_name')} for row in rows]}
    known = state.get('target') or {}
    file_key = args.file_key or (known.get('file_key') if known.get('file_key') in {row['file_key'] for row in rows} else None)
    rows = [row for row in rows if file_key in (None, row['file_key'])]
    if not rows:
        raise Stop('action-required', 'Draftmaru is not open in the file that --file-key names.', **listed,
                   next_step=f'Open that file in Figma. Start Draftmaru in it: {OPEN}. Then run next_command.')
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
        reopen = REOPEN.format(f" \"{session['file_name']}\"" if session.get('file_name') else '')
        row = task_row(control, root)
        settle(control, root, row, session)
        target = {'file_key': file_key, 'page_id': page_id, 'revision': row['revision'] if row else None}
        if state.get('target') != target:
            prepare(control, root, folder, state, file_key, page_id, row)
            raise Stop('action-required', 'The page is ready for Figma.', next_step=reopen)
        if session['native_status'] != 'current-self-reported':
            raise Stop('action-required', 'The open Draftmaru window does not have the page yet.', next_step=reopen)
        value = control.run_control_operation(root, TASK, 'apply', file_key, page_id, row['revision'], APPLY_SECONDS,
                                              focus_page=session['page_id'] != page_id)
        if value['state'] != 'ok':
            why = {'uncertain': value.get('error') or 'Figma took the page, but its answer did not arrive.', 'expired': 'Figma did not take the page in time.'}.get(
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


def notes(state, graph):
    lines = []
    if any('pictures made smaller to fit into one import' in node.get('limitations', []) for node in graph['nodes']):
        lines.append('The pictures were larger than the 8 MB that one import takes, so they were scaled down.')
    if state.get('unfinished'):
        lines.append('A file of the page did not come in time, so pictures, colors or parts can be missing.')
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
                  'not_imported': not_imported(graph, state['shown'], () if args.viewport else state['unshown']),
                  'shown_as_pictures': [f'{count}: {text}' for _, _, (count, text) in places((item['reason'], item['box']) for item in state['shown'])],
                  'notes': notes(state, graph)}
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
