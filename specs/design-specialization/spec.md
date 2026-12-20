# Figma Design 전용 설계

[제품 헌법](../../CONSTITUTION.md)의 편집기 범위를 구현하는 계약이다. 모든 신규 기능은 요구사항 → Design 사용 장면 → 구현 → 인수 근거 경로를 가져야 한다. [정본 그래프](graph.json)

| 대상 | 제품 안에서 하는 일 | 완료 근거 |
|---|---|---|
| 디자이너 | main·instance, 타이포그래피, 벡터, 마스크, 오토 레이아웃과 변수를 편집한다. | 실제 Design 노드 유형과 속성, 인스턴스 연결, 수동 수정 보존 및 재실행을 확인한다. |
| 기획자 | 같은 Design 페이지에서 상태·동선·요구사항과 인수 조건을 검토한다. | 선택한 ID와 관계가 검토 보드 및 프로토타입에서 유지된다. |
| 개발자 | 브라우저 입력과 디자인 토큰, 네이티브 결과와 구현을 대조한다. | 원본 해시, 실제 게터, 렌더링 차이, 확인한 파일·페이지 범위를 연결한다. |

## 구현 경계

- 레시피 카탈로그는 Design/default만 허용한다. 등록된 작업공간, SDK, 위젯과 별도 검증 도구가 생성하는 manifest에서 같은 편집기 대상을 검사한다.
- 실제 쓰기 앞에서 파일·페이지·수신 객체와 소유 여부를 검증한다. 에디터가 다르거나 적합한 수신 객체가 없는 선언은 근거에 그 상태를 기록한다.
- 원본의 입력·레이어·클라우드 읽기와 대체 렌더링 결과는 구분해서 보관한다. 공식 선언 수집이나 컴파일 통과를 실측으로 승격하지 않는다.
- 다른 제품만을 위한 생성·발표·게시 흐름은 구현 대상에서 제외한다. 공유 기능을 확장할 때에는 Design에서 그 자체로 완결되는 사용 장면을 먼저 제시한다.

## 실제 Design 자동 리팩토링 회귀 계약

- `REQ-DESIGN-REFACTOR-EFFECT` — 반복된 리터럴 효과를 로컬 EffectStyle로 승격할 때 실제 Design 게터의 빈 `boundVariables`는 작성용 메타데이터로 전달하지 않는다. 색상, 알파, 오프셋, 반경, 혼합 방식 및 효과 순서를 보존한다. 바인딩 또는 지원하지 않는 효과 데이터가 있는 경우 해당 효과의 승격을 건너뛰고 나머지 유효한 리팩토링을 계획한다.
- `AC-REFACTOR-EFFECT-PLAN` — 실제 게터 형태를 재현한 세 반복 그림자에서 유효한 단일 스타일 승격 계획을 만들며, 비어 있지 않은 바인딩을 리터럴로 변환하지 않는다. 계획 검증은 임의의 읽기 전용 키를 허용하도록 완화하지 않는다.
- `AC-REFACTOR-EFFECT-LIVE` — 새 QA Design 페이지에서 실제 읽기, 드라이런, 적용, 스타일 바인딩 재읽기와 되돌리기를 확인한다. 로컬 계획 및 테스트 통과는 이 인수 증거를 대체하지 않는다.

실환경 검수에서는 적용 전 세 반복 그림자의 순서와 속성을 저장하고, 스타일 승격 계획에 해당 노드가 포함되는지 확인한다. 실제 적용 후 승격된 스타일 ID와 이름뿐 아니라 게터의 색상·알파·오프셋·반경·혼합 방식·효과 순서를 적용 전 값과 대조한다. 컴포넌트 추출이 포함된 경우 결과 영수증의 인스턴스 매핑과 실제 노드를 대조한다. Undo 후 같은 페이지를 다시 읽어 원래 효과와 스타일 바인딩이 복원되고 관련 없는 레이어가 변하지 않았는지 확인한다. 범용 라이브 인수 실행기 결과만으로는 이 검사를 통과시키지 않는다.

## 인수 검사

- `REQ-DESIGN-LIVE-FASTREAD-PROOF` — `tools/figma_live_accept.py`의 `multi-mode-and-styles` 시나리오는 서명된 v2 `fast-read` 동적 계획의 실제 서버 증명(`plan_id`·`claim_id`·`result_fingerprint`·`.control/readbacks/dplan-<plan_id>.json` SHA-256·`queued/claimed/result-received` 단계)을 검증하며, Starter 단일 모드(`multi_mode_observed: false`)와 다중 모드(`multi_mode_observed: true`)를 혼동하지 않고 구분해 기록한다.
- `AC-LIVE-FASTREAD-PROOF-UNIT` — `tests/test_figma_live_accept.py`에서 서명된 `fast-read` 디스크 readback 영속화, `verify-evidence --require-all` 통과, 위조 `claim_id`/v1 행 `dynamic-plan` 남용 차단, Starter 단일 모드 구분을 검증한다.
- `REQ-DESIGN-REVIEW-BINDING-PARITY` — 검토 런타임(`figma-bridge/direction_review.js`)은 실제 Figma Plugin API가 지원하는 프레임/컴포넌트/인스턴스 크기 제약(`fitDraftControl`의 `INSTANCE` `minWidth`·`maxWidth`·`minHeight`·`maxHeight` 포함)을 실제 FLOAT 변수로 바인딩하되, 실측 반례(`Error: in setBoundVariable: invalid field for text node: 'maxWidth'`)로 확인된 `TEXT` 노드의 `minWidth`·`maxWidth`·`minHeight`·`maxHeight`는 바인딩을 시도하지 않고 리터럴 값을 보존한다(`semantic_tokens.js` 선검증 거부). 감사기(`tools/draft_foundation_audit.py`)는 `TEXT` 크기 제약과 2차원 `GRID` 비활성 `itemSpacing`(`AutoLayoutMixin.itemSpacing`)을 명시적 API 제약으로 분리 기록하되, `TEXT` `fontSize`·`fontFamily`·`fills`·`strokes`, `GRID` `gridRowGap`·`gridColumnGap`, `FRAME`/`COMPONENT`/`INSTANCE` 크기 제약은 엄격 검증한다.
- `AC-REVIEW-BINDING-UNIT` — `tests/finalize_declared_layout_bindings.cjs`와 `tests/test_draft_foundation_audit.py`에서 `TEXT` `maxWidth` 실측 반례 모사 통과·리터럴 보존·명시적 제약 기록 및 `INSTANCE`/`FRAME` 크기 제약·`GRID` 간격 엄격 검증을 확인한다.
- `AC-REVIEW-BINDING-LIVE` — 승인된 Figma Desktop 파일(예: Northline)에서 `makeDraft` 성공(종료 0), `INSTANCE` `minWidth`/`maxWidth`/`minHeight`/`maxHeight` 런타임 허용 여부 실측 및 `verify-native-review` `missing-actual-variable-binding` 0건 통과를 실제 readback으로 확인한다(실환경 재실행 전 `planned` 유지).

`python3 -B -m unittest tests.test_design_specialization`은 계약 그래프, 등록된 레시피와 기능 라우트, SDK의 편집기 선택, 생성된 SDK·위젯 manifest를 대조한다. 원격 CI의 기본 테스트 검색에 포함된다. 소스 검사를 통과한 후 해당 기능을 실제 Design 파일에서 재실행해 그래프에 근거를 연결한다.

## 실환경 QA 회고 · CLI 정합성 · Python 모듈 아키텍처 계약

- `REQ-DESIGN-QA-HYGIENE` — 직접 제작 승인 사전 점검(`precheck-direct`) 및 구조화 질문 응답 상관 확인, Undo 후 3버킷 복구 대조(`verify-restore`), 회차 마감(`seal-round`/`summarize`) 및 파일별 유출 검사(`publish_guard.py files`), 문서-CLI-스키마 정합 검사를 제공한다.
- `AC-DESIGN-QA-HYGIENE` — `tests/test_cli_docs_schema_parity.py`, `tests/test_direct_design.py`, `tests/test_figma_refactor.py`, `tests/test_publish_guard.py`가 모두 통과한다.
- `REQ-PYTHON-MODULAR-ARCH` — `tools/`와 `skills/*/scripts/`의 모든 Python 모듈은 평탄한 레이아웃·파일당 1,200줄 이하·순환 import 0건·`graphDecoding` 최상위 함수 유지를 만족하며, 내장 스킬 `skills/python-modular-architecture`와 AST 감사기로 상시 검증한다.
- `AC-PYTHON-MODULAR-ARCH` — `audit_python_architecture.py --root . --max-lines 1200 --check` 및 `tests/test_python_modular_architecture.py`가 종료 코드 0으로 통과한다.
