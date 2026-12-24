# Install and set up Draftmaru

Draftmaru has three parts that run on your computer:

| Part | Where it runs | What it does |
|---|---|---|
| Plugin for the AI host | Codex or Claude Code | Turns what you ask for into exact steps for Figma |
| Local server | Your computer | Hands the steps to Figma and brings the results back. It accepts connections from this computer only. |
| Figma plugin | Figma Desktop | Changes the open file and reads the real values back. Its panel only shows the state. |

You set them up once. Computer Use and the official Figma MCP server are not needed.

- **The easy way:** run the [setup command](#quick-setup). It does everything except the clicks in Figma, and a page in your browser shows what is connected and what to do next.
- **By hand:** choose an [installation method](#install), then follow the [step-by-step setup](#register-workspace).

After that, each work session takes one action from you: open **Draftmaru** in the Figma file you want to work on.

**Contents:** [What you need](#requirements) · [Setup in one command](#quick-setup) · [Windows](#windows) · [Install the plugin](#install) · [Connect Figma without Computer Use](#register-workspace) · [Each work session](#each-session) · [Startup check](#automatic-startup) · [Update or roll back](#updates) · [Remove old installs](#install-replacement) · [Node, Python and company npm](#environment) · [Private distribution](#private-distribution) · [Troubleshooting](#troubleshooting)

<a id="requirements"></a>

## What you need

| Item | Detail |
|---|---|
| Codex or Claude Code | Codex CLI, or Codex in the ChatGPT desktop app. The Codex IDE extension does not support plugins. Or [Claude Code](#method-claude-code) 2.1.287 or newer. |
| Figma Desktop | The browser version of Figma cannot import a development plugin. |
| A Figma Design file | You need edit access. Use a practice file the first time. |
| macOS or Linux | On Windows, use Linux inside Windows. See [Windows](#windows). |
| Python 3.13 or newer | Runs the plugin's tools. See [supported versions](#versions). |
| Git | Needed for the GitHub methods. The ZIP methods work without it. |
| Node.js | Needed only for work that builds or tests web code. See [supported versions](#versions). |

The AI host and Figma Desktop must run on the same computer, because they talk over `localhost`.

<a id="quick-setup"></a>

## Setup in one command

This is the way for Codex. For Claude Code, see [method G](#method-claude-code).

Run this in a terminal. It needs the Codex CLI and Python 3.13 or newer. On Windows, read [Windows](#windows) first.

```sh
curl -fsSL https://raw.githubusercontent.com/jonsoku-dev/draftmaru/main/install.sh | sh
```

To read the script before you run it, download it first:

```sh
curl -fsSLO https://raw.githubusercontent.com/jonsoku-dev/draftmaru/main/install.sh
sh install.sh
```

If you already installed the plugin with one of the [methods below](#install), or have a clone or an unpacked ZIP, run the second half directly from that folder:

```sh
python3 -B PLUGIN_ROOT/tools/quick_setup.py
```

The command installs the plugin, installs the Python packages in their own environment, creates your private workspace, and starts the local server. It uses what is already there, so you can run it again at any time.

### The setup page

A page opens in your browser. It uses the language of the Draftmaru panel: English, Japanese or Korean.

- It shows each step, and how Codex, the local server and Figma are connected.
- If a step is stuck, it says why and what to do. Each problem has prompts that you can copy into Codex. The page changes as soon as the problem is solved.
- **Stop server** ends the local server. The server first checks that no task is in progress. Your Figma files, workspace and settings stay. **Start server** brings it back.

### What you do in Figma

The page waits for you at this point. You do this once:

1. In Figma Desktop, open a Design file that you can edit.
2. Open the main menu at the top left. Select **Plugins → Development → Import plugin from manifest…**.
3. Choose the file that the page shows. On macOS its path is already on your clipboard: press Cmd+Shift+G, paste, and press Return twice.
4. Select **Plugins → Development → Draftmaru**. Leave the panel open.

The page then says that everything is connected.

### Options

| Option | Use it to |
|---|---|
| `--update` | Install the newest version first, then bring the workspace and the server to it. See [updates](#updates). |
| `--id-from FILE` | Use a plugin ID that Figma assigned. `FILE` is the `manifest.json` from [step 2 of the manual setup](#plugin-id). |
| `--workspace DIR` | Choose the workspace folder. The default is the registered one, or `~/DraftmaruWorkspace`. |
| `--port N` | Choose the port of the local server. For an existing workspace, the setup stops the server when no task is in progress, and moves it. Reopen the panel in Figma afterwards. |
| `--all-workspaces` | Also bring your other registered workspaces to this version. `--update` does this too. |
| `--ref TAG` | Stay on one release. Put it first: `sh install.sh --ref vX.Y.Z`. The release must be 3.0.0 or later. |
| `--source SOURCE` | Install from another folder, `OWNER/REPO` or Git URL. For `install.sh`, set `FIGMA_FLOW_SOURCE` instead. |
| `--skip-install` | Use this folder as the installed plugin, for [Claude Code](#method-claude-code) or [another host](#method-other-hosts) |
| `--no-page` | Show the progress in the terminal only |
| `--no-wait` | Make one pass and stop. Exit code 0 means ready, 2 means that Figma needs you, 1 means a problem. Codex uses this one. |

With `install.sh`, add options at the end: `sh install.sh --no-page`, or `curl … | sh -s -- --no-page`.

<a id="windows"></a>

### Windows

> Nobody has confirmed this way on a real Windows computer yet. Please report what you see.

Codex and the local server run in WSL2, which is Linux inside Windows. Figma Desktop stays on Windows. The commands do not run directly in PowerShell or Git Bash, because Draftmaru protects its keys with Linux file permissions.

1. Open PowerShell as administrator, run `wsl --install`, and restart the computer. Then open **Ubuntu** from the Start menu.
2. In the Ubuntu window, install the part of Python that Ubuntu leaves out. If `python3 --version` shows a version before 3.13, use a newer Ubuntu.

   ```sh
   sudo apt update && sudo apt install -y python3-venv
   ```

3. In the same window, [install the Codex CLI](https://developers.openai.com/codex/cli) for Linux and sign in. A Codex that is installed on Windows is a separate one and has other plugins.
4. Run the [setup command](#quick-setup) there. Keep the workspace in your Linux home folder, which is the default. A folder under `/mnt/c` does not work.
5. The setup page opens in your Windows browser. If it does not, open the address that the command prints.
6. In Figma Desktop, import the manifest as described [above](#what-you-do-in-figma). The path starts with `\\wsl.localhost\` and is on your clipboard. Paste it into the file name field.
7. Keep the Ubuntu window open while you work. Windows stops Linux soon after its last window closes, and the local server stops with it.

If Figma does not accept the `\\wsl.localhost\` path, or the panel does not connect, send the output of `setup-status` with your report.

<a id="plugin-id-choice"></a>

### Which plugin ID it uses

Figma ties data that a plugin saves to the plugin's ID. For a new workspace the setup command makes an ID on your computer, so you can skip the **New plugin** dialog. This ID is for a development plugin on your own computer. You cannot publish with it.

To use an ID that Figma assigned, get one with [step 2 of the manual setup](#plugin-id) and pass it with `--id-from`. Do this if Figma does not accept the manifest. An existing workspace always keeps its ID.

<a id="install"></a>

## Install the plugin

The setup command uses method A. Choose another one if it fits you better, and run `tools/quick_setup.py` from the installed folder afterwards.

| Method | Choose it when | How it updates |
|---|---|---|
| [A. GitHub marketplace](#method-marketplace) | You want the normal install. **Recommended.** | The startup check installs new stable releases |
| [B. GitHub marketplace, fixed version](#method-pinned) | Everyone must stay on one version | You change the tag |
| [C. Local clone of the GitHub repository](#method-clone) | You want to read or change the code | `git checkout`, then reinstall |
| [D. ZIP file](#method-zip) | You have no Git or no access to GitHub | You replace the folder, then reinstall |
| [E. Personal marketplace file](#method-personal) | You keep all your own plugins in one list | You replace the folder, then reinstall |
| [F. Team catalog](#method-catalog) | Your team already has a marketplace repository | You change the catalog entry |
| [G. Claude Code](#method-claude-code) | You use Claude Code | Through Claude Code |
| [H. Another host](#method-other-hosts) | You use Antigravity | Through that host |

Methods A to F were run with Codex CLI 0.177.4 and version 2.5.0, when the plugin was called Figma Flow.

Use only one method at a time. Two enabled copies stop the startup check. To switch methods, [uninstall](#uninstall) first.

<a id="method-marketplace"></a>

### A. GitHub marketplace

1. Register the repository as a marketplace.

   ```sh
   codex plugin marketplace add jonsoku-dev/draftmaru
   ```

2. Install the plugin.

   ```sh
   codex plugin add draftmaru@draftmaru-local --json
   ```

   `draftmaru` is the plugin name. `draftmaru-local` is the marketplace name.

3. Write down `installedPath` from the output. Later steps call it `PLUGIN_ROOT`.
4. Continue with [after you install](#after-install).

You can also install from a screen instead of step 2:

- **Codex CLI:** start `codex`, enter `/plugins`, open the `draftmaru-local` marketplace, select Draftmaru, and select **Install plugin**.
- **ChatGPT desktop app:** restart the app, open the **Plugins** tab, choose the marketplace, and install Draftmaru.

The marketplace source can also be a full Git URL. Use this form for a private repository or SSH:

```sh
codex plugin marketplace add https://github.com/OWNER/REPO.git
codex plugin marketplace add git@github.com:OWNER/REPO.git
```

<a id="method-pinned"></a>

### B. GitHub marketplace, fixed version

Add `--ref` with a tag from the [releases page](https://github.com/jonsoku-dev/draftmaru/releases).

```sh
RELEASE_TAG=vX.Y.Z
codex plugin marketplace add jonsoku-dev/draftmaru --ref "$RELEASE_TAG"
codex plugin add draftmaru@draftmaru-local --json
```

The install stays on that tag. The startup check only tells you when a newer release exists. The first release in this repository is 3.0.0. For an earlier one, see [go back to 2.x](#back-to-2x).

<a id="method-clone"></a>

### C. Local clone of the GitHub repository

1. Clone a release tag.

   ```sh
   RELEASE_TAG=vX.Y.Z
   git clone --branch "$RELEASE_TAG" https://github.com/jonsoku-dev/draftmaru.git
   cd draftmaru
   ```

2. Register the folder and install from it.

   ```sh
   codex plugin marketplace add "$PWD"
   codex plugin add draftmaru@draftmaru-local --json
   ```

Keep the folder. Codex reads the marketplace from it. Codex also copies the plugin to `installedPath` and runs that copy, so after you edit the clone, run the `codex plugin add` command again.

To install your own fork, clone the fork instead. Nothing compares your files with the original.

<a id="method-zip"></a>

### D. ZIP file

1. Open the [releases page](https://github.com/jonsoku-dev/draftmaru/releases) and download one of these files:
   - `draftmaru-plugin-X.Y.Z.zip`, the packaged plugin. It extracts to a folder named `draftmaru-plugin`.
   - **Source code (zip)**, made by GitHub. It extracts to a folder named `draftmaru-X.Y.Z`.
2. Extract it to a folder that you will keep, for example `~/plugins`.
3. Register the extracted folder. It is the one that contains `plugin.json`.

   ```sh
   codex plugin marketplace add ~/plugins/draftmaru-plugin
   codex plugin add draftmaru@draftmaru-local --json
   ```

If Codex does not find a marketplace, you probably chose the parent folder. Some file managers hide `.agents`, but it must be inside the folder you register.

You do not need to compare a checksum. The release also has a `.zip.sha256` file if your company requires it.

<a id="method-personal"></a>

### E. Personal marketplace file

Codex reads `~/.agents/plugins/marketplace.json` without a `marketplace add` command.

1. Put the plugin folder from method C or D at `~/plugins/draftmaru`.
2. Create `~/.agents/plugins/marketplace.json`. If the file exists, add only the entry inside `plugins`.

   ```json
   {
     "name": "personal",
     "plugins": [
       {
         "name": "draftmaru",
         "source": {"source": "local", "path": "./plugins/draftmaru"},
         "policy": {"installation": "AVAILABLE", "authentication": "ON_INSTALL"},
         "category": "Productivity"
       }
     ]
   }
   ```

   `path` starts at your home folder, not at the folder of the JSON file.

3. Install the plugin. The part after `@` is the `name` in your file.

   ```sh
   codex plugin add draftmaru@personal --json
   ```

<a id="method-catalog"></a>

### F. Team catalog

Add one entry to `.agents/plugins/marketplace.json` in your team's marketplace repository. The URL can point to the original or to your fork.

```json
{
  "name": "draftmaru",
  "source": {
    "source": "url",
    "url": "https://github.com/jonsoku-dev/draftmaru.git",
    "ref": "vX.Y.Z"
  },
  "policy": {"installation": "AVAILABLE", "authentication": "ON_INSTALL"},
  "category": "Productivity"
}
```

Each person then registers the catalog and installs from it:

```sh
codex plugin marketplace add OWNER/CATALOG-REPO
codex plugin add draftmaru@CATALOG-NAME --json
```

To publish a renamed or changed copy, see [use Draftmaru in your own fork, copy or marketplace](../CONTRIBUTING.md#forks).

<a id="method-claude-code"></a>

### G. Claude Code

You need Claude Code 2.1.287 or newer, in the terminal or in the desktop app. Figma Desktop must run on the same computer, so a cloud session cannot edit a Figma file.

1. Install the plugin in a Claude Code session. In a terminal, `claude plugin marketplace add jonsoku-dev/draftmaru` and `claude plugin install draftmaru@draftmaru-local` do the same.

   ```text
   /plugin install draftmaru --marketplace jonsoku-dev/draftmaru
   ```

2. Connect Figma. `claude plugin list --json` prints the `installPath`.

   ```sh
   python3 -B INSTALL_PATH/tools/quick_setup.py --skip-install
   ```

   Or start a new session and write: "Set up Draftmaru and connect it to my Figma file." Do [your part in Figma](#quick-setup) when the page asks for it.

3. Optional: `/draftmaru-status` opens a pane that shows the open file, the page, the selection count and the connection.

To update, run `claude plugin update draftmaru@draftmaru-local`, and then the command of step 2 again. The startup check reports `ready-unverified-source` here, which is normal. See [what differs in Claude Code](guide.md#claude-code).

<a id="method-other-hosts"></a>

### H. Another host

| Host | Commands |
|---|---|
| Antigravity CLI | `agy plugin install FOLDER`, where `FOLDER` is the folder from method C or D |

Only installation and the startup check were tested on this host, not work on a real Figma file. See [tested hosts](../CONTRIBUTING.md#other-hosts).

<a id="after-install"></a>

### After you install

1. Check that the plugin is installed and enabled.

   ```sh
   codex plugin list
   ```

2. Set two variables for the commands on this page. Use the real `installedPath`.

   ```sh
   PLUGIN_ROOT="/path/from/installedPath"
   python3 -m venv "$HOME/.local/share/figma-flow/venv"
   PY="$HOME/.local/share/figma-flow/venv/bin/python"
   ```

   `python3` must be [3.13 or newer](#versions). Use exactly this folder: the plugin's commands look there for the packages when your `python3` does not have them.

3. Install the Python packages and check the bundled skills.

   ```sh
   "$PY" -m pip install -r "$PLUGIN_ROOT/requirements-optional.txt"
   "$PY" -B "$PLUGIN_ROOT/tools/skill_dependencies.py" --check
   ```

   The last command prints `"status": "ready"`.

4. **Start a new Codex chat.** An open chat does not load new skills. `$draftmaru` and `$figma-plugin-setup` are now available.

<a id="uninstall"></a>

### Uninstall

```sh
codex plugin remove draftmaru@draftmaru-local
codex plugin marketplace remove draftmaru-local
```

This removes the installed copy from Codex. It does not change your Figma workspace, the plugin entry in Figma Desktop, or any Figma file.

<a id="setup-prompt"></a>

### Let Codex do the installation

Paste this into a new Codex chat. Codex runs the commands. You do only the steps in Figma.

```text
Install Draftmaru from https://github.com/jonsoku-dev/draftmaru and connect it to Figma Desktop.
Follow docs/installation.md in that repository. Use method A unless I name another source.
First check for an existing install and workspace, and reuse them. Keep my existing plugin ID.
Run all terminal commands yourself. Use tools/quick_setup.py with --no-wait for the setup. Do not use Computer Use.
When a step must be done in Figma Desktop, tell me the exact menu and button, then wait for me.
Finish by reading one layer that I select, and show me its name, position and size.
```

<a id="register-workspace"></a>

## Connect Figma without Computer Use

The [setup command](#quick-setup) does the terminal steps of this section for you. Follow this section to do each step yourself.

Figma gives every development plugin its own ID. You create a temporary plugin to get an ID, build a private workspace with it, and register that workspace in Figma. You do this once per computer.

The steps show who acts. **Terminal** steps can be done by you or by Codex. **Figma** steps are always yours.

### Step 1. Check for an existing workspace (Terminal)

```sh
"$PY" -B "$PLUGIN_ROOT/tools/figma_control.py" setup-status
```

- `"already_configured": true`: you are set up. Go to [each work session](#each-session).
- `"next_action": "init-workspace"`: continue with step 2.
- Anything else: follow `guidance` and `next_command` in the output.

You can run this command at any time. It always names the next step.

<a id="plugin-id"></a>

### Step 2. Get a plugin ID (Figma)

You can skip this step: in step 3, use `--new-id` instead of `--id-from`. [Which ID to use](#plugin-id-choice)

1. Open **Figma Desktop** and open any Figma Design file.
2. Open the main menu at the top left. Select **Plugins → Development → New plugin…**.

3. Enter the name `Draftmaru ID`. Select **Figma design**, then **Next**.

4. Select **Custom UI**, then **Save as**.

5. Save it in a temporary folder, for example `~/Desktop/draftmaru-id`.

Figma writes a `manifest.json` with a numeric `id` in that folder. That ID is all you need from it. Do not run this plugin.

The positions are the same in every language. Menu names can differ between Figma versions. To change the language of Figma, select **?** at the bottom right, then **Change language…**.

| English | Japanese | Korean |
|---|---|---|
| Plugins → Development | プラグイン → 開発 | 플러그인 → 개발 |
| New plugin… | プラグインの新規作成… | 새 플러그인… |
| Import plugin from manifest… | マニフェストからプラグインをインポート… | 매니페스트에서 플러그인 가져오기… |
| Manage plugins in development | 開発中のプラグインを管理 | 개발 중인 플러그인 관리 |
| Figma design | Figmaデザイン | Figma Design |
| Custom UI | カスタムUI | 사용자 정의 UI |
| Next · Save as | 次へ · 名前を付けて保存 | 다음 · 다른 이름으로 저장 |

### Step 3. Create the private workspace (Terminal)

Choose a permanent folder outside every Git repository and shared folder. You will keep it for as long as you use Draftmaru.

```sh
WORKSPACE="$HOME/DraftmaruWorkspace"
ID_MANIFEST="/path/to/the/saved/folder/manifest.json"

"$PY" -B "$PLUGIN_ROOT/tools/figma_workspace.py" init --workspace "$WORKSPACE" --id-from "$ID_MANIFEST"
"$PY" -B "$PLUGIN_ROOT/tools/figma_control.py" enable --workspace "$WORKSPACE" --port 43180 --refresh
"$PY" -B "$PLUGIN_ROOT/tools/figma_workspace.py" remember --workspace "$WORKSPACE" --default
```

| Command | What it does | Expected output |
|---|---|---|
| `init` | Creates the workspace with your plugin ID. `--new-id` in place of `--id-from FILE` makes an ID on this computer. | `"manifest": ".../DraftmaruWorkspace/manifest.json"` |
| `enable` | Turns on the local connection and writes it into the plugin | `"enabled": true, "refreshed": true` |
| `remember` | Lets later chats find the workspace without a path | `"remembered": true` |

If another program uses port 43180, choose another free port.

To keep two workspaces apart in Figma's menu, add `--alias NAME` to `init`. The entry is then named `Draftmaru (NAME)`.

### Step 4. Register the workspace (Figma)

1. If you did step 2, select **Plugins → Development → Manage plugins in development**. Remove `Draftmaru ID` from the list. This prevents you from opening the wrong plugin later.
2. Select **Plugins → Development → Import plugin from manifest…**.
3. Choose `manifest.json` in your **workspace** folder, for example `~/DraftmaruWorkspace/manifest.json`. Then select **Open**.

   This dialog belongs to macOS, so it follows the language of macOS and not that of Figma. The button is **Open** (開く, 열기).

The Development menu now shows one entry named **Draftmaru**.

Register only this file. Do not choose a manifest inside the hidden `.generations` folder.

### Step 5. Start the local server (Terminal)

```sh
"$PY" -B "$PLUGIN_ROOT/tools/figma_control.py" serve --workspace "$WORKSPACE"
```

It prints `{"serving": true, "port": 43180}` and keeps running. Leave this terminal open and use another one for the next commands. To stop the server when you finish work, press Ctrl+C, or see [stop the server](#stop-server).

### Step 6. Open the plugin (Figma)

1. Open the Figma Design file you want to work on.
2. Select **Plugins → Development → Draftmaru**.
3. Wait until the panel shows that it is connected. Leave the panel open.

The panel only displays the file, page, selection and connection state. You make requests and approve work in Codex.

### Step 7. Check the connection (Terminal)

```sh
"$PY" -B "$PLUGIN_ROOT/tools/plugin_startup.py" require --figma-access allowed --workspace "$WORKSPACE"
```

Exit code 0 with `ready` or `ready-unverified-source` means that you can work. If the status is `blocked`, follow `next_action` and `guidance` in the output. See [startup check](#automatic-startup).

### Step 8. Read one layer as a test (Figma and Terminal)

1. In Figma, select one layer.
2. In the terminal, run:

   ```sh
   "$PY" -B "$PLUGIN_ROOT/tools/figma_control.py" first-read --workspace "$WORKSPACE"
   ```

3. The first run usually answers `"next_action": "reopen-same-plugin"`. Close the Draftmaru panel, open **Draftmaru** again on the same page, and check that the layer is still selected.
4. Run the `next_command` from the output.

`"state": "ok"` and exit code 0 mean that the setup works. Compare `node_id` and `absolute_bounding_box` with the layer in Figma. Exit code 2 means that one more action is needed. The output names it.

This test reads position and size only. It changes nothing in your file.

You can now delete the temporary folder from step 2. Back up the workspace folder, including its hidden files. Figma ties a plugin's saved data to its plugin ID, so a new workspace with another ID cannot read data written by the old one.

<a id="each-session"></a>

## Each work session

| Who | What |
|---|---|
| Codex or you | Keep the local server running on the computer with Figma Desktop. After a restart of the computer, run the [setup command](#quick-setup) again: it starts the server and shows the state. |
| You | Open **Draftmaru** in each Figma Design file you want to work on. |
| Codex | Runs the startup check, then does the work you ask for. |

When Codex prepares new work, the panel can ask you to reopen the plugin. Close the panel and open the same **Draftmaru** again.

The [usage guide](guide.md) explains what to ask for and how to review results.

<a id="stop-server"></a>

### Stop the server

Select **Stop server** on the setup page, or run:

```sh
"$PY" -B "$PLUGIN_ROOT/tools/figma_control.py" stop --workspace "$WORKSPACE"
```

| `state` | Meaning |
|---|---|
| `stopped` | The server is gone. |
| `not-running` | There was no server. |
| `busy` | Tasks are in progress, so the server still runs. The exit code is 2. Try again when they are done. |

Only the running program ends. A server of Figma Flow 2.5.0 or earlier does not know this command. Stop it with Ctrl+C in its terminal.

<a id="automatic-startup"></a>

## Startup check

Codex runs this check before it starts Draftmaru work:

```sh
"$PY" -B "$PLUGIN_ROOT/tools/plugin_startup.py" require --figma-access allowed --workspace "$WORKSPACE"
```

Pass `--figma-access allowed` only when the user allows Codex to connect to Figma. Without it, the check does not touch the workspace and Figma work stays blocked. Documentation and repair commands still work.

### What it checks

| Where you installed from | Files and version |
|---|---|
| The original repository | The files must match the latest stable release. When it is safe, the check installs a newer release and asks you to start a new chat. |
| The original, fixed with `--ref` | Stays on that version. The check reports a newer release in `latest_tag`. |
| A fork, ZIP, private repository, catalog, personal marketplace or another host | **No file or hash comparison.** You can change files, names and versions. Nothing is updated for you. |

These problems stop work everywhere:

| Problem | Fix |
|---|---|
| A file is missing from the install (`installed-files-missing`) | Reinstall the plugin. |
| Two copies of the plugin are enabled | [Remove the old one](#install-replacement). |
| Figma runs another version of the plugin than the one installed | Restart `serve` from the installed copy. Then reopen Draftmaru. |

### Results

| Status | Exit code | Meaning |
|---|---|---|
| `ready` | 0 | The install matches the original release, and Figma runs the current plugin. |
| `ready-unverified-source` | 0 | Everything works. The plugin did not come from the original's latest release. This is the normal result for forks, ZIP files and catalogs. |
| `blocked` | 1 | Work cannot start. Read `next_action`, `guidance` and `diagnostic`. |

When something fails, `diagnostic` gives the failed step (`stage`), the kind of error (`kind`) and the fix (`action`). `domain` and `retry_scope` tell you which part failed and what to retry. `lineage_summary` compares the release, the install, the server and the plugin in Figma.

### Other modes

| Command | Use |
|---|---|
| `check` | Reads the install state. Changes nothing. |
| `ensure` | Applies a safe update from the original repository. |
| `native` | Checks only the plugin that runs in Figma. |

`--strict-source` turns on the full comparison with the original release for any install. It is optional. See [release lineage](release-lineage.md).

<a id="canonical-checkout"></a>

### For maintainers: test an unreleased version

Maintainers of the original repository can test a commit before its release:

1. Put a separate Codex home, the registered folder and a test workspace under `.figma-flow` in the checkout.
2. Set `FIGMA_FLOW_CANONICAL_CHECKOUT` to the clean checkout and `FIGMA_FLOW_REVIEW_REVISION` to the full commit SHA. The commit must contain the current remote `main` and the latest stable tag.
3. In the separate Codex home, create `figma-flow-review.json` with `checkout`, `workspace`, `revision` and `file_sha256`. The last value is the SHA-256 of the test file's key. Make the file and its folder readable only by you.
4. Keep both variables set for every tool and for `serve`. Then run `require`. The status is `review-ready`.

Review the commit again when the commit or the test file changes. Remove both variables before normal use.

If you registered a folder that contains only the Git archive of a stable tag, set `FIGMA_FLOW_CANONICAL_CHECKOUT` to a clean checkout of the original. The check then treats the folder as a `canonical-release`.

<a id="updates"></a>

## Update or roll back

Finish running work before you update. Read the [changelog](../CHANGELOG.md) for changes that affect you.

The version is in four places on your computer: the plugin in Codex, the plugin code in your workspace, the running server, and the panel that is open in Figma. All four must match.

### Update everything with one command

```sh
python3 -B PLUGIN_ROOT/tools/quick_setup.py --update
```

It installs the newest version from the marketplace you used, updates the Python packages, refreshes all your registered workspaces, and restarts their servers when no task is in progress. It also makes your prepared tasks again for the new version, so you reopen the panel in Figma only once. The setup page tells you when. Your plugin ID, workspace and registration stay the same.

- With a fixed version (method B), the command stays on that version.
- With a clone, ZIP or personal file (methods C, D and E), bring the folder to the new version first. The command then installs it from that folder.
- The startup check can also update an install from a clone without changes of your own. Your folder is then no longer its source, and the command installs the newest release of the original repository. To use your folder again, [uninstall](#uninstall) and install with method C.
- The startup check can update a method A install on its own. Run `quick_setup.py --all-workspaces` afterwards to bring the other three places to the same version. If the check does this while the setup page is open, the setup goes on with the new version by itself.
- Figma Flow 2.x is the same product under its earlier name. [Move from Figma Flow](#from-figma-flow)
- If a prepared task cannot be made again, for example because its input file is gone, the command names it and goes on. That task does not run until you prepare it again. Everything else works.

To do the steps yourself, continue here.

### 1. Install the new version in Codex

| Method | Commands |
|---|---|
| A. GitHub marketplace | `codex plugin marketplace upgrade draftmaru-local`, then `codex plugin add draftmaru@draftmaru-local --json`. If you still get the earlier version, the startup check has updated this install before and fixed it to that release: use the [one command](#updates). It follows new releases again. |
| B. Fixed version | [Uninstall](#uninstall), then install again with the new `--ref` |
| C. Local clone | `git fetch --tags`, `git checkout vX.Y.Z`, then `codex plugin add draftmaru@draftmaru-local --json`. If you still get the earlier version, the startup check has updated this install before: use the [one command](#updates). |
| D or E. ZIP or personal file | Replace the folder with the new one, then run the same `codex plugin add` command |
| F. Team catalog | Change `ref` in the catalog, then use the commands of method A with your catalog's name |

Set `PLUGIN_ROOT` to the new `installedPath`. Start a new Codex chat.

### 2. Update the workspace

1. [Stop the running server](#stop-server). The old server stays in memory until you stop it.
2. Refresh the workspace and start the server from the new install.

   ```sh
   "$PY" -B "$PLUGIN_ROOT/tools/figma_workspace.py" refresh --workspace "$WORKSPACE"
   "$PY" -B "$PLUGIN_ROOT/tools/figma_control.py" serve --workspace "$WORKSPACE"
   ```

3. In Figma, close the panel and open the same **Draftmaru** again. Do not register it again.
4. Run the [startup check](#automatic-startup).

Your plugin ID, workspace and registration in Figma stay the same. To replace a prepared task with changed input, pass its current revision from `figma_workspace.py list` as `--replace-expected REVISION`.

### Roll back

1. Copy the whole workspace folder, including hidden files, **before** you update. That copy is your way back.
2. If the new version fails, stop `serve` and install the old version with method B, C or D. To go back to 2.x, use [these steps](#back-to-2x) instead.
3. Put the workspace copy back, and start `serve` from the old install.
4. Reopen Draftmaru and run the startup check.

Rolling back does not change your Figma pages. If a write ended with an uncertain result, read the page again before you repeat it.

If the startup check updated a method A install and you now want to stay on one version, move the folder `~/.local/state/draftmaru/plugin-updates` elsewhere before you register the tag with `--ref`. If you set `XDG_STATE_HOME`, the folder is under that path. Otherwise the check treats the version as its own choice and keeps updating it.

<a id="from-figma-flow"></a>

### Move from Figma Flow 2.x

Version 3.0.0 has a new name, a new repository and new install commands. Codex sees it as another plugin, so 2.x does not update to it by itself. Your workspace, plugin ID, settings and Figma files stay.

1. Finish running work. Copy your workspace folder if you may want to go back.
2. Run the setup command. It installs Draftmaru, removes the plugin `figma-flow` from Codex, brings your registered workspaces to the new version and restarts their servers. Your default workspace gets a server if it has none.

   ```sh
   curl -fsSL https://raw.githubusercontent.com/jonsoku-dev/draftmaru/main/install.sh | sh -s -- --all-workspaces
   ```

   A workspace in another folder that is not registered needs `--workspace FOLDER`. The server of 2.5.0 or earlier does not stop by itself: stop it first with Ctrl+C in its terminal.
3. In Figma, close the panel. Open the entry again. It is now named **Draftmaru**. If the menu still shows the earlier name, restart Figma Desktop.
4. In Codex, start a new chat and write `$draftmaru` where you wrote `$figma-flow`.

If you install by hand, remove the earlier plugin with `codex plugin remove figma-flow@MARKETPLACE`. In Codex, the startup check stops while both are on and shows this command. The earlier marketplace may stay in Codex. To remove it as well, use `codex plugin marketplace remove figma-flow-local`.

In Claude Code, remove the earlier plugin yourself, because no check does it: `claude plugin uninstall figma-flow@figma-flow-local`. Then install Draftmaru with [method G](#method-claude-code) and run `quick_setup.py --skip-install --all-workspaces`. In another host, use its own command to remove the earlier plugin.

These names stay the same, so that saved work keeps working: the folders `~/.config/figma-flow` and `~/.local/share/figma-flow`, the environment variables that start with `FIGMA_FLOW_`, the names of metrics, and the identifiers inside saved files and Figma layers.

<a id="back-to-2x"></a>

#### Go back to 2.x

1. Stop the local server with `python3 -B PLUGIN_ROOT/tools/figma_control.py stop --workspace WORKSPACE`.
2. Remove Draftmaru: `codex plugin remove draftmaru@draftmaru-local`. If `codex plugin marketplace list` still shows `figma-flow-local`, remove it too: `codex plugin marketplace remove figma-flow-local`.
3. Put the copy of your workspace back in the same place. 2.x does not open a workspace that Draftmaru has refreshed. If you have no copy, go on: step 4 makes a new workspace.
4. Install 2.7.1, the last release of 2.x. [The earlier repository](https://github.com/jonsoku-dev/figma-flow) is archived, so it gets no changes, but it stays public.

   ```sh
   curl -fsSL https://raw.githubusercontent.com/jonsoku-dev/figma-flow/v2.7.1/install.sh | sh
   ```

   Without a copy, end this command with `| sh -s -- --workspace NEW_FOLDER` and import the manifest of the new folder in Figma. Then make it the default: `python3 -B PLUGIN_ROOT/tools/figma_workspace.py remember --workspace NEW_FOLDER --default`. `PLUGIN_ROOT` is now the folder of 2.7.1, which the setup prints. Your Figma files stay.

<a id="retire-tasks"></a>

### Retire old tasks

An old prepared task can block a refresh after its source changed. Take its key and revision from `figma_workspace.py list`, and write them to a file:

```json
{"schema":"figma-flow-workspace-retirement-v1","tasks":[{"key":"obsolete-review","revision":"CURRENT_REVISION_SHA256"}]}
```

```sh
"$PY" -B "$PLUGIN_ROOT/tools/figma_workspace.py" retire --workspace "$WORKSPACE" --tasks "$RETIRE_SELECTION"
```

The task leaves the active list. Its files stay, and a recovery record is kept in the hidden `.retired` folder. Your design does not change.

<a id="install-replacement"></a>

## Remove old installs

Codex should have one enabled Draftmaru. Figma's Development menu should have one Draftmaru entry for your workspace.

1. **List what you have.**

   ```sh
   codex plugin marketplace list
   codex plugin list
   "$PY" -B "$PLUGIN_ROOT/tools/figma_control.py" setup-status
   ```

   In Figma, look at **Plugins → Development**.

2. **Decide what to remove.**

   | Item | Action |
   |---|---|
   | The install you want to use, and `WORKSPACE/manifest.json` in Figma | Keep |
   | A `draftmaru` install from another marketplace | Remove from Codex |
   | `Draftmaru ID` or a second entry with the same name in Figma | Remove from the Development menu |
   | Workspace folders, backups and `.generations` | Keep |
   | A plugin with another ID that still owns data in your documents | Keep. Only the original ID can read that data. |

3. **Remove the old Codex install.** Copy its source first if you may need it again.

   ```sh
   codex plugin remove "draftmaru@OLD_MARKETPLACE"
   codex plugin marketplace remove OLD_MARKETPLACE
   ```

   Skip the second command if that marketplace also provides other plugins. Do not delete the plugin cache by hand.

4. **Check what runs now.** Restart `serve` from the install you kept, reopen Draftmaru, and run:

   ```sh
   "$PY" -B "$PLUGIN_ROOT/tools/plugin_startup.py" native --workspace "$WORKSPACE" --figma-access allowed --read-only
   ```

   `"loaded": "current-self-reported"` and `"server_online": true` mean that Figma runs the version you installed.

<a id="environment"></a>

## Node, Python and company npm

<a id="versions"></a>

### Supported versions

Draftmaru accepts a range of versions. It names a version only when something fails with it.

| Program | Accepted | Known to fail | Tested |
|---|---|---|---|
| Python | 3.13 or newer | 3.14.1 | 3.13 and 3.15 |
| Codex CLI | 0.139.0 or newer | | 0.177.4 |
| Codex CLI, for messages into an open chat | 0.149.0 or newer, and 0.166.0 or newer to resume the chat | | 0.177.4 |
| Node.js, only to build or test web code | 24.20 or newer in version 24, or 26.6 or newer | Earlier versions | 24.20 and 26 |

- **Your `python3` is another version.** Nothing to do after the setup. The commands that you or Codex run find the Python of the setup by themselves. This also works with the old Python of macOS.
- **You update or remove Python.** Run the [setup command](#quick-setup) again. It repairs its own environment.
- **You have two Codex programs.** The first one on your `PATH` counts. When a Codex command fails, the setup shows its version and place. `codex update` brings it up to date.
- **The parts of Draftmaru have different versions.** The plugin, your workspace, the local server and the panel must be the same version, because an older part must not change your design. The panel and `setup-status` name the old part, and [one command](#updates) brings all of them together.

The automatic tests of this repository use fixed versions, so that a result can be repeated. You do not need those.

**Python.** Use the environment from [after you install](#after-install). Always pass `-B`. Without it, Python writes cache files into the install, and the startup check for an install from the original repository reports `generated-bytecode`.

**Node.** Any version from the table works. With nvm, `nvm use` in the clone picks the newest version 26 that you have.

**npm.** You need npm only to change the panel or the documentation site. The repository root has no `package.json`, so do not run npm there.

```sh
npm --prefix panel-ui ci --ignore-scripts
```

### Company npm registry

Skip this section if the public registry works for you. Ask your administrator for the full HTTPS URL, and ask whether it mirrors all packages or serves one `@scope`.

```sh
# A mirror of all packages:
npm --prefix panel-ui config set --location=project registry "$REGISTRY_URL"
# Or one scope only:
npm --prefix panel-ui config set --location=project "$REGISTRY_SCOPE:registry" "$REGISTRY_URL"

npm login --registry="$REGISTRY_URL"
npm ping --registry="$REGISTRY_URL"
```

- npm reads `panel-ui/.npmrc`, not a file in the repository root. Back up an existing file first. To build the documentation site, repeat the setting for `docs/site`.
- Never put a token or password in `.npmrc` of the project, in a command, in a prompt or in Git.
- For a company certificate, run `npm config set cafile "/path/to/company-ca.pem" --location=user`. Do not turn off TLS checks.
- Do not edit the lockfiles. npm replaces the public registry address with your mirror when it downloads.

To change a dependency, edit `package.json` and update the lockfile against the public registry. Commit both files.

```sh
npm --prefix panel-ui install --package-lock-only --ignore-scripts --registry=https://registry.npmjs.org
```

<a id="private-distribution"></a>

## Private distribution in a company

You need no permission from the original, and you do not have to follow its versions. Keep the license notices and use your own name. [What to ship](../CONTRIBUTING.md#forks) · [Terms of Figma](../CONTRIBUTING.md#figma-terms) · [What the plugin sends](../PRIVACY.md)

1. Create an empty private repository. A GitHub fork of a public repository cannot be private.
2. Before you push, check for private data.

   ```sh
   python3 -B tools/publish_guard.py tree
   ```

   Never publish a workspace folder, Figma read results, tokens or customer designs.

3. Push the release you want to distribute. Confirm that the repository is private.

   ```sh
   gh repo view OWNER/REPO --json nameWithOwner,visibility,url
   ```

4. On each computer, sign in to Git with access to that repository. A GitHub connector or `gh` login does not always give `git` access.
5. Install with method A, B or C and your repository's URL. To offer it next to other plugins, use method F.

To send an update, push the new version. Each person then follows [update or roll back](#updates).

<a id="troubleshooting"></a>

## Troubleshooting

Run the [setup command](#quick-setup) again. Its page says what is wrong and gives you prompts for Codex. In a terminal or a chat, start with `setup-status`, which names the next step for most problems.

| What you see | What to do |
|---|---|
| `marketplace 'draftmaru-local' is already added from a different source` | [Uninstall](#uninstall) the earlier one, then add the new source. |
| Codex does not know `$draftmaru` | Check `codex plugin list` for `installed, enabled`. Then start a new chat. |
| `codex plugin marketplace add` finds no marketplace | Register the folder that contains `plugin.json` and `.agents`. |
| `installed-files-missing` | Reinstall the plugin with the `codex plugin add` command of your method. |
| **Import plugin from manifest…** is missing | You are in the browser. Use Figma Desktop and open a Design file first. |
| Figma reports a manifest error | Import `WORKSPACE/manifest.json`, not the temporary template and not a file in `.generations`. |
| The panel says that the control setting is not applied | You opened the temporary template, or `enable --refresh` did not run. Run it, then reopen Draftmaru. |
| The panel cannot reach the server | Start `serve` on the same computer as Figma Desktop. Check that the port matches `setup-status`. |
| `resolve-port-conflict` | Another program uses the port. Stop it, or run the [setup command](#quick-setup) with another `--port`. By hand: `figma_control.py enable` with the new `--port` and `--refresh`, then `serve`. Your plugin ID stays. Reopen the panel in Figma. |
| `restart-serve`, or the panel says that the server is from an earlier version | Run the [setup command](#quick-setup) again. It stops the old server when no task is in progress and starts the current one. Stop a server of Figma Flow 2.5.0 or earlier with Ctrl+C in its terminal first. You can leave the panel open. |
| `Python 3.13 or newer is needed` | Install one from [python.org](https://www.python.org/downloads/), or with `uv python install 3.13` if you use uv. Then run the setup command. |
| `Codex … is too old` | Run `codex update`. If the version stays the same, another Codex comes first on your `PATH`. |
| The panel asks you to reopen the plugin | Close the panel and open the same **Draftmaru**. Do not register it again. |
| `first-read` answers `choose-target-page` | The plugin is open on several pages. Pass `--file-key` and `--page-id` from its `sessions` list. |
| `first-read` answers `select-one-node` | Select exactly one layer and run it again. |
| Windows: the command stops | Use WSL2. See [Windows](#windows). |

For problems during design work, see the [usage guide](guide.md).

## References

- [Codex plugins](https://developers.openai.com/codex/plugins) and [plugin marketplaces](https://developers.openai.com/codex/plugins/build)
- [Create a Figma plugin for development](https://help.figma.com/hc/en-us/articles/360042786733) and the [Figma plugin quickstart](https://developers.figma.com/docs/plugins/plugin-quickstart-guide/)
- [npm configuration files](https://docs.npmjs.com/files/npmrc/)
