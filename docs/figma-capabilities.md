# Figma Design 기능 목록

디자이너가 Figma Design에서 하는 일을 11개 묶음으로 나누고, Codex와 Figma Flow가 각각 어디까지 할 수 있는지 적었습니다. 사용법은 [캔버스에 그리고 고치기](guide.md#design-operations)에 있습니다.

- **가능**: `tools/design_ops.py`로 읽고 쓰고 다시 확인할 수 있습니다.
- **일부만**: 할 수 있지만 조건이나 빈 곳이 있습니다.
- **편집기에서만**: Plugin API에 해당 기능이 없습니다. Figma에서 직접 합니다. 괄호 안은 목록의 ID입니다.

명령과 속성 이름, Plugin API 대응표는 [생성한 전체 목록](figma-capabilities.generated.md)에 있습니다. 한 항목의 형식과 예시는 `python3 -B tools/design_ops.py catalog NAME`으로 봅니다.

이 목록은 고정한 Plugin API 선언과 코드를 대조한 결과입니다. 모의 Figma로 검사했으며, 실제 Figma 파일에서 모든 항목을 실행한 기록이 아닙니다. 플랜·좌석·편집 권한에 따라 실제로는 거부될 수 있습니다.

<!-- 표의 각 행은 library/design-ops/catalog.json의 groups와 uiOnly를 따른다. tests/test_design_ops_docs.py가 빠진 항목을 찾는다. -->

| 묶음 | 가능 | 일부만 | 편집기에서만 |
| --- | --- | --- | --- |
| 레이어와 구조 (`structure`) | 프레임·섹션·도형·선·텍스트 만들기, 속성 바꾸기, 이동·순서·복제·삭제, 그룹, 비율 잠금, 크기 배율, 페이지 만들기와 순서 | 선은 높이가 항상 0입니다. 섹션에는 최소·최대 크기가 없습니다. | 스티키·코드 레이어·스펙 (`design-stickies`), 비교·눈금자·스냅·이동 간격 설정 (`panels`) |
| 오토 레이아웃과 그리드 (`layout`) | 가로·세로·줄바꿈·2D 그리드, 여백·간격·정렬, 채움·맞춤·고정, 최소·최대 크기, 레이아웃 가이드 | 그리드 행·열 크기는 변수에 연결할 수 없습니다. 슬롯에는 그리드를 쓸 수 없습니다. | 오토 레이아웃 버전 전환 (`layout-version`) |
| 채우기, 선, 효과, 모양 (`appearance`) | 단색·그라디언트·이미지·패턴·셰이더 채우기, 선 종류와 점선, 그림자·흐림·노이즈·텍스처·유리 효과, 마스크, 모서리 | 비디오 채우기(MP4·MOV·WebM)는 유료 플랜의 파일에만 넣을 수 있고 파일 하나는 3MB까지입니다. 노이즈·텍스처·유리 효과의 고유 값은 변수에 연결할 수 없습니다. 유리의 Splay 값은 쓸 수 없습니다. 3D 변환은 베타이며 Plugin API 1.143.0 이상이 필요합니다. | 파일 색 프로필과 스포이트 (`colour-profile`), 이미지 생성·확장·배경 제거·벡터화 (`image-ai`) |
| 타이포그래피 (`type`) | 글꼴·크기·행간·자간, 구간별 서식, 문구 삽입·교체, 목록, 링크, 말줄임, 줄바꿈 방식, 패스 위 텍스트 | 문구를 쓰거나 바꾸려면 그 글꼴을 Figma에서 쓸 수 있어야 합니다. 없으면 `font-unavailable`로 멈춥니다. OpenType 기능은 읽기만 합니다. 가변 글꼴의 축 목록은 읽을 수 없습니다. | OpenType 기능 (`opentype`), 오른쪽에서 왼쪽 쓰기 (`rtl`), 글꼴 업로드 (`font-upload`) |
| 벡터와 불리언 (`vector`) | 벡터 네트워크와 패스, SVG 가져오기, 합치기·빼기·교차·제외, 평면화, 선을 윤곽으로 변환, 반복 배치 | 붓질과 자유 드로잉은 좌표를 계산해서 씁니다. | 도형 빌더·자르기·지우개·올가미·오프셋·단순화·사용자 브러시 (`draw-tools`) |
| 컴포넌트, 베리언트, 슬롯 (`components`) | 컴포넌트와 베리언트 묶음, 텍스트·불리언·인스턴스 교체 속성, 인스턴스 값·교체·분리, 슬롯, 설명과 문서 링크 | 오버라이드 초기화는 인스턴스 전체 단위입니다. 라이브러리 컴포넌트는 발행된 키가 있어야 가져옵니다. 컴포넌트가 쓰인 곳의 목록과 발행 상태는 읽을 수 없습니다. | 라이브러리 발행·켜기·업데이트·일괄 교체 (`library-publish`) |
| 스타일 (`styles`) | 색·텍스트·효과·그리드·애니메이션 스타일 만들기, 바꾸기, 삭제, 순서 | 라이브러리에서 온 스타일은 적용할 수 있지만 고칠 수 없습니다. 스타일이 쓰인 곳의 목록과 발행 상태는 읽을 수 없습니다. | 없음 |
| 변수, 모드, 토큰 (`variables`) | 컬렉션·모드·변수 만들기와 고치기, 별칭, 범위, 코드 이름, 레이어에 연결, 프레임별 모드 | 모드 개수는 파일의 플랜을 따릅니다. 라이브러리에서 온 변수는 연결할 수 있지만 이름·범위는 고칠 수 없습니다. 켜 둔 팀 라이브러리의 변수는 `look --list library-variables`로 찾아 `key:`로 씁니다. 라이브러리를 켜는 일은 사람이 Figma에서 합니다. | 모드·컬렉션 순서와 기본 모드 (`mode-order`), 변수 순서와 묶기 (`variable-reorder`) |
| 프로토타입 (`prototype`) | 클릭·호버·지연 등 트리거, 이동·오버레이·뒤로·변수 설정·조건, 스마트 애니메이트, 시작점, 스크롤, 고정 레이어 | 오버레이는 상대 위치 `offset`만 지정합니다. 재생 결과는 Figma의 Present에서 확인합니다. | 오버레이 위치·배경·바깥 클릭 (`overlay-settings`), 스티키 스크롤 (`sticky-scroll`), 기기·재생·화면 낭독 모드 (`prototype-device`), 이징 변수와 비디오 자동 재생 (`interaction-variables`) |
| 모션 (`motion`) | 필드별 키프레임, 애니메이션 스타일 적용·해제, 타임라인 길이 | Figma의 Motion API가 베타입니다. MP4·GIF·WebM은 페이지 바로 아래에 있고 움직이는 내용이 있는 프레임만 내보냅니다([Plugin API의 `ExportSettings`](https://developers.figma.com/docs/plugins/api/ExportSettings)). 응답 한 번은 8MB까지이므로 큰 영상은 Figma에서 내보냅니다. 재생 확인도 Figma에서 합니다. | 반복 방식·오디오·곡선 경로·기준점·Lottie (`motion-extras`) |
| 전달과 파일 (`handoff`) | 주석과 분류, 개발 상태, 개발 링크, 내보내기 설정, 공유 데이터, 썸네일, 이름 있는 버전 저장, 선택과 확대 | Figma가 만드는 CSS는 읽을 수 없습니다. | 치수 표시 (`measurements`), 댓글 (`comments`), 브랜치 (`branches`), 공유와 권한 (`sharing`), 버전 복원 (`version-restore`) |

## 목록을 새로 만들기

연산이나 속성을 바꾸면 전체 목록을 다시 만들고 위 표도 함께 고칩니다. `observe`는 테스트를 실행하면서 모의 Figma가 받은 호출을 기록하고, 끝까지 적용된 묶음에서 한 번도 쓰이지 않은 연산·필드·속성이 있으면 실패합니다.

```sh
python3 -B tools/design_ops_coverage.py check
python3 -B tools/design_ops_coverage.py observe
python3 -B tools/design_ops_coverage.py markdown > docs/figma-capabilities.generated.md
```
