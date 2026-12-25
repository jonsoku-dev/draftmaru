# Module boundaries and extraction patterns

## Look up the facade at call time

Tests patch attributes on the facade (`patch.object(facade, 'relay_request', ...)`, `'source_bytes'`, `'ROOT'`) or call `importlib.reload(facade)`. When `tools/<facade>.py` re-exports functions from `tools/<domain>_<part>.py`, use a small accessor in the extracted module. A facade that also runs as a command registers itself first: `sys.modules.setdefault('figma_control', sys.modules['__main__'])`.

```python
def _facade():
    import figma_control  # registers itself under this name even when it runs as the command
    return figma_control
```

Read shared mutable containers (`RELAY_STATES`, `NATIVE_SESSIONS`, `DYNAMIC_PLANS`, `POLL_HOLD_SESSIONS`, locks), patchable functions and constants of the facade through `_facade().<name>`. Do not bind them at import time.

## Avoid import cycles

1. If `facade.py` imports `domain_part.py` at module level, `domain_part.py` must not import `facade` at module level. Use `_facade()` inside functions.
2. Load heavy or optional modules (`control_http_server.py`, `metrics`, `plugin_startup`) through `__getattr__` or inside the function that needs them, so that `tests/test_command_startup.py` passes.
3. Put shared protocol and endpoint constants in leaf modules such as `tools/local_endpoint.py`.

## Re-export from the facade

- Keep every public name, and every semi-private name that tests use, on `<facade>.py`.
- Keep each function listed under `graphDecoding` in `tools/maintenance-contract.json` as a real top-level `def` in its declared file, not an imported alias.
- Keep identity checks such as `web_design.valid_png is web_design_media.valid_png` true.

## Hash the running implementation

When you extract a runtime module from `tools/figma_control.py`, `tools/plugin_startup.py` or `tools/figma_workspace.py`, add its file bytes in `figma_control._compute_loaded_implementation()`. A running control server then detects a change in any extracted module.

## Ownership

- `SETUP_STEPS` stays in `tools/figma_control.py`.
- `/control/*` route literals stay in `tools/local_endpoint.py`, `tools/figma_control.py` or `figma-bridge/workspace_transport.js`. Extracted `control_*.py` files use the constants of `local_endpoint`.
- Loopback hosts (`127.0.0.1`, `localhost`) and default ports live only in `tools/local_endpoint.py`.
- Declare numeric limits `>= 1000` as named constants, never inline in a comparison or a `read(...)` call.
- Register schema IDs that match `draftmaru-*-vN` in `library/schema-ids.json` and read them through `tools/schema_ids.py`.
