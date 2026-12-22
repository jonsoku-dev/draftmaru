# OSS 조사표

이 저장소가 쓰는 외부 라이브러리, 동봉한 외부 코드·자료·글꼴·이미지와 라이선스를 정리한 표입니다. 조사일은 2026-12-22입니다. 직접 선언한 항목은 아래 표에 모두 있고, 함께 설치되는 하위 패키지까지 합친 1,307건은 [oss-packages.csv](oss-packages.csv)에 있습니다.

법률 자문이 아니라 패키지가 선언한 라이선스를 옮긴 조사 결과입니다.

## 요약

| 확인한 것 | 결과 |
|---|---|
| 플러그인에 함께 배포되는 외부 코드의 라이선스 | MIT, ISC, BSD-3-Clause, 0BSD, Apache-2.0, CC BY 4.0(문서), OFL-1.1(글꼴), CC0-1.0(사진). 소스 공개 의무(GPL 계열)가 있는 코드는 배포물에 없습니다. |
| GPL 항목 | 예제 앱이 설치하는 `mysqlclient` 하나입니다. 저장소에 들어 있지 않고 플러그인도 쓰지 않습니다. |
| 알려진 취약점 | 조치하지 못한 항목 1건(Pillow, 고친 버전 없음). 이 저장소는 문제의 기능을 쓰지 않습니다. |
| 이번에 고친 취약점 | Django 5.2.19 → 5.2.20(7건). 문서 사이트 빌드의 `css-what` 8.1.0, `parse5` 8.1.1(4건) |
| 더 이상 관리되지 않는다고 표시된 npm 패키지 | 없음 |

## 다시 배포할 때 지킬 것

포크, ZIP, 다른 마켓플레이스 모두 같습니다. 아래 파일을 지우지 않고 함께 두면 됩니다.

- [LICENSE](../LICENSE): Figma Flow 자체 코드(MIT)
- [figma-bridge/assets/LICENSES.txt](../figma-bridge/assets/LICENSES.txt): 패널에 합쳐진 라이브러리
- [library/docs-site/LICENSES.txt](../library/docs-site/LICENSES.txt): 오프라인 문서 사이트에 합쳐진 라이브러리
- `vendor/`, `library/figma-api/`, `library/figma-widget/`, `library/figma-rest/`, 글꼴 폴더에 있는 `LICENSE`, `NOTICE.md`, `CITATION.cff`, `OFL.txt`, `SOURCES.txt`

`vendor/skills/unslop`과 이를 각색한 [unslop.md](../skills/figma-flow/references/unslop.md)는 CC BY 4.0입니다. 만든 사람, 라이선스, 바꾼 내용을 적은 문구를 유지하세요. Apache-2.0인 `vendor/skills/impeccable`은 `NOTICE.md`를 함께 두어야 합니다.

## 플러그인이 쓰는 Python 패키지

[requirements-optional.txt](../requirements-optional.txt)에 있으며 사용자가 직접 설치합니다. 저장소에 들어 있지 않습니다. 버전은 범위로 선언하므로 조사일에 설치되는 버전을 적었습니다.

| 패키지 | 버전 | 라이선스 | 쓰는 곳 | 비고 |
|---|---|---|---|---|
| networkx | 3.7 | BSD-3-Clause | `skills/figma-flow/scripts/graph.py`의 영향 분석 | 최신. 없으면 설치 안내만 나옵니다. |
| Pillow | 13.0.0 | MIT-CMU | 화면 비교와 이미지 읽기 | 최신. `GHSA-rr9w-vmjp-9cg9`(ImageMath 정수 나눗셈)는 고친 버전이 아직 없습니다. 이 저장소는 ImageMath를 쓰지 않습니다. |
| fonttools | 4.69.1 | MIT | 글꼴 검사 | 최신 |
| Brotli | 1.2.1 | MIT | WOFF2 글꼴 읽기 | 최신 |
| tinycss2 | 1.5.1 | BSD-3-Clause | CSS 입력 해석 | 최신 |
| webencodings | 0.6.1 | BSD-3-Clause | tinycss2의 하위 패키지 | 최신 |
| zopfli | 0.4.3 | Apache-2.0 | fonttools `woff`의 하위 패키지 | 최신 |
| PyYAML | 6.0.2 | MIT | [REST 목록 재생성](../library/figma-rest/requirements.txt)(유지보수자 전용) | 최신은 6.0.5. 알려진 취약점이 없고 결과를 똑같이 다시 만들기 위해 고정했습니다. |

## 패널에 합쳐진 라이브러리

[panel-ui/package.json](../panel-ui/package.json)에 있으며 빌드 결과 `figma-bridge/assets/panels.js`에 들어가 함께 배포됩니다.

| 패키지 | 버전 | 최신 | 라이선스 |
|---|---|---|---|
| react | 19.3.1 | 19.3.1 | MIT |
| react-dom | 19.3.1 | 19.3.1 | MIT |
| scheduler | 0.28.0 | 0.28.0 | MIT |
| use-sync-external-store | 1.7.0 | 1.7.0 | MIT |
| @tanstack/react-query | 5.108.2 | 5.108.9 | MIT |
| @tanstack/react-table | 9.3.1 | 9.3.5 | MIT |
| @tanstack/react-store | 0.11.2 | 0.11.4 | MIT |
| @tanstack/store | 0.11.2 | 0.11.3 | MIT |
| lucide-react | 1.71.0 | 1.95.0 | ISC |

`@tanstack/query-core`와 `@tanstack/table-core`(MIT)도 함께 합쳐집니다. 뒤처진 버전에 알려진 취약점은 없습니다.

## 오프라인 문서 사이트

[docs/site/package.json](site/package.json)에 있습니다. 빌드에 설치되는 1,157개 중 37개의 코드만 `library/docs-site`에 들어가 배포됩니다. 37개의 이름과 전문은 `LICENSES.txt`에 있습니다.

| 패키지 | 버전 | 최신 | 라이선스 | 비고 |
|---|---|---|---|---|
| @docusaurus/core | 3.10.2 | 3.10.2 | MIT | |
| @docusaurus/preset-classic | 3.10.2 | 3.10.2 | MIT | |
| docusaurus-plugin-llms | 0.6.2 | 0.7.0 | MIT | 빌드 때만 사용 |
| react | 19.3.1 | 19.3.1 | MIT | |
| react-dom | 19.3.1 | 19.3.1 | MIT | |
| css-what | 8.1.0 | 8.1.0 | BSD-2-Clause | 취약점 3건 때문에 버전 지정 |
| parse5 | 8.1.1 | 8.1.1 | MIT | 취약점 1건 때문에 버전 지정 |
| tinypool | 2.1.2 | 2.2.0 | MIT | 버전 지정 |
| serialize-javascript | 7.1.4 | 7.1.5 | BSD-3-Clause | 버전 지정 |
| minimatch | 11.0.10 | 11.0.21 | BlueOak-1.0.0 | 버전 지정 |
| yaml | 2.8.3 | 2.9.1 | ISC | 버전 지정 |
| uuid | 11.1.1 | 14.0.3 | MIT | 버전 지정 |
| websocket-driver | 0.8.3 | 0.8.3 | Apache-2.0 | 버전 지정 |

빌드 도구 중 `eval` 0.1.8, `format` 0.2.2, `require-like` 0.1.2는 표준 라이선스 항목이 비어 있습니다. 앞의 둘은 옛 형식으로 MIT라고 적었고 `require-like`는 표시가 없습니다. 셋 다 배포물에는 들어가지 않습니다.

## 저장소에 그대로 넣은 외부 코드와 자료

| 항목 | 버전 또는 커밋 | 라이선스 | 위치 | 비고 |
|---|---|---|---|---|
| acorn | 8.15.0 | MIT | `vendor/acorn` | JavaScript 해석. 최신은 8.19.2, 알려진 취약점 없음 |
| impeccable | 4.0.2, `fc2e694afca1ac0cc384b4fe56bab3335fea7912` | Apache-2.0 | `vendor/skills/impeccable` | 글과 참고 자료만 포함. 실행 스크립트는 뺐습니다. |
| design-taste-frontend | `3c7017d636c3a4aad378433ea6d0cfa6c921da4a` | MIT | `vendor/skills/design-taste-frontend` | 글만 포함 |
| unslop | `97daa3eb365670ea3f87ed85356cbfcee18105a5` | CC-BY-4.0 | `vendor/skills/unslop` | 글과 참고 그림만 포함 |
| @figma/plugin-typings | 1.142.0 | MIT | `library/figma-api` | 최신은 1.143.0 |
| @figma/widget-typings | 1.13.0 | MIT | `library/figma-widget` | 최신 |
| figma/rest-api-spec | 0.47.0 | MIT | `library/figma-rest` | |

`library/design-ops/kit/icons.json`의 아이콘 68개는 이 저장소에서 직접 그렸습니다. Lucide 1.71.0의 아이콘 1,947개와 모양을 겹쳐 비교했습니다. 곧은 선 두 개 이하인 더하기, 빼기, 닫기 셋만 같았고, 나머지는 선의 위치가 달랐습니다.

## 글꼴과 이미지

| 항목 | 라이선스 | 위치 | 출처 기록 |
|---|---|---|---|
| Hahmlet | OFL-1.1 | `apps/little-hands`, `examples/regression-program` | 같은 폴더 또는 앱 안의 `OFL.txt`, `sources.json`과 글꼴 파일 안의 라이선스 정보 |
| LINE Seed Sans KR, LINE Seed JP | OFL-1.1 | `docs/site/static/fonts`, `library/docs-site/fonts` | `OFL.txt`, `SOURCES.txt` |
| 커피 사진 `coffee.jpg` | CC0-1.0 | `apps/little-hands`, `examples/regression-program` | `sources.json`(Wikimedia Commons) |
| 도트 펫과 배경 PNG | MIT(이 프로젝트) | `library/panel-design/pets` | 외부 자료가 아니라 저장소 소유자가 직접 만든 그림(2026-12-22 소유자 확인) |

## 개발과 검사에만 쓰는 도구

배포물에 들어가지 않습니다.

| 항목 | 버전 | 라이선스 | 쓰는 곳 |
|---|---|---|---|
| esbuild | 0.28.2 | MIT | 패널 빌드 |
| @biomejs/biome | 2.6.8 | MIT OR Apache-2.0 | 패널 검사 |
| knip | 6.48.0 | ISC | 패널 검사 |
| oxlint | 1.94.0 | MIT | 패널 검사 |
| typescript | 5.9.3 | Apache-2.0 | API 타입 검사 |
| @playwright/mcp | 0.0.85 | Apache-2.0 | 사용자가 켰을 때만 `npx`로 실행하는 브라우저 연결 |
| actions/checkout | v7.0.1, `3d3c42e5aac5ba805825da76410c181273ba90b1` | MIT | CI |
| actions/setup-python | v7.1.0, `6d4fd22b20465ccc0f7354476588e8df7c9ca0e0` | MIT | CI |
| actions/setup-node | v7.1.0, `949feb2413d6458794dcd2491c4babbbce0c15c1` | MIT | CI |
| Codex CLI | 0.165.0 | Apache-2.0 | CI. SHA-256으로 확인한 뒤 실행 |
| FriBidi | Homebrew 최신 | LGPL-2.1-or-later | CI의 글자 배치 검사 |

`ffmpeg`, `adb`, `xcrun`, `gh`, Chrome은 사용자 컴퓨터에 이미 있을 때만 불러 씁니다. 저장소가 설치하거나 배포하지 않습니다.

## 예제 앱

플러그인 기능에는 필요하지 않습니다.

[apps/little-hands](../apps/little-hands/README.md)의 Python 패키지입니다. `requirements.lock`이 파일별 SHA-256까지 고정합니다.

| 패키지 | 버전 | 최신 | 라이선스 |
|---|---|---|---|
| Django | 5.2.20 | 6.1.4 (5.2 계열 최신은 5.2.20) | BSD-3-Clause |
| mysqlclient | 2.3.2 | 2.3.2 | **GPL-2.0-or-later** |
| argon2-cffi | 25.1.0 | 25.1.0 | MIT |
| argon2-cffi-bindings | 26.1.0 | 26.2.0 | MIT |
| asgiref | 3.13.0 | 3.14.0 | BSD-3-Clause |
| cffi | 2.1.1 | 2.1.1 | MIT-0 |
| django-axes | 9.0.0 | 9.1.1 | MIT |
| gunicorn | 27.0.0 | 27.0.1 | MIT |
| pycparser | 3.12 | 3.12 | BSD-3-Clause |
| sqlparse | 0.6.1 | 0.6.1 | BSD-3-Clause |
| whitenoise | 6.12.0 | 6.12.0 | MIT |

`mysqlclient`는 GPL입니다. 이 앱을 서버에서 실행하는 데는 제한이 없습니다. 설치까지 끝낸 컨테이너 이미지를 남에게 배포한다면 GPL 조건을 확인하거나 MIT인 `PyMySQL`로 바꾸세요.

컨테이너는 `python:3.13-slim-bookworm`과 `mysql:8.4.11`을 SHA-256으로 고정해 씁니다. MySQL 서버는 GPL-2.0이며 이미지를 내려받아 실행할 뿐 다시 배포하지 않습니다.

[examples/platform-design/android](../examples/platform-design/android)는 Android Gradle Plugin 9.1.0, Kotlin Compose 플러그인 2.2.10, `androidx.activity:activity-compose` 1.11.0, `androidx.compose.material3:material3` 1.4.0을 씁니다. 모두 Apache-2.0입니다. iOS 예제는 외부 패키지가 없습니다.

<a id="update"></a>

## 표를 갱신하는 방법

라이브러리를 더하거나 버전을 바꾸면 이 문서의 표를 고치고 다음 명령으로 전체 목록과 취약점을 다시 조사합니다. 공개 패키지 이름과 버전만 npm, PyPI, OSV에 보냅니다.

```sh
python3 -B tools/oss_packages.py
```

취약점이 하나라도 있으면 종료 코드가 1입니다. 저장소에 npm 잠금 파일을 두지 않으므로 하위 패키지 버전은 조사일 기준이며 나중에 설치하면 달라질 수 있습니다. `tests/test_oss_inventory.py`는 선언한 라이브러리와 버전이 이 표에 빠지지 않았는지 검사합니다.
