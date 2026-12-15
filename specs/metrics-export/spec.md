# PC 로컬 메트릭 노출 및 외부 수집 연계

Figma Flow의 PC 로컬 메트릭, 재작업 진단, 선택형 외부 연계 계약을 정의한다. 사용자 PC의 `figma_control.py` 허브와 `tools/metrics/` 어댑터가 수집·저장·전송을 처리한다. Figma 플러그인은 `networkAccess.allowedDomains: ["none"]`과 수동 뷰어 원칙을 따른다. [기능 그래프](graph.json)

## 범위와 설계 원칙

- **로컬 저장 기본값.** 작업 실행과 품질 이벤트를 작업공간의 크기 제한 저널에 저장한다. Pull과 외부 전송은 각각 명시적으로 설정한다. 기존 `enabled: false`는 존중하며, 비활성 상태에서는 `NullRecorder`가 동작한다.
- **양방향 어댑터(Ports & Adapters):** 수집 소스(`operations`, `live_changes`, `workspace`, `quality`, `benchmark`), Pull 포맷(`prometheus`, `json`), Push 싱크(`http-json`, `otlp-http`, `jsonl-file`, `statsd-udp`)가 각각 독립 포트(`SourceAdapter`, `PullAdapter`, `PushSinkAdapter`)를 구현한다.
- **Computer Use 없는 Headless 운영:** `figma_control.py metrics` CLI로 설정·테스트·스냅샷·즉시 플러시(`flush`)·진단(`doctor`)·준비 대기(`watch --until-ready`)를 비대화형 JSON/NDJSON으로 수행하고, `figma_flow_plugin_online`·`figma_flow_plugin_last_seen_age_seconds`·`figma_flow_plugin_runtime_current`·`figma_flow_uncertain_operations`·`figma_flow_active_operation_age_seconds`·`figma_flow_profile_needs_setup` 실시간 게이지로 플러그인 상태를 원격·헤드리스 환경에서도 판별한다.

## 요구사항

- `REQ-METRIC-01` — 기본 설정과 명시적 비활성 설정에서 기존 `/control/*` 엔드포인트·`readiness()`의 동작을 유지한다. Pull 노출은 별도로 활성화한다.
- `REQ-METRIC-02` — 소스 어댑터, Pull 어댑터, Push 싱크 어댑터를 레지스트리 포트로 분리해 새 외부 수집기나 소스를 코어 수정 없이 확장할 수 있다.
- `REQ-METRIC-03` — PC별 로컬 계층 설정(`~/.config/figma-flow/metrics.json` 기본값 + `$WORKSPACE/metrics.json` 우선 덮어쓰기)을 `0600` 소유자 전용 권한과 환경변수/파일 비밀키 참조(`${ENV_VAR}`, `file:/path`)로 관리하고 동적으로 재적용한다.
- `REQ-METRIC-04` — 장애 격리(Fail-open)된 싱크별 bounded 큐·재시도·서킷브레이커로 외부 API 장애나 타임아웃이 Figma 제어 흐름을 지연·차단하지 않게 한다.
- `REQ-METRIC-05` — Computer Use 없이 CLI(`init`, `enable`, `disable`, `add-sink`, `test`, `snapshot`, `flush`, `doctor`, `watch`)와 기능 라우터(`figma_feature.py`), 실시간 게이지로 플러그인 연결·런타임 일치·차단 상태를 진단하고 대기한다.
- `REQ-METRIC-06` — 사용자가 시작·종료한 한 구간의 수동 진단 리포트(`figma-flow-feedback-v1`)를 실행 중인 `serve`의 `/metrics/json` 누적값 차이로 만든다. 공유 필드는 허용 목록으로 제한하고, 내보낼 때마다 새 `report_id`(UUIDv4)를 발급하며, 제출은 사용자가 지정한 목적지로 명시적으로 실행할 때만 한다. 새 기본 전송·백그라운드 공유는 추가하지 않는다.
- `REQ-METRIC-07` — 서로 다른 설정 계층에서도 명시적 중지를 존중하며 작업·품질 집계를 기본으로 로컬에 저장한다. 파일·페이지 ID, 수락된 결과의 화면과 레이어 이름·치수·표시 텍스트를 제한된 로컬 문맥으로 보존하고 탐지한 비밀값을 가린다. 작업공간별 Slack Incoming Webhook과 REST 목적지는 비밀 참조로 설정하고, 검증된 집계 리포트를 명시적으로 전송한다.
- `REQ-METRIC-08` — 수락된 실제 작업 결과가 제공하는 유효 범위·누락·대체 렌더링·실행 확인 증거에서 재작업 신호를 집계한다. 버전별 관측과 재현 검사 후보를 제공해 같은 문제를 다음 검수에서 확인할 수 있게 한다.

## 인수 조건

- `AC-METRIC-01` — 기본 설정, 명시적 비활성 및 Pull 비활성 상태에서 `/metrics`와 `/metrics/json`은 `404`를 반환한다. `readiness()` 및 `/control/*` 스냅샷과 호환된다.
- `AC-METRIC-02` — `strict`(기본)·`hashed`·`scoped` 프라이버시 모드에 따라 `file_key`·`page_id`·`task_key`·`user_id` 및 토큰/홈 경로를 차단·해시·허용하며, 비밀키 원문은 진단·테스트·오류 응답에 절대 노출하지 않는다.
- `AC-METRIC-03` — Pull 어댑터(`prometheus`, `json`)가 `control-token`, `bearer-secret`, `none` 인증 정책을 따르고 실시간 헤드리스 게이지와 카운터/히스토그램을 렌더링한다.
- `AC-METRIC-04` — Push 싱크 어댑터(`http-json` 매핑 포함, `otlp-http`, `jsonl-file` 회전, `statsd-udp` DogStatsD 태그 포함)가 `include_sources`/`exclude_metrics` 라우팅 및 HTTPS 강제(localhost 예외)를 준수해 전송한다.
- `AC-METRIC-05` — 외부 수집기가 다운·느림 상태이거나 큐가 가득 차도 제어 `poll`/`result`는 정상 성공하며 `figma_flow_metrics_queue_dropped_total`·`sink_health`에 상태가 기록된다.
- `AC-METRIC-06` — `metrics doctor`·`watch --until-ready`·`flush`·`snapshot`·`test`와 `POST /metrics/ingest`·`POST /metrics/flush`가 `serve` 온라인·오프라인 정책에 따라 동작하고, 읽기 전용 게이지 수집이 작업공간 파일을 변경하지 않는다.
- `AC-METRIC-07` — `metrics feedback-start`·`feedback-end`는 같은 `serve` 프로세스(`instance`)의 시작·종료 차이만 집계하고, 재시작은 `interval: process_restart`, 카운터 감소는 `counter_reset`으로 표시하며 이때 작업·변경·전송 수치를 넣지 않는다. 오프라인 허브의 0값으로 대체하지 않는다. 리포트에는 스키마·플러그인 ID와 버전·`report_id`·`period`(`start`, `end_exclusive`: UTC `YYYY-MM-DDTHH:MM:SSZ` 또는 소수 6자리 `YYYY-MM-DDTHH:MM:SS.ffffffZ`. 내보내기는 각 스냅샷의 카운터 판독 시각을 소수 6자리로 그대로 쓰고 1초 보정을 더하지 않으므로 연속 구간이 겹치지 않으며, 시작과 끝이 같은 시각이면 거절한다)·`interval`·작업별 결과 건수와 `queue_ms`/`plugin_ms`/`e2e_ms` 누적 히스토그램, 선택형 `os_family`(`--include-os`), 변경 종류·감지 공백, 로컬 전송 상태 집계만 들어가며 파일·페이지·작업 키, 싱크 ID, 경로, 토큰, 자유 문자열은 들어가지 않는다. `metrics.feedback.validate_report`가 수집기와 같은 기준으로 검증하고, `feedback-preview`는 파일의 정확한 바이트를 출력하며, `feedback-submit`은 그 바이트를 그대로 보내고 429·5xx·네트워크 오류에서 같은 `report_id`와 본문으로 재시도하며 409는 재시도하지 않고 리다이렉트를 따르지 않는다. 내보낸 형식과 다른 바이트의 파일은 미리보기·제출을 거절한다. 실시간 변경과 감지 공백은 저널에 새로 저장한 행마다 한 번 집계한다. 한 배치에서 함께 발생한 `connection_restarted`, `cursor_epoch_changed`, `listener_unavailable`, `session_rollover`, `native_overflow`는 각 원인으로 집계하며 기존 `unavailable` 리포트도 읽을 수 있다.

- `AC-METRIC-08` — 설정 없이도 Figma 작업 결과의 허용된 이벤트가 작업공간의 소유자 전용 저널에 남는다. 순환 저장과 장애 격리는 기존 제어 동작을 보존한다. 명시적 비활성 설정을 적용하면 새 기록이 생기지 않으며, 조회하면 기존 저널의 바이트가 보존된다.
- `AC-METRIC-09` — Slack·REST 목적지는 이름별로 저장·조회·삭제할 수 있다. 전송 미리보기는 네트워크를 사용하지 않는다. 명시적 전송은 Slack에 고정 집계 요약, REST에 검증한 리포트의 원본 바이트와 동일한 재시도 키를 전달한다. 결과에는 비밀 참조값이나 목적지 URL을 표시하지 않는다.
- `AC-METRIC-10` — 같은 Figma 결과를 다시 받더라도 한 번만 집계한다. 재작업률은 확인된 결과로 계산하고 미확인 건수는 따로 표시한다. 같은 증거가 두 번 이상 나타나면 저장소의 합성 fixture와 검사에 연결하고, 후보 보고서를 읽기 전용으로 생성한다.
- `AC-METRIC-11` — 수락된 작업의 파일·페이지 ID와 읽기 결과의 화면·레이어 이름, 치수, 텍스트를 제한된 로컬 문맥으로 보존한다. 제어 토큰과 탐지된 자격 증명은 쓰기 전에 가린다. 문맥 정리는 작업공간과 메트릭 허브의 잠금 밖에서 수행한다. 이전 형식의 로컬 행을 읽을 수 있고, 기존 집계 리포트와 이름으로 설정한 외부 전달에는 로컬 문맥을 포함하지 않는다.

### 수동 진단 리포트 사용 순서

```sh
python3 -B tools/figma_control.py metrics set-pull --workspace "$WORKSPACE" --enabled true --auth control-token --format json
python3 -B tools/figma_control.py metrics feedback-start --workspace "$WORKSPACE" --out "$REPORT_DIR/start.json"
# Figma에서 재현할 작업을 실행한다.
python3 -B tools/figma_control.py metrics feedback-end --workspace "$WORKSPACE" --start "$REPORT_DIR/start.json" --out "$REPORT_DIR/report.json"
python3 -B tools/figma_control.py metrics feedback-preview --report "$REPORT_DIR/report.json"
python3 -B tools/figma_control.py metrics feedback-submit --report "$REPORT_DIR/report.json" --url "$COLLECTOR_URL" --header 'Authorization=Bearer ${FEEDBACK_TOKEN}'
```

`start.json`에는 허용 목록으로 접은 누적값, 프로세스 `instance`, 실행 중인 허브가 시작 시 읽은 `plugin_version`만 저장하며 공유하지 않는다. 시작 파일은 소유자 전용·크기 제한·허용 목록 검증을 통과해야 하고, 결과 파일은 동시 실행에서도 기존 파일을 덮어쓰지 않는다. 리포트의 `plugin_version`은 CLI 설치본이 아니라 `/metrics/json`의 실행 중 허브 버전이다. CLI 오류는 종료 코드 2와 `{"error": ...}`로 로컬 serve 미실행, 재시작 필요, 덮어쓰기 거절, 잘못된 리포트처럼 조치 가능한 문구를 출력하고, 제출 실패는 `timeout`·`bad_http_response`·`connection_failed` 범주와 `failed_attempts`만 보고한다. `figma_flow_operation_queue_ms`·`figma_flow_operation_plugin_ms`에는 결과별 행을 정확히 나누기 위해 `state` 라벨이 있다.

## FR-001

구간 보고서의 페이지 ID 차단은 생성 시각에 의존하지 않는다. UTC 12시 13분에도 정상적인 타임스탬프가 있는 허용 목록 리포트는 통과해야 하고, 같은 시각에 페이지 ID를 추가하면 거절해야 한다.
