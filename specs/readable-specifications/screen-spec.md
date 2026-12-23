# Screen and action — readable specifications

This file describes [graph.json](graph.json) for readers. The graph owns the relationships and stable IDs.

## `SCR-SPEC-01` — Specification display and annotation controls

- **Requirements:** REQ-SPEC-01–REQ-SPEC-05
- **States:** Pending, applied or conflict. A successful update needs a fresh readback of the exact target.
- **Action:** `ACT-SPEC-01` — Update and read back target annotations
- **Accepted by:** AC-SPEC-01, AC-SPEC-02, AC-SPEC-03, AC-SPEC-04, AC-SPEC-05, AC-SPEC-06, AC-SPEC-07
- **Implementation:** `CODE-SPEC-01`–`CODE-SPEC-07` refer to the [specification contract](../../tools/specification_contract.py), [graph export and update](../../tools/specifications.py), [native edit boundary](../../tools/native_edit.py), [Figma annotations](../../figma-bridge/native_annotations.js), [design note board](../../figma-bridge/design_note_board.js), [semantic readback](../../figma-bridge/native_semantic_read.js) and [specification display](../../figma-bridge/native_specifications.js). All code nodes are unverified.
- **Tests:** `TEST-SPEC-01`–`TEST-SPEC-05` refer to the [contract](../../tests/test_specification_contract.py), [update](../../tests/test_specification_update.py), [readable native spec](../../tests/test_readable_spec_native.cjs), [native update](../../tests/test_native_specification_update.cjs) and [rendering](../../tests/test_specification_rendering.py) tests. Acceptance with a real user note that Figma Flow does not own is unverified.

### What the action does

1. Compile the current graph.
2. Pin the exact native target and the description entry that Figma Flow owns.
3. Update its structured full text and the concise attached annotation.
4. Check fresh getter data and the links in both directions.

A changed before-state is a conflict. Repeating the same input adds no duplicate annotations. Rollback keeps edits the user made at the same time.

### Annotation fields

- **Summary:** a concise source-backed annotation that links to the full specification.
- **Figma/web scope:** the differences and the static or functional limits of each medium.
- **Purpose:** why this screen or action exists.
- **Journey:** where the user is in the flow.
- **First action:** the first meaningful action the user can take.
- **Behavior:** what the action does and what visibly changes.
- **Precondition:** what must be true before the action is available.
- **Result:** the intended outcome.
- **Failure:** the visible failure and how to recover.

Every field is optional. Fill in only what the feature brief, the implementation or a fresh target readback supports, and leave unknown values unknown. Keep technical IDs, hashes, ownership and verification state in their separate technical record.
