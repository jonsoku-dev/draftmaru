# Readable specifications

Figma Flow adds readable intent and behavior to the screens and actions of the graph and shows them beside the Figma design. The requirements come from the original request. The graph marks them `observed` as source facts, not as proof of implementation.

`spec.md` owns requirements and acceptance text. `graph.json` owns relationships and status. `screen-spec.md` is a projection keyed by graph IDs, not another store of relationships.

## Requirements

- **REQ-SPEC-01** — Keep the meaning of stable graph screens and actions canonical, and record the source authority of each fact. Annotations extend the existing meaning. They do not replace graph relationships or impose one authority on every fact.
- **REQ-SPEC-02** — Human-readable purpose, journey, first action, behavior, precondition, result, and failure/limits may be recorded only when supported by the source. Do not invent missing conditions or outcomes.
- **REQ-SPEC-03** — Keep technical prefixes, hashes, target ownership and verification state apart from the readable text and the artwork, with no overlap.
- **REQ-SPEC-04** — Trace each graph specification from the display update to the actual target readback. Pin the graph hash and revision, the target identity and freshness. Stale getters cannot count as current.
- **REQ-SPEC-05** — Preserve semantic IDs, paths, design and user annotations, replay inputs, legacy prefix identity, idempotent updates, conflict handling and rollback.

## How it works

- Leave out unknown or unsupported conditions. Keep technical identifiers and hashes in a separate technical record.
- The full text makes sense without those identifiers and stays outside the Figma artwork. It uses labeled sections, not one repeated generic paragraph.
- A concise native annotation stays on the actual screen or control and links to its exact full-text node. That text links back to the exact target.
- The graph fields `summary` and `platform_scope` provide the summary and the limits of each medium. `specification_locale` follows the actual brief.
- Compiled v1 documents stay readable. The `connected-spec-v2` presentation is additive and keeps the schema, semantic IDs and ownership archives.
- An update succeeds only after a fresh readback from the exact target, pinned to the graph hash, revision and target identity, shows the intended meaning. Matching text, a generated proposal or a local unit test is not proof.
- When the graph behavior changes, update the intended target, keep the others and mark old getters stale until a fresh readback. A repeated update adds no duplicates. Report conflicts and rollback results.
- A static native control may refer to a graph action on the same screen with `product_buttons[].specification_id` and keep its own control ID. It gets the connected specification and must have an observed empty reactions array. This extends AC-SPEC-01, AC-SPEC-02 and AC-SPEC-06 to web-only actions but does not implement them in Figma.
- A prototype with several entries keeps its default entry, and each declared start is checked in both viewports. The [graph contract](../../skills/figma-flow/references/graph-contract.md#native-draft-entries-and-static-controls) defines these fields. The regressions are `tests/test_multipage_native_contract.py` and `.cjs`.

## Acceptance criteria

- **AC-SPEC-01** — Trace a requirement through the actual screen or action, acceptance and evidence.
- **AC-SPEC-02** — Keep the full readable text outside the Figma artwork, with source-backed conditions, results and recovery. Link a concise native annotation to its exact full-text entry, and check the link back.
- **AC-SPEC-03** — When graph behavior changes, update and read back the exact target, keep other targets and mark old getters stale.
- **AC-SPEC-04** — Keep technical and user notes with old and new prefixes.
- **AC-SPEC-05** — Repeated updates add no duplicates. Rollback and conflicts are explicit.
- **AC-SPEC-06** — A missing or wrong target, a changed meaning or a stale readback fails or stays unverified.
- **AC-SPEC-07** — Check annotations switched on and off in the actual UI.

## Staged preflight and resource audit

- `REQ-SPEC-QA-STAGING` — Provide `web_design.py preflight --stage`, the separate validation module `web_design_validation.py`, reuse of the `Web Components` section in `figma-bridge/web_design.js` and a file-wide `resource_audit`.
- `AC-SPEC-QA-STAGING` — `tests/test_specification_rendering.py` and `tests/test_web_design.py` check the staged validation and the section and resource audit.

## Evidence

In a real Figma file, an existing page was updated across 16 native targets with graph-change freshness checks, a repeated run without changes, overlap rollback and annotations switched on and off. Three new apps and a focused synchronization copy covered graph updates, repeated runs and the readable Design board. Unrelated user notes and clicks in gated Dev Mode remain unverified.

The graph registers the [rendering test](../../tests/test_specification_rendering.py) and other local tests. Registration does not prove a run or an implementation, and local tests are separate from native acceptance. [Graph](graph.json) · [screens and actions](screen-spec.md)
