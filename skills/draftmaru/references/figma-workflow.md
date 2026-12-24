# Figma workflow and evidence

The first paragraphs of [design review](design-review.md) define the environment and the scope of verification for an exploration. Work that needs a new direction starts with real drafts and the user's selection under [the direction contract](direction-selection.md). Before the selection, make only exploratory drafts, reads and audits. A native check that passed earlier is no approval for new production.

Read this document for work that includes Figma. Find the [feature route](figma-feature-routes.md) with `python3 -B tools/figma_feature.py route FEATURE`, and check the task, schema and runtime revision of the registered Draftmaru. For an additional feature use a reviewed separate local SDK plugin, and for work outside the file the matching REST or product UI. Do not check or call the Figma MCP as a start or fallback.

## Required native handoff for screens and components

A small edit that only changes values of a few existing layers ends with the [completion rule for small edits](design-ops.md#done-criteria), not with this gate.

Apply the [native capture, contract, bindings declaration and commands](local-design-audit.md#required-native-handoff-check) to registered Draftmaru imports and reviewed local SDK writes. Read back the selected actual file/page after writing, then run native_handoff.py and the project check_project.py entry. Missing native annotations, real local component-set instances, important variable bindings or expected action/state coverage block acceptance. Pin both capture and expected contract under bindings.native_handoff. Deliver the generated native screen specification and receipt; metadata or a screenshot cannot pass this gate.

## Choose the right surface

- Make and change screens, layers, components, variables, styles, prototypes and motion on the canvas with [design-ops](design-ops.md). It needs no prepared task (`prepare`) and no reopening of the plugin. The approval of a new direction and the native handoff check below still apply.
- Run other features that the registered Draftmaru supports (sync, import, pinned edits) as a task prepared in the workspace. If the plugin is closed, the user reopens it in the target file. Check the current task and revision and the actual file and page scope.
- Implement a Plugin API that is not in the [capability list](../../../docs/figma-capabilities.md) separately in an [SDK project](../../../docs/figma-sdk-project.md) for the editor and mode. The order is source review → check and build → manual registration and run in the target editor → verification with real getters and renders. The SDK is not a way to run arbitrary JavaScript in the registered Draftmaru controller.
- For publishing, presenting, branches and accounts, which the Plugin API does not cover, follow the product UI or REST in [feature routes](figma-feature-routes.md) with the user's current permission. Leave only the unavailable feature pending or blocked and continue independent work. A successful local build does not guarantee a plan, seat or edit right.

## Source planning and native Specs

Preserve the original brief and its source/version. Link each requirement and acceptance criterion to its source and distinguish specified, inferred, and unresolved. The native screen specification generated from observed nodes is mandatory for Figma-backed handoff. The separate Figma Specs product is used only if the user requests it or it is the selected source: its availability and target plan must be checked. For the separate Specs product, use its product UI with the requested file and preserve content and comment anchors before and after edits; this Draftmaru integration does not claim a Specs authoring API. A screenshot is not proof that the Spec's text was read. If Figma Specs is unavailable, retain and label the required external native-readback screen specification; this does not waive native annotations, component instances, variables or the handoff gate. Do not call ordinary text or comments a Figma Spec.

Pin evidence to the exact selection: file key, node IDs, observed version if exposed, read time and saved response/rendering path. If the host exposes no Figma version, record `unknown` plus the captured response hash; a response hash identifies that observation, not the current remote file. Re-read affected selections before relying on them after changes. Compare each fact against its selected authority from the run record; preserve disagreements rather than replacing brief intent with visual inference.

## From brief to editable screens

Inspect existing pages, local/published libraries, tokens, and relevant Code Connect links. Reuse suitable components and variables; create local components for genuinely repeated UI when appropriate. Give semantic names, retain editable text and hierarchy, use auto layout for related items, and keep stable requirement IDs distinct from Figma node IDs.

Create wireframes and final designs as separately identifiable artifacts linked to the same screen IDs. Ground visual hierarchy and styling in the product purpose, audience and real content; honor the brief, including restrained designs, and avoid unexplained placeholder content. Save the IDs and version evidence returned by writes. Verify the actual hierarchy, text, chosen component instances and variables, and inspect a real rendering for overlap, clipping, states and viewport behavior. Include a lightweight design accessibility pass for contrast, meaning conveyed by more than color, visible focus and interactions that do not depend only on hover; consider reduced motion when motion is present. Check these again in the actual application where applicable. A screenshot alone is not evidence of editability or functional completeness. Generated images and font availability follow the selected local plugin API, font loading and product permissions; do not misreport placeholders as final assets.

## Planning information and reactions

Write native `annotations` on supported screen/control nodes and read them back with action/state coverage. If native annotation support is blocked, keep the Figma handoff pending/blocked and report the affected node IDs; an external mapping can preserve work but cannot satisfy the native gate. User-editable source documents remain the authoritative home for detailed behavior and decisions.

Create actual prototype reactions for requested interactions, not just arrows. Where the host supports it, the Plugin API uses `setReactionsAsync` and exposes `reactions` for readback. Check the trigger and every action's type and required fields; check destination existence only for actions that have destinations. An action can use BACK, URL, a variable, or other behaviors without a destination node. Prototype playback and real application behavior are separate checks. If a step fails, record the error and affected screen IDs; do not invent a transition or infer playback from a write receipt.

## Figma to code and round trip

Use actual Draftmaru native readback, the generated screen specification and an export/rendering of the selected nodes. If extra fields are needed, use a reviewed local SDK getter/export or a scoped REST read. Read large documents by relevant page/children instead of treating a partial response as the whole file. Compare screenshot, hierarchy, node text, states, variables, components, assets and reactions with the brief. Discover and reuse existing Code Connect mappings and actual repository components when applicable. Creating a new mapping is a separate operation with its own tool and permission rules; do not present an existing mapping as newly published.

A locally authored import must be inspected for editable layers, design-system component links and parity; an HTML/SVG/source input alone proves none of them. A code layer or Make import is a different artifact again. Clearly label which conversion occurred and whether it was actually inspected. Implement only from current, reconciled evidence; a parallel code draft made while Figma is unavailable is a useful partial result, not a verified Figma-to-code round trip.

## Evidence for each phase

| Phase | Minimum evidence before calling that phase verified |
| --- | --- |
| Brief | Source snapshot/version plus requirement, screen, state, action and acceptance coverage, with unknowns listed. |
| Wireframe | Actual Figma node IDs, editable hierarchy and reviewed layout for the requested screens/states. |
| Design | Actual updated node IDs, relevant component/token usage and reviewed rendering; note visual defects. |
| Native handoff | Actual screen/control annotations, component-set instances and bound-variable modes/aliases validated against the expected contract; pinned receipt and generated screen specification. |
| Prototype | Actual reactions read back; playback separately recorded. |
| Extraction | Required node/content/reaction sources reread, reconciled with brief; unavailable sources and gaps listed. |
| Frontend | Actual diff and relevant checks; run affected flows in a browser when practical. For persistent data, check read/write errors and relevant stale or concurrent writers. |

If quota is exhausted, stop Figma retries. Preserve the last successful results and unresolved operations in the run record, work independently where permitted, and resume only after access is restored and current target state is inspected. Recheck changed descendants rather than silently reusing stale evidence.

If a required Figma operation is unavailable, explicitly set the affected phase and dependent extraction/parity phase to `blocked`, with the error and resume condition. A placeholder URL, local screenshot, code-generated mock or local freshness manifest cannot satisfy actual Figma node, reaction, editability or playback evidence. Use the [live example workflow](live-example.md) to keep independent work actionable while preserving this boundary.
