#!/usr/bin/env python3
"""Make another GitHub repository the home of Draftmaru: the one that installs are compared with and updated from.

    set_home.py OWNER/REPO [--private] [--accounts LOGIN,LOGIN]

It changes the address in the code, tests, manifests and documents, and builds the embedded documentation again. The changelog, the release
notes and the handoff are records and keep the old address. Commit the result in the new repository and release a new version from there.
"""
import argparse
import json
from pathlib import Path
import re
import subprocess

from fork_release_policy import CANONICAL_SLUG
from private_io import atomic_write
from set_version import DOCS_BUILD

ROOT = Path(__file__).resolve().parents[1]
RECORDS = ('CHANGELOG.md', 'RELEASE_NOTES.md', 'HANDOFF.md', 'library/docs-site/')
SLUG = re.compile(r'[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})/[A-Za-z0-9_.-]{1,100}')


def installer(slug, private):
    """The download of install.sh. A private repository answers only someone who is signed in."""
    if private:
        return f'gh api -H "Accept: application/vnd.github.raw" repos/{slug}/contents/install.sh'
    return f'curl -fsSL https://raw.githubusercontent.com/{slug}/main/install.sh'


def move(root, old, new, private=False, accounts=()):
    """Write the new address everywhere. Returns the changed files."""
    tracked = subprocess.run(['git', 'ls-files', '-z'], cwd=root, check=True, capture_output=True, text=True).stdout.split('\0')
    changed = []
    for name in filter(None, tracked):
        path = root / name
        if name.startswith(RECORDS) or path.is_symlink() or not path.is_file():
            continue
        try:
            before = path.read_bytes().decode('utf-8')
        except UnicodeDecodeError:
            continue
        # Both forms of the download first: a public one can become private and the other way round.
        text = before
        for form in (False, True):
            text = text.replace(installer(old, form), installer(new, private))
        single = f'curl -fsSLO https://raw.githubusercontent.com/{old}/main/install.sh'
        text = text.replace(single, installer(new, private) + ' > install.sh' if private else single)
        text = re.sub(re.escape(old) + r'(?![A-Za-z0-9_-])', new, text)
        if name == '.github/push-accounts.json':
            text = json.dumps({new: list(accounts)}, indent=2) + '\n'
        if name == '.github/CODEOWNERS':
            text = '* ' + ' '.join('@' + login for login in accounts or [new.split('/')[0]]) + '\n'
        if text != before:
            atomic_write(path, text.encode('utf-8'), mode=path.stat().st_mode & 0o777)
            changed.append(name)
    return changed


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('slug', metavar='OWNER/REPO')
    parser.add_argument('--private', action='store_true', help='the documents then download install.sh with the GitHub CLI')
    parser.add_argument('--accounts', default='', help='accounts that may push and review, besides the owner')
    args = parser.parse_args(argv)
    accounts = [login for login in args.accounts.split(',') if login]
    if not SLUG.fullmatch(args.slug) or args.slug.endswith('.git'):
        parser.error('give the repository as OWNER/REPO')
    changed = move(ROOT, CANONICAL_SLUG, args.slug, args.private, accounts)
    subprocess.run(DOCS_BUILD, cwd=ROOT, check=True)
    print(f'{len(changed)} files now name {args.slug}, and the embedded documentation is built again. Run tools/check.py after the commit.')


if __name__ == '__main__':
    main()
