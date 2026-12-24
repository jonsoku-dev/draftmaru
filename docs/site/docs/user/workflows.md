---
title: Ask Codex for work
slug: /user/workflows
sidebar_position: 3
description: Ask for reads, designs and exports, watch changes and check what was applied.
---

## Name the target and the limits {#scope-and-targets}

Open **Draftmaru** in the Design tab and select the layers. In your request, name the file, the page, and what Codex may read or change. If several Design files are open, Codex picks the one that you name. Work in one file runs one job at a time.

| Goal | Example request |
| --- | --- |
| Check the selected layer | "Read the position and size of the selected button on the Login page of the onboarding file. Do not change anything." |
| Make one design | "Make one booking confirmation screen with this design system. Confirm the file and page first. Then show me the frame and its screen specification." |
| Compare directions | "Compare two booking confirmation screens from the same brief. Show me the review and the candidate IDs. Prepare the final work after I pick one." |
| Export assets | "Export only the selected card on this page as PNG. Check the size of each file. I will choose which app images to replace after I see the comparison." |

If your direction is clear, Codex makes one design. If you ask for a comparison, Codex shows the candidates and waits for your choice. To change what Codex may write, name the new target. Your permissions in the Figma file still apply. [Asset exchange](https://github.com/jonsoku-dev/draftmaru/blob/main/docs/asset-exchange.md)

## Watch changes on the current page {#watch-live-changes}

> Watch the Design page I have open. Read each changed property again and show me a graph preview. Tell me in this conversation. Do not change local files until I ask.

Keep the page, the panel, the control server and the watcher open. An event records which layer and which properties changed, not the new values. Codex reads the values again with a signed read.

Notices in the conversation contain the number of changes, a limited list of property names and the path of a local receipt. `queued` means that the queue accepted the notice, not that Codex read it. In Claude Code, the state is `printed`.

Changes can be missed when the connection drops or the page changes. Read the current values again and check the preview. When you finish, ask Codex to stop and check that the state is `stopped`. [Live change contract](https://github.com/jonsoku-dev/draftmaru/blob/main/specs/live-change-sync/spec.md)

## Check results and receipts {#check-results-and-receipts}

Ask Codex for the **task ID, the final state and the readback**. An accepted task has no result yet. In an asset job, single items can fail, so check the state of each item. A finished task does not mean that the design is approved or that it matches the web page. Check those separately.

After you import a web page, look for a `reason` in `layout_drifts` in the receipt. Then run `inspect-flow --require-text-geometry` on the readback to find text that overlaps, is misaligned or overflows. [Text layout during generation](https://github.com/jonsoku-dev/draftmaru/blob/main/docs/guide.md#generation-text-layout)

:::caution
If a canvas write is `uncertain`, read the current page before you send it again. Find out what was applied, and keep the receipt and the task ID.
:::

## Compare devices with the design {#multi-device-verify}

Compare a Figma Design frame with an app in iOS Simulator, Android Emulator or a loopback WebView.

1. Run `figma_feature.py route "device farm"` or `figma_feature.py route "design device diff"` to see the steps.
2. Check the target matrix and its approval hash. The run needs that hash.
3. Review the comparison of tokens and type, layout and touch targets, and the image with system bars masked. The results can appear on the canvas as `[Draftmaru · Device Verify]` without changing your design.
4. Sign off to create a release receipt.

[Device guide](https://github.com/jonsoku-dev/draftmaru/blob/main/docs/guide.md#device-design-verify) · [Specification](https://github.com/jonsoku-dev/draftmaru/blob/main/specs/device-design-verify/spec.md)
