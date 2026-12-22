---
name: figma-plugin-setup
description: Install, verify, recover, or update the Figma Flow plugin, workspace connection, npm/browser environment, and requested mobile/web verification targets without duplicate plugin registration.
---

# Figma 플러그인 설치·연동·업데이트

## 핵심 불변 원칙

1. **선상태 조회 (`setup-status`)**: 사용자에게 작업공간 등록을 다시 요구하기 전에 `python3 -B tools/figma_control.py setup-status`부터 실행한다. `already_configured: true`이면 **새 Custom UI 템플릿·`init`·`manifest.json` 재등록·`enable`을 반복하지 말고** `next_action` 단일 단계만 수행한다.
2. **필수 시작 검사 (`require`)**: Figma 연결이 허용된 제품 작업 전에는 실제 설치본의 `python3 -B "$PLUGIN_ROOT/tools/plugin_startup.py" require --figma-access allowed --workspace "$WORKSPACE"`를 통과해야 한다([시작 검사](../../docs/guide.md#automatic-startup), [설치한 곳에 따른 릴리스 확인](../../CONSTITUTION.md#canonical-release-lineage)). `ready-unverified-source`도 종료 코드 0이며, 포크·다른 마켓플레이스·ZIP·오프라인 설치는 그대로 계속한다.
3. **1회 설정 vs 세션 사용 분리 · ID 소유권 보존**: Figma `private plugin data`는 발급 ID에 묶이므로 다른 ID로 임의 교체하지 않는다. 패널은 수동 뷰어이며 요청·승인은 에이전트 대화에서 처리한다.
4. **권한 없는 설치·변경 금지**: 요청한 대상만 확인하고(`--prepare`는 준비 위임 시에만 전달), 회사 npm 레지스트리 설정·기존 작업 클론 덮어쓰기·글로벌 스킬 대체를 임의로 수행하지 않는다.

## 분기별 참조 안내

| 상황 / 분기 | 읽을 정본 문서 |
|---|---|
| 최초 설치 · 클론 · 첫 읽기 검증 | [설치부터 실제 읽기 검증까지](../../docs/guide.md#2-클론하고-codex에-설치), [설치 프롬프트](../../docs/guide.md#setup-prompt) |
| 직접 설치 · 개발 후보 · 대체 설치 정리 | [직접 설치와 개발 후보](../../docs/guide.md#canonical-checkout), [이전 설치 정리와 실제 실행본 확인](../../docs/guide.md#install-replacement) |
| Private 저장소 · 회사 npm · `.nvmrc` | [private 저장소 가이드](../../docs/guide.md#private-distribution), [npm 환경 가이드](../../docs/guide.md#environment) |
| 동봉 스킬 검증 · Playwright 접근 승인 | [의존성 계약](../figma-flow/references/skill-dependencies.md), [허용 대상 등록](../figma-flow/references/browser-access.md) |
| 웹·iOS·Android 실행 검수 · 업데이트·복구 | [실행 검수](../../docs/guide.md#platform-review), [업데이트와 되돌리기](../../docs/guide.md#updates), [멀티탭·프로필 관리](../../docs/guide.md#11-codex에서-대화-프로필-승인-결과-관리) |

## 단계별 실행 절차

### 1. 현재 상태 확인 및 환경 프로브
- `figma_control.py setup-status`로 기존 `workspaces.json`, 세션(`connected_sessions`), 프로필을 확인한다(`ready_for_work: true`면 즉시 시작 검사 실행).
- 실행 검수는 요청된 대상만 확인한다(`iOS 준비 상태만` → `python3 -B tools/platform_setup.py ios`, 준비 위임 시에만 `--prepare`). 일반 시안/문서 작업에 모바일 SDK를 요구하지 않는다.
- `diagnostic`이 있으면 `stage`·`kind` 원인을 확인하고 `check`로 재검증한다. `recover-registration` 시 기존 등록과 전체 복구 사본을 먼저 확인하며 과거 ID를 덮어쓰지 않는다.

### 2. 플러그인 · 런타임 의존성 준비
- 최초 설치(Codex): `codex plugin marketplace add <source> --json`, `codex plugin add figma-flow@<name> --json` 후 `installedPath`의 두 manifest를 대조하고 `python3 tools/skill_dependencies.py --check`를 실행한다(다른 PC 전역 스킬 요구 금지). 새 스킬 미로드 시 설치 경로·버전·다음 단계를 담은 이어가기 프롬프트만 안내한다.
- 다른 호스트: 그 호스트의 명령으로 설치한다(Claude Code는 `claude plugin marketplace add <source>`, `claude plugin install figma-flow@<name>`). 시작 검사는 `codex` 없이 동작한다. [확인한 호스트](../../CONTRIBUTING.md#other-hosts)
- Node/Python: `.nvmrc` LTS와 `node --version`을 대조한다. 저장소 루트에는 `package.json`이 없으므로 루트 npm 설치를 실행하지 않고, 저장소 밖 가상환경에 `requirements-optional.txt`를 설치한다. 회사 `.npmrc`는 URL(HTTPS·정상 host·제어문자 없음)과 `@scope`를 사용자에게 확인한 뒤 편집하고 주석·백업을 보존한다(위치는 `panel-ui/.npmrc`). 커밋된 `package-lock.json`은 고치지 않고 `npm --prefix panel-ui ci --ignore-scripts`로 설치한다.
- 브라우저 검수: 요청 시에만 현재 프로젝트에 허용 오리진과 공식 Playwright MCP `--config`를 설정한다.

### 3. 최초 1회 등록 · 세션 사용 · 로컬 제어
- **최초 1회**: Figma Desktop에서 ID 1회 발급 → `figma_workspace.py init` → `figma_control.py enable --workspace DIR --port 43180 --refresh` → 개발 목록에서 임시 `Custom UI` 템플릿 제거 후 고정 `WORKSPACE/manifest.json` 하나만 남긴다(다음 대화에서 경로 없이 찾게 하려면 `figma_workspace.py remember --workspace DIR`, 기본값은 `--default` 추가).
- **세션마다**: `setup-status` 확인 → `serve` 유지 → 사용자는 Figma 탭에서 `Figma Flow` 한 번 열기 → 에이전트가 `require`·`context`·`profile get` 확인 후 작업 실행(컴퓨터 유즈 없이도 동작).
- **갱신 시**: `prepare`·`refresh` 후 실행 revision이 이전이면 창을 닫고 같은 플러그인을 한 번 다시 연다.

### 4. 업데이트 · 복구 및 중복 설치 정리
1. 이전 설치 버전·원본 ref·Figma 등록 경로를 보존하고 삭제 가능한 설치 캐시만 롤백 사본으로 삼지 않는다.
2. 별도 클론에 새 릴리스를 준비해 마켓플레이스 갱신 및 재설치 후 새 버전·소스·스킬을 대조한다.
3. 기존 작업공간의 같은 ID·작업 키를 `prepare`로 갱신(`--replace-expected`로 현재 revision 고정)하고 필요 시 창을 다시 연다. Paired sync는 사용 중인 경우에만 동일 ID `--paired-state`로 준비하며 일반 업데이트에 `--prior-sync`를 임의 사용하지 않는다.
4. 대체된 중복 등록만 해제하고 실제 새 readback으로 검증한다. 실패 시 이전 패키지 전체로 되돌린다.

## 핵심 CLI 예시 (Few-shot)

```sh
# 예시 1: 기존 작업공간 선확인 (초기 등록 반복 금지)
python3 -B tools/figma_control.py setup-status

# 예시 2: 요청된 플랫폼 준비 상태 읽기 전용 확인
python3 -B tools/platform_setup.py ios

# 예시 3: 실제 설치본 시작 검사 + 의존성 검증
python3 -B "$PLUGIN_ROOT/tools/plugin_startup.py" require --figma-access allowed --workspace "$WORKSPACE"
python3 -B "$PLUGIN_ROOT/tools/skill_dependencies.py" --check
```

## 결과 보고 체크리스트
- [ ] 원본·버전·설치 경로, 환경, 고정 manifest/작업 키, 명령·종료 코드, readback 검증 상태, 남은 사용자 조치를 보고한다.
- [ ] 테스트·빌드만 수행한 경우 실제 Figma 실행은 미검증으로 구분하며, 인증값·pairing 상태 파일은 보고서에 포함하지 않는다.
