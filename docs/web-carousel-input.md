# Web carousel observation input

This format adds browser screenshots and observed transitions of a carousel to an existing canonical web graph. The graph must have one `WEB-...` screen node for each carousel state. Each screen keeps its captured layout and elements.

## Run the compiler

Put the graph, the observation JSON, and every referenced PNG in one directory. Write the new graph to the same directory, because the evidence paths are relative. The compiler does not overwrite files.

```sh
python3 -B tools/native_edit.py web-carousel \
  --graph CAPTURE_GRAPH.json \
  --observations OBSERVATIONS.json \
  --out CAROUSEL_GRAPH.json
python3 -B tools/native_edit.py web-design \
  --graph CAROUSEL_GRAPH.json \
  --file-key FILE_KEY \
  --page-id PAGE_ID \
  --out PLAN.json
```

Neither command calls a browser or Figma. The second command writes a plan that you apply with the native-edit task.

## Observation JSON

The file is a UTF-8 JSON object with `schemaVersion: 1`, `source`, `carousel`, `states`, and `transitions`.

`source` records the page and the capture environment:

```json
{
  "url": "https://example.test/pricing",
  "title": "Example pricing",
  "browser": "Chromium 130",
  "viewport": {"width": 390, "height": 844},
  "dpr": 1,
  "capturedAt": "2026-11-14T08:30:00Z"
}
```

`carousel` defines the measured rail and the order of the states:

```json
{
  "frameKey": "WEB-pricing-features:rail",
  "stateIds": ["WEB-pricing-feature-1", "WEB-pricing-feature-2"],
  "initialState": "WEB-pricing-feature-1",
  "intervalMs": 5000,
  "wrap": {"manual": false, "autoplay": true},
  "rail": {"rect": {"x": 0, "y": 210, "width": 390, "height": 420}}
}
```

List 2–16 state IDs in the order of the screen nodes in the graph. `frameKey` identifies the rail. The compiler copies the rail rectangle to `railBounds` of each state, in CSS pixels relative to the viewport.

`intervalMs` is always required: a whole number from 1000 to 60000. When the carousel does not move by itself, add `"autoplayEnabled": false` and list no `autoplay` transition.

When you list `next` or `previous` transitions, name the buttons in `carousel.controls`. Each value is the ID of an element that every state screen contains. Name only the buttons whose transitions you list.

```json
"controls": {"nextElementId": "el-41", "previousElementId": "el-39"}
```

Each item in `states` has the state ID and a pinned screenshot, in the order of `carousel.stateIds`. An optional `index` must equal the zero-based position.

```json
{"id": "WEB-pricing-feature-1", "capture": {"path": "state-1.png", "sha256": "<64 lowercase hex characters>"}}
```

Each transition has a source state, a destination state, and an input: `swipe-left`, `swipe-right`, `next`, `previous`, or `autoplay`. An observed transition has `observed: true` and a screenshot. A derived transition has `observed: false` and no `evidence`.

```json
{
  "from": "WEB-pricing-feature-1",
  "to": "WEB-pricing-feature-2",
  "input": "swipe-left",
  "observed": true,
  "evidence": {"path": "swipe-1-to-2.png", "sha256": "<64 lowercase hex characters>"}
}
```

List one transition for every state and every input that you use. Destinations must follow the state order and the `wrap` settings. Without wrapping, the last state points to itself. With wrapping, it points to the first state.

## Checks

- Every PNG must match its SHA-256. One PNG and all unique PNGs together can have at most 8 MB.
- Evidence paths must be relative, stay in the directory, and contain no symbolic link.
- The compiler checks transition endpoints, duplicate transitions, missing inputs, wrap destinations, the initial state, viewport bounds, and the autoplay interval.
- It does not guess behavior from CSS classes or fill in a missing observation.
