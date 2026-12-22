# Screen and action specification — Startup Freshness

This file is a human-readable projection of [graph.json](graph.json); stable IDs and relationships remain canonical there.

## `SCR-UPDATE-01` — Plugin workflow startup check

- **Requirements:** REQ-UPDATE-01–REQ-UPDATE-06
- **Purpose:** Establish whether the selected plugin package and Figma runtime sources are safe and current before a workflow starts.
- **Journey:** Workflow entry → required package and actual runtime check → ready or blocked → permitted recovery and recheck.
- **First action:** Run `require --figma-access allowed --workspace PATH` from the installed root when Figma connection and runtime inspection are authorized.
- **Behavior:** Verify the installed bytes against the original’s latest release or a pinned isolated candidate, or against another distributor’s own copy, report other release differences, preserve private workspace state, replay the pinned startup inputs, and require fresh authenticated loaded-runtime information before all product work, including local-only work.
- **Precondition:** Use the actual installed root, registered source and registered workspace. An install from the original also needs a live lookup of its latest release. Forbidden or unconfirmed Figma access blocks entry.
- **Result:** Exit code 0 permits workflow entry with the current package and runtime. A named blocked state permits only authorized diagnostics, update or repair and documentation. A file/package/server version alone never means Figma loaded that version.
- **Failure:** Preserve private replay inputs and report the blocked reason. Reopen the same plugin if Desktop did not reload it, and repeat the startup check.
- **Action:** `ACT-UPDATE-01` — Check and safely ensure package/runtime freshness
- **Accepted by:** AC-UPDATE-01–AC-UPDATE-08
- **Implementation:** `CODE-UPDATE-01`–`CODE-UPDATE-04` reference [startup admission and recovery](../../tools/plugin_startup.py), [workspace identity and replay](../../tools/figma_workspace.py), and [authenticated runtime reporting](../../figma-bridge/workspace_control.js), and [canonical release lineage](../../tools/fork_release_policy.py). All remain unverified.
- **Evidence:** `TEST-UPDATE-01`–`TEST-UPDATE-05` identify local checks; actual execution and native results are separate evidence. The initial access prohibition was superseded by later explicit testing authorization.

## `ACT-UPDATE-02` — Retire obsolete prepared tasks

- **Purpose:** Let fresh work proceed after an intentionally changed graph or reviewed manifest makes an older task obsolete.
- **Precondition:** The exact selected keys and current revisions are known; no claim or unresolved uncertain mutation is active.
- **Behavior:** Validate all selected revisions and remaining task integrity, archive the selected catalogue rows and publish the remaining list.
- **Result:** Selected tasks leave the active list; original design, artifacts, generations and receipts are retained. No stale task becomes executable.
- **Failure:** Preserve the list and report the conflict; never restore old graph bytes merely to satisfy an old task pin.
- **Trace:** REQ-UPDATE-06 → SCR-UPDATE-01 / ACT-UPDATE-02 → AC-UPDATE-08 → TEST-UPDATE-04; implementation is CODE-UPDATE-02.
