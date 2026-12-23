# Component families example

This MIT-licensed example shows six reusable component families: `field`, `input`, `checkbox`, `radio`, `table-cell`, and `table-row`. It also has an `action-button` that no family declares. The files make no external requests and contain no private paths.

`design.json` is the single source. It owns the tokens, the `componentFamilies` with their `TEXT`, `BOOLEAN`, and `INSTANCE_SWAP` properties, the components, and the screen instances. The other files read it:

| File | Purpose |
| --- | --- |
| `graph.json` | Links requirements, acceptance criteria, and screens to `design.json` |
| `index.html`, `styles.css`, `renderer.js` | A web demo with labels, fieldsets, and a table you can use with the keyboard. It has no copied token values. |
| `prepare.py` | Checks the families (`figma-flow-component-families-v1`) and calls `tools/design_system.py` and `tools/figma_bridge.py` |
| `manifest.json` | Ownership, license, and sharing scope of the files |

## Build and view

Run these commands from the repository root. Set `EVIDENCE_DIR` to a folder outside Git.

Create a draft bundle:

```sh
python3 -B examples/owned-component-families/prepare.py --draft-only --out "$EVIDENCE_DIR/nf01-bundle"
```

Create only the preview:

```sh
python3 -B tools/design_system.py --input examples/owned-component-families/design.json --out "$EVIDENCE_DIR/nf01-preview"
```

Start the web demo, then open port 4173 of `127.0.0.1` in a browser:

```sh
python3 -m http.server 4173 --bind 127.0.0.1 --directory examples/owned-component-families
```

Keep screenshots, accessibility results, and plugin output outside Git.
