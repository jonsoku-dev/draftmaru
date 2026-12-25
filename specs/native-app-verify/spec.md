# Native mobile app checks

Draftmaru runs any native app of the user on a registered, dedicated iOS Simulator or Android Emulator. It captures screenshots and the view hierarchy, looks for missing, clipped, off-screen and overlapping text, and writes a standalone report (`result.json`, `report.html`).

Name an iOS app by its `.app` or `bundle_id`. Name an Android app by its `.apk` or `package` and `activity`. The checks use only `xcrun simctl`, `xcodebuild`, `xcrun xcresulttool`, `adb`, `uiautomator` and `screencap`. They need no Computer Use and no host hook. Physical devices over USB and remote debugging of WebViews inside an app are out of scope.

## Requirements

- **REQ-APP-01** — Select any user app on a dedicated simulator or emulator by `bundle_id`/`.app` or `package`/`.apk`/`activity`. Gate the run in two steps with the binary fingerprint and an approval hash.
- **REQ-APP-02** — On an Android Emulator, optionally install the app, switch to large text (`font_scale`) and restore it, run the steps `launch`, `open_url`, `tap`, `input_text`, `back` and `wait`, collect the `uiautomator` view tree and capture with `screencap`.
- **REQ-APP-03** — Judge the view tree for expected text, resource IDs, forbidden text, `offscreen`, `zero-area`, `clipped` and sibling text `overlap`. Mark a step whose view tree was not observed, such as an iOS direct run, as `tree_status: "unobserved"`. Never pass its tree assertions. A run is `passed` only when every check that its steps asked for ran. It is `failed` when a check found something, and otherwise `unverified`, with the names of what was not observed and how to get it. An app that stopped fails. The home screen fails too, except after `back` or after a step with `require_tree: false` that does not open the app.
- **REQ-APP-04** — `verify` independently rechecks the integrity of `result.json` and the step PNGs and repeats the tree judgment. The offline HTML report (`report.html`) has a CSP.
- **REQ-APP-05** — The feature router (`tools/figma_feature.py`) and the [guide](../../docs/guide.md#native-app-verify) lead to both the sample booking app check and the check of a user's own app.

## Acceptance criteria

- **AC-APP-01** — `run` without `--approve` returns only the request JSON and its SHA-256 approval hash. It does not install, launch or tap. A wrong approval hash, a symbolic link, an invalid identifier and an action that iOS direct does not support, such as `tap`, are rejected before the run.
- **AC-APP-02** — In a mock Android run, `install`, the `--large` `font_scale` switch and restore, a tap on coordinates from a `uiautomator` selector, `open_url`, `back`, PNG validation and the `result.json` record all work.
- **AC-APP-03** — The shared tree evaluator detects missing `expect_text`, `forbid_text`, `offscreen`, `zero-area`, `clipped` (ellipsis, flag or beyond the parent bounds) and sibling text `overlap`. With `nodes=None`, tree assertions fail as `tree-unobserved`. A missing view tree and a touch or `back` without any effect are `unverified` with exit code 3, unless the step says `require_tree: false` for the view tree. A touch outside the screen is refused.
- **AC-APP-04** — Mock runs cover iOS direct (`.app`/`Info.plist` fingerprint, Dynamic Type restore) and iOS XCUITest (`.xcresult` screenshots and tree attachments). `verify` rejects altered PNGs, approval hashes and verdicts, and reads reports of earlier versions. `report.html` keeps its CSP, HTML escaping and the badge for unobserved steps.
- **AC-APP-05** — The `init` subcommand and `figma_feature.route` return the native app and mobile check routes without breaking the existing web booking check route.

## Evidence

The unit and mock tests in [tests/test_native_app_verify.py](../../tests/test_native_app_verify.py) check the local contract, parsing, judgment and reporting. To accept the behavior of a real app, the user approves a run on a dedicated iOS Simulator or Android Emulator and checks its `result.json` and step PNGs. [Canonical graph](graph.json)
