# Audit a flashcard app

This is a local copy of a flashcard app with a graph that links its code to the imported files and its checks to the tests. The included evidence is a result of the Node tests.

Run these commands from the plugin root. The first one checks code dependencies and requirements. The second one creates a design draft. Both output folders must be new.

```sh
python3 -B tools/audit_project.py --project examples/review-cards --graph graph.json --bindings bindings.json --brief brief.md --spec specs/retry.md --out /tmp/cards-audit-new
python3 -B tools/design_bundle.py --graph examples/review-cards/graph.json --design examples/review-cards/design.json --draft-only --out /tmp/cards-design-new
```

The audit exits with 2 when it finds sentences that it cannot check, and lists them for review. Exit code 1 means a finding, and 0 means that nothing was found.

## See a finding

1. Copy the folder. Work only in the copy.
2. In `graph.json`, delete the `depends-on` edge from `CODE-CARDS-RETRY` to `CODE-CARDS-APP`.
3. Add this sentence to `brief.md`. It says that "practice again" always shows the question of the same card, which contradicts the spec:

   > 정답을 본 상태에서 ‘다시 연습’을 선택하면 항상 같은 카드의 질문을 다시 보여 준다.

4. Run the audit on the copy. It reports the missing dependency and the contradiction.
