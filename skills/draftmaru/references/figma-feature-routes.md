# Feature routes

Official documentation was checked on 2026-11-13. This page helps you choose a real path for a product feature. It does not promise that every Figma feature can be automated, round-tripped or accepted. Check three things separately: what the official documentation supports, what Draftmaru implements now, and what the target account may do. Choose in this order: registered Draftmaru → a separate local SDK plugin if needed → REST or the product UI. Plans, seats, betas and rate limits can change.

## Choose the path

Make or change layers on a Design canvas with [design-ops](design-ops.md) first. The Plugin API names below explain how it works. Use a separate SDK plugin only for an API that is not in the [capability list](../../../docs/figma-capabilities.md).

| Path | Good for | Needs, and proof of completion |
| --- | --- | --- |
| **Draftmaru local control** | Design import, review, discover, limited edits, token sync and registered recipes of this repository | A task prepared in the fixed workspace, the running plugin, and the exact file, page and revision. The agent handles `context`, `profile`, `prepare`, `run` and the readback check. The panel only shows the context and state. [Local bridge](../../../figma-bridge/README.md) |
| **Draftmaru design-ops** | Make, change and view screens, layers, components, variables, styles, prototypes and motion | The plugin is open on the target page and the control server runs. No preparation or reopening for each document. Proof: values read back, saved PNGs and the receipt. [How to use it](design-ops.md) |
| **Separate local SDK plugin** | A public Plugin API that is not registered in Draftmaru | Its own manifest and Figma ID, the permissions it needs, and a real run in the target editor. It is not the Draftmaru viewer. Do not present it as a path for requests, approvals or tasks. [Plugin API](https://developers.figma.com/docs/plugins/api/figma/) |
| **REST** | File JSON, renders, comments, versions, events, admin data, permitted variable changes | Token scope, file access, plan and rate limit. Not a path for ordinary edits of canvas nodes. [REST](https://developers.figma.com/docs/rest-api/) |
| **Product UI** | Enable or publish a library, merge a branch, present, publish a site, manage an account | Open it with the right product and permission. Follow the repository's browser and Computer Use rules and the user's scope. |

**Record before you run:** the feature, product and editor, target URL and node ID, chosen path, read or write, the permission and cost limits that the user confirmed, and the real value to check afterward. The plan and seat in the profile are what the user declared, not a measured subscription. An API in the documentation does not become a Draftmaru input format by itself. Run `design-grid` with the [workspace recipe](../../../docs/figma-recipes.md#run-design-grid-through-draftmaru).

"Check the alignment" is the `alignment-audit` route. Use a viewer preset, a local screen rule or a read of named Figma nodes from the [guide](../../../docs/guide.md#alignment-audit). Give the result in the conversation.

Prototypes, annotations, screen planning boards, and requests for app development after design go to `design-review`. Follow [design routing](design-routing.md): make the design system and shared components first, then check the screens for each state and the flow. Create the app only after the user saw the whole flow and approved it. For just a Smart Animate example between two frames, use `design-motion`.

## Design: structure, layout, vectors, media

| Features | Path | Limits and checks |
| --- | --- | --- |
| Pages, sections, frames, text, shapes | Plugin `createPage`, `createFrame`, `createText`, append and resize; `create`, `set` and `move` in design-ops | Load the font with `loadFontAsync` before you edit text. A dynamic-page document needs async lookup and page loading. [API](https://developers.figma.com/docs/plugins/api/figma/) |
| Auto layout, sizing, constraints | Layout, sizing, padding and constraints of `FrameNode`. Keep the structure and child order that you read and change only the values you need | Switching to auto layout can move children and resize the frame. Setting the value back does not restore the old placement. [FrameNode](https://developers.figma.com/docs/plugins/api/FrameNode/) |
| **Auto layout grid** | `layoutMode = 'GRID'` with the grid row, column and track properties | The official API has GRID. Do not reuse spacing and alignment properties of HORIZONTAL or VERTICAL. A Slot cannot be GRID. [layoutMode](https://developers.figma.com/docs/plugins/api/properties/nodes-layoutmode/) |
| Layout guide grid | `layoutGrids` and layout grid styles | Not the auto layout grid. `layoutMode` alone does not show whether a guide grid exists. [FrameNode](https://developers.figma.com/docs/plugins/api/FrameNode/) |
| Components, variants, instances | `createComponent`, `combineAsVariants`, component properties, making and changing instances | Tell the main component from an instance override. An ordinary frame is not component reuse. [ComponentNode](https://developers.figma.com/docs/plugins/api/ComponentNode/) |
| Vectors, boolean, Draw | Vector networks, paths and boolean API in Design; `boolean`, `flatten`, `outline-stroke` and `transform-group` in design-ops; pencil and brush in the Draw UI | Draw is a tool inside Design. Do not assume `editorType: 'draw'`. Check brush texture, stroke and effects in a real image. [Draw](https://www.figma.com/draw/), [drawing UI](https://help.figma.com/hc/en-us/articles/31440438150935-Draw-with-illustration-tools) |
| Images, SVG, video, export | `createImage` / `createImageAsync`, `createNodeFromSvg` and `exportAsync` in a local plugin; import and export in the product UI | Check byte input, URL fetch, network permission, formats and sizes for each API. The default SDK manifest allows no network, so do not assume URL loading. Check the image paint, its hash and a real export. [Create an image](https://developers.figma.com/docs/plugins/api/properties/figma-createimageasync/), [API](https://developers.figma.com/docs/plugins/api/figma/) |

## Variables, libraries, prototypes, motion

| Features | Path | Limits and checks |
| --- | --- | --- |
| Local variables, collections, modes, aliases, bindings | Async lookup in Plugin `figma.variables`, create a collection or variable, `setValueForMode`, aliases, bound variables | Read the variable type, the mode ID and the bound field together. A JSON token definition does not prove a native binding. [Variables API](https://developers.figma.com/docs/plugins/api/figma-variables/) |
| Sync variables from a server | REST `GET /v1/files/:file_key/variables/local`, the published read, `POST /v1/files/:file_key/variables` | Check Enterprise, organization membership and seat, file permission for GET and POST, and the scope `file_variables:read/write`. The official page has Full seat and guest limits, so check that the account qualifies. Publish before other files can use a change. [REST Variables](https://developers.figma.com/docs/rest-api/variables/) |
| Find and import library variables | Find them with `design_ops.py look --list library-variables` and write `{"$var": "key:..."}`. Inside, this uses `figma.teamLibrary.getAvailableLibraryVariableCollectionsAsync`, `getVariablesInLibraryCollectionAsync` and `variables.importVariableByKeyAsync` | The Draftmaru manifest has the `teamlibrary` permission; add it yourself in another plugin. The user must first enable the library in the UI. The Plugin API cannot enable it. [TeamLibrary](https://developers.figma.com/docs/plugins/api/figma-teamlibrary/) |
| Reuse and publish team components | `find` and `place` of the signed `asset_exchange` check the published key, variant and instance and place it. Import styles with the Plugin API. Publish a library in the Figma UI | [File links, published keys, local storage](../../../docs/asset-exchange.md) |
| Clicks, overlays, navigation, interactive components, variable prototypes | Read `reactions`, write with `setReactionsAsync`, check trigger, action and destination; play the flow in the real Present UI | A native reaction is not the behavior of the app. Check the start, return links, closing an overlay, conditions and variable values as a scenario. [Reaction](https://developers.figma.com/docs/plugins/api/Reaction/), [Action](https://developers.figma.com/docs/plugins/api/Action/) |
| Motion timeline, keyframes, animation styles | **Beta** `figma.motion`; node `applyAnimationStyle`, `applyManualKeyframeTrack`, `timelines`, `setTimelineDuration`; local readback, and playback or export in the Motion UI | Tell a prototype transition from a Motion timeline. The playhead can be undefined. The API can change, so check that the environment and node support it. Review the played or exported result, not only the saved keyframes. [Motion API](https://developers.figma.com/docs/plugins/api/figma-motion/) |

## Development handoff, Dev Mode, Code Connect

Build the implementation input from Draftmaru's actual native readback, the screen specification, the export, and the variable and component data. A separate SDK can also use getters, `getCSSAsync` and `exportAsync`. Generated code does not prove product behavior, accessibility or responsiveness. First check the exact node ID, the real library mapping and the existing components in the target code. [Node API](https://developers.figma.com/docs/plugins/api/FrameNode/)

- **Code Connect** links a design component to a component or snippet in a repository. Map it in the Code Connect UI or with a CLI template, and check the snippet in Dev Mode. It currently needs a Full or Dev seat on Professional, Organization or Enterprise; Professional allows one active library and one framework. Publishing the CLI mapping and publishing the component library are separate steps. [Code Connect](https://developers.figma.com/docs/code-connect/)
- **Ordinary design review** gives readable screens and annotation boards on the Design canvas. Do not make Dev Mode annotations, measurements or codegen a requirement for it. [Native review](design-review.md)

## Another product

| Product | Path | Boundary |
| --- | --- | --- |
| **Widget**, a shared interactive object in a file | JSX and synced state of the Widget API, with a widget manifest for Design | Its lifetime and shared state differ from a plugin. Do not call the Draftmaru panel a widget. It needs its own implementation and state checks. [Widget API](https://developers.figma.com/docs/widgets/) |

## Versions, branches, comments, administration, REST

| Goal | Path | Limits |
| --- | --- | --- |
| Read the current file, nodes, images | REST `GET /v1/files/:key`, `/nodes`, `GET /v1/images/:key` | Check token scope, depth, target ID and rate limit. Do not assume a general endpoint that writes nodes. [File endpoints](https://developers.figma.com/docs/rest-api/file-endpoints/) |
| Version list, past state | `GET /v1/files/:key/versions`, or a version in the file read. Plugin `saveVersionHistoryAsync` saves a named version | The version list is not a restore or merge API. Restore in the product UI with the right permission. [Version endpoints](https://developers.figma.com/docs/rest-api/version-history-endpoints/) |
| Read, compare, merge a branch | `branch_data` in the REST file read, and the branch key. Edit at the branch URL. Create, review, merge and solve conflicts in the product UI | Do not mix the keys of a branch and main. No public REST path to create or merge a branch was found for this page. Check availability by plan and file. [Branching](https://www.figma.com/best-practices/branching-in-figma/), [File endpoints](https://developers.figma.com/docs/rest-api/file-endpoints/) |
| Comments, replies, resolved state | Comments in the product UI, or the REST comments and reactions endpoints | Not the same as a canvas annotation or note board. Send a comment only if the user's request explicitly includes it. [Comments API](https://developers.figma.com/docs/rest-api/comments-types/) |
| Document change events | Document, page and selection events in a plugin; REST webhooks for server notices | A plugin session event is not a webhook delivery. Follow the endpoint contract for permission, security and redelivery. [Webhooks](https://developers.figma.com/docs/rest-api/webhooks/) |
| Organization, members, seats, SSO, security | Admin UI; SCIM, activity logs, library analytics and similar APIs in an authorized integration | SCIM is an account lifecycle API with another base URL and authentication than REST. Permission to edit a design file is not permission to manage the organization. [SCIM](https://developers.figma.com/docs/rest-api/scim/), [REST API](https://developers.figma.com/docs/rest-api/) |

For REST, choose a supported authentication (OAuth, PAT, plan access token) with the smallest scope. Do not read `401` or `403` as "no such feature"; tell account, scope, file permission and plan apart. For `429`, follow the documented limit and retry. [Authentication](https://developers.figma.com/docs/rest-api/authentication/), [rate limits](https://developers.figma.com/docs/rest-api/rate-limits/)

## Decide on a local SDK plugin

1. First check whether a prepared Draftmaru task solves it. Do not send unsupported fields to the existing controller.
2. If a separate Design plugin is needed, create it with `python3 -B tools/figma_sdk_project.py init NEW_DIR --editor figma`.
3. Implement it with the pinned API declarations and recipes, then run the SDK's `check` and `build`. The generated manifest has no network. Declare only the permissions that you need and register it with the plugin ID that Figma issued. Generating, type checking and building are not a run in the editor.
4. The user registers and runs the plugin in the target editor. Verify getters, images and behavior on the real file, page and node. An SDK project is a separate plugin and does not connect to the Draftmaru localhost controller.
5. If the API is missing, or a plan, seat, edit right or beta blocks it, tell `gated`, `unsupported-by-flow` and `unverified` apart, and offer the REST or product UI path. "Unverified" does not mean that the product lacks it. An API specification does not mean that the whole product UI can be automated.

## What Draftmaru implements now

This table describes **the implementation in this repository**, not the availability in the products above. Compare again after the implementation changes.

| Source | Scope | Do not read it as |
| --- | --- | --- |
| `tools/figma_sdk_project.py` | Creates, checks and builds standalone SDK projects with pinned declarations | A run or acceptance in real Figma; the result is a separate development plugin |
| Manifest made by `tools/figma_bridge.py` | A Design plugin with `editorType: ['figma']` | Permission for any file; check the file and page scope and run it from the registered plugin |
| `figma-bridge/README.md`, `tools/figma_control.py` | Bounded review, discover, sync and import operations of a prepared workspace | Free Plugin API JavaScript, running a closed plugin, or an API to choose another file |
| `figma-bridge/design_ops*.js`, `tools/design_ops*.py`, `library/design-ops/` | A closed list of operations that make and change layers, components, variables, styles, prototypes and motion; revert on failure, read values back and save a PNG | Free JavaScript. A listed operation can still be refused by the plan, permission or beta state of the file |
| `figma-bridge/code.js` | (graph import) Local variables and collections, components, variants and screens, native click links with `setReactionsAsync`, readback | All prototype actions, Motion timelines, team library publishing or a round trip of every node property |
| Layout and readback fields in `figma-bridge/code.js` and `semantic_components.js` | The declared sizing, padding and some layout fields, and semantic components | Full import and export of grid tracks, although the Plugin API supports GRID |
| `figma-bridge/native_edit.js`, `tools/native_edit.py` | Changes of allowed fields and existing local variables, pinned to a plan and current values, with conflict and rollback handling | A setter for any field, or a direct change of remote variables |
| `tools/figma_daemon.py`, `device_farm.py`, `design_device_diff.py`, `prototype_journey.py`, `live_token_bridge.py`, `device_review_studio.py`, `figma-bridge/native_fast_read.js`, `device_overlay.js` | Persistent WS/UDS daemon, `blob_store`, signed dynamic plans, approved parallel multi-device farm, 3-layer comparison and sign-off, prototype journeys, non-destructive overlay, studio and live token preview | Visual acceptance on real Figma Desktop, a simulator or a device, when only a mock loopback agent or synthetic PNG passed. Success, when the result is `unverified` (exit code 3): name what `unobserved` lists as not checked |
| `skills/draftmaru/references/token-sync.md` | The limited tokens, bindings and comparison described there | A two-way sync of any file, page, asset, reaction or style |

**Report:** the path used, the product, file, page and node, the getter values before and after, the real image, playback or web behavior, and what permission or verification is missing. Report "found an official path", "passed local tests", "ran in the real account" and "passed product acceptance" separately.

## Graph review board

`graph-review` makes an editable review board on an existing Design page. It links the selected requirements, components and evidence.

## Defaults in the file architecture

- **Grid and `GridStyle`:** `code.js`, `direction_review.js` and `web_design.js` apply a responsive column grid for the screen width plus an 8px grid as a `GridStyle` (`setGridStyleIdAsync`, or `layoutGrids` where that is not supported). `native_semantic_read.js` can read it back.
- **2D grid and `WRAP`:** `design_directions.py`, `figma_draft.py`, `direction_review.js`, `design_system.py` and `web_design_capture.js` support `layoutMode = 'GRID'` (`gridColumnCount`, `gridColumnGap`, `gridRowGap`), `layoutWrap = 'WRAP'` (`counterAxisSpacing`), `minWidth`/`maxWidth` and the `origin` coordinate solver.
- **Scoped variables:** `semantic_tokens.js`, `design_adoption.js`, `code.js` and `web_design.js` apply minimal `scopes`, `WEB` `codeSyntax`, `hiddenFromPublishing` for primitives, 1 to 16 modes in a stable order (`setExplicitVariableModeForCollection`) and a one-mode fallback on Starter.
- **Multi-axis ComponentSet:** `design_system.py` and `code.js` support `component_properties` (`TEXT`, `BOOLEAN`, `INSTANCE_SWAP`), `exposed_instances` (`isExposedInstance`), `cartesian_variants`, a `SectionNode` library, reuse of the local `TextStyle`, `EffectStyle` and `GridStyle` cache, and the reports `text_style_promotions`, `effect_style_promotions` and `grid_style_promotions`.
- **`live-change-sync`:** `relay_view.js`, `graph_design_system.py`, `graph_token_sync.js`, `token_code_scope.py`, `graph_sync.py` and `figma_follow.py` handle `GridStyle`, 2D grid gaps (`gridRowGap`, `gridColumnGap`, `counterAxisSpacing`) and non-destructive CSS proposals from `WEB` `codeSyntax` (`css_diff_proposals`).
- **`auto-refactor`:** `tools/figma_refactor.py` (`diagnose`, `plan`, `verify`) and `figma-bridge/native_refactor.js` (the `'refactor'` variant of `native_edit.py`) turn repeated literals into variables, repeated blocks into a `ComponentSet` with instances, and non-overlapping frames into Auto Layout. They use a dry run first and a rollback guard with undo. `verify` gives `partial` (exit code 3) when the read lacks fields of the plan: name them as not checked.
- **`live-acceptance`:** `tools/figma_live_accept.py` (`check-env`, `template`, `run`, `verify-evidence`) checks the control server, the real session, the SHA-256 readback and the `native-started` journal step. Without a connection it returns `blocked` or `unverified` and never makes up `observed`.
