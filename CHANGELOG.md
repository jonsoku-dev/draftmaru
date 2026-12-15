# 변경 기록

각 항목의 형식은 [변경 기록 형식](CONTRIBUTING.md#changelog-format)을 따릅니다.

## 1.13.0 · 2026-12-15

새 저장소의 첫 버전이며 이전 이력은 공개하지 않습니다. 포크하거나 참고할 공개 원본만 남기고, 원본 유지보수용 장치가 포크·사설 배포를 막지 않도록 정리했습니다.

- 영향 영역: 시작 점검 · 도구 · 문서 · CI
- 변경:
  - 내부 패치 기록, 릴리스 검토 기록, 로드맵, 날짜가 고정된 실측 문서와 이를 요구하던 도구·CI 잡을 제거했습니다. 제품 동작과 제품 테스트는 그대로입니다.
  - 등록된 다른 Codex 마켓플레이스가 고장 나 있어도 정상 설치된 Figma Flow의 시작 점검(`check`·`ensure`·`require`)이 차단되지 않습니다. 이때 등록된 마켓플레이스를 하나씩 조회하고, 조회되지 않는 마켓플레이스에 같은 플러그인의 설치 기록이나 설치 폴더가 있으면 그 이름과 해결 명령을 알리며 차단합니다. Figma Flow의 마켓플레이스가 고장 났거나 같은 플러그인이 다른 마켓플레이스에도 설치돼 있으면 이전처럼 차단합니다.
  - ZIP 사본, `git`이 없는 환경, 사설망·오프라인처럼 릴리스 출처를 확인할 수 없는 설치에서도 `require`가 `ready-unverified-source`로 알리고 진행합니다. Figma 작업 진입도 이 상태를 받아들이고 출처를 확인하지 못했다는 안내를 남깁니다. 출처 확인을 요구하려면 `--strict-source`를 사용합니다. 제거된 마켓플레이스에 남아 Codex가 계속 불러오는 같은 플러그인 사본도 중복 설치로 차단하고 제거 명령을 안내합니다. [필수 시작 검사](docs/guide.md#automatic-startup)
  - 릴리스 ZIP은 `tools/release_archive.py`로 만듭니다. 매니페스트 버전과 태그를 확인합니다. 정본 계보 검사는 `--verify-lineage`를 주거나 스냅샷 승인 표시가 있을 때만 실행하므로, 포크·사설망·오프라인 배포는 자기 커밋을 그대로 패키징합니다. [버전과 GitHub Release](CONTRIBUTING.md#버전과-github-release)
  - 공개 전 유출 검사 `tools/publish_guard.py`와 Git 훅(`.githooks/`, 기본 꺼짐)을 추가했습니다. 개인 절대 경로와 토큰은 어디서나 검사합니다. 커밋 이메일, 비공개 용어, 내부 기록 경로, 푸시 계정은 `.github/push-accounts.json`에 등록된 github.com 저장소에서만 검사합니다. [공개 전 유출 검사](CONTRIBUTING.md#publish-guard)
  - GitHub Actions 워크플로는 `test.yml`, `little-hands.yml`, `fork-release-lineage.yml` 세 개입니다. 생성 워크플로·매니페스트·유지보수 계약·동봉 스킬 검사, 그래프 변이 검사와 릴리스 ZIP 패키징은 `test.yml`의 `other suites`에서 실행합니다.
- 직접 패치했다면 확인할 점:
  - 제거된 도구: `major_release.py`, `release_ownership.py`, `reference_distribution_guard.py`, `policy_impact.py`, `replay_optional_tests.py`, `patch_knowledge*.py`, `development_changes.py`, `development_witnesses.py`. 릴리스 ZIP 생성은 `release_archive.py`로 옮겼습니다.
  - 제거된 워크플로: `design-contract.yml`, `reference-guard.yml`.
  - 사양 폴더에는 `spec.md`, `graph.json`, `formal/`만 남습니다. 그래프 노드의 `source`가 `request.md`·`plan.md`·`quickstart.md`를 가리키던 곳은 `spec.md` 또는 `acceptance.md`로 바뀌었습니다.
  - 설정 형식 변경은 없습니다. 시작 점검은 출처를 확인할 수 없을 때 차단하지 않고 진행하므로, 차단을 기대하던 자동화는 `--strict-source`를 추가해야 합니다.
