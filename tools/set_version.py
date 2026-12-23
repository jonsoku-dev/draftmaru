#!/usr/bin/env python3
"""Give every place in the repository that states the current version the same one.

    set_version.py X.Y.Z    set it everywhere
    set_version.py --check  list the places that disagree

plugin.json owns the version. The manifests of Codex and Claude Code, the newest CHANGELOG entry and the built documentation follow it.
Text that records history, such as "since 2.5.0" or "tested with 2.5.0", is not the current version and stays.
"""
import argparse
import datetime
import json
from pathlib import Path
import re
import shutil
import subprocess

import plugin_manifest
from private_io import atomic_write

ROOT = Path(__file__).resolve().parents[1]
VERSION = r'\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.+-]+)?'
UNRELEASED = '## Unreleased'
DOCS_BUILD = ['npm', '--prefix', 'docs/site', 'run', 'build']


def entries(root):
    """Released versions in CHANGELOG.md, newest first."""
    return re.findall(rf'^## ({VERSION}) · ', (root / 'CHANGELOG.md').read_text(encoding='utf-8'), re.M)


def unreleased(root):
    return bool(re.search(rf'^{UNRELEASED}$', (root / 'CHANGELOG.md').read_text(encoding='utf-8'), re.M))


def docs_versions(root):
    """Versions that the built documentation links to, and those in the footer of its pages."""
    links, footers = set(), set()
    for path in (root / 'library/docs-site').rglob('*'):
        if path.suffix in {'.html', '.md', '.txt', '.js'}:
            text = path.read_text(encoding='utf-8')
            links.update(re.findall(rf'/blob/v({VERSION})/', text))
            footers.update(re.findall(rf'footer__copyright">Figma Flow ({VERSION})<', text))
    return links, footers


def check(root):
    root = Path(root)
    version, released = json.loads((root / 'plugin.json').read_text(encoding='utf-8'))['version'], entries(root)
    findings = plugin_manifest.check(root)
    if version not in released:
        findings.append({'code': 'changelog-entry-missing', 'path': 'CHANGELOG.md', 'message': f'There is no entry for {version}.'})
    elif released[0] != version:
        findings.append({'code': 'version-behind-changelog', 'path': 'plugin.json',
                         'message': f'The newest entry in CHANGELOG.md is {released[0]}, but plugin.json has {version}.'})
    # The documentation links to the newest entry, so that a copy with its own version keeps links to tags that exist.
    # Before a release it links to main, because its pages may name files that no tag has yet.
    links, footers = docs_versions(root)
    if links != (set() if unreleased(root) else set(released[:1])) or footers - {version}:
        findings.append({'code': 'docs-version-drift', 'path': 'library/docs-site',
                         'message': f'The built documentation is from another version. Run: {" ".join(DOCS_BUILD)}'})
    return findings


def write(root, version, date):
    root = Path(root)
    changelog, manifest = root / 'CHANGELOG.md', root / 'plugin.json'
    text = changelog.read_text(encoding='utf-8')
    if version not in entries(root):
        if not unreleased(root):
            raise ValueError(f'CHANGELOG.md has no entry for {version}. Write the changes under "{UNRELEASED}" first.')
        text = re.sub(rf'^{UNRELEASED}$', f'## {version} · {date}', text, count=1, flags=re.M)
    elif entries(root)[0] != version:
        raise ValueError(f'{version} is already released. The newest entry is {entries(root)[0]}.')
    old = manifest.read_text(encoding='utf-8')
    new, count = re.subn(r'^(  "version": )"[^"]*"', rf'\g<1>"{version}"', old, flags=re.M)
    if count != 1:
        raise ValueError('plugin.json must have one top-level version.')
    atomic_write(manifest, new.encode(), mode=0o644)
    atomic_write(changelog, text.encode(), mode=0o644)
    plugin_manifest.write(root)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    choice = parser.add_mutually_exclusive_group(required=True)
    choice.add_argument('version', nargs='?', help='new version, such as 2.6.0')
    choice.add_argument('--check', action='store_true')
    options = parser.parse_args()
    if options.version:
        if not re.fullmatch(VERSION, options.version):
            parser.error('A version starts with three numbers, such as 2.6.0 or 0.1.0-acme.1.')
        try:
            write(ROOT, options.version, datetime.date.today().isoformat())
        except ValueError as error:
            parser.error(str(error))
        # Without the packages of the site, or when the build fails, the check below says what is left to do.
        if shutil.which('npm') and (ROOT / 'docs/site/node_modules').is_dir():
            subprocess.run(DOCS_BUILD, cwd=ROOT)
    findings = check(ROOT)
    print(json.dumps(findings, ensure_ascii=False, indent=2))
    return int(bool(findings))


if __name__ == '__main__':
    raise SystemExit(main())
