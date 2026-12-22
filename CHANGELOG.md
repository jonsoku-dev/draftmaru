# 변경 기록

각 항목의 형식은 [변경 기록 형식](CONTRIBUTING.md#changelog-format)을 따릅니다.

1.13.0에서 공개 저장소 이력을 새로 시작했습니다. 1.12.0 이하의 커밋·태그·PR·GitHub Release는 더 이상 공개되지 않습니다. 아래 1.9.1~1.12.0 항목은 그 기간의 변경을 커밋 없이 판단할 수 있도록 다시 정리한 것입니다. 1.12.0 이하 버전 위에 자기 패치를 얹어 쓰고 있다면 [최신 버전으로 옮기기](docs/migrating/1.13.md)를 먼저 읽으세요. 1.9.0 이하 항목은 포함하지 않습니다.

## 2.5.0 · 2026-12-23

Codex가 숙련된 디자이너처럼 Figma Design을 직접 그리고 고칩니다. Plugin API로 쓸 수 있는 작업과 속성을 모두 다루고, 결과를 스스로 검사하며, 실패하면 바꾼 것만 되돌립니다. 누구나 이 저장소를 가져다 자기 플러그인으로 쓸 수 있도록 조건도 낮췄습니다.

- 영향 영역: 플러그인 본체 · 패널 · 시작 점검 · 스킬 · 도구 · 라이브러리 · 문서 · 테스트 · CI
- 변경:
  - 캔버스 편집(`tools/design_ops*.py`, `figma-bridge/design_ops*.js`, `library/design-ops/**`): 화면, 컴포넌트와 베리언트, 변수와 스타일, 그리드, 프로토타입, 모션, 3D, 영상 내보내기를 한 묶음으로 실행합니다. 다루는 기능과 못 하는 기능은 [기능 목록](docs/figma-capabilities.md)에 있습니다. 묶음이 실패하면 묶음이 바꾼 값만 되돌리고, 그 사이 사람이 한 작업은 남깁니다.
  - 디자인 키트와 화면 패턴(`tools/design_kit*.py`, `tools/design_pattern*.py`): 토큰, 글자 크기 체계, 컴포넌트, 한국어·일본어·영어 화면 패턴을 만듭니다. `tools/design_lint.py`가 대비, 정렬, 간격, 글자 넘침, 이름을 검사하고 고칠 값을 알려 줍니다. `tools/design_preview.py`는 Figma 없이 결과를 그려 봅니다.
  - 상황별 안내(`panel-ui/src/codexGuide.mjs`, `panel-ui/src/CodexPrompt.jsx`): 연결이 끊기거나, 서버가 꺼지거나, 버전이 다르거나, 작업이 실패하면 패널의 펫이 할 일을 말하고 Codex에 보낼 문장을 복사하게 해 줍니다.
  - 배포 조건(`CONTRIBUTING.md`, `CONSTITUTION.md`, `tools/plugin_startup.py`, `tools/startup_host_adapter.py`, `.claude-plugin/**`): 포크, 이름 변경, 판매, 다른 마켓플레이스 등록에 허락이나 계보 증명이 필요 없습니다. 라이선스 고지만 남기면 됩니다. 원본이 아닌 곳에서 설치하면 막지 않고 `ready-unverified-source`로 알립니다. Claude Code에서도 설치할 수 있습니다. 2.5.0부터는 마켓플레이스에 `--ref 태그`로 고정한 설치본이 그 버전에 머뭅니다. 2.4.0 이하에서 고정한 설치본은 이번에 2.5.0으로 올라오고 고정이 풀립니다. [다시 고정하는 방법](docs/guide.md#updates)
  - 안전: 동봉한 Impeccable·Unslop에서 실행 스크립트를 빼고 글만 남겼습니다. `--socket`은 소유자만 쓸 수 있는 폴더(권한 0700)의 소켓만 받습니다. 이전에는 폴더 권한을 대신 바꿨습니다. 거부되면 `chmod 700 폴더`를 실행합니다. `--auto-allow`는 막힌 사이트를 열지 않습니다. 테스트와 웹 캡처용 브라우저는 다운로드 폴더에 파일을 남기지 않습니다.
  - 라이브러리: npm, Python, 컨테이너, CI, 동봉 소스를 최신 안정 버전으로 올렸습니다. 버전, 라이선스, 알려진 취약점, 올리지 않은 이유는 [OSS 조사표](docs/oss-inventory.md)에 있습니다. `package-lock.json`을 저장소에 넣었습니다.
  - 기기 검토(`tools/device_farm.py`, `tools/design_device_diff.py`, `tools/device_review_studio.py`): 시험이 끝나면 바꾼 테마와 글자 크기를 기기의 원래 값으로 되돌립니다. 화면 방향 축과 지원하지 않는 동작은 완료로 적지 않고 거부합니다. 화면 비교는 투명 배경과 겹친 칠의 불투명도를 Figma처럼 읽습니다. 웹 페이지는 데이터를 다 받을 때까지 기다린 뒤 확인합니다. 제어 서버를 설정하기 전에 남긴 확인 서명도 계속 유효합니다. `device_review_studio.py render --workspace`는 저장된 스크린샷을 검토 페이지에 넣습니다.
  - 토큰 이름(`tools/live_token_bridge.py`): 이름 충돌을 출력 형식마다 따로 검사합니다. 쓸 수 없는 형식은 건너뛰고 이유를 알리며, 나머지는 만듭니다.
  - 작업 공간 이름(`tools/figma_workspace.py`): `refresh --alias`와 `init --alias`로 기존 작업 공간의 이름을 바꿀 수 있습니다. 이전에는 실패하면서 작업 공간을 못 쓰게 만들었습니다. 2.4.0에서 이미 그렇게 된 작업 공간은 자동으로 풀리지 않습니다. 작업 공간 `identity.json`의 `alias`를 바꾸기 전 이름으로 되돌리고(이름이 없었으면 `null`) `refresh --alias`를 다시 실행합니다.
  - 로컬 서버 시작(`tools/local_endpoint.py`를 쓰는 미리보기·검토·동기화·의견 수집 명령): 시작할 때 컴퓨터 이름을 조회하지 않습니다. 이름 조회가 느린 환경에서 30초 넘게 멈추던 문제를 없앴습니다.
  - 업데이트 뒤 안내(`tools/control_setup_cli.py`): 예전 버전의 제어 서버가 아직 켜져 있으면 포트 충돌이 아니라 서버를 다시 시작하라고 알립니다.
  - 정리: 아무도 부르지 않는 함수·검사·문서를 지웠습니다. `tools/figma_api_audit.py`, 쓰이지 않던 예전 부분 동기화 함수와 플러그인 메뉴 경로, 예전 패널 화면 설명, 옮기기 안내에 적혀 있던 버전별 `.files` 이름 목록이 여기에 들어갑니다. 그래프 변경을 골라 적용하는 기능과 릴리스에 붙는 `.files`는 그대로입니다.
- 직접 패치했다면 확인할 점:
  - 포크, 사설 저장소, 다른 마켓플레이스에서 설치한 플러그인은 더 이상 자동으로 갱신되지 않습니다. 새 버전은 `latest_tag`로 알리기만 하므로 그 마켓플레이스에서 직접 갱신합니다. 버전이나 태그가 맞지 않을 때 막고 새 릴리스로 갱신하던 이전 동작이 필요하면 `require`에 `--strict-source`를 붙입니다. 이때는 원본 계보도 확인합니다.
  - 예전 작업 목록·채팅 패널을 지웠습니다(`panel-ui/src/Workspace.jsx`, `panel-ui/src/ChatPanel.jsx`, `figma-bridge/workspace_chat.js`, `tools/workspace_chat.py`). `GraphPanel.jsx`, `ImportPanel.jsx`, `WorkspaceProfile.jsx`, `figma-bridge/workspace_home.html`과 이 화면만 쓰던 문구·스타일·`library/panel-design/tokens.json`의 토큰도 함께 지웠습니다. 게시되는 패널은 이전에도 뷰어뿐이었습니다. `figma_workspace.py init --chat-port`와 `/control/history`·`/control/history-detail` 경로도 없습니다. 이력은 `figma_workspace.py activity`·`history-detail`로 읽습니다. 기존 작업 공간의 `chat.json`은 쓰지 않으며 지워도 됩니다.
  - 플러그인 권한이 하나 늘었습니다(`teamlibrary`). 작업 공간을 새로 고친 뒤 Figma에서 플러그인을 닫고 다시 엽니다.
  - TypeScript 7.1.2로 바뀌었습니다. 이전 버전으로 만든 SDK·위젯 프로젝트는 `check`와 `build`가 거부하므로 새로 만들어 소스를 옮깁니다.
  - 회사 npm 레지스트리는 저장소 루트가 아니라 `panel-ui/.npmrc`에 설정합니다. 루트의 `.npmrc`는 없앴습니다.
  - 초안의 컨트롤 아이콘은 SVG여야 합니다. PNG 아이콘을 쓴 초안은 바꿔야 합니다. `asset_batch.py`도 `icon` 역할을 거부합니다. 명령에서 `--role 이름:icon`을 빼고 아이콘은 디자인에서 벡터로 그립니다.
  - 새 시안의 `agent-review.json`은 `figma-flow-artifact-critique-v3`으로 씁니다. 품질 검사도 더 엄격합니다. 이미 기록한 v2 비평은 계속 유효합니다.
  - 지표를 외부로 보낼 때 리디렉션을 따라가지 않습니다. `metrics.json`의 `url`에는 최종 주소를 적습니다.
  - 예약 예제(`apps/little-hands`)는 Django 6.1과 MySQL 9.7로 올라갑니다. 메일 설정은 `EMAIL_BACKEND` 대신 `MAILERS`를 씁니다. 기존 볼륨은 먼저 백업합니다. 한 번 올라간 볼륨은 8.4로 열 수 없습니다.

## 2.4.0 · 2026-12-20

Figma Flow 2.4.0은 Skydive 실환경 QA 회고록의 31개 항목(설치·연결·별칭·세션·승인·재배치·변수 바인딩·리팩토링·멀티 디바이스·실시간 감시·Web-to-Figma·추적 리포트·양 언어 문서)을 전면 반영하고, 내장 `python-modular-architecture` 스킬 및 AST 감사기를 추가해 12개 대형 파이썬 모놀리스를 19개 평탄한 sibling 모듈(`<= 1,200`줄)로 분해한 마이너 릴리스입니다. `readNativeSemantics` SHA-256 해시 핀, 11개 고정 `productionFunctions`, `design_quality.py` 기본 스키마 및 `editorType: ["figma"]` 제품 경계는 그대로 유지됩니다.

- 영향 영역: 플러그인 본체 · 패널 · 시작 점검 · 스킬 · 도구 · 라이브러리 · 문서 · 테스트
- 변경:
  - 설치·시작·연결·세션 하드닝(`tools/plugin_startup.py`, `tools/startup_host_adapter.py`, `tools/figma_workspace.py`, `tools/workspace_compiler.py`, `tools/workspace_cli.py`, `tools/workspace_registry.py`, `tools/figma_control.py`, `tools/control_sessions.py`, `tools/control_queue.py`, `tools/control_operations.py`, `tools/control_setup_cli.py`, `tools/local_endpoint.py`, `figma-bridge/workspace_host.js`, `panel-ui/src/RelayViewer.jsx`): 손상 마켓플레이스 대상 범위 폴백·`domain`/`retry_scope`·`lineage_summary`, 동명 후보 구분 `--alias`(`Figma Flow (<alias>)`), 포트 충돌(`port_listener`·`resolve-port-conflict`), `reopen_required`·`prepare --preview` 세대 보존 계획, `StaleTaskInputsError`, `active`/`lingering` 세션 구분 및 `/control/disconnect`, `0700` 권한 안내 및 `/tmp` `AF_UNIX` 소켓 폴백을 추가했습니다.
  - 제작 승인·재배치·바인딩·리팩토링·인수 정밀화(`tools/design_directions.py`, `tools/directions_transcript.py`, `tools/directions_native_review.py`, `tools/design_actions.py`, `tools/design_quality.py`, `tools/design_quality_expert.py`, `tools/draft_foundation_audit.py`, `tools/figma_refactor.py`, `tools/figma_live_accept.py`, `tools/publish_guard.py`, `figma-bridge/semantic_tokens.js`, `figma-bridge/native_fast_read.js`, `figma-bridge/native_edit.js`): `precheck-direct` 및 구조화 질문 응답 상관 검증, `+1 line` `text-reflow-overlap-risk` 모사, `TEXT` 크기 제약 선검증 거부 및 리터럴 보존·`GRID` 간격 엄격 감사, `DROP_SHADOW` 빈 `boundVariables` 정규화 및 `verify-restore` 3버킷 복구 감사, `dplan-*.json` 디스크 영속화·`--require-multi-mode`·`seal-round`·`summarize`·`publish_guard.py files`를 추가했습니다.
  - 멀티 디바이스·실시간 감시·Web-to-Figma·추적 리포트·양 언어 문서(`tools/prototype_journey.py`, `tools/device_farm.py`, `tools/design_device_diff.py`, `tools/device_diff_imaging.py`, `tools/device_review_studio.py`, `tools/dynamic_plan.py`, `tools/figma_follow.py`, `tools/web_design.py`, `tools/web_design_validation.py`, `figma-bridge/device_overlay.js`, `figma-bridge/web_design.js`, `skills/figma-flow/scripts/trace_report.py`, `docs/site/**`, `docs/skydive-qa-retrospective.md`): `prototype_journey.py preflight`·`execution_state`, `capture_state`/`dom_observation_state` 분리 및 4버킷 귀속, `jump` 뷰포트 델타·동적 `asset-export` 비활성화, `device_review_studio.py serve` `SIGTERM` 종료 및 `trace_report.py --serve`/`'미정 유형'` 폴백, `figma_follow.py preflight`/`doctor`, `web_design.py preflight --stage`·`Web Components` 섹션 재사용·파일 전역 `resource_audit`, 한·일 18개 `{#anchor-id}` 정합·`anchor-fallback.js`·`v{{PLUGIN_VERSION}}` 치환을 반영했습니다.
  - 내장 Python 모듈 아키텍처 스킬 및 12개 모놀리스 평탄 분해(`.agents/skills.json`, `skills/python-modular-architecture/**`, `tools/*.py`, `tests/test_python_modular_architecture.py`, `tests/test_cli_docs_schema_parity.py`): `audit_python_architecture.py` AST 감사기(`<= 1,200`줄, 순환/와일드카드 import 0건, `graphDecoding` 최상위 `def` 검증)를 내장하고 12개 대형 모듈(`figma_control`, `figma_draft`, `design_directions`, `graph_sync`, `figma_workspace`, `web_design`, `design_device_diff`, `plugin_startup`, `design_quality`, `ssot_scan`, `design_system`, `figma_bridge`)을 19개 평탄한 sibling 모듈로 분해하면서 모든 파사드 재수출·`patch.object`·지연 CLI 시작 계약을 보존했습니다.
- 직접 패치했다면 확인할 점: 19개 신규 평탄 모듈(`tools/control_sessions.py`, `tools/control_queue.py`, `tools/control_operations.py`, `tools/control_setup_cli.py`, `tools/draft_layout_checks.py`, `tools/draft_bundle_compiler.py`, `tools/directions_transcript.py`, `tools/directions_native_review.py`, `tools/graph_sync_import.py`, `tools/graph_sync_web_emit.py`, `tools/workspace_compiler.py`, `tools/workspace_cli.py`, `tools/web_design_validation.py`, `tools/device_diff_imaging.py`, `tools/startup_host_adapter.py`, `tools/design_quality_expert.py`, `tools/ssot_js_lexer.py`, `tools/design_system_render.py`, `tools/figma_bridge_handoff.py`), `skills/python-modular-architecture/`, `.agents/skills.json`, `library/schema-ids.json`, `library/figma-api/coverage-baseline.json`, `figma-bridge/assets/panels.js`, `library/docs-site/`가 추가·갱신되었습니다. 기존 CLI 진입점과 Python import 파사드는 이전 공개 심볼을 모두 재수출하므로 호환성은 유지됩니다.

## 2.3.0 · 2026-12-20

Figma Flow 2.3.0은 UTF-16·UTF-32 텍스트와 푸시되는 주석 태그까지 포함하는 유출 검사 확장 및 반례 보강(PR #8 포함), 시니어 Figma 리팩토링·스타일/그리드 API 확장(`TextStyle`/`EffectStyle`/`GridStyle` 승격 및 한도, `pinnedMedia` 스키마, Plugin API 정적 참조 +4), 공통 단일 원천(SSoT) 모듈 통합 및 중복 제거, 그리고 Round 3–5 숨은 불변조건 반례 수정(세션 잠금 변이·원자 스테이징·BOM 오프셋 우회)을 담은 마이너 릴리스입니다. `readNativeSemantics` SHA-256 해시 핀(`8d4f0e5f...`), 11개 고정 `productionFunctions`, `design_quality.py` 기본/아키텍처 스키마 및 `editorType: ["figma"]` 제품 경계는 그대로 유지됩니다.

- 영향 영역: 플러그인 본체 · 패널 · 도구 · 라이브러리 · 스킬 · 문서 · 테스트
- 변경:
  - 유출 검사 확장 및 반례 보강(`tools/publish_guard.py`, `.githooks/pre-push`, `CONTRIBUTING.md`, `tests/test_publish_guard.py`, `tests/test_invariants_release_guard.py`):
    - UTF-16·UTF-32 텍스트의 표식 철자(`_wide_marks`)를 사전 검색 패턴에 포함하고 NUL이 있는 파일에서 `_wide_view`가 BOM 또는 바이트 순서별(UTF-16은 둘째 바이트부터도)로 해독한 UTF-8 사본을 같은 줄 검사에 넘기도록 보강했습니다. 비공개 용어 검사는 이전처럼 UTF-8 바이트에만 적용됩니다.
    - `push` 시 `pushed_tags`가 푸시되는 주석 태그 객체(다른 태그를 가리키는 태그 포함)의 메시지와 태거 이름을 `git cat-file --batch` 한 번으로 읽어 `<tag-message>`·`<tag-tagger>`로 검사합니다.
    - `_wide_candidates()`에서 UTF-16 BOM(`b'\xff\xfe'`/`b'\xfe\xff'`) 접두사가 있을 때 비정렬 오프셋 읽기를 건너뛰던 우회 반례를 수정했습니다.
    - 성능: 사전 검색 패턴 확장으로 저장소 전체 트리(1,891개 파일, 62.9MB) 인프로세스 `scan`이 같은 기기 7회 중앙값 기준 333.9ms에서 352.2ms로(+5.5%) 늘었으며 NUL이 없는 파일에는 추가 패스가 없습니다.
    - `tests/test_publish_guard.py`의 인코딩 8종·바이너리 UTF-16·주석 태그 테스트와 `tests/test_invariants_release_guard.py`의 G14를 추가하고 `CONTRIBUTING.md`·`.githooks/pre-push` 검사 범위를 문서화했습니다.
  - 시니어 Figma 리팩토링·스타일/그리드 API 확장(`figma-bridge/native_style_token_helpers.js`, `figma-bridge/native_refactor.js`, `tools/figma_refactor.py`, `library/runtime-limits.json`, `library/schema-ids.json`, `library/figma-api/coverage-baseline.json`): `TextStyle`/`EffectStyle`/`GridStyle` 리팩토링 승격과 한도(`maxTextStylePromotions: 32`, `maxEffectStylePromotions: 16`, `maxGridStylePromotions: 16`), `pinnedMedia`(`figma-flow-pinned-media-v1`) 스키마, 그리고 4개 Figma Plugin API 정적 참조(`DropShadowEffect.showShadowBehindNode`, `GridLayoutMixin.gridRowSizes`, `GridLayoutMixin.gridColumnSizes`, `gridStyleId`: `no-static-reference` 571→567, `unresolved-receiver-name-reference` 727→731)를 추가했습니다.
  - 단일 원천(SSoT) 모듈 통합 및 중복 제거(`tools/color_values.py`, `tools/native_schema.py`, `tools/secret_patterns.py`, `panel-ui/src/browserUtils.mjs`, `tests/helpers/load_bridge.cjs`, `tools/ssot-scan.json`, `tools/maintenance-contract.json`, `figma-bridge/*.js`, `panel-ui/src/*.{js,jsx}`, `tools/*.py`): 색상 변환, 네이티브 스키마 검증, 시크릿 패턴, 패널 브라우저 유틸(`objectUrlRevoke` 타이머 SSoT 이동 포함), 브리지 테스트 로더를 단일 모듈로 통합하고 시니어 설계·동기화·웹-투-피그마·패널 전반의 중복 로직을 정리했습니다.
  - 숨은 불변조건 반례 수정 및 세션·내구성 하드닝(`tools/native_edit.py`, `tools/figma_control.py`, `tools/private_io.py`, `tools/figma_sync_session.py`, `tools/change_journal.py`, `tools/snapshot_provenance.py`, `tools/blob_store.py`, `tools/figma_daemon.py`, `figma-bridge/*.js`, `tests/test_round3_senior_parity.{py,cjs}`, `tests/test_round4_parity_and_dedup.{py,cjs}`, `tests/test_round5_invariant_counterexamples.{py,cjs}`): `native_edit` 원자 스테이징 들여쓰기 및 `output.parent.mkdir` 복구, `figma_control`의 `NATIVE_SESSIONS_LOCK` 복사본 변이 버그 및 대기 타임아웃 불확실 상태 전이 수정, 그리고 Round 3–5 패리티·반례 회귀 스위트를 추가했습니다.
  - 문서·매니페스트·파생 번들(`plugin.json`, `.codex-plugin/plugin.json`, `library/figma-api/coverage-baseline.json`, `library/figma-recipes/bundle.json`, `library/docs-site/`, `figma-bridge/assets/panels.js`, `docs/guide.md`, `skills/figma-flow/**`): 버전을 `2.3.0`으로 올리고 패널 자산, pinned TypeScript `5.9.3` 베이스라인·레시피 번들 및 내장 문서 사이트(`v2.3.0` 링크 고정)를 갱신했습니다.
- 직접 패치했다면 확인할 점: `tools/publish_guard.py`의 `_scan_with_plan`·`_mark_regex`·`_prepare_scan`·`_wide_candidates`가 변경되었으며 UTF-16·UTF-32 파일이나 주석 태그 메시지의 토큰·개인 경로를 이제 훅이 차단합니다. 신규 공통 모듈(`tools/color_values.py`, `tools/native_schema.py`, `tools/secret_patterns.py`, `figma-bridge/native_style_token_helpers.js`, `panel-ui/src/browserUtils.mjs`, `tests/helpers/load_bridge.cjs`)이 추가되었고 `library/runtime-limits.json`·`library/schema-ids.json`·`tools/ssot-scan.json`·`tools/maintenance-contract.json`·`library/figma-api/coverage-baseline.json`·`library/figma-recipes/bundle.json`·`library/docs-site/`·`figma-bridge/assets/panels.js`가 갱신되었습니다. `readNativeSemantics` SHA-256 핀(`8d4f0e5f...`), 11개 고정 `productionFunctions`, `design_quality.py` 기본/아키텍처 스키마 및 `editorType: ["figma"]` 경계는 유지됩니다.

## 2.2.0 · 2026-12-20

Figma Flow 2.2.0은 정량적 Anti-Slop 미학 게이트(`--aesthetic`), 다중 모드 Variable·로컬 `TextStyle`/`EffectStyle`·노출 중첩 인스턴스·CSS diff 역방향 동기화를 포함한 시니어 Figma 시스템 확장, 기존 지저분한 Figma 파일 자동 리팩토링 파이프라인(`tools/figma_refactor.py`·`figma-bridge/native_refactor.js`), 정직한 실환경 Figma Desktop 인수 검증 하니스(`tools/figma_live_accept.py`), 그리고 `PetRoom` 세션 요약·아키텍처 마일스톤 뷰를 추가한 기능 릴리스입니다. `readNativeSemantics` SHA-256 해시 핀(`8d4f0e5f...`), 11개 고정 `productionFunctions`, `design_quality.py` 기본/아키텍처 스키마 및 `editorType: ["figma"]` 제품 경계는 그대로 유지됩니다.

- 영향 영역: 플러그인 본체 · 패널 · 도구 · 라이브러리 · 스킬 · 문서 · 테스트
- 변경:
  - Anti-Slop 정량 미학 게이트(`tools/design_quality.py`, `tests/test_aesthetic_quality.py`): `--aesthetic` CLI 플래그, `"aesthetic_quality": true` 및 조회 전용 `aesthetic_metrics()`를 추가해 5종 한국어 경고(`weak-type-hierarchy`, `text-overcrowding`, `ai-slop-pattern`, `whitespace-imbalance`, `weak-cta-hierarchy`)와 구조화된 `remediations`를 보고하며, 기본 `evaluate()` 출력 및 `expert_summary['expert_warnings']`의 5종 아키텍처 지표는 그대로 유지합니다.
  - 시니어 Figma 시스템 2.2(`tools/design_adoption.py`, `tools/design_system.py`, `tools/figma_bridge.py`, `figma-bridge/semantic_tokens.js`, `figma-bridge/code.js`, `figma-bridge/direction_review.js`, `figma-bridge/native_semantic_read.js`, `library/figma-profile/policy.json`, `figma-bridge/relay_view.js`, `tools/graph_design_system.py`, `figma-bridge/graph_token_sync.js`, `tools/token_code_scope.py`, `tools/graph_sync.py`, `tools/figma_follow.py`, `tests/test_v22_senior_system.py`, `tests/test_v22_figma_bridge.cjs`): `1..4`개 변수 모드·`setExplicitVariableModeForCollection`·Starter 1-mode 폴백, `exposed_instances`(`isExposedInstance`는 `readNativeExpertReadback`에만 추가하고 `readNativeSemantics` 무수정), `applyExposedNestedInstances`(11개 고정 `productionFunctions` 외부), 로컬 `TextStyle`/`EffectStyle` 캐시·재사용·바인딩, 그리고 `live-change-sync`의 `GridStyle`·2D `GRID` 간격·비파괴 `css_diff_proposals`를 지원합니다.
  - 기존 Figma 파일 자동 리팩토링 파이프라인(`tools/figma_refactor.py`, `figma-bridge/native_refactor.js`, `tools/native_edit.py`, `figma-bridge/native_edit.js`, `library/runtime-limits.json`, `library/schema-ids.json`, `tools/figma_feature.py`, `tests/test_figma_refactor.py`, `tests/test_native_refactor.cjs`): `diagnose`·`plan`·`verify`와 `'refactor'` `native_edit` 변형 및 `'auto-refactor'` 라우트를 추가해 반복 페인트/패딩/반경 리터럴의 변수 승격, 반복 블록의 `ComponentSet`/인스턴스 추출, 비중첩 자유 프레임의 Auto Layout/`GRID` 전환을 드라이런과 undo 롤백 가드로 실행합니다.
  - 실환경 Figma Desktop 인수 하니스(`tools/figma_live_accept.py`, `library/schema-ids.json`, `tools/figma_feature.py`, `tests/test_figma_live_accept.py`): `check-env`, `template`, `run`, `verify-evidence`와 `'live-acceptance'` 라우트를 추가해 실제 `current-self-reported` 세션, `native-started` 저널 단계, 디스크 readback SHA-256을 검증하며, 미연결·미완전 저널 시 저널을 합성하지 않고 `blocked`·`unverified`만 정직하게 반환합니다.
  - `PetRoom` 세션 요약·아키텍처 마일스톤(`panel-ui/src/PetRoom.jsx`, `panel-ui/src/styles/pets.css`, `figma-bridge/locales/relay.json`, `specs/pet-studio/spec.md`, `figma-bridge/assets/*`, `tests/test_pet_room.cjs`): 트로피 선반 팝업에 읽기 전용 `deriveMilestones` 배지 6종(연결·구조 스캔·오토 레이아웃·컴포넌트·반영·3연속 무오류)과 세션 요약을 토큰 계약(`--pet-*`) 준수 CSS로 추가하고 Chromium `400px`/`320px` 레이아웃 및 그래프 거버넌스 검증을 통과했습니다.
  - 문서·매니페스트·파생 번들(`plugin.json`, `.codex-plugin/plugin.json`, `library/figma-api/coverage-baseline.json`, `library/figma-recipes/bundle.json`, `library/docs-site/`, `docs/guide.md`, `skills/figma-flow/...`): 버전을 `2.2.0`으로 올리고 pinned TypeScript `5.9.3` 베이스라인·레시피 번들과 내장 문서 사이트를 재빌드했습니다.
- 직접 패치했다면 확인할 점: 브리지(`figma-bridge/*.js`, `figma-bridge/locales/relay.json`, `figma-bridge/assets/*`), 도구(`tools/design_quality.py`, `tools/figma_refactor.py`, `tools/figma_live_accept.py`, `tools/native_edit.py`, `tools/figma_feature.py`, 동기화/시스템 모듈), `library/` 스키마·한도·베이스라인·레시피·문서 번들, `panel-ui/` 및 `skills/figma-flow/`가 갱신되었으며 기존 v1/v2 스키마, `readNativeSemantics` SHA-256 핀, 11개 `productionFunctions` 및 `editorType: ["figma"]` 경계는 유지됩니다.

## 2.1.2 · 2026-12-19

Figma Flow 2.1.2는 2.1.x 런타임·패널·웹 캡처·Python 파이프라인 및 CI 테스트 샤드 전반의 병목을 제거한 최적화 릴리스입니다. `readNativeSemantics` SHA-256 해시 핀, 기존 v1/v2 API 스키마, `design_quality.py` 기본 출력 및 `editorType: ["figma"]` 제품 경계는 그대로 유지됩니다.

- 영향 영역: 플러그인 본체 · 패널 · 도구 · 라이브러리 · 문서 · 테스트
- 변경:
  - Figma 릴레이 1Hz 폴링 및 제어 최적화(`figma-bridge/workspace_host.js`, `figma-bridge/workspace_control.js`): 페이지 선택 목록을 한 번만 읽는 `workspaceReadPageSelection()`을 도입하고 `workspaceRelaySelection()`·`workspaceRelaySelectionTotal()`·`workspaceRelayCanvas()`가 프록시 게터와 `absoluteBoundingBox`를 중복 조회하지 않도록 정리했으며(유한 좌표 미보유 시에만 폴백), 중복 `currentpagechange` 리스너를 단일 리스너로 통합하고 `controlPrimaryTarget()`의 불필요한 20개 슬라이스·복제 및 중복 `controlState()` 호출을 제거했습니다.
  - 브리지 스타일·변수·Readback 알고리즘 복잡도 개선(`figma-bridge/direction_review.js`, `figma-bridge/web_design.js`, `figma-bridge/native_semantic_read.js`, `figma-bridge/code.js`, `figma-bridge/semantic_tokens.js`, `figma-bridge/design_adoption.js`): 화면·컬럼 그리드 `gridStyleCache` 재사용 및 `webApplyAutoLayoutHints()`의 1회 좌표 스냅샷 + x좌표 스윕라인 겹침 검사를 도입하고, `readNativeExpertReadback()`(`readNativeSemantics` 무수정)의 `localVars` `Map` 색인(`O(V)`)·병렬 `getStyleByIdAsync`·원시값 빠른 복사를 적용했으며, `buildCodeVariablePropUsers()`와 `Map`/`Set` 조회로 변수 스코프·토큰 적용 루프의 이차(`O(N^2)`) 탐색을 선형화했습니다.
  - 패널 `PetRoom` 렌더링 및 웹 캡처 지연 제거(`panel-ui/src/PetRoom.jsx`, `panel-ui/src/RelayViewer.jsx`, `figma-bridge/assets/*`, `tools/web_design_capture.js`): 정적 픽셀 스프라이트 컴포넌트(`EaselSprite`, `LogbookSprite`, `TrophySprite`, `SnackSprite`, `PixelFx`, `Portrait`)에 `React.memo`를 적용하고 `Intl.DateTimeFormat` 메모이제이션과 `renderDetails` 지연 평가로 idle 41fps 리렌더 비용을 줄였으며, `web_design_capture.js`의 단일 파싱 `numeric()`·`rootStyle`/`bodyStyle` 캐시·정수 토큰 상한·`emitFrame` 내부 `layoutHints` 지연 계산을 적용했습니다.
  - Python 지오메트리 솔버·품질 검사·CI 샤드 균형 최적화(`tools/design_directions.py`, `tools/figma_draft.py`, `tools/design_quality.py`, `tools/design_system.py`, `tools/web_design.py`, `tools/draft_foundation_audit.py`, `tools/design_foundations.py`, `tools/test_shards.py`): `solve_container_geometry()`에 바텀업 `box_cache`·지연 `pending_shift`·단일 톱다운 패스(`reversed(order)`) 및 미사용 컨테이너 `deepcopy` 스킵(40단계 중첩 9.45x / 미적용 67.67x 단축, 부분 그리드 `default=0` 가드)을 적용하고, `expert_metrics()` 경량 전용 경로(`_compute_expert_architecture`·`_summarize_expert_rows` 공유, PIL/폰트/대비 패스 생략으로 2.25x 단축)를 분리했으며, `HEAVY_TEST_FILES`를 실측 상위 40개 테스트로 갱신해 4-샤드 분산 균형을 개선했습니다.
  - 파생 번들 및 베이스라인 재빌드(`library/figma-api/coverage-baseline.json`, `library/figma-recipes/bundle.json`, `library/docs-site/`, `plugin.json`, `.codex-plugin/plugin.json`): pinned TypeScript `5.9.3`으로 커버리지 베이스라인과 레시피 번들을 재빌드하고 버전을 `2.1.2`로 올렸습니다.
- 직접 패치했다면 확인할 점: 최적화 변경이 포함된 브리지(`figma-bridge/*.js`), 패널 번들(`figma-bridge/assets/*`), 도구(`tools/*.py`, `tools/web_design_capture.js`), `library/figma-api/coverage-baseline.json`, `library/figma-recipes/bundle.json`, `library/docs-site/`가 갱신되었으며 기존 v1/v2 API, `readNativeSemantics` SHA-256 핀, `design_quality.py` 기본 스키마 및 `editorType: ["figma"]` 경계는 유지됩니다.

## 2.1.1 · 2026-12-19

Figma Flow 2.1.1은 `v2.1.0`에서 GitHub Actions `Test Figma Flow` 워크플로우(`test (other suites)`·`test (shard 3/4)`)를 실패시킨 두 가지 CI 검증 문제—`library/figma-recipes/bundle.json`의 이전 `figma-bridge/code.js` 해시(`productionSourceSha256`) 잔존과 macOS CI 부하에서 흔들리던 `tests/test_device_farm.py`의 고정 벽시계 상한(`elapsed < 0.9`)—를 해결한 패치 릴리스입니다. 기존 v1/v2 API, 레시피 런타임 동작 및 `editorType: ["figma"]` 제품 경계는 그대로 유지됩니다.

- 영향 영역: 라이브러리 · 패널 · 문서 · 테스트
- 변경:
  - 레시피 번들 해시 재동기화(`library/figma-recipes/bundle.json`): 2.1.0에서 갱신된 `figma-bridge/code.js`를 pinned TypeScript `5.9.3`(`library/figma-recipes/build.py`)으로 다시 빌드해 `productionSourceSha256`을 최신 소스 해시(`28d8ad2ec472...`)로 맞추고 `Verify pinned public API sources and local examples` 및 `test_library_release_witness.LibraryReleaseWitnessTests.test_recipe_outputs_rebuild_byte_identically_in_a_disposable_tree` 검사를 복구했습니다.
  - 병렬 실행 결정성 검증 보강(`tests/test_device_farm.py`): `2.0.1`·`2.0.2`·`2.1.0`의 GitHub Actions `macos-15` 러너 부하에서 간헐 실패하던 `test_approval_gate_and_concurrent_persistent_drivers_across_all_platforms`의 절대 시간 상한(`elapsed < 0.9`)을 동시 in-flight 피크 계측(`tracker.peak >= 3`), 실행 합계 대비 단축 비율(`report['elapsed_ms'] < sum_run_ms * 0.65`), 안전 상한(`elapsed < 5.0`)으로 교체했습니다.
  - `PetRoom` 동적 iframe 리사이즈 가로 폭(`--pet-dimension-100pct`) 교정 및 정착 검증(`panel-ui/src/styles/pets.css`, `library/panel-design/tokens.json`, `figma-bridge/assets/*`, `tests/test_pet_room.cjs`): `.pet-world`·`.pet-modal`의 가로 기준을 `:root` 커스텀 프로퍼티 `--pet-dimension-100vw`에서 컨테이닝 블록 기준 `--pet-dimension-100pct`(`100%`)로 바꾸어 `400px → 320px` 동적 축소 및 macOS 클래식 스크롤바 환경에서 가로 오버플로(`scrollWidth > innerWidth`)가 발생하지 않도록 하고, `test_pet_room.cjs`에 `innerWidth === 320` 및 2프레임 정착 대기와 치수 진단을 추가했습니다.
- 직접 패치했다면 확인할 점: `library/figma-recipes/bundle.json` 해시, `PetRoom` 패널 자산(`figma-bridge/assets/*`, `library/panel-design/tokens.json`), 테스트(`tests/test_device_farm.py`·`tests/test_pet_room.cjs`) 및 `library/docs-site/` 번들만 바뀌며 기존 v1/v2 API와 `editorType: ["figma"]` 경계에는 영향이 없습니다.

## 2.1.0 · 2026-12-19

Figma Flow 2.1.0은 생성·검토·웹캡처되는 Figma Design 파일이 시니어 Figma 숙련자 기준(반응형 `layout_grids`/`GridStyle`·2D `GRID`/`WRAP` Auto Layout·`origin` 좌표 솔버·Scoped 2계층 변수 및 `WEB` `codeSyntax`·다축 `ComponentSet`·`SectionNode` 구성·`--expert` 품질 감사)을 따르도록 전 파이프라인을 고도화하고, Figma 패널의 `PetRoom`에 하이브리드 캔버스 HUD, Codex 릴레이 로그 기반 맥락 발화 및 확장 인터랙티브 액션/아티팩트를 추가한 기능 릴리스입니다. 기존 v1/v2 API, `readNativeSemantics` 해시 핀, `design_quality.py` 기본 출력 스키마 및 `editorType: ["figma"]` 제품 경계는 그대로 유지됩니다.

- 영향 영역: 플러그인 본체 · 패널 · 스킬 · 도구 · 문서 · 테스트
- 변경:
  - 이중 그리드(`GridStyle`/`layout_grids`) · 2D `GRID`/`WRAP` Auto Layout · `origin` 좌표 솔버(`tools/design_directions.py`, `tools/figma_draft.py`, `figma-bridge/direction_review.js`, `figma-bridge/code.js`):
    - 화면 너비별 기본 반응형 컬럼 그리드(데스크톱 >= 1024px 12열 / 태블릿 >= 640px 8열 / 모바일 4열) + 숨김 8px 공간 `GRID`를 `default_layout_grids()`·`normalize_layout_grids()`·`resolveDraftLayoutGrids()`·`applyDraftScreenGrid()`·`defaultScreenLayoutGrids()`로 생성해 `GridStyle`(`setGridStyleIdAsync`, 미지원 시 `layoutGrids` 폴백)로 적용했습니다.
    - 컨테이너에 `'GRID'`(`columns`, `rows`, `column_gap`, `row_gap`) 및 `'HORIZONTAL'`+`wrap`(`counter_gap`), `min_width`/`max_width`/`min_height`/`max_height`를 지원하고, `origin`/`auto_solve` 선언 시 `solve_container_geometry()`가 자식 `(x, y)` 좌표를 자동 계산해 수동 좌표 오차(`declared flow contradicts pinned geometry`)를 차단합니다.
  - 2계층 Scoped Variables · `WEB` `codeSyntax` · Starter 플랜 폴백(`figma-bridge/semantic_tokens.js`, `figma-bridge/design_adoption.js`, `figma-bridge/code.js`):
    - `inferScopes()`·`inferAdoptionScopes()`·`inferCodeVariableScopes()`로 `ALL_SCOPES` 대신 용도별 최소 `scopes`(`TEXT_FILL`, `FRAME_FILL`, `SHAPE_FILL`, `STROKE_COLOR`, `GAP`, `CORNER_RADIUS`, `WIDTH_HEIGHT`, `FONT_SIZE`, `STROKE_FLOAT`)를 설정하고, `setVariableCodeSyntax('WEB', 'var(--...)')` 및 순수 alias 대상 프리미티브 변수의 `hiddenFromPublishing = true`를 적용했습니다.
    - `gridRowGap`, `gridColumnGap`, `counterAxisSpacing`, `minWidth`, `maxWidth`, `minHeight`, `maxHeight`, `strokeWeight` 바인딩을 확장하고 Starter 플랜의 1-모드 제한(`Limited to N modes`) 시 `starter-single-mode` 안전 폴백으로 동작하도록 보강했습니다.
  - 다축 `ComponentSet`(`cartesian_variants`) · `SectionNode` 라이브러리 정리(`tools/design_system.py`, `tools/figma_bridge.py`, `figma-bridge/code.js`):
    - `cartesian_variants`의 다축 데카르트 곱 조합 확장 및 `cartesian_axes` 매핑을 추가해 `combineAsVariants()`가 단일 `ComponentSet` 안에서 다축 변형(예: `size=sm, tone=brand`)을 생성하도록 했으며 `GRID` 컴포넌트 레이아웃과 `row-gap`/`column-gap`/`counter-gap`/`min-width`/`max-width`/`min-height`/`max-height` 및 화면 `layout_grids`를 지원했습니다. 파운데이션 팔레트와 컴포넌트 라이브러리를 `SectionNode`로 묶고 화면 프레임은 페이지 직속(`page.children`)으로 유지했습니다.
  - Web-to-Figma 토큰·레이아웃 힌트·섹션 업그레이드(`tools/web_design_capture.js`, `tools/web_design.py`, `figma-bridge/web_design.js`):
    - `:root`/인라인 `--*` CSS 변수(`web_tokens`) 및 `flex`/`grid` 컨테이너의 `layoutHints`(`mode`, `direction`, `wrap`, `gridColumns`, `gap`, `columnGap`, `rowGap`, `padding`, `minWidth`/`maxWidth`) 추출·검증을 추가하고, `webBindDesignTokens()`, `webResolveLayoutGrids()`, `webApplyAutoLayoutHints()`(1.5px 이내 비중첩·단조 흐름 검증 시 자동 변환), `webOrganizeComponentSection()`을 옵션 플래그로 게이트해 기존 씬 해시 호환성을 유지했습니다.
  - 확장 Readback · 품질 게이트(`--expert`) · 스탠드얼론 호스트 가드 · 스킬 표준(`figma-bridge/native_semantic_read.js`, `tools/draft_foundation_audit.py`, `tools/design_foundations.py`, `tools/design_quality.py`, `skills/figma-flow/SKILL.md`, `skills/figma-flow/references/visual-quality.md`, `skills/figma-flow/references/direction-selection.md`, `skills/figma-flow/references/figma-feature-routes.md`):
    - `readNativeSemantics` SHA-256 핀(`8d4f0e5f...`)을 유지한 채 `readNativeExpertReadback()`을 추가해 `layoutGrids`/`gridStyleId`/`GRID`·`EFFECT` 스타일 및 변수 `scopes`/`codeSyntax`/`hiddenFromPublishing`을 읽고, `draft_foundation_audit.py`와 `design_foundations.py`에 `GRID` 감사와 `expert_architecture` 요약 지표를 추가했습니다.
    - `design_quality.py --expert` (`expert_metrics()`)로 5종 한국어 아키텍처 경고(`missing-layout-grid`, `low-autolayout-coverage`, `repeated-uncomponentized-pattern`, `off-8px-grid`, `magic-number-proliferation`)를 검사하도록 했으며 기본 모드는 기존 골든 출력과 동일하게 유지했습니다.
  - Figma 패널 `PetRoom` 하이브리드 HUD · Codex 릴레이 로그 발화 · 인터랙티브 아티팩트(`figma-bridge/workspace_host.js`, `figma-bridge/workspace_control.js`, `panel-ui/src/useRelaySnapshot.js`, `panel-ui/src/PetRoom.jsx`, `panel-ui/src/styles/pets.css`, `panel-ui/src/styles/tokens.css`, `library/panel-design/tokens.json`, `figma-bridge/locales/relay.json`, `figma-bridge/assets/*`, `specs/pet-studio/spec.md`, `specs/pet-studio/graph.json`, `docs/guide.md`):
    - `workspaceRelayCanvas()` 캔버스 요약 메타데이터(`pageCount`, `layerCount`, `zoom`, `focus`)와 바운드 릴레이 로그(`relayLog`·`relayStats`) 전달을 추가하고(스탠드얼론 호스트 테스트용 가드 포함), `PetRoom` 상단·하단 하이브리드 HUD, Codex 로그 기반 맥락 발화, 확장 인터랙티브 액션/아티팩트 및 릴레이 다국어·디자인 토큰을 반영했습니다.
  - 회귀 테스트 및 API 베이스라인(`tests/test_expert_figma_architecture.py`, `tests/test_expert_figma_bridge.cjs`, `tests/test_pet_room.cjs`, `tests/test_workspace_host.cjs`, `library/figma-api/coverage-baseline.json`): 시니어 Figma 아키텍처 Python/Node 회귀 테스트 및 `PetRoom`/호스트 릴레이 테스트를 추가하고 `coverage-baseline.json`을 TypeScript 5.9.3 기준으로 갱신했습니다.
- 직접 패치했다면 확인할 점: `figma-bridge/*.js` 변경으로 `library/figma-api/coverage-baseline.json` 해시가 갱신되었고 `figma-bridge/assets/` 패널 자산과 `library/docs-site/` 내장 문서 번들이 재생성되었습니다. 기존 v1/v2 API, `readNativeSemantics` SHA-256 핀, `design_quality.py` 기본 출력 스키마 및 `editorType: ["figma"]` 제품 경계는 호환됩니다.

## 2.0.2 · 2026-12-19

Figma Flow 2.0.2는 `v2.0.1`에서 실측한 두 가지 실전 10배급 병목—(1) 서브픽셀 안티에일리어싱(1/255 LSB 지터)이 섞인 3x Retina(`1179×2556`) 화면 비교와 파편화된 `diff_boxes`, (2) HTTP `/control/poll` 기반 동적 계획 왕복 및 매 호출 415파일 재해싱 지연—을 순수 Python 3.13 표준 라이브러리 SWAR 비트연산과 `TCP_NODELAY`·커널 해시 캐시로 제거한 성능·검수 정밀도 릴리스입니다. 기존 v1/v2 API, PNG·CIEDE2000 정확도, 지연 CLI 시작(`test_command_startup.py`) 및 `editorType: ["figma"]` 제품 경계는 그대로 유지됩니다.

- 영향 영역: 도구 · 문서 · 테스트
- 변경:
  - 3x Retina 시각 비교 SWAR/C 가속·컴포넌트 바운딩 박스 병합(`tools/design_device_diff.py`):
    - 순수 표준 라이브러리 PNG `Up` 필터(`ftype == 2`) 디코더를 16비트 레인 Big-Int SWAR 행 연산(`_swar_up_decode_row`)으로 전환해 `1179×2556` 디코딩을 497.62ms에서 20.20ms로(24.6배) 단축했습니다.
    - Pillow 활성 시 `ImageChops.difference` C 마스크, 무의존 표준 라이브러리 모드 시 16비트 레인 바이어스 SWAR 비교(`_swar_has_exceeding_byte`)로 임계값(`> 18`) 미만 서브픽셀 AA 밴드·타일을 조기 스킵해 전역 AA 지터가 포함된 3x Retina 비교를 순수 표준 라이브러리 기준 2,082.28ms→216.47ms(9.62배), Pillow 기준 1,595.79ms→162.52ms(9.82배)로 줄였습니다.
    - 인접 `8×8` 변경 타일을 8-연결 컴포넌트로 병합하는 `_coalesce_diff_boxes()`를 도입해 단일 CTA 버튼 변경 시 `diff_boxes`를 `1179×2556` 기준 2,730개→1개(`390×844` 기준 301개→1개)로 통합해 `device_overlay.js` 핀 상한(`MAX_PINS = 64`) 누락을 해소했습니다.
    - `match_nodes()` Tier 3 휴리스틱 매칭에서 기기 노드 정규화 좌표를 사전 계산하고 `0.18` 맨해튼 프리체크로 불필요한 `hypot` 호출을 건너뛰도록 정리했습니다(1,000×1,000 노드 매칭 493.56ms→~123ms 수준).
  - HTTP `/control/poll` 동적 계획 Nagle 해소 및 커널 SHA-256 재사용(`tools/local_endpoint.py`, `tools/figma_control.py`): `LoopbackHTTPServer.get_request()`와 `local_endpoint.connect()` 소켓에 지연 임포트 보장을 유지한 채 `TCP_NODELAY`를 켜고, `figma_control.run_dynamic_plan()`이 이미 검증된 `_loaded_native_implementation()` 해시를 `issue_plan()`에 전달해 매 호출 415파일 SHA-256 재순회(3.98ms→0.011ms)를 제거했습니다. 동일 기기 실측(`tests/benchmark_v2_e2e.py`, `n=20`) 기준 HTTP `/control/dynamic-plan` 왕복 지연이 중앙값 28.098ms→5.384ms(5.22배), p90 77.126ms→6.957ms(11.09배)로 단축되었습니다.
  - 전수 동등성·병합 테스트 및 벤치마크 확장(`tests/test_design_device_diff.py`, `tests/benchmark_v2_e2e.py`): 65,536개(256×256) 바이트 쌍 전수 및 PNG 필터 `0..4` 순수 디코더 동등성 테스트, `600×900` 전역 AA 지터+다중 컴포넌트 병합 일관성 테스트(순수/Pillow 동일 픽셀·동일 `diff_boxes`), Retina AA·HTTP 동적 계획 벤치마크를 추가했습니다.
- 직접 패치했다면 확인할 점: `tools/design_device_diff.py`의 `diff_visual_frames()`가 반환하는 `visual.diff_boxes`는 이제 8-연결 단위로 병합된 컴포넌트 바운딩 박스(각 항목에 `tile_count` 포함)를 반환합니다.

## 2.0.1 · 2026-12-19

Figma Flow 2.0.1은 실제 Figma Desktop 제어 서버(`figma_control.py serve`)의 HTTP 롱폴링 채널(`/control/poll`·`/control/result`·`/control/dynamic-plan`)과 조립된 플러그인 본체(`figma-bridge/workspace_control.js`)를 직결해 별도 WebSocket 연결이나 플러그인 재실행 없이도 서명된 v2 동적 계획(`fast-read`·`delta-read`·`device-overlay`·`selection-inspect`·`token-preview`)을 즉시 실행하도록 보완하고, `CHANGELOG.md`의 릴리스 페이지 상대 링크를 백틱 표기로 정리했으며, `docs/guide.md`에 영어·일본어 v2 멀티 디바이스 검수 안내를 추가한 유지보수 릴리스입니다.

- 영향 영역: 플러그인 본체 · 도구 · 문서 · 테스트
- 변경:
  - HTTP `/control/poll`·`/control/result` 기반 v2 동적 계획 라이브 브리지(`tools/figma_control.py`, `tools/local_endpoint.py`, `figma-bridge/workspace_control.js`, `tools/figma_daemon.py`, `tools/device_review_studio.py`): 기존 v1 작업 경계(`WORKSPACE_PROFILE_POLICY.taskOperations`·`runtime_module_names()`·`workspace_transport.js` 허용 라우트 목록)와 지연 CLI 시작을 그대로 유지하면서 `/control/dynamic-plan`(`local_endpoint.DYNAMIC_PLAN_ROUTE`), `submit_dynamic_plan()`·`_claim_dynamic_plan_unlocked()`·`_dynamic_plan_result()`·`run_dynamic_plan()`과 CLI `figma_control.py plan-run`을 추가했습니다. `workspaceControlTick()`은 레거시 `operation`이 없을 때 `reply.dynamic_plan`의 커널 해시·만료·파일/페이지 범위·프로필 권한(`designEdit`/`designRead`)을 검증한 뒤 `dispatchV2DynamicPlan()`을 실행하고 대용량 읽기는 `/control/result-large`로 자동 분기합니다. 또한 `figma_daemon.py`와 `device_review_studio.py`(`/api/jump`·`/api/overlay`)는 직접 WebSocket 세션이 없으면 `figma_control.run_dynamic_plan()`으로 자동 폴백합니다.
  - 조립된 `code.js` 엔드투엔드 및 제어 단위 테스트(`tests/test_workspace_control.cjs`, `tests/test_device_review_studio.py`): Node VM 단위 테스트 1건(허용/프로필 거부/커널 해시 불일치 검증)과 실제 `figma_workspace.init`·`enable`·`refresh`로 생성한 `code.js` 번들을 실제 `LoopbackHTTPServer`에 롱폴링시켜 `fast-read`·`delta-read`·`plan-run` CLI 및 데몬 없는 `DeviceReviewStudioServer`의 캔버스 오버레이·노드 이동을 확인하는 통합 테스트 1건을 추가했습니다(루프백·Node VM 기반이며 실제 Figma Desktop 창 수동 승인은 별도 절차 유지).
  - 릴리스 노트 링크·다국어 가이드 정리(`CHANGELOG.md`, `docs/guide.md`, `docs/site/`): GitHub Release 페이지에서 404로 깨지던 `2.0.0` 변경 항목의 상대 파일 링크를 저장소 관례에 맞게 백틱 표기로 통일하고, `docs/guide.md`의 `#english`·`#japanese` 절에 v2 멀티 디바이스 검수·동적 계획 요약과 `plan-run` 사용 예를 추가한 뒤 `library/docs-site/` 번들을 재생성했습니다.
- 직접 패치했다면 확인할 점: `figma-bridge/workspace_control.js`와 `tools/figma_control.py`·`tools/local_endpoint.py`가 수정되어 `library/figma-api/coverage-baseline.json`의 해시가 갱신되었습니다. 기존 v1 `/control/poll` 응답은 `dynamic_plan`이 대기 중이 아닐 때 키 구성이 이전과 동일합니다.

## 2.0.0 · 2026-12-19

Figma Flow 2.0.0은 순수 Python 3.13 표준 라이브러리 기반 영속 WebSocket/UDS 데몬(`figma-flowd`)과 SHA-256 바이너리 블롭 저장소·무재실행 서명 동적 계획을 도입해 릴레이 왕복과 Figma 읽기 성능을 대폭 끌어올리고, 멀티 디바이스 시뮬레이터·에뮬레이터 병렬 검수 팜, 3계층 디자인–디바이스 비교·암호화 사인오프, 프로토타입 여정 컴파일러, 비파괴 Figma 캔버스 오버레이, 라이브 토큰 핫 프리뷰 및 검수 컴패니언 스튜디오를 하나의 Figma Design 워크플로로 통합한 메이저 릴리스입니다. 기존 v1 CLI/HTTP 제어 계약, 패널 경계, `editorType: ["figma"]` 제품 범위와 Computer Use·호스트 hook 비사용 원칙은 그대로 유지됩니다.

- 영향 영역: 플러그인 본체 · 도구 · 스킬 · 문서 · 테스트
- 변경:
  - 영속 데몬·바이너리 저장소·무재실행 동적 계획·고속 리더(`tools/figma_daemon.py`, `tools/blob_store.py`, `tools/dynamic_plan.py`, `tools/ff_rpc.py`, `tools/figma_control.py`, `tools/local_endpoint.py`, `figma-bridge/native_fast_read.js`, `figma-bridge/native_semantic_read.js`, `figma-bridge/workspace_transport.js`): `TCP_NODELAY` 적용 RFC 6455 WebSocket(`/control/ws`)과 `FFBL` 바이너리 블롭 프레임, `O(1)` 인프로세스 폴링 웨이크업, `.control/blobs/` SHA-256 콘텐츠 주소 저장소(동시 쓰기 안전), HMAC-SHA256 서명 동적 계획(`plan.dispatch`), 1-pass DFS 및 `O(K)` 증분 리더(`readFastPage`/`readFastDelta`), 단일 패스 JSON 파싱을 추가했습니다(`readNativeSemantics` 원본 동작·해시 불변).
  - 멀티 디바이스 검수 팜·크로스 플랫폼 어댑터(`tools/device_farm.py`, `tools/framework_adapters.py`, `tools/native_app_tree.py`): 승인 해시(`approval_sha256`) 기반 `targets × theme × font_scale × locale × orientation` 병렬 매트릭스 실행, 영속 루프백 드라이버(`AndroidPersistentDriver`+Quick-Boot argv·`adb` 폴백, `IosPersistentDriver` XCUITest HTTP·`simctl` 폴백, `WebViewCdpDriver` CDP WebSocket), SwiftUI·UIKit·Compose·Android View·React Native·Flutter·Web DOM/계산 스타일 정규화, 옵트인 `44pt`/`48dp` 터치 타겟·소프트 키보드 가림·Safe Area 검사를 추가했습니다.
  - 3계층 디자인–디바이스 비교·프로토타입 여정·사인오프(`tools/design_device_diff.py`, `tools/prototype_journey.py`): 순수 Python/선택적 Pillow PNG 코덱, CIEDE2000 색차, 3단계 노드 매칭(`semantic-id`→`text-exact`→`heuristic`), Layer 1(색상·폰트·패딩·반경·크기)·Layer 2(레이아웃·접근성)·Layer 3(OS 크롬 마스킹 기반 8×8 블록 SSIM·diff 박스·히트맵 블롭, 행/타일 C-속도 조기 스킵), OS 차이 정책·핑거프린트별 면제(`.control/verdicts.json`), HMAC-SHA256 `create_signoff`/`verify_signoff`, Figma `flowStartingPoints`·`reactions` 순환 안전 여정 컴파일러를 추가했습니다.
  - 비파괴 캔버스 오버레이·라이브 토큰·검수 스튜디오·기능 라우팅(`figma-bridge/device_overlay.js`, `tools/figma_workspace.py`, `tools/live_token_bridge.py`, `tools/device_review_studio.py`, `tools/figma_feature.py`, `specs/device-design-verify/spec.md`): 원본 프레임 무수정 형제 오버레이(`placeDeviceOverlay`·`toggleDeviceOverlay`·`clearDeviceOverlay`·`jumpToDiscrepancy`·`collectSelectionInspect`·`readVariableModes`·`dispatchV2DynamicPlan`)를 `code.js`에 함께 번들하고, 5종(CSS·React Native·SwiftUI·Compose·Flutter) 토큰 오버레이 브리지, CSP/XSS 방어 컴패니언 스튜디오 서버, 5개 v2 기능 라우트(`device-farm`·`design-device-diff`·`prototype-journey`·`verification-studio`·`live-token-preview`) 및 정본 스펙/그래프를 등록했습니다.
  - 합성·루프백 벤치마크 및 검증(`tests/benchmark_v2_e2e.py`): 동일 기기 모의 환경 기준 `plan.dispatch` 0.382ms(v1 대비 19.95x), Figma 2,000노드 증분 5노드 읽기 0.044ms(v1 대비 469.57x · 게터 506.7x 절감), 2 MiB WS 바이너리 전송량 25.0% 절감, 6개 디바이스 병렬 매트릭스 5.60x 가속, 390×844 3계층 diff+히트맵 중앙값 19.84ms를 관측했으며 전체 단위·모의 테스트(2,327건+)를 추가했습니다. (실제 Figma Desktop·물리 시뮬레이터·실기기 시각 인수는 별도 사용자 승인 영수증으로 확인합니다.)
- 직접 패치했다면 확인할 점: `tools/figma_workspace.py`의 `code.js` 조립 목록에 `native_fast_read.js`와 `device_overlay.js`가 추가되었고(`runtime_module_names()`는 불변), `library/runtime-limits.json`·`library/schema-ids.json`·`library/figma-api/coverage-baseline.json`·`specs/graph-roots.json`에 v2 항목이 추가되었습니다. v1 작업공간·CLI·패널 계약의 호환성은 깨지지 않습니다.

## 1.16.26 · 2026-12-18

로컬 제어·메트릭 CLI(`tools/figma_control.py`, `tools/metrics/cli.py`, `tools/metrics/destinations.py`, `tools/metrics/feedback.py`, `tools/metrics/registry.py`)의 도움말·하위 명령 시작 경로에서 불필요한 네트워크(`urllib.request`·`http.client`)·허브·어댑터·포트·비밀 모듈 즉시 임포트와 `default_registry()` 선초기화를 PEP 562 지연 로딩으로 정리하고, 메트릭 테스트(`tests/test_metrics.py`)의 오프라인 `doctor` 검증에서 닫히지 않은 수신 소켓 대기를 해소했습니다. 이로써 `figma_control.py --help` 시작 시간이 112.3ms에서 66.6ms로(1.69배), `import metrics.cli`가 89.3ms에서 47.7ms로(1.87배), `import metrics.destinations`가 76.1ms에서 33.8ms로(2.25배), `tests/test_metrics.py` 실행 시간이 4.300초에서 1.277초로(3.37배) 단축되었습니다. CLI 출력, 오류 계약, 모듈 공개 속성과 지연 캐시는 그대로 유지됩니다.

- 영향 영역: 도구 · 테스트
- 변경:
  - 제어·메트릭 CLI 지연 시작(`tools/figma_control.py`, `tools/metrics/cli.py`, `tools/metrics/destinations.py`, `tools/metrics/feedback.py`, `tools/metrics/registry.py`): `figma_control.py main()`이 최상위 `--help`나 비메트릭 하위 명령(`setup-status --help` 등)에서 `metrics_cli`를 불러오지 않고 동일한 `metrics` 도움말 항목만 등록하도록 정리했습니다. `tools/metrics/registry.py`는 타입 주석 전용 `ports` 임포트를 `TYPE_CHECKING`으로 옮기고 `secrets.redact_value`를 필터 호출 시점으로 지연했습니다. `tools/metrics/cli.py`·`destinations.py`·`feedback.py`는 `http.client`·`urllib`·`platform`·`uuid`·`config`·`hub`·`secrets`·`feedback` 즉시 임포트와 `run_metrics_cli()` 상단의 무조건 `default_registry()` 호출을 제거해 실제 필요한 하위 명령(`list-adapters`, 설정 변경, `test`, 오프라인 `snapshot`/`doctor`/`watch`, 전송 경로)에서만 로드하도록 전환하고 PEP 562 `__getattr__`로 기존 모듈 속성(`MetricsHub`, `default_registry`, `feedback`, `SecretResolver`, `_NoRedirect`, `GAP_REASONS` 등) 호환을 유지했습니다.
  - 메트릭·시작 회귀 테스트(`tests/test_metrics.py`, `tests/test_command_startup.py`): `test_8_headless_cli_workflow_and_dynamic_reload`의 오프라인 `doctor` 검증 직전 `server.shutdown()` 뒤에 `server.server_close()`를 추가해 미종료 리슨 소켓 백로그 3초 타임아웃을 제거했고, `figma_control.py` 도움말과 `metrics` CLI/목적지/피드백/레지스트리 지연 로딩 및 속성 해석을 확인하는 회귀 테스트 2건을 추가했습니다. 동일 기기 측정(5회/3회, 도움말 및 `destination list` 출력 SHA-256 일치) 기준 `figma_control.py --help`가 109.2ms(중앙값 112.3ms)에서 64.1ms(중앙값 66.6ms)로(1.69배), `setup-status --help`가 110.7ms에서 64.2ms로(1.72배), `metrics --help`가 112.8ms에서 73.3ms로(1.54배), `metrics destination list`가 121.1ms에서 79.5ms로(1.52배), `import metrics.cli`가 89.3ms에서 47.7ms로(1.87배), `import metrics.destinations`가 76.1ms에서 33.8ms로(2.25배), `import metrics.feedback`가 74.4ms에서 45.1ms로(1.65배), `tests/test_metrics.py`가 4.300초에서 1.277초로(3.37배) 단축되었습니다.
- 직접 패치했다면 확인할 점: 없음

## 1.16.25 · 2026-12-18

스냅샷 출처 검증(`tools/snapshot_provenance.py`)의 `tree_inventory()`에서 1.16.21부터 FIFO·특수 파일에 `entry.is_file(follow_symlinks=False)` 사전 판정과 `O_NONBLOCK` 없이 `os.open()`을 호출해 POSIX 환경에서 무기한 차단되던 회귀를 수정하고, `tools/plugin_startup.py`·`tools/graph_governance.py`·`tools/owned_production_workspace.py`의 정규 파일 열기 플래그에도 `O_NONBLOCK`을 추가해 TOCTOU FIFO 차단을 막았습니다. 이로써 `tests/test_invariants_durable_state.py` 실행 시간이 163.42초에서 11.80초로(13.85배), 전체 병렬 스위트(`tools/test_shards.py --workers auto`)가 169.59초에서 60.98초로(2.78배) 단축되었습니다. 검증 규칙, 해시 형식, 오류 계약은 그대로 유지됩니다.

- 영향 영역: 릴리스 패키징 · 시작 점검 · 도구 · 테스트
- 변경:
  - 스냅샷 출처 검증(`tools/snapshot_provenance.py`, `tests/test_snapshot_provenance.py`): `tree_inventory()`가 디렉터리·심볼릭 링크가 아닌 항목을 바로 `os.open(..., O_RDONLY | O_NOFOLLOW)`로 열던 경로를 `entry.is_file(follow_symlinks=False)` 선검증 + `_OPEN_REGULAR_FLAGS`(`O_RDONLY | O_NOFOLLOW | O_NONBLOCK`) + `errno.ELOOP` 거부로 고쳐 FIFO·소켓·장치 파일이 `open()`에서 차단되지 않고 즉시 `ValueError("Unexpected package file type")`로 거절되도록 수정했습니다(기존 내부 상수 `_O_NOFOLLOW`를 `_OPEN_REGULAR_FLAGS`로 통합). 무작성자 FIFO가 차단 없이 즉시 거절되고 POSIX `O_NONBLOCK` 플래그가 포함됨을 확인하는 회귀 테스트(`test_tree_inventory_rejects_fifo_without_blocking`) 1건을 추가했습니다.
  - 정규 파일 열기 방어(`tools/plugin_startup.py`, `tools/graph_governance.py`, `tools/owned_production_workspace.py`): `source_bytes()`, `snapshot()`, `_read_approved_file()`의 `os.open(..., O_RDONLY | O_NOFOLLOW)` 플래그에 `O_NONBLOCK`을 일관 적용해 `scandir`/`lstat`과 `open` 사이 FIFO 교체(TOCTOU) 시 블로킹을 방지했습니다. 동일 기기 측정 기준 FIFO 거절 지연이 504.76ms(구조 타이머 발동)에서 0.090ms(비차단)로, `tree_inventory()`(1,853파일, 출력 해시 `c178250a4388` 일치)가 104.31ms에서 100.17ms로, `SnapshotProvenanceInvariants` 변이 테스트가 151.63초에서 0.65초로(233배), `tests/test_invariants_durable_state.py`가 163.42초에서 11.80초로(13.85배), `test_shards.py --workers auto`가 169.59초에서 60.98초로(2.78배) 단축되었습니다.
- 직접 패치했다면 확인할 점: 없음

## 1.16.24 · 2026-12-18

아이디어 승격 검증(`tools/promote_idea.py`), 격리 Node 테스트 러너(`tools/safe_node_tests.py`), 승격 테스트 스위트(`tests/test_promote_idea.py`)에서 중복 `rglob` 링크 검사·중복 고정 입력 읽기/재파싱·`parse()` 전체 JSON 재직렬화·이차 의존성 그래프 탐색(`O(N·V·E)`)을 단일 패스 `os.scandir()`/`dir_fd` 캐시·`parse_constant` 비유한수 차단·`depends-on`/`checked by` 사전 인덱싱·호출 내 `local_file()` 검증 캐시로 정리하고, 테스트의 매 `setUp()` 가짜 `codex` 실행 파일 재생성(`syspolicyd` 반복 스캔 및 `sandbox` 경로 파이썬 기동)을 공유 POSIX `/bin/sh` 래퍼로 전환해 승격 검증 속도를 3.36배, 스냅샷 해싱 속도를 2.94배, 승격 테스트 스위트를 1.31배 높였습니다. 보안 경계(`O_NOFOLLOW`·하드링크 차단·`:read-only` 샌드박스 프로브), 오류 순서, 출력 형식, 외부 CLI 계약은 그대로 유지됩니다.

- 영향 영역: 도구 · 테스트
- 변경:
  - 아이디어 승격·격리 실행(`tools/promote_idea.py`, `tools/safe_node_tests.py`): `parse()`의 전체 `json.dumps(..., allow_nan=False)` 재직렬화를 `json.loads(..., parse_constant=_reject_json_constant)` 단일 패스 비유한수(`NaN`/`Infinity`) 차단으로 교체하고, `run_logged()`·`validate_generated()`·`safe_node_tests.run_tests()`의 중복 `rglob('*')` 링크 순회를 재귀 `os.scandir()` 기반 `_has_forbidden_links()`로 통합했습니다. `source_snapshot()`은 `O_NOFOLLOW` `dir_fd` 캐시와 `_iter_regular_files()`로 중복 디렉터리 열기를 줄였고, `validate_generated()`는 고정 입력(`brief.md`·`draft.json`·`promotion-catalog.json`) 단일 읽기·`technical_scope(..., catalog_data=..., draft_data=...)` 재사용·`checked by`/`depends-on` 단일 패스 인접 인덱싱·호출 내 `verify_local()` 캐시·모듈 수준 `_UI_SUFFIXES`/`_DEPENDENCY_PAIRS` 상수화로 75노드 승격 그래프 검증의 중복 I/O와 이차 탐색을 제거했습니다(`finish_prepared()`의 직전 검증 `snapshot` 재사용 포함).
  - 승격 테스트(`tests/test_promote_idea.py`): `setUp()`마다 새 파이썬 `codex` 래퍼를 쓰던 경로를 프로세스 공유 `_shared_fake_bin()`(`atexit` 정리, POSIX `/bin/sh`에서 `sandbox` 하위 명령을 실제 `codex`로 즉시 `exec`하고 생성 요청만 파이썬 스텁 실행, 테스트별 환경변수 격리 유지)으로 전환하고, `parse()` 비유한수 차단·`_has_forbidden_links()` 중첩 심볼릭 링크/디렉터리 링크/하드링크 탐지·`validate_generated()` `depends-on` 도달성 및 `checked by` 바인딩 검증 회귀 테스트 3건을 추가했습니다. 동일 기기 측정(3회) 기준 `validate_generated()`(75노드 × 50회, 출력 해시 `2a646340c446` 일치)가 926.84ms(중앙값 937.38ms)에서 271.76ms(중앙값 278.60ms)로(3.36배, -70.3%), `source_snapshot()`(75노드 × 100회)가 412.73ms(중앙값 413.33ms)에서 139.29ms(중앙값 140.36ms)로(2.94배, -66.0%), `tests/test_promote_idea.py`(26→29테스트)가 14.733초(중앙값 14.840초)에서 11.294초(중앙값 11.367초)로(1.31배, -23.4%) 단축되었습니다.
- 직접 패치했다면 확인할 점: 없음

## 1.16.23 · 2026-12-18

패널 거버넌스 검증(`tools/graph_governance.py`)과 영향 그래프 경로 매칭(`tools/graph_impact.py`)에서 반복 글롭 매칭의 호출별 `@lru_cache` 클로저 생성을 모듈 캐시 컴파일 정규식(`_compile_glob`)으로 교체하고, `snapshot()`의 리터럴·글롭 경로 분리 및 `os.lstat`·`O_NOFOLLOW`·`hashlib.file_digest()` 단일 열기 해싱, `verify()`·`contract_proof()`·`quality_proof()`의 독립 읽기 전용 단계·스위트·린터 병렬 실행을 도입해 전체 거버넌스 검증(`verify --base HEAD`) 속도를 1.75배, 스냅샷 해싱 속도를 2.35~2.59배 높였습니다. 검증 규칙, 보고서 스키마·단계 순서, 신선도 검사, 외부 CLI 계약은 그대로 유지됩니다.

- 영향 영역: 도구 · 테스트
- 변경:
  - 영향 그래프 경로 매칭(`tools/graph_impact.py`, `tests/test_graph_impact_migration.py`): `matches_path()`가 글롭 패턴 호출마다 새 `@lru_cache` 재귀 클로저를 생성하던 경로를 `@lru_cache(maxsize=512)` 기반 `_compile_glob()`·`_segment_regex()`로 교체해 `/` 경계를 넘는 오매칭 없이 C 정규식 단일 패스로 판정하도록 정리했습니다(경계 패턴 17종 × 경로 28종 전수 기준 재귀 구현 동등성 회귀 테스트 1건 추가).
  - 패널 거버넌스 검증(`tools/graph_governance.py`, `tests/test_graph_governance.py`): `snapshot()`이 노드 경로 패턴을 리터럴 집합 교집합(`paths & literals`)과 컴파일된 글롭으로 분리하고 `os.lstat()`·`os.open(..., O_NOFOLLOW)`·`os.fstat()`·`hashlib.file_digest()`로 심볼릭 링크·정규 파일·실행 비트를 원자적으로 해싱하도록 개선했습니다. `contract_proof()`(다중 Node 계약 스위트), `quality_proof()`(4종 린터, 작업별 격리 `TMPDIR`), `verify()`(독립 읽기 전용 단계 `structure+usage`·`generation`·`contract`·`quality`·`documentation`)를 `ThreadPoolExecutor`로 병렬 실행하되 결과 딕셔너리·`stages` 삽입 순서와 오류 포착·`freshness` 재검증을 기존과 동일하게 유지했습니다(비동기 완료 순서 무관 스위트 순서 보존·`snapshot()` 결정적 해시 회귀 테스트 2건 추가). 동일 기기 측정(3~5회) 기준 `graph_governance.py verify --base HEAD --json`이 2,998.1ms(중앙값 3,204.2ms)에서 1,767.8ms(중앙값 1,831.3ms)로(1.75배, -42.8%), 인프로세스 `verify()`가 2,906.3ms(중앙값 2,918.0ms)에서 1,577.3ms(중앙값 1,651.0ms)로(1.77~1.84배), `snapshot()`이 90.9ms(중앙값 94.5ms)에서 35.1ms(중앙값 40.2ms)로(2.35~2.59배, -57.4%), `matches_path()`(1,853경로 × 56패턴)가 47.3ms(중앙값 47.6ms)에서 23.7ms(중앙값 24.1ms)로(1.97배), `contract_proof()`가 1,339.5ms에서 1,071.6ms로(1.25배), `quality_proof()`가 679.3ms에서 566.4ms로(1.20배) 단축되었습니다.
- 직접 패치했다면 확인할 점: 없음

## 1.16.22 · 2026-12-18

공개 전 유출 검사(`tools/publish_guard.py`)에서 푸시 계정 조회(`account()`)의 중복 `gh api user` 호출 2회를 단일 JSON 호출로 통합하고, `test_env.py`가 매 실행마다 부르는 `hooks_reminder()`의 훅 활성·비보호 저장소 조기 반환, `commits` 범위 조회 단일 `git log` 병합(`load_range_commit_info()`), `push` 경로의 계정 우선 확인과 `O(1)` 커밋 중복 제거를 적용해 실제 푸시 계정 확인을 2.1배, 훅 경고를 2.8배, 관련 테스트 스위트(`tests/test_publish_guard.py`, `tests/test_invariants_release_guard.py`)를 1.23~1.39배 단축했습니다. 검사 규칙, 탐지 출력, 차단 메시지, 설정 형식, 외부 CLI 계약은 그대로 유지됩니다.

- 영향 영역: 도구 · 테스트
- 변경:
  - 공개 전 유출 검사(`tools/publish_guard.py`): `account()`가 `gh api user --jq .login`과 `gh api user --jq .id`를 두 번 호출하던 경로를 단일 `gh api user` JSON 파싱으로 통합해 실제 `git push`당 GitHub API 왕복을 절반으로 줄이고, 빈 응답·비JSON·누락/불리언 `id`를 동일 `Blocked` 메시지로 차단하도록 정리했습니다. `hooks_reminder()`는 `guarded_repos()`가 비어 있으면 Git을 호출하지 않고, `core.hooksPath == '.githooks'`이면 단일 `git config` 호출로 즉시 반환해 `tools/test_env.py` 실행 오버헤드를 줄였습니다. `guarded_slug()`·`checkout_is_guarded()`·`check_account()`에 선택 `repos` 인자를 추가해 `.github/push-accounts.json` 중복 읽기를 없앴고, `main('push')`가 계정 확인을 `pushed_commits()`/`load_commit_info()`보다 먼저 수행해 미인증·누락 `gh`에서 즉시 실패하도록 정리했습니다. `pushed_commits()`의 `O(C²)` 리스트 중복 검사를 집합(`seen`)으로 교체하고, `main('commits')`의 `git rev-list` + `git log --stdin` 2회 호출을 단일 `load_range_commit_info()`(`git log --reverse -z`)로 통합했습니다.
  - 유출 검사 테스트(`tests/test_publish_guard.py`, `tests/test_invariants_release_guard.py`): `test_publish_guard.py`의 `FAKE_GH`를 단일 `gh api user` JSON 응답 POSIX `/bin/sh` 심볼릭 링크 래퍼로 전환하고, `test_publish_guard.py`·`GuardRepo`에서 핵심 CLI 서브프로세스 검증(`guard_cli`)을 유지한 채 반복 행위·반례 검증을 인프로세스 `publish_guard.main()` 호출로 정리했습니다(`GuardRepo.__init__`의 `allow` 지정 시 템플릿 재사용 포함, `account()` 단일 호출·오류 페이로드 차단 및 `hooks_reminder()` 조기 반환 회귀 테스트 2건 추가). 동일 기기 측정 기준 `publish_guard.account()`(3회 라이브)가 899.4ms(중앙값 918.0ms)에서 435.5ms(중앙값 436.9ms)로(2.10배, -52.4%), `hooks_reminder()`(5회)가 47.1ms(중앙값 47.9ms)에서 16.1ms(중앙값 16.8ms)로(2.85배, -64.9%), `tools/test_env.py` 무연산 시작(5회)이 96.5ms(중앙값 97.8ms)에서 66.2ms(중앙값 68.3ms)로(1.43배, -30.2%), `tests/test_publish_guard.py`(3회, 23→25테스트)가 13.044초(중앙값 13.228초)에서 9.348초(중앙값 9.493초)로(1.39배, -28.2%), `tests/test_invariants_release_guard.py`(3회)가 12.323초(중앙값 12.726초)에서 10.229초(중앙값 10.381초)로(1.23배, -18.4%) 단축되었습니다.
- 직접 패치했다면 확인할 점: 없음

## 1.16.21 · 2026-12-18

키리스 스냅샷·릴리스 아카이브 검증(`tools/snapshot_provenance.py`, `tools/fork_release_policy.py`, `tools/release_archive.py`)에서 임시 디스크 압축 해제(`tarfile.extractall`, `inspect_archive`)와 이중 ZIP 해싱을 인메모리 스트리밍 검증·단일 패스 복사 해싱·`os.scandir`+`O_NOFOLLOW` 트리 순회로 전환하고 승인 태그 미존재 시 아카이브 전 조기 실패하도록 정리해 실제 저장소 규모 스냅샷 검증과 아카이브 재검증 속도를 5.3~5.7배 높였습니다. 검증 규칙, 승인 영수증·해시 형식, 포크 계보 정책, 외부 CLI 계약은 그대로 유지됩니다.

- 영향 영역: 릴리스 패키징 · 시작 점검 · 도구 · 테스트
- 변경:
  - 스냅샷 출처 검증(`tools/snapshot_provenance.py`, `tests/test_snapshot_provenance.py`): `verify_tar_candidate()`와 `verify_zip_candidate()`를 추가해 임시 디렉터리 추출 없이 스트리밍 TAR·ZIP에서 정규 파일·디렉터리·권한 비트·경로 규칙·빈 디렉터리 금지·단일 `.figma-flow-provenance/snapshot.json` 영수증·플러그인 매니페스트 일치를 단일 패스로 검증하도록 정리했습니다. `official_manifest()`와 `archive_manifest()`는 `_copy_and_digest()` 단일 패스 복사·해싱과 `hashlib.file_digest()`·매니페스트 원문 재사용으로 22MB대 공식 ZIP의 중복 전체 해싱과 매니페스트 이중 압축 해제를 제거했습니다. `tree_inventory()`는 `os.scandir()` `d_type` 분기·`os.open(..., O_NOFOLLOW)`+`os.fstat()` 단일 열기·`_valid_segment()`로 전환하고, `verify_candidate()`는 `tree_inventory()` 전에 영수증 바이트와 승인 영수증 일치를 먼저 확인하도록 정리했습니다(인메모리 TAR/ZIP 동등성·서브디렉터리 `package_path`·심볼릭 링크·빈 디렉터리·변조 차단 회귀 테스트 1건 추가).
  - 포크 정책·릴리스 패키징(`tools/fork_release_policy.py`, `tools/release_archive.py`, `tests/test_fork_release_policy.py`): `fork_release_policy.archived_snapshot()`가 `approval_evidence(..., init_repo=True)`를 `git archive`보다 먼저 실행해 승인 태그 누락 시 `git init --bare`·`git archive`를 건너뛰고, 승인 확인 뒤에는 `git archive --format=tar` 표준출력을 `verify_tar_candidate()`로 직접 스트리밍하도록 전환했습니다(`upstream_release(..., init_repo=True)`도 버전 불일치 시 `git init --bare` 생략). `release_archive.py`는 디스크 추출 레거시 `inspect_archive()`를 제거하고 `fork_release_policy.snapshot_zip_proof()`로 최종 ZIP을 인메모리 재검증하도록 교체했습니다(승인 누락 조기 실패 회귀 테스트 1건 추가). 동일 기기 실제 저장소(1,853파일, 3회 측정, 출력 해시 일치) 기준 `archived_snapshot()`이 664.89ms(중앙값 681.40ms)에서 118.85ms(중앙값 119.18ms)로(5.72배, -82.5%), `release_archive` ZIP 재검증이 462.21ms(중앙값 478.76ms)에서 89.74ms(중앙값 90.67ms)로(5.28배, -81.1%), `tree_inventory()`가 125.57ms(중앙값 131.13ms)에서 98.48ms(중앙값 99.91ms)로(1.31배, -23.8%), `official_manifest(local zip)`가 97.62ms(중앙값 100.15ms)에서 88.54ms(중앙값 89.26ms)로(1.12배) 단축되었습니다.
- 직접 패치했다면 확인할 점: 없음

## 1.16.20 · 2026-12-18

공개 전 유출 검사(`tools/publish_guard.py`)의 `scan()`과 `scan_commits()`에서 프리픽스 트라이 바이트 마크 정규식, UTF-8 디코딩 전 바이트 수준 토큰·홈 경로 사전 검증, U+0130(`İ`)·U+212A(`K`) 국소 윈도우 대소문자 검사, 그리고 동일 블롭 콘텐츠 스캔 캐시를 도입해 트리 및 커밋 범위 유출 검사 속도를 1.46~1.70배 높였습니다. 검사 규칙, 탐지 출력, 예외 허용 예산, 설정 형식, 외부 CLI 계약은 그대로 유지됩니다.

- 영향 영역: 도구 · 테스트
- 변경:
  - 공개 전 유출 검사(`tools/publish_guard.py`, `tests/test_publish_guard_prefilter_property.py`, `tests/test_publish_guard.py`): `_mark_regex()`를 공통 접두사 트라이 바이트 정규식(`_trie_bytes_regex`, `Users\` 앵커)으로 전환하고 ASCII 비공개 용어의 U+0130(`b'\xc4\xb0'`, 끝 글자 `'i'` 용어 존재 시)·U+212A(`b'\xe2\x84\xaa'`, `'k'` 포함 용어 존재 시) 마크를 통합해 별도 전체 패스와 34개 바이너리·비ASCII 파일(13.34MB) 전체 UTF-8 디코딩을 국소 병합 윈도우 검사(`_scan_utf8_case_windows`)로 대체했습니다. UTF-8 디코딩·줄 분할 전에 `_token_bytes_regex()`와 `_UNIX_HOME_BYTES_RE`/`_WIN_HOME_BYTES_RE`로 거짓 양성(예: `sk-` 84파일/5.57MB)을 걸러내고, 리스트 입력 `scan()`과 `scan_commits()`에서 `_prepare_scan()` 및 `id(data)` 기반 콘텐츠 스캔 캐시를 공유해 중복 블롭 재스캔을 제거했습니다(유니코드 케이스 폴딩 윈도우·비ASCII 홈 경로·공유 블롭 허용 예산 격리·제너레이터 입력 회귀 테스트 2건 추가). 동일 기기 기준 `publish_guard.py tree`(5회, 출력 해시 `89c262c59a65` 일치)가 876.5ms(중앙값 885.9ms)에서 599.3ms(중앙값 608.6ms)로(1.46배, -31.3%), `publish_guard.py commits HEAD`(117커밋 3회, 출력 해시 `0b4aa1b4a6b6` 일치)가 1,897.9ms(중앙값 1,910.1ms)에서 1,162.8ms(중앙값 1,170.7ms)로(1.63배, -38.7%), 인프로세스 `scan()`이 678.1ms에서 400.8ms로(1.69배), `scan_commits()`가 1,756.8ms에서 1,053.3ms로(1.67배) 단축되었습니다.
- 직접 패치했다면 확인할 점: 없음

## 1.16.19 · 2026-12-18

시안 준비·검증(`tools/figma_draft.py`), 실시간 페이지 추적(`tools/figma_follow.py`), 작업 근거 요약(`tools/design_evidence.py`), 디자인-코드 추적 인계(`tools/traceable_handoff.py`)에서 실행 경로에 필요하지 않은 무거운 모듈의 최상위 즉시 로딩(`figma_control` 415파일 해싱·`http.server`·`design_directions`·`design_quality`·`plugin_panel`·`graph_design_system` 등)을 PEP 562 `__getattr__` 기반 지연 로딩과 `local_endpoint` 단일 원천 계약 직접 참조로 전환해 CLI 시작·상태 조회·모듈 임포트 속도를 2.0~4.2배 높였습니다. 검증 규칙, 공개 심볼·모킹 호환성, 설정 형식, 외부 CLI 계약은 그대로 유지됩니다.

- 영향 영역: 도구 · 테스트
- 변경:
  - 시안 준비·검증(`tools/figma_draft.py`): `http.server`(`HTTPServer`, `BaseHTTPRequestHandler`, `DraftReceiver`)·`design_directions`·`design_quality`·`plugin_panel`·`report_appearance`·`draft_foundation_audit`·`draft_token_plan`·`embedded_assets`·`annotation_contract`·`specification_contract`·`zipfile`·`secrets`·`shutil` 임포트를 실제 호출 시점으로 지연하고 PEP 562 `__getattr__`로 기존 모듈 속성·패치 호환을 유지했습니다. 동일 기기(5회) 기준 `figma_draft.py --help`가 112.7ms(중앙값 118.5ms)에서 56.1ms(중앙값 58.2ms)로(2.04배, -50.9%), `import figma_draft`가 117.2ms(중앙값 120.6ms)에서 54.5ms(중앙값 56.7ms)로(2.13배, -53.0%) 단축되었습니다.
  - 실시간 페이지 추적·근거 요약·추적 인계(`tools/figma_follow.py`, `tools/design_evidence.py`, `tools/traceable_handoff.py`, `tests/test_command_startup.py`): `figma_follow.py`에서 `figma_control`·`figma_workspace`·`graph_design_system`·`conditional_publish`·`relay_view`·`subprocess` 등을 지연 로딩해 `latest`/`status`/`stop` 관리 명령과 `--help`가 `figma_control` 전체 및 415파일 해싱을 건너뛰도록 정리했습니다(`--help` 130.0ms → 33.2ms 3.92배, `latest` 122.7ms → 61.9ms 1.98배, `status` 128.6ms → 61.1ms 2.10배, `import` 132.1ms → 33.0ms 4.00배). `design_evidence.py`에서도 `figma_control`·`figma_workspace`·`graph_document`·`private_io`·`base64`를 지연 로딩했습니다(`--help` 119.7ms → 32.0ms 3.74배, `import` 126.4ms → 30.2ms 4.19배). `traceable_handoff.py`는 이미 공유 중인 `local_endpoint.CONTROL_SCHEMA`·`scope`·`validate_lifecycle` 및 `hashlib.sha256`을 직접 사용하고 `figma_control`·`figma_workspace`를 실제 `operations` 검증 시점(`getter()`)으로, `ast`·`subprocess`를 `source_line()` 내부로 지연했습니다(`import` 136.4ms → 40.7ms 3.35배; 시작 지연 회귀 테스트 3건 추가).
- 직접 패치했다면 확인할 점: 없음

## 1.16.18 · 2026-12-18

SSOT 신선도 확인(`skills/figma-flow/scripts/ssot.py`)에 인프로세스 함수 `check_manifest()`를 분리하고, 변경 테스트 플래너(`tools/affected_tests.py`)의 반복 `ssot.py check` 서브프로세스 2~4회 스폰과 프로젝트 검사·아이디어 미리보기 서버(`tools/check_project.py`, `tools/serve_ideas.py`)의 전역 `stdout`/`stderr` 리다이렉트·이중 JSON 직렬화를 제거해 계획 수립·테스트 실행 속도와 스레드 안전성을 높였습니다. 검증 규칙, 드리프트 재검사 횟수, 출력 바이트, 외부 CLI 계약은 그대로 유지됩니다.

- 영향 영역: 스킬 · 도구 · 테스트
- 변경:
  - SSOT 신선도 인프로세스 API(`skills/figma-flow/scripts/ssot.py`, `tests/test_ssot.py`): `ssot.py check` 명령 본문을 재사용 가능한 `check_manifest(manifest_path)`로 추출해 `(report, exit_code)`를 반환하도록 정리하고, `main()`이 이를 호출하도록 단일화했습니다. 정상(`exit 0`)·오래됨(`exit 2`)·변조 매니페스트 오류 경로에서 CLI와 완전히 일치함을 검증하는 회귀 테스트 1건을 추가했습니다.
  - 변경 테스트 플래너·프로젝트 검사·아이디어 서버(`tools/affected_tests.py`, `tools/check_project.py`, `tools/serve_ideas.py`, `tests/test_affected_tests.py`, `tests/test_command_startup.py`): `affected_tests.py`가 이미 임포트한 `ssot`를 두고 실행당 2~4회 `subprocess.run(ssot.py check)`를 스폰하던 경로를 모두 인프로세스 `ssot.check_manifest()`로 교체하고(불필요한 `subprocess` 임포트 제거), `audit_project`·`safe_node_tests` 임포트를 실제 실행 시점까지 지연했습니다. `check_project.py`와 멀티스레드 HTTP 서버 `serve_ideas.py`에서도 `contextlib.redirect_stdout`/`io.StringIO`를 거치던 `ssot.main(['check', ...])` 호출을 `ssot.check_manifest()` 직접 호출로 교체했습니다(`test_affected_tests.py` 서브프로세스 `-B` 적용 및 `affected_tests` 지연 임포트 회귀 테스트 1건 추가). 동일 기기 기준 `affected_tests.py` 계획 CLI(5회, `plan.json` SHA-256 `9aef8db98822` 일치)가 189.2ms(중앙값 193.1ms)에서 117.9ms(중앙값 122.6ms)로(1.58배, -36.5%), `--run` CLI(3회)가 465.5ms(중앙값 469.9ms)에서 321.5ms(중앙값 322.5ms)로(1.46배, -31.4%), `tests/test_affected_tests.py`(3회)가 8.823초(중앙값 8.885초)에서 6.290초(중앙값 6.306초)로(1.41배, -2.58초 / -29.0%) 단축되었습니다.
- 직접 패치했다면 확인할 점: 없음

## 1.16.17 · 2026-12-18

작업공간 준비·회수·시작 점검(`tools/figma_workspace.py`, `tools/plugin_startup.py`), 입력 효과 기록(`tools/input_effect.py`), 메트릭 패키지(`tools/metrics/`)에서 불필요한 교차 모듈 즉시 로딩과 중복 스키마 읽기를 제거해 CLI 시작·작업 준비 및 `finalize_*.py` 테스트 실행 속도를 높였습니다. 검증 규칙, 제어 스키마 단일 원본, 공개 API, 설정 형식, 외부 CLI 계약은 그대로 유지됩니다.

- 영향 영역: 시작 점검 · 도구 · 테스트
- 변경:
  - 작업공간·시작 점검(`tools/figma_workspace.py`, `tools/plugin_startup.py`, `tests/finalize_historical_restore.py`, `tests/test_command_startup.py`): `require_idle_publication()`·`retire()` 및 `plugin_startup.native()`가 제어 스키마·파일 키 상수만 읽기 위해 `tools/figma_control.py` 전체와 그 구현 해싱을 임포트하던 경로를 이미 공유 중인 `local_endpoint.CONTROL_SCHEMA`·`local_endpoint.FILE_KEY` 직접 참조로 교체했습니다. `prepare()`와 `public_task_metadata()`는 `input_record`/`input_summary`가 없는 작업에서 `input_effect` 로딩을 건너뛰고, `_emit_workspace_prepare_metric()`은 활성 `control.json` 엔드포인트가 없을 때 `metrics` 패키지를 로드하지 않도록 정리했습니다(`finalize_historical_restore.py` 서브프로세스 `-B` 적용 포함). 동일 기기(5회) 기준 `figma_workspace.py prepare` CLI가 일반 `discover` 315.2ms(중앙값 330.5ms)에서 161.0ms(중앙값 167.9ms)로(1.97배, -49.2%), `--input-record` 포함 경로가 329.7ms(중앙값 335.8ms)에서 179.5ms(중앙값 195.2ms)로(1.72배, -41.9%) 단축되었으며, 동일 기기(3회) 기준 `tests/finalize_historical_restore.py`가 6.506초(중앙값 6.557초)에서 3.810초(중앙값 3.854초)로(1.70배, -41.2%), 전체 `finalize_*.py`(76건)가 15.505초(중앙값 15.557초)에서 12.144초(중앙값 12.216초)로(1.27배, -21.5%) 단축되었습니다.
  - 입력 효과·메트릭 패키지(`tools/input_effect.py`, `tools/metrics/__init__.py`, `tools/metrics/adapters/__init__.py`, `tools/metrics/registry.py`, `tools/metrics/sources.py`, `tests/test_command_startup.py`): `input_effect.py`에서 `design_directions`·`design_system` 임포트를 실제 사용하는 `html_channel()`·`design_channel()` 내부로 지연해 `import input_effect`가 110.6ms(중앙값 115.8ms)에서 38.3ms(중앙값 39.2ms)로(2.95배) 단축되었습니다. `tools/metrics/__init__.py`를 PEP 562 지연 `__getattr__`로 전환해 모든 `__all__` 공개 심볼을 유지하면서도 `emit_cli_source_event()` 경로에서 `metrics.hub`·`metrics.adapters`·`urllib.request`·`http.client`를 로드하지 않게 했고, `tools/metrics/adapters/__init__.py`의 `urllib` 임포트를 `post_json_sink()` 내부로 지연했으며, `tools/metrics/registry.py`의 `load_schema()`에 2초 안전 컷오프 `stat` 캐시와 JSON 사본 복제를, `tools/metrics/sources.py`의 `emit_cli_source_event()`에 `_read_control_endpoint()` 조기 확인을 적용했습니다(`import metrics + emit_cli` 87.4ms → 61.2ms, `import metrics.hub` 89.8ms → 76.7ms; 시작 지연 회귀 테스트 3건 추가).
- 직접 패치했다면 확인할 점: 없음

## 1.16.16 · 2026-12-18

화면 스펙 파생·렌더링(`tools/specification_contract.py`, `tools/specifications.py`), 디자인 품질 픽셀 대비 평가(`tools/design_quality.py`), 그리고 예제 예약 앱 디자인 파이프라인(`apps/little-hands/design/prepare_fonts.py`, `source.py`, `test_regeneration.py`)의 중복 `copy.deepcopy`·중복 스펙 파생·중복 래스터 합성·직렬 폰트 인스턴스화를 제거해 품질 검사·스펙 내보내기·파이프라인 테스트 실행 시간을 단축했습니다. 검증 규칙, 출력 바이트, 래스터 SHA-256 재검사, 외부 CLI 계약은 그대로 유지됩니다.

- 영향 영역: 도구 · 테스트
- 변경:
  - 화면 스펙 파생·렌더링(`tools/specification_contract.py`, `tools/specifications.py`, `tests/test_specification_rendering.py`): `_screen_trace()`·`_trace()`·`derive_specifications()`의 `copy.deepcopy()`를 JSON 전용 경량 재귀 복사(`_clone_json`)로 교체하고 SHA-256 정규식(`_SHA256_RE`)을 모듈 수준에서 사전 컴파일했으며, `render_screen_spec()`에 선택 인자 `specifications=None`을 추가해 `tools/specifications.py`와 호출자가 이미 계산한 스펙을 중복 재파생 없이 그대로 렌더링하도록 개선했습니다(사본 격리 및 `specifications` 재사용 회귀 테스트 1건 추가). 동일 기기(3회, 출력 SHA-256 `842d44b48504`/`5d832bdc40cc` 일치) 기준 `derive_specifications` + `render_screen_spec` 10회가 445.59ms(중앙값 447.89ms)에서 재사용 경로 200.62ms(중앙값 203.54ms)로(2.20배, -54.6%) 단축되었습니다.
  - 디자인 품질 픽셀 대비 평가(`tools/design_quality.py`, `tests/test_design_quality_pixels.py`): `_State`에 색상 RGB 캐시와 레이어·텍스트 박스 사전 계산(`_boxes`, `_text_boxes`)을 도입하고, `_PixelContrast`에서 이미지 레이어가 없는 교차 영역에 대해 검증된 단색 사각형 빠른 경로(`_solid_rect_colors`)와 영역 색상 캐시(`_region_colors_cache`)를 적용하는 한편 `evaluate()` 범위에서 디코딩된 래스터 자산 캐시와 Pillow 참조를 공유하도록 개선했습니다(이미지 레이어가 교차할 때는 매 호출 파일 바이트·SHA-256을 재검증하고, 단색 사각형 아래의 둥근 모서리·무효 레이어 검증도 그대로 유지하며 회귀 테스트 1건을 추가). 동일 기기(3회, 출력 SHA-256 `dcfcb84f5806` 일치) 기준 `design_quality.evaluate()`가 735.83ms(중앙값 742.49ms)에서 192.04ms(중앙값 194.81ms)로(3.81배, -73.8%) 단축되었습니다.
  - 예약 앱 디자인 파이프라인(`apps/little-hands/design/prepare_fonts.py`, `source.py`, `test_regeneration.py`): `prepare_fonts.py`가 선언된 가변 폰트 굵기별 인스턴스화를 `ProcessPoolExecutor`로 병렬 생성하도록 전환하고(`Hahmlet-Bold.ttf` `44f74700375f`·`Hahmlet-Regular.ttf` `82a17b9d858a` 바이트 일치), `source.py`의 `inline_label_records()`/`reconcile()`에서 반복 `json.loads(json.dumps(...))`·불필요한 HTML 정규식 스캔·중복 `derive_specifications()` 호출을 제거했으며, `test_regeneration.py`의 서브프로세스에 `-B`를 일관 적용하고 불필요한 `*.ttf` 복사를 제외했습니다. 동일 기기(3회) 기준 `prepare_fonts.py`가 4,419.06ms(중앙값 4,462.41ms)에서 2,537.21ms(중앙값 2,557.78ms)로(1.74배), `source.py`가 379.43ms(중앙값 387.33ms)에서 296.91ms(중앙값 297.70ms)로(1.30배), `tests/test_booking_design_pipeline.py`가 15.068초(중앙값 15.248초)에서 10.599초(중앙값 10.657초)로(1.43배, -4.59초) 단축되었습니다.
- 직접 패치했다면 확인할 점: 없음

## 1.16.15 · 2026-12-18

웹 캐러셀 캡처(`tools/web_carousel_capture.mjs`)에서 마지막 자동 재생 전환(`(count - 1) -> 0`) 직후 이미 첫 카드의 새 타이머 구간에 진입한 상태에서도 무조건 한 바퀴를 더 대기하던 중복 `waitCycle()`을 제거하고, 스크린샷 지연에 밀리던 `boundaryTime` 기준 시각을 전환 관측 시점으로 바로잡아 실제 캐러셀 캡처와 인터랙션 테스트 시간을 단축했습니다. 자동 재생 주기 검증, 수동 스와이프 검증, 출력 형식, 외부 CLI 계약은 그대로 유지됩니다.

- 영향 영역: 도구 · 테스트
- 변경:
  - 웹 캐러셀 캡처(`tools/web_carousel_capture.mjs`, `tests/test_web_carousel_capture.cjs`, `tests/test_interactive_capture_release.py`): 자동 재생 루프에서 전환 관측 시점(`pollAt`)으로 `boundaryTime`과 `elapsedMs`를 기록해 `Page.captureScreenshot` 지연이 측정 간격에 섞이지 않도록 정리하고, 마지막 카드(`count - 1`) 최종 관측 시각(`lastOnLastCardAt`)을 보수적 시작 기준으로 저장해 `(count - 1) -> 0` 전환 직후 첫 카드에 안정적으로 정착해 있으며 충분한 제스처 여유(`FRESH_START_GESTURE_BUDGET_MS = 1800ms`)가 남아 있을 때(`hasFreshStartWindow()`) 중복 `waitCycle()` 없이 바로 수동 스와이프 검증을 시작하도록 개선했습니다(여유 부족·다른 카드 시작·오프셋 이탈 시 기존 `waitCycle()`로 폴백). CLI 진입점을 직접 실행 시에만 수행하도록 분리해 `hasFreshStartWindow()` 경계 사례 단위 테스트(`tests/test_web_carousel_capture.cjs`, 2건)를 추가하고, `tests/test_interactive_capture_release.py`의 캐러셀 테스트가 6개 전환(`autoplay` 2건 + `swipe-left`/`swipe-right` 4건) 전체를 검증하도록 강화했습니다. 동일 기기(3회) 기준 `test_carousel_autoplay_and_real_gesture_are_recorded`가 20.921초(중앙값 21.015초)에서 13.012초(중앙값 13.024초)로(1.61배, -7.99초), `tests/test_interactive_capture_release.py` 전체가 27.285초(중앙값 27.498초)에서 19.386초(중앙값 19.463초)로(1.41배, -8.04초) 단축되었습니다.
- 직접 패치했다면 확인할 점: 없음

## 1.16.14 · 2026-12-18

유지보수 계약 검사(`tools/maintenance.py`)와 SSoT 정적 스캐너(`tools/ssot_scan.py`)에서 173개 전체 AST 보관으로 인한 GC 부담, 17개 파일 전체 `ast.walk` 순회, JavaScript 전체 토큰 배열 생성, Python 문자열·어휘·미러 JSON 중복 파싱을 제거해 `maintenance.py check`·`ssot_scan.py check` 및 관련 테스트 실행 속도를 높였습니다. 검증 규칙, 탐지 결과, 공개 API, 설정 형식, 외부 CLI 계약은 그대로 유지됩니다.

- 영향 영역: 도구 · 테스트
- 변경:
  - 유지보수 계약 검사(`tools/maintenance.py`, `tests/test_maintenance_contract.py`): `graph_decode_findings()`가 대상 파일 전체를 `ast.walk()`하던 방식을 모듈 최상위 스코프(다른 함수·클래스 본문 제외) + 대상 그래프 경계 함수 본문만 순회하는 `_walk_function_ast()`·`_collect_json_imports()`로 교체해 불필요한 AST 순회를 제거하고 함수 스코프 격리를 정확히 유지했습니다. `maintenance.py check`는 `ssot_scan.check(..., parsed=parsed, parsed_paths=graph_paths)`로 `graphDecoding` 대상 17개 파일의 AST만 보관하도록 제한해 173개 AST 보관에 따른 GC 오버헤드를 제거했으며, 조건부·함수 내부 임포트와 스코프 격리 및 `parsed_paths` 필터링 회귀 테스트를 추가했습니다. 동일 기기(3회) 기준 `graph_decode_findings(parsed)`가 50.27ms(중앙값 50.52ms)에서 5.99ms(중앙값 6.09ms)로(8.30배), `graph_decode_findings(cold)`가 110.61ms(중앙값 111.49ms)에서 70.82ms(중앙값 71.73ms)로(1.55배), `tests/test_maintenance_contract.py`가 1,464.0ms(중앙값 1,487.0ms)에서 1,029.3ms(중앙값 1,031.3ms)로(1.44배) 단축되었습니다.
  - SSoT 정적 스캐너(`tools/ssot_scan.py`, `tests/test_ssot_scan.py`): `scan_javascript()`를 비캡처 분기 정규식(`_JS_SCAN_RE`) 기반 스트리밍 스캐너와 경계 한정 `_js_timer_last_arg()`·지연 `_last_js_code_token()`으로 전환해 60개 JS/JSX/MJS 파일 전체의 탐지 결과와 100% 동일하게 일치하면서 26만+ 토큰 배열 할당을 제거했습니다(`js_tokens()` 공개 API는 그대로 유지). `_survey_scan()`은 `list` 스택 + `_POP_OWNER` 센티넬·`_AST_BODY_TYPES`·비-AST 스칼라 필드 제외(`_AST_SKIP_FIELDS`)·임포트 리프 조기 건너뛰기로 정리했고, `scan()`·`scan_python()`은 어휘 소유 파일(`tools/figma_control.py`)의 사전 파싱 AST 재사용, `schema_re`·`_literal_prefix()`·`vocab_union` 1회 컴파일 및 문자열 사전 필터, `scoped_files()`의 정규식 글롭 컴파일(`_compile_globs`, 기존 `_matches` 제거)·단일 `os.lstat()`, `apply_mirrors()`의 JSON 파일별 캐시(`resolve_source(..., _cache=...)`)를 적용했습니다. 동일 기기(3회) 기준 `scan_javascript()` 60개 파일이 135.7ms~143.7ms에서 37.68ms(중앙값 38.01ms)로(3.78배), `ssot_scan.scan(ROOT)`가 898.9ms(중앙값 931.3ms)에서 577.2ms(중앙값 578.5ms)로(1.61배), `maintenance.py check` CLI가 1,027.3ms(중앙값 1,035.2ms)에서 639.4ms(중앙값 649.0ms)로(1.60배), `tests/test_ssot_scan.py`가 1,846.9ms(중앙값 1,869.9ms)에서 1,494.3ms(중앙값 1,521.6ms)로(1.23배) 단축되었으며 JS 스트리밍 스캐너 경계 사례 회귀 테스트 1건을 추가했습니다.
- 직접 패치했다면 확인할 점: 없음

## 1.16.13 · 2026-12-18

디자인 시스템·컴포넌트 패밀리 컴파일(`tools/design_system.py`, `tools/figma_bridge.py`, `tools/graph_design_system.py`)과 네이티브 프로비저닝 플래너(`tools/family_provision.py`, `tools/starter_cta.py`)의 핫 패스에서 중복 `copy.deepcopy`, `getattr` 기본 인자 즉시 평가로 인한 그래프 JSON 재직렬화, 고정 입력 파일 이중 읽기·재해싱, `prepare()` 내부 중복 재빌드를 제거해 컴파일·검증·테스트 실행 속도를 높였습니다. 검증 규칙, 출력 바이트, 설정 형식, 외부 CLI 계약은 그대로 유지됩니다.

- 영향 영역: 도구 · 테스트
- 변경:
  - 디자인 시스템·브리지·그래프 해석(`tools/design_system.py`, `tools/figma_bridge.py`, `tools/graph_design_system.py`, `tests/test_graph_design_system.py`): `design_system.py`와 `graph_design_system.py`에 JSON 전용 경량 재귀 복사(`_clone_json`)를 도입하고, `compile_graph_component_families()`의 이중 전체 `deepcopy`를 제거해 읽기 전용 입력과 이미 컴파일된 입력을 불필요하게 복제하지 않도록 개선했으며(변형별 토큰 색상·치수 해석 결과는 호출 내 캐시하고 반환 사본은 독립 유지), `_compile_component_families()`의 `O(F×E)` 요소 스캔을 `elements_by_component` 단일 패스 인덱스로 전환했습니다. `figma_bridge.py`는 제어 문자·치수·색상·토큰 경로·식별자 정규식과 허용 키 `frozenset`을 모듈 수준에서 사전 컴파일하고 `variable_value()`의 치수 중복 정규식 검사를 제거했습니다. `graph_design_system.resolve_design_system()`에서 `getattr(graph, 'source_sha256', hashlib.sha256(_encode(graph)).hexdigest())`가 이미 `source_sha256`이 있는 `LoadedGraph`에서도 매번 전체 그래프를 JSON 직렬화·해싱하던 즉시 평가를 제거하고 회귀 테스트 1건을 추가했습니다. 동일 기기(3회, 출력 SHA-256 `10fa2be0c272`·`6e06b6e9ef42` 일치) 기준 `compile_design()` 200회가 51.65ms(중앙값 52.22ms)에서 33.43ms(중앙값 33.50ms)로(1.56배), `compile_graph_component_families()` 200회가 원본 입력 107.98ms(중앙값 111.50ms)에서 48.23ms(중앙값 48.65ms)로(2.29배)·컴파일 입력 130.75ms(중앙값 131.65ms)에서 26.12ms(중앙값 26.99ms)로(4.88배) 단축되었습니다.
  - 컴포넌트 패밀리·Starter CTA 프로비저닝(`tools/family_provision.py`, `tools/starter_cta.py`, `tests/test_family_provision.py`): `validate_provision()`이 고정된 원본 그래프·디자인·리드백·토큰 파일을 1회만 읽고 SHA-256을 검증한 바이트(`prefetched`, `load_graph_bytes`)를 재사용해 이중 파일 읽기·재해싱을 제거했으며, `json.dumps(..., sort_keys=True)` 2회 직렬화 비교를 타입(`int`/`float`/`bool`)과 부호 있는 0(`-0.0`/`0.0`)까지 동일하게 구분하는 단락 비교 `_exact_json_equal()`로 교체했습니다. `prepare()`에서는 방금 생성한 `provision`을 다시 파일 읽기·재컴파일하던 중복 검증을 `_check_js_safe_integers()`와 엔벌로프 확인으로 대체했고, `starter_cta._build_provision()`의 `readback['nodes']` `semanticKey` 반복 스캔과 중복 리드백 해싱을 단일 패스로 통합했습니다. 동일 기기(3회) 기준 `family_provision.prepare()` 50회가 135.34ms(중앙값 137.11ms)에서 44.19ms(중앙값 46.50ms)로(2.95배), `family_provision.validate_plan()` 50회가 70.94ms(중앙값 70.96ms)에서 38.68ms(중앙값 38.89ms)로(1.82배), `starter_cta.prepare()` 25회가 444.36ms(중앙값 458.33ms)에서 132.99ms(중앙값 133.51ms)로(3.43배), `starter_cta.validate_plan()` 25회가 236.17ms(중앙값 243.95ms)에서 136.76ms(중앙값 136.80ms)로(1.78배), `ProvisionPlanInvariants`가 3.073초(중앙값 3.150초)에서 1.656초(중앙값 1.680초)로(1.88배), `tests/test_invariants_planners.py` 전체가 12.104초(중앙값 12.310초)에서 10.159초(중앙값 10.457초)로(1.18배) 단축되었으며 타입·`-0.0` 불일치 거부 및 호출자 입력 비변이 회귀 테스트 2건을 추가했습니다.
- 직접 패치했다면 확인할 점: 없음

## 1.16.12 · 2026-12-18

자산 교환(`tools/asset_exchange.py`, `tools/asset_exchange_io.py`), 웹 미디어 수집(`tools/web_design_media.py`, `tools/web_design.py`), 아이디어 승격·프로젝트 검사(`tools/promote_idea.py`, `tools/check_project.py`)의 시작 시 불필요한 무거운 모듈 로딩과 중복 해시 계산을 제거해 CLI 시작 시간과 테스트 실행 속도를 높였습니다. 검증 규칙, 공개 심볼, 출력 바이트, 설정 형식, 외부 CLI 계약은 그대로 유지됩니다.

- 영향 영역: 도구 · 테스트
- 변경:
  - 자산 교환·제어 영수증 검증·웹 미디어(`tools/local_endpoint.py`, `tools/figma_control.py`, `tools/asset_exchange.py`, `tools/asset_exchange_io.py`, `tools/web_design_media.py`, `tools/web_design.py`): 순수 상태비저장 제어 영수증 검증 헬퍼(`identity`, `scope`, `lifecycle_present`, `validate_lifecycle`, `PHASES`, `LIFECYCLE_FIELDS`, `FILE_KEY`, `MAX_FILE_KEY_LENGTH`)를 `tools/local_endpoint.py`로 단일 소유하고 `tools/figma_control.py`에서 그대로 재노출해 `asset_exchange.py`가 `figma_control` 임포트 시 415개 파일 해시(`LOADED_IMPLEMENTATION`·`LOADED_NATIVE_IMPLEMENTATION`)를 계산하지 않도록 개선했습니다. `valid_png`를 `tools/web_design_media.py`로 단일 소유하고 `tools/web_design.py`에서 재노출했으며, `web_design_media.py`의 네트워크·서브프로세스·XML·스레드 풀 임포트와 `asset_exchange.py`의 캡처 증거 전용 검증 임포트(`validate_svg`, `image_signature`, `video_signature`)를 실제 사용 시점으로 지연했습니다. 동일 기기(`-B`, 5회) 기준 `tools/asset_exchange.py --help`가 173.8ms(중앙값 178.8ms)에서 73.3ms(중앙값 76.1ms)로(2.35배), `import web_design_media`가 69.8ms(중앙값 75.4ms)에서 33.1ms(중앙값 33.2ms)로(2.27배), `tests/test_asset_exchange.py`(3회)가 18.027초(중앙값 18.117초)에서 11.096초(중앙값 11.237초)로(1.61배, -38.0%) 단축되었습니다.
  - 아이디어 승격·프로젝트 검사(`tools/promote_idea.py`, `tools/check_project.py`, `tests/test_command_startup.py`): `promote_idea.py`의 최상위 `import check_project`와 단계별 모듈(`audit_project`, `safe_node_tests`, `design_directions`, `workflow`)을 제거·지연해 `ssot`·`graph` 직접 지연 로딩 및 로컬 `check_project.py` 경로 해석으로 전환했고, `check_project.py`도 `graph_diff`, `trace_report`, `native_handoff`, `design_review`, `design_directions`, `app_states`, `workflow`를 실제 분기 시점에 로드하되 PEP 562 `__getattr__`로 기존 `check_project.<module>` 외부 호출 호환성을 유지했습니다. 동일 기기(`-B`, 5회) 기준 `tools/promote_idea.py --help`가 112.2ms(중앙값 115.2ms)에서 42.6ms(중앙값 43.4ms)로(2.65배), `tools/check_project.py --help`가 95.8ms(중앙값 97.3ms)에서 48.4ms(중앙값 51.2ms)로(1.90배), `tests/test_promote_idea.py`(3회)가 16.959초(중앙값 17.074초)에서 15.663초(중앙값 15.726초)로(1.09배) 단축되었으며, 지연 임포트 및 단일 원천 심볼 동일성 회귀 테스트 3건을 `tests/test_command_startup.py`에 추가했습니다.
- 직접 패치했다면 확인할 점: 없음

## 1.16.11 · 2026-12-18

작업공간 발행(`tools/figma_workspace.py`), 오프라인 패널 렌더링(`tools/plugin_panel.py`), 패널 자산·읽기 한도 조회(`tools/panel_artifacts.py`, `tools/relay_limits.py`)의 핫 패스에서 반복적인 정적 번들 인코딩·로케일 재검증·펫 PNG 재해싱·`Path` 객체 할당을 제거해 작업공간 준비·발행 및 테스트 속도를 높였습니다. 검증 규칙, 출력 바이트, 설정 형식, 외부 CLI 계약은 그대로 유지됩니다.

- 영향 영역: 플러그인 본체 · 도구 · 테스트
- 변경:
  - 작업공간 발행 및 신뢰 소스 해싱(`tools/figma_workspace.py`, `tests/test_figma_workspace.py`): `publish()`의 정적 런타임 조각(`WORKSPACE_READ_LIMITS`·`FLOW_LOCALES`·`packagedReact`·`packagedCSS`·`WORKSPACE_PROFILE_POLICY`·브리지 공유 스크립트)을 `(ROOT, runtime['implementation'])` 기준으로 캐시하고, `assemble_shared_runtime()`의 고정 계약 JSON 헤더(`_SHARED_RUNTIME_HEADER`)를 모듈 로드 시 한 번만 직렬화했습니다. `trusted_sources()`에서는 `_entry_test` 래퍼를 인라인화하고 항목별 `Path(entry.name)` 생성을 `@lru_cache(maxsize=None)` 기반 `_file_suffix()`로 대체해 동일한 파일 범위·심볼릭 링크 차단·TOCTOU 검사를 유지하면서 오버헤드를 줄였습니다. 동일 기기 기준 `publish()` 30회(UI SHA-256 `36c5d7f0e456` 및 냉/온 `code.js` 바이트 일치)가 0.9794초(중앙값 0.9879초)에서 0.3997초(중앙값 0.4052초)로(2.44배), `trusted_sources()` 200회가 0.8567초(중앙값 0.8888초)에서 0.7008초(중앙값 0.7013초)로(1.27배) 단축되었으며 냉/온 `publish()` 바이트 일치 및 자산 편집 감지 회귀 테스트를 추가했습니다.
  - 오프라인 패널·자산·읽기 한도(`tools/plugin_panel.py`, `tools/panel_artifacts.py`, `tools/relay_limits.py`, `tests/test_pet_home.py`): `load_locales()`가 매 호출 로케일 파일을 한 번씩 읽되 원문 내용 기준으로 검증 결과와 뷰별 인라인 JSON을 캐시하도록 개선해 인메모리 편집 감지를 유지하면서 반복 파싱·검증을 제거했습니다. `_pet_assets()`는 단일 `os.lstat()` + 2초 안전 컷오프 기반 `stat` 캐시로 정적 PNG 재읽기·SHA-256·base64 인코딩을 생략하고, `render_app()`은 이스케이프된 React 번들·`panel_i18n.js`·`display_name()`·홈 모델 직렬화를 안전하게 캐시하며, `read_panel_artifact()`와 `read_limits()`에도 2초 컷오프 기반 `stat` 캐시를 추가했습니다. 동일 기기 기준 등록 홈 `render_app()` 50회(UI SHA-256 `36c5d7f0e456` 일치)가 0.5702초(중앙값 0.5747초)에서 0.1452초(중앙값 0.1499초)로(3.83배~3.93배), `test_figma_workspace.py`가 4.296초(중앙값 4.333초)에서 3.024초(중앙값 3.065초)로(1.41배), `finalize_*.py`(76개)가 14.859초(중앙값 15.294초)에서 13.239초(중앙값 13.284초)로(1.15배) 단축되었으며 홈 모델 변경 시 인라인 캐시 비사용 회귀 테스트를 추가했습니다.
- 직접 패치했다면 확인할 점: 없음

## 1.16.10 · 2026-12-18

테스트 샤딩 선택(`tools/test_shards.py`), 시작 점검 패키지 바이트 해싱·권한 확인(`tools/plugin_startup.py`), 릴리스 가드 불변조건 테스트(`tests/test_invariants_release_guard.py`)의 핫 패스에서 이차(`O(N×total)`) 샤드 배분 루프, `.git` 전체 순회·중복 해싱, 반복 Git 템플릿 초기화를 제거해 실행 속도와 CI 샤드 균형을 개선했습니다. 검증 규칙, 출력 바이트, 설정 형식, 외부 CLI 계약은 그대로 유지됩니다.

- 영향 영역: 시작 점검 · 도구 · CI · 테스트
- 변경:
  - 테스트 샤딩(`tools/test_shards.py`, `tests/test_test_shards.py`): `select_shard_files()`의 `min(range(total), key=...)` 이차 루프와 매 호출 `HEAVY_TEST_FILES` 딕셔너리 재생성을 단일 패스 + 모듈 수준 순위 캐시(`_heavy_rank()`) + `O(N + H log H)` 닫힌형 단일 버킷 슬라이스 계산으로 교체했습니다. `HEAVY_TEST_FILES` 순서를 실제 병렬 실행 시간 기준으로 정렬해 상위 4개 대형 스위트(`test_invariants_durable_state.py`·`test_invariants_release_guard.py`·`test_interactive_capture_release.py`·`test_snapshot_distribution.py`)가 CI 4개 샤드에 고르게 분산되도록 조정했습니다. 동일 기기 `select_shard_files()` 1,640회(출력 해시 `0fa05ed229ea` 일치)가 108.13ms(중앙값 108.21ms)에서 6.76ms(중앙값 6.80ms)로(15.9배~16.0배) 단축되었으며, 기존 스네이크·최소 길이 버킷 기준 구현과의 완전 일치 회귀 테스트를 추가했습니다.
  - 시작 점검(`tools/plugin_startup.py`, `tests/test_plugin_startup.py`): `source_bytes()`를 `sorted(root.rglob('*'))`에서 `.git`을 진입 전에 건너뛰고 `O_NOFOLLOW`·단일 `os.fstat()`·`hashlib.file_digest()`로 해싱하는 재귀 `os.scandir()`로 전환했으며, `candidate()`에서 `release_provenance` 비활성·동일 버전 경로의 중복 `source_bytes(release)` 호출을 제거했습니다. `authority()`·`package_identity()`·`require()` 정규식을 모듈 수준에서 사전 컴파일하고 `canonical_source()`의 정본 조직 식별자를 캐시(`_canonical_organization()`)했습니다. 동일 기기 전체 저장소 클론(1,852개 파일, 출력 해시 `700ec9a62f49` 일치) 기준 `source_bytes()`가 392.23ms(중앙값 463.71ms)에서 96.36ms(중앙값 96.51ms)로(4.07배~4.80배) 단축되었으며, `.git` 제외·심볼릭 링크 차단(`unsafe-source`)·크기 초과 거부를 검증하는 회귀 테스트를 추가했습니다.
  - 릴리스 가드 불변조건 테스트(`tests/test_invariants_release_guard.py`): `GuardRepo` 기본 허용표 경로에 `atexit` 정리가 붙은 불변 클래스 기준 저장소 템플릿(`_ensure_template()`)을 도입해 중복 `git init`/`add`/`commit` 44회를 제거하고, `partition_violations()`의 정렬·인덱스 매핑을 루프 밖으로 끌어올렸습니다(검증 대상·단언 조건 변경 없음). 동일 기기 3회 단독 실행 기준 `test_invariants_release_guard.py`가 21.527초(중앙값 24.635초)에서 12.319초(중앙값 12.508초)로(1.75배~1.97배) 단축되었습니다.
- 직접 패치했다면 확인할 점: 없음

## 1.16.9 · 2026-12-18

토큰 코드 범위 분석(`tools/token_code_scope.py`), 변경 적용 오케스트레이터(`tools/apply_figma_change.py`), 내구성 동기화 세션(`tools/figma_sync_session.py`)의 중복 경로 검증·이중 CSS 파싱·중복 JSON 파싱/컴파일을 제거하고, 내구성 불변조건 테스트(`tests/test_invariants_durable_state.py`)의 트리 스냅샷 헬퍼를 `os.scandir`로 전환해 실행 속도를 높였습니다. 검증 규칙, 출력 바이트, 설정 형식, 외부 CLI 계약은 그대로 유지됩니다.

- 영향 영역: 도구 · 테스트
- 변경:
  - 토큰 코드 범위 분석(`tools/token_code_scope.py`, `tests/test_token_code_scope.py`): 정규식(`MASK_PATTERN`·`SIMPLE_CLASS`·`HTML_STYLE`·`JS_CLASS`·`JS_STYLE`·`SHA256_RE`)을 모듈 수준에서 사전 컴파일하고 `mask_comments_and_strings()`의 문자별 파이썬 루프를 줄 단위 문자열 연산으로 교체했습니다. `analyze()` 내에서 고유 상대 경로별 `within()` 검증과 파일 `stat`을 1회만 수행하도록 캐시하고, CSS 파일을 한 번만 읽고 마스킹하며 오버라이드 후보를 수집하도록 통합했으며, `relevant_by_class`·`impl_by_to`·`state_screens_by_to` 인덱스로 `O(F×R×E²)` 스캔을 제거하고 동일 디자인(`before == after`)에서 중복 `compile_design()`·CSS 렌더링을 생략했습니다. 동일 기기 `analyze()` 100회(변경 50 + 무변경 50, 출력 SHA-256 일치)가 0.813초에서 0.423초(중앙값 0.425초)로(1.91배), `TokenCodeScopeInvariants`가 1.924초에서 1.333초로(1.44배) 단축되었으며 다중 줄 주석 마스킹·오버라이드 순서·동일 디자인 빠른 경로 회귀 테스트를 추가했습니다.
  - 변경 적용 및 동기화 세션(`tools/apply_figma_change.py`, `tools/figma_sync_session.py`, `tests/test_figma_sync_session.py`): `apply_figma_change.run()`이 초기 입력 핀에서 읽은 `design.json`을 재사용하고 무변경 시 `directory/design.json` 재파싱을 생략하며 사후 입력 핀·`impact.json` 검증을 바이트 SHA-256 비교(`_file_sha`)로 줄였습니다. `SyncSession`은 `_identity_loaded()`로 `resolved`·`graph.json` 파싱 결과를 `_validate()`와 공유해 중복 `compile_design()`·`snapshot.json`·`impact.json` 재읽기를 제거하고, 이미 직렬화한 `readback` 문자열을 `snapshot.json` 쓰기에 재사용했습니다. 동일 기기 `SyncSession` 31회 호출(상태 해시 일치)이 0.474초에서 0.348초로(1.36배), `test_figma_sync_session.py`가 1.334초에서 1.031초로(1.29배) 단축되었으며 동일 세션 재사용 및 중간 `graph.json` 변경 거부 회귀 테스트를 추가했습니다.
  - 내구성 불변조건 테스트(`tests/test_invariants_durable_state.py`): `tree()` 스냅샷 헬퍼를 `Path.rglob('*')`에서 `os.scandir()` 재귀 순회(제외 경로 조기 건너뛰기)로 교체했습니다(검증 대상·단언 조건 변경 없음). `SyncSessionInvariants`가 4.968초에서 3.849초로(1.29배), `WorkspaceRegistryInvariants`가 1.955초에서 1.599초로(1.22배), `test_invariants_durable_state.py` 전체가 14.411초에서 11.829초로(1.22배) 단축되었습니다.
- 직접 패치했다면 확인할 점: 없음

## 1.16.8 · 2026-12-18

정본 디자인 시스템 해석(`tools/graph_design_system.py`)과 그래프-네이티브 토큰 동기화(`tools/graph_sync.py`)의 핫 패스에서 불필요한 `copy.deepcopy`·집합 할당·이차(`O(C²)`) 스캔·중복 디스크 재로드를 제거해 실행 속도를 높였습니다. 검증 규칙, 출력 바이트, 설정 형식, 외부 CLI 계약은 그대로 유지됩니다.

- 영향 영역: 도구 · 테스트
- 변경:
  - 정본 디자인 시스템(`tools/graph_design_system.py`, `tests/test_graph_design_system.py`): 스칼라·단일 깊이 `COLOR` 값에 `_copy_token_value()`를 적용하고 빈 `design_foundations`의 불필요한 `copy.deepcopy`를 건너뛰며, `_number()` 빠른 경로(`sys.float_info.max_exp`), 집합·제너레이터 할당 없는 `_is_valid_color()`/`_validate_value()`/`same_value()`, 사전 컴파일 정규식과 CSS 속성명 캐시(`_CSS_PROPERTY_NAMES`)를 도입했습니다. `update_graph_values()`가 `web_module` 없이 호출될 때 방금 해석한 결과의 `graphSha256`만 갱신해 반환하도록 해 디스크 재읽기·재파싱·재해석을 제거했고, `update_graph_values` 반환값 일치 및 색상·숫자·문자열 경계 회귀 테스트를 추가했습니다.
  - 그래프-네이티브 동기화(`tools/graph_sync.py`): `verify_readback()`의 `main_keys` 집합화·바인딩 사전 할당 제거·단일 소비자 정렬 생략, `plan_scope()`의 `_NativeNodes.by_id` 및 `pages_set` 재사용, `reject_shared_consumers()`의 `root_of()` 메모이제이션, `build_adoption_plan()`·`component_node_edits()`의 `O(C²)` 컴포넌트 선형 검색(`next(...)`)을 `O(1)` 인덱스 조회로 교체, `selection_manifest()`의 컴포넌트·필드 JSON 직렬화 캐시, `import_values()` 중복 `load_graph()` 제거, `pair` 명령의 인메모리 웹 모듈 비교를 적용했습니다. 동일 기기 기준 `benchmark_graph_sync.py 2048`(5단계 SHA-256 바이트 일치) 합계가 307.11ms(중앙값 310.37ms)에서 284.56ms(중앙값 291.86ms)로(`plan` 94.24ms→81.29ms · `verify` 27.10ms→23.85ms), `build_adoption_plan(256)`가 13.53ms에서 9.23ms로(1.47배), `component_node_edits(256)`가 5.64ms에서 3.24ms로(1.74배), `test_invariants_graph_core.py`가 6.559초에서 6.064초로 단축되었습니다.
- 직접 패치했다면 확인할 점: 없음

## 1.16.7 · 2026-12-18

오프라인 토큰 동기화(`tools/sync_figma_tokens.py`), 디자인 의존성 그래프(`tools/design_graph.py`), 휴대용 그래프 검증(`skills/figma-flow/scripts/graph.py`)의 중복 컴파일·중복 파일 읽기·이차(`O(E²)`) 순회를 제거해 실행 속도를 높였습니다. (`v1.16.6` 태그는 `plugin.json` 버전이 `1.16.5`로 남아 GitHub Release를 발행하지 않았으며, [원본 저장소 운영 헌법](GOVERNANCE.md)의 이력 보존 원칙에 따라 태그를 옮기지 않고 `1.16.7`로 정식 발행합니다.) 검증 규칙, 출력 형식, 설정 형식, 외부 CLI 계약은 그대로 유지됩니다.

- 영향 영역: 스킬 · 도구 · 테스트
- 변경:
  - 휴대용 그래프 검증(`skills/figma-flow/scripts/graph.py`, `tests/test_graph.py`): `_has_unpaired_surrogate()`에 `str.isascii()`와 컴파일된 정규식(`_SURROGATE_RE`) 빠른 경로를 추가해 서로게이트가 없는 일반 문자열에서 문자별 `ord()` 루프를 건너뛰도록 개선했습니다(서로게이트가 포함된 문자열은 기존 페어 검사 규칙 그대로 유지). 동일 기기 기준 `validate_graph(specs/codex-relay/graph.json)` 500회 실행이 0.422초에서 0.105초로(4.02배) 단축되었으며, ASCII·한글·이모지·정상 서로게이트 쌍·단독/역순 서로게이트 회귀 테스트를 추가했습니다.
  - 디자인 의존성 그래프(`tools/design_graph.py`, `tests/test_design_graph.py`): `_read_json_and_sha()`로 JSON 디코딩과 SHA-256 계산을 파일당 1회 읽기로 통합하고, `augment()`·`_build()`·`audit()`가 이미 컴파일된 디자인(`compiled`)과 검증된 입력 해시(`graph_sha`, `design_sha`)를 재사용할 수 있도록 선택 키워드 인자를 추가했습니다(직접 호출 시 디스크 변경 검증 유지). `_build()`의 간선 중복 검사를 집합(`seen_depends_on`) 기반 `O(1)`로, `audit()`의 `duplicate_design_edges` 계산을 단일 패스 `O(E)`로 바꾸고 경로 접두사(`prefix`)와 노드 ID 재계산을 줄였습니다. 디스크 드리프트 거부·중복 간선 탐지·단일 컴파일 회귀 테스트를 추가했습니다.
  - 오프라인 토큰 동기화(`tools/sync_figma_tokens.py`, `tests/test_sync_figma_tokens.py`): `sync_tokens()`가 변경 없는 동기화에서 `copy.deepcopy(design)`과 `compile_design(revised)`를 생략하고 `impact_report()`·`design_graph.augment()`에 컴파일 결과와 입력 해시를 전달하며, `check_prior()`가 해시 검증 시 읽은 바이트에서 `design.json`·`resolved.json`을 바로 파싱하고 동일 디자인 핑거프린트에서 중복 컴파일을 건너뛰도록 개선했습니다. 동일 기기 150회(`변경 50 + 무변경 50 + 체인 50`) 기준 `compile_design()` 호출이 650회에서 198회로(3.28배 감소), 파일 열기가 3,150회에서 2,450회로(700회 감소), 실행 시간이 0.400초에서 0.322초로(1.24배) 줄었고, `SyncFigmaTokensInvariants`가 5.795초(중앙값 5.851초)에서 5.308초(중앙값 5.523초)로 단축되었습니다. 무변경·변경·체인 경로의 컴파일 횟수 회귀 테스트를 추가했습니다.
- 직접 패치했다면 확인할 점: 없음

## 1.16.5 · 2026-12-18

포크 계보·키 없는 스냅샷 검증(`tools/fork_release_policy.py`)의 검증기 모듈 재로딩과 불필요한 임시 저장소 초기화를 줄이고, 스냅샷·분리 카탈로그·포크 계보 테스트 스위트의 픽스처 재사용과 경량 CLI 전송 래퍼를 적용해 실행 속도를 높였습니다. 검증 규칙, 설정 형식, 외부 CLI 계약은 그대로 유지됩니다.

- 영향 영역: 도구 · CI · 테스트
- 변경:
  - 포크·스냅샷 계보 검증(`tools/fork_release_policy.py`, `tests/test_fork_release_policy.py`): `snapshot_verifier()`에 파일 `stat`(경로·`mtime_ns`·크기) 기반 모듈 캐시를 추가해 같은 프로세스 내 반복 검증 시 `snapshot_provenance.py`를 매번 다시 읽고 실행하지 않도록 개선했으며(파일 누락·비정규 파일 시 캐시 무효화 및 `snapshot-verifier-unavailable` 차단 유지), `archived_snapshot()`이 `git init --bare` 전에 `canonical_tag()`를 먼저 확인해 버전 불일치 시 즉시 종료하도록 순서를 조정했습니다. 캐시 재사용과 누락 헬퍼 거부 회귀 테스트를 추가했습니다.
  - 스냅샷·분리 카탈로그·포크 계보 테스트(`tests/test_snapshot_distribution.py`, `tests/test_split_marketplace.py`, `tests/test_fork_release_policy.py`, `tests/test_fork_archive_admission.py`): 테스트마다 동일한 기준 Git 저장소·ZIP·승인 태그를 반복 생성하던 `setUp()`을 `atexit` 정리가 붙은 불변 클래스 템플릿 복사(`_ensure_templates`/`_ensure_template`, `load_approved_candidate()`)로 전환하고, `test_snapshot_distribution.py`의 CLI 서브프로세스 래퍼가 테스트 모듈 전체 대신 자립형 경량 `urllib.request.urlopen` 스텁만 로드하도록 바꿨습니다. 동일 기기 단독 실행 기준 4개 스위트 합계가 46.38초에서 32.21초~33.44초로(1.39배~1.44배, `test_snapshot_distribution` 21.77초→15.43초~16.35초 · `test_split_marketplace` 11.10초→7.33초~7.73초 · `test_fork_release_policy` 7.08초→5.59초~5.90초 · `test_fork_archive_admission` 6.43초→3.86초) 단축되었고, `test_shards.py --workers auto` 전체(2,257개)가 69.48초에서 67.14초로 줄었습니다.
- 직접 패치했다면 확인할 점: 없음

## 1.16.4 · 2026-12-18

`tests/test_chromium_pipe_startup.cjs` 가짜 브라우저 하니스의 파이프 종료 교착과 macOS 최초 실행 지연 플레이크를 해결해 `test-other-suites` 실행 속도와 안정성을 높였습니다. 제품 코드, 설정 형식, 외부 CLI 계약은 그대로 유지됩니다.

- 영향 영역: CI · 테스트
- 변경:
  - Chromium 파이프 시작 테스트(`tests/test_chromium_pipe_startup.cjs`): 가짜 브라우저의 파이프 FD 3/4 입출력을 블로킹 `fs.createReadStream`/`fs.createWriteStream`에서 논블로킹 `net.Socket`으로 전환해 `Browser.close` 시 `process.exit(0)`가 부모의 2초 `SIGTERM` 타임아웃에 걸리지 않고 정상 종료되도록 고쳤습니다. 또한 테스트마다 새 셸 래퍼를 만들지 않고 `before()`에서 단일 래퍼를 1회 예열·재사용(`FAKE_CHROME_CONFIG`로 테스트별 격리 유지)해 macOS `syspolicyd` 최초 `execve` 지연이 1차 시도 타임아웃을 일으키는 플레이크를 제거했습니다. 기존 타임아웃·검증 조건은 그대로 유지되며, 동일 기기 기준 `test_chromium_pipe_startup.cjs`가 19.69초(간헐 실패 20.78초)에서 9.00초~9.08초로(2.19배), `test-other-suites` 전체(605개)가 20.09초에서 13.97초로(1.44배) 단축되었습니다.
- 직접 패치했다면 확인할 점: 없음

## 1.16.3 · 2026-12-18

공개 전 유출 검사(`tools/publish_guard.py`)의 커밋 범위·푸시 검사와 트리 스캔 속도를 높였습니다. 검사 규칙, 탐지 출력, 설정 형식, 외부 CLI 계약은 그대로 유지됩니다.

- 영향 영역: 도구 · CI · 테스트
- 변경:
  - 공개 전 유출 검사(`tools/publish_guard.py`, `tests/test_publish_guard.py`): `commits`·`push` 명령에서 커밋마다 반복 실행하던 `git show`/`git diff-tree`/`git cat-file` 호출(커밋당 5회)을 `load_commit_info()`(`git log --no-walk=unsorted --stdin -z` 1회)와 `commits_files()`(`git diff-tree --stdin` 1회 + 고유 블롭 중복 제거 `git cat-file --batch` 1회)로 통합하고, `scan()`의 리터럴 사전 검사를 단일 컴파일 바이트 정규식(`_mark_regex`)으로 줄였습니다. 동일 기기 기준 `publish_guard.py commits HEAD`(68커밋)가 8.519초(중앙값 12.135초)에서 1.282초(중앙값 1.286초)로(6.65배~9.44배), `publish_guard.py tree`가 0.979초에서 0.827초로(1.18배) 단축되었고 출력은 바이트 단위로 동일합니다. 빈 커밋·빈 커밋 메시지·병합 커밋·이름 변경·커밋 메타데이터 유출에 대한 일괄 스캔 회귀 테스트를 추가했습니다.
- 직접 패치했다면 확인할 점: `tools/publish_guard.py`의 내부 헬퍼 `commit_files()`·`commit_metadata()`를 일괄 헬퍼 `commits_files()`·`load_commit_info()`로 교체했습니다. 외부 CLI 명령(`tree`, `push`, `commits`, `accounts`), 설정 파일 형식, 유출 검사 규칙은 변경되지 않았습니다.

## 1.16.2 · 2026-12-18

테스트 샤딩·병렬 워커 스케줄링과 범용 네이티브 앱 검수(`native-app-verify`)의 실행 속도를 높이고, Xcode 첨부 파일 매칭과 CI 회귀를 고쳤으며, 동봉 스킬 지침을 간결하게 정리했습니다. 기존 제품 기능, 설정 형식, 외부 CLI 계약은 그대로 유지됩니다.

- 영향 영역: 도구 · 스킬 · 문서 · CI · 테스트
- 변경:
  - 테스트 샤딩·병렬 실행(`tools/test_shards.py`, `tests/test_test_shards.py`): `HEAVY_TEST_FILES`를 실측 실행 시간 순으로 갱신하고 신규 대형 불변조건·검증 테스트 8개(`test_invariants_durable_state.py`, `test_invariants_release_guard.py`, `test_invariants_planners.py`, `test_invariants_graph_core.py`, `test_affected_tests.py`, `test_alignment_audit.py`, `test_design_review.py`, `test_figma_live_preview.py`)를 포함했습니다. `select_shard_files()`가 대형 파일을 스네이크 순으로 샤드 간 균등 배분해(입력 순서·파일 수 편차 ≤1 유지) CI 4샤드 쏠림을 없애고, `plan_worker_batches()`가 일반 테스트를 접두사 뭉침 없이 스트라이드 인터리빙(`batch_size=5`)으로 배분해 동일 기기 `--workers auto` 전체 스위트 실행 시간을 140.72초에서 72.28초로(1.95배) 단축했습니다. `test_test_shards.py`의 하위 패키지 발견 테스트에는 `sys.path`·`sys.modules` 원복을 추가했습니다.
  - 범용 네이티브 앱 검수 성능 및 수정(`tools/native_app_tree.py`, `tools/native_app_verify.py`, `tools/platform_setup.py`, `tools/graph_sync.py`, `tests/test_native_app_verify.py`, `tests/test_platform_setup.py`, `tests/test_interactive_capture_release.py`): 뷰 트리 분석 병목을 줄이고 보고서 쓰기를 지연하며, 플랫폼 프로브·캡처 병렬화와 빌드 캐시를 적용했습니다. Xcode `xcresult` 첨부 이름 정규식(`IOS_XCRESULT_RE`)의 경계 매칭을 보강하고 `graph_sync.normalize()`의 누락된 `variables` 키 처리와 CI 회귀를 수정했습니다.
  - 스킬·에이전트 지침(`AGENTS.md`, `skills/figma-flow/SKILL.md`, `skills/figma-plugin-setup/SKILL.md`, `skills/graph-ssot/SKILL.md`): 중복 서술을 줄이고 핵심 규칙 중심으로 지침을 간결하게 정리했습니다.
- 직접 패치했다면 확인할 점: `tools/test_shards.py`, `tools/native_app_tree.py`, `tools/native_app_verify.py`, `tools/platform_setup.py`, `tools/graph_sync.py` 또는 `skills/*/SKILL.md`를 직접 수정했다면 충돌을 확인하세요. 설정 파일 형식과 외부 CLI 계약 호환성은 유지됩니다.

## 1.16.1 · 2026-12-17

불변조건 검사에서 발견한 반례 46건(`@unittest.expectedFailure` 전체)을 제품 코드와 테스트 실행기에서 해결해 모두 상시 통과 회귀 테스트로 전환했습니다.

- 영향 영역: 디자인 그래프 · 계획 검증 · 영속 상태 · 시작 점검 · 유출 검사 · 릴리스 패키징 · CI
- 변경:
  - 디자인 그래프(`tools/graph_design_system.py`, `tools/graph_sync.py`): 반복문 기반 별칭 해소로 깊은 체인·순환의 `RecursionError`를 없애고, `status --readback`과 `update_graph_values`가 `same_value`(float32·COLOR 알파 생략) 기준으로 비교하도록 통일했습니다. `fontFamily`의 짝이 맞지 않는 `(`/`)`/`[`/`]` 거부, `WEB` 모듈 내 `__proto__` 키의 `JSON.parse(...)` 안전 출력, UTF-16 단위 길이 일치(`_utf16_len`), 초대형 정수(`OverflowError`) 및 손상된 readback(`boundVariables: null` 등)의 `ValueError` 차단을 적용했습니다.
  - 계획 검증(`tools/sync_figma_tokens.py`, `tools/native_edit.py`, `tools/starter_cta.py`, `tools/family_provision.py`, `tools/native_value_paths.py`): `sync_tokens`에 float32 왕복 비교(`_float32`)를 추가하고, `native_edit`에서 JS 안전 정수 범위(`±(2^53 - 1)`)와 `fontFamily` 양끝 `U+FEFF`·`OverflowError`/`RecursionError` blocked 보고를 맞췄습니다. `starter_cta` 계획을 피닝된 원본으로부터 재계산 검증(`validate_provision`)하고 `provision` 상한(`2_000_000`바이트)으로 통일했으며, `native_value_paths`의 크기 제한을 정수에도 동일 적용했습니다.
  - 영속 상태(`tools/private_io.py`, `tools/conditional_publish.py`, `tools/change_journal.py`, `tools/figma_sync_session.py`, `tools/workspace_registry.py`, `tools/snapshot_provenance.py`, `tools/asset_exchange_io.py`): `atomic_write_dir_fd(..., exclusive=True)`가 임시 파일 스테이징 후 `os.link`로 승격하도록 고쳐 쓰기 실패 시 빈/잘린 최종 파일을 남기지 않으며, `conditional_publish.publish`가 `RENAME_SWAP` 사후 검증을 스테이징 정리 직후로 옮겨 macOS APFS 네임캐시 레이스를 해소했습니다. `change_journal`이 디스크 무변경 원칙을 지키면서 메모리 내 최근 활동 시각으로 유휴 하트비트 스트림/소스 축출을 방지하고, `SyncSession._recover`가 파일 교체 사이 크래시 후 검증된 롤포워드를 지원하며, `discover_workspaces`는 심볼릭 링크로 통합된 동일 실제 디렉터리를 중복 제거하고, `snapshot_provenance`는 빈 패키지 하위 디렉터리를 거부하고, `jpeg_size`는 중복 `SOF`·초과 `DHT`/`DQT` 테이블을 차단합니다.
  - 시작·유출·배포·샤드(`tools/fork_release_policy.py`, `tools/plugin_startup.py`, `tools/publish_guard.py`, `tools/test_shards.py`, `tools/release_archive.py`, `tools/delivery_config.py`): 태그 파서가 `git` 출력 끝 `\r\n`만 제거(`.rstrip('\r\n')`)하고 ASCII 숫자·`\t`·`\n` 분리만 허용하며, `plugin_startup`은 상위 새 릴리스 태그 확인 뒤 fetch 실패, 잘못된 `--authority`, 원본 조회 불가 스냅샷 마커의 바이트 불일치를 모두 차단하고 로컬 클론 자체 변경은 `GOVERNANCE.md` 표에 따라 `ready-unverified-source`(`local-changes`)로 일관 처리합니다. `publish_guard`는 초반 NUL 건너뛰기 제거·OpenPGP 블록·JSON 이스케이프 Windows 경로·비ASCII 홈 폴더명·`-` 끝 Google 키·파일명 토큰·허용 줄 1회성 소진·커밋 메시지·타입 변경(`T`)·서브모듈(`160000`) 건너뛰기를 지원하고, `test_shards`는 점 표기 모듈명으로 파일을 직접 로드해 하위 패키지 중복 로드를 막으며, `release_archive`는 Git 트리의 raw 블롭으로 직접 ZIP을 생성해 `autocrlf`·로컬 attributes 영향을 없애고 안정 3자리 버전만 허용하며, `delivery_config`는 렌더링된 워크플로의 모든 `uses:` 40자 SHA 피닝을 검증합니다.
  - CI 커버리지(`tests/test_panel_view_registry.py`, `tests/finalize_selective_sync.py`, `tests/test_asset_exchange.py`, `tests/test_relay_publication.py`, `tests/test_invariants_ci_coverage.py`): 누락되어 있던 `test_panel_view_registry.mjs`, `finalize_selective_sync.py`, `asset_exchange_subset_oracle.py`, `relay_result_detail_oracle.mjs`를 CI 수집 스위트에 연결했습니다.
- 직접 패치했다면 확인할 점: `tools/graph_design_system.py`, `tools/graph_sync.py`, `tools/native_edit.py`, `tools/starter_cta.py`, `tools/conditional_publish.py`, `tools/plugin_startup.py`, `tools/publish_guard.py`, `tools/release_archive.py`를 직접 수정했다면 충돌을 확인하세요. 설정 파일 형식과 외부 CLI 계약 호환성은 유지됩니다.

## 1.16.0 · 2026-12-17

전용 iOS Simulator·Android Emulator에서 임의의 사용자 네이티브 앱을 실행·캡처·검증하는 범용 네이티브 앱 검수 도구를 추가하고, macOS CI 캐러셀 픽스처 자동재생 간격을 안정값(`2600ms`)으로 복구했습니다. 기존 예약 샘플 검수와 CLI·설정 계약은 그대로 유지됩니다.

- 영향 영역: 도구 · 스키마 · 기능 라우팅 · 정본 사양 · 문서 · 테스트
- 변경:
  - 범용 네이티브 앱 검수(`tools/native_app_tree.py`, `tools/native_app_verify.py`, `library/schema-ids.json`, `tools/figma_feature.py`, `specs/native-app-verify/`, `specs/graph-roots.json`, `specs/README.md`, `docs/guide.md`, `tests/test_native_app_verify.py`): Computer Use·호스트 hook 없이 `xcrun simctl`·`xcodebuild`·`xcresulttool` 및 `adb`·`uiautomator`·`screencap`으로 임의의 iOS `.app`/`bundle_id`·Android `.apk`/`package`+`activity`를 2단계 승인 해시(`--approve`) 기반으로 실행·캡처·재검증(`verify`)·CSP HTML 보고(`report`)하는 `init`/`run`/`verify`/`report` CLI와 공통 뷰 트리 판정기(`expect_text`, `expect_id`, `forbid_text`, `offscreen`, `zero-area`, `clipped`, `overlap`, iOS direct 모드의 `tree_status: "unobserved"` 명시 처리)를 추가했습니다.
  - CI 안정화(`tests/test_interactive_capture_release.py`): macOS CI 러너에서 캐러셀 기록 도중 자동재생 타이머가 먼저 만료되던 회귀를 막기 위해 픽스처 간격을 `1600ms`에서 `2600ms`로 복구했습니다.
- 직접 패치했다면 확인할 점: `library/schema-ids.json`, `tools/figma_feature.py`, `specs/graph-roots.json`, `specs/README.md`, `docs/guide.md`를 직접 수정했다면 충돌을 확인하세요. 기존 `tools/platform_verify.py` 샘플 검수, 설정 형식, CLI 계약 변경은 없습니다.

## 1.15.1 · 2026-12-17

유지보수성과 로컬·CI 테스트 실행 속도를 높이기 위해 워크스페이스 생성·스펙 계산·폰트 레이아웃·포크 릴리스 검증·AST 스캔의 중복 연산과 서브프로세스 대기를 줄이고, `test_shards` 병렬 워커 실행을 CI까지 확장했습니다. 제품 기능과 CLI·설정 계약은 그대로입니다.

- 영향 영역: 도구 · 시작·배포 검증 · 예제 앱 · CI · 테스트
- 변경:
  - 워크스페이스(`tools/figma_workspace.py`): `trusted_sources()`에 2초 racy 가드를 포함한 프로세스 내 stat 서명 캐시를 추가하고, `generate()`가 `ROOT == _INSTALL_ROOT`인 `discover`·`sync` 작업에서 `graph_sync.discovery_bundle`·`graph_sync.export_bundle`을 인프로세스로 직접 호출합니다(임시 `ROOT` 재정의 시 기존 서브프로세스 폴백 유지).
  - 스펙·예제 앱 생성(`tools/specification_contract.py`, `apps/little-hands/design/source.py`): `derive_specifications()`가 호출당 1회만 그래프 엣지를 인덱싱하고 화면별 trace를 재사용하며(`deepcopy` 격리 유지), `source.py`가 네이티브 폰트 보정 JSON을 호출당 1회 해시 인덱싱하고 컨테이너 자손을 `O(1)` 딕셔너리로 조회합니다.
  - 릴리스·보안 검증(`tools/fork_release_policy.py`, `tools/release_archive.py`, `tools/ssot_scan.py`, `tools/maintenance.py`): `manifest_version()`의 두 매니페스트 읽기를 `git cat-file --batch`(`read_git_blobs`) 1회로 통합하고, `approval_evidence()`가 `git ls-tree -l`로 모드·해시·크기를 한 번에 검사하며, `release_archive.run()`과 `verify_checkout()` 사이의 중복 커밋·매니페스트·마커 `git` 조회를 제거했습니다. `maintenance.py check`는 `ssot_scan.check()`가 파싱한 Python AST를 `graph_decode_findings()`와 공유해 중복 `ast.parse()` 호출을 줄였습니다(`189회 → 172회`). `tools/promote_idea.py`의 `check_project` 실행에는 `-B`를 추가했습니다.
  - 병렬 테스트·검증 속도(`tools/test_shards.py`, `.github/workflows/test.yml`, `library/delivery/test.yml.in`, `AGENTS.md`, `tests/`): `test_shards.py`에 격리 워커 병렬 실행(`--workers N|auto`)을 추가해 CI 4개 샤드(`--workers auto`)에 적용했고(`--shard` 기본 직렬 동작 유지), 브라우저 interaction/rail-memory/presentation-oracle 테스트의 독립 Chromium 병렬화, 단기 테스트 HTTP 서버(22개 파일) `serve_forever(poll_interval=0.01)` 적용, `test_publish_guard.py` `setUpClass` 템플릿 복제, `test_interactive_capture_release.py` 캐러셀 간격(`1600ms`)·`test_promote_idea.py` `-B` 적용으로 전체 Python 스위트 실행 시간을 크게 단축했습니다.
- 직접 패치했다면 확인할 점: `tools/figma_workspace.py`, `tools/specification_contract.py`, `tools/fork_release_policy.py`, `tools/release_archive.py`, `tools/ssot_scan.py`, `tools/maintenance.py`, `tools/test_shards.py`, `tools/promote_idea.py`, `apps/little-hands/design/source.py`를 직접 수정했다면 충돌을 확인하세요. 설정 형식과 CLI 계약 변경은 없습니다.

## 1.15.0 · 2026-12-17

사용자 명령의 시작 시간과 반복 검사(SSOT 검사, 유출 검사, Design 동기화 변경 목록, 패널 빌드)의 실행 시간을 줄이고, 참조되지 않는 코드와 중복 헬퍼를 정리했으며, 과거 버그 회귀 검사와 숨은 불변조건 검사를 추가했습니다. 제품 기능과 CLI 계약, 검사 범위는 그대로입니다.

- 영향 영역: 시작 점검 · 플러그인 본체 · 도구 · 라이브러리 · 패널 개발 · 검사
- 변경:
  - 명령 시작(`tools/figma_control.py`, `tools/figma_workspace.py`, `tools/local_endpoint.py`, `tools/plugin_startup.py`, `tools/graph_sync.py`, `tools/plugin_panel.py`): `metrics`, `plugin_panel`, `http.client`, `http.server`, `plugin_startup`, `workspace_recipes`, `panel_artifacts`, `specification_contract`를 실제로 쓰는 경로에서만 불러오고, `figma_control`의 `LOADED_IMPLEMENTATION`·`LOADED_NATIVE_IMPLEMENTATION`·`Handler`·`ThreadingHTTPServer`를 첫 접근 시 계산하도록 지연했습니다(`serve()` 진입 시에는 이전처럼 즉시 고정). `figma_workspace.trusted_sources()`는 `os.scandir`로 디렉터리를 순회해 파일별 추가 `stat`을 줄였고, `plugin_panel.load_view_registry()`는 뷰 표식이 없는 파일의 UTF-8 디코딩을 건너뜁니다. 같은 기기 새 프로세스 기준(`-B`, 5회 최소값) `figma_control.py setup-status`가 178.3ms에서 83.0ms로(2.15배), `figma_workspace.py --help`가 116.0ms에서 57.4ms로(2.02배), `plugin_startup.py check`가 141.9ms에서 84.2ms로(1.69배), `graph_sync.py --help`가 81.1ms에서 56.2ms로(1.44배) 줄었습니다.
  - SSOT 검사(`tools/ssot_scan.py`): Python 검사에 필요한 AST 노드만 수집하는 `_survey_scan`과 JS/JSX 마스터 정규식 토크나이저를 적용하고, `scoped_files`가 경로 패턴을 먼저 걸러 불필요한 `stat` 호출을 줄였습니다. `ssot_scan.py check`가 1021.4ms에서 736.2ms로(1.39배), `maintenance.py check`가 1137.6ms에서 892.7ms로(1.27배) 줄었으며 전체 저장소 탐지 결과와 JS 토큰이 이전과 같습니다.
  - 유출 검사(`tools/publish_guard.py`): `tree` 명령의 중복 `git rev-parse` 호출을 없애고, `scan`에서 ASCII 비공개 용어 사전 검사를 `bytes.lower()`로 수행하며 제너레이터 할당을 제거했습니다. `publish_guard.py tree`가 805.6ms에서 717.3ms로(1.12배) 줄었고 결과는 같습니다.
  - Design 동기화 변경 목록(`tools/graph_sync.py`의 `selection_manifest`): 문자열 식별자 해시 입력을 직접 구성하고 컴포넌트 대상 목록을 재사용해 1,024개 컴포넌트 기준 변경 목록 단계가 30.4ms에서 20.4ms로(1.50배) 줄었습니다(`tests/benchmark_graph_sync.py`의 단계별 SHA-256 동일).
  - 패널 빌드(`panel-ui/build.mjs`): 독립적인 JSON 읽기, JS/CSS esbuild 번들, 라이선스 파일 읽기를 병렬화해 232.4ms에서 216.6ms로(1.07배) 줄었으며 생성 파일 바이트는 같습니다.
  - 미사용 import 및 지역 바인딩 정리: `tools/` 20개 모듈과 테스트 보조 파일 3곳(`tests/required_startup_oracle.py`, `tests/web_carousel_clipping_gate.py`, `tests/web_fidelity_gate.mjs`)에서 쓰지 않는 import·지역 변수를 제거했습니다.
  - 참조되지 않는 헬퍼·상수 삭제: `tools/workspace_recipes.py`의 `menu()`, `tools/graph_impact.py`의 `read_git_blobs()`, `tools/metrics/config.py`·`tools/workspace_registry.py`의 `_atomic_write_private`, `tools/figma_api_audit.py`의 `BASELINE_COMMIT`·`BASELINE_TAG_OBJECT`, `tools/native_value_paths.py`의 `MAX_COLLECTION_ITEMS`, `figma-bridge/native_graph_review.js`의 `graphReviewSetFill`, `figma-bridge/workspace_host.js`의 `workspaceDetailConflictReasons`, `library/figma-recipes/inspection/values.js`의 `_ownedServiceVariable` 및 뒷선언에 가려 실행되지 않던 중복 `safeUnionTag`, `tools/web_design_capture.js`의 `firstLinearGradient`를 삭제했습니다. `library/figma-api/coverage-baseline.json`의 파일 해시를 함께 갱신했습니다(멤버 수 변화 없음).
  - 중복 헬퍼 통합:
    - `tools/private_io.py`에 `write_private_new`·`read_private_json`을 두고 `tools/native_api_fixture_project.py`, `tools/native_api_probe.py`, `tools/design_type_review_graph.py`, `tools/metrics/config.py`, `tools/workspace_registry.py`, `tools/local_endpoint.py`가 공통 구현을 쓰도록 합쳤습니다.
    - `tools/metrics/adapters/__init__.py`에 `post_json_sink`·`format_number`를 두고 `sink_http_json.py`, `sink_otlp_http.py`, `pull_prometheus.py`, `sink_statsd.py`의 중복 전송·숫자 포맷 코드를 통합했습니다.
    - `tools/web_design.py`가 `tools/web_design_media.py`의 `SVG_ATTRS`를 가져다 쓰도록 합치고 `web_design_media.py`의 중복 `SVG_TAGS`를 제거했습니다.
    - `tools/local_endpoint.py`에 `send_json_reply`를 두고 `tools/serve_figma_sync.py`·`tools/workspace_chat.py`의 중복 CORS·JSON 응답 헤더 코드를 통합했습니다.
  - 회귀·불변조건 검사:
    - `tests/test_command_startup.py`에 `figma_control`·`figma_workspace`의 지연 로딩과 지연 속성 해석 검사를 추가했습니다.
    - `tests/test_past_bug_regressions.py`에 원본 로컬 클론의 상태를 읽지 못할 때(`local-state-unreadable`) 자동 갱신을 건너뛰고 `--strict-source`에서 차단하는 동작(1.14.0)과, `native_value_paths.build_graph`가 고정된 API 카탈로그·감사 자료를 한 번씩만 읽는 동작(1.9.1)을 고정했습니다.
    - `tests/test_startup_decision_properties.py`, `tests/test_publish_guard_prefilter_property.py`, `tests/test_operation_lifecycle_walks.py`에 고정 시드 무작위 입력으로 시작 점검의 `--strict-source` 단조성·상태-근거 매핑·`check`/`forbidden` 무쓰기·`ensure` 멱등성, `publish_guard.scan` 사전 필터의 무필터 동치성, `figma_control` 작업 수명주기의 종료 상태 불변성·영수증 일치·파일당 동시 활성 제한 검사를 추가했습니다.
- 직접 패치했다면 확인할 점: `tools/figma_control.py`, `tools/figma_workspace.py`, `tools/local_endpoint.py`, `tools/ssot_scan.py`, `tools/publish_guard.py`, `tools/graph_sync.py`, `panel-ui/build.mjs`를 고쳤다면 충돌을 확인하세요. 아래 삭제·통합된 심볼을 직접 호출하거나 패치했다면 대응 모듈로 옮겨야 합니다.
  - 삭제된 Python 심볼: `tools/workspace_recipes.py:menu`, `tools/graph_impact.py:read_git_blobs`, `tools/figma_api_audit.py:BASELINE_COMMIT`·`BASELINE_TAG_OBJECT`, `tools/native_value_paths.py:MAX_COLLECTION_ITEMS`, `tools/design_type_review_graph.py:write_private_new`(→ `private_io.write_private_new`), `tools/web_design_media.py:SVG_TAGS`(→ `SVG_ATTRS`), `tools/metrics/config.py:_atomic_write_private`·`_read_private_json`(→ `private_io.atomic_write_json`·`private_io.read_private_json`), `tools/workspace_registry.py:_atomic_write_private`(→ `private_io.atomic_write_json`), `tools/native_api_fixture_project.py:_write_private_new`·`tools/native_api_probe.py:_write_private_new`(→ `private_io.write_private_new`), `tools/metrics/adapters/pull_prometheus.py:_format_number`·`tools/metrics/adapters/sink_statsd.py:_format_number`(→ `metrics.adapters.format_number`).
  - 삭제된 JS 심볼: `figma-bridge/native_graph_review.js:graphReviewSetFill`, `figma-bridge/workspace_host.js:workspaceDetailConflictReasons`, `library/figma-recipes/inspection/values.js:_ownedServiceVariable` 및 앞선 중복 `safeUnionTag`, `tools/web_design_capture.js:firstLinearGradient`.
  - 해시 변경: `figma-bridge/native_graph_review.js`, `figma-bridge/workspace_host.js` 수정에 따라 `library/figma-api/coverage-baseline.json`의 해시가 바뀌었습니다. 설정 형식이나 CLI 계약 변경은 없습니다.

## 1.14.0 · 2026-12-16

원본 저장소 운영 헌법을 추가하고, 시작 점검이 포크·사설 저장소의 릴리스를 원본 기준으로 차단하던 문제와 원본을 `origin`으로 둔 로컬 클론의 패치를 자동 갱신으로 덮어쓰던 문제를 고쳤습니다. Design 동기화가 소수 FLOAT 토큰을 Figma의 32비트 저장값과 다르게 보던 문제를 고치고, 변경 목록·유출 검사·SSOT 검사·방향 검토·명령 시작을 빠르게 했습니다.

- 영향 영역: 시작 점검 · 플러그인 본체 · 도구 · 문서
- 변경:
  - 시작 점검(`tools/plugin_startup.py`의 `require`·`ensure`): 포크·조직·사설 Git 저장소에서 설치한 경우 그 저장소의 최신 태그와 설치 파일만 대조합니다. 이전에는 원본에 닿을 수 있으면 그 저장소의 버전이 원본 최신 버전과 같고 원본 태그 커밋을 조상으로 가져야 해서, 자기 버전 번호를 쓰거나 원본보다 늦게 따라가는 포크가 `upstream-version-mismatch`·`upstream-ancestry-unverified`로 차단됐습니다. 원본에서 설치한 경우, 스냅샷 표식이 있는 조직 배포, `--strict-source`를 준 경우에는 이전처럼 원본 계보를 확인합니다. 확인하지 않은 경우 결과의 `codex.upstream`은 `{"status": "not-required", "authority": <설치 출처>}`입니다.
  - 시작 점검: 원본을 `origin`으로 둔 로컬 클론(`codex plugin marketplace add <클론 경로>`로 등록한 경우)에 커밋하지 않은 변경, 추적하지 않는 파일, 원본 브랜치·태그에 없는 로컬 커밋이 있으면 원본 릴리스로 자동 갱신하지 않습니다. 이전에는 `require`·`ensure`가 새 원본 릴리스로 설치를 교체해 패치가 빠졌습니다(복구 사본은 남음). 이제 `codex.status`는 `source-unverified`, `reason`은 `local-changes`, `diagnostic.kind`는 `uncommitted-or-untracked`·`local-commits`·`local-state-unreadable` 중 하나이고, `require`는 `ready-unverified-source`로 현재 설치를 그대로 씁니다. `--strict-source`에서는 덮어쓰지 않고 차단합니다. 클론이 원본 릴리스 그대로면 이전처럼 갱신합니다. ZIP·`git` 없음·오프라인 동작은 바뀌지 않았습니다.
  - 문서: [원본 저장소 운영 헌법](GOVERNANCE.md)에 다운스트림 우선, 이력 보존, 커밋 없이 판단할 수 있는 기록, 로컬 유출 검사 원칙과 원본 전용·공통 규칙 표를 적었습니다. CONSTITUTION·CONTRIBUTING·guide의 시작 점검 설명을 같은 동작으로 맞췄습니다.
  - Design 동기화(`tools/graph_sync.py`의 `same_value`, `figma-bridge/graph_token_sync.js`의 `graphSyncEqual`): 숫자를 Figma가 저장하는 32비트 정밀도로 비교합니다. 이전에는 12.1 같은 소수 FLOAT 토큰을 적용하면 Figma가 12.100000381469727로 돌려줘 `canonical root getter differs`로 실패했고, 되돌리기도 충돌로 남았습니다. Python 쪽 읽기 검증도 `native value mismatch`로 거절했고, 바뀌지 않은 토큰이 계속 변경으로 보였습니다. 1.12.0에서 프로토타입 조건(`native_edit.js`)에 적용한 비교와 같은 기준입니다. 서로 다른 32비트 값, 숫자와 참·거짓, 32비트 범위를 넘는 큰 수는 이전처럼 다르게 봅니다.
  - Design 동기화 변경 목록(`selection_manifest`): 작은 식별자의 해시 입력을 직접 만들고 표시값을 재사용해 2,048개 컴포넌트 기준 변경 목록 단계가 빨라졌습니다. 출력 바이트는 같습니다(`tests/benchmark_graph_sync.py`의 단계별 SHA-256 동일).
  - 사용되지 않던 함수 `design_directions._requests_figma`, `figma_workspace.chat_config`를 삭제했습니다.
  - 검사: `tests/test_graph_sync_invariants.py`가 무작위 디자인 시스템 200개로 계획 결정성, 미변경 읽기 왕복, 변경 목록의 루트·소비자 폐포, 해시 바이트 동일성, 32비트 왕복, 별칭 순환 거절을 확인합니다. 색상 허용 오차가 추이적이지 않다는 반례도 고정했습니다.
  - 커밋 전·푸시 전 유출 검사(`tools/publish_guard.py`의 `scan`): 각 패턴의 모든 일치에 들어 있는 글자(`TOKENS`의 세 번째 값, `HOME_MARKS`)가 없는 파일과 줄에서는 정규식을 실행하지 않습니다. 정규식과 결과 메시지는 그대로입니다. 같은 기기에서 `publish_guard.py tree`가 3.9초에서 0.67초로 줄었고, 저장소 전체(1,838개 파일)와 무작위 입력 6,000건에서 이전 구현과 결과가 같았습니다.
  - SSOT 검사(`tools/ssot_scan.py`): Python 파일마다 구문 트리를 한 번만 훑고(`_survey`), JS 연산자를 미리 컴파일한 정규식 하나로 읽습니다. `ssot_scan.py check`가 2.3초에서 1.4초로, 이 검사를 함께 실행하는 `maintenance.py check`가 2.5초에서 1.5초로 줄었습니다. 추적 중인 Python 573개 파일의 탐지 결과와 JS·TS 426개 파일의 토큰이 이전과 같았습니다.
  - 디자인 방향 검토(`tools/direction_review_surface.py`의 `_render`, `tools/design_directions.py`의 `_image`): 한 실행 안에서 같은 미리보기 이미지를 다시 줄이거나 다시 분석하지 않습니다. 파일의 SHA-256 확인은 이전처럼 매번 하고, 검토 HTML과 비교 이미지는 바이트가 같습니다. 테스트 픽스처의 초안·검토·선택 흐름이 1.13초에서 0.36초로 줄었습니다.
  - 명령 시작: `tools/figma_workspace.py`는 입력 기록 코드(`input_effect`)를 그 기록을 다루는 명령에서만 불러오고, `tools/metrics/feedback.py`·`tools/metrics/destinations.py`는 전송에 쓰는 연결 객체를 첫 전송 때 만들며, `tools/plugin_panel.py`는 뷰 표식이 없는 패널 묶음에서 정규식 검색을 건너뜁니다. `figma_control.py setup-status`가 0.32초에서 0.24초로 줄었습니다.
  - 사용되지 않던 상수 `figma_api_audit.CURATED`, `specification_contract.DISPLAY_FIELDS`를 삭제했습니다.
  - 검사: `tests/benchmark_commands.py`가 위 명령들의 시간을 새 프로세스 기준으로 재고 방향 검토 결과의 SHA-256을 출력합니다(`--repo`로 다른 체크아웃을 같은 기기에서 비교). `tests/test_command_startup.py`, `tests/test_publish_guard.py`, `tests/test_ssot_scan.py`, `tests/test_direction_review_surface.py`에 위 변경이 결과를 바꾸지 않는다는 검사를 추가했습니다.
- 직접 패치했다면 확인할 점: 포크의 시작 점검에서 원본 계보 확인을 계속 요구하던 자동화는 `--strict-source`를 추가하세요. 로컬 변경이 있는 원본 클론이 자동 갱신되기를 기대하던 자동화는 변경을 정리하거나 클론을 최신 릴리스 태그로 옮기세요. `tools/plugin_startup.py`의 `ensure`를 고쳤다면 충돌을 확인하세요. `tools/graph_sync.py`의 `same_value`·`selection_manifest`나 `figma-bridge/graph_token_sync.js`의 `graphSyncEqual`을 고쳤다면 충돌을 확인하세요. `tools/publish_guard.py`의 `TOKENS`에 패턴을 추가했다면 세 번째 값으로 그 패턴의 모든 일치에 들어 있는 글자를 넣으세요. 값이 둘뿐이면 검사가 오류로 멈추고, 글자가 틀리면 그 패턴이 검사되지 않습니다. `metrics.feedback._OPENER`·`metrics.destinations._OPENER`를 직접 쓰던 코드는 `_opener()`를 호출하세요. `tools/ssot_scan.py`의 `_docstring_ids`는 `_survey`로 바뀌었습니다. 설정 형식 변경은 없습니다.

## 1.13.0 · 2026-12-15

원본 저장소를 정리해 새로 만들고 1.13.0 커밋 하나만 공개했습니다. 1.12.0 이하의 이력·태그·PR·Release는 공개하지 않습니다. 1.12.0 대비 제품 동작은 시작 점검 두 가지만 바뀌었고, 나머지는 내부 기록·유지보수 도구를 삭제하고 포크·사설 배포를 막던 장치를 선택 사항으로 바꾼 변경입니다.

- 영향 영역: 저장소 이력 · 시작 점검 · 도구 · CI · 문서 · 예제 앱 자료
- 변경:
  - 저장소 이력: 새 저장소의 첫 커밋은 `1c35cfa923f1e40b83c684b8970d0c5fdbac593c`, 태그는 `v1.13.0`입니다. 이전 커밋과 이어지지 않으므로 기존 클론·포크에서 `git pull`이나 GitHub의 Sync fork로 받을 수 없습니다. [1.13.0으로 옮기기](docs/migrating/1.13.md)
  - 시작 점검(제품 동작): 등록된 다른 Codex 마켓플레이스가 고장 나 있어도 정상 설치된 Figma Flow의 `check`·`ensure`·`require`가 차단되지 않습니다. 이때 등록된 마켓플레이스를 하나씩 조회하고, 조회되지 않는 마켓플레이스에 같은 플러그인의 설치 기록이나 설치 폴더가 있으면 그 이름과 해결 명령을 알리며 차단합니다. Figma Flow의 마켓플레이스가 고장 났거나 같은 플러그인이 다른 마켓플레이스에도 설치돼 있으면 이전처럼 차단합니다.
  - 시작 점검(제품 동작): ZIP 사본, `git`이 없는 환경, 사설망·오프라인처럼 릴리스 출처를 확인할 수 없는 설치에서도 `require`가 `ready-unverified-source`로 알리고 진행합니다. `figma_control.py`의 Figma 작업 진입도 이 상태를 받아들이고 출처를 확인하지 못했다는 안내를 표준 오류에 남깁니다. 출처 확인을 요구하려면 `--strict-source`를 사용합니다. 제거된 마켓플레이스에 남아 Codex가 계속 불러오는 같은 플러그인 사본도 중복 설치로 차단하고 제거 명령을 안내합니다. [필수 시작 검사](docs/guide.md#automatic-startup)
  - 릴리스 도구: 릴리스 ZIP은 새 `tools/release_archive.py`로 만듭니다. 매니페스트 버전과 태그를 확인하고 `figma-flow-plugin/` 접두사로 `git archive`합니다. 정본 계보 검사는 `--verify-lineage`를 주거나 스냅샷 승인 표시가 있을 때만 실행하므로 포크·사설망·오프라인 배포는 자기 커밋을 그대로 패키징합니다. [버전과 GitHub Release](CONTRIBUTING.md#버전과-github-release)
  - 유출 검사: `tools/publish_guard.py`, `tools/publish-guard-allow.json`, Git 훅 `.githooks/pre-commit`·`.githooks/pre-push`(기본 꺼짐), `.github/push-accounts.json`을 추가했습니다. 개인 절대 경로와 토큰은 어디서나 검사합니다. 커밋 이메일, 비공개 용어, 내부 기록 경로, 푸시 계정은 `.github/push-accounts.json`에 등록된 github.com 저장소에서만 검사하므로 포크·미러·ZIP 사본에서는 건너뜁니다. `tools/test_env.py`는 원본 저장소에서 훅이 꺼져 있을 때만 알림을 출력합니다. [공개 전 유출 검사](CONTRIBUTING.md#publish-guard)
  - CI: 워크플로는 `test.yml`, `little-hands.yml`, `fork-release-lineage.yml` 세 개입니다. `design-contract.yml`, `patch-knowledge.yml`, `reference-guard.yml`과 그 원본 `library/delivery/*.yml.in`을 삭제했습니다. 생성 워크플로·매니페스트·유지보수 계약·동봉 스킬 검사, 그래프 변이 검사, 유출 검사(알림용)와 릴리스 ZIP 패키징은 `test.yml`의 `other suites`에서 실행합니다. `library/delivery/graph.json`에서 `setup-node-guard`·`guardNodeMajor` 값과 삭제된 워크플로 항목이 빠졌습니다.
  - 삭제한 내부 기록(제품 동작과 무관): `docs/llm-wiki/`(1,154개 파일), `release/reviews/`(593개), `docs/development-roadmap/`·`docs/next-roadmap/`, `release/authority.json`, `docs/graph-governance-review.json`, 날짜가 고정된 실측·시험 문서(`docs/design-contract.md`, `docs/design-runtime-verification.md`, `docs/design-system-trials.md`, `docs/development-changes.md`, `docs/editable-web-verification.md`, `docs/maintenance-audit.md`, `docs/optional-evidence-tests.md`, `docs/responsive-web-verification.md`, `docs/web-fidelity-0321.md`, `docs/web-svg-fidelity-0322.md`, `docs/STARTER_ROLE_FEATURE_SPEC.md`, `docs/trials/`).
  - 삭제한 개발 도구: Spec Kit·AEL·디자인 게이트(`.specify/`, `.ael/`, `.design-gate/`, `.agents/skills/speckit-*`), `skills/patch-knowledge/`, 도구 `major_release.py`, `release_ownership.py`, `reference_distribution_guard.py`, `policy_impact.py`, `replay_optional_tests.py`, `patch_knowledge.py`, `patch_knowledge_check.py`, `patch_knowledge_legacy.py`, `development_changes.py`, `development_witnesses.py`와 이를 검사하던 테스트 19개.
  - 사양: 각 사양 폴더에는 `spec.md`, `graph.json`, `acceptance.md`·관측 JSON처럼 인수 근거가 되는 파일만 남고 `plan.md`·`tasks.md`·`request.md`·`research.md`·`quickstart.md`와 `specs/001-design-contract/`, `specs/verification.md`를 삭제했습니다. 그래프 노드의 `source`가 삭제된 파일을 가리키던 곳은 `spec.md` 또는 `acceptance.md`로 바꿨습니다.
  - 예제 앱: `apps/little-hands/design/`의 회차별 기준선·비교 JSON과 `visual-review-images/`·`previews/` 캡처를 삭제했습니다. 앱 코드와 `apps/little-hands/design/` 생성기는 그대로입니다.
  - 문서: CONTRIBUTING에 공개 전 유출 검사, 매니페스트와 CI 워크플로, 변경 기록 형식, 코어를 고치지 않고 바꿀 수 있는 지점을 추가하고 메이저 배포 전 검사(`#major-ssot`)와 `reference_distribution_guard.py` 안내를 뺐습니다. CONSTITUTION에서 "검증 산출물의 수명"과 "메이저 업데이트 조건"을 뺐고, 정리 절차는 [maintenance-verification](docs/maintenance-verification.md#검증-산출물-정리)에 있습니다. README·AGENTS·guide에서 삭제된 문서로 가던 링크를 정리했습니다.
  - 기타: 패널 거버넌스(`library/panel-design/governance.json`, `tools/graph_governance.py`)에서 삭제된 검토 영수증을 요구하던 `guideReview` 검사를 뺐습니다. `tools/native_value_paths.py`의 근거 문서를 `docs/native-api-probe.md`로 바꿨습니다. 내장 문서(`library/docs-site/`)를 다시 생성했습니다.
- 직접 패치했다면 확인할 점:
  - 1.12.0 대비 전체 경로 목록: [docs/migrating/1.12.0-to-1.13.0.files](docs/migrating/1.12.0-to-1.13.0.files) (A 29개, D 2,001개, M 153개).
  - 삭제된 파일·폴더를 고쳤다면 그 패치는 1.13.0에서 적용할 곳이 없습니다. 릴리스 ZIP 생성은 `major_release.py` 대신 `release_archive.py`로 옮겼습니다(`tools/maintenance-contract.json`도 같이 바뀜).
  - 새 `.gitignore`가 `docs/llm-wiki/`, `release/reviews/`, `*roadmap*/`, `.specify/`, `.ael/`, `.design-gate/`, `specs/*/plan.md`·`tasks.md`·`research.md`·`quickstart.md`·`request.md`, `.local/`을 무시합니다. 이 경로에 자기 파일을 두고 있었다면 `git add -f`로 추가하거나 `.gitignore`를 고치세요.
  - 설정 형식 변경은 없습니다. 시작 점검은 출처를 확인할 수 없을 때 차단하지 않고 진행하므로, 차단을 기대하던 자동화는 `--strict-source`를 추가해야 합니다.

## 1.12.0 · 2026-12-15

웹·iOS·Android 시험 앱 검수, 등록 작업공간의 첫 변수 연결·클릭 전용 프로토타입 준비, 실패한 프로토타입 적용의 안전한 복구를 추가했습니다. 태그 없이 준비한 1.11.5의 두 수정도 이 버전에 포함됩니다.

- 영향 영역: 플러그인 본체 · 시작 점검 · 스킬 · 도구 · 예제 · 문서
- 변경:
  - 플랫폼 검수: 시험용 숙소 예약 앱(`examples/platform-design/`의 web·ios·android)을 웹, iOS Simulator, Android Emulator에서 검수하고 단계별 화면과 금액을 비교합니다. 선택한 기기의 실제 화면 응답과 실행 중인 에뮬레이터의 AVD 경로를 먼저 확인합니다. 모바일 보고서는 단계별 기대값과 실제 금액을 한 열로 보여 줍니다. 새 도구 `tools/platform_setup.py`·`platform_target.py`·`platform_install.py`·`platform_browser.py`·`platform_ios.py`·`platform_android.py`·`platform_verify.py`·`platform_report.py`·`platform_design.py`, Figma 쪽 `figma-bridge/platform_design.js`. [사용 안내](docs/guide.md#platform-review) · [인수 범위](specs/002-platform-design/acceptance.md)
  - 디자인 채택: 등록 작업공간의 연결되지 않은 컴포넌트에 첫 변수를 연결하고 클릭 전용 프로토타입을 준비합니다. 기존 화면의 반응과 수동 수정 충돌을 확인하고, 관찰한 컴포넌트 사용처에 쓴 뒤 다시 읽어 확인합니다. Desktop이 자동으로 만든 흐름 시작점을 재사용합니다. 새 도구 `tools/design_adoption.py`·`component_lab.py`·`design_evidence.py`, `figma-bridge/design_adoption.js`·`component_lab.js`.
  - 프로토타입 복구: 적용 뒤 마지막 읽기가 실패해도 플러그인이 쓴 반응만 되돌립니다. 이전 실패로 남은 클릭은 서명된 작업의 전후 기록과 현재 값이 맞을 때만 복구합니다. 반응 변경 중 충돌하면 대상과 관찰값을 기존 네이티브 실패 영수증과 같은 형식(같은 등록 스키마)으로 남기고, 늦게 거절돼도 관찰한 충돌을 유지합니다. 조건 분기 안의 Desktop 기본값을 정규화하되 바뀐 동작은 가리지 않습니다.
  - 소수 비교: 소수 조건과 숫자 변수 값을 Figma가 저장하는 32비트 정밀도로 비교합니다. 12.1 같은 조건을 저장한 뒤 같은 계획을 다시 적용해도 반응이 바뀌지 않습니다.
  - 시작 점검: 원본 릴리스와 원본 개발자가 승인한 미출시 검수 후보를 구분합니다. `FIGMA_FLOW_CANONICAL_CHECKOUT`·`FIGMA_FLOW_REVIEW_REVISION`으로 지정한 후보는 `--strict-source`에서만, 승인한 한 커밋·한 시험 파일·격리된 작업공간으로 제한합니다(`tools/canonical_candidate.py`). 설치 파일이 다를 때 Python이 만든 `__pycache__`만 다른 경우를 `generated-bytecode`로 구분해 안내합니다. [원본 체크아웃과 미출시 후보](docs/guide.md#canonical-checkout)
  - 개발 검증: 클릭·드래그 수신기는 입력을 만드는 Python 검사와 함께 실행해, Node 단독 검사가 입력을 기다리며 멈추던 문제를 고쳤습니다. 정적 API 참조 입력을 TypeScript 컴파일러 없이 검사합니다.
- 직접 패치했다면 확인할 점:
  - `tools/plugin_startup.py`, `tools/figma_control.py`, `tools/native_edit.py`, `figma-bridge/native_edit.js`, `figma-bridge/web_design.js`, `figma-bridge/workspace_control.js`, `figma-bridge/assets/panels.js`가 수정됐습니다. 이 파일을 고쳤다면 충돌을 확인하세요.
  - 검수용 Figma 요금제가 한 모드만 허용해 두 모드 전환(VAR-04)은 미검증, 오버레이를 닫은 뒤 호출 버튼으로 초점을 돌려주는 기능(PROTO-05)은 부분 구현입니다. 실물 휴대폰 대신 iOS Simulator와 Android Emulator로 확인했습니다.
  - 이 버전의 검증 기록 링크(`docs/llm-wiki/releases.md`)와 `specs/002-platform-design/plan.md`·`quickstart.md`는 1.13.0에서 삭제됐습니다. 인수 범위는 `specs/002-platform-design/acceptance.md`에 남아 있습니다.

## 1.11.5 · 2026-12-14 (태그·Release 없음)

1.11.5는 태그와 GitHub Release를 만들지 않고 건너뛴 버전입니다. 아래 두 수정은 1.12.0에 포함해 배포했으므로 1.11.5를 기준으로 받은 사본은 없습니다. 1.11.4 다음 기준은 1.12.0입니다.

- 영향 영역: 도구 · 패널 개발
- 변경:
  - 웹 화면 캡처(탭·캐러셀·펼침)와 정렬 검사가 쓰는 Chromium이 시작 직후 응답하지 않으면 새로 띄워 이어서 진행합니다(최대 3회, `tools/chromium_pipe.mjs`). 캡처 본문은 한 번만 실행합니다.
  - 패널 디자인 토큰 검사가 실패하면 Node.js 버전 줄 대신 실제 원인을 보여 줍니다(`tools/panel_authority.py`).
- 직접 패치했다면 확인할 점: `tools/chromium_pipe.mjs`와 `tools/panel_authority.py`를 고쳤다면 충돌을 확인하세요. 설정 형식 변경은 없습니다.

## 1.11.4 · 2026-12-14

제품 동작은 1.11.3과 같습니다. 원본 유지보수용 패치 기록 검증과 CI만 바뀌었고, 이 도구들은 1.13.0에서 모두 삭제됐습니다.

- 영향 영역: 도구 · CI
- 변경:
  - 패치 기록 검증(`tools/patch_knowledge.py`)에 새 격리 클론에서 ref를 검증하는 `verify-clone`을 추가하고, 사용자 Git `diff.*`·`core.quotePath` 설정과 저장소 크기에 영향받지 않게 diff 옵션(`--full-index`, `--abbrev` 등)을 고정했습니다. GitHub PR의 2-부모 병합 커밋을 인정합니다.
  - CI 테스트를 병렬 매트릭스로 나눴습니다(`tools/test_shards.py`, `test.yml`). 1.13.0에서도 같은 분할을 씁니다.
  - 테스트가 제품 검사를 지웠을 때 실패하도록 단언을 강화했습니다.
- 직접 패치했다면 확인할 점: `.github/workflows/test.yml`과 `library/delivery/test.yml.in`이 바뀌었습니다. 자기 CI를 고쳤다면 `python3 -B tools/delivery_config.py --write`로 다시 생성하세요. `patch_knowledge*`와 `patch-knowledge.yml`·`reference-guard.yml`은 1.13.0에서 삭제됐으므로 옮길 필요가 없습니다.

## 1.11.3 · 2026-12-13

1.11.2에서 정렬 허용 오차(±4px)를 지킬 수 없는 행의 문구가 부모 안에 자리가 있는데도 서로 겹치던 문제를 고쳤습니다.

- 영향 영역: 플러그인 본체 · 문서
- 변경:
  - 웹 화면을 Figma 네이티브 레이어로 생성할 때(`figma-bridge/web_design.js`) 부모 경계와 비텍스트 벽 안에 여유 공간이 있으면 정렬보다 새 겹침 제거를 먼저 하고, 검토 실패 `text_misaligned`와 `layout_drifts` 사유를 남깁니다. 공간이 전혀 없으면 경계를 넘지 않고 겹침 폭을 최소화합니다.
  - 생성 단계 글자 배치 안내와 사유 표, `apply`/`read` 결과를 읽는 경로와 `layout_drifts` 예시를 guide에 추가했습니다. [확인 방법](docs/guide.md#generation-text-layout)
- 직접 패치했다면 확인할 점: `figma-bridge/web_design.js`를 고쳤다면 충돌을 확인하세요. 이 파일의 SHA-256이 `library/figma-api/coverage-baseline.json`에 기록돼 있어 함께 갱신해야 합니다. 설정 형식 변경은 없습니다.

## 1.11.2 · 2026-12-13

웹 화면을 Figma 네이티브 레이어로 생성할 때 폰트나 문구 길이가 원본과 달라져도 이웃 문구와의 새 겹침과 부모 경계 이탈을 예방합니다.

- 영향 영역: 플러그인 본체
- 변경:
  - 정렬·여백 허용 오차 안에서 문구 위치를 조정합니다. 여유 공간이 부족해 해결할 수 없는 경우는 검토 실패를 유지하고 `layout_drifts`에 원인을 기록합니다. 가운데 정렬 묶음의 기준점, 부모 밖으로 튀어나온 이웃, 문구 1,500개 규모의 겹침 검사 성능을 함께 고쳤습니다. [확인 방법](docs/guide.md#inspect-flow)
- 직접 패치했다면 확인할 점: `figma-bridge/web_design.js`와 `library/figma-api/coverage-baseline.json`의 해시가 바뀌었습니다. 설정 형식 변경은 없습니다.

## 1.11.1 · 2026-12-13

같은 부모 안에서 원본과 달리 두 문구가 겹치면 엄격 검사가 실패합니다.

- 영향 영역: 도구 · 문서
- 변경:
  - 화면별 검토 보고서에서 두 요소의 번호와 가로·세로 겹침량을 보여 줍니다(`tools/flow_text_geometry.py`, `tools/review_reports.py`). 중첩 충돌 누락과 잘못된 읽기 결과를 구분합니다. [확인 방법](docs/guide.md#inspect-flow)
- 직접 패치했다면 확인할 점: 위 두 도구를 고쳤다면 충돌을 확인하세요. 설정 형식 변경은 없습니다.

## 1.11.0 · 2026-12-13

Figma 패널에 도트 작업실(펫 방)을 추가하고, 직접 만든 펫·배경·이벤트 스킨 ZIP을 불러올 수 있게 했습니다.

- 영향 영역: 플러그인 본체 · 스킬 · 문서
- 변경:
  - 도트 작업실에서 고양이 다섯 마리와 배경 여섯 곳 중 하나를 고르고 이름을 바꿀 수 있습니다. 노트북과 서류함에서 연결·선택 정보를 확인합니다(`panel-ui/src/PetRoom.jsx`, `library/panel-design/pets/`).
  - 직접 만든 펫과 배경, 이벤트 스킨 ZIP을 불러옵니다. 현재 고양이와 개인 이름을 유지하면서 스킨을 입히고 원래 배경으로 돌아갈 수 있습니다. 제작용 스킬 `skills/figma-flow-pet/`, `skills/figma-flow-skin/`을 추가했습니다. [제작과 사용법](docs/guide.md#pet-studio)
- 직접 패치했다면 확인할 점: `library/panel-design/tokens.json`과 패널 자산(`figma-bridge/assets/panels.js`·`panels.css`·`panel-shell.css`)이 바뀌었습니다. 패널 색·간격을 바꿨다면 토큰을 다시 적용하고 `node panel-ui/build.mjs`로 다시 만드세요.

## 1.10.0 · 2026-12-13

디자인과 개발을 함께 요청할 때 디자인 시스템과 시안 확정을 먼저 거치게 하고, Design 검토·비교와 편집 가능한 글자 배치를 강화했습니다.

- 영향 영역: 플러그인 본체 · 스킬 · 도구 · CI · 문서
- 변경:
  - 디자인 우선: 디자인과 개발을 함께 요청하면 디자인 시스템과 공용 컴포넌트부터 구성하고 화면 기획도·주석·왕복 프로토타입을 검토합니다. 사용자가 시안을 확정한 뒤에만 앱 구현을 시작합니다. 시안을 수정하거나 다른 검토본을 제시하면 이전 승인으로 앱을 만들 수 없고, 디자인만 승인한 경우에도 앱 제작은 시작되지 않습니다(`tools/design_actions.py`).
  - 검토와 비교: 같은 Figma 시안을 두 번 읽은 자료로 새로 생긴 문제, 남아 있는 문제, 해결된 문제를 구분합니다. 레이어 이동과 크기 차이를 확인하고 변경한 화면으로 바로 이동합니다. 저장된 화면과 클릭·복귀 경로를 별도로 대조하고 브라우저 캡처에서 직접 이동합니다. 새 도구 `tools/flow_comparison.py`·`flow_inspection.py`·`flow_text_geometry.py`·`review_reports.py`. [비교](docs/guide.md#compare-flow) · [화면 기획도](docs/guide.md#inspect-flow)
  - 글자 배치: 새 화면을 배치하기 전에 글리프를 먼저 그려 통화 기호와 혼합 문자의 폭이 첫 내보내기에서 달라지는 문제를 줄였습니다. Hiragino Sans의 숫자 굵기를 인식합니다. 차트 눈금 밀림, 소수점 높이 행 위로 제목이 나가는 문제를 고쳤고, 좌표가 없거나 부모 경계를 넘은 글자를 검토 결과에 표시합니다. 여러 화면의 같은 버튼을 공용 원본에 연결합니다.
  - 프로필: 처음 연 Figma Design 파일에서 플랜과 좌석을 묻지 않습니다. 파일과 계정이 바뀌면 권한 범위를 다시 확인합니다.
  - 인계: 앱 구현을 보류해도 기존 프로젝트를 검토할 수 있습니다. macOS 임시 폴더 별칭을 섞어 써도 재검사에서 같은 입력을 찾습니다. macOS 기본 셸에서 잘못된 검증 대상을 거절합니다. [사용 방법](docs/guide.md#traceable-handoff)
  - 원본 유지보수: Spec Kit(`.specify/`, `.agents/skills/speckit-*`)·AEL(`.ael/`)·디자인 게이트(`.design-gate/`)와 `design-contract.yml` 워크플로를 추가했습니다. 이 장치들은 1.13.0에서 모두 삭제됐습니다.
- 직접 패치했다면 확인할 점:
  - `library/figma-profile/policy.json`의 조건 키가 `initialized`(`confirmed`)에서 `profileResolved`(`resolved`)로 바뀌었습니다. 이 키를 참조하는 자기 코드가 있으면 고치세요.
  - `library/schema-ids.json`에 `nativeDirectionReadback`, `webDesignReceipt` 스키마가 추가됐고 `library/workflow.json`, `figma-bridge/locales/workspace.json`, `figma-bridge/workspace_profile.js`가 크게 바뀌었습니다.

## 1.9.1 · 2026-12-12

같은 자료를 반복해서 읽던 Design 작업 준비를 줄였습니다. 결과와 조회 순서는 바뀌지 않습니다.

- 영향 영역: 플러그인 본체 · 도구
- 변경:
  - 작은 Design 문서를 내보낼 때 패널 번역을 한 번씩만 읽습니다. 번역을 수정하면 다음 생성부터 반영됩니다(`tools/plugin_panel.py`, `tools/panel_components.py`).
  - Design 동기화에서 같은 토큰과 노드를 반복 검색하던 작업을 줄였습니다. 패널과 내보내기 코드가 같은 변경 목록을 쓰며 저장된 계획의 순환 검사를 유지합니다(`tools/graph_sync.py`, `tools/graph_design_system.py`).
  - Design 속성 검토 계획을 만들 때 같은 API 자료를 반복해서 읽던 작업을 줄였습니다(`tools/api_priority.py`, `tools/design_api_inspect.py`, `tools/figma_api_inventory.py`, `tools/native_api_probe.py`, `tools/native_value_paths.py`).
- 직접 패치했다면 확인할 점: 위 도구를 고쳤다면 충돌을 확인하세요. 설정 형식 변경은 없습니다.
