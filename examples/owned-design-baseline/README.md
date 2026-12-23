# Design handoff baseline

This example is a small handoff page with two disclosures, where at most one is open at a time. Use it to try the path from a web page to an editable Figma Design screen. It uses no external templates, fonts, media, or network requests.

`graph.json` owns the IDs, text, states, transitions, and token values. `renderer.js` reads `graph.json` and `manifest.json` in the browser, so the page and stylesheet repeat no text or colors. `manifest.json` records the MIT license and the sharing scope of each file.

| Layer in the manifest | In Git | Contents |
| --- | --- | --- |
| `reference-input` | Yes | The interaction contract `REF-DISCLOSURE-CONTRACT`. It names no external template, URL, screenshot, or copied text. |
| `owned-public-baseline` | Yes | The files in this folder |
| `generated-private-output` | No | Browser captures, compiled graphs, plans, plugin bundles, and Figma readbacks |

## Try it

Run all commands from the repository root. Keep the output outside Git:

```bash
export EVIDENCE_DIR="${TMPDIR:-/tmp}/figma-flow-owned-baseline-evidence"
mkdir -p "$EVIDENCE_DIR"
```

1. Check the graph and run the tests:

   ```bash
   python3 -B skills/figma-flow/scripts/graph.py validate examples/owned-design-baseline/graph.json --strict-local
   python3 -B -m unittest tests.test_owned_design_baseline
   ```

2. Serve the page:

   ```bash
   python3 -m http.server 8891 --bind 127.0.0.1 --directory examples/owned-design-baseline
   ```

3. In a second terminal, capture 3 states and 6 transitions with 7 clicks. This step needs Node and Chromium.

   ```bash
   node tools/web_disclosure_capture.mjs \
     --url http://127.0.0.1:8891/index.html \
     --accordion '[data-slot="accordion"]' \
     --id owned-handoff \
     --frame-key owned-handoff-disclosure \
     --width 1440 \
     --height 900 \
     --click 'Token & Typography Handoff Gate' \
     --click 'Token & Typography Handoff Gate' \
     --click 'Token & Typography Handoff Gate' \
     --click 'Single-Collapsible Transition Parity' \
     --click 'Single-Collapsible Transition Parity' \
     --click 'Single-Collapsible Transition Parity' \
     --click 'Token & Typography Handoff Gate' \
     --out "$EVIDENCE_DIR/disclosure-capture"
   ```

   The states are `All closed`, `Token & Typography Handoff Gate`, and `Single-Collapsible Transition Parity`. The transitions are two each of `open`, `close`, and `switch`.

4. Create the plan and the plugin bundle for your file and page:

   ```bash
   python3 -B tools/native_edit.py web-design \
     --graph "$EVIDENCE_DIR/disclosure-capture/disclosure-graph.json" \
     --file-key "<FIGMA_FILE_KEY>" \
     --page-id "<FIGMA_PAGE_ID>" \
     --readback-scope screens \
     --out "$EVIDENCE_DIR/disclosure-plan.json"

   python3 -B tools/native_edit.py prepare \
     --plan "$EVIDENCE_DIR/disclosure-plan.json" \
     --out "$EVIDENCE_DIR/prepared-bundle"
   ```
