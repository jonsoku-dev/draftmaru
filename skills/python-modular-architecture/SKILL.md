---
name: python-modular-architecture
description: Keep the Python code in tools/ and skills/ modular. Split large files into flat modules under 1,200 lines while preserving CLI and import facades, patch.object seams, lazy CLI startup, and the ssot-scan and maintenance contracts.
---

# Python Modular Architecture

Use this skill when you create, refactor or audit Python modules in `tools/` or `skills/*/scripts/`.

## Rules

1. **Line budget and one responsibility.** Aim for `400-900` lines per module. The hard limit is `1,200` lines in `tools/**/*.py` and `skills/*/scripts/*.py`. Split by domain role (protocol and state, compiler, validator, imaging, HTTP server, CLI), not at arbitrary lines.
2. **Flat siblings.** Put a module extracted from `tools/<facade>.py` in `tools/<domain>_<role>.py`, never in a new subdirectory. Then `tools/ssot-scan.json` (`tools/*.py`), `figma_workspace.trusted_sources()` and `tests/test_runtime_authority.py` (`(ROOT / 'tools').glob('*.py')`) cover every module automatically.
3. **Stable facades.** Keep CLI entry points as public facades. An extracted module must read shared mutable state, patchable functions and constants through the facade module (`sys.modules['<facade>']`) at call time. A `from <facade> import ...` binding goes stale under `patch.object` and `importlib.reload`. Add extracted runtime modules to `figma_control._compute_loaded_implementation()`.
4. **Fast CLI startup.** Top-level imports of the fast facades (`figma_control`, `figma_workspace`, `figma_draft`, `figma_follow`, `input_effect`, `affected_tests`) must never load `http.client`, `http.server`, `urllib.request`, `zipfile`, `metrics`, `plugin_panel`, `plugin_startup`, `design_directions`, `design_quality`, `design_system` or `figma_bridge`. Use `__getattr__` or an import inside the function.
5. **Repository contracts.**
   - Keep every function listed under `graphDecoding` in `tools/maintenance-contract.json` as a real top-level `def` in its declared file.
   - Respect the literal ownership in `tools/ssot-scan.json`: `SETUP_STEPS` in `tools/figma_control.py`; `/control/*` routes only in `tools/local_endpoint.py`, `tools/figma_control.py` and `figma-bridge/workspace_transport.js`; named constants for limits `>= 1000`.
   - Do not use `from ... import *` or create top-level import cycles.

[module-boundaries.md](references/module-boundaries.md) has the facade lookup pattern, lazy delegation and the ownership list.

## Audit

Run the AST checker after every extraction step:

```sh
python3 -B skills/python-modular-architecture/scripts/audit_python_architecture.py --root . --max-lines 1200 --check
```

Add `--json` for structured output, or `--warn-lines 900` to see modules near the limit.

## Checklist

1. The audit command above exits `0`.
2. `python3 -B tools/maintenance.py check` exits `0`. It checks `ssot-scan` and the `graphDecoding` rules.
3. `tests.test_command_startup`, `tests.test_runtime_authority`, `tests.finalize_runtime_contract_matrix` and the unit tests of the facade pass.
