"""Verify a first-party checkout, its exact exported tree and the separate local test boundary."""
import hashlib
import os
from pathlib import Path
import re

import fork_release_policy as policy


def committed_files(host, root, head):
    # Compare raw bytes to each committed object. An archive includes local presentation rules.
    tree = host.command(['git', '--no-replace-objects', 'ls-tree', '-rz', '--full-tree', head],
                        cwd=root, stage='canonical-tree', raw=True)
    files = {}
    for row in tree.rstrip(b'\0').split(b'\0'):
        meta, name = row.split(b'\t', 1)
        mode, kind, oid = meta.split()
        name = name.decode()
        path = root / name
        if (kind != b'blob' or mode not in (b'100644', b'100755') or name in files
                or path.resolve() != path or not path.is_relative_to(root) or not path.is_file()):
            raise policy.PolicyError('unsafe-source')
        data = path.read_bytes()
        identity = hashlib.sha1(b'blob %d\0' % len(data) + data, usedforsecurity=False).hexdigest().encode()
        if oid != identity:
            raise policy.PolicyError('canonical-blob-mismatch')
        files[name] = hashlib.sha256(data).hexdigest()
    return files


def verify(host, inventory, checkout, revision, workspace):
    root = Path(checkout).absolute()
    market = Path(inventory['marketplace_root'])
    canonical = policy.organization_identity(policy.CANONICAL_AUTHORITY)
    if (root.resolve() != root or inventory['source_type'] != 'local' or inventory.get('shared')
            or inventory['package_source'] != {'source':'local','path':'./'}
            or inventory['registered_source'] != str(market) or market.resolve() != market
            or inventory.get('release_provenance') or (market.parent/'recovery.json').exists()
            or (market/policy.SNAPSHOT_MARKER).exists() or (root/policy.SNAPSHOT_MARKER).exists()):
        raise policy.PolicyError('canonical-source-unverified')
    for origin in (inventory.get('authority'),host.authority_url):
        if origin and policy.organization_identity(origin) != canonical:
            raise policy.PolicyError('source-authority-mismatch')

    def git(*args):
        return host.git('--no-replace-objects', *args, cwd=root, stage='canonical-checkout')

    if (git('rev-parse','--show-toplevel') != str(root)
            or policy.organization_identity(git('remote','get-url','origin')) != canonical
            or git('status','--porcelain','--untracked-files=all')):
        raise policy.PolicyError('canonical-checkout-unverified')
    head = git('rev-parse','--verify','HEAD^{commit}')
    refs = host.git('ls-remote', policy.CANONICAL_AUTHORITY, 'refs/tags/*','refs/heads/main',
                    stage='git-release-tags')
    release = policy.latest_stable(refs)
    version = inventory['version']
    mode = 'canonical-release'
    if revision:
        mode = 'canonical-review'
        isolation = root / '.figma-flow'
        home = Path(os.environ.get('CODEX_HOME','')).resolve()
        target = Path(workspace).absolute() if workspace else None
        main = re.findall(r'^([a-f0-9]{40})\s+refs/heads/main$', refs, re.M)
        if (not re.fullmatch('[a-f0-9]{40}', revision) or revision != head or len(main) != 1
                or not target or target.resolve() != target or not target.is_relative_to(isolation)
                or not home.is_relative_to(isolation) or not market.is_relative_to(isolation)
                or not host.installed_root.resolve().is_relative_to(home)
                or tuple(map(int,version.split('.'))) < tuple(map(int,release['version'].split('.')))):
            raise policy.PolicyError('canonical-review-scope-mismatch')
        git('merge-base','--is-ancestor',main[0],head)
    elif head != release['sha'] or version != release['version']:
        raise policy.PolicyError('canonical-release-mismatch')
    proof = policy.proof(root, release, head)
    proof['provenanceMode'] = mode
    files = committed_files(host, root, head)
    if (git('rev-parse','HEAD') != head or inventory['catalog_entry']['name'] != host.name
            or '.figma-flow-source.json' in files or policy.SNAPSHOT_MARKER in files):
        raise policy.PolicyError('canonical-checkout-changed')
    return dict(version=version, authority=policy.CANONICAL_AUTHORITY, sha=head, canonical=proof,
                bytes=files, marketplace_entry=inventory['catalog_entry'])
