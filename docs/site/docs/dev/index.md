---
title: 개발자 가이드
slug: /dev
sidebar_position: 1
description: Figma Flow 코드 구조, 로컬 검증, 릴리스 및 문서 자동 수집 경로입니다.
---

Figma Flow의 변경은 실제 Figma Design 사용 장면과 정본 그래프의 인수 조건에 연결합니다. 처음 수정하는 영역이라면 저장소의 [제품 헌법](https://github.com/jonsoku-dev/figma-flow/blob/main/CONSTITUTION.md)과 [기능 명세 목록](https://github.com/jonsoku-dev/figma-flow/blob/main/specs/README.md)에서 해당 계약을 찾으세요.

- [구조와 실행 경계](./architecture.md)에서 Codex, 로컬 릴레이, Figma 호스트와 그래프의 책임을 확인합니다.
- [로컬에서 수정하고 검증하기](./local-development.md)에서 변경 영향 분석, 빌드와 실행 검사를 시작합니다.
- [릴리스 준비와 배포 검증](./release.md)에서 후보 ZIP의 출처와 실제 설치본을 확인합니다.
- [문서를 AI 도구에 제공하기](./llm-access.md)에서 언어별 문서 인덱스와 전체 텍스트를 찾습니다.
