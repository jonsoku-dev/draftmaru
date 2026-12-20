"""Load the portable graph implementation from this checkout, independent of sys.path."""
import copy
import hashlib
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path

GRAPH_CONTRACT_PATH = Path(__file__).resolve().parents[1] / 'skills/figma-flow/scripts/graph.py'


def _load_contract():
    spec = spec_from_file_location('figma_flow_graph_contract', GRAPH_CONTRACT_PATH)
    if spec is None or spec.loader is None:
        raise ImportError(f'Cannot load graph contract from {GRAPH_CONTRACT_PATH}')
    loaded = module_from_spec(spec)
    spec.loader.exec_module(loaded)
    return loaded


if GRAPH_CONTRACT_PATH.is_file():
    contract = _load_contract()
    decode_json = contract.decode_json
else:
    contract = None

    def decode_json(*args, **kwargs):
        return _load_contract().decode_json(*args, **kwargs)


def read_json(path):
    return decode_json(Path(path).read_bytes())


def clone_json(value):
    """Deep-clone JSON-like nested dicts and lists faster than copy.deepcopy for plain containers."""
    t = type(value)
    if t is str or t is int or t is float or t is bool or value is None:
        return value
    if t is dict or isinstance(value, dict):
        return {k: clone_json(v) for k, v in value.items()}
    if t is list or isinstance(value, list):
        return [clone_json(item) for item in value]
    return copy.deepcopy(value)


def canonical_json_bytes(value, *, ensure_ascii=False, allow_nan=False):
    """Encode a JSON-like structure deterministically with sorted keys and compact separators."""
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=ensure_ascii, allow_nan=allow_nan).encode('utf-8')


def canonical_sha256(value, *, ensure_ascii=False, allow_nan=False):
    """Return the SHA-256 hex digest of ``canonical_json_bytes(...)``."""
    return hashlib.sha256(canonical_json_bytes(value, ensure_ascii=ensure_ascii, allow_nan=allow_nan)).hexdigest()
