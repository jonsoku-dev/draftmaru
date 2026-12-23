# Screen and action — pre-Figma quality review

This file describes [graph.json](graph.json) for readers. The graph owns the relationships and stable IDs.

## `SCR-QUALITY-01` — Context-pinned design review

- **Requirements:** REQ-QUALITY-01, REQ-QUALITY-02, REQ-QUALITY-03, REQ-QUALITY-04, REQ-QUALITY-05
- **States:** Planned authoring and review surface. Runtime states are not specified or verified.
- **Action:** `ACT-QUALITY-01` — Review the pinned preview and admit a direction. The action is planned and has no destination. Add a state or destination node only when the implemented flow or an observed target supports it.
- **Accepted by:** AC-QUALITY-01, AC-QUALITY-02, AC-QUALITY-03, AC-QUALITY-04, AC-QUALITY-05, AC-QUALITY-06
- **Implementation:** `CODE-QUALITY-01`–`CODE-QUALITY-04` refer to [design intent](../../tools/design_intent.py), [pinned critique](../../tools/design_critique.py), [direction handling](../../tools/design_directions.py) and [workflow routing](../../tools/route_design.py). All code nodes are unverified.
- **Tests:** `TEST-QUALITY-01`–`TEST-QUALITY-02` refer to the [direct design](../../tests/test_direct_design.py) and [routing](../../tests/test_route_design.py) tests. `TEST-QUALITY-03` refers to the [explicit-mode source pipeline](../../tests/test_explicit_mode_packets.py). Its compiled artifacts are synthetic local proof. No test run is claimed, and native and visual acceptance are unverified.
