"""The Python and Codex versions that Figma Flow needs, and what to do when this computer has another one.

This file must stay readable for Python 3.9, which is the `python3` of macOS: it explains there why nothing starts.
"""
import importlib.util
import os
import re
import shutil
import subprocess
import sys

# Ranges, not single versions: everything from the first one that works, without those known to fail. No upper limit, so that a
# released copy does not refuse a later version that works.
PYTHON = (3, 13)
PYTHON_BROKEN = ((3, 14, 1),)  # networkx refuses it.
PYTHON_TESTED = '3.13 and 3.15'
PACKAGES = ('networkx', 'PIL', 'fontTools', 'brotli', 'tinycss2')
# The first Codex release that has what each feature uses.
CODEX = {'plugins': (0, 139, 0), 'queue': (0, 149, 0), 'resume': (0, 166, 0)}
RESTARTED = 'FIGMA_FLOW_PYTHON_RESTARTED'


def environment():
    """The Python environment that the setup makes for this plugin."""
    base = os.environ.get('XDG_DATA_HOME') or os.path.join(os.path.expanduser('~'), '.local', 'share')
    return os.path.join(base, 'figma-flow', 'venv')


def environment_python():
    return os.path.join(environment(), 'bin', 'python')


def in_environment():
    return os.path.realpath(sys.prefix) == os.path.realpath(environment())


def environment_works():
    """False for an environment that was only half made, or whose Python was removed or is too old."""
    test = 'import pip, sys; sys.exit(sys.version_info < {} or sys.version_info[:3] in {})'.format(PYTHON, PYTHON_BROKEN)
    try:
        return not subprocess.run([environment_python(), '-c', test], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60).returncode
    except (OSError, subprocess.SubprocessError):
        return False


def version_fits(version):
    return version >= PYTHON and version not in PYTHON_BROKEN


def python_fits():
    return version_fits(tuple(sys.version_info[:3]))


def require_python():
    if not python_fits():
        needed = '.'.join(map(str, PYTHON))
        sys.exit('Python {} or newer is needed{}. This is {} ({}).\nInstall it from https://www.python.org/downloads/, or with: uv python install {}\n'
                 'Then run the setup command of Figma Flow: tools/quick_setup.py'.format(
                     needed, ''.join(', but not ' + '.'.join(map(str, row)) for row in PYTHON_BROKEN), sys.version.split()[0], sys.executable, needed))


def environment_fits():
    """Read from its own file, because starting it for each command would take time. False when it is missing or incomplete."""
    try:
        with open(os.path.join(environment(), 'pyvenv.cfg'), encoding='utf-8') as stream:
            found = re.search(r'^version(?:_info)?\s*=\s*(\d+)\.(\d+)\.(\d+)', stream.read(), re.M)
    except (OSError, UnicodeError):
        return False
    return bool(found) and version_fits(tuple(map(int, found.groups()))) and os.path.exists(environment_python())


def use_environment(packages=None):
    """Run this command again with the environment of the setup when this Python is too old or has no packages.

    `python3` can be any Python of this computer, so a command that names it works only by luck without this.
    """
    restarted = os.environ.pop(RESTARTED, None)
    if python_fits() and all(importlib.util.find_spec(name) for name in (PACKAGES if packages is None else packages)):
        return
    if not restarted and not in_environment() and environment_fits():
        os.environ[RESTARTED] = '1'
        sys.stdout.flush()
        try:
            os.execv(environment_python(), [environment_python(), '-B'] + sys.argv)
        except OSError:  # It was made on a computer with another processor.
            del os.environ[RESTARTED]
    require_python()  # The packages are optional, so only the version stops a command.


def codex_note(feature='plugins'):
    """For the message of a Codex command that failed: which Codex ran, and whether it is too old. A newer one is never refused."""
    path = shutil.which('codex')
    if not path:
        return ''
    try:
        reply = subprocess.run([path, '--version'], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=20).stdout.decode('utf-8', 'replace')
    except (OSError, subprocess.SubprocessError):
        return ''
    found = re.search(r'(\d+)\.(\d+)\.(\d+)', reply)
    if not found:
        return ''
    if tuple(map(int, found.groups())) >= CODEX[feature]:
        return 'Codex {} at {} was used.'.format(found.group(), path)
    return ('Codex {} at {} is too old for this. {} or newer is needed. Update it with: codex update\n'
            'If you updated it already, another Codex comes first on your PATH.').format(found.group(), path, '.'.join(map(str, CODEX[feature])))
