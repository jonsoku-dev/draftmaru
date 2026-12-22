# Figma Flow 통합 가이드

<a id="pet-studio"></a>
## 개인용 도트 펫 제작실

Codex에서 `$figma-flow-pet`을 직접 불러 사진이나 외형 설명을 전달합니다. 사진 대신 준비된 투명 PNG 시트 세 장을 [제작실](../skills/figma-flow-pet/assets/studio.html)에서 바로 열 수도 있습니다. 설치 경로의 파일 구조를 유지하거나 Codex에 단일 HTML 제작실을 요청하세요.

1. [시트 순서](../skills/figma-flow-pet/SKILL.md)에 맞춰 표정, 달리기, 활동 파일을 선택하고 **동작 만들기**를 누릅니다.
2. 포즈를 하나씩 확대하고 12개 동작을 재생합니다. 특히 인사, 점프, 돋보기 장면에서 발과 꼬리를 확인합니다. **이름 다시 뽑기**를 누르거나 원하는 이름을 입력합니다.
3. 검토를 마치면 **펫 파일 저장**을 누릅니다. **펫 열기**로 ZIP과 기존 `.flowpet.json`을 다시 열 수 있습니다. 새 기기에서는 새 이름이 붙습니다. 브라우저 저장 공간을 지우면 개인 설정은 사라집니다.

파일에는 도트 그림이 포함됩니다. 사진 기반 그림을 공유하기 전에 공개 범위를 확인하세요. 제작실은 오프라인에서 동작합니다. 별도 훅이나 Figma 플러그인 등록은 필요하지 않습니다. 등록된 Figma Flow의 발바닥 메뉴에서 고양이를 선택합니다. 위쪽에는 두 마리, 아래에는 세 마리가 있습니다. **불러오기**에서 펫 ZIP을 선택하면 윗줄 끝에 개인 펫 한 마리가 추가되고 바로 선택됩니다. 교체할 때는 원본 ZIP을 보관하세요.

- **이름 바꾸기**에서 직접 입력하거나 다시 뽑은 이름을 저장합니다. 선택한 펫과 이름은 해당 기기의 Figma 플러그인 저장소에 남습니다.
- 노트북과 왼쪽 위 상태 표시는 연결 정보, 상단의 접이식 막대(HUD)와 노란 서류함·이젤은 현재 페이지와 선택 레이어 상세(유형·크기·위치·채우기/선·오토 레이아웃·폰트)입니다. 오른쪽 아래 로그북에서는 이번 세션에서 Codex와 주고받은 요청·응답 로그를 볼 수 있고, 펫 말풍선은 해당 로그와 선택 변화에 맞춰 실시간으로 바뀝니다. 러그를 누르거나 고양이를 끌어 이동하고, 펫 클릭·말풍선 클릭·간식 그릇·작업 트로피 선반·실뭉치·쿠션으로 다양한 동작을 볼 수 있습니다.
- **설정 → 배경과 스킨**에서 기본 배경 여섯 곳을 선택합니다. 4:3 불투명 PNG나 배경 ZIP을 불러올 수도 있습니다. 이벤트 스킨 ZIP을 열면 배경과 머리 장식이 함께 적용됩니다. 스킨 해제로 기존 배경을 복원합니다.
- `$figma-flow-skin`을 직접 부르거나 [배경 제작실](../skills/figma-flow-skin/studio.html)에서 배경과 장식을 조립합니다. [그림 규격](../skills/figma-flow-skin/SKILL.md)을 따르세요. ZIP은 제작실이 만드는 단일 JSON 구조를 사용합니다. 폴더, 여러 항목, 실행 파일은 지원하지 않습니다.

[한국어](#korean) · [English](#english) · [日本語](#japanese)

<a id="korean"></a>

설치한 곳(원본, 포크, 다른 마켓플레이스)이 배포한 버전과, 반환된 `installedPath`의 두 plugin manifest를 대조하세요. 버전 문자열만으로 배포·설치·Figma 인수를 증명할 수 없습니다.

설치·사용·업데이트 안내의 정본은 이 문서 하나입니다. [설치 프롬프트](#setup-prompt) · [환경 설정](#environment) · [업데이트와 복구](#updates) · [이전 설치 정리](#install-replacement) · [회사 private 배포](#private-distribution)

모든 제품 절차는 [필수 시작 검사](#automatic-startup) 통과 후 시작합니다. 최초 등록·연결 복구 단계는 검사에 필요한 환경을 준비합니다.

이 가이드의 워크숍 예제는 두 시안을 비교합니다. 실제 작업은 구체적인 방향·참조가 있으면 한 안으로 진행하고, 비교를 요청했거나 방향 선택이 필요할 때만 여러 안을 만듭니다. 실제 프로젝트로 옮길 때는 8단계에서 내 브리프와 디자인 시스템을 연결하세요. 사용자가 대상 파일에서 Figma Flow를 실행 세션마다 한 번 열면 Codex가 localhost 명령으로 작업합니다. 대화·승인·프로필·작업 준비·결과 검증은 Codex에서 진행합니다. Figma 패널은 현재 문맥과 연결·실행 상태를 표시합니다. [복사해서 쓰는 설치 프롬프트](#setup-prompt)

<a id="platform-review"></a>

## 편집 가능한 시안과 앱 실행 검수

Codex에서 결과물과 검토 순서를 지정하세요. 별도 설치 프롬프트나 터미널은 필요하지 않습니다.

> 웹, iOS, Android의 숙소 예약 흐름을 같은 기획으로 검토해 줘. 먼저 편집 가능한 와이어프레임과 공통 컴포넌트를 보여 줘. 내가 승인한 뒤에만 다음 단계로 진행해 줘. 기존 Figma Flow 등록을 유지하고, 기기 검수는 전용 시험 앱만 사용해. 필요한 환경을 확인하고 이 프로젝트에서 부족한 부분만 준비해 줘. 계정과 약관은 내가 직접 확인할게.

| 화면에서 확인할 위치 | 다음 행동 | 완료 근거 |
|---|---|---|
| ① Figma Design의 플러그인 메뉴 | 시험 파일에서 **개발 → Figma Flow**를 한 번 엽니다. | 연결 정보에 표시된 파일과 페이지가 요청과 같습니다. |
| ② Codex의 계획 미리보기 | 기획 버전, 대상 ID, 이름, 예외와 변경 전 값을 확인합니다. | 원본, 와이어프레임과 승인한 범위를 구분합니다. |
| ③ 캔버스의 Components와 플랫폼별 시작 프레임 | 인스턴스의 원본으로 이동하고 날짜 변경을 확인합니다. | 실제 메인 ID, 인스턴스, 바인딩과 화면을 다시 읽습니다. |
| ④ Present에서 **날짜 변경 → 1박 → 확정 → 날짜 변경 → 2박 → 취소** | 프로토타입 시작점에서 직접 실행합니다. | 저장된 연결, 실행 요청, 관찰된 도착 화면을 별도로 기록합니다. |
| ⑤ Codex의 비교 화면과 패널의 첨부 검수 기록 | 단계별 기대값과 실제 총액, 누락된 기기를 확인합니다. | 원본 화면과 결과 파일의 지문이 맞고 모든 필수 단계가 관찰돼야 합니다. |

시작 프레임을 확인한 뒤 기존 파일의 프로토타입 링크를 사용합니다. 휴대폰에서도 같은 계정의 기존 권한으로 링크를 열 수 있는 경우에만 확인합니다. 파일을 공개하거나 공유 범위를 바꾸지 않습니다. 오디오 재생, 결제, 실제 서비스의 상태 저장, Smart Animate와 오버레이의 초점 복귀는 별도 관찰이 필요합니다. 오버레이 바깥 클릭 동작은 현재 읽기 전용 속성입니다.

검토 예제에서는 **검토 대기 → 상세 보기 → 승인 → 취소**로 상세 화면으로 돌아갑니다. 이어서 **승인 → 승인 확정 → 승인 기록 보기 → 검토 대기로**를 누릅니다. 외부 클릭으로 닫기를 시험하려면 Desktop에서 승인 버튼의 프로토타입 연결을 열어 **외부를 클릭하면 닫기**를 확인합니다. 닫힌 뒤 보이는 화면과 키보드 초점은 별도로 확인하세요. 클릭 전용 입력은 버튼으로 이동합니다. 드래그 영역을 선언했다면 오른쪽 영역에서 왼쪽으로 충분히 길게 끌고, 다음 화면 왼쪽에서 반대로 돌아옵니다.

### 기존 페이지에 토큰을 처음 적용하기

> 이 페이지의 Button 메인과 인스턴스를 읽고 Light와 Dark의 색상, 크기, 간격, 반경을 연결할 계획을 먼저 보여 줘. 예외는 유지하고 적용 전후와 복구 후의 실제 값을 비교해 줘. 새 플러그인은 만들지 마.

기존 바인딩이 없는 경우 등록 작업공간의 서명된 `native-edit` 계획에서 `adoption`을 사용합니다. `collection`에는 페이지 전용 이름을, `modes.Light`와 선택 항목인 `modes.Dark`에는 같은 이름·타입의 토큰 트리를 둡니다. 중첩 그룹, 불투명 sRGB와 6자리 색상, 숫자, px 치수와 `{color.accent}` 형식의 별칭을 지원합니다. 경로 구분은 토큰에서 점, 바인딩에서 슬래시입니다. `bindings`의 각 행에는 `main`, `node`, 전체 `instances`, `field`, `token`, 실제 `before` 값이 필요합니다. [합성 입력 예제](../tests/platform_contract.py)는 실제 ID로 다시 준비합니다.

| 그래프와 첫 바인딩의 field | Figma에서 확인할 값 | 타입과 대상 | 기존 native-edit의 일반 edits |
|---|---|---|---|
| backgroundColor | fills[0].color | COLOR, 메인 또는 자식 FRAME·RECTANGLE의 단일 SOLID | 지원 |
| color | fills[0].color | COLOR, 메인 안의 TEXT | 지원 |
| borderRadius | cornerRadius 및 네 모서리 | FLOAT, 메인·FRAME·RECTANGLE의 동일한 모서리 | 지원 |
| width, height | 같은 이름 | FLOAT, FIXED 크기 | 미지원 |
| gap | itemSpacing | FLOAT, 오토 레이아웃 | 미지원 |
| paddingLeft, paddingRight, paddingTop, paddingBottom | 같은 이름 | FLOAT, 오토 레이아웃 | 좌우만 지원 |

인스턴스를 직접 수정하지 않습니다. 혼합 색상이나 연결된 페인트 스타일, 허용하지 않은 대상은 중단합니다. 기존 단일 모드 이관은 여전히 실제 소유 컬렉션을 요구합니다. 새 이름으로 반복 생성하지 마세요. 동일한 초기 계획의 재적용은 기존 ID와 바인딩을 대조합니다. 기존 값 변경에는 `variableedit`, 프레임 모드 전환에는 `theme`의 `frame`, `collection_id`, `before`, `after`를 지정합니다. 모드 ID와 상속 상태인 null을 구별합니다. 두 번째 모드가 거부되면 먼저 같은 페이지를 다시 읽고 이번에 만든 컬렉션이나 변수의 잔여 여부를 확인합니다. 두 모드를 사용할 수 있는 전용 파일을 선택하거나, 한 모드만 검토해도 되는지 확인한 후 변경된 계획으로 다시 준비합니다. 단일 모드의 값을 바꿨다가 되돌린 결과로 테마 전환을 판정하지 않습니다.

### 연결이 끊겼을 때

> 지금 준비한 작업을 유지하고 기존 등록, 서버, 버전과 세대, 작업 리비전을 확인해 줘. 미확인 쓰기를 다시 보내지 말고 다음 행동 하나만 알려 줘.

등록 파일이 사라졌다면 이전 ID와 전체 복구 사본을 찾습니다. 과거 로그만으로 새 등록을 만들지 않습니다. `setup-status --workspace WORKSPACE --key KEY --expected-revision SHA`는 비공개 결과에 현재 및 전달한 버전과 세대를 표시합니다. 실제 갱신에는 검토한 현재 값으로 `--replace-expected`를 지정합니다. 새 페이지가 필요하면 **페이지 추가 → 시험 페이지 이름 확인 → 해당 페이지 선택**을 한 번 수행하고 Codex에서 파일·페이지 ID를 다시 확인합니다. 응답을 잃은 쓰기는 같은 범위의 서명된 discover 읽기로 대조합니다. 설치 파일 검사에서 생성된 바이트코드와 배포 파일 차이를 구분하고 어느 쪽도 통과시키지 않습니다. Python은 `-B`로 실행합니다.

페이지가 바뀌었다면 Codex에 “서명된 대상과 현재 탭의 페이지 이름·ID를 나란히 확인하고 다르면 쓰지 마”라고 요청하세요. 대상 이름은 이전 서명 읽기, 현재 이름은 패널의 연결 정보와 허용된 현재 페이지 읽기로 확인합니다. 이름을 확인할 수 없으면 추정하지 않습니다. 준비된 항목은 이전 리비전과 비교하고, 닫힌 패널은 같은 파일에서 **플러그인 → 개발 → Figma Flow**로 다시 엽니다.

### 필요한 도구만 준비하기

“웹과 Android만 검수해 줘”라고 하면 두 플랫폼만 확인합니다. “iOS 준비 상태만 알려 줘”는 읽기 전용입니다. 일반 디자인과 문서에는 모바일 SDK가 필요하지 않습니다. 검수기는 매번 선택한 도구, SDK, 기기, 빌드를 다시 확인합니다. 실행 요청에서는 이미 승인한 전용 기기를 다시 사용하고 꺼져 있으면 부팅해 실제 화면이 응답하는지 확인합니다. 모바일 비교 화면은 플랫폼별로 세로로 읽고, 넓은 화면에서는 세 열로 대조합니다. 준비 권한을 받은 호출에서만 전용 브라우저 설정, 사용 가능한 공식 SDK 관리자의 누락 도구, 전용 기기 생성과 부팅을 시도합니다. 확인되지 않은 다운로드와 다른 기기에는 개입하지 않습니다.

- Xcode는 선택된 개발자 도구 또는 요청한 `DEVELOPER_DIR`를 사용합니다. `FIGMA_FLOW_XCODE_VERSION`은 요청한 버전을 확인합니다. 약관과 최초 실행은 직접 Xcode를 엽니다. **Settings → Components**에서 다운로드 상태를 확인합니다. 설치가 끝나면 같은 요청으로 이어갑니다.
- Android Studio는 선택 사항입니다. `ANDROID_HOME`, `ANDROID_USER_HOME`, `ANDROID_AVD_HOME`, `ANDROID_ADB_SERVER_PORT`와 전용 기기를 사용합니다. 명시한 `FIGMA_FLOW_ANDROID_STUDIO` 경로와 `FIGMA_FLOW_ANDROID_STUDIO_VERSION`이 다르면 임의로 바꾸지 않습니다. SDK가 독립 설치돼 있으면 Studio 없이도 검수할 수 있습니다. 같은 이름의 가상 기기가 여럿이면 선택한 AVD 폴더와 실행 중인 기기의 실제 경로가 모두 일치해야 합니다.
- 기존 도구를 먼저 확인합니다. 새 설치가 필요할 때는 호환되는 최신 안정판을 권합니다. 요청한 기능을 실제 지원하지 못할 때만 해당 기능을 갖춘 버전으로 변경을 안내합니다. 샘플의 Gradle·Compose 설정은 샘플 재현용입니다. 제품의 출처와 무결성, 시작 검사 규칙은 유지됩니다.

[29개 인수 항목](../specs/002-platform-design/acceptance.md)

<a id="native-app-verify"></a>

### 사용자 네이티브 앱 직접 검수 (iOS · Android)

예약 샘플 대신 사용자 자신의 iOS `.app`/`bundle_id` 또는 Android `.apk`/`package`·`activity`를 전용 시뮬레이터·에뮬레이터에서 실행해 화면과 뷰 트리를 확인하려면 `tools/native_app_verify.py`를 사용합니다. Computer Use나 호스트 hook 없이 `xcrun simctl`·`xcodebuild`·`adb`·`uiautomator`만 사용하며, 실행 전 바이너리 SHA-256과 기기 식별자를 고정한 승인 해시(`--approve`)를 확인합니다.

```sh
python3 -B tools/native_app_verify.py init --platform android --package com.example.app --activity .MainActivity --out APP_SPEC.json
python3 -B tools/native_app_verify.py run --spec APP_SPEC.json --large
python3 -B tools/native_app_verify.py run --spec APP_SPEC.json --large --approve APPROVAL_SHA256 --out NEW_RESULT_DIR
python3 -B tools/native_app_verify.py verify --result NEW_RESULT_DIR/result.json --spec APP_SPEC.json
python3 -B tools/native_app_verify.py report --result NEW_RESULT_DIR/result.json --spec APP_SPEC.json --out NEW_REPORT.html
```

- **Android (`uiautomator` + `screencap`)**: `launch`, `open_url`, `tap`(셀렉터 또는 좌표), `input_text`, `back`, `wait` 단계마다 뷰 계층 XML과 PNG를 수집해 기대 텍스트·리소스 ID·금지 텍스트·화면 이탈(`offscreen`)·영역 0(`zero-area`)·잘림(`clipped`)·형제 문구 겹침(`overlap`)을 판정합니다. `--large`는 실행 전 `font_scale`을 저장했다가 종료 시 원래 값으로 복구합니다.
- **iOS (`direct` vs `xctest`)**: 기본 `direct` 모드는 `launch`, `open_url`, `wait` 단계의 스크린샷(`simctl io screenshot`)과 Dynamic Type(`--large`) 전환·복구를 수행하되 뷰 트리를 추정하지 않고 `tree_status: "unobserved"`로 정직하게 기록합니다(트리 단언 지정 시 실패 처리). 뷰 계층까지 검사하려면 `app.xctest`에 XCUITest 대상(`app-<step>-screen`·`app-<step>-tree` 첨부)을 지정합니다.

[범용 네이티브 앱 검수 사양](../specs/native-app-verify/spec.md)

<a id="device-design-verify"></a>

### 멀티 디바이스 디자인 검수 · 3계층 비교 · 스튜디오 (v2.0)

v2.0에서는 영속 WS/UDS 데몬(`tools/figma_daemon.py`)과 SHA-256 블롭 저장소(`tools/blob_store.py`) 위에서 여러 iOS Simulator, Android Emulator, 루프백 Web/WebView CDP 대상을 동시에 실행하고 Figma Design 원본과 3계층(토큰 색차 CIEDE2000·폰트·패딩 / 레이아웃·44pt·48dp·키보드 가림 / OS 크롬 마스킹 SSIM·히트맵)으로 대조할 수 있습니다. Computer Use와 호스트 hook은 사용하지 않습니다.

```sh
# 1. 영속 데몬 기동 (UDS RPC + WebSocket 브리지)
python3 -B tools/figma_daemon.py serve --workspace WORKSPACE

# 2. 멀티 디바이스 매트릭스 계획(approval_sha256 확인) 후 승인 실행
python3 -B tools/device_farm.py plan --manifest MATRIX.json
python3 -B tools/device_farm.py run --workspace WORKSPACE --manifest MATRIX.json --approve APPROVAL_SHA256 --out FARM_REPORT.json

# 3. 프로토타입 여정 컴파일 → 플랫폼별 매트릭스 내보내기
python3 -B tools/prototype_journey.py compile --input FIGMA_DOC.json --out JOURNEY.json
python3 -B tools/prototype_journey.py export-spec --journey JOURNEY.json --platform ios --target-id ios-main --device SIM_UDID --out MATRIX.json

# 4. 3계층 비교 · 면제 영속화 · 사인오프 검증 · 스튜디오 HTML 렌더링
python3 -B tools/design_device_diff.py compare --workspace WORKSPACE --figma-json FIGMA_FRAME.json --device-json DEVICE_OBS.json --out DIFF.json
python3 -B tools/design_device_diff.py waive --workspace WORKSPACE --fingerprint FINGERPRINT --status platform-variance --reason REASON
python3 -B tools/design_device_diff.py verify-signoff --workspace WORKSPACE --receipt SIGNOFF.json
python3 -B tools/device_review_studio.py render --report DIFF.json --out REVIEW_STUDIO.html

# 5. 라이브 디자인 토큰 프리뷰 (CSS · React Native · SwiftUI · Compose · Flutter)
python3 -B tools/live_token_bridge.py diff --before BEFORE_TOKENS.json --after AFTER_TOKENS.json
python3 -B tools/live_token_bridge.py emit --workspace WORKSPACE --tokens AFTER_TOKENS.json

# 6. 플러그인 재실행 없이 HTTP 제어 폴링으로 서명된 동적 계획 실행 (`figma_control.py serve` 실행 중)
python3 -B tools/figma_control.py plan-run --workspace WORKSPACE --kind fast-read --file-key FILE_KEY --page-id PAGE_ID
# 변경 노드의 실제 ID를 읽기 계획에 전달합니다.
python3 -B tools/figma_control.py plan-run --workspace WORKSPACE --kind delta-read --file-key FILE_KEY --page-id PAGE_ID --payload-json '{"nodeIds":["1:2"]}'
python3 -B tools/figma_control.py plan-run --workspace WORKSPACE --kind token-preview --file-key FILE_KEY --page-id PAGE_ID --payload-json '{"nodeId":"1:2"}'
```

- **비파괴 캔버스 오버레이**: `figma-bridge/device_overlay.js`는 원본 Design 프레임(`targetFrameId`)을 수정하지 않고 옆에 `[Figma Flow · Device Verify]` 형제 프레임을 생성·토글·정리하며, 선택 노드 검사(`selection-inspect`)와 변수 모드(`read-modes` 내부 액션, CLI의 `--kind token-preview`)·오차 노드로 바로 이동(`jump`)하는 경로를 제공합니다. `figma_control.py serve` 실행 중에는 `/control/poll`을 통해 별도 WebSocket 연결 없이도 `plan-run`과 검수 스튜디오의 이동·오버레이 버튼이 동작합니다. 위 예시의 노드 ID는 현재 읽기 결과의 실제 ID로 바꿉니다.
- **실제 런타임 구분**: 루프백 모의 테스트 통과만으로 실제 Figma Desktop 세션·물리 디바이스 인수가 완료되지는 않으며, 최종 릴리스 게이트(`create_signoff`)는 실제 승인된 빌드와 현재 Figma Design 리비전을 함께 검증합니다. [멀티 디바이스 검수 사양](../specs/device-design-verify/spec.md)

### 시니어 아키텍처 · Anti-Slop 미학 · 기존 파일 리팩토링 · 실환경 검증 (v2.2)

- **Anti-Slop 정량 미학 관문 (`tools/design_quality.py --aesthetic`)**: 기본·아키텍처 관문과 별도로 `weak-type-hierarchy`, `text-overcrowding`, `ai-slop-pattern`, `whitespace-imbalance`, `weak-cta-hierarchy` 경고와 구조화된 `remediations`, 조회 전용 `aesthetic_metrics()`를 제공합니다(기본 출력 스키마 및 `--expert` 5종 아키텍처 지표 불변). 구성 규칙은 layout·candidate·state에 적은 `surface_kind`를 따릅니다. 제품·폼·표 화면에는 큰 히어로를 요구하지 않습니다. 적지 않으면 레이어로 추정하고, 단서가 없으면 marketing으로 봅니다. 자리 채움 문구는 기본 검사에서 `placeholder-copy` 경고로 나옵니다. 새 비평 기록은 `figma-flow-artifact-critique-v3`을 쓰고 `--expert --aesthetic` 경고마다 처리 이유를 적습니다. 새 v2 비평은 받지 않습니다. 기록해 둔 v2 비평은 그대로 유효합니다. [화면 종류별 기준](../skills/figma-flow/references/visual-quality.md)
- **시니어 Figma 시스템 2.2**: `1..16`개 변수 모드(`setExplicitVariableModeForCollection` + Starter 1-mode 폴백), 중첩 인스턴스 노출(`exposed_instances` / `isExposedInstance`) 및 `component_properties`(`TEXT` · `BOOLEAN` · `INSTANCE_SWAP`), 로컬 `TextStyle` · `EffectStyle` · `GridStyle` 캐시 재사용 및 승격 리포트(`text_style_promotions` · `effect_style_promotions` · `grid_style_promotions`), `live-change-sync`의 `GridStyle` · 2D `GRID` 간격 · 비파괴 `css_diff_proposals`를 지원합니다.
- **기존 Figma 파일 자동 리팩토링 (`tools/figma_refactor.py`)**: 기존 페이지의 discovery readback을 `diagnose --readback READBACK.json`·`plan --readback READBACK.json --file-key FILE_KEY --page-id PAGE_ID --out PLAN_JSON`으로 처리합니다. 동적 계획 응답이라면 `result`의 `nodes`를 포함한 실제 읽기 결과를 사용하고 파일·페이지 범위는 원본 응답과 대조합니다. `figma_workspace.py prepare --kind native-edit -- --plan PLAN_JSON`('`refactor`' 변형)과 undo 롤백 가드로 반복 리터럴 변수 승격·반복 블록 컴포넌트 추출·비중첩 프레임 Auto Layout 전환을 적용한 뒤 `verify`로 대조합니다.
- **실환경 데스크톱 인수 (`tools/figma_live_accept.py`)**: `check-env`·`template`·`run`·`verify-evidence --report REPORT.json --require-all`로 실제 Figma Desktop 세션, v1 작업의 `native-started` 저널 단계 및 서명된 v2 `fast-read` 동적 계획의 `plan_id`·`claim_id`·`result_fingerprint`·디스크 readback(`.control/readbacks/dplan-<plan_id>.json`) SHA-256을 검증하며 미연결 시 `blocked`/`unverified`만 정직하게 보고합니다. `multi-mode-and-styles` 행의 `senior_readback.collection_mode_counts`·`multi_mode_observed`는 Starter 단일 모드(`[1]`, `false`)와 다중 모드(`>1`, `true`)를 구분해 기록합니다.
- **`PetRoom` 세션 요약·아키텍처 마일스톤**: Figma 패널 트로피 선반 팝업에 현재 세션의 연결·구조 스캔·오토 레이아웃·컴포넌트·반영·무오류 완료 배지를 읽기 전용으로 표시합니다.

### 실환경 QA 회고 반영 운영 규칙 (설치·별칭·세션·증거 가림)

- **등록과 포트 충돌 확인**: Figma 매니페스트 등록 뒤 모달 표시·토스트·실제 등록 경로를 함께 확인합니다. `python3 -B tools/figma_control.py setup-status --workspace WORKSPACE`가 `manifest_path`·`manifest_name`·`port_listener`와 `resolve-port-conflict` 복구 단계를 함께 반환합니다.
- **동명 후보 구분(`--alias`)**: 여러 후보를 함께 쓸 때는 `figma_workspace.py init --workspace WORKSPACE --id-from <MANIFEST> --alias qa-cand` 또는 `refresh --alias ...`로 개발 메뉴와 `RelayViewer` 별칭(`Figma Flow (<alias>)`)을 부여하고, `python3 -B tools/figma_live_accept.py check-env --workspace WORKSPACE --expect-alias qa-cand --expect-port PORT --expect-generation GEN`으로 의도한 후보를 확인합니다.
- **범위 지정 패키지 조회와 시작 영수증**: 다른 마켓플레이스 매니페스트가 손상돼도 `plugin_startup.py`가 대상 패키지 범위 조회로 폴백하고 `domain`·`retry_scope`·`lineage_summary`를 구분해 보고합니다(로그인 오류로 오진하지 않음).
- **v1 재실행 필요 여부와 잔존 세션 구분**: v1 `prepare`·`refresh`는 `reopen_required`·`expected_generation`을 출력하고, v2 `plan-run`(`fast-read`, `delta-read`, `selection-inspect`, `token-preview`, `device-overlay`, `design-ops`, `design-look`)은 재실행 없이 동작합니다(`asset-export`는 동적 계획에서 거부되며 정적 `asset_exchange` export read 경로를 사용). 미연결 검사는 `active` 세션과 `lingering` 세션을 구분하고 `check-env --expect-disconnected --wait-disconnected`를 통과한 뒤 실행합니다.
- **외곽 응답과 실제 읽기 결과 구분**: `plan-run --persist` 파일의 외곽 응답 전체를 다음 도구에 그대로 넘기지 않고 `.readback` 또는 `.result` 객체를 전달합니다(`figma_refactor.py plan --readback ...`, `prototype_journey.py compile`, `figma_live_accept.py verify-evidence --report ...`).
- **세대 보존 미리보기와 핀 변경 복구**: `figma_workspace.py prepare --preview`로 추가·보존·정리될 세대를 게시 전에 확인하고 QA는 격리 작업공간에서 실행합니다. 검토 영수증 갱신으로 입력 핀이 바뀌면 `StaleTaskInputsError` 안내에 따라 기대 리비전을 확인하고 `--replace-expected`로 재준비합니다.
- **캔버스 좌표·권한·루프백 뷰어·증거 공유**: 접근성 트리에 없는 캔버스 CTA는 논리 화면 px 단위를 쓰고, 클릭 뒤 결과 화면·선택과 파일 저장 대화상자의 대상 경로·이름을 재확인합니다. 작업공간은 소유자 전용(`0700`), 데몬 소켓은 짧은 `/tmp` `AF_UNIX` 폴백을 사용하며 추적 리포트(`skills/figma-flow/scripts/trace_report.py --serve`)와 검수 스튜디오(`tools/device_review_studio.py serve`)는 루프백 HTTP로 엽니다. 회차 마감과 공유 전 점검은 `tools/figma_live_accept.py seal-round`, `summarize`, `python3 -B tools/publish_guard.py files <PATH>`를 사용하고 이미지·대화 로그는 별도로 가림 처리합니다.

<a id="quickstart-lifecycle"></a>

## 빠른 시작: 1회 설정 · 세션 사용 · 멀티탭 동시작업

처음 쓸 때와 매 작업 세션에 해야 하는 단계를 섞지 않으면 반복 설정 안내 없이 바로 이어서 작업할 수 있습니다.

| 언제 | 누가 | 무엇을 하나요 |
|---|---|---|
| **처음 1회만** | 사용자 + Codex | Codex 플러그인 설치 → Figma 개발 메뉴에서 ID 1회 발급 → 고정 `WORKSPACE/manifest.json` 생성·등록 → ID 발급용 임시 템플릿은 개발 목록에서 정리해 `Figma Flow` 하나만 남김 → `enable --refresh` 실행 |
| **작업 세션마다** | Codex (`serve`) + 사용자 (`Figma Flow` 열기) | Codex가 `setup-status`로 기존 PC 작업공간을 찾고 `serve`를 유지 → 사용자는 작업할 Figma Design 탭에서 등록된 `Figma Flow`를 한 번 엶 → Codex가 `require`를 통과한 뒤 제품 작업 시작 |
| **새 작업을 `prepare`·`refresh` 했을 때만** | Codex + 사용자 | 패널에 **작업공간 갱신 후 재실행 필요** 안내가 뜨면 열린 플러그인 창만 닫고 같은 `Figma Flow`를 한 번 다시 엶 |

### 처음 연결하고 선택 노드 읽기

설치된 Codex 플러그인에서 `first-read`를 실행하면 현재 연결에 필요한 단계와 다음 명령을 확인할 수 있습니다. 새 작업공간은 Figma에서 먼저 발급한 ID로 만들고 `WORKSPACE/manifest.json`을 한 번 등록합니다. 기존 작업공간은 등록한 manifest를 계속 사용합니다. [고정 작업공간 등록](#5-고정-작업공간-등록과-검토-작업-준비)

```sh
"$PY" -B "$PLUGIN_ROOT/tools/figma_control.py" first-read --workspace "$WORKSPACE"
```

1. `next_action`과 `guidance`에 따라 제어 설정을 마치고 Figma Desktop과 같은 컴퓨터에서 로컬 서버를 유지합니다. `next_command`가 설치 경로를 생략하면 실제 설치본 루트에서 실행합니다.
2. 대상 Figma Design 페이지에서 **Figma Flow**를 열고 측정할 레이어 하나를 선택합니다. 여러 페이지에서 열린 경우 `sessions` 결과를 보고 `--file-key`와 `--page-id`를 함께 전달합니다.
3. `first-read`를 다시 실행합니다. 첫 실행에서 해당 파일과 페이지에 서명된 `discover` 작업을 발행하면, 같은 페이지에서 **Figma Flow**를 닫았다가 다시 엽니다. 레이어가 선택되어 있는지 확인하고 반환된 `next_command`를 실행합니다.
4. `state: "ok"`와 종료 코드 `0`으로 읽기 성공을 확인합니다. 결과의 `node_id`와 `absolute_bounding_box`가 실제로 읽은 노드와 영역이며, `readback`은 로컬 결과 파일입니다. 설정이나 다시 열기가 필요하거나 검증에 실패하면 종료 코드는 `2`입니다.

`first-read`는 선택한 노드의 위치와 크기를 읽습니다. 텍스트 내용은 요청하지 않으며, 캔버스 수정에는 별도로 준비한 작업이 필요합니다.

<a id="design-operations"></a>

## 캔버스에 그리고 고치기

Codex에 원하는 화면이나 고칠 부분을 말하면 열린 Figma Design 페이지에서 바로 만들고 고칩니다. 화면, 컴포넌트와 베리언트, 변수와 스타일, 프로토타입, 모션을 다룹니다. 작업할 때마다 플러그인을 다시 열 필요가 없습니다. 할 수 있는 일과 Figma에서 직접 해야 하는 일은 [Figma Design 기능 목록](figma-capabilities.md)에 있습니다.

> 지금 고른 카드의 간격을 정리하고 버튼 문구를 “수업 예약”으로 바꿔 줘. 바꾼 뒤 이미지를 보고 어색한 곳을 고쳐 줘.

> 이 파일의 변수와 버튼을 써서 휴대폰용 설정 화면을 라이트와 다크로 만들어 줘. 먼저 어떻게 만들지 한 문단으로 알려 줘.

Codex는 이 순서로 일합니다. 페이지 구조를 읽고, 방향을 정하고, 파일에 있는 변수·스타일·컴포넌트를 찾고, 문서를 검사하고, 적용하고, 저장된 이미지를 열어 보고, 최대 3번 고친 뒤 결과를 알립니다.

```sh
# 1. 페이지 구조와 파일이 가진 스타일·변수·컴포넌트 보기 (읽기 전용)
python3 -B tools/design_ops.py look --outline --workspace WORKSPACE --file-key FILE_KEY --page-id PAGE_ID
python3 -B tools/design_ops.py look --list styles,variables,components --workspace WORKSPACE --file-key FILE_KEY --page-id PAGE_ID

# 2. 새로 시작할 때의 재료: 색과 글자 체계, 컴포넌트, 화면 뼈대
python3 -B tools/design_craft.py theme --brand "#2F6B4F" > THEME.json
python3 -B tools/design_craft.py ops --brand "#2F6B4F" --prefix Shop > THEME_OPS.json
python3 -B tools/design_kit.py build button --brand "#2F6B4F" > BUTTON.json
python3 -B tools/design_patterns.py build settings --brand "#2F6B4F" --width 390 --mode both > SCREEN.json

# 3. Figma 없이 문서 검사와 근사 미리보기
python3 -B tools/design_ops.py check SCREEN.json
python3 -B tools/design_preview.py SCREEN.json --out PREVIEW_DIR --node "Settings, 390" --lint --profile mobile

# 4. 적용하고 이미지와 값을 다시 읽은 뒤 검사
python3 -B tools/design_ops.py run SCREEN.json --workspace WORKSPACE --file-key FILE_KEY --page-id PAGE_ID --out-dir ROUND_1
python3 -B tools/design_lint.py lint ROUND_1/inspect.json --profile mobile --theme THEME.json --fix-out FIX.json
```

| 명령 | 하는 일 |
|---|---|
| `design_ops.py` | 문서 검사(`check`), 적용(`run`), 읽기(`look`), 연산 찾기(`catalog`), 전송용 변환(`compile`) |
| `design_craft.py` | 브랜드 색 하나로 색·글자·간격·그림자 체계 만들기(`theme`, `ops`), 두 색의 대비 계산(`check-contrast`) |
| `design_kit.py` | 모든 상태를 갖춘 컴포넌트 문서 만들기. 목록은 `list` |
| `design_patterns.py` | 설정·표·로그인·결제 등 화면 뼈대 만들기. 목록은 `list`, 문구는 `--content`에 세트 이름(`saas-en`, `travel-ko` 등)이나 파일을 넘겨 바꿉니다 |
| `design_preview.py` | 브라우저로 그린 근사 이미지. Figma 렌더가 아닙니다. Chrome이나 Chromium이 필요하며, 없으면 HTML만 만듭니다. `--lint`는 `--html-only`와 함께 쓸 수 없습니다 |
| `design_lint.py` | 읽은 화면의 대비·간격·정렬·글자 단계 검사. `--fix-out`은 계산으로 정해지는 수정만 문서로 만듭니다. 포스터처럼 한 장짜리 그래픽은 `--profile graphic`을 씁니다. 오류가 있으면 종료 코드는 `1`입니다 |

- **문서**: JSON 하나에 여러 연산을 적습니다. 레이어는 노드 ID, 문서 안의 이름, `page`, 사용자가 고른 `selection`으로 지정합니다. [예제 문서](../examples/design-ops/settings-screen.json)를 참고하세요.
- **다시 실행**: 레이어마다 `key`를 붙이고 스타일·변수·속성에 `ifExists`를 쓰면 같은 문서가 새로 만들지 않고 고칩니다. 자식 레이어에도 각각 `key`가 필요합니다. 문서에서 빠진 레이어는 지우지 않고 알리며, 손으로 복사한 레이어는 건드리지 않습니다.
- **이름과 분위기**: 만든 변수와 스타일의 이름은 `Kit`로 시작합니다(`Kit Color`, `Kit/heading/lg`). 바꾸려면 테마·컴포넌트·화면 명령에 같은 `--prefix`를 줍니다. `--voice`는 `plain`, `craft`, `bold`, `soft` 중 브랜드에 맞는 성격을 고릅니다. `--exact-brand`는 버튼에 브랜드 색을 그대로 씁니다. 모드를 하나만 허용하는 플랜(Starter)에서는 `--single-mode light`를 씁니다.
- **놓을 자리**: 좌표를 적지 않은 화면과 컴포넌트는 기존 작업의 오른쪽에 놓이고, 다시 실행해도 사용자가 옮긴 자리를 지킵니다. 자리를 직접 정하려면 `--at X,Y`를 씁니다. 이때는 기존 화면을 피하지 않습니다.
- **맞는 화면이 없을 때**: 목록에 없는 화면이나 이미 디자인이 있는 파일에서는 뼈대를 쓰지 않고 내용에 맞춰 직접 구성합니다. [순서와 예제](../skills/figma-flow/references/design-ops.md#맞는-패턴이-없을-때)
- **덮어쓴 값**: 이미 있던 변수나 스타일의 값을 바꾸면 결과의 `updated-existing`에 예전 값이 나옵니다. 직접 적은 값이 스타일이나 변수 연결을 대신하면 `style-detached`, `binding-removed`로 알립니다.
- **결과 파일**: `--out-dir`에 이미지와 함께 `inspect.json`(값), `refs.json`(만든 레이어의 이름과 ID), `lists.json`(변수·스타일 목록)이 저장됩니다. 화면에는 개수와 요약만 나옵니다.
- **미리 확인**: `run --dry-run`은 이름과 글꼴이 파일에 있는지 Figma에서 확인하고 아무것도 바꾸지 않습니다.
- **팀 라이브러리**: `look --list library-variables`는 파일에 켜 둔 팀 라이브러리의 변수와 키를 보여 줍니다. 라이브러리는 Figma의 Assets 패널에서 직접 켭니다. 켜 둔 라이브러리에 변수가 없으면 `no-library-variables`로 알립니다.
- **영상**: 움직이는 내용이 있고 페이지 바로 아래에 있는 프레임은 `look --render NODE_ID --format MP4`(`WEBM`, `GIF`)로 저장합니다. 응답은 8 MB까지입니다. 더 큰 영상은 Figma에서 내보냅니다.
- **작은 수정**: 문구나 색처럼 이미 있는 레이어 몇 개의 값만 바꿨으면 결과가 `completion.scope: edit`입니다. 다시 읽은 값과 이미지를 확인하면 끝나며, 개발 전달용 검사와 문서는 만들지 않습니다. 화면과 컴포넌트를 전달할 때는 기존 검사를 모두 통과해야 합니다.
- **종료 코드**: `0`은 완료, `1`은 문서 오류, `2`는 Figma가 적용하지 않았거나 결과를 모르는 상태입니다. `1`이면 Figma에 보내지 않았습니다.
- **실패**: 중간에 실패하면 그 문서의 변경을 모두 되돌리고 원인이 된 위치를 `failed.at`에 적습니다. `rollback-conflict`이면 되돌리기가 끝나지 않은 것이므로 해당 레이어를 직접 확인합니다. 실행 중에 손으로 고친 것은 그대로 둡니다. 삭제나 합치기처럼 하나씩 되돌릴 수 없는 연산은 다른 변경이 없을 때만 Figma의 실행 취소로 되돌리고(`undo-used`), 아니면 남은 연산을 알립니다.

### 결과를 알 수 없을 때

`uncertain`은 Figma에 보냈지만 답을 받지 못한 상태입니다. 같은 문서를 다시 실행하지 말고 결과의 `next`에 적힌 명령을 실행합니다. 확인할 때까지 그 파일에는 다음 쓰기가 막힙니다. 기록은 변경을 실행한 페이지에 있습니다. Figma에서 `next`에 적힌 페이지를 연 채로 실행하세요. 그 페이지를 지웠다면 결과의 `if_that_page_was_deleted` 명령이 막힌 상태를 풉니다.

```sh
python3 -B tools/design_ops.py look --reconcile PLAN_ID --workspace WORKSPACE --file-key FILE_KEY --page-id PAGE_ID
python3 -B tools/figma_control.py sessions --workspace WORKSPACE
python3 -B tools/figma_control.py status --workspace WORKSPACE
```

`applied`이면 이미 적용됐습니다. `rolled-back`이면 바뀐 것이 없습니다. `running`이면 도중에 끊겨 일부만 적용됐을 수 있으니 레이어를 먼저 확인합니다. `absent`는 기록이 없다는 뜻이며, 계획이 만료된 뒤에만 실행되지 않은 것으로 봅니다. `sessions`의 `busy`와 `running_plan`은 지금 실행 중인 작업을 보여 줍니다.

`run`은 보내기 전에 `plan PLAN_ID`를 출력합니다. 명령을 중간에 멈춰도 이 ID로 결과를 읽을 수 있습니다. 기다리는 명령이 없는 계획은 Figma가 아직 가져가지 않았으면 취소됩니다. 이미 적용됐으면 `status`의 `unreported_plans`에 남고, 같은 문서를 다시 보내면 먼저 확인하라고 알립니다. 같은 파일을 두 창에서 열어도 쓰기는 한 번에 하나만 실행됩니다.

### 직접 만든 계획 보내기

`plan-run`은 위 명령이 쓰는 전송 경로입니다. 종류에 쓰기용 `design-ops`와 읽기용 `design-look`이 추가됐습니다. 긴 계획은 명령줄 대신 파일이나 표준 입력으로 넘깁니다. `--payload-json`과 함께 쓸 수 없습니다.

```sh
python3 -B tools/design_ops.py compile SCREEN.json --out PAYLOAD.json
python3 -B tools/figma_control.py plan-run --workspace WORKSPACE --kind design-ops --file-key FILE_KEY --page-id PAGE_ID --payload-file PAYLOAD.json
```

파일은 12 MiB 이하의 일반 파일이어야 합니다. 심볼릭 링크, 파이프, 누구나 쓸 수 있는 파일은 거부합니다. `.control/readbacks`에 남는 결과에는 이미지가 `base64: null`로 저장됩니다. 이미지는 명령을 기다린 쪽의 `--out-dir`에만 저장됩니다. 캔버스 작업의 결과(`dplan-design-*.json`)와 다른 읽기 결과는 각각 최근 128개까지 보관하므로 서로를 밀어내지 않습니다.

### 업데이트한 뒤 한 번

이 기능은 플러그인 코드가 바뀐 버전부터 동작합니다. 설치본을 업데이트했으면 `refresh`로 작업공간을 갱신하고 `serve`를 다시 시작한 뒤, Figma에서 플러그인을 닫고 같은 **Figma Flow**를 한 번 다시 엽니다. 그 뒤에는 문서마다 다시 열지 않습니다. 순서는 [업데이트와 되돌리기](#updates)를 따릅니다.

한 단계라도 빠지면 `run`이 무엇을 해야 하는지 알려 줍니다. `setup-status`의 `runtime_current`가 `false`이면 작업공간의 플러그인 코드가 설치본보다 오래된 것이므로 `refresh`부터 합니다. 명령은 설치 폴더에 캐시 파일을 만들지 않습니다.

모의 Figma로 검사했습니다. 실제 파일에서는 글꼴, 플랜, 편집 권한에 따라 거부될 수 있습니다. 적용 결과가 `applied`여도 디자인이 좋다는 뜻은 아니므로 이미지를 직접 확인하세요. [요구사항과 확인 범위](../specs/design-operations/spec.md)

<a id="local-figma-features"></a>

## Figma 기능 찾기와 데스크톱 실행

기능 경로를 확인하고 요청한 작업을 Codex가 준비한 뒤 실행합니다. 패널 메뉴에서 예제를 골라 직접 적용하는 흐름은 제공하지 않습니다. 현재 저장소의 `design-grid` 예제를 실행하려면 [작업 준비와 실행](#6-시안-만들기-결과-저장-대조)을 따릅니다. Flow에 없는 공개 Plugin API는 별도 SDK 프로젝트에서 개발하고 그 경로의 실제 검증 범위를 기록합니다.

```sh
python3 tools/figma_feature.py route "마스크"
python3 tools/figma_feature.py route widget
python3 tools/figma_widget_project.py init NEW_WIDGET_DIR
python3 tools/figma_widget_project.py check NEW_WIDGET_DIR
python3 tools/figma_widget_project.py build NEW_WIDGET_DIR
python3 tools/figma_api_inventory.py search --owner InstanceNode setProperties
python3 tools/figma_api_inventory.py summary
python3 tools/figma_rest_inventory.py template getFileNodes
```

화면·컴포넌트·변수·프로토타입을 만들고 고치는 일은 [캔버스에 그리고 고치기](#design-operations)로 합니다. 그 목록에도 없는 공개 Plugin API는 [로컬 SDK 프로젝트](figma-sdk-project.md)에서 타입을 확인하고 코드를 작성·빌드한 뒤 대상 편집기에서 실행할 수 있습니다. [예제와 실행 범위](figma-recipes.md), [컴포넌트 속성 입력](component-property-authoring.md), [기능별 사용 경로](../skills/figma-flow/references/figma-feature-routes.md)를 참고하세요. REST는 인증이 필요한 별도 경로이며 내보낸 요청은 실행 전에 검토합니다. 팀 관리·유료 플랜·편집 권한·파트너 전용 API의 조건은 Figma가 결정합니다.

### 직군별 그래프 검토

기획자는 요구사항과 인수 조건을, 디자이너는 화면과 컴포넌트를, 개발자는 실제 속성과 근거를 같은 Figma Design 페이지에서 검토합니다. 선택한 graph 노드로 기존 페이지에 검토 보드를 적용하세요. [검토 범위와 명령](../specs/graph-review/spec.md)

### 디자인과 앱 개발을 함께 요청하기

먼저 공용 컴포넌트와 디자인 시스템을 구축한 뒤 상태별 시안과 화면 기획도, 주석, 이동·복귀가 가능한 프로토타입을 Figma에서 검토합니다. 한 안으로 요청해도 실제 결과를 확인한 뒤 “시안 확정”이라고 답해야 앱 구현을 시작합니다. “디자인 확정”도 같은 뜻입니다. 진행 상황을 묻는 말이나 “계속 진행해줘”만으로는 승인되지 않습니다. 색상이나 동선을 변경하면 이전 승인을 재사용하지 않고 수정한 시안을 다시 검토합니다. 디자인만 요청한 경우에는 앱 구현 권한이 생기지 않습니다. [검토 절차](../skills/figma-flow/references/direction-selection.md#디자인과-개발을-함께-요청한-경우)

<a id="review-status"></a>

### 검토를 어디서 재개할지 확인하기

시안 검토를 이어갈 때는 `status`로 요청서, 그래프, 미리보기, Figma 읽기 결과를 대조합니다. `review.next_action`은 현재 시안의 다음 단계입니다. `next_events`에는 그래프상 가능한 전이가 모두 들어 있어 지금 실행할 수 없는 항목도 있습니다. `--selection`을 생략하면 사용자 대화나 선택 기록을 열지 않습니다. 검토 폴더 밖의 Figma 읽기 자료는 검증 당시와 같은 파일을 `--readback`으로 지정합니다.

```sh
python3 -B tools/design_actions.py status --manifest REVIEW/directions.json
python3 -B tools/design_actions.py status --manifest REVIEW/directions.json \
  --selection REVIEW/selection.json --readback READBACK.json --format html > review-status.html
```

`selection-mismatch`가 나오면 해당 시안의 `selection.json`을 확인합니다. 시안을 수정했다면 이전 기록을 덮어쓰지 말고 새 검토본에서 확정합니다. 읽기 결과만 오래됐다면 먼저 같은 파일과 페이지에서 최신 값을 읽어 검토합니다. 이 보고서는 앱 생성 권한을 발급하지 않습니다.

<a id="inspect-flow"></a>

### 화면별 변경과 이동 경로 점검하기

웹 화면을 Figma로 옮긴 뒤에는 가져올 때 사용한 그래프와 해당 작업의 `read` 결과 파일을 지정합니다. 화면별 노드 소속을 대조하려면 계획 준비 단계에서 `--readback-scope screens`를 사용하세요. `apply` 결과나 작업 경로만 들어 있는 요약 파일은 사용할 수 없습니다.

```sh
python3 -B tools/design_actions.py inspect-flow --graph GRAPH.json --readback READBACK.json --require-text-geometry
python3 -B tools/design_actions.py inspect-flow --graph GRAPH.json --readback READBACK.json \
  --format html --include-previews > screen-map.html
```

- 시각 검수에는 `--require-text-geometry`를 사용합니다. 이 옵션은 엄격 검사를 포함하며, 글자가 있는 화면에서 원본 요소 연결이나 실제 좌표를 확인할 수 없으면 종료 코드 1을 반환합니다. 이전 형식에서 연결 자체가 없는 경우 일반 구조 검사는 가능하지만 배치 인수에는 쓸 수 없습니다.
- 위치 검사는 줄 상자가 부모 경계에서 원본보다 0.5px 넘게 더 튀어나오거나 예상 정렬 위치에서 4px 넘게 이동했는지 확인합니다.
- `텍스트 상자 겹침`(`text_overlap`)이 나오면 해당 화면의 **텍스트 위치 확인 사항**을 펼치세요. 원본에서 떨어졌던 두 문구의 요소 번호와 가로·세로 겹침량이 표시됩니다. 같은 부모 안의 일반 텍스트 상자가 양쪽 축에서 각각 0.5px를 넘게 겹치면 엄격 검사가 실패합니다. 화면당 50쌍까지 표시하며 나머지는 개수로 알려 줍니다.
- 상자 안에서 실제 글자가 닿는지, 다른 프레임이나 공용 컴포넌트에 가리는지는 1배율에서 확인하세요. 여백과 줄바꿈을 조정한 뒤 다시 읽어 [수정 전후를 비교](#compare-flow)하세요.
- 줄을 다시 나눌 때는 같은 원문에서 실제로 접힌 공백만 사용합니다. 단어 중간, 강제 개행 또는 구형 캡처처럼 경계를 확인할 수 없으면 원문을 유지합니다. `layout_drifts`에 `reason`이 남은 경우 폭과 여백을 확인하고 새 캡처로 검토하세요. 기존 프레임을 자동으로 교체하지 않습니다.
- 새 화면을 생성할 때는 가로·세로 4px 허용 오차와 부모·비텍스트 경계 안에서 겹침을 먼저 예방하고, 여유 공간이 부족하면 검토 실패와 `layout_drifts`의 `reason`을 남깁니다. 자세한 배치 규칙, 영수증 필드와 조치 방법은 [생성 단계의 문구 배치 확인하기](#generation-text-layout)를 보세요.
- 화면과 연결을 따로 검사합니다. 예를 들어 숫자 위치를 수동으로 조정하면 프레임은 변경으로 표시되지만 같은 버튼의 이동 경로는 정상일 수 있습니다. 수동 변경을 보존하고, 연결이 빠졌거나 복귀할 수 없는 화면부터 확인하세요.
- `--include-previews`는 허용된 로컬 브라우저 캡처를 문서 안에 포함합니다. 캡처의 해시와 크기를 확인한 뒤 검증된 클릭 영역을 통해 해당 화면으로 이동할 수 있습니다. 실제 수정 후의 Figma 화면이나 애니메이션 재생을 보여 주지는 않습니다.
- 기본 JSON에는 미리보기, 파일 키와 원시 노드 ID가 없습니다. 화면 제목과 문구는 포함되므로 외부 전달 전에 확인하세요. `--strict`는 차이가 있거나 근거가 부족하면 보고서를 출력하고 종료 코드 1을 반환합니다. 입력 자체를 검증할 수 없으면 오류를 반환합니다.
- 두 명령 모두 로컬 자료를 읽습니다. 예시의 출력은 원본과 다른 새 파일에 저장하세요. 보고서를 연다고 승인되거나 Figma가 수정되지는 않습니다.

<a id="generation-text-layout"></a>

### 생성 단계의 문구 배치 확인하기

웹 화면을 Figma Design 네이티브 레이어로 생성할 때, 브라우저가 잰 문구 크기와 Figma에서 실제 글꼴로 그린 문구 크기가 다르면 이웃 문구가 겹치거나 부모 경계를 넘을 수 있습니다. 생성 단계는 아래 순서로 위치를 보정하고, 해결할 수 없는 항목은 영수증과 검토 결과에 그대로 남깁니다.

#### 언제 위치가 달라지는가

브라우저에서 측정한 문구 폭·높이와 Figma의 네이티브 텍스트 상자 크기가 다를 때 위치를 조정합니다. 실측에서는 설치되지 않은 웹 글꼴이 다른 글꼴로 대체되면 3~4.4px, 음수 `word-spacing`이 반영되지 않으면 9~12.6px, `font-feature-settings: "palt"`가 반영되지 않으면 10~29px 넓어졌습니다. 네이티브 줄 상자는 캡처한 글자 상자보다 평균 4~5.5px 높았습니다.

#### 바꾸는 것과 바꾸지 않는 것

- **바꾸는 것:** 같은 부모 프레임 안에서 문구 레이어의 위치(`x`, `y`)만 옮깁니다. 단, 같은 캡처 DOM 문단에서 실제 공백 줄바꿈 경계를 확인할 수 있는 여러 줄 텍스트에 한해 공백 경계에서 줄을 다시 나눌 수 있으며, 이때 영수증에 `reflowed: true`가 기록됩니다.
- **바꾸지 않는 것:** 글자 삭제, 임의의 글자 크기 축소, 말줄임·클리핑·숨김으로 통과시키지 않습니다. 원본 그래프(`screen` 객체), 원본에 이미 있던 겹침과 각 변의 기존 돌출량, 그리고 디자이너가 이미 수정한 프레임은 그대로 보존합니다.

#### 세 가지 배치 경우

생성 단계는 (1) 글자·크기·원본 불변 → (2) 부모 경계(원본 돌출량 포함)와 비텍스트 벽 보존 → (3) 경계 안에 자리가 있으면 정렬 허용 오차(±4px)를 넘겨서라도 새 겹침 해소 → (4) 자리가 없을 때만 경계 안에서 최소 겹침 순서로 배치합니다.

| 조건 | 생성 결과 | `inspect-flow` 판정 | 영수증 |
| --- | --- | --- | --- |
| 예상 정렬 위치에서 가로·세로 ±4px 안에서 간격을 확보할 수 있음 | 허용 오차와 부모·비텍스트 경계 안에서 새 겹침과 추가 넘침 없이 배치합니다. | 통과(`current`) | 폭 차이 `\|drift\| > 1`이면 `layout_drifts`(`reason` 없음), 그 외 0.01px를 넘게 이동하면 `layout_adjustments` |
| ±4px로는 부족하지만 부모·비텍스트 경계 안에 자리가 있음 | 부모 경계(원본 돌출량 포함)와 비텍스트 벽을 넘지 않은 채 정렬 허용 오차를 넘어 새 겹침을 먼저 없앱니다. | 실패(`text_misaligned`) | 이동한 요소가 `layout_drifts`에 `reason`과 함께 기록됩니다. |
| 부모·비텍스트 경계 안에 자리가 없음 | 경계를 추가로 넘지 않으며 겹침 폭이 가장 작은 배치를 고릅니다. | 실패(`text_overlap`, 상황에 따라 `text_misaligned`·`text_overflow` 함께 표시) | 해당 요소가 `layout_drifts`에 `reason`과 함께 기록됩니다. |

#### 생성 영수증 읽기

`apply` 결과의 화면별 영수증에는 `layout_adjustments`와 `layout_drifts`가 포함됩니다.

- **`layout_drifts`**: 일반 문구 중 폭 차이가 1px를 넘거나(`|drift| > 1`), `reason`이 기록됐거나, `reflowed`가 `true`인 항목을 담습니다. 공용 컴포넌트 문구와 인스턴스 텍스트 오버라이드는 폭 차이가 1px를 넘을 때 `element_id`, `observed_width`, `native_width`, `drift`만 기록합니다.
- **`layout_adjustments`**: `layout_drifts`에 해당하지 않으면서(`|drift| <= 1`, `reason` 없음, `reflowed` 아님) 가로 또는 세로로 0.01px를 넘게 이동한 일반 문구 항목(`element_id`, `offset_x`, `offset_y`)을 담습니다.

| 필드 | 뜻 |
| --- | --- |
| `element_id` | 그래프에 기록된 원본 문구 요소 ID입니다. |
| `offset_x` | 부모 프레임 왼쪽 모서리 기준 최종 위치(`node.x`)에서 원본 상자의 부모 기준 시작 좌표(`box.x - parent.box.x`)를 뺀 가로 이동량(px)입니다. 가운데·오른쪽 정렬 문구가 넓어져 왼쪽으로 확장될 때도 `node.x`가 작아지므로 음수로 반영됩니다. |
| `offset_y` | 부모 프레임 위쪽 모서리 기준 최종 위치(`node.y`)에서 원본 상자의 부모 기준 시작 좌표(`box.y - parent.box.y`)를 뺀 세로 이동량(px)입니다. 한 줄 문구는 원본 글자 상자의 세로 중심에 맞추므로 줄 상자가 높아지면 보통 음수가 됩니다. |
| `observed_width` | 캡처한 원본 문구 상자의 폭(px)입니다(공용 컴포넌트 문구는 `labelBox.width`). |
| `native_width` | Figma에서 글꼴을 적용한 뒤 측정된 실제 텍스트 레이어 폭(px)입니다. |
| `drift` | `native_width - observed_width`(px)입니다. 양수면 Figma에서 더 넓어졌고, 음수면 좁아졌습니다. |
| `reason` | 경계·정렬·겹침·여백·줄 다시 나눔 제약을 충족하지 못했거나 허용 오차를 넘어 이동한 이유입니다(해당 시에만 포함). |
| `reflowed` | 같은 DOM 문단 줄이 공백 경계에서 안전하게 다시 나뉘었을 때만 `true`로 포함됩니다. |

다음은 `apply` 결과의 `readback` 파일 안 `web_design.screens[].layout_drifts`에 기록되는 한 행의 예입니다(요소 ID는 예시입니다).

```json
{
  "element_id": "el-56-0-t1",
  "offset_x": 6.01,
  "offset_y": -3.5,
  "reason": "Native text cannot fit inside its bounds without losing alignment.",
  "observed_width": 83.44,
  "native_width": 105,
  "drift": 21.56
}
```

이 행은 Figma에서 폭이 `21.56px` 넓어졌고(`83.44px` → `105px`), 원본 시작 위치보다 오른쪽으로 `6.01px`, 위로 `3.5px` 옮겼음을 뜻합니다. 이웃 문구와 겹치지 않게 하느라 정렬 허용 오차 4px를 넘겼기 때문에 `reason`이 기록됐으며, `inspect-flow --require-text-geometry`는 이 요소를 `text_misaligned`로 보고합니다.

#### `layout_drifts`의 `reason` 문자열

문구 배치와 줄 다시 나눔 경로가 `layout_drifts`에 기록하는 `reason` 원문은 아래 8가지입니다.

| `reason` 원문 | 뜻 | 할 일 |
| --- | --- | --- |
| `Native text is wider than the space between adjacent elements.` | 네이티브 문구 폭이 부모 경계(원본 돌출량 포함)나 비텍스트 이웃 사이 가용 폭보다 넓습니다. | 원본 웹의 칸 폭·여백을 늘리거나 Figma에 있는 글꼴로 맞춘 뒤 다시 캡처하거나, Figma에서 폭·줄바꿈을 직접 조정합니다. |
| `Native text is taller than the available vertical space.` | 네이티브 줄 높이가 부모 세로 공간(원본 돌출량 포함)을 넘습니다. | 원본 웹의 행 높이·세로 여백을 늘리거나 Figma에서 프레임 높이·줄 높이를 조정합니다. |
| `Native text overlaps an adjacent text layer within the available space.` | 부모·비텍스트 경계 안에 자리가 부족해 겹침을 최소화한 뒤에도 이웃 문구와 겹침이 남았습니다. | HTML 보고서의 **텍스트 위치 확인 사항**에서 겹친 두 요소 번호를 보고 칸 폭·간격을 넓히거나 줄바꿈을 조정합니다. |
| `Native text cannot fit inside its bounds without losing alignment.` | 부모 경계 안에서 겹침이나 넘침을 피하려다 예상 정렬 위치에서 4px를 넘게 이동했습니다. | 겹침 없이 정렬을 회복할 수 있도록 원본 웹의 칸 간격·글꼴 설정을 조정하거나 Figma에서 위치를 맞춥니다. |
| `Native text moved to avoid overlapping an adjacent text layer.` | 같은 묶음의 겹침을 해소하기 위해 완화 배치 단계에서 위치가 조정됐습니다(개별 이동량이 4px 이내여도 기록될 수 있습니다). | 같은 행의 인접 문구 배치와 여백이 의도와 맞는지 영수증과 Figma 화면에서 함께 확인합니다. |
| `Native text leaves insufficient space on one side.` | 앞뒤 여백이 있던 문구가 넓어져 한쪽 여백이 최소 기준(앞뒤 원본 여백과 글자 크기의 절반 중 작은 값)보다 좁아졌습니다. | 양쪽 여백이 충분한지 1배율에서 확인하고 필요하면 칸 폭이나 글꼴 설정을 조정합니다. |
| `The captured text boundary or style does not allow safe reflow.` | 여러 줄 문단의 경계·배경·스타일·공백 조건 때문에 안전한 공백 재줄바꿈을 적용할 수 없습니다. | 원본 웹의 줄바꿈 폭을 늘리거나 캡처를 갱신하고, 필요하면 Figma에서 직접 줄을 나눕니다. |
| `Captured lines cannot keep their insets at the native text width.` | 공백 경계로 줄을 다시 나누려 했지만 마지막 줄까지 원본 여백 안에 들어가지 않아 원문 줄 구성을 그대로 되돌렸습니다. | 원본 웹의 문단 폭을 넓히거나 Figma에서 텍스트 상자 너비와 줄바꿈을 직접 조정합니다. |

#### 확인 절차

계획 준비 단계에서 `--readback-scope screens`를 포함해 `PLAN.json`을 만든 뒤 아래 순서로 확인합니다. `run --operation apply`와 `run --operation read`의 표준 출력은 요약 JSON이며, 그 안의 `readback` 필드가 실제 결과 파일의 로컬 경로를 가리킵니다. 표준 출력 요약을 저장해 `--readback`에 넘기면 실패합니다.

```sh
# 1. 계획 적용 후 표준 출력의 readback 경로 파일을 열어
#    web_design.screens[] 항목의 screen_id, frame_id, layout_drifts, layout_adjustments 확인
python3 -B tools/figma_control.py run --workspace WORKSPACE --key KEY \
  --operation apply --file-key FILE_KEY --page-id PAGE_ID \
  --expected-revision CURRENT_REVISION --timeout 120

# 2. 실제 생성 결과를 화면 범위로 읽기 (표준 출력의 readback 경로를 아래 READBACK.json으로 사용)
python3 -B tools/figma_control.py run --workspace WORKSPACE --key KEY \
  --operation read --file-key FILE_KEY --page-id PAGE_ID \
  --expected-revision CURRENT_REVISION --timeout 120

# 3. 텍스트 배치 엄격 검사 실행 (READBACK.json = 2단계 read 출력의 readback 경로)
python3 -B tools/design_actions.py inspect-flow --graph GRAPH.json \
  --readback READBACK.json --require-text-geometry

# 4. 시각 확인용 HTML 보고서 생성
python3 -B tools/design_actions.py inspect-flow --graph GRAPH.json \
  --readback READBACK.json --format html --include-previews > screen-map.html
```

1. **`apply` 영수증 확인:** `run --operation apply`의 표준 출력에 있는 `readback` 경로 파일을 엽니다. `web_design.screens[]`의 각 화면(`screen_id`, `frame_id`)에서 `layout_drifts`에 `reason`이 남은 요소 ID와 `drift`·`offset_x`·`offset_y`, 그리고 `layout_adjustments`를 먼저 확인합니다.
2. **`read` 결과 경로 확보:** `run --operation read`를 실행하고 표준 출력의 `readback` 필드에 적힌 로컬 결과 파일 경로를 `READBACK.json`으로 사용합니다(표준 출력 요약 파일은 사용할 수 없습니다).
3. **`inspect-flow --require-text-geometry` 실행:** 2단계에서 얻은 `READBACK.json` 경로를 `--readback`에 넘겨 실행합니다. 종료 코드 0이면 통과(`current`), 1이면 실패 항목의 종류(`text_misaligned`, `text_overlap`, `text_overflow`)와 원본 요소 번호를 확인합니다.
4. **HTML 보고서(`screen-map.html`) 확인:** 같은 `READBACK.json` 경로로 보고서를 만들어 각 화면의 **텍스트 위치 확인 사항**을 펼쳐 겹침량과 예상·실제 좌표를 확인합니다.

#### 실패했을 때 조치하기

| 실패 종류 | 원인 | 조치 |
| --- | --- | --- |
| `text_misaligned` | 부모 경계 안에서 겹침·넘침을 피하려고 예상 정렬 위치에서 4px 넘게 이동했습니다. | 원본 웹에서 칸 폭·요소 간격을 늘리거나, Figma에 설치된 글꼴로 맞추고 옮겨지지 않는 글꼴 설정(`font-feature-settings: "palt"`, 음수 `word-spacing` 등)을 뺀 뒤 다시 캡처·생성합니다. 또는 Figma에서 위치를 직접 조정한 뒤 다시 `read`합니다. |
| `text_overlap` | 부모·비텍스트 경계 안에 자리가 부족해 최소 겹침 배치 후에도 같은 부모 안 일반 문구가 양쪽 축에서 0.5px를 넘게 겹쳤습니다. | HTML 보고서의 두 원본 요소 번호를 확인해 원본 웹의 칸 폭·줄 높이·간격을 넓혀 다시 가져오거나, Figma에서 텍스트 위치·줄바꿈을 직접 수정하고 다시 `read`합니다. |
| `text_overflow` | 문구 자체가 부모 경계(원본 돌출량 포함)보다 넓거나 높아 0.5px를 넘게 벗어났습니다. | 원본 웹의 컨테이너 폭·높이·글꼴을 조정해 다시 가져오거나, Figma에서 프레임 크기·여백을 조정한 뒤 다시 `read`합니다. |

Figma에서 직접 조정한 뒤에는 새 `read` 결과로 [수정 전후를 비교](#compare-flow)하세요. 사용자가 수동으로 편집한 프레임은 같은 그래프를 재적용해도 자동으로 덮어쓰지 않고 보존됩니다.

#### 한계

- 겹침을 없애기 위해 정렬 허용 오차를 넘길 때 이동량을 양쪽 문구로 나누므로, 왼쪽 정렬 첫 문구도 왼쪽 여백 쪽으로 움직일 수 있습니다(예: 13px 위치가 4.4px로 이동). 이때도 검토는 `text_misaligned`로 실패하며 영수증에 `reason`이 기록됩니다.
- `text_overlap` 자동 검사는 같은 부모에 속한 일반 텍스트(`kind: "text"`)끼리만 비교합니다. 다른 부모에 속한 요소 사이의 가림, 공용 컴포넌트(`kind: "component"`)와 다른 문구의 겹침, 그리고 텍스트 상자 안의 실제 글자 모양 접촉은 자동 겹침 검사 범위가 아니므로 1배율에서 확인해야 합니다. (공용 컴포넌트 안 문구의 자체 경계 이탈 `text_overflow`와 정렬 이탈 `text_misaligned`는 검사합니다.)

<a id="compare-flow"></a>

### 수정 전후 비교하기

같은 화면을 수정하기 전과 후에 각각 `read`를 실행하고 두 결과를 보존합니다. 같은 그래프·계획·Figma 파일·페이지에서 가져온 화면 범위 자료여야 합니다. 기준 시점은 현재 시점보다 빨라야 합니다. 원래 가져온 프레임을 덮어쓰지 않고 두 자료를 비교합니다.

```sh
python3 -B tools/design_actions.py inspect-flow --graph GRAPH.json \
  --baseline BEFORE.json --readback AFTER.json \
  --include-previews --format html > comparison.html
```

- 상단의 **변경 화면 바로가기**로 이전과 달라진 화면을 확인합니다. 새로 생긴 문제, 계속 남은 문제, 해결된 문제를 각각 화면 단위로 셉니다. 한 화면이 서로 다른 분류에 함께 포함될 수 있습니다. 화면 전체에 걸친 진단은 별도로 표시합니다.
- 레이어가 같을 때 크기와 글자 크기, 채우기·효과 종류를 비교합니다. 위치는 같은 부모 안에서 두 시점 모두 관측된 축만 비교합니다. `geometry`는 위치 자료의 범위이며 글자 크기 등 다른 항목은 `unavailable_fields`에서 확인합니다. 차이가 없는 것과 측정값이 없는 것을 구분합니다.
- 이전 캡처가 없는 경우나 상위 레이어가 바뀐 경우 이동 거리를 추정하지 않습니다. 한 화면에서 레이어 차이가 50건을 넘으면 생략한 건수를 표시합니다. 화면 안의 문구는 그래프에서 가져오며 원시 Figma 레이어 이름과 본문은 보고서에 넣지 않습니다.
- `--change-notes NOTES.json`으로 수동 조정 기록을 참고할 수 있습니다. `graph_sha256`, `initial_read_sha256`, `final_read_sha256`에는 세 파일의 실제 SHA-256을 사용합니다. `after_import` 배열에는 각 변경의 `screen`과 `element` 그래프 ID, 가로 이동량 `delta_x`를 기록합니다. 이 메모는 실측값으로 취급하지 않으며 실패나 승인 상태를 바꾸지 않습니다.
- `--strict`는 현재 근거를 기준으로 판정합니다. 이미 해결된 문제 때문에 현재 검사를 차단하지 않습니다. 비교가 성공해도 선택 기록이나 승인 상태를 변경하지 않습니다.

### 웹 화면을 편집 가능한 Figma Design으로 가져오기

같은 스타일의 버튼을 여러 화면에서 공유하려면 해당 화면을 한 그래프에 포함해 함께 가져옵니다. [공용 버튼과 텍스트 배치](web-design-capture.md#화면-사이의-공용-버튼)에서 재사용 조건과 이전 시안 보존 방법을 확인하세요.

화면 수집기가 만든 graph를 `python3 tools/native_edit.py web-design --graph GRAPH.json --file-key FILE_KEY --page-id PAGE_ID --out PLAN.json`으로 고정합니다. `--screen WEB-ID`를 반복해 가져올 화면만 고를 수 있고, `--preview-width 420`을 주면 private receipt에 제한된 크기의 실제 PNG 미리보기를 포함합니다. 이후 기존 격리 브라우저의 `native-edit` 작업에 `--plan PLAN.json`을 전달해 Figma에서 검토 후 적용합니다. 화면은 기존 요소 오른쪽에 새 소유 frame으로 생성되며 텍스트와 기본 도형은 네이티브 편집 노드가 됩니다. 지원하는 CSS 효과는 box-shadow, inset shadow, `filter: blur(px)`와 `drop-shadow(...)`, 그리고 90°·180° 선형 alpha mask입니다. 웹 이관의 기본 범위는 문서 전체입니다. 탭마다 높이를 다시 읽고, 영수증에서 요청 범위와 마지막 본문 확인 결과를 볼 수 있습니다. 첫 화면만 가져오려면 캡처에서 viewport를 선택하세요. 방향별 테두리, 플레이스홀더, 브라우저의 표시 대소문자와 지원되는 인라인 SVG PNG 패턴은 [웹 화면 측정 안내](web-design-capture.md)에서 확인할 수 있습니다. 다른 filter와 mask, 지원하지 않는 SVG paint server 및 clip reference는 관측 제한으로 남습니다. 같은 graph 재적용은 실제 scene이 원본과 같을 때만 기존 frame을 재사용하고, 다른 frame이나 수동 편집이 감지되면 보존을 위해 중단합니다. raster 이미지는 graph 옆 로컬 파일, SHA-256, 파일 형식 서명을 요구하며 외부 요청은 사용하지 않습니다.

<a id="web-carousel-quickstart"></a>

### 모바일 웹 캐러셀을 캡처해 Figma에서 재생하기

이 절차는 Computer Use, browser extension, startup hook 없이 실행합니다. 수집기는 임시 프로필의 headless Chrome 또는 Chromium을 열며 현재 로그인한 브라우저 프로필을 재사용하지 않습니다. 캡처할 URL은 로그인 없이 열려야 합니다. 기존 전역 플러그인 설치가 있으면 `plugin add --json`이 반환한 실제 `installedPath`와 같은 비공개 workspace를 재사용하세요. 새 플러그인 ID나 marketplace를 추가하지 마세요. [설치 안내](#2-클론하고-codex에-설치)와 [고정 workspace 준비](#5-고정-작업공간-등록과-검토-작업-준비)를 참고하세요.

이 예제는 로컬 `example.test` 페이지에서 네 장짜리 기능 캐러셀을 390×844로 읽습니다. 페이지가 `http://127.0.0.1:8874/`에서 열려 있어야 합니다. `#features` ID가 중복되므로 첫 카드 이름으로 rail을 지정합니다. 실제 페이지의 제목, 카드 라벨, 레이아웃, 이미지 응답을 확인한 뒤 실행하세요.

```sh
PLUGIN_ROOT="/경로/checkout-or-installedPath"
PROJECT="/내/프로젝트/경로"
WORKSPACE="/내/비공개/Figma-Flow-Workspace"
SOURCE_URL="http://127.0.0.1:8874/"
CAPTURE="$PROJECT/team-status-390"
FILE_KEY="실제 Figma 파일 키"
PAGE_ID="실제 대상 Design 페이지 ID"

node "$PLUGIN_ROOT/tools/web_carousel_capture.mjs" \
  --url "$SOURCE_URL" --rail '#features ul' \
  --first-card 'Team Status Overview' --id team-status-mobile --out "$CAPTURE" \
  --interval-ms 5000 --width 390 --height 844
python3 -B "$PLUGIN_ROOT/tools/native_edit.py" web-design \
  --graph "$CAPTURE/carousel-graph.json" --file-key "$FILE_KEY" \
  --page-id "$PAGE_ID" --readback-scope screens --out "$PROJECT/carousel-plan.json"
python3 -B "$PLUGIN_ROOT/tools/figma_workspace.py" prepare \
  --workspace "$WORKSPACE" --key team-status \
  --title "Team status carousel" --project "PlanHub" --kind native-edit -- \
  --plan "$PROJECT/carousel-plan.json"
python3 -B "$PLUGIN_ROOT/tools/figma_workspace.py" refresh --workspace "$WORKSPACE"
python3 -B "$PLUGIN_ROOT/tools/figma_workspace.py" list --workspace "$WORKSPACE"
```

`--out`에는 새 경로를 지정합니다. Chrome 또는 Chromium, Node, Python이 PATH에 있어야 합니다. 브라우저가 기본 위치에 없으면 `--chrome /path/to/chrome`을 지정하세요. 이 예제 rail은 직접 카드 요소 네 개와 5000ms 자동재생을 사용합니다. 다른 페이지에서는 첫 카드의 정확한 제목을 `--first-card`에 넣고 `--interval-ms`에는 실제 측정한 간격을 지정합니다. 별도로 가져오는 carousel graph마다 다른 `--id`를 지정하세요. rail selector가 하나로 한정되면 `--first-card`를 생략할 수 있습니다. 출력 폴더에는 상태 PNG 네 장, 측정한 `WEB-saas-feature-N.json` 화면, `observations.json`, 전환 영수증, `media.json`, 고정 자산, `carousel-graph.json`이 들어갑니다. Plan을 만들기 전에 PNG 네 장과 `media.json`을 확인하세요.

`refresh`는 준비한 작업을 기존 workspace 플러그인에 게시합니다. 새 revision이 필요하면 같은 Figma Flow를 다시 실행합니다. Codex가 정확한 file/page/revision으로 `apply`와 `read`를 실행하고 실제 readback을 보관합니다. Readback은 프레임과 전환 설정을 확인하지만 Figma Present 재생은 확인하지 않습니다. [Codex 명령](#11-codex에서-대화-프로필-승인-결과-관리).

Codex에서 검증한 뒤 Figma의 Present 제어로 prototype을 재생할 수 있습니다. 이 단계는 실제 Figma prototype의 사용자 흐름을 확인하며 Figma Flow 패널에서 실행하지 않습니다. [작업 실행 명령](#11-codex에서-대화-프로필-승인-결과-관리).

<a id="web-tabs-quickstart"></a>
### 웹 탭 전환을 캡처해 Figma에서 재생하기

탭을 누르면 옆 패널의 내용이 바뀌는 화면을 같은 방식으로 가져옵니다. 아래 예제는 로컬 Devtool 홈(`http://127.0.0.1:8873/`)을 1440×900으로 열고 **Parallel Worker Handshake**, **Single Queue Pipeline**를 차례로 눌러 A→B→A를 관찰합니다. `--tabs`의 직접 자식이 탭 버튼이고, `--panel`의 보이는 글자가 상태를 구분합니다. CSS 클래스로 선택 상태를 추측하지 않습니다.

```sh
node "$PLUGIN_ROOT/tools/web_tabs_capture.mjs" \
  --url "http://127.0.0.1:8873/" --tabs .feature-btn-container --panel 'div.font-mono' \
  --click 'Parallel Worker Handshake' --click 'Single Queue Pipeline' \
  --id devtool-tabs-1440 --frame-key devtool-examples --out "$PROJECT/devtool-tabs-1440"
python3 -B "$PLUGIN_ROOT/tools/native_edit.py" web-design \
  --graph "$PROJECT/devtool-tabs-1440/tabs-graph.json" --file-key "$FILE_KEY" \
  --page-id "$PAGE_ID" --readback-scope screens --out "$PROJECT/tabs-plan.json"
```

패널 내용이 바뀌지 않는 클릭, 다른 요소에 가려진 탭, 페이지 스크롤이 생긴 클릭은 실패로 끝납니다. 각 전이는 출발 화면에서 실제로 누른 탭 프레임을 기록합니다. Figma에서는 그 탭 위에 투명한 `Click · 목적지` 프레임을 두고 즉시 이동하는 클릭 반응을 연결합니다. 탭 레이어는 그대로 편집할 수 있습니다. 관찰하지 않은 탭 조합은 연결하지 않습니다. 준비·적용·읽기와 **Present**는 위 캐러셀과 같습니다. [입력 형식](web-tabs-input.md)

<a id="web-disclosure-quickstart"></a>

### 웹 SaaS FAQ 아코디언을 캡처해 Figma에서 재생하기

단일 열림(`single-collapsible`) FAQ/아코디언도 같은 흐름으로 가져옵니다. 아래 예제는 로컬 SaaS(`example.test`) 페이지(`http://127.0.0.1:8874/`)를 1440×900으로 열고 5개 질문 중 2개 질문(`What is PlanHub?`, `How do I create my first workspace?`)에 7번 클릭을 실행해 `All closed`와 두 열림 상태(3개 상태), 6방향 전이(`open`·`close`·`switch`)를 관찰합니다.

```sh
node "$PLUGIN_ROOT/tools/web_disclosure_capture.mjs" \
  --url "http://127.0.0.1:8874/" --accordion '[data-slot="accordion"]' \
  --click 'What is PlanHub?' --click 'What is PlanHub?' \
  --click 'What is PlanHub?' --click 'How do I create my first workspace?' \
  --click 'How do I create my first workspace?' --click 'How do I create my first workspace?' \
  --click 'What is PlanHub?' \
  --id saas-faq-1440 --frame-key faq --out "$PROJECT/saas-faq-1440"
python3 -B "$PLUGIN_ROOT/tools/native_edit.py" web-design \
  --graph "$PROJECT/saas-faq-1440/disclosure-graph.json" --file-key "$FILE_KEY" \
  --page-id "$PAGE_ID" --readback-scope screens --out "$PROJECT/faq-plan.json"
```

수집기는 `aria-expanded`·`data-state`, 상태당 최대 1개 열림, 접힌 답변 비노출, trigger 상자 크기, 클릭 전후 스크롤 고정과 `hitTest`를 검사합니다. 기본 선택자(`--item`, `--trigger`, `--content`)가 페이지 마크업과 다르면 옵션으로 지정하고, 최대 32회 클릭까지 순서대로 전달할 수 있습니다. 컴파일러와 Figma 브리지는 모든 상태가 `initialState`에서 directed traversal로 도달할 수 있어야 통과시키며, 분리 순환이나 관찰하지 않은 전이는 거절합니다. Figma에서는 각 출발 화면의 trigger 위에 투명한 `Open · 질문`, `Close · 질문`, `Switch · 질문` hotspot(`ON_CLICK` → `NAVIGATE`)이 생기고 질문·답변 텍스트와 chevron 벡터는 편집 가능하게 남습니다. 준비·적용·읽기와 **Present**는 위 캐러셀과 같습니다. [관찰 입력 형식](web-disclosure-input.md) · [SaaS FAQ 인수 기록](../specs/interactive-web/disclosure.md)

현재 관측·미관측 API와 사용 가능한 Design 수신 객체는 `python3 tools/review_api_coverage.py` 및 우선순위 그래프에서 확인합니다. [Design 전용 설계](../specs/design-specialization/spec.md)

웹 앱의 상대 경로·최적화 이미지·CSS·글꼴을 테스트할 때는 [오프라인 에셋 매핑](html-asset-map.md)에 실제 응답과 로컬 파일의 SHA를 묶어 입력합니다. 지정한 기존 Design 노드의 실제 속성을 비교하려면 [API 조사 명령](native-api-probe.md)에서 선택 범위와 이전 영수증을 지정합니다.

<a id="g1-source-regeneration"></a>

### 예약 CTA를 내보내고 오프라인으로 인계하기

작은손의 예약 링크는 정본 그래프에서 생성한 CSS를 Django 정적 파일로 읽습니다. 기획자는 변경 전후의 요구사항과 직접 연결된 행동을 확인하고, 디자이너는 같은 페이지의 메인·인스턴스를 편집합니다. 개발자는 같은 graph SHA의 웹 모듈과 브라우저 계산값을 대조합니다. `0.35.0`에는 `v0.34.0` 이후 `main`에 통합된 **G1 소스 재생성**(`apps/little-hands/design/source.py`의 명시적 ID 이관, 채택 토큰·작성자 관계 보존, 차단된 CSS epoch와 재시도에 걸친 `retained_without_source` 고아 후보 유지)이 함께 배포 대상으로 연결됩니다. [실제 빌드 경로](../apps/little-hands/design/README.md) · [예약 CTA 검증](../apps/little-hands/design/VERIFICATION.md).

```sh
python3 tools/policy_impact.py --help
python3 apps/little-hands/design/publish_design_system.py
python3 tools/starter_cta.py prepare --graph GRAPH_JSON --readback FULL_NATIVE_JSON \
  --file-key FILE_KEY --page-id EXISTING_PAGE_ID --out NEW_PLAN_JSON
```

계획을 검토한 뒤 기존 workspace의 `native-edit` 작업에 `--plan NEW_PLAN_JSON`을 전달합니다. 적용한 메인과 인스턴스의 실제 ID를 다시 읽고, `graph_sync.py export --adopt`의 계획을 해당 작업의 파일·페이지에서 적용합니다. `pair`에는 실제 변수 getter와 브라우저가 읽은 CSS의 graph SHA 및 웹 모듈을 함께 제공합니다. Figma에서 바꾼 원색을 가져올 때는 먼저 `graph_sync.py import`로 dry-run을 하고, 같은 graph SHA의 관측으로 `--apply`를 실행합니다. 생성 CSS를 다시 발행하고 collectstatic 및 worker 재시작 후 새 pairing을 기록합니다.

실제 읽기와 웹 근거가 준비되면 아래 명령으로 컴포넌트 인계 팩을 만듭니다. 포함할 문구와 수신 범위를 확인하고 `--confirm-included-text`를 사용하세요. 수신자는 새 폴더의 `handoff.html`을 열 수 있습니다. `handoff.json`은 같은 관측의 기계 판독본입니다.

```sh
python3 tools/native_handoff.py --readback FULL_NATIVE_JSON \
  --graph-sync-graph GRAPH_JSON --graph-sync-pairing FRESH_PAIR_JSON \
  --web-module GENERATED_WEB_MODULE --component-key button.bookingCTA \
  --offline-pack --confirm-included-text --out NEW_OUTPUT_DIR
```

<a id="traceable-handoff"></a>

### 프로젝트의 Design 노드와 코드 심볼을 함께 인계하기

디자이너가 선택한 화면을 개발자가 구현 파일에서 찾을 수 있도록 `bindings.json`의 `traceable_handoff.targets`에 그래프 대상 ID를 키로 추가합니다. 각 대상에 `figma`의 `file_key`, `page_id`, `node_id`와 `code_node`를 지정합니다. 화면·상태·동작에서 코드 노드로 연결된 `implemented by` 관계와 코드 노드의 `source`를 확인합니다. `source`는 `app/app.js#render`처럼 그래프 폴더 기준 경로와 최상위 선언 이름을 사용합니다. JavaScript와 Python 소스를 검사하며, 프로젝트 코드는 실행하지 않습니다. [요구사항과 인수 조건](../specs/graph-review/spec.md#traceable-project-handoff)

기존 자료의 확인에는 `--intent inspect`를 사용합니다. 기획서에 취소 버튼이나 구현 보류 문구가 있어도 보고서를 생성할 수 있습니다. 검토로 초기화한 매니페스트는 재검사에서도 검토 상태를 유지합니다. 결과의 `design_completion`은 `not-claimed`이며 앱 생성 권한은 별도로 확인합니다.

Idea Notes 예제는 원본의 복사본에서 목록 화면을 `app/app.js#render`에 연결합니다. 먼저 실제 Idea Notes 목록을 가져온 Design 프레임의 파일 키, 페이지 ID, 노드 ID를 확인합니다. 기존 프로젝트라면 예제 복사 단계를 건너뛰고 자체 graph와 bindings를 사용합니다.

```sh
python3 -B examples/idea-notes/prepare-handoff.py --out "$PROJECT" \
  --file-key "$FILE" --page-id "$PAGE" --node-id "$NODE"
python3 -B tools/check_project.py --init --intent inspect \
  --brief "$PROJECT/brief.md" --graph "$PROJECT/graph.json" \
  --bindings "$PROJECT/bindings.json" --out "$BASE"
```

선택 읽기 전에는 `missing-getter`가 표시되고 종료 코드 2가 반환됩니다. `$BASE/manifest-001.json`의 `manifest_sha256`을 `MANIFEST_SHA`로 사용합니다. Design에서 목록 프레임을 선택하고 등록한 뷰어를 실행합니다. Codex는 같은 파일·페이지에 고정한 `discover` 작업의 키와 리비전으로 현재 선택을 읽습니다.

```sh
python3 -B tools/figma_control.py run --workspace "$WORKSPACE" --key "$KEY" \
  --expected-revision "$REV" --file-key "$FILE" --page-id "$PAGE" \
  --operation selection-info --handoff-manifest-sha256 "$MANIFEST_SHA"
python3 -B tools/check_project.py "$BASE/manifest-001.json" \
  --handoff-workspace "$WORKSPACE" --handoff-operation "$OPERATION_ID" --out "$REPORT"
```

`OPERATION_ID`는 성공한 첫 명령의 `id`입니다. 여러 페이지를 검토했다면 페이지마다 따로 읽고 `--handoff-operation`을 반복합니다. `traceable-handoff.md`에는 대상별 Design 링크, 코드 파일·심볼과 줄 번호가 표시됩니다. `traceable-handoff.json`에는 정확한 기준본, 소스와 읽기 해시가 기록됩니다. 미완료 시 먼저 해당 행의 이유를 확인합니다.

| 상태 | 의미 |
| --- | --- |
| `complete` | 현재 기준본의 코드 심볼이 확인됐고 같은 기준본과 작업으로 읽은 선택에 정확한 Design 노드가 있습니다. |
| `missing-binding` | 대상·관계·소스 경로 또는 심볼을 확인할 수 없습니다. |
| `missing-getter` | 확인할 수 있는 서명된 선택 읽기가 없거나 해당 선택에 노드가 없습니다. |
| `stale` | 프로젝트 기준본, 코드 또는 작업 리비전이 관측 근거와 달라졌습니다. |

보고서는 읽기 시점의 연결을 증명합니다. 이후 캔버스 변경을 확인하려면 선택을 다시 읽습니다. 로컬 작업공간이 읽기 결과를 인증하고, 보고서에는 작업공간 키나 선택한 레이어 이름이 들어가지 않습니다.

## 1. 두 플러그인의 위치 확인

| 어디에서 | 설치하거나 여는 것 | 역할 |
|---|---|---|
| Codex | 이 저장소의 `.agents/plugins/marketplace.json`을 통해 `figma-flow` 설치 | 브리프·자료를 읽고, 시안·그래프·Figma용 패키지를 생성하고 검증 |
| Figma Desktop | 한 번 등록한 비공개 `WORKSPACE/manifest.json` | **준비된 작업**에서 프로젝트 작업을 열고, 명시적 실행 후 실제 결과를 저장 |

Figma 작업공간 CLI의 준비·갱신은 현재 macOS/Linux의 POSIX 파일 보호를 사용합니다. Windows 로컬 CLI는 이 경로를 지원하지 않으므로 기존 standalone 호환 절차를 유지하거나 지원되는 POSIX 환경에서 준비한 전체 폴더의 전달·실행 범위를 별도로 확인합니다.

Mac 또는 Windows용 Figma Desktop에서 편집할 수 있는 **Figma Design** 파일을 엽니다. 첫 연습은 여유 페이지가 있는 연습용 파일을 권장합니다. 일반 Design 모드에서 진행합니다. Figma 계정의 가입·로그인은 사용자가 수행합니다. [Figma 개발 플러그인 안내](https://help.figma.com/hc/en-us/articles/360042786733-Create-a-classic-plugin-for-development)

## 기본 흐름: 한 번 실행하고 Codex에 맡기기

플러그인은 현재 계정·파일·페이지와 실행 모드를 읽어 [프로필을 자동으로 확인합니다](../specs/local-profile-init/spec.md). 플랜이나 좌석을 묻지 않으며 실제 파일의 편집 권한과 사용자가 허용한 작업 범위를 따릅니다.

소비자에게 Computer Use나 공식 Figma MCP 연결을 요구하지 않습니다. Codex는 이 플러그인의 localhost 명령을 사용합니다. 개발자는 별도로 허용된 환경에서 Computer Use로 검수할 수 있지만 제품 실행 의존성은 아닙니다.

1. Codex가 실제 Figma ID로 고정 작업공간과 요청한 작업을 준비합니다. 최초 등록은 4~5절을 따릅니다.
2. 사용자가 대상 Figma Design 파일에서 **Figma Flow**를 실행 세션마다 한 번 직접 열어 둡니다. 패널은 현재 파일·페이지·선택과 연결·실행 상태만 표시합니다.
3. Codex가 요청, 필요한 승인, 작업 준비, 실행 및 반환된 실제 JSON 검증을 관리합니다. 비교를 요청하면 Codex가 후보를 제시하고 사용자의 답을 기다립니다.
4. 연결이나 실행에 문제가 있으면 Codex가 상태와 진단을 확인합니다. Figma 패널에 대화 입력·승인·작업 실행 버튼은 없습니다.

```sh
# 기존 설정 여부와 필요한 다음 단계 한 번에 확인 (경로 생략 시 PC에 등록된 작업공간 자동 조회)
"$PY" -B "$PLUGIN_ROOT/tools/figma_control.py" setup-status

# Codex가 기존 private 작업공간에서 처음 한 번만 구성합니다. 포트는 예시이며 기본값은 library/figma-profile/policy.json의 controlEndpoint.defaultPorts.control입니다(setup-status의 next_command가 이 값을 사용).
"$PY" -B "$PLUGIN_ROOT/tools/figma_control.py" enable --workspace "$WORKSPACE" --port 43180 --refresh
"$PY" -B "$PLUGIN_ROOT/tools/figma_control.py" serve --workspace "$WORKSPACE"
```

다음 대화에서 작업공간을 경로 없이 재사용하려면 `figma_workspace.py remember --workspace "$WORKSPACE"`로 PC에 기억시킵니다. 여러 공간 중 기본값을 지정하려면 같은 명령에 `--default`를 추가합니다. `setup-status`는 유효한 기본값 또는 유일한 후보를 찾고, 선택이 필요하면 `--workspace`로 지정할 경로를 안내합니다. 기존 등록은 계속 사용되며 포트 등 현재 상태는 해당 작업공간에서 읽습니다. `enable`은 `manifest.json`과 생성된 `code.js`에 제어 설정이 아직 없으면 `refresh_required: true`를 반환하고(`--refresh`로 자동 반영), 이미 반영돼 있으면 `refresh_required: false`를 반환해 불필요한 재시작을 만들지 않습니다. `serve`는 Figma Desktop과 같은 컴퓨터에서 유지합니다. `run`과 `status`는 Codex가 사용합니다. relay와 Figma Desktop은 localhost 연결을 사용합니다. 현재 연결 결과를 확인하고 원격 Codex에서는 Desktop 머신에 명령을 전달할 경로를 준비합니다.

```sh
"$PY" -B "$PLUGIN_ROOT/tools/figma_control.py" run --workspace "$WORKSPACE" \
  --key invite-discovery --operation read --file-key ACTUAL_FILE_KEY --page-id ACTUAL_PAGE_ID \
  --expected-revision CURRENT_TASK_REVISION --timeout 120
"$PY" -B "$PLUGIN_ROOT/tools/figma_control.py" status --workspace "$WORKSPACE" --id OPERATION_ID
```

| 준비한 작업 종류 | 허용되는 operation |
|---|---|
| `review` | `create` |
| `import` | `import`, `read`; 지원되는 paired app 상태가 있을 때만 `sync` |
| `discover` | `read` |
| `sync` | `read`, `apply` |
| `native-edit` | `read`, `apply` — 준비한 네이티브 편집 계획 |

파일 키·페이지·revision은 실제 `list`와 현재 Figma/읽기 자료에서 가져옵니다. `--focus-page`는 **서명된 작업의 정확한 파일·페이지**가 있을 때 같은 파일 안의 그 페이지로만 이동합니다. 다른 파일을 열거나 사용자 화면을 추측하지 않습니다. `--no-wait`는 접수만 반환하므로 `status`로 완료를 확인해야 합니다.

성공 결과의 `readback` 경로를 정상 읽기 자료로 검증합니다. 검토는 `verify-native-review`, 선택된 풍부한 본제작은 `verify-production`을 사용합니다. 구조화된 가져오기는 9절의 `--require-match`·`native_handoff.py`, 그래프는 실제 웹 자료와 `pair`로 대조합니다. `state: ok`와 이력 표시가 디자인 승인·웹 일치·독립적인 출처 인증을 대신하지 않습니다. `error`·`expired`·`uncertain`이면 영수증을 보관하고 현재 상태를 다시 읽으세요. 접수된 쓰기의 결과가 불확실할 때 자동 재시도하지 않습니다.

0.26.2부터 같은 패킷의 준비 예약 또는 소유 보드가 남은 부분 생성 페이지를 발견하면 새 페이지 생성을 중단하고 기존 페이지 ID를 알려줍니다. 원래 graph·사진·노드와 현재 값을 먼저 대조한 뒤, 지원되는 명세 수정 계획으로 누락한 명세·주석·보드 연결만 복구합니다. 이 복구는 과거 영수증을 성공으로 바꾸거나 생성 완료 메타데이터를 대신 복원하지 않습니다. 기존 페이지·사용자 수정을 보존하세요.

Figma 플러그인은 사용자가 시작한 실행 모델이며 사용자가 닫을 수 있습니다([공식 실행 모델](https://developers.figma.com/docs/plugins/how-plugins-run/), [등록·실행 안내](https://developers.figma.com/docs/plugins/plugin-quickstart-guide/)). 닫힌 플러그인을 숨겨서 실행하거나 원격 코드를 평가하지 않습니다. 새 `prepare`/`refresh` 후 자동 재로드 여부는 Desktop 환경에 따라 다릅니다. 이전 revision이면 창을 닫고 **같은 고정 플러그인**을 다시 실행하며 영구 무재시작을 약속하지 않습니다.

진행 중인 네이티브 `run`이 끝난 뒤 같은 작업공간의 작업 목록을 갱신합니다. 플러그인이 이미 가져간 `claimed` 요청이 있으면 `prepare`·`refresh`의 새 게시를 거절합니다. 생성 도중 Desktop의 자동 재로드가 실행을 끊는 일을 줄이기 위한 검사이며, 게시 후의 모든 재로드를 원자적으로 제어하지는 않습니다. 먼저 `status`에서 완료를 확인하고 다음 작업을 준비하세요. 불확실한 실행은 현재 파일을 다시 읽어 복구한 뒤 검증하며, 중단된 자료를 성공 결과로 사용하지 않습니다.

![과거 인터랙티브 패널의 실제 Figma 작업공간 기록](images/panel-workspace.png)

이 화면은 실제 Figma 안의 과거 인터랙티브 패널을 기록한 이미지입니다. 현재 패널은 상태 뷰어이며 Codex가 작업을 준비하고 실행합니다.

0.24.1부터 run은 큐를 기록하기 전에 같은 작업공간의 실행 중인 서버 버전·구현 해시·지원 작업을 확인합니다. --no-wait도 준비된 서버에 요청을 넣은 뒤 즉시 반환하는 옵션입니다. 구버전·접속 실패·인증 문제 안내가 나오면 기존 작업공간의 서비스만 정상 종료하고 현재 설치본의 serve로 다시 시작하세요. 서버 확인과 실제 Figma 플러그인 실행·읽기 결과는 각각 검증합니다.

### Computer Use 없이 글꼴 적용하기

1. Codex가 시안 원본에 글꼴 패밀리와 스타일을 함께 지정합니다. 예를 들어 제목은 `Hahmlet Bold`, 본문은 `Noto Sans KR Regular`로 준비합니다.
2. 대상 Design 파일에서 Figma Flow를 엽니다. 시안을 생성하면 플러그인이 Figma가 제공하는 패밀리·스타일 목록을 확인하고 필요한 글꼴을 로드합니다. 글꼴 메뉴를 클릭할 필요가 없습니다.
3. 필요한 스타일이 없으면 시안 생성 전 진단에 나온 이름을 확인합니다. 조직에서 제공하는 글꼴을 사용하거나 원본에 사용 가능한 스타일을 지정해 다시 준비합니다. 웹에 포함한 폰트 파일은 Figma에서 별도로 사용할 수 있어야 합니다.
4. Codex가 실제 readback에서 `fontName.family`와 `fontName.style`을 읽어 원본과 대조합니다. 연결이 끊기면 viewer 상태를 확인하고 같은 Figma Flow 세션을 복구한 뒤 읽기를 다시 요청합니다. 패널에서 결과를 수동 저장하는 경로는 없습니다.

### 사진 입력 준비

사진 입력은 PNG·JPEG·GIF를 사용하고 가로·세로가 각각 4,096px 이하여야 합니다. 준비 단계에서 이미지 디코딩과 크기를 확인하며 원본을 자동으로 축소하지 않습니다. 큰 원본은 보존하고 제한 안의 사본을 제공하세요. [정상 사진·글꼴 연결 예제](../examples/regression-program/html/positive-assets/README.md)에서 실제 파일과 출처를 확인할 수 있습니다.

### 현재 패널 빠른 찾기

Figma Flow 패널은 수동 상태 뷰어입니다. 작업·대화·프로필을 편집하거나 실행하지 않으며, 연결이 안 될 때는 원인을 패널 상단 문구와 **연결 정보**에서 바로 보여 줍니다.

| 표시 / 진단 항목 | 의미 및 조치 |
|---|---|
| **현재 파일·페이지·선택한 대상** | 실제 활성 Figma 문맥에서 읽은 값. 선택이 읽기 한도를 넘으면 전체 개수와 생략 여부를 함께 표시합니다. |
| **연결 상태** (`연결됨`·`연결 중`·`연결 끊김`·`실행 중`·`미확인`·`응답 없음`) | 로컬 제어 서버와의 폴링·작업 상태. 초기 상태는 `연결 끊김`입니다. 마지막 응답 뒤 5초 동안 새 응답이 없으면 마지막 파일·페이지·선택을 지우지 않고 `응답 없음`과 마지막으로 확인한 시각을 표시합니다. 실행 중에 끊기면 `작업 결과를 확인하지 못했습니다`로 바뀝니다. 다시 실행하기 전에 Codex에서 결과를 확인하세요. |
| **마지막 작업 결과** (`마지막 작업 성공`·`마지막 작업 일부 실패`·`마지막 작업 실패`·`마지막 작업 확인 필요`) | 연결 상태와 별도로 표시합니다. 실패·일부 실패·확인 필요는 **연결 정보**를 펼치지 않아도 보이는 줄에, 성공은 **연결 정보** 안에 표시합니다. 에셋 항목 일부가 실패하면 `마지막 작업 일부 실패 · 2개 중 1개 항목 실패`처럼 실패 수를 함께 보여 줍니다. 결과와 실패 수는 다음 폴링이나 연결 오류가 생겨도 유지되고, 연결 표시는 그와 별도로 바뀝니다. |
| **원인별 안내 문구** | 제어 설정 미반영(`enable --refresh` 필요) · 인증 거절(`setup-status` 또는 `enable --refresh` 후 다시 열기) · 요청 미처리(서버 거절 또는 크기 한도 초과로 미전송. 원인은 **연결 정보**에서 보고, 다시 실행하기 전에 Codex에서 결과 확인) · 포트 `{port}` 서버 미연결(`serve` 확인) · 중계 중 파일·페이지·사용자 변경(Codex에서 대상 확인) · 작업공간 갱신 후 재실행 필요(창 닫고 같은 플러그인 다시 열기) · 파일 키 없음(파일 저장 여부 확인) 중 현재 원인을 표시합니다. HTTP 401·403과 409 같은 거절은 서버 미연결로 표시하지 않습니다. |
| **펫의 안내와 `문장 복사`** | 연결 문제, 실패하거나 확인되지 않은 작업, 편집 제한이 있으면 펫이 이유와 할 일을 알려 줍니다. `문장 복사`를 누르고 Codex 대화에 붙여 넣으면 Codex가 확인과 복구를 이어서 합니다. 플러그인을 다시 여는 것처럼 Figma에서 할 일은 버튼 없이 안내만 나옵니다. |
| **Codex 요청 예시** | 연결이 정상이면 위쪽의 페이지·선택 표시를 눌러 여는 **현재 작업** 창에서 지금 선택에 맞는 요청 예시를 복사할 수 있습니다. |
| **연결 정보 (펼침)** | `플러그인 ID · 제어 포트 · 세대`, 이 파일에 저장된 기존 제한과 현재 실행 문맥, 프로필 저장 범위(이 기기/세션), 마지막 확인 시각과 성공한 작업 결과, `레이어 상세` 표(이름·유형·ID)를 표시합니다. |

요청·승인·선택·작업 준비·실행·JSON 검증은 Codex에서 진행합니다. 연결이 끊기면 [Codex의 문맥 확인과 작업 실행](#11-codex에서-대화-프로필-승인-결과-관리)을 사용합니다. 아래 4~11절은 등록, 준비, 실행과 복구 절차입니다.

### 0.27에서 준비하고 확인할 범위

반복 컨트롤의 문구는 실제 TEXT property로 연결되고 같은 구조·지원된 너비 차이의 사용처는 main을 공유합니다. 선언한 variant만 유지합니다. Group은 정적 묶음, Frame은 크기·clip, Auto Layout은 선언한 행·열 관계를 맡습니다. 스크롤은 명시한 clipped Frame의 방향만 적용하고 실제 `overflowDirection` getter로 확인합니다. 입력·선택·표 전체를 자동 계열화하는 기능은 지원하지 않습니다.

작업 의존성과 입력 자료는 `prepare`의 `--` 앞에 지정합니다. `--depends-on`은 아래 JSON 배열 파일이며 `task_key`, `revision`, `relation`, `artifact`, `artifact_sha256` 다섯 필드를 받습니다. revision과 hash는 실제 `list`/준비 산출물의 64자리 값을 사용합니다. artifact는 `code.js`, `ui.html`, `manifest.json` 중 하나이고 relation은 `uses-output`입니다. 같은 프로젝트라는 이유로 edge를 만들지 않습니다. 아래 꺾쇠 값은 실제 값으로 바꿔야 하며 그대로 실행할 입력이 아닙니다.

```json
[{"task_key":"source-review","revision":"<exact-64-hex-task-revision>","relation":"uses-output","artifact":"code.js","artifact_sha256":"<exact-64-hex-artifact-sha256>"}]
```

이미 생성·검증한 입력 record를 사용합니다. 개인 원본은 비공개 root에 두고 공유 JSON에 비밀이나 개인 경로를 넣지 않습니다.

```sh
"$PY" -B "$PLUGIN_ROOT/tools/figma_workspace.py" prepare \
  --workspace "$WORKSPACE" --key linked-review --title "입력에 연결한 검토" \
  --kind review --depends-on "$PROJECT/depends-on.json" \
  --input-record "$PROJECT/input-record.json" --input-root "$INPUT_ROOT" -- \
  --manifest "$PROJECT/review/directions.json"
```

`INPUT_ROOT`는 record를 만든 실제 원본 root입니다. `--input-root`는 record 없이 사용할 수 없습니다. 기존 작업을 바꿀 때는 현재 revision을 `--replace-expected`로 추가합니다. pin·해시·출처가 바뀌면 record와 작업을 다시 준비합니다. 의존성은 현재·오래됨·은퇴·확인 불가를 구분하며 자동 실행하지 않습니다. 보존된 정확한 revision의 bundle은 재사용하고 발행 실패 때는 아직 admission되지 않은 새 산출물만 정리합니다.

기존 문서의 **Figma 값 읽기**에서 **너비·높이 요약 읽기**를 선택하면 기본 페이지의 해당 필드만 읽습니다. 화면과 JSON에 부분 범위·제외 항목을 표시하며 동기화 근거로 사용할 수 없습니다. 전체 읽기는 모든 허용 페이지의 근거로 교체합니다. 진단 버전은 실제 빌드 매니페스트를 사용하고 전달되지 않은 작업 정보는 미관측으로 남깁니다.

입력 자산은 kind·status·모든 CSS 출처와 freshness로 확인합니다. `present`, `404`, `rejected`, `external-unverified`를 구분하며 목록은 실제 요청·렌더 성공을 뜻하지 않습니다. 여러 CSS gap 값 중 요청하지 않은 값은 `unresolved_facts`로 남기고 임의의 scalar를 만들지 않습니다. 요청한 fact가 모호하면 준비를 거절합니다.

선택 동기화는 고정 selection manifest와 protocol을 확인합니다. alias·공유 consumer 묶음은 반만 적용할 수 없고 before 값·revision을 대조합니다. 부분 적용은 미선택 값·binding과 기존 marker를 보존합니다. 전체 pairing은 최신 full getter와 전체 범위 확인이 필요합니다. summary의 node/field coverage는 부분 관측이며 complete false를 전체 증거로 바꾸지 않습니다. 검증용 session snapshot cache는 없습니다.

이력의 canonical 실행 단계는 exact file/page/runtime 범위의 서버 journal에서 읽습니다. 로컬 cache의 UI 관측·실행 ID는 그 단계를 대신하지 않습니다. 읽기 전용 진단 내보내기는 기존 관측을 표시·다운로드하며 native 쓰기를 추가하지 않습니다. URL 자격 정보·토큰·개인 홈 경로를 제거하고 알 수 없는 사실은 unknown/unobserved로 남깁니다. 진단 파일도 공유 전에 내용을 확인합니다.

![Figma Flow 이력 탭의 스크롤 목록과 기록별 상태](images/panel-history.png)

이미지는 목록 위쪽에 보이는 몇 개 항목만 보여 줍니다. 더 오래된 기록은 패널에서 스크롤해 확인합니다.

## 2. 클론하고 Codex에 설치

아래 셸 예제는 원본 저장소에서 설치하는 macOS/Linux 환경의 예입니다. 회사 소스가 따로 지정되었으면 해당 배포 경로를 사용하고 실제 호스트 목록의 마켓플레이스 이름을 확인합니다. Windows에서는 [설치 프롬프트](#setup-prompt)가 PowerShell과 실제 경로에 맞는 명령을 실행하도록 할 수 있습니다. Figma를 직접 조작할 때는 Desktop을 실행한 컴퓨터가 생성된 패키지에 접근할 수 있어야 합니다.

```sh
RELEASE_TAG=vX.Y.Z # Use the canonical repository’s latest published stable release tag.
git clone --branch "$RELEASE_TAG" https://github.com/jonsoku-dev/figma-flow.git
cd figma-flow
git describe --tags --exact-match
codex plugin marketplace list --json
codex plugin marketplace add "$PWD" --json
codex plugin add figma-flow@figma-flow-local --json
codex plugin list --marketplace figma-flow-local --json
```

마켓플레이스 이름은 `.agents/plugins/marketplace.json`에서 읽고 회사 복제본은 실제 이름을 사용합니다. 기존 동명 소스가 다른 경로이면 먼저 비교합니다. `add --json`의 실제 `installedPath`를 기록하고 캐시 경로를 추측하지 않습니다. 설치 복사본의 `.codex-plugin/plugin.json`과 `plugin.json` 버전을 대조하고, 선택한 태그 이름의 버전과 일치하는지 확인합니다. Codex에서 이 폴더를 열고 새 채팅을 시작해 `$figma-flow`를 선택합니다. 같은 이름의 다른 체크아웃이나 이전 설치가 있으면 [이전 설치 정리와 실제 실행본 확인](#install-replacement)을 먼저 마칩니다.

Claude Code에서는 같은 폴더에서 `claude plugin marketplace add "$PWD"`와 `claude plugin install figma-flow@figma-flow-local`을 실행합니다. 설치와 시작 검사는 Claude Code 2.1.348과 Antigravity CLI 1.6.1에서 확인했고, 두 호스트에서 실제 Figma 작업 전체는 시험하지 않았습니다. GitHub Copilot CLI와 Cursor는 시험하지 않았습니다. [호스트별 확인 범위](../CONTRIBUTING.md#other-hosts)

## 3. 첫 비교 예제 준비

Python 3.13, Node.js 26에서 테스트한 예제입니다. 현재 체크아웃의 런타임 통과 여부는 별도 실행 증거로 확인합니다. 가상환경과 설계 산출물은 클론 폴더의 **바깥**에 둡니다. 아래 명령은 같은 셸에서 순서대로 실행합니다. `workshop-run`은 새 경로여야 합니다.

```sh
PLUGIN_ROOT="/plugin add --json이 반환한 실제 installedPath"
python3.13 -m venv ../figma-flow-env
PY="$(cd ../figma-flow-env/bin && pwd)/python"
"$PY" -m pip install -r "$PLUGIN_ROOT/requirements-optional.txt"
"$PY" -B "$PLUGIN_ROOT/tools/skill_dependencies.py" --check
```

고정 작업공간 연결과 필수 시작 검사까지 마치고 5절에서 워크숍 예제를 생성합니다.

<a id="4-figma에서-내-프로젝트-전용-id-받기"></a>

## 4. Figma Flow 작업공간 ID를 한 번 받기

이미 등록한 Figma Flow 작업공간이 있으면(`figma_control.py setup-status`로 바로 확인 가능) 그 고정 manifest와 ID를 재사용합니다. **완전 처음일 때만** 다음 순서로 사용자 소유 개발 ID를 발급받습니다.

> **주의 (중복 플러그인 방지):** 아래에서 만드는 폴더는 Figma가 발급해 주는 숫자 `id`를 얻기 위한 **1회용 임시 템플릿**입니다. 5단계에서 고정 작업공간(`WORKSPACE/manifest.json`)을 등록한 뒤에는 Figma 개발 메뉴에서 임시 템플릿 항목을 제거해 **`Figma Flow`가 하나만 보이도록** 유지하세요. 임시 템플릿 자체를 실행하면 `제어 연결 설정이 아직 반영되지 않았습니다` 안내가 뜨며 연결되지 않습니다.

1. Design 파일의 왼쪽 위 **메인 메뉴 → 플러그인 → 개발**을 엽니다. 목록 아래 **새 플러그인…**을 누릅니다. 아래 첫 화면에서 나중에 사용할 **매니페스트에서 플러그인 가져오기…** 항목도 확인할 수 있습니다.
2. 이름에는 `Figma Flow`(임시 템플릿과 구분하려면 `Figma Flow ID 발급용`)를 입력하고 **Figma Design → 다음**을 누릅니다.
3. **사용자 정의 UI(Custom UI) → 다른 이름으로 저장**을 누릅니다. 임시 전용 폴더(예: `figma-id-template`)를 지정합니다.
4. 저장한 템플릿의 `manifest.json` 경로를 Codex에 전달합니다. 숫자 문자열 `id`는 Figma가 발급한 플러그인 ID이며 파일 URL의 키나 node ID가 아닙니다. 이 ID로 고정 작업공간(`WORKSPACE`)을 구성하고 이후 모든 작업에 유지합니다. 다른 사람이 소유한 ID를 복사하지 않습니다.

![Figma 개발 메뉴에서 새 플러그인과 매니페스트 가져오기 위치](images/development-menu.png)

![플러그인 이름을 입력하고 Figma Design을 선택한 실제 창](images/new-plugin-dialog.png)

![사용자 정의 UI를 선택한 뒤 다른 이름으로 저장하는 창](images/custom-ui-template.png)

메뉴 표기는 Figma 버전·언어에 따라 달라질 수 있습니다. [Figma 공식 Quickstart](https://developers.figma.com/docs/plugins/plugin-quickstart-guide/) · [manifest의 id 설명](https://developers.figma.com/docs/plugins/manifest/)

## 5. 고정 작업공간 등록과 검토 작업 준비

아래 경로는 자신의 템플릿·비공개 작업공간으로 바꿉니다. `WORKSPACE`는 Git·공유 ZIP 밖에 두고 이후에도 같은 경로를 사용합니다. PC의 기본 작업공간으로 명시적으로 선택할 때는 초기화 뒤 `python3 -B tools/figma_workspace.py remember --workspace "$WORKSPACE" --default`를 실행합니다.

```sh
WORKSPACE="/내/비공개/Figma-Flow-Workspace"
"$PY" -B "$PLUGIN_ROOT/tools/figma_workspace.py" init \
  --workspace "$WORKSPACE" --id-from "/내가/저장한/Figma Flow/manifest.json"
"$PY" -B "$PLUGIN_ROOT/tools/figma_control.py" enable --workspace "$WORKSPACE" --port 43180 --refresh
```

1. Figma Desktop에서 4단계에 잠깐 만들었던 ID 발급용 임시 템플릿(`Figma Flow ID 발급용`)이 개발 메뉴에 남아 있다면 우클릭(또는 개발 플러그인 관리)으로 목록에서 제거합니다.
2. **플러그인 → 개발 → 매니페스트에서 플러그인 가져오기…**를 선택하고 고정 경로의 **`WORKSPACE/manifest.json`** 하나만 한 번 등록합니다. 내부 `.generations`의 파일이나 개별 작업 manifest를 대신 등록하지 않습니다.
3. 같은 ID의 템플릿을 이미 등록했다가 교체할 때는 실제 등록 경로와 ID를 먼저 대조하고 고정 `WORKSPACE/manifest.json`으로 등록 경로를 맞춥니다. 다른 플러그인 폴더를 덮어쓰지 않습니다.
4. 개발 메뉴에서 **Figma Flow**를 열고 열린 상태로 둡니다. 여러 Design 탭을 동시에 쓰려면 각 탭에서 같은 **Figma Flow**를 열어 두면 됩니다. Codex가 작업을 준비·실행하며 패널에서 **연결 정보**의 `플러그인 ID · 제어 포트 · 세대`로 올바른 등록본인지 바로 확인할 수 있습니다.

![Figma 파일 선택 창에서 manifest를 등록하는 위치](images/manifest-picker.png)

같은 컴퓨터에서 아래 서버를 유지합니다. 사용자가 대상 Design 파일에서 같은 플러그인을 열고 Figma 연결과 실행 정보 조회가 허용된 경우 [필수 시작 검사](#automatic-startup)를 실행합니다.

```sh
"$PY" -B "$PLUGIN_ROOT/tools/figma_control.py" serve --workspace "$WORKSPACE"
```

시작 검사에 통과하면 아래 예제로 워크숍 안내 게시판과 일정표 두 안을 생성하고 검토 작업을 준비합니다. 초기 상태는 `NATIVE_REVIEW_PENDING`입니다. 연결만 확인하려면 예제를 생략할 수 있습니다.

```sh
"$PY" -B "$PLUGIN_ROOT/examples/native-direction-review/demo.py" --out ../workshop-run
PROJECT="$(cd ../workshop-run && pwd)"
"$PY" -B "$PLUGIN_ROOT/tools/design_actions.py" status --manifest "$PROJECT/review/directions.json"
"$PY" -B "$PLUGIN_ROOT/tools/figma_workspace.py" prepare \
  --workspace "$WORKSPACE" --key workshop-review --title "워크숍 시안 검토" \
  --project "워크숍" --kind review -- \
  --manifest "$PROJECT/review/directions.json"
"$PY" -B "$PLUGIN_ROOT/tools/figma_workspace.py" list --workspace "$WORKSPACE"
```

Codex는 작업을 요청한 기본 채팅의 `CODEX_THREAD_ID`를 기록하며 하위 실행용 임의 ID로 바꾸지 않습니다. 일반 셸에서는 실제 채팅 UUID를 `prepare --thread-id UUID`로 지정할 수 있습니다. 둘 다 없으면 오프라인 작업으로 준비되고 **대화 미연결**로 표시됩니다. 잘못된 UUID는 거부하며 임의의 ID를 만들지 않습니다. 명령의 `--` 뒤에는 해당 종류의 생성기 **옵션만** 전달합니다. `--out`·`--plugin-id`·`--web-module`은 작업공간 도구가 관리합니다.

같은 작업 키의 입력이 같으면 재시도는 같은 작업을 유지합니다. 바뀐 원본으로 교체할 때는 `list`가 표시한 현재 revision을 **`--replace-expected REVISION`**에 전달합니다. 작업공간 manifest와 Figma ID는 유지하고 열린 이전 창을 닫아 다시 실행합니다.

예전 설치·등록은 [이전 설치 정리와 실제 실행본 확인](#install-replacement)에 따라 정리합니다. 현재 고정 작업공간과 문서 데이터는 유지합니다.

**다른 ID의 기존 문서:** private plugin data는 작성한 플러그인 ID에 묶입니다. 원래 ID로 작업공간을 만들거나 원래 standalone 패키지를 유지하세요. 다른 ID의 상태·패키지를 문자열만 바꿔 넣으면 소유권이 이전되지 않습니다. 하나의 새 ID로 통합하려면 기존 ID에서 실제 읽기 자료를 보관하고 별도의 명시적 이관을 준비합니다.

## 6. 시안 만들기, 결과 저장, 대조

Codex는 검토 패킷을 준비하고 같은 workspace의 `review` 작업으로 실행합니다. Figma 패널에서 작업을 선택하거나 JSON을 내려받지 않습니다.

![검토 작업에 연결된 두 후보와 검토 시안 생성 단계](images/panel-review.png)

패널은 준비된 후보와 검토 단계를 보여 줍니다. 본제작 방향은 Codex 대화에서 사용자가 선택합니다.

```sh
"$PY" -B "$PLUGIN_ROOT/tools/figma_control.py" run --workspace "$WORKSPACE" \
  --key workshop-review --operation create --file-key "$FILE_KEY" --page-id "$PAGE_ID" \
  --expected-revision "$REVISION" --timeout 120
```

Codex는 `run` 결과의 실제 readback으로 검토 명령을 실행합니다.

```sh
"$PY" -B "$PLUGIN_ROOT/tools/design_actions.py" verify-native-review \
  --manifest "$PROJECT/review/directions.json" --readback "$READBACK"
"$PY" -B "$PLUGIN_ROOT/tools/design_actions.py" status \
  --manifest "$PROJECT/review/directions.json"
```

이 비교 예제에서 검증을 통과하면 `WAIT_SELECTION`입니다. 앱 구현을 요청한 단일안은 `review.next_action`이 `present`인지 확인하고 검증된 시안을 제시합니다. Codex가 후보별 화면·팔레트·주석·프로토타입 경로를 검토하고 결과를 대화에 제시합니다. 본제작 방향은 사용자가 Codex 대화에서 직접 선택합니다. 실패하면 진단을 보존하고 원본 레이아웃을 고친 뒤 같은 작업 키를 새 revision으로 준비합니다. 실제 Figma 화면과 PNG 검토가 필요한 경우에는 Codex가 현재 작업 범위에 맞는 관찰 자료를 준비합니다. 과거 HTML 미리보기는 실행 증거가 아닙니다.

## 7. 비교와 실제 선택 기록

Codex가 화면을 열어 읽기 순서, 주 행동의 위치, 입력 오류·복귀, 모바일에서의 접근성을 비교하고 추천안을 설명할 수 있습니다. 검토 갤러리와 현재 리뷰 ID·해시·후보 ID를 제시한 뒤, 본제작에 사용할 후보를 사용자가 실제 채팅에서 지정합니다. Codex는 그 답이 들어 있는 로컬 관리 기록을 확인해 `design_actions.py select`와 `validate-selection`을 실행합니다. 관리 기록에는 다른 대화가 있을 수 있으므로 GitHub에 첨부하지 않습니다. 후보나 리뷰가 바뀌면 새 후보를 다시 비교합니다. [선택 명령과 기록 계약](../skills/figma-flow/references/direction-selection.md#선택과-후속-작업)

## 8. 내 기획과 디자인 시스템으로 시작

예제 대신 새 프로젝트 폴더에 기획서와 자료를 두고 Codex에 다음처럼 요청합니다.

> 첨부한 기획서로 팀원 초대 화면을 만들어 줘. 이 GitHub 저장소의 MUI 테마와 컴포넌트를 기준으로 해. 전문 분석 보고서와 모바일 캡처를 참고하고, 이메일 오류·제출 중·완료 상태를 포함해. 두 가지 배치를 비교해서 네 추천과 근거를 보여 줘. 검토 목적지는 Figma야.

Codex는 실제 적용 버전·테마·컴포넌트 경로와 상태를 확인해 `brief.md`, `research.md`, 그래프, 후보 파일과 `candidate-spec.json`을 준비합니다. 단일 텍스트 분석 보고서는 기존 `--research`에 그대로 지정할 수 있습니다. 출처가 여러 개면 핵심 관찰과 URL·커밋·파일 위치를 한 문서에 모읍니다. 코드 라이브러리에 대응해 만든 Figma 컴포넌트와 실제 연결된 Figma 라이브러리는 명세에서 구분합니다.

```sh
# 프로젝트 루트에서, 후보 원본과 에이전트의 비교 자료가 준비된 순서대로 실행
"$PY" -B "$PLUGIN_ROOT/tools/design_actions.py" draft --project . \
  --brief brief.md --research research.md --from-existing candidate-spec.json \
  --review-destination figma --out reviews/r1
"$PY" -B "$PLUGIN_ROOT/tools/design_actions.py" review \
  --manifest reviews/r1/directions.json --judgement agent-review.json
```

새 UI를 본제작할 때는 [디자인 검토 계약](../skills/figma-flow/references/design-review.md)에서 요구하는 Impeccable 및 제품에 적용할 디자인 스킬의 원본도 확인합니다. 브라우저에서 흐름을 재현한 캡처는 분석 자료로 쓸 수 있습니다. 최종 디자인 검토에는 해당 검사기가 허용하는 캡처 출처와 폰트·상태·에셋 증거가 필요합니다.

이후 같은 작업공간에서 검토 작업의 입력을 `reviews/r1/directions.json`으로 맞추고 6~7단계를 진행합니다. **브라우저에서만 비교하려는 요청**은 브리프에 `Local HTML only`라고 명시하고 `--review-destination local`을 사용합니다. 이 경로에서는 로컬 HTML·스크린샷을 비교하며 Figma 등록을 생략합니다.

## 9. 선택한 안을 Figma 본제작으로 전달

<a id="selected-rich-production"></a>

### 선택한 이미지·배치를 보존하는 본제작

풍부한 시안의 본제작은 실제 사용자 선택에 연결된 **한 방향**으로 준비합니다. Codex가 원본 검토 자료와 선택 기록을 읽고, 별도의 본제작 레이아웃·그래프·변경 요청을 고정합니다. 기존 원화·글자·글꼴·배치·이동 의미를 보존하면서 사용자가 요청한 대비 수정과 동기화 선언을 정확한 변경 전·후 값으로 연결합니다. 원래 검토 파일과 실제 읽기 자료는 덮어쓰지 않습니다.

| 입력 | 검사하는 계약 |
|---|---|
| `--selection` | 실제 관리 대화에서 확인한 선택 기록. 경로·해시·후보·사용자 원문 접두부가 현재 검토와 일치 |
| `--layout` | `figma-flow-authored-native-production-v1`, `scope: selected-production`, 선택된 후보 1개. `sourceSelection`에 선택 경로·해시, 후보 ID·해시, 검토 레이아웃 해시 보존 |
| `--product-graph` | 선택한 제품의 노드·연결·동작·프로토타입 의미 유지. 허용된 디자인 기반값과 동기화 선언만 반영 |
| `--change-request` | `figma-flow-selected-production-change-v1`. 선택·검토 레이아웃·본제작 레이아웃·본제작 그래프의 경로/해시, 실제 사용자 요청의 경로·접두부 길이/해시·원문 `directive`, `categories`, 각 변경의 `path/before/after/category` |

현재 변경 범주는 실제 요청으로 연결된 `contrast`와 `sync`입니다. `sync`는 시각 배치 변경 권한이 아닙니다. 대비용 면을 명시적으로 추가할 때는 덮는 기존 `text_ids`와 실제 범위를 선언하며, 참고 캡처 교체는 원본/새 파일의 `reference_changes` 핀으로 구분합니다. 별도 승인문이나 관리 대화 기록을 만들어 선택을 대신하지 않습니다.

```sh
"$PY" -B "$PLUGIN_ROOT/tools/figma_workspace.py" prepare \
  --workspace "$WORKSPACE" --key selected-production --title "선택한 방향 본제작" \
  --project "내 프로젝트" --kind review -- \
  --selection "$PROJECT/review/selection.json" \
  --layout "$PROJECT/production/native-layout.json" \
  --product-graph "$PROJECT/production/graph.json" \
  --change-request "$PROJECT/production/change-request.json" --file-key "$FILE_KEY"
"$PY" -B "$PLUGIN_ROOT/tools/figma_control.py" run --workspace "$WORKSPACE" \
  --key selected-production --operation create --file-key "$FILE_KEY" --page-id "$PAGE_ID" \
  --expected-revision "$REVISION" --timeout 120
"$PY" -B "$PLUGIN_ROOT/tools/figma_draft.py" verify-production \
  --packet "$PRODUCTION_ARTIFACTS/packet.json" --readback "$ACTUAL_READBACK"
```

경로·파일·페이지·revision은 실제 프로젝트와 `prepare`/`list` 출력에서 가져옵니다. `PAGE_ID`는 실행 시 열린 대상 페이지이며, 생성된 PRODUCTION 페이지 ID는 실제 읽기 결과에서 확인합니다. `PRODUCTION_ARTIFACTS`는 작업 준비가 반환한 `artifacts` 경로입니다. 독립 패키지가 필요하면 같은 입력을 `figma_draft.py prepare --out … --plugin-id …`에 전달할 수 있으나, 새 작업의 기본 등록은 고정 작업공간 하나입니다.

실행 패킷은 `figma-flow-native-selected-production-v1`, 반환 자료는 `figma-flow-native-selected-production-readback-v1`입니다. `verify-production`은 `sourceSelection`, 그래프·변경 요청 핀, 실제 화면·주석·컴포넌트·변수·이동과 복귀를 대조합니다. 탐색 검토용 `verify-native-review`나 탐색용 로컬 수신기로 본제작을 검증하지 않습니다. Codex가 작업을 준비·실행하고 readback을 검증합니다. 준비·생성·읽기·검증 완료와 새로운 선택·승인은 각각 다른 사실입니다.

<a id="contrast-evidence"></a>

### 이미지·그라디언트 위 글자의 대비 확인

`contrast-unknown`은 **대비를 판정할 수 없다는 경고**이며 낮은 대비를 측정했다는 뜻이 아닙니다. `design_quality.py`는 경로와 SHA-256이 고정된 원본 이미지, 지원하는 가로/세로 그라디언트와 기존 레이어의 합성을 사용해 글자 상자 아래 모든 배경 픽셀의 최소 대비를 보수적으로 계산합니다. 참조용 스크린샷을 원본 자산으로 대신하지 않습니다.

해시가 다르거나 지원하지 않는 변환·효과·그리기 방식, 측정 범위 제한 등으로 계산할 수 없으면 사유와 `min_ratio: null`을 남깁니다. 실제 Figma·웹의 렌더링과 확인한 한계도 함께 기록합니다. 경고를 없애기 위해 불투명 배경판을 기본으로 추가하지 않습니다. 원래 아트와 요청한 수정 범위를 유지하고, 변경이 필요하면 실제 측정과 정확한 변경 핀으로 연결합니다.

### 구조화된 `design.json` 가져오기

본제작은 **검토와 별도 작업**이며 같은 Figma Flow 작업 목록에서 엽니다. Codex가 선택 기록과 정확히 같은 제품 그래프, 디자인 원본을 읽습니다. 생성 에셋이 필요한 기획은 먼저 배치를 고정해 실제 생성 결과와 영수증을 연결합니다. 아래 예시에서 파일명은 해당 프로젝트의 실제 출력으로 바꿉니다.

```sh
"$PY" -B "$PLUGIN_ROOT/tools/design_bundle.py" --design production/design.json \
  --graph selected/graph.json --selection reviews/r1/selection.json \
  --id-from "$WORKSPACE/manifest.json" --out production/bundle
# 에셋이 필요한 프로젝트는 같은 명령에 --batch BATCH.json --asset-receipts RECEIPTS.json 추가
# 이 번들 안의 개별 manifest는 등록하지 않고 아래 작업 준비에 입력으로 사용합니다.
```

1. 생성된 `production/bundle/preview/resolved.json`의 실제 SHA-256을 확인하고 다음처럼 같은 작업공간에 본제작 작업을 준비합니다. `REVIEWED_SHA256`은 해당 파일을 검토한 실제 해시입니다.

```sh
"$PY" -B "$PLUGIN_ROOT/tools/figma_workspace.py" prepare \
  --workspace "$WORKSPACE" --key invite-production --title "팀 초대 본제작" \
  --project "팀 초대" --kind import -- \
  --input production/bundle/preview/resolved.json --reviewed-sha256 "$REVIEWED_SHA256" \
  --selection reviews/r1/selection.json --product-graph selected/graph.json
```

2. Codex runs the prepared `import` task with the exact current file, page and revision. The operation reuses an owned page when the same source was already imported. It does not replace authored edits. A distinct copy requires a reviewed task that pins that destination.

```sh
"$PY" -B "$PLUGIN_ROOT/tools/figma_control.py" run --workspace "$WORKSPACE" \
  --key invite-production --operation import --file-key "$FILE_KEY" --page-id "$PAGE_ID" \
  --expected-revision CURRENT_REVISION --timeout 120
"$PY" -B "$PLUGIN_ROOT/tools/figma_control.py" run --workspace "$WORKSPACE" \
  --key invite-production --operation read --file-key "$FILE_KEY" --page-id "$PAGE_ID" \
  --expected-revision CURRENT_REVISION --timeout 120
```

3. Codex checks the actual readback and reports the imported screens and components. Reused pages retain authored changes. Repeated component text can use instance properties and differ across screen instances.

![이전 버전의 가져오기 패널: 기존 페이지 열기와 별도 복사본 선택](images/panel-import.png)

위 이미지는 이전 interactive panel의 HTML 미리보기입니다. 현재 Figma viewer나 본제작의 실제 실행 결과를 보여 주지 않습니다.

![과거 캠페인의 실제 Figma 결과 예시: 별씨 정원의 데스크톱과 모바일 화면](images/finished-preview.jpg)

4. `prepare` 출력의 실제 `artifacts` 경로를 `IMPORT_ARTIFACTS`로 보관합니다. 현재 작업이 생성한 기대 계약과 같은 읽기 결과로 두 검사를 실행합니다. 예시 JSON은 프로젝트의 `production/production-readback.json`에 저장했다고 가정합니다.

```sh
"$PY" -B "$PLUGIN_ROOT/tools/figma_bridge.py" --inspect-readback production/production-readback.json \
  --input production/bundle/preview/resolved.json \
  --expected "$IMPORT_ARTIFACTS/expected-native-handoff.json" --require-match
"$PY" -B "$PLUGIN_ROOT/tools/native_handoff.py" --readback production/production-readback.json \
  --contract "$IMPORT_ARTIFACTS/expected-native-handoff.json" --out production/native-handoff
```

첫 검사는 종료 코드 0과 `matches_supplied_source: true`, 두 번째는 `report.json`의 `passed: true`를 확인합니다. `screen-spec.md`에서 실제 화면·조작·상태·토큰을 읽을 수 있습니다. 프로젝트 전체는 실제 앱·상태·테스트와 `bindings.json`을 연결한 뒤 `check_project.py --init --brief … --graph … --bindings … --out 새_검사_폴더`로 확인합니다. `summary.json`에서 신선도·네이티브 전달·디자인 검토를 각각 읽으세요. 게임 캠페인의 특정 생성 스킨·글자 길이 측정은 해당 프로젝트의 실제 지원 범위와 검증 자료를 별도로 확인합니다.

## 10. 그래프와 Figma 컴포넌트 동기화

전체 Figma 읽기 JSON을 역수입할 때도 현재 pairing의 그래프 마커를 대조합니다. 마커가 없거나 오래됐거나 두 형식이 충돌하면 그래프·웹 수정 전에 거절합니다. 해당 파일·페이지의 현재 값을 다시 읽고 정합 절차로 이어가며 JSON의 마커를 손으로 고치지 않습니다.

그래프 왕복은 지원되는 토큰·컴포넌트 속성과 선언된 네이티브/웹 연결 범위에 한정됩니다. 임의의 그림·전체 화면 레이아웃을 자동 양방향 재설계하지 않습니다. 로컬 변수/모드, 별칭, 컴포넌트 소비자와 실제 웹 값은 각각 현재 pairing 자료로 대조합니다. Figma 직접 편집은 역수입 후 그래프 정본을 갱신하고 웹을 다시 생성·측정해야 합니다.

컴포넌트의 디자인 값을 그래프 정본으로 관리하고 실제 Figma·웹과 왕복하려면 [Graph SSOT 명령 가이드](../examples/graph-ssot/README.md)를 사용합니다. 본제작의 사용자 선택과 실제 화면 검증은 계속 별도입니다.

1. 아래 [Graph SSOT 가이드](../examples/graph-ssot/README.md)의 `figma_workspace.py prepare --kind discover` 예제로 읽기 작업을 준비하고 `figma_control.py run --operation read`로 실행합니다. Codex는 반환된 `readback`의 페이지 범위와 실제 값을 검토합니다. 이 작업은 생성·이관·값 변경을 하지 않습니다.

![읽기 전용 Figma 값 읽기 패널](images/panel-discovery.png)

위 이미지는 생성된 읽기 전용 패키지의 HTML 미리보기입니다.

2. 실제 읽기 자료로 `prepare --kind sync --` 뒤에 `--adopt` 또는 기존 `--pairing` 옵션을 전달합니다. 요청한 변경 범위와 영향을 받는 main·instance를 Codex에서 검토합니다.
3. 사용자가 Codex 대화에서 적용을 승인한 뒤, Codex가 현재 revision으로 `figma_control.py run --operation apply`를 실행합니다. 이어서 `read`를 실행해 실제 값을 확인합니다.
4. 보존된 readback과 실패·복구 정보를 사용합니다. 이전 성공 자료를 현재 실행 성공으로 사용하지 않습니다. 충돌은 현재 값을 다시 읽고 새 계획으로 해결합니다. 불확실한 쓰기를 자동으로 다시 적용하지 않습니다.
5. 실제 웹 화면의 값을 읽고 `graph_sync.py pair`로 현재 네이티브·웹 결과를 대조합니다. Figma 완료 메시지만으로 웹 반영이나 디자인 승인을 판단하지 않습니다.

![이전 버전의 Figma graph sync panel](images/panel-graph-sync.png)

![이전 버전의 graph diff confirmation panel](images/panel-graph-diff.png)

위 이미지는 이전 interactive panel의 기록입니다. 현재 작업은 Codex 명령으로 준비·승인·실행하며, 현재 Figma viewer는 상태만 표시합니다.

작업이 갱신되지 않으면 Codex 설치 버전만 확인하지 말고, 같은 작업 키의 revision과 고정 등록 경로를 대조하고 [작업을 재생성한 뒤 플러그인을 다시 실행](#updates)했는지 확인하세요.

<a id="multi-screen-web-proof"></a>

### 화면을 전환하며 웹 값 확인하기

0.25.0부터 현재 화면에 존재하는 컴포넌트만 지정해 읽고, 여러 화면의 실제 측정 파일을 합칠 수 있습니다. 확인 화면으로 이동해 입력 양식이 사라지는 앱이나 뷰포트별 컴포넌트에 사용합니다. 각 화면의 실제 상태를 만든 뒤 해당 컴포넌트의 probe를 실행하세요.

```sh
python3 tools/graph_sync.py probe --graph PROJECT/graph.json \
  --component desktopSubmit --out NEW/submit-probe.js
python3 tools/graph_sync.py probe --graph PROJECT/graph.json \
  --component desktopReturn --out NEW/return-probe.js
# 승인된 브라우저로 각 probe를 해당 화면에서 실행하고 실제 결과를 JSON으로 보관합니다.
python3 tools/graph_sync.py combine-web --graph PROJECT/graph.json \
  --proof ACTUAL_SUBMIT.json --proof ACTUAL_RETURN.json --out NEW/web-proof.json
```

컴포넌트 ID는 실제 그래프의 선언과 일치해야 합니다. 모바일 등 다른 선언도 있으면 모두 측정해 `--proof`로 추가합니다. `combine-web`은 전체 선언의 실제 측정이 모였을 때만 성공하며 그래프 해시·선택자·속성값·관측 시각·웹 주소·뷰포트를 검사합니다. 충돌하는 중복 측정은 거절합니다. 원본 JSON과 해시를 보존하고 `pair`에서 다시 확인하므로 원본 파일을 이동하거나 수정하지 마세요. JSON 객체와 브라우저가 한 번 문자열로 감싼 JSON을 지원합니다. JavaScript 객체 출력은 지원하지 않습니다.

합친 파일을 기존 `pair --web-proof`에 전달합니다. `--component`가 없는 probe와 최종 pairing은 계속 전체 선언을 요구합니다. 이 절차는 누락된 값을 예상값으로 채우거나 네이티브 검사를 대신하지 않습니다.

소수 픽셀은 최신 probe로 다시 측정합니다. 지원 브라우저에서는 Typed OM의 실제 픽셀 숫자를 읽어 CSS 문자열의 반올림 손실을 피합니다. 너비·높이는 기존 실제 사용값 경로를 유지하며, 숫자 검증은 원본 값 또는 그 값의 정확한 float32 표현만 인정합니다. 측정 파일의 값을 예상값으로 고쳐 맞추지 않습니다.

선언한 로컬 HTML의 입력 근거는 연결한 CSS의 중첩·인라인 `@import`와 사진·글꼴 `url()`도 추적합니다. 파일 부재·생성·변경·삭제를 반영하고 명시한 프로젝트 root 밖이나 symlink는 따라가지 않습니다. `requirements-optional.txt`의 CSS 파서가 필요하며 결과 v1·v2는 v3로 다시 준비합니다. 전체 CSS cascade·동적 JavaScript·외부 자산 수집이나 임의 HTML 가져오기를 뜻하지 않습니다. [CSS 간접 자산 예제](../examples/regression-program/html/css-assets/README.md)로 확인할 수 있습니다.

네이티브 시안의 아이콘 버튼은 `control_styles`에서 선택적으로 `justifyContent: "space-between"`을 지정할 수 있습니다. 기본값은 `center`입니다. 앞뒤 아이콘·라벨 순서, 양쪽 패딩, 최소 간격과 실제 끝점 배치를 검사합니다. 아이콘 없는 버튼의 `space-between`은 지원하지 않으며 준비 단계에서 거절합니다. 서로 다른 CSS 배치의 시안은 같은 HTML 구조를 재사용할 수 있지만, 실제 모바일·데스크톱 미리보기의 배치 차이는 계속 입증해야 합니다. 색상이나 이름만 바꾼 안은 독립 방향이 아닙니다.

양 끝 정렬의 원본 컴포넌트는 실측 `maxWidth`로 고정합니다. Figma는 HUG 너비에서 최소 아이콘 간격을 유지하지 않기 때문입니다. 투명 버튼은 `fill: null`로 명시하면 채우기와 색 변수 연결 없이 생성되며 실제 읽기에서도 빈 채우기를 요구합니다. `fill` 누락은 투명 지정이 아닙니다. 투명 버튼의 글자는 원래 배경의 합성 픽셀로 대비를 계산하며, 대비를 확정할 수 없는 경우는 계속 경고로 남습니다. 그래프 동기화의 `backgroundColor`는 불투명 RGB만 지원하므로 투명 버튼에는 해당 속성을 선언하지 않습니다.

<a id="readable-specifications"></a>

## 화면을 가리지 않는 스펙 설명

화면·버튼의 목적·조건·동작·결과·필요한 제한은 기존 graph annotation에서 가져옵니다. 원본에 없는 조건이나 기능을 만들지 않습니다. graph가 관계 정본이고 별도 브리프·명세가 사실의 정본이면 해당 위치·버전을 함께 연결합니다. 요구사항 → 화면/조작 → 인수 조건 → 검사 연결이 누락되면 새 전달을 미검증으로 남깁니다.

새 `direct`/`compare` 작성 경로에서는 실제 화면·버튼에 짧은 사람용 네이티브 어노테이션을 붙이고 **전체 스펙 보기**로 해당 설명 보드 항목을 연결합니다. 화면 밖의 Design 설명 보드는 목적·사용 조건·동작·결과·예외와 복구·사용 순서·Figma와 웹의 지원 범위를 원본에 있는 항목만 구분해 보여 줍니다. 보드에서 화면·버튼으로 돌아가는 링크도 함께 검증합니다. graph의 `summary`는 짧은 어노테이션, `platform_scope`는 매체별 차이를 설명하며, `specification_locale`은 `ko`·`en`·`ja` 중 브리프의 언어를 지정합니다. 요약을 전체 본문에 반복하거나 서로 다른 동작에 같은 제한 문구를 복사하지 않습니다.

0.26.0에서는 Figma에서 실행하지 않는 웹 버튼에도 같은 graph 스펙을 연결할 수 있습니다. `product_buttons`의 `specification_id`로 해당 화면의 action을 지정하고 실제 버튼 ID는 유지합니다. 읽기 검사는 연결된 설명과 컴포넌트 인스턴스를 확인하며, 이런 정적 버튼에는 실제 반응이 없어야 합니다. 여러 URL에서 시작하는 앱은 `draft_prototype.entry_states`에 실제 진입 상태를 선언할 수 있습니다. 두 뷰포트의 진입점·도달·복귀를 검사하며 화면 이동을 새로 만들어 주지는 않습니다. [작성 계약](../skills/figma-flow/references/graph-contract.md#native-draft-entries-and-static-controls)

`[figma-flow:…]`, 의미 ID·해시·소유권과 원래 주석 슬롯은 private 메타데이터에 보존합니다. 사용자 주석은 그대로 둡니다. private plugin data는 비밀 저장소가 아닙니다. 기존 prefix 문서는 정확한 소유권·변경 전 자료를 확인한 뒤 같은 노드와 보드 항목을 갱신합니다. 추적 prefix를 지우기만 하거나 전체 주석을 덮어쓰지 않습니다. 사람이 편집한 소유 어노테이션이나 중복 연결은 덮어쓰지 않고 충돌로 남깁니다.

```sh
# 텍스트 작업: graph와 같은 의미를 화면 명세로 내보냅니다.
"$PY" -B "$PLUGIN_ROOT/tools/specifications.py" export --graph "$PROJECT/graph.json" --out "$PROJECT/spec-export"
# 아래 계획도 로컬 파일만 생성합니다. CACHED_GETTER는 새로 읽었다는 뜻이 아닙니다.
"$PY" -B "$PLUGIN_ROOT/tools/specifications.py" plan --graph "$PROJECT/graph.json" \
  --readback "$CACHED_GETTER" --target "$NOTE_ID=$NATIVE_SEMANTIC_KEY" --out "$PROJECT/spec-plan.json"
```

실제 적용이 허용된 경우에만 기존 `native-edit` 작업의 `--plan`으로 준비·실행합니다. 변경 전 주석·메타데이터·보드 본문·대상 링크가 다르면 충돌로 남깁니다. graph를 바꾸면 계획을 다시 만들어야 하며, 이후의 실제 getter를 `specifications.py verify --graph … --plan … --readback …`와 대조합니다. 동일 입력은 중복을 만들지 않고, 실패 복구 중 사용자 편집을 발견하면 덮어쓰지 않습니다. 파일명이나 그럴듯한 설명만으로 최신 성공을 인정하지 않습니다.

공개 [Figma Plugin API](https://developers.figma.com/docs/plugins/api/Annotation/)는 Markdown 어노테이션을 지원합니다. 전역 **보기 → 주석** 표시를 제어하는 지원 API는 확인되지 않아 자동 숨김은 제공하지 않습니다. 기술 본문은 메타데이터로 분리하되 짧은 사람용 어노테이션의 대상 연결은 유지하고, 긴 스펙은 화면 밖에 둡니다. 네이티브 어노테이션을 보는 Dev Mode에는 계정·요금제 제한이 있을 수 있으며, 일반 Design 설명 보드는 별도로 사용할 수 있습니다. 사용자 주석 표시 설정을 바꾸지 않으며, 표시 켜짐/꺼짐과 네이티브 링크 클릭의 실제 UI 확인은 getter 검사와 구분합니다. [요구사항과 인수 조건](../specs/readable-specifications/spec.md)

<a id="prepared-native-edit"></a>

### 준비된 JSON으로 Figma 값 편집하기

`native-edit`는 그래프 동기화와 구분되는 작업 종류입니다. operation은 `read`와 `apply`이며, 허용한 JSON 계획을 플러그인 안의 Figma API로 실행합니다. 임의 JavaScript를 전달하지 않고 준비된 계획으로 실행합니다. 계획 준비만으로 Figma를 변경하지 않습니다.

예시는 ID와 값을 실제 getter 자료로 바꿔 사용합니다.

```json
{
  "schema": "figma-flow-native-edit-plan-v1",
  "file_key": "FILE",
  "page_id": "12:1",
  "edits": [
    {"node_id": "12:3", "main_id": "12:2", "field": "fontSize", "before": 18, "after": 20}
  ]
}
```

현재 노드 편집은 로컬 메인 컴포넌트와 그 안의 명시된 텍스트를 대상으로 하며 `fontSize`, `fontFamily`, `paddingLeft`, `paddingRight`, `backgroundColor`, `color`, `borderRadius`를 지원합니다. 텍스트에는 `main_id`를 지정하고 한 트랜잭션에서 같은 텍스트의 글꼴 변경은 하나만 선언합니다. 노드 편집은 1–32개, 계획 JSON은 최대 128,000바이트입니다. `edits` 대신 `variableedit: {variable_id, mode_id, before, after}`로 해당 페이지에서 사용하는 로컬 변수의 한 모드 값을 준비할 수도 있습니다. 같은 변수의 연결된 소비자는 그 값을 함께 사용합니다.

```sh
"$PY" -B "$PLUGIN_ROOT/tools/figma_workspace.py" prepare --workspace "$WORKSPACE" \
  --key selected-font-edit --title "선택한 컴포넌트 글자 크기" --project "내 프로젝트" \
  --kind native-edit -- --plan "$PROJECT/native-edit.json"
"$PY" -B "$PLUGIN_ROOT/tools/figma_control.py" run --workspace "$WORKSPACE" \
  --key selected-font-edit --operation apply --file-key "$FILE_KEY" --page-id "$PAGE_ID" \
  --expected-revision "$REVISION" --timeout 120
```

정확한 파일·페이지·노드/변수·모드·현재 revision과 실제 `before` 값이 일치해야 적용합니다. 반환 자료의 `native_edit.plan_sha256`, `applied`, 실제 전후 값을 확인하고, 실패 시 복구 자료와 충돌을 보존합니다. 결과가 `uncertain`이면 쓰기를 자동 재시도하지 않고 현재 범위를 다시 읽어 복구합니다. `native-edit`는 Figma 값을 먼저 편집하므로 그래프 정본 반영은 아래 [직접 편집 역수입 절차](../examples/graph-ssot/README.md#designer-edits-to-graph)로 별도 수행합니다. 새 리비전 준비·재시작·수동 JSON 대체 경로는 다른 작업과 같습니다.

<a id="11-작업을-준비한-codex-채팅으로-연결"></a>
<a id="11-codex에서-대화-프로필-승인-결과-관리"></a>
<a id="11-manage-conversation-profile-approvals-and-results-in-codex"></a>
<a id="11-codexで-対話-プロフィール-承認-結果を管理"></a>

## 11. 대화, 프로필, 승인과 결과는 Codex에서 관리

요청과 방향 선택은 Codex 대화에서 합니다. Codex는 읽기 전용 Figma 문맥을 조회하고, 자동 인식한 프로필과 사용자가 허용한 작업 범위를 기록한 뒤 준비된 명령을 실행합니다. Figma 패널은 파일·페이지·선택·연결 상태·마지막 결과를 보여 주며 대화, 승인, 프로필 편집, 작업 실행 기능은 제공하지 않습니다.

### 어느 작업을 어디서 하나요?

| 사용자가 하려는 일 | 실제 사용 방법 |
|---|---|
| 레이어 찾기·확대, 치수·문구 확인 | Codex에 이름·노드 ID 또는 링크를 전달합니다. 현재 파일·페이지에 준비한 읽기 작업으로 노드를 선택하고 실제 선택·위치·크기를 읽습니다. 선택한 텍스트 본문은 요청한 경우에만 포함합니다. |
| 적용할 항목·새 복사본 선택, 결과 저장, 이력·의존성 확인 | Codex 대화에서 범위를 정합니다. 실제 적용은 열린 플러그인이 실행하고 Codex가 결과를 읽습니다. |
| 표시 언어 변경 | Figma Flow 패널 하단의 언어 메뉴에서 한국어, 일본어, 영어 또는 자동을 선택합니다. |
| 플러그인을 처음 등록하거나 닫힌 세션 연결 | 대상 Design 파일에서 등록된 개발 플러그인을 엽니다. 새 작업을 준비해 실행본이 바뀌면 같은 플러그인을 다시 엽니다. |
| 프로토타입을 직접 눌러 체감 동작 확인, 유료 Inspect 화면 관찰 | 실제 Figma Present 또는 Dev Mode에서 확인합니다. 전이 설정의 읽기 결과와 실제 재생 관찰은 따로 기록합니다. |

<a id="plugin-display-language"></a>

언어 설정은 파일별로 유지됩니다. 자동은 기기의 지원 언어를 따르고, 일치하는 언어가 없으면 영어를 사용합니다. 그래프 진단의 화면 문구와 Markdown도 패널 언어를 따릅니다.

| 확인한 다국어 범위 | 언어를 결정하는 방식 |
|---|---|
| 릴레이 오류·프로필 안내, 작업공간 오류 | 화면이 상태 코드를 읽어 현재 표시 언어의 안내를 표시합니다. 기술 진단은 연결 정보에서 확인할 수 있습니다. |
| 채팅 요청 미리보기 | 기본 요청 문구와 이메일 생략 표시는 미리보기를 만든 언어를 사용합니다. 전송 문구는 검토한 미리보기와 같습니다. |
| 가져오기·동기화·읽기 | 화면 안내와 치수 레이블은 패널에서 선택한 언어를 사용합니다. |
| 방향 검토·사양 보드 | 새로 생성되는 페이지, 안내, 검토 HTML과 보드는 원본 사양에 지정된 언어를 사용합니다. |
| 그래프 진단 | 미리보기와 Markdown의 상태·단계·범위는 패널 언어를 따릅니다. JSON은 도구가 읽는 증거로 제공됩니다. |

예를 들어 **“예약 버튼을 찾아 크기를 알려줘. 선택한 레이어 표는 일본어로 보여줘”**라고 요청할 수 있습니다. Figma에서 연결 정보를 펼치면 현재 선택을 레이어 이름·유형·ID로 볼 수 있습니다. 아래는 Codex가 대신 실행하는 예시입니다. `KEY`와 `REV`는 해당 파일·페이지에 준비한 `discover` 작업에서 가져옵니다.

```sh
ctl() { "$PY" -B "$PLUGIN_ROOT/tools/figma_control.py" run --workspace "$WORKSPACE" --key "$KEY" --expected-revision "$REV" --file-key "$FILE" --page-id "$PAGE" "$@"; }
ctl --operation select-node --node-id "$NODE"
ctl --operation selection-info
ctl --operation viewer-language --language ja
ctl --operation viewer-history
"$PY" -B "$PLUGIN_ROOT/tools/figma_workspace.py" activity --workspace "$WORKSPACE" --file-key "$FILE" --page-id "$PAGE"
```

`selection-info --include-text`는 선택한 텍스트 일부를 개인 읽기 결과 파일에 포함합니다. `viewer-history`는 지금 연결된 기기의 파일별 과거 이벤트를 반환합니다. 서버가 기록한 작업 단계와 검증 결과는 별도로 조회합니다. [패널 기능 대조표](../specs/codex-relay/parity-inventory.json)

#### 작업별 Codex 실행 옵션

| 요청 | 준비된 작업 | Codex가 전달하는 옵션과 확인할 결과 |
|---|---|---|
| 현재 페이지의 속성 요약 | `discover` 또는 해당 요약을 지원하는 `import` | `--operation native-summary`. 반환된 `coverage`로 포함된 노드와 속성을 확인합니다. |
| 가져온 페이지 재사용 또는 별도 복사 | `import` | 기본 `--operation import`는 기존 페이지를 재사용할 수 있습니다. 별도 복사를 요청하면 `--fresh`를 추가하고 새로 생성된 페이지 ID와 원본 해시를 확인합니다. |
| 그래프 변경 일부 적용 | 부분 선택이 포함된 `sync` | 로컬 보고서의 `changes`에서 해시, 행 식별자와 그룹을 먼저 보여 줍니다. 승인된 작업에 `--operation apply --plan-sha256 HASH --selected-id ROW`를 쓰고 추가 행마다 `--selected-id`를 반복합니다. |
| 프로토타입 시작 프레임 보기 | 캐러셀·탭·FAQ 읽기 결과가 있는 `native-edit` | `--operation carousel-select`에 읽기 이력의 `--execution-id`와 `--state-id`를 전달합니다. `carousel-present`는 검증된 Figma 재생 링크를 열도록 요청하고 URL을 돌려줍니다. |
| 앱 동기화 결과 미리보기 | 페어링된 `import` | `--operation sync` 후 호스트가 확인한 `preview_url`을 Codex에서 엽니다. 미리보기를 생성하지 못하면 동기화 영수증과 오류를 따로 알려 줍니다. |
| 에셋, 작업 의존성, 진단 기록 조회 | 해당 파일·페이지의 작업 | `workspace_report.py --workspace DIR --file-key FILE --page-id PAGE --task-key KEY`로 조회합니다. 기기 이력까지 대조하려면 `viewer-history` 결과 파일을 `--history-export`로 지정합니다. 공유용 진단 파일은 `--format audit-json` 또는 `--format audit-markdown`으로 출력합니다. |

Codex에서 현재 열린 Figma 탭들과 각 탭의 문맥·프로필을 확인합니다. 여러 파일 탭에서 동시에 Figma Flow를 열어 둔 경우 `sessions`로 전체 목록을 보고, `--file-key`(또는 `--session-id`)로 대상 탭을 정확히 지정해 동시에 `run`·`profile`·`status`를 실행할 수 있습니다. 파일마다 작업 슬롯과 `uncertain` 쓰기 잠금이 독립적으로 관리되므로 파일 A에서 작업 중이거나 불확실 상태가 남아도 파일 B의 작업은 차단되지 않습니다. (단, 같은 파일 키 안에서는 직렬 실행됩니다.)

```sh
# 열린 모든 Figma 탭 세션 및 진행 중인 파일별 작업 확인
"$PY" -B "$PLUGIN_ROOT/tools/figma_control.py" sessions --workspace "$WORKSPACE"

# 특정 파일 탭의 문맥·프로필·작업 상태 지정 조회 (--file-key 생략 시 가장 최근 폴링한 탭)
"$PY" -B "$PLUGIN_ROOT/tools/figma_control.py" context --workspace "$WORKSPACE" --file-key "$FILE_KEY"
"$PY" -B "$PLUGIN_ROOT/tools/figma_control.py" profile get --workspace "$WORKSPACE" --file-key "$FILE_KEY"
"$PY" -B "$PLUGIN_ROOT/tools/figma_control.py" status --workspace "$WORKSPACE" --file-key "$FILE_KEY"
```

`sessions`와 `context`로 열린 파일과 페이지, 현재 선택, 계정 및 실행 세대를 확인합니다. 처음 연 파일에서도 플랜·좌석을 입력하지 않습니다. 플러그인이 확인할 수 없는 값은 `unknown`으로 남깁니다. 기존 읽기 전용 설정을 유지하며, 계정이나 파일이 바뀌면 문맥을 다시 확인합니다. `inspect-profile`은 읽기 전용 진단입니다. 저장소를 읽지 못하거나 실행본이 오래된 경우에는 상태를 복구하고 같은 플러그인을 다시 엽니다.

Codex는 승인된 요청을 고정된 작업 키와 현재 revision으로 준비하고 실행합니다. 예를 들어 `design-grid` 레시피를 현재 파일·페이지에 적용합니다.

```sh
"$PY" -B "$PLUGIN_ROOT/tools/figma_workspace.py" prepare --workspace "$WORKSPACE" \
  --key design-grid --title 'Grid' --kind native-edit -- \
  --recipe design-grid --file-key "$FILE_KEY" --page-id "$PAGE_ID"
"$PY" -B "$PLUGIN_ROOT/tools/figma_workspace.py" list --workspace "$WORKSPACE"
"$PY" -B "$PLUGIN_ROOT/tools/figma_control.py" run --workspace "$WORKSPACE" \
  --key design-grid --operation apply --file-key "$FILE_KEY" --page-id "$PAGE_ID" \
  --expected-revision CURRENT_REVISION --timeout 120
```

Codex는 실행 결과의 실제 `readback`을 확인하고 성공·실패·불확실한 결과를 대화에 보고합니다. 쓰기 결과가 불확실하면 같은 적용을 재시도하지 않습니다. 현재 Figma 값을 다시 읽은 뒤 복구 여부를 판단합니다. 이 절의 채팅 thread 연결·메시지 복사·대기열 전송은 이전 UI에 관한 역사적 설명이며 현재 작업 경로가 아닙니다.

디자인 비평의 출처와 각색 범위는 [Unslop attribution](../README.md#라이선스와-참고)을 참고하세요.

## 막힌 위치 찾기

| 보이는 현상 | 확인할 위치와 다음 행동 |
|---|---|
| Codex에서 플러그인이 보이지 않음 | `codex plugin list --marketplace figma-flow-local --json`에서 설치·버전·활성 여부를 확인하고 새 Codex 채팅을 엽니다. 설치 경로는 `plugin add --json`이 반환한 `installedPath`를 사용합니다. |
| Figma에서 manifest 오류, 다른 파일 문맥 표시 | 고정 `WORKSPACE/manifest.json`의 등록 경로·ID를 확인합니다. Codex에서 `context`와 `figma_workspace.py list`를 다시 실행합니다. 패널은 작업을 선택하지 않습니다. |
| 품질 검사에서 패키지 생성 중단 | `design-quality.json`의 오류가 지목한 레이어·버튼·폰트를 고친 다음 원본과 검토 패킷을 다시 생성합니다. |
| 임베드 에셋 용량 경고 | base64 합계가 4 MB를 넘었다는 뜻입니다. 생성된 ZIP은 사용할 수 있습니다. 줄일 경우 원본이 달라지므로 다시 패키징·검증합니다. |
| 패널이 오프라인·세대 불일치이거나 중복 플러그인이 열림 | 패널 상단 진단 문구(제어 설정 미반영 / 인증 거절 / 요청 거절 / 포트 서버 미연결 / 중계 중 문맥 변경 / 작업공간 갱신 후 재실행 필요 / 파일 키 없음)와 **연결 정보**의 `플러그인 ID · 제어 포트 · 세대`를 확인합니다. ID 발급용 임시 템플릿을 열었으면 닫고, Codex `setup-status`가 가리키는 고정 `WORKSPACE/manifest.json` 하나만 등록해 실행했는지 확인합니다. |
| 여러 Figma 탭에서 다른 파일이 선택되거나 동시 실행할 때 | `figma_control.py sessions --workspace "$WORKSPACE"`로 열린 탭 목록과 `context_fingerprint`를 확인하고, `context`·`profile`·`status`·`run`에 대상 파일의 `--file-key`(또는 `--session-id`)를 지정합니다. 서로 다른 파일 탭은 동시에 실행되며 같은 파일 탭 안에서는 순서대로 실행됩니다. |
| 열기 대신 다른 파일로 표시됨 | 홈에 표시된 지정 Design 파일에서 같은 Figma Flow를 다시 엽니다. 파일 범위를 임의로 바꾸지 않습니다. |
| 대화 미연결 또는 전송 비활성 | 실제 원래 thread ID와 선택적 relay 연결을 확인합니다. thread가 없는 오프라인 작업은 그대로 사용할 수 있고, 자동 추정하지 않습니다. |
| 업데이트했는데 예전 작업이 보임 | 새 설치본으로 같은 작업 키를 갱신하고 `list`의 revision·고정 등록 경로를 확인합니다. 열린 플러그인 창을 닫고 다시 실행합니다. |
| 페이지 부족, 끊긴 연결 | 편집 가능한 여유 페이지와 연결 상태를 확인한 다음 대상에 맞게 다시 실행합니다. 기존 페이지·파일을 삭제할 필요는 없습니다. |
| 검사 결과가 stale 또는 blocked | `freshness_unverified`의 노드·사유·누락 파일과 개별 검사 영수증을 확인합니다. 실제 원본·근거를 보완하고 새 출력 폴더에서 다시 검사합니다. |

<a id="browser-access"></a>

<a id="alignment-audit"></a>

### Codex에서 화면 정렬 검사하기

**“예약 화면에서 헤더와 행의 시작점이 맞는지 보여줘”**라고 요청하세요. Codex는 같은 줄에 있어야 하는 요소, 화면의 상태와 폭을 먼저 확인합니다. 왼쪽·오른쪽이나 위·아래, 중심 중 어느 기준을 사용할지 정하고 공통 컨테이너의 의도한 여백도 반영합니다.

| 확인할 화면 | Codex가 사용하는 데이터 | 받을 수 있는 결과 |
|---|---|---|
| Figma Flow 뷰어 | 실제 배포용 빌드에 같은 두 레이어를 전달하는 로컬 예제 | 폭별 원본, 기준선 이미지, 허용 오차를 벗어난 대상 |
| 로컬 웹 디자인 | 현재 페이지의 렌더된 CSS 박스 | 규칙별 기준·대상, 픽셀 거리와 편차, 가로 넘침 여부 |
| 열린 Figma Design 파일 | 현재 파일·페이지에 고정한 작업으로 읽은 노드의 절대 바운딩 박스 | 노드별 좌표와 편차, 측정되지 않은 대상, 읽기 영수증 해시 |

등록 뷰어는 아래 명령으로 재현됩니다. 출력 경로는 새 디렉터리여야 합니다. 임시 브라우저와 예제 서버는 명령 종료 시 닫힙니다.

```sh
python3 -B tools/relay_alignment.py --out .figma-flow/alignment-viewer
```

일반 화면의 규칙에서는 `anchor`로 기준 요소 하나를 고르고 `targets`로 비교할 요소를 지정합니다. CSS 선택자가 여러 행을 가리키면 보이는 각 행을 측정합니다. 비동기 화면은 `readySelector`로 해당 상태가 준비됐는지 확인합니다. 저장소의 [검토 워크스페이스 예제](../specs/alignment-audit/owned-workspace.rules.json)를 다른 로컬 화면에도 맞춰 쓸 수 있습니다.

```sh
node tools/alignment_audit.mjs --url http://127.0.0.1:8893/ \
  --rules specs/alignment-audit/owned-workspace.rules.json \
  --widths 390,1280 --height 840 --out .figma-flow/alignment-web
```

`delta`는 대상 좌표에서 기준 좌표를 뺀 값입니다. 의도한 간격이 8px라면 `expectedOffset`을 8로 지정합니다. 실측 10px의 편차(`deviation`)는 +2px입니다. 허용 오차는 `tolerance`로 정합니다. 정렬 검사의 종료 코드는 통과 0, 측정된 편차 1, 미확인 또는 실행 오류 2입니다. 1이나 2일 때는 해당 보고서와 오류를 먼저 확인합니다.

글자나 SVG의 잉크 경계를 확인하려면 규칙 JSON 최상단에 `"measurement": "paint"`를 지정합니다. 예를 들어 **“현재 화면에서 같은 CSS 상자를 쓰는 두 레이블의 실제 잉크 끝선을 비교해 줘”**라고 요청할 수 있습니다. `paint` 모드는 웹 브라우저에서 지원하는 간단한 텍스트와 SVG만 측정합니다. 각 기준과 대상은 보이는 화면, 해당 요소를 숨긴 화면, 요소를 복원한 화면으로 캡처합니다. 대상 주변의 작은 화면 영역에서 숨기기 전후 픽셀 차이를 계산하고 복원 전후가 일치하는지 확인합니다. 배경·테두리가 있는 HTML, 비어 있거나 잘린 요소, 동적 요소, 화면 밖 요소와 지원하지 않는 노드는 미확인으로 남깁니다.

보고서의 `rect`와 `boxRect`는 CSS 상자이고 `paintedRect`는 픽셀에서 관찰한 경계입니다. `delta`, `expectedOffset`, `deviation`, `tolerance`는 `paintedRect` 기준으로 판정합니다. 기본 모드의 보고서와 규칙 해시는 그대로 유지됩니다. 픽셀 변화는 측정 결과입니다. 눈에 보이는 균형이나 광학적 중심은 판단하지 않으며 `perceivedBalance`는 `not-assessed`로 기록합니다. 대상별 전·숨김·복원 PNG 경로도 보고서에 남습니다.

Figma에서 ID를 아는 두 레이어는 선택을 바꾸지 않고 비교합니다. Codex가 현재 파일·페이지와 일치하는 `discover` 작업을 확인한 뒤 읽습니다.

```sh
python3 -B tools/figma_control.py run --workspace "$WORKSPACE" --key "$KEY" \
  --expected-revision "$REV" --file-key "$FILE" --page-id "$PAGE" \
  --operation selection-info --geometry-node-id "$ANCHOR" --geometry-node-id "$TARGET"
python3 -B tools/figma_alignment.py check --receipt "$READBACK" --file-key "$FILE" \
  --page-id "$PAGE" --anchor-id "$ANCHOR" --target-id "$TARGET" \
  --axis x --anchor-edge start --target-edge start --tolerance 0.5
```

`READBACK`은 첫 명령이 돌려준 `readback` 파일 경로입니다. 기준 노드와 대상 노드를 합한 개수가 읽기 한도 안에 있어야 합니다. Figma 간격 검사에는 `--expected-offset`을 사용합니다. 회전한 레이어의 절대 바운딩 박스, 드롭섀도, 글자 윤곽의 시각적 차이는 결과 이미지를 함께 봅니다.

수정을 요청하면 Codex는 값을 소유하는 CSS 컨테이너나 graph를 고친 뒤 같은 규칙으로 다시 측정합니다. 전후 보고서는 브라우저, 규칙, 화면 주소와 폭이 같을 때 하나의 HTML로 묶을 수 있습니다. 뷰어 예제 서버의 임시 포트처럼 출처가 달라졌다면 같은 화면임을 확인한 뒤 `--same-screen`을 지정합니다. [기능과 인수 기준](../specs/alignment-audit/spec.md)

```sh
python3 -B tools/alignment_compare.py --before BEFORE/report.json --after AFTER/report.json \
  --same-screen --out alignment-review.html
```

<a id="live-change-sync"></a>

### 현재 Design 변경을 그래프에 동기화하기

**“현재 열린 Figma Design 페이지 변경을 감시해. 상세 읽기와 그래프 미리보기를 알려 주고 적용은 하지 마.”**라고 요청하면 Codex가 감시 범위와 서명된 task revision을 확인합니다. 변경 수행자는 Figma 이벤트에 포함되지 않으므로 사람의 편집으로 추측하지 않습니다. 이 작업은 현재 페이지의 플러그인 listener, 같은 비공개 workspace의 control server와 watcher process를 필요로 합니다.

먼저 같은 workspace에서 control server를 유지합니다. 대상 파일·페이지에서 등록된 Figma Flow 플러그인을 엽니다.

```sh
python3 -B tools/figma_control.py serve --workspace "$WORKSPACE"
```

두 번째 터미널에서 고정된 `discover` 작업으로 노드 세부 읽기를 준비합니다. 전체 graph preview에는 고정된 `discover` 또는 `sync` 읽기 작업과 현재 graph, pairing, 생성한 web module 경로를 연결합니다.

```sh
python3 -B tools/figma_follow.py \
  --workspace "$WORKSPACE" --file-key "$FILE_KEY" --page-id "$PAGE_ID" \
  --state-dir "$FOLLOW_STATE" \
  --inspect-task "$DISCOVER_KEY" --inspect-revision "$DISCOVER_REV" \
  --read-task "$SYNC_KEY" --revision "$SYNC_REV" \
  --graph "$GRAPH" --pairing "$PAIRING" --web-module "$WEB_MODULE"
```

이 명령은 이벤트 receipt와 현재 값을 다시 읽은 graph preview를 private state directory에 저장합니다. `--state-dir`에는 subscription마다 새 private 경로를 사용합니다. 같은 설정으로 재시작할 때 같은 경로를 다시 써야 cursor를 이어받습니다. 명령은 `watching`, `offline`, `listener-unavailable` 상태를 출력합니다.

`latest.json`은 자동 세부 읽기를 수행한 최근 최대 256개 노드 값을 보여줍니다. node ID 하나만 보려면 `python3 -B tools/figma_follow.py latest --state-dir "$FOLLOW_STATE" --node-id "$NODE_ID"`를 실행합니다. 값이 없으면 미관측 상태이므로 새 `discover` 읽기가 필요합니다. 수신 공백이나 cursor epoch 변경은 기존 cache를 비웁니다. gap 뒤에는 새 세부 읽기 결과만 cache를 다시 채울 수 있습니다.

`--inspect-task`는 변경된 노드에서 허용된 필드를 다시 읽습니다. 한 번에 읽을 수 있는 노드를 초과하면 결과의 `observed_limit`과 `omitted_node_count`에서 한도와 생략된 개수를 확인합니다. 텍스트는 기본 제외입니다. 텍스트 내용을 private readback에 포함해도 된다고 별도로 요청한 경우에만 `--include-text`를 추가합니다. `--read-task`는 전체 현재 상태를 graph pairing과 비교합니다. 그 readback은 편집 직전의 값이나 변경 수행자를 입증하지 않으며 이벤트 이후의 추가 편집을 포함할 수 있습니다.

로컬 graph와 web module 적용을 따로 요청받으면 감시 명령에 `--apply-clean`을 추가합니다. 현재 변경 묶음과 새 Figma 읽기가 같은 세션·커서에 묶이고, 읽은 뒤 저널도 일치해야 합니다. 이벤트 증거, graph와 web의 기준값도 확인합니다. 재연결로 수신 공백이 생기거나 미지원 변경·바인딩 수정이 포함되면 `review-required`를 확인하고 현재 값을 다시 읽습니다. 이전 플러그인은 읽기·미리보기에 사용할 수 있습니다. 반영 대상은 로컬 graph와 web module입니다. pairing을 갱신하려면 별도로 재검토합니다.

현재 Codex thread에 알림을 보내기로 사용자가 요청하면 같은 thread에서 감시 명령에 `--notify-current-chat`을 추가합니다. `--resume-chat`은 명시적으로 요청된 경우에만 함께 추가합니다. 이 경로는 count와 제한된 속성 이름, private receipt 경로만 queue합니다. `queued`는 local queue가 접수했다는 뜻이고 모델이 메시지를 읽거나 처리했다는 뜻은 아닙니다. webhook과 Figma 계정 작업을 사용하지 않습니다.

현재 구현은 플러그인에서 약 80ms 뒤 event batch를 flush하고 watcher에서 약 350ms 편집 묶음을 기다립니다. 한 private run에서 opacity를 100%에서 92%로, 이어서 100%로 되돌린 변경을 각각 약 0.56초에 기록했습니다. 자동 세부 읽기는 복원된 값을 `1.0`으로 확인했습니다. 별도 검증에서 임시 idle Codex thread는 `--resume-chat` 뒤 재개되어 완료됐고, busy current thread는 현재 작업을 중단하지 않고 알림을 queue했습니다. 이 관찰은 subsecond 전달 SLA가 아닙니다. `queued`는 모델 소비 확인이 아닙니다. 사용자 플러그인, Desktop, OS 절전과 local Codex daemon의 지속 동작을 보장하지 않습니다.

`$FOLLOW_STATE`는 감시 시작 때 지정한 같은 경로여야 합니다. 상태를 확인하고 종료를 요청합니다. `stop-requested`가 나오면 watcher가 종료한 뒤 `stopped`를 확인합니다.

```sh
python3 -B tools/figma_follow.py status --state-dir "$FOLLOW_STATE"
python3 -B tools/figma_follow.py stop --state-dir "$FOLLOW_STATE"
python3 -B tools/figma_follow.py status --state-dir "$FOLLOW_STATE"
```

이벤트 receipt, native detail, 전체 readback, graph preview와 `latest.json`은 서로 다른 근거입니다. gap 또는 listener outage가 있으면 최신 읽기와 검토를 거칩니다. [기능 요구사항과 한계](../specs/live-change-sync/spec.md)

## Figma Flow 브라우저 접근

Figma Flow가 사용하는 격리 브라우저의 기본 설정은 `localhost`와 `127.0.0.1`, 외부 페이지를 모두 허용합니다. 처음 설정할 때 한 번 동의를 받고, 그 뒤에는 URL별 승인 요청 없이 자료 확인·로컬 미리보기 검증을 진행합니다. 다른 브라우저나 전역 Stagehand 설정을 바꾸는 정책은 아닙니다. 현재 작업 프로젝트 루트에서 전용 설정을 생성합니다.

```sh
"$PY" -B "$PLUGIN_ROOT/tools/browser_access.py" --config .figma-flow/playwright-mcp.json --auto-allow
```

생성한 설정을 전용 `figma_flow_browser` MCP에 연결하고 실제 적용을 확인합니다. 생성만으로 브라우저 연결 성공을 주장하지 않습니다. [도구별 등록과 적용 확인](../skills/figma-flow/references/browser-access.md)을 따릅니다.

<a id="setup-prompt"></a>

## 설치를 Codex에 맡기는 짧은 프롬프트

빈 폴더 또는 기존 클론의 새 Codex 채팅에서 복사해 사용합니다. 첫 설치 전에는 스킬이 아직 없으므로 일반 요청으로 시작합니다.

```text
원본 저장소(내가 다른 마켓플레이스를 지정하면 그곳)의 최신 안정 릴리스를 설치해 줘. 실제 Figma 연결 테스트까지 진행해 줘.
출처는 Git 원격과 등록된 Codex 마켓플레이스로 확인하고 docs/guide.md를 따라.
기존 작업·설치·작업공간 ID를 보존하고, 실제 installedPath와 버전을 확인한 뒤 설치된 figma-plugin-setup 스킬로 이어가.
CLI·파일 작업은 네가 하고 Figma Flow 최초 등록과 실행은 내가 할게. 실행 세션마다 한 번 연 뒤 localhost 제어로 진행해.
회사 npm이 필요할 때만 정확한 HTTPS URL과 전체 미러/스코프를 확인하고 인증값은 요청하지 마.
실제 readback으로 검증하고 미관찰 항목은 미확인으로 남겨. 구체적인 요청은 한 안으로 진행하고, 비교를 요청한 경우 후보를 보여 준 뒤 내 실제 선택을 기다려.
```

설치 후 스킬이 보이지 않으면 새 채팅에서 `$figma-plugin-setup`과 실제 설치 경로·버전·프로젝트·Python·workspace·완료 단계를 전달합니다. 개발자는 별도로 허용된 Computer Use로 테스트할 수 있으며 소비자의 필수 설치 요소는 아닙니다.

<a id="environment"></a>

## Node·Python·회사 npm 환경

Node는 저장소 `.nvmrc`의 정확한 버전을 사용합니다. macOS/Linux의 nvm에서는 `nvm install` → `nvm use` → `node --version`으로 확인합니다. Windows의 설치 프로그램이나 nvm-windows에는 `.nvmrc` 값을 직접 지정합니다. Python 가상환경과 의존성은 위 첫 예제 절차를 사용합니다. 저장소 루트에는 `package.json`이 없으므로 루트에서 `npm install`·`npm ci`를 실행하지 않습니다. 패널 의존성은 `npm --prefix panel-ui ci --ignore-scripts`로 설치합니다. 패널 개발은 [전용 개발 안내](../panel-ui/README.md)를 따릅니다.

회사 레지스트리가 필요 없으면 기존 설정을 유지합니다. 필요하면 관리자가 제공한 **전체 HTTPS URL(서비스 경로 포함)**과 전체 패키지 미러인지 특정 `@scope`인지 확인합니다. 도메인에서 경로를 추측하지 않습니다. URL에 사용자 정보·쿼리·프래그먼트·공백·제어 문자를 넣지 않습니다. npm은 `--prefix`로 지정한 폴더의 `.npmrc`를 읽으므로 설정은 저장소 루트가 아니라 `panel-ui/.npmrc`에 둡니다. 이 파일이 이미 있으면 비공개 위치에 백업하고 다른 키·주석을 보존한 뒤 필요한 키만 설정합니다.

```sh
# 전체 미러일 때만. 문서 사이트도 빌드하면 docs/site에도 같은 설정을 합니다.
npm --prefix panel-ui config set --location=project registry "$REGISTRY_URL"
# 특정 스코프일 때만. 전체 미러 설정과 임의로 함께 실행하지 않습니다.
npm --prefix panel-ui config set --location=project "$REGISTRY_SCOPE:registry" "$REGISTRY_URL"
npm --prefix panel-ui config get registry
npm ping --registry="$REGISTRY_URL"
```

인증은 `npm login --registry="$REGISTRY_URL"`로 사용자 설정이나 회사 승인 자격 증명 도구에 저장합니다. 스코프가 있으면 `--scope="$REGISTRY_SCOPE"`를 추가합니다. 토큰·비밀번호를 프롬프트·명령 인자·프로젝트 `.npmrc`·Git에 넣지 않습니다. 회사 CA는 승인된 파일을 `npm config set cafile "/absolute/path/company-ca.pem" --location=user`로 설정하며 TLS 검증을 끄지 않습니다. 사용자 `.npmrc` 전체를 로그에 출력하지 않습니다.

`panel-ui/package-lock.json`과 `docs/site/package-lock.json`은 저장소에 커밋합니다. `npm ci`는 여기에 적힌 버전과 해시를 그대로 설치하고 파일을 고치지 않습니다. 적힌 주소는 모두 `https://registry.npmjs.org`입니다. 전체 미러를 설정하면 npm이 내려받을 때 이 주소를 미러 주소로 바꾸므로(`replace-registry-host` 기본값) 잠금 파일을 고칠 필요가 없습니다. 스코프 설정은 잠금 파일에 적힌 공개 패키지의 주소를 바꾸지 않습니다.

패키지를 더하거나 올릴 때는 `package.json`을 고친 뒤 다음 명령으로 잠금 파일을 갱신하고 둘을 함께 커밋합니다. `--registry`를 붙여 회사 주소가 파일에 남지 않게 합니다. 다른 주소가 들어가면 `tests/test_delivery_review.py`가 실패합니다. pnpm·Yarn·Bun 잠금 파일은 `.gitignore`가 제외합니다. [npm 설정·인증 범위](https://docs.npmjs.com/files/npmrc/)

```sh
npm --prefix panel-ui install --package-lock-only --ignore-scripts --registry=https://registry.npmjs.org
```

<a id="automatic-startup"></a>

## 제품 작업을 시작할 때 필수 검사

로컬·웹·텍스트 전용 결과를 포함한 모든 Figma Flow 제품 작업은 시작 전에 설치 파일과 실제 Figma 실행을 확인합니다. 설치한 곳에 따른 차이는 아래 표와 [원본과 릴리스 검증](../CONSTITUTION.md#canonical-release-lineage)에 있습니다. 아래 명령은 현재 요청에서 등록 작업공간의 Figma 연결과 실행 정보 조회가 허용된 경우에만 실행합니다. `PLUGIN_ROOT`는 호스트가 반환한 실제 설치 경로입니다.

```sh
"$PY" -B "$PLUGIN_ROOT/tools/plugin_startup.py" require --figma-access allowed --workspace "$WORKSPACE"
```

종료 코드 0일 때만 실제 설치 경로에서 요청된 준비·분석·생성·실행을 시작합니다. 설치 파일이 온전하고, 켜진 설치본이 하나이며, 현재 Figma 플러그인이 버전·구현·generation을 증명하는 최신 인증 응답을 보내야 합니다. 선택 레이어나 디자인 값의 확인은 해당 작업의 실제 읽기로 검증합니다. 설치 파일·메뉴·서비스 상태만 확인했거나 Figma 연결·조회가 금지되었으면 작업은 차단됩니다.

| 설치한 곳 | 버전과 릴리스 확인 |
|---|---|
| 원본 `https://github.com/jonsoku-dev/figma-flow.git` | 최신 공개 안정 릴리스와 설치 파일이 같아야 합니다. `require`와 `ensure`는 안전할 때 새 릴리스로 갱신하고 새 채팅을 요청합니다. |
| 원본을 `--ref 태그`로 직접 고정 | 고정한 버전에 머물고, 새 릴리스가 있으면 `ready-unverified-source`와 `latest_tag`로 알립니다. 따라가려면 마켓플레이스를 `--ref` 없이 다시 등록합니다. |
| 포크, 사설 저장소, 다른 마켓플레이스(원본의 예전 릴리스를 고정한 항목 포함) | 버전·태그·이름이 달라도 `ready-unverified-source`로 알리고 진행합니다. 자동으로 갱신하지 않습니다. 설치 파일이 그 배포처의 사본이나 고정한 커밋과 다르면 차단하고 재설치를 안내합니다. |
| ZIP 사본, `git`이 없는 환경, 사설망, 오프라인 | 출처를 확인할 수 없으므로 `ready-unverified-source`로 알리고 진행합니다. 설치 파일이 등록한 폴더나 Codex가 받아 둔 사본과 다르면 차단합니다. 설치한 뒤 그 폴더를 고친 경우는 막지 않습니다. |
| Codex가 아닌 호스트(Claude Code, Antigravity 등) | `codex` 명령 없이 검사하고 `ready-unverified-source`로 알립니다. 갱신은 설치한 호스트에서 합니다. Claude Code 설치본은 마켓플레이스 사본과 다르면 차단합니다. |

`ready-unverified-source`의 종료 코드는 0이고, 이유는 `codex.reason`에, 알려진 최신 태그는 결과의 `latest_tag`에 표시됩니다. 최신 릴리스와의 일치를 꼭 요구하려면 `--strict-source`를 붙입니다. 이때는 확인할 수 없거나 맞지 않는 출처를 차단하고 원본 계보까지 확인합니다. 배포처가 [키 없는 스냅샷](release-lineage.md#keyless-snapshot) 표식을 넣은 설치본에는 표식 검증이 항상 적용됩니다. [원본 전용 규칙의 범위](../GOVERNANCE.md)

차단된 경우 종료 코드와 결과의 원인·다음 조치를 확인하고 허용된 진단·업데이트·복구만 진행합니다. 설치를 바꾸지 않는 진단은 `check`, 안전한 원본과 작업공간이 확인된 갱신은 `ensure`, 실제 실행본 진단은 `native`를 사용합니다. 접근 금지·미확인 상태에서는 Figma 작업공간 파일·서버·연결·읽기·갱신에 접근하지 않습니다. 내장 문서와 설치 복구 도움말은 사용할 수 있습니다. 복구 후 `require`를 다시 실행합니다.

`diagnostic`에는 실패 단계(`stage`), 오류 종류(`kind`), 다음 조치(`action`)가 표시됩니다. 시작에 필요한 파일이 빠졌으면 `package-file-missing`과 함께 파일 경로와 재설치 명령만 표시합니다. `update-failed-recovery-required`이면 재시도 전에 보존된 복구 경로와 설치 상태를 확인합니다. 구버전에서 `require`를 지원하지 않으면 [업데이트와 되돌리기](#updates)에 따라 승인된 소스에서 최신판을 설치하고 새 채팅으로 이어갑니다. 과거에 설치한 실행 파일의 동작은 새 저장소의 시작 계약으로 소급 제어할 수 없습니다.

갱신은 확인된 출처와 기존 workspace/manifest/ID를 유지하고 복구 사본을 검증한 뒤 수행합니다. 실행 중이거나 결과가 불확실한 작업, 변경된 입력이 있으면 갱신을 멈추고 이유를 알립니다. 어느 경우에도 다른 설치 출처로 임의로 바꾸지 않습니다. 원본에서 설치했을 때는 최신 버전을 이전 조회 결과로 대신 판단하지 않습니다. Figma가 구버전을 계속 실행 중이면 사용자가 같은 고정 플러그인을 다시 열고, 필요하면 해당 작업공간의 서비스만 현재 설치본으로 다시 시작합니다.

<a id="canonical-checkout"></a>

### 원본 체크아웃과 미출시 후보

원본 저장소는 `https://github.com/jonsoku-dev/figma-flow.git`입니다. 별도 조직 카탈로그가 필요하지 않습니다. 공식 안정 태그를 체크아웃한 뒤 그 커밋의 Git 아카이브만 담은 전용 디렉터리를 로컬 마켓플레이스로 등록한 경우, 명령을 실행할 프로세스에 `FIGMA_FLOW_CANONICAL_CHECKOUT`으로 깨끗한 원본 체크아웃 경로를 지정합니다. 원격 태그의 커밋, 등록 디렉터리, 실제 설치 파일과 두 매니페스트가 일치해야 합니다. 출처를 알 수 없는 임의의 압축이나 캐시만으로는 통과할 수 없습니다.

원본 개발자가 미출시 기능 검수를 위임한 경우에만 같은 체크아웃의 `.figma-flow` 아래 전용 Codex 홈, 등록 디렉터리와 별도 시험 작업공간을 둡니다. `FIGMA_FLOW_REVIEW_REVISION`으로 검토한 커밋 전체 SHA를 지정합니다. 현재 원격 main과 최신 안정 태그를 모두 포함하는지 확인합니다. 실행 도구와 서버에도 같은 선택을 유지하고 위의 `require`를 실행합니다. 검수자에게 허용한 체크아웃과 시험 작업공간의 절대 경로, 전체 커밋과 한 시험 파일 키의 SHA-256을 격리한 Codex 홈의 비공개 `figma-flow-review.json`에 각각 `checkout`, `workspace`, `revision`, `file_sha256`으로 기록합니다. 소유자 전용 디렉터리와 파일을 사용하고 이 기록을 설치본이나 첨부 자료에 넣지 않습니다. 커밋 또는 대상 변경 시 다시 검토합니다. 저장소의 로컬 내보내기 설정과 무관하게 커밋의 파일 목록과 원본 바이트를 대조합니다. 검수 준비는 `canonical-review`와 `review-ready`입니다. 서명된 범위의 작업공간을 통해서만 실행하고 일반 도구 실행이나 릴리스 확인에 재사용하지 않습니다. 정식 원본은 `canonical-release`로 구분합니다. 실제 연결과 세대, 파일·페이지와 작업 리비전 확인이 계속 필요합니다. 일반 사용에 돌아갈 때는 검수 선택을 해제하고 공개 안정 태그로 다시 확인합니다.

<a id="updates"></a>

## 업데이트와 되돌리기

1. `codex plugin marketplace list --json`에서 현재 등록 이름을 `MARKETPLACE`로 확인하고 그 소스와 `codex plugin list --json`의 버전·활성, `plugin add --json`이 반환했던 설치 경로와 workspace 전체(숨김 `.generations` 포함), 고정 manifest·ID·등록 경로, 작업 키/revision, 실제 Figma 페이지·선택·읽기 자료를 보존합니다. 캐시 경로만으로는 재설치 가능한 롤백 사본이 되지 않으므로 이전의 깨끗한 소스와 태그도 확보합니다.
2. [변경 기록](../CHANGELOG.md)과 실제 정식 릴리스 또는 지정한 회사 릴리스를 확인하고 새 전용 클론에 받습니다. `main`이나 태그 문자열 정렬을 최신 배포판으로 간주하지 않습니다. 기존 작업에서 강제 checkout·reset·stash를 하지 않습니다.
3. 현재 `codex plugin ... --help`를 확인해 정확한 소스만 갱신합니다. `marketplace upgrade NAME`은 소스 갱신이며 설치 캐시 교체를 보장하지 않습니다. 태그를 바꿀 때는 새 클론을 등록하거나 지원되는 ref 변경 절차를 사용합니다. 이전 소스를 기록하고 필요하면 해당 marketplace만 remove/add합니다. 새 소스와 롤백 수단을 준비한 뒤 해당 플러그인만 재설치합니다.

```sh
codex plugin remove "figma-flow@$MARKETPLACE" --json
codex plugin add "figma-flow@$MARKETPLACE" --json
codex plugin list --marketplace "$MARKETPLACE" --json
```

4. 새 `installedPath`·활성·소스와 설치 복사본의 두 매니페스트 버전을 대조하고 `PLUGIN_ROOT`를 새 설치 경로로 바꿉니다. 새 채팅에서 새 스킬을 읽습니다. 지원하지 않는 `codex plugin update`나 캐시 수동 삭제를 사용하지 않습니다.
5. **실행 중인 기존 `figma_control.py serve`를 그 서비스 터미널에서 정상 종료하고 새 설치본의 도구로 다시 시작합니다.** 설치 교체만으로 메모리에 남은 이전 서비스가 갱신되지 않습니다. 다른 프로젝트의 프로세스를 종료하지 않습니다. 작업 중인 쓰기는 먼저 완료 여부를 확인합니다.
6. 새 설치본으로 같은 작업 키를 `prepare`하고 변경 입력에는 `list`의 현재 revision을 `--replace-expected REVISION`으로 전달합니다. 제어 설정은 유지하며 `refresh`로 workspace를 게시합니다. 고정 ID와 등록 manifest는 유지합니다.

```sh
"$PY" -B "$PLUGIN_ROOT/tools/figma_workspace.py" refresh --workspace "$WORKSPACE"
"$PY" -B "$PLUGIN_ROOT/tools/figma_control.py" serve --workspace "$WORKSPACE"
```

7. 사용자가 Figma Flow를 열고 현재 revision을 확인합니다. 예전 코드·목록이면 창을 닫고 **같은 고정 플러그인**을 다시 실행합니다. 자동 재로드·영구 무재시작을 보장하지 않습니다. 실제 새 JSON으로 작업별 검증을 다시 수행합니다. 목록 갱신만으로 실행 성공을 주장하지 않습니다.
8. 실패하면 새 진단과 복구 충돌을 보관합니다. 이전 소스에서 재설치하고 이전 workspace **전체**를 복원하며 서비스도 해당 설치본으로 다시 시작합니다. 실제 Figma 사용자 변경·페이지를 자동 삭제하거나 강제 덮어쓰지 않습니다. 결과 불명 쓰기는 현재 범위를 다시 읽고 해결합니다.

선택적 paired sync는 기존 상태·인증·페이지·키·baseline 체인을 보존하고 새 전용 상태에서 확인합니다. 새 JSON을 과거 성공 자료로 대체하지 않습니다. 예전 설치와 중복 개발 등록은 [이전 설치 정리와 실제 실행본 확인](#install-replacement)에 따라 확인된 항목만 해제합니다. 원래 ID·manifest 경로·전체 패키지를 복원 가능하게 보관하고, 다른 ID의 private data를 새 ID로 자동 이관하지 않습니다.

원본 graph나 검증된 manifest를 바꾼 뒤 이전 준비 작업이 새 목록 게시를 막으면, `list`의 정확한 키·revision을 선택해 이전 작업을 퇴역시킬 수 있습니다. 다음 선택 파일의 revision은 실제 값으로 바꿉니다.

```json
{"schema":"figma-flow-workspace-retirement-v1","tasks":[{"key":"obsolete-review","revision":"CURRENT_REVISION_SHA256"}]}
```

```sh
"$PY" -B "$PLUGIN_ROOT/tools/figma_workspace.py" retire --workspace "$WORKSPACE" --tasks "$RETIRE_SELECTION"
```

선택 전체를 확인한 뒤 활성 목록에서만 제외하고 비공개 `.retired`에 복구 기록을 남깁니다. 실제 디자인·작업 파일·이전 세대·영수증은 유지합니다. 실행 중이거나 변경 결과가 불확실하면 먼저 확인해야 하며, 원본을 과거 바이트로 되돌려 검사를 통과시키지 않습니다. 다시 사용할 작업은 현재 입력으로 새로 준비합니다. 큰 스펙 갱신 계획은 128,000바이트 한도 안에서 나누고, 다음 계획은 직전 실행 후 새로 읽은 자료로 만듭니다.

<a id="paired-receivers"></a>

### 기존 paired 동기화와 검토 수신기

처음 설치·검토에는 `serve_figma_sync.py`가 필요하지 않습니다. 사용 중인 경우에만 [토큰 동기화 계약](../skills/figma-flow/references/token-sync.md)과 [브리지의 paired companion 안내](../figma-bridge/README.md)를 읽습니다. 상태 폴더에는 pairing 비밀값이 있으므로 Git·공유 ZIP·지원 로그에 넣지 않습니다.

진행 중인 동기화 서버의 PID·프로젝트·상태 폴더를 확인한 뒤 그 서버만 종료합니다. 새 코드가 상태 폴더 안의 기존 플러그인 변경을 거부하면 **새 private 상태 디렉터리**로 새 컴패니언을 만들고 기존 체인을 보존합니다. `--prior-sync`는 아무 읽기 파일을 받는 일반 업그레이드 옵션이 아니며, 도구가 명시적으로 지원하는 이전 성공 apply wrapper에만 사용합니다. 예전 pairing 키로 다른 파일·페이지를 연결하지 않습니다.

같은 ID의 기존 paired state가 있으면 작업공간에 `prepare --kind import -- --input ORIGINAL_RESOLVED --reviewed-sha256 ACTUAL_SHA --paired-state PRIVATE_STATE`로 준비할 수 있습니다. 해당 서버는 실행 중이어야 하며 파일·페이지·원본 해시·ID가 정확히 같아야 합니다. 다른 ID의 상태는 거부하며 ID만 바꾸지 않습니다. 사용자가 Codex 대화에서 sync를 승인하면 Codex가 현재 revision으로 `figma_control.py run --operation sync`를 실행하고 실제 결과를 검증합니다. 기존 standalone 컴패니언 등록은 호환 경로로 유지합니다. Codex는 같은 파일/page/원본·인증·저널 검증을 수행합니다. 일반 검토 플러그인 업데이트만을 위해 로컬 서버나 네트워크 권한을 추가하지 않습니다.

**Historical receiver workflow:** existing projects that use the signed `/draft-readback` receiver can keep that isolated compatibility path. It is not the current Figma Flow viewer workflow. The current panel cannot run a review or save JSON manually. For the legacy receiver, prepare a user-owned 0700 `REVIEW_PAIR` directory and pin the same port and actual target file:

```sh
REVIEW_PAIR="/내/비공개/검토수신기"
# 처음 사용할 새 경로에만 생성합니다. 기존 private 폴더가 있으면 보존·검사합니다.
mkdir -m 700 "$REVIEW_PAIR"
"$PY" -B "$PLUGIN_ROOT/tools/figma_workspace.py" prepare \
  --workspace "$WORKSPACE" --key workshop-review-paired --title "워크숍 검토와 수신 확인" \
  --project "워크숍" --kind review -- \
  --manifest "$PROJECT/review/directions.json" --file-key ACTUAL_FILE_KEY \
  --pair-dir "$REVIEW_PAIR" --receiver-port 49185
# REVIEW_ARTIFACTS에는 위 prepare 출력의 artifacts 경로를 넣습니다.
"$PY" -B "$PLUGIN_ROOT/tools/figma_draft.py" serve \
  --packet "$REVIEW_ARTIFACTS/packet.json" --out "$PROJECT/received-review" \
  --pair-dir "$REVIEW_PAIR" --port 49185
```

capability는 비공개 폴더에서 생성·재사용되며 공개하지 않습니다. 이 과거 UI 수신기 경로의 성공·거부 영수증을 각각 검토합니다. 수신기가 중단되면 기존 프로젝트가 제공하던 결과 파일을 사용하고 그 파일의 출처를 확인합니다. 현재 Figma Flow viewer에는 수동 저장이나 상세 진단 버튼이 없습니다. 이 전달은 앱 반영 `/sync`와 다른 동작입니다. 기존 등록을 없애기 전에 실제 호환 경로를 대조합니다.

<a id="install-replacement"></a>

## 이전 설치 정리와 실제 실행본 확인

설치·업데이트·후보 검수·릴리스 검증마다 이 절차를 따릅니다. 선택 사항이 아닙니다. 끝나면 Codex에는 검증할 정확한 후보나 새 빌드 하나만 설치되어 있고, 이 작업공간과 대상 파일에서 실행되는 Figma Flow는 고정 `WORKSPACE/manifest.json`의 등록 하나뿐입니다. 다른 ID로 만든 문서를 따로 다루는 독립 standalone 등록은 이 대상의 중복이 아니므로 유지합니다. 실제로 로드된 실행본을 확인하기 전에는 다음 작업으로 넘어가지 않습니다. 기본 경로는 Computer Use 없이 CLI와 사용자의 Figma 조작으로 진행합니다.

1. **목록 작성(읽기만):** `codex plugin marketplace list --json`에서 마켓플레이스와 소스를, `codex plugin list --json`에서 `figma-flow` 항목마다 `pluginId`·설치·활성·버전을 모두 기록합니다. 이 목록에는 `installedPath`가 없습니다. 설치 경로는 그 설치를 만든 `codex plugin add --json`이나 `plugin_startup.py ensure`의 `updated` 결과에서 읽고, 근거가 없으면 경로를 추측하지 않고 미확인으로 둡니다. `setup-status`로 PC에 등록된 작업공간을 확인하고, 사용자가 Figma Desktop의 **플러그인 → 개발** 목록에서 Figma Flow 항목의 이름·ID·manifest 경로를 알려 줍니다. 이 기록은 Git이 아닌 비공개 증거 폴더에 둡니다.
2. **분류:** 각 항목을 다음 중 하나로 정확히 분류합니다. 출처나 ID가 확실하지 않으면 지우지 않고 예외로 보고합니다.

| 분류 | 예 | 처리 |
|---|---|---|
| 검증 대상 | 지정한 후보 커밋·태그로 만든 설치 하나, 고정 ID의 등록 manifest | 유지합니다. 같은 ID·등록 경로에서 새 빌드로 갱신합니다. |
| 대체된 영구 설치 | 다른 마켓플레이스·체크아웃의 이전 `figma-flow` 설치, 같은 이름의 다른 개발 등록, ID 발급용 임시 템플릿, 더 이상 쓰지 않는 이전 standalone 등록 | 아래 3단계에서 정확한 항목만 해제합니다. |
| 보존 대상 | 이전 릴리스 ZIP·복구 사본·`.generations`·`.retired`, 작업공간·`workspaces.json`·pairing 상태, Figma 페이지와 private plugin data, 다른 ID로 만든 문서를 계속 다루는 standalone 등록 | 지우거나 덮어쓰지 않습니다. |
| 진행 중 작업 | `sessions`·`status`에서 실행 중이거나 결과가 불확실한 작업 | 끝나거나 다시 읽어 해결될 때까지 해당 설치·서비스를 바꾸지 않습니다. |
| 의도적으로 생성한 프로젝트 도구 | 프로젝트의 `.figma-flow/`, [브라우저 설정](../skills/figma-flow/references/browser-access.md)이 만든 `.codex/config.toml`의 MCP 항목, `test_env.py`의 임시 작업공간 | 영구 설치가 아니므로 중복으로 세지 않고 해당 프로젝트 정책을 따릅니다. |

3. **해제:** 해제 전에 이전 설치의 재설치 가능한 소스·태그와 등록 manifest·전체 패키지를 영구 상태 폴더에 보관합니다. `codex plugin remove`는 설치 캐시도 지우므로 캐시가 유일한 사본이면 먼저 복사합니다. Codex에서는 `codex plugin remove "figma-flow@$OLD_MARKETPLACE" --json`으로 대체된 설치만 해제하고, 그 마켓플레이스가 Figma Flow만 제공할 때만 `codex plugin marketplace remove "$OLD_MARKETPLACE"`를 실행합니다. 캐시를 직접 삭제하지 않습니다. Figma에서는 사용자가 개발 목록의 확인된 ID·경로 항목만 제거합니다. 등록 해제는 문서의 private plugin data를 지우지 않지만 그 데이터는 원래 ID로만 읽을 수 있으므로, 원래 manifest로 다시 등록할 수 있게 보관합니다. 고정 등록은 해제하지 않고 같은 ID·경로를 [업데이트](#updates)의 `prepare`·`refresh`로 갱신합니다.
4. **실제 실행본 확인:** 다음을 모두 대조합니다. 하나라도 다르면 `loaded: unverified`로 두고 진행하지 않습니다.
   - `codex plugin list --json`에 설치·활성 상태의 `figma-flow`가 하나만 있고 버전이 후보 버전입니다. 목록은 개수와 버전만 확인합니다. 후보를 설치한 `codex plugin add --json` 또는 `plugin_startup.py ensure`의 `updated` 결과가 반환한 `installedPath`에서 두 매니페스트 버전이 후보 버전과 같은지 대조합니다. 새 채팅에서 그 설치의 스킬을 읽습니다.
   - 이전 `figma_control.py serve`를 정상 종료하고 후보 `installedPath`의 도구로 다시 시작합니다. 실행 중인 서버 프로세스의 명령과 경로(`ps -o command= -p PID`)가 후보 `installedPath`의 `tools/figma_control.py`인지 확인합니다. CLI는 서버가 로드한 버전·구현이 다르면 실행을 거부합니다.
   - 사용자가 같은 고정 Figma Flow를 다시 엽니다. 후보 설치의 `plugin_startup.py native --workspace "$WORKSPACE" --figma-access allowed --read-only`가 `loaded: current-self-reported`와 `server_online: true`를 반환합니다. 이 값은 인증된 readiness 응답의 `observed_native`가 `expected_native`와 `version`·`implementation`·`generation` 모두 같을 때만 나옵니다. 기록할 세 값은 같은 readiness 응답에서 읽고, `version`이 후보 버전인지 확인합니다.
   - 대상 파일의 `context --workspace "$WORKSPACE" --file-key "$FILE_KEY"`가 `native_status: current-self-reported`, `native_session_matches: true`를 반환하고 `native_generation`이 `expected_generation`과 같습니다. `context`는 세 값 전체가 아니라 이 범위와 generation만 보여 줍니다.

   ```sh
   "$PY" -B "$PLUGIN_ROOT/tools/plugin_startup.py" native --workspace "$WORKSPACE" --figma-access allowed --read-only
   # 인증된 readiness의 expected_native·observed_native 전체 값(읽기 전용)
   "$PY" -B -c 'import json,sys; sys.path.insert(0, sys.argv[1] + "/tools"); import local_endpoint; print(json.dumps(local_endpoint.probe_workspace(sys.argv[2])))' "$PLUGIN_ROOT" "$WORKSPACE"
   "$PY" -B "$PLUGIN_ROOT/tools/figma_control.py" context --workspace "$WORKSPACE" --file-key "$FILE_KEY"
   ```

   - 준비한 읽기 작업을 `run --operation read`로 한 번 실행합니다. 반환된 `readback` 경로의 파일을 열어 그 안의 파일·페이지·노드 값을 실제 Figma 문서와 비교합니다. 경로나 `state: ok`만으로 읽기를 확인했다고 보지 않습니다.
5. **기록:** 정리 전후의 설치 경로·버전, 해제한 항목과 보관 위치, 실행본의 버전·구현·generation, 읽기 작업 키와 결과 요약을 남깁니다. 실패하면 새 진단을 보관하고 [업데이트와 되돌리기](#updates) 8단계로 이전 설치와 작업공간 전체를 복원합니다.

<a id="private-distribution"></a>

## 로컬 메트릭, 재작업 진단과 외부 API 연계

Figma 작업 실행 및 품질 이벤트는 기본으로 `$WORKSPACE/metrics-local/events.jsonl`에 쌓입니다. 작업 종류, 결과, 경과 시간, 품질 사유와 함께 파일·페이지 ID 및 수락된 읽기 결과에서 얻은 화면·레이어 정보를 남깁니다. 읽기에 텍스트가 포함되면 길이를 제한해 저장합니다. 형식이 알려진 자격 증명과 제어 토큰을 가립니다. 일반 문구처럼 입력된 임의의 비밀번호는 자동 판별이 어려우므로 비밀값을 Figma 텍스트에 입력하지 마세요. 소유자만 읽을 수 있으며 파일당 1 MiB로 활성 파일과 백업 3개를 보존합니다. `metrics disable --workspace "$WORKSPACE"`로 새 수집을 멈출 수 있으며 기존 기록은 보존됩니다.

### 재작업 후보 찾기와 공유

`improve`는 기본으로 최근 7일을 살펴봅니다. 웹 화면의 마지막 본문 누락, 캡처 범위 제한, 지원하지 않는 SVG, 대체 렌더링 등 작업 결과로 확인할 수 있는 신호를 집계합니다. 버전별로 **검증된 결과 중 재작업 신호의 비율**과 미확인 건수를 표시합니다. 비교할 때는 같은 시나리오와 기간을 사용하세요. 비율만으로 사람이 실제 수정한 횟수나 시간을 알 수는 없습니다.

`candidates`의 반복 사유를 빈도순으로 보고 `fixture`와 `check`로 재현하세요. 수정 전에 같은 검사가 실패하는지 확인하고, 수정 뒤 동일 검사와 다음 버전의 재작업률을 비교하세요. 보고서 생성은 Figma나 제품 소스를 변경하지 않습니다.

```sh
"$PY" -B "$PLUGIN_ROOT/tools/figma_control.py" metrics improve --workspace "$WORKSPACE" --out "$REPORT"
"$PY" -B "$PLUGIN_ROOT/tools/figma_control.py" metrics destination set --workspace "$WORKSPACE" \
  --name design-slack --type slack --url-ref '${FIGMA_FLOW_SLACK_WEBHOOK}'
"$PY" -B "$PLUGIN_ROOT/tools/figma_control.py" metrics destination set --workspace "$WORKSPACE" \
  --name quality-api --type rest --url-ref '${FIGMA_FLOW_QUALITY_URL}' --bearer-ref '${FIGMA_FLOW_QUALITY_TOKEN}'
"$PY" -B "$PLUGIN_ROOT/tools/figma_control.py" metrics destination list --workspace "$WORKSPACE"
"$PY" -B "$PLUGIN_ROOT/tools/figma_control.py" metrics destination send --workspace "$WORKSPACE" \
  --name quality-api --report "$REPORT" --dry-run
```

전송하려면 원하는 목적지 이름으로 같은 명령을 실행하고 `--dry-run`을 빼세요. [Slack Incoming Webhook](https://api.slack.com/messaging/webhooks)에는 리포트 집계 요약을 보냅니다. REST에는 검증된 리포트 원본을 JSON으로 보내고, 재시도할 때 같은 `Idempotency-Key`를 사용합니다. REST 수신기가 `figma-flow-local-diagnostics-v1`이나 `figma-flow-feedback-v1` 중 전송하는 형식을 지원하는지 확인하세요. 설정에는 환경 변수나 소유자 전용 비밀 파일의 참조만 보존합니다.

### Pull 및 지속적인 싱크 설정

Pull과 Push 싱크는 기본으로 꺼져 있습니다. 비공개 설정 파일(`$WORKSPACE/metrics.json`과 PC 공통 기본값 `~/.config/figma-flow/metrics.json`, 모두 `0600`)에서 활성화할 수 있습니다. 실행 중인 `figma_control.py serve`가 설정 변경을 감지합니다.

```sh
# 1. 지원 어댑터 확인
"$PY" -B "$PLUGIN_ROOT/tools/figma_control.py" metrics list-adapters

# 2. PC/작업공간 설정 초기화 및 활성화 (기본 privacy.scope_labels=strict)
"$PY" -B "$PLUGIN_ROOT/tools/figma_control.py" metrics init --workspace "$WORKSPACE"
"$PY" -B "$PLUGIN_ROOT/tools/figma_control.py" metrics enable --workspace "$WORKSPACE"

# 3. Pull 노출 켜기 (/metrics Prometheus, /metrics/json)
"$PY" -B "$PLUGIN_ROOT/tools/figma_control.py" metrics set-pull --workspace "$WORKSPACE" \
  --enabled true --auth control-token --format prometheus --format json

# 4. 외부 REST API 또는 StatsD/DogStatsD 싱크 추가 (비밀키는 ${ENV_VAR} 또는 file:/path/to/secret 참조)
"$PY" -B "$PLUGIN_ROOT/tools/figma_control.py" metrics add-sink --workspace "$WORKSPACE" \
  --id company-api --type http-json \
  --url https://metrics.internal.example.com/v1/ingest \
  --header 'Authorization=Bearer ${FIGMA_FLOW_METRICS_TOKEN}' \
  --include-source operations --include-source quality

"$PY" -B "$PLUGIN_ROOT/tools/figma_control.py" metrics add-sink --workspace "$WORKSPACE" \
  --id local-statsd --type statsd-udp --host 127.0.0.1 --port 8125 --prefix figma_flow

# 5. 전송 테스트, 플러시, 헤드리스 진단 및 플러그인 준비 대기 (Computer Use 없이 상태 확인)
"$PY" -B "$PLUGIN_ROOT/tools/figma_control.py" metrics test --workspace "$WORKSPACE" --sink company-api
"$PY" -B "$PLUGIN_ROOT/tools/figma_control.py" metrics flush --workspace "$WORKSPACE"
"$PY" -B "$PLUGIN_ROOT/tools/figma_control.py" metrics doctor --workspace "$WORKSPACE"
"$PY" -B "$PLUGIN_ROOT/tools/figma_control.py" metrics watch --workspace "$WORKSPACE" --until-ready --interval 2 --count 30
"$PY" -B "$PLUGIN_ROOT/tools/figma_control.py" metrics snapshot --workspace "$WORKSPACE" --format json
```

외부 수집기 장애나 타임아웃이 발생해도 Figma 작업(`poll`/`result`)은 차단되지 않으며(Fail-open), `metrics doctor`와 `metrics watch`가 플러그인 온라인 여부(`figma_flow_plugin_online`), 마지막 폴링 경과 시간, 런타임 일치(`figma_flow_plugin_runtime_current`), 미결 불확실 작업 수(`figma_flow_uncertain_operations`)와 싱크 오류를 JSON/NDJSON으로 보고합니다. 상세 계약은 [메트릭 노출 설계서](../specs/metrics-export/spec.md)를 확인하세요.

<a id="private-distribution"></a>

## 회사 private 저장소 배포

공개 저장소의 GitHub fork를 private 배포로 간주하지 않습니다. 별도의 빈 private 저장소를 사용하고 각 설치 머신의 실제 Git HTTPS/SSH 인증으로 읽기 권한을 확인합니다. GitHub 커넥터·`gh` 로그인과 로컬 Git 인증은 별개일 수 있습니다. 조직 SSO와 계정 로그인은 사용자가 수행하며 인증값을 URL에 넣지 않습니다.

버전은 회사가 정하고 원본의 최신 릴리스를 따를 필요가 없습니다. 원본 URL·태그·커밋을 기록해 두면 나중에 업데이트를 가져오기 쉽습니다. MIT `LICENSE`와 동봉한 제3자 고지는 함께 배포합니다. 플러그인 저장소를 마켓플레이스로 쓰는 방법과 기존 카탈로그에 항목으로 넣는 방법은 [포크, ZIP, 다른 마켓플레이스에서 쓰기](../CONTRIBUTING.md#forks)에 있습니다. 설치 선택자는 `플러그인이름@회사-마켓플레이스`입니다.

회사 npm 범위를 확인하고 인증값, 실제 Figma 읽기 결과·선택 대화·비공개 workspace·로컬 참고 ZIP이나 추출 파일·비공개 인용 목록이 포함되지 않도록 검사합니다. 배포 전에는 `python3 -B tools/reference_distribution_guard.py --ref HEAD --reference-zip /path/to/reference.zip --reference-literals /path/to/literals.json`으로 오프라인 대조를 실행하세요(선택 입력 생략 시 경로만 확인하는 `paths-only` 모드). 이력이 필요하면 별도 클론에서 필요한 브랜치/태그와 과거 비밀값·LFS·배포 권리를 검토합니다. 기본 배포에 전체 mirror push는 필요하지 않습니다.

원격 생성·push는 현재 사용자에게 실제 소유자/저장소와 업로드 권한이 있을 때 수행합니다. `gh repo view OWNER/REPO --json nameWithOwner,visibility,url`의 `PRIVATE`와 `git remote -v`의 정확한 목적지를 확인합니다. 기존 원격을 강제 덮어쓰지 않습니다. 설치 머신에서는 회사 소스를 새 전용 클론에 받아 위 설치 절차의 실제 marketplace 이름으로 설치합니다. 직접 Git 등록을 지원하는 CLI는 `codex plugin marketplace add URL --ref TAG --json`도 사용할 수 있습니다.

새 버전을 배포하면 사용자는 등록한 마켓플레이스에서 갱신하고 기존 서비스를 교체한 뒤, 필수 시작 검사와 실제 읽기로 확인합니다. 배포본이 원본의 특정 릴리스에서 나왔음을 기계로 확인해야 하는 회사만 [선택 검증 절차](release-lineage.md)를 사용합니다.

<a id="english"></a>

## English quick start

Compare the version published where you installed from (the original, a fork or another marketplace) with both plugin manifests at the returned `installedPath`; the version string alone does not prove publication, installation or native acceptance.

Every Figma Flow workflow, including local and text-only delivery, requires a successful startup check of the installed files and the running Figma plugin’s fresh authenticated response. An install from the original repository must also match its latest published stable release. An install from a fork, a private repository or another marketplace, including one that pins an older original release, runs with the notice `ready-unverified-source` when versions, tags or names differ, and is never updated for you. The same holds when you registered the original with `--ref TAG`: it stays at that tag and the notice names the newer release. A ZIP copy, an offline install or an install by another host such as Claude Code runs with the same notice. Installing and the startup check were tested with Claude Code 2.1.348 and Antigravity CLI 1.6.1; complete Figma work in those hosts, GitHub Copilot CLI and Cursor were not tested. [Tested hosts](../CONTRIBUTING.md#other-hosts). Damaged files, two enabled copies and a different running Figma build block everywhere. Add `--strict-source` to require the latest release and its lineage. With permission to connect and check the runtime, run `python3 -B "$PLUGIN_ROOT/tools/plugin_startup.py" require --figma-access allowed --workspace "$WORKSPACE"` from the actual installed path. If access is forbidden or the check fails, use documentation and authorized diagnostics, update or repair. Rerun the check before starting work. Anyone may fork, rename, change and redistribute Figma Flow in any marketplace without asking, as long as the license notices stay with it. [Publishing steps](../CONTRIBUTING.md#forks). A concrete direction uses one `direct` draft; `compare` is for requested alternatives. Human specifications come from graph meaning and appear outside artwork, with technical ownership retained separately. [Startup](#automatic-startup) · [Readable specifications](#readable-specifications) · [Direction contract](../skills/figma-flow/references/direction-selection.md).

Version 0.24.1 checks the running local server before queueing every run, including --no-wait. Restart only this workspace's service with the current installed tools if the version, implementation or capability check fails. Full native discovery imports must match the pairing marker before writing graph or web files.

Wait for native runs to finish before preparing or refreshing that workspace. A claimed request blocks new publication so an automatic Desktop reload cannot interrupt that known active run. Uncertain operations require a current read before retrying. This does not make all reload timing atomic.

[한국어](#korean) · [日本語](#japanese)

Computer Use and official Figma MCP are not required for consumer operation. Register **one Figma Flow development plugin**. Launch it manually in the target Figma Design file once per plugin session. Codex then prepares and runs work through private localhost control. The panel shows status only. A closed plugin must be reopened; updates may also require reopening. There is no hidden background launcher or arbitrary remote code evaluation.

## Fonts without Computer Use

Set the family and style in the design source, for example **Hahmlet Bold** for a title and **Noto Sans KR Regular** for body copy. Open Figma Flow in the target file. During draft creation the plugin checks Figma’s available fonts and loads each required style. A missing style stops draft creation before a page is created. Use an organization-approved font or update the design source and prepare it again. A font bundled with the website needs to be available separately in Figma.

Codex retrieves and verifies the actual readback while local control is connected. If the connection is offline, check the viewer state and restore the same plugin session before continuing. The panel has no manual result export.

## Install once

This example is for first-party installs. Otherwise use your organization's approved source and the marketplace name reported by the host.

```sh
RELEASE_TAG=vX.Y.Z # Use the canonical repository’s latest published stable release tag.
git clone --branch "$RELEASE_TAG" https://github.com/jonsoku-dev/figma-flow.git
cd figma-flow
codex plugin marketplace add "$PWD"
codex plugin add figma-flow@figma-flow-local
codex plugin list --marketplace figma-flow-local
```

Check the actual `installedPath` returned by `plugin add --json` and compare both plugin manifest versions with the selected tag. Run the following commands from that installed root with the project Python environment containing `requirements-optional.txt`. Workspace preparation currently supports POSIX hosts, including macOS/Linux; retain standalone compatibility on unsupported hosts. Logins and desktop access approvals remain user actions.

Reuse your workspace if it exists. Otherwise obtain your own ID in Figma Desktop through **Plugins → Development → New plugin → Figma Design → Custom UI**, then initialize a private workspace:

```sh
python3 tools/figma_workspace.py init --workspace PRIVATE_DIR --id-from OWN_MANIFEST.json
```

Replace placeholders with actual paths and native scope. Register only `PRIVATE_DIR/manifest.json`. Keep the complete private directory, including hidden generations. Private plugin data is tied to its original Figma plugin ID; changing an ID does not migrate ownership. [Full identity and migration guidance](#5-고정-작업공간-등록과-검토-작업-준비).

## Let Codex run prepared work

Figma Flow’s panel is a passive viewer. It shows the active file, page, selection, connection state and last result. Keep requests, approvals, profile declarations, task preparation and verification in Codex. Launch Figma Flow manually in the target file once per plugin session. Keep `serve` running on the same computer as Figma Desktop.

Configure the existing private workspace once. Start `serve` on the computer that runs Figma Desktop.

```sh
python3 -B tools/figma_control.py enable --workspace PRIVATE_DIR --port 43180
python3 -B tools/figma_workspace.py refresh --workspace PRIVATE_DIR
python3 -B tools/figma_control.py serve --workspace PRIVATE_DIR
```

Launch Figma Flow in the target file. Keep the viewer open and pass the [required startup check](#automatic-startup) before preparing or running work.

Read the current context and profile from Codex:

```sh
python3 -B tools/figma_control.py context --workspace PRIVATE_DIR
python3 -B tools/figma_control.py profile get --workspace PRIVATE_DIR
```

The plugin identifies the account, file, page and editor mode automatically. No plan or seat entry is required. Existing restrictions still apply. Editing waits if identity, scope or local storage cannot be verified.

Prepare and apply a registered recipe from Codex. This example creates a 2×2 auto layout grid on the active Design page:

```sh
python3 -B tools/figma_workspace.py prepare --workspace PRIVATE_DIR \
  --key design-grid --title 'Grid' --kind native-edit -- \
  --recipe design-grid --file-key FILE --page-id PAGE
python3 -B tools/figma_workspace.py list --workspace PRIVATE_DIR
python3 -B tools/figma_control.py run --workspace PRIVATE_DIR --key design-grid \
  --operation apply --file-key FILE --page-id PAGE \
  --expected-revision CURRENT_REVISION --timeout 120
```

Check the actual `readback` returned by `run`. Keep failed or uncertain results. Read the current Figma values before retrying an uncertain write. The viewer does not offer a manual task or chat fallback.

<a id="design-operations-en"></a>

## Draw and edit on the canvas

Tell Codex which screen you want or what to change. It works on the open Figma Design page: screens, components and variants, variables and styles, prototype links and motion. You do not reopen the plugin for each change. The [capability list](figma-capabilities.md) (Korean, with an [English table](figma-capabilities.generated.md)) shows what works and what you must do in the Figma editor.

> Tidy the spacing of the selected card and change the button to "Book a class". Then look at the image and fix what looks wrong.

Codex reads the page, decides on a direction, looks for the variables, styles and components that the file has, checks the document, applies it, opens the saved images, and revises at most three times.

```sh
# 1. Read the layers and the styles, variables and components of the file (read only)
python3 -B tools/design_ops.py look --outline --workspace WORKSPACE --file-key FILE_KEY --page-id PAGE_ID
python3 -B tools/design_ops.py look --list styles,variables,components --workspace WORKSPACE --file-key FILE_KEY --page-id PAGE_ID

# 2. Material for a new design: colors and type, components, a screen
python3 -B tools/design_craft.py theme --brand "#2F6B4F" > THEME.json
python3 -B tools/design_craft.py ops --brand "#2F6B4F" --prefix Shop > THEME_OPS.json
python3 -B tools/design_kit.py build button --brand "#2F6B4F" > BUTTON.json
python3 -B tools/design_patterns.py build settings --brand "#2F6B4F" --width 390 --mode both > SCREEN.json

# 3. Check the document without Figma and draw an approximate preview
python3 -B tools/design_ops.py check SCREEN.json
python3 -B tools/design_preview.py SCREEN.json --out PREVIEW_DIR --node "Settings, 390" --lint --profile mobile

# 4. Apply it, read back images and values, then lint
python3 -B tools/design_ops.py run SCREEN.json --workspace WORKSPACE --file-key FILE_KEY --page-id PAGE_ID --out-dir ROUND_1
python3 -B tools/design_lint.py lint ROUND_1/inspect.json --profile mobile --theme THEME.json --fix-out FIX.json
```

- **Commands**: `design_ops.py` checks, applies and reads. `design_craft.py` makes a color, type and spacing system from one brand color. `design_kit.py` makes components with their states. `design_patterns.py` makes screens; replace the sample copy with `--content`, which takes a set name such as `saas-en` or a JSON file. `design_preview.py` draws an approximate image with Chrome or Chromium, not a Figma render. `design_lint.py` checks contrast, spacing, alignment and type steps; use `--profile graphic` for a poster or another single picture.
- **Names and character**: the variables and styles that these commands make start with `Kit` (`Kit Color`, `Kit/heading/lg`). To change that, give the same `--prefix` to the theme, component and screen commands. `--voice` sets the character: `plain`, `craft`, `bold` or `soft`. `--exact-brand` keeps the brand color on buttons. On a plan that allows one variable mode (Starter), use `--single-mode light`.
- **Placement**: screens and components without coordinates go to the right of the existing work, and stay where you move them when you run the document again. To choose the place yourself, use `--at X,Y`; that place does not avoid existing work.
- **No matching screen**: for a screen that `list` does not have, or a file that already has a design, do not start from a pattern. Compose from the content. [Steps and an example](../skills/figma-flow/references/design-ops.md#맞는-패턴이-없을-때) (Korean)
- **Result files**: `--out-dir` gets the images, `inspect.json` (values), `refs.json` (names and IDs of the layers) and `lists.json` (variables and styles). The terminal shows counts and a summary.
- **Overwritten values**: when a document changes a variable or style that was already there, `updated-existing` lists the old value. `style-detached` and `binding-removed` say that a raw value replaced a style or a variable.
- **Run a document again**: put a `key` on every layer, children included, and use `ifExists` for styles, variables and properties. The document then updates the same items. A child without a `key` is added again. Layers that are missing from the document stay and are listed. Copies made by hand are left alone.
- **Team libraries**: `look --list library-variables` shows the variables and keys of the team libraries that are enabled in the file. You enable a library yourself in the Assets panel of Figma. `no-library-variables` says that no enabled library has variables.
- **Film**: `look --render NODE_ID --format MP4` (or `WEBM`, `GIF`) saves a frame that lies directly on a page and has animated content. A reply holds at most 8 MB; export a larger film in Figma.
- **Small edits**: when only values of a few existing layers changed, such as a label or a color, the result says `completion.scope: edit`. It is done when the values that were read back and the image are right, without the checks and files of a developer handoff. Screens and components still need all of those checks before delivery.
- **Exit codes**: `0` done, `1` the document has errors and nothing was sent, `2` Figma did not apply it or the outcome is unknown.
- **Failure**: a batch that fails part way is rolled back, and `failed.at` names the operation. `rollback-conflict` means that the rollback did not finish, so inspect those layers. Edits made by hand during the batch stay. Operations that cannot be reversed one by one, such as a delete or a flatten, are taken back with the undo of Figma (`undo-used`) only when nothing else changed; otherwise the result names the operations that stay.
- **`uncertain`**: Figma got the batch but the answer did not arrive. Do not run the document again. Run the command in `next`; it reads the receipt. The receipt is on the page where the batch ran, so open the page that `next` names. If that page was deleted, run the command in `if_that_page_was_deleted`. Until then the file accepts no other write. `running` means that the batch was cut off and may be partly applied, so inspect the layers first. `absent` counts only after the plan has expired. `sessions` shows `busy` and `running_plan`.
- **Stopped command**: `run` prints `plan PLAN_ID` before it sends the batch. If you stop the command, a batch that Figma has not taken is withdrawn. A batch that was applied is listed under `unreported_plans` in `figma_control.py status`, and the same document is refused until you read the outcome. Two windows of one file run one write at a time.

```sh
python3 -B tools/design_ops.py look --reconcile PLAN_ID --workspace WORKSPACE --file-key FILE_KEY --page-id PAGE_ID
python3 -B tools/design_ops.py compile SCREEN.json --out PAYLOAD.json
python3 -B tools/figma_control.py plan-run --workspace WORKSPACE --kind design-ops --file-key FILE_KEY --page-id PAGE_ID --payload-file PAYLOAD.json
```

`plan-run` has two new kinds: `design-ops` writes and `design-look` reads. `--payload-file` takes a regular file of at most 12 MiB, or `-` for standard input. It refuses symlinks, pipes and files that anyone can write. Saved readbacks keep images as `base64: null`; the images are in the `--out-dir` of the command that waited. Results of canvas work (`dplan-design-*.json`) and all other readbacks are kept apart, at most 128 of each.

After you update the installation, run `refresh`, restart `serve`, then close the plugin and open the same **Figma Flow** once. The plugin code changed, so an open older plugin does not know the new kinds. If you miss a step, `run` says which one. `runtime_current: false` in `setup-status` means that the plugin code in the workspace is older than the installation; run `refresh` first. The commands write no cache files into the installation.

The checks use a fake Figma. A real file can refuse an operation because of fonts, plan or edit rights, and `applied` says nothing about the design, so look at the image. [Requirements and what is verified](../specs/design-operations/spec.md)

### Quality checks of direction drafts

`design_quality.py` checks the drafts that you compare before production. Its composition rules follow the `surface_kind` in the layout, candidate or state. A product, form or table screen does not need a large hero. Without `surface_kind` the tool infers the kind from the layers and falls back to `marketing`. Placeholder text is reported as `placeholder-copy` in the default check. New reviews use `figma-flow-artifact-critique-v3` and give a reason for each warning of `--expert --aesthetic`; a new v2 review is refused. Drafts that already recorded a v2 review stay valid. [Criteria for each kind](../skills/figma-flow/references/visual-quality.md) (Korean)

## Selected rich production and contrast

Codex can produce the single user-selected direction on a **PRODUCTION** page while preserving reviewed art, layout and behavior. The layout uses `figma-flow-authored-native-production-v1`, `scope: selected-production` and `sourceSelection` pins. Its `figma-flow-selected-production-change-v1` request pins the selection, reviewed/production layouts, graph, actual managed user directive and exact before/after changes. Supported categories are authorized `contrast` and `sync`; sync is not permission to redesign.

```sh
python3 tools/figma_workspace.py prepare --workspace PRIVATE_DIR --key selected-production \
  --title "Selected production" --project "My project" --kind review -- \
  --selection PROJECT/review/selection.json --layout PROJECT/production/native-layout.json \
  --product-graph PROJECT/production/graph.json --change-request PROJECT/production/change-request.json \
  --file-key FILE
python3 tools/figma_draft.py verify-production --packet ARTIFACTS/packet.json --readback ACTUAL.json
```

Run local control `--operation create` with the exact current file/page/revision. `ARTIFACTS` is the task's returned artifact directory. The dedicated verifier checks `figma-flow-native-selected-production-readback-v1` and its source pins. Creation or validation does not create a new selection or approval. Structured `design.json` imports keep their own native-handoff checks. [Input contract](#selected-rich-production).

`contrast-unknown` means contrast cannot be determined, not that low contrast was measured. Pinned image bytes and supported gradients are composited conservatively using the minimum over every background pixel under the text bounds. Unresolved cases retain their reason and `min_ratio: null`. Opaque backing panels are not a default fix. Preserve selected artwork and record actual Figma/web observations separately.

## Measure components on different screens

Version 0.25.0 adds scoped `graph_sync.py probe --component ID` and `combine-web --proof ACTUAL.json` for components mounted on different screens or viewports. Collect actual measurements for every declared web component before pairing. Combined evidence pins and rechecks the unchanged source files, graph hash, selectors, values, timestamps, URLs and viewports. Conflicting rows and incomplete coverage fail. Default probes and final pairing still require full coverage. Keep the original JSON files. [Commands and native icon alignment](#multi-screen-web-proof).

Declared local HTML input evidence follows nested/inline CSS `@import` and image/font `url()` dependencies, including missing files. It stays inside the explicit root and does not follow symlinks. Install the CSS parser from `requirements-optional.txt`; regenerate v1/v2 results as v3. This is not full CSS cascade evaluation, dynamic script execution or remote asset collection. [CSS fixture](../examples/regression-program/html/css-assets/README.md).

Explicit `control_styles.fill: null` preserves a transparent button without a fill or color binding. Label contrast uses the original composite background. Do not declare opaque-only graph `backgroundColor` for that button. Distributed icon controls use the measured fixed main width because Figma HUG spacing does not preserve the minimum gap. Existing centered HUG controls remain supported.

## Capture and play a mobile web carousel

This path needs no Computer Use, browser extension or startup hook. The capture tool launches a temporary headless Chrome or Chromium profile and cannot reuse your signed-in browser. Make the source URL available without that profile. If you already installed Figma Flow through a marketplace, reuse the exact `installedPath` from `plugin add --json` and your existing private workspace. Do not register another plugin ID or marketplace. See [install once](#install-once) and [prepare a fixed workspace](#5-고정-작업공간-등록과-검토-작업-준비).

This example captures the four-card example.test feature rail at 390×844. The local source page must respond at `http://127.0.0.1:8874/`. Its `features` ID is duplicated, so `--first-card` selects the rail that starts with `Team Status Overview`.

```sh
PLUGIN_ROOT="/path/to/repository-or-installedPath"
PROJECT="/path/to/project"
WORKSPACE="/private/path/to/Figma-Flow-Workspace"
CAPTURE="$PROJECT/team-status-390"
SOURCE_URL="http://127.0.0.1:8874/"
FILE_KEY="actual Figma file key"
PAGE_ID="actual Design page ID"

node "$PLUGIN_ROOT/tools/web_carousel_capture.mjs" \
  --url "$SOURCE_URL" --rail '#features ul' \
  --first-card 'Team Status Overview' --id team-status-mobile --out "$CAPTURE" \
  --interval-ms 5000 --width 390 --height 844
python3 -B "$PLUGIN_ROOT/tools/native_edit.py" web-design \
  --graph "$CAPTURE/carousel-graph.json" --file-key "$FILE_KEY" \
  --page-id "$PAGE_ID" --readback-scope screens --out "$PROJECT/carousel-plan.json"
python3 -B "$PLUGIN_ROOT/tools/figma_workspace.py" prepare \
  --workspace "$WORKSPACE" --key team-status \
  --title "Team status carousel" --project "PlanHub" --kind native-edit -- \
  --plan "$PROJECT/carousel-plan.json"
python3 -B "$PLUGIN_ROOT/tools/figma_workspace.py" refresh --workspace "$WORKSPACE"
python3 -B "$PLUGIN_ROOT/tools/figma_workspace.py" list --workspace "$WORKSPACE"
```

Use a new directory for `--out`. The command needs Chrome or Chromium, Node and Python on `PATH`. Pass `--chrome /path/to/chrome` if the browser uses a non-default path. A rail needs 2–16 direct card children with readable labels. Set `--interval-ms` to the measured autoplay interval. Use the exact first card title for `--first-card`; omit it only when the rail selector matches one scrollable rail. Give each independently imported carousel graph a distinct `--id`. The output includes screenshots, measured `WEB-saas-feature-N.json` screens, transition receipts, `media.json`, pinned assets and `carousel-graph.json`. Check all four state PNGs and `media.json` before planning the Figma write. Use [offline asset mapping](html-asset-map.md) when media is unavailable or hosted on another origin.

`refresh` publishes the prepared task to the existing workspace plugin. If a new revision is needed, reopen the same Figma Flow plugin. Codex runs `apply` and `read` with the exact file, page and revision, then retains the actual readback. The readback checks the saved frames and transition settings. It does not prove that Figma Present plays them correctly. Use the [Codex commands](#11-manage-conversation-profile-approvals-and-results-in-codex).

After Codex verifies the readback, use Figma's Present control to check the prototype's actual interaction. This checks the Figma prototype, not a Figma Flow panel action. See the [Codex commands](#11-manage-conversation-profile-approvals-and-results-in-codex).


## Capture and play web tab switching

The same workflow imports tabs that swap a neighbouring panel. This example opens the local Devtool home at 1440×900 and clicks **Parallel Worker Handshake**, then **Single Queue Pipeline**, to observe A→B→A. The direct children of `--tabs` are the tab buttons. The visible text of `--panel` identifies each state; CSS classes are never used to guess the selected tab.

```sh
node "$PLUGIN_ROOT/tools/web_tabs_capture.mjs" \
  --url "http://127.0.0.1:8873/" --tabs .feature-btn-container --panel 'div.font-mono' \
  --click 'Parallel Worker Handshake' --click 'Single Queue Pipeline' \
  --id devtool-tabs-1440 --frame-key devtool-examples --out "$PROJECT/devtool-tabs-1440"
```

A click that leaves the panel unchanged, a covered tab, or a click that scrolls the page stops the capture. Each transition records the tab frame actually clicked in its source screen. In Figma, a transparent `Click · destination` frame over that tab holds an instant click navigation, and the tab layers stay editable. Unobserved tab pairs stay unlinked. Plan, prepare, Apply, Read and **Present** match the carousel steps above. [Input format](web-tabs-input.md)

## Capture and play web FAQ disclosure

The same workflow imports single-collapsible FAQ/accordion items. This example opens the local `example.test` page at 1440×900 and runs seven browser clicks across two of the five questions (`What is PlanHub?` and `How do I create my first workspace?`) to record three states (`All closed` plus two expanded states) and six directed transitions (`open`, `close`, and `switch`).

```sh
node "$PLUGIN_ROOT/tools/web_disclosure_capture.mjs" \
  --url "http://127.0.0.1:8874/" --accordion '[data-slot="accordion"]' \
  --click 'What is PlanHub?' --click 'What is PlanHub?' \
  --click 'What is PlanHub?' --click 'How do I create my first workspace?' \
  --click 'How do I create my first workspace?' --click 'How do I create my first workspace?' \
  --click 'What is PlanHub?' \
  --id saas-faq-1440 --frame-key faq --out "$PROJECT/saas-faq-1440"
```

Both the compiler and the Figma bridge require every state to be reachable from `initialState` by directed traversal across observed transitions and reject disconnected cycles. In Figma, transparent top-level `Open · <item>`, `Close · <item>`, and `Switch · <item>` hotspots hold instant `ON_CLICK` navigation while question text, answer text, and chevron vectors remain editable. Plan, prepare, Apply, Read, and **Present** match the steps above. [Input format](web-disclosure-input.md) · [SaaS FAQ acceptance record](../specs/interactive-web/disclosure.md)
## Prepared native edits

`native-edit` is a separate task kind with `read` and `apply` operations. Prepare `figma-flow-native-edit-plan-v1` JSON containing the exact file/page, admitted node or local variable/mode, and before/after values with `prepare --kind native-edit -- --plan PLAN.json`. The plugin executes the plan through the actual Figma API, without arbitrary JavaScript. Stale values/revisions stop the write. Preserve rollback conflicts and read current state before retrying an uncertain write. Import native edits into the graph and verify the real web separately. [Plan example and limits](#prepared-native-edit).

## Check generated text placement

When imported web text renders wider or taller in Figma than measured in the browser, generation adjusts positions only—without deleting characters, shrinking font size, or mutating the input graph:

1. **Fits within ±4px:** adjusted inside ±4px of the expected anchor and parent/non-text bounds (`inspect-flow` passes).
2. **Needs >4px, room inside bounds:** moves past ±4px inside parent/non-text bounds to prevent new overlap (`inspect-flow` fails with `text_misaligned`, and `layout_drifts` records a `reason`).
3. **No room inside bounds:** stays inside parent/non-text bounds with minimal overlap (`inspect-flow` fails with `text_overlap` and records a `reason`).

Check the `apply` receipt's `layout_drifts` (`reason`) and run:

```sh
python3 -B tools/design_actions.py inspect-flow --graph GRAPH.json --readback READBACK.json --require-text-geometry
```

Full field definitions, all `reason` strings, remediation steps, and limits are in [생성 단계의 문구 배치 확인하기](#generation-text-layout).

## Multi-device design verification and zero-reopen dynamic plans

On top of the v1 panel and control boundary (`editorType: ["figma"]`, zero Computer Use, zero host hooks), v2 introduces a pure-stdlib WebSocket/UDS daemon (`tools/figma_daemon.py`), SHA-256 content-addressed blob storage (`tools/blob_store.py`), multi-device verification runs, and a three-layer Figma-vs-device comparator:

```sh
# 1. Start the persistent daemon (UDS RPC + WebSocket bridge)
python3 -B tools/figma_daemon.py serve --workspace WORKSPACE

# 2. Compute approval_sha256 for a device matrix, then execute the approved matrix
python3 -B tools/device_farm.py plan --manifest MATRIX.json
python3 -B tools/device_farm.py run --workspace WORKSPACE --manifest MATRIX.json --approve APPROVAL_SHA256 --out FARM_REPORT.json

# 3. Compile Figma prototype interactions into platform verification steps
python3 -B tools/prototype_journey.py compile --input FIGMA_DOC.json --out JOURNEY.json
python3 -B tools/prototype_journey.py export-spec --journey JOURNEY.json --platform ios --target-id ios-main --device SIM_UDID --out MATRIX.json

# 4. Run 3-layer comparison (CIEDE2000 tokens / layout + 44pt/48dp / OS-chrome-masked SSIM), record waivers, verify sign-off & render studio HTML
python3 -B tools/design_device_diff.py compare --workspace WORKSPACE --figma-json FIGMA_FRAME.json --device-json DEVICE_OBS.json --out DIFF.json
python3 -B tools/design_device_diff.py waive --workspace WORKSPACE --fingerprint FINGERPRINT --status platform-variance --reason REASON
python3 -B tools/design_device_diff.py verify-signoff --workspace WORKSPACE --receipt SIGNOFF.json
python3 -B tools/device_review_studio.py render --report DIFF.json --out REVIEW_STUDIO.html

# 5. Live token hot preview (CSS, React Native, SwiftUI, Compose, Flutter) & live zero-reopen dynamic plans via control polling
python3 -B tools/live_token_bridge.py diff --before BEFORE_TOKENS.json --after AFTER_TOKENS.json
python3 -B tools/live_token_bridge.py emit --workspace WORKSPACE --tokens AFTER_TOKENS.json
python3 -B tools/figma_control.py plan-run --workspace WORKSPACE --kind fast-read --file-key FILE_KEY --page-id PAGE_ID
```

`figma-bridge/device_overlay.js` places `[Figma Flow · Device Verify]` overlays beside target frames without modifying original design layers, and `figma_control.py serve` automatically bridges signed v2 dynamic plans (`fast-read`, `delta-read`, `device-overlay`, `selection-inspect`, `token-preview`, `design-ops`, `design-look`) over `/control/poll` even when no direct WebSocket client is attached. Loopback/Node VM tests do not substitute for visual sign-off in physical Figma Desktop and target simulators. [Multi-device spec](../specs/device-design-verify/spec.md)

## Read the UI

**Historical UI reference:** the task navigation and action controls described below belong to the earlier panel. The current Figma Flow panel is a passive viewer. Use [Codex context, profile and task commands](#11-codex에서-대화-프로필-승인-결과-관리) for current work.

Version 0.27 supports pinned `prepare --depends-on FILE --input-record FILE --input-root ROOT` before `--`. Dependency JSON uses `task_key`, exact `revision`, `relation: uses-output`, registered `artifact` and `artifact_sha256`; copy actual 64-hex values from prepared artifacts. See the [complete example](#027에서-준비하고-확인할-범위). Asset kind/status, every CSS source and freshness describe inventory, not rendering. Unrequested ambiguous CSS gaps remain unresolved. TEXT labels/shared mains and explicit Group/Frame/Auto Layout preserve declared structure; scrolling requires an explicit clipped Frame. Selection pins keep alias bundles atomic and preserve partial markers; full pairing needs fresh full coverage. Discovery also offers a primary-page width/height summary with explicit omissions; full reads replace that evidence. Diagnostics use the build manifest version. Summary is partial. Scoped server journal phases differ from local UI history. Redacted diagnostic export is read-only and adds no native write. [Standalone Django/PostgreSQL app](../apps/little-hands/README.md).


The task-state chart counts the last observation for each current task revision. It is not an overall acceptance percentage. Expand an execution to follow its request and results, or filter by task. Legacy events remain unlinked. Reduced motion removes the short expansion feedback.

Use **Language** to choose **한국어 / English / 日本語**. Source names, actual values, raw JSON and native diagnostics stay unchanged. **Next action** suggests the next prepared step; **History** distinguishes requests, execution, readback, verification and failures. Older revision records do not prove the current revision. Local history can be unavailable; retain actual result artifacts.

![Historical screenshot of the earlier interactive Figma Flow panel](images/panel-workspace.png)

The buttons in this screenshot show the earlier interactive panel. They are retained as historical product evidence and are not current task controls.

![Historical screenshot of the earlier graph change confirmation panel](images/panel-graph-diff.png)

Keyboard focus, labeled controls, status announcements and Figma light/dark themes are supported. Use Tab/Shift+Tab, arrow keys for tabs, and Enter/Space to activate controls. Check your required assistive-technology and zoom conditions in the actual product.

Requests, approvals and user choices stay in the current Codex conversation. The Figma viewer does not open or message another chat.

Design critique adapts Damir Sokolovsky's [unslop](https://github.com/heydamir/unslop), CC BY 4.0. [Credit, license and authoritative UI references](../README.md#라이선스와-참고).

For the first review, generate the bundled demo with `examples/native-direction-review/demo.py --out NEW_PROJECT`, prepare `--kind review -- --manifest PROJECT/review/directions.json`, run `create`, and use `design_actions.py verify-native-review` plus `status`. Only after the current review and candidate IDs are presented does the user choose a direction. For structured production imports, prepare `--kind import` with the reviewed resolved input, selection and graph, then use both native-handoff checks in [the production section](#9-선택한-안을-figma-본제작으로-전달). These are separate from selected rich production.

Graph round trips cover supported tokens/component properties and declared consumers, not arbitrary artwork or whole-page redesign. Import direct native edits into the canonical graph, regenerate the web projection and pair actual native/web evidence. Figma Flow’s isolated browser allows localhost/127.0.0.1 and automatically approves external pages used for its work; this does not change other browser policies.

For updates, preserve the old source and complete workspace, install the chosen release, stop the old control `serve` normally and start it from the **new installedPath**, re-prepare changed tasks with `--replace-expected`, refresh the workspace and reopen the same plugin if its revision is stale. Validate new actual readback. Recovery preserves native edits and conflicts. Before further work, remove only identified superseded installs and duplicate development registrations, then confirm the loaded runtime version, implementation and generation. [Update and recovery details](#updates) · [Replacement checks](#install-replacement). Use `.nvmrc`, a private Python environment and the actual marketplace name. Never place credentials or workspace data in Git; configure corporate npm only from its exact HTTPS URL and scope. The npm lockfiles are committed; install with `npm --prefix panel-ui ci --ignore-scripts`, and npm fetches the same versions from a corporate mirror. [Environment](#environment) · [Private distribution](#private-distribution) · [Copyable setup request](#setup-prompt).

<a id="japanese"></a>

## 日本語クイックスタート

インストール元（公式リポジトリ、フォーク、別のマーケットプレイス）が公開しているバージョンと、返された `installedPath` の両方の plugin manifest を照合してください。バージョン文字列だけでは公開・インストール・native受入を証明しません。

ローカルやテキストのみの成果物を含め、すべての Figma Flow 作業には開始時の確認が必要です。インストール済みのファイルを確認し、登録済みワークスペースで実行中の Figma プラグインから最新の認証済み応答を取得します。公式リポジトリからインストールした場合は、最新の公開安定版との一致も確認します。フォーク、社内リポジトリ、別のマーケットプレイスからインストールした場合は、公式の旧版を固定した場合も含め、バージョン・タグ・名前が異なっても `ready-unverified-source` と通知して続行し、自動更新は行いません。公式リポジトリを `--ref タグ` で登録した場合も、そのタグにとどまり、新しいリリースを通知するだけです。ZIP、オフライン、Claude Code など Codex 以外のホストによるインストールも同じです。インストールと開始時の確認は Claude Code 2.1.348 と Antigravity CLI 1.6.1 で試しました。これらのホストでの Figma 作業全体と、GitHub Copilot CLI、Cursor は未検証です。[ホスト別の確認範囲](../CONTRIBUTING.md#other-hosts)。ファイルの破損、有効なコピーの重複、実行中の Figma プラグインとの不一致は、どのインストール元でも作業を止めます。最新版との一致と系譜を必須にするには `--strict-source` を付けます。対象ワークスペースへの接続と実行情報の取得が許可されている場合に限り、実際のインストール先から `python3 -B "$PLUGIN_ROOT/tools/plugin_startup.py" require --figma-access allowed --workspace "$WORKSPACE"` を実行します。アクセスが禁止されている場合や確認に失敗した場合、ドキュメントと許可された範囲の診断・更新・復旧を利用できます。作業は再確認が成功してから開始します。Figma Flow は許可なしでフォーク・改名・変更し、どのマーケットプレイスでも再配布できます。条件はライセンス表示を残すことだけです。[公開の手順](../CONTRIBUTING.md#forks)。具体的な方向指定は `direct` 一案、比較の依頼は `compare` を使います。説明は graph の意味から生成して画面の外に表示し、技術情報と所有権は別に保持します。[開始時の確認](#automatic-startup) · [説明の契約](#readable-specifications) · [方向の契約](../skills/figma-flow/references/direction-selection.md)。

0.25.0 の `graph_sync.py probe --component ID` と `combine-web --proof ACTUAL.json` は、画面切替や表示幅ごとに存在するコンポーネントの実測を結合します。全宣言の実測が必要で、不足・競合・古いグラフは拒否します。元の JSON とハッシュも pairing 時に再確認するため、元ファイルを保存してください。通常の probe と最終 pairing は全範囲を要求します。[コマンドとアイコンボタンの配置](#multi-screen-web-proof)。

`control_styles.fill: null` は塗りと色変数を追加せず透明ボタンを保ちます。文字のコントラストは元の背景を合成して確認します。不透明 RGB 専用のグラフ `backgroundColor` は宣言しません。両端配置の原本は実測幅で固定し、従来の中央配置 HUG は維持します。

0.24.1 では --no-wait を含む run の前にローカルサーバーの互換性を確認します。不一致の場合は該当する作業空間のサービスだけを現在のインストール先から再起動してください。Figma の全体読み取り結果も pairing のマーカーを照合してからグラフと Web を更新します。

実行中のネイティブ処理が完了してから作業一覧を更新します。claimed の要求がある間は新しい prepare・refresh の公開を拒否します。不確実な操作は現在値を読み直してから再開してください。公開後のすべての自動再ロードを原子的に制御する保証ではありません。

[한국어](#korean) · [English](#english)

利用者の実行に Computer Use や公式 Figma MCP は不要です。開発者は別途許可された環境で Computer Use を検証に使えます。

登録する開発プラグインは **Figma Flow ひとつ**です。対象の Figma Design ファイルで、プラグインの実行セッションごとに一度、手動で起動します。その後は Codex が非公開の localhost 接続で準備済みの操作を実行でき、毎回ボタンを押す必要はありません。閉じた場合や更新後には再起動が必要なことがあります。非表示の常駐起動や任意のリモートコード評価は行いません。

## Computer Use を使わずにフォントを適用する

デザインの元データでファミリーとスタイルを指定します。例えば見出しは **Hahmlet Bold**、本文は **Noto Sans KR Regular** です。対象ファイルで Figma Flow を開くと、案の生成時にプラグインが利用可能なフォントを確認し、必要なスタイルを読み込みます。指定したスタイルがなければページを生成する前に停止します。組織で利用できるフォントを用意するか、元データの指定を変更して再度準備してください。Web に同梱したフォントは Figma 側でも利用できる必要があります。

ローカル接続が許可されていれば Codex が結果を受け取ります。オフライン作業や接続障害の場合は、レビューパネルで案を生成し、保存した結果 JSON を Codex に渡して実際のファミリー・スタイルを照合します。

## 初回だけ登録

次のコマンドは、公式配布元から直接インストールする場合の例です。別の配布元が指定されている場合は、その配布元とホストが返すマーケットプレイス名を使用してください。

```sh
RELEASE_TAG=vX.Y.Z # 正本の最新公開安定版のタグを指定します。
git clone --branch "$RELEASE_TAG" https://github.com/jonsoku-dev/figma-flow.git
cd figma-flow
codex plugin marketplace add "$PWD"
codex plugin add figma-flow@figma-flow-local
codex plugin list --marketplace figma-flow-local
```

`plugin add --json` が返した実際の `installedPath` と両方の plugin manifest のバージョンを、選んだタグと照合します。以降はそのインストール先で、`requirements-optional.txt` を入れた専用 Python 環境から実行してください。現在、作業空間の準備は macOS/Linux などの POSIX 環境に対応しています。未対応環境では従来の standalone 互換経路を維持します。ログインやデスクトップのアクセス承認は利用者が行います。

既存の作業空間があれば再利用します。初回は Figma Desktop の **プラグイン → 開発 → 新しいプラグイン → Figma Design → Custom UI** で自分の ID を取得し、非公開の作業空間を作成します。

```sh
python3 tools/figma_workspace.py init --workspace PRIVATE_DIR --id-from OWN_MANIFEST.json
```

プレースホルダーは実際のパス・対象に置き換えます。Figma に登録するのは `PRIVATE_DIR/manifest.json` だけです。隠し generation を含むフォルダー全体を保管してください。private plugin data は元のプラグイン ID に属します。ID の書き換えは所有権の移行になりません。[ID と移行の詳細](#5-고정-작업공간-등록과-검토-작업-준비)。

## Codex から実行する

Figma Flow のパネルは受動的なビューアです。現在のファイル・ページ・選択・接続状態・最後の結果を表示します。依頼、承認、プロファイル宣言、作業準備、実行、検証は Codex で行います。Figma Flow は対象ファイルで実行セッションごとに一度手動で起動し、Figma Desktop と同じコンピューターで `serve` を維持します。

既存の private workspace を一度だけ設定します。Figma Desktop と同じコンピューターで `serve` を実行します。

```sh
python3 -B tools/figma_control.py enable --workspace PRIVATE_DIR --port 43180
python3 -B tools/figma_workspace.py refresh --workspace PRIVATE_DIR
python3 -B tools/figma_control.py serve --workspace PRIVATE_DIR
```

対象ファイルで Figma Flow を起動します。ビューアを開いたまま[必須の起動確認](#automatic-startup)を通過してから、作業を準備・実行します。

Codex から現在の文脈とプロファイルを読み取ります。

```sh
python3 -B tools/figma_control.py context --workspace PRIVATE_DIR
python3 -B tools/figma_control.py profile get --workspace PRIVATE_DIR
```

アカウント、ファイル、ページ、実行モードを自動で確認します。プランとシートの入力は不要です。既存の閲覧制限は維持し、対象を確認できない場合は編集を保留します。

Codex から登録済みレシピを準備して適用します。次の例は現在の Design ページに 2×2 の auto layout grid を作ります。

```sh
python3 -B tools/figma_workspace.py prepare --workspace PRIVATE_DIR \
  --key design-grid --title 'Grid' --kind native-edit -- \
  --recipe design-grid --file-key FILE --page-id PAGE
python3 -B tools/figma_workspace.py list --workspace PRIVATE_DIR
python3 -B tools/figma_control.py run --workspace PRIVATE_DIR --key design-grid \
  --operation apply --file-key FILE --page-id PAGE \
  --expected-revision CURRENT_REVISION --timeout 120
```

`run` が返す実際の `readback` を確認します。失敗または結果不明の資料を保管します。結果が不確実な場合は、再適用の前に現在値を読み取ります。ビューアには作業・会話の手動代替機能がありません。

<a id="design-operations-ja"></a>

## キャンバスに描く・直す

作りたい画面や直したい所を Codex に伝えると、開いている Figma Design のページで直接作業します。画面、コンポーネントとバリアント、変数とスタイル、プロトタイプ、モーションを扱います。変更のたびにプラグインを開き直す必要はありません。できることと Figma で手作業になることは[機能一覧](figma-capabilities.md)（韓国語、[英語の表](figma-capabilities.generated.md)）にあります。

> 選択したカードの余白を整えて、ボタンの文言を「クラスを予約」に変えて。画像を見て、おかしい所を直して。

Codex はページを読み、方針を決め、ファイルにある変数・スタイル・コンポーネントを探し、文書を検査して適用します。その後、保存した画像を開いて確認し、最大 3 回まで直します。

```sh
# 1. レイヤーと、ファイルのスタイル・変数・コンポーネントを読む（読み取り専用）
python3 -B tools/design_ops.py look --outline --workspace WORKSPACE --file-key FILE_KEY --page-id PAGE_ID
python3 -B tools/design_ops.py look --list styles,variables,components --workspace WORKSPACE --file-key FILE_KEY --page-id PAGE_ID

# 2. 新しく始めるときの材料: 色と文字、コンポーネント、画面
python3 -B tools/design_craft.py theme --brand "#2F6B4F" > THEME.json
python3 -B tools/design_craft.py ops --brand "#2F6B4F" --prefix Shop > THEME_OPS.json
python3 -B tools/design_kit.py build button --brand "#2F6B4F" > BUTTON.json
python3 -B tools/design_patterns.py build settings --brand "#2F6B4F" --width 390 --mode both > SCREEN.json

# 3. Figma を使わない文書の検査と、おおよそのプレビュー
python3 -B tools/design_ops.py check SCREEN.json
python3 -B tools/design_preview.py SCREEN.json --out PREVIEW_DIR --node "Settings, 390" --lint --profile mobile

# 4. 適用し、画像と値を読み直して検査する
python3 -B tools/design_ops.py run SCREEN.json --workspace WORKSPACE --file-key FILE_KEY --page-id PAGE_ID --out-dir ROUND_1
python3 -B tools/design_lint.py lint ROUND_1/inspect.json --profile mobile --theme THEME.json --fix-out FIX.json
```

- **コマンド**: `design_ops.py` は検査・適用・読み取り、`design_craft.py` はブランド色から色・文字・余白の体系を作成、`design_kit.py` は状態を備えたコンポーネント、`design_patterns.py` は画面の作成です。見本の文言は `--content` で置き換えます。`saas-en` などのセット名か JSON ファイルを渡します。`design_preview.py` は Chrome または Chromium で描くおおよその画像で、Figma の描画ではありません。`design_lint.py` はコントラスト・余白・整列・文字の段階を検査します。ポスターのような一枚ものには `--profile graphic` を使います。
- **名前と雰囲気**: 作られる変数とスタイルの名前は `Kit` で始まります（`Kit Color`、`Kit/heading/lg`）。変えるときは、テーマ・コンポーネント・画面のコマンドに同じ `--prefix` を渡します。`--voice` は `plain`、`craft`、`bold`、`soft` から選びます。`--exact-brand` はボタンにブランド色をそのまま使います。モードが一つだけのプラン（Starter）では `--single-mode light` を使います。
- **置く場所**: 座標のない画面とコンポーネントは既存の作業の右側に置かれ、再実行しても移動した場所のままです。場所を自分で決めるときは `--at X,Y` を使います。この場合、既存の画面は避けません。
- **合う画面がないとき**: `list` にない画面や、すでにデザインがあるファイルでは、ひな形を使わず内容から構成します。[手順と例](../skills/figma-flow/references/design-ops.md#맞는-패턴이-없을-때)（韓国語）
- **結果のファイル**: `--out-dir` に画像と `inspect.json`（値）、`refs.json`（レイヤーの名前と ID）、`lists.json`（変数とスタイル）を保存します。端末には件数と要約だけを表示します。
- **上書きした値**: 既存の変数やスタイルを変えると、`updated-existing` に以前の値が出ます。直接書いた値がスタイルや変数の接続を置き換えたときは `style-detached`、`binding-removed` で知らせます。
- **同じ文書をもう一度実行する**: 子を含むすべてのレイヤーに `key` を付け、スタイル・変数・プロパティには `ifExists` を使います。`key` のない子はもう一つ追加されます。文書にないレイヤーは消さずに知らせ、手でコピーしたレイヤーには触れません。
- **チームライブラリ**: `look --list library-variables` は、ファイルで有効にしたチームライブラリの変数とキーを表示します。ライブラリは Figma の Assets パネルで自分で有効にします。変数がないときは `no-library-variables` で知らせます。
- **動画**: ページ直下にあり、動く内容を持つフレームは `look --render NODE_ID --format MP4`（`WEBM`、`GIF`）で保存します。応答は 8 MB までです。大きい動画は Figma で書き出します。
- **小さな修正**: 文言や色のように既存レイヤーの値を少し変えただけなら、結果は `completion.scope: edit` です。読み直した値と画像を確認すれば完了で、開発引き渡し用の検査や文書は作りません。画面とコンポーネントを引き渡すときは、従来の検査がすべて必要です。
- **終了コード**: `0` は完了、`1` は文書の誤りで未送信、`2` は Figma が適用しなかったか、結果が不明です。
- **失敗**: 途中で失敗した変更はすべて元に戻し、原因の位置を `failed.at` に示します。`rollback-conflict` は復元が終わっていない状態です。該当レイヤーを確認してください。実行中に手で直した内容はそのまま残します。削除や統合のように一つずつ戻せない操作は、ほかの変更がないときだけ Figma の取り消しで元に戻し（`undo-used`）、そうでなければ残った操作を知らせます。
- **`uncertain`**: Figma に渡したものの、返事が届いていません。同じ文書を再実行せず、`next` のコマンドで記録を読みます。記録は変更を実行したページにあるので、`next` が示すページを開いておきます。そのページを削除した場合は `if_that_page_was_deleted` のコマンドを使います。それまでそのファイルへの次の書き込みは止まります。`running` は途中で切れた状態で、一部だけ適用された可能性があります。`absent` は計画の期限が過ぎてから有効です。`sessions` の `busy` と `running_plan` で実行中の作業が分かります。
- **途中で止めたコマンド**: `run` は送る前に `plan PLAN_ID` を表示します。コマンドを止めると、Figma がまだ受け取っていない変更は取り下げます。適用済みの変更は `figma_control.py status` の `unreported_plans` に残り、結果を読むまで同じ文書は受け付けません。同じファイルを二つのウィンドウで開いても、書き込みは一つずつ実行します。

```sh
python3 -B tools/design_ops.py look --reconcile PLAN_ID --workspace WORKSPACE --file-key FILE_KEY --page-id PAGE_ID
python3 -B tools/design_ops.py compile SCREEN.json --out PAYLOAD.json
python3 -B tools/figma_control.py plan-run --workspace WORKSPACE --kind design-ops --file-key FILE_KEY --page-id PAGE_ID --payload-file PAYLOAD.json
```

`plan-run` に、書き込み用の `design-ops` と読み取り用の `design-look` が加わりました。`--payload-file` には 12 MiB 以下の通常ファイル、または標準入力の `-` を渡します。シンボリックリンク、パイプ、誰でも書き込めるファイルは拒否します。保存された読み取り結果の画像は `base64: null` です。画像は、応答を待ったコマンドの `--out-dir` にあります。キャンバス作業の結果（`dplan-design-*.json`）とその他の読み取り結果は別々に、それぞれ最新の 128 件まで保存します。

インストールを更新したら `refresh` を実行し、`serve` を再起動してから、プラグインを閉じて同じ **Figma Flow** を一度だけ開き直します。手順が抜けていると、`run` が必要な手順を示します。`setup-status` の `runtime_current` が `false` なら、ワークスペースのプラグインコードがインストール版より古いので、先に `refresh` を実行します。コマンドはインストール先にキャッシュを書き込みません。

検査には模擬の Figma を使っています。実際のファイルでは、フォント・プラン・編集権限によって拒否されることがあります。`applied` はデザインの良さを示すものではないので、画像を確認してください。[要件と確認範囲](../specs/design-operations/spec.md)

### 案の品質検査

`design_quality.py` は、本制作の前に比べる案を検査します。構成の規則は、layout・candidate・state に書いた `surface_kind` に従います。製品・フォーム・表の画面に大きなヒーローは求めません。書かない場合はレイヤーから推定し、手がかりがなければ `marketing` とみなします。仮の文言は標準の検査で `placeholder-copy` 警告になります。新しい批評は `figma-flow-artifact-critique-v3` を使い、`--expert --aesthetic` の警告ごとに対応の理由を書きます。新しい v2 の批評は受け付けません。すでに v2 を記録した案はそのまま有効です。[画面の種類ごとの基準](../skills/figma-flow/references/visual-quality.md)（韓国語）

## 選択した案の本制作とコントラスト

選択済みの1案を **PRODUCTION** ページに作成し、検討時の画像・配置・動作を維持します。レイアウトは `figma-flow-authored-native-production-v1`、`scope: selected-production`、`sourceSelection` を持ちます。`figma-flow-selected-production-change-v1` の変更要求に、選択・検討/本制作レイアウト・グラフ・実際の管理されたユーザー要求と変更の前後値を固定します。対応範囲は許可済みの `contrast` と `sync` です。sync は見た目の再設計を許可しません。

```sh
python3 tools/figma_workspace.py prepare --workspace PRIVATE_DIR --key selected-production \
  --title "Selected production" --project "My project" --kind review -- \
  --selection PROJECT/review/selection.json --layout PROJECT/production/native-layout.json \
  --product-graph PROJECT/production/graph.json --change-request PROJECT/production/change-request.json \
  --file-key FILE
python3 tools/figma_draft.py verify-production --packet ARTIFACTS/packet.json --readback ACTUAL.json
```

ローカル制御の `--operation create` を現在の正確なファイル・ページ・revision で実行します。`ARTIFACTS` は準備結果が返す成果物ディレクトリです。専用の検証で実際の `figma-flow-native-selected-production-readback-v1` と元の固定情報を照合します。作成・検証は新しい選択や承認を作成しません。構造化された `design.json` の取り込みには従来の native-handoff 検査を使います。[入力契約](#selected-rich-production)。

`contrast-unknown` は判定できないという警告であり、低いコントラストを測定したという意味ではありません。固定された画像と対応するグラデーションを合成し、テキスト領域下の全背景ピクセルの最小値を保守的に計算します。未解決の場合は理由と `min_ratio: null` を残します。不透明な背景板を既定の修正として追加しません。選択された画像を保ち、実際の Figma・Web の確認結果を別に記録します。

ローカル HTML の入力根拠は、入れ子・インライン CSS の `@import` と画像・フォントの `url()`、参照ファイルの不在も追跡します。明示した root 外や symlink は辿りません。`requirements-optional.txt` の CSS パーサーを入れ、v1/v2 の結果は v3 として再準備します。CSS cascade 全体、動的スクリプト、外部アセット収集ではありません。[CSS 例](../examples/regression-program/html/css-assets/README.md)。

## 準備済みJSONによるネイティブ編集

`native-edit` は独立したタスク種別で、operation は `read` と `apply` です。正確なファイル・ページ・ノードまたはローカル変数のモード・前後値を `figma-flow-native-edit-plan-v1` に固定し、`prepare --kind native-edit -- --plan PLAN.json` で準備します。実際の Figma API で変更し、任意の JavaScript は評価しません。値や revision が古ければ書き込みを停止します。復元の衝突を保管し、結果不明の書き込みを再試行する前に現在値を読み取ります。グラフへの反映と Web 照合は別途行います。[計画例と制限](#prepared-native-edit)。

## 生成時のテキスト配置を確認する

取り込んだ Web 画面のテキストが Figma でブラウザー計測より広く・高くなった場合、生成段階は文字の削除や文字サイズの縮小を行わず位置だけを調整します。

1. **±4px 以内で収まる場合:** 予想位置から ±4px 以内かつ親・非テキスト境界内で重なりを防ぎます（`inspect-flow` は通過）。
2. **±4px では足りないが境界内に余白がある場合:** 親・非テキスト境界を保ったまま ±4px を超えて重なりを解消します（`text_misaligned` で失敗し、`layout_drifts` に `reason` を記録）。
3. **境界内に余白がない場合:** 境界内で重なり幅を最小にして配置します（`text_overlap` で失敗し `reason` を記録）。

`apply` 受領記録の `layout_drifts`（`reason`）を確認し、次を実行してください。

```sh
python3 -B tools/design_actions.py inspect-flow --graph GRAPH.json --readback READBACK.json --require-text-geometry
```

フィールド定義、`reason` 一覧、対処手順と制限の詳細は [생성 단계의 문구 배치 확인하기](#generation-text-layout) を参照してください。

## モバイルWebカルーセルをキャプチャしてFigmaで再生する

この手順では Computer Use、ブラウザー拡張、startup hook は不要です。キャプチャツールは一時プロファイルの headless Chrome または Chromium を起動し、ログイン中のブラウザープロファイルを再利用しません。対象ページはそのプロファイルからログインせずに開ける必要があります。すでに marketplace からインストール済みなら `plugin add --json` が返した `installedPath` と既存の非公開 workspace を再利用してください。plugin ID や marketplace を追加登録しません。[インストール手順](#初回だけ登録) · [固定 workspace の準備](#5-고정-작업공간-등록과-검토-작업-준비)。

この例では `http://127.0.0.1:8874/` の example.test から四枚の feature rail を390×844で取得します。`features` ID が重複するため、`--first-card` で最初のカード名が `Team Status Overview` の rail を選びます。

```sh
PLUGIN_ROOT="/path/to/repository-or-installedPath"
PROJECT="/path/to/project"
WORKSPACE="/private/path/to/Figma-Flow-Workspace"
CAPTURE="$PROJECT/team-status-390"
SOURCE_URL="http://127.0.0.1:8874/"
FILE_KEY="actual Figma file key"
PAGE_ID="actual Design page ID"

node "$PLUGIN_ROOT/tools/web_carousel_capture.mjs" \
  --url "$SOURCE_URL" --rail '#features ul' \
  --first-card 'Team Status Overview' --id team-status-mobile --out "$CAPTURE" \
  --interval-ms 5000 --width 390 --height 844
python3 -B "$PLUGIN_ROOT/tools/native_edit.py" web-design \
  --graph "$CAPTURE/carousel-graph.json" --file-key "$FILE_KEY" \
  --page-id "$PAGE_ID" --readback-scope screens --out "$PROJECT/carousel-plan.json"
python3 -B "$PLUGIN_ROOT/tools/figma_workspace.py" prepare \
  --workspace "$WORKSPACE" --key team-status \
  --title "Team status carousel" --project "PlanHub" --kind native-edit -- \
  --plan "$PROJECT/carousel-plan.json"
python3 -B "$PLUGIN_ROOT/tools/figma_workspace.py" refresh --workspace "$WORKSPACE"
python3 -B "$PLUGIN_ROOT/tools/figma_workspace.py" list --workspace "$WORKSPACE"
```

`--out` は新しいフォルダーを指定します。Chrome または Chromium、Node、Python を PATH に用意してください。ブラウザーの実行ファイルが既定の場所にない場合は `--chrome /path/to/chrome` を指定します。rail には名前付きの直接のカード要素が2〜16件必要です。`--interval-ms` は実際に測定した自動再生間隔です。個別に取り込む carousel graph ごとに異なる `--id` を指定します。別のページでは最初のカードの正確なタイトルに合わせて `--first-card` を変更します。rail selector が一つに絞れる場合は省略できます。出力には各状態の PNG、`WEB-saas-feature-N.json`、遷移記録、`media.json`、固定素材、`carousel-graph.json` が入ります。Plan を作る前に4枚の PNG と `media.json` を確認してください。素材が取得できない場合や別 origin にある場合は[オフライン素材の対応表](html-asset-map.md)を使います。

`refresh` は準備した作業を既存の workspace plugin に公開します。新しい revision が必要なら同じ Figma Flow を再実行します。Codex が正確な file/page/revision を指定して `apply` と `read` を実行し、実際の readback を保管します。readback はフレームと遷移設定を確認しますが、Figma Present の再生は証明しません。[Codex コマンド](#11-codexで-対話-プロフィール-承認-結果を管理)を参照してください。

Codex が readback を検証した後、Figma の Present 操作で prototype の実際の動作を確認できます。これは Figma Flow パネルで行う操作ではありません。[Codex コマンド](#11-codexで-対話-プロフィール-承認-結果を管理)を参照してください。


## Webのタブ切り替えをキャプチャしてFigmaで再生する

タブを押すと隣のパネルが切り替わる画面も同じ手順で取り込みます。この例はローカルの Devtool ホームを1440×900で開き、**Parallel Worker Handshake**、**Single Queue Pipeline** の順に押して A→B→A を観察します。`--tabs` の直接の子がタブボタンで、`--panel` の表示テキストが状態を区別します。CSS クラスから選択状態を推測しません。

```sh
node "$PLUGIN_ROOT/tools/web_tabs_capture.mjs" \
  --url "http://127.0.0.1:8873/" --tabs .feature-btn-container --panel 'div.font-mono' \
  --click 'Parallel Worker Handshake' --click 'Single Queue Pipeline' \
  --id devtool-tabs-1440 --frame-key devtool-examples --out "$PROJECT/devtool-tabs-1440"
```

パネルが変わらないクリック、他の要素に隠れたタブ、ページがスクロールしたクリックは失敗として止まります。各遷移は出発画面で実際に押したタブフレームを記録します。Figma ではそのタブの上に透明な `Click · 移動先` フレームを置き、即時移動のクリック反応を設定します。タブのレイヤーはそのまま編集できます。観察していないタブの組み合わせは接続しません。Plan、準備、Apply、Read、**プレゼンテーション**はカルーセルと同じです。[入力形式](web-tabs-input.md)

## WebのFAQアコーディオンをキャプチャしてFigmaで再生する

単一展開（`single-collapsible`）の FAQ／アコーディオンも同様に取得できます。次の例はローカルの `example.test` ページを 1440×900 で開き、5つの質問のうち2つ（`What is PlanHub?` と `How do I create my first workspace?`）に7回のクリックを行って 3つの状態（`All closed` と2つの展開状態）および6方向の遷移（`open`・`close`・`switch`）を記録します。

```sh
node "$PLUGIN_ROOT/tools/web_disclosure_capture.mjs" \
  --url "http://127.0.0.1:8874/" --accordion '[data-slot="accordion"]' \
  --click 'What is PlanHub?' --click 'What is PlanHub?' \
  --click 'What is PlanHub?' --click 'How do I create my first workspace?' \
  --click 'How do I create my first workspace?' --click 'How do I create my first workspace?' \
  --click 'What is PlanHub?' \
  --id saas-faq-1440 --frame-key faq --out "$PROJECT/saas-faq-1440"
```

コンパイラと Figma ブリッジは `initialState` から有向グラフ探索（directed traversal）で全状態へ到達できることを要求し、孤立した循環は拒否します。Figma では各開始フレームのトリガー上に透明な `Open · 質問`、`Close · 質問`、`Switch · 質問` のホットスポット（`ON_CLICK` → `NAVIGATE`）を配置し、質問文・回答文・シェブロンベクターは編集可能なまま保ちます。Plan、準備、Apply、Read、**プレゼンテーション**は上記と同じです。[入力形式](web-disclosure-input.md) · [SaaS FAQ 受入記録](../specs/interactive-web/disclosure.md)
## マルチデバイス実装検収と再起動不要の動的プラン

v1 のパネル・制御境界（`editorType: ["figma"]`、Computer Use とホスト hook 不使用）を維持したまま、v2 では Python 3.13 標準ライブラリ製の永続 WebSocket/UDS デーモン（`tools/figma_daemon.py`）、SHA-256 バイナリ保存（`tools/blob_store.py`）、マルチデバイス並行検収と 3 階層デザイン–デバイス比較を利用できます。

```sh
# 1. 永続デーモンを起動（UDS RPC + WebSocket ブリッジ）
python3 -B tools/figma_daemon.py serve --workspace WORKSPACE

# 2. 承認ハッシュ（approval_sha256）を確認してからマルチデバイスマトリックスを実行
python3 -B tools/device_farm.py plan --manifest MATRIX.json
python3 -B tools/device_farm.py run --workspace WORKSPACE --manifest MATRIX.json --approve APPROVAL_SHA256 --out FARM_REPORT.json

# 3. Figma プロトタイプの遷移からプラットフォーム別検収マトリックスを生成
python3 -B tools/prototype_journey.py compile --input FIGMA_DOC.json --out JOURNEY.json
python3 -B tools/prototype_journey.py export-spec --journey JOURNEY.json --platform ios --target-id ios-main --device SIM_UDID --out MATRIX.json

# 4. 3 階層比較・例外免除の永続化・署名レシート検証・スタジオ HTML 生成
python3 -B tools/design_device_diff.py compare --workspace WORKSPACE --figma-json FIGMA_FRAME.json --device-json DEVICE_OBS.json --out DIFF.json
python3 -B tools/design_device_diff.py waive --workspace WORKSPACE --fingerprint FINGERPRINT --status platform-variance --reason REASON
python3 -B tools/design_device_diff.py verify-signoff --workspace WORKSPACE --receipt SIGNOFF.json
python3 -B tools/device_review_studio.py render --report DIFF.json --out REVIEW_STUDIO.html

# 5. ライブトークン変換プレビューと制御ポーリング経由の再起動不要プラン実行
python3 -B tools/live_token_bridge.py diff --before BEFORE_TOKENS.json --after AFTER_TOKENS.json
python3 -B tools/live_token_bridge.py emit --workspace WORKSPACE --tokens AFTER_TOKENS.json
python3 -B tools/figma_control.py plan-run --workspace WORKSPACE --kind fast-read --file-key FILE_KEY --page-id PAGE_ID
```

`figma-bridge/device_overlay.js` は元のデザインフレームを変更せず隣に `[Figma Flow · Device Verify]` オーバーレイを配置し、`figma_control.py serve` 起動中は WebSocket 未接続時でも `/control/poll` 経由で動的プランとスタジオの移動・オーバーレイ操作をそのまま中継します。ループバック／模擬テストの通過だけで実機および Figma Desktop の最終視覚承認に代えることはできません。[マルチデバイス検収仕様](../specs/device-design-verify/spec.md)

## 画面の見方

**過去の UI の記録:** 以下のタスク一覧・操作ボタン・チャット接続は旧パネルの資料です。現在の Figma Flow パネルは状態ビューアです。現在の操作は [Codex の文脈・プロファイル・作業コマンド](#11-codexで-対話-プロフィール-承認-結果を管理)を参照してください。

0.27では `prepare` の `--` 前に `--depends-on FILE --input-record FILE --input-root ROOT` を指定できます。依存 JSON は `task_key`、正確な `revision`、`relation: uses-output`、登録済み `artifact`、`artifact_sha256` を使います。64桁の実値は準備した成果物から取得します。[例と契約](#027에서-준비하고-확인할-범위)を参照してください。資産の種類・状態・全CSS出典・freshnessは一覧情報であり、描画成功ではありません。要求していない曖昧なgapは未解決のまま残します。TEXTラベルと共有main、明示したGroup/Frame/Auto Layoutを使い、scrollはclip付きFrameの宣言を検証します。選択pinはaliasの分割適用を防ぎ、部分markerを保持します。全体pairingには最新full読み取りが必要です。summaryは部分観測です。scopeを固定したserver journalとローカルUI履歴を区別し、秘密を除去した診断exportはnative書き込みを追加しません。[独立Django/PostgreSQLアプリ](../apps/little-hands/README.md)。


状態チャートは現在の各タスクリビジョンの最終観測を集計します。全体の受入完了率ではありません。実行を展開すると要求と結果を追跡でき、タスク別に絞り込めます。実行 ID のない旧履歴は関連付けません。動きを減らす設定では短い展開効果を省きます。

上部の **言語**から **한국어 / English / 日本語**を選びます。元の画面名・実際の値・JSON・ネイティブエラーは翻訳しません。**次の操作**は準備済みタスクから候補を示します。**履歴**では要求・実行・読み取り・検証・失敗を区別します。古い revision の履歴は現在の証拠ではありません。ローカル履歴が保存できない場合もあるため、実際の結果ファイルを保管してください。

![過去のインタラクティブパネルのワークスペース記録](images/panel-workspace.png)

制御接続を使えない場合は手動でタスクを開けます。読み込みは **読み込む・既存ページを開く**、続いて **現在のデザインを読み取る → JSON ファイルを保存**です。検討案は作成後に JSON を保存します。文書読み取りは書き込みません。グラフ同期は変更前後を確認してから明示的に適用します。キャンセルは確認画面を閉じる操作で、開始済みの処理を取り消すものではありません。

![旧パネルのグラフ変更確認の記録](images/panel-graph-diff.png)

キーボードのフォーカス表示、ラベル、状態通知、Figma のライト／ダークテーマに対応します。Tab・Shift+Tab、タブの矢印キー、Enter・Space で操作できます。必要な支援技術や拡大表示の条件は実際の製品で確認してください。

元の Codex チャットへ渡すときは選択と要求のプレビューを確認し、コピーまたは明示的なキュー送信を使います。チャットを開くだけでは送信しません。キューへの追加とエージェントの受信・実行は別です。[チャット接続](#11-작업을-준비한-codex-채팅으로-연결)。

デザイン批評には Damir Sokolovsky の [unslop](https://github.com/heydamir/unslop) を CC BY 4.0 に基づき翻案しています。[出典・ライセンス・UI の公式参考資料](../README.md#라이선스와-참고)。

最初の比較は `examples/native-direction-review/demo.py --out NEW_PROJECT` で例を作り、`--kind review -- --manifest PROJECT/review/directions.json` を準備して `create` を実行します。`design_actions.py verify-native-review` と `status` で確認し、現在のレビューと候補を見せた後に利用者が方向を選びます。構造化された本制作は `--kind import` に検討済み入力・選択・グラフを渡し、[本制作の節](#9-선택한-안을-figma-본제작으로-전달)の2つの native-handoff 検査を使います。選択済みの豊かな案の本制作とは別の経路です。

グラフの往復は対応するトークン・コンポーネント属性と宣言された接続の範囲です。任意の画像や全画面の再設計は含みません。直接編集はグラフへ逆取り込みし、Web を再生成・計測して実際の値を pair します。Figma Flow の隔離ブラウザーは localhost/127.0.0.1 と作業で使う外部ページを自動承認します。他のブラウザーポリシーは変更しません。

更新は旧ソースと作業空間全体を保管してから行います。旧 control `serve` を正常終了し、**新しい installedPath** から起動します。変更タスクを `--replace-expected` で再準備し、workspace を refresh して、古い revision なら同じプラグインを開き直します。新しい実際の JSON で検証し、復元の衝突と利用者の編集を保管します。次の作業の前に、確認した旧インストールと重複した開発登録だけを解除し、実際に読み込まれた runtime の version・implementation・generation を確認します。[更新と復元](#updates) · [置き換えの確認](#install-replacement)。`.nvmrc` と専用 Python 環境を使い、会社 npm は正確な HTTPS URL と scope だけを設定します。npm のロックファイルはコミット済みです。`npm --prefix panel-ui ci --ignore-scripts` で入れると、会社のミラーからも同じバージョンを取得します。認証値や非公開 workspace は Git に入れません。[環境](#environment) · [private 配布](#private-distribution) · [コピー用セットアップ依頼](#setup-prompt)。
