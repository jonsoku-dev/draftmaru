# Build the Figma design from the running app

These tools turn the running Django app into an editable Figma design. `source.py` reads browser measurements and creates a gallery, the screen specification, a map from page elements to layers, and the native layout. It does not run a browser or Figma, and it creates no approval or success receipt. `graph.json` is the canonical graph.

Run the commands in this guide from the repository root, except where it says "app folder" (`apps/little-hands`).

## Change styles or text

- **Styles:** Edit the [design tokens](tokens.json) or the [style graph](stylesheet.json). Then run `python3 -B design/publish_styles.py --write` in the app folder. It updates the CSS and the theme color. The [UI contract](UI_CONTRACT.md) describes the rules.
- **Service name, payment note, or the [session detail template](session-detail.html.in):** Run `python3 -B design/publish_copy.py --write` in the app folder. Without `--write`, it only checks the output. The exact bytes of this template are an input of prepared Figma tasks, so prepare those tasks again after a change.

## Capture the screens

Use an isolated staging account whose data you can show in Figma. The page must show that it is staging, in `data-environment` on `body` or in the footer.

1. Bring the app into the state you want through real requests. Do not render a state with made-up objects. `STATES` in `source.py` lists the 22 states, including the review, 409, cancel, and waitlist screens.
2. In the browser, evaluate `measure.js` and call, for example, `littleHandsMeasure('state-memberhome')`. It reads the page and does not change it. It skips hidden inputs, CSRF tokens, passwords, and script state, but it includes the values of visible inputs.
3. Save the complete JSON as `captures/memberhome-desktop.json` or `captures/memberhome-mobile.json`. Its `.html` value holds the visible page. Forms in it cannot submit.
4. Save real screenshots as `previews/littlehands-desktop.jpg` (1200×900) and `previews/littlehands-mobile.jpg` (390×960). If you use a full-page screenshot, change `width` and `height` in `candidate-spec.json` to match.

The measurement covers the whole page, not only the first screen. It leaves out hidden elements, clipped helper text, and the default skip link, and it keeps visible elements with `aria-hidden`.

## Build the design files

```sh
python3 -B apps/little-hands/design/source.py --static-root "$LH_STATIC_ROOT"
python3 -B skills/draftmaru/scripts/graph.py validate apps/little-hands/design/graph.json
python3 -B apps/little-hands/design/prepare_fonts.py
python3 -B tools/design_quality.py --layout apps/little-hands/design/native-layout.json --out apps/little-hands/design/quality.json
```

`LH_STATIC_ROOT` is the folder where Django collected the static files. All 44 measurements must exist and match its current CSS.

Check `source-status.json` for missing measurements and previews. Do not create the native draft while something is missing. The graph marks code that it found as `observed`. Acceptance criteria and tests stay `unverified` until real evidence is linked, so a strict-local check fails until then.

### How a build merges your edits

- The first build keeps existing values, and nodes and edges that people added. The output lists differences as `retained_legacy_edits`.
- Later builds compare with `.figma-flow/last-source-proposal.json` and take over fields that changed only in the source. If a field changed on both sides, the build prints its path and stops.
- Nodes that disappeared from the source stay in `graph.json`. The output and `source-status.json` list them as `orphan_candidates`.
- To continue in another clone, save the proposal outside the design folder with `--proposal-out NEW_FILE` and pass it to the next build with `--base-graph`.
- `--expected-sha256 SHA256` stops the build when the graph is not the one you reviewed.
- If a build is interrupted while it writes, run it again with the same input.

### Set prototype destinations

Add an optional `prototype-targets.json` to choose where a control leads. The key is `<state-id>/<state-prefixed-control-id>`. The value is a short name from `STATES`, such as `confirmed`, or null. Follow what the link or the server does. A link to the same state never moves. `dom-map.json` keeps the original selector and the native key.

## Review the design

After the build, create a draft in a new folder:

```sh
python3 -B tools/design_actions.py draft --project apps/little-hands --brief design/brief.md --research design/research.md --from-existing design/candidate-spec.json --mode direct --out apps/little-hands/design/reviews/r1
```

Look at the screens and previews, write a specific critique, and run `design_actions.py review`. Then use `prepare-native-review` or a registered workspace. A prepared bundle does not show that anything ran in Figma. A person provides the final approval.

## Export pages without a browser

```sh
python3 -B apps/little-hands/design/export.py --out apps/little-hands/design/exports/ssr-001
```

Run it with the Python environment and settings of your private staging app. It signs in as the existing `member-a` and `operator` accounts and saves only GET pages. It refuses production and development, and it reports missing states as pending. The HTML has no measured positions, so it cannot replace the captures, and it is no evidence that sign-in or bookings work.

<!-- graph.json, specifications.json and screen-spec.md link to this anchor. -->
<a id="실제-검증"></a>

## Live verification

Test the database, the browser behavior, the look of the screens, and Figma separately. Link each result to the graph and its bindings only for what it covers. A technical check does not approve the visual quality or the live service. The [verification record](VERIFICATION.md) lists the results so far.

## Stable IDs for forms and tables

[family-targets.json](family-targets.json) gives stable semantic IDs to chosen page elements: the forms in `state-sessionavailable`, `state-reschedule`, and `state-staffedit`, and the table in `state-staffsessions`. The families are `field`, `input`, `checkbox`, `radio`, `table-row`, and `table-cell`.

```sh
python3 -B apps/little-hands/design/source.py --family-targets apps/little-hands/design/family-targets.json --static-root apps/little-hands/design/source_assets
python3 -B apps/little-hands/design/source.py --family-design-out /tmp/little-hands-families.json
```

Run the first command in a temporary copy, because it writes the design files. The second one writes only the `figma-flow-component-families-v1` design file.

Other controls keep their reused IDs, such as `Solid-*`, and their `original_key`. Passwords, hidden inputs, and buttons cannot be mapped. The committed [graph.json](graph.json) and `control-reuse.json` do not use these IDs.
