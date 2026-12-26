# Draw and edit on the canvas (design-ops)

This is the default path to make or change screens, components, variables and styles on a Figma Design canvas. One JSON document is one change. You do not reopen the plugin for each document. The [capability list](../../../docs/figma-capabilities.md) says what is possible.

The startup check and the connection still apply. `plugin_startup.py require` must pass, the plugin must be open on the target page, and `figma_control.py serve` must be running. In the commands below, `$LIVE` stands for `--workspace "$WORKSPACE" --file-key "$FILE_KEY" --page-id "$PAGE_ID"`. Write the three options out when you run a command. `./run` is a work folder that you created before.

## When to use this path

| Request | Path |
| --- | --- |
| Add a screen, edit layers, make components, tokens, prototypes or motion | This document |
| Choose the direction of a new product or campaign | First [direction and review](direction-selection.md). After the direction is set, canvas work uses this document |
| Sync values with the canonical graph, or an import tied to requirements | `prepare --kind sync` / `import` ([token sync](token-sync.md)) |
| A limited edit of the font size, font family, color, side padding or corner radius of a local main component, pinned to a reviewed revision and previous values, or approval of a plan by its hash | `prepare --kind native-edit`. For the words of a text and for every other layer, use this document with `expect` |
| Clean up repeated values and blocks of an existing page in one go | `figma_refactor.py` |
| Convert a real web screen to editable layers | [Web design capture](../../../docs/web-design-capture.md). Afterwards run `look --list not-imported` and [tell the user what is missing](../../../docs/web-design-capture.md#not-imported) |
| Store assets and place library items with a receipt | [Asset exchange](../../../docs/asset-exchange.md) |
| Hand off to development | Canvas work, then the [required native handoff check](local-design-audit.md#required-native-handoff-check) |

`applied` means that the values are in the file. It does not replace the user's approval, the native handoff check or a design review. [Done criteria](#done-criteria) says when a small edit is finished.

<a id="steps"></a>

## Steps

1. **Look.** Read the page structure and what the file already has. For layers that you will change, read the values and the image too.

   ```sh
   python3 -B tools/design_ops.py look --outline $LIVE
   python3 -B tools/design_ops.py look --list styles,variables,components $LIVE
   python3 -B tools/design_ops.py look --list library-variables $LIVE
   python3 -B tools/design_ops.py look --node 12:30 $LIVE --out-dir ./run/look
   ```

   - `--outline` shows only the ID, type, name, size and text. The default is the whole page at depth 3. Use `selection` instead of an ID for the layer that the user selected. Do not combine `--outline` with `--node` or `--render`.
   - `library-variables` shows the names and keys of variables in the team libraries that are enabled in the file. Write `{"$var": "key:<40-character key>"}` to import and bind one. The warning `no-library-variables` means that the enabled libraries have no variables. The user enables a library in the Assets panel of Figma. For `unsupported-in-this-figma`, publish the plugin again and open it.

2. **Decide.** In one or two sentences, state who does what on this screen, the one most important thing, the real text, the type steps and where the accent color goes. Use the variables, styles and components of the file first, and make only what is missing. [Visual quality](visual-quality.md) has the criteria. If `design_patterns.py list` has no such screen, follow [when no pattern fits](#no-pattern-fits).

3. **Choose material.** Do this only for a new start. Each command prints a design-ops document that you can run or edit.

   ```sh
   python3 -B tools/design_craft.py theme --brand "#2F6B4F" --script ko --surface mobile > ./run/theme.json
   python3 -B tools/design_craft.py ops --brand "#2F6B4F" --script ko --surface mobile > ./run/theme-ops.json
   python3 -B tools/design_kit.py build button --brand "#2F6B4F" --script ko --surface mobile > ./run/button.json
   python3 -B tools/design_patterns.py build settings --brand "#2F6B4F" --script ko --width 390 --mode both > ./run/settings.json
   ```

   - `theme` has the color, type, spacing and shadow values. `ops` is the document that makes the same values as Figma variables and styles. A kit or pattern includes the variables and styles that it needs.
   - If you run it again with another color, the variables and styles of the same name take the new values.
   - Default names start with `Kit`, such as `Kit Color/…` and `Kit/heading/lg`. A phone screen adds its kind, such as `Kit mobile Color/…`.
   - For two design systems in one file, separate the names with `--prefix Shop`. Give the theme, kits and patterns the same `--prefix` and the same `--surface`. Type sizes differ by surface, so with equal names a later document changes the earlier styles.

   | Option | When to use it |
   | --- | --- |
   | `--voice craft` · `bold` · `soft` | Match the heading font, corners and greys to the brand. The default `plain` suits tools for daily work |
   | `--variant` | Another composition of the same screen. `list` has the names |
   | `--heading "FAMILY"` | Choose one heading font yourself. First check with `look --list fonts:FAMILY` that the file can use it |
   | `--content SET` or `FILE` | Change the sample text. `list` has the set names, such as `saas-en` and `travel-ko`. A file is JSON with only the parts to change |
   | `--exact-brand` | Use the exact brand color on buttons. The label color changes if it cannot be read |
   | `--single-mode light` | Use one mode only. A file on a plan that allows one mode (Starter) needs this |
   | `--at X,Y` | Set the place yourself. Without it, the screen goes to the right of existing screens, and a later run keeps the place where you moved it. A place that you set does not avoid existing screens |

   Replace every sample text and number with real product content. The `note` on standard error and the lint rule `sample-content` list what is left. An empty list (`"classes": []`) removes that part. On a landing page, `"sections": {"landing": ["Opening", "Classes"]}` selects and orders the sections. If Draftmaru 4.3.0 or earlier built a screen with parts left out in one of these ways, delete that screen in Figma before you build it again. Otherwise its old layers are mixed into other sections. To color an icon, change the stroke inside the instance, for example `"target": "card/Icon/Stroke"`.

4. **Check.** `check` shows every error of the document with its location, without Figma. For a new screen, find big problems first in an approximate preview. The preview is not a Figma render.

   ```sh
   python3 -B tools/design_ops.py check ./run/settings.json
   python3 -B tools/design_preview.py ./run/settings.json --out ./run/preview --node "Settings, 390" --lint --profile mobile
   ```

5. **Run.** Add `--dry-run` to see first whether the names and fonts exist in the file. A dry run changes nothing.

   ```sh
   python3 -B tools/design_ops.py run ./run/settings.json $LIVE --out-dir ./run/round-1 --profile mobile
   ```

6. **Look at the PNG.** Open every image in `renders[].path`. Look at hierarchy, alignment, clipped text, spacing, contrast and awkward line breaks. Read `mismatches`, `warnings` and `lint` too. Do not stop because the command succeeded.

   `run` and `look` write the full names and lists to `refs.json`, `lists.json` and `inspect.json` in `--out-dir`. The screen shows only counts and outer layers. In a script, read these files.

7. **Fix.** Write down what to fix and run a document with only that part. Do at most 3 rounds. Save each round in its own `--out-dir`, compare the PNGs and keep the better one. If it got worse, write the previous values again. Report the problems that remain after 3 rounds.

8. **Report.** List the names and IDs of the layers, the last PNG paths, the number of fix rounds, the remaining problems and what you did not check. If you checked only the values of a prototype or motion, say that playback is unverified.

<a id="done-criteria"></a>

## Done criteria

`run` returns the size of the finished work in `completion.scope`, and what is left to do in `completion.before_done`.

| Scope | Work | Before you say that it is done |
| --- | --- | --- |
| `edit` | You changed only values of 5 or fewer existing layers, such as one button label, one color or one instance property | The status is `applied` with no `mismatches`. Open the PNG of the layer yourself. Report the changed layers, the previous and new values |
| `screen` | You made, moved or deleted a layer; changed a main component, variable, style, prototype link or dev status; or changed 6 or more layers | Do all the steps above. For a handoff to development, also pass the [required native handoff check](local-design-audit.md#required-native-handoff-check) |

A small edit produces no handoff check, screen specification, design review receipt or graph snapshot. So do not call it "delivered" or "passed the design review". If you split one request into several documents, judge by the combined scope. If you changed a screen that was handed off before, say that the handoff record belongs to the earlier screen. `check_project.py` judges a project handoff, so it always applies all rules.

<a id="no-pattern-fits"></a>

## When no pattern fits

A pattern is a starting point for a common screen. Write the document yourself in these cases:

- `list` does not have the screen.
- The file already has screens and components. Read its spacing, corners and components with `look` and follow them.
- You would delete or move more than half of the pattern.
- It is a single graphic, such as a poster, thumbnail or invitation. Then lint with `--profile graphic`.

Work in this order:

1. **One sentence.** "Who opens this, where, and to learn what?" The answer is the largest text on the screen.
2. **Find the shape of the content.** A queue is an order, a booking is a time, a comparison is columns, a map is a position. Do not start with a list of cards. Use a border or a background only to separate one thing.
3. **Write the text first.** Use real names, numbers and times. Decide the longest value and the empty value too.
4. **At most three type steps, and one place for the accent color.** Separate the rest by size and spacing. The space inside a group is at most half of the space between groups.
5. **Take only material.** Make variables and styles with `design_craft.py ops`. For parts with states, such as buttons, use instances of the `design_kit.py` components.
6. **Compare two compositions in the preview** and run only the better one.

This example is the waiting screen of a clinic. The question is "When is it my turn?", so the remaining time is the heading and the shape of the content is a line. The accent color is only on the visitor's own number. The example assumes that you ran `design_craft.py ops --brand "#1F6F8B" --script latin` on the file first.

```json
{
  "ops": [
    {"type": "FRAME", "key": "ticket", "as": "screen", "name": "Waiting ticket", "size": [390, 844], "layout": "column", "gap": {"$var": "Kit Dimension/space/32"}, "padding": [64, 24, {"$var": "Kit Dimension/space/32"}, 24],
     "fill": {"$var": "Kit Color/bg/canvas"}, "children": [
      {"type": "TEXT", "key": "ticket/clinic", "name": "Clinic", "text": "Hanbit Children's Clinic · Room 2", "w": "fill", "textStyle": "Kit/body/md", "fill": {"$var": "Kit Color/text/secondary"}},
      {"type": "FRAME", "key": "ticket/turn", "name": "Turn", "layout": "column", "gap": {"$var": "Kit Dimension/space/8"}, "w": "fill", "children": [
        {"type": "TEXT", "key": "ticket/turn/wait", "name": "Wait", "text": "3 ahead of you, about 12 min", "w": "fill", "textStyle": "Kit/heading/xl", "fill": {"$var": "Kit Color/text/primary"}},
        {"type": "TEXT", "key": "ticket/turn/help", "name": "Help", "text": "We tell you when two are left. You can wait outside.", "w": "fill", "textStyle": "Kit/body/lg", "fill": {"$var": "Kit Color/text/secondary"}}]},
      {"type": "FRAME", "key": "ticket/line", "name": "Queue", "layout": "column", "gap": {"$var": "Kit Dimension/space/16"}, "w": "fill", "children": [
        {"type": "FRAME", "key": "ticket/line/ahead", "name": "Ahead", "layout": "column", "gap": {"$var": "Kit Dimension/space/12"}, "padding": [0, 20], "w": "fill", "children": [
          {"type": "TEXT", "key": "ticket/line/ahead/24", "name": "Now", "text": "24 · with the doctor", "w": "fill", "textStyle": "Kit/body/lg", "fill": {"$var": "Kit Color/text/secondary"}},
          {"type": "TEXT", "key": "ticket/line/ahead/25", "name": "Next", "text": "25", "w": "fill", "textStyle": "Kit/body/lg", "fill": {"$var": "Kit Color/text/secondary"}},
          {"type": "TEXT", "key": "ticket/line/ahead/26", "name": "Before you", "text": "26", "w": "fill", "textStyle": "Kit/body/lg", "fill": {"$var": "Kit Color/text/secondary"}}]},
        {"type": "FRAME", "key": "ticket/line/mine", "name": "Mine", "layout": "row", "justify": "between", "align": "center", "padding": [{"$var": "Kit Dimension/space/16"}, 20], "w": "fill", "radius": {"$var": "Kit Dimension/radius/card"}, "fill": {"$var": "Kit Color/accent/subtle"}, "children": [
          {"type": "TEXT", "key": "ticket/line/mine/number", "name": "Number", "text": "27", "textStyle": "Kit/metric/lg", "fill": {"$var": "Kit Color/accent/text"}},
          {"type": "TEXT", "key": "ticket/line/mine/name", "name": "Name", "text": "Hayoon Kim", "textStyle": "Kit/heading/sm", "fill": {"$var": "Kit Color/accent/text"}}]}]},
      {"type": "FRAME", "key": "ticket/space", "name": "Space", "w": "fill", "h": "fill", "fills": []},
      {"type": "FRAME", "key": "ticket/leave", "name": "Give up turn", "layout": "row", "justify": "center", "align": "center", "w": "fill", "h": 48, "radius": {"$var": "Kit Dimension/radius/control"}, "stroke": {"color": {"$var": "Kit Color/border/control"}, "width": 1, "align": "inside"}, "children": [
        {"type": "TEXT", "key": "ticket/leave/label", "name": "Label", "text": "Give up my turn", "textStyle": "Kit/label/lg", "fill": {"$var": "Kit Color/text/primary"}}]}]}
  ],
  "render": ["screen"],
  "inspect": ["screen"]
}
```

In real work, replace `Give up turn` with a button instance from the kit, and also make the called, missed and offline states.

## How to write a document

`catalog` lists all operations, `catalog NAME` shows one format, and `catalog --group layout` shows a group. Look them up; do not write from memory.

```json
{
  "ops": [
    {"type": "FRAME", "key": "invite", "as": "card", "name": "Invite card", "w": 360, "layout": "column", "gap": 16, "padding": 24, "radius": 12,
     "fill": {"$var": "Color/bg/surface"}, "stroke": {"color": {"$var": "Color/border/subtle"}, "width": 1, "align": "inside"},
     "children": [
       {"type": "TEXT", "key": "invite/title", "name": "Title", "text": "Invite your team", "w": "fill", "textStyle": "heading/sm", "fill": {"$var": "Color/text/primary"}},
       {"type": "TEXT", "key": "invite/help", "name": "Help", "text": "They can edit after they accept.", "w": "fill", "textStyle": "body/md", "fill": {"$var": "Color/text/secondary"}},
       {"type": "INSTANCE", "key": "invite/send", "as": "send", "name": "Send", "component": "12:90"}
     ]},
    {"op": "instance-props", "target": "send", "values": {"Label": "Send invites"}}
  ],
  "render": ["card"],
  "inspect": ["card"]
}
```

- **Point at a layer** with a node ID, an earlier `as`, `page` or `selection`. Go inside an instance by name or ID, as in `"card/Icon/Stroke"`. Exactly one layer must match. Values are `{"$var": "Collection/name"}`, `{"$style": "Name"}`, `{"$ref": "as"}` and `{"$image": "name"}`. List an image in `images` with its name and local path.
- **Short forms:** `text`, `w` and `h` (a number, `hug` or `fill`), `size`, `layout` (`row`, `column`, `grid`), `gap`, `padding`, `justify`, `align`, `radius`, `fill`, `stroke`, `shadow`, `font` (`"Inter/Semi Bold"`), `typography`. `typography` and a named `shadow` need a `theme` in the document.
- **Protect existing values.** Add `expect` when a change relies on a value that you read. If the user changed it in the meantime, the run stops with `expect-mismatch`.
- **Size.** A grid needs `w` and `h`. You can leave one out if every track of that axis is `FIXED` or `HUG`. A new screen without `x` and `y` goes 100px to the right of the existing work.
- **Grid cells.** A child without `gridCell` goes to the first free cell. To set places, write `gridCell` on every child of that grid. `check` finds overlapping cells, cells and spans outside the grid, a track count that differs from the size list, and fewer tracks than filled cells. `layout-grid-conflict` on a layout guide (`layoutGrids`) means a value that Figma ignores, or columns that do not fit the frame.
- **Video.** The fill is `{"video": "clip"}` and the file goes in `images` (MP4, MOV or WebM, in a file on a paid plan). Export a moving frame with `"render": [{"target": "scene", "format": "MP4", "fps": 24, "quality": "MEDIUM"}]` or `look --render 12:30 --format GIF`. The frame must lie directly on the page and contain an animation. The response limit is 8MB.
- **3D.** Give the turning layer `transform3d` (`FIXED_ORDER`) and its parent frame `"scene3d": {"perspective": 800}`. Animate the rotation with `TRANSFORM_3D_ROTATION_Y` in `motion-track`. With `preserve3d: true`, a still image hides the part that turned behind the parent plane, so check with a video.
- **Delete** runs after all other operations of the document. A document cannot delete a layer that it makes or reuses (`deletes-own-result`).
- **Prototype.** Times are in milliseconds. The direction of a transition is the way that the new screen moves. A sheet that rises from the bottom is `move-in-top`. This was not checked in real Figma, so look at it in Present.

```json
{
  "ops": [
    {"op": "set", "target": "12:30", "props": {"padding": 24, "gap": 16}, "expect": {"layoutMode": "VERTICAL"}},
    {"op": "text-edit", "target": "12:32", "edits": [{"replace": "Submit", "with": "Send request"}]},
    {"op": "set", "target": "12:34", "props": {"reactions": [{"on": "click", "to": "12:80", "animate": "smart", "duration": 300, "easing": "ease-out"}]}},
    {"op": "page-move", "target": "page", "index": 0}
  ],
  "render": ["12:30"]
}
```

Examples: [screen and components](../../../examples/design-ops/settings-screen.json), [edit an existing screen](../../../examples/design-ops/edit-existing.json), [prototype](../../../examples/design-ops/prototype-flow.json).

### Run the same document again

- Give a `key` to layers, components, variants and slots. A layer with the same `key` is updated, not made again. **Each child needs its own `key`.** If only the parent has one, the children are made a second time. Kit and pattern documents have all keys.
- For styles, collections, variables, modes and properties use `ifExists`: `error` (default) stops, `reuse` keeps the existing one, `update` takes the values of the document.
- A `clone` can have a `key` too.
- Children follow the order of the document. A layer that is not in the document keeps its place. A layer with a `key` that is missing from the document is not deleted; the run reports `not-in-document`. It does not report a component that has instances, because another screen uses it.
- A layer that the user copied by hand is not touched (`copied-key`). If the original is gone and there are several copies, the run stops with `ambiguous-key`.
- A screen or component that was moved to another page is updated on that page (`moved-to-other-page`).
- A file keeps one copy of each component. If you run the same kit or screen document on another page, the first components and the frame that holds them are updated on their own page, and the new page gets only instances (`used-from-other-page`). Variables and styles are reused by name. Screens and component sheets are made on each page. For a separate copy, use another `--prefix`.
- `reused` in the result lists what was reused.

### Warnings to pass on to the user

| `warnings[].code` | Meaning and what to do |
| --- | --- |
| `updated-existing` | The run overwrote the value of an existing variable or style. The old value is included; say what changed |
| `style-detached`, `binding-removed` | A value that you wrote directly replaced a style or variable link. If you did not intend this, link it again by name |
| `gap-on-grid` | `gap` set the space of a row or column on an existing grid, where it changes nothing. Set `gridRowGap` and `gridColumnGap` |
| `mode-value-copied` | A mode without a value received the first value. Decide the dark value |
| `undo-used` | An operation that cannot be reverted on its own was undone with Figma's undo. The pages, styles and variables were compared first, and nobody else had changed them |
| `swap-kept-size` | A part placed through a swap property kept the size of the old part, so its shape is distorted. Figma does not allow a size change inside an instance. Change the placed component to HUG with `minWidth` and `minHeight` |
| `used-from-other-page` | A component on another page was reused. Changes also show on that page |
| `component-set-error` | Figma does not list the properties of a component set with an error, so they are missing in the result. Usually two variants have the same values. Ask the user to fix the set in Figma |
| `render-failed` | The change was applied and only the image is missing. Read it with `look --node` |
| `font-late` | Figma fetches a font for letters that the chosen font lacks, for example Japanese in Inter, and it had not arrived. The change was applied, but the size and the image of that text may be wrong. Run `look --node` on it again, or use a font that has these letters. Do the same when an image shows gaps instead of letters |
| `font-unavailable` | The font cannot be used. Find one with `look --list fonts:FAMILY` |
| `list-truncated` | The list was cut because it is long. Do not take a component that it lacks for missing in the file |
| `layers-kept` | Layers that are not in the new SVG were kept. Delete them if they are not needed |
| `deleted-more` | The list of deleted layers was cut because it is long. Give the count too |

## Results and recovery

Exit code `0` means done, `1` a document error, and `2` that Figma did not apply it or the outcome is unknown.

| `status` | Meaning | Do this |
| --- | --- | --- |
| `applied` | Applied, and the values were read back | Look at the PNG. A value in `mismatches` differs from the request |
| `checked` / `looked` | Nothing changed | Continue |
| `invalid` | Document error. Nothing was sent | Fix every `errors[].path` |
| `rejected` | Stopped before writing | Fix the operation at `failed.at` and run again |
| `rolled-back` | Failed midway and everything was reverted | Fix `failed.at`. Run again only if `safe_to_retry` is `true` |
| `rollback-conflict` | The rollback is not complete. It kept values that the user changed in the meantime, or an operation that cannot be reverted on its own is left | Read the layers and operations in `rollback.conflicts` and tell the user. Do not run again |
| `uncertain` | Sent, but no answer came | Read the receipt with the result's `next` command. Do not run again before that |
| `expired` | No answer came, and nothing changed | Usually Figma did not pick it up. Check that the plugin is open on that page and run again. If `error` says that Figma picked a `look` or a dry run up and did not answer, close and reopen the Draftmaru panel first. If the panel was still working, give it more time with `--timeout` |
| `no-result` | Could not be sent | Follow `error` and `next`. Usually the plugin or server connection, or an earlier `uncertain` |

`output_error` means that a file could not be written to `--out-dir`. The `status` next to it is still right. After `applied`, do not run the document again. Read the layers with `look` and another `--out-dir`.

`run` writes `plan PLAN_ID` to standard error before it sends. If the command is interrupted, read the result with this ID. If Figma had already applied it, `unreported_plans` in `figma_control.py status` keeps it. The tool then refuses the same document and shows the command to check with.

A file with an open `uncertain` accepts no further writes. `next` holds the exact command to run. The receipt is on the page where the change ran, so keep that page open in Figma. If the page was deleted, use the command in `if_that_page_was_deleted`.

```sh
python3 -B tools/design_ops.py look --reconcile PLAN_ID $LIVE
```

- `receipt.status: applied`: it was applied. Do not run again. View the image with `look`.
- `rolled-back`: nothing changed. Fix the cause and run.
- `running`: the run was cut off and may be partly applied. Check the layers with `look --outline` before you run again.
- `absent`: no record. The plan can still run until it expires, so do not trust this at once. The tool blocks until then and tells you. Each page keeps only the last 16 records.

If two windows show the same file, only one write runs at a time. A read from the other window does not release a blocked write before the plan expires.

### How a failure is reverted

Only the properties that the document changed are set back, one by one, to the saved previous values. What the user edited during the run stays.

These operations cannot be reverted on their own: delete, ungroup, `flatten`, frame to component, detach or reset an instance, reset a slot, delete a property, style, variable, collection, mode or annotation category, and remove a motion style or an animation item. For these, the state before and after is compared, and Figma's undo is used only if nothing else changed. If something else changed or the comparison is not possible, undo is not used and `rollback-conflict` reports the operations and layers that are left. Put such operations at the end of a document or run them separately.

`busy` and `running_plan` in `figma_control.py sessions` show whether a file is busy. For a long document, raise `--timeout` (default 90 seconds) or split it.

## Read the lint results

- `run` and `look --node` also check the layers with the rules of `design_lint.py`. Choose `--profile` from `product`, `marketing`, `data`, `mobile` and `graphic`. `run` and `look` have `--fix-out` too. You can also run the lint on a result file. `--theme` below matches color values to variable names. To match the variables of the file, pass the `lists.json` of `look --list variables` as `--variables`.

  ```sh
  python3 -B tools/design_lint.py lint ./run/round-1/inspect.json --profile mobile --theme ./run/theme.json --fix-out ./run/fix.json
  python3 -B tools/design_craft.py check-contrast "#566072" "#FFFFFF"
  ```

- `--fix-out` contains only fixes that can be computed. Read it before you run it. Exclude an intended brand choice with `--ignore RULE`. Do not change the design to raise a score.
- Lint only the screen. A component sheet reports hidden states, such as a loading label with 0 opacity, as errors. Judge for yourself whether low contrast on a disabled button is intended.
- Passing the rules does not mean that the screen looks good. Judge with the PNG in step 6.
