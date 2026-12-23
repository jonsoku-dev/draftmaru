# Web disclosure observation input

This format adds observed clicks on an FAQ or accordion to an existing canonical web graph. At most one item can be open at a time. `tools/web_disclosure_capture.mjs` writes the format, and you can also write it with another browser recorder. The graph must have one `WEB-...` screen node for each observed state.

## Run the compiler

Put the graph, the observation JSON, and every referenced PNG in one directory. The compiler writes a new graph there and does not overwrite files.

```sh
python3 -B tools/native_edit.py web-disclosure \
  --graph CAPTURE_GRAPH.json \
  --observations OBSERVATIONS.json \
  --out DISCLOSURE_GRAPH.json
python3 -B tools/native_edit.py web-design \
  --graph DISCLOSURE_GRAPH.json --file-key FILE_KEY --page-id PAGE_ID \
  --readback-scope screens --out PLAN.json
```

Neither command calls a browser or Figma. The second command writes a plan that you apply with the native-edit task.

## Observation JSON

The file is a UTF-8 JSON object with `schemaVersion: 1`, `source`, `disclosure`, `states`, and `transitions`. `source` has the same fields as the [carousel input](web-carousel-input.md#observation-json).

```json
{
  "schemaVersion": 1,
  "source": {
    "url": "http://127.0.0.1:8874/",
    "title": "PlanHub",
    "browser": "Chromium",
    "viewport": {"width": 1440, "height": 900},
    "dpr": 1,
    "capturedAt": "2026-11-14T00:00:00Z"
  },
  "disclosure": {
    "frameKey": "faq",
    "mode": "single-collapsible",
    "initialState": "WEB-saas-faq-1",
    "items": ["What is PlanHub?", "How do I create my first workspace?"]
  },
  "states": [
    {
      "id": "WEB-saas-faq-1",
      "label": "All closed",
      "expandedItem": null,
      "answerSha256": null,
      "contentSha256": "<SHA-256 of canonical item state list>",
      "capture": {"path": "state-1.png", "sha256": "<64 lowercase hex characters>"}
    },
    {
      "id": "WEB-saas-faq-2",
      "label": "What is PlanHub?",
      "expandedItem": "What is PlanHub?",
      "answerSha256": "<SHA-256 of visible answer text>",
      "contentSha256": "<SHA-256 of canonical item state list>",
      "capture": {"path": "state-2.png", "sha256": "<64 lowercase hex characters>"}
    }
  ],
  "transitions": [
    {
      "from": "WEB-saas-faq-1",
      "to": "WEB-saas-faq-2",
      "input": "click",
      "action": "open",
      "itemLabel": "What is PlanHub?",
      "autoClosedItem": null,
      "controlElementId": "el-10",
      "observed": true,
      "evidence": {"path": "click-1.png", "sha256": "<64 lowercase hex characters>"}
    }
  ]
}
```

`disclosure.items` lists the question labels. In a state where all items are closed, `expandedItem` and `answerSha256` are `null`. In a state with an open item, `label` and `expandedItem` are its question, and `answerSha256` is the hash of the visible answer.

Each transition is one observed click on `itemLabel`:

| `action` | `expandedItem` changes | `autoClosedItem` |
| --- | --- | --- |
| `open` | from `null` to `itemLabel` | `null` |
| `close` | from `itemLabel` to `null` | `null` |
| `switch` | from another item to `itemLabel` | the item that closed |

`controlElementId` is the captured `frame` element whose box matches the header you click, not the whole open item. IDs can change when an answer appears, so look up the ID in each source screen. List a repeated click only once. `inputs.json` keeps every click.

## Checks

- 2–16 unique items, 2–16 different states, and 1–80 transitions.
- Every transition is observed and changes the state. `action` and `autoClosedItem` match the states.
- Each `expandedItem` appears in one state, and `answerSha256` is present exactly when an item is open.
- The clicked element is a frame inside the captured screen.
- Each source state has at most one transition per control and per item.
- Transitions reach every state from `initialState`.
- The screen height equals the viewport height. The width can be up to 24 px smaller because of a scrollbar.
- Screenshots follow the PNG, path, symbolic link, and 8 MB rules of the carousel input.

## Result in Figma

Each transition becomes a transparent frame over the clicked header, named `Open · <item>`, `Close · <item>`, or `Switch · <item>`. It is at the top level of the screen and has an instant `ON_CLICK` reaction with `NAVIGATE`. Questions, answers, and chevrons stay editable layers.
