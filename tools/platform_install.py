#!/usr/bin/env python3
"""Install only the optional booking verifier and its declared sample inputs."""
import sys
if __name__ == '__main__':
    sys.dont_write_bytecode = True

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import tempfile

from graph_document import read_json
import private_io

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ('platform_target','platform_install','platform_setup','platform_verify','platform_report','platform_android','platform_ios',
         'platform_browser','private_io','graph_document','browser_access','local_endpoint','relay_limits',
         'runtime_limits','schema_ids','native_app_tree')
FILES = ['LICENSE', *('tools/'+name+'.py' for name in TOOLS),
         'library/runtime-limits.json','library/schema-ids.json','library/figma-profile/policy.json',
         'library/figma-profile/read-limits.json','skills/draftmaru/scripts/graph.py',
         *('examples/platform-design/'+name for name in (
             'targets.json','booking.json','web/index.html','ios/Booking.swift','ios/BookingTests.swift',
             'ios/BookingReview.xcodeproj/project.pbxproj',
             'ios/BookingReview.xcodeproj/xcshareddata/xcschemes/BookingReview.xcscheme',
             'android/src/main/AndroidManifest.xml','android/src/main/java/Booking.kt',
             'android/build.gradle.kts','android/settings.gradle.kts','android/gradle.properties'))]


def fingerprint(root=ROOT):
    digest = hashlib.sha256()
    for name in FILES:
        path = root / name
        if path.resolve() != path or not path.is_file():
            raise ValueError('Missing or indirect verifier input: ' + name)
        digest.update(name.encode() + b'\0' + hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def install(directory):
    target = directory.expanduser().absolute()
    if target.resolve() != target or target.exists() or not target.parent.is_dir():
        raise ValueError('Select a new private directory in an existing local folder')
    stamp = fingerprint()
    version = read_json(ROOT / 'plugin.json')['version']
    with tempfile.TemporaryDirectory(dir=target.parent) as temp:
        package = Path(temp).resolve() / 'package'
        for name in FILES:
            destination = package / name
            destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name,destination)
        package.chmod(0o700)
        if fingerprint(package) != stamp:
            raise ValueError('Verifier inputs changed during installation')
        private_io.atomic_write_json(package/'verification.json', {'version':version, 'sha256':stamp})
        package.rename(target)
    return dict(root=str(target),version=version,sha256=stamp)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out',type=Path,required=True)
    print(json.dumps(install(parser.parse_args().out)))
