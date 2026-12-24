# Local Figma Design bridge

This folder holds the code that runs inside Figma. The registered workspace plugin uses it, and so do the standalone import kits that `tools/figma_bridge.py` builds. Each kit has a copy of this file. The links here are relative to `figma-bridge/` in the Draftmaru plugin; in a copy, open them in the plugin folder.

A standalone kit imports reviewed local design data without MCP, API keys, network requests or model calls. The optional paired companion connects only to its own loopback helper. The input is `resolved.json` of the design compiler: resolved tokens, component variants, and screen elements of kind heading, text or component. The bridge does not parse HTML or implement application behavior. Optional `target_screen` becomes native click navigation. `action_id`, trace IDs and annotations are declared metadata; they do not prove that the application action ran.

## Main route: one registered workspace

Set up one private workspace ([installation](../docs/installation.md#register-workspace)), register only its `manifest.json`, and let Codex [prepare and run tasks](../docs/guide.md#run-work). The panel shows status only: it does not open tasks, chat or save JSON. Workspace preparation needs protected POSIX files on macOS or Linux; elsewhere use the standalone kits below.

- `PRIVATE_DIR/manifest.json` refers to immutable code and UI generations. To move to another computer, copy the whole private workspace, including hidden directories.
- Private plugin data belongs to the Figma plugin ID that wrote it. You cannot relabel packages or paired state of another ID. Keep the original plugin and ID, or prepare an explicit migration from an actual old readback.
- Do not share the private workspace or relay credentials as a public bundle.

For existing private loopback workflows, workspace `import` accepts `--paired-state PRIVATE_STATE` only when its plugin ID, file, page, source hash and running endpoint match. A paired direction review uses `--pair-dir` with `--receiver-port` on a `review` task, and the original receiver receipt and download contract. See the [private receiver commands](../docs/guide.md#paired-receivers); they do not send a chat message.

The rest of this file describes the standalone kits and the optional paired companion. They are not the default route for new work. Their ID, private data and native evidence checks stay in force.

## Paired app sync

Start the helper once from the plugin root. Use the `resolved.json` of the original import, the native ID of the import page (`2:77` is an example), the Figma file key and your numeric development plugin ID from Figma. Keep the private state directory outside the app project.

```sh
python3 -B tools/serve_figma_sync.py --project PROJECT --resolved ORIGINAL_RESOLVED --page-id 2:77 --file-key FILE_KEY --plugin-id FIGMA_ID --state-dir PRIVATE_DIR [--prior-sync PRIOR_APPLIED]
```

1. In Figma Desktop, import the printed `PRIVATE_DIR/plugin/manifest.json` with **Plugins → Development → Import plugin from manifest**. Keep the original plugin ID, so that the plugin can read its private metadata.
2. Open the paired file and import page, and run the plugin.
3. Without earlier apply history, click **Update app** on the unchanged import first. This saves its baseline.
4. Edit supported token values and click **Update app** again. The plugin reads only the paired current page and applies its changes to the app.

To continue an earlier chain, give the outer folder of the last successful apply with `--prior-sync` at the first setup. A plan without an apply cannot start a chain.

Keep the helper running. To resume its saved chain, restart it with the same private directory and unchanged pairing inputs: file key, page, source stamp and apply chain. A change of the token structure or variable bindings needs a new imported bundle, page and baseline; keep the old chain. The generated plugin and state contain a secret pairing key. Keep them private and outside the app, and never share or publish them. The companion uses an authenticated loopback write API and needs no remote Figma MCP. Unpaired kits have no network access.

A separate read-only loopback server serves the real app comparison. Expected colors and dimensions come from native Figma measurements, not generated CSS: all four padding sides, all four corner radii, and the font size of a variable-bound button label, compared with browser styles in CSS px. During a live sync click with earlier paired state, the helper captures the real app before and after the apply and compares each with its native values. Missing or mixed native values, ambiguous labels or bindings, and a missing earlier app capture stay `unknown`.

Selector support covers only the review-cards example. Unsupported fields and ambiguous mappings stay unverified. Screens declared in the graph, static class candidates and browser comparison results are different observations. A passing unit or mocked Plugin API test does not prove a native button run, visual parity or app interactions; verify affected states and real pointer and keyboard behavior separately. [Token sync](../skills/draftmaru/references/token-sync.md) has the scope, manual JSON planning and chained edits.

## Build and open an unpaired kit

1. Generate the local design-system output and review `resolved.json` with its wireframe and styled previews. The command below does not perform the review.
2. In Figma Desktop, use **Plugins → Development → Create new plugin** to get your numeric plugin ID. This one-time setup uses no MCP or model tokens. Compute the SHA-256 of the exact reviewed `resolved.json` bytes, then run:

   ```sh
   python3 -B tools/figma_bridge.py --input PATH/resolved.json --reviewed-sha256 REVIEWED_SHA256 --out NEW_DIRECTORY --plugin-id YOUR_FIGMA_ID \
     --selection PROJECT/reviews/rN/selection.json --product-graph PROJECT/graph.json
   ```

   This runs only after a real user selected one direction ([direction selection](../skills/draftmaru/references/direction-selection.md)). Add `--batch … --asset-receipts …` when the selected scope needs generated assets. Before a selection, use `--draft-only`, which writes `draft-preview.json` and no plugin.

3. In Figma **Desktop**, open a Design file, choose **Plugins → Development → Import plugin from manifest**, and select `NEW_DIRECTORY/manifest.json`. Run the plugin under Development. This is not the same as publishing a Community plugin. A build without `--plugin-id` still needs the selection; it reports `manifest_identity: obtain-figma-id-before-import` and is not ready to import. The compiler never invents an ID and cannot check offline that an ID exists or is yours; use your own development ID.
4. Click **Import or reopen**. The first import creates a dedicated page and a local variable collection. A repeated click checks the required native annotations, instance links and token bindings again, then focuses the same payload and keeps your edits. Missing native semantics block success; your edits are never removed.
5. For a changed payload, check **Import a separate copy**. It adds a page and collection and never updates earlier imports. Do not use it only to find an existing import. A failed import rolls back only the objects that it created.

Keep the plugin ID when you rebuild, so that the same plugin can find its private metadata; another plugin ID cannot read it. Pages that you duplicated with **Import a separate copy** have the same semantic IDs but different native Figma IDs.

## What the import creates

- Screens are vertical auto layout frames with editable text.
- Each component variant is a native main component. Where `combineAsVariants` is available, components become native component sets with a `Variant` property, also with one variant. Otherwise individual components remain and the panel reports it. Repeated uses are instances with editable text overrides.
- Local color, dimension or number, string or font family, and boolean variables keep their aliases. Supported bindings are background, text and border color, padding, corner radius, spacing, font size and available font families. An unsupported variant property is rejected at compile time.
- Declared fonts must be installed. The import fails instead of falling back to Inter.
- `1rem = 16px`, as in the local SVG preview. This is a fixed assumption, not a measurement of the browser's root font size. Original CSS values, units and token names stay in the plugin data of the variable and in the readback.
- Color alpha is in the RGBA variable value. Bound paints keep opacity 1, so that alpha is not applied twice.

The compiler derives the required annotations of screens and controls from trace IDs, the declared action, target and state, component variants, token properties and any supplied text. The native `node.annotations` API must keep them. A missing or unsupported required annotation fails the import and rolls back the new objects; metadata cannot replace it. The compiler also writes `expected-native-handoff.json`, a contract for the shared validator made from the reviewed screen and control IDs, actions, states, component references and token bindings, so you do not write native IDs by hand. New and repeated imports check real links from instance to main component and native variable aliases on the components in use. A library of unused components or unbound token values cannot pass.

Offline compilation and SVG or manual exports stay available for historical or local-only designs. Their bundle is `pending_native_handoff`, never native acceptance.

## Read the current state

After you edit text, styles, variables, components or prototype reactions in Figma, click **Read current design**, then **Save JSON file**. If the host blocks the download, copy the text from **View raw JSON**.

The file covers **the open page that this plugin generated**, including children that you added; open that page before reading. Other pages are excluded. It contains native IDs, current geometry, text and style values, bound variable aliases, the main component of each instance, reaction destinations, collection modes and variable values. Declared annotations, action IDs and trace IDs are under `declared_metadata`, apart from observed attributes. Actual annotations are in `annotations` with an observed or unavailable status. A copied node keeps its declared ID, so the inspection reports native IDs and does not treat a declared ID as unique.

Inspect a saved readback locally:

```sh
python3 -B tools/figma_bridge.py --check-readback PATH/figma-flow-readback.json --input PATH/resolved.json
```

- The command checks the export shape, unique native IDs, and reaction and variable references.
- With `--input`, each page stamped with the source hash is compared with that source on its own. Coverage is never combined across pages or source hashes, and each page uses only its own collection. `origin_stamp_match` describes only the declared stamp.
- `matches_supplied_source` is true only if the compared state of every matching page matches: native token names, types, values and aliases across the exported modes, screen names, element text and native click targets.
- `import_checks` of each page report `match`, `changed`, `missing` or `unsupported`, with the current values and native target IDs. An edited alias target is found even if the alias reference did not change.

For an acceptance gate, add `--require-match`. A mismatch or missing required native semantics then exits nonzero. The gate also checks the generated screen and control annotations, real instance links, bindings on screen instances and each corner radius alias. It runs the shared `native_handoff.evaluate` check against the contract derived from the source for every matching page, and the report includes that contract and the observed screen specification of each page. `--expected EXPECTED.json` can add a stricter custom contract; it neither enables nor bypasses the default gate. You can still inspect historical exports with partial coverage, but plugin metadata and source stamps do not replace native evidence.

Generate the observed screen specification from the saved readback and the compiled contract:

```sh
python3 -B tools/native_handoff.py --readback PATH/figma-flow-readback.json --contract NEW_DIRECTORY/expected-native-handoff.json --out NEW_HANDOFF_DIRECTORY
```

A single exported page is selected automatically. For several imports, give the observed page ID with `--page-id`. The output has `report.json`, `screen-spec.json` and `screen-spec.md`. Bind the same readback and contract in `bindings.native_handoff` of the project and run `tools/check_project.py` to pin their hashes to the project gate. A static screen may have no controls, but its reusable instances still need native annotations and bindings.

Without `--require-match`, a difference is reported in the JSON as a false match with an explicit status; a successful process means only that the inspection finished. A malformed export fails. Targets outside the export scope are reported, not dropped. A missing source stamp gives `current_compared_state: source-mismatch`. The comparison does not cover arbitrary visual edits, all bindings or running an action. It does not authenticate where the JSON came from or prove visual parity, and a digest in declared metadata is not evidence of a live run.

## What the tests cover

Offline tests run the compiler and the plugin lifecycle on an in-memory double of the Plugin API: first import, repeated focus that keeps edits, a separate copy, protection of a changed payload, variable aliases and bindings, variant sets, native annotations and hosts without them, instances, navigation, readback and rollback after a failure. Simulated readbacks test drift of values, aliases, text and reactions. These tests do not run Figma; check frame fit and prototype playback in the editor.

## API references

API shapes follow Figma's documentation and the plugin typings pinned in `library/figma-api`:

- [Manifest and network policy](https://developers.figma.com/docs/plugins/manifest/)
- [Variables and bindings](https://developers.figma.com/docs/plugins/working-with-variables/)
- [Node properties, reactions and plugin data](https://developers.figma.com/docs/plugins/api/node-properties/)
- [Native annotations](https://developers.figma.com/docs/plugins/api/Annotation/)
- [Component set creation](https://developers.figma.com/docs/plugins/api/figma/#combineasvariants)
- [Official Plugin API typings](https://github.com/figma/plugin-typings/blob/master/plugin-api.d.ts)

The runtime uses the async page, variable and reaction APIs that dynamic pages need. `createVariable` and `setBoundVariable` receive objects, not the deprecated ID overloads. Native actions use `actions` and `resetScrollPosition`. The development manifest enables the private Plugin API only to read the current file key for native evidence, as in the paired companion. This adds no remote transport: unpaired builds keep network `allowedDomains: ["none"]`. No proposed APIs are enabled.
