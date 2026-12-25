# Startup check and safe update

The startup check decides whether product work may begin. It checks the installed package and the Figma plugin that is actually running. The requirements come from the original request. The graph registers them as observed source facts, not as proof of implementation or runtime behavior.

## Requirements

- **REQ-UPDATE-01** — Check the installed package and the running Figma plugin when a workflow starts.
- **REQ-UPDATE-02** — Hold an install from the original repository to its latest release or a pinned local candidate. Let an install from anywhere else run with a notice, without comparing hashes or bytes. Block every install that is missing a file or is enabled twice.
- **REQ-UPDATE-03** — Preserve the installation identity and private state.
- **REQ-UPDATE-04** — Verify the Figma runtime that is actually loaded.
- **REQ-UPDATE-05** — Replay startup inputs and block uncertain writes.
- **REQ-UPDATE-06** — Retire selected obsolete prepared tasks by exact revision. Preserve their artifacts, receipts and recovery metadata.

## How the check works

Run this from the actual installation before each supported product workflow, including local-only work:

```sh
python3 -B tools/plugin_startup.py require --figma-access allowed --workspace PATH
```

Prepare and run work only after exit code 0. Every installation must be complete, be the only enabled copy and match the running, authenticated Figma plugin. When the check blocks, authorized diagnostics, update, repair and documentation stay available. See [Installation](../../docs/installation.md#automatic-startup) for the user's steps.

Everything else depends on where the package came from:

| Source | What the check does |
| --- | --- |
| **Original repository** (`https://github.com/jonsoku-dev/draftmaru.git`) | Looks up the latest published stable release and its tagged commit live, and matches the installed bytes. Updates a clean older install when it is safe. Keeps local changes in a clone and reports them. |
| **Any other distributor** (fork, private repository, other marketplace, a catalog that pins a release) | Reports `ready-unverified-source`. Changed or added files, versions, names, tags and newer releases never block. Updates nothing. |
| **Original registered with `--ref`** | Treated like any other distributor. The install stays at that ref, and the notice names the newer release. If the updater set the ref itself, it recognizes this from its recovery record and keeps updating the install. |
| **Unknown source** (ZIP copy, no Git, offline, private network) | Reports `ready-unverified-source`. |
| **Another host** (Claude Code, Antigravity and others) | Runs without the Codex CLI and reports `ready-unverified-source`. Update only through that host. A folder belongs to Codex when it lies in the Codex home or a registered local marketplace, is a Git checkout beside a Codex install, or is checked in a Codex session. |

Only these conditions block an install that is not from the original:

- A file is missing. The check compares file names with the pinned commit or the copy in the install's own marketplace. The reason is `installed-files-missing`. Reinstall to fix it. A file that the user added to a local marketplace folder after installing does not count. When neither copy can be read or shows the installed version, this check is skipped.
- Two copies are enabled.
- The running Figma plugin does not match the installed version.

If a file that the startup check itself needs is missing, it stops before every other check with `package-file-missing`, the file and the reinstall command.

An installed version that resembles a known release does not prove repository identity. The install source is never switched.

### Optional release proof

Nobody needs release proof to fork, install or republish. An organization can opt in with `--strict-source` or a `.draftmaru-provenance` snapshot marker. The reported differences then block.

- A Git fork must contain the canonical tagged commit in its ancestry.
- A catalog entry must have the stable version and the full commit SHA of the plugin repository's latest release tag.
- A keyless snapshot checks the SHA-256 of the canonical release asset, the ZIP commit comment, the file inventory and the protected approval tag of the organization repository. A failed snapshot check never falls back to Git ancestry.
- `--strict-source` updates to that distributor's latest verified release when it is safe.

The [release proof recipe](../../docs/release-lineage.md) shows how to run the same check in your own release job and in packaging.

### Running Figma plugin

The loaded version must come from authenticated runtime information, with an authenticated generation and digest no older than 15 seconds. A filesystem, package, or server version is insufficient. A stale, unknown or versionless runtime blocks product work. If Desktop did not reload after an update, reopen the same plugin. This does not authorize updating another app, workspace or plugin.

An accepted result may refresh the liveness timestamp only when its authenticated claim belongs to the same recorded session and current runtime. It never supplies or replaces runtime identity. The 15-second offline expiry stays the same.

### Updates and recovery

The recovery commands `check` and `ensure` accept the source, authority, workspace, `--figma-access forbidden|allowed` and optional pin inputs. Saved arguments and input pins, including nested source inputs, stay private and replayable.

Only one startup check changes an install at a time. Another check that found the same release waits, and then reports the version that the first one installed.

The uncertainty marker is authoritative. Unresolved writes block updates. An empty valid marker keeps a completed reconciliation even if old request records still say `uncertain`. Without a marker, old uncertain writes stay blocked. Read-only checks do not create or rewrite recovery state.

### Obsolete prepared tasks

When its inputs change, an old prepared task cannot run. If it prevents new work from being published, retire it explicitly by key and current revision. Retirement validates the whole selection and archives the catalog metadata before it removes the tasks from the active list. The native design, artifacts, generations and receipts stay intact. Retirement neither re-admits stale inputs nor authorizes execution. Claimed work and unresolved uncertain writes block it.

### Candidates of the original repository

Only the original repository can check an unpublished candidate, using its own pinned commit and candidate version before the tag exists. This path admits no installed workflow or release.

## Acceptance criteria

- **AC-UPDATE-01** — Every supported product workflow, including local-only work, begins only after the startup command succeeds.
- **AC-UPDATE-02** — Report `ready-unverified-source` for a fork, a ZIP copy, a pinned catalog entry, another host or offline operation. Block an explicit `--pin` input, failed authentication of the running plugin, claimed or uncertain work, a missing file, a missing or duplicate installation, and forbidden Figma access. Preserve installations and workspaces that are unsafe to update.
- **AC-UPDATE-03** — An install from the original matches its latest published stable version, tagged commit and bytes. For any other distributor, contents, versions, names, tags and pins only inform, and only missing files block. `--strict-source` or a snapshot marker turns missing or mismatched release proof into a block. The install source is never switched.
- **AC-UPDATE-04** — Preserve stable manifest and plugin identity, secrets, workspace and pairing state, and unrelated workspaces.
- **AC-UPDATE-05** — Determine the loaded Figma version from authenticated runtime information, with a runtime generation and digest no older than 15 seconds. Package, server or filesystem versions alone cannot authorize workflow entry.
- **AC-UPDATE-06** — Provide local `check` and safe `ensure` commands with source, authority, workspace, Figma access and pin inputs. `ensure` updates only when identity, provenance and runtime conditions are verified safe.
- **AC-UPDATE-07** — When Figma access is forbidden, block the workflow without accessing Figma. Keep authorized diagnostics and documentation available.
- **AC-UPDATE-08** — Retire several selected stale tasks atomically with exact revision checks. Keep their immutable artifacts, receipts and a recovery record. Let the remaining valid work and new work continue. Unknown keys, mismatched revisions, active claims, uncertain writes and corrupted remaining artifacts fail without silently dropping tasks.

## Original repository acceptance

- FR-001 An install from the original can prove its source directly against the canonical Git repository and its latest stable release. It needs no organization catalog or snapshot. An explicitly pinned candidate requires the public main and stable tag as ancestors, identical source and installed bytes, and an isolated development workspace. Private review approval binds the exact checkout, revision, workspace and a single test file. Only this scope may report `review-ready`. The runtime, scoped read, operation and permission requirements stay in force.

## Scoped lookup and preview

- `REQ-STARTUP-QA-HARDENING` — When another marketplace is damaged, fall back to a lookup scoped to the target package and report `domain` and `retry_scope`. Provide a startup receipt with `lineage_summary`, a plan that keeps generations with `prepare --preview`, and guidance for an input pin that no longer matches after a receipt was refreshed (`StaleTaskInputsError`).
- `AC-STARTUP-QA-HARDENING` — Unit regression tests check the scoped fallback, the lineage summary, the generation-keeping preview and the recovery guidance for changed pins.

## Evidence

[graph.json](graph.json) lists the implementation and tests. A file that exists does not prove that a test ran. The running development plugin and authenticated local service were observed with matching runtime version, implementation and generation during actual tasks. Installation and deployment evidence is recorded in the release notes of each tag. Recovery-failure cases are covered only by source tests.

Installation, deployment and recovery results must keep their own evidence; a source test does not substitute for them.
