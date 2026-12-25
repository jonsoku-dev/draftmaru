---
title: Quickstart
slug: /user/quickstart
sidebar_position: 2
description: Install Draftmaru, register it in Figma once and do a first task on your own work.
---

At the end of this page, Codex has done a first task for your own work and read one layer in your Figma file.

You need Codex or Claude Code, and Figma Desktop, on the same computer, and a Figma Design file that you can edit. You also need Python 3.13 or newer, and macOS or Linux. For Windows, see [Windows](https://github.com/jonsoku-dev/draftmaru/blob/main/docs/installation.md#windows).

This page describes v{{PLUGIN_VERSION}}. [All releases](https://github.com/jonsoku-dev/draftmaru/releases)

## Set up in one command {#quick-setup}

This command is for Codex. In Claude Code, enter `/plugin install draftmaru --marketplace jonsoku-dev/draftmaru`, start a new session and ask Claude to connect Draftmaru to Figma. [Details for Claude Code](https://github.com/jonsoku-dev/draftmaru/blob/main/docs/installation.md#method-claude-code)

```sh
curl -fsSL https://raw.githubusercontent.com/jonsoku-dev/draftmaru/main/install.sh | sh
```

The command installs the plugin, prepares your workspace and starts the local server. A page in your browser shows what is connected. It tells you when to import and open the plugin in Figma, and gives you prompts for Codex if a step is stuck. Then continue with **Try it on your own work** below. [Options and details](https://github.com/jonsoku-dev/draftmaru/blob/main/docs/installation.md#quick-setup)

To do the steps one by one, continue here.

## Install from a marketplace {#install-with-codex}

1. Register the marketplace and install the plugin.

   ```sh
   codex plugin marketplace add jonsoku-dev/draftmaru
   codex plugin add draftmaru@draftmaru-local --json
   ```

2. Note the `installedPath` in the output. This is the copy that Codex runs.
3. Start a new Codex conversation and call **$figma-plugin-setup**. Codex prepares the workspace and tells you which steps to do in Figma.

You can also ask Codex to do steps 1 and 2:

> Install the latest Draftmaru from the marketplace registered on this computer. Check the installed path and my existing workspace, then tell me what to do in Figma.

To install from a clone, a ZIP file, a fork or your company's marketplace, see the [installation guide](https://github.com/jonsoku-dev/draftmaru/blob/main/docs/installation.md#install). To publish your own version, see [forks](https://github.com/jonsoku-dev/draftmaru/blob/main/CONTRIBUTING.md#forks).

## Register the plugin once {#register-once}

You do these steps yourself. They do not need Computer Use or the official Figma MCP server.

1. Get a plugin ID. In a Design file in Figma Desktop, choose **Plugins → Development → New plugin…**. Select **Figma Design** and **Custom UI**. Use a name such as `Draftmaru ID` and save it in a temporary folder.
2. Give Codex the path of the `manifest.json` in that folder. Codex creates your private workspace with that ID. The workspace has its own `manifest.json`.
3. Choose **Plugins → Development → Import plugin from manifest…** and select the `manifest.json` in the private workspace. Remove the temporary plugin from the development menu.

Keep this one registration. Updates use the same ID and path. To update the plugin, the workspace and the server together, see [updates](https://github.com/jonsoku-dev/draftmaru/blob/main/docs/installation.md#updates).

For the full steps, see [register your workspace](https://github.com/jonsoku-dev/draftmaru/blob/main/docs/installation.md#register-workspace).

## Try it on your own work {#first-task}

Open Codex in the folder of your project and ask:

```text
$draftmaru Look at what I am working on and suggest a first task.
```

Codex looks at the project and at your recent chats about it, on your computer, and offers up to three tasks. Nothing changes until you choose one. If you have no project, ask for a web page instead:

```text
$draftmaru Put this web page into Figma so that I can edit it: https://example.com
```

[What is read](https://github.com/jonsoku-dev/draftmaru/blob/main/PRIVACY.md)

## Read the selected layer {#first-read}

In each session, Codex keeps the control server running and you open **Draftmaru** once in the Design tab.

1. Open **Draftmaru** on the page and select one layer. Check the file, page and selection in the panel.
2. Ask Codex for the first read. When Codex tells you that the read is prepared, close the panel and open the same **Draftmaru** again on the same page.
3. Codex runs `first-read` again. Wait for `state: ok` and a readback file. Compare `node_id` and `absolute_bounding_box` with your layer.

The first read covers only the position and size of the layer.

If Codex finds another file or page, name the one you want. If the connection does not become normal, see [Troubleshooting](./troubleshooting.md).

Codex runs a [startup check](https://github.com/jonsoku-dev/draftmaru/blob/main/docs/installation.md#automatic-startup) before each job. An install from the original repository must match its latest stable release. A fork, a ZIP copy or another marketplace is not compared with a release. The check stops work only when an installed file is missing, two copies are enabled, or the plugin running in Figma does not match the installed version. The docs always open.

## The pixel studio {#work-with-cats}

The panel shows a pixel studio with a cat. It reports the connection and the work. You still ask and approve in Codex.

- Select the laptop or the status at the top left to see the connection details. The folder on the right shows the current file, page and selection.
- Open the paw menu to choose a cat. You can rename it. The name stays on this device.
- Under **Settings → Rooms & skins**, choose one of six rooms. **Import** loads a pet, room or skin ZIP. **Remove skin** brings the room back.
- Pet the cat, or select the yarn ball or the cushion. Turn motion and speech bubbles off in **Settings**. There is no sound.
- To make your own pet or room, call `$draftmaru-pet` or `$draftmaru-skin` in Codex. Keep the ZIP to move it to another device.
