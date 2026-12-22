# 작업 이력 보고서와 동작

이 문서는 [graph.json](graph.json)의 사람이 읽는 설명이다.

## SCR-ACTIVITY-01 · Codex 작업 보고서

`tools/workspace_report.py`의 JSON은 현재 revision별 상태를 이름과 수로 보여준다. 실행별 요청·진행·결과는 같은 실제 실행 ID와 task/revision 범위에 한정해 묶는다.

ID 없는 옛 이력은 시간순 목록에 따로 남긴다. 해당 task가 변경됐으면 이전 버전으로 표시한다. `viewer-history` 결과를 받지 않았으면 상태와 다음 작업을 관측하지 않은 값으로 표시한다.

## ACT-ACTIVITY-01 · 실행 이력 조회

`--task-key`는 한 작업을 선택하고 `--project`·`--kind`는 작업 범위를 좁힌다. 조회는 생성·적용 요청을 하지 않는다. 실패·읽기·검증은 서로 다른 이름으로 남는다. 보고서는 전체 제품 승인이나 Figma 클라우드 저장을 표시하지 않는다.
