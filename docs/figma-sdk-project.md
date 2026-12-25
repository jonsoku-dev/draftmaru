# Build a separate plugin with the public Plugin API

Use this tool when you need a public Figma API that Draftmaru does not offer. It creates a TypeScript project for a new development plugin and compiles it on your computer. The plugin is separate from Draftmaru. Draftmaru itself does not run arbitrary JavaScript.

## Create a project

```sh
python3 -B tools/figma_sdk_project.py init my-sdk-plugin --editor figma
```

- The destination must be a new folder in an existing parent folder.
- Symbolic links and `..` in the path are refused. On macOS, use `/private/tmp` instead of `/tmp`.
- Do not use your registered Draftmaru workspace as the destination.

The default example shows the name, type, and ID of the selected nodes in the closing message. It does not change the document. Code that you add can change the document, so review it before you run it. TypeScript does not make a plugin read-only.

To start from a tested example, pass a [recipe ID](figma-recipes.md). Some recipes add layers to the document.

```sh
python3 -B tools/figma_sdk_project.py init my-shapes-plugin --editor figma --recipe design-shapes
```

The shapes, grid, motion, and component property recipes also run through the registered Draftmaru without a new plugin ID. See [Run design-grid through Draftmaru](figma-recipes.md#run-design-grid-through-draftmaru).

## Install, check, and build

Run these commands in the project folder. The first install needs the npm registry or a filled npm cache.

```sh
npm install --ignore-scripts --no-audit --no-fund
npm run check
npm run build
```

Keep the generated `package-lock.json`. With a filled cache, `npm ci --offline --ignore-scripts --no-audit --no-fund` works offline. The check and build steps never use the network.

`src/code.ts` is the source. `tsc` writes to `build/`, and `vendor/join.cjs` joins those files into `dist/code.js`. There is no bundler and no runtime dependency. To import ES modules, add your own bundler.

`vendor/` holds the public API declarations, their license, and the version, commit, and SHA-256 from `library/figma-api/source.json`. TypeScript is pinned to `7.1.2`. `vendor/LICENSE-draftmaru.txt` is the MIT license of the starter files. Keep both license files if you share the project.

From the repository root you can run the same steps with fixed compiler options. These commands also check the declaration hashes and the compiler version:

```sh
python3 -B tools/figma_sdk_project.py check my-sdk-plugin
python3 -B tools/figma_sdk_project.py build my-sdk-plugin
```

To use a copy of TypeScript 7.1.2 that is already installed, add `--typescript /path/to/typescript/lib/tsc.js`. That file runs on your computer, so choose one you trust. `npm run` uses the npm scripts and `tsconfig` in the project, including your changes.

## Get a plugin ID and import

Without `--plugin-id`, the project has only `manifest.template.json`, with no ID.

1. In Figma, create a new development plugin to get a **new** ID.
2. Put the ID in the `id` field of the template and save the file as `manifest.json`. Do not overwrite the Draftmaru manifest or its workspace.
3. Install, check, and build the project.
4. Import `manifest.json` from the development plugins menu in Figma.
5. Run the plugin in a Design file and check the result there.

If you already have an ID, pass it with `--plugin-id` when you create the project. The tool does not check who owns the ID.

The manifest sets `allowedDomains: ["none"]` and requests no extra permissions, except that the typography specimen can read the file key. If your plugin needs network access or permissions, add them yourself. Figma documents the fields in [Plugin manifest](https://developers.figma.com/docs/plugins/manifest/).

A successful compile does not show that an API works in your editor, plan, or account. Check the [Plugin API reference](https://developers.figma.com/docs/plugins/api/figma/) and run the plugin in Figma.

## Select nodes from a graph

`--review-graph` adds a product graph to the project, and `--node` limits it to the nodes you name. The [typography specimen](design-type-review.md) uses this option. The [graph review spec](../specs/graph-review/spec.md) describes review boards for planning, design, and development.

## For contributors: keep the bundled recipes current

Updating a workspace checks the pinned hashes of the recipe sources, helpers, and compiled output. Changes elsewhere in the importer do not block it. `tools/check.py` compares the functions that the recipes share with production:

```sh
python3 -B tools/workspace_recipes.py verify-helpers
FIGMA_SDK_TEST_TYPESCRIPT=/trusted/typescript/lib/tsc.js python3 -B -m unittest discover -s tests -p test_workspace_recipes.py
```

`verify-helpers` compares the function bodies. The test also compares the compiled output with the committed bundle, byte for byte. If a shared function changed, review it and [rebuild the bundle](figma-recipes.md#where-the-values-live).
