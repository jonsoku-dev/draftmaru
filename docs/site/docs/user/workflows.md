---
title: Codex에 작업 요청하기
slug: /user/workflows
sidebar_position: 3
description: Figma Design 읽기, 디자인 방향 선택, 변경 감시와 실행 결과의 확인 방법입니다.
---

## 대상과 허용 범위 적기 {#scope-and-targets}

Design 탭에서 **Figma Flow**를 열고 대상 레이어를 선택합니다. Codex 요청에 파일, 페이지, 읽거나 수정할 항목을 적습니다. 여러 Design 파일을 열어 두면 Codex가 각 탭의 연결을 조회해 해당 파일을 선택합니다. 한 파일의 작업은 순서대로 진행합니다.

| 목적 | Codex 요청 예시 |
| --- | --- |
| 선택한 레이어 확인 | “온보딩 파일의 로그인 페이지에서 선택한 버튼 하나의 위치와 크기를 읽어 줘. 변경 없이 실제 읽기 결과만 알려 줘.” |
| 방향이 정해진 제작 | “이 디자인 시스템으로 예약 확인 화면 한 안을 만들어 줘. 제작할 Design 파일과 페이지를 먼저 확인하고, 결과 프레임과 연결된 화면 사양을 보여 줘.” |
| 여러 방향 비교 | “같은 브리프로 예약 확인 화면 두 안을 비교해 줘. 검토 화면과 후보 ID를 보여 주고 내가 하나를 고르면 제작을 준비해 줘.” |
| 디자인에서 에셋 내보내기 | “이 페이지에서 선택한 카드만 PNG로 내보내 줘. 파일별 크기와 내보내기 결과를 확인해 줘. 앱에서 교체할 이미지는 비교 결과를 본 뒤 내가 선택할게.” |

구체적인 방향이 있으면 한 안으로 진행합니다. 비교를 요청하면 Codex가 현재 후보를 보여 주고 선택을 기다립니다. 작업 중 쓰기 범위를 바꾸려면 새 대상을 명시하세요. Figma 파일의 실제 권한은 계속 적용됩니다. [에셋 교환 상세 절차](https://github.com/jonsoku-dev/figma-flow/blob/main/docs/asset-exchange.md)

## 현재 페이지의 변경 감시하기 {#watch-live-changes}

> 지금 열어 둔 Design 페이지의 변경을 감시해 줘. 바뀐 속성을 새로 읽고 그래프 미리보기를 보여 줘. 현재 Codex 대화에 알려 주고, 로컬 파일 반영은 내가 따로 요청할 때 진행해.

감시 중에는 해당 페이지, 플러그인 패널, 로컬 서버와 감시 프로세스를 열어 둡니다. 이벤트는 변경된 노드와 속성 이름을 기록합니다. 값은 서명된 읽기 작업으로 다시 확인합니다. Codex 대화로 알림을 요청하면 변경 건수, 제한된 속성 이름, 로컬 영수증 경로가 대기열에 들어갑니다. `queued`는 대기열이 알림을 받았다는 뜻입니다.

연결이 끊기거나 페이지가 바뀌면 수신 공백이 생길 수 있습니다. 현재 값을 다시 읽고 미리보기를 확인하세요. 감시가 끝나면 Codex에 종료를 요청하고 상태가 `stopped`인지 확인하세요. [이벤트와 감시의 상세 계약](https://github.com/jonsoku-dev/figma-flow/blob/main/specs/live-change-sync/spec.md)

## 작업 결과와 영수증 확인하기 {#check-results-and-receipts}

Codex에 **작업 ID, 최종 상태, 실제 읽기 파일을 확인한 결과**를 요청하세요. 접수만 된 작업은 아직 완료 결과가 없습니다. 에셋 작업은 개별 항목이 실패할 수 있으므로 항목별 상태도 확인합니다. 디자인 승인이나 웹과의 일치는 해당 시안과 측정 근거를 보고 별도로 판정합니다.

웹 화면을 Figma로 가져온 뒤에는 적용 영수증의 `layout_drifts`에 `reason`이 남았는지 확인하고, 실제 `read` 결과로 `inspect-flow --require-text-geometry`를 실행해 문구 겹침·정렬·넘침을 점검합니다. [생성 단계의 문구 배치 확인하기](https://github.com/jonsoku-dev/figma-flow/blob/main/docs/guide.md#generation-text-layout)

:::caution
캔버스 쓰기가 `uncertain`이라면 같은 작업을 다시 보내기 전에 현재 페이지를 읽어 무엇이 반영됐는지 확인하세요. 결과가 불확실한 요청의 영수증과 작업 ID를 보관합니다.
:::

## 멀티 디바이스 구현 비교와 스튜디오 (v2.0) {#multi-device-verify}

iOS Simulator, Android Emulator, 루프백 WebView CDP 실행 결과를 Figma Design 프레임과 직접 대조할 때는 `figma_feature.py route "device farm"` 또는 `"design device diff"`로 절차를 확인하세요. 승인 해시로 매트릭스 실행을 고정한 뒤 3계층 비교(토큰 색차·타이포·터치 타겟/키보드 가림·OS 크롬 마스킹 SSIM)와 비파괴 캔버스 오버레이(`[Figma Flow · Device Verify]`), 릴리스 사인오프 영수증을 생성할 수 있습니다. [멀티 디바이스 검수 가이드](https://github.com/jonsoku-dev/figma-flow/blob/main/docs/guide.md#device-design-verify) · [사양 및 그래프](https://github.com/jonsoku-dev/figma-flow/blob/main/specs/device-design-verify/spec.md)
