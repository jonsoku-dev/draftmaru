# Feature specifications

Each feature has a specification with requirements and acceptance criteria, and a canonical graph that links them to code and tests. The product scope comes from the [product constitution](../CONSTITUTION.md).

## Features

| Feature | Requirements | Acceptance criteria | What is verified |
| --- | --- | --- | --- |
| [Figma Design specialization](design-specialization/spec.md) | Design-only scope, equal hosts and automated refactoring | Contract checks and real Design runs | Live criteria need a rerun in a real file. |
| [Codex relay and Figma viewer](codex-relay/spec.md) · [control parity](codex-relay/parity.md) | Requests and approval in Codex, status in Figma | `AC-FIRST-READ`, `AC-QUICK-SETUP`, `AC-SETUP-PAGE`, `AC-SERVER-STOP`, `AC-RELAY-*`, `AC-ASSET-*` | See the linked graph. |
| [Automatic profile](local-profile-init/spec.md) · [policy](../library/figma-profile/policy.json) | Account, file and mode detection without questions | `PROFILE-01`–`PROFILE-04` | See the linked graph. |
| [Design canvas operations](design-operations/spec.md) | `REQ-OPS-01`–`REQ-OPS-10` | `AC-OPS-01`–`AC-OPS-16`, `AC-OPS-LIVE-01`–`AC-OPS-LIVE-04` | Checked with a fake Figma only. The live criteria are open. |
| [Pre-Figma quality review](pre-figma-quality/spec.md) | `REQ-QUALITY-01`–`REQ-QUALITY-05` | `AC-QUALITY-01`–`AC-QUALITY-06` | Three controlled fixture apps passed source and native geometry checks. Aesthetic approval is separate. |
| [Readable specifications](readable-specifications/spec.md) | `REQ-SPEC-01`–`REQ-SPEC-05` | `AC-SPEC-01`–`AC-SPEC-07` | An existing page with 16 targets, three new apps and a focused copy cover 636 connected targets. Unrelated user notes and Dev Mode clicks are unverified. |
| [Alignment audit](alignment-audit/spec.md) | Measured alignment on web screens and Design nodes | 0.5 px baseline deviation in the viewer | See the linked graph. |
| [Graph review](graph-review/spec.md) | Planner, designer and developer review from one source | Design review board and Plugin API evidence | The linked graph lists the actual sample and its limits. |
| [Live Design change sync](live-change-sync/spec.md) · [formal models](live-change-sync/formal/README.md) | `REQ-LIVE-01`–`REQ-LIVE-05` | `AC-LIVE-01`–`AC-LIVE-12` | One private event and queue observation is recorded. Who made a change and continuous delivery are not guaranteed. |
| [Workspace activity](workspace-activity/spec.md) | `REQ-ACTIVITY-01`–`REQ-ACTIVITY-03` | `AC-ACTIVITY-01`–`AC-ACTIVITY-04` | The viewer reports status. Codex presents the history. |
| [Startup check and safe update](startup-freshness/spec.md) | `REQ-UPDATE-01`–`REQ-UPDATE-06` | `AC-UPDATE-01`–`AC-UPDATE-08` | Loaded-runtime identity and task retirement are covered separately from package installation, update and recovery. |
| [Metrics and reports](metrics-export/spec.md) | `REQ-METRIC-01`–`REQ-METRIC-08` | `AC-METRIC-01`–`AC-METRIC-11` | Private local history by default. Pull, Push, Slack and REST are opt-in. |
| [User-submitted diagnostic reports](feedback-collection/spec.md) | `REQ-FEEDBACK-01`–`REQ-FEEDBACK-03` | `AC-FEEDBACK-01`–`AC-FEEDBACK-03` | Explicit submission, scoped collection and weekly review of opt-in samples. |
| [Platform-specific drafts and run checks](002-platform-design/spec.md) · [results](002-platform-design/acceptance.md) | `FR-001`–`FR-005` | 29 measured rows and three run environments | 28 rows are measured and one is blocked. |
| [Native mobile app checks](native-app-verify/spec.md) | `REQ-APP-01`–`REQ-APP-05` | `AC-APP-01`–`AC-APP-05` | Approval-gated checks on a dedicated iOS Simulator and Android Emulator. Physical devices and WebViews are out of scope. |
| [Multi-device design checks](device-design-verify/spec.md) | `REQ-V2-01`–`REQ-V2-06` | `AC-V2-01`–`AC-V2-06` | Checked with loopback servers and synthetic frames. Real sessions need their own evidence. |
| [Built-in documentation](plugin-docs/spec.md) | Documentation served by the plugin | See the linked specification | See the [graph](plugin-docs/graph.json). |
| [Pet studio](pet-studio/spec.md) | `FR-001`–`FR-008` | `AC-PET-QA-SEPARATION` | See the linked graph. |

### Web conversions

| Feature | Covers | Evidence |
| --- | --- | --- |
| [Web carousel](interactive-web/carousel.md) | Swipe, autoplay and edge behavior as a Design prototype | [Graph](interactive-web/graph.json) |
| [Web tabs](interactive-web/tabs.md) | Observed tab clicks as a Design prototype | [Graph](interactive-web/graph.json) |
| [Web FAQ accordion](interactive-web/disclosure.md) | Open, close and switch as a Design prototype | [Graph](interactive-web/graph.json) |
| [Responsive route imports](responsive-web/graph.json) | Each route and measured viewport as editable native frames | [API observations](responsive-web/api-observations.json) |
| [Editable web screens](editable-web/graph.json) | Four captured templates, preserved edits, stable reapply, and one command from an address to a frame (`REQ-WEB-ONE-COMMAND`) | [API observations](editable-web/api-observations.json) |

### Observed Figma APIs

| Record | Covers |
| --- | --- |
| [Service observations](design-inspection/service-observations.json) | Design operations, CSS and canvas fidelity |
| [Scene, page and document observations](design-inspection/scene-observations.json) | Getter reads and writes on an owned fixture: 265 read attempts, 8 restored writes, 79 successful-member edges, 9 deduplicated edges and 5 attempt-only edges |

## Canonical graphs

[graph-roots.json](graph-roots.json) lists the canonical feature graphs. That registry, rather than every directory beneath `specs/`, defines which graph roots are required, so the checker can detect a deleted graph. Evidence collections such as `design-inspection/` and the case inventory in `regression-program/` have different roles and need no graph of their own.

Graphs follow the [evidence graph contract](../skills/draftmaru/references/graph-contract.md). The original request is the source of `observed` requirement nodes. Registering a node does not claim an implementation, a test run or a Figma result. Mock checks never raise an acceptance status.

## Regression cases

The [regression case inventory](regression-program/cases.json) records planned coverage and scoped run evidence for multi-page apps and input regression. It is not a product relationship graph. A case stays unverified until it meets every applicable requirement. Receipts kept only on the owner's machine are not proof for a fork.
