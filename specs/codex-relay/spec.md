# Codex에서 지시하고 Figma에서 확인하기

현재 Codex 대화가 요청, 방향 선택, 승인, 배경 설명, 결과 보고의 창이다. Figma에서 열어 둔 플러그인은 문서의 실제 값을 읽고 범위가 고정된 작업을 실행한다. 연결 상태, 현재 파일·페이지, 선택한 레이어, 마지막 처리 상태와 연결 정보를 표시하며 패널에서 표시 언어를 바꿀 수 있다.

| 사용자 행동 | 담당 | 인수 조건 |
|---|---|---|
| “방금 선택한 버튼 확인해 줘” | Codex가 `sessions`/`context`를 조회하고 준비한 read 작업을 실행 | 열린 파일 탭별 `session_id`로 인증된 Figma 세션의 파일·페이지와 선택 범위를 확인한다. 선택한 항목이 많으면 총수와 반환 범위를 표시한다. 실제 결과 JSON을 읽어 답한다. |
| 처음 연 파일에서 제작 요청 | 플러그인이 [프로필을 자동으로 확인](../local-profile-init/spec.md)하고 Codex가 대상 세션의 상태를 조회 | 플랜·좌석 입력 없이 작업을 준비한다. 기존 읽기 전용 제한을 유지하고 계정·파일·페이지나 저장소를 확인할 수 없으면 편집을 보류한다. |
| 변경 요청이나 디자인 승인 | Codex에서 실제 지시를 확인하고 파일별 작업 슬롯에서 검사·실행 | 읽기 전용 선언, 잘못된 파일·페이지·버전, 파일별 `uncertain` 쓰기 보호 및 실제 Figma 권한을 기존 실행 경계에서 검사한다. 서로 다른 파일 탭은 동시 실행할 수 있으며 같은 파일 안에서는 직렬화한다. |
| 파일 확인·필요한 경우 캔버스에서 대상 선택 | Figma에서 같은 개발 플러그인을 탭마다 한 번 실행 | 플러그인 홈은 대화·설정 폼·작업 버튼 없이 상태를 표시한다. 제어 설정 누락, 서버 포트 미연결, 세대 불일치, 파일 키 없음은 원인별 진단 안내로 표시하며 `연결 정보`에 `플러그인 ID·포트·세대`를 제공한다. |
| 예제 생성 요청 | Codex에서 고정된 레시피를 native-edit로 준비하고 apply | 허용된 네 예제만 정확한 파일·페이지로 실행한다. 같은 레시피·소스·범위의 재적용 결과에는 기존 컨테이너 ID를 반환한다. |

준비 작업 목록·결과 영수증과 프로필의 사용 조건은 각 정본이 계속 소유한다. 릴레이는 사용자와의 대화나 자체 승인 기록을 만들지 않는다. 선택 이름·ID·유형과 프로필 상태은 인증된 로컬 제어에만 사용한다. 실시간 맥락은 시간과 세션에 따라 만료되며 과거 영수증은 별도다. 신규 작업 준비로 등록된 런타임 세대가 바뀌면 같은 플러그인을 다시 열어 새 세대를 확인한다.

400 × 300 뷰어의 제품명은 Figma 창 상단에 표시한다. 등록된 뷰어의 기본 화면은 [펫 작업실](../pet-studio/spec.md)이다. 노트북이나 상태 표시에서 `Codex 요청 대기` 등의 상태 제목과 연결 상태, 파일·페이지·선택 세 줄과 상세 정보를 확인한다. 펫 리소스가 없는 구형 호스트는 연결 정보를 바로 연다. 밝고 어두운 Figma 테마를 따르며 연결 상태는 색, 텍스트, 스크린 리더용 상태 영역으로 전달한다. HTML 문서 제목과 뷰어 영역의 접근 가능한 이름에는 제품명을 유지한다.

열린 Figma 탭마다 독립 `session_id`와 파일별 작업 슬롯·프로필 요청 사서함을 유지한다. 여러 파일이 동시에 열려 있을 때 Codex는 `figma_control.py sessions`로 전체 열린 탭을 확인하고 `--file-key`(또는 `--session-id`)로 대상을 지정해 병렬 작업한다. 프로필 선언은 해당 세션·파일·사용자 및 발행 세대에 묶인다.

로컬 제어 서버는 고정된 루프백 주소에 바인딩한 뒤 호스트 이름의 역방향 DNS 응답을 기다리지 않고 준비 상태를 표시한다. 준비 상태 확인에는 기존 인증과 포트 검사를 적용한다.

### PC 작업공간 기억과 선택

기본 workspace 생성·제어·서비스 시작은 명시된 로컬 경로만 사용한다. 영구 목록에 추가하거나 저장된 메타데이터를 갱신하려면 `figma_workspace.py remember --workspace PATH`를 사용한다. `--default`가 있으면 해당 경로를 기본값으로 선택한다. 기존 파일의 형식이나 권한을 확인할 수 없으면 등록은 실패하며 기존 바이트를 보존한다.

`setup-status`는 명시한 경로, 유효한 PC 기본값, 유일한 유효 후보 순서로 선택한다. 여러 후보 중 선택이 필요하면 경로 지정과 기본값 설정 방법을 표시한다. 자동 조회는 영구 선택을 변경하지 않는다.

AC-FIRST-READ — `figma_control.py first-read`는 기존 설정 상태에서 다음 단계를 안내한다. 제어 서버에 현재 세대로 연결된 단일 세션의 선택 노드 하나를 대상으로 한다. 연결 대상이 여러 개면 파일 키와 페이지 ID를 받는다. 같은 대상에 현재 세션이 둘 이상이면 추가 패널을 닫도록 안내한다.

처음에는 정확한 파일과 페이지에 서명된 `discover` 작업을 발행하고 같은 등록 플러그인을 다시 열도록 안내한다. 재실행은 해당 작업의 revision과 관찰한 선택 노드 ID를 `selection-info` 요청에 고정한다. 현재 세대의 실행 시작 기록과 해당 세션, 파일, 페이지 및 노드의 좌표 응답을 검사한 경우에만 성공으로 표시한다. 같은 범위의 후속 읽기는 기존 작업을 재사용한다. 응답에 텍스트를 요청하지 않는다. [첫 연결과 읽기](../../docs/guide.md#처음-연결하고-선택-노드-읽기)

### 파일별 작업 포인터와 혼잡 복구

한 등록 작업공간은 최대 64개 파일의 최신 작업 ID를 보관한다. 1~128자 영숫자 파일 키를 지원하며 이전 단일 ID 포인터도 원래 파일에 연결한다. 같은 파일의 진행 중인 작업은 직렬화한다. 새 파일이 빈자리를 필요로 하면 가장 오래된 종결 작업의 포인터만 정리하고 원본 요청과 영수증은 ID로 계속 조회할 수 있다.

모든 슬롯이 진행 중이면 새 요청을 저장하기 전에 종료 코드 2와 상태 조회 방법을 반환한다. 명시적 `figma_control.py status`는 기한이 지난 작업을 종결하고, 인수된 쓰기의 결과가 불확실하면 보호 기록과 영수증을 보존한다. 메트릭스와 세션 조회는 저장된 상태를 변경하지 않고 기한 안에 있는 진행 작업만 보고한다.

이전 버전의 포화 인덱스에서 진행 중인 파일이 보이지 않으면 `figma_control.py status --workspace WORKSPACE --file-key FILE_KEY`로 확인한다. status와 새 요청 접수는 기존 요청을 대조해 누락된 원래 ID와 claim을 되찾는다. 모두 64개 슬롯에 들어가면 새 형식으로 저장한다. 진행 요청이 더 많거나 같은 파일의 작업이 겹치면 상태 응답에 원래 작업과 복구 안내를 표시하고 추가 접수를 보류한다. 기존 작업이 끝나거나 기한이 지나면 상태를 다시 확인한다. 보류 중에는 누락된 ID 목록만 재조회하며, 유휴 플러그인 폴링은 과거 요청 디렉터리를 순회하지 않는다. 이미 인수된 쓰기의 결과는 원래 claim으로 확인하고, 기한이 지난 쓰기는 기존 uncertain 읽기 복구 절차를 따른다.

### 이전 패널의 작업 보존

Codex가 같은 입력과 범위를 전달하고 실제 결과를 돌려받는지를 [기능별 대조표](parity-inventory.json)에 기록한다. 읽기와 쓰기, 일부 변경 선택, 기존 페이지 재사용과 새 복사본, 선택 레이어 메타데이터와 요청한 텍스트를 각각 구분한다. 연결·선택 표는 열린 뷰어의 메모리에만 유지한다. 서명된 작업 요청에 대한 결과 파일과 기존 파일별 기기 이력은 Codex에서 조회할 수 있다.

### 연결 실패와 마지막 결과

AC-RELAY-RETRY-STATE — 호스트가 결과 전송에 실패하면 8초 동안 재시도를 기다린다. 그동안 뷰어 요청마다 마지막 연결 상태, 마지막 결과, 진단 사유와 포트를 그대로 돌려주고 파일·페이지·선택만 새로 읽는다. 잃은 결과를 다시 보내지 않는다. 응답을 기다리는 폴링이나 실행 중인 작업이 있을 때는 상태를 다시 보내지 않는다. 그래서 뷰어는 마지막 응답 5초 뒤 스스로 응답 끊김을 표시한다. 호스트의 폴링 제한 시간은 15초다. 다시 연결되면 연결 상태는 live가 되고 사유는 지워지지만, `uncertain` 결과는 다음 명령 결과가 올 때까지 남는다. 뷰어는 응답이 끊겨도 마지막 문맥을 비우지 않고 `응답 없음`과 마지막으로 확인한 시각을 표시한다. 실행 중에 응답이 끊기면 `실행 중`을 계속 표시하지 않는다. 작업 결과를 확인하지 못했다는 제목과 함께, 다시 실행하기 전에 Codex에서 결과를 확인하라고 안내한다.

AC-RELAY-FAILURE-REASONS — 연결 진단 사유는 원인에 따라 나눈다. 정상 폴링이 같은 문맥으로 돌아오면 사유를 지운다.

| 사유 | 조건 | 뷰어 안내 |
|---|---|---|
| `control-auth-rejected` | HTTP 401·403 | `setup-status` 또는 `enable --refresh` 후 플러그인 다시 열기 |
| `control-request-rejected` | HTTP 409와 그 밖의 실패 응답(2xx 외). 메시지 크기 한도를 넘어 보내지 않은 요청이나 받은 뒤 거절한 응답도 이 사유를 쓰지만 오류 문구가 다르다 | 원인은 `연결 정보`에서 보고, 다시 실행하기 전에 Codex에서 이 요청의 결과와 오류 확인 |
| `server-unreachable` | 네트워크 실패와 시간 초과 | 포트를 표시하고 `serve` 실행 여부 확인 |
| `context-mismatch` | 응답이 다른 세션·파일·페이지·사용자의 문맥 | Codex에서 대상 확인 |

AC-RELAY-CONNECT-GUIDE — 사용자의 조치가 필요하면 펫이 이유와 할 일을 한 문장으로 말한다. Codex가 처리할 상황에는 Codex 대화에 붙여 넣을 문장과 `문장 복사` 버튼을 함께 둔다. 한 번에 한 가지만 안내하며 응답 없음, 연결 문제, 마지막 작업 결과, 프로필 순으로 고른다.

| 상황 | 복사할 문장 |
|---|---|
| `missing-control-config`, `server-unreachable`, `control-auth-rejected`, `control-request-rejected`, `context-mismatch`, `payload-limit-exceeded`, `relay-context-unavailable` | 있음 |
| 마지막 작업의 실패, 일부 실패, 미확인. 실행 중 응답이 끊긴 경우도 미확인으로 본다 | 있음. 다시 실행하기 전에 실제 결과부터 확인하게 한다 |
| 프로필 미확인, 프로필 저장 실패 | 있음 |
| `stale-runtime`, `file-key-unavailable`, 실행 중이 아닐 때의 응답 없음 | 없음. 사용자가 Figma에서 해결한다 |

연결이 정상이고 조치할 일이 없으면 현재 작업 창에 선택 상태(없음, 하나, 여러 개)와 완료한 작업에 맞는 요청 예시를 보인다. 문장에는 플러그인 ID, 제어 포트, 실패 개수만 넣고 토큰, 파일·레이어 이름, 오류 원문, 로컬 경로는 넣지 않는다. 자동 복사가 막히면 전체 문장을 직접 선택할 수 있게 보인다. 버튼은 복사만 하며 패널에서 요청을 보내거나 실행하지 않는다.

호스트의 영어 대체 문구는 `Local relay rejected authentication`, `Local relay rejected the request`, `Local relay message exceeded its size limit`, `Local relay is unavailable`, `Figma context changed during relay`이며 Figma 원문 오류를 그대로 싣지 않는다.

AC-RELAY-RESULT-OUTCOME — 연결 상태와 마지막 작업 결과는 따로 표시한다. 전송이 성공한 에셋 영수증에서 일부 항목이 `error`이면 마지막 결과는 `partial`, 모든 항목이 `error`이면 `error`이다. 실패 수는 `resultDetail: {failed, total}`, 작업 실패와 프로필 저장 안내는 `resultDetail: {code, message?}`로 보낸다. 뷰어는 코드를 번역하고, 원문 메시지는 최대 240자까지 기술 진단에 표시한다. 호스트는 상태를 보낼 때 `resultDetail`을 항상 포함하고, 세부 정보가 없으면 `null`을 보낸다. 뷰어는 `error`를 연결 문제의 진단에 사용한다. 이후 폴링과 연결 오류는 `lastResult`와 `resultDetail`을 바꾸지 않는다. 영수증을 잃으면 `lastResult`는 `uncertain`, `resultDetail`은 `null`이 된다. 뷰어는 실패 수를 `2개 중 1개 항목 실패`처럼 현지화해 결과 줄에 붙인다. 영수증 자체는 `status: ok`와 모든 항목을 유지한다. 실패·일부 실패·확인 필요 결과는 `연결 정보`를 펼치지 않아도 보이는 상태 영역에 표시한다. 성공 결과와 마지막 확인 시각은 `연결 정보` 안에 남는다. 실패가 있어도 연결 표시는 `연결됨`으로 남는다. 같은 내용의 폴링은 화면을 다시 그리지 않는다.

AC-PANEL-STANDALONE-TITLE — 가져오기·방향 검토·그래프 등 따로 실행하는 패널의 머리글에는 제품명을 반복하지 않고 언어 도구만 끝쪽에 둔다. 작업 이름은 바로 아래 화면 제목(예: `디자인 가져오기`)이 맡는다. 문서 제목과 머리글의 접근 가능한 이름에는 제품명을 유지한다. 선택 상세 표의 이름은 `레이어 상세`이다. 결과가 불확실할 때 상태 표시는 `미확인`, 제목은 `Codex에서 최신 상태를 확인하세요`로 역할을 나눈다.

AC-RELAY-LOCALE — 등록 패널 하단에서 한국어, 일본어, 영어와 자동을 선택할 수 있다. 로컬 제어 서버에 연결하지 않아도 바뀐 언어가 현재 화면에 반영된다. 현재 iframe과 파일에 대한 요청만 받아들이며, 저장할 수 있는 환경에서는 같은 파일을 다시 열었을 때 마지막 선택을 복원한다. 자동은 지원되는 기기 언어를 사용하고, 지원 언어를 찾을 수 없으면 영어로 표시한다. 파일·페이지·레이어의 원본 이름을 그대로 표시한다. 그래프 패널의 진단 UI와 사용자가 여는 Markdown은 선택 언어를 따르며 기계용 JSON의 구조와 값은 유지한다.

릴레이, 가져오기와 작업공간에 표시하는 오류 안내는 호스트의 상태 코드를 사용한다. 실제 기술 진단은 별도로 열어 볼 수 있다. 채팅은 사용자가 미리보기를 만든 시점의 표시 언어를 기본 요청과 가림 문구에 사용하며, 전송에는 확인한 미리보기 바이트를 사용한다. 방향 검토와 사양 보드의 생성 문구는 리비전에 고정된 원본 언어를 따른다. 기존 패킷과 생성 코드의 재현 근거를 보존한다.

[요구사항 연결](graph.json) · [기능 정책](../../library/figma-profile/policy.json) · [로컬 사용 안내](../../docs/guide.md)

## Registered asset exchange

A signed native-edit task fixes its file, page and input digest; the caller supplies the exact task revision. AC-ASSET-ADMISSION covers the public workspace compiler. AC-ASSET-EXPORT requires per-item native bytes, actual output dimensions and separate layer dimensions. AC-ASSET-LIBRARY covers exact published keys, variants, pinned local sources, observed slot preconditions and post-write getters. AC-ASSET-LOCAL binds every selected consumer update to the terminal export and reviewed local bytes. AC-ASSET-REST separates optional network stages and redacts credentials.

AC-ASSET-SELECTED-INPUTS — Every consumer mapping row is checked: a safe unique id, a unique safe path, a safe basename whose extension matches the export row's format (or the filename's format when that file is absent from the export). Only the rows chosen with `--select` need their file in the current export. A missing selected file becomes a target error at stage `select-input`.

AC-ASSET-APPLY-HASHES — Each target reports `before_sha256` (read before the call), `after_sha256` (read again after it) and `current_sha256`, which equals `after_sha256`. A `written` target must read back the desired bytes, otherwise it is a `conflict`. Every conflict has a `reason`, including a hard-linked target whose replacement would detach the other links.

AC-ASSET-OUTCOME — Every command returns `summary.items {total, ok, error, outcome}` and `summary.targets {total, succeeded, conflict, error, outcome}`; with `--mapping` it also returns `summary.inputs {total, available, error, absent}`. `outcome` is `none`, `complete`, `partial` or `failed`. A target that has no bytes keeps the export item's `stage` and `reason`; an OS error while writing uses stage `publish`. Exit status 2 means a refused run or a target conflict or error. `index` and `diff` without `--select` only read and still exit 0, so read `summary.items.outcome` for completeness. [Usage and format boundaries](../../docs/asset-exchange.md).

## 실환경 QA 회고 반영 계약 (별칭 · 포트 충돌 · 잔존 세션 · 모듈 분리)

- `REQ-RELAY-QA-HARDENING` — 동명 후보 구분용 작업공간 별칭(`--alias`), `setup-status`의 `manifest_path`/`port_listener`/`resolve-port-conflict`, v1 재실행 필요(`reopen_required`)와 v2 동적 계획 구분, `active`/`lingering` 세션 구분 및 `/control/disconnect`를 제공하며, 제어 서버 코드는 평탄한 sibling 모듈로 분리한다.
- `AC-RELAY-QA-HARDENING` — 제어 plane 단위 회귀와 런타임 구현 해시 검증이 모든 분리 모듈에서 통과한다.
