# Direct in Codex, check in Figma

The current Codex conversation is where the user makes requests, chooses a direction, approves, asks for background and receives results. The plugin open in Figma reads the real values of the document and runs tasks with a fixed scope. It shows the connection, the current file, page and selection, the last result and connection details. The display language can be changed in the panel.

| User action | What happens | Acceptance criterion |
|---|---|---|
| "Check the button I just selected" | Codex looks up `sessions` and `context` and runs a prepared read task. | The `session_id` of each open file tab confirms the file, page and selection of an authenticated Figma session. For a large selection, show the total and the returned range. Codex answers from the actual result JSON. |
| Request work in a file opened for the first time | The plugin [detects the profile](../local-profile-init/spec.md) and Codex checks the state of the target session. | Prepare the task without asking for plan or seat. Keep an existing read-only limit. Hold edits when the account, file, page or storage cannot be confirmed. |
| Request a change or approve a design | Codex confirms the actual instruction, then checks and runs it in the task slot of that file. | The existing execution boundary checks read-only declarations, wrong file, page or version, per-file `uncertain` write protection and real Figma permissions. Different file tabs can run at the same time. Tasks in one file run one after another. |
| Check the file or select a target on the canvas | The user runs the same development plugin once in each tab. | The plugin home shows status and has no chat, settings form or task buttons. A missing control setup, an unreachable server port, a generation mismatch and a missing file key each get their own diagnosis. `Connection details` shows the plugin ID, port and generation. |
| Request an example | Codex prepares a pinned recipe as a native-edit and applies it. | Only the four allowed examples run, on the exact file and page. Applying the same recipe, source and scope again returns the existing container ID. |

Prepared tasks, result receipts and profile conditions stay with their own canonical owners. The relay keeps no conversation with the user and no approval record of its own. Selection names, IDs and types and the profile state are used only for authenticated local control. Live context expires with time and session; past receipts are separate. When preparing a new task changes the registered runtime generation, reopen the same plugin and confirm the new generation.

## Viewer

- The viewer is 400 × 300. The Figma window title shows the product name. The document title and the accessible name of the viewer keep the product name too.
- The default screen of a registered viewer is the [pet studio](../pet-studio/spec.md). The laptop or the status display opens the status title (for example `Waiting for Codex`), the connection state, the file, page and selection rows, and the details. An older host without pet resources opens the connection details directly.
- The viewer follows the light or dark Figma theme. Color, text and a live region for screen readers all carry the connection state.

## Sessions

Each open Figma tab has its own `session_id`, and each file has its own task slot and profile request mailbox. With several files open, Codex lists the tabs with `figma_control.py sessions` and picks a target with `--file-key` or `--session-id`, so work can run in parallel. A profile declaration is bound to its session, file, user and published generation.

The local control server binds to a fixed loopback address and reports ready without waiting for a reverse DNS answer for the host name. The readiness check uses the existing authentication and port checks.

### Remembered workspaces on this computer

Creating, controlling or starting a default workspace uses only the local path you give. To add a workspace to the permanent list or refresh its stored metadata, run `figma_workspace.py remember --workspace PATH`. Add `--default` to make it the default. If the format or permissions of the existing file cannot be verified, registration fails and the existing bytes stay unchanged.

`setup-status` chooses the explicit path first, then a valid default for this computer, then the only valid candidate. When there are several candidates, it explains how to give a path or set a default. A lookup never changes the permanent selection.

### First connection and read

AC-FIRST-READ — `figma_control.py first-read` starts from the existing setup and tells the user the next step. Its target is one selected node in a single session that is connected to the control server with the current generation. If several targets are connected, it takes the file key and page ID. If one target has two or more current sessions, it asks the user to close the extra panels.

The first run issues a signed `discover` task for the exact file and page and asks the user to reopen the same registered plugin. The next run pins that task's revision and the observed node ID in a `selection-info` request. It succeeds only when the start record of the current generation and the coordinates returned for that session, file, page and node all check out. Later reads in the same scope reuse the task. The request never asks for text. See [Read a selection](../../docs/guide.md#first-read).

### Setup in one command

A designer who has never used Draftmaru must be able to reach the first edit of a Figma Design file without Computer Use, without a host hook, and without knowing which of the three parts is missing.

AC-QUICK-SETUP — `tools/quick_setup.py` installs the plugin, prepares the Python packages, creates the workspace, starts the control server and runs the startup check. It takes the next step from `setup-status` and reuses everything that exists. An existing workspace keeps its plugin ID. A new workspace gets an ID made on this computer, or with `--id-from` the one that Figma assigned. With `--update` it first installs the newest version from the same marketplace. Then the installed plugin, the code of every registered workspace and their running servers have the same version, and the user is asked to reopen the panel if it shows an earlier one. `--no-wait` makes one pass and returns 0 for ready, 2 when the user must act in Figma, and 1 for a problem.

AC-HOST-VERSIONS — Python and Codex are accepted in a range without an upper limit. A command that is started with a Python that is too old or has no packages goes on once with the environment of the setup. This includes the setup command. Without a usable environment, a Python that is too old gets one message with the next step. The setup makes its environment again when it does not work. When a Codex command fails, the message names the version and place of that Codex, and the version that is needed if it is too old. On Windows the commands name the way through WSL2.

AC-FIRST-TASK — After the setup, `tools/first_task.py` helps the host to suggest a first Figma Design task from the user's present work. It works without Computer Use and host hooks and changes nothing. It reads the names of recently changed screen files, the start script, the web servers that run inside the project, and what the user wrote in the last chats about that project. It reads only the chats of the host that runs it, and none with `--no-chats`. A text with a known form of a credential is left out, and home paths are shortened. A page of the project that redirects is not followed. Outside a project it names the projects of recent chats. It returns one to three tasks. The host words them and waits for the choice. See [Suggest a first task](../../skills/draftmaru/references/first-task.md).

AC-VERSION-SKEW — The parts of Draftmaru are compared exactly, and the message names the part to change. `refresh` makes prepared tasks again in the same step, so one update needs one reopening of the panel. A task that cannot be made again, for example because its input is gone, is named with the reason and kept. It does not run, and it does not stop the update or other work. If the panel has the version of the workspace but the server does not accept it, the reason is `stale-server` and the message asks Codex for the next step of `setup-status`, not to reopen the panel. A server whose folder was removed by an update can still answer this. A server that refuses the panel's language gets the next poll without it. `setup-status` gives a command that restarts the server only while no task is in progress.

AC-SETUP-PAGE — The command opens a page on the loopback address. The page shows the steps, the three parts and how they are connected, from the observed state. When a step stops, it shows the reason, what to do, and messages for Codex that can be copied. It changes when the state changes. Its language is the one of the connected panel, and before that the one of the browser: English, Japanese or Korean. Only requests with the page's own secret path and address are answered, and its buttons need its own origin. The page approves nothing and takes no design request. Those stay in Codex.

AC-SERVER-STOP — The stop button of the page and `figma_control.py stop` end the server of one workspace. The server refuses while an operation or plan waits or runs, and reports how many. After it agrees, it takes no new work. Requests from a web page are refused. Workspace, settings, records and Figma files stay unchanged. A server that the user stopped is started again only when the user asks.

### Task pointers per file and recovery from congestion

A registered workspace keeps the latest task ID for at most 64 files. File keys are 1 to 128 alphanumeric characters. An older single-ID pointer is still linked to its original file. Tasks in progress for the same file run one after another. When a new file needs a slot, only the pointer of the oldest finished task is removed. Its request and receipt stay available by ID.

When every slot is in progress, a new request is refused before it is stored, with exit code 2 and the way to check the status. An explicit `figma_control.py status` closes tasks past their deadline. If the result of an accepted write is uncertain, it keeps the protection record and the receipt. Metrics and session lookups do not change stored state and report only tasks still within their deadline.

If a saturated index from an earlier version hides a file that is in progress, run `figma_control.py status --workspace WORKSPACE --file-key FILE_KEY`. `status` and new requests compare the existing requests and recover missing task IDs and claims. If all of them fit in 64 slots, the index is saved in the new format. If there are more, or tasks of one file overlap, the status shows the original tasks and how to recover, and new requests wait. Check the status again after a task finishes or expires. While waiting, only the list of missing IDs is read again, and polling by an idle plugin does not scan the folder of past requests. Confirm an accepted write with its original claim. A write past its deadline follows the existing `uncertain` read recovery.

### Tasks from the earlier panels

The [parity inventory](parity-inventory.json) records, per feature, whether Codex passes the same input and scope and returns the actual result. It keeps these apart: read and write, a partial choice of changes, reuse of an existing page and a new copy, layer metadata and requested text. The connection and selection table lives only in the memory of the open viewer. Codex can look up the result files of signed tasks and the existing device history of each file.

## Connection failures and the last result

AC-RELAY-RETRY-STATE — After the host fails to send a result, it waits 8 seconds to retry. Meanwhile each viewer request returns the last connection state, last result, diagnostic reason and port unchanged, and only the file, page and selection are read again. The plugin sends a result that got no answer again, up to two times with 5 seconds in between. The server accepts the same result only once. After the third try it is lost. The host sends no status while a poll waits for an answer or a task runs, so the viewer shows the lost response by itself 5 seconds after the last answer. The host's poll timeout is 15 seconds. After reconnecting, the state becomes live and the reason is cleared, but an `uncertain` result stays until the next command result arrives. When the response stops, the viewer keeps the last context and shows `No response` with the time of the last check. If this happens during a run, the viewer stops showing `Running`. Its title says that the result could not be confirmed and tells the user to check the result in Codex before running the task again.

AC-RELAY-RUNNING-TASK — A task that Figma has started is not given up while the plugin still works. The panel repeats the start notice every 10 seconds until the plugin asks for something else, and each notice moves the deadline to 120 seconds from then, up to one hour after the claim. When Figma starts the plugin again in the same tab, the older task becomes `uncertain` at the first poll of the new session, with that reason. The session names the tab of Figma for this. macOS almost stops Figma, and the timers of the panel, while the screen is locked or other windows cover it. The deadline can therefore still pass. The reason says so, and the late answer of the same claim settles a write as long as nobody has read the page back.

AC-RELAY-PANEL-REQUESTS — The panel sends the control requests, and the plugin code only prepares them and reads the replies. Figma gives every reply of the plugin's own `fetch` three 16-bit numbers and never frees them. After about 8,800 replies, reading a reply fails or calls another Figma function until the plugin is reopened. With one poll per second this happened after two and a half hours. The panel has no such limit. It sends only the requests that the plugin hands over, repeats only the start notice of a task, only to `/control/` addresses of the local control server, and returns the status and text of each reply. A design change or a poll therefore never shortens the time that the plugin can stay open.

AC-RELAY-FAILURE-REASONS — The diagnostic reason depends on the cause. It is cleared when a normal poll returns with the same context.

| Reason | Condition | What the viewer says |
|---|---|---|
| `control-auth-rejected` | HTTP 401 or 403 | Run `setup-status` or `enable --refresh`, then reopen the plugin. |
| `control-request-rejected` | HTTP 409 and any other failure response (not 2xx). A request that was not sent because it exceeds the message size limit, and a response rejected after it arrived, also use this reason with a different error text. | See the cause in `Connection details`. Check the result and error of this request in Codex before running it again. |
| `server-unreachable` | Network failure or timeout | Shows the port and asks whether `serve` is running. |
| `stale-runtime` | The panel differs from the workspace | Close the panel and open the same plugin again. |
| `stale-server` | The panel is what the workspace expects, but the server is from another version | Carry out the next step of `setup-status`: restart the server, or refresh. The panel stays open until Codex says otherwise. |
| `plugin-error` | Any other error in the plugin, for example a reply that it cannot read | Close Draftmaru and open it again. `Connection details` shows the error text. |
| `context-mismatch` | The response has the context of another session, file, page or user | Check the target in Codex. |

AC-RELAY-CONNECT-GUIDE — When the user has to act, the pet says why and what to do in one sentence. When Codex can handle the situation, the viewer also shows a message to paste into the Codex conversation and a `Copy message` button. It shows one guide at a time, chosen in this order: no response, connection problem, last task result, profile.

| Situation | Message to copy |
|---|---|
| `missing-control-config`, `server-unreachable`, `control-auth-rejected`, `control-request-rejected`, `context-mismatch`, `stale-runtime`, `stale-server`, `plugin-error`, `payload-limit-exceeded`, `relay-context-unavailable` | Yes |
| The last task failed, partly failed or is unconfirmed. A response lost during a run also counts as unconfirmed. | Yes. It asks to check the actual result before running the task again. |
| Profile not confirmed, or profile not saved | Yes |
| `file-key-unavailable`, or no response while nothing is running | No. The user fixes it in Figma. |

If the last result is unconfirmed while another problem comes first, the guide says that too. When the connection is healthy and nothing needs attention, the current task window shows example requests that fit the selection (none, one or several) and the finished task. A message contains only the plugin ID, the control port and the number of failures. It never contains a token, a file or layer name, an original error or a local path. If automatic copying is blocked, the full message is shown so that the user can select it. The button only copies. It sends and runs nothing.

The host's English fallback messages are `Local relay rejected authentication`, `Local relay rejected the request`, `Local relay message exceeded its size limit`, `Local relay is unavailable` and `Figma context changed during relay`. They never include the original Figma error. Only `plugin-error` keeps it, as `Draftmaru plugin error: …`, because nothing else names the cause. It stays in `Connection details` and is not part of the copied message.

AC-RELAY-RESULT-OUTCOME — The connection state and the last task result are shown separately.

- When an asset receipt was delivered and some items are `error`, the last result is `partial`. When every item is `error`, it is `error`.
- The host sends the number of failures as `resultDetail: {failed, total}`, and a task failure or profile save notice as `resultDetail: {code, message?}`. It always includes `resultDetail`, with `null` when there is no detail.
- The viewer translates the code and shows at most 240 characters of the original message in the technical diagnosis. It uses `error` to diagnose connection problems.
- Later polls and connection errors do not change `lastResult` or `resultDetail`. If a receipt is lost, `lastResult` becomes `uncertain` and `resultDetail` becomes `null`.
- The viewer adds a localized failure count to the result row, such as `1 of 2 items failed`. The receipt keeps `status: ok` and every item.
- Failed, partly failed and unconfirmed results appear in the status area without opening `Connection details`. Successful results and the last check time stay inside it. The connection still shows `Connected` after a task failure. A poll with the same content does not redraw the screen.

## Panel text and language

AC-PANEL-STANDALONE-TITLE — The header of a panel that runs on its own, such as import, direction review and graph, does not repeat the product name. It shows only the language control at its end. The screen title below names the task, for example `Import design`. The document title and the accessible name of the header keep the product name. The selection detail table is named `Layer details`. For an uncertain result, the status says `Unconfirmed` and the title says `Check the latest state in Codex`.

AC-RELAY-LOCALE — At the bottom of the registered panel, the user can choose Korean, Japanese, English or automatic. The change shows on the current screen even without a connection to the local control server. Only requests from the current iframe and file are accepted. Where storage is available, reopening the same file restores the last choice. Automatic uses the device language when it is supported, and English otherwise. File, page and layer names appear as they are. The diagnosis UI of the graph panel and the Markdown a user opens follow the chosen language. The structure and values of machine-readable JSON do not change.

Error guidance in the relay, import and workspace comes from the host's status code. The technical diagnosis opens separately. Text generated for direction review and specification boards follows the source language pinned to the revision. Existing packets and generated code stay reproducible.

## Registered asset exchange

A signed native-edit task fixes its file, page and input digest. The caller supplies the exact task revision. See [use and format limits](../../docs/asset-exchange.md).

- AC-ASSET-ADMISSION — The public workspace compiler prepares the exchange.
- AC-ASSET-EXPORT — Each item has its native bytes, its actual output dimensions and separate layer dimensions.
- AC-ASSET-LIBRARY — Covers exact published keys, variants, pinned local sources, observed slot preconditions and getters after the write.
- AC-ASSET-LOCAL — Every selected consumer update is bound to the finished export and the reviewed local bytes.
- AC-ASSET-REST — Optional network stages are separate, and credentials are redacted.
- AC-ASSET-SELECTED-INPUTS — Every mapping row is checked: a safe unique ID, a unique safe path, and a safe basename whose extension matches the format of the export row. When the export does not contain the file, the extension must match the format in the filename. Only rows chosen with `--select` need their file in the current export. A missing selected file becomes a target error at stage `select-input`.
- AC-ASSET-APPLY-HASHES — Each target reports `before_sha256` (read before the call), `after_sha256` (read again after it) and `current_sha256`, which equals `after_sha256`. A `written` target must read back the desired bytes. Otherwise it is a `conflict`. Every conflict has a `reason`, including a hard-linked target whose replacement would detach the other links.
- AC-ASSET-OUTCOME — Every command returns `summary.items {total, ok, error, outcome}` and `summary.targets {total, succeeded, conflict, error, outcome}`. With `--mapping` it also returns `summary.inputs {total, available, error, absent}`. `outcome` is `none`, `complete`, `partial` or `failed`. A target without bytes keeps the `stage` and `reason` of its export item. An OS error while writing uses stage `publish`. Exit code 2 means a refused run, a target conflict or a target error. `index`, and `diff` without `--select`, only read and exit with 0, so check `summary.items.outcome` for completeness.

## Aliases, port conflicts and leftover sessions

- `REQ-RELAY-QA-HARDENING` — Provide a workspace alias (`--alias`) to tell candidates with the same name apart, `manifest_path`, `port_listener` and `resolve-port-conflict` in `setup-status`, a distinction between v1 tasks that need a reopen (`reopen_required`) and v2 dynamic plans, `active` and `lingering` sessions, and `/control/disconnect`. The control server code is split into flat sibling modules.
- `AC-RELAY-QA-HARDENING` — The unit regression tests of the control plane and the hash check of the runtime implementation pass for every split module.

[Linked requirements](graph.json) · [feature policy](../../library/figma-profile/policy.json) · [guide](../../docs/guide.md)
