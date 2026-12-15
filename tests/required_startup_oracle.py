"""An installed entry point must report why it cannot run work before invoking a tool."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory() as private:
    result = subprocess.run(
        [sys.executable, '-B', 'tools/plugin_startup.py', 'require', '--workspace', private,
         '--figma-access', 'allowed', '--', 'tools/figma_feature.py', 'route', 'selection'],
        cwd=ROOT, capture_output=True, text=True, env={**os.environ, 'PATH': private}, timeout=15,
    )
    receipt = json.loads(result.stdout) if result.stdout.strip() else {}
    assert result.returncode != 0 and receipt.get('status') == 'blocked', 'work must report blocked admission'
    assert receipt['codex']['diagnostic']['kind'] == 'executable-missing'
