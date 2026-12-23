# Task history and run flow

The Figma host records task history, and a `viewer-history` task exports it. `tools/workspace_report.py` turns the export into a report per task. Codex delivers the history and check results; the registered viewer shows only the current status. See the [relay contract](../codex-relay/spec.md), the [graph](graph.json) and the [report description](screen-spec.md).

## Requirements

- `REQ-ACTIVITY-01` — Show exact counts of the last observed state for each current task revision.
- `REQ-ACTIVITY-02` — Use the run ID created at the actual dispatch to connect the request, result and verification of the same task and revision.
- `REQ-ACTIVITY-03` — Tell old history apart from current runs. Make the history of a task and the original chronological record findable.

## Acceptance criteria

- `AC-ACTIVITY-01` — The counts of pending, requested, running, finished, readback, baseline, verified and failed match the last observation of the current task and revision. Chat, downloads, earlier revisions and deleted tasks are not in the current completion count.
- `AC-ACTIVITY-02` — Every actual run gets a new ID. The request and result of one run use the same ID. A different task or revision is never merged under the same stored ID. An ID sent from outside grants no authority.
- `AC-ACTIVITY-03` — Old history without a run ID appears as unconnected chronological data. Existing summaries and failures are not deleted. The limit of the latest 80 entries and file-scoped storage stay in place.
- `AC-ACTIVITY-04` — The report can be narrowed by task, project and kind, and shows the current and old history of the selected task together. A query never requests a native change.

## Meaning and limits

- Finished, read back and verified are different states. State counts are not an acceptance rate for the whole product.
- History is a summary of observations in clientStorage. It does not certify the authority of the Python control journal, current native values or cloud storage.
- Do not infer that one task caused another from their order, project or kind.
- The 80-entry storage format keeps the run ID as an optional field. An invalid ID is removed, but its safe event summary stays. A download does not inherit an earlier run ID.
- Private readbacks and control values are not copied into the report or the history.
- Registering a graph node does not claim a successful run.
