# 개발과 릴리스

<a id="forks"></a>

## 포크, ZIP, 다른 마켓플레이스에서 쓰기

누구나 이 저장소를 포크하거나 복사하거나 ZIP으로 받아 자기 것으로 쓸 수 있습니다. 이름과 버전을 바꾸고, 고치고, 다른 제품에 묶고, 팔고, 공개·비공개 마켓플레이스에 올려도 됩니다. 허락, 원본과 같은 버전, 최신 릴리스, 계보 증명, 승인 태그가 필요 없습니다.

**지킬 조건은 라이선스 하나입니다.** 다음 파일을 지우지 말고 함께 배포합니다.

- 이 프로젝트의 [MIT `LICENSE`](LICENSE)
- 동봉한 제3자 고지: `vendor/`와 `library/` 아래의 `LICENSE`·`LICENSES.txt`·`NOTICE` 파일, [패널 라이브러리 고지](figma-bridge/assets/LICENSES.txt), 글꼴의 `OFL.txt`
- [unslop](skills/figma-flow/references/unslop.md)의 출처·라이선스(CC BY 4.0)·변경 설명. 이 문서를 더 고쳤다면 고쳤다는 사실도 적습니다.

무엇이 어떤 라이선스로 들어 있는지는 [OSS 조사표](docs/oss-inventory.md)에 있습니다.

### 자기 마켓플레이스에 올리기

1. 루트 `plugin.json`에서 `name`과 `version`을 정합니다. 둘 다 그대로 두어도 됩니다. 버전은 `2.4.0`이나 `2.4.0-acme.1`처럼 세 숫자로 시작하고, 원본 버전과 무관하게 매겨도 됩니다.
2. `.agents/plugins/marketplace.json`의 최상위 `name`을 자기 마켓플레이스 이름으로 바꿉니다. 그대로 두어도 동작합니다. 원본 마켓플레이스와 함께 등록하려면 원본의 `figma-flow-local`과 다른 이름을 씁니다.
3. 파생 파일을 다시 만듭니다. 첫 명령은 Codex와 Claude Code용 매니페스트를, 두 번째 명령은 `.agents/plugins/marketplace.json` 안의 플러그인 이름을 맞춥니다.

   ```sh
   python3 -B tools/plugin_manifest.py --write
   python3 -B tools/delivery_config.py --write
   ```

4. 커밋해 자기 저장소에 올립니다. 사용자는 `codex plugin marketplace add OWNER/REPO`와 `codex plugin add 플러그인이름@마켓플레이스이름`으로 설치합니다. 저장소에 올리지 않았으면 `OWNER/REPO` 대신 폴더 경로를 씁니다. Codex가 아니면 [다른 호스트](#other-hosts)를 봅니다.

<a id="separate-git-catalog"></a>

### 이미 있는 카탈로그에 한 항목으로 넣기

여러 플러그인을 모은 카탈로그에는 `plugins` 배열에 항목만 추가합니다. 주소는 자기 포크여도 되고 원본이어도 됩니다.

```json
{
  "name": "figma-flow",
  "source": {
    "source": "url",
    "url": "https://git.example.org/design/figma-flow.git",
    "ref": "v<릴리스 버전>",
    "sha": "<그 태그가 가리키는 커밋의 전체 SHA>"
  },
  "policy": {"installation": "AVAILABLE", "authentication": "ON_INSTALL"},
  "category": "Productivity"
}
```

- `sha`는 선택입니다. 넣으면 정확히 그 커밋이 설치되고, 시작 검사도 설치 파일을 그 커밋과 대조합니다. 값은 플러그인 저장소에서 `git rev-parse 'v<릴리스 버전>^{commit}'`으로 얻습니다. 빼면 `ref`의 태그나 브랜치를 따릅니다.
- 원본의 예전 릴리스([2.4.0 다음부터](#startup-from-other-sources))에 머물고 싶으면 원본 주소에 그 태그와 `sha`를 적습니다. 새 릴리스가 나와도 막거나 바꾸지 않고 알리기만 합니다. 카탈로그 없이 `codex plugin marketplace add`에 `--ref 태그`를 붙여 원본을 등록해도 같습니다.
- 플러그인이 하위 폴더에 있으면 `source.source`를 `git-subdir`로 바꾸고 `"path": "./plugins/figma-flow"`를 추가합니다.

<a id="startup-from-other-sources"></a>

### 시작 검사와 원본 테스트

원본이 아닌 곳에서 설치하면 시작 검사는 버전·태그·릴리스 차이를 `ready-unverified-source`로 알리고 진행합니다. 깨진 설치, 켜진 설치본 두 개, 다른 Figma 실행본은 어디서 설치했든 막습니다. [검사별 동작](CONSTITUTION.md#canonical-release-lineage)

시작 검사는 설치한 패키지 안의 코드가 실행하므로 이 동작은 2.4.0 다음 릴리스부터 적용됩니다. 공개된 2.4.0을 그대로 가져다 이름을 바꾸고 위 두 명령을 실행한 포크는 이전 검사를 쓰며, Codex CLI 0.177.4에 설치해 보면 다음과 같습니다.

| 2.4.0에서 만든 포크 | 시작 검사 결과 |
|---|---|
| 세 숫자 버전, 저장소에 릴리스 태그 없음, 또는 로컬 폴더·ZIP | `ready-unverified-source`로 진행 |
| 세 숫자 버전이고 같은 버전의 자기 태그가 가장 높음 | `ready` |
| `0.1.0-acme.1`처럼 접미사가 붙은 버전 | 항상 `package-identity-mismatch`로 중단 |
| 원본에서 따라온 `v2.4.0` 태그가 가장 높음 | `release-marketplace-mismatch`로 차단 |
| 버전을 올렸지만 태그를 아직 안 붙임 | `installed-newer-than-release`로 차단 |
| 같은 버전으로 태그 뒤에 커밋을 더함 | 태그 시점의 파일로 되돌려, 더한 변경이 설치본에서 사라짐 |

이 문서가 들어 있는 커밋이나 그 뒤의 릴리스에서 시작하면 이 제한이 없습니다. 2.4.0에 머물러야 하면 세 숫자 버전을 쓰고, 따라온 원본 태그를 자기 원격에서 지우고, 배포할 때마다 새 버전 태그를 붙입니다.

이름과 버전을 바꾼 포크에서도 [원본 테스트](#변경-검증)는 그대로 통과합니다. 내장 문서의 버전 표시와 저장소 링크는 `CHANGELOG.md`의 가장 최근 릴리스를 따릅니다. `CHANGELOG.md`에 자기 릴리스를 추가하면 `docs/site/release-links.cjs`의 저장소 주소를 자기 것으로 바꾸고 [문서를 다시 빌드](docs/site/README.md#수정과-재빌드)합니다.

<a id="other-hosts"></a>

### Codex가 아닌 호스트에 설치하기

제품은 Codex용으로 만들고 시험합니다. 다음은 스킬이 설치되고 시작 검사가 도는지 확인한 범위입니다. 표의 어느 호스트에서도 실제 Figma 파일을 고치는 작업 전체는 시험하지 않았습니다.

| 호스트 | 설치 | 확인한 것 |
|---|---|---|
| Claude Code 2.1.348 | `claude plugin marketplace add OWNER/REPO` 뒤 `claude plugin install 플러그인이름@마켓플레이스이름` | `claude plugin validate --strict` 통과, Git 저장소와 로컬 폴더에서 설치, 스킬 8개 인식, `codex` 없이 시작 검사, 손상·누락 차단과 재설치 복구 |
| Antigravity CLI 1.6.1 | `agy plugin install 폴더` | `agy plugin validate` 통과, 스킬 8개 설치, `codex` 없이 시작 검사, 누락된 모듈 안내 |
| GitHub Copilot CLI, Cursor | 시험하지 않음 | 공식 문서에는 둘 다 루트 `plugin.json`을 읽는다고 되어 있습니다. Cursor 마켓플레이스에 필요한 `.cursor-plugin/` 파일은 넣지 않았습니다. |

- Codex가 설치하지 않은 설치본은 출처를 확인하지 않고 `ready-unverified-source`로 알리며, 자동으로 갱신하지 않습니다. `--strict-source`는 차단됩니다.
- Claude Code 설치본은 마켓플레이스 사본과 바이트를 대조합니다. Antigravity는 원본 위치를 기록하지 않아 빠진 시작 모듈만 알 수 있고 바뀐 파일은 알 수 없습니다.
- 다음은 Codex CLI가 있어야 동작합니다: [초안 자동 생성과 격리 테스트](skills/figma-flow/references/draft-build.md), 현재 대화로 보내는 Figma 변경 알림.

<a id="fork-checklist"></a>

### 포크를 운영할 때 볼 곳

- 라이선스와 고지: [OSS 조사표](docs/oss-inventory.md)
- 고칠 수 있는 설정: [코어를 고치지 않고 바꿀 수 있는 지점](#downstream-customization)
- 테스트와 CI: [변경 검증](#변경-검증), [매니페스트와 CI 워크플로](#manifests-and-ci), [유출 검사](#publish-guard)
- 릴리스와 문서: [버전과 GitHub Release](#버전과-github-release), [변경 기록 형식](#changelog-format), [내장 문서 재빌드](docs/site/README.md#수정과-재빌드)
- 원본의 새 릴리스 가져오기: [변경 기록](CHANGELOG.md), [1.12.0 이하에서 옮기기](docs/migrating/1.13.md)
- 원본 릴리스와 같음을 증명해야 할 때만: [선택 검증](docs/release-lineage.md)

아래 내용은 원본에 기여하거나 같은 개발 절차를 쓰고 싶을 때만 필요합니다.

## 시작하기 전에

푸시 전 유출 검사 훅을 먼저 켭니다: `git config core.hooksPath .githooks` ([공개 전 유출 검사](#publish-guard))

## Figma 작업을 변경할 때

Figma Desktop의 진입점은 비공개 작업공간의 고정 `manifest.json`입니다. Codex 플러그인 소스에는 생성기와 패널 템플릿을 두고, 프로젝트 데이터·실행 결과는 작업공간에 둡니다.

| 변경 대상 | 소유 코드 | 검증할 경계 |
|---|---|---|
| 작업 준비와 갱신 | [figma_workspace.py](tools/figma_workspace.py) | 허용된 생성기와 원본 선택·파일 핀, 변경 전 리비전, 중단 후 같은 매니페스트로 복구 |
| 작업 실행과 상태 표시 | [workspace_host.js](figma-bridge/workspace_host.js) | 지정 파일에서만 실행, 실행 중 중복 요청 차단, 이전 작업의 응답 격리 |
| 실제 디자인 작업 | `figma_bridge.py`, `figma_draft.py`, `graph_sync.py`와 [네이티브 실행기](figma-bridge/) | 작업의 실제 Figma 읽기 결과, 적용 범위, 저장 JSON 계약 |
| 테마와 패널 | [React 공통 컴포넌트](panel-ui/src/components.jsx), [CSS 계층](panel-ui/src/styles/index.css), [오프라인 렌더러](tools/plugin_panel.py) | 실제 생성 HTML의 밝은·어두운 테마, 좁은 폭, 키보드, 진행·실패·복구 상태 |

작업 종류를 추가하려면 원래 생성기의 입력 검증을 먼저 통과시키고 작업 목록에서 같은 등록으로 열어 봅니다. Figma 호스트 객체의 불변 속성, 플러그인 ID별 데이터 소유권, 실제 글꼴·바인딩 동작은 브라우저나 가짜 호스트와 다를 수 있습니다. 패널 표시와 실제 네이티브 작업을 각각 확인하고, 예시 JSON과 운영 증거를 구별해 기록합니다. [사용자 절차](docs/guide.md)

React 패널을 수정할 때는 [프런트엔드 빌드와 상태 소유권](panel-ui/README.md)을 따릅니다. 전체 통합 UI는 공통 React 셸과 Lucide React 아이콘을 사용합니다.

## 변경 검증

라이브러리를 더하거나 버전을 바꾸면 [OSS 조사표](docs/oss-inventory.md#update)를 함께 갱신합니다.

Node는 `.nvmrc`에 고정된 LTS를 사용합니다. `panel-ui/package-lock.json`과 `docs/site/package-lock.json`은 커밋합니다. 두 파일의 주소는 모두 `registry.npmjs.org`여야 합니다. 설치에는 `npm --prefix panel-ui ci --ignore-scripts`를 씁니다. pnpm·Yarn·Bun 잠금 파일은 올리지 않습니다. 회사 npm 레지스트리는 사용자가 제공한 실제 URL·적용 범위를 확인해 `panel-ui/.npmrc`에 설정하고, 인증값은 저장소에 넣지 않습니다. 루트에는 `package.json`이 없습니다. [회사 레지스트리와 잠금 파일 갱신](docs/guide.md#environment)

저장소 밖의 가상환경에 `requirements-optional.txt`를 설치합니다. Python 3.13, Node.js 26, Codex CLI 0.179.0을 사용한 검사 명령입니다. Python 3.15에서도 전체 테스트가 통과하지만 CI와 컨테이너는 3.13을 씁니다. [이유](docs/oss-inventory.md#python-versions) 코드 실행 격리 테스트는 실제 `codex sandbox` 실행 파일을 필요로 합니다. 공개 CI는 macOS에서 공식 Codex 네이티브 바이너리의 SHA-256을 확인하고 읽기 전용 OS 샌드박스를 실행합니다. Ubuntu hosted runner에서는 bubblewrap의 루프백 설정이 거부됐습니다.

Python 모듈은 [python-modular-architecture](skills/python-modular-architecture/SKILL.md) 규칙에 따라 `tools/` 아래 평탄한 sibling 모듈로 분리하고 파일당 `1,200`줄 이하·순환 import 0건·`graphDecoding` 최상위 함수 유지를 검사합니다.

```sh
python3 -B skills/python-modular-architecture/scripts/audit_python_architecture.py --root . --max-lines 1200 --check
python3 -B tools/test_env.py python3 -B -m unittest discover -s tests
python3 -B tools/test_env.py python3 -B tools/graph_governance.py test-other-suites
python3 -B tools/test_env.py python3 -B -m unittest discover -s examples/native-direction-review -p test_demo.py
```

표준 테스트 실행기 `tools/test_env.py`는 명령마다 권한 0700인 임시 XDG 설정 경로를 만들고 자식 프로세스에 전달합니다. 정상 종료와 실패 뒤에 임시 경로를 정리합니다. 로컬 재현과 별도 프로브도 같은 실행기를 사용하세요. 영구 등록을 시험할 때는 그 안에서 만든 합성 workspace와 레지스트리를 사용합니다. `maintenance.py verify`와 `graph_governance.py verify`의 명명된 Node 계약 검사와 `test-other-suites`는 직접 실행해도 자신의 테스트 자식에 매번 별도 임시 설정 경로를 제공합니다.

위 명령은 저장소 루트에서 실행합니다. 사용자 셸 별칭의 영향을 피하려면 `command grep`을 쓰거나 가상환경의 `python3 -B`를 명시적으로 호출하세요.

검사 명령을 파이프로 연결하면 마지막 명령의 종료 코드만 보일 수 있습니다. 명령별 종료 코드와 skip 사유를 확인하세요. 깨끗한 클론에는 외부 캠페인의 회귀 레이아웃과 운영자가 제공하는 네이티브 읽기 자료가 없습니다. `FIGMA_DRAFT_LIVE_MANIFEST`와 `FIGMA_DRAFT_LIVE_READBACK`에 제공 권한이 있는 실제 시안 자료를 지정해 선택적 검사를 실행할 수 있습니다. 증거·실행 출력은 저장소 바깥에 둡니다.

로컬 참고 ZIP·압축 해제 폴더·임시 증거·캡처는 저장소나 공유 배포에 넣지 마세요. 아래 유출 검사가 이런 경로의 추적을 거절합니다.

<a id="coverage"></a>

### 테스트 커버리지

`tools/`와 `skills/`의 Python 코드는 다음 기준을 지킵니다. 개발자가 필요할 때 직접 재며, CI와 `requirements-optional.txt`에는 넣지 않습니다.

| 대상 | 줄 | 분기 |
|---|---|---|
| 전체 | 90% 이상 | 82% 이상 |
| 모듈마다 | 80% 이상 | - |
| `design_craft`·`design_kit*`·`design_lint*`·`design_ops*`·`design_pattern*`·`design_preview*`, `plugin_startup`, `startup_host_adapter` | 95% 이상 | - |

테스트용 가상환경에 `coverage`(7.13 이상)를 따로 설치하고 저장소 루트에서 실행합니다. 하위 프로세스까지 재고, 결과는 저장소 밖에 둡니다.

```sh
out="$(mktemp -d)"
cat > "$out/rc" <<EOF
[run]
branch = True
parallel = True
sigterm = True
patch = subprocess
source = $PWD/tools,$PWD/skills
data_file = $out/data
EOF
run() { python3 -B tools/test_env.py python3 -B -m coverage run --rcfile="$out/rc" "$@"; }
run tools/test_shards.py --start-dir tests --workers auto
run -m unittest discover -s tests -p 'finalize_*.py'
run tools/graph_governance.py test-other-suites
python3 -m coverage combine -q --rcfile="$out/rc"
python3 -m coverage json -q --rcfile="$out/rc" -o "$out/coverage.json"
python3 - "$out/coverage.json" <<'EOF'
import json, sys
data = json.load(open(sys.argv[1]))
print('전체 줄 {percent_statements_covered:.1f}% 분기 {percent_branches_covered:.1f}%'.format(**data['totals']))
for name, file in sorted(data['files'].items(), key=lambda item: item[1]['summary']['percent_statements_covered']):
    if file['summary']['percent_statements_covered'] < 95:
        print('{:.1f}% {} 빠진 줄 {}'.format(file['summary']['percent_statements_covered'], name, file['missing_lines']))
EOF
```

커버리지를 켜면 모듈이 더 로드되므로 `tests/test_command_startup.py`의 지연 로딩 검사가 한두 개 실패할 수 있습니다. 커버리지 없이 돌리면 통과합니다. 숫자를 채우려고 호출만 하는 테스트를 쓰지 않습니다. 결과나 거부를 확인하고, 도달할 수 없는 코드는 지웁니다.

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

<a id="manifests-and-ci"></a>

## 매니페스트와 CI 워크플로

`plugin.json`에서 버전과 공통 메타데이터를 편집한 뒤 `python3 -B tools/plugin_manifest.py --write`로 `.codex-plugin/plugin.json`과 `.claude-plugin/`의 두 파일을 생성합니다. 마켓플레이스 이름과 독립 패키지의 버전은 각 소유자가 관리합니다.

GitHub 작업의 실행 순서는 `library/delivery/*.yml.in`에, 공통 액션 SHA·도구 버전 참조는 `library/delivery/graph.json`에 둡니다. `python3 -B tools/delivery_config.py --write`가 GitHub용 workflow를 생성하고 로컬 마켓플레이스 항목의 제품 이름·분류를 매니페스트와 맞춥니다. 인자 없이 실행하면 배포 파일을 수정하지 않고 차이를 검사합니다. 마켓플레이스 이름과 설치 정책은 기존 설정을 유지합니다.

생성되는 워크플로는 세 개입니다.

| 워크플로 | 잡 | 실행 조건과 검사 |
|---|---|---|
| `test.yml` | `test`(4개 `tests/` 묶음과 `other suites`) | PR과 `main` 푸시. macOS에서 제품 테스트를 실행합니다. `other suites`는 유출 검사, `Panel Graph Governance`, 생성 워크플로·매니페스트·유지보수 계약·동봉 스킬 검사, 그래프 변이 검사와 릴리스 ZIP 패키징을 포함합니다. |
| `fork-release-lineage.yml` | `verify` | [선택 검증](docs/release-lineage.md)을 고른 조직이 호출하는 재사용 워크플로입니다. |
| `little-hands.yml` | `app` | `apps/little-hands` 변경이 있는 PR과 `main` 푸시. |

`main`에 강제 푸시가 아닌 방식으로 올라온 커밋이 `main` 대상 PR의 head이고 그 커밋의 `test.yml` PR 실행이 모두 성공했다면, 푸시 실행의 `test` 잡은 첫 단계에서 이를 확인하고 나머지 단계를 건너뜁니다. PR 없이 직접 푸시한 커밋, PR 실행이 실패했거나 끝나지 않은 커밋은 전체 테스트를 실행합니다.

## 버전과 GitHub Release

원본 릴리스는 [원본 저장소 운영 헌법](GOVERNANCE.md)의 이력 보존과 기록 원칙을 따릅니다. 태그를 옮기거나 지우지 않고, 발행한 Release 자산을 바꾸지 않습니다.

1. 호환되는 수정·문서는 패치, 호환되는 기능 추가는 마이너 버전을 올립니다. 호환성을 깨는 변경은 릴리스 노트에 영향과 이행 방법을 명시합니다. `plugin.json`과 파생 매니페스트, CHANGELOG 릴리스 번호를 함께 확인합니다.
2. 변경을 커밋하고 최종 트리에서 위 검사를 실행합니다. 처음 설치하는 경로는 깨끗한 클론에서 워크숍 예제를 만들어 Figma용 `manifest.json`까지 검증합니다. 원격의 대상 브랜치와 공개할 Git 사용자 이메일을 확인합니다.
3. 통과한 `main` 커밋에 `vX.Y.Z`로 주석 태그를 만듭니다. `CHANGELOG.md`의 해당 항목을 Release 본문에 쓰고 테스트 범위와 남은 제한을 덧붙입니다. 기존 공개 태그와 파일은 보존하고 변경본에는 새 버전을 부여합니다.
4. Release를 게시하기 전에 새 격리 클론(`--no-local`, 임시 폴더 자동 정리)에서 태그를 체크아웃해 릴리스 ZIP과 체크섬을 저장소 밖에서 만듭니다. 패키징 도구는 ZIP의 항목 시각을 UTC로 기록합니다. 같은 Git 커밋과 도구로 만든 ZIP은 빌드 시간대가 달라도 SHA-256이 같습니다.

```sh
TAG=vX.Y.Z
ASSET="figma-flow-plugin-${TAG#v}.zip"
python3 -B tools/release_archive.py --ref "$TAG" --archive "../$ASSET"
(cd .. && shasum -a 256 "$ASSET" > "$ASSET.sha256")
```

5. 이전 안정 태그 대비 변경 파일 목록과 통합 diff를 만듭니다. Git 이력 없이 ZIP만 받은 다운스트림도 무엇이 바뀌었는지 읽고 골라 반영할 수 있게 하기 위해서입니다.

```sh
PREV=$(git tag -l 'v*' | sort -V | grep -Fxv "$TAG" | tail -1)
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

- 플러그인 이름·버전·설명과 마켓플레이스 이름: [자기 마켓플레이스에 올리기](#forks). 시작 점검은 설치된 매니페스트의 이름을 사용합니다.
- CI 실행 환경과 대상 브랜치: `library/delivery/graph.json`을 고치고 `python3 -B tools/delivery_config.py --write`로 워크플로를 다시 만듭니다. GitHub Actions가 아닌 CI에서는 `AGENTS.md`의 테스트 명령을 그대로 실행하면 됩니다.
- 패널 색·간격: `library/panel-design/tokens.json`의 토큰을 바꾸고 `node panel-ui/build.mjs`로 패널 자산을 다시 만듭니다.
- 유출 검사: 자기 저장소에서도 쓰려면 `.github/push-accounts.json`에 `"OWNER/REPO": [...]` 항목을 추가하고 훅을 켭니다. 항목이 없는 저장소에서는 개인 경로·토큰 검사만 동작합니다.

## 이슈·PR

실패한 단계, 사용한 버전, 실행 명령, 종료 코드, 기대값과 관찰값을 함께 적어 주세요. Figma 화면은 등록, 가져오기, 읽기, 검증 중 어느 단계인지 표시해 주세요. 계정 정보, 실제 파일 키, 초대 링크, 원본 대화·선택 기록을 공개 이슈에 첨부하지 마세요.

원본에 PR을 보낼 때는 위 [변경 검증](#변경-검증)을 실행합니다. 포크나 자기 배포본을 유지하기 위해 원본에 이슈·PR을 보내거나 원본의 검사를 통과할 의무는 없습니다.

<a id="organization-release-lineage"></a>
<a id="signed-snapshot-distribution"></a>
<a id="keyless-snapshot-distribution"></a>

## 선택: 원본 릴리스와 맞춰 배포했음을 검증하기

받는 쪽이 “원본의 이 릴리스에서 나온 배포본”임을 기계로 확인해야 하는 조직만 사용합니다. Git 이력을 보존한 포크는 계보 검사를, 파일만 가져온 저장소는 키 없는 스냅샷을 고를 수 있습니다. 쓰지 않아도 설치·실행·재배포에 제한이 없습니다. [절차 전체](docs/release-lineage.md)
