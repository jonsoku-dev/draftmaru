# 선택: 원본 릴리스와 맞춘 배포 검증

이 절차는 전부 선택 사항입니다. 포크·복사·ZIP 배포와 다른 마켓플레이스 등록에는 필요하지 않습니다. 그 경우는 [포크, ZIP, 다른 마켓플레이스에서 쓰기](../CONTRIBUTING.md#forks)만 보면 됩니다.

받는 쪽이 “이 배포본은 원본의 최신 공개 안정 릴리스에서 나왔고 조직이 승인했다”를 기계로 확인해야 하는 조직이 고릅니다. 고르면 그 조직의 배포본은 원본 최신 안정 릴리스와 같은 버전을 써야 합니다.

| 내 상황 | 고를 방법 |
|---|---|
| 원본의 Git 이력을 보존한 포크 | [Git 계보 검사](#git-lineage) |
| ZIP이나 파일 복사로 시작한 독립 저장소 | [키 없는 스냅샷](#keyless-snapshot) |

두 방법 모두 `python3 -B tools/fork_release_policy.py --checkout . --ref HEAD`로 확인합니다. 제품이 저장소 하위에 있으면 `--package-path RELATIVE_DIR`을 추가합니다. 설치한 쪽에서는 `plugin_startup.py require`에 `--strict-source`를 붙여 같은 확인을 요구할 수 있습니다. 카탈로그로 배포한다면 `--strict-source`에는 [카탈로그 항목](../CONTRIBUTING.md#separate-git-catalog)의 전체 커밋 `sha`와 안정 버전이 필요합니다.

<a id="git-lineage"></a>

## Git 이력을 보존한 포크

1. 원본의 최신 공개 안정 태그와 그 커밋을 확인하고 조직 브랜치에 병합합니다. ZIP 복사, squash, cherry-pick은 원본 커밋을 이력에 남기지 않으므로 이 검사를 통과하지 못합니다. 그 경우에는 스냅샷을 씁니다.
2. `CANONICAL_COMMIT`을 그 커밋 SHA로 두고 `git merge-base --is-ancestor "$CANONICAL_COMMIT" HEAD`의 종료 코드 0을 확인합니다. 두 plugin manifest의 버전은 원본 안정 버전과 같게 둡니다.
3. 전체 이력을 받은 CI에서 위의 `fork_release_policy.py`를 실행해 `status: aligned`를 확인하고, 같은 커밋에 조직 태그를 붙입니다. ZIP은 `python3 -B tools/release_archive.py --verify-lineage --ref "$ORG_TAG" --archive "$OUT_ZIP"`로 만들면 같은 검사를 다시 거칩니다.

포크 관리자도 검사를 지울 수 없게 하려면 원본의 재사용 워크플로 `jonsoku-dev/figma-flow/.github/workflows/fork-release-lineage.yml@<검토한 원본 커밋 SHA>`를 조직의 필수 검사로 등록하고, 릴리스 브랜치와 태그에 보호 규칙을 적용합니다. 이 워크플로는 읽기 전용 권한으로 후보의 이력을 가져와 원본에서 읽은 검사기를 실행합니다.

<a id="keyless-snapshot"></a>

## 키 없는 스냅샷

검사기는 원본의 최신 안정 태그와 커밋을 조회하고, 공식 릴리스 API에 게시된 ZIP의 SHA-256을 내려받은 바이트와 대조합니다. ZIP 주석의 커밋과 파일별 경로·실행 여부·SHA-256도 확인합니다. 조직의 승인 근거는 조직 저장소의 보호된 승인 태그입니다. 기존 CI 게시 권한을 쓰므로 서명 키나 설치 호스트의 신뢰 파일이 필요 없습니다. 조직 패치는 조직 저장소 안에 보관합니다.

1. 최신 공개 안정 릴리스의 공식 ZIP을 `ZIP`에 내려받습니다. ZIP의 `figma-flow-plugin/` 아래 파일을 깨끗한 디렉터리 `PACKAGE`에 추출하고 조직 변경을 적용합니다. 배포할 파일과 실행 비트만 유지하세요. `VERSION`은 접두사 없는 버전이고 `COMMIT`은 정본 태그가 가리키는 전체 커밋 SHA입니다. `VERIFIER`는 조직이 검토한 정본 검사기 체크아웃입니다.
2. 아래 계획의 추가·변경·삭제 파일과 최종 트리 SHA-256을 검토합니다. 검토한 최종 다이제스트를 승인 기록에 보존하고, 승인 단계에서 그 값을 `APPROVED_TREE_SHA256`으로 사용합니다.

```sh
python3 -B "$VERIFIER/tools/snapshot_provenance.py" plan \
  --root "$PACKAGE" --version "$VERSION" --canonical-commit "$COMMIT" --zip "$ZIP"
```

3. 보호된 조직 CI에서 아래 명령을 실행합니다. `ORG_URI`는 조직 플러그인 릴리스와 승인 태그를 게시하는 저장소의 정규화된 URL입니다. GitHub.com 조직 예시는 `https://github.com/acme/figma-flow`입니다.

```sh
python3 -B "$VERIFIER/tools/snapshot_provenance.py" prepare \
  --root "$PACKAGE" --version "$VERSION" --canonical-commit "$COMMIT" --zip "$ZIP" \
  --organization "$ORG_URI" --approved-tree-sha256 "$APPROVED_TREE_SHA256"
```

4. 생성된 `.figma-flow-provenance/snapshot.json`을 조직 릴리스 커밋에 포함합니다. 조직 CI는 동일한 파일 바이트를 루트의 일반 파일 `snapshot.json`으로 담은 커밋을 만들고, 등록된 조직 저장소의 `refs/tags/figma-flow-approvals/v<VERSION>` 태그가 그 커밋을 가리키게 합니다. 승인 태그의 생성은 승인 CI로 제한하고 태그 수정·삭제를 금지하세요. 승인 워크플로를 관리하는 브랜치에도 필수 검토와 직접 변경 제한을 적용합니다.

   조직 CI의 기존 Git 게시 계정으로 승인 태그를 처음 만들 때는 아래와 같이 영수증 한 파일만 담은 커밋을 게시할 수 있습니다. `ORG_REMOTE`는 등록된 조직 원격입니다.

   ```sh
   blob=$(git hash-object -w -- "$PACKAGE/.figma-flow-provenance/snapshot.json")
   tree=$(printf '100644 blob %s\tsnapshot.json\n' "$blob" | git mktree)
   approval=$(git commit-tree "$tree" -m "Approve Figma Flow $VERSION")
   git push "$ORG_REMOTE" "$approval:refs/tags/figma-flow-approvals/v$VERSION"
   ```

5. 승인 태그가 원격에 올라온 뒤 `python3 -B "$VERIFIER/tools/fork_release_policy.py" --checkout . --ref HEAD`로 조직 커밋을 검사합니다. 하위 패키지는 `--package-path`를 지정합니다. 루트 플러그인 ZIP은 `tools/release_archive.py --ref "$ORG_TAG" --archive "$OUT_ZIP"`로 생성합니다. 승인된 조직 태그에서 배포하고 실제 설치본의 시작 검사를 실행합니다.

스냅샷 표식을 넣은 배포에서는 시작 검사·조직 CI·ZIP 패키징이 정본 릴리스와 조직 승인 태그를 조회합니다. 승인 기록이 없거나 맞지 않을 때, 승인 뒤 파일이나 실행 비트가 바뀌었을 때는 차단합니다. 이 엄격한 검사를 그만두려면 다음 배포에서 `.figma-flow-provenance/`를 뺍니다.
