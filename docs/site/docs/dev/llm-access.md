---
title: 문서를 AI 도구에 제공하기
slug: /dev/llm-access
sidebar_position: 5
description: 언어별 llms.txt 인덱스와 llms-full.txt를 이용해 필요한 문서를 AI 도구에 전달합니다.
---

Figma Flow 문서 사이트는 한국어와 일본어 문서를 텍스트로도 제공합니다.

- **한국어** — `/llms.txt` 인덱스, `/llms-full.txt` 전체 텍스트
- **일본어** — `/ja/llms.txt` 인덱스, `/ja/llms-full.txt` 전체 텍스트

## 도구에 필요한 페이지 전달하기 {#pass-pages-to-tools}

1. 문서 사이트 주소에 사용할 언어의 `llms.txt` 경로를 붙입니다.
2. 연결 문제처럼 범위가 좁은 질문은 인덱스에서 관련 페이지를 골라 전달합니다. 릴리스 절차 전체를 읽어야 할 때는 `llms-full.txt`를 사용합니다.
3. 답변이나 실행 절차에는 사용 중인 플러그인 버전을 함께 알려 주세요. 버전별 설치·검증 명령은 선택한 Git 태그의 `docs/guide.md`와 `CONTRIBUTING.md`에서 확인합니다.

문서 인덱스는 사용자 가이드와 개발자 가이드의 공개 텍스트를 담습니다. 현재 Figma 연결과 작업 결과는 승인된 로컬 작업공간의 상태와 영수증에서 확인하세요.
