# 전달 항목별 구현과 검증

2026-12-15에 측정한 29개 항목의 결과다. [사용자 문서](../../docs/guide.md#platform-review)를 함께 사용한다.

## 판정 기준

2026-12-15에 같은 전용 Design 파일의 새 페이지 두 곳을 확인했다. 구현 완료 28개, 부분 구현 1개, 미구현 0개다. 검증은 실측 28개, 모의만 0개, 차단 1개로 나눴다. 각각 항목별 한 번만 센다. 실측은 해당 행에 적힌 관찰 범위다. 차단은 일부 관찰이 있어도 핵심 동작을 끝까지 확인하지 못한 경우다. 전체 인수는 보류다.

호스트는 component.tools, 브리지는 component.bridge, 패널은 component.panel이다. 경로는 각각 tools, figma-bridge, panel-ui/src 기준이다. 모든 행은 [사용자 안내](../../docs/guide.md#platform-review)에 연결된다.

회귀 검사는 tests 아래 A platform_contract.py와 platform_receiver.cjs, B test_platform_native.cjs, C test_component_lab.cjs, D test_platform_design.py, E test_platform_setup.py, F test_design_evidence.py, G test_platform_panel.cjs, H test_binding_replay.cjs, I test_review_replay.py, J reproduce_reactions.cjs와 reproduce_condition_defaults.cjs, K test_setup_continuity.py와 test_figma_control.py 및 test_plugin_startup.py다.

| 항목 | 구현 | 검증 | 소유자와 구현 | 회귀 및 이번 관찰 | 한계와 재개 조건 |
|---|---|---|---|---|---|
| VAR-01 | 구현 완료 | 실측 | 호스트 native_edit.py · 브리지 design_adoption.js | A·B. 기존 메인에 처음 연결한 변수 13개와 58개 속성을 다시 읽었다. 두 번째 적용에서 새 변수 0개, 같은 컬렉션·변수 ID 유지. | 선언한 페이지와 메인만 대상이다. 별도 예외 보존은 B에서 검사했다. |
| VAR-02 | 구현 완료 | 실측 | 브리지 component_lab.js · 호스트 design_evidence.py | B·C·F. 스타일 해석 직후 생성 0개와 연결 보류를 확인했다. 두 번째 페이지에서 별도 승인 후 13개 변수와 56개 연결을 읽었다. | 스타일 해석과 실제 생성·바인딩을 따로 판정한다. |
| VAR-03 | 구현 완료 | 실측 | 호스트 design_adoption.py · component_lab.py | D. 고정 코드에서 만든 DTCG 색상·숫자와 별칭을 적용하고 실제 해석값을 확인했다. 잘못된 타입과 순환은 적용 전에 거부한다. | 불투명 sRGB, 숫자 및 px 범위다. 이번 파일은 Light만 허용했다. |
| VAR-04 | 구현 완료 | 차단 | 브리지 design_adoption.js | B·H. 실제 두 번째 모드 생성 시 Figma가 Limited to 1 modes only로 거부했다. 다시 읽어 컬렉션과 변수 0개를 확인했다. Light에서 배경·표면·문자·높이·반경·간격을 확인했다. | 소유자가 현재 요금제의 한 모드 제한을 확인했다. 다른 파일이나 팀은 찾지 않았다. 두 모드의 프레임별 전환과 형제·예외 보존은 모의 검사만 통과했다. |
| VAR-05 | 구현 완료 | 실측 | 호스트 design_adoption.py · 가이드의 속성 표 | D. 잘못된 cornerRadius 입력의 안내를 검사하고 borderRadius로 연결한 실제 반경 8 → 12 → 8을 읽었다. | 네 모서리가 다른 경우는 지원 대상 밖이다. |
| VAR-06 | 구현 완료 | 실측 | 호스트 figma_feature.py · figma-plugin-setup | 변수 요청을 등록된 native-edit로 처리했다. 누락된 매니페스트는 기존 등록에서 다시 연결했다. | 추가 SDK 플러그인을 만들지 않았다. 과거 작업·인증 상태의 복구를 의미하지 않는다. |
| PROTO-01 | 구현 완료 | 실측 | 호스트 web_design.py · 브리지 web_design.js | A·I. 두 보드에 클릭 2개씩, 두 번째에만 이동 드래그 2개다. 재적용 후 같은 프레임과 시작점이다. Present에서 클릭과 긴 드래그 왕복을 확인했다. | 짧은 드래그는 전환되지 않았다. 불투명도 0%로 되돌린 뒤 긴 동작으로 재확인했다. |
| PROTO-02 | 구현 완료 | 실측 | 브리지 design_adoption.js | B·J. 기존 대기 화면에 기록 바로 가기를 넣고 재적용 시 changed가 false였다. 동일한 시작점과 프레임을 유지했다. | 다른 동작 유지와 충돌 거부는 모의 검사도 사용했다. |
| PROTO-03 | 구현 완료 | 실측 | 호스트 design_adoption.py · 브리지 design_adoption.js | A·B. 참고 보드에 조작을 요구하지 않았다. 대기에서 기록으로 이동, 취소, 승인, 조건별 목적지를 실제 확인했다. | 명시한 기존 프레임과 컨트롤만 편집한다. |
| PROTO-04 | 구현 완료 | 실측 | 호스트 web_design.py · 브리지 web_design.js | A·I. 공백·한글 식별자는 준비에서 거부했다. 영문 고정 키와 한글 표시명을 함께 입력한 실제 보드를 확인했다. | 키의 첫 글자는 ASCII 영숫자다. |
| PROTO-05 | 부분 구현 | 실측 | 브리지 component_lab.js · design_adoption.js | B·C·J. OVERLAY, CLOSE, CHANGE_TO와 SET_VARIABLE을 실행했다. CONDITIONAL 양쪽의 초기 캡처는 실패 후 남은 반응으로 분류했다. 정상 적용한 별도 노드의 저장과 재사용은 확인했다. 외부 클릭 기본값과 Desktop에서 켠 뒤의 차이도 읽었다. | 외부 클릭은 Desktop에서 직접 설정한다. 닫은 뒤 상세 화면 복귀를 확인했으나 호출 버튼으로 키보드 초점을 강제하거나 보장하지 않는다. |
| PROTO-06 | 구현 완료 | 실측 | 브리지 workspace_host.js · design_adoption.js | B·J. 루트에서 Present를 열고 검토 대기 → 상세 → 취소 → 재승인 → 승인 기록 → 대기로 돌아왔다. 저장 6개와 실제 실행을 분리했다. | 자식 핫스폿으로 시작하지 않는다. 링크만으로 재생 성공을 선언하지 않는다. |
| PROTO-07 | 구현 완료 | 실측 | 브리지 component_lab.js · 사용자 가이드 | C. 작성한 주석과 화면 상태를 읽고 Present에서 상태 전환과 PUSH 목적지를 확인했다. | 오디오·Smart Animate의 실재생과 앱의 영구 저장은 검증하지 않았다. |
| COMP-01 | 구현 완료 | 실측 | 브리지 component_lab.js | C. 별도 보드 메인 55개, 인스턴스 54개와 중첩 23개의 연결을 다시 읽었다. Field와 TableRow의 내부 연결도 확인했다. | 첫 시도의 시작점 중복 실패는 보존했다. 숫자는 두 번째 전용 페이지 기준이다. |
| COMP-02 | 구현 완료 | 실측 | 호스트 component_lab.py · examples/platform-design/astryx.json | C. 고정된 두 코드 파일의 값·Button 속성과 해석한 배치를 구분했다. 실제 AppShell·SideNav 인스턴스와 Dialog를 확인했다. | Button 이외의 배치·타이포·업무 흐름은 명시적 대체 매핑이다. 임의의 React 구조를 자동 변환하지 않는다. |
| COMP-03 | 구현 완료 | 실측 | 브리지 component_lab.js | C. Help는 오류 상태만 참이다. 두 번째 표에서만 Selected가 참이고 Column이 거짓이다. Present에서 기본·초점·오류·비활성과 체크·라디오를 확인했다. | 폼은 편집 가능한 상태 예제다. 실제 입력 검증이나 업무 처리 기능은 없다. |
| COMP-04 | 구현 완료 | 실측 | 호스트 component_lab.py · 브리지 design_adoption.js | D. Astryx 7f9f07b7의 고정 원본에서 한 색상을 바꿔 코드 → 별칭 → 메인과 인스턴스의 값 변경 및 복구를 세 번 읽었다. | 검토한 단일 색상 변경을 적용한다. 자동 코드 역수정은 지원 범위 밖이다. |
| COMP-05 | 구현 완료 | 실측 | 브리지 component_lab.js · design_adoption.js | C·H. Button 4종 × 3크기 × 3상태를 읽었다. 별도 전파 시험에서 메인 1개와 중첩 포함 인스턴스 11개의 높이 32 → 36 → 32와 반경 8 → 12 → 8을 확인했다. | 36개 조합 모두의 값을 변경한 시험은 아니다. |
| RUN-01 | 구현 완료 | 실측 | 호스트 figma_control.py · figma-plugin-setup | E·K. 기존 ID를 유지하고 작업을 보존했다. 패널을 닫자 서버가 살아 있어도 awaiting-runtime과 reopen-same-plugin이 반환됐다. | 등록 복구는 Desktop에서 한 번 수행했다. 사용자 기본 Codex 설치의 복구는 이번 격리 시험에 포함되지 않는다. |
| RUN-02 | 구현 완료 | 실측 | 호스트 figma_control.py · plugin_startup.py | K. 준비 후 자동 갱신과 같은 등록의 재연결을 확인했다. 기대·관찰 세대가 일치한 뒤 읽었다. | 세대 교체 중의 경합은 모의 검사도 사용했다. 응답이 없으면 쓰지 않는다. |
| RUN-03 | 구현 완료 | 실측 | 호스트 figma_control.py | D·K. 없는 키와 잘못된 리비전은 서로 다른 진단과 종료 코드 2를 반환했다. 과거 리비전의 증거 재발행도 거부됐다. | 구체적인 리비전은 비공개 조회에서만 확인한다. 교체는 현재 값의 명시적 승인 후에 한다. |
| RUN-04 | 구현 완료 | 실측 | 호스트 figma_control.py · 사용자 가이드 | D·K. 직접 새 시험 페이지를 선택했다. 다른 페이지로 지정한 명령은 종료 코드 2였다. 선택한 페이지 이름과 ID를 서명된 읽기로 다시 확인했다. | 한 번의 수동 페이지 추가·선택 경로다. 페이지 이름만으로 쓰기를 허용하지 않는다. |
| RUN-05 | 구현 완료 | 실측 | 호스트 plugin_startup.py · 설치 진입점 | E·K. 설치본을 -B로 실행하고 실제 보관본과 파일을 비교했다. 생성 캐시와 배포 파일 변조의 별도 거부는 모의 검사로 확인했다. | 한쪽이라도 차이가 있으면 확인 전까지 시작을 보류한다. |
| RUN-06 | 구현 완료 | 실측 | 호스트 figma_control.py · design_evidence.py | D·F·G. 실제 서명 쓰기와 그 뒤 읽기의 리비전·대상·시각·지문을 묶었다. 패널에서 세 플랫폼 통과 기록과 다음 검토 단계를 확인했다. | 설치형 명령을 직접 검증했다. 새 사용자의 자연어 대화 전 과정은 별도 사용성 시험이 필요하다. |
| EVID-01 | 구현 완료 | 실측 | 호스트 design_evidence.py | F. 실제 두 보드의 화면 6개와 차이 14건을 분류했다. 위치·폭 맞춤·줄바꿈·잘림 후보·겹침 분기에는 모의 입력도 사용했다. | 좌표 차이만으로 화면 결함을 단정하지 않는다. 육안 검토가 필요하다. |
| EVID-02 | 구현 완료 | 실측 | 호스트 design_evidence.py · platform_report.py | F. 생성과 연결, 메인과 중첩, 실제 값, 저장과 재생, 결함 및 누락을 분리했다. 두 모드가 막혀 전체 승인으로 집계하지 않았다. | 명령의 성공만으로 사용자 인수나 출시를 선언하지 않는다. |
| EVID-03 | 구현 완료 | 실측 | 호스트 platform_design.py · design_evidence.py | D·F. 직접 작성한 기획, 네이티브 캡처, 실제 읽기와 Present를 구분했다. 패널의 세 결과 지문은 별도 복구 실행과 일치했다. | 클릭·드래그 계약에는 시험 입력을 사용했다. 실제 웹 서비스 관찰로 집계하지 않았다. |
| EVID-04 | 구현 완료 | 실측 | 사용자 가이드 · 패널 RelayViewer.jsx | G. 요청문, 와이어프레임 승인, 검토 화면, 실제 패널과 Present 순서를 비공개 보고서에서 따라갈 수 있다. | 실물 휴대폰은 실행하지 않았다. 소유자가 iOS Simulator와 Android Emulator 결과로 갈음하기로 했다. 사람의 디자인 승인은 별도다. |
| EVID-05 | 구현 완료 | 실측 | 호스트 platform_verify.py · 등록된 중계 경로 | 기존 등록에서 서명 명령으로 제작·읽기와 비교를 실행했다. 실제 앱 검수는 MCP·XCUITest·ADB를 사용했다. | 이번 Desktop 등록·재생 조작과 캡처에는 UI 자동화를 사용했다. 호스트 자동화 오류를 제품 오류로 합산하지 않았다. |

## 이번 Design 및 Present 실측

PROTO-05의 취소 후 초점은 상세 컨테이너에 남았다. 2026-12-15에 확인한 Figma Plugin API의 [Reaction](https://developers.figma.com/docs/plugins/api/Reaction/)은 트리거와 동작 목록을 받는다. [Action의 타입 정의와 CLOSE 항목](https://developers.figma.com/docs/plugins/api/Action/)에서 CLOSE는 맨 위 오버레이를 닫으며 초점 대상을 받지 않는다. NODE의 이동 방식에도 호출 버튼으로 초점을 돌리는 동작이 없다. [figma.ui](https://developers.figma.com/docs/plugins/api/figma-ui/)는 플러그인 창을 다룬다. 공개 API에서 Present의 키보드 초점을 지정하는 수단을 찾지 못해 부분 구현을 유지한다. [FrameNode의 overlayBackgroundInteraction](https://developers.figma.com/docs/plugins/api/FrameNode/)은 읽기 전용이다.

빈 페이지에서 생성한 메인과 소비자를 재발견했을 때 변수와 컬렉션은 없었다. 첫 모드 추가 실패 후 잔여 데이터가 없는지 확인하고 Light만 별도 계획으로 적용했다. 메인과 11개 소비자의 색상이 #0064E0 → #0171E3 → #0064E0으로 변했다. 변경 중에는 최초 계획과 달라 pending이었다. TableRow와 인스턴스 네 개의 간격도 24 → 20 → 24로 복구했다.

별도 페이지의 예약 화면은 21개 프레임, 연결된 인스턴스 21개와 필드 189개다. 웹 금액 크기를 직접 수정한 뒤 승인 39, 현재 41, 후보 39의 충돌로 쓰기가 중단되고 41이 유지됐다. 시험 편집을 원복한 뒤 세 플랫폼 공통 강조색을 변경하고 iOS 금액만 42에서 49로 변경했다. 나머지는 39를 유지했다. 원복 뒤 전체 필드와 인스턴스를 다시 대조했다. 세 Present 경로의 취소 후 확정 금액도 160,000원이었다.

## 세 플랫폼의 실측

같은 BOOK-1 기획(d9281de3)에 대해 2026-12-15 로컬 검수기 지문 cae092c0cc52로 큰 글씨 7단계를 실행했다. web은 전용 MCP의 Chrome 159, iOS는 Xcode 27.3과 iOS 27.3 시뮬레이터, Android는 API 36 전용 에뮬레이터와 별도 SDK였다. 이 버전들은 실측 환경이다. 세 플랫폼 각각 정상 7단계 및 복구 7단계가 통과했다. 가격 결함은 1박의 네 단계에만 amount 실패, 폭 결함은 일곱 단계 모두 clipped 실패였다. 웹은 DOM 크기, 모바일은 표시 영역과 글줄 높이의 비율로 판단했으며 저장된 마지막 화면에서 직접 숫자를 확인했다. 모바일 검사는 이 예제의 글꼴과 금액에 국한한다.

비공개 비교 화면 4개에는 각각 21장씩 들어간다. 실제 고객 앱, 결제와 실물 휴대폰은 검증하지 않았다. 실제 Figma 검수는 위에서 별도로 다뤘다.
