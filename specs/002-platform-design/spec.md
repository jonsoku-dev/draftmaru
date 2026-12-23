# Editable drafts per platform and run checks

2026-12-15 · In review · [Canonical graph](graph.json) · [Results per item](acceptance.md)

## User scenarios

### 1. Introduce variables on an existing Design page (P1)

The designer checks the main component and instances that were read, and approves once. Change and restore the color an alias points to, and read three times to confirm the same IDs and values. It fails if a second apply creates new variables or removes an override of another instance.

### 2. Edit a draft and review its behavior (P1)

The planner reviews the result of the same action on web, iOS and Android side by side. Shared colors are inherited, and only the large text on iOS changes. If a person edited something after the last approval, show all three values and hold. Clicks and drags exist only where they are declared.

### 3. Cancel a booking change and see the last confirmed value (P1)

The reviewer changes a confirmed 2-night stay of 300,000 KRW to 1 night at 160,000 KRW and confirms it. Then the reviewer opens it again, changes the date and cancels. The confirmed date and total must stay, also with large text.

### Limits

If the permission or generation differs, or a response is lost, nothing is written until the values are read again. If an approved target or input changed, or run evidence is missing, the result is not a success.

## Requirements

- FR-001 Use the signed tasks of one registered plugin to check edits, tokens, transitions and repeated runs. Keep the results per platform apart for the same brief.
- FR-002 Fix the roles, states, actions and brief source shared by the platforms. Preserve overrides and manual edits.
- FR-003 The independent check runs only allowed local samples and builds. It compares the request, version, steps, actual values, screens and failures. The panel only shows results.
- FR-004 Ordinary design and document work needs no mobile tools. Check only the platform chosen in an actual check request. Lookups are read-only. Prepare missing parts in the dedicated environment only when this request grants that permission, then read again. A failure of the tools, license, first-time setup, runtime, virtual device or boot each gives its own next step. If an existing registration is lost, do not initialize again. A prepared environment alone does not complete acceptance.
- FR-005 Keep the version and path of the Xcode or Android Studio that the user chose. Check the SDK, device, command and build features needed for each task separately. If a standalone Android SDK works, do not require an IDE. Prefer compatible existing tools, and do not claim a minimum version without evidence that a version is unsupported.

### Key data

Page and main IDs, instances and overrides, tokens per mode, transitions per state, fingerprints of the brief and builds, and separate verdicts for reads and runs.

## Success criteria

Judge the 29 rows of the [results](acceptance.md) and the three run environments separately. 140,000 KRW and clipped text fail for different reasons, and both pass after the fix. Real Design and Present are complete only when they were observed in that run.

## Assumptions

Use only test screens and synthetic stay data. Payment, real customer apps, remote deployment, permission changes and automatic edits back to code are out of scope.
