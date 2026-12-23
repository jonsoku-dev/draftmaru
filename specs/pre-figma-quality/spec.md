# Pre-Figma quality review

This review checks a design before it goes to Figma. The design is authored from the actual brief, its context and the applicable design system. The requirements come from the original request. The graph marks them `observed` as source facts, not as proof of implementation.

## Requirements

- **REQ-QUALITY-01** — Author from the actual brief, its context and the applicable design system. Do not fall back to a preset genre or a canned direction.
- **REQ-QUALITY-02** — Tie the critique to a pinned source, render or preview. Give the location of each issue and the disposition of each warning. Do not invent an aesthetic score.
- **REQ-QUALITY-03** — Proceed with a single concrete direction or a direct user instruction. Do not require A/B alternatives.
- **REQ-QUALITY-04** — Compare candidates only when the direction is unresolved or the user asks for a comparison.
- **REQ-QUALITY-05** — When a direction is admitted, tell an actual user instruction apart from an invented or synthetic choice.

## Acceptance criteria

- **AC-QUALITY-01** — Show the supplied context and the applicable design system as authoring inputs. Do not silently substitute a preset direction.
- **AC-QUALITY-02** — Tie each critique item to a location in the pinned source, render or preview, and record the disposition of each warning.
- **AC-QUALITY-03** — Do not emit an invented aesthetic score as quality evidence.
- **AC-QUALITY-04** — A concrete direct instruction can proceed without an A/B choice.
- **AC-QUALITY-05** — Compare candidates only on explicit request or when the direction is unresolved.
- **AC-QUALITY-06** — Do not treat generated candidates or a synthetic selection as user direction. Structural checks, contrast checks and demo wiring do not certify visual quality.

## Overlap risk when long text reflows

- `REQ-QUALITY-REFLOW` — The `--expert` quality check simulates one more line of text height and reports `text-reflow-overlap-risk`.
- `AC-QUALITY-REFLOW` — The separate module `tools/design_quality_expert.py` and its unit regression tests detect the overlap risk.

## Evidence

The review does not create an aesthetic score. This specification contains no generated candidates, design assets, Figma inspection, browser/runtime evidence, or visual-quality certification. Native visual acceptance is **blocked/unverified**.

[graph.json](graph.json) registers the relationships, and [screen-spec.md](screen-spec.md) describes the screen and action by graph ID. Registration is not evidence that a capability is implemented. Local checks do not certify visual quality.
