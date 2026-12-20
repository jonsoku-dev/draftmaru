---
title: 구조와 실행 경계
slug: /dev/architecture
sidebar_position: 2
description: Codex의 작업 준비부터 Figma 호스트의 실행, 로컬 영수증과 정본 그래프까지 이어지는 구조입니다.
---

Codex가 요청을 받아 같은 컴퓨터의 로컬 릴레이에 작업을 넣습니다. 사용자가 시작한 Figma 개발 플러그인의 호스트가 준비된 작업을 실행하고, Codex는 로컬에 저장된 실제 읽기 결과와 영수증을 확인합니다.

- **작업 준비** — `tools/figma_workspace.py`가 사용자 소유 개발 ID로 고정 작업공간을 만들고 대상 파일, 페이지, 작업 리비전을 지정한 패키지를 준비합니다.
- **로컬 릴레이** — `tools/figma_control.py`가 인증된 세션을 확인하고, 대상 파일의 작업을 접수하며, 실행 결과를 비공개 작업공간에 저장합니다.
- **Figma 호스트** — `figma-bridge/workspace_host.js`와 네이티브 실행기가 현재 파일·페이지·권한을 확인하고 허용된 작업을 실행합니다.
- **패널 뷰어** — `panel-ui/src/app.jsx`가 Figma iframe에 상태와 선택을 표시합니다. `tools/plugin_panel.py`가 패널에 오프라인 자산을 포함합니다.
- **그래프 동기화** — `tools/graph_sync.py`와 `tools/figma_follow.py`가 읽기 결과를 그래프의 연결 관계에 대조하고, 허용된 경우 지원되는 값을 반영합니다.

## 파일 범위와 결과 상태 {#file-scope-and-status}

작업 종류에 따라 실행할 수 있는 동작이 정해집니다. 예를 들어 `discover`는 `read`만, `native-edit`는 `read`와 준비된 계획의 `apply`를 지원합니다. 서로 다른 파일의 세션은 각각 지정할 수 있습니다. 한 파일 안에서는 실행이 직렬화됩니다.

`run --no-wait`의 응답은 접수 기록입니다. `status`로 종결 결과를 확인하고 `readback`을 열어 실제 대상과 값이 맞는지 대조합니다. 작업의 실행 성공, 개별 항목의 결과, 디자인 승인 및 웹과의 일치는 각각 근거가 필요합니다. [Codex 릴레이 계약](https://github.com/jonsoku-dev/figma-flow/blob/main/specs/codex-relay/spec.md)

## 그래프를 기준으로 변경하기 {#graph-driven-changes}

요구사항, 화면, 코드, 검증을 안정적인 ID로 연결합니다. 기능을 바꿀 때는 실제 사용 장면에 연결된 인수 조건과 해당 정본 그래프를 먼저 확인하세요. 그래프, Figma의 읽기 결과와 웹의 실측값을 비교할 때는 같은 범위와 입력을 사용합니다.

역동기화는 변경 이벤트를 받아 Figma의 현재 값을 다시 읽고 그래프 반영 후보를 만듭니다. 수신 공백, 리스너 중단, 세션·커서 불일치가 확인되면 자동 반영은 검토 대기 상태로 전환됩니다. 실제 Figma 바인딩 수정은 별도의 서명된 작업이 필요합니다. [라이브 변경 동기화 계약](https://github.com/jonsoku-dev/figma-flow/blob/main/specs/live-change-sync/spec.md)

## v2.0 영속 데몬과 멀티 디바이스 파이프라인 {#daemon-and-device-pipeline}

- **영속 데몬·바이너리 저장소** — `tools/figma_daemon.py`가 WebSocket(`/control/ws`, `FFBL` 바이너리 프레임)과 UDS JSON-RPC(`tools/ff_rpc.py`)를 처리하고, `tools/blob_store.py`와 `tools/dynamic_plan.py`가 대용량 이미지·서명된 무재실행 계획을 관리합니다. `figma-bridge/native_fast_read.js`와 `figma-bridge/device_overlay.js`는 플러그인 `code.js`에 함께 번들됩니다.
- **멀티 디바이스 팜·비교·스튜디오** — `tools/device_farm.py`·`framework_adapters.py`가 병렬 디바이스 관측을 수행하고, `tools/design_device_diff.py`·`prototype_journey.py`·`device_review_studio.py`·`live_token_bridge.py`가 3계층 비교, 여정 컴파일, HMAC-SHA256 사인오프와 CSP 적용 검수 UI를 제공합니다. [멀티 디바이스 검수 계약](https://github.com/jonsoku-dev/figma-flow/blob/main/specs/device-design-verify/spec.md)
