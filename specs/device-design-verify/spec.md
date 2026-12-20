# 멀티 디바이스 디자인 검수 및 고속 양방향 브리지

## 개요

Figma Design 원본과 멀티 디바이스(iOS Simulator, Android Emulator, WebView CDP) 구현 결과를 고속 영속 데몬(`figma-flowd`), 서명된 무재실행 동적 계획, 콘텐츠 주소 바이너리 저장소(`blob_store`), 3계층 비교 엔진(`design_device_diff`), 비파괴 캔버스 오버레이(`device_overlay.js`), 검수 컴패니언 스튜디오(`device_review_studio`)로 검증합니다.

모든 실행은 Figma Design(`editorType: ["figma"]`, `mode: "default"`) 범위를 유지하며, Computer Use 및 호스트 hook 없이 로컬 루프백 소켓·`xcrun simctl`·`adb`·루프백 CDP만 사용합니다.

## 요구사항

- **REQ-V2-01** — WebSocket·Unix 도메인 소켓 영속 데몬(`figma-flowd`), SHA-256 바이너리 블롭 저장소, 플러그인 재시작 없는 서명된 동적 계획 디스패치, 1-pass 및 증분 $O(K)$ Figma 고속 리더를 제공한다.
- **REQ-V2-02** — 2단계 승인 해시로 제어되는 멀티 디바이스 매트릭스(`targets × theme × font_scale × locale`), 영속 루프백 드라이버(Android/iOS/WebView CDP), 크로스 플랫폼 UI 어댑터(SwiftUI·Compose·React Native·Flutter·Web), 44pt/48dp 터치 타겟·키보드 가림·Safe Area 검사를 제공한다.
- **REQ-V2-03** — 3계층 디자인-디바이스 비교 엔진(Layer 1 CIEDE2000 색상·폰트·패딩·반경·크기, Layer 2 레이아웃·접근성, Layer 3 OS 크롬 마스킹 기반 SSIM 및 히트맵 PNG 블롭)을 제공한다.
- **REQ-V2-04** — 허용 가능한 OS 차이 정책(`variance-policy`), 항목별 1-click 승인/면제(`verdicts.json`) 영속화, Figma 리비전·정본 그래프 SHA-256·디바이스 diffs를 결합한 HMAC-SHA256 릴리스 사인오프 영수증(`create_signoff`/`verify_signoff`)을 제공한다.
- **REQ-V2-05** — Figma `flowStartingPoints`와 `reactions`를 순환 안전 BFS로 컴파일해 멀티 플랫폼 여정(`prototype_journey`)과 `device_farm` 실행 매니페스트로 내보낸다.
- **REQ-V2-06** — 사용자 원본 레이어를 변경하지 않는 Figma 캔버스 검증 오버레이(`device_overlay.js`), 로컬 라이브 토큰 프리뷰 브리지(`live_token_bridge`), CSP가 적용된 검수 컴패니언 스튜디오(`device_review_studio`) 및 `figma_feature` 라우팅을 연결한다.

## 인수 조건

- **AC-V2-01** — 단위·모의 통합 테스트에서 WS/UDS 데몬 핸드셰이크, `FFBL` 바이너리 블롭 왕복 및 변조 차단, 서명된 동적 계획 무결성/만료/재사용 거부, Figma 2,000노드 기준 증분 리더와 릴레이 지연 개선이 검증된다.
- **AC-V2-02** — 루프백 모의 Android TCP 에이전트, iOS HTTP XCUITest 러너, WebView CDP 서버에 대해 미승인 실행 차단, 동시 매트릭스 실행, 오류 시 축(테마·글꼴 크기) 복구, `44pt`/`48dp` 및 키보드 가림 실패 검출이 검증된다.
- **AC-V2-03** — 순수 Python/선택적 Pillow PNG 라운드트립과 CIEDE2000 정밀도, OS 크롬 마스크 내부 변경 시 오탐 0건, 실제 콘텐츠 회귀 및 토큰/스타일 드리프트 검출, 히트맵 블롭 저장이 검증된다.
- **AC-V2-04** — 기본 OS 차이 정책 분류, 핑거프린트 기반 면제 후 재비교 통과, 사인오프 영수증 서명·변조 거부(`payload digest mismatch`)가 검증된다.
- **AC-V2-05** — 순환 반응(`NAVIGATE`, `BACK`, `ON_DRAG`, `URL`)이 포함된 프로토타입 그래프 컴파일 및 `device_farm.plan_matrix` 호환 스펙 변환이 검증된다.
- **AC-V2-06** — Figma 샌드박스 모의 실행에서 원본 프레임 무변경(place/toggle/clear)과 페이지 소유권 기반 점프(`jumpToDiscrepancy`), CSP/XSS 이스케이프, 라이브 토큰 5종 출력 및 스튜디오–데몬 왕복이 검증된다.

## 근거 경계

이 디렉터리의 단위·모의 통합 테스트는 로컬 루프백 서버, 모의 UI 트리, 합성 PNG 프레임에 대한 계약과 성능 지표를 검증합니다. 실제 Figma Desktop 세션과 물리/로컬 시뮬레이터·에뮬레이터 환경에서의 시각·동작 인수는 사용자가 직접 승인·실행해 확보한 리비전 및 사인오프 영수증으로 별도 확인합니다. [정본 그래프](graph.json)

## 실환경 QA 회고 반영 계약 (사전 점검 · 관측 분리 · 루프백 스튜디오 · 이미지 모듈 분리)

- `REQ-V2-QA-HARDENING` — `prototype_journey.py preflight` 및 `device_farm.py` `execution_state`, `capture_state`와 `dom_observation_state` 분리, `jump` 전후 선택·뷰포트·배율 델타 보고, 동적 `asset-export` 거부 및 정적 네이티브 export 경로 안내, `device_review_studio.py serve` 루프백 종료 안정화(`SIGTERM`) 및 이미지 코덱 모듈 분리를 제공한다.
- `AC-V2-QA-HARDENING` — 단위 회귀 테스트(`test_device_review_studio`, `test_design_device_diff`, `test_prototype_journey`, `test_device_farm`)가 모두 통과한다.
