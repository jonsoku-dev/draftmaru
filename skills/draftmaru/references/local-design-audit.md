# Local design bundle, native handoff and audits

The first paragraphs of [design review](design-review.md) define the environment and the scope of verification for an exploration. Work that needs a new direction starts with real drafts and the user's selection under [the direction contract](direction-selection.md). Before the selection, make only exploratory drafts, reads and audits. A native check that passed earlier is no approval for new production.

This document adds a local design source and audit results to the flow of brief, graph, app and selected tests. Even when Figma is requested, the default is the local output and development plugin described here. Find a route with `python3 -B tools/figma_feature.py route FEATURE` and in [feature routes](figma-feature-routes.md). Prefer tasks that the registered Draftmaru supports; write and review an additional feature as a separate local development plugin with the SDK. Follow the [native workflow and evidence](figma-workflow.md). Do not call the Figma MCP as a first check or a fallback.

## Sources and evidence

| Fact | Source | Separate evidence needed |
| --- | --- | --- |
| Intended behavior and policy | The chosen current brief and active specifications | Comparison with the text, decisions on contradictions |
| Relations and semantic IDs | The chosen product graph JSON | Strict-local relationship check |
| Color, spacing, fonts, components, screen composition | Local design JSON | Compile and preview review |
| Where the design is used | `design-graph.json`, made from the source graph and the design | Hashes of the projection inputs and a link check |
| Implementation and behavior | Code and real runs | Test and browser records |
| Current Figma state | The actually imported file and a readback of it | File and node identifiers, time and scope of observation |

Design tokens are design values, not model tokens. The agent's interpretation and generation can use model quota. This local compile and kit do not call the Figma MCP or Figma AI. They neither provide nor guarantee a Figma seat, edit access, feature permission or credits. Do not infer the state of a remote account from local success.

New UI and redesigns also follow the [design review](design-review.md). A local-only UI needs the same fonts-first and creative review; not using Figma is no exception.

## Make a design bundle

1. Write `version: 1`, `tokens`, `components` and `screens`, using the [example](../../../examples/review-design/design.json). A token has `$type` and `$value`; supported types are `color`, `dimension`, `number` and `fontFamily`. An alias such as `{color.primary}` refers to a token of the same type. Each entry of a component's `variants` links supported CSS properties to token paths. `tools/design_system.py` checks the exact supported scope.
2. The `id` of a screen matches the screen ID in the product graph, and `trace` uses the requirement, acceptance, state and action IDs linked to that screen. Elements are `heading`, `text` and `component`. A button needs the `action_id` of its screen; navigation needs the `target_screen` of that action. Record navigation that the brief does not define as inferred, apart from approved behavior.
3. Give a new output folder, from the plugin root.

```sh
python3 -B tools/design_bundle.py --design /path/to/project/design.json --graph /path/to/project/graph.json --out /path/to/work/design-001
```

4. The new bundle is `pending_native_handoff`. From `index.html`, review `preview/wireframe.html`, `preview/styled.html` and the SVG of each screen. `preview/tokens.css` and `preview/resolved.json` are the resolved design values, and `figma-plugin/` is the import kit. Read the inputs and scope in `bundle.json` and `design-graph.json` too. If an input byte changes, generate again. Do not overwrite an existing source or output folder.
5. The projected graph has dependencies from token → alias or component → screen or action, and the coverage of the design. Read the lists of unused and missing screens and components. Do not write design relations back into the source graph. The whole design file is one shared evidence hash, so a small edit can make many nodes stale; report the real impact path and the hash freshness separately.

The preview is a static draft of limited declarations. A visible button, a generated SVG or a graph link does not prove product behavior, full responsive quality or a match with real Figma.

## Import to Figma and read back

Follow `figma-plugin/README.md` in the kit. In Figma Desktop, register the generated `manifest.json` as a development plugin. If the app asks for an ID, create a new development plugin in Figma and use the numeric ID that it issues.

```sh
python3 -B tools/design_bundle.py --design /path/to/project/design.json --graph /path/to/project/graph.json --plugin-id 123456789 --out /path/to/project/design-bundle-002
```

The number is an example. In the edit target that the user allowed, check the reviewed payload in the plugin and run the import. Observe the variables, components, screens and prototype reactions in the document, then export the readback JSON of the plugin. Record a direct SVG import as a visual alternative only; it does not keep variables, components or reactions.

```sh
python3 -B tools/figma_bridge.py --inspect-readback /path/to/project/evidence/figma-readback.json --input /path/to/project/design-bundle-002/preview/resolved.json --expected /path/to/project/design-bundle-002/figma-plugin/expected-native-handoff.json --require-match
```

This check compares the current native annotations, real instance links, variable bindings and supported source fields. It also runs the shared native handoff check with the contract generated from the reviewed source. The generated `figma-plugin/expected-native-handoff.json` works with the same validator; you do not write a contract or native IDs. `generated_expected_contract` and the `native_handoff` of each page in the report have the observed screen specification. Add the declaration below to the project bindings and pass `check_project.py` too. The check does not prove that the file came from Figma, and does not compare every visual or behavior property. Record the readback export together with the observation of the real file. Making a local kit and simulated Plugin API tests are not a successful import or readback. If the app does not open or permission is missing, leave the step unverified and deliver the local output.

<a id="required-native-handoff-check"></a>

## Required native handoff check

Figma is included if the graph has a Figma node or URL, a visual source is in Figma, or `native_handoff` is declared. The same conditions apply to the registered Draftmaru and to a custom local SDK. The check is for delivering a screen or component. Do not run it for a [small edit](design-ops.md#done-criteria) that changed only values of a few existing layers. Passing `strict-local` or `ssot.py --scope local-only` does not waive it. A purely local output declares no Figma source and keeps its flow.

1. **Design.** From the current brief, define the real action, state, token and component relations for each screen and important control. Write the description in the native `annotations` of the screen and control nodes. Place controls as instances of a real local component set, and connect important properties to real variables. An unused library, a static value or an annotation in metadata does not meet the condition.
2. **Read back** the selected file and page. The standard plugin saves it with **Read current design**. The author of a custom Plugin API plugin runs `readNativeSemantics(figma, page)` from the bundled `figma-bridge/native_semantic_read.js` and saves the return value. Include the file key of the selected Figma file URL as `fileKey`, and record the file key, page ID, time of observation, run record and capture path. A custom SDK reads the same native node, collection and variable fields into this format. Checking a supplied JSON does not prove its remote origin, so keep the capture record of the host separately.
3. **Contract.**

   **Standard bundle:** use `design-bundle-002/figma-plugin/expected-native-handoff.json` as it is. It is generated from the semantic IDs of screens and elements, the declared actions, states and variants, the component relations and the supported bindings. `native_handoff_contract` and `native_handoff_command` of the bundle point to it. Do not rewrite the contract or native IDs. The development plugin API includes the real file key in the readback, and the page ID in the project declaration is the one recorded in the readback.

   **Custom work:** the contract lists every requested screen and important control. Below is an **example of the custom schema**. Replace the values with the real semantic keys, native IDs and variable names of the project, and use the wording of actions and states from the brief. Do not delete a failed requirement from the contract after you see the capture.

`evidence/native-contract.json`:

```json
{
  "file_key": "ACTUAL_FILE_KEY",
  "collection_name": "Product tokens",
  "variables": [{"name": "color/brand", "resolved_type": "COLOR"}],
  "screens": [{
    "key": "SCR-HOME",
    "controls": [{
      "key": "home.play",
      "action": "ACT-PLAY",
      "states": ["idle", "playing"],
      "component_key": "components.play/idle",
      "token_bindings": [{"property": "fills.0.color", "variable": "color/brand"}]
    }]
  }]
}
```

`key` and `component_key` must match a unique `semanticKey` in the current capture, or `semantic_id` of the standard bridge. To use pinned native IDs, give `id` and `component_id` for a screen or control and `variable_id` for a binding instead. An interactive screen needs its list of important controls. A static screen uses `static: true, controls: []`. A static component element uses `static: true` with its real component and bindings; do not invent an action or state. The whole design needs reused instances and bindings that are really in use. The real annotation of a control must contain its `action` and all `states` wordings. The check covers all captured modes and alias values of a variable, and the alias link of the real property. `fills.0.color` checks `boundVariables.color` of the real paint; name a number link by its property, such as `paddingTop`. For the text color or font of a label, `node_key: "home.play/label"` names the real child node of that control.

4. **Declare.** **Add** this field to the existing `bindings.json`. `readback` and `contract` are paths relative to the bindings file, to real local files without symlinks. `file_key` and `page_id` match the target that is really selected.

```json
{
  "native_handoff": {
    "file_key": "ACTUAL_FILE_KEY",
    "page_id": "12:34",
    "readback": "evidence/figma-readback.json",
    "contract": "design-bundle-002/figma-plugin/expected-native-handoff.json"
  }
}
```

For custom work, `contract` points to the `evidence/native-contract.json` that you wrote. For the standard bundle, link the generated file directly.

5. **Run** from the plugin root into a new output folder. If the readback has one page it is chosen automatically; with several, add `--page-id 12:34` with the real page ID. The first command is a standalone check. The second or third is the required acceptance path, which also links the current inputs of the project and the hashes of capture and contract.

```sh
python3 -B tools/native_handoff.py --readback /path/to/project/evidence/figma-readback.json --contract /path/to/project/design-bundle-002/figma-plugin/expected-native-handoff.json --out /path/to/work/native-001
python3 -B tools/check_project.py --init --brief /path/to/project/brief.md --graph /path/to/project/graph.json --bindings /path/to/project/bindings.json --out /path/to/work/check-001
# With an existing baseline, check the current manifest, in which the review and resume procedure pinned the changed bindings and capture.
python3 -B tools/check_project.py /path/to/project/admission/manifest-001.json --out /path/to/work/check-002
```

The standalone command writes `report.json`, `screen-spec.json` and `screen-spec.md`. The project check writes `native-handoff.json` with the current brief, graph and bindings and the paths and SHA-256 of capture and contract, and generates `screen-spec.json` and `screen-spec.md` from the observed nodes, annotations, components, bindings and variable modes. `summary.json` then has these fields. This is an example, not evidence of a run.

```json
{"native_handoff_status": "passed", "native_handoff_receipt": "native-handoff.json", "runtime_status": "not-checked"}
```

Check `native_handoff_status: passed` and `passed: true` in the native receipt. These stay blocked: an unsupported or missing annotation API, an empty contract, a dummy or unused component, an unconnected token, another file or page, and a changed capture. On failure, report the cause and node ID, fix it in the same scope and capture again. Do not change an existing capture or evidence to look like a success. The delivered specification is **a projection of the current native read**. It does not prove every meaning of the brief, prototype playback, or that the web version runs and matches.

Writing a **Figma Specs** document of the Figma product is optional and separate. The external `screen-spec.md` and JSON and the checks of native annotations, components and variables are required for all work that includes Figma. You cannot skip them because Specs is unused or unsupported.

## Audit source dependencies and the brief separately

From the plugin root, give the sources of the chosen project and a new output folder. Inputs must be files inside the project. Repeat `--spec` for more active specifications.

```sh
python3 -B tools/audit_project.py --project /path/to/project --graph graph.json --bindings bindings.json --brief brief.md --spec screen-spec.md --out /path/to/work/audit-001
```

Read the two judgments in `audit.json` and `audit.md` separately.

- **Source dependencies.** A dependency path proved by a supported local static reference and explicit ownership of code or tests, but absent from the graph, is `missing`. A relation with only shared ownership or a declared `checked by` is in `candidates`. Dynamic or unresolved references, ambiguous targets and unsupported syntax or files are `unknown`. Navigation, appearing on the same screen or sharing a file does not by itself establish a dependency of meaning.
- **Consistency of the brief.** A conflict between active rules with the same subject, scope and condition, in a supported pattern, is `fail`. Explicit past rules and examples are kept apart. `unclear` lists each heading, line or file that was skipped because its name looks old. Read them: a heading such as "Order history" can hold the rules of a current feature. For those, run again with `--current 'Order history'`; repeat it for more. Ambiguous conditions and unsupported natural language stay `unsupported`. `review` means that some of the text was not analyzed; it does not prove that there is no contradiction. `pass` too covers only the extracted rules.

Exit code `0` means no confirmed problem in the checked scope. `1` means a confirmed missing dependency path or an active contradiction. `2` means that a review is needed, the scope is incomplete or the input is wrong. Do not add candidates and unresolved items to the count of confirmed gaps. The audit does not rewrite files, approve graph relations or make a new baseline.

## Use the audit for tests and completion claims

`affected_tests.py` audits the chosen manifest, mapping and current sources, and keeps the report in its output. Follow [affected tests](draft-build.md), and pass active specifications with `--spec` and current parts with an old name with `--current`.

1. If a missing, candidate or unresolved dependency exists, it selects all mapped tests. A change of the brief, source or bindings, or an incomplete existing path, also falls back to all of them. Do not assume that the mapped tests are all tests of the project.
2. If the brief has an active contradiction, continue to run useful tests, but keep `acceptance_claim: blocked-by-active-contradiction`. Report both the passing tests and the blocked acceptance. Even with a passing `test_result`, do not change the whole receipt to success while the contradiction remains.
3. Text of the brief that was not analyzed stays for review. Not finding an active contradiction does not complete the meaning of the whole text or the acceptance of the product. `acceptance_claim: not-established` does not mean accepted.
4. A plan is not evidence of a run. Read the real `receipt.json`, the TAP of each file and the input hashes before and after, and keep failures, changes and tests that did not run. Report the relationship check, content freshness, static audit, real tests, browser and Figma results separately. A new baseline after a review follows a real revalidation and its own review.

## Development plugin ID and token uses

If you created a development plugin for this purpose in Figma Desktop, add `--id-from /path/to/manifest.json` to the bundle command. It reads only the numeric ID of that file and uses it in the new kit. It does not publish or sign in. `tokens.html` in the result shows the aliases, color values, and the variants and screens that use them. `preview/components.css` is the CSS that applies the same variants to the real app. The SVG copy button works only when the user presses it, and falls back to selecting the source if copying is not allowed.

## Review the brief beyond the automatic rules

Name the active documents for this judgment, as in `audit_project.py --spec specs/retry.md`. If `unsupported` items remain, an agent or a person reads the sentences and checks whether subject, condition and target are the same. Submit a concrete contradiction with `--review REVIEW.json`. The review file has `version` 1, `reviewer` and a `findings` array. Each finding needs `topic`, `scope`, `condition`, `rationale` and two `evidence` entries with `file`, `line`, `quote` and `sha256`. Only two quotes that match the current hash and the real line of a named document are accepted. A finding is reported as pending; a matching quote does not prove that the judgment of meaning is right.

To check against an existing baseline in one run, use `python3 -B tools/check_project.py MANIFEST --audit --project PROJECT --spec specs/retry.md --out NEW_DIRECTORY`. Compare the token links of a screen design graph with `python3 -B tools/design_graph.py --audit --graph AUGMENTED.json --design DESIGN.json`.

## Check again in real Figma Desktop

`--check-readback EXPORT.json --input RESOLVED.json --require-match` returns exit code 1 if a comparable field differs from the source. The default SVG font is Inter. The check also compares variable links that Figma exports as separate corners. The CSS audit treats an unconditional local `@import` as evidence, and a conditional or unreadable one as undetermined.
