#!/usr/bin/env python3
"""List every npm and PyPI package this repository installs, directly or not, and look up known vulnerabilities.

Maintainer tool, never part of a design workflow. It writes docs/oss-packages.csv.
Only public package names and versions are sent to pypi.org and api.osv.dev.
"""
import argparse
import csv
import io
import json
from pathlib import Path
import re
import sys
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / 'docs' / 'oss-packages.csv'
NPM_PROJECTS = ('panel-ui', 'docs/site')
PIP_FILES = ('requirements-optional.txt', 'requirements-coverage.txt', 'library/figma-rest/requirements.txt', 'apps/little-hands/requirements.lock')
# Installed with the packages above but not named in a requirements file: tinycss2 needs webencodings, fonttools[woff] needs zopfli.
PIP_EXTRA = {'requirements-optional.txt': ('webencodings', 'zopfli')}
NOTICES = {'panel-ui': 'figma-bridge/assets/LICENSES.txt', 'docs/site': 'library/docs-site/LICENSES.txt'}
FIELDS = ('ecosystem', 'name', 'version', 'license', 'used_by', 'shipped', 'vulnerabilities')
PYPI = 'https://pypi.org/pypi/'
OSV = 'https://api.osv.dev/v1/querybatch'
# Read in the license file or package.json of each package on 2026-12-24, because its registry entry is empty or names no variant.
CHECKED_LICENSES = {('npm', 'eval'): 'MIT', ('npm', 'format'): 'MIT', ('npm', 'require-like'): 'MIT',
                    ('PyPI', 'sqlparse'): 'BSD-3-Clause', ('PyPI', 'tinycss2'): 'BSD-3-Clause', ('PyPI', 'webencodings'): 'BSD-3-Clause'}
VAGUE_LICENSES = ('', 'BSD License')
REQUEST_SECONDS = 30
OSV_BATCH = 500


def fetch(url, body=None):
    request = urllib.request.Request(url, data=None if body is None else json.dumps(body).encode(),
                                     headers={'Content-Type': 'application/json', 'User-Agent': 'oss-packages'})
    with urllib.request.urlopen(request, timeout=REQUEST_SECONDS) as response:
        return json.load(response)


def checked_license(ecosystem, name, declared):
    """The declared license, or the checked one when the package declares none or only a family."""
    return CHECKED_LICENSES.get((ecosystem, name), declared) if declared in VAGUE_LICENSES else declared


def notice_names(text):
    """(name, version) of the packages in a LICENSES.txt: 'react' (panel, no version) or 'react 19.3.1 (MIT)' (docs site)."""
    return set(re.findall(r'^((?:@[\w.-]+/)?[a-z][\w.-]*)(?: (\d\S*) \([^)]+\))?$', text, re.MULTILINE))


def npm_rows(project):
    packages = json.loads((ROOT / project / 'package-lock.json').read_text(encoding='utf-8'))['packages']
    shipped = notice_names((ROOT / NOTICES[project]).read_text(encoding='utf-8'))
    for path, row in packages.items():
        if path:
            name = row.get('name') or path.split('node_modules/')[-1]
            yield {'ecosystem': 'npm', 'name': name, 'version': row['version'], 'license': checked_license('npm', name, row.get('license', '')),
                   'used_by': project, 'shipped': 'yes' if shipped & {(name, ''), (name, row['version'])} else 'no'}


def pip_names(text):
    """(name, pinned version or None) for each requirement line."""
    for match in re.finditer(r'^([A-Za-z][\w.-]*)(?:\[[^\]]*\])?\s*(?:==([^\s;\\]+))?', text, re.MULTILINE):
        yield match[1], match[2]


def pip_rows(file):
    wanted = [*pip_names((ROOT / file).read_text(encoding='utf-8')), *((name, None) for name in PIP_EXTRA.get(file, ()))]
    for name, version in wanted:
        info = fetch(f'{PYPI}{name}/{version}/json' if version else f'{PYPI}{name}/json')['info']
        classifiers = [row.split('::')[-1].strip() for row in info['classifiers'] if row.startswith('License ::')]
        licence = info.get('license_expression') or info.get('license') or '; '.join(classifiers)
        yield {'ecosystem': 'PyPI', 'name': info['name'], 'version': info['version'],
               'license': checked_license('PyPI', info['name'], licence.splitlines()[0] if licence else ''), 'used_by': file, 'shipped': 'no'}


def add_vulnerabilities(rows):
    for start in range(0, len(rows), OSV_BATCH):
        batch = rows[start:start + OSV_BATCH]
        found = fetch(OSV, {'queries': [{'package': {'name': row['name'], 'ecosystem': row['ecosystem']},
                                         'version': row['version']} for row in batch]})['results']
        for row, result in zip(batch, found, strict=True):
            row['vulnerabilities'] = ' '.join(item['id'] for item in result.get('vulns', ()))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.parse_args()
    rows = [row for project in NPM_PROJECTS for row in npm_rows(project)]
    rows += [row for file in PIP_FILES for row in pip_rows(file)]
    rows = list({tuple(row.values()): row for row in rows}.values())
    add_vulnerabilities(rows)
    rows.sort(key=lambda row: (row['used_by'], row['name'].lower(), row['version']))
    text = io.StringIO()
    writer = csv.DictWriter(text, FIELDS, lineterminator='\n')
    writer.writeheader()
    writer.writerows(rows)
    OUTPUT.write_text(text.getvalue(), encoding='utf-8')
    flagged = [f"{row['used_by']}: {row['name']} {row['version']} {row['vulnerabilities']}" for row in rows if row['vulnerabilities']]
    print(f'{len(rows)} packages written to {OUTPUT.relative_to(ROOT)}; {len(flagged)} with known vulnerabilities')
    print('\n'.join([*flagged, *(f"{row['used_by']}: {row['name']} {row['version']} declares no licence" for row in rows if not row['license'])]))
    return 1 if flagged else 0


if __name__ == '__main__':
    sys.exit(main())
