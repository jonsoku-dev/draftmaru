# Startup Freshness and Safe Update

## Source

Requirements from the original request are registered as observed source facts; they do not establish implementation or runtime proof.

## Requirements

- **REQ-UPDATE-01** — Check both plugin installations at workflow start
- **REQ-UPDATE-02** — Verify the original release or pinned local candidate, with lineage for other distributors
- **REQ-UPDATE-03** — Preserve installation identity and private state
- **REQ-UPDATE-04** — Verify the actual loaded Figma runtime
- **REQ-UPDATE-05** — Replay startup inputs and block uncertain writes
- **REQ-UPDATE-06** — Explicitly retire selected obsolete prepared tasks by exact revision while preserving their artifacts, receipts and recovery metadata.

## Startup contract

Run `python3 -B tools/plugin_startup.py require --figma-access allowed --workspace PATH` from the actual installation before each supported product workflow, including local-only work. Start preparation and execution only after exit code 0. Resolve the latest published stable release and tagged commit of `https://github.com/jonsoku-dev/figma-flow.git`. Use the canonical repository and its registered exported files directly. A Git fork must contain the canonical tagged commit in its ancestry. A keyless snapshot checks the canonical release API asset SHA-256, ZIP commit comment and file inventory. Verify the exact package receipt against the protected approval tag in the registered organization repository. Match actual installed bytes to the verified release and check the current authenticated Figma runtime. Keep the selected source. Pin, development, offline, authentication failure, active or uncertain work, unknown source and forbidden access are explicit blocked states whenever they prevent proof. Authorized diagnostics, update and repair, and documentation remain available. An installed version that resembles a known release does not prove repository identity.

For a separate Git catalog, verify its registered Figma Flow entry against the catalog remote. Resolve the pinned stable version and full commit SHA against the plugin repository’s release tag, peeling annotated tags to the commit. Read snapshot approval from that plugin repository. A missing pin, stale catalog entry, missing approval or different installed package blocks admission.

Block older, newer and unverifiable builds, including offline operation. Require a current canonical tag lookup. Alternative snapshot distributions require fresh canonical release and organization approval evidence. A release with a snapshot marker must pass snapshot verification. Failed snapshot verification blocks admission. Keep authorized recovery available. Do not change an alternative distribution source implicitly.

Organization CI runs `python3 -B tools/fork_release_policy.py --checkout . --ref HEAD` before publishing its tag. A Git fork uses a full-history checkout. A keyless snapshot uses the same checkout gate with [the official ZIP and protected organization approval](../../CONTRIBUTING.md#keyless-snapshot-distribution). Organization ZIP packaging checks the same proof. Only the canonical repository itself may validate an isolated unpublished candidate using its own pinned commit and candidate version before the canonical tag exists; that path does not admit installed workflows or organization releases.

The recovery CLI accepts `check` and `ensure` with source, authority, workspace, `--figma-access forbidden|allowed`, and optional pin inputs. Persisted arguments and input pins, including nested source inputs, remain private and replayable. A stale, unknown or versionless loaded runtime blocks product work. The actual loaded version must come from authenticated runtime information and include an authenticated generation/digest no older than 15 seconds; filesystem, package, or server version is insufficient. If Desktop did not reload after an update, reopen the same plugin. This does not authorize updating another app, workspace, or plugin.

An accepted result may refresh the liveness timestamp only when its authenticated claim belongs to the same recorded session and current runtime. It never supplies or replaces runtime identity. The 15-second offline expiry remains unchanged.

Startup uses the authoritative uncertainty marker: unresolved mutations block updates, while an empty valid marker preserves completed reconciliation even if historical request records still say `uncertain`. Without a marker, legacy uncertain mutations remain blocked. Read-only checks do not create or rewrite recovery state.

Changed inputs keep an old prepared task non-executable. When that obsolete task prevents publication of unrelated new work, explicit retirement selects its key and current revision, validates the entire selection, and archives its catalogue metadata before removing it from the active list. Native design, artifacts, generations and receipts remain intact. Retirement neither re-admits stale inputs nor authorizes execution. Claimed work and unresolved uncertain mutations block retirement.

## Acceptance criteria

- **AC-UPDATE-01** — Every supported product workflow, including local-only work, begins only after the required startup command succeeds.
- **AC-UPDATE-02** — Keep pin, development, offline, authentication, claimed/uncertain, unknown-source, and forbidden-Figma-access blocked states explicit. Preserve unsafe-to-update installations and workspaces.
- **AC-UPDATE-03** — Prove the latest published canonical stable version and tagged commit. Verify the canonical version and bytes directly. Other distributors must also supply valid Git lineage or snapshot evidence. Block missing or mismatched proof without switching the install source.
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
