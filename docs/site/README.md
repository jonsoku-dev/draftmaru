# Figma Flow 내장 문서

Codex에서 “문서 열어줘”, “일본어 사용자 안내 열어줘”, “開発者向けドキュメントを開いて”라고 요청합니다. 문서 스킬이 현재 플러그인의 `tools/open_docs.py`를 실행해 홈이나 지정한 안내를 브라우저에서 엽니다. 사이트는 로컬 루프백에서만 열리고 인터넷에 연결하지 않아도 읽고 검색할 수 있습니다.

저장소나 설치 디렉터리에서 직접 열려면 다음 명령을 사용합니다.

```sh
python3 -B tools/open_docs.py --locale ko --audience user
python3 -B tools/open_docs.py --locale ja --audience dev
python3 -B tools/open_docs.py --locale ko --no-open
```

`--no-open`은 브라우저를 실행하지 않고 URL을 출력합니다. 이 모드에서는 터미널에서 Ctrl-C로 서버를 닫을 수 있습니다. 실행기는 15분 동안 요청이 없으면 서버를 닫습니다.

## 수정과 재빌드

- 한국어 원문은 `docs/user/`와 `docs/dev/`에 둡니다.
- 일본어 대응 페이지는 `i18n/ja/docusaurus-plugin-content-docs/current/`에 같은 문서 ID와 경로로 둡니다.
- 제품의 작업·승인 계약은 [사용 안내](../guide.md), [기여 가이드](../../CONTRIBUTING.md)와 [기능 명세](../../specs/README.md)를 대조합니다.

저장소가 고정한 Node 버전을 선택하고 저장소 루트에서 실행합니다.

```sh
npm --prefix docs/site install --ignore-scripts --no-package-lock --no-fund --no-audit
npm --prefix docs/site run build
npm --prefix docs/site run check
python3 -B -m unittest tests.test_docs_bundle tests.test_open_docs
```

빌드 스크립트는 두 로케일이 모두 준비됐는지 확인한 뒤 배포용 `library/docs-site/`를 교체합니다. 소스 변경과 생성된 파일을 함께 기록합니다. [docusaurus-plugin-llms](https://rachfop.github.io/docusaurus-plugin-llms/docs/overview)가 각 언어의 `llms.txt`, `llms-full.txt`, 개별 Markdown을 생성합니다. 검색은 각 언어의 제목과 본문을 로컬에서 조회합니다. 오프라인 LINE Seed 폰트의 권리와 원본은 [폰트 출처](static/fonts/SOURCES.txt)와 [라이선스](static/fonts/OFL.txt)를 보세요.
