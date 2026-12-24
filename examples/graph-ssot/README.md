# Keep a component in sync between graph, Figma, and web

The graph owns token values once. Figma variables and generated web styles are projections. This guide connects one component, then moves a change in each direction. A pairing file records that all three agree: it holds the Figma IDs, aliases, component uses, baseline values, and graph hash.

You need macOS or Linux and a [registered workspace](../../docs/installation.md#register-workspace). Preparing a workspace on Windows is not supported. Run every command from the plugin root. `FILE`, `PAGE`, and the paths are placeholders.

For each prepared task:

1. Take the current revision from `figma_workspace.py list`.
2. Run it with `figma_control.py run --operation read` or `--operation apply` while Draftmaru is open in the file.
3. Check the returned `readback` file.

An `ok` receipt is not design approval or independent origin authentication. After `error`, `expired`, or `uncertain`, keep the receipt and read the current state before you retry. [Run prepared tasks](../../docs/guide.md#run-work) has the details.

## Declare the component in the graph

```json
{
  "version": 1,
  "nodes": [],
  "edges": [],
  "design_system": {
    "version": 1,
    "id": "my-product",
    "tokens": {
      "button/size": {"type": "FLOAT", "value": 14},
      "button/inline": {"type": "FLOAT", "value": 16},
      "button/family": {"type": "STRING", "value": "Noto Sans KR"}
    },
    "components": {
      "invite-button": {
        "properties": {
          "fontSize": "button/size",
          "fontFamily": "button/family",
          "paddingLeft": "button/inline",
          "paddingRight": "button/inline"
        },
        "native": {
          "mainKeys": ["invite.component.Primary"],
          "instanceKeys": ["invite.screen.submit"]
        },
        "web": {"selector": "#invite-submit"}
      }
    }
  }
}
```

- Use the semantic keys or exact Figma IDs that already exist in your file. Keep Figma IDs in your own project.
- If the component is used on several pages, list them in `design_system.native.allowed_page_ids`.
- A token can be an alias of another token. Both must have the same type.
- A graph without `design_system` works with the other tools as before.

These properties can sync: `fontFamily`, `fontSize`, padding on each side, `backgroundColor`, `color`, `borderColor`, `borderWidth`, `borderRadius`, `gap`, `width`, `height`, and minimum sizes. Colors must be opaque solid RGB. `width` and `height` need FIXED sizing in Figma. With HUG, use minimum sizes. Declare normal and disabled variants as separate components with their own selector. Mixed fills, fills from a style, and changes to structure or vectors do not sync.

## Discover and adopt

1. Read the declared pages. This step changes nothing in Figma. `ACTUAL_DISCOVERY.json` below is the `readback` file it returns.

   ```sh
   python3 -B tools/figma_workspace.py prepare --workspace WORKSPACE \
     --key invite-discovery --title "Invite native baseline" --project "Invite" --kind discover -- \
     --file-key FILE --page-id PAGE --include-page-id ADDITIONAL_INSTANCE_PAGE
   python3 -B tools/figma_control.py run --workspace WORKSPACE --key invite-discovery \
     --operation read --file-key FILE --page-id PAGE --expected-revision CURRENT_TASK_REVISION --timeout 120
   ```

2. Prepare the adoption and review the change scope that it returns.

   ```sh
   python3 -B tools/figma_workspace.py prepare --workspace WORKSPACE \
     --key invite-sync --title "Invite component sync" --project "Invite" --kind sync -- \
     --adopt --graph PROJECT/graph.json --native-readback ACTUAL_DISCOVERY.json
   python3 -B tools/figma_workspace.py list --workspace WORKSPACE
   ```

   Adoption creates variables for the graph tokens and connects only the declared components. You must declare every instance of a main component you control. Other shared variables stay unchanged. To add fields or tokens later, also pass `--pairing PREVIOUS_RECEIPT`.

3. Run the `invite-sync` task with `--operation apply`, then with `--operation read`.
4. Copy the file at the returned `web_module` path to `PROJECT/web/graph-tokens.mjs` without changes. The plan for pairing is `native-plan.json` in the returned `artifacts` folder.

The arguments after `--` go to the generator. `prepare` sets `--out`, `--plugin-id`, and `--web-module` itself, so do not pass them.

If a label uses a local Figma style, adoption creates a new style from it, keeps the other text settings, and applies it to the declared labels. Labels with mixed text styles, or instances that already override the style, need a manual check first.

## Connect the web and pair

1. Import the generated module in the app. Render `graphStylesheet` in a `style` element, or use `muiComponents` in MUI `sx`. Do not pass raw padding numbers through the MUI spacing function.
2. Set `data-graph-sha` to `graphSha256` on each mapped element.
3. Run the generated `web-probe.js` in the browser and save its result. The probe only reads. A value must equal the declared number or its float32 form, so do not round it.
4. Pair the three sides:

   ```sh
   python3 -B tools/graph_sync.py pair --graph PROJECT/graph.json \
     --plan ACTUAL_PREPARED_NATIVE_PLAN.json --readback ACTUAL_NATIVE.json \
     --web-module PROJECT/web/graph-tokens.mjs --web-proof ACTUAL_WEB.json \
     --out PAIRING.json
   ```

The generated module alone does not show that the app uses it. The browser result does. For components on different screens, see [Measure components on different screens](../../docs/guide.md#multi-screen-web-proof).

## Graph to Figma and web

1. Change the value in the graph, in your editor or with `update_graph_values`.
2. Prepare the sync task again:

   ```sh
   python3 -B tools/figma_workspace.py prepare --workspace WORKSPACE \
     --key invite-sync --title "Invite component sync" --project "Invite" --kind sync \
     --replace-expected CURRENT_TASK_REVISION -- \
     --graph PROJECT/graph.json --pairing PAIRING.json
   ```

3. Run it with `--operation apply`, then with `--operation read`.
4. Copy the new web module into the app, run the probe, and pair again.

Apply checks the scope and the baseline first. If it fails part way, it undoes its own changes. Edits that someone made at the same time stay and are reported as conflicts.

## Designer edits to graph

1. Read the page in Figma. If someone edited a variable, omit `--node-edit-scope`. A direct edit of a component or instance needs `--node-edit-scope component`, because it changes the whole component.
2. Preview the import. It lists the affected instances and web selectors. Different direct edits, or two edits of the same token, are conflicts.

   ```sh
   python3 -B tools/graph_sync.py import --graph PROJECT/graph.json --pairing PAIRING.json \
     --readback ACTUAL_DESIGNER_EDIT.json --node-edit-scope component \
     --web-module PROJECT/web/graph-tokens.mjs --out PREVIEW
   ```

3. Accept it. This command updates the graph and the web module.

   ```sh
   python3 -B tools/graph_sync.py import --graph PROJECT/graph.json --pairing PAIRING.json \
     --readback ACTUAL_DESIGNER_EDIT.json --node-edit-scope component \
     --web-module PROJECT/web/graph-tokens.mjs --out ACCEPTED --apply
   ```

4. Prepare the repair of the Figma bindings:

   ```sh
   python3 -B tools/figma_workspace.py prepare --workspace WORKSPACE \
     --key invite-sync --title "Invite accepted repair" --project "Invite" --kind sync \
     --replace-expected CURRENT_TASK_REVISION -- \
     --graph PROJECT/graph.json --pairing PAIRING.json \
     --native-readback ACTUAL_DESIGNER_EDIT.json --import-report ACCEPTED/import-report.json
   ```

5. Apply the repair, read Figma and the web, and pair again. The old pairing stays the baseline until then.

### Recover an interrupted import

```sh
python3 -B tools/graph_sync.py recover --recovery ACCEPTED/recovery.json
```

Recovery works while the graph still matches the journal. The web module must equal the recorded input, equal the generated result, or be absent if it was absent before. Keep `import-report.json` next to the journal. After a recovery that includes the graph update, use the same readback and pairing for step 4. If an older journal restores only the web module, read Figma again and start a new import.

If another program saved the module at the same moment, the error names the folder that keeps that version. Keep the folder until you have compared the files. The rules are checked in the [recovery model](../../specs/live-change-sync/formal/README.md).

## Edit values in Figma from a plan

A `native-edit` task changes exact values with a plan. It needs no Computer Use and runs no arbitrary JavaScript. The plan names the file and page, and holds 1–32 node edits or one variable or mode edit with the actual `before` and the new `after` values. Preparing the task changes nothing. [Supported fields and an example plan](../../docs/guide.md#prepared-native-edit)

```sh
python3 -B tools/figma_workspace.py prepare --workspace WORKSPACE \
  --key invite-native-edit --title "Invite native edit" --project "Invite" --kind native-edit -- \
  --plan ACTUAL_EDIT_PLAN.json
python3 -B tools/figma_control.py run --workspace WORKSPACE --key invite-native-edit \
  --operation apply --file-key FILE --page-id PAGE --expected-revision CURRENT_TASK_REVISION
```

Check `native_edit.plan_sha256`, the before and after values, and `applied`. Native mutation alone does not update the canonical graph or web. Import the result with [Designer edits to graph](#designer-edits-to-graph), then render the web page and pair.

To build production screens from a design that a person selected, see [Selected production](../../docs/guide.md#selected-rich-production).

## Replace a task or move the workspace

- Use a new key for new work. To change a task, pass its current `list` revision as `--replace-expected REVISION`.
- If the open plugin runs an older generation, close it and reopen the same Draftmaru.
- To move to another computer, copy the whole workspace, including the hidden `.generations` folder.
- Figma stores plugin data under the plugin ID. To continue pages that an older plugin created, keep that plugin and its ID. Pairings from another ID are not accepted.
- After a failed run, make a new plan from a new read. An older success file does not cover the failed run, and a rollback report cannot be paired.

Discovery and export plugins that you registered separately still work with `graph_sync.py discover` and `graph_sync.py export`, an explicit `--plugin-id`, and a new `--out`.

## Limits

This route is an explicit export/read/import workflow. Nothing syncs in the background, and it does not record a person's selection or approve a production design.

`contrast-unknown` means that the contrast could not be measured, not that it is low. [Contrast evidence](../../docs/guide.md#contrast-evidence) explains how it is measured. Do not add an opaque background only to remove the warning.
