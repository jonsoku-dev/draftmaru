# 실행 중인 웹 화면 측정

브라우저에서 허용한 화면을 실제로 연 다음, [캡처 함수](../tools/web_design_capture.js)를 그 페이지의 읽기 전용 평가 환경에서 실행한다. 사진 파일을 전송하거나 URL을 가져오는 기능은 이 함수에 없다. 입력 필드의 값·쿠키·스토리지·숨은 DOM은 읽지 않는다. 렌더링된 텍스트를 내보내므로 대상 화면과 노출될 문구를 먼저 확인한다.

예를 들어 로컬 브라우저 테스트의 Playwright `page`가 대상 페이지를 표시하고 있다면 다음 코드로 측정한다. 테스트 러너와 페이지의 파일 저장은 호출자가 담당한다.

```js
const { captureWebDesign } = require('./tools/web_design_capture.js');
const capture = await page.evaluate(captureWebDesign, {
  screenId: 'WEB-account',
  extent: 'document',
});
await require('node:fs/promises').writeFile('capture.json', JSON.stringify(capture), { flag: 'wx' });
```

`screenId`는 다시 측정해도 같은 화면을 찾을 수 있는 ID다. 기본 범위는 현재 페이지의 문서 전체(`document`)다. 첫 화면만 이관하려면 `extent: 'viewport'`를 지정한다. 탭 캡처도 탭을 열 때마다 문서 높이를 다시 읽는다. 첫 화면만 필요하면 `web_tabs_capture.mjs --extent viewport`를 쓴다. 반응형 기준점과 로그인 상태가 다르면 서로 다른 화면 ID를 사용한다.

산출물은 화면 크기, 브라우저가 그리는 순서의 배경 프레임·편집 가능한 줄별 텍스트·컨트롤·단순 SVG, 부모 경로, 같은 출처 이미지 요청 목록과 누락 항목을 담는다. 단방향 테두리는 해당 변에만 적용한다. 여러 변에 서로 다른 단색을 쓰면 각 변을 별도 레이어로 표현한다. 폼의 플레이스홀더에는 `::placeholder` 스타일을 사용하며, 텍스트에는 지원되는 `text-transform`을 적용한다. 글꼴·크기·행 높이·무게·색은 브라우저 측정값이다. 숫자 자간은 `letterSpacing`에 기록하고 `normal`이면 생략한다. [자간 회귀 검사](../tests/test_web_design_tracking.py)

적용 영수증의 `coverage`에서 요청 범위, 반영 높이, 누락 사유와 캡처한 마지막 텍스트 위치를 확인한다. 지연 로딩은 측정 시점의 결과이고, 내부 스크롤과 잘린 영역은 제한으로 기록한다. 가상 목록은 화면에 렌더된 항목을 기반으로 하므로 데이터 전체를 확인하려면 필요한 상태를 각각 연 뒤 캡처한다. 한 화면이 1,500개 레이어 한도를 넘으면 범위를 나눠 캡처한다. 지원 범위에 맞는 인라인 SVG의 PNG 패턴은 이미지 레이어로 보존하며, 적용할 수 없는 효과는 누락 이유를 표시한다.

## 화면 사이의 공용 버튼

같은 `componentKey`의 텍스트 컴포넌트는 자간을 포함한 캡처 스타일과 배경·테두리·레이아웃이 같을 때만 main component를 공유한다. 자간이 다르면 별도 main을 사용한다. 인스턴스의 텍스트 override를 읽을 때는 Figma의 native range API가 반환한 `PIXELS` 단위와 숫자를 캡처값과 비교한다. 캡처값이 없으면 기본 native 자간을 유지하고 자간 readback을 요구하지 않는다. 제공한 자간을 native API에서 읽을 수 없거나 값이 다르면 화면 적용이 실패한다.

여러 화면을 함께 가져오면 버튼 원본을 먼저 준비하고 첫 사용 위치에 둔다. 같은 높이와 스타일을 쓰는 버튼은 화면이 달라도 같은 원본의 인스턴스를 사용한다. 버튼 폭과 문구는 각 화면에 맞게 유지한다. 높이·그림자·그라디언트·서체가 다르면 원본을 분리한다.

기존 화면을 포함해 같은 그래프의 나머지 화면을 가져오면 변경되지 않은 원본을 다시 쓴다. 기존 시안은 자동으로 재배치하거나 다른 원본에 연결하지 않는다. 사용자가 편집한 인스턴스가 남아 있으면 실패 복구 과정에서도 그 인스턴스가 참조하는 원본을 보존한다.

## 문자 위치 확인

브라우저에서 측정한 글자 크기와 Figma의 실제 텍스트 상자 크기가 다르면 이웃 문구가 겹치거나 부모 경계를 넘을 수 있다. 한 줄의 높이 차이는 원본 글자 상자의 세로 중심을 기준으로 맞춘다. 같은 부모 안의 이웃 문구와 새로 겹치면 먼저 가로·세로 예상 정렬 위치 ±4px와 부모·비텍스트 경계(원본 돌출량 포함) 안에서 위치를 보정한다. 4px 안에서 풀 수 없더라도 경계 안에 자리가 있으면 정렬 허용 오차를 넘겨 새 겹침을 먼저 없애고, 자리가 전혀 없을 때만 경계 안에서 겹침 폭을 최소화한다. 공간이 부족해도 글자를 삭제하거나 글자 크기를 임의로 줄이지 않는다. 적용 결과의 `layout_drifts`는 폭 차이가 1px를 넘거나 `reason`·`reflowed`가 기록된 항목을, `layout_adjustments`는 폭 차이가 1px 이하이면서 0.01px 넘게 위치를 조정한 항목을 담는다. 영수증 필드, `reason` 원문별 조치와 `inspect-flow --require-text-geometry` 확인 절차는 [생성 단계의 문구 배치 확인하기](guide.md#generation-text-layout)를 따른다.

퍼센트 중심과 색 정지점을 갖는 CSS 방사형 그라디언트는 Figma에서 편집 가능한 채우기로 변환한다. CSS 마스크·필터·그림자, 다른 배경 효과, 비디오·canvas, 복잡한 SVG 및 외부 이미지는 별도 항목으로 표시한다. 1,500개 레이어를 초과하면 더 작은 범위를 선택해야 한다. 캡처는 원본 웹 앱이나 Figma 문서를 변경하지 않는다.

## 외부 SVG 이미지 색 필터

외부 `<img>`가 SVG이고 계산된 CSS 색 필터 체인에 `brightness(0)`이 있으면 그래프 생성기가 나머지 체인의 최종 색을 계산한다. 생성기는 그 RGB 값을 SVG의 리터럴 `fill`, `stroke`, `stop-color`에 적용하고, 색에 포함된 alpha와 SVG 그룹 opacity를 보존한다. `<img>`의 CSS `opacity`는 Figma 벡터 루트에 별도로 적용한다. 바인딩 그래프에는 정규화 SVG와 원본 SVG의 해시 고정 경로를 모두 남긴다.

`opacity()` 필터, `brightness(0)`이 없는 색 필터, `currentColor` 또는 SVG paint-server 참조는 이 단색 변환 대상이 아니다. 이 경우 Figma에는 원래 벡터를 남기고 그래프의 제한 항목을 기록한다. 캡처된 이미지를 생략하지 않는다. 래스터 이미지의 색 필터도 적용하지 않으며, 원본 픽셀을 유지하고 제한 항목을 기록한다.

## Canvas 픽셀 보존

캡처 함수는 각 `<canvas>`의 실제 `width`·`height`, CSS 박스, device pixel ratio와 원본 PNG를 기록한다. 브라우저의 `canvas.toDataURL('image/png')`가 성공하면 그래프 생성기가 PNG 바이트를 해시로 고정하고 `sourceRole: "canvas"`인 래스터 레이어로 연결한다. 원본 canvas 픽셀에는 CSS mask, filter, opacity와 겹친 DOM 요소가 포함되지 않는다. 캡처가 보이지 않는 효과를 보고하면 Figma 비교 전에 해당 한계를 확인한다.

교차 출처 오염이나 브라우저 제한으로 원본 픽셀을 읽을 수 없다면, 같은 경로·뷰포트·스크롤 위치에서 만든 실제 페이지 스크린샷을 준비한다. 다음 명령은 측정된 canvas 경계만 자르고 새 캡처 파일을 만든다. 바깥 DOM은 복사하지 않으며, 스크린샷에 보이는 합성 픽셀만 사용한다.

```sh
python3 tools/web_design_canvas_crop.py \
  --capture capture.json --screenshot page.png --canvas-id el-128 \
  --screenshot-extent viewport --out capture-with-canvas.png.json
python3 tools/web_design_source.py --capture capture-with-canvas.png.json \
  --id account-app --title "Account app" --out account-graph.json
```

`--screenshot-extent`는 스크린샷이 viewport인지 전체 document인지 지정한다. viewport 캡처는 측정 파일에 기록된 스크롤 위치와 일치해야 한다. 원본 측정은 그대로 두고 새 캡처로 작업한다. 그래프 증거에는 `canvas.toDataURL` 또는 `user-supplied-screenshot-crop` 중 실제 픽셀 출처와 해당 PNG 해시가 기록된다.

## 편집 가능한 Figma 화면 만들기

1. 로컬 이미지가 있으면 캡처의 `origin`과 이미지별 `requestTarget`을 자산 목록과 대조한다. 자산 목록의 각 객체에는 이 두 값과 `path`, `mimeType`, `sha256`을 둔다. 경로의 기준은 생성할 그래프의 폴더다. PNG, JPEG, WebP 원본을 여기에 보관한다. 이미지가 없는 화면은 `--assets`를 생략할 수 있다.
2. 다음 명령으로 그래프와 작업 계획을 각각 새 파일로 만든다. `--preview-width 460`은 전체 화면 비율을 유지하는 Figma PNG 미리보기를 요청한다.
3. 등록된 Figma Flow에서 지정한 Design 페이지를 열고 해당 작업을 적용한다. 읽기 결과의 `web_design.screens`에서 생성된 프레임과 컴포넌트 연결, 글꼴 대체, 텍스트 폭 편차와 미리보기를 확인한다. 원본과 같은 그래프로 다시 실행해 프레임이 재사용되는지 확인할 수 있다.

```sh
python3 tools/web_design_source.py --capture capture.json --assets images.json \
  --id account-app --title "Account app" --out account-graph.json
python3 tools/native_edit.py web-design --graph account-graph.json \
  --file-key FILE_KEY --page-id PAGE_ID --preview-width 460 --out account-plan.json
python3 tools/figma_workspace.py prepare --workspace WORKSPACE --kind native-edit \
  --key account-signup --title "Account signup" --project "Account app" -- --plan account-plan.json
```

페이지를 다시 측정하면 그래프에도 새 해시가 생긴다. 작업이 만든 프레임에서 디자이너가 텍스트나 스타일을 편집하면 같은 그래프를 재적용해도 그 변경을 보존하고 충돌을 보고한다.

### 네이티브 raster 미리보기 제한

새 프레임에 이미지가 있거나 영상이 pinned poster fallback을 사용하면 첫 PNG 내보내기는 준비용으로 버리고 두 번째 결과를 미리보기로 사용한다. 재사용 프레임, 벡터 전용 프레임, native 영상 프레임은 한 번만 내보낸다. 준비용 내보내기를 포함한 전체 미리보기 흐름은 45초 안에 끝나야 한다.

`--preview-width` 요청값은 360~480픽셀 범위로 설정한다. 비율은 유지하며 Figma plan은 결과를 최대 5,000,000픽셀로 축소한다. 이 제한 때문에 긴 변이 요청값보다 작아질 수 있다. 한 작업의 미리보기 PNG 총량은 8 MB를 넘을 수 없다. 이 미리보기는 raster 검토본이다. native 텍스트와 벡터 편집성, 브라우저의 모든 CSS 효과나 글꼴 렌더링이 동일하다는 뜻은 아니다. [`tests/test_web_design_preview.cjs`](../tests/test_web_design_preview.cjs)는 새 이미지 화면의 준비용 내보내기와 재사용·벡터 화면의 단일 내보내기 정책을 확인한다.

## 경로와 반응형 화면

같은 경로라도 모바일과 데스크톱 캡처에 서로 다른 `screenId`를 부여한다. 각 주소를 실제로 열고 두 크기에서 콘텐츠를 스크롤한다. 홈으로 돌아와 폰트와 지연 로딩 이미지, 한 번 재생되는 등장 애니메이션이 안정된 후 캡처한다. 브라우저의 뷰포트와 문서 콘텐츠 폭은 스크롤바 때문에 다를 수 있다. 캡처는 두 값을 모두 기록한다.

```sh
python3 tools/web_design_source.py --responsive \
  --capture blog-mobile.json --capture blog-desktop.json --assets media-index.json \
  --id publication --title "Publication" --out publication.json
python3 tools/native_edit.py web-design --graph publication.json \
  --screen WEB-blog-mobile --screen WEB-blog-desktop --readback-scope screens \
  --file-key FILE_KEY --page-id PAGE_ID --preview-width 420 --out blog-plan.json
```

`--responsive`는 원본 경로에 측정된 각 뷰포트를 연결한다. 같은 주소와 뷰포트를 두 번 넣으면 거절한다. 그래프에는 최대 256개 화면을 보관할 수 있고, 한 네이티브 작업에는 최대 16개를 선택한다. `--readback-scope screens`를 사용하면 해당 화면과 하위 레이어만 읽어 다른 프로젝트가 있는 페이지에서도 작업별 결과를 비교할 수 있다.

효과와 영상 지원 범위의 API 관측은 [반응형 웹 API 관측](../specs/responsive-web/api-observations.json)에 있다.

뷰포트 캡처는 현재 스크롤 위치를 기준으로 캔버스 좌표를 저장한다. 문서 캡처에서 뷰포트 스크린샷을 자를 때만 기록된 스크롤 오프셋을 적용한다. 스크린샷에 캔버스를 가리는 내용이 있다면 그 내용도 잘라낸 이미지에 들어간다. 검토한 스크린샷에서 해당 영역을 확인하고 원본과 같은 좌표계의 이미지를 사용한다.
