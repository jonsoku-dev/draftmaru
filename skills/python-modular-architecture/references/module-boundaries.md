# Module Boundaries & Extraction Patterns

## Dynamic Facade Lookup (`patch.object` & `importlib.reload` Safe)

When `tools/<facade>.py` re-exports functions from `tools/<domain>_<part>.py`, tests often patch attributes on the facade (`patch.object(facade, 'relay_request', ...)`, `patch.object(facade, 'source_bytes', ...)`, or `patch.object(facade, 'ROOT', ...)`), or call `importlib.reload(facade)`.

Use a thin dynamic accessor inside the extracted module:

```python
import sys

def _facade():
    mod = sys.modules.get('figma_control')
    if mod is None:
        import figma_control as mod
    return mod
```

Access shared mutable containers (`RELAY_STATES`, `NATIVE_SESSIONS`, `DYNAMIC_PLANS`, `POLL_HOLD_SESSIONS`, locks), patchable functions, and facade-owned constants through `_facade().<name>` instead of binding them at module import time.

## Avoiding Top-Level Import Cycles

1. If `facade.py` imports `domain_part.py` at module level, `domain_part.py` must **not** import `facade` at module level. Use `_facade()` inside functions instead.
2. For heavy or optional submodules (e.g., `control_http_server.py`, `metrics`, `plugin_startup`), resolve them lazily via `__getattr__` or inside the function that needs them so `tests/test_command_startup.py` stays green.
3. Put shared protocol/endpoint constants in leaf modules such as `tools/local_endpoint.py` rather than importing facades back and forth.

## Re-exporting from the Facade

- Preserve every public and tested semi-private symbol name on `<facade>.py`.
- Keep every function listed in `tools/maintenance-contract.json` `graphDecoding` as a real top-level `def` statement in its declared file (not merely an imported alias).
- Preserve identity checks such as `web_design.valid_png is web_design_media.valid_png`.

## Runtime Implementation Hashing

Whenever a runtime control/startup/workspace module is extracted from `tools/figma_control.py`, `tools/plugin_startup.py`, or `tools/figma_workspace.py`, append its file bytes inside `figma_control._compute_loaded_implementation()` so a running control server detects drift in any extracted submodule.

## SSoT Ownership Reminders

- `SETUP_STEPS` stays declared in `tools/figma_control.py`.
- `/control/*` route string literals stay in `tools/local_endpoint.py`, `tools/figma_control.py`, or `figma-bridge/workspace_transport.js`. Extracted `control_*.py` files must reference constants on `local_endpoint`.
- Loopback hosts (`127.0.0.1`, `localhost`) and default ports live only in `tools/local_endpoint.py`.
- Numeric limits `>= 1000` must be declared as named constants (never inline in comparisons or `read(...)` calls).
- Schema IDs matching `figma-flow-*-vN` stay registered in `library/schema-ids.json` and read via `tools/schema_ids.py`.
