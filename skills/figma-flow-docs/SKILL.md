---
name: figma-flow-docs
description: Open or read the installed Figma Flow documentation in Korean or Japanese. Use for requests such as "문서 열어줘", "사용자 가이드 보여줘", "ドキュメントを開いて", and "開発者向けドキュメントを開いて" when Figma Flow is the current subject. Handles documentation requests and read-only help about using or developing Figma Flow.
---

# Figma Flow 문서 열기

이 스킬 파일의 두 단계 위에서 실제 `tools/open_docs.py`와 `library/docs-site/`를 확인한다. 설치 위치를 따로 확인해야 할 때에는 호스트가 반환한 `installedPath`를 사용한다.

1. 사용자가 언어를 지정하면 그 언어를 선택한다. 지정이 없으면 일본어 요청은 `ja`, 그 외에는 `ko`를 사용한다.
2. 사용자 가이드나 `ユーザー向け`는 `--audience user`, 개발자 가이드나 `開発者向け`는 `--audience dev`를 사용한다. 문서 전체를 요청하면 `--audience`를 생략한다.
3. 열기 요청에는 `python3 -B "<설치 루트>/tools/open_docs.py" --locale <ko|ja> [--audience user|dev]`를 설치된 파일의 실제 경로와 선택한 값으로 실행한다. 실행기가 출력한 로컬 URL을 안내한다. 브라우저 실행이 실패했지만 URL이 출력되면 그 주소를 브라우저에서 열 수 있다고 안내한다.

문서 내용을 묻는 경우에는 설치본의 `library/docs-site/llms.txt` 또는 `library/docs-site/ja/llms.txt`에서 관련 항목을 찾는다. 세부 내용은 같은 폴더의 `llms-full.txt` 또는 해당 페이지를 읽는다.

문서 열기와 읽기는 제품 작업이 차단된 상태에서도 사용할 수 있다. 작업 실행이나 재개 요청에는 [필수 시작 검사](../../docs/guide.md#automatic-startup)를 적용한다. `plugin_startup.py`, Figma 연결, 로컬 제어 서버, Node 설치를 실행하지 않는다. 동봉 문서가 누락되었다는 오류가 나오면 그 설치본의 상태와 누락된 경로를 안내한다.
