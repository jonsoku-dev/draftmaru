# Probe native API properties

Run these commands in a clone of the repository. Do not run them in the installed plugin folder: the files in `.figma-flow/` would change the package, and the startup check would block.

The probe reads documented Figma Design properties from exact nodes that an earlier readback found. Use it to add runtime evidence for the [API priority queue](api-priority.md). It does not scan pages or change nodes.

## Prepare the first batch

1. Write a selection file with the file and page IDs from the readback, and the semantic ID, node ID, and type of each node:

   ```json
   {
     "schema": "figma-flow-native-api-probe-selection-v1",
     "fileKey": "YOUR_FILE_KEY",
     "pageId": "YOUR_PAGE_ID",
     "nodes": [
       {
         "semantic_id": "grid-frame",
         "observed_node_id": "123:456",
         "observed_type": "FRAME"
       }
     ]
   }
   ```

2. Create the request. This step only writes a private local file.

   ```sh
   python3 -B tools/native_api_probe.py prepare \
     --selection .figma-flow/native-api-selection.json \
     --file-key YOUR_FILE_KEY \
     --page-id YOUR_PAGE_ID \
     --candidate-offset 0 \
     --out .figma-flow/native-api-probe-request-0.json
   ```

3. Prepare a discovery task with that request.

   ```sh
   python3 -B tools/figma_workspace.py prepare \
     --workspace .figma-flow/plugin-workspace \
     --key native-api-probe-0 \
     --title "Native API probe, batch 0" \
     --kind discover -- \
     --file-key YOUR_FILE_KEY \
     --page-id YOUR_PAGE_ID \
     --api-probe .figma-flow/native-api-probe-request-0.json
   ```

4. Run the task with the registered Draftmaru. Save its JSON readback as `.figma-flow/native-api-probe-readback-0.json`.

## Continue with the next batches

Each batch reads up to 16 properties per node type. Use the offsets `0`, `16`, `32`, and so on. Pass the latest readback so that the output keeps the earlier observations.

```sh
python3 -B tools/native_api_probe.py prepare \
  --selection .figma-flow/native-api-selection.json \
  --file-key YOUR_FILE_KEY \
  --page-id YOUR_PAGE_ID \
  --candidate-offset 16 \
  --previous-readback .figma-flow/native-api-probe-readback-0.json \
  --out .figma-flow/native-api-probe-request-16.json
```

Use a new task key and request file for each batch. Stop when `api_probe.eligibleByType` shows `coverage: "complete"` for every type. `coverage: "no-candidate"` means that the type has no eligible getter. It does not mean that a property was read.

## Read the output

- Each batch counts `success`, `unavailable`, `unsupported`, and `blocked`. `mergedCounts` adds the earlier batches.
- The output gives the next offset per type, the receipt time, and how each status changed: `matched`, `changed`, or `unknown`. A status is `unknown` when the file, page, nodes, API source, audit, or property policy differ, or when the receipt time does not match.
- `graph` links semantic IDs to node types, API member IDs, and results, with safe current values. Properties of later batches are marked as planned.

## Limits

| Limit | Value |
| --- | --- |
| Nodes per selection | 24 |
| Properties per node type and batch | 16 |
| Getter attempts per batch | 384 |
| Time | 3,000 ms |
| Parent checks per node | 32 |

The probe reads scene nodes, pages, and the document root. A document root target must match `figma.root`. Every other target must be on the selected page.

It reads fixed lists of properties and methods:

- **Properties:** layout, appearance, geometry, transforms, text style, stroke, visibility, mask, clip, blend mode, motion counts, node references, and selected page and document values. Collections become counts.
- **Methods:** `getCSSAsync`, `getRangeFontName`, `getRangeFontSize`, and `getRangeFills`. Text ranges use the length of the text, and the text itself is not returned.

The output never contains node names, text, code, vector paths, vector networks, style or variable IDs, image bytes, or network data. Private and proposed API members are rejected.

## Create the fixture plugin

The fixture plugin creates a page with sample Design nodes, so that you can probe nodes you own. Later runs reuse the page. It deletes no nodes and has no network access. The generator uses the ID that Figma issued for your private plugin and the key of your lab file, and does not overwrite an existing directory.

```sh
python3 -B tools/native_api_fixture_project.py \
  --plugin-id FIGMA_ISSUED_PLUGIN_ID \
  --file-key OWNED_LAB_FILE_KEY \
  --out .figma-flow/native-api-lab
```

1. In Figma Desktop, import `.figma-flow/native-api-lab/manifest.json` as a development plugin.
2. Run the fixture command once. It returns the node IDs for your selection file and restores the page and selection you had open.
3. Run the reversible-call command on the lab page. It tries `resize`, text range setters, and plugin data on the owned nodes, and restores each earlier value before it reports success.
4. Run the owned-read command to call `getMainComponentAsync()` and `getInstancesAsync()`. It returns only a count or a link state.

Run these commands from the lab plugin, because the markers on the nodes belong to it. Keep the selection and readbacks under `.figma-flow/`.

## Recorded sample

On one disposable Figma Design page, nine nodes produced 141 observations of 37 API members. Two batches returned 111 and 30 successful reads, with no `unavailable`, `unsupported`, or `blocked` result, and the merged graph had no validation errors. This result covers that file, selection, and Plugin API version. It does not include the properties and methods that were added to the probe later.
