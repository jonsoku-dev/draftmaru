# Figma Design specialization

This contract implements the editor scope of the [product constitution](../../CONSTITUTION.md). Every new feature needs a path from requirement to Design use, implementation and acceptance evidence. [Canonical graph](graph.json)

| Who | What they do in the product | Evidence of completion |
|---|---|---|
| Designer | Edits main components and instances, typography, vectors, masks, auto layout and variables. | Actual Design node types and properties, instance links, preserved manual edits and a rerun. |
| Planner | Reviews states, flows, requirements and acceptance criteria on the same Design page. | The selected IDs and relationships are kept in the review board and the prototype. |
| Developer | Compares browser input and design tokens with the native result and the implementation. | Source hash, actual getters, render differences and the file and page scope that was checked. |

## Implementation limits

- The recipe catalog allows only Design/default. The registered workspace, the SDK, the widget and the manifests of separate verification tools are checked for the same editor target.
- Before a real write, check the file, page, receiver object and ownership. If the editor differs or a declaration has no suitable receiver, record that state in the evidence.
- Keep source input, layer reads, cloud reads and fallback renders apart. Collecting official declarations or passing compilation is never recorded as a real observation.
- Flows made only for another product, such as generating, presenting or publishing there, are not implemented. To extend a shared feature, first show a use that is complete in Design.

## Refactoring repeated effects

- `REQ-DESIGN-REFACTOR-EFFECT` — When repeated literal effects become a local EffectStyle, do not pass the empty `boundVariables` of the real Design getter on as authoring metadata. Keep color, alpha, offset, radius, blend mode and effect order. If an effect has bindings or unsupported data, skip that effect and plan the remaining valid refactoring.
- `AC-REFACTOR-EFFECT-PLAN` — Three repeated shadows in the shape of the real getter produce one valid style plan. A non-empty binding is not turned into a literal. Plan validation is not relaxed to accept arbitrary read-only keys.
- `AC-REFACTOR-EFFECT-LIVE` — On a new QA Design page, check the real read, dry run, apply, style binding readback and undo. A passing local plan or test does not replace this evidence.

To run the live check:

1. Before applying, save the order and properties of the three repeated shadows. Check that the style plan includes their nodes.
2. After applying, compare the style ID and name, and the getter's color, alpha, offset, radius, blend mode and effect order, with the saved values.
3. If the plan extracted a component, compare the instance mapping in the receipt with the real nodes.
4. Undo, then read the same page again. The original effects and style bindings must be back, and unrelated layers must be unchanged.

The result of the general live acceptance runner alone does not pass this check.

## Equal hosts

- `REQ-DESIGN-HOSTS` — A designer chooses a draft in Codex or Claude Code and gets the same result: the choice is confirmed from the user's own words, the draft becomes a tested app, and changes in Figma are reported to the conversation. `tools/claude_transcript.py` turns the records of Claude Code into the form that the choice check reads.
- `AC-HOST-CHOICE` — Only an ordinary user message, a queued user message or an answered question card in the live branch of the conversation counts as a choice. Text of the model, tool results, system text, slash commands and messages that the user rewound do not. Checked by `tests/test_claude_transcript.py`.
- `AC-HOST-BUILD` — Without `codex`, `tools/promote_idea.py` generates with `claude -p` in its sandbox, and `tools/safe_node_tests.py` runs project tests without writes and network. If no confinement is available, the run is blocked. Checked by `tests/e2e_promote_idea.py` and `tests/e2e_safe_node_tests.py`.
- `AC-HOST-PANE` — The tracked files pass the directory profile of `claude plugin validate`. The status pane shows the file, page, selection count, running task and connection, has no control, and stops reading when it closes. Every other feature works without it. Checked by `tests/e2e_claude_plugin.py`.
- `AC-HOST-LIVE` — In a real Figma file, a choice, an edit with readback and a change notice work from a Claude Code session. The status stays `planned` until someone runs it.

## Live reads and review bindings

- `REQ-DESIGN-LIVE-FASTREAD-PROOF` — The `multi-mode-and-styles` scenario of `tools/figma_live_accept.py` checks the server proof of a signed v2 `fast-read` dynamic plan: `plan_id`, `claim_id`, `result_fingerprint`, the SHA-256 of `.control/readbacks/dplan-<plan_id>.json` and the `queued/claimed/result-received` stages. It records a Starter single mode (`multi_mode_observed: false`) apart from multiple modes (`multi_mode_observed: true`).
- `AC-LIVE-FASTREAD-PROOF-UNIT` — `tests/test_figma_live_accept.py` checks that a signed `fast-read` readback is stored on disk, that `verify-evidence --require-all` passes, that a forged `claim_id` and a v1 row misused as `dynamic-plan` are blocked, and that a Starter single mode is told apart.
- `REQ-DESIGN-REVIEW-BINDING-PARITY` — The review runtime (`figma-bridge/direction_review.js`) binds the size constraints that the real Figma Plugin API supports on frames, components and instances to real FLOAT variables. This includes `minWidth`, `maxWidth`, `minHeight` and `maxHeight` of an `INSTANCE` in `fitDraftControl`. Figma rejects these fields on a `TEXT` node (`Error: in setBoundVariable: invalid field for text node: 'maxWidth'`). For `TEXT`, the runtime does not try the binding and keeps the literal value, because `semantic_tokens.js` rejects it first. The auditor (`tools/draft_foundation_audit.py`) records two cases as explicit API limits: `TEXT` size constraints and the inactive `itemSpacing` (`AutoLayoutMixin.itemSpacing`) of a two-dimensional `GRID`. It strictly checks `fontSize`, `fontFamily`, `fills` and `strokes` of `TEXT`, `gridRowGap` and `gridColumnGap` of `GRID`, and the size constraints of `FRAME`, `COMPONENT` and `INSTANCE`.
- `AC-REVIEW-BINDING-UNIT` — `tests/test_declared_layout_bindings.cjs` and `tests/test_draft_foundation_audit.py` reproduce the observed `TEXT` `maxWidth` rejection, the kept literal and the recorded limit. They also strictly check `INSTANCE` and `FRAME` size constraints and `GRID` gaps.
- `AC-REVIEW-BINDING-LIVE` — In an approved Figma Desktop file, a real readback confirms that `makeDraft` succeeds with exit code 0, that the runtime accepts `minWidth`, `maxWidth`, `minHeight` and `maxHeight` on an `INSTANCE`, and that `verify-native-review` reports no `missing-actual-variable-binding`. The status stays `planned` until a live rerun.

## Direct design checks and Python modules

- `REQ-DESIGN-QA-HYGIENE` — Provide a precheck before direct design approval (`precheck-direct`) that matches answers to structured questions, a three-bucket comparison after undo (`verify-restore`), round closing (`seal-round`, `summarize`), a leak check per file (`publish_guard.py files`) and a consistency check across documents, CLI and schemas.
- `AC-DESIGN-QA-HYGIENE` — `tests/test_direct_design.py`, `tests/test_figma_refactor.py` and `tests/test_publish_guard.py` all pass.
- `REQ-PYTHON-MODULAR-ARCH` — Every Python module in `tools/` and `skills/*/scripts/` keeps the flat layout, at most 1,200 lines per file, no import cycles, and every function listed under `graphDecoding` in `tools/maintenance-contract.json` as a top-level `def`. The built-in skill `skills/python-modular-architecture` and its AST auditor check this continuously.
- `AC-PYTHON-MODULAR-ARCH` — `audit_python_architecture.py --root . --max-lines 1200 --check` exits with code 0.

## Acceptance check

`python3 -B -m unittest tests.test_design_specialization` compares the contract graph, the registered recipes and feature routes, the editor choice of the SDK, and the generated SDK and widget manifests. Remote CI runs it in the default test discovery. After the source checks pass, rerun the feature in a real Design file and link the evidence in the graph.
