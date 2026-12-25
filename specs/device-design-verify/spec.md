# Multi-device design checks

Draftmaru compares a Figma Design source with its implementation on an iOS Simulator, an Android Emulator and a WebView over CDP. The parts are a persistent daemon (`draftmarud`), signed dynamic plans that run without restarting the plugin, a content-addressed binary store (`blob_store`), a three-layer comparison engine (`design_device_diff`), a canvas overlay that leaves the design untouched (`device_overlay.js`) and a review studio (`device_review_studio`).

Every run stays in Figma Design (`editorType: ["figma"]`, `mode: "default"`). It uses only local loopback sockets, `xcrun simctl`, `adb` and loopback CDP. It needs no Computer Use and no host hook.

## Requirements

- **REQ-V2-01** — Provide the persistent daemon `draftmarud` over WebSocket and Unix domain sockets, a SHA-256 binary blob store, dispatch of signed dynamic plans without restarting the plugin, and fast Figma readers that work in one pass or incrementally in $O(K)$.
- **REQ-V2-02** — Provide a device matrix (`targets × theme × font_scale × locale`) gated by a two-step approval hash, persistent loopback drivers for Android, iOS and WebView CDP, UI adapters for SwiftUI, Compose, React Native, Flutter and Web, and checks for 44pt/48dp touch targets, content hidden by the keyboard and the safe area. Refuse a `launch` step that would open nothing before the approval. A run is `passed` only when every check that the plan asked for ran, `failed` when a check found something, and otherwise `unverified`, with the names of what was not observed and how to get it. The theme, the text size and the language of the device return to their earlier values.
- **REQ-V2-03** — Provide a three-layer comparison engine. Layer 1 compares CIEDE2000 color, font, padding, radius and size. Layer 2 compares layout and accessibility. Layer 3 computes SSIM with OS chrome masked and stores a heatmap PNG blob. A comparison is `unverified` when a visible text or named layer of the design, its values, or one of the pictures it was given was not compared.
- **REQ-V2-04** — Provide a policy for allowed OS differences (`variance-policy`), one-click approval or waiver per item saved in `verdicts.json`, and an HMAC-SHA256 release sign-off receipt (`create_signoff`, `verify_signoff`) that binds the Figma revision, the SHA-256 of the canonical graph and the device diffs. The gate is `approved` only when every target passed. `verify_signoff` computes the gate from the targets again and returns the stricter one.
- **REQ-V2-05** — Compile Figma `flowStartingPoints` and `reactions` with a cycle-safe BFS, and export a multi-platform journey (`prototype_journey`) and a `device_farm` run manifest.
- **REQ-V2-06** — Connect the canvas overlay that does not change the user's layers (`device_overlay.js`), the local live token preview bridge (`live_token_bridge`), the review studio with a CSP (`device_review_studio`) and the `figma_feature` routing.

## Acceptance criteria

- **AC-V2-01** — Unit and mock integration tests check the WS/UDS daemon handshake, the round trip and tamper rejection of `DMBL` binary blobs, the integrity, expiry and reuse rejection of signed dynamic plans, and the improved latency of the incremental reader and relay at 2,000 Figma nodes.
- **AC-V2-02** — Tests against a loopback mock Android TCP agent, an iOS HTTP XCUITest runner and a WebView CDP server check that unapproved runs are blocked, that the matrix runs concurrently, that theme, font size and language are restored after an error, that a page with an HTTP error and an app that stopped fail, that a missing view tree, density, keyboard position or safe area, HTTP status or app state and a touch, scroll or swipe without any effect are `unverified` with exit code 3, and that `44pt`/`48dp` and keyboard failures are detected.
- **AC-V2-03** — Tests check the PNG round trip in pure Python and optional Pillow, CIEDE2000 precision, zero false positives for changes inside the OS chrome mask, detection of real content regressions and token or style drift, and heatmap blob storage.
- **AC-V2-04** — Tests check the default classification of OS differences, a passing comparison after a fingerprint-based waiver, a comparison that stays `unverified` when layers, values or one picture are missing, a gate that stays `unverified` when one target lacks evidence, also for a receipt of an earlier version, and the signature and tamper rejection of the sign-off receipt (`payload digest mismatch`).
- **AC-V2-05** — Tests check that a prototype graph with cyclic reactions (`NAVIGATE`, `BACK`, `ON_DRAG`, `URL`) compiles and converts to a spec that `device_farm.plan_matrix` accepts.
- **AC-V2-06** — A mock Figma sandbox run checks that source frames do not change (place, toggle, clear), that `jumpToDiscrepancy` respects page ownership, that output has a CSP and XSS escaping, that five live token outputs are produced, and that the studio and daemon complete a round trip.

## Preflight, observation and studio

- `REQ-V2-QA-HARDENING` — Provide `prototype_journey.py preflight`, the `execution_state` of `device_farm.py`, separate `capture_state` and `dom_observation_state`, and a report of the selection, viewport and zoom change around `jump`. Reject a dynamic `asset-export` and point to the static native export path. `device_review_studio.py serve` stops cleanly on `SIGTERM`. The image codecs are a separate module.
- `AC-V2-QA-HARDENING` — The unit regression tests `test_device_review_studio`, `test_design_device_diff`, `test_prototype_journey` and `test_device_farm` all pass.

## Evidence

The unit and mock integration tests check the contracts and performance numbers against loopback servers, mock UI trees and synthetic PNG frames. Visual and behavioral acceptance in a real Figma Desktop session with physical devices, simulators or emulators needs its own revision and sign-off receipt from a run the user approved. [Canonical graph](graph.json)
