---
title: 로컬에서 수정하고 검증하기
slug: /dev/local-development
sidebar_position: 3
description: 변경 소유권과 영향받는 검사를 확인하고 Figma Design에서 실제 결과를 검증합니다.
---

저장소 루트에서 작업합니다. Node 버전은 `.nvmrc`에 맞춥니다. Python 의존성은 저장소 밖의 가상환경에 설치합니다. Figma Flow 패널의 npm 프로젝트는 `panel-ui/`에 있습니다. [개발 기여 안내](https://github.com/jonsoku-dev/figma-flow/blob/main/CONTRIBUTING.md)

## 유출 검사 훅과 기본 검사 {#publish-guard-and-checks}

```sh
git config core.hooksPath .githooks
python3 -B tools/publish_guard.py tree
python3 -B tools/maintenance.py check
```

첫 명령은 커밋과 푸시 전에 유출 검사를 실행하는 훅을 켭니다. 나머지 두 명령은 추적 파일의 개인 경로·토큰·내부 기록 경로와 코드 경계를 검사합니다.

## 패널 빌드와 격리된 테스트 실행하기 {#build-and-isolated-tests}

패널 소스를 바꿨다면 빌드 결과를 재생성하고 변경한 소스와 함께 검토합니다.

```sh
npm --prefix panel-ui ci --ignore-scripts
npm --prefix panel-ui run build
git diff -- figma-bridge/assets
```

가상환경에서 필요한 Python 테스트와 Node 계약 검사를 실행합니다. `test_env.py`는 명령마다 별도의 임시 XDG 설정을 사용합니다. 저장소 루트에서 실행하고, 사용자 셸 별칭의 영향을 피하려면 `command grep`을 쓰거나 가상환경의 `python3 -B`를 명시적으로 호출하세요.

```sh
python -m pip install -r requirements-optional.txt
python3 -B tools/test_env.py python3 -B -m unittest discover -s tests
python3 -B tools/test_env.py python3 -B tools/graph_governance.py test-other-suites
```

패널 그래프나 구현·검증 정책을 변경했다면, 실제 비교 기준을 지정해 `python3 -B tools/graph_governance.py verify --base origin/main`처럼 집계 검사를 실행합니다. 기준에 따라 `origin/main`을 해당 커밋이나 브랜치로 바꾸세요. [유지보수 검증 절차](https://github.com/jonsoku-dev/figma-flow/blob/main/docs/maintenance-verification.md)

## 실제 Figma에서 인수 조건 확인하기 {#verify-in-figma}

1. 테스트 전용 Design 파일과 작업공간을 사용합니다. 후보 버전과 Figma가 실제로 로드한 구현·세대를 확인합니다.
2. 기본 사용 환경인 Computer Use와 훅을 끈 경로에서 사용자 흐름을 실행합니다. 패널 UI는 실제 렌더링, 테마, 키보드 및 오류 상태를 확인하고, Figma 작업은 실행이 반환한 실제 노드 값과 비교합니다.
3. 정적 검사, 자동 테스트, 브라우저 관찰과 Figma Desktop 관찰을 각각 기록하세요. 선택적 테스트에서 운영 자료가 부족했다면 그 사유를 남기고, 테스트 실행이 만든 임시 원본은 판정 후 해당 실행 범위에서 정리합니다.
