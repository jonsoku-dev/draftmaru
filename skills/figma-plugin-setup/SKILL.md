---
name: figma-plugin-setup
description: Install, verify, recover, or update the Draftmaru plugin, workspace connection, npm/browser environment, and requested mobile/web verification targets without duplicate plugin registration. Use for setup requests in any language.
---

# Install, connect and update Draftmaru

Answer the user in the language that the user writes in. [docs/installation.md](../../docs/installation.md) has every installation method and the full steps. This skill tells you which steps to take and when to stop. Always run Python with `-B`, also when the documents show only the name of a `.py` file. Without it, Python leaves cache files in the installed plugin and the startup check blocks.

No step needs Computer Use. You run the commands. The user does the few clicks inside Figma Desktop: create the plugin ID, import one manifest, and open the plugin. Tell the user exactly which menu to open, then wait for the result.

## Core rules

1. **Read the state first.** Run `python3 -B tools/figma_control.py setup-status` before you ask the user to register a workspace. If it returns `already_configured: true`, do not repeat the Custom UI template, `init`, the `manifest.json` import or `enable`. Do only the one step in `next_action`.
2. **Pass the startup check.** Before product work with an allowed Figma connection, pass `python3 -B "$PLUGIN_ROOT/tools/plugin_startup.py" require --figma-access allowed --workspace "$WORKSPACE"` from the actual installation ([startup check](../../docs/installation.md#automatic-startup)). `ready-unverified-source` exits with 0. It is the normal result for a fork, a ZIP copy, a private repository, another marketplace or another host. Continue as it is. Do not compare hashes or versions with the original repository.
3. **Set up once, use every session, keep the ID.** Figma ties `private plugin data` to the plugin ID that wrote it, so never swap in another ID. The panel is a passive viewer. Requests and approvals stay in the conversation.
4. **No installation or change without permission.** Check only the target that the user asked for. Pass `--prepare` only when the user delegated the preparation. Do not set a company npm registry, overwrite an existing clone or replace a global skill on your own.

## Where to read

| Situation | Document |
|---|---|
| First installation, clone, ZIP, other marketplace, first real read | [Install](../../docs/installation.md#install), [setup prompt](../../docs/installation.md#setup-prompt), [register the workspace](../../docs/installation.md#register-workspace) |
| Checkout of the original, unreleased candidate, replacing an old install | [Original checkout](../../docs/installation.md#canonical-checkout), [remove old installs](../../docs/installation.md#install-replacement) |
| Private repository, company npm, versions | [Private distribution](../../docs/installation.md#private-distribution), [environment](../../docs/installation.md#environment) |
| Bundled skill check, Playwright access | [Dependencies](../draftmaru/references/skill-dependencies.md), [browser access](../draftmaru/references/browser-access.md) |
| Web, iOS or Android run review | [Run review](../../docs/guide.md#platform-review) |
| Update, rollback | [Updates](../../docs/installation.md#updates) |

## The shortest path

`python3 -B "$PLUGIN_ROOT/tools/quick_setup.py" --no-wait` does every terminal step of the first setup and reuses what exists. Read its exit code:

- **0**: ready. The startup check passed.
- **2**: the user must act in Figma Desktop. Pass on the exact menu and file from the output, wait, then run the command again.
- **1**: a problem. Read the message, fix the cause, then run it again.

Add `--update` when the user asks for an update. It installs the newest version from the same marketplace, refreshes the workspace and restarts the server, so that all of them have one version. Tell the user to reopen the panel in Figma.

After the first setup is ready, do not stop there. [Suggest a first task](../draftmaru/references/first-task.md) from the present work of the user.

Without `--no-wait` the command opens a page with the state in the user's browser and keeps running. Offer it to a user who wants to watch the state. They run it in their own terminal. To end the local server, run `figma_control.py stop --workspace "$WORKSPACE"`. It refuses while a task is in progress.

Use the procedure below when the user wants single steps, or when the command cannot be used.

## Procedure

### 1. Read the current state

- Run `figma_control.py setup-status`. Read the existing `workspaces.json`, the sessions (`connected_sessions`) and the profile. If `ready_for_work: true`, go straight to the startup check.
- For a run review, probe only the requested target. "Only check whether iOS is ready" means `python3 -B tools/platform_setup.py ios`. Do not require a mobile SDK for ordinary design or document work.
- If the startup check returns a `diagnostic`, find the cause from its `stage` and `kind`, fix it, and run `check` again. For `recover-registration`, first locate the existing registration and its full recovery copy. Do not overwrite an old ID.

### 2. Install the plugin and its dependencies

- **Codex.** Run `codex plugin marketplace add <source> --json`, then `codex plugin add draftmaru@<name> --json`. Read the real `installedPath` from the result and compare its two manifests. Then run `python3 -B tools/skill_dependencies.py --check` there. Do not ask for global skills from another computer. If the new skill is not loaded in this chat, give the user a prompt to continue in a new chat, with the installation path, version and next step.
- **Claude Code or another host.** Install with that host's commands. For Claude Code: `claude plugin marketplace add <source>`, then `claude plugin install draftmaru@<name>`. Then run `tools/quick_setup.py --skip-install` from the installed folder. The startup check works without `codex`. See the [hosts that were tried](../../CONTRIBUTING.md#other-hosts).
- **Node and Python.** Compare the versions with the [supported versions](../../docs/installation.md#versions). They are ranges, so do not ask for one exact version. The repository root has no `package.json`, so do not run npm there. The setup command installs `requirements-optional.txt` in its own environment, and the commands of the plugin find it when `python3` is too old or has no packages.
- **Windows.** Use WSL2: [Windows](../../docs/installation.md#windows). Say that nobody has confirmed it on a real Windows computer yet.
- **Company npm registry.** Ask the user for the URL and the `@scope`. The URL must be HTTPS with a valid host and no control characters. Then edit `panel-ui/.npmrc`, and keep its comments and a backup. Do not change the committed `package-lock.json`. Install with `npm --prefix panel-ui ci --ignore-scripts`.
- **Browser review.** Only on request, configure the allowed origins and the official Playwright MCP `--config` in the current project.

### 3. Register once, then use it in each session

- **Once per computer:**
  1. The user creates a plugin in Figma Desktop to get an ID. This makes a temporary `Custom UI` template folder. To skip this, use `--new-id` in the next step.
  2. You run `figma_workspace.py init --workspace DIR --id-from TEMPLATE/manifest.json`, or `--new-id` instead of `--id-from`.
  3. You run `figma_control.py enable --workspace DIR --port 43180 --refresh`.
  4. The user removes the temporary template from the development list and imports only `WORKSPACE/manifest.json`.
  5. To find the workspace without a path in later chats, run `figma_workspace.py remember --workspace DIR`. Add `--default` to make it the default.
- **Each session:** check `setup-status`, keep `serve` running, and ask the user to open `Draftmaru` once in the Figma tab. Then run `require`, `context` and `profile get`, and start the work.
- **After a change:** run `prepare` or `refresh`. If the running revision is older, ask the user to close the window and open the same plugin once more. For `restart-serve`, run the command that `setup-status` gives. It restarts only the server, and the panel can stay open.

### 4. Update, recover and remove duplicates

1. Record the old version, the source ref and the path registered in Figma. Do not rely on a removable install cache as the only rollback copy.
2. Prepare the new release in a separate clone. Refresh the marketplace, reinstall, and check the version, source and skills that are now installed.
3. Update the existing workspace with `prepare`, using the same ID and task key. Pin the current revision with `--replace-expected`. Open the window again if needed. Prepare paired sync with `--paired-state` and the same ID only if it is in use. Do not use `--prior-sync` for an ordinary update.
4. Remove only the duplicate registration that was replaced. Verify with a new actual readback. If that fails, go back to the complete previous package.

## Command examples

```sh
# 1. Read the existing workspace first (never repeat the first registration)
python3 -B tools/figma_control.py setup-status

# 2. Read-only check of the requested platform
python3 -B tools/platform_setup.py ios

# 3. Startup check of the actual installation, and its dependencies
python3 -B "$PLUGIN_ROOT/tools/plugin_startup.py" require --figma-access allowed --workspace "$WORKSPACE"
python3 -B "$PLUGIN_ROOT/tools/skill_dependencies.py" --check
```

## Report checklist

- [ ] Report the source, version and installation path, the environment, the fixed manifest and task key, the commands and exit codes, whether an actual readback was verified, and what the user still has to do.
- [ ] If you ran only tests or a build, say that a real Figma run is unverified. Do not include credentials or pairing state files.
