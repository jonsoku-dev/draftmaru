# Screen and actions — startup check

This file describes [graph.json](graph.json) for readers. The graph owns the stable IDs and relationships.

## `SCR-UPDATE-01` — Plugin workflow startup check

- **Requirements:** REQ-UPDATE-01–REQ-UPDATE-06
- **Purpose:** Decide whether the installed package and the running Figma plugin are safe to use before a workflow starts.
- **Journey:** Workflow entry → package and runtime check → ready or blocked → permitted recovery and recheck.
- **First action:** Run `require --figma-access allowed --workspace PATH` from the installed root after the user allows Figma connection and runtime inspection.
- **Behavior:** Match an install from the original with its latest release or a pinned isolated candidate. For an install from anywhere else, block only when a file is missing or two copies are enabled, and report release differences as a notice. Keep private workspace state, replay the pinned startup inputs, and require fresh authenticated information about the running plugin before all product work, including local-only work.
- **Precondition:** Use the actual installed root, the registered source and the registered workspace. An install from the original also needs a live lookup of its latest release. Forbidden or unconfirmed Figma access blocks entry.
- **Result:** Exit code 0 permits work with the current package and runtime. A named blocked state permits only authorized diagnostics, update, repair and documentation. A file, package or server version alone never means that Figma loaded that version.
- **Failure:** Keep the private replay inputs and report the reason. If Desktop did not reload the plugin, reopen the same plugin and run the check again.
- **Action:** `ACT-UPDATE-01` — Check and safely ensure package and runtime freshness
- **Accepted by:** AC-UPDATE-01–AC-UPDATE-08
- **Implementation:** `CODE-UPDATE-01`–`CODE-UPDATE-04` refer to [startup admission and recovery](../../tools/plugin_startup.py), [workspace identity and replay](../../tools/figma_workspace.py), [authenticated runtime reporting](../../figma-bridge/workspace_control.js) and [release lineage](../../tools/fork_release_policy.py). All are unverified.
- **Tests:** `TEST-UPDATE-01`–`TEST-UPDATE-05` are local checks. Actual runs and native results are separate evidence.

## `ACT-UPDATE-02` — Retire obsolete prepared tasks

- **Purpose:** Let new work proceed after an intentional change to the graph or a reviewed manifest makes an older task obsolete.
- **Precondition:** The exact selected keys and current revisions are known. No claim and no unresolved uncertain write is active.
- **Behavior:** Validate every selected revision and the integrity of the remaining tasks, archive the selected catalog rows and publish the remaining list.
- **Result:** The selected tasks leave the active list. The original design, artifacts, generations and receipts stay. No stale task can run.
- **Failure:** Keep the list and report the conflict. Never restore old graph bytes only to satisfy an old task pin.
- **Trace:** REQ-UPDATE-06 → SCR-UPDATE-01 / ACT-UPDATE-02 → AC-UPDATE-08 → TEST-UPDATE-04. CODE-UPDATE-02 implements it.
