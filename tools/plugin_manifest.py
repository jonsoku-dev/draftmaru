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
    """Every generated manifest by path. The Claude Code marketplace takes its name from the Codex catalog."""
    root = Path(root)
    manifest = json.loads((root / 'plugin.json').read_bytes())
    market = json.loads((root / CATALOG).read_bytes())['name']
    interface = manifest['extensions']['com.openai']['interface']
    owner = {'name': interface['developerName']}
    # Codex documents these two only for the portable plugin.json, so its own manifest does not repeat them.
    terms = {k: manifest[k] for k in ('repository', 'license') if k in manifest}
    return {
        '.codex-plugin/plugin.json': projection(manifest),
        '.claude-plugin/plugin.json': projection(manifest, 'com.anthropic', {'displayName': interface['displayName'], 'author': owner, **terms}),
        '.claude-plugin/marketplace.json': {
            'name': market, 'owner': owner, 'description': manifest['description'],
            'plugins': [{'name': manifest['name'], 'source': './', 'description': manifest['description']}]},
    }


def check(root):
    root = Path(root)
    return [{'code': 'manifest-projection-drift', 'path': path,
             'message': 'Regenerate the manifests from plugin.json with tools/plugin_manifest.py --write.'}
            for path, expected in projections(root).items()
            if not (root / path).is_file() or json.loads((root / path).read_bytes()) != expected]


def write(root):
    from private_io import atomic_write
    for path, value in projections(root).items():
        (Path(root) / path).parent.mkdir(exist_ok=True)
        # These are tracked public files, so not the writer's owner-only mode.
        atomic_write(Path(root) / path, (json.dumps(value, ensure_ascii=False, indent=2) + '\n').encode(), mode=0o644)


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
