"""Project the portable plugin manifest into the Codex and Claude Code package formats."""
import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CATALOG = '.agents/plugins/marketplace.json'


def projection(manifest, host='com.openai', defaults=None):
    """The shared identity, then what this project derives for the host, then what only that host reads."""
    extension = manifest['extensions'].get(host, {})
    shared = {k: manifest[k] for k in ('name', 'version', 'description')}
    if shared.keys() & extension.keys():
        raise ValueError(f'The {host} extension cannot override shared manifest identity.')
    return {**shared, **(defaults or {'skills': './skills/'}), **extension}


def projections(root):
    """Every manifest by path. The Codex catalog keeps its own name and policy, and gives its name to the Claude Code marketplace."""
    root = Path(root)
    manifest = json.loads((root / 'plugin.json').read_bytes())
    catalog = json.loads((root / CATALOG).read_bytes())
    interface = manifest['extensions']['com.openai']['interface']
    for row in catalog['plugins']:
        if row.get('source') == {'source': 'local', 'path': './'}:
            row.update(name=manifest['name'], category=interface['category'])
    owner = {'name': interface['developerName']}
    # Codex documents these two only for the portable plugin.json, so its own manifest does not repeat them.
    terms = {k: manifest[k] for k in ('repository', 'license') if k in manifest}
    return {
        '.codex-plugin/plugin.json': projection(manifest),
        '.claude-plugin/plugin.json': projection(manifest, 'com.anthropic', {'displayName': interface['displayName'], 'author': owner, **terms}),
        '.claude-plugin/marketplace.json': {
            'name': catalog['name'], 'owner': owner, 'description': manifest['description'],
            'plugins': [{'name': manifest['name'], 'source': './', 'description': manifest['description']}]},
        CATALOG: catalog,
    }


def check(root):
    root = Path(root)
    return [{'code': 'manifest-projection-drift', 'path': path,
             'message': 'Regenerate the manifests from plugin.json with tools/plugin_manifest.py --write.'}
            for path, expected in projections(root).items()
            if not (root / path).is_file() or json.loads((root / path).read_bytes()) != expected]


def write(root):
    from private_io import atomic_write
    root, values = Path(root), projections(root)
    for path in [row['path'] for row in check(root)]:
        (root / path).parent.mkdir(exist_ok=True)
        # These are tracked public files, so not the writer's owner-only mode.
        atomic_write(root / path, (json.dumps(values[path], ensure_ascii=False, indent=2) + '\n').encode(), mode=0o644)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--write', action='store_true')
    if parser.parse_args().write:
        write(ROOT)
    findings = check(ROOT)
    print(json.dumps(findings, ensure_ascii=False))
    return int(bool(findings))


if __name__ == '__main__':
    raise SystemExit(main())
