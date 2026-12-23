# Task history report and actions

This file describes [graph.json](graph.json) for readers.

## SCR-ACTIVITY-01 · Codex activity report

The JSON from `tools/workspace_report.py` shows the name and count of each state for current revisions. Requests, progress and results are grouped only when they share the same actual run ID, task and revision.

Old history without an ID stays in a separate chronological list. If its task has changed, it is marked as an earlier version. Without a `viewer-history` result, the report shows the state and next task as not observed.

## ACT-ACTIVITY-01 · Look up run history

`--task-key` selects one task. `--project` and `--kind` narrow the tasks. A query sends no create or apply request. Failures, reads and verifications keep separate names. The report does not show product approval or Figma cloud storage.
