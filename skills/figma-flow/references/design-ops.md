# 캔버스에 그리고 고치기 (design-ops)

Figma Design 캔버스에서 화면·컴포넌트·변수·스타일을 만들거나 고칠 때 쓰는 기본 경로다. JSON 문서 하나가 한 번의 변경이다. 플러그인은 문서마다 다시 열지 않는다. 기능별 가능 여부는 [Figma Design 기능 목록](../../../docs/figma-capabilities.md)에 있다.

시작 검사와 연결은 그대로다. `plugin_startup.py require`를 통과하고, 플러그인이 대상 페이지에 열려 있고, `figma_control.py serve`가 실행 중이어야 한다. 아래 명령에서 `$LIVE`는 `--workspace "$WORKSPACE" --file-key "$FILE_KEY" --page-id "$PAGE_ID"`를 줄인 표기이므로 실행할 때는 세 옵션을 그대로 적는다. `./run`은 미리 만든 작업 폴더다.

## 언제 이 경로를 쓰고, 언제 쓰지 않나

| 요청 | 경로 |
| --- | --- |
| 화면 추가, 레이어 수정, 컴포넌트·토큰·프로토타입·모션 만들기 | 이 문서 |
| 새 제품이나 캠페인의 방향을 고르는 요청 | 먼저 [방향·검토](direction-selection.md). 방향이 정해진 뒤 캔버스 작업은 이 문서 |
| graph 정본과 값을 맞추는 동기화, 요구사항에 묶인 가져오기 | `prepare --kind sync` / `import` ([토큰 동기화](token-sync.md)) |
| 검토한 revision과 이전 값에 고정한 제한 수정, 실행 전 계획의 해시 승인 | `prepare --kind native-edit` |
| 기존 페이지의 반복 값·블록을 한꺼번에 정리 | `figma_refactor.py` |
| 실제 웹 화면을 편집 가능한 레이어로 변환 | [웹 화면 변환](../../../docs/web-design-capture.md) |
| 영수증이 필요한 에셋 저장과 라이브러리 배치 | [에셋 교환](../../../docs/asset-exchange.md) |
| 개발 전달 | 캔버스 작업 뒤 [필수 네이티브 전달 검사](local-design-audit.md#필수-네이티브-전달-검사) |

`applied`는 값이 들어갔다는 뜻이다. 사용자 승인, 네이티브 전달 검사, 디자인 검토를 대신하지 않는다. 문구 하나 같은 작은 수정의 끝은 [완료 기준](#완료-기준)에 있다.

## 순서

1. **보기.** 페이지 구조와 파일이 이미 가진 것을 먼저 읽는다. 고칠 레이어는 값과 이미지도 읽는다.

   ```sh
   python3 -B tools/design_ops.py look --outline $LIVE
   python3 -B tools/design_ops.py look --list styles,variables,components $LIVE
   python3 -B tools/design_ops.py look --list library-variables $LIVE
   python3 -B tools/design_ops.py look --node 12:30 $LIVE --out-dir ./run/look
   ```

   `--outline`은 ID·종류·이름·크기·문구만 보여 준다. 기본은 페이지 전체, 깊이 3이다. 사용자가 고른 레이어는 ID 대신 `selection`으로 쓴다. `--outline`은 `--node`·`--render`와 함께 쓸 수 없다.

   `library-variables`는 파일에 켜 둔 팀 라이브러리의 변수를 이름과 키로 보여 준다. `{"$var": "key:<40자리 키>"}`로 쓰면 파일에 가져와 연결한다. `no-library-variables` 경고는 켜 둔 라이브러리에 변수가 없다는 뜻이다. 라이브러리는 사용자가 Figma의 Assets 패널에서 켠다. `unsupported-in-this-figma`이면 플러그인을 다시 게시하고 연다.

2. **정하기.** 누가 무엇을 하는 화면인지, 가장 중요한 한 가지, 실제 문구, 글자 크기 단계, 강조색을 쓰는 곳을 한두 문장으로 정한다. 파일에 있는 변수·스타일·컴포넌트를 먼저 쓰고 없는 것만 만든다. 판단 기준은 [시각 품질 요구사항](visual-quality.md)이다. 원하는 화면이 `design_patterns.py list`에 없으면 [맞는 패턴이 없을 때](#맞는-패턴이-없을-때)를 따른다.

3. **재료 고르기.** 새로 시작할 때만 필요하다. 셋 다 design-ops 문서를 출력하므로 그대로 실행하거나 고쳐 쓴다.

   ```sh
   python3 -B tools/design_craft.py theme --brand "#2F6B4F" --script ko > ./run/theme.json
   python3 -B tools/design_craft.py ops --brand "#2F6B4F" --script ko > ./run/theme-ops.json
   python3 -B tools/design_kit.py build button --brand "#2F6B4F" --script ko > ./run/button.json
   python3 -B tools/design_patterns.py build settings --brand "#2F6B4F" --script ko --width 390 --mode both > ./run/settings.json
   ```

   `theme`은 색·글자·간격·그림자 값이고 `ops`는 같은 값을 Figma 변수와 스타일로 만드는 문서다. 키트와 패턴은 필요한 변수·스타일을 문서 안에 함께 담는다. 색을 바꿔 다시 실행하면 같은 이름의 변수와 스타일이 새 값으로 바뀐다. 기본 이름은 `Kit Color/…`, `Kit/heading/lg`처럼 `Kit`로 시작하고, 휴대폰 화면은 `Kit mobile Color/…`처럼 종류가 붙는다. 한 파일에 디자인 시스템이 둘이면 `--prefix Shop`으로 이름을 나누고, 테마·키트·패턴에 같은 값을 준다. `--surface`도 같게 준다. 종류마다 글자 크기가 달라서, 이름만 같으면 나중 문서가 앞의 스타일을 바꾼다.

   | 옵션 | 쓰는 때 |
   | --- | --- |
   | `--voice craft` · `bold` · `soft` | 제목 글꼴, 모서리, 회색의 성격을 브랜드에 맞춘다. 기본 `plain`은 매일 쓰는 업무 도구용이다 |
   | `--variant` | 같은 화면의 다른 구성. 이름은 `list`에 있다 |
   | `--heading "FAMILY"` | 제목 글꼴 하나를 직접 고른다. 파일에서 쓸 수 있는지 `look --list fonts:FAMILY`로 먼저 본다 |
   | `--content SET` 또는 `FILE` | 예시 문구를 바꾼다. 세트 이름은 `list`의 `saas-en`, `travel-ko` 등이고, 파일은 바꿀 부분만 적은 JSON이다 |
   | `--exact-brand` | 버튼에 브랜드 색을 그대로 쓴다. 읽히지 않으면 글자색을 바꾼다 |
   | `--single-mode light` | 모드를 하나만 쓴다. 플랜이 모드를 하나만 허용하는 파일(Starter)에 필요하다 |
   | `--at X,Y` | 놓을 자리를 직접 정한다. 없으면 이미 있는 화면의 오른쪽에 놓고, 다시 실행해도 옮겨 둔 자리를 지킨다. 적은 자리는 기존 화면을 피하지 않는다 |

   예시 문구와 숫자는 제품의 실제 내용으로 모두 바꾼다. 남은 예시는 표준 오류의 `note`와 검사의 `sample-content`가 알려 준다. 빈 목록(`"classes": []`)은 그 부분을 뺀다. 랜딩 화면은 `"sections": {"landing": ["Opening", "Classes"]}`로 구역을 고르고 순서를 정한다. 아이콘 색은 인스턴스 안의 선을 바꾼다. 예: `"target": "card/Icon/Stroke"`.

4. **검사.** `check`는 Figma 없이 문서의 모든 오류를 위치와 함께 보여 준다. 새 화면은 근사 미리보기로 큰 문제를 먼저 잡는다. 이 그림은 Figma 렌더가 아니다.

   ```sh
   python3 -B tools/design_ops.py check ./run/settings.json
   python3 -B tools/design_preview.py ./run/settings.json --out ./run/preview --node "Settings, 390" --lint --profile mobile
   ```

5. **실행.** 이름과 글꼴이 파일에 있는지 먼저 보려면 `--dry-run`을 붙인다. 이때 아무것도 바꾸지 않는다.

   ```sh
   python3 -B tools/design_ops.py run ./run/settings.json $LIVE --out-dir ./run/round-1 --profile mobile
   ```

6. **PNG 보기.** 결과의 `renders[].path`를 모두 이미지로 열어 본다. 위계, 정렬, 잘린 글자, 간격, 대비, 어색한 줄바꿈을 본다. `mismatches`, `warnings`, `lint`도 읽는다. 명령의 성공만으로 끝내지 않는다.

   `run`과 `look`은 전체 이름과 목록을 `--out-dir`의 `refs.json`, `lists.json`, `inspect.json`에 쓰고 화면에는 개수와 바깥 레이어만 보여 준다. 스크립트에서는 화면 출력 대신 이 파일을 읽는다.

7. **고치기.** 고칠 것을 적고 그 부분만 담은 문서를 다시 실행한다. 최대 3회다. 라운드마다 다른 `--out-dir`에 저장해 앞뒤 PNG를 비교하고 더 나은 쪽을 남긴다. 나빠졌으면 이전 값을 다시 쓴다. 3회 뒤에도 남은 문제는 숨기지 않고 보고한다.

8. **보고.** 만든 레이어의 이름과 ID, 마지막 PNG 경로, 고친 횟수, 남은 문제, 확인하지 못한 것을 적는다. 프로토타입과 모션은 값만 확인했으면 재생은 미확인이라고 쓴다.

## 완료 기준

`run`은 끝난 작업의 크기를 `completion.scope`로 알려 준다. 남은 일은 `completion.before_done`에 있다.

| 범위 | 해당하는 작업 | 완료라고 말하기 전에 할 일 |
| --- | --- | --- |
| `edit` | 이미 있는 레이어 5개 이하의 값만 바꿨다. 예: 버튼 문구 하나, 색 하나, 인스턴스 속성 하나 | `applied`이고 `mismatches`가 없다. 그 레이어의 PNG를 직접 열어 확인한다. 바꾼 레이어, 이전 값과 새 값을 보고한다 |
| `screen` | 레이어를 만들거나 옮기거나 지웠다. 원본 컴포넌트, 변수, 스타일, 프로토타입 연결, 개발 상태를 바꿨다. 또는 레이어 6개 이상을 바꿨다 | 위의 순서 전체. 개발에 넘기려면 [필수 네이티브 전달 검사](local-design-audit.md#필수-네이티브-전달-검사)도 통과해야 한다 |

작은 수정에는 전달 검사, 화면 명세, 디자인 검토 영수증, graph 스냅샷을 만들지 않는다. 그 대신 "전달 완료"나 "디자인 검토 통과"라고도 말하지 않는다. 한 요청을 여러 문서로 나눠 실행했으면 합친 범위로 판단한다. 앞서 전달한 화면을 고쳤으면 그 전달 기록이 이전 화면의 것임을 알린다. `check_project.py`는 프로젝트 전달을 판정하는 명령이라 언제나 전체 규칙을 적용한다.

## 맞는 패턴이 없을 때

패턴은 흔한 화면의 출발점이다. 다음 경우에는 쓰지 않고 문서를 직접 쓴다.

- `list`에 없는 화면이다.
- 파일에 이미 화면과 컴포넌트가 있다. 그 파일의 간격·모서리·컴포넌트를 `look`으로 읽어 따른다.
- 패턴의 절반 넘게 지우거나 옮겨야 한다.
- 포스터·썸네일·초대장처럼 한 장으로 끝나는 그래픽이다. 이때 검사는 `--profile graphic`이다.

순서는 이렇다.

1. **한 문장으로 정한다.** "누가, 어디서, 무엇을 알려고 여는가." 답이 화면에서 가장 큰 글자가 된다.
2. **내용의 모양을 찾는다.** 줄 서기는 순서, 예약은 시간, 비교는 열, 지도는 위치다. 카드 목록으로 시작하지 않는다. 테두리와 배경은 하나만 구분할 때 쓴다.
3. **문구를 먼저 쓴다.** 실제 이름·숫자·시간을 넣는다. 가장 긴 값과 빈 값도 정한다.
4. **글자 단계는 세 개 이하, 강조색은 한 곳.** 나머지는 크기와 간격으로 구분한다. 묶음 안의 간격은 묶음 사이 간격의 절반 이하로 둔다.
5. **재료만 가져온다.** `design_craft.py ops`로 변수와 스타일을 만들고, 버튼처럼 상태가 있는 부분은 `design_kit.py`의 컴포넌트를 인스턴스로 쓴다.
6. **미리보기로 두 구성을 비교**하고 나은 쪽만 실행한다.

병원 대기 순서 화면의 예다. 질문은 "언제 들어가나"이므로 남은 시간이 제목이고, 내용의 모양은 줄이다. 강조색은 내 번호 한 곳에만 있다. `design_craft.py ops --brand "#1F6F8B" --script ko`를 먼저 실행한 파일을 가정한다.

```json
{
  "ops": [
    {"type": "FRAME", "key": "ticket", "as": "screen", "name": "Waiting ticket", "size": [390, 844], "layout": "column", "gap": {"$var": "Kit Dimension/space/32"}, "padding": [64, 24, {"$var": "Kit Dimension/space/32"}, 24],
     "fill": {"$var": "Kit Color/bg/canvas"}, "children": [
      {"type": "TEXT", "key": "ticket/clinic", "name": "Clinic", "text": "한빛소아과 · 2진료실", "w": "fill", "textStyle": "Kit/body/md", "fill": {"$var": "Kit Color/text/secondary"}},
      {"type": "FRAME", "key": "ticket/turn", "name": "Turn", "layout": "column", "gap": {"$var": "Kit Dimension/space/8"}, "w": "fill", "children": [
        {"type": "TEXT", "key": "ticket/turn/wait", "name": "Wait", "text": "앞에 3명, 약 12분", "w": "fill", "textStyle": "Kit/heading/xl", "fill": {"$var": "Kit Color/text/primary"}},
        {"type": "TEXT", "key": "ticket/turn/help", "name": "Help", "text": "두 명 남으면 알려 드려요. 밖에서 기다려도 됩니다.", "w": "fill", "textStyle": "Kit/body/lg", "fill": {"$var": "Kit Color/text/secondary"}}]},
      {"type": "FRAME", "key": "ticket/line", "name": "Queue", "layout": "column", "gap": {"$var": "Kit Dimension/space/16"}, "w": "fill", "children": [
        {"type": "FRAME", "key": "ticket/line/ahead", "name": "Ahead", "layout": "column", "gap": {"$var": "Kit Dimension/space/12"}, "padding": [0, 20], "w": "fill", "children": [
          {"type": "TEXT", "key": "ticket/line/ahead/24", "name": "Now", "text": "24 · 진료 중", "w": "fill", "textStyle": "Kit/body/lg", "fill": {"$var": "Kit Color/text/secondary"}},
          {"type": "TEXT", "key": "ticket/line/ahead/25", "name": "Next", "text": "25", "w": "fill", "textStyle": "Kit/body/lg", "fill": {"$var": "Kit Color/text/secondary"}},
          {"type": "TEXT", "key": "ticket/line/ahead/26", "name": "Before you", "text": "26", "w": "fill", "textStyle": "Kit/body/lg", "fill": {"$var": "Kit Color/text/secondary"}}]},
        {"type": "FRAME", "key": "ticket/line/mine", "name": "Mine", "layout": "row", "justify": "between", "align": "center", "padding": [{"$var": "Kit Dimension/space/16"}, 20], "w": "fill", "radius": {"$var": "Kit Dimension/radius/card"}, "fill": {"$var": "Kit Color/accent/subtle"}, "children": [
          {"type": "TEXT", "key": "ticket/line/mine/number", "name": "Number", "text": "27", "textStyle": "Kit/metric/lg", "fill": {"$var": "Kit Color/accent/text"}},
          {"type": "TEXT", "key": "ticket/line/mine/name", "name": "Name", "text": "김하윤", "textStyle": "Kit/heading/sm", "fill": {"$var": "Kit Color/accent/text"}}]}]},
      {"type": "FRAME", "key": "ticket/space", "name": "Space", "w": "fill", "h": "fill", "fills": []},
      {"type": "FRAME", "key": "ticket/leave", "name": "Give up turn", "layout": "row", "justify": "center", "align": "center", "w": "fill", "h": 48, "radius": {"$var": "Kit Dimension/radius/control"}, "stroke": {"color": {"$var": "Kit Color/border/control"}, "width": 1, "align": "inside"}, "children": [
        {"type": "TEXT", "key": "ticket/leave/label", "name": "Label", "text": "순서 포기하기", "textStyle": "Kit/label/lg", "fill": {"$var": "Kit Color/text/primary"}}]}]}
  ],
  "render": ["screen"],
  "inspect": ["screen"]
}
```

실제 작업에서는 `Give up turn`을 키트의 버튼 인스턴스로 바꾸고, 호출됨·지나감·오프라인 상태도 만든다.

## 문서 쓰는 법

전체 연산은 `catalog`, 하나의 형식은 `catalog NAME`, 묶음은 `catalog --group layout`으로 본다. 외워서 쓰지 말고 확인한다.

```json
{
  "ops": [
    {"type": "FRAME", "key": "invite", "as": "card", "name": "Invite card", "w": 360, "layout": "column", "gap": 16, "padding": 24, "radius": 12,
     "fill": {"$var": "Color/bg/surface"}, "stroke": {"color": {"$var": "Color/border/subtle"}, "width": 1, "align": "inside"},
     "children": [
       {"type": "TEXT", "key": "invite/title", "name": "Title", "text": "Invite your team", "w": "fill", "textStyle": "heading/sm", "fill": {"$var": "Color/text/primary"}},
       {"type": "TEXT", "key": "invite/help", "name": "Help", "text": "They can edit after they accept.", "w": "fill", "textStyle": "body/md", "fill": {"$var": "Color/text/secondary"}},
       {"type": "INSTANCE", "key": "invite/send", "as": "send", "name": "Send", "component": "12:90"}
     ]},
    {"op": "instance-props", "target": "send", "values": {"Label": "Send invites"}}
  ],
  "render": ["card"],
  "inspect": ["card"]
}
```

- **레이어 지정**: 노드 ID, 앞에서 붙인 `as`, `page`, `selection`. 인스턴스 안은 `"card/Icon/Stroke"`처럼 이름이나 ID로 내려간다. 정확히 하나만 맞아야 한다. 값은 `{"$var": "Collection/name"}`, `{"$style": "Name"}`, `{"$ref": "as"}`, `{"$image": "name"}`. 이미지는 문서의 `images`에 이름과 로컬 경로로 적는다.
- **줄임 표기**: `text`, `w`·`h`(숫자, `hug`, `fill`), `size`, `layout`(`row`·`column`·`grid`), `gap`, `padding`, `justify`, `align`, `radius`, `fill`, `stroke`, `shadow`, `font`(`"Inter/Semi Bold"`), `typography`. `typography`와 이름으로 쓰는 `shadow`는 문서에 `theme`이 있어야 한다.
- **기존 값 지키기**: 읽은 값에 기대어 고칠 때 `expect`를 붙인다. 그 사이 사용자가 바꿨으면 `expect-mismatch`로 멈춘다.
- **크기**: 그리드에는 `w`와 `h`가 필요하다. 그 축의 트랙이 모두 `FIXED`나 `HUG`면 생략할 수 있다. `x`와 `y`가 없는 새 화면은 기존 작업의 오른쪽 100px에 놓인다.
- **그리드의 자리**: `gridCell`이 없는 자식은 첫 빈칸에 들어간다. 자리를 정할 때는 그 그리드의 모든 자식에 `gridCell`을 적는다. `check`가 겹친 칸, 그리드 밖의 칸과 span, 트랙 수와 크기 목록의 차이, 채워진 칸보다 적은 트랙 수를 잡는다. 레이아웃 가이드(`layoutGrids`)의 `layout-grid-conflict`는 Figma가 무시하는 값이나 프레임에 들어가지 않는 단을 뜻한다.
- **영상**: 채우기는 `{"video": "clip"}`이고 파일은 `images`에 적는다(MP4·MOV·WebM, 유료 플랜의 파일). 움직이는 프레임은 `"render": [{"target": "scene", "format": "MP4", "fps": 24, "quality": "MEDIUM"}]`이나 `look --render 12:30 --format GIF`로 내보낸다. 페이지 바로 아래의 프레임이고 안에 애니메이션이 있어야 한다. 응답은 8MB까지다.
- **3D**: 도는 층에 `transform3d`(`FIXED_ORDER`)를, 부모 프레임에 `"scene3d": {"perspective": 800}`를 준다. 회전은 `motion-track`의 `TRANSFORM_3D_ROTATION_Y`로 움직인다. `preserve3d: true`면 멈춘 그림에서 부모 면 뒤로 넘어간 부분이 가려지므로 영상으로 확인한다.
- **삭제**: 문서의 다른 연산이 끝난 뒤 실행된다. 같은 문서가 만들거나 다시 쓰는 레이어는 지울 수 없다(`deletes-own-result`).
- **프로토타입**: 시간은 밀리초다. 전환의 방향은 새 화면이 움직이는 쪽이다. 아래에서 올라오는 시트는 `move-in-top`이다. 실제 Figma에서는 확인하지 않았으므로 Present에서 본다.

```json
{
  "ops": [
    {"op": "set", "target": "12:30", "props": {"padding": 24, "gap": 16}, "expect": {"layoutMode": "VERTICAL"}},
    {"op": "text-edit", "target": "12:32", "edits": [{"replace": "Submit", "with": "Send request"}]},
    {"op": "set", "target": "12:34", "props": {"reactions": [{"on": "click", "to": "12:80", "animate": "smart", "duration": 300, "easing": "ease-out"}]}},
    {"op": "page-move", "target": "page", "index": 0}
  ],
  "render": ["12:30"]
}
```

[화면과 컴포넌트](../../../examples/design-ops/settings-screen.json), [기존 화면 수정](../../../examples/design-ops/edit-existing.json), [프로토타입](../../../examples/design-ops/prototype-flow.json) 예제가 있다.

### 같은 문서를 다시 실행하려면

- 레이어·컴포넌트·베리언트·슬롯에는 `key`를 붙인다. 같은 `key`가 있으면 새로 만들지 않고 고친다. **자식 레이어도 각각 `key`가 필요하다.** 부모에만 있으면 자식이 한 벌 더 생긴다. 키트와 패턴의 문서에는 모두 들어 있다.
- 스타일·컬렉션·변수·모드·속성에는 `ifExists`를 쓴다. `error`(기본)는 멈추고, `reuse`는 그대로 쓰고, `update`는 문서의 값으로 바꾼다.
- 복제(`clone`)에도 `key`를 붙일 수 있다.
- 자식의 순서는 문서를 따른다. 문서에 없는 레이어는 자리를 지킨다. `key`가 있지만 문서에서 빠진 레이어는 지우지 않고 `not-in-document`로 알린다.
- 사용자가 손으로 복사한 레이어는 건드리지 않는다(`copied-key`). 원본이 없고 복사본만 여럿이면 `ambiguous-key`로 멈춘다.
- 다른 페이지로 옮긴 화면과 컴포넌트는 그 페이지에서 고친다(`moved-to-other-page`).
- 컴포넌트는 파일에 한 벌만 둔다. 같은 키트나 화면 문서를 다른 페이지에서 실행하면 처음 만든 컴포넌트와 그것을 담은 프레임을 그 페이지에서 고치고, 새 페이지에는 인스턴스만 놓는다(`used-from-other-page`). 변수와 스타일은 이름으로 다시 쓴다. 화면과 컴포넌트 모음표는 페이지마다 새로 만든다. 따로 한 벌이 필요하면 `--prefix`로 이름을 나눈다.
- 다시 쓴 항목은 결과의 `reused`에 나온다.

### 사용자에게 알릴 경고

| `warnings[].code` | 뜻과 할 일 |
| --- | --- |
| `updated-existing` | 이미 있던 변수나 스타일의 값을 덮어썼다. 예전 값이 들어 있으니 무엇이 바뀌었는지 말한다 |
| `style-detached`, `binding-removed` | 직접 적은 값이 스타일이나 변수 연결을 대신했다. 의도가 아니면 이름으로 다시 연결한다 |
| `mode-value-copied` | 값을 주지 않은 모드에 첫 값을 넣었다. 다크 값을 정한다 |
| `undo-used` | 하나씩 되돌릴 수 없는 연산이 있어 Figma의 실행 취소로 되돌렸다. 먼저 페이지·스타일·변수를 실행 전과 비교했고 다른 사람의 변경이 없었다 |
| `swap-kept-size` | 교체 속성으로 넣은 부품이 옛 부품의 크기를 유지해 모양이 찌그러졌다. Figma가 인스턴스 안의 크기를 바꾸지 못하게 하므로, 넣은 컴포넌트를 HUG와 `minWidth`·`minHeight`로 바꾼다 |
| `used-from-other-page` | 다른 페이지에 있는 컴포넌트를 다시 썼다. 고친 값은 그 페이지에도 보인다 |
| `render-failed` | 적용은 됐고 이미지만 없다. `look --node`로 다시 읽는다 |
| `font-unavailable` | 그 글꼴을 쓸 수 없다. 쓸 수 있는 글꼴을 `look --list fonts:FAMILY`로 찾는다 |
| `layers-kept` | 새 SVG에 없는 레이어를 남겨 두었다. 필요 없으면 지운다 |
| `deleted-more` | 지운 레이어 목록이 길어 잘렸다. 개수를 함께 말한다 |

## 결과와 복구

종료 코드는 `0` 완료, `1` 문서 오류, `2` Figma가 적용하지 않았거나 결과를 모름이다.

| `status` | 뜻 | 할 일 |
| --- | --- | --- |
| `applied` | 적용하고 값을 다시 읽었다 | PNG를 본다. `mismatches`가 있으면 그 값은 요청과 다르다 |
| `checked` / `looked` | 바꾸지 않았다 | 계속한다 |
| `invalid` | 문서 오류. 보내지 않았다 | `errors[].path`를 모두 고친다 |
| `rejected` | 쓰기 전에 멈췄다 | `failed.at`의 연산을 고치고 다시 실행한다 |
| `rolled-back` | 중간에 실패해 전부 되돌렸다 | `failed.at`을 고친다. `safe_to_retry`가 `true`일 때만 다시 실행한다 |
| `rollback-conflict` | 되돌리기가 끝나지 않았다. 그 사이 사용자가 바꾼 값을 지켰거나, 하나씩 되돌릴 수 없는 연산이 남았다 | `rollback.conflicts`에 적힌 레이어와 연산을 읽고 사용자에게 알린다. 다시 실행하지 않는다 |
| `uncertain` | 보냈지만 답이 오지 않았다 | 결과의 `next` 명령으로 영수증을 읽는다. 그전에 다시 실행하지 않는다 |
| `expired` | Figma가 가져가지 않아 바뀐 것이 없다 | 플러그인이 그 페이지에 열려 있는지 보고 다시 실행한다 |
| `no-result` | 보내지 못했다 | `error`와 `next`를 따른다. 보통 플러그인·서버 연결 또는 앞선 `uncertain`이다 |

`run`은 보내기 전에 `plan PLAN_ID`를 표준 오류에 쓴다. 명령이 중간에 끊기면 이 ID로 결과를 읽는다. 명령을 멈췄는데 Figma가 이미 적용했으면 `figma_control.py status`의 `unreported_plans`에 남는다. 이때 같은 문서를 다시 보내면 막고 확인할 명령을 알려 준다.

`uncertain`이 남은 파일에는 다음 쓰기가 막힌다. `next`에는 그대로 실행할 명령이 들어 있다. 영수증은 변경을 실행한 페이지에 있으므로 Figma에서 그 페이지를 연 채로 실행한다. 그 페이지를 지웠다면 `if_that_page_was_deleted`의 명령을 쓴다.

```sh
python3 -B tools/design_ops.py look --reconcile PLAN_ID $LIVE
```

- `receipt.status: applied` — 적용됐다. 다시 실행하지 않고 `look`으로 이미지를 본다.
- `rolled-back` — 바뀐 것이 없다. 원인을 고치고 실행한다.
- `running` — 실행이 도중에 끊겼다. 일부만 적용됐을 수 있다. 다시 실행하기 전에 `look --outline`으로 레이어를 확인한다.
- `absent` — 기록이 없다. 계획의 만료 전에는 아직 실행될 수 있으므로 바로 믿지 않는다. 도구가 만료까지 막고 알려 준다. 페이지마다 최근 16건만 남는다.

같은 파일을 두 창에서 열어도 쓰기는 한 번에 하나만 실행된다. 다른 창의 읽기는 계획이 만료되기 전에는 막힌 쓰기를 풀지 못한다.

### 실패했을 때 되돌리는 방법

문서가 바꾼 속성만 저장해 둔 이전 값으로 하나씩 되돌린다. 실행 중에 사용자가 고친 것은 그대로 둔다. 다음 연산은 하나씩 되돌릴 수 없다: 삭제, 그룹 풀기, 합치기(`flatten`), 프레임을 컴포넌트로 바꾸기, 인스턴스 분리·초기화, 슬롯 초기화, 속성·스타일·변수·컬렉션·모드·주석 분류 삭제, 모션 스타일 해제와 항목 삭제. 이때는 실행 전후를 비교해 다른 변경이 없을 때만 Figma의 실행 취소를 쓴다. 다른 변경이 있거나 비교할 수 없으면 실행 취소를 쓰지 않고 `rollback-conflict`로 남은 연산과 레이어를 알린다. 이런 연산은 문서 끝에 두거나 따로 실행한다.

파일이 바쁜지는 `figma_control.py sessions`의 `busy`와 `running_plan`에서 본다. 긴 문서는 `--timeout`을 늘리거나 나눈다. 기본은 90초다.

## 검사 도구 읽는 법

- `run`과 `look --node`는 읽은 레이어를 `design_lint.py`의 규칙으로 함께 검사한다. `--profile`은 `product`, `marketing`, `data`, `mobile`, `graphic` 중에서 고른다. `--fix-out`은 `run`과 `look`에도 있다. 결과 파일로 따로 돌릴 수도 있다. 아래 `--theme`은 색 값을 변수 이름과 맞춘다. 파일의 변수로 맞추려면 `look --list variables`가 쓴 `lists.json`을 `--variables`로 준다.

  ```sh
  python3 -B tools/design_lint.py lint ./run/round-1/inspect.json --profile mobile --theme ./run/theme.json --fix-out ./run/fix.json
  python3 -B tools/design_craft.py check-contrast "#566072" "#FFFFFF"
  ```

- `--fix-out`은 계산으로 정해지는 수정만 담는다. 실행하기 전에 읽는다. 의도한 브랜드 선택은 `--ignore RULE`로 뺀다. 점수를 올리려고 디자인을 바꾸지 않는다.
- 화면만 검사한다. 컴포넌트 모음까지 넣으면 투명도 0인 로딩 라벨처럼 숨은 상태가 오류로 나온다. 비활성 버튼의 대비 오류도 의도인지 직접 판단한다.
- 규칙이 통과해도 보기 좋은 화면이라는 뜻은 아니다. 판단은 6단계의 PNG로 한다.
