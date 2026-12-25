# Token changes from a Figma readback to the app

These tools compare the JSON exported from Figma before and after an edit, and apply scalar token values of one import page to a local app. They work offline and call neither the Figma MCP nor a remote connection.

- `tools/serve_figma_sync.py` connects the **Update app** button in Figma to the local app.
- `tools/apply_figma_change.py` plans and applies the change from JSON files by hand.

Import, edit and export only in a Figma file that the user allowed. The checks of structure, hash and identity do not prove that the JSON came from Figma.

## Apply with one button

You need the app project, the `ORIGINAL_RESOLVED` of the first import, the real Figma file key, the import page ID, and the numeric plugin ID that Figma issued to you. The state folder is a dedicated private folder outside the app project. Run this from the plugin root and keep the helper running. `2:77` is an example page ID.

```sh
python3 -B tools/serve_figma_sync.py --project PROJECT --resolved ORIGINAL_RESOLVED --page-id 2:77 --file-key FILE_KEY --plugin-id FIGMA_ID --state-dir PRIVATE_DIR [--prior-sync PRIOR_APPLIED]
```

1. In Figma Desktop, import the printed `PRIVATE_DIR/plugin/manifest.json` with **Plugins → Development → Import plugin from manifest**. Use the plugin ID of the first import, so that the plugin can read its private metadata. You do this once.
2. Open the exact file and import page, and run **Draftmaru · Apply to app** from the development menu. Without earlier apply history, click **Update app** **before you edit the design**. This saves a baseline that matches the source. If you edited before the first click, restore the original state or provide a valid earlier apply chain.
3. To continue from a run of `apply_figma_change.py --apply`, add `--prior-sync PRIOR_APPLIED` the first time. The value is the outer folder of the last successful apply that matches the same source, page and current project. Do not replace a past chain with some plan folder or a new baseline.
4. Edit a supported token on the same page and click **Update app**. The button reads the native state of the paired current page, sends it to the helper, and applies it to the app after the checks. If you moved to another page, go back to the target page. Read the result: baseline, applied, no change or failed.
5. Open the comparison view in the plugin, or the address that the helper printed. To restart, run the helper again with the same project, source, file, page, plugin ID and `PRIVATE_DIR`. Keep the existing state chain.

The paired plugin uses an authenticated write API on a loopback address. The generated plugin and state contain a secret pairing key. Do not put them in an app build or a repository, and do not share them. The helper does not replace Figma account authentication or a remote MCP connection. An unpaired import and JSON export kit uses no network.

A separate **read-only** server serves the real app. It compares the supported colors and dimensions read from native Figma nodes with the real browser styles. Expected values never come from generated CSS. The selector mapping covers only the review-cards example, and does not guarantee a match for other apps, layouts or states. Unsupported properties, ambiguous nodes and gaps in static usage stay unverified. Report the screens declared in the graph and the static code candidates separately from what was compared in a real browser. Check real pointer and keyboard behavior with [the procedure below](#verify-in-figma-and-the-app). A passing automated test is not a real button click in Figma or a passed runtime comparison.

## Dimensions before and after

The comparison covers native colors and these three groups of dimensions. It compares the native measurement with the computed style in the browser, in **CSS px**.

| Group | Native value and app value |
| --- | --- |
| Padding | Each of top, right, bottom and left |
| Corner radius | Each of top left, top right, bottom right and bottom left |
| Button label font size | `fontSize` of a button label with a variable binding, and `font-size` of the real label |

During a **live click on Update app** with an earlier paired state, the helper captures the app styles before and after the apply, and compares each with its native values. Never compute a past measurement back from the new CSS. The earlier value is `unknown` when there is no historical app measurement: at the first baseline, in a manual JSON run, or for an apply that already finished. Missing or mixed native values, missing or ambiguous labels or bindings, and unsupported mappings are `unknown` too. One known match does not pass the values that were not measured.

Static tests, generated CSS and graph declarations do not replace a real DOM measurement. Check the observed values, matches and unverified items in the comparison view. If only tests passed, report the real Figma click and the browser comparison as unverified.

Keep the same file key, page ID, first source stamp and protected apply chain. To add or delete a token, or to change alias links or variable bindings, do not edit the metadata of the existing chain. Import the changed bundle again, and start with the new page and baseline. Keep the earlier apply and readback records.

## Apply by hand

This path uses JSON files. It follows the same rules for the source, scalar changes and generated assets as the button.

Run from the plugin root. `PROJECT` is the real app project. `ORIGIN_RESOLVED` is `preview/resolved.json` of the bundle that was **first imported** to this Figma page. `PAGE_ID` is the native ID of the import page in the readback. First check `design.json` and the source product graph of the project. To build and import a bundle, follow [the local design procedure](local-design-audit.md).

1. In the real Figma file, find the imported page and variable collection. Export the readback before the change as `BEFORE_JSON`. Keep the original bundle and its `resolved.json`.
2. Edit existing direct token values on the same page, then export the readback as `AFTER_JSON`. Keep the page, collection and variable IDs. Layout and text changes are not part of this apply.
3. Make a plan in an output folder that does not exist yet.

```sh
python3 -B tools/apply_figma_change.py --project PROJECT --resolved ORIGIN_RESOLVED --before BEFORE_JSON --after AFTER_JSON --page-id PAGE_ID --out NEW_DIR
```

4. Read `impact.html`, `result.json`, `code-scope.json` and `token-plan/impact.json` in `NEW_DIR`. Review the values before and after, alias propagation, declared screens, uses in code, the files to change and the gaps in the static analysis. This run does not write to the project.
5. Apply the reviewed input to **another new output folder**.

```sh
python3 -B tools/apply_figma_change.py --project PROJECT --resolved ORIGIN_RESOLVED --before BEFORE_JSON --after AFTER_JSON --page-id PAGE_ID --out NEW_APPLIED_DIR --apply
```

6. Check the result and the real file differences, then verify the real app as below. The apply writes only `design.json` and the affected existing generated assets. It does not write unchanged CSS, and it records the hashes afterward. It does not change app JavaScript, the source product graph, briefs, tests or approval history, and does not approve a new baseline.

The full command is below. Brackets mark optional arguments.

```text
python3 -B tools/apply_figma_change.py --project PROJECT --resolved ORIGIN_RESOLVED --before BEFORE_JSON --after AFTER_JSON --page-id PAGE_ID --out NEW_DIR [--prior-sync PREVIOUS_RUN] [--apply]
```

## Continue on the same Figma page

After the first apply, the local design values differ, but the `source_sha256` of the Figma page is still the stamp of the first import. Do not switch to a new `resolved.json` or edit the Figma metadata to make them match. **Keep using the first `ORIGIN_RESOLVED`**, and let `--prior-sync` check that the current local state follows from the last apply.

The readback after the last change becomes the next `BEFORE_JSON`, and the readback after further edits the next `AFTER_JSON`. `PREVIOUS_RUN` is the outer folder of the last **successful `--apply` run**, not `token-plan/` and not a folder with only a plan.

```sh
python3 -B tools/apply_figma_change.py --project PROJECT --resolved ORIGIN_RESOLVED --before NEXT_BEFORE_JSON --after NEXT_AFTER_JSON --page-id PAGE_ID --out NEXT_PLAN_DIR --prior-sync PREVIOUS_RUN
python3 -B tools/apply_figma_change.py --project PROJECT --resolved ORIGIN_RESOLVED --before NEXT_BEFORE_JSON --after NEXT_AFTER_JSON --page-id PAGE_ID --out NEXT_APPLIED_DIR --prior-sync PREVIOUS_RUN --apply
```

If the project differs from the recorded state of the last apply, or the inputs, page or source chain do not match, review the difference first. A plan alone is not a successful apply. If a new Figma import changed the page and collection, prepare a new import baseline.

## Read the output and the scope

| Output | Content |
| --- | --- |
| `result.json` | Plan or apply result, input pins, written files and hashes |
| `impact.html` | Offline view of the change impact |
| `code-scope.json` | Candidate class uses found statically in the project source, and gaps in the analysis |
| `token-plan/impact.json` | Changed tokens, inherited aliases, component variants, screens declared in the graph, dependency paths |
| `token-plan/dependencies.json` | Impact projection from the source design and product graph |
| `token-plan/design.json`, `resolved.json` | Proposed design and resolved values, both in `token-plan/` |
| `token-plan/assets/tokens.css`, `components.css` | Proposed generated CSS |
| `token-plan/report.md` | Readable description and limits of the token plan |

`declared_screen_ids` lists the screens reached through design declarations. It does not prove that the real app renders the variant there. A static class use means that a generated class such as `Button--primary` appears in the source; the DOM may still lack it on some paths or states. Dynamic class names, runtime rendering, overriding styles and syntax that the analysis cannot read stay gaps. Check them in the real app. Do not report a gap as "not used" or "no impact".

If the existing generated CSS differs from what the current design would generate, the tool **fails and does not overwrite it**. It does not delete a manual CSS change or accept it as the new expected value. Find out why it differs, settle the local design and generated assets, and plan again in a new output folder.

## What can change

You can change only existing direct scalar tokens, in the one fixed collection and its default mode. The types are `color`, `dimension`, `number` and `fontFamily`. A color must round-trip as 8-bit sRGB hex; Figma's exact float32 form is accepted too. A dimension keeps its original `px` or `rem` unit and converts with `1rem = 16px`. When the design names one token mode and the token has a value for it, the edit changes that value in `$valuesByMode`, not `$value`. Structured source values are kept but not edited here.

An alias is not written directly; it follows its source reference. You cannot change alias links, token names, types, native IDs, collection ownership or modes. Layout, text and binding changes on the page, and differences outside the selected collection, are only reported. Resolve a collection shared with another import page, or an ambiguous token identifier, before you apply.

<a id="verify-in-figma-and-the-app"></a>

## Verify in Figma and the app

As Figma evidence, keep the file and page identifiers, the time of observation, the edited variables, and the paths of the exports before and after. A simulated Plugin API check or a passing JSON file is not a successful real import. If you could not open Figma, leave the origin and the state of the real file unverified.

After the apply, open the affected screens in an approved real browser. Check the variant classes and computed styles in the real DOM, and look at each relevant state: default, hover, focus, disabled. If hover or a state style overrides the base token, record that result separately. Click a recolored button with a real pointer and confirm its behavior. Also check the keyboard, the narrow layout and console errors. Changing the DOM or calling a function directly does not replace a real pointer interaction.

In the report, separate these: local input and token plan, project apply, static class scope, real Figma observation, and real browser and pointer behavior. Run the project tests and the [reviewed resumption](graph-contract.md#local-freshness-manifests) separately if they are needed. A successful tool run does not verify the whole app, the whole impact or a new acceptance baseline.
