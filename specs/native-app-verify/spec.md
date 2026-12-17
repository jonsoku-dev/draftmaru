# 범용 네이티브 모바일 앱 검수

## 개요

등록된 전용 iOS Simulator 또는 Android Emulator에서 임의의 사용자 네이티브 앱(`.app` / `bundle_id` 또는 `.apk` / `package` + `activity`)을 실행해 화면 스크린샷, 뷰 계층 구조, 텍스트 유실·잘림·화면 이탈·겹침을 검증하고 독립 보고서(`result.json`, `report.html`)를 생성합니다.

Computer Use와 호스트 hook 없이 `xcrun simctl` / `xcodebuild` / `xcrun xcresulttool` 및 `adb` / `uiautomator` / `screencap`만 사용합니다. 물리 USB 실기기 연결과 앱 내 하이브리드 WebView 원격 디버깅은 범위 밖입니다.

## 요구사항

- **REQ-APP-01** — 전용 시뮬레이터/에뮬레이터에서 임의의 사용자 네이티브 앱 지정(`bundle_id`/`.app` 또는 `package`/`.apk`/`activity`)과 바이너리 지문·승인 해시 기반 2단계 실행 게이트를 제공한다.
- **REQ-APP-02** — Android Emulator의 임의 앱에 대해 설치(선택), 큰 글씨(`font_scale`) 전환·복구, `launch`·`open_url`·`tap`·`input_text`·`back`·`wait` 단계, `uiautomator` 뷰 트리 수집과 `screencap` 캡처를 실행한다.
- **REQ-APP-03** — 뷰 트리에서 기대 텍스트·리소스 ID·금지 텍스트, 화면 이탈(`offscreen`)·영역 0(`zero-area`)·잘림(`clipped`)·형제 문구 겹침(`overlap`)을 판정하며, iOS direct 실행처럼 뷰 트리를 관찰하지 못한 단계는 `tree_status: "unobserved"`로 구분하고 트리 단언을 통과 처리하지 않는다.
- **REQ-APP-04** — 실행 결과(`result.json`, 단계 PNG)의 무결성과 트리 판정을 독립적으로 재검증(`verify`)하고, CSP가 적용된 오프라인 HTML 비교 보고서(`report.html`)를 생성한다.
- **REQ-APP-05** — 기능 라우팅(`tools/figma_feature.py`)과 사용자 가이드([docs/guide.md](../../docs/guide.md#native-app-verify))에서 샘플 예약 앱과 사용자 네이티브 앱 검수 경로를 안내한다.

## 인수 조건

- **AC-APP-01** — `--approve` 없는 `run` 호출은 앱 설치·실행·탭 없이 요청 JSON과 SHA-256 승인 해시만 반환하고, 불일치 승인 해시·심볼릭 링크·잘못된 식별자·iOS direct 미지원 조작(`tap` 등)은 실행 전 거부한다.
- **AC-APP-02** — 모의 Android 실행에서 `install`, `--large` `font_scale` 전환·복구, `uiautomator` 셀렉터 좌표 탭, `open_url`, `back`, PNG 검증과 `result.json` 기록이 동작한다.
- **AC-APP-03** — 공통 트리 평가기가 `expect_text` 누락, `forbid_text`, `offscreen`, `zero-area`, `clipped`(말줄임표/플래그/부모 경계 초과), 형제 문구 `overlap`을 검출하고, `nodes=None`일 때 트리 단언을 `tree-unobserved` 실패로 처리한다.
- **AC-APP-04** — 모의 iOS direct(`.app`/`Info.plist` 지문, Dynamic Type 복구)와 iOS XCUITest(`.xcresult` 스크린샷+트리 첨부)를 실행하며, `verify`가 PNG·승인 해시·판정 변조를 거부하고 `report.html`이 CSP·HTML 이스케이프·미관찰 배지를 보존한다.
- **AC-APP-05** — `init` 서브커맨드와 `figma_feature.route`가 기존 `'웹 예약 검수'` 라우팅을 깨뜨리지 않고 `'네이티브 앱 검수'`·모바일 검수 경로를 반환한다.

## 근거 경계

이 디렉터리의 단위·모의 실행 테스트([tests/test_native_app_verify.py](../../tests/test_native_app_verify.py))는 로컬 계약·파싱·판정·보고 로직을 검증합니다. 실제 앱 바이너리의 동작 인수는 사용자가 전용 iOS Simulator 또는 Android Emulator에서 직접 승인해 얻은 `result.json`과 단계별 PNG로 별도 확인합니다. [정본 그래프](graph.json)
