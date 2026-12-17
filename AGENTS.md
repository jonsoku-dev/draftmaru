# Figma Flow

푸시 전 유출 검사 훅을 먼저 켠다: `git config core.hooksPath .githooks`

## 제품 범위

Figma Flow는 Figma Design 전용 Codex 플러그인이다. [제품 헌법](CONSTITUTION.md)과 [Design 전용 설계서](specs/design-specialization/spec.md)를 따른다.

- 대화·선택·승인·결과 전달은 Codex에서 한다. Figma 패널은 현재 파일·페이지·선택과 실행 상태를 보여 주는 뷰어다. Figma 패널에 별도 대화 입력, 작업 관리, 프로필 작성 또는 중복 승인을 추가하지 않는다.
- 다른 편집기용 코드·메뉴·SDK 생성기·테스트 앱을 추가하지 않는다. 범위는 `python3 -B -m unittest tests.test_design_specialization`으로 확인한다.
- 새 기능은 Computer Use와 호스트 hook 없이 동작해야 하며, 실제 Figma Design 편집·검토 시나리오와 정본 graph의 인수 조건에 연결한다. 기능 요구사항과 인수 조건은 [specs/README.md](specs/README.md)에 있다.
- 사용 안내는 [docs/guide.md](docs/guide.md)에 모은다. 공유 문서·예제·테스트에 사용자 홈 경로, 실제 Figma 파일 키, 계정 정보를 넣지 않는다.

## 테스트 실행

Python 3.13과 `.nvmrc`의 Node를 사용한다. 저장소 밖 가상환경에 `requirements-optional.txt`를 설치하고, 패널 의존성은 `npm --prefix panel-ui install --ignore-scripts --no-package-lock --no-audit --no-fund`로 설치한다.

```sh
python3 -B tools/test_env.py python3 -B -m unittest discover -s tests
python3 -B tools/test_env.py python3 -B -m unittest discover -s tests -p 'finalize_*.py'
python3 -B tools/test_env.py python3 -B tools/test_shards.py --start-dir tests --workers auto
python3 -B tools/test_env.py python3 -B tools/graph_governance.py test-other-suites
python3 -B tools/maintenance.py check
python3 -B tools/delivery_config.py
python3 -B tools/publish_guard.py tree
```

CI 구성과 릴리스 절차는 [CONTRIBUTING.md](CONTRIBUTING.md)에 있다.
