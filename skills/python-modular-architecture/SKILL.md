---
name: python-modular-architecture
description: Enforce modular Python architecture across tools/ and skills/: decompose multi-thousand-line monoliths into domain-bounded flat modules under 1,200 lines, preserve CLI/import facades, patch.object seams, lazy CLI startup hygiene, and SSoT/maintenance contracts.
---

# Python Modular Architecture

Use this skill whenever creating, refactoring, or auditing Python modules in `tools/` or `skills/*/scripts/`.

## Core Rules

1. **Line Budget & Single Responsibility**: Target `400-900` lines per `.py` module; hard ceiling is `1,200` lines across `tools/**/*.py` and `skills/*/scripts/*.py`. Split by cohesive domain role (protocol/state, compiler, validator, imaging, HTTP server, CLI) rather than arbitrary line slicing.
2. **Flat Sibling Layout (`tools/<domain>_<role>.py`)**: Place modules extracted from `tools/<facade>.py` directly in `tools/<domain>_<role>.py`, never in new subdirectories. This keeps `tools/ssot-scan.json` (`tools/*.py`), `figma_workspace.trusted_sources()`, and `tests/test_runtime_authority.py` (`(ROOT / 'tools').glob('*.py')`) covering every module automatically.
3. **Facade Re-export, `patch.object`, and `importlib.reload` Safety**: Keep CLI entry points as stable public facades. Extracted submodules must read shared mutable state dicts and monkeypatchable functions/constants dynamically through the facade module (`sys.modules['<facade>']`) rather than capturing stale `from <facade> import ...` bindings at import time. Include extracted runtime submodules in `figma_control._compute_loaded_implementation()`.
4. **Deferred CLI Startup Hygiene**: Top-level imports on fast CLI facades (`figma_control`, `figma_workspace`, `figma_draft`, `figma_follow`, `input_effect`, `affected_tests`) must never eagerly load `http.client`, `http.server`, `urllib.request`, `zipfile`, `metrics`, `plugin_panel`, `plugin_startup`, `design_directions`, `design_quality`, `design_system`, or `figma_bridge`. Use `__getattr__` lazy delegation or function-local imports.
5. **Repository Governance Compliance**: Keep every function listed in `tools/maintenance-contract.json` `graphDecoding` as a real top-level `def` in its declared file. Respect `tools/ssot-scan.json` literal ownership (`SETUP_STEPS` in `tools/figma_control.py`; `/control/*` route literals only in `tools/local_endpoint.py`, `tools/figma_control.py`, and `figma-bridge/workspace_transport.js`; named constants for limits `>= 1000`). Forbid `from ... import *` and top-level static import cycles.

See [module-boundaries.md](references/module-boundaries.md) for the exact facade lookup pattern, lazy delegation guide, and checklist.

## Audit Command

Run the deterministic AST checker after every decomposition step:

```sh
python3 -B skills/python-modular-architecture/scripts/audit_python_architecture.py --root . --max-lines 1200 --check
```

Pass `--json` for structured output or `--warn-lines 900` to inspect modules approaching the cap.

## Verification Checklist

1. `audit_python_architecture.py --root . --max-lines 1200 --check` exits `0`.
2. `python3 -B tools/maintenance.py check` exits `0` (confirms `ssot-scan` and `graphDecoding` AST rules).
3. `tests.test_command_startup`, `tests.test_runtime_authority`, `tests.finalize_runtime_contract_matrix`, and the facade's unit test suite pass.
