# Figma Design 프로필 자동 인식

등록된 플러그인이 열린 파일에서 계정·파일·페이지·편집기·모드를 자동으로 읽는다. 사용자는 Codex나 패널에 플랜·좌석을 입력하지 않고 작업을 요청한다. [릴레이 계약](../codex-relay/spec.md) · [요구사항과 검사](graph.json) · [실행 정책](../../library/figma-profile/policy.json) · [제품 범위](../../CONSTITUTION.md)

## 관측과 로컬 정보

| 데이터 | 출처 | 처리 |
|---|---|---|
| 사용자 ID·이름 | `currentUser`와 manifest의 `currentuser` 권한 | 사용자 ID로 설정을 구분한다. 이름은 표시용이다. |
| 파일 키·이름과 페이지 ID·이름 | 현재 열린 Design 파일·페이지 | 파일 키와 페이지 ID를 작업 범위와 대조한다. |
| 편집기·모드·Plugin API 버전·플러그인 ID | 실행 중인 Figma Plugin API | Design 기본 모드를 확인한다. |
| 플러그인 버전·발행 세대·구현 해시·실행 명령·언어 | 등록된 런타임과 패널 | 관측 당시 실행 환경을 기록한다. |
| 플랜·좌석 | 같은 사용자와 파일에 남은 유효한 설정 | 기록이 없으면 두 값 모두 `unknown`이다. |

Figma가 공개한 User 객체에는 플랜, 청구 상태, 좌석과 파일 쓰기 권한 필드가 없다. 사용자 ID는 설정을 구분하는 데 쓴다. 이름·사진·색상·세션 ID로 사용 권한을 추정하지 않는다. [Figma User](https://developers.figma.com/docs/plugins/api/User/) · [Figma clientStorage](https://developers.figma.com/docs/plugins/api/figma-clientStorage/) · [Plugin API 타입](https://github.com/figma/plugin-typings/blob/master/plugin-api.d.ts)

플러그인 ID별로 격리된 `figma.clientStorage`에서 사용자 ID와 파일 키를 함께 사용한다. 이전 버전에서 사용자가 각각 지정하거나 ‘모름’으로 확인한 플랜·좌석은 해당 파일에서만 복원한다. 기존 사용자 입력과 자동 관측은 각각 별도 키에 저장한다. 자동 인식은 관측값과 관측 시각만 갱신하며 `:settings`나 `confirmedAt`을 만들지 않는다. 프로필은 정본 디자인 graph, 캔버스, 채팅, 실행 이력에 복사하지 않는다.

## 실행 판정

1. 첫 실행에 계정 정보가 늦으면 잠시 기다렸다가 다시 읽는다. 사용자 ID, 파일 키, 페이지 ID 중 하나라도 없으면 편집을 보류한다. 릴레이는 계정이 나타나거나 조회가 복구되면 자동으로 다시 평가한다.
2. 로컬 설정을 읽었을 때 `undefined`만 기록 없음으로 처리한다. 이 경우 Design 기본 모드에서 자동으로 준비된다. 저장소 오류, 잘못된 값, 지원하지 않는 버전은 기존 편집 가능 상태를 무효화한다. 세션에만 남은 설정으로는 편집을 허용하지 않는다.
3. `designRead`는 현재 편집기에서 읽을 수 있는 작업에 적용한다. `designEdit`는 Design 기본 모드에서 프로필이 확인되고 좌석이 `unknown` 또는 `full`일 때만 제작 요청을 허용한다. 기존 `view`, `collab`, `dev` 제한은 유지한다.
4. 편집을 전달하기 전에 설정을 다시 읽고, 실행 시작 응답 후에도 계정과 현재 범위를 확인한다. 계정·파일·모드가 바뀌면 기존 요청을 중단한다. 실제 편집에는 서명된 작업, 대상 파일·페이지, 현재 revision, 승인 범위와 Figma 권한이 모두 적용된다.
5. `devHandoff`는 기존 설정과 관측에 따른 안내다. `devInspect`는 실제 `dev/inspect`에서만 활성화한다. Design에서 좌석 정보가 다른 편집기 기능을 활성화하지 않는다.

호환 필드 `needsSetup`과 `profile_confirmed`는 자동 인식의 준비 상태를 나타낸다. 미확인 시 `setup-status`는 해당 세션을 대상으로 읽기 전용 `inspect-profile` 진단을 반환한다. 승인된 로컬 제한의 관리 경로는 자동 인식 중 호출하지 않는다.

## 인수 기준

| ID | Figma Design에서 확인할 동작 |
|---|---|
| PROFILE-01 | 빈 저장소에서 계정과 파일이 확인되면 입력 화면 없이 서명된 디자인 작업을 요청한다. 확인 기록을 임의로 생성하지 않는다. |
| PROFILE-02 | 제한이 있는 파일을 다시 열면 기존 제한을 적용한다. 다른 계정·파일로 제한을 옮기지 않는다. 손상된 설정이나 저장소 오류가 있으면 읽기만 허용한다. |
| PROFILE-03 | 계정이 바뀌거나 다른 창에서 읽기 전용으로 바꾸면 편집 전달을 중단한다. 프로필 미확인 상태에서도 읽기 작업과 현재 상태를 확인할 수 있다. |
| PROFILE-04 | 플랜·좌석만으로 편집기 모드와 유료 권한을 추정하지 않는다. 발행된 manifest, 정책, UI 빌드, 실제 Figma 동작을 각각 확인한다. |
