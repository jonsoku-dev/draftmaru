---
name: figma-flow
description: Turn briefs into verified Figma Design screens, token-synced specs, and frontend implementations using a canonical JSON graph and local Codex-controlled workflow. Honor narrower requested scope.
---

# Figma Flow

## 핵심 불변 원칙

1. **정본 소유권**: 하나의 정본 JSON 그래프가 관계(`requirement → screen → action → acceptance → test`)를 소유하고, 명시적으로 선택한 원본이 사실을 소유한다. 그래프·해시·로컬 테스트만으로 실제 브라우저·Figma 실행을 증명할 수 없다.
2. **필수 시작 검사 (제품 작업 선행)**: 로컬 산출물·웹 결과·텍스트 분석을 포함한 모든 제품 작업 전에(Figma 접근 허용 + 등록 작업공간 확인 시) 실제 설치 루트에서 `require`를 먼저 통과한다.
3. **대화 · 수동 뷰어 분리**: 요청·선택·승인·보고는 플러그인을 설치한 에이전트의 대화에서 처리한다. Figma 패널은 파일·페이지·선택·연결·실행 상태만 표시하며 별도 채팅·프로필·승인·작업 버튼을 추가하지 않는다.
4. **외부 도구 비의존**: Computer Use, 호스트 hook, Dev Mode, 공식 Figma MCP를 필수 의존성으로 요구하지 않는다.
5. **외부 검증 필수**: 모든 통과 주장에는 외부 실행 근거(명령 종료 코드, 실제 readback, 브라우저/시뮬레이터 캡처)를 연결하고 미검증 범위는 `unverified`/`blocked`로 남긴다.

## 필수 시작 및 작업공간 절차

1. **문서 전용 요청**(“문서 열어줘”, “日本語のドキュメントを開いて” 등)은 시작 검사와 무관하게 [내장 문서 스킬](../figma-flow-docs/SKILL.md)의 `tools/open_docs.py`를 사용한다.
2. **작업공간 상태 선확인**: 새 채팅·재개 시 `python3 -B tools/figma_control.py setup-status`로 기억된 작업공간과 연결을 먼저 조회한다. `already_configured: true`이면 초기 등록(`init`·`enable`)을 반복하지 않고 `next_action`(`start-serve`, `reopen-plugin`, `inspect-profile`)만 수행한다. 최초 연결·복구는 [환경과 등록 복구](../figma-plugin-setup/SKILL.md)를 따른다.
3. **시작 검사 실행**:
   - `python3 -B "$PLUGIN_ROOT/tools/plugin_startup.py" require --figma-access allowed --workspace "$WORKSPACE"`
   - 로컬 제작·변환 도구는 `--` 뒤에 패키지 상대 경로로 묶어 실행한다. 차단 시 진단(`check`/`ensure`/`native`)과 안내 외의 쓰기·읽기를 중단한다([시작과 복구 계약](../../docs/guide.md#automatic-startup), [설치한 곳에 따른 릴리스 확인](../../CONSTITUTION.md#canonical-release-lineage)). `ready-unverified-source`는 포크·다른 마켓플레이스·ZIP·오프라인 설치의 정상 결과다. 알리고 계속하며, 원본으로 다시 설치하거나 갱신하라고 요구하지 않는다.
4. **Computer Use 없는 연결 대기**: `figma_control.py metrics doctor --workspace "$WORKSPACE"` 및 `metrics watch --workspace "$WORKSPACE" --until-ready`로 상태를 비대화형 확인한다([메트릭 노출 계약](../../specs/metrics-export/spec.md)).

## 요청별 라우팅 표

| 요청 유형 | 먼저 실행할 명령 | 정본 참조 문서 |
|---|---|---|
| 실행 검수 (웹 · iOS · Android · 사용자 앱) | `python3 -B tools/figma_feature.py route "요청"` | [등록된 검수 시나리오](../../docs/guide.md#platform-review), [환경과 등록 복구](../figma-plugin-setup/SKILL.md) |
| 멀티 디바이스 팜 · 3계층 비교 · 여정 · 스튜디오 | `python3 -B tools/figma_feature.py route "device farm"` | [멀티 디바이스 검수 가이드](../../docs/guide.md#device-design-verify), [멀티 디바이스 검수 사양](../../specs/device-design-verify/spec.md) |
| 저장소 자체 수정 · 검증 | `python3 -B tools/maintenance.py check` | [실행 검증 프로필](../../docs/maintenance-verification.md), [산출물 정리 절차](../../docs/maintenance-verification.md#검증-산출물-정리) |
| **캔버스에서 만들기 · 고치기 (기본 경로)** — 화면, 레이어, 컴포넌트, 변수, 스타일, 프로토타입, 모션 | `python3 -B tools/design_ops.py look --outline --workspace "$WORKSPACE" --file-key "$FILE_KEY" --page-id "$PAGE_ID"` | [캔버스에 그리고 고치기](references/design-ops.md), [Figma Design 기능 목록](../../docs/figma-capabilities.md) |
| 디자인 시스템 · 화면 뼈대 시작 | `python3 -B tools/design_kit.py list` / `python3 -B tools/design_patterns.py list` / `tools/design_craft.py theme` | [재료 고르기](references/design-ops.md#순서), [시각 품질 요구사항](references/visual-quality.md) |
| 공개 기능 라우팅 · 맞춤 SDK | `python3 -B tools/figma_feature.py route FEATURE` | [기능별 실행 경로](references/figma-feature-routes.md), [SDK 프로젝트](../../docs/figma-sdk-project.md) |
| 작업공간 제어 · 선택 읽기 · 이력 | `figma_control.py context` / `select-node` / `selection-info` | [기능 대조표](../../specs/codex-relay/parity-inventory.json), [설치·작업 목록 가이드](../../docs/guide.md) |
| UI · 리디자인 · 캠페인 착수 | `python3 -B tools/skill_dependencies.py --check` + `tools/route_design.py` | [동봉 의존성 계약](references/skill-dependencies.md), [자동 라우팅](references/design-routing.md), [방향·검토](references/direction-selection.md) |
| 시각 제작 · 비평 · 품질 게이트 · 리팩토링 | `tools/prepare_design_review.py` + `tools/check_project.py` + `tools/design_quality.py --expert --aesthetic` + `tools/figma_refactor.py` | [디자인 검토](references/design-review.md), [Unslop](references/unslop.md), [시각 품질 요구사항](references/visual-quality.md) |
| 실환경 데스크톱 인수 (`live-acceptance`) | `tools/figma_live_accept.py check-env` / `run` / `verify-evidence` | [설치·작업 목록 가이드](../../docs/guide.md#시니어-아키텍처--anti-slop-미학--기존-파일-리팩토링--실환경-검증-v22) |
| 브라우저 · 오리진 등록 · 정렬 검사 | 허용 오리진 등록 도구 | [허용 호스트·오리진 등록](references/browser-access.md), [정렬 검사 사용법](../../docs/guide.md#alignment-audit) |
| 모바일게임 캠페인 | `tools/campaign_forms.py` | [형태별 정의](../../library/campaign-forms.json), [캠페인 레퍼런스](references/campaign-library.md) |
| Figma 전달 · 스펙 · 토큰 동기화 · 변경 감시 | `tools/design_bundle.py` / `specifications.py` / `figma_follow.py` | [필수 네이티브 전달 검사](references/local-design-audit.md#필수-네이티브-전달-검사-0130), [Figma 워크플로](references/figma-workflow.md), [토큰 동기화](references/token-sync.md), [변경 동기화](../../specs/live-change-sync/spec.md), [등록된 요구사항](../../specs/README.md) |
| 검토 재개 · 전후 비교 · 문구 배치 | `status` / `inspect-flow --require-text-geometry` | [검토 상태](../../docs/guide.md#review-status), [생성 단계의 문구 배치](../../docs/guide.md#generation-text-layout), [수정 전후 비교](../../docs/guide.md#compare-flow), [읽기 스펙](../../docs/guide.md#readable-specifications) |
| 로컬 브리프 · 카탈로그 · 초안 빌드 | `tools/idea_catalog.py` / `check_project.py` | [그래프 계약](references/graph-contract.md), [실행 기록](references/run-record.md), [초안 빌드](references/draft-build.md), [라이브 예제](references/live-example.md), [워크플로 그림](references/workflow.generated.md) |

## 핵심 실행 규칙 (요약)

- **캔버스 작업 순서**: 보기(`look --outline`) → 정하기 → 테마·키트·패턴 → `check` → `run` → PNG를 직접 열어 보기 → 고치기(최대 3회, 더 나은 쪽을 남김) → 보고. 파일에 있는 변수·스타일·컴포넌트를 먼저 쓴다. 결과가 `uncertain`이면 결과의 `next` 명령으로 영수증을 읽기 전까지 다시 실행하지 않는다. 형식과 복구는 [design-ops](references/design-ops.md)를 따른다.
- **`prepare` 경로가 맞는 경우**: 정본 graph 동기화와 가져오기, revision과 이전 값에 고정한 `native-edit`, `auto-refactor`, 웹 화면 변환, 영수증이 필요한 에셋 교환. 새 방향을 고르는 요청은 캔버스 작업보다 [방향·검토](references/direction-selection.md)가 먼저다. 개발 전달에는 캔버스 작업 뒤에도 네이티브 전달 검사가 필요하다.
- **첨부 분석 & 디자인 시스템**: 브리프·보고서·HTML·캡처(`research.md`)의 원본 경로·뷰포트·해시를 기록하고, 관찰·해석·미확인을 구분한다. 디자인·개발 동시 요청 시 [Figma 검토와 확정](references/direction-selection.md#디자인과-개발을-함께-요청한-경우) 순서를 거쳐 `admit-implementation` 통과 후에만 앱 구현으로 이동한다.
- **시안 제작 (`--mode direct|compare`)**: `direct`는 구체적 사용자 지시를 `admit-direct`로 연결하고 비교를 꾸며내지 않는다. `compare`는 2~3개 안 제시 후 사용자 선택을 기다린다. 로고는 실제 이미지 생성 원본에서, 아이콘은 편집 가능한 벡터로 만든다. 구조·대비 통과는 시각 품질을 증명하지 않으며, 실제 원본·미리보기에서 위계·타이포·반응형을 비평하고 긴 문구/모바일 resize probe를 저장한다. 상태 전이 정본은 `library/workflow.json`·`tools/workflow.py`·`tools/app_states.py`를 사용한다.
- **로컬 실행 및 엄격 그래프 게이트**:
  1. **계약 추출**: 요구사항·화면·상태·액션·인수 기준 ID를 부여하고 명시·추정·미상을 구분한다.
  2. **정본 그래프 & 화면 명세 작성**: 동일 ID로 연결하고 생성된 투영으로 사람 검토를 대체하지 않는다.
  3. **허용 범위 구현**: `localStorage` 등 다중 쓰기 경합에는 트랜잭션 검증을 적용하고 diff를 확인한다.
  4. **엄격 검증 게이트 실행**: `graph.py validate GRAPH --strict-local` 및 `graph.py render GRAPH --strict-local --out-dir NEW_DIRECTORY` 오류를 해소한다. 신규 기준선은 `check_project.py --init`, 기존 프로젝트는 `ssot.py snapshot ... --scope local-only` → `ssot.py check` 후 `trace_report.py GRAPH --check CHECK_JSON --out NEW_FILE.html`로 보고서를 생성한다. Figma의 화면이나 컴포넌트를 만들거나 바꾸는 작업(맞춤 SDK·번들 포함)은 `bindings.native_handoff`와 `check_project.py` 네이티브 게이트를 통과하고 `screen-spec.json`·`screen-spec.md`를 생성해야 완료로 보고할 수 있다(순수 로컬 작업만 `not_requested`). `run`의 결과가 `completion.scope: edit`인 [작은 수정](references/design-ops.md#완료-기준)은 이 묶음을 만들지 않는다.
  5. **이력·변경 관리**: 검토 재개 시 `review.blockers`·`review.next_action`을 확인하고, 기존 매니페스트(`check_project.py MANIFEST --previous-graph OLD_GRAPH`)의 stale 이력을 임의로 지우지 않는다. 불확실한 쓰기는 `status`와 실제 읽기로 대조한다.

## 핵심 CLI 예시 (Few-shot)

```sh
# 예시 1: 필수 시작 검사 + 공개 기능 라우팅
python3 -B "$PLUGIN_ROOT/tools/plugin_startup.py" require --figma-access allowed --workspace "$WORKSPACE" -- tools/figma_feature.py route "components"

# 예시 2: 기존 작업공간 상태 선확인 (중복 등록 방지)
python3 -B tools/figma_control.py setup-status

# 예시 3: 캔버스 보기 → 문서 검사 → 적용과 이미지 확인
python3 -B tools/design_ops.py look --outline --workspace "$WORKSPACE" --file-key "$FILE_KEY" --page-id "$PAGE_ID"
python3 -B tools/design_ops.py check ./run/screen.json
python3 -B tools/design_ops.py run ./run/screen.json --workspace "$WORKSPACE" --file-key "$FILE_KEY" --page-id "$PAGE_ID" --out-dir ./run/round-1

# 예시 4: 로컬 그래프·SSOT 엄격 검증 및 추적 리포트 생성
python3 -B skills/figma-flow/scripts/graph.py validate GRAPH --strict-local
python3 -B skills/figma-flow/scripts/ssot.py snapshot --brief BRIEF --graph GRAPH --bindings BINDINGS --scope local-only --out ./run/manifest-001.json
python3 -B skills/figma-flow/scripts/trace_report.py GRAPH --check ./run/check.json --out ./run/trace.html

# 예시 5: 기존 Figma 파일 자동 리팩토링 및 실환경 데스크톱 인수
python3 -B tools/figma_refactor.py plan --readback READBACK_JSON --file-key "$FILE_KEY" --page-id "$PAGE_ID" --out ./run/refactor-plan.json
python3 -B tools/figma_live_accept.py run --workspace "$WORKSPACE" --with-fast-read --out ./run/live-accept.json
```

## 전달 및 종료 체크리스트

- [ ] 실제 산출물 경로·해시, 그래프 및 연결 화면 명세, 실행한 명령과 종료 코드를 함께 보고한다.
- [ ] [작은 수정](references/design-ops.md#완료-기준)은 바꾼 레이어, 이전 값과 새 값, 직접 연 PNG만 보고한다. 아래의 전달 산출물은 화면·컴포넌트 작업에 적용한다.
- [ ] 화면·컴포넌트 전달은 `native-handoff.json`, `screen-spec.json`, `screen-spec.md` 상태를 포함하며, 미통과 시 `pending_native_handoff` 또는 `blocked`로 명시한다.
- [ ] 캔버스 작업은 바꾼 레이어의 이름과 ID, 직접 열어 본 마지막 PNG 경로, 고친 횟수와 남은 문제를 적는다. `applied`를 디자인 검토 통과로 보고하지 않는다.
- [ ] 선언된 커버리지, 파일 최신성(`ssot check`), 실제 브라우저/Figma 런타임 검증 결과를 섞지 않는다.
- [ ] 완료된 요청 범위, 가정, 남은 차단 요인, 실행 가능한 첫 다음 행동을 적고, 권한 없는 푸시·배포·범위 확대를 수행하지 않는다.
- [ ] Design 산출물에는 화면 `layout_grids`(`GridStyle`), `VERTICAL`/`HORIZONTAL`/`GRID` Auto Layout(수동 좌표 오차 방지를 위한 `origin` 솔버 포함), 2계층 Scoped Variables(`Primitive -> Semantic`, `1..16` 다중 모드 + Starter 1-mode 폴백 + `WEB` `codeSyntax`), 로컬 `TextStyle`/`EffectStyle`/`GridStyle` 캐시 재사용(`text_style_promotions`/`effect_style_promotions`/`grid_style_promotions`), `component_properties`(`TEXT`/`BOOLEAN`/`INSTANCE_SWAP`) 및 `exposed_instances`를 포함한 다축 `ComponentSet`·`SectionNode` 라이브러리 정리를 기본값으로 포함하고 `design_quality.py --expert --aesthetic`로 검증한다. 기존 파일 정리에는 `tools/figma_refactor.py`(`auto-refactor`), 실제 데스크톱 인수 검증에는 `tools/figma_live_accept.py`(`live-acceptance`)를 사용한다.
