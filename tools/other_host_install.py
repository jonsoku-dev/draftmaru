"""Describe an install that Codex does not own: Claude Code's by its own records, any other host's by exclusion."""
import json
import os
from pathlib import Path

# Claude Code writes these into an installed version folder while it is in use or retired.
CLAUDE_MARKERS = ('.in_use', '.orphaned_at')


def _json(path):
    try:
        value = json.loads(path.read_bytes())
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def in_codex_session():
    return any(os.environ.get(key) for key in ('CODEX_THREAD_ID', 'FIGMA_FLOW_CANONICAL_CHECKOUT', 'FIGMA_FLOW_REVIEW_REVISION'))


def codex_holds(root, name, home, config):
    """True for a folder Codex installed or installs from, and for a Git checkout beside a Codex install."""
    folders = [home, *(row.get('source') for row in config.get('marketplaces', {}).values() if row.get('source_type') == 'local')]
    return (any(root.is_relative_to(Path(folder).resolve()) for folder in folders if folder) or
            ((root / '.git').exists() and any(key.startswith(name + '@') for key in config.get('plugins', {}))))


def _catalog_source(folder, plugin):
    """The catalog's source for this plugin, in the form the Codex catalogs use."""
    rows = _json(folder / '.claude-plugin/marketplace.json').get('plugins')
    source = next((row.get('source') for row in rows if isinstance(row, dict) and row.get('name') == plugin), None) \
        if isinstance(rows, list) else None
    if isinstance(source, dict) and source.get('source') == 'github':
        return {'source': 'url', 'url': f'https://github.com/{source.get("repo")}'}
    return source


def claude_install(adapter, root):
    """Claude Code's record of this folder: a cached version, or a local marketplace folder that it loads in place."""
    base = Path(os.environ.get('CLAUDE_CONFIG_DIR') or Path.home() / '.claude')
    plugins = Path(os.environ.get('CLAUDE_CODE_PLUGIN_CACHE_DIR') or base / 'plugins').expanduser()
    installed = _json(plugins / 'installed_plugins.json').get('plugins')
    markets = _json(plugins / 'known_marketplaces.json')
    for identity, rows in (installed.items() if isinstance(installed, dict) else ()):
        plugin, _, market = identity.rpartition('@')
        known = markets.get(market)
        if plugin != adapter.name or not isinstance(known, dict) or not isinstance(known.get('installLocation'), str):
            continue
        folder = Path(known['installLocation'])
        local = isinstance(known.get('source'), dict) and known['source'].get('source') == 'directory'
        source = _catalog_source(folder, plugin)
        rows = [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []
        row = next((row for row in rows if Path(str(row.get('installPath'))).resolve() == root), None)
        if row is None and not (local and isinstance(source, str) and (folder / source).resolve() == root):
            continue
        sha = (row or {}).get('gitCommitSha')
        if isinstance(source, dict):
            source = {**source, 'sha': sha}
        elif not local:
            try:
                head = adapter.git('rev-parse', 'HEAD', cwd=folder, stage='git-marketplace-head')
            except ValueError:
                head = None
            # A marketplace that moved on without a new version no longer shows what was installed.
            source = source if head == sha else None
        return {'host': 'claude', 'marketplace': market, 'marketplace_root': str(folder), 'package_source': source,
                'source_type': 'local' if local else 'git'}
    return None


def find(adapter, home, config):
    """Inventory of an install that Codex does not own, or None to ask Codex."""
    root = adapter.installed_root.resolve()
    if in_codex_session():
        return None
    owner = claude_install(adapter, root)
    if owner is None and codex_holds(root, adapter.name, home, config):
        return None
    return {'installedPath': str(root), 'host_installed_path': str(root), 'version': adapter._facade().package(root, adapter.name),
            'authority': None, 'marketplace': None, 'marketplace_root': None, 'package_source': None, 'source_type': None,
            'shared': False, 'enabled': True, 'pin': None, 'host': 'other', **(owner or {})}
