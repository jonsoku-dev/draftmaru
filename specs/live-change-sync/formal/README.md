# 실시간 변경과 역동기화 복구 검증

[AC-LIVE-10](../spec.md)은 그래프와 웹 사이에서 중단이 발생해도 그 뒤에 저장한 웹 파일을 보존하는 조건이다. 이전 웹 상태는 새 저널의 해시로 확인한다. 과거 저널에는 같은 폴더의 `web.before.mjs`를 사용한다. [AC-LIVE-11](../spec.md)은 검증된 네이티브 변경 커서가 감시 중인 묶음과 일치할 때 자동 반영을 허용하는 조건이다. [AC-LIVE-12](../spec.md)는 원래 적용 작업이 그래프를 수락했다는 기록에 근거해 중단 후 보고서의 `applied: true`를 복구하는 조건이다.

## 같은 검사 실행

Java 11 이상과 [TLA+ Tools v1.7.4](https://github.com/tlaplus/tlaplus/releases/tag/v1.7.4)의 `tla2tools.jar`를 준비한다. 검증기가 JAR의 SHA-256을 확인하고 임시 폴더에서 모델 세 개의 정상 설정과 가드를 제거한 설정을 실행한다. 각 반례의 종료 코드와 불변식 이름을 확인한다. Java 실행 경로가 따로 있으면 `--java`를 지정한다. 순수 규칙의 증명을 함께 검사하려면 [Lean 4.36.0](https://github.com/leanprover/lean4/releases/tag/v4.36.0)의 `lean` 실행 파일을 지정한다.

```sh
python3 -B specs/live-change-sync/formal/verify.py --jar PATH_TO/tla2tools.jar
python3 -B specs/live-change-sync/formal/verify.py --jar PATH_TO/tla2tools.jar --lean PATH_TO/lean
python3 -B tools/test_env.py python3 -B -m unittest \
  tests.test_graph_recovery tests.test_graph_recovery_race \
  tests.test_graph_recovery_missing tests.test_graph_sync \
  tests.test_figma_live_projection tests.test_figma_control \
  tests.test_live_recovery_roundtrip \
  tests.test_asset_publish_race
node --test tests/test_workspace_changes.cjs
```

## 검증 대상과 한계

`ReverseSyncRecovery`는 토큰 세 개, 작성자 두 명, 작성자당 발행 한 번을 검사한다. 같은 복구 기록은 다시 실행할 수 있다. `Prepare`는 그래프 값과 웹 입력을 저널에 기록하는 단계다. `WriteGraph`와 `WriteWeb`는 같은 그래프 잠금에서 순서대로 진행한다. `Interrupt`는 두 단계 사이 또는 웹 발행 뒤에서 중단을 표현한다. 독립 편집기의 파일 교체는 복구의 마지막 검사와 실제 교환 사이에도 일어날 수 있다.

| 검사 | 코드 대응 | 관측 조건 |
| --- | --- | --- |
| 발행 순서와 중단 | [`import_values`](../../../tools/graph_sync.py), [`update_graph_values`](../../../tools/graph_design_system.py) | 그래프를 정본으로 유지한다. 중단으로 웹이 뒤처질 수 있고 pairing은 전진하지 않는다. |
| 처음부터 다른 웹 파일 | [`recover_projection`](../../../tools/graph_sync.py), [회귀](../../../tests/test_graph_recovery.py) | 같은 그래프에 대한 오래된 저널이라도 새 웹 파일과 기존 기록을 보존하고 충돌을 보고한다. |
| 마지막 비교 직후의 저장 | [조건부 파일 발행](../../../tools/conditional_publish.py), [회귀](../../../tests/test_graph_recovery_race.py) | 교환으로 밀려난 파일을 소유자 전용 복구 디렉터리에 남기고 오류에 경로를 제공한다. 교환과 겹치기 전에 발견한 수정은 원래 위치에 남긴다. |
| 준비·발행 직전의 오래된 입력 | [실제 회귀](../../../tests/test_graph_recovery_missing.py) | 중간에 다시 읽은 그래프가 처음과 다르면 복구 저널을 만들기 전에 거절한다. 발행 직전에 사라진 웹 파일은 복구 대신 새 입력 확인을 안내한다. |
| 세 방향 비교 | [`merge_roots`](../../../tools/graph_sync.py), [조합 검사](../../../tests/test_graph_sync.py) | 기준·로컬·Figma 값 27개 조합에서 독립 변경, 수렴, 충돌을 판정한다. |

`legacy-recovery.cfg`는 이전 웹 상태 검사를 제거하고 `NoStaleRecoveryStart` 위반을 재현한다. `unguarded-swap.cfg`는 이전 웹 상태를 확인한 뒤에도 교환으로 밀려난 파일을 보관하지 않아 `NoRecoveryOverwrite` 위반을 재현한다. `recovery.cfg`는 두 규칙을 함께 확인한다. 상태와 실행 순서를 그림으로 검토할 때는 pstack의 `/statechart`를 사용할 수 있다.

`LiveChangeFence`는 서명된 읽기 한 건과 자동 반영 판단 한 번을 검사한다. 파일·페이지·generation·세션과 커서 epoch에 해당하는 범위 두 개, 범위별 네이티브 순번 0~2, 감시 저널 순번 1~3을 사용한다. 플러그인의 이벤트 적재, 서버 저장, 클라이언트의 저장 확인은 별개 단계다. 앞뒤 표본에 같은 범위와 확인된 커서가 있어야 읽기 증거를 생성한다. 서버가 받은 증거의 범위가 claim과 다른 입력도 검사한다. 인증된 읽기 주장과 현재 저널을 비교해 반영을 판단하는 시점을 모델의 `Publish`로 표현한다. 이벤트 매핑과 로컬 pairing 검사를 통과한 묶음을 가정한다.

`AcceptedReportRecovery`는 저널 하나에서 준비 보고서, 수락된 보고서, 변경된 보고서와 파일 누락을 검사한다. `CommitGraph`에는 변경 없는 CAS 수락도 포함한다. `RecordAcceptance`는 잠금 안에서 원래 작업의 수락을 기록한다. 중단 뒤 다른 작성자가 같은 그래프에 도달해도 그 기록은 생기지 않는다. 이전 저널이나 수락 기록 없는 저널은 그래프 해시와 웹 사전 조건이 일치하면 웹만 복구한다. 보고서를 승격하는 복구는 원본 바이트의 준비·수락 증거를 확인하고 웹 복구가 성공한 뒤 보고서의 조건부 발행을 진행한다. 보고서 경쟁과 재시도는 파일 교체 경계에서 검사한다. 그 경계 자체에서 충돌이 발생했을 때 밀려난 바이트 보존은 `ReverseSyncRecovery`의 공용 조건부 발행 모델과 실제 회귀에 맡긴다.

| 정상 설정 | 제거한 가드 | 기대 위반 |
| --- | --- | --- |
| `live-fence.cfg` | 안정된 읽기 표본 | `StableSample` |
| `live-fence.cfg` | 수신한 읽기 범위와 서명된 claim 범위 비교 | `ScopeMatchesClaim` |
| `live-fence.cfg` | 현재 범위와 저널 묶음 비교 | `CurrentBatchAtApply` |
| `live-fence.cfg` | 인증된 읽기와 서버의 네이티브 커서 비교 | `MatchingSourceAtApply` |
| `report-recovery.cfg` | 최초 웹 발행 전 그래프 수락 기록 | `AcceptanceBeforeOriginalWeb` |
| `report-recovery.cfg` | 보고서 승격에 필요한 원래 작업 수락 | `OnlyAcceptedReport` |
| `report-recovery.cfg` | 웹 복구 전 권한 있는 보고서의 바이트 확인 | `CheckedReportBeforeRecoveryWeb` |
| `report-recovery.cfg` | 보고서 발행 직전 기존 파일 비교 | `KeepChangedReport` |
| `report-recovery.cfg` | 보고서 승격 전 웹 결과 확인 | `VerifiedBeforePromotion` |
| `report-recovery.cfg` | 이미 수락된 보고서와 동일한 파일의 재작성 방지 | `IdempotentPromotion` |

읽기 모델은 [플러그인 listener와 커서](../../../figma-bridge/workspace_changes.js), [읽기 전후 표본](../../../figma-bridge/workspace_control.js), [claim 검증](../../../tools/figma_control.py), [변경 상태 조회](../../../tools/change_journal.py), [감시자 반영 판단](../../../tools/figma_follow.py)에 대응한다. 인증된 플러그인 수신과 읽기 증거는 Figma에서 변경한 사람을 입증하지 않는다. 마지막 저널 조회 뒤 새 변경이나 아직 리스너에 도착하지 않은 변경은 이 표본에 포함되지 않을 수 있다. Figma와 로컬 파일 발행이 하나의 트랜잭션으로 실행된다는 보장은 없다.

보고서 모델은 [정본 그래프 CAS](../../../tools/graph_design_system.py), [수락 기록과 보고서 복구](../../../tools/graph_sync.py), [조건부 파일 발행](../../../tools/conditional_publish.py)에 대응한다. `import_report_sha256`은 준비 보고서의 원본 해시다. `accepted_import_sha256`은 수락된 보고서의 해시를 저널의 적용 정보와 보고서 경로에 결합한다. 해시는 검사 범위의 서로 다른 바이트를 구별한다고 가정한다. 저널 자체의 위조와 최초 적용 작업이 관리하는 출력 디렉터리에 대한 외부 쓰기는 모델 범위 밖이다. 보고서의 수락은 로컬 그래프 적용의 증거이며 Figma 수정에 필요한 권한을 부여하거나 Figma 수정 효과를 기록하지 않는다.

`RecoveryRule.lean`은 임의의 동등성 판정이 가능한 해시 타입에서 세 규칙을 검사한다. 그래프가 달라졌거나 알 수 없는 웹 값이면 현재 값을 보존하고, 같은 입력의 재시도는 같은 결과를 낸다. 세 정리의 공리 의존성을 검사한다. Lean의 입력은 파일에서 관측한 값이라는 가정을 둔다. TLC 모델의 유한 범위와 Lean의 순수 함수는 실제 파일 입출력, 모든 종료 방식, 진행성의 증거가 아니다. 원자적으로 경로를 바꾸는 편집기 저장을 실제 회귀로 재현한다. 기존 파일 디스크립터로 계속 쓰는 편집기, 전원 단절 내구성, Figma 네이티브 런타임은 별도 관측이 필요하다.

## 변경 시 확인

모델을 대조한 제품 커밋은 `6eb9d4b`(보고서)와 `e8a5b58`(읽기 커서)다. 기존 모델은 변경 전 `4f4937f`에서 35,457개 상태와 두 반례를 재현했다. 변경 후 정상 설정의 고유 상태는 기존 웹 복구 35,457개, 읽기 커서 2,081개, 보고서 복구 62개다. 기존 반례 두 개와 새 반례 열 개가 각각 기대한 불변식을 위반했다. Lean 4.36.0에서 기존 정리 세 개의 공리 의존성이 없음을 확인했다.

`import_values`, `recover_projection`, `recover_web_module`, 조건부 발행, 서명된 읽기 커서 또는 해당 graph의 인수 조건이 바뀌면 모델의 표본·잠금·중단 경계를 코드와 다시 대조한다. 예상한 반례와 정상 설정, 이름이 고정된 실제 회귀 결과를 함께 기록한다. 다른 저장소에 적용할 때는 [Verify Change Invariants 스킬](../../../skills/verify-change-invariants/SKILL.md)의 템플릿에서 그 저장소의 상태와 파일 계약을 먼저 채운다.
