"""The two-direction review demo of the examples folder, importable by the round-trip tests."""
import importlib.util
from pathlib import Path

SPEC = importlib.util.spec_from_file_location('review_demo_source', Path(__file__).resolve().parents[1] / 'examples/native-direction-review/demo.py')
demo = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(demo)
