---
title: Architecture
slug: /dev/architecture
sidebar_position: 2
description: How a request goes from Codex to Figma and back to a local receipt and the canonical graph.
---

Codex puts a task in a relay on the same computer. The development plugin that the user opened in Figma runs it. Codex then checks the readback and the receipt, which are stored locally.

- **Workspace**: `tools/figma_workspace.py` creates the private workspace with the user's own plugin ID. It prepares a package for one file, page and task revision.
- **Relay**: `tools/figma_control.py` authenticates sessions, accepts tasks for a file and stores the results in the private workspace.
- **Figma host**: `figma-bridge/workspace_host.js` and the native runners check the current file, page and permissions, then run the allowed operation.
- **Panel**: `panel-ui/src/app.jsx` shows the status and the selection in the Figma iframe. `tools/plugin_panel.py` embeds the offline assets.
- **Graph sync**: `tools/graph_sync.py` and `tools/figma_follow.py` compare readbacks with the graph. They write supported values back when the user allows it.

## File scope and result states {#file-scope-and-status}

The task kind decides which operations can run. For example, `discover` allows `read`, and `native-edit` allows `read` and the `apply` of its prepared plan. Each file has its own session. Within one file, tasks run one at a time.

`run --no-wait` returns a record that the task was accepted. Use `status` for the final result, then open the `readback` and compare the target and the values. A finished task, the result of each item, design approval and a match with the web page each need their own evidence. [Relay contract](https://github.com/jonsoku-dev/draftmaru/blob/main/specs/codex-relay/spec.md)

## Start changes from the graph {#graph-driven-changes}

The graphs connect requirements, screens, code and tests by stable IDs. Before you change a feature, find the acceptance criterion for the real use and its canonical graph. Compare the graph, the Figma readback and the web measurements with the same scope and input.

Live sync receives a change event, reads the current value in Figma again and prepares a graph update. If events were missed, the listener stopped, or the session or cursor does not match, automatic writing stops and the update waits for review. A change to the Figma bindings needs its own signed task. [Live change contract](https://github.com/jonsoku-dev/draftmaru/blob/main/specs/live-change-sync/spec.md)

## Daemon and device checks {#daemon-and-device-pipeline}

- **Daemon and storage**: `tools/figma_daemon.py` serves WebSocket (`/control/ws`, binary `DMBL` frames) and JSON-RPC over a Unix socket (`tools/daemon_rpc.py`). `tools/blob_store.py` stores large images. `tools/dynamic_plan.py` handles signed plans that run without a plugin restart. `figma-bridge/native_fast_read.js` and `figma-bridge/device_overlay.js` are bundled into the plugin's `code.js`.
- **Devices**: `tools/device_farm.py` and `tools/framework_adapters.py` observe several devices at once. `tools/design_device_diff.py` compares them with the design. `tools/prototype_journey.py` compiles journeys. `tools/device_review_studio.py` and `tools/live_token_bridge.py` provide the review page and the HMAC-SHA256 sign-off. [Device contract](https://github.com/jonsoku-dev/draftmaru/blob/main/specs/device-design-verify/spec.md)
