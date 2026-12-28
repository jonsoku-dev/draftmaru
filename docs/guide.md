# Draftmaru user guide

This guide shows how to use Draftmaru after it is installed. You ask for work in Codex. Codex reads and changes the open Figma Design file through the Draftmaru plugin. In Claude Code the same steps apply: read "Claude" where this guide says "Codex". [What differs in Claude Code](#claude-code)

To install, update or remove Draftmaru, see the [installation guide](installation.md).

## Contents

- [Before you start](#quickstart-lifecycle)
- [Start with your own work](#first-task)
- [Read a selection](#first-read)
- [Draw and edit on the canvas](#design-operations)
- [Use Claude Code](#claude-code)
- [Run prepared tasks](#run-work)
- [Make drafts and choose a direction](#directions)
- [Produce the chosen design](#production)
- [Compare screens](#compare-screens)
- [Capture web pages](#web-capture)
- [Sync Figma, graph and web](#graph-sync)
- [Review designs and specifications](#reviews)
- [Hand off to developers](#handoff)
- [Check apps on devices](#device-checks)
- [Record metrics](#metrics)
- [Pets, rooms and skins](#pet-studio)
- [Troubleshooting](#troubleshooting)

<a id="quickstart-lifecycle"></a>

## Before you start

1. [Install Draftmaru](installation.md#install) and [register your private workspace](installation.md#register-workspace). You do this once.
2. Keep the control server (`serve`) running on the computer that runs Figma Desktop. Codex starts it.
3. Open the target file in Figma Design and open **Draftmaru** from **Plugins → Development**. Do this once per session, in each file that you want to use.
4. Let Codex run the [startup check](installation.md#automatic-startup). Work starts when the check passes.

Reopen the same **Draftmaru** when the panel says that the workspace was refreshed, or after you close it. The plugin does not run hidden in the background.

Draftmaru needs neither Computer Use nor the official Figma MCP server. It does not ask for your plan or seat. It reads the account, file, page and editor mode, and follows your real edit rights. [How the profile is read](../specs/local-profile-init/spec.md)

<a id="manage-in-codex"></a>

### Where each job happens

| Job | Where |
|---|---|
| Ask for work, approve it, choose a direction, get the result | Codex conversation |
| Prepare tasks, run them, read back values, verify them | Codex, with the tools in this guide |
| See the current file, page, selection, connection and last result | Draftmaru panel |
| Open the plugin, or reopen it after a new task changes its code | You, in Figma |
| Change the panel language | Menu at the bottom of the panel |
| Click through a prototype, or look at paid Inspect screens | You, in Figma **Present** or Dev Mode |

The panel has no chat, approval, profile or run controls.

### How to read the commands

Codex runs the commands. You can also type them yourself.

- `tools/`, `examples/` and `specs/` are folders of the installed plugin. Work in your project folder and put `$PLUGIN_ROOT/` in front of them. `PLUGIN_ROOT` is the `installedPath` that the installer returned.
- `python3` is the Python environment that has `requirements-optional.txt`. [Set up Python and Node](installation.md#environment)
- Where a command starts with the name of a `.py` file, put `python3 -B` and the path of the file in front of it, for example `python3 -B tools/figma_control.py stop ...`. Without `-B`, Python leaves cache files in the installed plugin and the startup check blocks.
- Replace names in capitals with real values. `WORKSPACE` is your private workspace folder. `FILE_KEY` and `PAGE_ID` identify the open file and page. `KEY` is the name that you give a task. `REVISION` is the current revision that `figma_workspace.py list` prints for it.
- `readback` in a result is the path of a local file with the values that were read from Figma. Pass that file to the next tool, not the summary that the command printed.
- Give each `--out` option a new path unless the text says otherwise.

<a id="first-task"></a>

## Start with your own work

Open Codex in the folder of your project and ask what to try first:

```text
$draftmaru Look at what I am working on and suggest a first task.
```

Codex offers up to three tasks, for example to put the page that your project shows now into Figma, or to review the screen that you changed last. It starts one only after you choose. Behind it is this command, which only reads:

```sh
python3 -B tools/first_task.py --project PROJECT_FOLDER
```

- It looks at recently changed screen files, the start script, the web servers that run in the project, and what you wrote in the last chats about this project. It reads the chats of the app that you use now, not those of the other one. `--no-chats` leaves them out. [What Draftmaru reads](../PRIVACY.md)
- Finding a running web server needs `lsof`. Without it, name the address yourself.

<a id="first-read"></a>

## Read a selection

Start with one layer in a practice file. `first-read` reads its position and size. It changes nothing and does not ask for text.

```sh
python3 -B tools/figma_control.py first-read --workspace WORKSPACE
```

1. Follow `next_action` and `guidance` until control is set up and `serve` runs.
2. Open **Draftmaru** on the target page and select one layer. If the plugin is open on several pages, add `--file-key` and `--page-id` from the `sessions` output.
3. Run `first-read` again. The first run publishes a signed `discover` task for that page. Close and reopen **Draftmaru** there, check that the layer is still selected, and run the `next_command` that it returned.
4. Check for `state: "ok"` and exit code `0`. `node_id` and `absolute_bounding_box` are the layer and area that were read. Exit code `2` means that setup, a reopen or a check is missing.

### Find layers and read values

Give Codex a layer name, a node ID or a Figma link.

> Find the booking button and tell me its size.

Codex uses a `discover` task of the open page. `KEY` and `REVISION` belong to that task.

```sh
ctl() { python3 -B tools/figma_control.py run --workspace WORKSPACE --key KEY --expected-revision REVISION --file-key FILE_KEY --page-id PAGE_ID "$@"; }
ctl --operation select-node --node-id NODE_ID
ctl --operation selection-info
ctl --operation viewer-language --language ja
ctl --operation viewer-history
python3 -B tools/figma_workspace.py activity --workspace WORKSPACE --file-key FILE_KEY --page-id PAGE_ID
```

- `selection-info --include-text` also saves part of the selected text in the private readback file. Use it only when you want the text.
- `viewer-history` returns the past events of this file on the connected device.
- `activity` returns the steps and checks that the server recorded.

[Panel features and their Codex commands](../specs/codex-relay/parity-inventory.json)

<a id="several-files"></a>

### Work with several open files

Open **Draftmaru** in each Design tab. Then list the tabs and name the file that you mean.

```sh
python3 -B tools/figma_control.py sessions --workspace WORKSPACE
python3 -B tools/figma_control.py context --workspace WORKSPACE --file-key FILE_KEY
python3 -B tools/figma_control.py profile get --workspace WORKSPACE --file-key FILE_KEY
python3 -B tools/figma_control.py status --workspace WORKSPACE --file-key FILE_KEY
```

Different files run at the same time. One file runs its tasks in order. An `uncertain` write blocks only its own file. Without `--file-key` or `--session-id`, `context` shows the tab that polled last.

Values that the plugin cannot confirm stay `unknown`. Existing read-only settings stay in force. If the account or file changes, Codex checks the context again. When the identity, the scope or the profile storage cannot be verified, editing waits.

<a id="panel"></a>

### Read the panel

| The panel shows | Meaning |
|---|---|
| Current file, page and selection | Values from the open file. A selection above the read limit shows the total count and what was left out. |
| Connection: **Connected**, **Connecting**, **Offline**, **Running**, **Unconfirmed**, **No response** | The link to the local control server. **No response** appears after 5 seconds without a reply, with the time of the last reply. The last file, page and selection stay visible. |
| Last result: **Last operation succeeded**, **partly failed**, **failed**, **needs confirmation** | Shown apart from the connection. A success is under **Connection details**. The others are always visible, with the number of failed items. |
| Pet advice and **Copy message** | The cause and the next step. Paste the copied message into Codex to continue there. Steps that you do in Figma have no button. |
| **Current work** | Opens when you click the page and selection line. It offers requests that fit the selection, ready to copy. |
| **Connection details** | Plugin ID, control port, generation, saved limits of this file, where the profile is stored, the time of the last check, and a table of the selected layers. |

If the connection breaks during a run, the panel says **Operation result not confirmed**. Check the result in Codex before you run the task again. For each cause and its fix, see [Troubleshooting](#troubleshooting).

<a id="plugin-display-language"></a>

**Language.** Choose Korean, English, Japanese or **Auto** at the bottom of the panel. The choice is kept per file. **Auto** follows the device and falls back to English. Import, sync, read, relay and graph diagnosis messages follow this choice. New pages, review HTML and specification boards use the language of the source specification. File, page and layer names, JSON and native errors are not translated.

<a id="design-operations"></a>

## Draw and edit on the canvas

Tell Codex which screen you want or what to change. Codex works on the open page. It can make and edit screens, components and variants, variables and styles, prototype links and motion. You do not reopen the plugin for each change. The [capability list](figma-capabilities.md) shows what works and what you must do in the Figma editor.

> Tidy the spacing of the selected card and change the button to "Book a class". Then look at the image and fix what looks wrong.

> Use the variables and buttons in this file to make a phone settings screen in light and dark. First tell me your plan in one paragraph.

Codex reads the page, decides on a direction and looks for the variables, styles and components that the file has. It checks the document, applies it and opens the saved images. It revises at most three times and then reports.

```sh
# 1. Read the layers and the styles, variables and components of the file (read only)
python3 -B tools/design_ops.py look --outline --workspace WORKSPACE --file-key FILE_KEY --page-id PAGE_ID
python3 -B tools/design_ops.py look --list styles,variables,components --workspace WORKSPACE --file-key FILE_KEY --page-id PAGE_ID

# 2. Material for a new design: colors and type, components, a screen
python3 -B tools/design_craft.py theme --brand "#2F6B4F" --prefix Shop --surface mobile > THEME.json
python3 -B tools/design_craft.py ops --brand "#2F6B4F" --prefix Shop --surface mobile > THEME_OPS.json
python3 -B tools/design_kit.py build button --brand "#2F6B4F" --prefix Shop --surface mobile > BUTTON.json
python3 -B tools/design_patterns.py build settings --brand "#2F6B4F" --prefix Shop --width 390 --mode both > SCREEN.json

# 3. Check the document without Figma and draw an approximate preview
python3 -B tools/design_ops.py check SCREEN.json
python3 -B tools/design_preview.py SCREEN.json --out PREVIEW_DIR --node "Settings, 390" --lint --profile mobile

# 4. Apply it, read back images and values, then lint
python3 -B tools/design_ops.py run SCREEN.json --workspace WORKSPACE --file-key FILE_KEY --page-id PAGE_ID --out-dir ROUND_1
python3 -B tools/design_lint.py lint ROUND_1/inspect.json --profile mobile --theme THEME.json --fix-out FIX.json
```

| Command | What it does |
|---|---|
| `design_ops.py` | Checks a document (`check`), applies it (`run`), reads the page (`look`), lists operations (`catalog`), prints the payload (`compile`) |
| `design_craft.py` | Makes a color, type, spacing and shadow system from one brand color (`theme`, `ops`). Calculates the contrast of two colors (`check-contrast`) |
| `design_kit.py` | Makes a component with all its states. `list` shows the choices |
| `design_patterns.py` | Makes a screen such as settings, table, sign-in or checkout. `list` shows the choices. `--content` replaces the sample text with a set (`saas-en`, `travel-ko`) or a JSON file |
| `design_preview.py` | Draws an approximate image in a browser. It is not a Figma render. Without Chrome or Chromium it writes HTML only. `--lint` does not work with `--html-only` |
| `design_lint.py` | Checks contrast, spacing, alignment and type steps. `--fix-out` writes the fixes that can be calculated. Use `--profile graphic` for a poster or another single picture. Exit code `1` means that it found errors |

**The document**

- One JSON document holds many operations. It names a layer by node ID, by a name in the document, by `page`, or by `selection`. [Example document](../examples/design-ops/settings-screen.json)
- To run a document again and update the same layers, put a `key` on every layer, children included. Use `ifExists` for styles, variables and properties. A child without a `key` is added again.
- Layers that are missing from the document stay in the file and are listed. Copies that you made by hand are left alone.
- If `list` has no matching screen, or the file already has a design, do not start from a pattern. Compose the screen from its content. [Steps and an example](../skills/draftmaru/references/design-ops.md)

**Names and character**

- New variables and styles start with `Kit`, for example `Kit Color` and `Kit/heading/lg`. Another kind of screen adds its kind, for example `Kit mobile Color`.
- To share one set or change its name, give the same `--prefix` and `--surface` to the theme, component and screen commands. Each kind has its own type sizes. If only the name matches, the last command changes the sizes of the earlier ones. A screen of phone width is `mobile`.
- `--voice` sets the character: `plain`, `craft`, `bold` or `soft`. `--exact-brand` keeps the brand color on buttons. On a plan with one variable mode (Starter), use `--single-mode light`.

**Placement.** Screens and components without coordinates go to the right of the existing work. If you move them, they stay there on the next run. `--at X,Y` sets the place and does not avoid existing work.

**Results**

- `--out-dir` gets the images, `inspect.json` (values), `refs.json` (names and IDs of the layers) and `lists.json` (variables and styles). The terminal shows counts and a summary.
- `updated-existing` lists the old value of each variable or style that the document changed. `style-detached` and `binding-removed` say that a typed value replaced a style or a variable.
- `run --dry-run` checks in Figma that the names and fonts exist, and changes nothing.
- When only a few values of existing layers changed, the result says `completion.scope: edit`. Check the values and the image, and the edit is done. Screens and components that you deliver still need all handoff checks.
- `applied` says that Figma accepted the change. It says nothing about the design, so look at the image.

**Team libraries.** `look --list library-variables` shows the variables and keys of the team libraries that the file has enabled. You enable a library in the Assets panel of Figma. `no-library-variables` means that no enabled library has variables.

**Film.** `look --render NODE_ID --format MP4` (or `WEBM`, `GIF`) saves an animated frame that lies directly on a page. A reply holds at most 8 MB. Export a larger film in Figma. Figma opens its video export tab when a film is saved. You can close it.

**Exit codes.** `0` means done. `1` means that the document has errors and nothing was sent. `2` means that Figma did not apply it, or that the outcome is unknown.

**Failure.** If a batch fails part way, Draftmaru rolls back the changes of that document. `failed.at` names the operation. `rollback-conflict` means that the rollback did not finish, so inspect those layers. Edits that you made by hand during the run stay. Some operations, such as delete and flatten, cannot be reversed one by one. If nothing else changed, the undo of Figma takes them back (`undo-used`). Otherwise the result lists the operations that stay.

The automated checks use a fake Figma. A real file can refuse an operation because of fonts, plan or edit rights. [Requirements and what is verified](../specs/design-operations/spec.md)

<a id="uncertain-writes"></a>

### When the outcome is unknown

`uncertain` means that Figma got the batch but the answer did not arrive. Do not run the document again. Run the command in `next`. The file accepts no other write until you do.

macOS almost stops Figma while the screen is locked or other windows cover it. Unlock the screen and show the Figma window. If the answer arrives then, the write is settled, and `figma_control.py status` shows the result.

```sh
python3 -B tools/design_ops.py look --reconcile PLAN_ID --workspace WORKSPACE --file-key FILE_KEY --page-id PAGE_ID
python3 -B tools/figma_control.py sessions --workspace WORKSPACE
python3 -B tools/figma_control.py status --workspace WORKSPACE
```

The receipt is on the page where the batch ran. Open the page that `next` names. If that page was deleted, run the command in `if_that_page_was_deleted`.

| Answer | Meaning |
|---|---|
| `applied` | The change is in the file. |
| `rolled-back` | Nothing changed. |
| `running` | The run was cut off and may be partly applied. Inspect the layers first. |
| `absent` | There is no record. It counts as "not applied" only after the plan has expired. |

`busy` and `running_plan` in `sessions` show the work that runs now.

`run` prints `plan PLAN_ID` before it sends the batch. If you stop the command, use that ID to read the outcome. A batch that Figma has not taken is withdrawn. A batch that was applied is listed under `unreported_plans` in `status`, and the same document is refused until you read the outcome. If one file is open in two windows, it runs one write at a time.

### Send your own plan

The commands above send their work through `plan-run`. `design-ops` writes and `design-look` reads.

```sh
python3 -B tools/design_ops.py compile SCREEN.json --out PAYLOAD.json
python3 -B tools/figma_control.py plan-run --workspace WORKSPACE --kind design-ops --file-key FILE_KEY --page-id PAGE_ID --payload-file PAYLOAD.json
```

`--payload-file` takes a regular file of at most 12 MiB, or `-` for standard input. It refuses symlinks, pipes and files that anyone can write. You cannot combine it with `--payload-json`.

Results are saved in `.control/readbacks` with images as `base64: null`. The images are in the `--out-dir` of the command that waited. The folder keeps the latest 128 results of canvas work (`dplan-design-*.json`) and, separately, the latest 128 other readbacks.

<a id="fonts"></a>

### Fonts and photos

Name the family and the style in the design source, for example **Hahmlet Bold** for a title and **Noto Sans KR Regular** for body text. The plugin looks for the font in Figma and loads it. You do not open the font menu.

If a style is missing, the draft stops before a page is made and the check names the font. Use a font of your organization, or change the source and prepare it again. A font file that a website ships must also be available in Figma. After the run, Codex compares `fontName.family` and `fontName.style` with the source.

Photos must be PNG, JPEG or GIF, at most 4,096 px wide and high. Draftmaru does not shrink them. Keep a larger original and pass a smaller copy.

<a id="refactor"></a>

### Clean up an existing page

`figma_refactor.py` finds repeated values and blocks on a page. It plans variables for repeated values, text, effect and grid styles, components for repeated blocks, and Auto Layout for frames whose layers do not overlap and keep their places in it.

```sh
python3 -B tools/figma_refactor.py diagnose --readback READBACK.json
python3 -B tools/figma_refactor.py plan --readback READBACK.json --file-key FILE_KEY --page-id PAGE_ID --out PLAN.json
python3 -B tools/figma_workspace.py prepare --workspace WORKSPACE --key KEY --title "Clean up" --kind native-edit -- --plan PLAN.json
python3 -B tools/figma_refactor.py verify --plan PLAN.json --readback AFTER.json --apply-result APPLY.json
```

`READBACK.json` is a `discover` read of the page. If you saved a dynamic plan with `plan-run --persist`, pass the object in `.readback` or `.result` that contains `nodes`, not the whole file. A failed apply takes back its own changes. There is one exception: when someone changes a value that the run wrote while it reads the page at the end, the run reports a conflict, names the layer or the variable, and leaves everything as it is. Read the page again before you go on.

The first block of a kind becomes the component, and an instance takes the place of each other block that looks the same. Two blocks look the same when all their properties and variables agree. Only the place of the block, and the text and the visibility of the layers directly in it, can differ. A block that a link or a pattern on the page uses stays as it is. When an instance shows a value or a picture that differs from the block, or a prototype flow starts at the block, the run leaves the block as it was and names it under `refactor.kept_cards` in the result. The run hides each replaced block and puts it below the other layers of its parent.

`verify` compares each instance with its block again. `APPLY.json` is the `readback` file of the `apply` run: it contains the blocks that stayed and the pictures from before and after the run. Without it, a block that stayed counts as `missing-extracted-instance`. `verify` fails when they differ, and lists the blocks without two pictures under `pictures_not_compared`.

Take `AFTER.json` with `figma_control.py plan-run --kind fast-read --persist`. A `discover` read does not have every field that a plan changes, such as the grid and the effect styles. When a planned field is not in the read, `verify` gives `partial` with exit code 3 and names the fields.

A read of an earlier version of Draftmaru does not contain every property. `diagnose` then plans no components and no text styles, and lists `old-reading-read-the-page-again`. Read the page again.

To go back, press Undo once in Figma. Then compare the page with its state before the change:

```sh
python3 -B tools/figma_refactor.py verify-restore --baseline BEFORE.json --readback AFTER_UNDO.json --plan PLAN.json
```

Take both reads with `figma_control.py plan-run --kind fast-read --persist`. Only this read lists the styles and variables of the file. Without that list the result is `partial` with exit code 3, because nothing shows that the new styles and variables are gone.

<a id="local-figma-features"></a>

### Find other Figma features

Ask which way a feature works, or search the Figma API lists.

```sh
python3 -B tools/figma_feature.py route "mask"
python3 -B tools/figma_feature.py route widget
python3 -B tools/figma_api_inventory.py search --owner InstanceNode setProperties
python3 -B tools/figma_api_inventory.py summary
python3 -B tools/figma_rest_inventory.py template getFileNodes
python3 -B tools/figma_widget_project.py init NEW_WIDGET_DIR
npm --prefix NEW_WIDGET_DIR install --ignore-scripts --no-audit --no-fund
python3 -B tools/figma_widget_project.py check NEW_WIDGET_DIR
python3 -B tools/figma_widget_project.py build NEW_WIDGET_DIR
```

- For a public Plugin API that the [canvas operations](#design-operations) do not cover, use a [local SDK project](figma-sdk-project.md).
- To see which API members have real evidence, run `python3 -B tools/review_api_coverage.py`. To compare the real properties of chosen nodes, use the [API probe](native-api-probe.md).
- REST needs its own sign-in. Review an exported request before you run it.
- Figma decides what your plan, seat, edit rights and partner access allow.

More: [recipes](figma-recipes.md), [component properties](component-property-authoring.md), [routes for each feature](../skills/draftmaru/references/figma-feature-routes.md).

<a id="claude-code"></a>

## Use Claude Code

Draftmaru works in Claude Code as in Codex. These points differ:

| Topic | In Claude Code |
|---|---|
| Your choices and approvals | State a choice in an ordinary message, or answer a question card. Text that you type after a slash command, such as `/draftmaru I choose B`, does not count, because Claude Code does not record it as your own message. |
| Where choices are read | In `~/.claude/projects`. If you moved that folder with `CLAUDE_CONFIG_DIR`, a choice cannot be confirmed. |
| Build an app from a draft | Uses `claude -p` in the sandbox of Claude Code. It can write only in the output folder and has no network. Your Claude account pays for this run. |
| Tests of generated apps | Run without write access and network: with `codex` if it is installed, else with `sandbox-exec` on macOS or `bwrap` on Linux. If none is there, the run is blocked. |
| Change notices | Ask Claude to watch your changes. Claude starts `figma_follow.py --notify-current-chat` with its Monitor tool, and each printed line wakes the conversation. A monitor ends after at most 30 minutes, so Claude has to start it again. |
| Updates | The startup check does not update the plugin. See [method G](installation.md#method-claude-code). |

`/draftmaru-status` opens a read-only pane with the open file, the page, the number of selected layers, the running task and the connection. While the pane is open, it reads the local status every 5 seconds. It changes nothing, and Draftmaru works the same without it. If an old version of Claude Code or a setting turns mods off, only the pane is missing.

<a id="run-work"></a>

## Run prepared tasks

Canvas work in the section above runs at once. Reviews, production, imports, graph sync and exact edits of main components run as prepared tasks. Codex pins the input, publishes the task to your workspace and runs it on the exact file, page and revision.

```sh
python3 -B tools/figma_workspace.py prepare --workspace WORKSPACE --key design-grid \
  --title "Grid" --kind native-edit -- --recipe design-grid --file-key FILE_KEY --page-id PAGE_ID
python3 -B tools/figma_workspace.py list --workspace WORKSPACE
python3 -B tools/figma_control.py run --workspace WORKSPACE --key design-grid \
  --operation apply --file-key FILE_KEY --page-id PAGE_ID --expected-revision REVISION --timeout 120
python3 -B tools/figma_control.py status --workspace WORKSPACE --id OPERATION_ID
```

This example makes a 2 by 2 Auto Layout grid.

1. `prepare` validates the input and publishes the task. Options after `--` go to the generator of that kind. The workspace tool sets `--out`, `--plugin-id` and `--web-module` itself.
2. If the panel says that the workspace was refreshed, close **Draftmaru** and open the same plugin again.
3. `run` checks the local server and then queues the task. `--no-wait` returns after queueing, so check completion with `status`.
4. Open the `readback` file and verify the values. `state: ok` does not approve the design or prove that the website matches.

| Task kind | Operations |
|---|---|
| `review` | `create` |
| `import` | `import`, `read`. `sync` only with a supported paired app |
| `discover` | `read` |
| `sync` | `read`, `apply` |
| `native-edit` | `read`, `apply` |

| You ask for | Task | Option |
|---|---|---|
| A summary of the page | `discover`, or an `import` that supports it | `--operation native-summary` reads only width and height on the main page. `coverage` lists what it included. It is not enough for a sync. |
| Use an imported page again, or make a copy | `import` | `--operation import` uses the existing page and keeps your edits. `--fresh` makes a new page. |
| Apply part of a graph change | `sync` with a partial selection | Look at `changes` in the local report. Then run `--operation apply --plan-sha256 HASH --selected-id ROW`. Repeat `--selected-id` for more rows. If the command says that the rows are too long for one request, apply them in parts. After each part, read the page again and prepare the task again with that readback, because the old plan no longer matches. To apply every change, leave out `--selected-id`. |
| Show the start frame of a prototype | `native-edit` with a carousel, tabs or FAQ readback | `--operation carousel-select` with `--execution-id` and `--state-id` from the read history. `carousel-present` asks Figma to open the verified prototype link and returns the URL. |
| Preview an app sync | paired `import` | Run `--operation sync` and open the `preview_url`. |
| Assets, dependencies and diagnosis of a task | any | `workspace_report.py --workspace WORKSPACE --file-key FILE_KEY --page-id PAGE_ID --task-key KEY`. Add `--history-export` with a `viewer-history` file to include device history. Use `--format audit-json` or `audit-markdown` to share it. |

`--focus-page` moves to the signed page inside the same file. It never opens another file.

### Change, repeat and retire tasks

- The same key with the same input keeps the same task. To change the input, pass the current revision from `list` as `--replace-expected REVISION`.
- `prepare --preview` shows which versions would be added, kept or removed, and publishes nothing.
- Wait until a run ends before you prepare or refresh in that workspace. A request that the plugin has claimed blocks a new publication, so that a reload does not cut it off.
- Codex links a task to the conversation in `CODEX_THREAD_ID`, and Claude Code to the one in `CLAUDE_CODE_SESSION_ID`. In a plain shell, pass `prepare --thread-id UUID`. Without either, the task has no conversation.
- If an outdated task blocks a new publication, retire it. Put its exact key and revision in a file:

```json
{"schema":"draftmaru-workspace-retirement-v1","tasks":[{"key":"obsolete-review","revision":"CURRENT_REVISION_SHA256"}]}
```

```sh
python3 -B tools/figma_workspace.py retire --workspace WORKSPACE --tasks RETIRE.json
```

Retired tasks leave the active list. A recovery record stays in `.retired`, and the design, the task files and the receipts stay. Resolve running or uncertain tasks first.

When the inputs of several tasks changed, each of them blocks the others. Run `figma_workspace.py refresh --workspace WORKSPACE` first. It keeps these tasks without running them, so that you can prepare or retire them one by one. You can also put all of them in one file for `retire`.

### When a run fails

- `error`, `expired`: keep the receipt, read the current state, fix the cause and prepare again.
- `uncertain`: Figma may have applied the change. Read the current values before you decide. Do not repeat the write.
- A page that was only partly created: `create` stops and names the existing page. Compare its nodes with the graph and photos. Then repair the missing specifications, annotations and board links with a specification edit plan. Existing pages and your edits stay.
- A message about the server version, the connection or authentication: stop the `serve` of this workspace and start it again from the installed plugin.

<a id="task-inputs"></a>

### Pin dependencies and input files

Put these options before `--` in `prepare`.

```sh
python3 -B tools/figma_workspace.py prepare --workspace WORKSPACE --key linked-review \
  --title "Review with pinned input" --kind review --depends-on depends-on.json \
  --input-record input-record.json --input-root INPUT_ROOT -- \
  --manifest review/directions.json
```

`--depends-on` is a JSON array. Take the 64-digit values from `list` and from the prepared files.

```json
[{"task_key":"source-review","revision":"<64-hex-task-revision>","relation":"uses-output","artifact":"code.js","artifact_sha256":"<64-hex-artifact-sha256>"}]
```

- `artifact` is `code.js`, `ui.html` or `manifest.json`. `relation` is `uses-output`. Add a dependency only when the task uses that output. Dependencies show as current, outdated, retired or unknown. They do not run by themselves.
- `INPUT_ROOT` is the folder from which the input record was made. `--input-root` needs `--input-record`. Keep private originals there, and keep secrets and personal paths out of shared JSON.
- If a pin, hash or source changes, prepare the record and the task again.
- Input assets are listed as `present`, `404`, `rejected` or `external-unverified`. The list does not prove that an image was loaded or drawn. If one of several CSS `gap` values was not requested, it stays in `unresolved_facts`. If a requested value is ambiguous, `prepare` refuses.
- For local HTML, the record follows nested and inline CSS `@import` and `url()` for images and fonts, and it notices missing files. It stays inside the given root and does not follow symlinks. It does not run scripts, compute the full cascade or collect remote files. It needs the CSS parser from `requirements-optional.txt`. Prepare v1 and v2 results again as v3.

In a native draft, repeated controls share one main component and their labels are TEXT properties. Only the variants that you declare exist. A Group only groups layers. A Frame sets size and clipping. Auto Layout follows the rows and columns that you declare. Scrolling works only on a clipped Frame with a declared direction.

<a id="prepared-native-edit"></a>

### Edit exact Figma values with JSON

Use `native-edit` to change the font size, font family, color, side padding or corner radius of a local main component when you know the node and the value. It refuses the words of a text and other layers, such as a normal frame or an instance. Change those with [design-ops](../skills/draftmaru/references/design-ops.md), where `expect` protects the previous value. The plan holds the value before and after the change. The plugin applies it through the Figma API and runs no other JavaScript.

```json
{
  "schema": "draftmaru-native-edit-plan-v1",
  "file_key": "FILE",
  "page_id": "12:1",
  "edits": [
    {"node_id": "12:3", "main_id": "12:2", "field": "fontSize", "before": 18, "after": 20}
  ]
}
```

```sh
python3 -B tools/figma_workspace.py prepare --workspace WORKSPACE --key font-size \
  --title "Font size" --kind native-edit -- --plan PLAN.json
python3 -B tools/figma_control.py run --workspace WORKSPACE --key font-size --operation apply \
  --file-key FILE_KEY --page-id PAGE_ID --expected-revision REVISION --timeout 120
```

- Nodes: local main components and the named text inside them.
- Fields: `fontSize`, `fontFamily`, `paddingLeft`, `paddingRight`, `backgroundColor`, `color`, `borderRadius`.
- Text needs `main_id`. Change the font of one text only once in a plan.
- A plan holds 1 to 32 edits and at most 128,000 bytes. Split larger work, and make each next plan from a new read.
- To change one mode of a local variable that the page uses, replace `edits` with `variableedit: {variable_id, mode_id, before, after}`. Everything linked to the variable changes too.
- An edit of a layer replaces its link to a variable or text style with the typed value. A new font family also removes the links of the font style and weight. `removed_links` in the answer lists the IDs of these links. To keep a link to a variable, use `variableedit`.

The file, page, node, mode, revision and `before` value must match, or nothing is written. Check `native_edit.plan_sha256`, `applied` and the values in the readback. This changes Figma first. To update the graph as well, [import the edit](../examples/graph-ssot/README.md#designer-edits-to-graph).

<a id="directions"></a>

## Make drafts and choose a direction

If your request names a clear direction or reference, Codex makes one draft (`direct`). If you ask for alternatives, or the direction is open, it makes several (`compare`).

> Make a screen for inviting team members from the attached brief. Use the MUI theme and components of this GitHub repository. Read the analysis report and the phone screenshots. Include the email error, the sending state and the done state. Compare two layouts, and tell me which one you recommend and why. Review it in Figma.

### Try the example

The workshop example compares two layouts, a notice board and a schedule.

```sh
python3 -B examples/native-direction-review/demo.py --out workshop-run
python3 -B tools/figma_workspace.py prepare --workspace WORKSPACE --key workshop-review \
  --title "Workshop review" --project "Workshop" --kind review -- \
  --manifest workshop-run/review/directions.json
python3 -B tools/figma_control.py run --workspace WORKSPACE --key workshop-review \
  --operation create --file-key FILE_KEY --page-id PAGE_ID --expected-revision REVISION --timeout 120
python3 -B tools/design_actions.py verify-native-review \
  --manifest workshop-run/review/directions.json --readback READBACK.json
python3 -B tools/design_actions.py status --manifest workshop-run/review/directions.json
```

The review starts at `NATIVE_REVIEW_PENDING`. After verification it is at `WAIT_SELECTION`, and Codex shows you the candidates. If verification fails, fix the layout and prepare the same key with a new revision.

### Use your own brief

Put the brief and the material in a project folder. Codex checks the versions, theme, components and states that the product really uses. It writes `brief.md`, `research.md`, a graph, the candidate files and `candidate-spec.json`.

```sh
python3 -B tools/design_actions.py draft --project . \
  --brief brief.md --research research.md --from-existing candidate-spec.json \
  --review-destination figma --out reviews/r1
python3 -B tools/design_actions.py review \
  --manifest reviews/r1/directions.json --judgement agent-review.json
```

- One text report can be the `--research` file. For several sources, collect the main observations and their URLs, commits or file positions in one document.
- The specification separates Figma components that were made to match a code library from components of a linked Figma library.
- To compare in the browser only, use `--review-destination local`, and keep your own words about it in the brief, such as `Local HTML only`. The command refuses `local` if the brief asks for Figma or names no other place. That path needs no Figma registration.
- Work that goes to production also needs the design skills and evidence in the [design review contract](../skills/draftmaru/references/design-review.md).

Prepare the review task again with `reviews/r1/directions.json` and run it as in the example.

<a id="draft-quality"></a>

### Check the quality of drafts

`design_quality.py` checks the drafts that you compare before production.

```sh
python3 -B tools/design_quality.py --layout native-layout.json --expert --aesthetic
```

- The composition rules follow the `surface_kind` of the layout, candidate or state. A product, form or table screen does not need a large hero. Without `surface_kind` the tool infers the kind from the layers and falls back to `marketing`.
- Placeholder text is reported as `placeholder-copy` in the default check.
- `--aesthetic` adds the warnings `weak-type-hierarchy`, `text-overcrowding`, `ai-slop-pattern`, `whitespace-imbalance` and `weak-cta-hierarchy`, each with a suggested fix in `remediations`.
- New reviews use `draftmaru-artifact-critique-v3` and give a reason for each warning of `--expert --aesthetic`. A new v2 review is refused. Drafts that already recorded a v2 review stay valid.

[Criteria for each kind of screen](../skills/draftmaru/references/visual-quality.md)

### Choose in the conversation

Codex can compare reading order, the place of the main action, error recovery and mobile access, and can recommend a candidate. You choose the direction in the Codex conversation. Codex finds your answer in the local conversation record and runs `design_actions.py select` and `validate-selection`. Do not attach that record to GitHub, because it can contain other conversations. If a candidate or the review changes, compare and choose again. [Selection commands and record](../skills/draftmaru/references/direction-selection.md)

<a id="review-status"></a>

### Find where to resume a review

```sh
python3 -B tools/design_actions.py status --manifest REVIEW/directions.json
python3 -B tools/design_actions.py status --manifest REVIEW/directions.json \
  --selection REVIEW/selection.json --readback READBACK.json --format html > review-status.html
```

`review.next_action` is the next step of this review. `next_events` lists every transition in the graph, including some that you cannot run now. Without `--selection`, the command does not open conversation or selection records. If the verified readback is outside the review folder, name it with `--readback`.

- `selection-mismatch`: check the `selection.json` of that review. If you changed the draft, confirm it in a new review and keep the old record.
- Outdated readback: read the same file and page again first.

The report does not give permission to build an app.

### Ask for the design and the app together

Codex first makes the shared components and the design system. You then review the drafts for each state, the screen plan, the annotations and a prototype that you can go back through. App work starts only after you see the real result and confirm the design, for example with "The design is final". "Continue" or a question about progress is not a confirmation. If you change colors or the flow, you review the draft again. A request for a design alone never starts app work. [Review steps](../skills/draftmaru/references/direction-selection.md)

<a id="production"></a>

## Produce the chosen design

Production is a separate task after your choice. There are two ways:

- [Keep the drawn draft](#selected-rich-production): a draft with artwork goes to a **PRODUCTION** page with its images, text, fonts, layout and behavior.
- [Import `design.json`](#design-json-import): a structured design becomes screens and components.

<a id="selected-rich-production"></a>

### Keep the images and layout of the chosen draft

Codex fixes one direction, linked to your real choice. The review files and readbacks are not overwritten.

| Input | What is checked |
|---|---|
| `--selection` | The selection record from the real conversation. Its paths, hashes, candidate and your original words match the current review. |
| `--layout` | `draftmaru-authored-native-production-v1` with `scope: selected-production` and one candidate. `sourceSelection` keeps the selection path and hash, the candidate ID and hash, and the hash of the reviewed layout. |
| `--product-graph` | The nodes, links, behavior and prototype of the chosen product stay the same. Only allowed base values and sync declarations change. |
| `--change-request` | `draftmaru-selected-production-change-v1`. It pins the selection, both layouts, the graph, your request (`directive`) and each change as `path`, `before`, `after` and `category`. |

The categories are `contrast` and `sync`, and only for changes that you asked for. `sync` does not allow a new layout. If a contrast fix adds a surface, it lists the `text_ids` that it covers and its area. If a reference image is replaced, `reference_changes` pins the old and the new file.

```sh
python3 -B tools/figma_workspace.py prepare --workspace WORKSPACE --key selected-production \
  --title "Selected production" --project "My project" --kind review -- \
  --selection review/selection.json --layout production/native-layout.json \
  --product-graph production/graph.json --change-request production/change-request.json \
  --file-key FILE_KEY
python3 -B tools/figma_control.py run --workspace WORKSPACE --key selected-production \
  --operation create --file-key FILE_KEY --page-id PAGE_ID --expected-revision REVISION --timeout 120
python3 -B tools/figma_draft.py verify-production \
  --packet ARTIFACTS/packet.json --readback READBACK.json
```

`PAGE_ID` is the page that is open when you run the task. The ID of the new PRODUCTION page is in the readback. `ARTIFACTS` is the `artifacts` path that `prepare` returned. `verify-production` compares the source pins, screens, annotations, components, variables, links and return paths. `verify-native-review` does not check production. A successful run is not a new choice or approval.

<a id="contrast-evidence"></a>

### Check text contrast over images and gradients

`contrast-unknown` means that the contrast **cannot be determined**. It does not mean that the contrast is low.

The check uses the original images, pinned by path and SHA-256, the supported horizontal and vertical gradients, and the layers above them. It reports the lowest contrast over every background pixel under the text box. A screenshot does not replace the original image. When a hash differs, or a transform, effect or paint is not supported, the result keeps the reason and `min_ratio: null`.

Do not add an opaque panel only to remove the warning. Keep the artwork, and base a change on a real measurement.

A transparent button uses `control_styles.fill: null`. It then has no fill and no color variable, and its label is checked against the real background. A missing `fill` does not mean transparent. Do not declare `backgroundColor` in the graph for such a button, because that property takes opaque colors only.

<a id="design-json-import"></a>

### Import a structured `design.json`

```sh
python3 -B tools/design_bundle.py --design production/design.json \
  --graph selected/graph.json --selection reviews/r1/selection.json \
  --id-from WORKSPACE/manifest.json --out production/bundle
```

If the project needs generated images, fix the layout first. Then add `--batch BATCH.json --asset-receipts RECEIPTS.json` to connect the real results. Do not register the manifest inside the bundle in Figma.

1. Review `production/bundle/preview/resolved.json` and pass its SHA-256.

   ```sh
   python3 -B tools/figma_workspace.py prepare --workspace WORKSPACE --key invite-production \
     --title "Invite production" --project "Invite" --kind import -- \
     --input production/bundle/preview/resolved.json --reviewed-sha256 REVIEWED_SHA256 \
     --selection reviews/r1/selection.json --product-graph selected/graph.json
   ```

2. Import and read back. If the same source was imported before, its page is used again and your edits stay. Add `--fresh` for a separate copy.

   ```sh
   python3 -B tools/figma_control.py run --workspace WORKSPACE --key invite-production \
     --operation import --file-key FILE_KEY --page-id PAGE_ID --expected-revision REVISION --timeout 120
   python3 -B tools/figma_control.py run --workspace WORKSPACE --key invite-production \
     --operation read --file-key FILE_KEY --page-id PAGE_ID --expected-revision REVISION --timeout 120
   ```

3. Look at the result. The text of a repeated component is an instance property, so each screen can have its own.

4. Compare the readback with the source. `IMPORT_ARTIFACTS` is the `artifacts` path that `prepare` returned.

   ```sh
   python3 -B tools/figma_bridge.py --inspect-readback READBACK.json \
     --input production/bundle/preview/resolved.json \
     --expected IMPORT_ARTIFACTS/expected-native-handoff.json --require-match
   python3 -B tools/native_handoff.py --readback READBACK.json \
     --contract IMPORT_ARTIFACTS/expected-native-handoff.json --out production/native-handoff
   ```

An import can carry:

- 1 to 16 variable modes. On a Starter plan it falls back to one mode.
- Component properties of type `TEXT`, `BOOLEAN` and `INSTANCE_SWAP`, and exposed nested instances (`exposed_instances`).
- Local text, effect and grid styles. Existing styles are used again.

The first check must return exit code `0` and `matches_supplied_source: true`. The second must write `passed: true` in `report.json`. `screen-spec.md` lists the real screens, controls, states and tokens.

To check the whole project, connect the app, states and tests in `bindings.json`. Then run `check_project.py --init --brief BRIEF --graph GRAPH --bindings BINDINGS --out NEW_DIR`. `summary.json` reports freshness, native handoff and design review separately.

### Icon buttons with text at both ends

`control_styles` accepts `justifyContent: "space-between"` for a button with an icon. The default is `center`. The check compares the order of icon and label, both paddings, the smallest gap and the end positions. A button without an icon is refused. The main component gets the measured fixed `maxWidth`, because a HUG width in Figma does not keep the smallest gap.

Candidates can share one HTML structure, but their desktop and mobile previews must differ in layout. A change of color or name alone is not a new direction.

<a id="compare-screens"></a>

## Compare screens

Use these checks after you [bring a web page into Figma](#web-capture) or change it there. They read local files and never change Figma or approve anything.

<a id="inspect-flow"></a>

### Check each screen and its links

You need the graph that was used for the import and the `readback` file of a `read` run. Make the plan with `--readback-scope screens`, so that each node is linked to its screen. The result of `apply` and the printed summary do not work here.

```sh
python3 -B tools/design_actions.py inspect-flow --graph GRAPH.json --readback READBACK.json --require-text-geometry
python3 -B tools/design_actions.py inspect-flow --graph GRAPH.json --readback READBACK.json \
  --format html --include-previews > screen-map.html
```

- `--require-text-geometry` includes `--strict`. It returns exit code `1` if a screen with text has no link to the source element or no measured position. Older captures without that link can pass the structure check, but not this one.
- `--strict` prints the report and returns `1` when something differs or evidence is missing. Input that cannot be verified is an error.
- A line fails if it sticks out of its parent 0.5 px more than in the source, or if it is more than 4 px from its expected alignment.
- `text_overlap` means that two normal text boxes in one parent overlap by more than 0.5 px on both axes, and were apart in the source. The HTML report lists up to 50 pairs per screen under "텍스트 위치 확인 사항" (text position findings). It gives a count for the rest.
- Screens and links are checked separately. If you moved a number by hand, the screen shows as changed while its button link still passes. Keep your edits, and fix missing links and dead ends first.
- `--include-previews` puts the verified browser captures into the report. You can click through the captured click areas. They do not show the current Figma screens or animations.
- The JSON report has no previews, file key or raw node IDs. It does have screen titles and text, so read it before you share it.

Check at 100% zoom whether letters really touch, and whether another frame or a shared component covers them. Then adjust the spacing, read again and [compare before and after](#compare-flow).

<a id="generation-text-layout"></a>

### Check generated text placement

A browser and Figma can measure the same text differently. Text can then overlap its neighbor or leave its parent. When Draftmaru creates the layers, it corrects the positions. It reports what it cannot solve.

#### Why positions change

Draftmaru moves text when the box in Figma is wider or taller than the box in the browser. These differences were measured:

| Cause | Difference |
|---|---|
| A web font that is not installed is replaced | 3 to 4.4 px wider |
| Negative `word-spacing` is not carried over | 9 to 12.6 px wider |
| `font-feature-settings: "palt"` is not carried over | 10 to 29 px wider |
| Native line box compared with the captured glyph box | 4 to 5.5 px taller on average |

#### What changes and what does not

- Only `x` and `y` of a text layer change, inside the same parent. There is one exception. When a captured paragraph shows a real space at a line break, its lines can be broken again at spaces. The receipt then says `reflowed: true`.
- Draftmaru does not delete characters, shrink type, add an ellipsis, clip or hide text. It keeps the source graph, overlaps that were already in the source, and frames that a designer has edited.

#### The three cases

Draftmaru keeps the text, size and source. It stays inside the parent, including what already stuck out in the source, and does not cross non-text layers. Inside those limits it removes new overlaps, even if it must move text more than 4 px. If there is no room, it takes the smallest overlap.

| Situation | Result | `inspect-flow` | Receipt |
| --- | --- | --- | --- |
| There is room within 4 px of the expected position | Text is placed without new overlap or overflow | Passes (`current`) | `layout_drifts` without `reason` if the width differs by more than 1 px. Otherwise `layout_adjustments` if it moved more than 0.01 px |
| 4 px is not enough, but there is room inside the limits | Text moves further and the overlap is gone | Fails (`text_misaligned`) | `layout_drifts` with a `reason` |
| There is no room inside the limits | Text stays inside with the smallest overlap | Fails (`text_overlap`, sometimes also `text_misaligned` or `text_overflow`) | `layout_drifts` with a `reason` |

#### Read the receipt

The result of `apply` has two lists for each screen.

- `layout_drifts` holds text whose width differs by more than 1 px, that has a `reason`, or that was `reflowed`. Text in shared components and text overrides of instances appear only when the width differs by more than 1 px. They have `element_id`, `observed_width`, `native_width` and `drift`.
- `layout_adjustments` holds other text that moved more than 0.01 px. It has `element_id`, `offset_x` and `offset_y`.

| Field | Meaning |
| --- | --- |
| `element_id` | ID of the source text element in the graph. |
| `offset_x` | Horizontal move in px: final `node.x` minus the start of the source box in its parent (`box.x - parent.box.x`). Centered or right-aligned text that grows to the left has a negative value. |
| `offset_y` | Vertical move in px: final `node.y` minus `box.y - parent.box.y`. A single line keeps the vertical center of the source glyph box, so a taller line box usually gives a negative value. |
| `observed_width` | Width of the captured text box in px. For a shared component, `labelBox.width`. |
| `native_width` | Width of the text layer in Figma with its font, in px. |
| `drift` | `native_width - observed_width`. Positive means wider in Figma. |
| `reason` | Why a limit was not met or the text moved more than the tolerance. Present only then. |
| `reflowed` | `true` only when lines were safely broken again at spaces. |

This row comes from `web_design.screens[].layout_drifts` in the `readback` file. The element ID is an example.

```json
{
  "element_id": "el-56-0-t1",
  "offset_x": 6.01,
  "offset_y": -3.5,
  "reason": "Native text cannot fit inside its bounds without losing alignment.",
  "observed_width": 83.44,
  "native_width": 105,
  "drift": 21.56
}
```

The text became 21.56 px wider and moved 6.01 px right and 3.5 px up. It left the 4 px tolerance to avoid its neighbor, so `inspect-flow --require-text-geometry` reports `text_misaligned`.

#### Values of `reason`

| `reason` | Meaning | What to do |
| --- | --- | --- |
| `Native text is wider than the space between adjacent elements.` | The text is wider than the space between the parent edges or non-text neighbors. | Widen the column or spacing on the web page, or use a font that Figma has, and capture again. Or change the width or line breaks in Figma. |
| `Native text is taller than the available vertical space.` | The line is taller than the space in the parent. | Increase the row height or vertical spacing on the web page. Or change the frame height or line height in Figma. |
| `Native text overlaps an adjacent text layer within the available space.` | There was not enough room, and some overlap stays. | Find the two element numbers in the HTML report. Widen the column or gap, or change the line breaks. |
| `Native text cannot fit inside its bounds without losing alignment.` | The text moved more than 4 px to avoid overlap or overflow. | Change the column gap or font settings on the web page, or set the position in Figma. |
| `Native text moved to avoid overlapping an adjacent text layer.` | The text moved with its group to remove an overlap. The move can be under 4 px. | Check the neighbors in the same row in the receipt and in Figma. |
| `Native text leaves insufficient space on one side.` | The text grew, and one side has less space than the minimum. The minimum is the smallest of the two source margins and half the font size. | Check both sides at 100% zoom. Change the column width or font settings if needed. |
| `The captured text boundary or style does not allow safe reflow.` | The boundary, background, style or spaces of the paragraph do not allow new line breaks. | Widen the text on the web page or capture again. Or break the lines in Figma. |
| `Captured lines cannot keep their insets at the native text width.` | New line breaks did not fit inside the source margins, so the original lines were restored. | Widen the paragraph on the web page. Or change the box width and line breaks in Figma. |

#### Run the check

Make `PLAN.json` with `--readback-scope screens`. Then run:

```sh
# 1. Apply, then open the readback file that the output names
python3 -B tools/figma_control.py run --workspace WORKSPACE --key KEY --operation apply \
  --file-key FILE_KEY --page-id PAGE_ID --expected-revision REVISION --timeout 120

# 2. Read the result. Its readback file is READBACK.json below
python3 -B tools/figma_control.py run --workspace WORKSPACE --key KEY --operation read \
  --file-key FILE_KEY --page-id PAGE_ID --expected-revision REVISION --timeout 120

# 3. Check the text strictly
python3 -B tools/design_actions.py inspect-flow --graph GRAPH.json \
  --readback READBACK.json --require-text-geometry

# 4. Make a report to look at
python3 -B tools/design_actions.py inspect-flow --graph GRAPH.json \
  --readback READBACK.json --format html --include-previews > screen-map.html
```

1. In the `apply` file, look at `layout_drifts` with a `reason` and at `layout_adjustments` for each `screen_id` and `frame_id`.
2. In step 3, exit code `0` means that every screen passes (`current`). Exit code `1` lists `text_misaligned`, `text_overlap` or `text_overflow` with the source element numbers.
3. In the HTML report, open "텍스트 위치 확인 사항" on a screen to see the overlap and the expected and real positions.

#### Fix a failure

| Failure | Cause | Fix |
| --- | --- | --- |
| `text_misaligned` | The text moved more than 4 px from its expected position. | Widen the column or gap on the web page, or use an installed font. Remove font settings that Figma does not carry over (`"palt"`, negative `word-spacing`). Then capture and create again. Or set the position in Figma and run `read` again. |
| `text_overlap` | Two texts in one parent still overlap by more than 0.5 px on both axes. | Widen the column, line height or gap on the web page and import again. Or change the position or line breaks in Figma and run `read` again. |
| `text_overflow` | The text sticks out of its parent by more than 0.5 px beyond the source. | Change the container or font on the web page and import again. Or change the frame size or padding in Figma and run `read` again. |

After an edit in Figma, [compare](#compare-flow) with a new `read`. If you apply the same graph again, frames that you edited by hand are kept.

#### Limits

- When text moves past the tolerance, the move is shared between the two texts. The first text of a left-aligned row can also move into the left margin, for example from 13 px to 4.4 px. The check then fails with `text_misaligned`, and the receipt has a `reason`.
- `text_overlap` compares only normal text (`kind: "text"`) in the same parent. It does not check text in different parents, shared components (`kind: "component"`) against other text, or whether the letter shapes touch. Look at those at 100% zoom. Text inside a shared component is still checked for `text_overflow` and `text_misaligned`.

<a id="compare-flow"></a>

### Compare before and after an edit

Run `read` before and after you edit a screen, and keep both files. Both must come from the same graph, plan, file and page, with screen scope. The baseline must be older.

```sh
python3 -B tools/design_actions.py inspect-flow --graph GRAPH.json \
  --baseline BEFORE.json --readback AFTER.json \
  --include-previews --format html > comparison.html
```

- The top of the report links to the changed screens ("변경 화면 바로가기"). It counts screens with new, remaining and solved problems. One screen can be in several groups. Problems of the whole flow are listed apart.
- Size, font size, fill types and effect types are compared for the same layer. Positions are compared only when both reads have them in the same parent. `geometry` and `unavailable_fields` tell you what was not measured. "No difference" and "not measured" are different results.
- If more than 50 layers differ on a screen, the report gives the number that it left out. Raw Figma layer names and text are not in the report.
- `--change-notes NOTES.json` adds your notes about manual moves. It needs the real `graph_sha256`, `initial_read_sha256` and `final_read_sha256`. `after_import` lists the `screen`, `element` and `delta_x` of each move. Notes are not measurements and do not change the result.
- `--strict` judges the current state only.

<a id="alignment-audit"></a>

### Check alignment

> Show me whether the header and the rows of the booking screen start at the same line.

Codex first settles which elements must line up, on which edge or center, and in which state and width.

| Screen | Data | Result |
|---|---|---|
| Draftmaru panel | Release build with two fixed example layers | Images with guide lines for each width, and what is outside the tolerance |
| Local web page | Rendered CSS boxes | Anchor and target of each rule, distance, deviation, horizontal overflow |
| Open Figma Design file | Absolute bounding boxes read by a task of that page | Coordinates and deviation of each node, what was not measured, hash of the read receipt |

```sh
python3 -B tools/relay_alignment.py --out .draftmaru/alignment-viewer
node tools/alignment_audit.mjs --url http://127.0.0.1:8893/ \
  --rules specs/alignment-audit/owned-workspace.rules.json \
  --widths 390,1280 --height 840 --out .draftmaru/alignment-web
```

In a rule, `anchor` names one element and `targets` names the elements to compare. A selector that matches several rows measures each visible row. `readySelector` waits for the state. Start from the [example rules](../specs/alignment-audit/owned-workspace.rules.json).

`delta` is the target position minus the anchor position. If a gap of 8 px is intended, set `expectedOffset` to 8. A measured 10 px then has a `deviation` of +2 px. `tolerance` sets what is allowed. Exit code `0` is a pass, `1` is a measured deviation, and `2` is an error or something that was not verified.

**Compare the ink of letters and SVG.** Put `"measurement": "paint"` at the top of the rules file. The tool captures the element visible, hidden and restored, and measures the pixels that change. It works for simple text and SVG on a web page. HTML with a background or border, empty or clipped elements, moving elements and elements off the screen stay unverified. `rect` and `boxRect` are the CSS box, and `paintedRect` is the ink. In this mode the deviation uses `paintedRect`. The tool does not judge visual balance (`perceivedBalance: not-assessed`).

**Compare two Figma layers.** Use a `discover` task of the open page. Your selection does not change.

```sh
python3 -B tools/figma_control.py run --workspace WORKSPACE --key KEY --expected-revision REVISION \
  --file-key FILE_KEY --page-id PAGE_ID --operation selection-info \
  --geometry-node-id ANCHOR_ID --geometry-node-id TARGET_ID
python3 -B tools/figma_alignment.py check --receipt READBACK.json --file-key FILE_KEY \
  --page-id PAGE_ID --anchor-id ANCHOR_ID --target-id TARGET_ID \
  --axis x --anchor-edge start --target-edge start --tolerance 0.5
```

Use `--expected-offset` for a gap. For rotated layers, shadows and letter outlines, look at the image too.

**Compare before and after a fix.** Codex fixes the CSS container or the graph that owns the value and measures again with the same rules. The browser, rules, address and widths must match. If only the temporary port differs, check that it is the same screen and add `--same-screen`.

```sh
python3 -B tools/alignment_compare.py --before BEFORE/report.json --after AFTER/report.json \
  --same-screen --out alignment-review.html
```

[Requirements](../specs/alignment-audit/spec.md)

<a id="web-capture"></a>

## Capture web pages

Draftmaru measures a page in a browser and creates editable text and shapes in Figma Design.

- The capture tools need Chrome or Chromium, Node and Python on `PATH`. If the browser is somewhere else, pass `--chrome /path/to/chrome`, or set `CHROME_BIN` for `import_page.py`.
- They start a temporary headless browser profile, not the browser that you are signed in to. The page must open without a sign-in.
- They need no browser extension.

<a id="import-page"></a>

### Import a page

```sh
python3 -B tools/import_page.py https://example.com
```

Or ask in the chat: `$draftmaru Put https://example.com into the open file`. The address can be http, https, `localhost` or a local HTML file. Draftmaru must be open in one Figma file.

1. The first run reads the page and then stops with `action-required`. In Figma, close the Draftmaru window with its X and open it again: **Plugins → Development → Draftmaru**. Figma loads new content only at that moment.
2. Run the `next_command` of the result. Within about a minute the page appears as a new frame to the right of everything on the open page.

The result names the frame and two pictures to compare, `png` from Figma and `browser_png`. It also lists:

- `not_imported`: what is missing or looks different, with the largest area first. This includes the hidden part of a scrolling list or row, and text that the page keeps invisible.
- `shown_as_pictures`: places that have no editable form, such as an embedded page, a protected canvas or a chart that is too complex. They show a picture of the browser.

Options:

- `--width 390` sets the width of the browser window. `--viewport` takes only the first screen.
- `--file-key` and `--page-id` choose the file and page when Draftmaru is open in several.
- `--out` sets the folder for the results. Without it, they are in `import-page-out/`.
- `--dry-run` reads the page and stops before Figma. The next run within one hour uses the same reading.

Good to know:

- One import holds 5,000 layers and 8 MB of pictures, and a frame is at most 32,768 px high. A longer page arrives from the top down to that limit, and larger pictures are scaled down. The result says both.
- The command opens the page in its own browser. It does not sign in, does not accept a cookie banner, and does not get around a bot check. If the site shows a check or a sign-in instead of the page, the command stops and says so. A cookie banner or another open box becomes part of the frame, and the page behind it arrives to its end.
- The command scrolls through the page once. Sections that fade in while you scroll arrive as they look on the screen.
- A picture or style sheet that does not come does not stop the import. The result says so.
- A second import of the same page makes a new frame. The old one stays.
- In a sandbox, which Codex uses by default, the browser and the local server do not work. The chat asks you to allow the command outside of it.

Exit code 0 means done, 1 a problem with the page or the input, and 2 that Figma does not have the page yet.

[Requirements](../specs/editable-web/graph.json)

### Import several screens or your own capture

Use this when one frame per page is not enough: several breakpoints or signed-in states in one graph, or shared buttons. Make a graph with the [web page capture guide](web-design-capture.md). Then make a plan and run it as a `native-edit` task.

```sh
python3 -B tools/native_edit.py web-design --graph GRAPH.json --file-key FILE_KEY \
  --page-id PAGE_ID --readback-scope screens --out PLAN.json
```

- `--screen WEB-ID` imports one screen. Repeat it for more. `--preview-width 420` puts small PNG previews in the private receipt.
- The whole document is captured by default. Choose the viewport in the capture to get only the first screen.
- The screens become new frames to the right of the existing content. If you apply the same graph again, a frame is used again only when it still equals the source. If a frame was edited, the task stops and keeps it. You may move a frame: its place on the page does not count. A frame that 4.4.6 or an older version imported still counts as edited after a move.
- To share one button between screens, capture those screens into one graph. [Shared buttons and text placement](web-design-capture.md)
- Supported CSS effects: `box-shadow`, inset shadow, `filter: blur(px)`, `drop-shadow(...)`, and linear alpha masks of 90 and 180 degrees. Other filters, masks, SVG paint servers and clip references are listed as limits.
- Images must be local files next to the graph with a matching SHA-256 and file signature. Nothing is downloaded. If an image is missing or on another origin, use an [offline asset map](html-asset-map.md).

After the import, [check the text placement](#generation-text-layout). Pink boxes named `Not imported: …` mark what could not come over. [See what to do with them](web-design-capture.md#not-imported).

<a id="web-carousel-quickstart"></a>

### Capture a mobile carousel

This example reads four cards at 390 × 844 from a local page at `http://127.0.0.1:8874/`. The page uses the ID `features` twice, so `--first-card` picks the list whose first card has that title.

```sh
node tools/web_carousel_capture.mjs \
  --url http://127.0.0.1:8874/ --rail '#features ul' \
  --first-card 'Team Status Overview' --id team-status-mobile --out team-status-390 \
  --interval-ms 5000 --width 390 --height 844
python3 -B tools/native_edit.py web-design \
  --graph team-status-390/carousel-graph.json --file-key FILE_KEY \
  --page-id PAGE_ID --readback-scope screens --out carousel-plan.json
python3 -B tools/figma_workspace.py prepare --workspace WORKSPACE --key team-status \
  --title "Team status carousel" --project "PlanHub" --kind native-edit -- --plan carousel-plan.json
python3 -B tools/figma_workspace.py list --workspace WORKSPACE
```

- The list needs 2 to 16 direct child cards with readable labels. `--interval-ms` is the autoplay interval that you measured. Omit `--first-card` if the selector matches one scrollable list.
- Give each graph that you import separately its own `--id`.
- The output has a PNG for each state, the measured `WEB-saas-feature-N.json` screens, `observations.json`, transition receipts, `media.json`, pinned assets and `carousel-graph.json`. Look at the PNG files and `media.json` before you make the plan.

Reopen **Draftmaru** if the panel asks for it. Run `apply` and then `read`, as in [Run prepared tasks](#run-work). The readback checks the frames and the transition settings, but not playback. Click through the prototype in Figma **Present** yourself.

<a id="web-tabs-quickstart"></a>

### Capture tabs

This example opens a page at 1440 × 900 and clicks two tabs in order to record A→B→A. The direct children of `--tabs` are the tab buttons. The visible text of `--panel` identifies the state.

```sh
node tools/web_tabs_capture.mjs \
  --url http://127.0.0.1:8873/ --tabs .feature-btn-container --panel 'div.font-mono' \
  --click 'Parallel Worker Handshake' --click 'Single Queue Pipeline' \
  --id devtool-tabs-1440 --frame-key devtool-examples --out devtool-tabs-1440
python3 -B tools/native_edit.py web-design \
  --graph devtool-tabs-1440/tabs-graph.json --file-key FILE_KEY \
  --page-id PAGE_ID --readback-scope screens --out tabs-plan.json
```

The capture stops if a click does not change the panel, if a tab is covered, or if a click scrolls the page. In Figma, a transparent `Click · destination` frame lies over each clicked tab and opens the next screen at once. The tab layers stay editable. Pairs of tabs that were not clicked get no link. Prepare, apply, read and play as for the carousel. [Input format](web-tabs-input.md)

<a id="web-disclosure-quickstart"></a>

### Capture an FAQ accordion

This works for an accordion that opens one item at a time (`single-collapsible`). The example makes seven clicks on two questions. It records three states and six transitions (`open`, `close`, `switch`).

```sh
node tools/web_disclosure_capture.mjs \
  --url http://127.0.0.1:8874/ --accordion '[data-slot="accordion"]' \
  --click 'What is PlanHub?' --click 'What is PlanHub?' \
  --click 'What is PlanHub?' --click 'How do I create my first workspace?' \
  --click 'How do I create my first workspace?' --click 'How do I create my first workspace?' \
  --click 'What is PlanHub?' \
  --id saas-faq-1440 --frame-key faq --out saas-faq-1440
python3 -B tools/native_edit.py web-design \
  --graph saas-faq-1440/disclosure-graph.json --file-key FILE_KEY \
  --page-id PAGE_ID --readback-scope screens --out faq-plan.json
```

- If the page uses other markup, set `--item`, `--trigger` and `--content`. You can pass up to 32 clicks.
- The tool checks `aria-expanded` and `data-state`, that at most one item is open, that closed answers are hidden, the size of the trigger, and that a click does not scroll the page.
- Every state must be reachable from the start through recorded clicks. Separate loops are refused.
- In Figma, transparent `Open ·`, `Close ·` and `Switch ·` areas lie over the triggers. The questions, answers and arrow icons stay editable.

Prepare, apply, read and play as for the carousel. [Input format](web-disclosure-input.md) · [Acceptance record](../specs/interactive-web/disclosure.md)

<a id="browser-access"></a>

### Allow the browser for Draftmaru

Draftmaru uses its own isolated browser for captures and previews. You agree once. After that it opens `localhost`, `127.0.0.1` and external pages without a question for each address. Other browsers keep their rules. Run this in your project folder:

```sh
python3 -B tools/browser_access.py --config .draftmaru/playwright-mcp.json --auto-allow
```

Connect the file to the `draftmaru_browser` MCP server and check that it works. The file alone does not connect a browser. [Setup for each tool](../skills/draftmaru/references/browser-access.md)

<a id="graph-sync"></a>

## Sync Figma, graph and web

The canonical graph holds the design values of your components. You can send them to Figma and the website, and bring Figma edits back. This works for supported tokens, component properties and declared connections. It does not redesign artwork or whole pages. The [graph guide](../examples/graph-ssot/README.md) has every command.

1. Read the page with a `discover` task and check the page range and values.
2. Prepare a `sync` task with `--adopt`, or with `--pairing` if you already have one. Review the changes and the affected main components and instances in Codex.
3. After you approve in the conversation, Codex runs `apply` and then `read`.
4. Measure the website and run `graph_sync.py pair` to compare Figma, graph and web. A success message from Figma does not prove that the website matches.

- If you edited Figma directly, import the edit into the graph first. Then make the web files again and measure them.
- An import of a full read must match the marker of the current pairing. If the marker is missing, old or in conflict, nothing is written. Read the page again. Do not edit the marker.
- Aliases and values that share a consumer are applied together or not at all. A partial apply keeps the values and markers that you did not select. A full pairing needs a new full read.
- If there is a conflict, read the values again and make a new plan. An uncertain write is not repeated by itself.
- If a task seems out of date, compare its revision in `list` and reopen the plugin.

<a id="token-adoption"></a>

### Connect tokens to an existing page

> Read the main button and its instances on this page. First show me a plan that connects the colors, sizes, spacing and radius for light and dark. Keep the exceptions. Then compare the real values before, after and after an undo.

If the page has no bindings yet, use `adoption` in a signed `native-edit` plan. `collection` is a name for this page. `modes.Light` and the optional `modes.Dark` hold token trees with the same names and types. Tokens can be nested. They can be opaque sRGB or six-digit colors, numbers, px sizes, and aliases such as `{color.accent}`. Tokens use dots in paths, and bindings use slashes. Each row in `bindings` needs `main`, `node`, all `instances`, `field`, `token` and the real `before` value. [Example input](../tests/platform_contract.py)

| Field in the graph and the first binding | Value in Figma | Type and target | In normal `native-edit` |
|---|---|---|---|
| `backgroundColor` | `fills[0].color` | COLOR, one SOLID fill of the main component or a child FRAME or RECTANGLE | Yes |
| `color` | `fills[0].color` | COLOR, TEXT in the main component | Yes |
| `borderRadius` | `cornerRadius` and all four corners | FLOAT, equal corners of the main component, FRAME or RECTANGLE | Yes |
| `width`, `height` | same name | FLOAT, FIXED size | No |
| `gap` | `itemSpacing` | FLOAT, Auto Layout | No |
| `paddingLeft`, `paddingRight`, `paddingTop`, `paddingBottom` | same name | FLOAT, Auto Layout | Left and right only |

- Instances are not edited directly. Mixed colors, linked paint styles and targets that are not allowed stop the task.
- Do not create it again under a new name. If you apply the same first plan again, it checks the existing IDs and bindings.
- To change an existing value, use `variableedit`. To change the mode of a frame, use `theme` with `frame`, `collection_id`, `before` and `after`. A mode ID is not the same as `null`, which means inherited.
- If Figma refuses the second mode, read the page again and look for a collection or variables that this task left. Use a file that allows two modes. Or prepare a new plan with one mode if that is enough. A changed and restored value in one mode does not test a theme switch.

<a id="multi-screen-web-proof"></a>

### Measure components on different screens

Some components exist only on one screen or at one width. Measure each in its real state, then combine the files.

```sh
python3 -B tools/graph_sync.py probe --graph graph.json --component desktopSubmit --out submit-probe.js
python3 -B tools/graph_sync.py probe --graph graph.json --component desktopReturn --out return-probe.js
# Run each probe in the browser on its screen and save the result as JSON
python3 -B tools/graph_sync.py combine-web --graph graph.json \
  --proof ACTUAL_SUBMIT.json --proof ACTUAL_RETURN.json --out web-proof.json
```

- Component IDs must match the graph. Pass a `--proof` for every component that the graph declares, mobile ones included.
- `combine-web` checks the graph hash, selectors, values, times, addresses and viewports. Missing or conflicting measurements fail. Expected values never fill a gap.
- Pass the combined file to `pair --web-proof`. Do not move or edit the source files, because `pair` checks them again.
- Save JSON objects. JSON that the browser wrapped once in a string also works. A printed JavaScript object does not.
- Measure fractional pixels with a new probe. It reads the exact number instead of the rounded CSS text. A value passes only if it equals the source or its float32 form.

<a id="live-change-sync"></a>

### Follow changes in the open page

> Watch the open Figma Design page. Tell me the details of each change and preview the graph update, but do not apply anything.

Keep `serve` running and **Draftmaru** open on the page. Then start the watcher in a second terminal.

```sh
python3 -B tools/figma_follow.py \
  --workspace WORKSPACE --file-key FILE_KEY --page-id PAGE_ID \
  --state-dir STATE_DIR \
  --inspect-task DISCOVER_KEY --inspect-revision DISCOVER_REVISION \
  --read-task SYNC_KEY --revision SYNC_REVISION \
  --graph GRAPH.json --pairing PAIRING.json --web-module WEB_MODULE
python3 -B tools/figma_follow.py latest --state-dir STATE_DIR --node-id NODE_ID
python3 -B tools/figma_follow.py status --state-dir STATE_DIR
python3 -B tools/figma_follow.py stop --state-dir STATE_DIR
```

- `--state-dir` is a new private folder for each subscription. Use the same folder to continue after a restart.
- The watcher prints `watching`, `offline` or `listener-unavailable`. After `stop`, wait until `status` changes from `stop-requested` to `stopped`.
- `--inspect-task` reads the changed nodes again. `observed_limit` and `omitted_node_count` show what was left out. Add `--include-text` only if text may be saved in the private readback.
- `--read-task` compares the whole current state with the graph. It is not the value just before the edit.
- `latest.json` keeps at most 256 nodes. A gap in the events clears it. If a node has no value, read it again with a `discover` task.
- Figma does not say who made a change.
- Grid styles, gaps of two-dimensional grids and CSS suggestions (`css_diff_proposals`) are reported too. The suggestions change nothing.
- `--apply-clean` writes to the local graph and web module. Add it only if you want that. It applies a change only when the session, the event record and the base values all match. If it says `review-required`, read the current values again. The pairing is not updated.
- `--notify-current-chat` puts a message in the Codex conversation that started the watcher. The message holds a count, property names and the path of a private receipt. `queued` means that the message waits, not that Codex has read it. `--resume-chat` also asks an idle conversation to continue. In Claude Code, the watcher prints this message as one line instead. See [change notices in Claude Code](#claude-code).

The plugin sends events after about 80 ms, and the watcher waits about 350 ms to group edits. One test run recorded two opacity changes in about 0.56 seconds each. This is not a guaranteed speed. [Requirements and limits](../specs/live-change-sync/spec.md)

<a id="paired-receivers"></a>

### Older paired sync and review receivers

New work does not need these. Use them only if your project already does. State folders hold a pairing secret, so keep them out of Git, shared ZIP files and logs. Read the [token sync contract](../skills/draftmaru/references/token-sync.md) and the [bridge notes](../figma-bridge/README.md) first.

**Paired sync** (`serve_figma_sync.py`)

- Check the process, project and state folder, and stop only that server.
- If the new code refuses the plugin in the old state folder, make a new companion in a **new private folder** and keep the old one. `--prior-sync` accepts only an earlier successful apply result of a supported format.
- With an existing state of the same plugin ID, prepare `--kind import -- --input ORIGINAL_RESOLVED --reviewed-sha256 SHA --paired-state PRIVATE_STATE`. The server must run. The file, page, source hash and ID must match. After you approve, Codex runs `--operation sync`.

**Review receiver** (`/draft-readback`)

```sh
mkdir -m 700 REVIEW_PAIR
python3 -B tools/figma_workspace.py prepare --workspace WORKSPACE --key review-paired \
  --title "Review with receiver" --kind review -- \
  --manifest review/directions.json --file-key FILE_KEY \
  --pair-dir REVIEW_PAIR --receiver-port 49185
python3 -B tools/figma_draft.py serve --packet ARTIFACTS/packet.json --out received-review \
  --pair-dir REVIEW_PAIR --port 49185
```

`REVIEW_PAIR` is a folder that only you can read. Keep it if it already exists. `ARTIFACTS` is the `artifacts` path from `prepare`. Check the accepted and refused receipts. If the receiver stops, use the result files that your project already has. This path does not sync an app.

<a id="reviews"></a>

## Review designs and specifications

<a id="platform-review"></a>

### Review a product on web, iOS and Android

> Review the lodging booking flow for web, iOS and Android from one brief. First show me an editable wireframe and the shared components. Go to the next step only after I approve. Keep the existing Draftmaru registration, and use only the test app on devices. Check the environment and prepare only what this project is missing. I will handle accounts and license terms myself.

| Where | What you do | When it is done |
|---|---|---|
| Plugin menu in Figma Design | Open **Development → Draftmaru** once in the test file. | **Connection details** shows the requested file and page. |
| Plan preview in Codex | Check the brief version, target IDs and names, exceptions and old values. | The source, the wireframe and the approved scope are separate. |
| **Components** and the start frame of each platform | Go from an instance to its main component and change the date. | The real main component IDs, instances, bindings and screens were read again. |
| **Present** | Click the path yourself: change the date, one night, confirm, change the date, two nights, cancel. | The saved link, the click and the screen that you reached are recorded separately. |
| Comparison in Codex and the attached results in the panel | Check the expected and real totals and any missing devices. | The hashes match and every required step was observed. |

Use the prototype link of the existing file. Open it on a phone only if your account already has access. Draftmaru does not make the file public or change its sharing. Audio, payment, saving in a live service, Smart Animate and focus after an overlay need their own check. The setting that closes an overlay on an outside click can be read, but not written.

To test that setting in the review example, open the prototype link of the approve button in Figma Desktop and look for **Close when clicking outside**. Check the screen and the keyboard focus after it closes. If a drag area is declared, drag far enough to the left on the right side, and back on the next screen.

[Results of the 29 acceptance items](../specs/002-platform-design/acceptance.md)

### Review a graph by role

Planners check requirements and acceptance criteria, designers check screens and components, and developers check real properties and evidence. All of them use one Figma Design page. Put a review board for the selected graph nodes on an existing page. [Scope and commands](../specs/graph-review/spec.md)

To look at a graph in a browser without Figma, run `python3 -B skills/draftmaru/scripts/trace_report.py GRAPH.json --check CHECK.json --out GRAPH.html --serve`. `CHECK.json` is the output of `ssot.py check`. The viewer is in Korean.

<a id="readable-specifications"></a>

### Read specifications next to the design

Specifications come from the annotations in the graph. Draftmaru adds no condition or feature that the source does not have. The links from requirement to screen, acceptance criterion and test must be complete. If one is missing, the new handoff stays unverified.

- A short annotation is on each screen and button. **View full specification** links it to a board outside the artwork. The board shows purpose, conditions, behavior, results, exceptions and recovery, order, and what works in Figma and on the web. It shows only what the source has. Links back to the screen are checked too.
- In the graph, `summary` is the short annotation, `platform_scope` describes the differences between platforms, and `specification_locale` is `ko`, `en` or `ja`.
- A web button that does nothing in Figma can still have a specification. Set `specification_id` in `product_buttons` and keep the button ID. Such a button must have no reaction. An app with several start addresses declares them in `draft_prototype.entry_states`. [Contract](../skills/draftmaru/references/graph-contract.md#native-draft-entries-and-static-controls)
- IDs, hashes and ownership are private plugin data. That data is not a place for secrets.
- Your own annotations stay. If you edited an annotation that Draftmaru owns, or a link exists twice, it reports a conflict and does not overwrite it.

```sh
# Write the screen specifications as text files
python3 -B tools/specifications.py export --graph graph.json --out spec-export
# Plan the annotations. This writes a local file only
python3 -B tools/specifications.py plan --graph graph.json \
  --readback READBACK.json --target NODE_ID=SEMANTIC_KEY --out spec-plan.json
python3 -B tools/specifications.py verify --graph graph.json --plan spec-plan.json --readback AFTER.json
```

Run `spec-plan.json` as a `native-edit` task, then read and verify. If the graph changes, make a new plan.

Annotations support Markdown. No supported API to control the **View → Annotations** setting was found, so Draftmaru does not hide them. Your plan may limit Dev Mode. The board works in normal Design mode. Look at annotation display and link clicks in Figma yourself. [Requirements](../specs/readable-specifications/spec.md)

<a id="handoff"></a>

## Hand off to developers

<a id="traceable-handoff"></a>

### Link Design nodes to code

A developer can find the code for a screen that the designer selected. In `bindings.json`, add the graph target ID to `traceable_handoff.targets`. Give `figma` (`file_key`, `page_id`, `node_id`) and `code_node`. The graph needs an `implemented by` link from the screen, state or action to the code node. The `source` of the code node is a path in the graph folder and a top-level name, such as `app/app.js#render`. JavaScript and Python files are read, not run. [Requirements](../specs/graph-review/spec.md#traceable-project-handoff)

```json
"traceable_handoff": {"targets": {"SCREEN_ID": {
  "figma": {"file_key": "FILE_KEY", "page_id": "PAGE_ID", "node_id": "NODE_ID"},
  "code_node": "CODE_ID"
}}}
```

```sh
python3 -B tools/check_project.py --init --intent inspect \
  --brief PROJECT/brief.md --graph PROJECT/graph.json \
  --bindings PROJECT/bindings.json --out BASE
```

This returns exit code `2` with `missing-getter`, because nothing has been read yet. `MANIFEST_SHA` is `manifest_sha256` in `BASE/manifest-001.json`. Select the frame of the screen in Design, with **Draftmaru** open. Then read it with a `discover` task of that page.

```sh
python3 -B tools/figma_control.py run --workspace WORKSPACE --key KEY \
  --expected-revision REVISION --file-key FILE_KEY --page-id PAGE_ID \
  --operation selection-info --handoff-manifest-sha256 MANIFEST_SHA
python3 -B tools/check_project.py BASE/manifest-001.json \
  --handoff-workspace WORKSPACE --handoff-operation OPERATION_ID --out REPORT
```

`OPERATION_ID` is the `id` of the first command. For several pages, read each page and repeat `--handoff-operation`. `traceable-handoff.md` lists the Design link, code file, name and line for each target. `traceable-handoff.json` has the baseline and the hashes.

| Status | Meaning |
| --- | --- |
| `complete` | The code name exists, and the selection that was read with the same baseline contains the Design node. |
| `missing-binding` | The target, link, source path or code name was not found. |
| `missing-getter` | There is no signed selection read that can be checked, or the node is not in it. |
| `stale` | The baseline, code or task revision changed after the read. |

The report is true for the time of the read. It has no workspace key and no layer names. `--intent inspect` also works when a brief says that building is on hold. `design_completion` is `not-claimed`, and the report does not give permission to build an app.

### Make an offline pack for one component

After a real Figma read and a web pairing, make a folder that a developer can open without Figma.

```sh
python3 -B tools/native_handoff.py --readback FULL_READBACK.json \
  --graph-sync-graph GRAPH.json --graph-sync-pairing PAIRING.json \
  --web-module WEB_MODULE --component-key COMPONENT_KEY \
  --offline-pack --confirm-included-text --out NEW_DIR
```

Check the included text and who gets the pack before you pass `--confirm-included-text`. Open `handoff.html`. `handoff.json` has the same data for tools.

<a id="device-checks"></a>

## Check apps on devices

### Prepare only the tools you need

> Check only web and Android.

> Only tell me whether iOS is ready.

The second request changes nothing. Design and document work need no mobile SDK. Each run checks the chosen tools, SDK, device and build. It uses the device that you approved, starts it if it is off, and checks that the screen responds. If you allow setup, it can add browser settings, missing tools through the official SDK manager, and a dedicated device. It does not touch other devices or use unverified downloads.

- **Xcode.** The selected developer tools or your `DEVELOPER_DIR` are used. `DRAFTMARU_XCODE_VERSION` checks for a version. Open Xcode yourself for the license and the first start. Look at **Settings → Components** for downloads.
- **Android.** Android Studio is optional if the SDK is installed. Set `ANDROID_HOME`, `ANDROID_USER_HOME`, `ANDROID_AVD_HOME` and `ANDROID_ADB_SERVER_PORT`. If you set `DRAFTMARU_ANDROID_STUDIO` and `DRAFTMARU_ANDROID_STUDIO_VERSION` and they do not match, the check stops. If several virtual devices share a name, the AVD folder and the real path of the running device must both match.
- For a new installation, use the latest compatible stable version. The Gradle and Compose settings of the sample only reproduce the sample.

<a id="native-app-verify"></a>

### Check your own app (iOS and Android)

`native_app_verify.py` runs your app on a dedicated simulator or emulator and checks its screens. Use an iOS `.app` or bundle ID, or an Android `.apk` or package and activity. It uses `xcrun simctl`, `xcodebuild`, `adb` and `uiautomator`.

```sh
python3 -B tools/native_app_verify.py init --platform android --package com.example.app --activity .MainActivity --out APP_SPEC.json
python3 -B tools/native_app_verify.py run --spec APP_SPEC.json --large
python3 -B tools/native_app_verify.py run --spec APP_SPEC.json --large --approve APPROVAL_SHA256 --out NEW_RESULT_DIR
python3 -B tools/native_app_verify.py verify --result NEW_RESULT_DIR/result.json --spec APP_SPEC.json
python3 -B tools/native_app_verify.py report --result NEW_RESULT_DIR/result.json --spec APP_SPEC.json --out NEW_REPORT.html
```

The first `run` prints the spec, the SHA-256 of the app and the device. Check them, then pass the approval hash with `--approve`. `--large` tests large text and restores the old setting at the end.

A run has one of three results. The exit code of `run` tells them apart:

| Result | Exit code | Meaning |
| --- | --- | --- |
| `passed` | 0 | Every check that the steps asked for ran and found nothing. |
| `failed` | 1 | A check found something. |
| `unverified` | 3 | No check found anything, but at least one could not run. `unobserved` names what was missing, in which steps, and how to get it. |

Exit code 2 means that the run was refused or did not start. Every step asks for the view tree of the app. When a step does not need one, for example because it closes the app, set its check `"require_tree": false` and look at the screenshot. Reports of earlier versions stay readable, but `verify` shows an earlier `passed` without this evidence as `unverified`.

- **Android.** The steps are `launch`, `open_url`, `tap` (selector or coordinates), `input_text`, `back` and `wait`. Each step saves the view tree and a PNG. It checks expected text, resource IDs and forbidden text, and finds `offscreen`, `zero-area`, `clipped` and `overlap`. A step fails with `app-not-visible` when Android says that an app stopped or does not answer, or when the home screen is there. Only two kinds of steps can end on the home screen: `back`, and a step with `"require_tree": false` that does not open the app. When another window covers the app, such as a permission request, the result is `unverified`. A tap outside the screen is refused. A tap, typed text or `back` that changes neither the view tree nor the picture within 2 seconds makes the result `unverified`. A clock or an animation that moves in that time counts as a change.
- **iOS, `direct` mode (default).** The steps are `launch`, `open_url` and `wait`. It saves screenshots and records `tree_status: "unobserved"`. After a launch, it waits up to 8 seconds while the screen has only one color. A step fails with `app-not-visible` when the app no longer runs. Without a view tree the result is `unverified`. Look at the pictures yourself, first at those in `blank_screens`. With `"require_tree": false` in every step, `passed` means only that the app still ran and the screenshots were saved. A check of the view tree fails in this mode.
- **iOS, `xctest` mode.** To check the view tree, name an XCUITest target in `app.xctest`. The test attaches `app-<step>-screen` and `app-<step>-tree`.

[Specification](../specs/native-app-verify/spec.md)

<a id="device-design-verify"></a>

### Compare a design with several devices

Run iOS Simulators, Android Emulators and local web pages or WebViews together, and compare them with the Figma frame.

```sh
# 1. Start the local daemon. It takes a free port, so figma_control.py serve can run beside it
python3 -B tools/figma_daemon.py serve --workspace WORKSPACE

# 2. Plan the devices, check approval_sha256, then run
python3 -B tools/device_farm.py plan --manifest MATRIX.json
python3 -B tools/device_farm.py run --workspace WORKSPACE --manifest MATRIX.json --approve APPROVAL_SHA256 --out FARM_REPORT.json

# 3. Turn the prototype links into test steps for a platform
python3 -B tools/prototype_journey.py compile --input FIGMA_DOC.json --out JOURNEY.json
python3 -B tools/prototype_journey.py export-spec --journey JOURNEY.json --platform ios --target-id ios-main --device SIM_UDID --bundle-id BUNDLE_ID --port AGENT_PORT --out MATRIX.json

# 4. DEVICE_OBS.json is the step of FARM_REPORT.json that shows the screen, for example runs[0].steps[0].
#    Compare, record accepted differences, check the sign-off, make the review page
python3 -B tools/design_device_diff.py compare --workspace WORKSPACE --figma-json FIGMA_FRAME.json --device-json DEVICE_OBS.json --out DIFF.json
python3 -B tools/design_device_diff.py waive --workspace WORKSPACE --fingerprint FINGERPRINT --status platform-variance --reason REASON
python3 -B tools/design_device_diff.py verify-signoff --workspace WORKSPACE --receipt SIGNOFF.json
python3 -B tools/device_review_studio.py render --workspace WORKSPACE --report DIFF.json --out REVIEW_STUDIO.html

# 5. Preview token changes for CSS, React Native, SwiftUI, Compose and Flutter
python3 -B tools/live_token_bridge.py diff --before BEFORE_TOKENS.json --after AFTER_TOKENS.json
python3 -B tools/live_token_bridge.py emit --workspace WORKSPACE --tokens AFTER_TOKENS.json

# 6. Read or preview in Figma without reopening the plugin (figma_control.py serve must run)
python3 -B tools/figma_control.py plan-run --workspace WORKSPACE --kind fast-read --file-key FILE_KEY --page-id PAGE_ID
python3 -B tools/figma_control.py plan-run --workspace WORKSPACE --kind delta-read --file-key FILE_KEY --page-id PAGE_ID --payload-json '{"nodeIds":["1:2"]}'
python3 -B tools/figma_control.py plan-run --workspace WORKSPACE --kind token-preview --file-key FILE_KEY --page-id PAGE_ID --payload-json '{"nodeId":"1:2"}'
```

The comparison has three layers:

1. Values: color difference (CIEDE2000), font and padding.
2. Layout: position, touch targets of at least 44 pt or 48 dp, and content under the keyboard.
3. Image: similarity (SSIM) with the system bars masked, and a heat map.

`device_farm.py run` and `design_device_diff.py compare` use the same results and exit codes as [the check of your own app](#native-app-verify): 0 for `passed`, 1 for `failed`, and 3 for `unverified` when something that you asked for was not observed. They print what was missing and how to get it. `device_farm.py run` also exits with 0 when it only asks for the approval; add `--require-executed` to get 2 then. `verify-signoff` exits with 1 when the gate is `blocked` and with 3 when it is `unverified`. The gate is `approved` only when every target passed.

- A web page that answers with an HTTP error, or not at all, fails with `page-error` and the status. If a step is about an error page, give it the check `"page_status": 404`. Without an HTTP status, for example in an app or on a `file:` page, this check makes the run `unverified`.
- A `launch` step needs `app.bundle_id` (iOS), `app.package` (Android) or `app.url` (web). Without it the plan is refused, unless an agent opens the app.
- A web target needs Chrome with `--remote-debugging-port=PORT` and a `--user-data-dir` of its own. Give the target this port as `cdp_port`, and as `ws_path` the path of `webSocketDebuggerUrl` of the page, for example `/devtools/page/ID`. The browser lists its pages at `http://localhost:PORT/json`, and the IDs are new after each start.
- A step made from a prototype link finds a button by its element ID (name the layer `id:` and the ID), otherwise by the text in it. When the screen shows the same text or ID more than once, `occurrence` in the `target` of the step gives the place among them in the order of the layers, from 0, or from the end when it is negative. If the app has another order, change this number in `MATRIX.json`.
- A tap outside the screen is refused, and on iOS and Android also a scroll or a swipe that starts there. A tap, typed text, a scroll, a swipe or `back` that changes nothing within 2 seconds makes the run `unverified`.
- Without `agent_port`, an iOS Simulator gives only screenshots, so a run there is `unverified` unless each step has `"require_tree": false`. On Android, name `app.package`. An agent that gives no view tree does not show that the app still runs. Draftmaru then asks `simctl` or `adb`, and the run is `unverified` when they cannot tell.
- After a run, the theme, the text size and the language return to what the device had before, also with an agent. If `adb` or `simctl` cannot read the earlier value, the setting stays and a warning names it.
- To compare only the pictures, give a Figma frame with an empty `nodes` list. To compare only the values, leave out the pictures.
- A comparison is also `unverified` when only one of the two pictures is there, when a visible text or a layer named `id:` of the design is not on the device, or when the device gives no color, font or padding and the pictures were not compared. Leave out layers that the app does not draw, such as a status bar.
- `SIGNOFF.json` is the receipt that **Generate Sign-Off Receipt** of the review page saves in `WORKSPACE/signoffs/`. The page names the file. The button works while `serve` runs.
- `verify-signoff` judges the targets of the receipt again. A receipt that an earlier version approved with an unobserved target is `unverified`.
- Replace the node IDs in the example with IDs from a current read.
- The kinds of `plan-run` are `fast-read`, `delta-read`, `selection-inspect`, `token-preview`, `device-overlay`, `design-ops` and `design-look`. None of them needs a reopen. To export assets, use the [asset exchange](asset-exchange.md).
- The overlay is a separate frame, `[Draftmaru · Device Verify]`, next to your frame. Your frame does not change. When Draftmaru replaces or clears the overlay, a layer that you put on it moves to the page. The jump and overlay buttons of the review page work while `serve` runs.
- Open the review page with `device_review_studio.py serve --workspace WORKSPACE --report DIFF.json`. Use the full `url` that it prints. The path in it is new each time and keeps other accounts on the computer away from the report and the screenshots.
- The screenshots, the jump and overlay buttons and the sign-off need more fields. Give `FIGMA_FRAME.json` and `DEVICE_OBS.json` a `screenshot_sha256`, and `FIGMA_FRAME.json` also `figma_file_key`, `figma_page_id`, `figma_revision` and `graph_sha256`.
- Tests with a simulated Figma do not replace a check in the real Figma Desktop and on real devices. The release sign-off needs the approved build and the current design revision.

[Specification](../specs/device-design-verify/spec.md)

<a id="live-acceptance"></a>

### Test a build in the real Figma Desktop

`figma_live_accept.py` checks a real session and its evidence. Developers use it to accept a build.

```sh
python3 -B tools/figma_live_accept.py check-env --workspace WORKSPACE
python3 -B tools/figma_live_accept.py template --out REPORT_TEMPLATE.json
python3 -B tools/figma_live_accept.py run --workspace WORKSPACE --file-key FILE_KEY --page-id PAGE_ID --with-fast-read --out REPORT.json
python3 -B tools/figma_live_accept.py verify-evidence --report REPORT.json --require-all
```

Without a connection it reports `blocked` or `unverified`. It checks the start record of each task, and the ID, claim, fingerprint and readback hash of a `fast-read`. The row `multi-mode-and-styles` shows whether the file had one variable mode (`[1]`, `false`) or more (`true`).

- To keep several builds apart, give each workspace an alias: `figma_workspace.py init --workspace WORKSPACE --id-from MANIFEST --alias qa-cand`. The Figma menu and the panel show it. Confirm it with `check-env --expect-alias qa-cand --expect-port PORT --expect-generation GENERATION`.
- To test the offline state, close the plugin and run `check-env --expect-disconnected --wait-disconnected SECONDS`. `active` and `lingering` sessions are listed separately.
- A click on a canvas button that is not in the accessibility tree uses screen pixels. Check the result, the selection and any save dialog after the click.
- `seal-round` closes a test round, and `summarize` makes a short report.
- Before you share files, run `python3 -B tools/publish_guard.py files PATH`. Remove private content from images and conversation logs yourself.

<a id="metrics"></a>

## Record metrics

Draftmaru records its runs and quality findings in `WORKSPACE/metrics-local/events.jsonl`. Each event has the task type, result, time, quality reasons, file and page IDs, and the screens and layers from accepted reads. Text from a read is shortened. Known formats of credentials and control tokens are masked. A password that looks like normal text is not recognized, so do not put secrets in Figma text.

Only you can read the files. One active file and three backups are kept, at most 1 MiB each. To stop recording, run `figma_control.py metrics disable --workspace WORKSPACE`. Old records stay.

### Find repeated rework

`improve` looks at the last 7 days. It counts signals of rework, such as missing content at the end of a page, limited captures, unsupported SVG and fallback rendering. For each version it shows the share of verified results with such a signal, and how many are unconfirmed. It does not show how often or how long a person really fixed something. Compare the same scenario and period.

```sh
python3 -B tools/figma_control.py metrics improve --workspace WORKSPACE --out REPORT.json
```

Take the most frequent reason in `candidates` and reproduce it with `fixture` and `check`. See the check fail before the fix and pass after it.

### Send a report

```sh
python3 -B tools/figma_control.py metrics destination set --workspace WORKSPACE \
  --name design-slack --type slack --url-ref '${DRAFTMARU_SLACK_WEBHOOK}'
python3 -B tools/figma_control.py metrics destination set --workspace WORKSPACE \
  --name quality-api --type rest --url-ref '${DRAFTMARU_QUALITY_URL}' --bearer-ref '${DRAFTMARU_QUALITY_TOKEN}'
python3 -B tools/figma_control.py metrics destination list --workspace WORKSPACE
python3 -B tools/figma_control.py metrics destination send --workspace WORKSPACE \
  --name quality-api --report REPORT.json --dry-run
```

Remove `--dry-run` to send. A [Slack incoming webhook](https://api.slack.com/messaging/webhooks) gets a summary. A REST address gets the full report as JSON. A retry uses the same `Idempotency-Key`. The receiver must accept `draftmaru-local-diagnostics-v1` or `draftmaru-feedback-v1`. The settings store only references to environment variables or private files.

### Connect a monitoring system

Pull and push are off until you turn them on. Settings are in `WORKSPACE/metrics.json`, and for the whole computer in `~/.config/draftmaru/metrics.json`. A running `serve` notices changes.

```sh
# See the types and turn metrics on
python3 -B tools/figma_control.py metrics list-adapters
python3 -B tools/figma_control.py metrics init --workspace WORKSPACE
python3 -B tools/figma_control.py metrics enable --workspace WORKSPACE

# Pull from /metrics (Prometheus) and /metrics/json
python3 -B tools/figma_control.py metrics set-pull --workspace WORKSPACE \
  --enabled true --auth control-token --format prometheus --format json

# Push to a REST API or StatsD. Only the source operations leaves the computer until you turn on another one
python3 -B tools/figma_control.py metrics set-source --workspace WORKSPACE --source quality --enabled true
python3 -B tools/figma_control.py metrics add-sink --workspace WORKSPACE \
  --id company-api --type http-json \
  --url https://metrics.internal.example.com/v1/ingest \
  --header 'Authorization=Bearer ${DRAFTMARU_METRICS_TOKEN}' \
  --include-source operations --include-source quality
python3 -B tools/figma_control.py metrics add-sink --workspace WORKSPACE \
  --id local-statsd --type statsd-udp --host 127.0.0.1 --port 8125 --prefix draftmaru

# Test, send now and diagnose
python3 -B tools/figma_control.py metrics test --workspace WORKSPACE --sink company-api
python3 -B tools/figma_control.py metrics flush --workspace WORKSPACE
python3 -B tools/figma_control.py metrics doctor --workspace WORKSPACE
python3 -B tools/figma_control.py metrics watch --workspace WORKSPACE --until-ready --interval 2 --count 30
python3 -B tools/figma_control.py metrics snapshot --workspace WORKSPACE --format json
```

Write secrets as `${ENV_VAR}` or `file:/path/to/secret`. Labels are strict by default (`privacy.scope_labels=strict`). If a receiver fails or is slow, Figma work goes on. `doctor` and `watch` report whether the plugin is online, the time since the last poll, whether the plugin code is current, the number of uncertain operations, and errors of each receiver. [Specification](../specs/metrics-export/spec.md)

<a id="pet-studio"></a>

## Pets, rooms and skins

The panel has pixel cats. Click the paw menu to choose one. A pet also tells you about connection problems and results.

**Add your own pet**

1. Ask Codex for `$draftmaru-pet` with a photo or a description. Or open the [pet studio](../skills/draftmaru-pet/assets/studio.html) with three transparent PNG sheets, in the [order that it needs](../skills/draftmaru-pet/SKILL.md): expressions, running and activities. The studio works offline. Keep its folder structure, or ask Codex for a single HTML file.
2. Choose the files and click "동작 만들기" (make motions). Look at each pose and play the 12 motions. Check the feet and tail in the greeting, the jump and the magnifier. Type a name, or click "이름 다시 뽑기" (new name).
3. Click "펫 파일 저장" (save pet file). "펫 열기" (open pet) reads this ZIP again.
4. In the paw menu of the panel, click **Import** and choose the ZIP. The panel keeps one pet of your own. Keep the ZIP, because you need it to restore or replace the pet.

The ZIP contains the artwork. If it comes from a photo, think about who may see it before you share it.

**In the room**

- **Rename** changes the name. The pet and its name stay on this device.
- The laptop and the status at the top left open the connection. The bar at the top, the folder and the easel show the page and the details of the selected layer. The logbook lists the requests and answers of this session.
- The trophy shelf shows milestones of the session, such as a connection, a page read or an applied change.
- Click the rug or drag the cat to move it. Click the cat, the speech bubble, the treat bowl, the yarn or the cushion for more motions.
- **Settings → Rooms & skins** has six rooms. You can also import an opaque 4:3 PNG, a room ZIP, or a skin ZIP with a room and a head decoration. **Remove skin** brings the old room back.

To make a room or a skin, ask Codex for `$draftmaru-skin` or open the [skin studio](../skills/draftmaru-skin/studio.html). Follow the [image sizes](../skills/draftmaru-skin/SKILL.md). The panel accepts only ZIP files that the studio made.

<a id="troubleshooting"></a>

## Troubleshooting

For problems with the installation, registration, startup check or an update, see the [installation guide](installation.md).

### Messages in the panel

| Cause in the panel | What to do |
|---|---|
| Control settings are not embedded | Codex runs `enable --refresh`. Reopen the plugin. If you opened the temporary template from the ID setup, close it and open the registered **Draftmaru**. |
| Authentication was rejected | Codex runs `setup-status`, or `enable --refresh`. Reopen the plugin. |
| The server on the port cannot be reached | Codex starts `serve` on this computer. `setup-status` shows which program uses the port and has a `resolve-port-conflict` step. |
| An error happened inside the plugin | Close the window and open Draftmaru again. The error text is under **Connection details**. If the message stays, send the copied message to Codex. |
| The request was not accepted | The server refused it, or it was too large to send. Read the cause under **Connection details**. Check the result in Codex before you run it again. |
| The file, page or user changed during the relay | Check the target in Codex. Do not write until the page name and ID match the signed target. |
| The workspace was refreshed | Close the window and open the same registered plugin. |
| The file key is unavailable | Save or reopen the Design file, then open the plugin again. |
| Operation result not confirmed | Ask Codex to read the result. Do not run the task again first. |

### Other problems

| Problem | What to do |
|---|---|
| Codex does not show the plugin | See the [installation guide](installation.md#install). Start a new conversation after an installation. |
| `first-read`, `run` or `require` stops | Run `figma_control.py setup-status --workspace WORKSPACE` and follow its next step. Its `inspect-profile` step only reads. |
| `runtime_current: false` | The plugin code in the workspace is older than the installation. Run `figma_workspace.py refresh --workspace WORKSPACE`, restart `serve`, then reopen the plugin. |
| An old task still shows after an update | Prepare the same key again, check its revision in `list`, and reopen the plugin. |
| The wrong tab answers | Run `sessions`, and pass `--file-key` or `--session-id`. |
| The input pins changed (`StaleTaskInputsError`) | Check the current revision and prepare again with `--replace-expected REVISION`. |
| The registration file is missing | Look for the old plugin ID and a full backup of the workspace. Do not make a new registration from a log. `setup-status --workspace WORKSPACE --key KEY --expected-revision SHA` compares the revision that you have with the current one. |
| The quality check stops the package | Fix the layer, button or font named in `design-quality.json`. Make the review again. |
| A warning about embedded asset size | The base64 data is over 4 MB. The ZIP still works. If you shrink the images, package and verify again. |
| There is no free page, or the connection dropped | Check that you can edit the page and that the panel says **Connected**. Run the task again. You do not need to delete pages. |
| A project check says `stale` or `blocked` | Look at the node, reason and missing file in `freshness_unverified`. Fix the source or evidence, and check again in a new output folder. |

To continue after a break, ask Codex:

> Keep the prepared task. Check the registration, server, version, generation and task revision. Do not send an unconfirmed write again. Tell me only the next step.

[Credits and licenses](../README.md#license)
