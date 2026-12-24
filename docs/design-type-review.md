# Typography specimen in Figma Design

The `design-type-review` recipe adds a reusable typography component to an existing Design page. It has a display style, body text, a caption, and a text layer with developer metadata. Each style records its native font, size, line height, letter spacing, and fill.

## Build and run

The recipe runs as a separate development plugin, not from the Draftmaru panel. Run these commands from the repository root. The first command ties the [public template](../library/figma-recipes/design-type-review.graph.json) to your file and page. Keep its output private.

```sh
mkdir -p .figma-flow
python3 -B tools/design_type_review_graph.py --file-key FILE_KEY --page-id PAGE_ID \
  --out .figma-flow/type-review-graph.json
python3 -B tools/figma_sdk_project.py init .figma-flow/type-review-sdk \
  --editor figma --recipe design-type-review --review-graph .figma-flow/type-review-graph.json
npm --prefix .figma-flow/type-review-sdk install --ignore-scripts --no-audit --no-fund
python3 -B tools/figma_sdk_project.py build .figma-flow/type-review-sdk
```

Put the plugin ID that Figma issued in the generated manifest, as described in [Get a plugin ID and import](figma-sdk-project.md#get-a-plugin-id-and-import). Open the selected file and page, then run the plugin. It reads the file key and stops when the destination does not match. To use the ranking of the pinned audit alone, add `--baseline-only` to the first command.

## Recorded result

The default graph selected 24 nodes and 23 edges. In the Design editor, the recipe created one main component with four editable text layers. A second run selected the same component.

| Read from Figma | Value |
| --- | --- |
| Inter, font size and line height | 30/36, 17/25, and 11/16 pixels |
| Component width | 560 pixels |
| Corner radius | 16 pixels |
| Stroke | 1 pixel, dash pattern 8/4 |
| Effect | Drop shadow |

The metadata contains the 19 exact API member IDs and the graph and selection hashes. The run is recorded in the [API observations](../specs/editable-web/api-observations.json).
