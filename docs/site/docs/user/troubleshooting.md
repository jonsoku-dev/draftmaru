---
title: 연결과 실행 문제 해결
slug: /user/troubleshooting
sidebar_position: 4
description: 로컬 서버, Figma 등록, 런타임 세대와 불확실한 작업 결과를 확인합니다.
---

Figma 패널의 **연결 정보**를 열어 플러그인 ID, 포트, 세대와 마지막 확인 시각을 확인합니다. Codex에 현재 단계와 오류 문구를 알려 주면 `setup-status`, `sessions`, `status`로 원인을 확인할 수 있습니다.

연결이나 작업에 문제가 있으면 펫이 할 일을 알려 줍니다. **문장 복사**를 눌러 Codex 대화에 붙여 넣으면 Codex가 확인과 복구를 이어서 합니다.

| 보이는 상태 | 확인할 것 |
| --- | --- |
| 제어 연결 설정이 아직 반영되지 않았습니다 | ID 발급용 임시 템플릿을 열었는지 확인합니다. 고정 작업공간의 개발 등록을 열고, 그 등록에 누락된 설정이 있는지 Codex에 확인을 요청합니다. |
| 서버 미연결 또는 응답 없음 | Codex에 Figma Desktop과 같은 컴퓨터에서 같은 작업공간의 `serve`가 실행 중인지, 패널에 보이는 포트와 일치하는지 확인해 달라고 요청합니다. |
| 로컬 제어 인증 거절 | Codex에서 `setup-status`로 실제 작업공간을 찾습니다. 필요한 경우에만 `enable --refresh`로 제어 설정을 갱신한 뒤 같은 패널을 다시 엽니다. |
| 작업공간 갱신 후 재실행 필요 | 열린 플러그인 창을 닫고 같은 페이지에서 같은 개발 등록을 다시 엽니다. |
| 파일이나 페이지 문맥 불일치 | 현재 패널의 파일·페이지·선택을 확인하세요. Codex에 실제 파일과 페이지를 지정하고 같은 대상을 가리키는 중복 패널을 닫습니다. |
| 마지막 작업 일부 실패 또는 미확인 | 작업 ID로 최종 상태와 영수증을 확인합니다. 쓰기 결과가 미확인이면 현재 페이지를 다시 읽어 반영된 내용부터 확인하세요. |

## 문구가 겹치거나 정렬이 어긋날 때 {#text-layout-issues}

웹 화면을 가져올 때 Figma의 실제 글꼴 폭·줄 높이가 브라우저 측정과 다르면 생성 단계가 위치만 보정합니다. 4px 안에서 풀 수 없으면 부모·비텍스트 경계 안에서 겹침을 먼저 없애고(`text_misaligned`), 자리가 없을 때만 경계 안에서 겹침 폭을 최소화하며(`text_overlap`) `layout_drifts`에 `reason`을 남깁니다.

- 적용 영수증의 `layout_drifts`에서 `reason` 원문과 `element_id`를 확인합니다.
- 실제 `read` 결과로 `inspect-flow --require-text-geometry`와 HTML 보고서를 실행해 실패 종류(`text_misaligned`, `text_overlap`, `text_overflow`)와 요소 번호를 확인합니다.
- 원본 웹의 칸 폭·간격·글꼴(설치된 글꼴 사용, Figma로 옮겨지지 않는 `font-feature-settings: "palt"`·음수 `word-spacing` 제거)을 고쳐 다시 캡처·생성하거나, Figma에서 직접 조정한 뒤 다시 `read`합니다. 수동 편집한 프레임은 재적용 시 보존됩니다. [생성 단계의 문구 배치 확인하기](https://github.com/jonsoku-dev/figma-flow/blob/main/docs/guide.md#generation-text-layout)

## 업데이트 뒤 처음 읽기 확인하기 {#verify-after-update}

업데이트 전에 진행 중이거나 결과가 미확인인 작업을 확인하세요. Codex가 이전 설치의 복구 사본과 등록 작업공간을 보존한 뒤, 대상 환경에서 대체된 항목만 정리하도록 요청합니다. 새 설치 경로의 런타임과 Figma 패널의 버전·구현·세대를 대조하고, 같은 등록에서 실제 레이어 읽기를 한 번 수행합니다. [설치 교체와 되돌리기 절차](https://github.com/jonsoku-dev/figma-flow/blob/main/docs/guide.md#install-replacement)

공개 이슈에는 버전, 실패한 단계, 기대값, 관찰한 오류를 적으세요. 실제 파일 키, 초대 링크, 작업공간 인증값과 원본 영수증은 비공개로 보관합니다.
