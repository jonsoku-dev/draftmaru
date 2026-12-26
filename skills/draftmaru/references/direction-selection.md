# Choose a direction and get it approved

Start a new UI or redesign from the real brief, the existing product and the design system.

- `direct`: one draft, for a request with a concrete direction, a reference or a single design.
- `compare`: 2 or 3 drafts, when the user asks for a comparison or the work needs a choice of direction.

These are not permission to produce now: a URL given only for research or reference, a general policy sentence, or an earlier selection. A request to stop or hold cancels an existing approval. A request without Figma, or for text only, does not allow Figma access.

At each start follow the [startup check](../../../docs/installation.md#automatic-startup). The [guide](../../../docs/guide.md) explains use. This document has the contract for input, review and approval.

<a id="design-and-development-together"></a>

## Design and development together

1. Run `route_design.py` on the real request, with the [decisions stated](design-routing.md#state-the-decisions). Continue with a local review only if the user explicitly excluded Figma. A `web-design` import of an existing site, or one capture, is not the finished design of a new app.
2. First define colors, type, spacing, corners and the main shared components. Connect the role and instances on each screen, and draw the main actions and the failure and return states. In this phase make only review layouts and static samples. Hold back project setup with an outside tool, such as LINE Starter, and any change to app source.
3. In the approved Figma scope, prepare one `direct` draft or the requested `compare` drafts. Do a full actual read, and compare the plan and annotations of each screen, the linked description board, the main components and instances, and the start, navigation and return of the prototype. If a new target page is needed, check first that the current scope allows it.
4. If app work is included, for one draft or several, show the `presentation` that `verify-native-review` returns as your final answer, and stop. The user does not have to type a review ID or hash. Its language follows `specification_locale` of the graph. Keep the links and identifiers visible. The first request, or "go ahead as you think best", does not approve the finished design. Run `admit-direct` only after the real user later replies in the same conversation with "Approve design", "The design is final", "시안 확정", "디자인 확정" or "デザイン確定". For a comparison, run `select` on the user's real choice among the presented drafts.
5. Do not reuse an earlier decision after the user approved and then asked for another design, a change or a hold, or after a new review version. Asking for the status or simply to continue does not change the decision. After an explicit withdrawal, a new user decision is needed. Do not overwrite existing files; if the content of the review changes, start in a new directory.
6. Run the command below immediately before you create or change the app. `promote_idea.py --prepare-only` also writes instructions to build the app, so the same approval applies to a combined request. If it fails, do not start the app work; find the changed input or withdrawn decision. This check judges only whether the current input is valid. It installs no hook that blocks other plugins or the shell.

```sh
python3 -B "$TOOLS/design_actions.py" admit-implementation --selection reviews/r1/selection.json --graph PRODUCT_GRAPH --brief brief.md
```

## What a comparison keeps fixed

Keep the proposed product and content, target language, purpose of the visit and main action the same. The 2 or 3 `compare` drafts must differ clearly in composition, in the roles of type, and in the first action or next scene. A `direct` draft gets the same quality review. You can use licensed existing artwork or temporary images in a comparison. Keep the cost and evidence of final artwork and of draft references apart. A preview must have no side effects such as a live booking or share.

`candidate-spec.json` has the shared content file and, for each candidate, `id, title, source, review, graph, composition, typography, interaction, previews`.

- `source` is the draft HTML. `review` is HTML with the explanation and palette.
- `previews` has two rows of `path, viewport, width, height`: the real comparison images for mobile and desktop.
- `required_text` in the shared content lists the fixed text to compare.
- Set `specification_locale` in the graph of each candidate to the language of the user: `ko`, `en` or `ja`. Without it, the review texts and the specification have Korean labels.
- The graph of each candidate declares screens, actions, functional states, readable annotations, and the token and sample plan. An annotation link points to a real element of the draft, and the review document shows the tokens and components.
- `design_foundations.palette.samples` has at least 2 samples for each candidate, as main and secondary uses. With only 1 it is refused before any write to Figma.

## Run and judge

Run these from the project directory. `TOOLS` is the `tools` directory of the installed plugin.

```sh
python3 -B "$TOOLS/design_actions.py" graph --format mermaid
python3 -B "$TOOLS/design_actions.py" draft --project . --brief brief.md --research research.md --from-existing candidate-spec.json --mode compare --out reviews/r1
python3 -B "$TOOLS/design_actions.py" review --manifest reviews/r1/directions.json --judgement agent-review.json
```

- The first command prints the canonical state transitions.
- `--mode` follows the resolved request. Leaving it out is only for old documents; state it for new work.
- State `--review-destination figma` or `local` in the same way. If the command answers that the brief says something else, no option overrides it. Read the brief again. If you still think that the user wants the other destination, ask, and add the answer to the brief in the words of the user.
- A later message such as "Design a dialog with cancel and save" can be new work or an order to stop. The check then names the message and refuses, for one draft and after the choice of a comparison. Ask the user once whether to go on. An answer such as "yes", "go on" or "계속해 줘" clears it, and so does the request itself or a new choice; another message does not. A plain stop ends the request until the user sends it again, and a choice until the user chooses again.
- A `direct` input needs `direct_instruction.request_text`, the full real request, and `anchors` with literal excerpts of the brief that keeps the request. If you use a reference file, pin its real path and hash. An attachment or URL alone is no approval to produce. If `draft` returns `unclear` with the option `--mode`, `admit-direct` will refuse this request. Ask the user before you go on.

Write a new `agent-review.json` as `draftmaru-artifact-critique-v3`. v3 runs the quality gate as with `--expert --aesthetic`, and needs a reason for each warning of `design_quality.py --expert --aesthetic` ([visual quality](visual-quality.md)). Do not rewrite an existing v2 review. Link the pins of the current brief, native_layout, candidate source, review, graph and previews, and the candidate hashes. For each observation on purpose, information hierarchy, typography, layout, assets, responsiveness and interaction, record the artifact, locator, literal excerpt or capture area, observation, reason and resolution. A string match, a hash or a review score does not prove visual quality. Keep `visual_quality: unverified` until you really looked. Do not open a forbidden image, browser or Figma to do the review.

**What you present.**

- A new comparison shows the current review ID and hash, every candidate ID and hash, and the pinned review and preview links in the actual final message or question. For Figma, it also shows the verified native link of each candidate. An answer to a question must belong to that actual question. Code formatting and natural wording do not change the meaning of an approval.
- `compare` presents the review HTML and real previews, and waits for a later real user choice for the review ID and hash in `selection-prompt.txt`.
- `direct` reviews the same material but makes no selection prompt. A local draft is `SELECTION_READY`. A draft for Figma is `NATIVE_REVIEW_PENDING` until the actual native review. If Figma is not allowed, leave that review blocked and continue only the allowed local work.

## Review in Figma before the selection

The default destination of a new design is ordinary Figma Design. This path is used if you give no destination. Only a brief that explicitly asks for local HTML can use a local review; "no Dev Mode" or "no Figma MCP" is not such a request. After the agent review, a Figma destination is in `State.NATIVE_REVIEW_PENDING`. If the user forbade Figma, do not run this path.

1. **Input.** Use the screens, actions, states, two-way links and the editable layout of the canonical candidates. Create the editable layout file in the same project as the review material, and declare `"native_layout": {"path":"native-layout.json"}` in the candidate specification.
2. **Workspace.** Register the fixed workspace once with the ID that Figma Desktop issued, and reuse it for the review and production of every project. Do not register a manifest for each task. If another ID wrote private data, keep its original package and check the scope of a migration. The menu for the one-time registration is **Plugins → Development** in Figma. It is not Dev Mode and not a paid feature.
3. **Prepare and run.** Fix the target file and prepare a review task with `figma_workspace.py prepare --kind review`. The same plugin in the target file then makes a draft page, separate from existing production pages, with drafts, components, variables, annotations and a prototype. Mark raster artwork or web captures as different from editable elements.
4. **Verify.** Save the original readback that the plugin returns and run the verify command. `State.WAIT_SELECTION` needs a review page that matches the current candidates and real annotations, palette, variables, click sources, destinations and return links.
5. **Description board.** Each draft has a readable board next to the screens. Real screens and buttons have a short human annotation with a link to the full spec on the board, and the board links back to the exact target. The text and the private spec metadata follow the screens and actions of the same graph. Keep technical details and annotations of earlier owners separate, and update and verify them by the [description contract](../../../docs/guide.md#readable-specifications).
6. **Present** the Figma page, the annotation board and the prototype start link to the user. Do not show only an HTML link, and do not treat a prepared plugin package as a result.

```sh
python3 -B "$TOOLS/figma_workspace.py" prepare --workspace "$WORKSPACE" \
  --key direction-review --title "Design direction review" --project "My project" --kind review -- \
  --manifest reviews/r1/directions.json --file-key "$FILE_KEY"
# Run this after the user opened Draftmaru from the fixed WORKSPACE/manifest.json once.
python3 -B "$TOOLS/figma_control.py" run --workspace "$WORKSPACE" --key direction-review \
  --operation create --file-key "$FILE_KEY" --page-id "$PAGE_ID" --expected-revision "$REVISION"
python3 -B "$TOOLS/design_actions.py" verify-native-review --manifest reviews/r1/directions.json --readback ACTUAL_FIGMA_READBACK.json
```

Users need neither Computer Use nor the official Figma MCP. For first registration, restart and real verification follow [installation](../../../docs/installation.md#register-workspace) and the [guide](../../../docs/guide.md).

### Roles and real values

A role name is a purpose. The native type, value and uses are a separate contract. In `design_foundations.roles[].native` declare `type: "FLOAT" | "STRING"`, `value` and `bindings: [{key, field}]`. `key` is the semantic key of a candidate, viewport, state and layer, or of a real component or instance. If the target or property is not in the real layout, or the value or type differs, the import is blocked. Do not replace a font size with a family name, or bind one representative size to all body text. Split different sizes and families into separate roles.

The bundled `examples/native-direction-review` has these roles. The candidate prefix is added once to the real variable name.

| Role | Canonical token → alias | Native value | Used by |
| --- | --- | --- | --- |
| Reading size | `type/body` → `size/body` | `FLOAT: 16` | `fontSize` of the 16px body in both viewports, and of labels in the main component and screen instances |
| Reading family | `type/family/body` → `font/family/body` | `STRING: "Inter"` | `fontFamily` of the same text; size and layout do not change |
| Content gap | `space/content` → `space/base` | `FLOAT: 24` | `paddingLeft` and `paddingRight` of the main component and screen instances in both viewports |
| Control radius | `radius/control` → `radius/base` | `FLOAT: 6` | `cornerRadius` of the same controls |

For example, a binding of Reading size is `{"key":"bulletin.desktop.component.Primary.label","field":"fontSize"}`. The sample generator first compares the declared uses with the real layout and control values, and updates the graph and layout pins together. `python3 -B tools/run_tests.py test_native_direction_demo.py` checks only that the generated source is byte-identical and that missing targets and wrong values are refused. A real Figma result needs its own read check.

The table is the full scope of these roles. Do not report that headings, the annotation board or the small text and spacing of the explanatory palette use the body role. Even if such a value is linked to a real token, it is not a verified use in the role contract. The 14px vertical padding of the sample button is no evidence for the 24px Content gap.

This path needs no Dev Mode, paid upgrade, hook or Computer Use. The user only runs the plugin and saves results in Figma. If you operated a Figma presentation with approval during development, record the routes that you walked yourself separately from the number of links that a program checked.

<a id="selection-and-next-steps"></a>

## Selection and next steps

For `compare`, the real user's answer must name a candidate. If the answer asks for new drafts, or says that they are not visible, the state stays unselected. A helper must not write a test approval file, or treat an earlier type choice, a delegation or elapsed time as approval. Run the command below only on a host where you can confirm a real managed user turn after the current presentation. Checking a local record is not cryptographic identity. In Claude Code, only an ordinary message of the user or an answered question card counts. On a card in either host, use `selection-prompt.txt` as the question and the candidate ids as the options. Text typed after a slash command does not; ask the user to repeat the choice as a message.

```sh
python3 -B "$TOOLS/design_actions.py" select --manifest reviews/r1/directions.json --user-event ACTUAL_MANAGED_USER_EVENT --out reviews/r1/selection.json
python3 -B "$TOOLS/design_actions.py" validate-selection --selection reviews/r1/selection.json
```

For `direct`, do not invent a comparison. Check the scope and current pins of the real request. A managed record of a user request from before production is valid too. A conditional policy, research, a hold or a withdrawal is not permission.

```sh
python3 -B "$TOOLS/design_actions.py" admit-direct --manifest reviews/r1/directions.json --user-event ACTUAL_MANAGED_USER_EVENT --out reviews/r1/selection.json
python3 -B "$TOOLS/design_actions.py" validate-selection --selection reviews/r1/selection.json
```

Then:

1. Pin the selected composition, concept, reference images and full role list with `asset_batch.py --selection …`.
2. Immediately before the host call, validate the current request again with `design_actions.py generate-requests --selection … --batch … --requests …`. Continue only after the host returned real generated images.
3. Build a Figma bundle that needs assets with `design_bundle.py --selection … --batch … --asset-receipts … --design … --graph … --out …`. A trial before approval uses `--draft-only` explicitly, and makes no installable plugin.

After the selection, check the real annotation text in Figma, the ID, placement and main component link of the palette samples, frames that grow with their text, and the color, type, padding, gap and radius tokens really in use. A planning HTML or a list of colors does not count as native use. If a selected file or the canonical graph changes, review again and keep the earlier record as history.

For method, see [comparing drafts in Impeccable](../../../vendor/skills/impeccable/reference/visualize.md), [design-taste-frontend](../../../vendor/skills/design-taste-frontend/SKILL.md) and the [decide phase of Google Design Sprint](https://designsprintkit.withgoogle.com/methodology/phase4-decide). Check the bundled originals with the [dependency check](skill-dependencies.md). The user's current instruction decides which tools are allowed and who makes the final decision.

### Color plan

Connect each color role to a real consumer: the background, shape fill, text ink, or the fill or ink of a control in use on a screen, text or component. A plain gradient stop does not count as a semantic token use. A stroke counts only if that path supports a real property binding. A token list, legend or palette sample does not replace a use on a screen. The normal preflight blocks unused colors before any write to Figma, so add the intended consumer or remove the role from the plan, and validate the draft again. After the import, read back the real paint and variable bindings. A verified exploratory draft is neither a human selection nor approval to produce.

### Grids, Auto Layout solver and scoped variables

1. **Two grids (`layout_grids` and `GRID` Auto Layout).** If a screen in `state_layouts` has no `layout_grids`, the runtime applies a default grid by width as a `GridStyle`: 12 columns, gutter 24 and offset 64 on desktop (>= 1024px), 8 columns on tablet (>= 640px), 4 on mobile, plus a hidden 8px `GRID`. You can also declare `layout_grids`.
2. **Coordinate solver (`origin`), 2D `GRID` and `wrap`.** With `"origin": [x, y]` or `layout.auto_solve: true` in `containers`, `solve_container_geometry` computes the child coordinates of `VERTICAL`, `HORIZONTAL` (with `wrap: true` and `counter_gap`) and `GRID` (`columns`, `column_gap`, `row_gap`). This prevents the error `declared flow contradicts pinned geometry`. You can also declare `min_width` and `max_width`.
3. **Two-level scoped variables and `codeSyntax`.** A primitive that is only an alias target is hidden with `hiddenFromPublishing: true` and used through a semantic variable. Every variable gets the smallest `scopes` for its use (`TEXT_FILL`, `FRAME_FILL`, `GAP`, `CORNER_RADIUS`, `FONT_SIZE` and so on, not `ALL_SCOPES`) and `WEB` `codeSyntax` (`var(--token-name)`). If the one-mode limit of a Starter plan refuses more `modes`, the runtime falls back to `starter-single-mode` without an error.
