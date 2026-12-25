"""Name the offline panel artifacts consumed by the product and verifier."""
import json
from pathlib import Path
import re


ROOT = Path(__file__).resolve().parents[1]
ASSET_DIR = Path('figma-bridge/assets')
CONTRACT_PATH = Path('tools/maintenance-contract.json')
OUTPUT_SUFFIXES = {'script': 'js', 'shellStyle': 'css', 'licenses': 'txt'}
_ARTIFACT_NAME_RES = {
    role: re.compile(rf'[A-Za-z0-9][A-Za-z0-9_.-]*\.{suffix}')
    for role, suffix in OUTPUT_SUFFIXES.items()
}
_DISPLAY_NAME_READ = None


def artifact_paths(contract):
    names = contract.get('panelArtifacts')
    if not isinstance(names, dict) or set(names) != set(OUTPUT_SUFFIXES):
        raise ValueError('Declare the script, shell stylesheet and licenses roles in the panel artifact contract.')
    for role in OUTPUT_SUFFIXES:
        name = names[role]
        if not isinstance(name, str) or not _ARTIFACT_NAME_RES[role].fullmatch(name):
            raise ValueError(f'Invalid panel artifact filename for {role}: {name!r}')
    files = {role: ASSET_DIR / name for role, name in names.items()}
    files['bundleStyle'] = files['script'].with_suffix('.css')
    files['legalComments'] = ASSET_DIR / (names['script'] + '.LEGAL.txt')
    if len(set(files.values())) != len(files):
        raise ValueError('Each panel artifact role requires a distinct filename.')
    return files


def read_panel_artifact(root, role):
    root = Path(root)
    contract = json.loads((root / CONTRACT_PATH).read_bytes())
    return (root / artifact_paths(contract)[role]).read_text(encoding='utf-8')


def display_name():
    """Codex interface name. plugin.json is the manifest the runtime already reads for version."""
    global _DISPLAY_NAME_READ
    manifest_path = ROOT / 'plugin.json'
    try:
        text = manifest_path.read_text(encoding='utf-8')
    except OSError:
        if _DISPLAY_NAME_READ and _DISPLAY_NAME_READ[0] == manifest_path:
            return _DISPLAY_NAME_READ[1]  # An update removed the folder of this running server. It can still say that it is the old part.
        raise
    name = json.loads(text)['extensions']['com.openai']['interface']['displayName']
    if not isinstance(name, str) or not name.strip():
        raise ValueError('plugin.json interface.displayName required')
    _DISPLAY_NAME_READ = (manifest_path, name)
    return name
