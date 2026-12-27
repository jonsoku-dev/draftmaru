# Exchange assets between Figma Design and local files

Export layers from Figma to local files, place components and images in Figma, and update only the files you choose. The [two-card example](../examples/asset-exchange/README.md) has complete commands you can run.

## Prepare and run

You need a [registered workspace](installation.md#register-workspace), a running control server (`serve`) on the same computer, and Draftmaru open in the target Design file and page.

Run the commands from the repository root. `WORKSPACE` is the workspace path, `TASK` is a task key you choose, and `PLAN` is the path of the plan JSON.

```sh
python3 -B tools/figma_workspace.py prepare --workspace "$WORKSPACE" \
	--key "$TASK" --title "Asset exchange" --kind native-edit --project trail-cards -- --plan "$PLAN"
python3 -B tools/figma_workspace.py list --workspace "$WORKSPACE"
python3 -B tools/figma_control.py run --workspace "$WORKSPACE" --key "$TASK" \
	--operation read --file-key "$FILE_KEY" --page-id "$PAGE_ID" --expected-revision "$REVISION"
python3 -B tools/figma_control.py status --workspace "$WORKSPACE" --id "$OPERATION_ID"
```

`list` shows the task's `REVISION`. `run` returns the `OPERATION_ID`. When `status` shows `state: ok`, open the receipt's `readback` and check every `items[].status`. A successful read can still contain failed items.

The plan has four top-level fields: `schema: "draftmaru-native-edit-plan-v1"`, `file_key`, `page_id`, and `asset_exchange`. The value of `asset_exchange.mode` selects one of the procedures below.

## Export

Run `mode: "export"` with `--operation read`. Each of the 1–32 `items` has the exact `node_id` on the current page, a `filename`, and a `format`.

- `selection: "ids"` exports the nodes in the plan. `"current"` also requires the current Figma selection to be exactly those nodes.
- One node can have several output files.
- A file name starts with a letter or digit and has at most 120 letters, digits, dots, underscores, and hyphens. Its extension must match the format. Names must differ in more than letter case. Names reserved by an operating system are refused.
- PNG and JPG accept one of `scale` (above 0, up to 4), `width`, or `height`. Width and height are integers from 1 to 4,096.
- SVG export turns text into outlines.

| [Limit](../library/runtime-limits.json) | Value |
| --- | --- |
| One item | 2,000,000 bytes |
| All items in base64 | 5,000,000 characters |
| Readback file | 8,000,000 bytes |
| Each side of an output | above 0, up to 32,768 |

`output_size` is the size of the file. `layer_size` is the size of the Figma node. A successful item also lists the node type and, when Figma can read them, the main component, variant properties, overrides, variable modes, and image references. Fields that Figma could not read are in `unavailable_fields`.

## Find and place a component

1. Prepare `mode: "find"`. Give each item a unique `id`.
   - To find a local component or set on the current page, set `name`. The search ignores case, matches part of the name, and returns at most 32 results.
   - To start from a link, set `url` to an HTTPS Figma `/design/` or `/file/` address with a `node-id`. The link can point to a main component, a set, or a placed instance on the plan's page. For another file, prepare a new `find` for that file and page and read the key there.
   - To use a published asset, set `kind` to `"component"` or `"component_set"` and `key` to its published key. A file key or node ID does not work here. A `read` searches local definitions and at most 128 instances on the page. If it finds nothing and the key must be imported, run the same `find` with `--operation apply`.
   - `library` is an optional label. Check in Figma that the library is published and enabled for you.
2. Prepare `mode: "place"` with only `id`, `parent_id`, and, for a replacement, `target_id`. Run it with `--operation read`. The parent is an unlocked Frame or Slot on the current page. A replacement target must be a direct child of the parent, and the parent can have at most 128 direct children.
3. Write a new plan that adds `source` and the returned `before` to each item.
   - For a new placement, set `position: {x, y, width, height}` relative to the parent. Coordinates are within ±100,000 and sizes are 0.01–32,768. A new placement in a GRID parent is not supported.
   - For a replacement, keep `target_id` and omit `position`.
   - For a local file, `source` is `kind`, `path` relative to the plan file, and `sha256`. Symbolic links are refused. All local files together can have at most 4,000,000 bytes.
   - For a component, `source` is the observed `kind`, `name`, `key`, and `fingerprint: {width, height, variant_properties}`. Add `node_id` to pin a local component on the same page. For a set, use the set key, the chosen `variant_key`, and the fingerprint of that variant.
   - `properties` takes exact native property names with TEXT strings or BOOLEAN values.
4. Run the plan with `--operation apply`. Check the returned node ID, link, position, main component, and property values.

When someone changes a value that the run wrote while a later item is still being placed or checked, the run fails and keeps the change. The receipt still lists every item under `items`, and `rollback_conflicts` names the layer and the field. That item has the status `conflict`. Inspect the layer before you place it again. An edit beside it, such as a moved neighbor or a new name, does not count. If the open page changes in the middle of a batch, the run fails too, and `items` says which layers are already placed.

When you replace an instance, the tool compares its ID, layout, sibling order, and overrides with the earlier state. The item fails if the target no longer matches `before` or if an override cannot be confirmed. The checks are in [`asset_place.js`](../figma-bridge/asset_place.js).

## Supported formats

The sizes below come from test files. Placement was tested by checking input bytes or with a mock Plugin API, not by rendering in a real Figma file. REST responses are not covered either. See the [output size tests](../tests/test_asset_exchange.py), [input tests](../tests/test_asset_place.py), and [placement tests](../tests/test_asset_place.cjs).

| Input or format | Place in Figma | Export and local check |
| --- | --- | --- |
| SVG | A limited set of UTF-8 vectors becomes an editable Frame. The aspect ratio must stay the same. A replacement works only on the recorded children of an SVG Frame that Draftmaru owns. | `.svg`, tested at 80×60 px. Needs a numeric viewport or `viewBox`, at most 10,000 elements, and only local references. |
| PNG | `png`, at most 4,096 px per side. | `.png`, tested at 3×2 px. The PNG structure and IHDR are checked. |
| JPEG | `jpeg` with `.jpg` or `.jpeg`, at most 4,096 px per side. | Request `JPG`. `.jpg` or `.jpeg`, tested at 1,600×900 px. Frames and scans are checked. |
| PDF | Not supported. | `.pdf`, tested at 80×60 pt. One page, a classic xref table, and page boxes set directly on the page. `Rotate` and `UserUnit` are not supported. |
| GIF, video, remote media URL | Not supported here. | No export of the original or its animation. |
| Fills with a bound style or variable | A raster can replace the fill of a rectangle or Frame that has no fill, or one image fill without a binding or fill style. `crop` takes an optional non-singular 2×3 transform. | Records readable variable modes and image references. No export of an editable style or variable package. |
| Archives and usage rights | No archive import. Rights are not checked. | `save` writes separate files. `license` in the mapping is a note. Check usage rights yourself. |

## Update local files

`tools/asset_exchange.py` accepts only a successful export receipt that matches a signed task in the current workspace. It checks the bytes and sizes first.

| Command | Result |
| --- | --- |
| `index` | Lists the exported items. |
| `save` | Writes the files into an existing folder. Equal content gives `unchanged`. A different existing file gives `conflict` and stays. |
| `diff` | Compares two exports of the same workspace, file, page, and project by file name: bytes, node ID, main key, variants, overrides, variable modes, and image references. A change that one side could not read is `null`. Keep a separate task key for each export. |
| `preview` | Shows the target path, the hashes of the current and new bytes, and whether each selected consumer is ready. |
| `apply` | Writes the selected files. Pass the same options as in `preview` and the `reviewed_sha256` it returned. |

`apply` updates a file only when it still matches the reviewed baseline. If the new bytes are already there, the result is `unchanged`. If someone edited the file, the result is `conflict`. Each file is handled on its own, so some can succeed while others fail.

Every row of the mapping is checked on each run. IDs and paths must be unique and safe, and the extension must match the format. Only the files you name with `--select` have to be in the export, so you can export and apply one card. A selected file that is missing from the export fails with `stage: "select-input"`.

`--rebaseline CONSUMER` uses the previous export as the baseline of that file. Both the previous and the current receipt must contain verified bytes for it.

### Read the result

- `summary` comes first. `items` counts exported items and `targets` counts files. `outcome` is `none`, `complete`, `partial`, or `failed`. With `--mapping`, `inputs` counts the consumer files that this export has (`available`), failed (`error`), or lacks (`absent`).
- The exit code is 2 when the run is refused or a target has `conflict` or `error`. `index`, and `diff` without `--select`, exit with 0 even when some items failed. Check `summary.items.outcome` for those.
- `before_sha256` is read before the run and `after_sha256` after it. `current_sha256` equals `after_sha256`. `written` means that the file was read back and has the new bytes.
- `conflict` includes a `reason`, for example `Target bytes differ from the reviewed baseline`. A file with hard links is not replaced, and the reason gives the link count.
- A target without bytes keeps the `stage` and `reason` of its export item. An operating system error while writing has `stage: "publish"`.

If another program saves the file between the final check and the replacement, the tool keeps that version in a private recovery path and returns the path in the error. Compare both files before you apply again. If the operating system has no atomic exchange, existing files are not updated. The tool cannot detect a program that keeps writing to the old file through an open handle after the exchange.

### Link an existing media index

Set `capture_index: {path, sha256}` in the mapping and `source_asset: {path, sha256}` on the consumer. Both paths are relative to the project. `index` then checks the bytes and returns the capture source, the format, and the linked screens. If you already changed an asset file, keep a separate copy of the original for this pin.

## When `code.js` does not load

1. Keep Figma's original error message and the time.
2. Compare the `code.js` that the registered manifest points to, the prepared revision, the generation of the open plugin, and `status`.
3. If a request is still running, wait for its final state.
4. If the open plugin has an older generation than the prepared task, reopen the same registered plugin.
5. If you cannot tell whether a write finished, read the current file again before you retry.

[Run prepared tasks](guide.md#run-work) describes recovery in more detail.

## Optional REST lookup

These commands read a token from `FIGMA_TOKEN`. `--auth pat` is the default. Use `--auth oauth` for an OAuth token. Never put a token in an argument or a log.

```sh
python3 -B tools/asset_library.py resolve "$SOURCE_URL" --kind component \
	--fallback-key "$PUBLISHED_KEY" --auth pat
python3 -B tools/asset_library.py diagnose "$SOURCE_URL" --auth pat
```

`resolve` needs the `library_content:read` scope and finds published components and sets. It takes at most 8 file keys or links. Narrow the search with `--library`, `--kind component_set`, `--name`, `--key`, or `--node-id`. `--name` must match exactly, including case. If the lookup is unavailable, `resolve` returns your `--fallback-key` with `verified: false`. If the lookup works and finds nothing, it does not return the fallback key. Confirm a key with `mode: "find"`.

`diagnose` needs the `file_content:read` scope and a node, from the link or from `--node-id`. It calls `nodes` and `render_url` separately. If Figma issues a URL, it downloads the SVG from an allowed host without the token. The output has no token or signed URL. After a `403 forbidden`, check the token type, its scope, and your access to the file. If `render_url` fails with 403, `download` is `skipped`. The tests for 403 use [mock responses](../tests/test_asset_library.py).
