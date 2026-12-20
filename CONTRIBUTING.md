# 개발과 릴리스

푸시 전 유출 검사 훅을 먼저 켭니다: `git config core.hooksPath .githooks` ([공개 전 유출 검사](#publish-guard))

## Figma 작업을 변경할 때

Figma Desktop의 진입점은 비공개 작업공간의 고정 `manifest.json`입니다. Codex 플러그인 소스에는 생성기와 패널 템플릿을 두고, 프로젝트 데이터·채팅 연결 키·실행 결과는 작업공간에 둡니다.

| 변경 대상 | 소유 코드 | 검증할 경계 |
|---|---|---|
| 작업 준비와 갱신 | [figma_workspace.py](tools/figma_workspace.py) | 허용된 생성기와 원본 선택·파일 핀, 변경 전 리비전, 중단 후 같은 매니페스트로 복구 |
| 목록과 작업 전환 | [workspace_host.js](figma-bridge/workspace_host.js) | 지정 파일에서만 열기, 실행 중 이동 차단, 이전 패널의 응답 격리 |
| 실제 디자인 작업 | `figma_bridge.py`, `figma_draft.py`, `graph_sync.py`와 [네이티브 실행기](figma-bridge/) | 작업의 실제 Figma 읽기 결과, 적용 범위, 저장 JSON 계약 |
| 테마와 패널 | [React 공통 컴포넌트](panel-ui/src/components.jsx), [CSS 계층](panel-ui/src/styles/index.css), [오프라인 렌더러](tools/plugin_panel.py) | 실제 생성 HTML의 밝은·어두운 테마, 좁은 폭, 키보드, 진행·실패·복구 상태 |
| 채팅 전달 | [workspace_chat.js](figma-bridge/workspace_chat.js), [로컬 연결](tools/workspace_chat.py) | 현재 작업의 채팅·리비전에만 전달, 미리보기와 본문 일치, 중복 전송 방지 |

작업 종류를 추가하려면 원래 생성기의 입력 검증을 먼저 통과시키고 작업 목록에서 같은 등록으로 열어 봅니다. Figma 호스트 객체의 불변 속성, 플러그인 ID별 데이터 소유권, 실제 글꼴·바인딩 동작은 브라우저나 가짜 호스트와 다를 수 있습니다. 패널 표시와 실제 네이티브 작업을 각각 확인하고, 예시 JSON과 운영 증거를 구별해 기록합니다. [사용자 절차](docs/guide.md)

React 패널을 수정할 때는 [프런트엔드 빌드와 상태 소유권](panel-ui/README.md)을 따릅니다. 전체 통합 UI는 공통 React 셸과 Lucide React 아이콘을 사용합니다.

## 변경 검증

Node는 `.nvmrc`에 고정된 LTS를 사용합니다. 회사 npm 레지스트리는 사용자가 제공한 실제 URL·적용 범위를 확인해 프로젝트 `.npmrc`에 설정합니다. 인증값은 저장소에 넣지 않습니다. npm·pnpm·Yarn·Bun lockfile은 GitHub에 올리지 않으며, `.gitignore`와 실제 추적 파일을 모두 확인합니다. 루트에는 `package.json`이 없으므로 `npm install`/`npm ci` 대신 아래 기존 검사 명령을 사용합니다. [환경 설정과 추적 해제 절차](docs/guide.md#environment)

저장소 밖의 가상환경에 `requirements-optional.txt`를 설치합니다. Python 3.13, Node.js 26, Codex CLI 0.165.0을 사용한 검사 명령입니다. 코드 실행 격리 테스트는 실제 `codex sandbox` 실행 파일을 필요로 합니다. 공개 CI는 macOS에서 공식 Codex 네이티브 바이너리의 SHA-256을 확인하고 읽기 전용 OS 샌드박스를 실행합니다. Ubuntu hosted runner에서는 bubblewrap의 루프백 설정이 거부됐습니다.

Python 모듈은 [python-modular-architecture](skills/python-modular-architecture/SKILL.md) 규칙에 따라 `tools/` 아래 평탄한 sibling 모듈로 분리하고 파일당 `1,200`줄 이하·순환 import 0건·`graphDecoding` 최상위 함수 유지를 검사합니다.

```sh
python3 -B skills/python-modular-architecture/scripts/audit_python_architecture.py --root . --max-lines 1200 --check
python3 -B tools/test_env.py python3 -B -m unittest discover -s tests
python3 -B tools/test_env.py node --test tests/*.cjs
python3 -B tools/test_env.py python3 -B -m unittest discover -s examples/native-direction-review -p test_demo.py
```

표준 테스트 실행기 `tools/test_env.py`는 명령마다 권한 0700인 임시 XDG 설정 경로를 만들고 자식 프로세스에 전달합니다. 정상 종료와 실패 뒤에 임시 경로를 정리합니다. 로컬 재현과 별도 프로브도 같은 실행기를 사용하세요. 영구 등록을 시험할 때는 그 안에서 만든 합성 workspace와 레지스트리를 사용합니다. `maintenance.py verify`와 `graph_governance.py verify`의 명명된 Node 계약 검사와 `test-other-suites`는 직접 실행해도 자신의 테스트 자식에 매번 별도 임시 설정 경로를 제공합니다.

위 명령은 저장소 루트에서 실행합니다. 사용자 셸 별칭의 영향을 피하려면 `command grep`을 쓰거나 가상환경의 `python3 -B`를 명시적으로 호출하세요.

검사 명령을 파이프로 연결하면 마지막 명령의 종료 코드만 보일 수 있습니다. 명령별 종료 코드와 skip 사유를 확인하세요. 깨끗한 클론에는 외부 캠페인의 회귀 레이아웃과 운영자가 제공하는 네이티브 읽기 자료가 없습니다. `FIGMA_DRAFT_LIVE_MANIFEST`와 `FIGMA_DRAFT_LIVE_READBACK`에 제공 권한이 있는 실제 시안 자료를 지정해 선택적 검사를 실행할 수 있습니다. 증거·실행 출력은 저장소 바깥에 둡니다.

로컬 참고 ZIP·압축 해제 폴더·임시 증거·캡처는 저장소나 공유 배포에 넣지 마세요. 아래 유출 검사가 이런 경로의 추적을 거절합니다.

<a id="publish-guard"></a>

## 공개 전 유출 검사

`tools/publish_guard.py`가 추적 파일과 빌드 결과에서 개인 절대 경로, 토큰·키 형식, 비공개 용어, 내부 기록 경로를 찾습니다. 푸시할 커밋의 작성자·커미터 이메일과 푸시 계정도 확인합니다. `.githooks/pre-commit`은 트리 검사를, `.githooks/pre-push`는 전체 검사를 실행하고 위반이 있으면 멈춥니다. 클론마다 한 번 `git config core.hooksPath .githooks`로 켭니다. 훅이 꺼져 있으면 `tools/test_env.py`가 경고합니다.

```sh
python3 -B tools/publish_guard.py tree                       # 커밋 전 트리
python3 -B tools/publish_guard.py commits origin/main..HEAD   # 아직 올리지 않은 커밋
```

`pre-push` 훅은 `publish_guard.py push`로 푸시 계정과 푸시되는 모든 커밋, 그리고 주석 태그의 메시지와 태거 이름을 검사합니다. CI의 `test (other suites)` 작업도 같은 검사를 실행하지만 알림용이며 병합을 막지 않습니다.

- 개인 절대 경로와 토큰 검사는 어디서나 동작하고, Git 없이 ZIP으로 받은 폴더에서도 `tree`가 디스크의 파일을 검사합니다. UTF-16·UTF-32로 저장한 텍스트(Windows PowerShell 리디렉션 출력 등)도 UTF-8 텍스트와 같은 줄 번호로 보고합니다. 커밋 이메일, 비공개 용어, 내부 기록 경로, 푸시 계정은 유지자용 검사입니다. 원격(CI에서는 `GITHUB_REPOSITORY`)이 [.github/push-accounts.json](.github/push-accounts.json)에 등록된 github.com 저장소일 때만 동작하고, 포크·미러·GitHub가 아닌 원격·원격 없는 복사본에서는 건너뜁니다. 훅은 `core.hooksPath`를 켠 클론에서만 동작하고, 훅이 꺼져 있다는 경고도 등록된 저장소의 클론에서만 나옵니다.
- 비공개 용어는 저장소에 적지 않습니다. 로컬에서는 `~/.config/figma-flow/guard-terms`에 한 줄에 하나씩 적고, CI에서는 Actions 시크릿 `PUBLISH_GUARD_TERMS`(줄바꿈 구분)로 전달합니다. 둘 다 없으면 이 항목만 건너뜁니다.
- 커밋 이메일은 현재 `gh` 로그인 계정의 noreply 주소와 `git config --local --add figmaflow.allowedEmail <주소>`로 각자 등록한 주소만 허용합니다. CI에서는 시크릿 `PUBLISH_GUARD_EMAILS`가 있을 때만 이 항목을 검사합니다.
- 푸시는 현재 `gh` 로그인 계정이 대상 저장소의 소유자이거나, 소유 조직의 구성원이거나, [.github/push-accounts.json](.github/push-accounts.json)에 그 저장소 이름으로 등록된 계정일 때만 허용합니다. 계정을 추가하려면 `python3 -B tools/publish_guard.py accounts add OWNER/REPO LOGIN`을 실행하거나 파일에 한 줄을 추가합니다. 항목은 저장소 이름별로 따로 적용되므로 원본의 항목이 포크에 적용되지 않습니다. 등록된 github.com 저장소로 푸시할 때 `gh`가 없거나 로그인하지 않았으면 푸시를 멈춥니다. `gh auth login` 후 다시 푸시하세요. 다른 호스트나 등록되지 않은 저장소로의 푸시에는 `gh`가 필요 없습니다.
- 합성 테스트 값처럼 의도한 예외는 `tools/publish-guard-allow.json`에 파일·줄 단위로 적습니다.

## 검증 근거

[유지보수 검증 절차](docs/maintenance-verification.md)의 프로필에서 변경을 직접 실행합니다. PR 설명은 실행 결과부터 작성합니다. `test.yml`의 `other suites`가 그래프 변이 검사를 자동으로 실행합니다.

패널과 그 계약의 변경은 [패널 Graph 집계 검사](docs/maintenance-verification.md#figma-패널-graph-검증)로 기준 커밋과 대조합니다. 검사·예외·생성 설정을 수정하는 PR에는 실패를 재현한 구체적인 사례를 적습니다.

검증기의 임시 로그·캡처·아카이브·백업은 판정 직후 정리합니다. [검증 산출물 정리](docs/maintenance-verification.md#검증-산출물-정리)

<a id="organization-release-lineage"></a>

## 조직 배포를 정본 안정 릴리스에 맞추기

정본 `https://github.com/jonsoku-dev/figma-flow.git`의 최신 공개 안정 릴리스가 기준 버전입니다. 원본에서 직접 설치할 때는 [원본 검증](docs/guide.md#canonical-checkout)을 적용합니다. 이 절의 나머지 절차는 별도 배포처를 운영하는 경우에만 사용합니다. 두 역할과 예외는 [제품 헌법](CONSTITUTION.md#canonical-release-lineage)에 따릅니다.

이 절과 아래 키 없는 스냅샷 절차는 정본과 맞춘 배포를 원하는 조직이 고르는 선택 사항입니다. 원본의 도구·CI·훅은 포크, 사설 미러, 사내 Git 서버, 오프라인 배포에 계보 검사를 강제하지 않습니다. `tools/release_archive.py`는 `--verify-lineage`를 줄 때나 스냅샷 승인 표시가 있는 커밋에서만 정본 릴리스를 조회합니다. 시작 점검도 포크·조직 저장소에서 설치한 경우에는 그 저장소의 태그와만 대조하고, `--strict-source`를 주거나 스냅샷 표시가 있을 때만 정본 계보를 확인합니다. 원본 전용 규칙의 전체 범위는 [원본 저장소 운영 헌법](GOVERNANCE.md)에 있습니다.

Git 이력을 보존한 포크에는 다음 절차를 사용합니다. 독립된 조직 저장소로 파일을 가져온 경우에는 [키 없는 스냅샷 절차](#keyless-snapshot-distribution)를 사용합니다.

1. 정본의 최신 공개 안정 릴리스에서 정확한 태그와 정본 태그 커밋을 확인합니다. 관리자용 전용 클론에서 조직 작업 브랜치에 그 커밋을 통합합니다. 조직의 추가 변경을 보존하되, 히스토리 없는 ZIP 복제, squash, cherry-pick만으로는 정본 커밋을 포함했다는 증거가 생기지 않습니다.
2. `CANONICAL_COMMIT`을 정본 태그에서 해석한 커밋 SHA로 지정합니다. 릴리스 후보에서는 `git merge-base --is-ancestor "$CANONICAL_COMMIT" HEAD`가 종료 코드 0이어야 합니다. 태그를 마련한 뒤에는 `git merge-base --is-ancestor "$CANONICAL_COMMIT" "$ORG_TAG^{commit}"`으로 실제 배포할 커밋을 대조합니다. 두 plugin manifest와 배포 패키지 버전은 정본의 안정 버전과 일치해야 합니다.
3. 전체 이력을 받는 조직 CI에서 `python3 -B tools/fork_release_policy.py --checkout . --ref HEAD`를 실행합니다. 제품이 저장소 하위에 있으면 `--package-path RELATIVE_DIR`을 추가합니다. `status: aligned`와 종료 코드 0을 확인한 뒤 같은 커밋에 조직 태그를 연결하고, 그 태그에서 매니페스트, 실행 코드, 동봉 문서 및 ZIP을 다시 빌드합니다. ZIP을 `tools/release_archive.py --verify-lineage --ref "$ORG_TAG" --archive "$OUT_ZIP"`로 만들면 같은 계보 검사를 다시 거칩니다. 기존 릴리스 검사도 실행합니다. 정본이 그 사이 새 안정판을 공개했으면 최신 태그부터 다시 확인합니다. 조직 배포는 검증된 태그와 바이트를 등록된 조직 마켓플레이스로 제공해야 합니다.
4. 조직 소스에서 설치한 실제 `installedPath`로 시작 검사를 실행합니다. Figma의 연결 및 실행 조회가 허용된 시험 작업공간에서 `python3 -B "$PLUGIN_ROOT/tools/plugin_startup.py" require --figma-access allowed --workspace "$WORKSPACE"` 통과를 확인합니다. 실제 디자인 읽기와 기존 작업공간 교체 검증은 [이전 설치 정리와 실제 실행본 확인](docs/guide.md#install-replacement)에 따릅니다.
5. 구버전에서 이 검사를 실행할 수 없는 조직은 관리되는 초기 교체로 새 스킬과 실행 파일을 배포합니다. 기존 ID·작업공간·복구 사본을 보존하고 이전 복제본의 활성 상태를 정리합니다.

정본 저장소 자체의 미공개 버전 후보는 정본 태그가 아직 발행되지 않았으므로 후보 커밋과 버전을 고정해 격리된 검증 절차를 적용합니다. 발행 뒤에는 같은 일반 시작 계약을 적용합니다. 조직 배포에는 이 미공개 후보 예외를 적용하지 않습니다.

<a id="manifests-and-ci"></a>

## 매니페스트와 CI 워크플로

`plugin.json`에서 버전과 공통 메타데이터를 편집한 뒤 `python3 -B tools/plugin_manifest.py --write`로 Codex 매니페스트를 생성합니다. 마켓플레이스 이름과 독립 패키지의 버전은 각 소유자가 관리합니다.

GitHub 작업의 실행 순서는 `library/delivery/*.yml.in`에, 공통 액션 SHA·도구 버전 참조는 `library/delivery/graph.json`에 둡니다. `python3 -B tools/delivery_config.py --write`가 GitHub용 workflow를 생성하고 로컬 마켓플레이스 항목의 제품 이름·분류를 매니페스트와 맞춥니다. 인자 없이 실행하면 배포 파일을 수정하지 않고 차이를 검사합니다. 마켓플레이스 이름과 설치 정책은 기존 설정을 유지합니다.

생성되는 워크플로는 세 개입니다.

| 워크플로 | 잡 | 실행 조건과 검사 |
|---|---|---|
| `test.yml` | `test`(4개 `tests/` 묶음과 `other suites`) | PR과 `main` 푸시. macOS에서 제품 테스트를 실행합니다. `other suites`는 유출 검사, `Panel Graph Governance`, 생성 워크플로·매니페스트·유지보수 계약·동봉 스킬 검사, 그래프 변이 검사와 릴리스 ZIP 패키징을 포함합니다. |
| `fork-release-lineage.yml` | `verify` | 조직이 호출하는 재사용 워크플로입니다. |
| `little-hands.yml` | `app` | `apps/little-hands` 변경이 있는 PR과 `main` 푸시. |

`main`에 강제 푸시가 아닌 방식으로 올라온 커밋이 `main` 대상 PR의 head이고 그 커밋의 `test.yml` PR 실행이 모두 성공했다면, 푸시 실행의 `test` 잡은 첫 단계에서 이를 확인하고 나머지 단계를 건너뜁니다. PR 없이 직접 푸시한 커밋, PR 실행이 실패했거나 끝나지 않은 커밋은 전체 테스트를 실행합니다.

## 버전과 GitHub Release

원본 릴리스는 [원본 저장소 운영 헌법](GOVERNANCE.md)의 이력 보존과 기록 원칙을 따릅니다. 태그를 옮기거나 지우지 않고, 발행한 Release 자산을 바꾸지 않습니다.

1. 호환되는 수정·문서는 패치, 호환되는 기능 추가는 마이너 버전을 올립니다. 호환성을 깨는 변경은 릴리스 노트에 영향과 이행 방법을 명시합니다. 범용 매니페스트와 Codex 파생본, README 설치 태그, CHANGELOG 릴리스 번호를 함께 확인합니다.
2. 변경을 커밋하고 최종 트리에서 위 검사를 실행합니다. 처음 설치하는 경로는 깨끗한 클론에서 워크숍 예제를 만들어 Figma용 `manifest.json`까지 검증합니다. 원격의 대상 브랜치와 공개할 Git 사용자 이메일을 확인합니다.
3. 통과한 `main` 커밋에 `vX.Y.Z`로 주석 태그를 만듭니다. `CHANGELOG.md`의 해당 항목을 Release 본문에 쓰고 테스트 범위와 남은 제한을 덧붙입니다. 기존 공개 태그와 파일은 보존하고 변경본에는 새 버전을 부여합니다.
4. Release를 게시하기 전에 새 격리 클론(`--no-local`, 임시 폴더 자동 정리)에서 태그를 체크아웃해 릴리스 ZIP과 체크섬을 저장소 밖에서 만듭니다. 패키징 도구는 ZIP의 항목 시각을 UTC로 기록합니다. 같은 Git 커밋과 도구로 만든 ZIP은 빌드 시간대가 달라도 SHA-256이 같습니다. 다음은 태그가 `v1.13.0`인 예입니다.

```sh
TAG=v1.13.0
ASSET="figma-flow-plugin-${TAG#v}.zip"
python3 -B tools/release_archive.py --ref "$TAG" --archive "../$ASSET"
(cd .. && shasum -a 256 "$ASSET" > "$ASSET.sha256")
```

5. 이전 안정 태그 대비 변경 파일 목록과 통합 diff를 만듭니다. Git 이력 없이 ZIP만 받은 다운스트림도 무엇이 바뀌었는지 읽고 골라 반영할 수 있게 하기 위해서입니다. 첫 버전(1.13.0)에는 이전 태그가 없으므로 이 단계를 건너뜁니다.

```sh
PREV=v1.13.0
CHANGES="figma-flow-${PREV#v}-to-${TAG#v}"
git diff --name-status "$PREV" "$TAG" > "../$CHANGES.files"
git diff --binary "$PREV" "$TAG" > "../$CHANGES.diff"
```

6. 대상 `main`과 태그만 푸시하고 GitHub Actions 결과를 확인합니다. GitHub Release에 ZIP과 체크섬, 그리고 5단계의 `.files`·`.diff`를 첨부하고 다시 다운로드해 `shasum -a 256 -c 파일명.zip.sha256`으로 확인합니다. Linux에서는 `sha256sum -c`도 사용할 수 있습니다. 받은 ZIP을 풀면 코드와 매니페스트가 `figma-flow-plugin/` 아래에 있습니다.

<a id="changelog-format"></a>

### 변경 기록 형식

`CHANGELOG.md`의 각 릴리스 항목은 Git 병합 없이 코어를 직접 고쳐 쓰는 다운스트림이 무엇을 가져갈지 판단할 수 있게 씁니다.

```md
## X.Y.Z · YYYY-MM-DD

한두 문장 요약: 무엇이 왜 바뀌었는지.

- 영향 영역: 플러그인 본체 · 시작 점검 · 스킬 · 도구 · 문서 중 해당하는 것
- 변경: 항목마다 무엇이 왜 바뀌었는지
- 직접 패치했다면 확인할 점: 파일 이동·이름 변경, 설정 형식 변경, 호환성이 깨지는 변경. 없으면 "없음"
```

<a id="downstream-customization"></a>

## 코어를 고치지 않고 바꿀 수 있는 지점

다운스트림이 이미 설정이나 자기 파일로 바꿀 수 있는 곳입니다. 이 지점만 바꾸면 원본 업데이트를 반영할 때 충돌이 줄어듭니다.

- 플러그인 이름·설명: `plugin.json`을 고친 뒤 `python3 -B tools/plugin_manifest.py --write`로 Codex 매니페스트를 다시 만듭니다. 시작 점검은 설치된 매니페스트의 이름을 사용합니다.
- 마켓플레이스·카탈로그 이름과 배포 주소: 자기 카탈로그의 `.agents/plugins/marketplace.json` 항목에 저장소 URL·태그·커밋을 적습니다. [카탈로그와 플러그인을 별도 Git 저장소에서 배포하기](#separate-git-catalog)
- CI 실행 환경과 대상 브랜치: `library/delivery/graph.json`을 고치고 `python3 -B tools/delivery_config.py --write`로 워크플로를 다시 만듭니다. GitHub Actions가 아닌 CI에서는 `AGENTS.md`의 테스트 명령을 그대로 실행하면 됩니다.
- 패널 색·간격: `library/panel-design/tokens.json`의 토큰을 바꾸고 `node panel-ui/build.mjs`로 패널 자산을 다시 만듭니다.
- 정본 계보 검사: 선택 사항입니다. 사용하려면 [조직 배포](#organization-release-lineage) 또는 [키 없는 스냅샷](#keyless-snapshot-distribution) 절차를 따릅니다.
- 유출 검사: 자기 저장소에서도 쓰려면 `.github/push-accounts.json`에 `"OWNER/REPO": [...]` 항목을 추가하고 훅을 켭니다. 항목이 없는 저장소에서는 개인 경로·토큰 검사만 동작합니다.

## 이슈·PR

실패한 단계, 사용한 버전, 실행 명령, 종료 코드, 기대값과 관찰값을 함께 적어 주세요. Figma 화면은 등록, 가져오기, 읽기, 검증 중 어느 단계인지 표시해 주세요. 계정 정보, 실제 파일 키, 초대 링크, 원본 대화·선택 기록을 공개 이슈에 첨부하지 마세요.

조직 관리자는 원본의 검증 커밋에 고정한 재사용 워크플로 `jonsoku-dev/figma-flow/.github/workflows/fork-release-lineage.yml@<검토한 원본 커밋 SHA>`를 조직의 필수 검사로 등록합니다. 검사는 읽기 전용 권한으로 후보의 전체 Git 이력을 가져오고 원본 저장소에서 읽은 검사기를 실행합니다. 포크가 관리하는 워크플로만으로는 포크 관리자의 검사 삭제를 막을 수 없습니다. 조직의 릴리스 브랜치와 태그에는 직접 이동·삭제와 검사 우회를 제한하는 보호 규칙을 함께 적용합니다.

<a id="signed-snapshot-distribution"></a>

<a id="keyless-snapshot-distribution"></a>

## 독립된 조직 저장소에서 키 없는 스냅샷 배포하기

검사기는 정본의 최신 공개 안정 태그와 커밋을 조회하고, 공식 릴리스 API에 게시된 ZIP의 SHA-256을 내려받은 바이트와 대조합니다. ZIP 주석의 커밋과 파일별 경로·실행 여부·SHA-256을 확인합니다. 조직의 승인 근거는 등록된 저장소의 보호된 승인 태그입니다. 조직은 기존 CI 게시 권한을 사용하며 별도 서명 키와 설치 호스트 신뢰 파일을 발급할 필요가 없습니다. 조직 패치는 조직 저장소 안에 보관합니다.

### 승인 계획과 배포

1. 최신 공개 안정 릴리스의 공식 ZIP을 `ZIP`에 내려받습니다. ZIP의 `figma-flow-plugin/` 아래 파일을 깨끗한 디렉터리 `PACKAGE`에 추출하고 조직 변경을 적용합니다. 배포할 파일과 실행 비트만 유지하세요. `VERSION`은 접두사 없는 버전이고 `COMMIT`은 정본 태그가 가리키는 전체 커밋 SHA입니다. `VERIFIER`는 조직이 검토한 정본 검사기 체크아웃입니다.
2. 아래 계획의 추가·변경·삭제 파일과 최종 트리 SHA-256을 검토합니다. 검토한 최종 다이제스트를 승인 기록에 보존하고, 승인 단계에서 그 값을 `APPROVED_TREE_SHA256`으로 사용합니다.

```sh
python3 -B "$VERIFIER/tools/snapshot_provenance.py" plan \
  --root "$PACKAGE" --version "$VERSION" --canonical-commit "$COMMIT" --zip "$ZIP"
```

3. 보호된 조직 CI에서 아래 명령을 실행합니다. `ORG_URI`는 조직 플러그인 릴리스와 승인 태그를 게시하는 저장소의 정규화된 URL입니다. GitHub.com 조직 예시는 `https://github.com/acme/figma-flow`입니다.

```sh
python3 -B "$VERIFIER/tools/snapshot_provenance.py" prepare \
  --root "$PACKAGE" --version "$VERSION" --canonical-commit "$COMMIT" --zip "$ZIP" \
  --organization "$ORG_URI" --approved-tree-sha256 "$APPROVED_TREE_SHA256"
```

4. 생성된 `.figma-flow-provenance/snapshot.json`을 조직 릴리스 커밋에 포함합니다. 조직 CI는 동일한 파일 바이트를 루트의 일반 파일 `snapshot.json`으로 담은 커밋을 만들고, 등록된 조직 저장소의 `refs/tags/figma-flow-approvals/v<VERSION>` 태그가 그 커밋을 가리키게 합니다. 승인 태그의 생성은 승인 CI로 제한하고 태그 수정·삭제를 금지하세요. 승인 워크플로를 관리하는 브랜치에도 필수 검토와 직접 변경 제한을 적용합니다.

   조직 CI의 기존 Git 게시 계정으로 승인 태그를 처음 만들 때는 아래와 같이 영수증 한 파일만 담은 커밋을 게시할 수 있습니다. `ORG_REMOTE`는 등록된 조직 원격입니다.

   ```sh
   blob=$(git hash-object -w -- "$PACKAGE/.figma-flow-provenance/snapshot.json")
   tree=$(printf '100644 blob %s\tsnapshot.json\n' "$blob" | git mktree)
   approval=$(git commit-tree "$tree" -m "Approve Figma Flow $VERSION")
   git push "$ORG_REMOTE" "$approval:refs/tags/figma-flow-approvals/v$VERSION"
   ```

5. 승인 태그가 원격에 올라온 뒤 `python3 -B "$VERIFIER/tools/fork_release_policy.py" --checkout . --ref HEAD`로 조직 커밋을 검사합니다. 하위 패키지는 `--package-path`를 지정합니다. 루트 플러그인 ZIP은 `tools/release_archive.py --ref "$ORG_TAG" --archive "$OUT_ZIP"`로 생성합니다. 승인된 조직 태그에서 배포하고 실제 설치본의 시작 검사를 실행합니다.

시작 검사·조직 CI·ZIP 패키징은 정본 릴리스와 조직 승인 태그를 조회합니다. 승인 기록이 누락되거나 맞지 않는 경우, 승인 후 파일을 추가·삭제하거나 내용·실행 비트를 바꾼 경우에는 차단됩니다. Git 포크는 기존 계보 검사를 사용합니다.

<a id="separate-git-catalog"></a>

### 카탈로그와 플러그인을 별도 Git 저장소에서 배포하기

예를 들어 Codex에는 조직 카탈로그 `example-catalog`를 등록하고, 릴리스 태그와 승인 태그는 조직 플러그인 저장소에 게시합니다. 카탈로그의 `.agents/plugins/marketplace.json`에서 `plugins` 배열의 항목을 다음과 같이 작성합니다.

```json
{
  "name": "figma-flow",
  "version": "1.13.0",
  "source": {
    "source": "url",
    "url": "https://git.example.org/design/figma-flow.git",
    "ref": "v1.13.0",
    "sha": "<조직 플러그인 릴리스 커밋의 전체 SHA>"
  },
  "policy": {"installation": "AVAILABLE", "authentication": "ON_INSTALL"},
  "category": "Productivity"
}
```

`sha`에는 플러그인 저장소에서 `git rev-parse 'v1.13.0^{commit}'`으로 확인한 값을 넣습니다. 버전과 태그는 배포할 안정 릴리스에 맞게 바꾸세요. 키 없는 스냅샷의 `--organization`과 승인 태그 `refs/tags/figma-flow-approvals/v1.13.0`은 모두 이 플러그인 저장소에 속합니다. 카탈로그 자체에는 제품 릴리스 태그가 필요 없습니다.

저장소 루트가 패키지이면 위 예시처럼 `url`을 씁니다. 하위 디렉터리가 패키지이면 `source.source`를 `git-subdir`로 바꾸고 `"path": "./plugins/figma-flow"`를 추가하세요. 두 형식 모두 전체 커밋 SHA가 필수입니다. `version`과 안정 태그 `ref` 중 하나로 버전을 지정할 수 있으며 둘 다 제공하면 같은 릴리스를 가리켜야 합니다.

사용자는 등록된 조직 카탈로그에서 `codex plugin add figma-flow@example-catalog`로 설치합니다. 시작 검사는 등록된 카탈로그 항목, 플러그인 태그가 가리키는 커밋, 설치 파일을 대조합니다. 카탈로그 갱신이 늦었거나 승인이 누락되면 조직 배포를 바로잡은 뒤 같은 설치 출처에서 다시 검사하세요. 공개 릴리스는 버전과 출처 검증에만 사용합니다.
