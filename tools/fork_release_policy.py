#!/usr/bin/env python3
"""Verify a Figma Flow fork release against the canonical stable tag."""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tarfile
import tempfile
from urllib.parse import urlsplit

APPROVAL_BYTES = 4096
SNAPSHOT_MARKER = '.figma-flow-provenance'


_SNAPSHOT_VERIFIER_CACHE = None


def snapshot_verifier():
    # v1.7.0 CI copies only this file and runs it with Python isolated mode.
    global _SNAPSHOT_VERIFIER_CACHE
    helper = Path(__file__).with_name('snapshot_provenance.py')
    try:
        info = helper.stat()
    except OSError:
        _SNAPSHOT_VERIFIER_CACHE = None
        raise PolicyError('snapshot-verifier-unavailable') from None
    if not stat.S_ISREG(info.st_mode):
        _SNAPSHOT_VERIFIER_CACHE = None
        raise PolicyError('snapshot-verifier-unavailable')
    key = (str(helper), info.st_mtime_ns, info.st_size)
    if _SNAPSHOT_VERIFIER_CACHE is not None and _SNAPSHOT_VERIFIER_CACHE[0] == key:
        return _SNAPSHOT_VERIFIER_CACHE[1]
    spec = importlib.util.spec_from_file_location('snapshot_provenance', helper)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    _SNAPSHOT_VERIFIER_CACHE = (key, module)
    return module


CANONICAL_SLUG = 'jonsoku-dev/figma-flow'
CANONICAL_AUTHORITY = 'https://github.com/' + CANONICAL_SLUG + '.git'
TAG = re.compile(r'([a-f0-9]{40}|[a-f0-9]{64})\trefs/tags/(v?([0-9]+)\.([0-9]+)\.([0-9]+))(\^\{\})?', re.ASCII)


class PolicyError(ValueError):
    pass


def latest_stable(refs):
    objects = {}
    commits = {}
    versions = {}
    for raw in refs.split('\n'):
        line = raw[:-1] if raw.endswith('\r') else raw
        match = TAG.fullmatch(line)
        if match:
            name = match[2]
            target = commits if match[6] else objects
            if target.setdefault(name, match[1]) != match[1]:
                raise PolicyError('ambiguous-release-tags')
            versions[name] = tuple(int(match[i]) for i in (3, 4, 5))
    if not objects:
        raise PolicyError('no-stable-release')
    version = max(versions[tag] for tag in objects)
    names = sorted(tag for tag in objects if versions[tag] == version)
    if len({commits.get(tag, objects[tag]) for tag in names}) != 1:
        raise PolicyError('ambiguous-release-tags')
    tag = names[-1]
    return {'version':'.'.join(map(str, version)), 'tag':tag, 'sha':commits.get(tag, objects[tag]),
            'tag_object':objects[tag]}


def git(repo, *args, reason):
    try:
        result = subprocess.run(['git','--no-replace-objects','-C',str(repo),*args],
                                stdin=subprocess.DEVNULL, capture_output=True, timeout=120, check=True)
        return result.stdout.decode().rstrip('\r\n')
    except (OSError, subprocess.SubprocessError, UnicodeError):
        raise PolicyError(reason) from None


def read_git_blobs(repo, specs, *, reason):
    if not specs or any('\n' in spec or '\r' in spec for spec in specs):
        raise PolicyError(reason)
    try:
        raw = subprocess.run(
            ['git', '--no-replace-objects', '-C', str(repo), 'cat-file', '--batch'],
            input=('\n'.join(specs) + '\n').encode(),
            capture_output=True, timeout=120, check=True,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        raise PolicyError(reason) from None
    blobs, pos = [], 0
    for _ in specs:
        nl = raw.find(b'\n', pos)
        if nl == -1:
            raise PolicyError(reason)
        try:
            parts = raw[pos:nl].decode('ascii', errors='strict').split(' ')
        except UnicodeDecodeError:
            raise PolicyError(reason) from None
        if len(parts) != 3 or parts[1] != 'blob':
            raise PolicyError(reason)
        try:
            size = int(parts[2])
        except ValueError:
            raise PolicyError(reason) from None
        start = nl + 1
        end = start + size
        if size < 0 or end >= len(raw) or raw[end:end + 1] != b'\n':
            raise PolicyError(reason)
        blobs.append(raw[start:end])
        pos = end + 1
    if pos != len(raw):
        raise PolicyError(reason)
    return blobs


def validate_manifest_pair(raw_manifests):
    if len(raw_manifests) != 2:
        raise PolicyError('release-manifest-unverified')
    manifests = []
    for raw in raw_manifests:
        try:
            data = raw.decode() if isinstance(raw, bytes) else raw
            item = json.loads(data)
            name, version = item['name'], item['version']
        except (UnicodeError, TypeError, KeyError, ValueError):
            raise PolicyError('release-manifest-unverified') from None
        if not isinstance(name, str) or not name or not isinstance(version, str) or not re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+', version):
            raise PolicyError('release-manifest-unverified')
        manifests.append((name, version))
    if manifests[0] != manifests[1]:
        raise PolicyError('release-manifest-mismatch')
    return manifests[0][1]


def manifest_version(repo, commit, package_path):
    path = Path(package_path)
    if path.is_absolute() or '..' in path.parts:
        raise PolicyError('invalid-package-path')
    specs = [commit + ':' + (path / filename).as_posix() for filename in ('plugin.json', '.codex-plugin/plugin.json')]
    return validate_manifest_pair(read_git_blobs(repo, specs, reason='release-manifest-unverified'))


def canonical_tag(repo, version):
    refs = git(repo,'ls-remote','--tags',CANONICAL_AUTHORITY,reason='canonical-release-unavailable')
    release = latest_stable(refs)
    if release['version'] != version:
        raise PolicyError('upstream-version-mismatch')
    return release


def upstream_release(repo, version):
    release = canonical_tag(repo, version)
    git(repo,'fetch','--no-tags','--depth=1',CANONICAL_AUTHORITY,'refs/tags/'+release['tag'],
        reason='canonical-release-unavailable')
    check_fetch(repo, release)
    if manifest_version(repo,release['sha'],'.') != version:
        raise PolicyError('upstream-manifest-mismatch')
    return release


def check_fetch(repo, release):
    objects = git(repo,'rev-parse','FETCH_HEAD','FETCH_HEAD^{commit}',reason='release-changed-during-check')
    if objects.splitlines() != [release['tag_object'],release['sha']]:
        raise PolicyError('release-changed-during-check')


def proof(repo, release, candidate_commit):
    if release['sha'] != candidate_commit:
        git(repo,'merge-base','--is-ancestor',release['sha'],candidate_commit,reason='upstream-ancestry-unverified')
    return {'status':'aligned','authority':CANONICAL_AUTHORITY,'version':release['version'],
            'tag':release['tag'],'commit':release['sha'],'candidate_commit':candidate_commit}


def snapshot_marker(repo, commit, package_path):
    marker = (Path(package_path) / SNAPSHOT_MARKER).as_posix()
    return bool(git(repo, 'ls-tree', commit, '--', ':(literal)' + marker, reason='snapshot-marker-unverified'))


def organization_identity(url):
    scp = re.fullmatch(r'git@([A-Za-z0-9.-]+):([A-Za-z0-9._/-]+)', url)
    if scp:
        url = f'ssh://git@{scp[1]}/{scp[2]}'
    parsed = urlsplit(url)
    path = parsed.path.rstrip('/').removesuffix('.git')
    if (parsed.scheme not in ('https', 'ssh') or not parsed.hostname or parsed.password
            or parsed.username not in ((None, 'git') if parsed.scheme == 'ssh' else (None,))
            or parsed.query or parsed.fragment or not re.fullmatch(r'(?:/[A-Za-z0-9_.-]+)+', path)
            or any(part in ('.', '..') for part in path.split('/'))):
        raise PolicyError('snapshot-organization-unverified')
    if parsed.hostname == 'github.com' and parsed.port in (None, 22 if parsed.scheme == 'ssh' else 443):
        return 'https://github.com' + path.lower()
    return parsed.scheme + '://' + parsed.netloc.lower() + path


def organization_authority(repo):
    if os.environ.get('GITHUB_ACTIONS') == 'true':
        slug = os.environ.get('GITHUB_REPOSITORY', '')
        if not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', slug):
            raise PolicyError('snapshot-organization-unverified')
        server = os.environ.get('GITHUB_SERVER_URL', 'https://github.com').rstrip('/')
        parsed = urlsplit(server)
        if parsed.scheme != 'https' or parsed.path:
            raise PolicyError('snapshot-organization-unverified')
        return server + '/' + slug
    return git(repo, 'config', '--get', 'remote.origin.url', reason='snapshot-organization-unverified')


def approval_evidence(repo, upstream, authority):
    identity = organization_identity(authority)
    ref = 'refs/tags/figma-flow-approvals/v' + upstream['version']
    reason = 'snapshot-approval-unverified'
    refs = git(repo, 'ls-remote', '--tags', authority, ref, ref + '^{}', reason=reason)
    entries = {}
    for line in refs.splitlines():
        parts = line.split()
        if (len(parts) != 2 or parts[1] not in (ref, ref + '^{}') or parts[1] in entries
                or not re.fullmatch(r'[0-9a-f]{40}|[0-9a-f]{64}', parts[0])):
            raise PolicyError(reason)
        entries[parts[1]] = parts[0]
    if ref not in entries:
        raise PolicyError(reason)
    commit = entries.get(ref + '^{}', entries[ref])
    git(repo, 'fetch', '--no-tags', '--depth=1', f'--filter=blob:limit={APPROVAL_BYTES + 1}', authority, ref, reason=reason)
    check_fetch(repo, {'tag_object':entries[ref], 'sha':commit})
    entry = git(repo, 'ls-tree', '-l', commit, '--', 'snapshot.json', reason=reason)
    match = re.fullmatch(r'100644 blob ([0-9a-f]{40}|[0-9a-f]{64}) +(\d+)\tsnapshot\.json', entry)
    if not match or not 0 < int(match[2]) <= APPROVAL_BYTES:
        raise PolicyError(reason)
    try:
        receipt = subprocess.run(['git', '--no-replace-objects', '-C', str(repo), 'cat-file', 'blob', match[1]],
                                 capture_output=True, timeout=120, check=True).stdout
        manifest = snapshot_verifier().official_manifest(upstream['version'], upstream['sha'])
    except (OSError, subprocess.SubprocessError):
        raise PolicyError(reason) from None
    except ValueError as error:
        raise PolicyError(str(error)) from None
    return {'canonical_manifest':manifest, 'organization_approval':receipt, 'identity':identity,
            'approvalRef':ref, 'approvalCommit':commit}


def snapshot_proof(root, upstream, commit, evidence, **options):
    try:
        result = snapshot_verifier().verify_candidate(root, upstream['version'], upstream['sha'],
                                                      evidence['identity'], canonical_manifest=evidence['canonical_manifest'],
                                                      organization_approval=evidence['organization_approval'], **options)
    except ValueError as error:
        raise PolicyError(str(error)) from None
    return {**result, 'approvalRef':evidence['approvalRef'], 'approvalCommit':evidence['approvalCommit'],
            'status':'aligned', 'authority':CANONICAL_AUTHORITY, 'tag':upstream['tag'],
            'commit':upstream['sha'], 'candidate_commit':commit}


def archived_snapshot(repo, commit, package_path, version, evidence):
    with tempfile.TemporaryDirectory(prefix='figma-flow-snapshot-') as tmp:
        upstream = canonical_tag(tmp, version)
        git(tmp, 'init', '--bare', '.', reason='lineage-check-unavailable')
        archive = Path(tmp) / 'candidate.tar'
        git(repo, '--literal-pathspecs', 'archive', '--output=' + str(archive), commit, '--', package_path,
            reason='snapshot-archive-unverified')
        tree = Path(tmp) / 'tree'
        with tarfile.open(archive) as stream:
            for entry in stream.getmembers():
                if not (entry.isfile() or entry.isdir()):
                    raise PolicyError('snapshot-archive-unverified')
            stream.extractall(tree, filter='data')
        evidence.update(approval_evidence(tmp, upstream, organization_authority(repo)))
        return snapshot_proof(tree / package_path, upstream, commit, evidence)


def verify_tagged(repo, candidate):
    check_fetch(repo,candidate)
    if snapshot_marker(repo, candidate['sha'], candidate.get('package_path', '.')):
        upstream = canonical_tag(repo, candidate['version'])
        options = {'source_receipt':candidate['source_receipt']} if 'source_receipt' in candidate else {}
        evidence = approval_evidence(repo, upstream, candidate['authority'])
        candidate['snapshot_evidence'] = evidence
        return snapshot_proof(candidate['path'], upstream, candidate['sha'], evidence, **options)
    upstream = upstream_release(repo,candidate['version'])
    if upstream['sha'] == candidate['sha']:
        return proof(repo,upstream,candidate['sha'])
    # Most customized tags need only their recent parents. Deeper forks need complete ancestry.
    for depth in ('--deepen=32', '--unshallow'):
        git(repo,'fetch','--no-tags',depth,'--filter=tree:0',candidate['authority'],
            'refs/tags/'+candidate['tag'],reason='upstream-ancestry-unverified')
        check_fetch(repo,candidate)
        try:
            return proof(repo,upstream,candidate['sha'])
        except PolicyError:
            if depth == '--unshallow' or git(repo,'rev-parse','--is-shallow-repository',
                                             reason='upstream-ancestry-unverified') != 'true':
                raise


def verify_checkout(checkout, ref='HEAD', package_path='.', *, snapshot_evidence=None,
                    verified_commit=None, verified_manifests=None, verified_has_marker=None):
    checkout = Path(checkout).resolve()
    is_verified_sha = (verified_commit is not None and ref == verified_commit
                       and bool(re.fullmatch(r'[0-9a-f]{40}|[0-9a-f]{64}', ref)))
    commit = verified_commit if is_verified_sha else git(
        checkout, 'rev-parse', '--verify', '--end-of-options', ref + '^{commit}', reason='candidate-ref-unverified')
    if is_verified_sha and verified_manifests is not None and package_path == '.':
        version = validate_manifest_pair(verified_manifests)
    else:
        version = manifest_version(checkout, commit, package_path)
    if not is_verified_sha:
        name = git(checkout, 'rev-parse', '--symbolic-full-name', '--verify', '--end-of-options', ref,
                   reason='candidate-ref-unverified')
        if name.startswith('refs/tags/') and name.removeprefix('refs/tags/').removeprefix('v') != version:
            raise PolicyError('fork-tag-version-mismatch')
    has_marker = (verified_has_marker if is_verified_sha and verified_has_marker is not None and package_path == '.'
                  else snapshot_marker(checkout, commit, package_path))
    if has_marker:
        return archived_snapshot(checkout, commit, package_path, version,
                                 {} if snapshot_evidence is None else snapshot_evidence)
    with tempfile.TemporaryDirectory(prefix='figma-flow-lineage-') as tmp:
        git(tmp,'init','--bare','.',reason='lineage-check-unavailable')
        upstream = upstream_release(tmp,version)
        if commit != upstream['sha']:
            git(tmp,'fetch','--no-tags',checkout.as_uri(),commit,reason='candidate-history-unavailable')
        return proof(tmp,upstream,commit)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--checkout', default='.')
    parser.add_argument('--package-path', default='.')
    parser.add_argument('--ref', default='HEAD')
    args = parser.parse_args(argv)
    try:
        result = verify_checkout(args.checkout,args.ref,args.package_path)
    except (OSError, ValueError) as error:
        print(json.dumps({'status':'blocked','reason':str(error) if isinstance(error,PolicyError) else 'lineage-check-unavailable'}))
        return 1
    print(json.dumps(result))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
