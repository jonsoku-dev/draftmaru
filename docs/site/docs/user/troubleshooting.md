---
title: Troubleshooting
slug: /user/troubleshooting
sidebar_position: 4
description: Fix the control server, the Figma registration, an old panel and uncertain results.
---

When something is wrong, the pet in the panel tells you what to do. Select **Copy message** and paste it into Codex. Codex checks the problem and continues the recovery.

**Connection details** in the panel shows the plugin ID, port, generation and last check. If you tell Codex the step and the error text, it can find the cause with `setup-status`, `sessions` and `status`.

| What you see | What to do |
| --- | --- |
| The connection is not set up yet | Check that you did not open the temporary plugin that only gave you an ID. Open the plugin registered from your private workspace. If the message stays, ask Codex to check its settings. |
| The connection server is not running | Ask Codex whether `serve` runs for this workspace on the computer that runs Figma Desktop, and whether its port matches the panel. |
| An error happened inside the plugin | Close the window and open Draftmaru again. The error text is under **Connection details**. If the message stays, send the copied message to Codex. |
| The connection details do not match | Ask Codex to find the right workspace with `setup-status`. Run `enable --refresh` only if the settings are out of date. Then reopen the same plugin. |
| Draftmaru was updated | Close the plugin and open the same one again on the same page. |
| The file or page changed during the work | Check the file, page and selection in the panel. Tell Codex the right target. Close extra panels for the same page. |
| Some items failed, or the result is not confirmed | Check the final state and the receipt by task ID. If a write is not confirmed, read the current page before you repeat it. |

For problems with the installation, see the [installation guide](https://github.com/jonsoku-dev/draftmaru/blob/main/docs/installation.md).

## Text overlaps or is misaligned {#text-layout-issues}

Fonts in Figma can be wider or taller than in the browser. When you import a web page, Draftmaru moves text to make room. It changes positions, not letters or font size. If 4 px is not enough, it removes the overlap inside the parent frame and reports `text_misaligned`. If there is no room, it keeps the overlap as small as possible and reports `text_overlap`. Both cases leave a `reason` in `layout_drifts`.

1. Find the `reason` and `element_id` in `layout_drifts` in the receipt.
2. Run `inspect-flow --require-text-geometry` and the HTML report on the readback. They name the elements and the failure: `text_misaligned`, `text_overlap` or `text_overflow`.
3. Fix the web source and capture it again. Change the column width or spacing, use an installed font, or remove `font-feature-settings: "palt"` and negative `word-spacing`, which Figma does not apply. Or fix the text in Figma and run `read` again. A frame that you edited by hand stays as it is when you apply again.

[Text layout during generation](https://github.com/jonsoku-dev/draftmaru/blob/main/docs/guide.md#generation-text-layout)

## Check the first read after an update {#verify-after-update}

1. Before you update, check for work that still runs or has no confirmed result.
2. Ask Codex to keep a copy of the old install and your workspace, and to remove only the copy that was replaced.
3. Start the control server from the new install and open the same registered plugin.
4. Check that the version, implementation and generation in the panel match the new install. Then read one layer.

[Replace an install or roll back](https://github.com/jonsoku-dev/draftmaru/blob/main/docs/installation.md#install-replacement)

In a public issue, give the version, the step that failed, what you expected and the error. Do not post file keys, invitation links, workspace credentials or receipts.
