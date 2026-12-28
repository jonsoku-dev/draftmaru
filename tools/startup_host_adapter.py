"""Host adapter for plugin_startup: Marketplace, Git release verification, and native workspace probes."""
from contextlib import nullcontext
import functools
import io
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tarfile
import threading

import host_versions
import other_host_install

# Codex 0.180.0 downloads its remote plugin catalog before it lists plugins. A Codex that refuses this name is asked for each marketplace instead.
NO_REMOTE_CATALOG = ('-c', 'features.remote_plugin=false')


def one_at_a_time(update):
    """Another chat can find the same release at the same moment. Its check waits here, and then takes what the first one installed.
    A failed update keeps its copies only while the host may need them."""
    @functools.wraps(update)
    def locked(self, candidate, inventory):
        updates, source_bytes = self.updates(create=True), self._facade().source_bytes
        with self._facade().workspace.locked(updates):
            earlier, here = set(updates.iterdir()), Path.cwd()
            if here.is_relative_to(self.installed_root.resolve()):
                # Codex deletes this folder, and then none of its commands starts here, so the plugin would stay removed.
                os.chdir(updates)
            try:
                return self.installed_meanwhile(candidate, inventory) or update(self, candidate, inventory)
            except BaseException:
                kept = self.recovery
                if kept and 'old_source' not in kept and source_bytes(inventory['installedPath']) == source_bytes(kept['recovery_source']):
                    kept = self.recovery = None  # The marketplace did not change, and the installed package is complete.
                if kept is None:
                    for folder in set(updates.iterdir()) - earlier:
                        shutil.rmtree(folder, ignore_errors=True)
                raise
            finally:
                if here.is_dir():
                    os.chdir(here)
    return locked


STOPS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)


def ignore_stops():
    if threading.current_thread() is threading.main_thread():  # Python allows it nowhere else.
        for number in STOPS:
            signal.signal(number, signal.SIG_IGN)


def undone_when_stopped(update):
    """Ctrl+C, a closed terminal and a timeout of the host reach the update as KeyboardInterrupt, so that it can put the plugin back."""
    def stop(*_):
        ignore_stops()  # A second one must not cut off the restore of the first, or the commands that it runs.
        raise KeyboardInterrupt

    @functools.wraps(update)
    def guarded(*args):
        if threading.current_thread() is not threading.main_thread():
            return update(*args)
        before = {number: signal.getsignal(number) for number in STOPS}
        try:
            for number in STOPS:
                if before[number] != signal.SIG_IGN:  # nohup ignores SIGHUP on purpose.
                    signal.signal(number, stop)
            return update(*args)
        finally:
            for number, handler in before.items():
                signal.signal(number, handler)
    return guarded


class HostAdapter:
    """plugin_startup.HostAdapter adds _facade(), which gives this class the names of its own module."""

    def __init__(self, *, authority_url=None, runner=subprocess.run, installed_root=None):
        ps = self._facade()
        self.authority_url = authority_url
        self.runner = runner
        self.installed_root = Path(ps.ROOT if installed_root is None else installed_root)
        self.name = ps.package_identity(self.installed_root)[0]
        self.recovery = None
        self.native_root = self.installed_root
        self.temporary = None
        self.recovery_scope = None
        self.file_key = None
        self.review_file = None

    def command(self, args, *, stage='host-command', cwd=None, raw=False, timeout=120, env=None):
        def failure(kind, action, stderr=None, **fields):
            domain, retry_scope = self._facade()._diagnostic_domain(stage, stderr)
            return self._facade().ExceptionStatus('offline-auth-or-host-unavailable',
                                   {'stage': stage, 'kind': kind, 'domain': domain, 'retry_scope': retry_scope,
                                    'action': action, **fields})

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
            elif stage in {'codex-plugin-list', 'codex-marketplace-list'} and self._facade()._is_broken_marketplace_stderr(reply.stderr):
                action = ('One or more configured Codex marketplaces failed to load (missing supported manifest). '
                          'Run startup check from the installed Codex plugin root or repair/remove the broken marketplace, then rerun check.')
            elif stage.startswith('codex-') and self._facade()._is_auth_failure_stderr(reply.stderr):
                action = 'Codex CLI authentication or account access failed for this plugin operation. Sign in and rerun check.'
            elif stage.startswith('codex-'):
                note = host_versions.codex_note()
                action = note if 'too old' in note else (
                    'Codex CLI plugin operation failed. Run from the installed Codex plugin root or inspect configured marketplaces, then rerun check.')
            else:
                action = 'Verify the local inputs and permissions for this stage, then rerun check.'
            raise failure('command-failed', action, stderr=reply.stderr, exit_code=reply.returncode)
        if raw:
            return reply.stdout
        try:
            value = json.loads(reply.stdout)
            if not isinstance(value, dict):
                raise self._facade().ExceptionStatus('unsupported-host-response')
            return value
        except (ValueError, UnicodeError):
            raise self._facade().ExceptionStatus('unsupported-host-response') from None

    def git(self, *args, stage, cwd=None):
        return self.command(['git', *args], stage=stage, cwd=cwd, raw=True).decode().rstrip('\r\n')

    def codex_config(self, home):
        import tomllib
        try:
            with (home / 'config.toml').open('rb') as stream:
                return tomllib.load(stream)
        except FileNotFoundError:
            return {}
        except (OSError, ValueError):
            raise self._facade().ExceptionStatus('unsupported-host-response') from None

    def scoped_listing(self, error, home, config):
        """Ask each marketplace on its own when one broken marketplace fails the whole-host lists."""
        cache = home / 'plugins/cache'
        try:
            own, plugin, _version = self.installed_root.resolve().relative_to(cache).parts
        except ValueError:
            diag = error.diagnostic or {}
            if (self.installed_root / '.git').exists() and (
                    'missing supported manifest' in diag.get('action', '')
                    or diag.get('kind') == 'command-timeout'):
                detail = ('whole-host Codex plugin listing timed out.'
                          if diag.get('kind') == 'command-timeout'
                          else 'whole-host Codex plugin listing also failed due to an unrelated broken marketplace.')
                raise self._facade().ExceptionStatus('development-checkout', {
                    'stage': diag.get('stage', 'codex-plugin-list'),
                    'kind': 'development-checkout',
                    'domain': 'codex-host',
                    'retry_scope': 'installed-plugin-root',
                    'action': 'Run plugin_startup.py from the installed Codex plugin root rather than a Git checkout; ' + detail,
                }) from None
            raise error from None
        if plugin != self.name:
            raise error
        try:
            cached = {path.name for path in cache.iterdir() if path.is_dir()}
        except OSError:
            raise self._facade().ExceptionStatus('unsupported-host-response') from None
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
                    raise self._facade().ExceptionStatus('ambiguous-installed-package')
                continue
            # Nothing here points to a copy in the others, so a remote one that does not answer must not hold up every start.
            needed = name == own or may_hold_copy(name)
            try:
                rows += self.command(['codex', *([] if needed else NO_REMOTE_CATALOG), 'plugin', 'list', '--marketplace', name, '--json'],
                                     stage='codex-plugin-list', timeout=120 if needed else 5).get('installed', [])
            except self._facade().ExceptionStatus as failure:
                if name == own or failure.diagnostic is None:
                    raise
                if may_hold_copy(name):
                    unreadable.append(name)
                    kind = failure.diagnostic.get('kind')
        if unreadable:
            raise self._facade().ExceptionStatus('offline-auth-or-host-unavailable', {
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

    def catalog_path(self, root):
        """The catalog Codex 0.177.4 reads in a marketplace folder: the first of these that exists."""
        names = (self._facade().CATALOG, '.agents/plugins/api_marketplace.json', '.claude-plugin/marketplace.json', '.cursor-plugin/marketplace.json')
        return Path(root) / next((name for name in names if (Path(root) / name).is_file()), names[0])

    def cached_copy(self, folder, plugin=None):
        try:
            os.lstat(folder / (plugin or self.name))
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
            except self._facade().ExceptionStatus:
                same = False
            candidates = [snapshot] if same else []
        for root in candidates:
            try:
                descriptor = self._facade().workspace.read(self.catalog_path(root), limit=self._facade().CATALOG_BYTES)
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
        raise self._facade().ExceptionStatus('unknown-source', {'stage': 'codex-marketplace-root', 'action':
            f'Codex did not report a marketplace folder whose catalog lists {self.name}. Repair the broken marketplaces '
            'so `codex plugin marketplace list --json` succeeds, then rerun check.'})

    def loaded_copies(self, home, config):
        """Marketplaces whose copy Codex 0.177.4 loads: an enabled config entry and a cache folder.
        Codex keeps loading such a copy after its marketplace is removed, when no plugin list reports it."""
        copies, plugin = set(), self.name
        for key, entry in config.get('plugins', {}).items():
            market = key.removeprefix(plugin + '@')
            if (market != key and not (isinstance(entry, dict) and entry.get('enabled') is False)
                    and self.cached_copy(home / 'plugins/cache' / market, plugin)):
                copies.add(market)
        return copies

    def inventory(self):
        home = Path(os.environ.get('CODEX_HOME') or Path.home() / '.codex').expanduser().resolve()
        config = self.codex_config(home)
        if (other := other_host_install.find(self, home, config)) is not None:
            return other
        try:
            listings = self.command(['codex', *NO_REMOTE_CATALOG, 'plugin', 'list', '--json'], stage='codex-plugin-list', timeout=15)
            markets = self.command(['codex', 'plugin', 'marketplace', 'list', '--json'], stage='codex-marketplace-list', timeout=15)
        except self._facade().ExceptionStatus as error:
            # Codex fails or stalls both whole-host lists when any registered marketplace is broken.
            if (error.diagnostic or {}).get('kind') not in {'command-failed', 'command-timeout'}:
                raise
            listings, markets = self.scoped_listing(error, home, config)
        rows = listings.get('installed', [])
        matches = [row for row in rows if row.get('name') == self.name and row.get('installed') is True]
        # Codex does not load a disabled copy, so trying another marketplace only takes disabling the first one.
        matches = [row for row in matches if row.get('enabled') is not False] or matches
        if len(matches) != 1:
            copies = sorted(str(row.get('pluginId')) for row in matches)
            raise self._facade().ExceptionStatus('ambiguous-installed-package', {
                'stage': 'codex-plugin-list', 'kind': 'several-copies', 'copies': copies,
                'action': f'Codex loads more than one copy: {", ".join(copies)}. Keep one, remove each other copy with '
                          '`codex plugin remove NAME@MARKETPLACE`, then rerun check.'} if copies else None)
        row = matches[0]
        name = row['marketplaceName']
        if not isinstance(name, str) or not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}', name) or row.get('pluginId') != self.name + '@' + name:
            raise self._facade().ExceptionStatus('ambiguous-installed-package')
        others = sorted(self.loaded_copies(home, config) - {name})
        if any(not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}', other) for other in others):
            raise self._facade().ExceptionStatus('ambiguous-installed-package')
        if others:
            raise self._facade().ExceptionStatus('ambiguous-installed-package', {
                'stage': 'codex-plugin-config', 'kind': 'unlisted-copy', 'marketplaces': others,
                'action': f'Codex also loads {self.name} from marketplace {", ".join(others)}, which no plugin list reports. '
                          f'Remove that copy with `codex plugin remove {self.name}@{others[0]}`, then rerun check.'})
        found = [market for market in markets.get('marketplaces', []) if market.get('name') == name]
        if len(found) != 1:
            raise self._facade().ExceptionStatus('unknown-source')
        market = found[0]
        descriptor = self._facade().workspace.read(self.catalog_path(market['root']), limit=self._facade().CATALOG_BYTES)
        declared = descriptor.get('plugins', [])
        shared = len(declared) != 1 or declared[0].get('name') != self.name or len([r for r in rows if r.get('marketplaceName') == name]) != 1
        entries = [entry for entry in declared if entry.get('name') == self.name]
        if descriptor.get('name') != name or len(entries) != 1:
            raise self._facade().ExceptionStatus('unknown-source')
        version = self._facade().package(self.installed_root, self.name)
        if version != row.get('version'):
            raise self._facade().ExceptionStatus('installed-version-unverified')
        if (self.installed_root / '.git').exists():
            # Codex can copy .git into the cache when the plugin is the whole marketplace.
            try:
                self.verify_installed_path({'marketplace':name, 'version':version,
                                            'host_installed_path':row.get('installedPath')})
            except self._facade().ExceptionStatus:
                raise self._facade().ExceptionStatus('development-checkout') from None
        recorded = market.get('marketplaceSource', {})
        origin = recorded.get('source') if recorded.get('sourceType') == 'git' else None
        provenance = Path(market['root']) / '.draftmaru-source.json'
        if origin is None and provenance.exists():
            saved = self._facade().workspace.read(provenance, private=True, limit=4096)
            if set(saved) != {'schema', 'authority', 'tag', 'sha'} or saved['schema'] != 'draftmaru-startup-source-v1':
                raise self._facade().ExceptionStatus('unknown-source')
            if not isinstance(saved['tag'], str) or saved['tag'].removeprefix('v') != version or not isinstance(saved['sha'], str) or not re.fullmatch(r'[a-f0-9]{40,64}', saved['sha']):
                raise self._facade().ExceptionStatus('unknown-source')
            origin = self._facade().authority(saved['authority'])
        recovery_record = Path(market['root']).parent / 'recovery.json'
        if origin is None and recovery_record.exists():
            saved = self._facade().workspace.read(recovery_record, private=True, limit=8192)
            if (saved.get('schema') != 'draftmaru-startup-recovery-v1' or saved.get('name') != self.name or
                    saved.get('version') != version or saved.get('marketplace') != name or
                    saved.get('source_type') != 'local' or
                    Path(saved.get('recovery_source', '')).resolve() != Path(market['root']).resolve() or
                    saved.get('source_sha256') != self._facade().workspace.digest(self._facade().workspace.encode(self._facade().source_bytes(market['root'])))):
                raise self._facade().ExceptionStatus('unknown-source')
            origin = self._facade().authority(saved['authority'])
        if origin is None and recorded.get('sourceType') == 'local':
            root = Path(market['root']).resolve()
            if (root / '.git').exists() and Path(recorded['source']).resolve() == root:
                try:
                    origin = self._facade().authority(self.git('config', '--get', 'remote.origin.url', cwd=root, stage='git-marketplace-origin'))
                except self._facade().ExceptionStatus:
                    pass  # no git, no origin, or a file or http origin: the release source stays unverified
        return {'installedPath': str(self.installed_root), 'version': version, 'marketplace': name,
                'marketplace_root': market['root'], 'authority': origin, 'registered_source':recorded.get('source'), 'shared': shared,
                'package_source': entries[0].get('source'), 'catalog_entry': entries[0], 'enabled': row.get('enabled'),
                'host_installed_path':row.get('installedPath'),
                'marketplace_ref': recorded.get('ref'),
                'user_ref': self.user_ref(name, origin, config) if recorded.get('sourceType') == 'git' else None,
                'release_provenance': provenance.exists(), 'pin': None, 'source_type': recorded.get('sourceType')}

    def update_records(self, name):
        """What this updater recorded about its updates of a marketplace, the newest first."""
        records = []
        for path in self.updates().glob('recovery-*/recovery.json'):
            try:
                saved = self._facade().workspace.read(path, private=True, limit=8192)
                if saved['marketplace'] == name and self._facade().authority(saved['authority']):
                    records.append((path.stat().st_mtime_ns, saved))
            except (OSError, ValueError, KeyError, TypeError):
                continue
        return [saved for _, saved in sorted(records, key=lambda row: row[0], reverse=True)]

    def user_ref(self, name, origin, config):
        """The --ref of a Git marketplace, unless this updater set it to the release it installed."""
        # Codex 0.177.4 keeps the ref in its config and omits it from marketplace list.
        ref = config.get('marketplaces', {}).get(name, {}).get('ref')
        for saved in self.update_records(name) if ref else ():
            try:
                if (saved['authority'] == self._facade().authority(origin) and
                        ref.removeprefix('v') == self._facade().package(saved['candidate_source'], self.name)):
                    return None
            except (OSError, ValueError, KeyError, TypeError):
                continue
        return ref

    def verify_installed_path(self, inventory):
        reported = inventory.get('host_installed_path')
        if reported is None:
            home = Path(os.environ.get('CODEX_HOME') or Path.home() / '.codex').expanduser()
            if not home.is_absolute():
                raise self._facade().ExceptionStatus('installed-path-unverified')
            expected = home.resolve() / 'plugins/cache' / inventory['marketplace'] / self.name / inventory['version']
            # Fallback is the verified Codex cache layout. Redirected entries need a host receipt.
            if expected.resolve() != expected:
                raise self._facade().ExceptionStatus('installed-path-unverified')
        elif isinstance(reported, str) and Path(reported).is_absolute():
            expected = Path(reported)
        else:
            raise self._facade().ExceptionStatus('installed-path-unverified')
        if not expected.is_dir() or self.installed_root.resolve() != expected.resolve():
            raise self._facade().ExceptionStatus('installed-path-unverified', {
                'action':'Run require from the installedPath returned for this Codex plugin and marketplace.'})

    def verified_catalog_entry(self, inventory):
        name = inventory['marketplace']
        root = Path(inventory['marketplace_root']).resolve()
        registered = inventory['registered_source']
        reason = self._facade().ExceptionStatus('registered-catalog-unverified', {'action':
            'Refresh the registered organization catalog and rerun require.'})
        ref = inventory.get('marketplace_ref')
        if inventory['source_type'] == 'local':
            if (Path(registered).resolve() != root or not (root / '.git').exists()
                    or Path(self.git('rev-parse', '--show-toplevel', cwd=root, stage='git-catalog-root')) != root):
                raise reason
            catalog = self._facade().authority(self.git('config', '--get', 'remote.origin.url', cwd=root, stage='git-catalog-origin'))
        elif inventory['source_type'] == 'git':
            catalog = self._facade().authority(registered)
            # Some hosts omit the configured registry ref from marketplace list.
            import tomllib
            config_path = Path(os.environ.get('CODEX_HOME') or Path.home() / '.codex') / 'config.toml'
            if config_path.is_file():
                with config_path.open('rb') as stream:
                    config = tomllib.load(stream).get('marketplaces', {}).get(name)
                if config is not None:
                    if config.get('source_type') != 'git' or self._facade().authority(config.get('source')) != catalog:
                        raise reason
                    if ref and config.get('ref') and ref != config['ref']:
                        raise reason
                    ref = ref or config.get('ref')
        else:
            raise reason
        if ref is not None and (not isinstance(ref, str) or not re.fullmatch(r'[a-zA-Z0-9_][a-zA-Z0-9_./-]*', ref)):
            raise reason
        with self._facade().tempfile.TemporaryDirectory(prefix='draftmaru-catalog-') as tmp:
            self.git('init', '--bare', tmp, stage='git-catalog-init')
            self.git('fetch', '--depth=1', '--no-tags', f'--filter=blob:limit={self._facade().CATALOG_BYTES + 1}', catalog, ref or 'HEAD',
                     cwd=tmp, stage='git-catalog-fetch')
            blob = 'FETCH_HEAD:' + self.catalog_path(root).relative_to(root).as_posix()
            if int(self.git('cat-file', '-s', blob, cwd=tmp, stage='git-catalog-size')) > self._facade().CATALOG_BYTES:
                raise reason
            remote = json.loads(self.command(['git', 'cat-file', 'blob', blob], cwd=tmp, raw=True, stage='git-catalog-entry'))
        entries = [row for row in remote.get('plugins', []) if row.get('name') == self.name]
        if remote.get('name') != name or entries != [inventory['catalog_entry']]:
            raise reason
        return entries[0]

    def catalog_subpath(self, external):
        """Package folder inside the repository that a catalog entry names."""
        subpath = Path('.')
        if external['source'] == 'git-subdir':
            raw_path = external.get('path')
            if not isinstance(raw_path, str) or '\x00' in raw_path or '\\' in raw_path:
                raise self._facade().ExceptionStatus('unsupported-catalog-source')
            subpath = Path(raw_path)
            if subpath == Path('.') or subpath.is_absolute() or '..' in subpath.parts or '.git' in subpath.parts:
                raise self._facade().ExceptionStatus('unsupported-catalog-source')
        allowed = {'source', 'url', 'ref', 'sha'} | ({'path'} if external['source'] == 'git-subdir' else set())
        if set(external) - allowed:
            raise self._facade().ExceptionStatus('unsupported-catalog-source')
        return subpath

    def release_tree(self, url, ref, sha=None, subpath=Path('.')):
        """Fetch one commit into a private folder; returns its bare repository and the unpacked files."""
        self.discard()
        directory = Path(self._facade().tempfile.mkdtemp(prefix='draftmaru-release-'))
        self.temporary = directory
        os.chmod(directory, 0o700)
        repo = directory / 'repo'
        self.command(['git', 'init', '--bare', str(repo)], stage='git-release-init', raw=True)
        self.command(['git', '-C', str(repo), 'fetch', '--depth=1', url, ref], stage='git-release-fetch', raw=True)
        if sha is not None and self.git('-C', str(repo), 'rev-parse', 'FETCH_HEAD^{commit}', stage='git-release-verify') != sha:
            raise self._facade().ExceptionStatus('release-changed-during-check')
        paths = ['--', ':(literal)' + subpath.as_posix()] if subpath != Path('.') else []
        archive = self.command(['git', '-C', str(repo), 'archive', '--format=tar', 'FETCH_HEAD', *paths], stage='git-release-archive', raw=True)
        release = directory / 'release'
        release.mkdir(mode=0o700)
        with tarfile.open(fileobj=io.BytesIO(archive)) as stream:
            for member in stream.getmembers():
                path = Path(member.name)
                if path.is_absolute() or '..' in path.parts or not (member.isfile() or member.isdir()):
                    raise self._facade().ExceptionStatus('unsafe-source')
            stream.extractall(release, filter='data')
        return repo, release

    def own_copy(self, inventory):
        """File names this install should hold: the commit its catalog pins, else the copy in its own marketplace.
        None when that is another version, a moving branch or out of reach."""
        entry = inventory.get('package_source')
        try:
            if isinstance(entry, dict) and entry.get('source') in ('url', 'git-subdir'):
                url, sha = self._facade().authority(entry.get('url')), str(entry.get('sha'))
                # The original never moves a release tag; another repository may, so only a full SHA pins it.
                tag = re.fullmatch(r'(?:refs/tags/)?(v?[0-9]+\.[0-9]+\.[0-9]+)', str(entry.get('ref')))
                if re.fullmatch(r'[a-f0-9]{40}|[a-f0-9]{64}', sha):
                    ref = sha
                elif tag and self._facade().canonical_source(url):
                    ref = 'refs/tags/' + tag[1]
                else:
                    return None
                subpath = self.catalog_subpath(entry)
                folder = self.release_tree(url, ref, subpath=subpath)[1] / subpath
            else:
                folder = Path(inventory['marketplace_root']) / (entry.get('path') if isinstance(entry, dict) else entry)
            if self._facade().package(folder, self.name) != inventory['version']:
                return None
            names = self._facade().source_names(folder)
            if inventory.get('source_type') == 'local':
                # A file the user added to the folder after installing was never part of the install.
                copied = (Path(inventory['installedPath']) / '.codex-plugin/plugin.json').stat().st_ctime_ns
                names = {name for name in names if (folder / name).stat().st_ctime_ns <= copied}
            return names
        except (OSError, ValueError, KeyError, TypeError, AttributeError, tarfile.TarError):
            return None

    def verify_own_copy(self, inventory):
        """Block an incomplete install of another distributor's package. Changed contents are the distributor's choice."""
        missing = sorted((self.own_copy(inventory) or set()) - self._facade().source_names(inventory['installedPath']))
        if missing:
            raise self._facade().ExceptionStatus('installed-files-missing', {
                'stage': 'installed-files', 'kind': 'files-missing', 'count': len(missing), 'files': missing[:5],
                'action': 'The installed package is incomplete. '
                          + self._facade().repair_action(f'{self.name}@{inventory["marketplace"]}', inventory.get('host'))})

    def origin_matches(self, source, trusted):
        """The address in the clone, or the one that a url.insteadOf rule of Git makes of it, is the trusted one."""
        for command in (('config', '--get', 'remote.origin.url'), ('remote', 'get-url', 'origin')):
            try:
                if self._facade().authority(self.git(*command, stage='git-source-origin', cwd=source)) == trusted:
                    return True
            except self._facade().ExceptionStatus as error:
                if error.diagnostic:  # Git itself failed. Without one, the address is only not usable as a source.
                    raise
        return False

    def candidate(self, source, inventory):
        if inventory.get('host'):
            raise self._facade().ExceptionStatus('installed-by-other-host')
        expected_authority = None
        if self.authority_url is not None:
            try:
                expected_authority = self._facade().authority(self.authority_url)
            except self._facade().ExceptionStatus:
                raise self._facade().ExceptionStatus('source-authority-mismatch') from None
        trusted = self._facade().authority(inventory.get('authority'))
        if expected_authority is not None and trusted != expected_authority:
            raise self._facade().ExceptionStatus('source-authority-mismatch')
        external = inventory.get('package_source')
        split = isinstance(external, dict) and external.get('source') in ('url', 'git-subdir')
        if split:
            entry = self.verified_catalog_entry(inventory)
            external = entry['source']
            trusted = self._facade().authority(external.get('url'))
            subpath = self.catalog_subpath(external)
        if source is not None:
            source = Path(source).resolve()
            if self.git('status', '--porcelain', '--untracked-files=all', stage='git-source-status', cwd=source):
                raise self._facade().ExceptionStatus('dirty-development-source')
            if not self.origin_matches(source, trusted):
                raise self._facade().ExceptionStatus('source-authority-mismatch')
        # Resolve remote release tags without modifying the caller's checkout or cache.
        refs = self.git('ls-remote', '--tags', trusted, stage='git-release-tags')
        try:
            stable = self._facade().fork_release_policy.latest_stable(refs)
        except self._facade().fork_release_policy.PolicyError as error:
            raise self._facade().ExceptionStatus(str(error)) from None
        version, tag, sha = stable['version'], stable['tag'], stable['sha']
        if split:
            pinned_version, ref = entry.get('version'), external.get('ref')
            if ((pinned_version is None and ref is None) or external.get('sha') != sha
                    or ('version' in entry and pinned_version != version)
                    or ('ref' in external and ref not in (tag, 'refs/tags/' + tag))):
                raise self._facade().ExceptionStatus('catalog-release-pin-mismatch', {'latest_tag':tag, 'action':
                    'Strict source checks need a catalog entry with the latest plugin release version and its full commit SHA.'})
        stable_version = tuple(map(int, version.split('.')))
        installed_version = tuple(map(int, re.split(r'[-+]', inventory['version'])[0].split('.')))
        if stable_version < installed_version:
            raise self._facade().ExceptionStatus('installed-newer-than-release')
        candidate = {'source': str(source), 'authority': trusted, **stable,
                     'release_commits': sorted({line.split()[0] for line in refs.split('\n') if line.strip()})}
        try:
            repo, release = self.release_tree(trusted, 'refs/tags/' + tag, sha, subpath if split else Path('.'))
        except self._facade().ExceptionStatus as error:
            if stable_version > installed_version and (error.diagnostic or {}).get('stage') == 'git-release-fetch':
                diagnostic = dict(error.diagnostic or {})
                diagnostic['update_required'] = True
                raise self._facade().ExceptionStatus(str(error), diagnostic) from None
            raise
        if split:
            release /= subpath
            if self._facade().package(release, self.name) != version:
                raise self._facade().ExceptionStatus('release-manifest-mismatch')
            return {**candidate, 'snapshot_marked':self._facade().fork_release_policy.snapshot_marker(repo, sha, subpath),
                    'git_source':subpath == Path('.'), 'path':str(release), 'package_path':subpath.as_posix(), 'bytes':self._facade().source_bytes(release),
                    'split_catalog':True, 'marketplace_entry':entry}
        descriptor_path = self.catalog_path(release)
        descriptor = self._facade().workspace.read(descriptor_path, limit=self._facade().CATALOG_BYTES)
        rows = [row for row in descriptor.get('plugins', []) if row.get('name') == self.name]
        if descriptor.get('name') != inventory['marketplace'] or len(rows) != 1:
            raise self._facade().ExceptionStatus('release-marketplace-mismatch')
        entry = rows[0].get('source')
        if not isinstance(entry, dict) or entry.get('source') != 'local' or not isinstance(entry.get('path'), str):
            raise self._facade().ExceptionStatus('release-marketplace-mismatch')
        if inventory.get('shared') and entry != inventory.get('package_source'):
            raise self._facade().ExceptionStatus('release-marketplace-mismatch')
        subpath = Path(entry['path'])
        if not entry['path'] or subpath.is_absolute() or '..' in subpath.parts:
            raise self._facade().ExceptionStatus('release-marketplace-mismatch')
        if not inventory.get('shared') and (len(descriptor['plugins']) != 1 or subpath != Path('.')):
            raise self._facade().ExceptionStatus('release-marketplace-mismatch')
        release = release / subpath
        if self._facade().package(release, self.name) != candidate['version']:
            raise self._facade().ExceptionStatus('release-manifest-mismatch')
        marker = (subpath / self._facade().fork_release_policy.SNAPSHOT_MARKER).as_posix()
        marked = bool(self.command(['git', '--no-replace-objects', '-C', str(repo), 'ls-tree', sha, '--',
                                    ':(literal)' + marker], stage='git-snapshot-marker', raw=True))
        if marked:
            candidate['git_source'] = subpath == Path('.')
        if marked and inventory.get('source_type') != 'git':
            registered = inventory.get('registered_source')
            root = Path(inventory['marketplace_root']).resolve()
            if (not registered or Path(registered).resolve() != root or not (root / '.git').exists() or
                    self._facade().authority(self.git('config', '--get', 'remote.origin.url', cwd=root, stage='git-marketplace-origin')) != trusted):
                raise self._facade().ExceptionStatus('snapshot-organization-unverified', {'action':
                    'Register the organization Git marketplace or a local Git checkout with its verified origin.'})
            candidate['registered_git_root'] = root
        expected = None
        if inventory.get('source_type') != 'git' and not inventory.get('shared'):
            needs_receipt = inventory.get('release_provenance', True) or candidate['version'] != inventory['version']
            if not needs_receipt:
                expected = self._facade().source_bytes(release)
                needs_receipt = expected != self._facade().source_bytes(inventory['installedPath'])
            if needs_receipt:
                receipt = self._facade().workspace.encode({'schema':'draftmaru-startup-source-v1', 'authority':trusted, 'tag':tag, 'sha':sha})
                if marked:
                    if (release / '.draftmaru-source.json').exists():
                        raise self._facade().ExceptionStatus('snapshot-source-receipt-conflict')
                    candidate['source_receipt'] = receipt
                self._facade().workspace.atomic(release / '.draftmaru-source.json', receipt)
                if expected is not None:
                    expected['.draftmaru-source.json'] = self._facade().workspace.digest(receipt)
        if expected is None:
            expected = self._facade().source_bytes(release)
        return {**candidate, 'snapshot_marked':marked, 'path':str(release), 'package_path':subpath.as_posix(), 'bytes':expected,
                'descriptor_sha256':self._facade().workspace.digest(descriptor_path.read_bytes()), 'marketplace_entry':rows[0]}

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
        except self._facade().ExceptionStatus:
            return ['local-state-unreadable']  # never overwrite what could not be checked
        return []

    def verify_upstream(self, candidate):
        try:
            proof = self._facade().fork_release_policy.verify_tagged(self.temporary / 'repo', candidate)
            if proof.get('provenanceMode') == 'keyless-snapshot':
                candidate['snapshot_proof'] = proof
            return proof
        except self._facade().fork_release_policy.PolicyError as error:
            raise self._facade().ExceptionStatus(str(error), {'action':
                'Verify canonical release access and the registered source of the package.'}) from None

    def snapshot_git_metadata(self, root, candidate):
        root = Path(root).resolve()
        dotgit = root / '.git'
        if not candidate.get('git_source') or not os.path.lexists(dotgit):
            return False
        failure = self._facade().ExceptionStatus('installed-snapshot-repository-unverified')
        if dotgit.is_symlink():
            raise failure
        fields = self.git('--no-replace-objects', 'rev-parse', '--path-format=absolute', '--absolute-git-dir',
                          '--show-toplevel', '--git-common-dir', 'HEAD^{commit}', stage='snapshot-installed-git', cwd=root).splitlines()
        if len(fields) != 4 or Path(fields[1]) != root or fields[3] != candidate['sha']:
            raise failure
        identity = self.git('config', '--get', 'remote.origin.url', stage='snapshot-installed-origin', cwd=root)
        if self._facade().fork_release_policy.organization_identity(identity) != candidate['snapshot_proof']['organization']:
            raise failure
        git_dir, common = Path(fields[0]), Path(fields[2])
        if dotgit.is_dir() and git_dir == common == dotgit:
            return True
        if (root != candidate.get('registered_git_root') or not dotgit.is_file()
                or git_dir != git_dir.resolve() or git_dir.parent != common / 'worktrees'):
            raise failure
        pointer = self._facade().workspace.regular(dotgit, limit=4096).read_bytes()
        prefix = b'gitdir: '
        backlink = self._facade().workspace.regular(git_dir / 'gitdir', limit=4096).read_bytes().rstrip(b'\n')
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
            actual = self._facade().fork_release_policy.snapshot_proof(root, {'version':proof['version'], 'sha':proof['commit'],
                'tag':proof['tag']}, candidate['sha'], candidate['snapshot_evidence'], **options)
            if actual != proof:
                raise self._facade().ExceptionStatus('installed-snapshot-unverified')

    def verify_registered_target(self, candidate, inventory):
        root = Path(inventory['marketplace_root']).resolve()
        descriptor = self._facade().workspace.read(self.catalog_path(root), limit=self._facade().CATALOG_BYTES)
        name = inventory['marketplace']
        rows = [row for row in descriptor.get('plugins', []) if row.get('name') == self.name]
        expected = candidate['marketplace_entry']
        if candidate.get('split_catalog'):
            if descriptor.get('name') != name or rows != [expected]:
                raise self._facade().ExceptionStatus('registered-marketplace-target-stale')
            return
        target = root / expected['source']['path']
        if (descriptor.get('name') == name and rows == [expected] and target.resolve() == target and
                self._facade().source_bytes(target) == candidate['bytes']):
            self.verify_snapshot_install(target, candidate)
            return
        action = (f'Have the marketplace administrator coordinate codex plugin marketplace upgrade {name} '
                  'with other installed plugins, then rerun require.' if inventory['source_type'] == 'git' else
                  f'Update the registered local {name} marketplace target to the verified release, then rerun require.')
        raise self._facade().ExceptionStatus('registered-marketplace-target-stale', {'action':action})

    def discard(self):
        if self.temporary is not None:
            shutil.rmtree(self.temporary)
            self.temporary = None

    def updates(self, *, create=False):
        """The private folder with the copies and records that an update keeps."""
        base = Path(os.environ.get('XDG_STATE_HOME') or Path.home() / '.local/state').expanduser()
        if not create:
            return base / self.name / 'plugin-updates'
        if not base.is_absolute():
            raise self._facade().ExceptionStatus('private-state-unverified')
        package_state = self._facade().workspace.private_dir(base / self.name, create=True)
        return self._facade().workspace.private_dir(package_state / 'plugin-updates', create=True)

    def retain(self, source, prefix, expected):
        directory = Path(self._facade().tempfile.mkdtemp(prefix=prefix, dir=self.updates(create=True)))
        snapshot = directory / 'source'
        shutil.copytree(source, snapshot, symlinks=True, ignore=shutil.ignore_patterns('.git'))
        for path in snapshot.rglob('*'):
            if not path.is_symlink():
                path.chmod(0o700 if path.is_dir() or path.stat().st_mode & 0o100 else 0o600)
        snapshot.chmod(0o700)
        if self._facade().package(snapshot, self.name) != self._facade().package(source, self.name) or self._facade().source_bytes(snapshot) != expected:
            raise self._facade().ExceptionStatus('retained-source-unverified')
        return directory, snapshot

    def verify_install(self, installed, candidate, inventory):
        target = self.name + '@' + inventory['marketplace']
        if (installed.get('pluginId') != target or installed.get('name') != self.name or
                installed.get('marketplaceName') != inventory['marketplace'] or
                installed.get('version') != candidate['version'] or not isinstance(installed.get('installedPath'), str)):
            raise self._facade().ExceptionStatus('installed-package-unverified')
        destination = Path(installed['installedPath'])
        installed_bytes = self._facade().source_bytes(destination)
        if self._facade().package(destination, self.name) != candidate['version'] or installed_bytes != candidate['bytes']:
            raise self._facade().ExceptionStatus('installed-bytes-unverified', self._facade().install_difference(installed_bytes, candidate['bytes']))
        self.verify_snapshot_install(destination, candidate)
        return destination

    def installed_meanwhile(self, candidate, inventory):
        """The release, when another startup check installed it after this one read the inventory. Otherwise None."""
        earlier = Path(inventory['installedPath'])
        folder = earlier.with_name(candidate['version'])
        if earlier != folder and earlier.exists():  # Codex removes the earlier version when it installs another one.
            return None
        market = inventory['marketplace']
        try:
            self.native_root = self.verify_install({'pluginId': self.name + '@' + market, 'name': self.name, 'marketplaceName': market,
                                                    'version': candidate['version'], 'installedPath': str(folder)}, candidate, inventory)
        except (OSError, ValueError, KeyError, TypeError):
            return None
        return {'status':'updated', 'version':candidate['version'], 'installedPath':str(folder)}

    @one_at_a_time
    def upgrade_catalog_plugin(self, candidate, inventory):
        def check_registered_install(adapter):
            current = adapter.inventory()
            if (current.get('enabled') is not True or
                    any(current.get(k) != inventory.get(k) for k in (
                        'marketplace', 'marketplace_root', 'registered_source', 'source_type', 'authority', 'marketplace_ref'))):
                raise self._facade().ExceptionStatus('registered-marketplace-target-stale')
            adapter.verify_installed_path(current)
            adapter.verify_registered_target(candidate, current)

        original = Path(inventory['installedPath'])
        _, backup = self.retain(original, 'shared-recovery-', self._facade().source_bytes(original))
        name = inventory['marketplace']
        self.recovery = {'recovery_source':str(backup), 'marketplace':name, 'version':inventory['version']}
        check_registered_install(self)
        installed = self.command(['codex', 'plugin', 'add', self.name + '@' + name, '--json'],
                                 stage='codex-catalog-plugin-add')
        destination = self.verify_install(installed, candidate, inventory)
        check_registered_install(type(self)(runner=self.runner, installed_root=destination))
        self.native_root = destination
        return {'status':'updated', 'version':candidate['version'], 'installedPath':str(destination),
                'authority':candidate['authority'], 'recovery':self.recovery}

    @one_at_a_time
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
            raise self._facade().ExceptionStatus('shared-marketplace-config-unverified', action) from None
        if ('.' in name or inventory['source_type'] != 'git' or config.get('source_type') != 'git' or
                inventory.get('marketplace_ref') or config.get('ref') or
                self._facade().authority(config.get('source')) != self._facade().authority(candidate['authority']) or
                Path(inventory['installedPath']).resolve().is_relative_to(root)):
            raise self._facade().ExceptionStatus('shared-marketplace-ref-or-source-unverified', action)
        entry = inventory['package_source']
        if not isinstance(entry, dict) or entry.get('source') != 'local' or not isinstance(entry.get('path'), str):
            raise self._facade().ExceptionStatus('release-marketplace-mismatch', action)
        path = Path(entry['path'])
        if not entry['path'] or path.is_absolute() or '..' in path.parts:
            raise self._facade().ExceptionStatus('release-marketplace-mismatch', action)
        # A real marketplace refresh also replaces installed caches. Refresh a private
        # host profile, then install one verified target using command-local overrides.
        with self._facade().tempfile.TemporaryDirectory(prefix='draftmaru-marketplace-') as tmp:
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
                raise self._facade().ExceptionStatus('shared-marketplace-refresh-unverified', action)
            snapshot = Path(refreshed[0]).resolve()
            if snapshot == stage or not snapshot.is_relative_to(stage):
                raise self._facade().ExceptionStatus('shared-marketplace-refresh-unverified', action)
            descriptor = self._facade().workspace.regular(self.catalog_path(snapshot), limit=self._facade().CATALOG_BYTES)
            plugin = snapshot / path
            if (plugin.resolve() != plugin or self._facade().workspace.digest(descriptor.read_bytes()) != candidate['descriptor_sha256'] or
                    self._facade().package(plugin, self.name) != candidate['version'] or self._facade().source_bytes(plugin) != candidate['bytes']):
                raise self._facade().ExceptionStatus('shared-marketplace-snapshot-mismatch', action)
            original = Path(inventory['installedPath'])
            _, backup = self.retain(original, 'shared-recovery-', self._facade().source_bytes(original))
            self.recovery = {'recovery_source':str(backup), 'marketplace':name, 'version':inventory['version']}
            installed = self.command(['codex', '-c', key+'.source_type="local"',
                                      '-c', key+'.source='+json.dumps(str(snapshot)),
                                      'plugin', 'add', self.name + '@' + name, '--json'],
                                     stage='codex-shared-plugin-add', cwd=stage)
        destination = self.verify_install(installed, candidate, inventory)
        self.native_root = destination
        return {'status':'updated', 'version':candidate['version'], 'installedPath':str(destination),
                'authority':candidate['authority'], 'recovery':self.recovery}

    @one_at_a_time
    @undone_when_stopped
    def upgrade(self, candidate, inventory):
        if inventory.get('shared'):
            raise self._facade().ExceptionStatus('shared-marketplace')
        if inventory.get('user_ref'):
            raise self._facade().ExceptionStatus('explicit-version-pin', {'latest_tag':candidate['tag'], 'action':
                'You registered this marketplace with --ref. Add it again without --ref to follow the latest release.'})
        if candidate.get('snapshot_marked') and inventory.get('source_type') == 'local':
            raise self._facade().ExceptionStatus('snapshot-local-update-requires-registered-git', {'action':
                'Update the registered local Git checkout to the organization release, reinstall from that checkout, and rerun require.'})
        release = Path(candidate['path'])
        expected = candidate['bytes']
        if self._facade().package(release, self.name) != candidate['version']:
            raise self._facade().ExceptionStatus('release-manifest-mismatch')
        if inventory.get('source_type') not in {'local', 'git'}:
            raise self._facade().ExceptionStatus('source-recovery-unverified')
        target = self.name + '@' + inventory['marketplace']
        old_root = Path(inventory['marketplace_root'])
        old_bytes = self._facade().source_bytes(old_root)
        if (self._facade().package(old_root, self.name) != inventory['version'] or
                self._facade().source_bytes(inventory['installedPath']) != old_bytes or self._facade().source_bytes(release) != expected):
            raise self._facade().ExceptionStatus('source-changed-before-update')
        descriptor = self._facade().workspace.read(self.catalog_path(old_root), limit=self._facade().CATALOG_BYTES)
        rows = descriptor.get('plugins', [])
        if (descriptor.get('name') != inventory['marketplace'] or len(rows) != 1 or
                rows[0].get('name') != self.name or rows[0].get('source') != {'source':'local', 'path':'./'}):
            raise self._facade().ExceptionStatus('source-recovery-unverified')
        if any(Path(name).name in {'compiler.key', 'connection.json', 'capability'} or '.control' in Path(name).parts for name in old_bytes):
            raise self._facade().ExceptionStatus('private-workspace-in-package')
        original_authority = self._facade().authority(inventory.get('authority') or candidate['authority'])
        original_ref = None
        if inventory['source_type'] == 'git':
            if (old_root / '.git').exists():
                if self.git('status', '--porcelain', '--untracked-files=all', '--', '.', ':(exclude)' + self._facade().HOST_RECORD,
                            stage='git-recovery-status', cwd=old_root):
                    raise self._facade().ExceptionStatus('source-recovery-unverified', {'action':
                        'Files in the marketplace folder that Codex keeps were changed, so the update stopped. To get a new copy, run '
                        'python3 -B tools/quick_setup.py --update, then start a new session.'})
                if self._facade().authority(self.git('config', '--get', 'remote.origin.url', stage='git-recovery-origin', cwd=old_root)) != original_authority:
                    raise self._facade().ExceptionStatus('source-authority-mismatch')
                original_ref = self.git('rev-parse', 'HEAD', stage='git-recovery-ref', cwd=old_root)
            else:
                provenance = old_root / '.draftmaru-source.json'
                if provenance.exists():
                    saved = self._facade().workspace.read(provenance, private=True, limit=4096)
                    if (saved.get('schema') == 'draftmaru-startup-source-v1' and
                            self._facade().authority(saved.get('authority')) == original_authority and
                            isinstance(saved.get('tag'), str) and saved['tag'].removeprefix('v') == inventory['version']):
                        original_ref = saved.get('sha')
            if not isinstance(original_ref, str) or not re.fullmatch(r'[a-f0-9]{40,64}', original_ref):
                raise self._facade().ExceptionStatus('exact-git-recovery-unavailable')
        recovery_root, snapshot = self.retain(old_root, 'recovery-', old_bytes)
        release_root, release = self.retain(release, 'release-', expected)
        recovery = {'old_source': str(old_root), 'recovery_source': str(snapshot),
                    'candidate_source': str(release), 'authority': original_authority,
                    'original_source_type':inventory['source_type'], 'original_ref':original_ref}
        self._facade().workspace.atomic(recovery_root / 'recovery.json', self._facade().workspace.encode({
            'schema':'draftmaru-startup-recovery-v1', 'name':self.name, 'version':inventory['version'],
            'marketplace':inventory['marketplace'], 'source_type':'local', **recovery,
            'source_sha256':self._facade().workspace.digest(self._facade().workspace.encode(old_bytes))}))
        self.recovery = recovery
        try:
            self.command(['codex', 'plugin', 'remove', target, '--json'], stage='codex-plugin-remove')
            self.command(['codex', 'plugin', 'marketplace', 'remove', inventory['marketplace'], '--json'], stage='codex-marketplace-remove')
            if inventory.get('source_type') == 'git':
                self.command(['codex', 'plugin', 'marketplace', 'add', candidate['authority'], '--ref', candidate['tag'], '--json'], stage='codex-marketplace-add')
            else:
                self.command(['codex', 'plugin', 'marketplace', 'add', str(release), '--json'], stage='codex-marketplace-add')
            installed = self.command(['codex', 'plugin', 'add', target, '--json'], stage='codex-plugin-add')
            destination = self.verify_install(installed, candidate, inventory)
        except (OSError, ValueError, KeyError, TypeError, KeyboardInterrupt) as error:
            ignore_stops()
            diagnostic = error.diagnostic if isinstance(error, self._facade().ExceptionStatus) else None
            if isinstance(error, KeyboardInterrupt):
                diagnostic = {'stage':'package-update', 'kind':'interrupted', 'action':
                    'The update was stopped before it was complete. To update, run python3 -B tools/quick_setup.py --update, '
                    'then start a new session.'}
            try:
                try:
                    self.command(['codex', 'plugin', 'marketplace', 'remove', inventory['marketplace'], '--json'], stage='codex-recovery-marketplace-remove')
                except (OSError, ValueError, KeyError, TypeError):
                    pass
                self.command(['codex', 'plugin', 'marketplace', 'add', str(snapshot), '--json'], stage='codex-recovery-marketplace-add')
                restored = self.command(['codex', 'plugin', 'add', target, '--json'], stage='codex-recovery-plugin-add')
                if restored.get('pluginId') == target and self._facade().package(restored['installedPath'], self.name) == inventory['version'] and self._facade().source_bytes(restored['installedPath']) == old_bytes:
                    self.recovery['restored_source_type'] = 'local'
                    del self.recovery['candidate_source']
                    # The marketplace now uses this recovery copy, so the release and the copy of an earlier failure have no user.
                    shutil.rmtree(release_root, ignore_errors=True)
                    if old_root.parent.name.startswith('recovery-') and old_root.parent.parent.resolve() == self.updates().resolve():
                        shutil.rmtree(old_root.parent, ignore_errors=True)
                    raise self._facade().ExceptionStatus('update-failed-restored-original', diagnostic) from None
            except self._facade().ExceptionStatus as error:
                if str(error) == 'update-failed-restored-original':
                    raise
            except (OSError, ValueError, KeyError, TypeError):
                pass
            raise self._facade().ExceptionStatus('update-failed-recovery-required', diagnostic) from None
        self.native_root = destination
        return {'status': 'updated', 'version': candidate['version'], 'installedPath': str(destination), 'source': str(release)}

    def native(self, path, apply, *, scoped=True):
        if self.native_root.resolve() != self._facade().ROOT.resolve():
            return self.command([sys.executable, '-B', str(self.native_root / 'tools/plugin_startup.py'),
                'native', '--workspace', str(path), '--figma-access', 'allowed', *([] if apply else ['--read-only'])],
                stage='native-startup-apply' if apply else 'native-startup-check', timeout=1800)
        with (self._facade().workspace.locked(path) if apply else nullcontext(self._facade().workspace.private_dir(path))) as root:
            _ep = self._facade().local_endpoint
            CONTROL_SCHEMA, FILE_KEY = _ep.CONTROL_SCHEMA, _ep.FILE_KEY
            file_key = self.file_key if scoped and not apply else None
            if file_key is not None and (not isinstance(file_key, str) or not FILE_KEY.fullmatch(file_key)):
                raise self._facade().ExceptionStatus('invalid-native-file-scope')

            def relevant(row):
                other = row.get('file_key') if isinstance(row, dict) else None
                return file_key is None or not isinstance(other, str) or not FILE_KEY.fullmatch(other) or other == file_key

            directory = root / '.control'
            if directory.exists():
                requests = self._facade().workspace.private_dir(directory) / 'requests'
                unresolved = []
                request_files = self._facade().workspace.private_dir(requests).glob('*.json') if requests.exists() else ()
                for request_path in request_files:
                    request = self._facade().workspace.read(request_path, private=True, limit=self._facade().workspace.MAX_REQUEST)
                    if not isinstance(request, dict) or request.get('schema') != CONTROL_SCHEMA:
                        raise ValueError('Invalid private control request')
                    if not relevant(request):
                        continue
                    if request.get('state') in {'pending', 'claimed'}:
                        raise self._facade().ExceptionStatus('active-or-uncertain-native-operation')
                    if request.get('state') == 'uncertain' and request.get('operation') != 'read':
                        unresolved.append(request)
                marker = directory / 'uncertainty.json'
                if marker.exists():
                    pending = self._facade().workspace.read(marker, private=True, limit=1_000_000)
                    if not isinstance(pending, dict) or pending.get('schema') != CONTROL_SCHEMA or not isinstance(pending.get('operations'), dict):
                        raise ValueError('Invalid private uncertainty marker')
                    unresolved = [row for row in pending['operations'].values() if relevant(row)]
                matching_read = (not apply and scoped and self.recovery_scope is not None and
                                 any(isinstance(row, dict) and
                                     (row.get('file_key'), row.get('page_id')) == self.recovery_scope
                                     for row in unresolved))
                if unresolved and not matching_read:
                    raise self._facade().ExceptionStatus('active-or-uncertain-native-operation')
            if file_key is None:
                self._facade().workspace.require_idle_publication(root)
            catalogue = self._facade().workspace.current(root, repair=apply)
            expected_runtime = self._facade().workspace.runtime_info(catalogue)
            kept = []
            for row in catalogue['tasks']:
                # A review task has no file of its own. Its run names one, and that one is compared with the approval.
                if self.review_file and row['fileKey'] and self._facade().workspace.digest(row['fileKey'].encode()) != self.review_file:
                    raise self._facade().ExceptionStatus('review-task-outside-approved-file')
                if row.get('kept_for') == expected_runtime['implementation']:
                    kept.append(row['key'])  # The server refuses to run it, and other work does not depend on it.
                    continue
                if 'generator_args' not in row or 'input_pins' not in row:
                    raise self._facade().ExceptionStatus('legacy-task-requires-admission')
                try:
                    self._facade().workspace.task_artifacts(root, row)
                except self._facade().workspace.StaleTaskInputsError as err:
                    raise self._facade().ExceptionStatus('stale-prepared-task-inputs', err.diagnostic) from None
            stale = {'stale_tasks': kept} if kept else {}
            if catalogue.get('runtime') == expected_runtime and all(row.get('generator_sha256') == expected_runtime['implementation']
                                                                    for row in catalogue['tasks'] if row['key'] not in kept):
                live = self._probe_live_runtime(root)
                if live is None:
                    return {
                        'status': 'files-current',
                        'loaded': 'unverified',
                        'server_online': False,
                        **stale,
                        'expected_generation': expected_runtime['generation'],
                        'action': 'Start local control serve if needed; do not re-register the existing workspace manifest.',
                    }
                from figma_control import readiness
                server = readiness()
                verified = (live.get('expected_native') == expected_runtime and
                            all(live.get(key) == server[key] for key in ('schema', 'protocol', 'version', 'implementation')))
                restart = None if verified else ('The control server is from another version. Restart it: python3 -B tools/quick_setup.py '
                                                 f'--skip-install --no-wait --workspace {shlex.quote(str(root))}')
                if live.get('native_status') == 'current-self-reported' and live.get('observed_native') == expected_runtime:
                    return {
                        **({'runtime': expected_runtime} if verified else
                           {'reason': 'control-server-build-unverified'}),
                        **stale,
                        'status': 'files-current',
                        'loaded': 'current-self-reported',
                        'server_online': True,
                        'server_version': live.get('version'),
                        'server_implementation': live.get('implementation'),
                        'expected_generation': expected_runtime['generation'],
                        'action': restart,
                    }
                return {
                    **stale,
                    'status': 'files-current',
                    'loaded': 'unverified',
                    'server_online': True,
                    'server_version': live.get('version'),
                    'server_implementation': live.get('implementation'),
                    'expected_generation': expected_runtime['generation'],
                    # An old server calls every plugin outdated, so opening the plugin again would not help.
                    'action': restart or 'Reopen the SAME registered Draftmaru plugin to verify its loaded runtime.',
                }
        if not apply:
            return {'status':'update-available', 'loaded':'unverified'}
        try:
            batch = self._facade().workspace.replay_batch(path, catalogue, expected_runtime['implementation'])
        except ValueError as error:
            raise self._facade().ExceptionStatus('prepared-tasks-need-refresh', {
                'stage': 'native', 'kind': 'prepared-tasks-need-refresh', 'cause': str(error),
                'action': 'Run python3 -B tools/figma_workspace.py refresh --workspace ' + shlex.quote(str(path)) +
                          '. It updates the plugin code and names each prepared task that cannot be made again.'}) from None
        return {'status':'files-updated', 'loaded':'unverified', 'generation':batch['generation'],
            'replayed_tasks':batch['replayed'],
            'action':'Reopen the SAME registered Draftmaru plugin; files do not prove the loaded runtime.'}

    def _probe_live_runtime(self, root):
        """Read-only probe of the local control server's readiness endpoint."""
        return self._facade().local_endpoint.probe_workspace(root)
