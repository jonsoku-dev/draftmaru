# Startup Freshness and Safe Update

## Source

Requirements from the original request are registered as observed source facts; they do not establish implementation or runtime proof.

## Requirements

- **REQ-UPDATE-01** — Check both plugin installations at workflow start
- **REQ-UPDATE-02** — Hold installs from the original to its latest release or a pinned local candidate, report release differences of any other distributor without blocking, and block damage everywhere
- **REQ-UPDATE-03** — Preserve installation identity and private state
- **REQ-UPDATE-04** — Verify the actual loaded Figma runtime
- **REQ-UPDATE-05** — Replay startup inputs and block uncertain writes
- **REQ-UPDATE-06** — Explicitly retire selected obsolete prepared tasks by exact revision while preserving their artifacts, receipts and recovery metadata.

## Startup contract

Run `python3 -B tools/plugin_startup.py require --figma-access allowed --workspace PATH` from the actual installation before each supported product workflow, including local-only work. Start preparation and execution only after exit code 0. Every installation must be complete, be the only enabled copy and match the current authenticated Figma runtime.

What else the check requires depends on where the package came from:

- **Original repository** (`https://github.com/jonsoku-dev/figma-flow.git`): resolve its latest published stable release and tagged commit by a live lookup and match the installed bytes. Update a clean older install; keep local changes and report them. A marketplace that the user registered with `--ref` stays at that ref, and the notice names the newer release. The updater recognizes a ref it set itself by its recovery record and keeps updating it.
- **Any other distributor** (fork, private repository, other marketplace, catalog entry that pins any release of the original): compare the installed files with the distributor’s own copy or the pinned commit, and block only when they differ. Different versions, names or tags, an unreadable release, and a newer release are reported as `ready-unverified-source`. Nothing is updated.
- **Unknown source** (ZIP copy, no Git, offline, private network): report `ready-unverified-source`. Damage is still judged against the copy in the registered marketplace folder, unless the user edited that folder after installing.
- **Another host** (Claude Code, Antigravity and others): run without the Codex CLI and report `ready-unverified-source`. A folder belongs to Codex when it lies in the Codex home or a registered local marketplace, when it is a Git checkout beside a Codex install, or when the check runs in a Codex session. A Claude Code install is compared with the marketplace copy that Claude Code records. Update only through that host.
- **Missing startup file**: stop before every other check with `package-file-missing`, the file and the reinstall command.
- **Snapshot marker or `--strict-source`**: the reported differences block. A Git fork must contain the canonical tagged commit in its ancestry. A keyless snapshot checks the canonical release API asset SHA-256, ZIP commit comment, file inventory and the protected approval tag of the organization repository. Failed snapshot verification never falls back to Git ancestry.

Keep the selected source. Authorized diagnostics, update and repair, and documentation remain available in every blocked state. An installed version that resembles a known release does not prove repository identity.

For a separate Git catalog, read its registered Figma Flow entry. The entry may name any plugin repository, including the original at an older release. With a full commit SHA, or a tag of the original repository, compare the installed package with that commit. A stale catalog entry, a newer release or a missing pin is reported in the notice. Strict source checks require the entry’s stable version and full commit SHA to match the plugin repository’s latest release tag.

The default never updates or replaces an alternative distribution. The user updates it from its own marketplace, or runs the check with `--strict-source`, which updates to that distributor’s latest verified release when it is safe. Keep authorized recovery available.

An organization that wants to prove alignment with the original may run the [optional lineage recipe](../../docs/release-lineage.md) in its own CI and packaging. Nothing requires it for forking, installing or republishing. Only the canonical repository itself may validate an isolated unpublished candidate using its own pinned commit and candidate version before the canonical tag exists; that path does not admit installed workflows or releases.

The recovery CLI accepts `check` and `ensure` with source, authority, workspace, `--figma-access forbidden|allowed`, and optional pin inputs. Persisted arguments and input pins, including nested source inputs, remain private and replayable. A stale, unknown or versionless loaded runtime blocks product work. The actual loaded version must come from authenticated runtime information and include an authenticated generation/digest no older than 15 seconds; filesystem, package, or server version is insufficient. If Desktop did not reload after an update, reopen the same plugin. This does not authorize updating another app, workspace, or plugin.

An accepted result may refresh the liveness timestamp only when its authenticated claim belongs to the same recorded session and current runtime. It never supplies or replaces runtime identity. The 15-second offline expiry remains unchanged.

Startup uses the authoritative uncertainty marker: unresolved mutations block updates, while an empty valid marker preserves completed reconciliation even if historical request records still say `uncertain`. Without a marker, legacy uncertain mutations remain blocked. Read-only checks do not create or rewrite recovery state.

Changed inputs keep an old prepared task non-executable. When that obsolete task prevents publication of unrelated new work, explicit retirement selects its key and current revision, validates the entire selection, and archives its catalogue metadata before removing it from the active list. Native design, artifacts, generations and receipts remain intact. Retirement neither re-admits stale inputs nor authorizes execution. Claimed work and unresolved uncertain mutations block retirement.

## Acceptance criteria

- **AC-UPDATE-01** — Every supported product workflow, including local-only work, begins only after the required startup command succeeds.
- **AC-UPDATE-02** — Report the source as `ready-unverified-source` when a pinned catalog entry, a fork, a ZIP copy or offline operation leaves it unproven. Keep an explicit `--pin` input, authentication failure of the running plugin, claimed/uncertain work, a missing or duplicate installation and forbidden Figma access as explicit blocked states. Preserve unsafe-to-update installations and workspaces.
- **AC-UPDATE-03** — An install from the original matches its latest published stable version, tagged commit and bytes. For any other distributor, versions, names, tags and pins only inform; the installed files must match that distributor’s own copy or the pinned commit. `--strict-source` or a snapshot marker turns missing or mismatched release proof into a block. The install source is never switched.
- **AC-UPDATE-04** — Preserve stable manifest/plugin identity, secrets, workspace and pairing state, and unrelated workspaces.
- **AC-UPDATE-05** — Determine the loaded Figma version from authenticated runtime information, with a runtime generation/digest no older than 15 seconds; package/server/filesystem versions alone cannot authorize workflow entry.
- **AC-UPDATE-06** — Provide local `check` and safe `ensure` commands with source, authority, workspace, Figma-access, and pin inputs; `ensure` updates only when identity, provenance, and runtime conditions are verified safe.
- **AC-UPDATE-07** — When Figma access is forbidden, block the workflow without accessing Figma. Keep authorized diagnostic and documentation paths available.
- **AC-UPDATE-08** — Retire multiple selected stale tasks atomically with exact revision checks; retain their immutable artifacts/receipts and a recovery record; allow remaining valid/new work. Unknown keys, mismatched revisions, active claims, uncertain mutations and corrupted remaining artifacts fail without silently dropping tasks.

## Evidence boundary

The local implementation and test paths are listed in [graph.json](graph.json), but file presence alone does not prove test execution. The initial stage prohibited Figma access. After later authorization, the running development plugin and authenticated local service were observed with matching runtime version/implementation/generation during actual tasks. Package installation/deployment evidence is recorded separately in the tag-scoped Release notes; recovery-failure cases retain their stated source-test scope.

Installation/deployment and recovery results must retain their own evidence; a source test does not substitute for them.

## Original repository acceptance

- FR-001 A first-party installation can prove its source against the canonical Git repository and its latest stable release directly. No additional organization catalog or separate snapshot is required for that route. An explicitly pinned candidate requires the public main and stable tag as ancestors, identical source and installed bytes, and an isolated development workspace. Private review approval binds the exact checkout, revision, workspace, and a single test file. Only this scope may report review-ready. These checks preserve the actual runtime, scoped read, operation and permission requirements.

## 실환경 QA 회고 반영 계약 (범위 지정 조회 · 계보 · 세대 미리보기 · 핀 불일치)

- `REQ-STARTUP-QA-HARDENING` — 다른 마켓플레이스 손상 시 대상 패키지 범위 조회 폴백·`domain`/`retry_scope` 진단, `lineage_summary` 시작 영수증, `prepare --preview` 세대 보존 계획, 영수증 갱신으로 인한 입력 핀 불일치(`StaleTaskInputsError`) 안내를 제공한다.
- `AC-STARTUP-QA-HARDENING` — 단위 회귀에서 손상 마켓플레이스 범위 조회 폴백, 계보 요약, 세대 보존 미리보기, 핀 변경 복구 안내가 모두 검증된다.
