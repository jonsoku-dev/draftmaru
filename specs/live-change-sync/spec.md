# Sync current Design changes to the graph

Draftmaru records change metadata from the open Figma Design page, reads the current values again with a signed task and compares them with the canonical graph. Only on request does it check an unchanged graph and web pairing and apply supported values to local files. [Feature graph](graph.json)

## Before you start

- Ask Codex: "Watch the changes on the Figma Design page I have open. Show me limited details and a graph preview, but apply nothing."
- To apply, ask separately: "Of the changes seen on the current page, apply to the local graph and web module only the values that map exactly to the canonical graph and web pairing and have no unsupported difference."
- `figma_control.py serve` and the `figma_follow.py` watcher must run in the same private workspace. The registered plugin must have the requested file and page open and report a listener.

If the connection drops or the listener is unavailable, the watcher records `offline` or `listener-unavailable` and blocks automatic apply. Its cursor is bound to the file, page and runtime session.

Events record only the node ID, kind of change, property names, order and a limited origin value. They do not identify the account or person. `origin: unknown` does not mean that a person made the edit. Events with origin `draftmaru-plugin` stay in the journal but are left out of change notices and preview input.

## Requirements

- `REQ-LIVE-01` — Keep the change metadata of the active file and page in a private journal with a cursor. Group duplicate events within a limited short window. Show reception gaps and the listener state separately.
- `REQ-LIVE-02` — `--inspect-task` and `--inspect-revision` require a pinned `discover` task for the same file and page. A limited `selection-info` read confirms the current properties of event nodes. `--read-task` and `--revision` fetch the whole current state with a separately pinned `discover` or `sync` read and compare it with the graph pairing.
- `REQ-LIVE-03` — By default, create a local event receipt and a graph preview. `--apply-clean` updates the graph and web module only when the node and property evidence of the events links to the preview, there is no reception gap, no unsupported change and no binding repair, and the graph and web hashes of the pairing match the current files. The pairing baseline does not advance even after applying.
- `REQ-LIVE-04` — `--notify-current-chat` queues only the number of changes, the allowed property names and the local receipt path to the current Codex thread. In Claude Code, the watcher prints the same notice as one line, for a Monitor that wakes the conversation. A chat notice never contains Figma node names or text. `--resume-chat` optionally asks the local Codex daemon to resume.
- `REQ-LIVE-05` — Only one watcher runs per `--state-dir`. `latest` shows a limited number of recently read node values. `status` checks the lock and reports `running` or `stopped`. `stop` leaves a stop request for that run instance, and the watcher exits after it sees the request.

## Acceptance criteria

- `AC-LIVE-01` — The watcher accepts only the file and page scope that the current listener reports. When the scope changes or the plugin goes offline, it starts a new cursor for the new scope and shows the missed span.
- `AC-LIVE-02` — A read is refused unless the exact task revision matches the file, page and allowed task kind. `--inspect-task` requests at most 20 node IDs and only fields registered in `INSPECT_FIELDS`. `characters` is read only with `--include-text`. Unsupported changed properties are recorded as unsupported.
- `AC-LIVE-03` — The private readback and graph preview of `--read-task` are separate from event metadata. An event does not prove the previous value or who made the change. A full readback shows the state at the time of the read and can include changes made after the event.
- `AC-LIVE-04` — `--apply-clean` applies only graph updates that have mapped node and property evidence. A gap, an offline state, an unsupported change, a binding repair, a different graph hash, a different web module hash or any update without change evidence ends in `review-required`, and the graph and web stay unchanged. After success, the pairing still says `pairing_advanced: false`. It applies to the local graph and web module and never writes to Figma.
- `AC-LIVE-05` — The notice goes to the UUID in `CODEX_THREAD_ID` through `codex queue --thread`. `queued` means that the queue command accepted it. It keeps `consumed: false` and never says that the model read or handled the message. If the queue result is uncertain, the same batch is not sent again automatically. In Claude Code (`CLAUDE_CODE_SESSION_ID`) the state is `printed`, with the same `consumed: false`, and the watcher prints nothing else on standard output.
- `AC-LIVE-06` — `--resume-chat` is allowed only with `--notify-current-chat`. In Codex, notices need the local `codex` queue command in that thread. In Claude Code they need no command, and `--resume-chat` has no effect. They use no webhook and no Figma account action, and put no Figma content into the model prompt.
- `AC-LIVE-07` — `status` and `stop` use the same `--state-dir` as the run. `stop-requested` does not mean that the run has ended. Confirm `stopped` after the lock is released.
- `AC-LIVE-08` — `latest` keeps the values of the last native read for at most 256 nodes. `--node-id` limits the result to one node. A change of scope or epoch, or a reception gap, clears the cache. A normal event in a new scope is marked as still needing a read. Real values come only from a new read in the same file, page and session, and for a gap batch only values confirmed that way are saved.
- `AC-LIVE-09` — A poll can wait on the server for a new task.
  - The plugin adds `hold_id` to its next poll only after a poll response says `poll_hold: true`.
  - The server holds a poll without a task for at most `controlEndpoint.timeoutsMs.pollHold` (1000 ms) without the workspace lock. A task that another process queues in that time is claimed once, in that poll. The response carries the relay context and change batch acknowledgment from the first processing.
  - After a successful held poll, the plugin opens the next one at once, and panel ticks create no new request. An idle plugin therefore polls about once per second.
  - When Figma changes during the hold, the plugin ends it with `/control/poll-wake` and polls again at once to send the change. A poll that carries change events is not held, so a backlog drains in consecutive polls.
  - After any failed poll, the plugin does not ask for a hold until the next success. Single-poll-in-flight, the 8-second reconnect wait, gap display and deduplication stay the same.
  - A [controlled A/B measurement](../../tests/relay_poll_latency.py) compares queue wait and delivery time on a synthetic document. It does not replace acceptance in Figma Desktop.
- `AC-LIVE-10` — `graph_sync recover` runs when the canonical graph matches the journal and the web file is in its recorded previous state or already equals the generated result. A web change found first stays in place. A save that overlaps the file swap after the last comparison is kept in an owner-only directory, and the error reports its location and the conflict. Recovery does not change the graph or the pairing. Calling it again with the same result does not rewrite the web file. If the graph changes during preparation, or the web file to check disappears just before publishing, recovery refuses the stale input. See the [formal models and regressions](formal/README.md).
- `AC-LIVE-11` — Expired history, a changed native session and a stopped listener count as reception gaps. A cursor is attached to a read result only when the file, page, generation, session and native cursor are the same before and after the read and no change is unsent. The watcher compares the current batch and the journal state after the read with this evidence. If the scope or cursor differs, or the evidence is missing, automatic apply is held. Reads and previews from older plugins still work.
- `AC-LIVE-12` — When an import accepts a graph update, it records evidence of the original report and the exact accepted report inside the lock. If web publishing is interrupted, `recover` checks this evidence, the current graph and the web bytes, and restores the import report. The original native read and pairing can then prepare a binding repair task. Older journals can still be used to recover the web file. Applying to real Figma follows a separate signed task and the existing approval.

## Watch preflight

- `REQ-LIVE-QA-PREFLIGHT` — `figma_follow.py` provides a `preflight`/`doctor` check and prints the detail read path (`detail_readback_path`) and the observed fields (`observed_fields`).
- `AC-LIVE-QA-PREFLIGHT` — `tests/test_follow_details.py` checks the detail path and observed fields in the output. Acceptance of FLOAT 12.1, GRID and CSS pairing in a real Desktop is separate.

## Limits

- The listener records the kind of change and property names from `nodechange`. An event has no node text or property value.
- After an 80 ms timer, the listener sends at most 64 events per batch and records at most 32 property names per event. A truncated list is marked `properties_truncated`.
- The watcher waits about 350 ms to collect a short burst of edits. This is the batching behavior of the current code. It is not a subsecond notice or a continuous-running SLA. OS sleep, a closed plugin, the Desktop connection and local daemon time are not guaranteed.
- A detail read covers at most 20 nodes and only `INSPECT_FIELDS`: name, text, visibility and opacity, position, size and rotation, corners, padding, layout and spacing, font, fill and stroke. `characters` needs explicit opt-in. An unknown property name is never assumed to be supported.

## Local observations

In one private Design run, opacity changed from 100% to 92% and back. Each event was recorded about 0.56 seconds later, and the automatic detail read showed the restored value `1.0`. This is one observation, not a delivery time SLA.

In one temporary idle Codex thread, a message queued with `--notify-current-chat --resume-chat` resumed the thread and it completed. In a busy thread, the notice was queued without interrupting the run. Queue acceptance and actual consumption by the model stay separate. The printed notice of Claude Code was checked in tests only, not with a real Monitor.

The event receipt, `details`, `readback` and `graph-preview` in `--state-dir` are observation metadata, detail reads, the state at read time and a local comparison proposal. None of them is a complete diff of the Figma source or a person's approval. Codex reports completion or apply results separately after it checks each receipt.
