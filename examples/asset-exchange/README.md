# 산책로 카드 두 개에 Figma 에셋 적용하기

[미리보기 HTML](index.html)은 Ridge walk와 Quiet inlet 카드를 표시합니다. [cards.json](cards.json)은 소비자 ID `ridge`와 `inlet`을 각각의 SVG 파일, 기준 SHA-256, 화면과 참조 노드에 연결합니다. [graph.json](graph.json)은 매핑에 SHA-256으로 고정됩니다. [checker.png](assets/checker.png)는 래스터 배치를 연습할 때 사용합니다.

카드 제목·색·글자 크기는 `graph.json`에서 편집합니다. 변경한 그래프를 검토한 뒤 `shasum -a 256 graph.json`의 결과로 `cards.json`의 `graph.sha256`을 갱신합니다. 예제 폴더에서 `python3 -B render.py --write`를 실행하면 `index.html`을 파일로 다시 열 수 있습니다. `python3 -B render.py`는 현재 미리보기와 정본이 일치하는지 확인합니다.

## 사본 준비

저장소 루트에서 실행합니다. `PROJECT`는 이번 작업에서만 쓰는 예제 사본입니다.

```sh
SCRATCH=$(mktemp -d)
SCRATCH=$(cd "$SCRATCH" && pwd -P)
PROJECT="$SCRATCH/cards"
cp -R examples/asset-exchange "$PROJECT"
mkdir "$SCRATCH/exports"
```

두 마커를 Figma에서 준비할 때는 허용된 테스트 페이지의 Frame 또는 Slot 두 곳을 고릅니다. 현재 부모를 확인하는 `place` 항목에는 아래 모양으로 실제 ID를 넣습니다.

```json
{"mode":"place","items":[{"id":"ridge","parent_id":"ACTUAL_RIDGE_PARENT"},{"id":"inlet","parent_id":"ACTUAL_INLET_PARENT"}]}
```

이 JSON을 계획의 `asset_exchange`에 넣고, 예제 사본 안에 계획을 저장합니다. [서명 및 read 절차](../../docs/asset-exchange.md#작업-준비와-실행)에 따라 실제 `before`를 얻습니다. 각 항목에 받은 `before` 전체와 아래의 `source`, `position`을 넣어 새 배치 계획을 작성합니다. `sha256` 자리는 `shasum -a 256 "$PROJECT/assets/ridge.svg" "$PROJECT/assets/inlet.svg"`의 각 실제 해시로 바꿉니다. 두 번째 항목은 `assets/inlet.svg`와 해당 해시를 사용합니다.

```json
{
  "source":{"kind":"svg","path":"assets/ridge.svg","sha256":"ACTUAL_RIDGE_SHA256"},
  "position":{"x":0,"y":0,"width":48,"height":48}
}
```

새 계획을 준비하고 실제 revision으로 `--operation apply`를 실행합니다. 각 항목의 성공 여부와 반환된 노드 ID를 확인합니다. 이미 Figma에 있는 두 마커로 시작할 경우 실제 노드 ID를 직접 확인합니다.

## 내보내기

`FILE_KEY`, `PAGE_ID`, `RIDGE_NODE`, `INLET_NODE`에 관찰한 값을 넣습니다. `WORKSPACE`에는 준비된 등록 작업공간의 경로를 사용합니다.

```sh
PLAN="$SCRATCH/cards-export.json"
python3 -B -c '
import json, sys
path, file_key, page_id, ridge, inlet = sys.argv[1:]
plan = {"schema": "figma-flow-native-edit-plan-v1", "file_key": file_key,
        "page_id": page_id, "asset_exchange": {"mode": "export", "selection": "ids",
        "items": [{"node_id": node, "filename": name + ".svg", "format": "SVG"}
                  for name, node in (("ridge", ridge), ("inlet", inlet))]}}
with open(path, "x", encoding="utf-8") as target:
    json.dump(plan, target)
' "$PLAN" "$FILE_KEY" "$PAGE_ID" "$RIDGE_NODE" "$INLET_NODE"
TASK=trail-cards-export
python3 -B tools/figma_workspace.py prepare --workspace "$WORKSPACE" \
	--key "$TASK" --title "Trail markers" --kind native-edit --project trail-cards -- --plan "$PLAN"
python3 -B tools/figma_workspace.py list --workspace "$WORKSPACE"
```

`REVISION`에는 준비한 작업의 revision을 넣습니다. `run`으로 받은 `OPERATION_ID`를 사용해 종료 상태와 항목별 결과를 확인합니다.

```sh
python3 -B tools/figma_control.py run --workspace "$WORKSPACE" --key "$TASK" \
	--operation read --file-key "$FILE_KEY" --page-id "$PAGE_ID" --expected-revision "$REVISION"
python3 -B tools/figma_control.py status --workspace "$WORKSPACE" --id "$OPERATION_ID"
```

## Ridge 카드만 반영

명령마다 동일한 영수증을 지정합니다. 아래 함수는 공통 인자를 붙입니다.

```sh
exchange() (
	command_name="$1"
	shift
	python3 -B tools/asset_exchange.py "$command_name" --workspace "$WORKSPACE" \
		--operation-id "$OPERATION_ID" --task "$TASK" --file-key "$FILE_KEY" \
		--page-id "$PAGE_ID" --expected-revision "$REVISION" "$@"
)

exchange index --project "$PROJECT" --mapping cards.json
exchange save --out "$SCRATCH/exports"
exchange preview --project "$PROJECT" --mapping cards.json --select ridge
```

먼저 두 파일의 `items[].status`와 `output_size`를 확인합니다. 미리보기에서 `assets/ridge.svg` 한 곳과 `ready` 또는 `unchanged`가 표시되는지 확인합니다. 검토한 `reviewed_sha256`을 `REVIEWED_SHA256`에 넣고 실행합니다.

```sh
exchange apply --project "$PROJECT" --mapping cards.json --select ridge \
	--reviewed-sha256 "$REVIEWED_SHA256"
shasum -a 256 "$PROJECT/assets/ridge.svg" "$PROJECT/assets/inlet.svg"
```

`ridge.svg`는 반환된 `desired_sha256`과 같아야 합니다. `inlet.svg`는 처음 사용한 매핑의 `baseline_sha256`과 같아야 합니다. 사본의 `index.html`을 열면 두 카드를 확인할 수 있습니다.

## 다음 내보내기와 비교

Figma에서 마커를 수정한 뒤 같은 파일·페이지와 프로젝트에 두 번째 내보내기 작업을 준비합니다. 다른 작업 키와 새 계획 파일을 사용하고 첫 작업은 등록 목록에 유지합니다. 함수가 읽는 `TASK`, `REVISION`, `OPERATION_ID`를 최신 결과로 바꿉니다. `PREVIOUS_TASK`, `PREVIOUS_REVISION`, `PREVIOUS_OPERATION_ID`에는 첫 결과 값을 넣습니다.

```sh
exchange diff --project "$PROJECT" --mapping cards.json \
	--previous-task "$PREVIOUS_TASK" --previous-revision "$PREVIOUS_REVISION" \
	--previous-operation-id "$PREVIOUS_OPERATION_ID"

exchange preview --project "$PROJECT" --mapping cards.json --select ridge --rebaseline ridge \
	--previous-task "$PREVIOUS_TASK" --previous-revision "$PREVIOUS_REVISION" \
	--previous-operation-id "$PREVIOUS_OPERATION_ID"
```

Ridge의 현재 파일이 첫 내보내기와 같을 때 위 미리보기로 다음 버전을 검토할 수 있습니다. 반영하려면 같은 인자로 `apply`를 호출하고 새 미리보기에서 확인한 `--reviewed-sha256`을 추가합니다. Inlet을 갱신하려면 첫 사본에 남은 기준으로 `--select inlet`을 지정해 따로 검토합니다. `conflict`가 나오면 현재 파일과 두 영수증의 해시를 비교해 어떤 편집을 보존할지 확인합니다.
