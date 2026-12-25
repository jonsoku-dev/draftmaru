"""Remember only verified device identities and local tool locations for this project."""
import os
from pathlib import Path
import stat
import shutil

from graph_document import read_json
import private_io

MAX_RECORD_BYTES = 8192
KEYS = {
    'ios': ('DRAFTMARU_SIMULATOR_ID','DEVELOPER_DIR','DRAFTMARU_IOS_RUNTIME'),
    'android': ('ANDROID_HOME','ANDROID_USER_HOME','ANDROID_AVD_HOME','ANDROID_ADB_SERVER_PORT',
                'DRAFTMARU_AVD','DRAFTMARU_ANDROID_SERIAL','DRAFTMARU_BOOKING_APK'),
}


def selection(target):
    return Path.cwd() / '.draftmaru' / ('review-' + target + '-target.json')


def previous(target):
    file = selection(target)
    if not file.exists():
        return {}
    info = file.lstat()
    if (file.resolve() != file or not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
            or info.st_mode & 0o077 or info.st_size > MAX_RECORD_BYTES):
        raise ValueError('Check the private project target record')
    record = read_json(file)
    if record.get('project') != str(Path.cwd()):
        return {}  # The folder was copied, moved or renamed: the user confirms the device again.
    if record.get('target') != target:
        raise ValueError('Target record belongs to a different platform')
    values = record['values']
    if not isinstance(values,dict) or not values.keys() <= set(KEYS[target]) or not all(
            isinstance(v,str) and v for v in values.values()):
        raise ValueError('Unexpected target configuration')
    return values


def remember(target, values):
    if target not in KEYS:
        return
    current = {k:values[k] for k in KEYS[target] if values.get(k)}
    if current and previous(target) != current:
        private_io.atomic_write_json(selection(target),dict(project=str(Path.cwd()),target=target,values=current))


def sdk_location(env):
    configured = env.get('ANDROID_HOME') or env.get('ANDROID_SDK_ROOT')
    if configured:
        return Path(configured)
    for path in (Path('local.properties'), Path('android/local.properties')):
        if path.is_file() and not path.is_symlink() and path.stat().st_uid == os.getuid():
            for line in path.read_text().splitlines():
                if line.strip().startswith('sdk.dir='):
                    return Path(line.split('=',1)[1].strip())
    approved = previous('android')
    if approved.get('ANDROID_HOME'):
        return Path(approved['ANDROID_HOME'])
    executable = shutil.which('adb')
    if executable:
        return Path(executable).resolve().parent.parent
    return Path.home() / 'Library/Android/sdk'


def ios_environment():
    return {**previous('ios'),**os.environ}
