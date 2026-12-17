"""Name the offline panel artifacts consumed by the product and verifier."""
import json
import os
from pathlib import Path
import re
import time


ASSET_DIR = Path('figma-bridge/assets')
CONTRACT_PATH = Path('tools/maintenance-contract.json')
OUTPUT_SUFFIXES = {'script': 'js', 'shellStyle': 'css', 'licenses': 'txt'}
_ARTIFACT_NAME_RES = {
    role: re.compile(rf'[A-Za-z0-9][A-Za-z0-9_.-]*\.{suffix}')
    for role, suffix in OUTPUT_SUFFIXES.items()
}
_PANEL_ARTIFACT_CACHE = {}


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
    contract_path = root / CONTRACT_PATH
    safe_cutoff = time.time_ns() - 2_000_000_000
    cache_key = (os.fspath(root), role)
    try:
        cst = os.stat(contract_path)
    except OSError:
        cst = None
    contract_sig = None
    contract_cacheable = False
    if cst is not None:
        contract_sig = (cst.st_dev, cst.st_ino, cst.st_size, cst.st_mtime_ns, cst.st_ctime_ns)
        contract_cacheable = cst.st_mtime_ns < safe_cutoff and cst.st_ctime_ns < safe_cutoff
        cached = _PANEL_ARTIFACT_CACHE.get(cache_key)
        if contract_cacheable and cached is not None and cached[0] == contract_sig:
            try:
                ast = os.stat(root / cached[1])
            except OSError:
                ast = None
            if (ast is not None
                    and (ast.st_dev, ast.st_ino, ast.st_size, ast.st_mtime_ns, ast.st_ctime_ns) == cached[2]
                    and ast.st_mtime_ns < safe_cutoff and ast.st_ctime_ns < safe_cutoff):
                return cached[3]
    contract = json.loads(contract_path.read_bytes())
    relative = artifact_paths(contract)[role]
    artifact_path = root / relative
    text = artifact_path.read_text(encoding='utf-8')
    if contract_cacheable:
        try:
            ast = os.stat(artifact_path)
        except OSError:
            ast = None
        if ast is not None and ast.st_mtime_ns < safe_cutoff and ast.st_ctime_ns < safe_cutoff:
            _PANEL_ARTIFACT_CACHE[cache_key] = (
                contract_sig,
                relative,
                (ast.st_dev, ast.st_ino, ast.st_size, ast.st_mtime_ns, ast.st_ctime_ns),
                text,
            )
    return text
