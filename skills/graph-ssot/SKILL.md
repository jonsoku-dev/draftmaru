---
name: graph-ssot
description: Use graph.design_system.tokens as the single source of truth across Figma read/sync, generated web modules, live change watching, and visual acceptance checks.
---

# Graph-owned Component Design (Graph SSOT)

## Core Invariants

1. **Startup Gate First**: Before graph, Figma, or web-export work (when Figma access and registered workspace are permitted), pass `python3 -B "$PLUGIN_ROOT/tools/plugin_startup.py" require --figma-access allowed --workspace "$WORKSPACE"`. Pass package-relative scripts after `--` so they run only after admission ([Startup gate](../../docs/guide.md#automatic-startup)).
2. **Canonical Ownership**: Tokens live in `graph.design_system.tokens`; component properties hold token references; emitted web modules/stylesheets carry `graphSha256`.
3. **Preserve Authorities**: Never overwrite user files or foreign-ID plugin data, claim pairing from generated files alone, or report unverified checks as passed.
4. **External Verification**: See [the command, panel and schema guide](../../examples/graph-ssot/README.md) for CLI contracts; before creating/critiquing UI, run `tools/skill_dependencies.py --check` ([skill dependencies](../figma-flow/references/skill-dependencies.md)) and register origins ([browser access](../figma-flow/references/browser-access.md)).

## Establish the Source

1. Read the graph, native/web references, and user edits while preserving existing getter evidence.
2. Run `discover` (`figma_workspace.py prepare --kind discover` → control `enable`/`refresh`/`serve` + manual plugin launch → `read`) to pin file, source/instance pages, and current revision.
3. Run `prepare --kind sync -- --adopt` to migrate target components into graph-owned tokens without touching shared outside variables; keep each normal/disabled variant scoped.
4. Emit the web module (`graphStylesheet` / `muiComponents`, CSS px for MUI lengths, `data-graph-sha=graphSha256`) and capture real browser proof via `web-probe.js`.
5. Run `sync` (`read`/`apply`) with exact scope and current revision, confirm in the conversation, and pair native readback + plan + web module + browser proof (**작업 목록**, home history, and **JSON 다시 저장** are operational aids, not acceptance).

## Change & Reconcile Branch Table

| Change Path | Flow & Guardrails | Reference |
|---|---|---|
| **Graph token edit** | `graph_design_system.update_graph_values` (expected hash) → `sync` apply in Figma → re-read web → re-pair | `examples/graph-ssot/README.md` |
| **Native variable edit** | Native `read` → preview `graph_sync.py import` → `--apply` (updates graph & web) → reconcile `sync` task | `examples/graph-ssot/README.md` |
| **Prepared `native-edit`** | Separate `native-edit` task (`--plan`, `figma-flow-native-edit-plan-v1`) → `read`/`apply` → import & web pair | `examples/graph-ssot/README.md` |
| **Direct main/instance edit** | Preview `import --node-edit-scope component` (stop on shared-token conflicts) → `--apply` → repair bindings & verify | `examples/graph-ssot/README.md` |
| **Continuous page watch** | `figma_follow.py` paired to file/page/task; `--inspect-task` / `--read-task`; `--apply-clean` writes local files only | [live change sync](../../specs/live-change-sync/spec.md) |
| **Interrupted publication** | Keep recovery journal while graph hash matches; retain current & error copy on conflict; run formal checks on edits | [bounded model & replay](../../specs/live-change-sync/formal/README.md) |

## Examples (Few-shot)

```sh
# 1. Startup-gated discover preparation on registered workspace
python3 -B "$PLUGIN_ROOT/tools/plugin_startup.py" require --figma-access allowed --workspace "$WORKSPACE" -- tools/figma_workspace.py prepare --kind discover

# 2. Read up to 256 latest changed nodes locally (non-historical snapshot)
python3 -B tools/figma_follow.py latest --state-dir STATE_DIR [--node-id NODE_ID]
```

## Acceptance & Stop Checklist

- [ ] Verify typography (`fontSize`/`fontFamily`), spacing, and >=1 visual property bidirectionally across real main/instance nodes and rendered CSS.
- [ ] Check normal, error, loading, success, mobile, and one untouched neighbor component (`FIXED` sizing for fixed dimensions).
- [ ] For selected rich production ([production contract](../../docs/guide.md#selected-rich-production)), resolve `contrast-unknown` via real renders instead of opaque backing fills.
- [ ] Report actual PNGs, command exit codes, failure conflicts, and explicit unverified boundaries.
