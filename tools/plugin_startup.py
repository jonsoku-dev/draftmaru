#!/usr/bin/env python3
"""Check each workflow's package and native files; apply only proven safe updates."""
if __name__ == '__main__' and not __package__:
    import sys
    sys.dont_write_bytecode = True  # The check compares the files of the installation, so it adds none, also without -B.
    import host_versions
    host_versions.use_environment()

import argparse
import errno
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import stat
import subprocess
import sys
import tarfile
import tempfile
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]


def parse_options(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('command', choices=['check', 'ensure', 'native', 'require'])
    parser.add_argument('--source', type=Path)
    parser.add_argument('--authority')
    parser.add_argument('--workspace', type=Path)
    parser.add_argument('--figma-access', choices=['forbidden', 'allowed'], default='forbidden')
    parser.add_argument('--pin')
    parser.add_argument('--read-only', action='store_true')
    parser.add_argument('--strict-source', action='store_true',
                        help='Block when the release source cannot be verified instead of reporting it.')
    argv = list(sys.argv[1:] if argv is None else argv)
    separator = argv.index('--') if '--' in argv else len(argv)
    options = parser.parse_args(argv[:separator])
    options.tool = None
    options.tool_args = argv[separator + 2:]
    if separator < len(argv):
        if options.command != 'require' or separator + 1 >= len(argv):
            parser.error('Use require -- tools/TOOL.py [ARGS] to launch product work.')
        target = Path(argv[separator + 1])
        if (target.is_absolute() or '..' in target.parts or not target.parts or
                target.parts[0] not in ('tools', 'examples', 'skills') or
                target.suffix not in ('.py', '.mjs', '.js', '.cjs')):
            parser.error('Choose a bundled tool relative to the installed plugin.')
        root = ROOT.resolve()
        executable = root / target
        if executable.resolve() != executable or not executable.is_file():
            parser.error('Bundled tool is missing or has an unsafe path.')
        options.tool = executable
    return options


SCHEMA = 'draftmaru-startup-v1'


def repair_action(package=None, host=None):
    """How the user puts this package back, in the words of the tool that installed it."""
    if package is None and ROOT.parts[-4:-3] == ('cache',):
        # Codex and Claude Code both install to plugins/cache/MARKETPLACE/NAME/VERSION.
        package = f'{ROOT.parts[-2]}@{ROOT.parts[-3]}'
        host = None if ROOT.is_relative_to(Path(os.environ.get('CODEX_HOME') or Path.home() / '.codex').resolve()) else 'claude'
    if package is None:
        return 'Reinstall the plugin with the tool that installed it, start a new session and rerun require.'
    commands = (f'`claude plugin uninstall {package}` and `claude plugin install {package}`' if host == 'claude'
                else f'`codex plugin add {package}`')
    return f'Reinstall with {commands}, start a new session and rerun require.'


def report_missing_file(kind, error, trace):
    """One message in place of a traceback when this package lost a module or data file it needs to start."""
    if isinstance(error, ModuleNotFoundError):
        path = ROOT / 'tools' / (error.name.replace('.', os.sep) + '.py')
    else:
        path = Path(getattr(error, 'filename', None) or os.sep)
    if not isinstance(error, (ModuleNotFoundError, FileNotFoundError)) or not path.is_relative_to(ROOT) or path.exists():
        return sys.__excepthook__(kind, error, trace)
    print(json.dumps({'schema':SCHEMA, 'status':'blocked', 'reason':'package-file-missing', 'missing':str(path),
                      'action':f'This installation is incomplete: {path} is missing. ' + repair_action()}))


if __name__ == '__main__':
    # Startup imports must not change the package whose bytes are verified below.
    sys.dont_write_bytecode = True
    sys.excepthook = report_missing_file
    cli_options = parse_options()

import fork_release_policy
import figma_workspace as workspace
import local_endpoint
import runtime_limits


CATALOG = '.agents/plugins/marketplace.json'
CATALOG_BYTES = 128 * 1024
_SECRET_URL_RE = re.compile(r'gh[pousr]_|github_pat_|glpat-|\bsk-', re.I)
_SCP_URL_RE = re.compile(r'git@([A-Za-z0-9][A-Za-z0-9.-]*):([A-Za-z0-9._/-]+)')
_HOST_RE = re.compile(r'[A-Za-z0-9][A-Za-z0-9.-]*')
_USER_RE = re.compile(r'[A-Za-z0-9._-]+')
_PKG_NAME_RE = re.compile(r'[a-z0-9][a-z0-9-]{0,127}')
_OPEN_NOFOLLOW_FLAGS = (
    os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0)
)
_CANONICAL_ORG_CACHE = (None, None)


def _canonical_organization():
    global _CANONICAL_ORG_CACHE
    authority_url = fork_release_policy.CANONICAL_AUTHORITY
    if _CANONICAL_ORG_CACHE[0] != authority_url:
        _CANONICAL_ORG_CACHE = (authority_url, fork_release_policy.organization_identity(authority_url))
    return _CANONICAL_ORG_CACHE[1]


_BROKEN_MARKETPLACE_MARKERS = (
    b'marketplace root does not contain a supported manifest',
    b'failed to load configured marketplace',
    b'failed to load marketplace',
)


def _is_broken_marketplace_stderr(stderr):
    lowered = (stderr or b'').lower()
    return any(marker in lowered for marker in _BROKEN_MARKETPLACE_MARKERS)


_AUTH_FAILURE_MARKERS = (
    b'not logged in',
    b'unauthorized',
    b'authentication required',
    b'auth failed',
    b'login required',
    b'forbidden',
)


def _is_auth_failure_stderr(stderr):
    lowered = (stderr or b'').lower()
    return any(marker in lowered for marker in _AUTH_FAILURE_MARKERS)


def _diagnostic_domain(stage, stderr=None):
    if stage in {'git-release-tags', 'git-release-fetch', 'git-catalog-fetch', 'git-catalog-root', 'git-catalog-origin'}:
        return 'release-source', 'release-remote'
    if stage in {'codex-plugin-list', 'codex-marketplace-list'}:
        if _is_broken_marketplace_stderr(stderr):
            return 'marketplace', 'scoped-marketplace'
        return 'codex-host', 'scoped-marketplace'
    return 'codex-host', 'whole-host'


def _build_lineage_summary(result, inventory=None, candidate=None, upstream=None):
    inv = inventory if isinstance(inventory, dict) else {}
    cand = candidate if isinstance(candidate, dict) else {}
    up = upstream if isinstance(upstream, dict) else {}
    native = result.get('native') if isinstance(result.get('native'), dict) else {}
    rt = native.get('runtime') if isinstance(native.get('runtime'), dict) else {}
    codex = result.get('codex') if isinstance(result.get('codex'), dict) else {}
    provenance_mode = up.get('provenanceMode') or (codex.get('upstream') or {}).get('provenanceMode')
    if provenance_mode == 'canonical-review' or cand.get('canonical'):
        target_kind = 'canonical-candidate'
    elif up.get('status') in {'current', 'verified'} or cand.get('tag'):
        target_kind = 'canonical-release'
    elif inv.get('authority'):
        target_kind = 'fork-release'
    else:
        target_kind = 'unverified'
    return {
        'release_target': {
            'kind': target_kind,
            'tag': cand.get('tag') or up.get('tag'),
            'version': cand.get('version') or codex.get('version'),
            'commit': cand.get('sha') or up.get('sha') or up.get('commit'),
        },
        'installed': {
            'version': inv.get('version'),
            'source_type': inv.get('source_type'),
            'marketplace': inv.get('marketplace'),
            'authority': inv.get('authority'),
            'installed_path': inv.get('installedPath'),
        },
        'server': {
            'online': bool(native.get('server_online')) if 'server_online' in native else None,
            'version': native.get('server_version') or rt.get('version') if native.get('server_online') else None,
            'implementation': native.get('server_implementation') or rt.get('implementation') if native.get('server_online') else None,
        },
        'figma_runtime': {
            'loaded_status': native.get('loaded'),
            'loaded_version': rt.get('version'),
            'loaded_generation': rt.get('generation'),
            'expected_generation': native.get('expected_generation') or rt.get('generation'),
        },
    }


class ExceptionStatus(ValueError):
    """A bounded exception code, never raw host command output."""

    def __init__(self, reason, diagnostic=None):
        super().__init__(reason)
        self.diagnostic = diagnostic

    def result(self, **fields):
        result = {'status': 'exception', 'reason': str(self), **fields}
        if self.diagnostic is not None:
            result['diagnostic'] = self.diagnostic
        return result


def authority(value):
    if not isinstance(value, str) or not value or _SECRET_URL_RE.search(value):
        raise ExceptionStatus('unknown-source')
    scp = _SCP_URL_RE.fullmatch(value)
    if scp:
        value = 'ssh://git@' + scp[1] + '/' + scp[2]
    try:
        parsed = urlsplit(value)
        port = parsed.port
    except ValueError:
        raise ExceptionStatus('unknown-source') from None
    if (parsed.scheme not in {'https', 'ssh'} or not parsed.hostname or
            not _HOST_RE.fullmatch(parsed.hostname) or
            parsed.password or parsed.query or parsed.fragment or
            (parsed.scheme == 'https' and parsed.username) or
            (parsed.username and not _USER_RE.fullmatch(parsed.username)) or
            (port is not None and port not in runtime_limits.TCP_PORTS) or
            not parsed.path.startswith('/') or '..' in parsed.path.split('/')):
        raise ExceptionStatus('unknown-source')
    host = parsed.hostname.lower() + (':' + str(port) if port is not None else '')
    user = parsed.username + '@' if parsed.username else ''
    return parsed.scheme + '://' + user + host + parsed.path.rstrip('/').removesuffix('.git')


def package_identity(root):
    root = Path(root)
    a = workspace.read(root / 'plugin.json', limit=128 * 1024)
    b = workspace.read(root / '.codex-plugin/plugin.json', limit=128 * 1024)
    if not isinstance(a, dict) or not isinstance(b, dict):
        raise ExceptionStatus('package-identity-mismatch')
    if (not isinstance(a.get('name'), str) or not _PKG_NAME_RE.fullmatch(a['name']) or
            b.get('name') != a['name'] or a.get('version') != b.get('version') or
            not local_endpoint.PACKAGE_VERSION_RE.fullmatch(str(a.get('version')))):
        raise ExceptionStatus('package-identity-mismatch')
    return a['name'], a['version']


NAME = package_identity(ROOT)[0]


def package(root, expected_name=NAME):
    name, version = package_identity(root)
    if name != expected_name:
        raise ExceptionStatus('package-identity-mismatch')
    return version


# Codex writes this file next to the plugin when it upgrades a Git marketplace, and copies it into the install.
HOST_RECORD = '.codex-marketplace-install.json'


def source_bytes(root):
    root = Path(root)
    if not root.is_dir():
        return {}
    result = {}
    max_bytes = workspace.MAX_BYTES
    sep = os.sep

    def walk(directory, prefix):
        with os.scandir(directory) as listing:
            entries = sorted(listing, key=lambda entry: entry.name)
        for entry in entries:
            name = entry.name
            if name == '.git' or not prefix and name == HOST_RECORD:
                continue
            if entry.is_symlink():
                raise ExceptionStatus('unsafe-source')
            rel = f'{prefix}{sep}{name}' if prefix else name
            if entry.is_dir(follow_symlinks=False):
                walk(entry.path, rel)
            elif entry.is_file(follow_symlinks=False):
                try:
                    fd = os.open(entry.path, _OPEN_NOFOLLOW_FLAGS)
                except OSError as error:
                    if error.errno == errno.ELOOP:
                        raise ExceptionStatus('unsafe-source') from None
                    raise
                with os.fdopen(fd, 'rb') as stream:
                    st = os.fstat(stream.fileno())
                    if not stat.S_ISREG(st.st_mode) or st.st_size > max_bytes:
                        raise ValueError('Expected a bounded regular file without symlinks')
                    result[rel] = hashlib.file_digest(stream, 'sha256').hexdigest()

    walk(os.fspath(root), '')
    return result


def source_names(root):
    """Relative file names of a package, without Git data and generated bytecode."""
    root = Path(root)
    names = set()
    for directory, folders, files in os.walk(root):
        folders[:] = [name for name in folders if name not in ('.git', '__pycache__')]
        names.update((Path(directory) / name).relative_to(root).as_posix() for name in files if name != '.git')
    return names - {HOST_RECORD}


def install_difference(actual, expected):
    extra = actual.keys() - expected.keys()
    generated = {name for name in extra if '__pycache__' in Path(name).parts and name.endswith('.pyc')}
    if generated and extra == generated and all(actual.get(k) == digest for k, digest in expected.items()):
        return {'stage':'installed-bytes', 'kind':'generated-bytecode', 'count':len(generated),
                'action':'Python wrote cache files into the installed plugin. Delete its __pycache__ folders, then run this again. Always run Python with -B.'}
    return {'stage':'installed-bytes', 'kind':'package-difference',
            'action':'Verify shipped files and reinstall from the verified release source.'}


from startup_host_adapter import HostAdapter as _BaseHostAdapter


class _FacadeProxy:
    def __init__(self, namespace):
        self._ns = namespace

    def __getattr__(self, name):
        return self._ns[name]


class HostAdapter(_BaseHostAdapter):
    def _facade(self):
        return _FacadeProxy(globals())


def source_unverifiable(error):
    """True when the release source could not be checked at all, as opposed to checked and found wrong."""
    diagnostic = error.diagnostic or {}
    if diagnostic.get('update_required'):
        return False
    stage, kind = diagnostic.get('stage', ''), diagnostic.get('kind')
    reachable = kind in {'command-failed', 'command-timeout'} and stage in {'git-release-tags', 'git-release-fetch', 'git-catalog-fetch'}
    return (str(error) in {'unknown-source', 'canonical-release-unavailable', 'no-stable-release', 'installed-by-other-host'} or
            (str(error) == 'offline-auth-or-host-unavailable' and (reachable or (kind == 'executable-missing' and stage.startswith('git-')))))


def canonical_source(url):
    """True only for the original repository; forks, mirrors and private hosts answer for their own releases."""
    try:
        return fork_release_policy.organization_identity(url) == _canonical_organization()
    except fork_release_policy.PolicyError:
        return False


# Mistakes in the caller's own --authority or --source; every other release-source finding is the distributor's choice.
_CALLER_ERRORS = {'source-authority-mismatch', 'dirty-development-source'}


def other_distributor(inventory):
    """True for a fork, copy or catalog that is not the original's: its releases inform, they never block or replace it.
    A snapshot marker opts back in to the strict checks."""
    entry = inventory.get('package_source')
    split = isinstance(entry, dict) and entry.get('source') in ('url', 'git-subdir')
    return ((split or not canonical_source(inventory.get('authority') or '')) and
            not os.path.lexists(Path(inventory['installedPath']) / fork_release_policy.SNAPSHOT_MARKER))


def distributor_notice(inventory, reason, **fields):
    ref = inventory.get('user_ref')
    if ref:
        market = inventory['marketplace']
        action = (f'You registered this marketplace at --ref {ref}, so the package stays there and was not updated. To update, run '
                  f'`codex plugin marketplace remove {market}`, add the marketplace again without --ref or with a newer one, '
                  f'and run `codex plugin add {NAME}@{market}`.')
        return {'status':'source-unverified', 'version':inventory['version'], 'pinned_ref':ref,
                'reason':'marketplace-ref-pin' if reason == 'distributor-version' else reason, **fields, 'action':action}
    return {'status':'source-unverified', 'version':inventory['version'], 'reason':reason, **fields,
            'action':'This package follows its own marketplace, so it runs as installed and was not updated. Update it '
                     'through that marketplace, or rerun with --strict-source to require its latest verified release.'}


def ensure(adapter, *, apply=True, figma_access='forbidden', workspace_path=None, source=None, pin=None, strict=False,
           strict_source=False):
    result = {'schema':SCHEMA, 'mode':'ensure' if apply else 'check', 'codex':{},
              'native':{'status':'exception', 'reason':'figma-access-forbidden' if figma_access == 'forbidden' else 'workspace-unspecified'}}
    if figma_access == 'allowed' and workspace_path is None:
        result['guidance'] = 'Pass --workspace <PATH> to verify the registered workspace and loaded Figma runtime.'
    inventory = None
    candidate = None
    upstream = None
    if figma_access not in {'forbidden', 'allowed'}:
        raise ValueError('Explicit Figma access policy required')
    try:
        inventory = adapter.inventory()
        if strict:
            if inventory.get('enabled') is not True:
                raise ExceptionStatus('installed-plugin-not-enabled')
            adapter.verify_installed_path(inventory)
        if pin or inventory.get('pin'):
            raise ExceptionStatus('explicit-version-pin')
        if inventory.get('shared') and apply and not strict and (strict_source or not other_distributor(inventory)):
            raise ExceptionStatus('shared-marketplace')
        if figma_access == 'allowed' and workspace_path is not None and not strict:
            try:
                native_check = adapter.native(workspace_path, False)
                if isinstance(native_check, dict) and native_check.get('status') == 'exception':
                    raise ExceptionStatus('native-ownership-or-inputs-unverified')
            except ExceptionStatus as error:
                raise ExceptionStatus('native-ownership-or-inputs-unverified', error.diagnostic) from None
            except (OSError, ValueError, KeyError, TypeError):
                raise ExceptionStatus('native-ownership-or-inputs-unverified') from None
        checkout = os.environ.get('DRAFTMARU_CANONICAL_CHECKOUT')
        revision = os.environ.get('DRAFTMARU_REVIEW_REVISION')
        verified_error = None
        distributor = False
        if checkout or revision:
            import canonical_candidate
            if not checkout or not strict or source is not None or (revision and figma_access != 'allowed'):
                raise ExceptionStatus('canonical-checkout-scope-required')
            try:
                candidate = canonical_candidate.verify(adapter,inventory,checkout,revision,workspace_path)
            except fork_release_policy.PolicyError as error:
                raise ExceptionStatus(str(error)) from None
            upstream = candidate['canonical']
            if revision:
                try:
                    home = workspace.private_dir(Path(os.environ['CODEX_HOME']))
                    approval = workspace.read(home/'draftmaru-review.json', private=True, limit=4096)
                    file_hash = approval['file_sha256']
                    if (not re.fullmatch('[a-f0-9]{64}', file_hash)
                            or approval != dict(checkout=checkout, revision=revision, file_sha256=file_hash,
                                                workspace=str(Path(workspace_path).absolute()))
                            or (adapter.file_key is not None and workspace.digest(adapter.file_key.encode()) != file_hash)):
                        raise ValueError()
                except (KeyError, TypeError, ValueError, OSError):
                    raise ExceptionStatus('review-approval-required') from None
                adapter.review_file = file_hash
                upstream = {**upstream, 'status':'review-only'}
        else:
            distributor = not strict_source and (other_distributor(inventory) or bool(inventory.get('user_ref')))
            try:
                candidate = adapter.candidate(source, inventory)
            except (OSError, ValueError, KeyError, TypeError, AttributeError, tarfile.TarError) as error:
                known = isinstance(error, ExceptionStatus)
                diagnostic = {'diagnostic':error.diagnostic} if known and error.diagnostic else {}
                if not strict_source and known and source_unverifiable(error):
                    # A ZIP copy, a private network or a host without git cannot reach the release source.
                    # A missing file can still be found from the copy in its own marketplace.
                    if not (str(error) == 'offline-auth-or-host-unavailable' and isinstance(inventory.get('package_source'), dict)
                            and inventory['package_source'].get('source') in ('url', 'git-subdir')):
                        adapter.verify_own_copy(inventory)
                    result['codex'] = {'status':'source-unverified', 'version':inventory['version'], 'reason':str(error), **diagnostic,
                                       'action':'This install runs without release verification. ' + (
                                           'Update it with the tool that installed it.' if inventory.get('host') else
                                           'Rerun with --strict-source where its Git source and release tags are reachable to verify it.')}
                elif (str(error) not in _CALLER_ERRORS and not str(error).startswith('snapshot-') and
                      # A clone of the original with its own name or version has no release there to compare with.
                      (distributor or not strict_source and inventory.get('source_type') == 'local' and
                       str(error) in ('release-marketplace-mismatch', 'installed-newer-than-release') and adapter.local_changes(inventory, {}))):
                    adapter.verify_own_copy(inventory)
                    result['codex'] = distributor_notice(inventory, str(error) if known else 'release-unreadable', **diagnostic)
                else:
                    raise
            else:
                distributor = distributor and not candidate.get('snapshot_marked')
                if candidate.get('snapshot_marked') or ((strict or apply) and (
                        strict_source or canonical_source(candidate['authority']))):
                    try:
                        upstream = adapter.verify_upstream(candidate)
                    except ExceptionStatus as error:
                        if strict_source or not source_unverifiable(error):
                            raise
                        verified_error = error
                        upstream = None
                else:
                    # Canonical lineage binds the original repository; a fork opts in with --strict-source or a snapshot marker.
                    upstream = {'status':'not-required', 'authority':candidate['authority']}
        if candidate is not None:
            same_version = candidate['version'] == inventory['version']
            installed_bytes = source_bytes(inventory['installedPath']) if same_version else None

            def local_clone_changes_result(candidate_data):
                changes = (
                    adapter.local_changes(inventory, candidate_data)
                    if (inventory.get('source_type') == 'local' and canonical_source(candidate_data['authority'])
                        and not candidate_data.get('canonical'))
                    else None
                )
                if not changes:
                    return None
                diagnostic = {'stage':'local-clone', 'kind':changes[0], 'action':
                    'The local clone of the original has its own changes, so it was not updated automatically. '
                    'To update, commit or set aside your changes and move the clone to the latest release tag. '
                    'To keep your patches, point origin at your own repository.'}
                if strict_source:
                    raise ExceptionStatus('local-changes', diagnostic)
                return {'status':'source-unverified', 'version':inventory['version'], 'reason':'local-changes',
                        'diagnostic':diagnostic, 'action':diagnostic['action']}

            if same_version and installed_bytes == candidate['bytes']:
                if candidate.get('snapshot_proof'):
                    adapter.verify_snapshot_install(inventory['installedPath'], candidate)
                local_override = None
                if strict:
                    try:
                        adapter.verify_registered_target(candidate, inventory)
                    except ExceptionStatus as error:
                        if distributor:
                            adapter.verify_own_copy(inventory)
                            local_override = distributor_notice(inventory, str(error), latest_tag=candidate.get('tag'))
                        elif str(error) == 'registered-marketplace-target-stale':
                            local_override = local_clone_changes_result(candidate)
                        if local_override is None:
                            raise
                if local_override is not None:
                    result['codex'] = local_override
                elif verified_error is not None:
                    result['codex'] = {'status':'source-unverified', 'version':inventory['version'], 'reason':str(verified_error),
                                       **({'diagnostic':verified_error.diagnostic} if verified_error.diagnostic else {}),
                                       'action':'This install runs without release verification. Rerun with --strict-source '
                                                'where its Git source and release tags are reachable to verify it.'}
                else:
                    result['codex'] = {'status':'current', 'version':inventory['version'], 'authority':candidate['authority']}
                    if strict:
                        result['codex']['marketplace_target'] = 'current'
            elif distributor:
                adapter.verify_own_copy(inventory)
                result['codex'] = distributor_notice(inventory, 'distributor-version', latest_tag=candidate.get('tag'))
            elif verified_error is not None:
                raise verified_error
            elif (local_override := local_clone_changes_result(candidate)) is not None:
                result['codex'] = local_override
            elif candidate.get('canonical'):
                raise ExceptionStatus('installed-bytes-unverified',install_difference(installed_bytes,candidate['bytes']))
            elif candidate.get('split_catalog') and same_version:
                raise ExceptionStatus('installed-bytes-unverified', install_difference(installed_bytes, candidate['bytes']))
            elif strict and not apply and getattr(adapter, 'recovery_scope', None) is not None:
                # The operation that this read settles holds back the update, so the read runs on the installed version.
                result['codex'] = {'status':'current', 'version':inventory['version']}
            elif not candidate.get('split_catalog') and inventory.get('shared') and (not apply or inventory.get('source_type') != 'git'):
                raise ExceptionStatus('shared-marketplace', {'action':'Update this plugin through its registered organization marketplace and rerun require.'})
            elif not apply:
                result['codex'] = {'status':'update-available', 'version':candidate['version']}
                if same_version:
                    result['codex']['diagnostic'] = install_difference(installed_bytes, candidate['bytes'])
            else:
                if strict:
                    idle = adapter.native(workspace_path, False, scoped=False)
                    if isinstance(idle, dict) and idle.get('status') == 'exception':
                        raise ExceptionStatus('native-ownership-or-inputs-unverified')
                if candidate.get('split_catalog'):
                    upgrade = adapter.upgrade_catalog_plugin
                else:
                    upgrade = adapter.upgrade_shared if inventory.get('shared') else adapter.upgrade
                result['codex'] = upgrade(candidate, inventory)
            if (strict or apply) and upstream is not None:
                result['codex']['upstream'] = upstream
    except ExceptionStatus as error:
        result['codex'] = error.result()
        if getattr(adapter, 'recovery', None):
            result['codex']['recovery'] = adapter.recovery
    except (OSError, ValueError, KeyError, TypeError, AttributeError, tarfile.TarError) as error:
        result['codex'] = {'status':'exception', 'reason':'package-check-unverified'}
        # shutil.copytree reports only the text of each error, so compare the text.
        if isinstance(error, OSError) and any(os.strerror(code) in str(error) for code in (errno.ENOSPC, errno.EDQUOT)):
            result['codex'] = ExceptionStatus('disk-full', {'stage':'package-update', 'kind':'disk-full', 'action':
                'The disk is full, so the plugin was not updated. Free some space, then start a new session.'}).result()
    cleanup = getattr(adapter, 'discard', None)
    if callable(cleanup):
        try:
            cleanup()
        except OSError:
            pass
    # Forbidden access exits before native adapters, probes, locks or filesystem writes.
    if figma_access == 'allowed' and result['codex'].get('status') not in {'current', 'updated', 'source-unverified'}:
        result['native'] = {'status':'exception', 'reason':'package-update-unverified', 'loaded':'unverified'}
    elif figma_access == 'allowed' and workspace_path is not None:
        try:
            verify_first = strict and result['codex']['status'] in {'current', 'source-unverified'}
            result['native'] = adapter.native(workspace_path, apply and not verify_first)
            if verify_first and apply and result['native'].get('status') == 'update-available':
                result['native'] = adapter.native(workspace_path, True)
        except ExceptionStatus as error:
            result['native'] = error.result(loaded='unverified')
        except (OSError, ValueError, KeyError, TypeError):
            result['native'] = {'status':'exception', 'reason':'native-inputs-or-ownership-unverified', 'loaded':'unverified'}
    result['lineage_summary'] = _build_lineage_summary(result, inventory, candidate, upstream)
    return result


def require(adapter, **options):
    if options.get('workspace_path') is None or options.get('figma_access') != 'allowed':
        options['apply'] = False
    result = ensure(adapter, strict=True, **options)
    if result['codex'].get('status') == 'updated':
        return {**result, 'mode':'require', 'status':'blocked', 'reason':'restart-updated-package',
                'action':'Start a new Codex session from the returned installedPath, then rerun require.'}
    native = result['native']
    runtime = native.get('runtime')
    ready = (result['codex'].get('status') in {'current', 'source-unverified'} and
             native.get('status') == 'files-current' and native.get('loaded') == 'current-self-reported' and
             native.get('server_online') is True and isinstance(runtime, dict) and
             runtime.get('version') == result['codex']['version'] and
             local_endpoint.SHA256_RE.fullmatch(str(runtime.get('implementation'))) and
             local_endpoint.OP_ID_RE.fullmatch(str(runtime.get('generation'))))
    review = result['codex'].get('upstream', {}).get('provenanceMode') == 'canonical-review'
    admitted = 'review-ready' if review else 'ready'
    if result['codex'].get('status') == 'source-unverified':
        admitted = 'ready-unverified-source'
    return {**result, 'mode':'require', 'status':admitted if ready else 'blocked'}


def require_current(workspace_path, *, apply=False, recovery_scope=None, file_key=None):
    if apply and recovery_scope is not None:
        raise ValueError('A recovery read cannot update packages or native files')
    adapter = HostAdapter()
    adapter.recovery_scope = recovery_scope
    adapter.file_key = file_key
    return require(adapter, apply=apply, figma_access='allowed', workspace_path=workspace_path)


def run_command(args):
    if args.command == 'native':
        if args.figma_access != 'allowed' or args.workspace is None:
            raise SystemExit('native requires explicit allowed Figma access and workspace')
        try:
            value = HostAdapter().native(args.workspace, not args.read_only)
        except ExceptionStatus as error:
            value = error.result(loaded='unverified')
        except (OSError, ValueError, KeyError, TypeError):
            value = {'status':'exception', 'reason':'native-inputs-or-ownership-unverified', 'loaded':'unverified'}
        print(json.dumps(value))
        return 0
    required = args.command == 'require'
    operation = require if required else ensure
    result = operation(HostAdapter(authority_url=args.authority),
                       apply=args.command in {'require', 'ensure'} and not args.read_only,
                       figma_access=args.figma_access, workspace_path=args.workspace, source=args.source, pin=args.pin,
                       strict_source=args.strict_source)
    codex = result.get('codex', {})
    # An unfinished operation also holds back a new release. The setup state names it and how to settle it.
    held = 'active-or-uncertain-native-operation' in (codex.get('reason'), result.get('native', {}).get('reason'))
    if (required and result['status'] == 'blocked' and (held or codex.get('status') in ('current', 'source-unverified'))
            and args.figma_access == 'allowed' and args.workspace):
        from figma_control import setup_status
        setup = setup_status(args.workspace)
        if not setup['ready_for_work']:
            result['next_action'] = setup['next_action']
            result['guidance'] = setup['guidance']
        elif held:
            result['next_action'] = 'wait-for-native-operation'
            result['guidance'] = ('An operation still waits or runs in Figma. Run figma_control.py status --workspace '
                                  f'{shlex.quote(str(args.workspace))} until active_operations is empty, then run this check again.')
    if required and result['status'] == 'review-ready' and args.tool is not None:
        result.update(status='blocked', reason='review-use-scoped-workspace-only')
    if required and result['status'] in ('ready', 'ready-unverified-source') and args.tool is not None:
        runner = [sys.executable, '-B'] if args.tool.suffix == '.py' else ['node']
        try:
            return subprocess.run([*runner, str(args.tool), *args.tool_args]).returncode
        except OSError:
            print('Cannot start the bundled tool. Check its interpreter and permissions.', file=sys.stderr)
            return 1
    print(json.dumps(result, ensure_ascii=True))
    return int(required and result['status'] not in ('ready', 'review-ready', 'ready-unverified-source'))


def main(argv=None):
    return run_command(parse_options(argv))


if __name__ == '__main__':
    raise SystemExit(run_command(cli_options))
