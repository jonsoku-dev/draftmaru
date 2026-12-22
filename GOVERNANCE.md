# 원본 저장소 운영 헌법

이 문서는 원본 저장소 `https://github.com/jonsoku-dev/figma-flow`를 어떻게 관리하는지 정한다. 제품이 무엇을 하는지는 [제품 헌법](CONSTITUTION.md)이, 개발·릴리스의 구체적 명령은 [CONTRIBUTING](CONTRIBUTING.md)이 정한다. 셋이 어긋나면 이 문서를 기준으로 나머지를 고친다.

## 원칙

1. **다운스트림 우선.** 누구나 포크·클론·ZIP으로 가져가 이름과 버전을 바꾸고 고치고 팔 수 있으며, 사설망·오프라인·자체 Git 서버·어떤 마켓플레이스에서든 배포할 수 있다. 지킬 조건은 라이선스 고지뿐이다. 원본의 코드·도구·훅·CI 중 어떤 것도 이를 막지 않는다. 원본에만 필요한 검사는 원본 저장소임이 확인될 때만 동작하고, 그 밖에서는 건너뛰거나 알림만 남긴다. [포크, ZIP, 다른 마켓플레이스에서 쓰기](CONTRIBUTING.md#forks)
2. **이력 보존.** 원본은 이력을 재작성하지 않고, 강제 푸시하지 않고, 태그를 옮기거나 지우지 않고, 발행한 릴리스의 자산을 바꾸지 않는다. 잘못 발행했으면 새 버전으로 고친다. 2026-12-15의 1.13.0 저장소 재생성은 원본을 정리하기 위한 단 한 번의 예외다. 그 영향과 옮기는 방법은 [1.12.0 이하에서 최신 버전으로 옮기기](docs/migrating/1.13.md)에 있다.
3. **커밋 없이도 판단할 수 있는 기록.** 모든 릴리스는 [변경 기록 형식](CONTRIBUTING.md#changelog-format)(요약, 영향 영역, 변경, 직접 패치했다면 확인할 점)을 지킨다. 1.13.0 다음 버전부터는 릴리스 ZIP과 `.sha256`에 더해 이전 안정 태그 대비 `figma-flow-<이전>-to-<새 버전>.files`와 `.diff`를 Release에 붙인다. 호환성을 깨는 변경은 이전 방법과 함께 적는다. [버전과 GitHub Release](CONTRIBUTING.md#버전과-github-release)
4. **유출 방지는 유지관리자의 로컬 검사로 한다.** 원본 유지관리자는 `git config core.hooksPath .githooks`로 pre-commit·pre-push 훅을 켜고 `tools/publish_guard.py`로 검사한다. CI의 같은 검사는 알림용이다. GitHub 브랜치·태그 보호 규칙이나 필수 검사로 원본을 잠그지 않는다. [공개 전 유출 검사](CONTRIBUTING.md#publish-guard)

## 원본 전용 규칙과 모두에게 적용되는 규칙

포크·미러·ZIP 사본·사설 배포는 "원본 전용" 규칙을 따를 필요가 없고, 자기 규칙으로 바꾸거나 지워도 된다. "모두" 규칙은 코드 동작과 라이선스에서 나오므로 어디서나 같다.

| 규칙 | 적용 범위 | 원본 밖에서의 동작과 근거 |
|---|---|---|
| 이력 보존, 릴리스 절차, 변경 기록 형식, Release 자산 | 원본 전용 | 원본 유지관리자의 약속이다. 포크는 자기 방식으로 릴리스해도 된다. |
| 푸시 계정 검사(`.github/push-accounts.json`) | 원본 전용 | 그 파일에 이름이 있는 github.com 저장소로 푸시할 때만 동작한다. 포크·다른 호스트로의 푸시에는 `gh`도 필요 없다. `tests/test_publish_guard.py`의 `test_registered_push_accounts_apply_only_to_their_repository`, `test_pushes_to_forks_and_non_github_hosts_need_no_gh` |
| 비공개 용어·커밋 이메일·내부 기록 경로 검사 | 원본 전용 | 같은 조건에서만 동작한다. 금지어 목록은 저장소에 없고 유지관리자의 `~/.config/figma-flow/guard-terms`나 CI 시크릿에만 있다. `test_forks_mirrors_and_other_hosts_skip_maintainer_checks_but_keep_home_path_and_token_checks`, `test_ci_runs_maintainer_checks_only_in_the_listed_repository` |
| 훅이 꺼져 있다는 경고(`tools/test_env.py`) | 원본 전용 | 원본 클론에서만 나온다. `test_hooks_reminder_appears_only_in_a_maintainer_clone` |
| CI의 유출 검사 단계(`test.yml`) | 원본 전용 | `continue-on-error`라 어디서도 병합을 막지 않는다. 포크의 CI에서는 유지관리자 검사를 건너뛴다. |
| 원본 최신 버전·계보 검사: 시작 점검(`tools/plugin_startup.py require`) | 원본 전용(선택) | 원본에서 설치한 경우, 스냅샷 표식이 있는 배포, `--strict-source`를 준 경우에만 최신 버전이나 계보가 맞지 않을 때 차단한다. 포크·사설 저장소·다른 카탈로그의 설치는 버전·태그·이름이 달라도 `ready-unverified-source`로 알리고 진행하며 자동으로 바꾸지 않는다. 원본의 예전 릴리스를 고정한 카탈로그도 같다. `tests/test_startup_other_distributors.py`, `tests/test_split_marketplace.py`의 `test_any_catalog_may_list_the_original_at_its_latest_or_an_older_release`, `tests/test_startup_source_unverified.py` |
| 정본 계보 검사: 릴리스 ZIP(`tools/release_archive.py`) | 원본 전용(선택) | `--verify-lineage`나 스냅샷 표식이 있을 때만 원본을 조회한다. 그 밖에는 자기 커밋을 그대로 패키징한다. `tests/test_fork_archive_admission.py` |
| 조직 계보 워크플로(`fork-release-lineage.yml`) | 원본 전용(선택) | 조직이 직접 호출할 때만 실행된다. 원본 이름이 고정된 것은 검사기를 원본에서 받기 위해서다. |
| 내장 문서의 상세 링크(`docs/site/release-links.cjs`) | 원본 전용 | 설치본 버전의 원본 태그를 가리킨다. 원본에 없는 버전이면 링크만 열리지 않고 동작에는 영향이 없다. |
| 원본을 `origin`으로 둔 로컬 클론의 자동 갱신 | 원본 사용자 | 클론이 원본 릴리스 그대로일 때만 새 원본 릴리스로 갱신하고 이전 사본을 복구용으로 남긴다. 커밋하지 않은 변경, 추적하지 않는 파일, 원본 브랜치·태그에 없는 로컬 커밋이 있으면 갱신하지 않고 `ready-unverified-source`(`reason: local-changes`)로 알린 뒤 현재 설치로 진행한다. `--strict-source`에서는 덮어쓰지 않고 차단한다. 자기 패치를 계속 쓰려면 `origin`을 자기 저장소로 바꾼다. `tests/test_startup_local_clone_changes.py` |
| 제품 범위(Figma Design 전용) | 원본 전용 | 원본이 만드는 제품의 범위다. 포크는 [제품 헌법](CONSTITUTION.md)과 범위 검사를 자기 것으로 바꿔도 된다. |
| 사용자 보호: 시작 점검의 깨진 설치·켜진 중복 설치·고정한 원본 릴리스와 다른 바이트·Figma 실행본 확인 | 모두 | 코드가 정한다. 포크 설치는 그 배포처의 사본과 비교한다. [필수 시작 검사](docs/guide.md#automatic-startup), `tests/test_startup_other_distributors.py`의 `test_a_damaged_install_of_a_fork_still_blocks`, `tests/test_startup_marketplace_scope.py`의 `test_only_a_second_loaded_copy_blocks` |
| 개인 절대 경로·토큰 검사 | 모두(선택) | 훅을 켠 클론과 CI 알림에서만 동작한다. 원격 없이 ZIP으로 받은 폴더에서도 `publish_guard.py tree`로 실행할 수 있다. `test_without_git_the_tree_check_scans_files_on_disk` |
| 라이선스 | 모두 | 코드는 [MIT](LICENSE)다. 동봉한 제3자 고지(`vendor/`·`library/`의 라이선스 파일, 패널 라이브러리 고지, 글꼴의 OFL)와 CC BY 4.0인 unslop의 출처·라이선스·변경 설명을 함께 배포한다. [목록](CONTRIBUTING.md#forks) |

## 이 문서를 바꿀 때

원칙을 바꾸거나 표에 행을 더할 때는 그 근거가 되는 코드와 테스트를 같은 변경에 넣는다. 원본 전용 동작을 새로 추가하면 원본 저장소가 아닌 곳에서 건너뛴다는 테스트를 함께 추가한다.
