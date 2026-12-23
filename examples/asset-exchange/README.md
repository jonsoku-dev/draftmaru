# Update two trail cards with Figma assets

The [preview page](index.html) shows two cards, Ridge walk and Quiet inlet. In this example you export both markers from Figma and update only the Ridge card.

| File | Purpose |
| --- | --- |
| [`cards.json`](cards.json) | Maps the consumers `ridge` and `inlet` to their SVG file, baseline SHA-256, screen, and node. It pins `graph.json` by SHA-256. |
| [`graph.json`](graph.json) | Owns the card titles, colors, and text sizes. |
| [`checker.png`](assets/checker.png) | A raster image for trying out placement. |

To change a title, color, or text size, edit `graph.json` and put the output of `shasum -a 256 graph.json` in `graph.sha256` of `cards.json`. Then run `python3 -B render.py --write` in the example folder and open `index.html` again. Without `--write`, the script checks that the page matches the graph.

## Copy the example

Run these commands from the repository root. `PROJECT` is a copy that only this exercise uses.

```sh
SCRATCH=$(mktemp -d)
SCRATCH=$(cd "$SCRATCH" && pwd -P)
PROJECT="$SCRATCH/cards"
cp -R examples/asset-exchange "$PROJECT"
mkdir "$SCRATCH/exports"
```

## Place the markers in Figma

Skip this section if your file already has two marker nodes.

1. Choose two Frames or Slots on a test page. Put their IDs in the `asset_exchange` field of a plan, and save the plan inside the copy:

   ```json
   {"mode":"place","items":[{"id":"ridge","parent_id":"ACTUAL_RIDGE_PARENT"},{"id":"inlet","parent_id":"ACTUAL_INLET_PARENT"}]}
   ```

2. Run the plan with `--operation read`, as described in [Prepare and run](../../docs/asset-exchange.md#prepare-and-run). Each item returns a `before` value.
3. Get the hashes with `shasum -a 256 "$PROJECT/assets/ridge.svg" "$PROJECT/assets/inlet.svg"`.
4. Write a new plan. Add the complete `before`, a `source`, and a `position` to each item. The second item uses `assets/inlet.svg` and its hash.

   ```json
   {
     "source":{"kind":"svg","path":"assets/ridge.svg","sha256":"ACTUAL_RIDGE_SHA256"},
     "position":{"x":0,"y":0,"width":48,"height":48}
   }
   ```

5. Run the new plan with `--operation apply`. Check each item and note the returned node IDs.

## Export

Set `FILE_KEY`, `PAGE_ID`, `RIDGE_NODE`, and `INLET_NODE` to your values, and `WORKSPACE` to your registered workspace.

```sh
PLAN="$SCRATCH/cards-export.json"
python3 -B -c '
import json, sys
path, file_key, page_id, ridge, inlet = sys.argv[1:]
plan = {"schema": "figma-flow-native-edit-plan-v1", "file_key": file_key,
        "page_id": page_id, "asset_exchange": {"mode": "export", "selection": "ids",
        "items": [{"node_id": node, "filename": name + ".svg", "format": "SVG"}
                  for name, node in (("ridge", ridge), ("inlet", inlet))]}}
with open(path, "x", encoding="utf-8") as target:
    json.dump(plan, target)
' "$PLAN" "$FILE_KEY" "$PAGE_ID" "$RIDGE_NODE" "$INLET_NODE"
TASK=trail-cards-export
python3 -B tools/figma_workspace.py prepare --workspace "$WORKSPACE" \
	--key "$TASK" --title "Trail markers" --kind native-edit --project trail-cards -- --plan "$PLAN"
python3 -B tools/figma_workspace.py list --workspace "$WORKSPACE"
```

Set `REVISION` to the revision that `list` shows. `run` returns the `OPERATION_ID`.

```sh
python3 -B tools/figma_control.py run --workspace "$WORKSPACE" --key "$TASK" \
	--operation read --file-key "$FILE_KEY" --page-id "$PAGE_ID" --expected-revision "$REVISION"
python3 -B tools/figma_control.py status --workspace "$WORKSPACE" --id "$OPERATION_ID"
```

## Update only the Ridge card

This function adds the options that every command shares:

```sh
exchange() (
	command_name="$1"
	shift
	python3 -B tools/asset_exchange.py "$command_name" --workspace "$WORKSPACE" \
		--operation-id "$OPERATION_ID" --task "$TASK" --file-key "$FILE_KEY" \
		--page-id "$PAGE_ID" --expected-revision "$REVISION" "$@"
)

exchange index --project "$PROJECT" --mapping cards.json
exchange save --out "$SCRATCH/exports"
exchange preview --project "$PROJECT" --mapping cards.json --select ridge
```

Check `items[].status` and `output_size` for both files. The preview must list only `assets/ridge.svg`, as `ready` or `unchanged`. Set `REVIEWED_SHA256` to the `reviewed_sha256` from the preview, then apply:

```sh
exchange apply --project "$PROJECT" --mapping cards.json --select ridge \
	--reviewed-sha256 "$REVIEWED_SHA256"
shasum -a 256 "$PROJECT/assets/ridge.svg" "$PROJECT/assets/inlet.svg"
```

`ridge.svg` must now have the returned `desired_sha256`. `inlet.svg` must still have the `baseline_sha256` from the mapping. Open `index.html` in the copy to see both cards.

## Compare with the next export

1. Change a marker in Figma.
2. Prepare a second export for the same file, page, and project. Use a new task key and a new plan file, and keep the first task in the workspace.
3. Put the values of the first export in `PREVIOUS_TASK`, `PREVIOUS_REVISION`, and `PREVIOUS_OPERATION_ID`. Put the new ones in `TASK`, `REVISION`, and `OPERATION_ID`.
4. Compare the exports and preview the change:

   ```sh
   exchange diff --project "$PROJECT" --mapping cards.json \
   	--previous-task "$PREVIOUS_TASK" --previous-revision "$PREVIOUS_REVISION" \
   	--previous-operation-id "$PREVIOUS_OPERATION_ID"

   exchange preview --project "$PROJECT" --mapping cards.json --select ridge --rebaseline ridge \
   	--previous-task "$PREVIOUS_TASK" --previous-revision "$PREVIOUS_REVISION" \
   	--previous-operation-id "$PREVIOUS_OPERATION_ID"
   ```

5. To apply it, run `apply` with the same options as the preview and add its `--reviewed-sha256`.

`--rebaseline` works while the Ridge file still equals the first export. The Inlet file still has its original baseline, so update it separately with `--select inlet`. After a `conflict`, compare the current file with both exports and decide which edit to keep.
