---
name: draftmaru
description: Turn briefs into verified Figma Design screens, token-synced specs, and frontend implementations using a canonical JSON graph and a local workflow controlled from the conversation. Use for requests in any language to draw, edit, review, sync or hand off Figma Design work. Honor narrower requested scope.
---

# Draftmaru

Answer the user in the language that the user writes in. The documents here are in English. Always run Python with `-B`, also when the documents show only the name of a `.py` file. Without it, Python leaves cache files in the installed plugin and the startup check blocks.

## Core rules

1. **One owner for each fact.** One canonical JSON graph owns the relationships (`requirement → screen → action → acceptance → test`). The sources that you select explicitly own the facts. A graph, a hash or a local test alone does not prove that a browser or Figma ran.
2. **Startup check first.** Before any product work, pass `require` from the actual installation root. Product work includes local output, web results and text analysis. The check needs allowed Figma access and a registered workspace.
3. **The conversation decides, the panel shows.** Handle requests, selections, approvals and reports in the conversation with the agent that has the plugin installed. The Figma panel shows only the file, page, selection, connection and run state. Do not add chat, profiles, approvals or task buttons to it.
4. **No required external tools.** Do not require Computer Use, host hooks, Dev Mode or the official Figma MCP.
5. **Evidence from outside.** Link every pass claim to evidence of a real run: a command exit code, an actual readback, or a browser or simulator capture. Mark the rest `unverified` or `blocked`.

## Startup and workspace

1. **Requests for documents only** ("open the docs", "문서 열어줘", "日本語のドキュメントを開いて"): use `tools/open_docs.py` through the [document skill](../draftmaru-docs/SKILL.md). No startup check is needed.
2. **Read the workspace state first.** In a new or resumed chat, run `python3 -B tools/figma_control.py setup-status` to find the remembered workspace and connection. If it returns `already_configured: true`, do not repeat the first registration (`init`, `enable`). Do only the `next_action` (`start-serve`, `reopen-plugin` or `inspect-profile`). For a first connection or a recovery, follow [setup and recovery](../figma-plugin-setup/SKILL.md).
3. **Run the startup check.**
   - `python3 -B "$PLUGIN_ROOT/tools/plugin_startup.py" require --figma-access allowed --workspace "$WORKSPACE"`
   - Pass a local production or conversion tool after `--` as a package-relative path. It then runs only after the check passes.
   - If the check blocks, stop all reads and writes except its own diagnosis (`check`, `ensure`, `native`) and its guidance. See [startup and recovery](../../docs/installation.md#automatic-startup).
   - `ready-unverified-source` is the normal result for a fork, another marketplace, a ZIP copy, a private repository or another host. Mention it once and continue. Do not compare hashes, and do not ask the user to reinstall from the original repository or to update.
4. **Wait for a connection without Computer Use.** Use `figma_control.py metrics doctor --workspace "$WORKSPACE"` and `metrics watch --workspace "$WORKSPACE" --until-ready`. See the [metrics contract](../../specs/metrics-export/spec.md).

## Routing table

| Request | Run first | Read |
|---|---|---|
| First use, "what can I do with this?", a first task from the present work | `python3 -B "$PLUGIN_ROOT/tools/first_task.py" --project "PROJECT_FOLDER"` | [Suggest a first task](references/first-task.md) |
| Review a running web, iOS, Android or user app | `python3 -B tools/figma_feature.py route "REQUEST"` | [Registered review scenarios](../../docs/guide.md#platform-review), [setup and recovery](../figma-plugin-setup/SKILL.md) |
| Device farm, 3-layer comparison, journeys, studio | `python3 -B tools/figma_feature.py route "device farm"` | [Multi-device review](../../docs/guide.md#device-design-verify), [its specification](../../specs/device-design-verify/spec.md) |
| Change or verify this repository | `python3 -B tools/maintenance.py check` | [Verification profiles and output cleanup](../../docs/maintenance-verification.md) |
| **Make or fix on the canvas (default path)**: screens, layers, components, variables, styles, prototypes, motion | `python3 -B tools/design_ops.py look --outline --workspace "$WORKSPACE" --file-key "$FILE_KEY" --page-id "$PAGE_ID"` | [Draw and edit on the canvas](references/design-ops.md), [Figma Design capabilities](../../docs/figma-capabilities.md) |
| Put a website, a local app page or an HTML file into Figma | `python3 -B tools/import_page.py URL` | [Import a page](../../docs/guide.md#import-page), [what could not come over](../../docs/web-design-capture.md#not-imported) |
| Start a design system or a screen skeleton | `python3 -B tools/design_kit.py list` / `python3 -B tools/design_patterns.py list` / `tools/design_craft.py theme` | [Choose material](references/design-ops.md#steps), [visual quality](references/visual-quality.md) |
| Route a public feature, or build with the SDK | `python3 -B tools/figma_feature.py route FEATURE` | [Feature routes](references/figma-feature-routes.md), [SDK project](../../docs/figma-sdk-project.md) |
| Control the workspace, read the selection, history | `figma_control.py context` / `select-node` / `selection-info` | [Feature parity table](../../specs/codex-relay/parity-inventory.json), [guide](../../docs/guide.md) |
| Start a UI, redesign or campaign | `python3 -B tools/skill_dependencies.py --check` + `tools/route_design.py` with your [stated decisions](references/design-routing.md#state-the-decisions) | [Bundled dependencies](references/skill-dependencies.md), [routing](references/design-routing.md), [direction and review](references/direction-selection.md) |
| Visual production, critique, quality gates, refactoring | `tools/prepare_design_review.py` + `tools/check_project.py` + `tools/design_quality.py --expert --aesthetic` + `tools/figma_refactor.py` | [Design review](references/design-review.md), [visual quality](references/visual-quality.md) |
| Acceptance on a real desktop (`live-acceptance`) | `tools/figma_live_accept.py check-env` / `run` / `verify-evidence` | [Guide](../../docs/guide.md) |
| Browser, origin registration, alignment audit | `tools/browser_access.py` | [Browser access](references/browser-access.md), [alignment audit](../../docs/guide.md#alignment-audit) |
| Mobile game campaign | `tools/campaign_forms.py`; pass the answer of the user as `--forms` | [Campaign forms](../../library/campaign-forms.json), [campaign library](references/campaign-library.md) |
| Figma handoff, specs, token sync, change watching | `tools/design_bundle.py` / `specifications.py` / `figma_follow.py` | [Required native handoff check](references/local-design-audit.md#required-native-handoff-check), [Figma workflow](references/figma-workflow.md), [token sync](references/token-sync.md), [live change sync](../../specs/live-change-sync/spec.md), [requirements](../../specs/README.md) |
| Resume a review, compare before and after, text placement | `status` / `inspect-flow --require-text-geometry` | [Review status](../../docs/guide.md#review-status), [text placement at generation](../../docs/guide.md#generation-text-layout), [before and after](../../docs/guide.md#compare-flow), [readable specifications](../../docs/guide.md#readable-specifications) |
| Local brief, catalog, build from a draft | `tools/idea_catalog.py` / `check_project.py` | [Graph contract](references/graph-contract.md), [run record](references/run-record.md), [draft build](references/draft-build.md), [workflow diagram](references/workflow.generated.md) |

## Execution rules

- **Canvas order.** Look (`look --outline`) → decide → theme, kit or pattern → `check` → `run` → open the PNG yourself → fix (at most 3 rounds, keep the better one) → report. Use the variables, styles and components of the file first. If the result is `uncertain`, do not run again until the result's `next` command has read the receipt. Formats and recovery are in [design-ops](references/design-ops.md).
- **Web page import (`import_page.py`).** The command starts a browser and talks to the local server, and neither works in a sandbox. In Codex, run it with `sandbox_permissions: "require_escalated"` from the start, so that the user can allow it. In Claude Code with the sandbox on, run it outside of the sandbox. Exit code 2 with `action-required` is the normal first result: tell the user the `next_step` with every click in it, wait until they did it, then run `next_command`. Tell them also what `not_imported` and `shown_as_pictures` list.
- **When `prepare` is the right path.** Sync or import from the canonical graph, a `native-edit` of the font size, font family, color, side padding or corner radius of a local main component, pinned to a revision and previous values (for the words of a text and for every other layer, use `design_ops.py` with `expect`), `auto-refactor`, a web conversion that `import_page.py` does not cover (several screens in one graph, tabs, carousels), and an asset exchange that needs a receipt. A request to choose a new direction goes through [direction and review](references/direction-selection.md) before canvas work. A handoff to development needs the native handoff check even after canvas work.
- **Attachments and design systems.** For briefs, reports, HTML and captures, record the source path, viewport and hash in `research.md`. Separate observation, interpretation and unknown. When the user asks for design and development together, follow [design and development together](references/direction-selection.md#design-and-development-together). Start the app only after `admit-implementation` passes.
- **Direction drafts (`--mode direct|compare`).**
  - `direct` links a concrete user instruction through `admit-direct` and does not invent a comparison. `compare` presents 2 or 3 drafts and waits for the user's selection.
  - A logo comes from an actual generated image. An icon is an editable vector.
  - Passing structure and contrast checks does not prove visual quality. Critique hierarchy, type and responsive behavior in the actual source and preview. Save a long-text and a mobile resize probe.
  - `library/workflow.json`, `tools/workflow.py` and `tools/app_states.py` own the state transitions.
- **Local work and the strict graph gate.**
  1. **Extract the contract.** Give IDs to requirements, screens, states, actions and acceptance criteria. Mark each as specified, inferred or unknown.
  2. **Write the canonical graph and the screen specification.** Connect them with the same IDs. A generated projection does not replace human review.
  3. **Implement inside the allowed scope.** Where several writers can race, as with `localStorage`, add transaction checks. Read the diff.
  4. **Run the strict gate.**
     - Clear every error of `graph.py validate GRAPH --strict-local` and `graph.py render GRAPH --strict-local --out-dir NEW_DIRECTORY`.
     - For a first baseline use `check_project.py --init`. For an existing project run `ssot.py snapshot ... --scope local-only`, then `ssot.py check`, then write the report with `trace_report.py GRAPH --check CHECK_JSON --out NEW_FILE.html`.
     - Work that makes or changes a screen or component in Figma, custom SDK and bundles included, is complete only after `bindings.native_handoff` and the native gate of `check_project.py` pass and `screen-spec.json` and `screen-spec.md` exist. Only purely local work is `not_requested`.
     - A [small edit](references/design-ops.md#done-criteria), where `run` returns `completion.scope: edit`, does not produce this set.
  5. **Keep the history.** When you resume a review, read `review.blockers` and `review.next_action`. Do not clear the stale history of an existing manifest (`check_project.py MANIFEST --previous-graph OLD_GRAPH`). Check an uncertain write with `status` and an actual read.

## Command examples

```sh
# 1. Startup check, then route a public feature
python3 -B "$PLUGIN_ROOT/tools/plugin_startup.py" require --figma-access allowed --workspace "$WORKSPACE" -- tools/figma_feature.py route "components"

# 2. Read the existing workspace state first (prevents a second registration)
python3 -B tools/figma_control.py setup-status

# 3. Look at the canvas, check the document, apply it and read the images
python3 -B tools/design_ops.py look --outline --workspace "$WORKSPACE" --file-key "$FILE_KEY" --page-id "$PAGE_ID"
python3 -B tools/design_ops.py check ./run/screen.json
python3 -B tools/design_ops.py run ./run/screen.json --workspace "$WORKSPACE" --file-key "$FILE_KEY" --page-id "$PAGE_ID" --out-dir ./run/round-1

# 4. Strict local graph and freshness checks with a trace report
python3 -B skills/draftmaru/scripts/graph.py validate GRAPH --strict-local
python3 -B skills/draftmaru/scripts/ssot.py snapshot --brief BRIEF --graph GRAPH --bindings BINDINGS --scope local-only --out ./run/manifest-001.json
python3 -B skills/draftmaru/scripts/trace_report.py GRAPH --check ./run/check.json --out ./run/trace.html

# 5. Plan a refactoring of an existing Figma file, and accept on a real desktop
python3 -B tools/figma_refactor.py plan --readback READBACK_JSON --file-key "$FILE_KEY" --page-id "$PAGE_ID" --out ./run/refactor-plan.json
python3 -B tools/figma_live_accept.py run --workspace "$WORKSPACE" --with-fast-read --out ./run/live-accept.json
```

## Report checklist

- [ ] Report the actual output paths and hashes, the graph and its screen specification, the commands that you ran and their exit codes.
- [ ] For a [small edit](references/design-ops.md#done-criteria), report only the changed layers, the previous and new values, and the PNG that you opened. The handoff outputs below apply to screen and component work.
- [ ] A screen or component handoff includes the state of `native-handoff.json`, `screen-spec.json` and `screen-spec.md`. If it did not pass, say `pending_native_handoff` or `blocked`.
- [ ] For canvas work, list the names and IDs of the changed layers, the path of the last PNG that you opened, the number of fix rounds and the remaining problems. Do not report `applied` as a passed design review.
- [ ] After a web import, or when the page has layers named `Not imported: …`, run `design_ops.py look --list not-imported`. Tell the user in plain words what is missing on which screen, why, and [how to fill it](../../docs/web-design-capture.md#not-imported).
- [ ] Keep declared coverage, file freshness (`ssot check`) and actual browser or Figma results apart.
- [ ] State the completed scope, assumptions, remaining blockers and the first next action that can run. Do not push, deploy or widen the scope without permission.
- [ ] Design output includes these by default, checked with `design_quality.py --expert --aesthetic`:
  - screen `layout_grids` (`GridStyle`)
  - `VERTICAL`, `HORIZONTAL` or `GRID` Auto Layout, with the `origin` solver to prevent manual coordinate errors
  - two-level scoped variables (`Primitive -> Semantic`, `1..16` modes, one-mode fallback on Starter, `WEB` `codeSyntax`)
  - reuse of the local `TextStyle`, `EffectStyle` and `GridStyle` cache (`text_style_promotions`, `effect_style_promotions`, `grid_style_promotions`)
  - multi-axis `ComponentSet`s with `component_properties` (`TEXT`, `BOOLEAN`, `INSTANCE_SWAP`) and `exposed_instances`, organized in a `SectionNode` library
- [ ] Use `tools/figma_refactor.py` (`auto-refactor`) to clean an existing file and `tools/figma_live_accept.py` (`live-acceptance`) for acceptance on a real desktop.
