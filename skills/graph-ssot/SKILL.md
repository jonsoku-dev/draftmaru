---
name: graph-ssot
description: Use graph.design_system.tokens as the single source of truth across Figma read/sync, generated web modules, live change watching, and visual acceptance checks.
---

# Components owned by the graph

Answer the user in the language that the user writes in. Always run Python with `-B`, also when the documents show only the name of a `.py` file. Without it, Python leaves cache files in the installed plugin and the startup check blocks.

## Core rules

1. **Startup check first.** Before graph, Figma or web export work, with Figma access allowed and a registered workspace, pass `python3 -B "$PLUGIN_ROOT/tools/plugin_startup.py" require --figma-access allowed --workspace "$WORKSPACE"`. Pass package-relative scripts after `--` so that they run only after the check passes ([startup check](../../docs/installation.md#automatic-startup)).
2. **The graph owns the values.** Tokens live in `graph.design_system.tokens`. Component properties hold token references. Generated web modules and stylesheets carry `graphSha256`.
3. **Keep what others own.** Never overwrite user files or plugin data of another ID. Never claim a pairing from generated files alone, or report an unverified check as passed.
4. **Read the contracts.** The [command and schema guide](../../examples/graph-ssot/README.md) has the CLI contracts. Before you create or critique UI, run `tools/skill_dependencies.py --check` ([dependencies](../draftmaru/references/skill-dependencies.md)) and register origins ([browser access](../draftmaru/references/browser-access.md)).

## Set up the source

1. Read the graph, the native and web references, and the user's edits. Keep existing getter evidence.
2. Run `discover` to pin the file, the source and instance pages, and the current revision: `figma_workspace.py prepare --kind discover` → control `enable`, `refresh`, `serve` → the user opens the plugin → `read`.
3. Run `prepare --kind sync -- --adopt` to move the target components to graph-owned tokens. Do not touch shared variables outside them. Keep each normal and disabled variant scoped.
4. Generate the web module (`graphStylesheet` / `muiComponents`, CSS px for MUI lengths, `data-graph-sha=graphSha256`) and capture real browser proof with `web-probe.js`.
5. Run `sync` (`read` or `apply`) with the exact scope and current revision. Confirm in the conversation. Pair the native readback, plan, web module and browser proof.

## Change and reconcile

| Change | Flow and limits | Reference |
|---|---|---|
| **Token in the graph** | `graph_design_system.update_graph_values` (expected hash) → `sync` apply in Figma → read the web again → pair again | [guide](../../examples/graph-ssot/README.md) |
| **Variable in Figma** | Native `read` → preview `graph_sync.py import` → `--apply` (updates graph and web) → reconcile the `sync` task | [guide](../../examples/graph-ssot/README.md) |
| **Prepared `native-edit`** | Separate `native-edit` task (`--plan`, `figma-flow-native-edit-plan-v1`) → `read` or `apply` → import and pair the web | [guide](../../examples/graph-ssot/README.md) |
| **Direct edit of a main component or instance** | Preview `import --node-edit-scope component` (stop on shared-token conflicts) → `--apply` → repair bindings and verify | [guide](../../examples/graph-ssot/README.md) |
| **Continuous page watch** | `figma_follow.py` paired to file, page and task; `--inspect-task` / `--read-task`; `--apply-clean` writes local files only | [live change sync](../../specs/live-change-sync/spec.md) |
| **Interrupted publication** | Keep the recovery journal while the graph hash matches. On conflict keep the current and the error copy. Run the formal checks after edits | [bounded model and replay](../../specs/live-change-sync/formal/README.md) |

## Command examples

```sh
# 1. Prepare discover on the registered workspace, after the startup check
python3 -B "$PLUGIN_ROOT/tools/plugin_startup.py" require --figma-access allowed --workspace "$WORKSPACE" -- tools/figma_workspace.py prepare --workspace "$WORKSPACE" --key discover-page --title "Discover the page" --kind discover -- --file-key "$FILE_KEY" --page-id "$PAGE_ID"

# 2. Read up to 256 of the latest changed nodes locally (not a history)
python3 -B tools/figma_follow.py latest --state-dir STATE_DIR [--node-id NODE_ID]
```

## Checklist before you stop

- [ ] Verify type (`fontSize`, `fontFamily`), spacing and at least one visual property in both directions, across real main and instance nodes and rendered CSS.
- [ ] Check normal, error, loading, success and mobile, and one neighbor component that was not touched. Use `FIXED` sizing for fixed dimensions.
- [ ] For selected rich production ([contract](../../docs/guide.md#selected-rich-production)), resolve `contrast-unknown` with real renders, not with an opaque backing fill.
- [ ] Report the actual PNGs, command exit codes, conflicts and what stays unverified.
