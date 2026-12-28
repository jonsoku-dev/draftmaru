#!/usr/bin/env python3
"""Set up Draftmaru in one run: plugin, Python packages, private workspace, local server, connection check.

A page in your browser shows the progress, in the language of the Draftmaru panel. When a step is stuck, it shows why, what to do, and a prompt to paste into the chat.
Run this command again at any time. It continues from the first step that is not done, and starts the server when it is stopped.
With --update it first installs the newest version, then brings the workspace and the local server to that version.
"""
import sys

sys.dont_write_bytecode = True  # A file more in the installed folder makes it differ from its release.
import host_versions
if __name__ == '__main__':
    host_versions.use_environment(packages=())  # Before the imports below, which an older Python does not have.

import argparse
from http.server import BaseHTTPRequestHandler
import json
import os
from pathlib import Path
import queue
import secrets
import shlex
import shutil
import socket
import subprocess
import threading
import time
import tomllib
import webbrowser

import figma_control
import local_endpoint
import plugin_startup

ROOT = Path(__file__).resolve().parents[1]
# Read at the start, because an update removes the folder of the earlier version.
NAME = json.loads((ROOT / 'plugin.json').read_text(encoding='utf-8'))['name']
# The port and path of the open page, for the version that takes over.
PAGE_ADDRESS = 'DRAFTMARU_SETUP_PAGE'
WINDOWS_GUIDE = 'https://github.com/jonsoku-dev/draftmaru/blob/main/docs/installation.md#windows'
DEFAULT_WORKSPACE = Path.home() / 'DraftmaruWorkspace'
PORT_ATTEMPTS = 20
SERVER_SECONDS = 20
POLL_SECONDS = 2
RETRY_SECONDS = 5
# Steps that download something wait longer before they run again.
SLOW_RETRY_SECONDS = 30
SLOW_RETRIES = {'install-failed', 'codex-old', 'packages-failed'}
# A browser slows a hidden page down to one request a minute. A page that is silent for longer is closed.
PAGE_CLOSED_SECONDS = 150
NOTICE_SECONDS = 20
STEPS = ('plugin', 'packages', 'server', 'figma')
PAGE_POLICY = ("default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src 'self'; connect-src 'self'; "
               "base-uri 'none'; form-action 'none'")
PAGE_FILES = {'': ('text/html; charset=utf-8', 'tools/quick_setup.html'), 'text': ('application/json', 'tools/quick_setup_text.json'),
              **{name: ('image/png', f'library/panel-design/pets/{name}')
                 for name in ('room.png', 'yarn.png', 'bronze-01-face.png', 'bronze-03-act.png')}}
# The setup action that `setup-status` names while a fact is false.
ACTION = {step['blocked_by']: step['action'] for step in figma_control.SETUP_STEPS}
# These wait for the user, or for Figma, and are not failures.
NEEDS_FIGMA = {'figma-closed', 'open-plugin', 'old-plugin', ACTION['profile_confirmed']}
# The part that is there although its step is not done, so that the page does not call it missing.
WORKS = {'two-copies': 'codex', 'old-version': 'codex', ACTION['server_current']: 'server', 'check-failed': 'figma',
         ACTION['profile_confirmed']: 'figma', ACTION['no_uncertain_operations']: 'figma'}


class SetupStop(Exception):
    """A step that needs the user. `code` selects the explanation and the prompts in quick_setup_text.json."""

    def __init__(self, code, message, **facts):
        super().__init__(message)
        self.code, self.facts = code, facts


class Board:
    """What the page shows. The setup thread writes it, the page's requests read it."""

    def __init__(self, command):
        self._lock, self._running = threading.Lock(), STEPS[0]
        self._value = {'steps': dict.fromkeys(STEPS, 'waiting'), 'problem': None, 'ready': False, 'locale': None, 'facts': {'command': command}}
        self._value.update(server=None, notice=None, answered=0)
        self._notice_end = 0
        self.requests, self.seen = queue.SimpleQueue(), time.monotonic()

    def begin(self, name):
        """Name the running step. A stuck step stays stuck until it is done, so a retry does not flicker."""
        with self._lock:
            self._running = name
            if self._value['steps'][name] == 'waiting':
                self._value['steps'][name] = 'now'

    def done(self, name, **facts):
        with self._lock:
            if self._value['problem'] and self._value['problem']['step'] == name:
                self._value['problem'] = None
            self._value['steps'][name] = 'done'
            self._value['facts'].update({key: str(value) for key, value in facts.items()})

    def stuck(self, code, message, **facts):
        with self._lock:
            steps = self._value['steps']
            steps[self._running] = 'now' if code == ACTION['profile_confirmed'] else 'turn' if code in NEEDS_FIGMA else 'stuck'
            steps.update(dict.fromkeys(STEPS[STEPS.index(self._running) + 1:], 'waiting'))
            self._value.update(problem={'code': code, 'step': self._running, 'detail': message, 'works': WORKS.get(code)}, ready=False)
            self._value['facts'].update({key: str(value) for key, value in facts.items()})

    def speak(self, locale):
        """Follow the language of the panel in Figma, once it is connected."""
        with self._lock:
            self._value['locale'] = locale or self._value['locale']

    def ready(self):
        with self._lock:
            self._value['ready'] = True

    def server(self, state, **facts):
        """`on`, `off`, or None while the setup starts it."""
        with self._lock:
            self._value['server'] = state
            self._value['facts'].update({key: str(value) for key, value in facts.items()})
            if state != 'on':
                self._value.update(ready=False, problem=None, notice=None)
                self._value['steps'].update(server=state or 'waiting', figma='waiting')

    def notice(self, value):
        """Why the server did not stop. It is old after a while, so it goes away by itself."""
        with self._lock:
            self._value['notice'], self._notice_end = value, time.monotonic() + NOTICE_SECONDS

    def answered(self):
        """A button was handled. The number changes, so the page also sees the same answer twice."""
        with self._lock:
            self._value['answered'] += 1

    def wait(self, seconds):
        """Wait for a button on the page. Returns what it asks for, or None when the time is over."""
        try:
            return self.requests.get(timeout=seconds)
        except queue.Empty:
            return None

    def page_closed(self):
        return time.monotonic() - self.seen > PAGE_CLOSED_SECONDS

    def snapshot(self):
        with self._lock:
            if time.monotonic() > self._notice_end:
                self._value['notice'] = None
            return json.dumps(self._value).encode()


class Page(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def do_GET(self):
        server = self.server
        if self.headers.get('Host') != local_endpoint.bind_header(server.server_port) or not self.path.startswith(server.prefix):
            return self.answer(404, 'text/plain', b'Not found')
        name = self.path[len(server.prefix):]
        if name in PAGE_FILES:
            kind, path = PAGE_FILES[name]
            return self.answer(200, kind, (ROOT / path).read_bytes())
        if name == 'state':
            server.board.seen = time.monotonic()
            return self.answer(200, 'application/json', server.board.snapshot())
        return self.answer(404, 'text/plain', b'Not found')

    def do_POST(self):
        """The buttons of this page. Another page has another origin and does not know the address."""
        server, here = self.server, local_endpoint.bind_header(self.server.server_port)
        action = self.path.removeprefix(server.prefix)
        if self.headers.get('Host') != here or self.headers.get('Origin') != 'http://' + here or action == self.path or action not in ('stop', 'start'):
            return self.answer(404, 'text/plain', b'Not found')
        server.board.requests.put(action)
        return self.answer(202, 'application/json', b'{}')

    def answer(self, status, kind, body):
        self.send_response(status)
        for key, value in (('Content-Type', kind), ('Content-Length', str(len(body))), ('Cache-Control', 'no-store'),
                           ('Content-Security-Policy', PAGE_POLICY), ('Referrer-Policy', 'no-referrer'), ('X-Content-Type-Options', 'nosniff')):
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)


def open_page(board):
    """Serve the page to this computer only. The random path keeps other local pages out."""
    port, _, prefix = os.environ.pop(PAGE_ADDRESS, '0').partition(' ')
    server = local_endpoint.LoopbackHTTPServer((local_endpoint.BIND_HOST, int(port)), Page)
    server.board, server.prefix = board, prefix or f'/{secrets.token_urlsafe(16)}/'
    threading.Thread(target=server.serve_forever, daemon=True).start()
    if not prefix:
        url = f'http://{local_endpoint.bind_header(server.server_port)}{server.prefix}'
        say(f'Progress page: {url}')
        if in_wsl():
            windows('explorer.exe', url)  # Its exit code says nothing. Without it, the printed address is enough.
        else:
            webbrowser.open(url)
    return server


CODEX_SECONDS = 300  # The first copy of the plugin over a slow connection takes a while.


def say(text=''):
    print(text, flush=True)


def run(args, **options):
    args = [str(arg) for arg in args]
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=CODEX_SECONDS if args[0] == 'codex' else None, **options)
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(args, 124, '', f'No answer within {CODEX_SECONDS} seconds.')


def in_wsl():
    """Linux inside Windows. Figma Desktop then runs on the Windows side."""
    return 'microsoft' in os.uname().release.lower()


def windows(program, *args, **options):
    """Run a Windows program from WSL. Returns its result, or None when WSL cannot start Windows programs."""
    try:
        return run([program, *args], **options)
    except OSError:
        return None


def figma_path(path):
    """The path that the file dialog of Figma Desktop understands."""
    result = windows('wslpath', '-w', path) if in_wsl() else None
    return result.stdout.strip() if result and not result.returncode else str(path)


def copy_text(text):
    """Put text on the clipboard of the computer where Figma runs."""
    if in_wsl():
        result = windows('clip.exe', input=text)
    else:
        result = run(['pbcopy'], input=text) if shutil.which('pbcopy') else None
    return bool(result) and not result.returncode


def reply(args, failure, code='failed'):
    """Run a command that prints one JSON object."""
    result = run(args)
    if args[0] == 'codex':
        note = host_versions.codex_note() if result.returncode or not result.stdout.lstrip().startswith('{') else ''
        failure, code = f'{failure}\n{note}'.strip(), 'codex-old' if 'too old' in note else code
    if result.returncode:
        raise SetupStop(code, f'{failure}\n{(result.stderr or result.stdout).strip()[-800:]}')
    try:
        return json.loads(result.stdout)
    except ValueError:
        raise SetupStop(code, f'{failure}\nUnexpected output: {result.stdout.strip()[:500]}') from None


def codex_config():
    """The files are read directly: `codex plugin list` fails when any other marketplace is broken."""
    home = Path(os.environ.get('CODEX_HOME') or Path.home() / '.codex')
    try:
        return home, tomllib.loads((home / 'config.toml').read_text(encoding='utf-8'))
    except FileNotFoundError:
        return home, {}
    except (OSError, ValueError) as error:
        raise SetupStop('install-failed', f'Could not read {home / "config.toml"}: {error}') from None


def installed_copies(name):
    """Enabled copies in Codex, as pairs of marketplace and folder."""
    home, config = codex_config()
    copies = []
    for key, entry in config.get('plugins', {}).items():
        plugin, _, marketplace = key.rpartition('@')
        if plugin != name or not isinstance(entry, dict) or entry.get('enabled') is False:
            continue
        versions = [path for path in (home / 'plugins/cache' / marketplace / plugin).glob('*') if (path / 'plugin.json').is_file()]
        if versions:
            copies.append((marketplace, max(versions, key=lambda path: path.stat().st_mtime)))
    return copies


def require_codex():
    if in_wsl() and (shutil.which('codex') or '').startswith('/mnt/'):
        raise SetupStop('codex-missing', f'{shutil.which("codex")} is the Codex of Windows. Install the Codex CLI inside Linux too, and run this again.\n{WINDOWS_GUIDE}')
    if not shutil.which('codex'):
        raise SetupStop('codex-missing', 'The codex command was not found. Install the Codex CLI and run this again.\n'
                        'If you use another host, install the plugin there and add --skip-install here.')


def require_ref(market, ref):
    """Codex keeps the version that a marketplace was registered with, so another --ref needs a new registration."""
    entry = codex_config()[1].get('marketplaces', {}).get(market, {})
    if ref and ref != entry.get('ref'):
        source = entry['source'] if entry.get('source_type') == 'git' else 'OWNER/REPO'
        raise SetupStop('install-failed', f'{NAME} is already installed from {"the tag " + entry["ref"] if entry.get("ref") else "a source without a fixed tag"}, '
                        f'and Codex keeps that one. To use {ref}, run:\n  codex plugin remove {NAME}@{market}\n  codex plugin marketplace remove {market}\n'
                        f'  codex plugin marketplace add {source} --ref {ref}\n  codex plugin add {NAME}@{market}\n'
                        'Your workspace, your plugin in Figma and your files stay.')


def install_plugin(source, ref):
    name = NAME
    copies = installed_copies(name)
    if len(copies) > 1:
        raise SetupStop('two-copies', f'Codex has {len(copies)} enabled copies of {name}: ' + ', '.join(f'{name}@{row[0]}' for row in copies) +
                        '\nKeep one. Remove each other one with: codex plugin remove PLUGIN@MARKETPLACE')
    if copies:
        require_ref(copies[0][0], ref)
        return copies[0][1], 'already installed'
    require_codex()
    market = reply(['codex', 'plugin', 'marketplace', 'add', source, *(['--ref', ref] if ref else []), '--json'],
                   'Codex could not add the marketplace.', 'install-failed')['marketplaceName']
    added = reply(['codex', 'plugin', 'add', f'{name}@{market}', '--json'], 'Codex could not install the plugin.', 'install-failed')
    return Path(added['installedPath']), 'installed'


def follow_releases(market, source, entry):
    """The startup check registers the release it installed as a fixed tag or a folder of its own. Go back to the newest version of its source."""
    failure, command = 'Codex could not register the marketplace again.', ['codex', 'plugin', 'marketplace']
    # Codex takes no second source for a marketplace, so the earlier entry goes first. An install without one does not start.
    answer = run(['git', 'ls-remote', source, 'HEAD'])
    if answer.returncode:
        raise SetupStop('install-failed', f'{source} does not answer, so nothing was changed.\n{answer.stderr.strip()[-800:]}')
    if entry:
        reply([*command, 'remove', market, '--json'], failure, 'install-failed')
    try:
        reply([*command, 'add', source, '--json'], failure, 'install-failed')
    except (SetupStop, KeyboardInterrupt):
        if entry:
            run([*command, 'add', entry['source'], *(['--ref', entry['ref']] if entry.get('ref') else []), '--json'])
        raise


def update_plugin(source, ref):
    """Install what the marketplace offers now. Codex removes the folder of the earlier version, which may be this one."""
    require_codex()
    name = NAME
    copies = installed_copies(name)
    if len(copies) != 1:
        return install_plugin(source, ref)[0]
    market = copies[0][0]
    require_ref(market, ref)
    if Path.cwd().is_relative_to(copies[0][1].resolve()):
        os.chdir(Path.home())  # No command starts in a folder that is gone.
    config = codex_config()[1]
    entry, updater = config.get('marketplaces', {}).get(market, {}), plugin_startup.HostAdapter()
    if entry.get('ref') and entry.get('source_type') == 'git':
        if ref or updater.user_ref(market, entry['source'], config):
            say(f'This install is fixed to {entry["ref"]}. To follow new releases, run: codex plugin marketplace remove {market}\n'
                f'Then run: codex plugin marketplace add {entry["source"]}')
        else:
            follow_releases(market, entry['source'], entry)
    elif entry.get('source_type') == 'git':
        failure = 'Codex could not refresh the marketplace.'
        errors = reply(['codex', 'plugin', 'marketplace', 'upgrade', market, '--json'], failure, 'install-failed')['errors']
        if errors:
            raise SetupStop('install-failed', f'{failure}\n{errors}')
    elif not entry or Path(entry.get('source', '')).resolve().is_relative_to(updater.updates().resolve()):
        # An earlier update removed the marketplace and could not add it again, or the startup check registered its own copy.
        records = updater.update_records(market)
        if records:
            follow_releases(market, records[0]['authority'], entry)
            say(f'This install now follows the releases of {records[0]["authority"]}')
    added = reply(['codex', 'plugin', 'add', f'{name}@{market}', '--json'], 'Codex could not install the plugin.', 'install-failed')
    return Path(added['installedPath'])


def python_environment(plugin):
    folder, python = Path(host_versions.environment()), Path(host_versions.environment_python())
    if not host_versions.in_environment() and not host_versions.environment_works():
        try:
            folder.parent.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            raise SetupStop('packages-failed', f'Could not create the Python environment in {folder}.\n{error}') from None
        # `--clear` replaces what an interrupted setup or an uninstalled Python left there.
        result = run([sys.executable, '-m', 'venv', '--clear', folder])
        if result.returncode:
            raise SetupStop('packages-failed', f'Could not create the Python environment in {folder}.\n{(result.stderr or result.stdout).strip()}')
    result = run([python, '-m', 'pip', 'install', '--quiet', '--disable-pip-version-check', '-r', plugin / 'requirements-optional.txt'])
    if result.returncode:
        used = run([python, '-c', 'import platform; print(platform.python_version())']).stdout.strip()
        raise SetupStop('packages-failed', f'Could not install the Python packages for Python {used}. Draftmaru is tested with Python '
                        f'{host_versions.PYTHON_TESTED}.\n{result.stderr.strip()[-800:]}')
    return python


def free_port(first, taken=(), **facts):
    for port in range(first, first + PORT_ATTEMPTS):
        if port in taken:
            continue
        with socket.socket() as probe:
            try:
                probe.bind((local_endpoint.BIND_HOST, port))
                return port
            except OSError:
                continue
    raise SetupStop(ACTION['port_available'], f'Ports {first} to {first + PORT_ATTEMPTS - 1} are in use. Choose one with --port.', port=first, **facts)


def require_port(port, note='', **facts):
    """Stop before anything changes when the server could not listen on the port of --port."""
    if not local_endpoint.valid_port(port):
        raise SetupStop('failed', f'--port {port} is not a port between 1024 and 65535.{note}')
    try:
        socket.create_server((local_endpoint.BIND_HOST, port)).close()  # It reuses an address, as the real server does.
    except OSError as error:
        raise SetupStop(ACTION['port_available'], f'Port {port} is not available: {os.strerror(error.errno)}.{note} Choose another one with --port.',
                        port=port, **facts) from None


def figma_is_open():
    """Only macOS can tell. Elsewhere the steps in Figma are shown at once."""
    return sys.platform != 'darwin' or not run(['pgrep', '-x', 'Figma']).returncode


class ServerOff(Exception):
    """The server ran in this session and was stopped, here or in a terminal. Only the user starts it again."""


class Replaced(Exception):
    """The installed plugin was replaced by another version, which must go on with its own code."""


class Setup:
    def __init__(self, plugin, python, options):
        self.plugin, self.python, self.options = plugin, python, options
        self.workspace = options.workspace.expanduser().absolute() if options.workspace else None
        self.server, self.served = None, False

    def tool(self, script, *args, failure):
        return reply([self.python, '-B', self.plugin / 'tools' / script, *args], failure)

    def status(self):
        where = ['--workspace', self.workspace] if self.workspace else []
        value = self.tool('figma_control.py', 'setup-status', *where, failure='Could not read the setup state.')
        if value['workspace_initialized']:
            self.workspace = Path(value['workspace'])
        return value

    def init_workspace(self, status):
        if not self.workspace:
            self.workspace = DEFAULT_WORKSPACE
        if in_wsl() and str(self.workspace.resolve()).startswith('/mnt/'):
            raise SetupStop('failed', f'{self.workspace} is on a Windows drive, where Linux cannot keep files private. Choose a folder in your Linux home folder with --workspace.')
        identity = ['--id-from', self.options.id_from] if self.options.id_from else ['--new-id']
        self.tool('figma_workspace.py', 'init', '--workspace', self.workspace, *identity, failure='Could not create the workspace.')
        default = [] if any(row.get('is_default') for row in status['registered_workspaces']) else ['--default']
        self.tool('figma_workspace.py', 'remember', '--workspace', self.workspace, *default, failure='Could not remember the workspace.')
        say(f'  Workspace created: {self.workspace}')

    def remember_workspace(self, status):
        """A workspace from the manual setup may not be registered. Without this, a later run would create a second one."""
        rows = status['registered_workspaces']
        if status['workspace_initialized'] and all(Path(row['path']).resolve() != self.workspace.resolve() for row in rows):
            default = [] if any(row.get('is_default') for row in rows) else ['--default']
            self.tool('figma_workspace.py', 'remember', '--workspace', self.workspace, *default, failure='Could not remember the workspace.')

    def move_port(self, status):
        """Use the port of --port for a workspace that has another one."""
        if self.options.port and status['control_enabled'] and status['control_port'] != self.options.port:
            require_port(self.options.port, f' The port stays {status["control_port"]}.', workspace=self.workspace)
            problem = self.stop_server()
            if problem:
                raise SetupStop('failed', f'The port stays {status["control_port"]}, because the server still runs. {problem["detail"]}')
            self.served = False
            self.enable_control(status)

    def enable_control(self, status):
        if self.options.port:
            require_port(self.options.port, workspace=self.workspace)
        port = self.options.port or free_port(local_endpoint.DEFAULT_PORTS['control'],
                                              {row.get('control_port') for row in status['registered_workspaces']}, workspace=self.workspace)
        self.tool('figma_control.py', 'enable', '--workspace', self.workspace, '--port', port, '--refresh',
                  failure='Could not turn on the local connection.')
        say(f'  Local connection on port {port}')

    def refresh_workspace(self, _status):
        value = self.tool('figma_workspace.py', 'refresh', '--workspace', self.workspace, failure='Could not refresh the workspace.')
        say('  Workspace refreshed for this version')
        if value.get('stale_tasks'):
            say('\n'.join(['  ' + value['action'], *(f'  - {key}: {reason}' for key, reason in value['stale_tasks'].items())]))

    def start_server(self, status):
        logs = Path(os.environ.get('XDG_STATE_HOME') or Path.home() / '.local/state') / 'draftmaru'
        # The startup check keeps update copies here and refuses a folder that others can read.
        log = logs / f'serve-{status["control_port"]}.log'
        try:
            logs.mkdir(mode=0o700, parents=True, exist_ok=True)
            logs.chmod(0o700)
            stream = open(os.open(log, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600), 'w')
        except OSError as error:
            raise SetupStop('failed', f'The local server cannot write its log {log}: {error}') from None
        with stream:
            self.server = server = subprocess.Popen([str(self.python), '-B', str(self.plugin / 'tools/figma_control.py'), 'serve',
                                       '--workspace', str(self.workspace)],
                                      stdin=subprocess.DEVNULL, stdout=stream, stderr=stream, start_new_session=True)
        end = time.monotonic() + SERVER_SECONDS
        while time.monotonic() < end and server.poll() is None:
            if self.status()['server_running']:
                say('  Local server started. Stop it with the button on the page, or with figma_control.py stop.')
                return
            time.sleep(0.5)
        if server.poll() is None:
            server.terminate()
        raise SetupStop('server-failed', f'The local server did not start. See {log}.\n'
                        + log.read_text(encoding='utf-8', errors='replace').strip()[-800:], log=log)

    def restart_server(self, status):
        """The running server is from another version. It stops only when no task is in progress."""
        problem = self.stop_server()
        if problem:
            raise SetupStop(ACTION['server_current'], f'{status["guidance"]}\n{problem["detail"]}', workspace=self.workspace,
                            port=status['control_port'])
        self.served = False
        self.start_server(status)

    def sync_others(self, status):
        """The other registered workspaces hold the version too: in their plugin code, and in their server while it runs."""
        for row in status['registered_workspaces']:
            if not row.get('valid') or Path(row['path']).resolve() == self.workspace.resolve():
                continue
            other = Setup(self.plugin, self.python, self.options)
            other.workspace = Path(row['path'])
            try:
                old = other.status()['next_action'] in (ACTION['manifest_synced'], ACTION['server_current'])
                if old and not self.options.all_workspaces:
                    say(f'  Another workspace still has an earlier version: {other.workspace}\n  To update it too, add --all-workspaces.')
                elif old:
                    say(f'  Another workspace: {other.workspace}')
                    other.advance((ACTION['manifest_synced'], ACTION['server_current']))
            except SetupStop as stop:
                say(f'  Not updated: {other.workspace}\n  {stop}')

    def advance(self, only=None):
        """Do every step that needs no one in Figma, or only the named ones. `setup-status` owns the order of the steps."""
        actions = {ACTION['workspace_available']: self.init_workspace, ACTION['control_enabled']: self.enable_control,
                   ACTION['manifest_synced']: self.refresh_workspace, ACTION['server_current']: self.restart_server,
                   ACTION['server_running']: self.start_server}
        done = set()
        while True:
            status = self.status()
            action = status['next_action']
            self.served = self.served or status['server_running']
            if action not in actions or only and action not in only:
                return status
            if action == ACTION['server_running'] and self.served:
                raise ServerOff
            if action in done:
                raise SetupStop('failed', f'The step {action} did not take effect.\n{status["guidance"]}')
            done.add(action)
            actions[action](status)

    def stop_server(self):
        """Returns None when the server is gone, or why it still runs."""
        result = run([self.python, '-B', self.plugin / 'tools/figma_control.py', 'stop', '--workspace', self.workspace])
        try:
            value = json.loads(result.stdout)
        except ValueError:
            return {'code': 'failed', 'detail': (result.stderr or result.stdout).strip()[-400:]}
        if value['state'] == 'busy':
            return {'code': 'busy', 'detail': str(value['running_operations'])}
        self.served = True
        return None

    def require_connection(self, status):
        """Stop with the reason when the plugin in Figma is not connected and current."""
        action, facts = status['next_action'], {'workspace': self.workspace or '', 'manifest': figma_path(status['manifest_path'] or ''),
                                                'port': status['control_port'] or ''}
        if action == ACTION[None]:
            return
        if action == ACTION['plugin_connected']:
            if status['stale_session_count']:
                raise SetupStop('old-plugin', 'Figma still runs an earlier build of the plugin. Close the panel and open Draftmaru again.', **facts)
            if not figma_is_open():
                raise SetupStop('figma-closed', 'Open Figma Desktop and a Design file that you can edit.', **facts)
            raise SetupStop('open-plugin', 'In Figma Desktop, open a Design file that you can edit.\n'
                            '  First time only: menu > Plugins > Development > Import plugin from manifest...\n'
                            f'  Choose this file: {facts["manifest"]}\n'
                            '  Then: menu > Plugins > Development > Draftmaru. Leave the panel open.', **facts)
        raise SetupStop(action, status['guidance'], **facts)

    def check(self):
        result = run([self.python, '-B', self.plugin / 'tools/plugin_startup.py', 'require', '--figma-access', 'allowed',
                      '--workspace', self.workspace])
        try:
            value = json.loads(result.stdout)
        except ValueError:
            value = {}
        if value.get('reason') == 'restart-updated-package':
            raise Replaced
        if result.returncode:
            raise SetupStop('check-failed', 'The startup check did not pass.\n' +
                            (value.get('guidance') or result.stderr.strip() or result.stdout.strip())[-800:])
        return value['status']


class Run:
    """One setup. A pass starts at the first step that is not done yet, so it can be repeated until everything works."""

    def __init__(self, options, board):
        self.options, self.board = options, board
        self.plugin = self.setup = self.checked = None
        self.first = True

    def attempt(self):
        board = self.board
        if self.plugin and not self.options.skip_install and not (self.plugin / 'plugin.json').is_file():
            raise Replaced
        if self.plugin is None:
            board.begin('plugin')
            plugin, state = (ROOT, 'using this folder') if self.options.skip_install else install_plugin(self.options.source, self.options.ref)
            version = json.loads((plugin / 'plugin.json').read_text(encoding='utf-8'))['version']
            if not (plugin / 'tools/quick_setup.py').is_file():
                raise SetupStop('old-version', f'Draftmaru {version} is installed. This setup needs a newer version. Update it first.', version=version)
            self.plugin = plugin
            board.done('plugin', version=version)
            say(f'1/4 Plugin: Draftmaru {version}, {state}: {plugin}')
        if self.setup is None:
            board.begin('packages')
            self.setup = Setup(self.plugin, python_environment(self.plugin), self.options)
            board.done('packages')
            say(f'2/4 Python packages: ready in {self.setup.python.parents[1]}')
        board.begin('server')
        if self.first:
            status = self.setup.status()
            self.setup.remember_workspace(status)
            self.setup.move_port(status)
        status = self.setup.advance()
        if self.first:
            self.setup.sync_others(status)
            self.first = False
        if status['server_running']:
            board.done('server')
            board.server('on', port=status['control_port'], workspace=self.setup.workspace)
            board.begin('figma')
        board.speak(next((row['locale'] for row in status['connected_sessions'] if row.get('locale')), None))
        self.setup.require_connection(status)
        # The check asks the release source, so it runs once for each connection, not at every look.
        self.checked = self.checked or self.setup.check()
        board.done('figma')
        return self.checked


def parse(argv):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    parser.add_argument('--update', action='store_true', help='install the newest version from the same marketplace first')
    parser.add_argument('--source', default=str(ROOT), help='marketplace to install from: a folder, OWNER/REPO or a Git URL (default: this folder)')
    parser.add_argument('--ref', help='Git tag to stay on, for a Git source')
    parser.add_argument('--all-workspaces', action='store_true', help='also bring the other registered workspaces to this version; --update does this')
    parser.add_argument('--skip-install', action='store_true', help='use this folder as the installed plugin (Claude Code, Antigravity)')
    parser.add_argument('--workspace', type=Path, help='private workspace folder (default: the registered one, or ~/DraftmaruWorkspace)')
    parser.add_argument('--id-from', type=Path, help="manifest.json from Figma's New plugin dialog, to use an ID that Figma assigned")
    parser.add_argument('--port', type=int, help='port of the local server (default: the first free one from 43180)')
    parser.add_argument('--no-page', action='store_true', help='do not open the progress page; print the progress here only')
    parser.add_argument('--no-wait', action='store_true', help='make one pass, print what is missing and stop (exit code 2 when Figma needs you)')
    options = parser.parse_args(argv)
    if options.update and options.skip_install:
        parser.error('--update works for an install in Codex. In another host, update the plugin there, then run this without --update.')
    return options


def drive(options, board):
    """Repeat until everything works. With the page, go on until the page is closed, so that it always shows the truth."""
    setup, told, live = Run(options, board), None, not (options.no_page or options.no_wait)
    offered = False  # The path goes to the clipboard once, and not when the user already works.

    def tell(text, *extra):
        nonlocal told
        if text != told:
            told = text
            say('\n' + '\n'.join([text, *extra]))

    while True:
        try:
            checked = setup.attempt()
        except ServerOff:
            setup.checked = None
            board.server('off')
            tell('The local server is off. Start it on the page, or run this command again.')
            if not live:
                return 1
            wait, finished = POLL_SECONDS, True
        except SetupStop as stop:
            setup.checked, finished = None, False
            board.stuck(stop.code, str(stop), **stop.facts)
            waiting = stop.code in NEEDS_FIGMA
            hint = []
            if stop.code == 'open-plugin' and live and not offered and copy_text(stop.facts['manifest']):
                offered = True
                hint = ['  The path of that file is on your clipboard. In the file dialog ' +
                        ('paste it into the file name field and press Enter.' if in_wsl() else 'press Cmd+Shift+G, paste, and press Return twice.')]
            tell(f'{"Your turn in Figma" if waiting else "Stopped"}: {stop}', *hint)
            if options.no_wait or options.no_page and not waiting:
                return 2 if waiting else 1
            wait = POLL_SECONDS if waiting else SLOW_RETRY_SECONDS if stop.code in SLOW_RETRIES else RETRY_SECONDS
        else:
            board.ready()
            offered = True
            tell(f'Draftmaru is ready. Startup check: {checked}', 'Start a new chat in Codex or Claude Code and ask, for example:',
                 '  $draftmaru Look at what I am working on and suggest a first task.',
                 *(['The page stays live until you close it. The local server keeps running after that.'] if live else []))
            if not live:
                return 0
            wait, finished = POLL_SECONDS, True
        if finished and board.page_closed():
            return 0
        action = board.wait(wait)
        if action == 'stop' and setup.setup:
            board.notice(None)
            problem = setup.setup.stop_server()
            board.notice(problem) if problem else board.server('off')
        elif action == 'start' and setup.setup:
            setup.setup.served = False
            board.server(None)
        if action:
            board.answered()


def go_on(plugin, args, page=None):
    """Continue with the code of the version that is installed now. An open page keeps its address and loads the new version."""
    if page:
        os.environ[PAGE_ADDRESS] = f'{page.server_port} {page.prefix}'
        page.shutdown()
        page.server_close()
    os.execv(sys.executable, [sys.executable, '-B', str(plugin / 'tools/quick_setup.py'), *args])


def main(argv=None):
    try:
        os.getcwd()
    except FileNotFoundError:
        os.chdir(ROOT)  # An update that began in the folder of the earlier version removed it, and pip does not start in a missing one.
    options = parse(argv)
    args = sys.argv[1:] if argv is None else argv
    if os.name != 'posix':
        say(f'On Windows, Draftmaru runs inside WSL2 (Linux in Windows), and Figma Desktop stays on Windows. The steps: {WINDOWS_GUIDE}')
        return 1
    if options.update:
        try:
            plugin = update_plugin(options.source, options.ref)
        except SetupStop as stop:
            say(f'Stopped: {stop}')
            return 1
        except KeyboardInterrupt:
            say('\nStopped. Run the same command again to continue.')
            return 130
        say(f'Installed: {plugin}')
        go_on(plugin, [*(value for value in args if value not in ('--update', '--all-workspaces')), '--all-workspaces'])
    # The short name only where a terminal finds this Python under it. A Python of uv or of an environment is not on the PATH.
    name = Path(sys.executable).name
    found = shutil.which(name)
    board = Board(shlex.join([name if found and os.path.samefile(found, sys.executable) else sys.executable, '-B', str(Path(__file__).resolve()), *args]))
    page = None
    try:
        if not (options.no_page or options.no_wait):
            page = open_page(board)
        return drive(options, board)
    except Replaced:
        try:
            copies = installed_copies(NAME)
        except SetupStop:
            copies = []
        if len(copies) != 1:
            say('Stopped: The installed plugin was replaced while the setup ran. Run the setup command again.')
            return 1
        say(f'\nDraftmaru was updated: {copies[0][1]}')
        go_on(copies[0][1], args, page)
    except KeyboardInterrupt:
        say('\nStopped. Run the same command again to continue.')
        return 130
    finally:
        if page:
            page.shutdown()


if __name__ == '__main__':
    sys.exit(main())
