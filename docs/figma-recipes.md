# Figma Design Plugin API examples

Run these commands in a clone of the repository. Do not run them in the installed plugin folder: the files in `.figma-flow/` would change the package, and the startup check would block.

These recipes are small, tested examples of the Figma Plugin API. These examples are not official Figma samples. You can run the four menu recipes through the registered Draftmaru, or turn any recipe into a separate SDK project.

| Recipe ID | `--editor` | Result |
| --- | --- | --- |
| `design-shapes` | `figma` | A new frame on the current page with four boolean operations and an alpha mask group |
| `design-grid` | `figma` | A frame with auto layout `GRID` on the current page |
| `design-motion` | `figma` | A prototype on the current page that moves a dot and back with Smart Animate |
| `design-component-properties` | `figma` | A new frame with BOOLEAN and INSTANCE_SWAP properties, default, swapped, and hidden instances, and checks of the values read back from Figma |
| `design-type-review` | `figma` | A reusable typography component on an existing page, with a readback of its text styles. It runs only as an SDK project. See [Typography specimen](design-type-review.md). |

## Run design-grid through Draftmaru

You need a [registered workspace](installation.md#register-workspace), a running control server (`serve`), and Draftmaru open in the target file. The other menu recipes work the same way with a different `--recipe`.

```sh
python3 -B tools/figma_control.py context --workspace WORKSPACE
python3 -B tools/figma_workspace.py prepare --workspace WORKSPACE \
  --key design-grid --title 'Grid' --kind native-edit -- \
  --recipe design-grid --file-key FILE --page-id PAGE
python3 -B tools/figma_workspace.py list --workspace WORKSPACE
python3 -B tools/figma_control.py run --workspace WORKSPACE --key design-grid \
  --operation apply --file-key FILE --page-id PAGE \
  --expected-revision CURRENT_REVISION --timeout 120
```

Take `FILE` and `PAGE` from `context`, and `CURRENT_REVISION` from `list`. Check the returned `readback`. If the result is uncertain, read the current values in Figma before you apply again.

## Create an SDK project

Run this from the repository root. The destination must not exist yet. The command creates local files and does not open Figma.

```sh
mkdir -p .figma-flow/recipe-projects
python3 -B tools/figma_sdk_project.py init .figma-flow/recipe-projects/shapes --editor figma --recipe design-shapes
```

Check and build it in the new folder:

```sh
cd .figma-flow/recipe-projects/shapes
npm install --ignore-scripts --no-audit --no-fund
npm run check
npm run build
```

Then [get a plugin ID and import the plugin](figma-sdk-project.md#get-a-plugin-id-and-import).

`init` copies the recipe to `src/code.ts`, the visual values graph to `vendor/design-examples.graph.json`, and the chosen values to `src/recipe-visuals.ts`. `sdk-project.json` pins the hashes of both value files, and `check` and `build` compare them. Later changes to the recipe do not reach a project that you already created.

`design-component-properties` also copies the JavaScript named in `runtimeHelpers`. TypeScript compiles it with `allowJs`, and `vendor/join.cjs` joins the output.

## Where the values live

[`design-examples.graph.json`](../library/figma-recipes/design-examples.graph.json) owns every layout, color, and type value. A `recipe:<id>` node points to its `visual:<id>` node with an `owns-visual-values` edge. `design-component-properties` also has an `owns-design-payload` edge to its component payload. To change a value, edit the graph and rebuild. The TypeScript values and the bundle are generated.

`build.py` needs a local copy of TypeScript 7.1.2 that you trust:

```sh
python3 -B library/figma-recipes/build.py --typescript library/figma-api/node_modules/typescript/lib/tsc.js
```

Building the bundle does not open a Figma document. `bundle.json` records the SHA-256 of the graph, the SHA-256 of the full projection, and the source and SHA-256 of the component payload. For each menu recipe it also records the SHA-256 of the source, the compiled JavaScript, and the visual values. For `design-type-review` it records the review graph, its projection, the selected members, and the compiled output.

The recipes compile with TypeScript's strict checks against `plugin-typings` 1.143.0. [`source.json`](../library/figma-api/source.json) pins the origin, commit, and hash of those declarations.

## Motion example and runtime verification

`design-motion` uses `SMART_ANIMATE` through `setReactionsAsync`. Select the Start frame, open Present, and click the dot. It moves. Click it again and it returns. Smart Animate matches the layers because the cloned child keeps its name. This example does not cover timelines, keyframes, or the Motion editor.

**Historical record.** An earlier Draftmaru build ran these four Design recipes in a small business file. The layer list showed the GRID cells, the boolean results, and the ellipse mask. The component recipe passed its property and reference checks. Figma Present played the motion example in both directions. Frame timing was not measured. This record does not describe the current viewer panel.

## Native property example and static bundle

The button in `design-component-properties` has BOOLEAN properties `ShowLabel` and `ShowSymbol` and an INSTANCE_SWAP property `Symbol`. The circle and square symbols are local components with different shapes and text, so a swap is easy to see. The recipe creates three captioned instances: the default, one with a hidden label and the square symbol, and one with a hidden symbol.

The recipe reads the values back and checks property types, preferred component keys, and unchanged defaults. When they pass, it writes PASS in the frame and saves `componentPropertiesRecipeResult` as plugin data. PASS is a technical check, not a design approval.

`component-properties.helpers.js` contains functions copied unchanged from `figma-bridge/code.js`, such as `bindDeclaredComponentProperties` and `applyDeclaredInstanceProperties`. `build.py` lists them. The recipe does not call the production `importDesign`, so a PASS does not cover a full design import. If you change one of these functions, rebuild and review the result. Each copied function has its own hash. A change elsewhere in `code.js` does not block a run.

The rollback test injects four failures and checks that existing layers and the selection stay unchanged. It uses a mock API.

```sh
node library/figma-recipes/test-rollback.cjs
```

## Catalog format

[`manifest.json`](../library/figma-recipes/manifest.json) has `schemaVersion` `1` and a list of `recipes`. Each recipe has a unique `id`, a display `name`, `editorType`, `mode`, a TypeScript `entry` in the same directory, a `description`, and a list of `api` strings. `designGraph` names the graph with the visual values. `runtimeHelpers` names an extra JavaScript file when the recipe needs one. `api` is for search. It is not a list of allowed operations.
