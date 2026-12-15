"""The prototype receiver must reuse the native edit producer's schema."""
import json
from pathlib import Path

root = Path(__file__).resolve().parents[1]
receipt = json.loads((root/'library/schema-ids.json').read_text())['ids']['nativeEditReceipt']
sources = ('figma-bridge/native_edit.js', 'figma-bridge/design_adoption.js')
holders = [path for path in sources if receipt['id'] in (root/path).read_text()]
assert holders == ['figma-bridge/native_edit.js'], 'prototype and native edit do not share the registered receipt'
