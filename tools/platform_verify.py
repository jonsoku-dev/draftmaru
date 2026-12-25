#!/usr/bin/env python3
"""Run the registered, isolated booking review scenario without contacting Figma."""
import sys
if __name__ == '__main__':
    sys.dont_write_bytecode = True

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import time

from graph_document import read_json
import private_io
import platform_setup
import platform_install
import platform_target

SAMPLE = platform_setup.SAMPLE
GRAPH = SAMPLE / 'booking.json'


def sha(data):
    return hashlib.sha256(data).hexdigest()


def steps(graph):
    roles = graph['shared']['roles']
    return [{**entry, 'action': roles.get(entry['action'], entry['action']),
             'state': graph['shared']['states'][entry['state']]} for entry in graph['steps']]


def judgment(expected, actual):
    errors = [field for field in ('state', 'dates', 'amount') if actual.get(field) != expected[field]]
    if actual.get('visible') is not True:
        errors.append('clipped')
    return errors


def run(args):
    engine = platform_install.fingerprint()
    installed = platform_install.ROOT/'verification.json'
    version = read_json(installed if installed.exists() else platform_install.ROOT/'plugin.json')
    if installed.exists() and version['sha256'] != engine:
        raise ValueError('Installed verification inputs changed')
    if args.recovery and args.fault != 'none':
        raise ValueError('Remove the injected fault before recovery')
    readiness = platform_setup.inspect(args.platform, True if args.prepare else 'local')
    if readiness['state'] != 'ready':
        print(json.dumps(dict(platform=args.platform, readiness=readiness, status='not-run'), ensure_ascii=False))
        return 2
    if args.platform == 'android':
        import platform_android as driver
    elif args.platform == 'web':
        import platform_browser as driver
    else:
        import platform_ios as driver
    graph = read_json(GRAPH)
    identity = driver.identity()
    intent = dict(tools_sha256=sha(json.dumps(readiness, sort_keys=True).encode()), engine=engine, engine_version=version['version'], platform=args.platform, registered=graph['id'], plan=graph['plan'], version=graph['version'],
                  design=sha(GRAPH.read_bytes()), environment=identity, large=args.large, fault=args.fault, recovery=args.recovery)
    digest = sha(json.dumps(intent, sort_keys=True).encode())
    if not args.approve:
        print(json.dumps(dict(request=intent, approve=digest), ensure_ascii=False))
        return 0
    if args.approve != digest or not args.out:
        raise ValueError('Review the current target, design and build before running')
    if args.platform == 'android':
        chosen = platform_setup.android_environment()
        chosen.update(DRAFTMARU_AVD=readiness['device'], DRAFTMARU_ANDROID_SERIAL=readiness['serial'])
        platform_target.remember(args.platform,chosen)
    elif args.platform == 'ios':
        chosen = platform_target.ios_environment()
        chosen['DRAFTMARU_SIMULATOR_ID'] = readiness['device']
        platform_target.remember(args.platform,chosen)
    out = args.out
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    expected = steps(graph)
    report = dict(request=intent, approval=digest, started=time.time(), steps=[], status='incomplete', tools=readiness)

    def capture(actual, png):
        index = len(report['steps'])
        if not png.startswith(b'\x89PNG\r\n\x1a\n') or not png.endswith(b'IEND\xaeB`\x82'):
            raise ValueError('Screenshot required')
        filename = f'{index:02}.png'
        private_io.atomic_write(out / filename, png)
        report['steps'].append(dict(expected=expected[index], actual=actual, screenshot=filename,
                                    sha256=sha(png), failures=judgment(expected[index], actual)))
        private_io.atomic_write_json(out / 'result.json', report)

    try:
        driver.run(expected, args.fault, args.large, capture)
        if len(report['steps']) != len(expected) or not expected:
            raise ValueError('Step evidence missing')
        if (platform_install.fingerprint() != engine or driver.identity() != identity or sha(GRAPH.read_bytes()) != intent['design']
                or platform_setup.inspect(args.platform) != readiness):
            raise ValueError('Stale design, device or build')
        report['status'] = 'failed' if any(row['failures'] for row in report['steps']) else 'passed'
    except Exception as exc:
        report['failure'] = type(exc).__name__
        raise
    finally:
        report['ended'] = time.time()
        private_io.atomic_write_json(out / 'result.json', report)
    print(json.dumps({'status': report['status'], 'steps':len(report['steps']),
                      'failures':[row['failures'] for row in report['steps'] if row['failures']]}))
    return 0 if report['status'] == 'passed' else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('platform', choices=['web', 'ios', 'android'])
    parser.add_argument('--approve')
    parser.add_argument('--prepare', action='store_true', help='Prepare missing tools with permission for this request')
    parser.add_argument('--out', type=Path)
    parser.add_argument('--large', action='store_true')
    parser.add_argument('--recovery', action='store_true')
    parser.add_argument('--fault', choices=['none', 'clip', 'price'], default='none')
    try:
        return run(parser.parse_args())
    except (ImportError, OSError, ValueError, KeyError, StopIteration, subprocess.SubprocessError) as exc:
        reason = str(exc) if isinstance(exc, (OSError, ValueError)) else type(exc).__name__
        if isinstance(exc, subprocess.CalledProcessError):
            reason = platform_setup.said(exc) or reason
        next_action = 'choose-new-output' if getattr(exc, 'errno', None) in private_io.OUTPUT_ERRORS else 'inspect-target'
        print(json.dumps(dict(status='not-run', reason=reason, next_action=next_action),ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
