# Handoff review workspace

This example imitates a production handoff tool. A designer or engineer opens a package from a queue, reads its gates, looks at the evidence, and records a decision. Every file was written for this repository under the MIT license. The example uses no third-party media, fonts, or templates, and no network requests.

## Continuation boundary

The example continues two other examples but reads neither at runtime:

- The surface, ink, and stroke colors repeat the values of the [handoff baseline](../owned-design-baseline/README.md). Only the danger colors are new.
- The form and table follow the label, fieldset, and table patterns of the [component families](../owned-component-families/README.md).

## Files

| Path | Role | Served |
| --- | --- | --- |
| `graph.json` | Owns the IDs, text, screens, states, actions, components, package data, and token values | Yes |
| `index.html`, `styles.css`, `renderer.js` | The page, a stylesheet without literal colors, and the renderer. They repeat no ID or text from the graph. | Yes |
| `media/*.svg` | Four illustrations | Yes |
| `README.md` | This guide | No |
| `manifest.json` | The list of allowed files, with SHA-256, sharing scope, and retention. It does not list itself. | No |

Only listed files are read or served. After you change a listed file, update its `sha256` in `manifest.json`. Captures, plans, receipts, and readbacks stay outside Git.

## Screens and states

You can open every state by its address.

| Route | State |
| --- | --- |
| `#/queue` | Queue with rows (initial) |
| `#/queue/empty` | No rows match the filters |
| `#/queue/error` | Sync failure with a retry action. Only the address opens it. |
| `#/review?package=pkg-field-input` | Review without a decision (initial) |
| `#/review/invalid?package=pkg-field-input` | Decision form with field errors |
| `#/review/recorded?package=pkg-field-input` | Decision recorded and form locked |

The graph declares a desktop layout (1440x900) and a mobile layout (390x844). The renderer follows only the actions that the graph declares, so an action that you remove from the graph stops working on the page.

- **Gate disclosure:** All gates start closed. The outcome of a click depends on whether that gate is closed, open, or another gate is open.
- **Evidence rail:** It starts at the card in `initial_position`. Next and previous move by their `step` and stop at the ends (`bounds: clamp`).

These states and actions are `planned` in the graph. They are not observed transitions.

## Verification

Run these commands from the repository root:

```bash
python3 -B tools/owned_production_workspace.py verify
python3 -B -m unittest tests.test_owned_production_workspace
python3 -B -m unittest tests.test_owned_production_workspace_interactions
python3 -B -m unittest discover -s tests -p 'test_web_design.py'
```

`verify` fails on a file that is missing from the manifest, a wrong hash, a symbolic link, a path outside the folder, an external URL, an email address, a home folder path, a credential, a Figma file link, or a graph `source` outside the manifest. The interaction test clicks the page in headless Chromium. It is skipped when Node or Chromium is missing.

Requirements, screens, states, actions, components, and acceptance criteria stay `unverified` in the graph until someone records a live browser and Design check. The automated checks do not replace a review of usage rights.

## Run it live

1. Keep the output outside Git and save a receipt:

   ```bash
   export EVIDENCE_DIR="${TMPDIR:-/tmp}/figma-flow-owned-production-evidence"
   mkdir -p "$EVIDENCE_DIR"
   python3 -B tools/owned_production_workspace.py verify --receipt "$EVIDENCE_DIR/receipt.json"
   ```

2. Serve the example. The server checks each file again on every request and blocks external requests with a content security policy.

   ```bash
   python3 -B tools/owned_production_workspace.py serve --port 8893 --access-log "$EVIDENCE_DIR/served.jsonl"
   ```

3. Open the routes at `http://127.0.0.1:8893/index.html` in both sizes. `served.jsonl` records each path, status, and hash.
4. Capture the gates. For mobile, use `--width 390 --height 844` and a new output folder.

   ```bash
   node tools/web_disclosure_capture.mjs \
     --url 'http://127.0.0.1:8893/index.html#/review?package=pkg-field-input' \
     --accordion '[data-slot="accordion"]' \
     --id owned-production-gates \
     --frame-key owned-production-gates \
     --width 1440 --height 900 \
     --click 'Token binding gate' \
     --click 'Token binding gate' \
     --click 'Token binding gate' \
     --click 'Component reuse gate' \
     --click 'Component reuse gate' \
     --click 'Component reuse gate' \
     --click 'Token binding gate' \
     --out "$EVIDENCE_DIR/gates-desktop"
   ```

5. Create the plans for your file and page:

   ```bash
   python3 -B tools/native_edit.py web-design \
     --graph "$EVIDENCE_DIR/gates-desktop/disclosure-graph.json" \
     --file-key "<FIGMA_FILE_KEY>" --page-id "<FIGMA_PAGE_ID>" \
     --readback-scope screens --out "$EVIDENCE_DIR/gates-desktop-plan.json"
   python3 -B tools/native_edit.py graph-review \
     --graph examples/owned-production-workspace/graph.json \
     --node REQ-OPS-QUEUE --node REQ-OPS-REVIEW --node REQ-OPS-RIGHTS \
     --node SCR-OPS-QUEUE --node SCR-OPS-REVIEW \
     --file-key "<FIGMA_FILE_KEY>" --page-id "<FIGMA_PAGE_ID>" \
     --out "$EVIDENCE_DIR/review-plan.json"
   python3 -B tools/native_edit.py prepare \
     --plan "$EVIDENCE_DIR/gates-desktop-plan.json" --out "$EVIDENCE_DIR/gates-desktop-bundle"
   ```

6. Apply the plans with the registered Figma Flow plugin, not with the official Figma MCP.

## Not covered

- `p2-faq-mobile-keyboard` still needs observed mobile and keyboard transitions and a review of the accessibility tree.
- `p2-complex-render-fidelity` still needs a comparison of each media item with its Figma layer. The rail has no autoplay timer, so `tools/web_carousel_capture.mjs` does not apply yet.
