#!/usr/bin/env python3
"""Check each workflow's package and native files; apply only proven safe updates."""
import argparse
from contextlib import nullcontext
import errno
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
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


if __name__ == '__main__':
    # Startup imports must not change the package whose bytes are verified below.
    sys.dont_write_bytecode = True
    cli_options = parse_options()

import fork_release_policy
import figma_workspace as workspace
import local_endpoint
import runtime_limits


SCHEMA = 'figma-flow-startup-v1'
CATALOG = '.agents/plugins/marketplace.json'
CATALOG_BYTES = 128 * 1024
_SECRET_URL_RE = re.compile(r'gh[pousr]_|github_pat_|glpat-|\bsk-', re.I)
_SCP_URL_RE = re.compile(r'git@([A-Za-z0-9][A-Za-z0-9.-]*):([A-Za-z0-9._/-]+)')
_HOST_RE = re.compile(r'[A-Za-z0-9][A-Za-z0-9.-]*')
_USER_RE = re.compile(r'[A-Za-z0-9._-]+')
_PKG_NAME_RE = re.compile(r'[a-z0-9][a-z0-9-]{0,127}')
_PKG_VERSION_RE = re.compile(r'[0-9]+\.[0-9]+\.[0-9]+')
_HEX64_RE = re.compile(r'[a-f0-9]{64}')
_HEX32_RE = re.compile(r'[a-f0-9]{32}')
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
            not _PKG_VERSION_RE.fullmatch(str(a.get('version')))):
        raise ExceptionStatus('package-identity-mismatch')
    return a['name'], a['version']


NAME = package_identity(ROOT)[0]


def package(root, expected_name=NAME):
    name, version = package_identity(root)
    if name != expected_name:
        raise ExceptionStatus('package-identity-mismatch')
    return version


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
            if name == '.git':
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


def install_difference(actual, expected):
    extra = actual.keys() - expected.keys()
    generated = {name for name in extra if '__pycache__' in Path(name).parts and name.endswith('.pyc')}
    if generated and extra == generated and all(actual.get(k) == digest for k, digest in expected.items()):
        return {'stage':'installed-bytes', 'kind':'generated-bytecode', 'count':len(generated),
                'action':'Preserve the package, verify ownership of generated files or reinstall from the registered source. Run Python with -B.'}
    return {'stage':'installed-bytes', 'kind':'package-difference',
            'action':'Verify shipped files and reinstall from the verified release source.'}


class HostAdapter:
    def __init__(self, *, authority_url=None, runner=subprocess.run, installed_root=ROOT):
        self.authority_url = authority_url
        self.runner = runner
        self.installed_root = Path(installed_root)
        self.name = package_identity(self.installed_root)[0]
        self.recovery = None
        self.native_root = self.installed_root
        self.temporary = None
        self.recovery_scope = None
        self.file_key = None
        self.review_file = None

    def command(self, args, *, stage='host-command', cwd=None, raw=False, timeout=120, env=None):
        def failure(kind, action, **fields):
            return ExceptionStatus('offline-auth-or-host-unavailable',
                                   {'stage': stage, 'kind': kind, 'action': action, **fields})

        try:
            reply = self.runner(args, cwd=cwd, capture_output=True, timeout=timeout, **({'env':env} if env is not None else {}))
        except FileNotFoundError as error:
            if cwd is not None and error.filename == os.fspath(cwd):
                raise failure('working-directory-missing', 'Verify that the source checkout still exists.') from None
            raise failure('executable-missing', 'Make the required executable available on PATH and rerun check.') from None
        except subprocess.TimeoutExpired:
            raise failure('command-timeout', 'Check for a blocked prompt or unavailable service for this stage and rerun check.') from None
        except OSError:
            raise failure('command-unavailable', 'Verify executable permissions and the working directory for this stage.') from None
        if reply.returncode:
            if stage in {'git-release-tags', 'git-release-fetch'}:
                action = 'Verify network access and Git credentials for the approved release source, then rerun check.'
            elif stage.startswith('codex-'):
                action = 'Verify that the Codex CLI supports this plugin operation and that its account has access.'
            else:
                action = 'Verify the local inputs and permissions for this stage, then rerun check.'
            raise failure('command-failed', action, exit_code=reply.returncode)
        if raw:
            return reply.stdout
        try:
            value = json.loads(reply.stdout)
            if not isinstance(value, dict):
                raise ExceptionStatus('unsupported-host-response')
            return value
        except (ValueError, UnicodeError):
            raise ExceptionStatus('unsupported-host-response') from None

    def git(self, *args, stage, cwd=None):
        return self.command(['git', *args], stage=stage, cwd=cwd, raw=True).decode().rstrip('\r\n')

    @staticmethod
    def codex_config(home):
        import tomllib
        try:
            with (home / 'config.toml').open('rb') as stream:
                return tomllib.load(stream)
        except FileNotFoundError:
            return {}
        except (OSError, ValueError):
            raise ExceptionStatus('unsupported-host-response') from None

    def scoped_listing(self, error, home, config):
        """Ask each marketplace on its own when one broken marketplace fails the whole-host lists."""
        cache = home / 'plugins/cache'
        try:
            own, plugin, _version = self.installed_root.resolve().relative_to(cache).parts
        except ValueError:
            raise error from None
        if plugin != self.name:
            raise error
        try:
            cached = {path.name for path in cache.iterdir() if path.is_dir()}
        except OSError:
            raise ExceptionStatus('unsupported-host-response') from None
        recorded = config.get('plugins', {})
        # Codex 0.177.4 lists or loads a plugin only while both its config entry and its cache folder
        # exist, so a marketplace that Codex cannot load is cleared only when it has neither.
        names = {own, *config.get('marketplaces', {}), *(key.rpartition('@')[2] for key in recorded), *cached}

        def may_hold_copy(name):
            return self.name + '@' + name in recorded or self.cached_copy(cache / name)

        rows, unreadable = [], []
        for name in sorted(names, key=lambda name: (name != own, name)):
            if not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}', name):
                if name == own or may_hold_copy(name):
                    raise ExceptionStatus('ambiguous-installed-package')
                continue
            try:
                rows += self.command(['codex', 'plugin', 'list', '--marketplace', name, '--json'],
                                     stage='codex-plugin-list').get('installed', [])
            except ExceptionStatus as failure:
                if name == own or failure.diagnostic is None:
                    raise
                if may_hold_copy(name):
                    unreadable.append(name)
                    kind = failure.diagnostic.get('kind')
        if unreadable:
            raise ExceptionStatus('offline-auth-or-host-unavailable', {
                'stage': 'codex-plugin-list', 'kind': kind, 'marketplaces': unreadable,
                'action': f'Codex cannot load marketplace {", ".join(unreadable)}, which may hold another {self.name} install. '
                          f'Repair that marketplace, or remove the copy with `codex plugin remove {self.name}@{unreadable[0]}` '
                          f'or the marketplace with `codex plugin marketplace remove {unreadable[0]}`, then rerun check.'})
        row = next((row for row in rows if row.get('name') == self.name and row.get('marketplaceName') == own), None)
        source = row.get('marketplaceSource') if row else None
        markets = []
        if isinstance(source, dict):
            markets = [{'name': own, 'root': str(self.marketplace_root(own, row, home)), 'marketplaceSource': source}]
        return {'installed': rows}, {'marketplaces': markets}

    def cached_copy(self, folder):
        try:
            os.lstat(folder / self.name)
        except FileNotFoundError:
            return False
        except OSError:
            pass  # an unreadable cache cannot clear the marketplace
        return True

    def marketplace_root(self, own, row, home):
        """Own marketplace root from Codex output, used only when its catalog lists this plugin there."""
        market, source = row['marketplaceSource'], row.get('source')
        path = source.get('path') if isinstance(source, dict) and source.get('source') == 'local' else None
        plugin = Path(path) if isinstance(path, str) and Path(path).is_absolute() else None
        if market.get('sourceType') == 'local' and isinstance(market.get('source'), str):
            candidates = [Path(market['source'])]
        elif plugin is not None:
            candidates = [plugin, *plugin.parents]
        else:
            # shortcut: Codex 0.177.4 keeps Git marketplace snapshots here and omits only a remote plugin's path;
            # the folder counts only when it is a clone of the registered source, upgrade if Codex reports roots per plugin.
            snapshot = home / '.tmp/marketplaces' / own
            try:
                same = (Path(self.git('rev-parse', '--show-toplevel', cwd=snapshot, stage='git-marketplace-root')) == snapshot and
                        self.git('config', '--get', 'remote.origin.url', cwd=snapshot, stage='git-marketplace-origin')
                        .rstrip('/').removesuffix('.git') == str(market.get('source')).rstrip('/').removesuffix('.git'))
            except ExceptionStatus:
                same = False
            candidates = [snapshot] if same else []
        for root in candidates:
            try:
                descriptor = workspace.read(root / CATALOG, limit=CATALOG_BYTES)
            except (OSError, ValueError):
                continue
            listed = descriptor.get('plugins') if isinstance(descriptor, dict) else None
            entries = [entry for entry in listed if isinstance(entry, dict) and entry.get('name') == self.name] if isinstance(listed, list) else []
            if len(entries) != 1 or descriptor.get('name') != own:
                continue
            declared = entries[0].get('source')
            declared = declared.get('path') if isinstance(declared, dict) else declared
            if plugin is None or (isinstance(declared, str) and (root / declared).resolve() == plugin.resolve()):
                return root
        raise ExceptionStatus('unknown-source', {'stage': 'codex-marketplace-root', 'action':
            f'Codex did not report a marketplace folder whose catalog lists {self.name}. Repair the broken marketplaces '
            'so `codex plugin marketplace list --json` succeeds, then rerun check.'})

    def loaded_copies(self, home, config):
        """Marketplaces whose copy Codex 0.177.4 loads: an enabled config entry and a cache folder.
        Codex keeps loading such a copy after its marketplace is removed, when no plugin list reports it."""
        copies = set()
        for key, entry in config.get('plugins', {}).items():
            market = key.removeprefix(self.name + '@')
            if (market != key and not (isinstance(entry, dict) and entry.get('enabled') is False)
                    and self.cached_copy(home / 'plugins/cache' / market)):
                copies.add(market)
        return copies

    def inventory(self):
        home = Path(os.environ.get('CODEX_HOME') or Path.home() / '.codex').expanduser().resolve()
        config = self.codex_config(home)
        try:
            listings = self.command(['codex', 'plugin', 'list', '--json'], stage='codex-plugin-list')
            markets = self.command(['codex', 'plugin', 'marketplace', 'list', '--json'], stage='codex-marketplace-list')
        except ExceptionStatus as error:
            # Codex fails both whole-host lists when any registered marketplace is broken.
            if (error.diagnostic or {}).get('kind') != 'command-failed':
                raise
            listings, markets = self.scoped_listing(error, home, config)
        rows = listings.get('installed', [])
        matches = [row for row in rows if row.get('name') == self.name and row.get('installed') is True]
        if len(matches) != 1:
            raise ExceptionStatus('ambiguous-installed-package')
        row = matches[0]
        name = row['marketplaceName']
        if not isinstance(name, str) or not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}', name) or row.get('pluginId') != self.name + '@' + name:
            raise ExceptionStatus('ambiguous-installed-package')
        others = sorted(self.loaded_copies(home, config) - {name})
        if any(not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}', other) for other in others):
            raise ExceptionStatus('ambiguous-installed-package')
        if others:
            raise ExceptionStatus('ambiguous-installed-package', {
                'stage': 'codex-plugin-config', 'kind': 'unlisted-copy', 'marketplaces': others,
                'action': f'Codex also loads {self.name} from marketplace {", ".join(others)}, which no plugin list reports. '
                          f'Remove that copy with `codex plugin remove {self.name}@{others[0]}`, then rerun check.'})
        found = [market for market in markets.get('marketplaces', []) if market.get('name') == name]
        if len(found) != 1:
            raise ExceptionStatus('unknown-source')
        market = found[0]
        descriptor = workspace.read(Path(market['root']) / CATALOG, limit=CATALOG_BYTES)
        declared = descriptor.get('plugins', [])
        shared = len(declared) != 1 or declared[0].get('name') != self.name or len([r for r in rows if r.get('marketplaceName') == name]) != 1
        entries = [entry for entry in declared if entry.get('name') == self.name]
        if descriptor.get('name') != name or len(entries) != 1:
            raise ExceptionStatus('unknown-source')
        version = package(self.installed_root, self.name)
        if version != row.get('version'):
            raise ExceptionStatus('installed-version-unverified')
        if (self.installed_root / '.git').exists():
            # Codex can copy .git into the cache when the plugin is the whole marketplace.
            try:
                self.verify_installed_path({'marketplace':name, 'version':version,
                                            'host_installed_path':row.get('installedPath')})
            except ExceptionStatus:
                raise ExceptionStatus('development-checkout') from None
        recorded = market.get('marketplaceSource', {})
        origin = recorded.get('source') if recorded.get('sourceType') == 'git' else None
        provenance = Path(market['root']) / '.figma-flow-source.json'
        if origin is None and provenance.exists():
            saved = workspace.read(provenance, private=True, limit=4096)
            if set(saved) != {'schema', 'authority', 'tag', 'sha'} or saved['schema'] != 'figma-flow-startup-source-v1':
                raise ExceptionStatus('unknown-source')
            if not isinstance(saved['tag'], str) or saved['tag'].removeprefix('v') != version or not isinstance(saved['sha'], str) or not re.fullmatch(r'[a-f0-9]{40,64}', saved['sha']):
                raise ExceptionStatus('unknown-source')
            origin = authority(saved['authority'])
        recovery_record = Path(market['root']).parent / 'recovery.json'
        if origin is None and recovery_record.exists():
            saved = workspace.read(recovery_record, private=True, limit=8192)
            if (saved.get('schema') != 'figma-flow-startup-recovery-v1' or saved.get('name') != self.name or
                    saved.get('version') != version or saved.get('marketplace') != name or
                    saved.get('source_type') != 'local' or
                    Path(saved.get('recovery_source', '')).resolve() != Path(market['root']).resolve() or
                    saved.get('source_sha256') != workspace.digest(workspace.encode(source_bytes(market['root'])))):
                raise ExceptionStatus('unknown-source')
            origin = authority(saved['authority'])
        if origin is None and recorded.get('sourceType') == 'local':
            root = Path(market['root']).resolve()
            if (root / '.git').exists() and Path(recorded['source']).resolve() == root:
                try:
                    origin = authority(self.git('config', '--get', 'remote.origin.url', cwd=root, stage='git-marketplace-origin'))
                except ExceptionStatus:
                    pass  # no git, no origin, or a file or http origin: the release source stays unverified
        return {'installedPath': str(self.installed_root), 'version': version, 'marketplace': name,
                'marketplace_root': market['root'], 'authority': origin, 'registered_source':recorded.get('source'), 'shared': shared,
                'package_source': entries[0].get('source'), 'catalog_entry': entries[0], 'enabled': row.get('enabled'),
                'host_installed_path':row.get('installedPath'),
                'marketplace_ref': recorded.get('ref'),
                'release_provenance': provenance.exists(), 'pin': None, 'source_type': recorded.get('sourceType')}

    def verify_installed_path(self, inventory):
        reported = inventory.get('host_installed_path')
        if reported is None:
            home = Path(os.environ.get('CODEX_HOME') or Path.home() / '.codex').expanduser()
            if not home.is_absolute():
                raise ExceptionStatus('installed-path-unverified')
            expected = home.resolve() / 'plugins/cache' / inventory['marketplace'] / self.name / inventory['version']
            # Fallback is the verified Codex cache layout. Redirected entries need a host receipt.
            if expected.resolve() != expected:
                raise ExceptionStatus('installed-path-unverified')
        elif isinstance(reported, str) and Path(reported).is_absolute():
            expected = Path(reported)
        else:
            raise ExceptionStatus('installed-path-unverified')
        if not expected.is_dir() or self.installed_root.resolve() != expected.resolve():
            raise ExceptionStatus('installed-path-unverified', {
                'action':'Run require from the installedPath returned for this Codex plugin and marketplace.'})

    def verified_catalog_entry(self, inventory):
        name = inventory['marketplace']
        root = Path(inventory['marketplace_root']).resolve()
        registered = inventory['registered_source']
        reason = ExceptionStatus('registered-catalog-unverified', {'action':
            'Refresh the registered organization catalog and rerun require.'})
        ref = inventory.get('marketplace_ref')
        if inventory['source_type'] == 'local':
            if (Path(registered).resolve() != root or not (root / '.git').exists()
                    or Path(self.git('rev-parse', '--show-toplevel', cwd=root, stage='git-catalog-root')) != root):
                raise reason
            catalog = authority(self.git('config', '--get', 'remote.origin.url', cwd=root, stage='git-catalog-origin'))
        elif inventory['source_type'] == 'git':
            catalog = authority(registered)
            # Some hosts omit the configured registry ref from marketplace list.
            import tomllib
            config_path = Path(os.environ.get('CODEX_HOME') or Path.home() / '.codex') / 'config.toml'
            if config_path.is_file():
                with config_path.open('rb') as stream:
                    config = tomllib.load(stream).get('marketplaces', {}).get(name)
                if config is not None:
                    if config.get('source_type') != 'git' or authority(config.get('source')) != catalog:
                        raise reason
                    if ref and config.get('ref') and ref != config['ref']:
                        raise reason
                    ref = ref or config.get('ref')
        else:
            raise reason
        if ref is not None and (not isinstance(ref, str) or not re.fullmatch(r'[a-zA-Z0-9_][a-zA-Z0-9_./-]*', ref)):
            raise reason
        with tempfile.TemporaryDirectory(prefix='figma-flow-catalog-') as tmp:
            self.git('init', '--bare', tmp, stage='git-catalog-init')
            self.git('fetch', '--depth=1', '--no-tags', f'--filter=blob:limit={CATALOG_BYTES + 1}', catalog, ref or 'HEAD',
                     cwd=tmp, stage='git-catalog-fetch')
            blob = 'FETCH_HEAD:' + CATALOG
            if int(self.git('cat-file', '-s', blob, cwd=tmp, stage='git-catalog-size')) > CATALOG_BYTES:
                raise reason
            remote = json.loads(self.command(['git', 'cat-file', 'blob', blob], cwd=tmp, raw=True, stage='git-catalog-entry'))
        entries = [row for row in remote.get('plugins', []) if row.get('name') == self.name]
        if remote.get('name') != name or entries != [inventory['catalog_entry']]:
            raise reason
        return entries[0]

    def candidate(self, source, inventory):
        expected_authority = None
        if self.authority_url is not None:
            try:
                expected_authority = authority(self.authority_url)
            except ExceptionStatus:
                raise ExceptionStatus('source-authority-mismatch') from None
        trusted = authority(inventory.get('authority'))
        if expected_authority is not None and trusted != expected_authority:
            raise ExceptionStatus('source-authority-mismatch')
        external = inventory.get('package_source')
        split = isinstance(external, dict) and external.get('source') in ('url', 'git-subdir')
        if split:
            entry = self.verified_catalog_entry(inventory)
            external = entry['source']
            trusted = authority(external.get('url'))
            if fork_release_policy.organization_identity(trusted) == _canonical_organization():
                raise ExceptionStatus('catalog-plugin-source-is-canonical')
            subpath = Path('.')
            if external['source'] == 'git-subdir':
                raw_path = external.get('path')
                if not isinstance(raw_path, str) or '\x00' in raw_path or '\\' in raw_path:
                    raise ExceptionStatus('unsupported-catalog-source')
                subpath = Path(raw_path)
                if subpath == Path('.') or subpath.is_absolute() or '..' in subpath.parts or '.git' in subpath.parts:
                    raise ExceptionStatus('unsupported-catalog-source')
            allowed = {'source', 'url', 'ref', 'sha'} | ({'path'} if external['source'] == 'git-subdir' else set())
            if set(external) - allowed:
                raise ExceptionStatus('unsupported-catalog-source')
        if source is not None:
            source = Path(source).resolve()
            if self.git('status', '--porcelain', '--untracked-files=all', stage='git-source-status', cwd=source):
                raise ExceptionStatus('dirty-development-source')
            if authority(self.git('remote', 'get-url', 'origin', stage='git-source-origin', cwd=source)) != trusted:
                raise ExceptionStatus('source-authority-mismatch')
        # Resolve remote release tags without modifying the caller's checkout or cache.
        refs = self.git('ls-remote', '--tags', trusted, stage='git-release-tags')
        try:
            stable = fork_release_policy.latest_stable(refs)
        except fork_release_policy.PolicyError as error:
            raise ExceptionStatus(str(error)) from None
        version, tag, sha = stable['version'], stable['tag'], stable['sha']
        if split:
            pinned_version, ref = entry.get('version'), external.get('ref')
            if ((pinned_version is None and ref is None) or external.get('sha') != sha
                    or ('version' in entry and pinned_version != version)
                    or ('ref' in external and ref not in (tag, 'refs/tags/' + tag))):
                raise ExceptionStatus('catalog-release-pin-mismatch', {'action':
                    'Pin the organization catalog entry to the latest plugin release version and its full commit SHA.'})
        stable_version = tuple(map(int, version.split('.')))
        installed_version = tuple(map(int, inventory['version'].split('.')))
        if stable_version < installed_version:
            raise ExceptionStatus('installed-newer-than-release')
        candidate = {'source': str(source), 'authority': trusted, **stable,
                     'release_commits': sorted({line.split()[0] for line in refs.split('\n') if line.strip()})}
        directory = Path(tempfile.mkdtemp(prefix='figma-flow-release-'))
        self.temporary = directory
        os.chmod(directory, 0o700)
        repo = directory / 'repo'
        self.command(['git', 'init', '--bare', str(repo)], stage='git-release-init', raw=True)
        try:
            self.command(['git', '-C', str(repo), 'fetch', '--depth=1', candidate['authority'], 'refs/tags/' + candidate['tag']], stage='git-release-fetch', raw=True)
        except ExceptionStatus as error:
            if stable_version > installed_version and str(error) == 'offline-auth-or-host-unavailable':
                diagnostic = dict(error.diagnostic or {})
                diagnostic['update_required'] = True
                raise ExceptionStatus(str(error), diagnostic) from None
            raise
        if self.git('-C', str(repo), 'rev-parse', 'FETCH_HEAD^{commit}', stage='git-release-verify') != candidate['sha']:
            raise ExceptionStatus('release-changed-during-check')
        paths = ['--', ':(literal)' + subpath.as_posix()] if split and subpath != Path('.') else []
        archive = self.command(['git', '-C', str(repo), 'archive', '--format=tar', 'FETCH_HEAD', *paths], stage='git-release-archive', raw=True)
        release = directory / 'release'
        release.mkdir(mode=0o700)
        with tarfile.open(fileobj=io.BytesIO(archive)) as stream:
            for member in stream.getmembers():
                path = Path(member.name)
                if path.is_absolute() or '..' in path.parts or not (member.isfile() or member.isdir()):
                    raise ExceptionStatus('unsafe-source')
            stream.extractall(release, filter='data')
        if split:
            release /= subpath
            if package(release, self.name) != version:
                raise ExceptionStatus('release-manifest-mismatch')
            return {**candidate, 'snapshot_marked':fork_release_policy.snapshot_marker(repo, sha, subpath),
                    'git_source':subpath == Path('.'), 'path':str(release), 'package_path':subpath.as_posix(), 'bytes':source_bytes(release),
                    'split_catalog':True, 'marketplace_entry':entry}
        descriptor_path = release / CATALOG
        descriptor = workspace.read(descriptor_path, limit=CATALOG_BYTES)
        rows = [row for row in descriptor.get('plugins', []) if row.get('name') == self.name]
        if descriptor.get('name') != inventory['marketplace'] or len(rows) != 1:
            raise ExceptionStatus('release-marketplace-mismatch')
        entry = rows[0].get('source')
        if not isinstance(entry, dict) or entry.get('source') != 'local' or not isinstance(entry.get('path'), str):
            raise ExceptionStatus('release-marketplace-mismatch')
        if inventory.get('shared') and entry != inventory.get('package_source'):
            raise ExceptionStatus('release-marketplace-mismatch')
        subpath = Path(entry['path'])
        if not entry['path'] or subpath.is_absolute() or '..' in subpath.parts:
            raise ExceptionStatus('release-marketplace-mismatch')
        if not inventory.get('shared') and (len(descriptor['plugins']) != 1 or subpath != Path('.')):
            raise ExceptionStatus('release-marketplace-mismatch')
        release = release / subpath
        if package(release, self.name) != candidate['version']:
            raise ExceptionStatus('release-manifest-mismatch')
        marker = (subpath / fork_release_policy.SNAPSHOT_MARKER).as_posix()
        marked = bool(self.command(['git', '--no-replace-objects', '-C', str(repo), 'ls-tree', sha, '--',
                                    ':(literal)' + marker], stage='git-snapshot-marker', raw=True))
        if marked:
            candidate['git_source'] = subpath == Path('.')
        if marked and inventory.get('source_type') != 'git':
            registered = inventory.get('registered_source')
            root = Path(inventory['marketplace_root']).resolve()
            if (not registered or Path(registered).resolve() != root or not (root / '.git').exists() or
                    authority(self.git('config', '--get', 'remote.origin.url', cwd=root, stage='git-marketplace-origin')) != trusted):
                raise ExceptionStatus('snapshot-organization-unverified', {'action':
                    'Register the organization Git marketplace or a local Git checkout with its verified origin.'})
            candidate['registered_git_root'] = root
        expected = None
        if inventory.get('source_type') != 'git' and not inventory.get('shared'):
            needs_receipt = inventory.get('release_provenance', True) or candidate['version'] != inventory['version']
            if not needs_receipt:
                expected = source_bytes(release)
                needs_receipt = expected != source_bytes(inventory['installedPath'])
            if needs_receipt:
                receipt = workspace.encode({'schema':'figma-flow-startup-source-v1', 'authority':trusted, 'tag':tag, 'sha':sha})
                if marked:
                    if (release / '.figma-flow-source.json').exists():
                        raise ExceptionStatus('snapshot-source-receipt-conflict')
                    candidate['source_receipt'] = receipt
                workspace.atomic(release / '.figma-flow-source.json', receipt)
                if expected is not None:
                    expected['.figma-flow-source.json'] = workspace.digest(receipt)
        if expected is None:
            expected = source_bytes(release)
        return {**candidate, 'snapshot_marked':marked, 'path':str(release), 'package_path':subpath.as_posix(), 'bytes':expected,
                'descriptor_sha256':workspace.digest(descriptor_path.read_bytes()), 'marketplace_entry':rows[0]}

    def local_changes(self, inventory, candidate):
        """What a local clone of the original holds beyond its releases; an update would replace it."""
        root = Path(inventory['marketplace_root']).resolve()
        if not (root / '.git').exists():
            return []
        try:
            if self.git('status', '--porcelain', '--untracked-files=all', stage='git-local-status', cwd=root):
                return ['uncommitted-or-untracked']
            head = self.git('rev-parse', 'HEAD', stage='git-local-head', cwd=root)
            if head in candidate.get('release_commits', ()):
                return []
            # Commits on the original's branches are not local work; anything else is.
            if self.git('rev-list', '--count', head, '--not', '--remotes=origin', stage='git-local-commits', cwd=root) != '0':
                return ['local-commits']
        except ExceptionStatus:
            return ['local-state-unreadable']  # never overwrite what could not be checked
        return []

    def verify_upstream(self, candidate):
        try:
            proof = fork_release_policy.verify_tagged(self.temporary / 'repo', candidate)
            if proof.get('provenanceMode') == 'keyless-snapshot':
                candidate['snapshot_proof'] = proof
            return proof
        except fork_release_policy.PolicyError as error:
            raise ExceptionStatus(str(error), {'action':
                'Verify canonical release access and the registered source of the package.'}) from None

    def snapshot_git_metadata(self, root, candidate):
        root = Path(root).resolve()
        dotgit = root / '.git'
        if not candidate.get('git_source') or not os.path.lexists(dotgit):
            return False
        failure = ExceptionStatus('installed-snapshot-repository-unverified')
        if dotgit.is_symlink():
            raise failure
        fields = self.git('--no-replace-objects', 'rev-parse', '--path-format=absolute', '--absolute-git-dir',
                          '--show-toplevel', '--git-common-dir', 'HEAD^{commit}', stage='snapshot-installed-git', cwd=root).splitlines()
        if len(fields) != 4 or Path(fields[1]) != root or fields[3] != candidate['sha']:
            raise failure
        identity = self.git('config', '--get', 'remote.origin.url', stage='snapshot-installed-origin', cwd=root)
        if fork_release_policy.organization_identity(identity) != candidate['snapshot_proof']['organization']:
            raise failure
        git_dir, common = Path(fields[0]), Path(fields[2])
        if dotgit.is_dir() and git_dir == common == dotgit:
            return True
        if (root != candidate.get('registered_git_root') or not dotgit.is_file()
                or git_dir != git_dir.resolve() or git_dir.parent != common / 'worktrees'):
            raise failure
        pointer = workspace.regular(dotgit, limit=4096).read_bytes()
        prefix = b'gitdir: '
        backlink = workspace.regular(git_dir / 'gitdir', limit=4096).read_bytes().rstrip(b'\n')
        if (not pointer.startswith(prefix) or
                (root / os.fsdecode(pointer[len(prefix):].rstrip(b'\n'))).resolve() != git_dir or
                (git_dir / os.fsdecode(backlink)).resolve() != dotgit):
            raise failure
        return pointer

    def verify_snapshot_install(self, root, candidate):
        proof = candidate.get('snapshot_proof')
        if proof:
            options = {'source_receipt':candidate['source_receipt']} if 'source_receipt' in candidate else {}
            options['git_metadata'] = self.snapshot_git_metadata(root, candidate)
            actual = fork_release_policy.snapshot_proof(root, {'version':proof['version'], 'sha':proof['commit'],
                'tag':proof['tag']}, candidate['sha'], candidate['snapshot_evidence'], **options)
            if actual != proof:
                raise ExceptionStatus('installed-snapshot-unverified')

    def verify_registered_target(self, candidate, inventory):
        root = Path(inventory['marketplace_root']).resolve()
        descriptor = workspace.read(root / CATALOG, limit=CATALOG_BYTES)
        name = inventory['marketplace']
        rows = [row for row in descriptor.get('plugins', []) if row.get('name') == self.name]
        expected = candidate['marketplace_entry']
        if candidate.get('split_catalog'):
            if descriptor.get('name') != name or rows != [expected]:
                raise ExceptionStatus('registered-marketplace-target-stale')
            return
        target = root / expected['source']['path']
        if (descriptor.get('name') == name and rows == [expected] and target.resolve() == target and
                source_bytes(target) == candidate['bytes']):
            self.verify_snapshot_install(target, candidate)
            return
        action = (f'Have the marketplace administrator coordinate codex plugin marketplace upgrade {name} '
                  'with other installed plugins, then rerun require.' if inventory['source_type'] == 'git' else
                  f'Update the registered local {name} marketplace target to the verified release, then rerun require.')
        raise ExceptionStatus('registered-marketplace-target-stale', {'action':action})

    def discard(self):
        if self.temporary is not None:
            shutil.rmtree(self.temporary)
            self.temporary = None

    def retain(self, source, prefix, expected):
        base = Path(os.environ.get('XDG_STATE_HOME') or Path.home() / '.local/state').expanduser()
        if not base.is_absolute():
            raise ExceptionStatus('private-state-unverified')
        package_state = workspace.private_dir(base / self.name, create=True)
        state = workspace.private_dir(package_state / 'plugin-updates', create=True)
        directory = Path(tempfile.mkdtemp(prefix=prefix, dir=state))
        snapshot = directory / 'source'
        shutil.copytree(source, snapshot, symlinks=True, ignore=shutil.ignore_patterns('.git'))
        for path in snapshot.rglob('*'):
            if not path.is_symlink():
                path.chmod(0o700 if path.is_dir() or path.stat().st_mode & 0o100 else 0o600)
        snapshot.chmod(0o700)
        if package(snapshot, self.name) != package(source, self.name) or source_bytes(snapshot) != expected:
            raise ExceptionStatus('retained-source-unverified')
        return directory, snapshot

    def verify_install(self, installed, candidate, inventory):
        target = self.name + '@' + inventory['marketplace']
        if (installed.get('pluginId') != target or installed.get('name') != self.name or
                installed.get('marketplaceName') != inventory['marketplace'] or
                installed.get('version') != candidate['version'] or not isinstance(installed.get('installedPath'), str)):
            raise ExceptionStatus('installed-package-unverified')
        destination = Path(installed['installedPath'])
        installed_bytes = source_bytes(destination)
        if package(destination, self.name) != candidate['version'] or installed_bytes != candidate['bytes']:
            raise ExceptionStatus('installed-bytes-unverified', install_difference(installed_bytes, candidate['bytes']))
        self.verify_snapshot_install(destination, candidate)
        return destination

    def upgrade_catalog_plugin(self, candidate, inventory):
        def check_registered_install(adapter):
            current = adapter.inventory()
            if (current.get('enabled') is not True or
                    any(current.get(k) != inventory.get(k) for k in (
                        'marketplace', 'marketplace_root', 'registered_source', 'source_type', 'authority', 'marketplace_ref'))):
                raise ExceptionStatus('registered-marketplace-target-stale')
            adapter.verify_installed_path(current)
            adapter.verify_registered_target(candidate, current)

        original = Path(inventory['installedPath'])
        _, backup = self.retain(original, 'shared-recovery-', source_bytes(original))
        name = inventory['marketplace']
        self.recovery = {'recovery_source':str(backup), 'marketplace':name, 'version':inventory['version']}
        check_registered_install(self)
        installed = self.command(['codex', 'plugin', 'add', self.name + '@' + name, '--json'],
                                 stage='codex-catalog-plugin-add')
        destination = self.verify_install(installed, candidate, inventory)
        check_registered_install(HostAdapter(runner=self.runner, installed_root=destination))
        self.native_root = destination
        return {'status':'updated', 'version':candidate['version'], 'installedPath':str(destination),
                'authority':candidate['authority'], 'recovery':self.recovery}

    def upgrade_shared(self, candidate, inventory):
        name = inventory['marketplace']
        root = Path(inventory['marketplace_root']).resolve()
        action = {'action':'Verify the registered Git marketplace ref and tagged plugin contents with the organization, then rerun require.'}
        # The host inventory omits --ref even when a Git snapshot is pinned.
        try:
            import tomllib
            home = Path(os.environ.get('CODEX_HOME') or Path.home() / '.codex')
            with (home / 'config.toml').open('rb') as stream:
                config = tomllib.load(stream)['marketplaces'][name]
        except (ImportError, OSError, KeyError, TypeError, ValueError):
            raise ExceptionStatus('shared-marketplace-config-unverified', action) from None
        if ('.' in name or inventory['source_type'] != 'git' or config.get('source_type') != 'git' or
                inventory.get('marketplace_ref') or config.get('ref') or
                authority(config.get('source')) != authority(candidate['authority']) or
                Path(inventory['installedPath']).resolve().is_relative_to(root)):
            raise ExceptionStatus('shared-marketplace-ref-or-source-unverified', action)
        entry = inventory['package_source']
        if not isinstance(entry, dict) or entry.get('source') != 'local' or not isinstance(entry.get('path'), str):
            raise ExceptionStatus('release-marketplace-mismatch', action)
        path = Path(entry['path'])
        if not entry['path'] or path.is_absolute() or '..' in path.parts:
            raise ExceptionStatus('release-marketplace-mismatch', action)
        # A real marketplace refresh also replaces installed caches. Refresh a private
        # host profile, then install one verified target using command-local overrides.
        with tempfile.TemporaryDirectory(prefix='figma-flow-marketplace-') as tmp:
            stage = Path(tmp).resolve()
            key = 'marketplaces.' + name
            (stage / 'config.toml').write_text(
                '[' + key + ']\nsource_type = "git"\nsource = ' + json.dumps(config['source']) + '\n')
            receipt = self.command(['codex', 'plugin', 'marketplace', 'upgrade', name, '--json'],
                                   stage='codex-shared-marketplace-upgrade', cwd=stage,
                                   env={**os.environ, 'CODEX_HOME':str(stage)})
            refreshed = receipt.get('upgradedRoots')
            if (receipt.get('selectedMarketplaces') != [name] or receipt.get('errors') != [] or
                    not isinstance(refreshed, list) or len(refreshed) != 1 or not isinstance(refreshed[0], str)):
                raise ExceptionStatus('shared-marketplace-refresh-unverified', action)
            snapshot = Path(refreshed[0]).resolve()
            if snapshot == stage or not snapshot.is_relative_to(stage):
                raise ExceptionStatus('shared-marketplace-refresh-unverified', action)
            descriptor = workspace.regular(snapshot / CATALOG, limit=CATALOG_BYTES)
            plugin = snapshot / path
            if (plugin.resolve() != plugin or workspace.digest(descriptor.read_bytes()) != candidate['descriptor_sha256'] or
                    package(plugin, self.name) != candidate['version'] or source_bytes(plugin) != candidate['bytes']):
                raise ExceptionStatus('shared-marketplace-snapshot-mismatch', action)
            original = Path(inventory['installedPath'])
            _, backup = self.retain(original, 'shared-recovery-', source_bytes(original))
            self.recovery = {'recovery_source':str(backup), 'marketplace':name, 'version':inventory['version']}
            installed = self.command(['codex', '-c', key+'.source_type="local"',
                                      '-c', key+'.source='+json.dumps(str(snapshot)),
                                      'plugin', 'add', self.name + '@' + name, '--json'],
                                     stage='codex-shared-plugin-add', cwd=stage)
        destination = self.verify_install(installed, candidate, inventory)
        self.native_root = destination
        return {'status':'updated', 'version':candidate['version'], 'installedPath':str(destination),
                'authority':candidate['authority'], 'recovery':self.recovery}

    def upgrade(self, candidate, inventory):
        if inventory.get('shared'):
            raise ExceptionStatus('shared-marketplace')
        if candidate.get('snapshot_marked') and inventory.get('source_type') == 'local':
            raise ExceptionStatus('snapshot-local-update-requires-registered-git', {'action':
                'Update the registered local Git checkout to the organization release, reinstall from that checkout, and rerun require.'})
        release = Path(candidate['path'])
        expected = candidate['bytes']
        if package(release, self.name) != candidate['version']:
            raise ExceptionStatus('release-manifest-mismatch')
        if inventory.get('source_type') not in {'local', 'git'}:
            raise ExceptionStatus('source-recovery-unverified')
        target = self.name + '@' + inventory['marketplace']
        old_root = Path(inventory['marketplace_root'])
        old_bytes = source_bytes(old_root)
        if (package(old_root, self.name) != inventory['version'] or
                source_bytes(inventory['installedPath']) != old_bytes or source_bytes(release) != expected):
            raise ExceptionStatus('source-changed-before-update')
        descriptor = workspace.read(old_root / CATALOG, limit=CATALOG_BYTES)
        rows = descriptor.get('plugins', [])
        if (descriptor.get('name') != inventory['marketplace'] or len(rows) != 1 or
                rows[0].get('name') != self.name or rows[0].get('source') != {'source':'local', 'path':'./'}):
            raise ExceptionStatus('source-recovery-unverified')
        if any(Path(name).name in {'compiler.key', 'connection.json', 'capability'} or '.control' in Path(name).parts for name in old_bytes):
            raise ExceptionStatus('private-workspace-in-package')
        original_authority = authority(inventory.get('authority') or candidate['authority'])
        original_ref = None
        if inventory['source_type'] == 'git':
            if (old_root / '.git').exists():
                if self.git('status', '--porcelain', '--untracked-files=all', stage='git-recovery-status', cwd=old_root):
                    raise ExceptionStatus('source-recovery-unverified')
                if authority(self.git('remote', 'get-url', 'origin', stage='git-recovery-origin', cwd=old_root)) != original_authority:
                    raise ExceptionStatus('source-authority-mismatch')
                original_ref = self.git('rev-parse', 'HEAD', stage='git-recovery-ref', cwd=old_root)
            else:
                provenance = old_root / '.figma-flow-source.json'
                if provenance.exists():
                    saved = workspace.read(provenance, private=True, limit=4096)
                    if (saved.get('schema') == 'figma-flow-startup-source-v1' and
                            authority(saved.get('authority')) == original_authority and
                            isinstance(saved.get('tag'), str) and saved['tag'].removeprefix('v') == inventory['version']):
                        original_ref = saved.get('sha')
            if not isinstance(original_ref, str) or not re.fullmatch(r'[a-f0-9]{40,64}', original_ref):
                raise ExceptionStatus('exact-git-recovery-unavailable')
        recovery_root, snapshot = self.retain(old_root, 'recovery-', old_bytes)
        _, release = self.retain(release, 'release-', expected)
        self.recovery = {'old_source': str(old_root), 'recovery_source': str(snapshot),
                         'candidate_source': str(release), 'authority': original_authority,
                         'original_source_type':inventory['source_type'], 'original_ref':original_ref}
        workspace.atomic(recovery_root / 'recovery.json', workspace.encode({
            'schema':'figma-flow-startup-recovery-v1', 'name':self.name, 'version':inventory['version'],
            'marketplace':inventory['marketplace'], 'source_type':'local', **self.recovery,
            'source_sha256':workspace.digest(workspace.encode(old_bytes))}))
        try:
            self.command(['codex', 'plugin', 'remove', target, '--json'], stage='codex-plugin-remove')
            self.command(['codex', 'plugin', 'marketplace', 'remove', inventory['marketplace'], '--json'], stage='codex-marketplace-remove')
            if inventory.get('source_type') == 'git':
                self.command(['codex', 'plugin', 'marketplace', 'add', candidate['authority'], '--ref', candidate['tag'], '--json'], stage='codex-marketplace-add')
            else:
                self.command(['codex', 'plugin', 'marketplace', 'add', str(release), '--json'], stage='codex-marketplace-add')
            installed = self.command(['codex', 'plugin', 'add', target, '--json'], stage='codex-plugin-add')
            destination = self.verify_install(installed, candidate, inventory)
        except (OSError, ValueError, KeyError, TypeError) as error:
            diagnostic = error.diagnostic if isinstance(error, ExceptionStatus) else None
            if inventory.get('source_type') in {'local', 'git'}:
                try:
                    try:
                        self.command(['codex', 'plugin', 'marketplace', 'remove', inventory['marketplace'], '--json'], stage='codex-recovery-marketplace-remove')
                    except (OSError, ValueError, KeyError, TypeError):
                        pass
                    self.command(['codex', 'plugin', 'marketplace', 'add', str(snapshot), '--json'], stage='codex-recovery-marketplace-add')
                    restored = self.command(['codex', 'plugin', 'add', target, '--json'], stage='codex-recovery-plugin-add')
                    if restored.get('pluginId') == target and package(restored['installedPath'], self.name) == inventory['version'] and source_bytes(restored['installedPath']) == old_bytes:
                        self.recovery['restored_source_type'] = 'local'
                        raise ExceptionStatus('update-failed-restored-original', diagnostic) from None
                except ExceptionStatus as error:
                    if str(error) == 'update-failed-restored-original':
                        raise
                except (OSError, ValueError, KeyError, TypeError):
                    pass
            raise ExceptionStatus('update-failed-recovery-required', diagnostic) from None
        self.native_root = destination
        return {'status': 'updated', 'version': candidate['version'], 'installedPath': str(destination), 'source': str(release)}

    def native(self, path, apply, *, scoped=True):
        if self.native_root.resolve() != ROOT.resolve():
            return self.command([sys.executable, '-B', str(self.native_root / 'tools/plugin_startup.py'),
                'native', '--workspace', str(path), '--figma-access', 'allowed', *([] if apply else ['--read-only'])],
                stage='native-startup-apply' if apply else 'native-startup-check', timeout=1800)
        with (workspace.locked(path) if apply else nullcontext(workspace.private_dir(path))) as root:
            from local_endpoint import CONTROL_SCHEMA, FILE_KEY
            file_key = self.file_key if scoped and not apply else None
            if file_key is not None and (not isinstance(file_key, str) or not FILE_KEY.fullmatch(file_key)):
                raise ExceptionStatus('invalid-native-file-scope')

            def relevant(row):
                other = row.get('file_key') if isinstance(row, dict) else None
                return file_key is None or not isinstance(other, str) or not FILE_KEY.fullmatch(other) or other == file_key

            directory = root / '.control'
            if directory.exists():
                requests = workspace.private_dir(directory) / 'requests'
                unresolved = []
                request_files = workspace.private_dir(requests).glob('*.json') if requests.exists() else ()
                for request_path in request_files:
                    request = workspace.read(request_path, private=True, limit=32768)
                    if not isinstance(request, dict) or request.get('schema') != CONTROL_SCHEMA:
                        raise ValueError('Invalid private control request')
                    if not relevant(request):
                        continue
                    if request.get('state') in {'pending', 'claimed'}:
                        raise ExceptionStatus('active-or-uncertain-native-operation')
                    if request.get('state') == 'uncertain' and request.get('operation') != 'read':
                        unresolved.append(request)
                marker = directory / 'uncertainty.json'
                if marker.exists():
                    pending = workspace.read(marker, private=True, limit=1_000_000)
                    if not isinstance(pending, dict) or pending.get('schema') != CONTROL_SCHEMA or not isinstance(pending.get('operations'), dict):
                        raise ValueError('Invalid private uncertainty marker')
                    unresolved = [row for row in pending['operations'].values() if relevant(row)]
                matching_read = (not apply and scoped and self.recovery_scope is not None and
                                 any(isinstance(row, dict) and
                                     (row.get('file_key'), row.get('page_id')) == self.recovery_scope
                                     for row in unresolved))
                if unresolved and not matching_read:
                    raise ExceptionStatus('active-or-uncertain-native-operation')
            if file_key is None:
                workspace.require_idle_publication(root)
            catalogue = workspace.current(root, repair=apply)
            for row in catalogue['tasks']:
                if self.review_file and workspace.digest(row['fileKey'].encode()) != self.review_file:
                    raise ExceptionStatus('review-task-outside-approved-file')
                if 'generator_args' not in row or 'input_pins' not in row:
                    raise ExceptionStatus('legacy-task-requires-admission')
                workspace.task_artifacts(root, row)
            expected_runtime = workspace.runtime_info(catalogue)
            if catalogue.get('runtime') == expected_runtime and all(row.get('generator_sha256') == expected_runtime['implementation'] for row in catalogue['tasks']):
                live = self._probe_live_runtime(root)
                if live is None:
                    return {
                        'status': 'files-current',
                        'loaded': 'unverified',
                        'server_online': False,
                        'action': 'Start local control serve if needed; do not re-register the existing workspace manifest.',
                    }
                if live.get('native_status') == 'current-self-reported' and live.get('observed_native') == expected_runtime:
                    from figma_control import readiness
                    server = readiness()
                    verified = (live.get('expected_native') == expected_runtime and
                                all(live.get(key) == server[key] for key in ('schema', 'protocol', 'version', 'implementation')))
                    return {
                        **({'runtime': expected_runtime} if verified else
                           {'reason': 'control-server-build-unverified'}),
                        'status': 'files-current',
                        'loaded': 'current-self-reported',
                        'server_online': True,
                        'action': None if verified else 'Restart local control serve from the verified installed package.',
                    }
                return {
                    'status': 'files-current',
                    'loaded': 'unverified',
                    'server_online': True,
                    'action': 'Reopen the SAME registered Figma Flow plugin to verify its loaded runtime.',
                }
        if not apply:
            return {'status':'update-available', 'loaded':'unverified'}
        batch = workspace.replay_batch(path, catalogue, expected_runtime['implementation'])
        return {'status':'files-updated', 'loaded':'unverified', 'generation':batch['generation'],
            'replayed_tasks':batch['replayed'],
            'action':'Reopen the SAME registered Figma Flow plugin; files do not prove the loaded runtime.'}

    @staticmethod
    def _probe_live_runtime(root):
        """Read-only probe of the local control server's readiness endpoint."""
        return local_endpoint.probe_workspace(root)

def source_unverifiable(error):
    """True when the release source could not be checked at all, as opposed to checked and found wrong."""
    diagnostic = error.diagnostic or {}
    if diagnostic.get('update_required'):
        return False
    stage, kind = diagnostic.get('stage', ''), diagnostic.get('kind')
    reachable = kind in {'command-failed', 'command-timeout'} and stage in {'git-release-tags', 'git-release-fetch', 'git-catalog-fetch'}
    return (str(error) in {'unknown-source', 'canonical-release-unavailable', 'no-stable-release'} or
            (str(error) == 'offline-auth-or-host-unavailable' and (reachable or (kind == 'executable-missing' and stage.startswith('git-')))))


def canonical_source(url):
    """True only for the original repository; forks, mirrors and private hosts answer for their own releases."""
    try:
        return fork_release_policy.organization_identity(url) == _canonical_organization()
    except fork_release_policy.PolicyError:
        return False


def ensure(adapter, *, apply=True, figma_access='forbidden', workspace_path=None, source=None, pin=None, strict=False,
           strict_source=False):
    result = {'schema':SCHEMA, 'mode':'ensure' if apply else 'check', 'codex':{},
              'native':{'status':'exception', 'reason':'figma-access-forbidden' if figma_access == 'forbidden' else 'workspace-unspecified'}}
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
        if inventory.get('shared') and not strict:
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
        checkout = os.environ.get('FIGMA_FLOW_CANONICAL_CHECKOUT')
        revision = os.environ.get('FIGMA_FLOW_REVIEW_REVISION')
        verified_error = None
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
                    approval = workspace.read(home/'figma-flow-review.json', private=True, limit=4096)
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
            verified_error = None
            try:
                candidate = adapter.candidate(source, inventory)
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
            except ExceptionStatus as error:
                # A ZIP copy, a private network or a host without git cannot reach the release source.
                if strict_source or not source_unverifiable(error):
                    raise
                candidate = None
                result['codex'] = {'status':'source-unverified', 'version':inventory['version'], 'reason':str(error),
                                   **({'diagnostic':error.diagnostic} if error.diagnostic else {}),
                                   'action':'This install runs without release verification. Rerun with --strict-source '
                                            'where its Git source and release tags are reachable to verify it.'}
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
                        if str(error) == 'registered-marketplace-target-stale':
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
            elif verified_error is not None:
                raise verified_error
            elif (local_override := local_clone_changes_result(candidate)) is not None:
                result['codex'] = local_override
            elif candidate.get('canonical'):
                raise ExceptionStatus('installed-bytes-unverified',install_difference(installed_bytes,candidate['bytes']))
            elif candidate.get('split_catalog') and same_version:
                raise ExceptionStatus('installed-bytes-unverified', install_difference(installed_bytes, candidate['bytes']))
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
    except (OSError, ValueError, KeyError, TypeError, AttributeError, tarfile.TarError):
        result['codex'] = {'status':'exception', 'reason':'package-check-unverified'}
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
             _HEX64_RE.fullmatch(str(runtime.get('implementation'))) and
             _HEX32_RE.fullmatch(str(runtime.get('generation'))))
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
    if (required and result['status'] == 'blocked' and result.get('codex', {}).get('status') in ('current', 'source-unverified')
            and args.figma_access == 'allowed' and args.workspace):
        from figma_control import setup_status
        setup = setup_status(args.workspace)
        if not setup['ready_for_work']:
            result['next_action'] = setup['next_action']
            result['guidance'] = setup['guidance']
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
