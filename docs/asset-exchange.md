# Figma Design 에셋을 배치하고 웹에 반영하기

Codex에서 등록된 Figma Flow 작업공간에 에셋 작업을 준비하고, Figma Design에서 읽은 결과를 로컬 파일에 반영합니다. [두 카드 예제](../examples/asset-exchange/README.md)에는 실제로 실행할 명령과 확인할 파일이 있습니다.

## 작업 준비와 실행

[등록 작업공간 안내](guide.md#11-대화-프로필-승인과-결과는-codex에서-관리)에 따라 같은 컴퓨터에서 제어 서버를 실행합니다. 대상 Design 파일과 페이지에서 사용자가 등록된 Figma Flow를 엽니다. Codex에서 계획을 준비하고 실행합니다.

저장소 루트에서 실행합니다. `WORKSPACE`는 등록 경로, `TASK`는 작업 키, `PLAN`은 계획 JSON 경로입니다. `FILE_KEY`와 `PAGE_ID`에는 실제 값을 넣습니다.

```sh
python3 -B tools/figma_workspace.py prepare --workspace "$WORKSPACE" \
	--key "$TASK" --title "Asset exchange" --kind native-edit --project trail-cards -- --plan "$PLAN"
python3 -B tools/figma_workspace.py list --workspace "$WORKSPACE"
python3 -B tools/figma_control.py run --workspace "$WORKSPACE" --key "$TASK" \
	--operation read --file-key "$FILE_KEY" --page-id "$PAGE_ID" --expected-revision "$REVISION"
python3 -B tools/figma_control.py status --workspace "$WORKSPACE" --id "$OPERATION_ID"
```

`REVISION`은 현재 서명된 작업의 revision이고 `OPERATION_ID`는 `run`이 돌려준 ID입니다. `state: ok`를 확인한 뒤 영수증의 `readback`을 열어 각 `items[].status`까지 확인합니다. 읽기 성공과 항목 성공은 따로 기록됩니다.

계획의 최상위 필드는 `schema: "figma-flow-native-edit-plan-v1"`, `file_key`, `page_id`, `asset_exchange`입니다. `asset_exchange.mode`에 따라 다음 절차를 사용합니다.

## 내보내기

`mode: "export"`는 `read`로 실행합니다. `items`에 현재 페이지의 정확한 `node_id`, `filename`, `format`을 1~32개 지정합니다. `selection: "ids"`는 계획의 노드만 읽습니다. `"current"`는 현재 선택이 계획에 적은 고유 노드 ID 집합과 정확히 일치해야 합니다. 같은 노드에 다른 출력 파일을 지정할 수 있습니다. 파일명은 영숫자로 시작하는 최대 120자의 영숫자, 점, 밑줄, 하이픈 조합입니다. 형식에 맞는 확장자를 쓰고 대소문자를 무시해도 이름이 고유해야 합니다. 운영체제 예약 이름은 거절됩니다.

PNG와 JPG에는 `scale`(0 초과 4 이하), `width`, `height` 중 하나를 지정할 수 있습니다. 너비와 높이 요청값은 1~4,096의 정수입니다. SVG는 텍스트를 윤곽선으로 내보냅니다. 항목당 최대 2,000,000바이트, 요청 전체의 base64 최대 5,000,000자, 로컬 읽기 자료 최대 8,000,000바이트입니다. 로컬 검사에서 출력의 각 변은 0 초과 32,768 이하입니다. 파일의 실제 `output_size`와 Figma 노드의 `layer_size`는 별도로 읽습니다. [제한값](../library/runtime-limits.json)

성공한 항목에는 노드 유형과 조회 가능한 main component, 변형 속성, 오버라이드, 변수 모드, 이미지 참조가 포함됩니다. 읽을 수 없는 필드는 `unavailable_fields`를 확인합니다. 이 정보는 로컬 비교에도 쓰입니다.

## 컴포넌트 검색과 배치

1. `mode: "find"`의 각 항목에 고유한 `id`를 넣습니다. 현재 페이지의 로컬 컴포넌트와 세트를 이름으로 찾으려면 `name`을 지정합니다. 대소문자를 무시한 부분 검색이며 최대 32건이 반환됩니다. 실제 노드 링크가 있으면 `url`에 Figma의 HTTPS `/design/` 또는 `/file/` 주소와 `node-id`를 넣습니다. 링크가 서명된 페이지의 main, 세트 또는 배치된 인스턴스를 가리키면 그 원본을 조회합니다. 원격 인스턴스의 일반 getter를 사용할 수 없을 때는 같은 인스턴스의 네이티브 JSON에서 일치하는 원본 키만 추출합니다. 다른 파일 링크라면 원본 파일과 페이지에 맞춰 새 `find`를 준비하고 거기서 키를 읽습니다.
2. 게시된 에셋은 `kind: "component"` 또는 `"component_set"`과 정확한 게시 `key`를 사용합니다. 파일 키와 노드 ID는 각자 다른 입력입니다. 대상 페이지의 `read`는 로컬 정의와 최대 128개 인스턴스에서 관찰할 수 있는 main 또는 세트를 찾습니다. 결과가 없고 원본을 열 수 없다면 제공받은 게시 키 또는 아래 REST 조회 결과로 검색합니다. 이 키의 가져오기가 필요한 경우 같은 서명된 `find`를 `--operation apply`로 실행합니다. `library`는 요청한 이름을 표시하는 선택 필드입니다. Figma에서 게시 여부와 라이브러리 접근·활성화 상태를 확인합니다.
3. `mode: "place"`에서 `id`, `parent_id`, 교체 시 `target_id`만 넣어 `read`를 실행합니다. 부모는 잠금이 풀린 현재 페이지의 Frame 또는 네이티브 Slot입니다. 교체 대상은 부모의 직계 자식이며, 직계 자식은 최대 128개입니다. 각 항목의 `before`를 복사해 배치 계획을 새로 서명합니다.
4. 배치 항목에 `source`와 `before`를 넣습니다. 새로 배치할 때는 부모 기준 `position: {x, y, width, height}`를 지정합니다. 좌표는 ±100,000 이내, 크기는 0.01~32,768입니다. 명시 좌표로 새로 배치할 때 GRID는 지원 범위 밖입니다. 교체 항목은 `target_id`를 사용하고 `position`은 생략합니다. 로컬 파일의 `source`는 `kind`, 계획 파일 기준 상대 `path`, `sha256`입니다. 심볼릭 링크는 허용하지 않으며 요청 전체 로컬 입력은 최대 4,000,000바이트입니다.
5. 컴포넌트 `source`에 관찰한 `kind`, `name`, `key`, `fingerprint: {width, height, variant_properties}`를 넣습니다. 같은 페이지의 로컬 원본을 고정하려면 `node_id`를 추가합니다. 세트라면 세트 키와 선택한 `variant_key`, 그 변형의 fingerprint를 사용합니다. `properties`에는 정확한 네이티브 속성 이름과 TEXT 문자열 또는 BOOLEAN 값을 지정합니다. `--operation apply`로 실행한 뒤 실제 노드 ID, 링크, 위치, main과 속성 값을 확인합니다. 인스턴스 교체는 기존 ID, 레이아웃, 형제 순서와 유지해야 할 오버라이드를 비교합니다. 유지 여부를 확인할 수 없거나 대상이 `before`와 달라지면 항목 오류가 반환됩니다. [배치 검증 코드](../figma-bridge/asset_place.js)

## 형식과 확인 범위

표의 치수는 로컬 테스트가 실제로 읽은 테스트 파일의 값입니다. 배치 검사는 입력 바이트 검증 또는 모의 Plugin API에서 실행했습니다. 실제 Figma 파일의 렌더 결과와 REST 응답은 이 수치에 포함되지 않습니다. [출력 치수 검사](../tests/test_asset_exchange.py#L50) · [입력 검사](../tests/test_asset_place.py) · [배치 검사](../tests/test_asset_place.cjs)

| 입력 또는 형식 | Figma에 배치 | 내보내기와 로컬 검증 |
|---|---|---|
| SVG | 제한된 UTF-8 벡터를 편집 가능한 Frame 안에 배치합니다. 비율을 유지해야 합니다. 교체는 기존 Flow 소유 SVG Frame의 기록된 자식만 지원합니다. | `.svg`. 검사값 80×60 px. 독립 벡터와 허용된 로컬 참조를 검사하며 숫자 viewport 또는 viewBox가 필요합니다. 요소는 최대 10,000개입니다. |
| PNG | `png`. 한 변 최대 4,096px. | `.png`. 검사값 3×2 px. PNG 구조를 검사하고 IHDR을 읽습니다. |
| JPEG | `jpeg`. `.jpg`와 `.jpeg`, 한 변 최대 4,096px. | `JPG`로 요청합니다. `.jpg`와 `.jpeg`. 검사값 1,600×900 px. JPEG 프레임과 스캔을 검사합니다. |
| PDF | 미지원. | `.pdf`. 검사값 80×60 pt. 전통적인 xref와 직접 지정된 페이지 박스를 가진 단일 페이지만 허용합니다. `Rotate`와 `UserUnit`은 미지원입니다. |
| GIF, 동영상, 원격 미디어 URL | 이 에셋 배치 경로에서는 미지원. | 별도 원본과 애니메이션 추출은 미지원. |
| 바인딩된 채우기 스타일 또는 변수 | 래스터 교체는 채우기가 없거나 바인딩과 채우기 스타일이 없는 이미지 채우기 하나를 가진 사각형·Frame에 한합니다. 선택적으로 비특이 2×3 `crop` 변환을 지정합니다. | 조회 가능한 변수 모드와 이미지 참조를 기록합니다. 편집 가능한 스타일·변수 패키지 내보내기는 미지원. |
| 아카이브, 이용 권리 | 아카이브 가져오기와 권리 확인은 미지원. | `save`는 검증된 개별 파일을 저장합니다. 소비자 매핑의 `license`는 기록용이며 제품 사용 권리는 별도로 확인합니다. |

## 로컬 파일에 선택 반영

`asset_exchange.py`는 현재 작업공간에서 확인할 수 있는 서명된 작업과 성공한 내보내기 영수증을 대조합니다. 받은 바이트의 해시와 치수를 검사한 뒤 `index`에서 인벤토리를 보여 주고, `save`에서 기존 출력 폴더에 개별 파일을 저장합니다. `save`는 내용이 같으면 `unchanged`, 기존 파일의 내용이 다르면 `conflict`입니다.

`diff`는 같은 작업공간·파일·페이지·프로젝트에 속한 두 내보내기 결과를 파일명별로 비교합니다. 바이트, 노드 ID, main 키, 변형, 오버라이드, 변수 모드와 이미지 참조를 확인합니다. 한쪽에서 관찰할 수 없는 변경 여부는 `null`입니다. 두 내보내기의 서명을 함께 확인할 수 있게 각각 다른 작업 키를 유지합니다.

`preview`는 고른 소비자 ID의 대상 경로, 현재 바이트와 새 바이트의 해시, 반영 가능 여부를 반환합니다. `apply`에 같은 범위와 `reviewed_sha256`을 넘기면 현재 파일을 다시 검사합니다. 일치하는 기준 해시에서만 갱신하며, 새 바이트가 이미 있으면 `unchanged`, 별도 수정이 있으면 `conflict`입니다. 항목별로 처리되므로 모든 선택 파일이 한꺼번에 반영된다고 가정하지 마세요.

매핑의 모든 행은 매번 검사합니다. ID와 경로가 고유하고 안전해야 하며, 파일 확장자는 내보내기 항목의 형식과 맞아야 합니다. 이번 내보내기에 없는 파일은 파일명의 확장자로 형식을 판단합니다. 내보내기에 반드시 들어 있어야 하는 파일은 `--select`로 고른 소비자의 파일뿐입니다. 한 카드만 다시 내보냈다면 그 카드만 선택해 미리 보고 적용할 수 있습니다. 선택한 파일이 내보내기에 없으면 해당 대상은 `stage: "select-input"` 오류입니다.

대상마다 `before_sha256`(실행 전에 읽은 값)과 `after_sha256`(실행 후 다시 읽은 값)이 있고, `current_sha256`은 `after_sha256`과 같습니다. `written`은 다시 읽은 바이트가 새 바이트와 같을 때만 반환합니다. `conflict`에는 `reason`이 있습니다. 예를 들어 검토한 기준과 파일이 다르면 `Target bytes differ from the reviewed baseline`이고, 하드 링크가 걸린 파일이면 링크 수와 함께 교체하지 않은 이유를 알려 줍니다. 바이트가 없는 대상은 내보내기 항목의 `stage`와 `reason`을 그대로 가져오고, 파일 쓰기 중 OS 오류는 `stage: "publish"`입니다.

모든 명령의 결과 맨 앞에는 `summary`가 있습니다. `items`는 내보내기 항목의 `total`·`ok`·`error`·`outcome`, `targets`는 대상의 `total`·`succeeded`·`conflict`·`error`·`outcome`입니다. `--mapping`을 지정하면 `inputs`가 매핑의 모든 소비자 파일이 이번 내보내기에서 성공(`available`)·실패(`error`)·누락(`absent`)인 수를 보여 줍니다. `outcome`은 `none`, `complete`, `partial`, `failed` 중 하나입니다. 실행이 거절되거나 대상에 `conflict`·`error`가 있으면 종료 코드는 2입니다. `--select` 없는 `index`와 `diff`는 읽기만 하므로 일부 항목이 실패해도 0으로 끝납니다. 이때는 `summary.items.outcome`으로 완전성을 확인하세요. `--rebaseline`은 선택한 파일의 기준을 이전 내보내기 SHA로 잡습니다. 이 옵션을 쓸 때 이전과 현재 영수증에 해당 파일의 검증된 바이트가 모두 있어야 합니다. [명령 예제](../examples/asset-exchange/README.md)


기존 미디어 인덱스를 연결하려면 소비자 매핑에 `capture_index: {path, sha256}`를, 해당 소비자에는 `source_asset: {path, sha256}`를 지정합니다. 두 경로는 프로젝트 기준입니다. `index`는 파일 바이트와 핀을 대조한 뒤 캡처 출처, 형식과 연결된 화면을 반환합니다. 라이선스 근거는 확인한 소비자에만 기록하세요. 이미 변경한 에셋 파일을 원본 핀으로 사용하려면 별도 원본 사본을 보존해야 합니다.

다른 편집기가 최종 확인과 파일 교체 사이에 파일을 저장하면 Flow는 치환된 항목을 비공개 복구 경로에 보존하고 해당 항목의 오류로 경로를 돌려줍니다. 이 경우 자동 재적용 전에 대상과 복구 파일을 비교하세요. OS가 원자적 교환을 제공하지 않으면 기존 파일 갱신을 중지합니다. 교환이 끝난 뒤에도 다른 프로그램이 이전 파일 디스크립터를 붙잡고 쓰는 경우까지 추적하지는 않습니다.

## 이전 `code.js` 로딩 실패 진단

과거 로딩 실패는 별도 진단 기록입니다. 실제로 다시 실행해 같은 오류를 확인한 경우에만 재현으로 기록합니다. 로딩에 실패하면 Figma의 원문 오류와 시각을 보관하고, 등록된 manifest가 가리키는 `code.js`, 준비한 revision, 열린 플러그인의 세대와 `status`를 대조합니다. 새 작업을 준비한 뒤 이전 세대가 열려 있다면 같은 등록 플러그인을 다시 엽니다. 아직 처리 중인 요청이 있으면 먼저 종료 상태를 확인합니다. 접수된 쓰기의 상태가 불확실하면 현재 파일을 다시 읽습니다. [등록 플러그인 복구](guide.md#11-대화-프로필-승인과-결과는-codex에서-관리)

## 선택 사항인 REST 조회

토큰이 준비된 환경에서 `FIGMA_TOKEN`을 읽습니다. `--auth pat`가 기본이며 OAuth에는 `--auth oauth`를 씁니다. 토큰을 명령 인자나 로그에 붙이지 마세요.

```sh
python3 -B tools/asset_library.py resolve "$SOURCE_URL" --kind component \
	--fallback-key "$PUBLISHED_KEY" --auth pat
python3 -B tools/asset_library.py diagnose "$SOURCE_URL" --auth pat
```

`resolve`는 `library_content:read` 권한으로 게시 컴포넌트와 세트를 조회합니다. 최대 8개 파일 키나 링크를 받고 `--library`, `--kind component_set`, `--name`, `--key`, `--node-id`로 범위를 좁힐 수 있습니다. 이름 비교는 대소문자를 구분한 완전 일치입니다. 게시 조회가 불가능하고 매치가 없을 때 명시한 `--fallback-key`가 `verified: false`로 반환될 수 있습니다. 성공적으로 조회했지만 일치 항목이 없을 때는 이 대체 키를 내놓지 않습니다. 키가 유효한지는 서명된 `find`의 네이티브 결과에서 확인합니다.

`diagnose`는 링크의 `node-id` 또는 `--node-id`를 사용하며 `file_content:read` 권한이 필요합니다. `nodes`와 `render_url`을 따로 호출하고, 발급된 URL이 있을 때만 허용된 호스트에서 토큰 없이 SVG를 내려받아 확인합니다. 응답에 토큰이나 서명 URL은 실리지 않습니다. `403 forbidden`은 해당 단계의 응답입니다. 토큰 종류·scope와 계정의 파일 권한을 확인하세요. 렌더 URL 발급 단계에서 403이면 `download`는 `skipped`입니다. 저장소의 403 검사는 모의 응답을 사용합니다. [REST 단계별 검사](../tests/test_asset_library.py#L149)

## 실제 Design 왕복 검수

2026-11-30에 등록된 Flow로 [Material 3 Design Kit](https://www.figma.com/community/file/1035203688168086460/material-3-design-kit)의 Checkboxes를 산책로 카드 두 장에 배치했습니다. 명시적인 게시 키 가져오기에서 컴포넌트와 컴포넌트 세트 모두 원격 정의를 반환했습니다. 세트의 실제 변형은 30개였습니다. SVG 왕복에는 REST 자격 증명을 사용하지 않았습니다.

| Design에서 한 일 | 실제 관찰 |
|---|---|
| Ridge walk에 Selected, Quiet inlet에 Unselected 배치 | 서로 다른 게시 main 키가 같은 세트에 연결됐습니다. 두 SVG 모두 48 × 48 px로 해석됐고 로컬 브라우저에서 둘 다 디코딩됐습니다. |
| Quiet inlet에서 Indeterminate로 교체하고 포커스 표시 설정 | 인스턴스 ID, 부모 기준 위치 (18, 20), 크기 48 × 48 px가 유지됐습니다. 새 main 키와 BOOLEAN 속성 true를 읽었습니다. 이 카드의 SVG만 바뀌었습니다. |
| 로컬 파일을 수동으로 바꾼 뒤 선택 적용 | 해당 파일은 conflict였고 수동 수정의 해시는 유지됐습니다. 같은 정상 적용을 반복하면 unchanged였습니다. |
| 두 번째 노드 ID를 누락된 노드로 지정 | 첫 번째 SVG는 저장됐고 두 번째는 target 단계 오류였습니다. |
| 로컬 SVG와 PNG 삽입 | SVG는 편집 가능한 벡터 자식, PNG는 이미지 채우기로 생성됐습니다. 두 레이어 모두 (136, 20), 48 × 48 px였으며 PNG는 FILL과 항등 이미지 변환을 반환했습니다. |

실제 출력의 치수는 SVG 48 × 48 px, PNG 96 × 96 px(2배), JPG 48 × 48 px 및 96 × 96 px(너비 지정), PDF 48 × 48 pt였습니다. 변수 모드는 인스턴스에서 읽을 수 있는 명시적 모드와 해석된 모드를 기록합니다. 외부 라이브러리의 스타일이나 변수를 독립적으로 복제하거나 원본을 다시 게시하는 기능은 이 경로의 범위 밖입니다.

처음에는 외부 main getter가 실패해 인스턴스의 네이티브 JSON에서 키를 확인했습니다. 한 번의 라이브러리 가져오기는 실행 시작 후 만료됐습니다. 원래 서명된 작업으로 키 두 개를 다시 읽고 확인한 뒤 후속 배치를 진행했습니다. 첫 JPG와 한 SVG 읽기에서도 일부 실패가 있었고, 재검사에서 위 치수를 얻었습니다. REST 403 검사는 응답을 주입해 단계별로 검증했습니다.

1.2.0의 실제 Desktop 패널에서는 Figma 창 제목에 제품명이 한 번 표시되고 본문에는 요청 대기와 연결 상태가 남았습니다. 최종 패널 빌드로 같은 인스턴스를 Error selected로 바꾸고 포커스 표시를 껐을 때, 새 SVG의 색과 체크 모양 및 BOOLEAN 속성이 바뀌었습니다. 45초 렌더 한도에서 두 카드 모두 SVG를 반환했습니다. 로컬 브라우저가 읽은 두 SHA-256은 각 영수증과 일치했습니다.
