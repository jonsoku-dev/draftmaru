# Idea notes: a complete local example

This example has a brief, a working app, a relation graph, bindings to the files, and the results of real test runs. It contains no Figma nodes. You need Node.js 18 or later and nothing else to install.

## Run all checks

From the plugin root, run this command. The output directory must not exist yet.

```sh
python3 -B tools/run_local.py --out ../idea-notes-run-001
```

It copies the example, runs the Node tests, checks and renders the graph, creates a snapshot, and checks for changes. It also checks that the stored browser record matches the app's hash. It does not run a browser.

## Use the app

Copy this folder first, so that new output does not change the example. In the copy, run:

```sh
python3 -m http.server 8765 --bind 127.0.0.1 --directory app
```

Open `http://127.0.0.1:8765/`. Notes are stored in IndexedDB for that browser and address. A different port starts empty.

To run the tests again in the copy:

```sh
node --test --test-reporter=tap tests/app.test.cjs > evidence/node-tests.tap
```

## What the files show

| File | Contents |
| --- | --- |
| `brief.md`, `screen-spec.md` | The original brief, and the behavior, interpretation, and limits of the checks |
| `app/visual-tokens.json` | The app's color tokens. `app/app.js` turns them into CSS custom properties. |
| `bindings.json` | Links from graph nodes to files, relative to this folder. It leaves out `visual` on purpose, so snapshots use `--scope local-only`. |
| `evidence/browser.json` | A Chromium record from 2026-11-07. The app changed later, so this file does not cover the current code. |
| `evidence/browser-current.json` | A Chromium record tied to the current app hash, with `browser-current-mobile.png` and `browser-current-visual-mutation.png` |

The current browser record covers desktop and a 375×812 mobile size, keyboard use, saving and reloading, a forced failure with a retry, search, cancel, updates across two tabs, the console, the icon, and a changed color token.

The Node tests use test doubles. A full keyboard pass, screen readers, other browsers, and Figma are not tested. The brief excludes editing, deleting, accounts, sync, and collaboration.
