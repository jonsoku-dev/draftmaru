# Feature specifications

[플랫폼별 시안과 실행 검수](002-platform-design/spec.md) · [정본 그래프](002-platform-design/graph.json) · [인수 결과](002-platform-design/acceptance.md)

[Codex 화면 정렬 검사와 인수 기준](alignment-audit/spec.md)

[현재 Design 변경을 정본 그래프에 반영하는 live sync](live-change-sync/spec.md)

[Figma Flow 내장 문서](plugin-docs/spec.md) · [문서 인수 그래프](plugin-docs/graph.json)

[개인용 펫 제작실](pet-studio/spec.md) · [펫 파일·이름 인수 그래프](pet-studio/graph.json)

[Codex 중심 중계·뷰어](codex-relay/spec.md) · [첫 실행과 로컬 환경 프로필](local-profile-init/spec.md) · [기능 판정 정책 그래프](../library/figma-profile/policy.json)

[제품 헌법](../CONSTITUTION.md) · [Figma Design 전용 설계 및 인수 계약](design-specialization/spec.md)

Canonical feature graph roots are listed in [graph-roots.json](graph-roots.json). That registry, rather than every directory beneath `specs/`, defines which graph roots are required and lets the checker detect a deleted registered graph. Evidence collections such as `design-inspection/` and the case inventory in `regression-program/` have different roles and do not require fictional duplicate graphs. Each registered graph remains the relationship inventory; prose and screens refer to its stable IDs where applicable.

| Feature | Requirements | Acceptance criteria | Status boundary |
| --- | --- | --- | --- |
| [Design native inspection](design-inspection/service-observations.json) | Scoped Design operations, CSS and canvas fidelity | Real browser, Figma and independent cloud evidence | [Runtime observations](design-inspection/service-observations.json) |
| [Responsive route imports](responsive-web/graph.json) | Each route and measured viewport | Editable native frames, CSS/media fidelity and ranked API observations | [API observations](responsive-web/api-observations.json) |
| [Editable web screens](editable-web/graph.json) | Browser observation, graph-bound local assets and native import | Four captured templates, edit preservation and stable reapply | [0.30 API observations](editable-web/api-observations.json) · [0.31 responsive-web API observations](responsive-web/api-observations.json) |
| [Graph review surfaces](graph-review/spec.md) | Planner, designer and developer review from one source | Design review board and Plugin API evidence | Actual sample and limits in linked graph |
| [Design API observations](design-inspection/scene-observations.json) | Figma Design scene, page, and document receivers | Sanitized exact-member getter and owned-write evidence | Owned fixture receipts: 265 read attempts, 8 restored writes, 79 successful-member edges, 9 deduplicated edges, and 5 attempt-only edges |
| [Readable Specifications](readable-specifications/spec.md) | `REQ-SPEC-01`–`REQ-SPEC-05` | `AC-SPEC-01`–`AC-SPEC-07` | Existing-page 16-target migration plus three new apps and a focused copy cover 636 connected targets; unrelated user-note and gated Dev Mode click cases remain unverified. |
| [Pre-Figma Quality Review](pre-figma-quality/spec.md) | `REQ-QUALITY-01`–`REQ-QUALITY-05` | `AC-QUALITY-01`–`AC-QUALITY-06` | Three controlled fixture apps passed source/native geometry checks; utility warnings were reviewed and aesthetic production approval remains separate. |
| [Workspace Activity](workspace-activity/spec.md) | `REQ-ACTIVITY-01`–`REQ-ACTIVITY-04` | `AC-ACTIVITY-01`–`AC-ACTIVITY-06` | Execution-linked history and the earlier native activity screen. The current registered viewer reports status and Codex presents the history. |
| [Startup Freshness and Safe Update](startup-freshness/spec.md) | `REQ-UPDATE-01`–`REQ-UPDATE-06` | `AC-UPDATE-01`–`AC-UPDATE-08` | Loaded-runtime identity and explicit revision-checked retirement are covered separately from package installation/update/recovery. See executed verification. |
| [Live Design change sync](live-change-sync/spec.md) | `REQ-LIVE-01`–`REQ-LIVE-05` | `AC-LIVE-01`–`AC-LIVE-08` | Source contract and one private event/queue observation are recorded. Figma actor attribution and continuous delivery guarantees remain unavailable. |
| [Local Metrics and Headless Observability](metrics-export/spec.md) | `REQ-METRIC-01`–`REQ-METRIC-08` | `AC-METRIC-01`–`AC-METRIC-11` | Default private local history and design context, rework evidence and opt-in Pull, Push, Slack and REST. |
| [Generic Native Mobile App Verification](native-app-verify/spec.md) | `REQ-APP-01`–`REQ-APP-05` | `AC-APP-01`–`AC-APP-05` | Approval-gated verification on dedicated iOS Simulator and Android Emulator with PNG + view-tree checks; real device runs and WebViews stay outside scope. |
| [Multi-Device Design Verification (v2)](device-design-verify/spec.md) | `REQ-V2-01`–`REQ-V2-06` | `AC-V2-01`–`AC-V2-06` | Persistent WS/UDS daemon, binary blob store, multi-device matrix farm, tri-layer Design-vs-Device diff, prototype journey compiler, non-destructive canvas overlay, live token preview, and studio. |
| [Design canvas operations](design-operations/spec.md) | `REQ-OPS-01`–`REQ-OPS-10` | `AC-OPS-01`–`AC-OPS-16`, `AC-OPS-LIVE-01`–`AC-OPS-LIVE-04` | Create and edit Figma Design content from a checked JSON document, with rollback, receipts, renders, kit, patterns and lint. Checked with a fake Figma only; the live criteria are open. |
| [User-submitted diagnostic reports](feedback-collection/spec.md) | `REQ-FEEDBACK-01`–`REQ-FEEDBACK-03` | `AC-FEEDBACK-01`–`AC-FEEDBACK-03` | Explicit submission, scoped collection and weekly review of opt-in samples. |

The graphs follow the repository’s [evidence graph contract](../skills/figma-flow/references/graph-contract.md). The supplied request is the source for observed requirement nodes. No implementation, local test, browser, or Figma result is asserted by registration alone.

Feature acceptance statuses are not promoted by mock checks.

## Test execution plans

The [regression case inventory](regression-program/cases.json) for the multi-page app and input regression program records planned coverage and scoped execution witnesses. Complete-case status stays unverified until all applicable requirements are met; owner-local receipts are not shipped proof for a new fork. It is not a product relationship graph.

## Interactive web conversions

- [웹 캐러셀의 Design 프로토타입 변환](interactive-web/carousel.md) · [정본 그래프](interactive-web/graph.json)
- [웹 탭 전환의 Design 프로토타입 변환](interactive-web/tabs.md) · [정본 그래프](interactive-web/graph.json)
- [웹 SaaS FAQ 아코디언의 Design 프로토타입 변환](interactive-web/disclosure.md) · [정본 그래프](interactive-web/graph.json)
