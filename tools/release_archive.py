#!/usr/bin/env python3
"""Package a release ZIP from one Git commit after its manifest checks, and the fork lineage checks when asked, pass."""
import argparse
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fork_release_policy
from graph_document import decode_json

ROOT = Path(__file__).resolve().parents[1]
PREFIX = 'figma-flow-plugin/'
VERSION = re.compile(r'(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?')


def git(repo, *args):
    return subprocess.check_output(['git', '-C', str(repo), *args], stderr=subprocess.PIPE).decode().strip()


def commit_id(repo, ref):
    if not ref or ref.startswith('-') or any(c.isspace() for c in ref):
        raise ValueError('Invalid Git ref')
    return git(repo, 'rev-parse', '--verify', '--end-of-options', ref + '^{commit}')


def package_version(repo, commit):
    declared = decode_json(git(repo, 'show', commit + ':plugin.json'))['version']
    if not isinstance(declared, str) or not VERSION.fullmatch(declared):
        raise ValueError('Invalid package version')
    return declared


def archive_source(repo, commit, target):
    subprocess.run(['git', '-C', str(repo), 'archive', '--format=zip', '--prefix=' + PREFIX,
                    '--output', str(target), commit], check=True, env={**os.environ, 'TZ': 'UTC'})


def inspect_archive(archive, root):
    """Extract regular files under the expected prefix, refusing unsafe or duplicate members."""
    files, seen = set(), set()
    with ZipFile(archive) as zipped:
        for entry in zipped.infolist():
            if entry.orig_filename != entry.filename or not entry.filename.startswith(PREFIX):
                raise ValueError('Unexpected archive prefix.')
            mode = entry.external_attr >> 16
            kind = stat.S_IFMT(mode)
            if (entry.filename in seen or mode & 0o7000 or
                    kind not in (0, stat.S_IFDIR if entry.is_dir() else stat.S_IFREG)):
                raise ValueError('Duplicate or unsafe archive member: ' + entry.filename)
            seen.add(entry.filename)
            name = entry.filename[len(PREFIX):].removesuffix('/')
            if not name or entry.is_dir():
                continue
            if PurePosixPath(name).is_absolute() or '..' in PurePosixPath(name).parts:
                raise ValueError('Unsafe archive path: ' + entry.filename)
            files.add(name)
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(zipped.read(entry))
            if mode & 0o111:
                path.chmod(0o755)
    return files


def run(args):
    repo = Path(args.repo).resolve()
    target = commit_id(repo, args.ref)
    raw_manifests = fork_release_policy.read_git_blobs(
        repo, [target + ':plugin.json', target + ':.codex-plugin/plugin.json'],
        reason='release-manifest-unverified',
    )
    declared = decode_json(raw_manifests[0].decode())['version']
    if not isinstance(declared, str) or not VERSION.fullmatch(declared):
        raise ValueError('Invalid package version')
    if decode_json(raw_manifests[1].decode())['version'] != declared:
        raise ValueError('Manifest versions differ at the candidate commit.')
    named_ref = git(repo, 'rev-parse', '--symbolic-full-name', args.ref)
    tag = named_ref.removeprefix('refs/tags/') if named_ref.startswith('refs/tags/') else ''
    if tag and (tag.startswith('v') or tag[0].isdigit()) and tag.removeprefix('v') != declared:
        raise ValueError('Tag does not match the portable plugin manifest.')
    lineage, snapshot_evidence = None, {}
    has_marker = fork_release_policy.snapshot_marker(repo, target, '.')
    # Lineage needs the original's releases online, so only an organization that asks for it, or ships a keyless snapshot, pays that cost.
    if args.verify_lineage or has_marker:
        lineage = fork_release_policy.verify_checkout(
            repo, target, snapshot_evidence=snapshot_evidence,
            verified_commit=target, verified_manifests=raw_manifests, verified_has_marker=has_marker,
        )
    with tempfile.TemporaryDirectory() as temp:
        artifact = Path(temp) / 'source.zip'
        archive_source(repo, target, artifact)
        if lineage and lineage.get('provenanceMode') == 'keyless-snapshot':
            tree = Path(temp) / 'tree'
            inspect_archive(artifact, tree)
            actual = fork_release_policy.snapshot_proof(tree, {'version': declared, 'sha': lineage['commit'],
                'tag': lineage['tag']}, target, snapshot_evidence)
            if actual != lineage:
                raise ValueError('Archive snapshot proof mismatch.')
        dest = Path(args.archive)
        with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as staged:
            new_file = Path(staged.name)
            try:
                with artifact.open('rb') as source:
                    shutil.copyfileobj(source, staged)
                staged.flush()
                os.fsync(staged.fileno())
                os.link(new_file, dest)
            finally:
                new_file.unlink(missing_ok=True)
    return {'status': 'passed', **({'upstream': lineage} if lineage else {}), 'commit': target, 'version': declared}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo', default=ROOT, type=Path)
    parser.add_argument('--ref', default='HEAD')
    parser.add_argument('--archive', type=Path, required=True, help='New ZIP path; an existing file is never replaced.')
    parser.add_argument('--verify-lineage', action='store_true',
                        help='Require the commit to contain the latest public stable release of the original (needs network access).')
    args = parser.parse_args()
    try:
        report = run(args)
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        report = {'status': 'blocked', 'error': str(exc)}
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report['status'] == 'passed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
