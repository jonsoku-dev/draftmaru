# Web tab observation input

This format adds observed tab clicks to an existing canonical web graph. `tools/web_tabs_capture.mjs` writes it, and you can also write it with another browser recorder. The graph must have one `WEB-...` screen node for each observed panel.

## Run the compiler

Put the graph, the observation JSON, and every referenced PNG in one directory. The compiler writes a new graph there and does not overwrite files.

```sh
python3 -B tools/native_edit.py web-tabs \
  --graph CAPTURE_GRAPH.json \
  --observations OBSERVATIONS.json \
  --out TABS_GRAPH.json
python3 -B tools/native_edit.py web-design \
  --graph TABS_GRAPH.json --file-key FILE_KEY --page-id PAGE_ID \
  --readback-scope screens --out PLAN.json
```

Neither command calls a browser or Figma. The second command writes a plan that you apply with the native-edit task.

## Observation JSON

The file is a UTF-8 JSON object with `schemaVersion: 1`, `source`, `tabs`, `states`, and `transitions`. `source` has the same fields as the [carousel input](web-carousel-input.md#observation-json).

```json
{
  "tabs": {"frameKey": "devtool-examples", "initialState": "WEB-devtool-tabs-1"},
  "states": [
    {"id": "WEB-devtool-tabs-1", "label": "Single Queue Pipeline",
     "contentSha256": "<SHA-256 of the panel text>", "capture": {"path": "state-1.png", "sha256": "<hex>"}}
  ],
  "transitions": [
    {"from": "WEB-devtool-tabs-1", "to": "WEB-devtool-tabs-2", "input": "click",
     "controlElementId": "el-46", "observed": true, "evidence": {"path": "click-1.png", "sha256": "<hex>"}}
  ]
}
```

- **States:** Each state needs its own screen and its own `contentSha256`. The panel text identifies the state, not a CSS class. The label is the name of the tab that led to it. The first state is called `Initial state` until a click returns to it.
- **Transitions:** Each one is an observed click from one state to a different one. List a repeated click only once. `inputs.json` keeps every click.
- **`controlElementId`:** The captured `frame` element whose box matches the clicked tab. IDs can differ between screens, so look up the ID in each source screen.

## Checks

- 2–16 states and 1–80 transitions.
- Every transition is observed and changes the state. One control leads to one destination.
- The clicked element is a frame that lies fully inside the captured screen.
- Every state is the initial state or the destination of a transition.
- The screen height equals the viewport height. The width can be up to 24 px smaller because of a scrollbar.
- Screenshots follow the PNG, path, and 8 MB rules of the carousel input.

## Result in Figma

Each transition becomes a transparent frame over the clicked tab, named `Click · <destination label>`. It is at the top level of the screen and has an `ON_CLICK` reaction with `NAVIGATE` and no animation. The tab layers stay editable and have no reaction, because a reaction on a deeply nested tab timed out in Figma Desktop.

Content outside the panel, such as a moving logo strip, can differ between the screens because each one shows its own moment.
