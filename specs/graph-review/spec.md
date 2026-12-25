# Review a graph in Figma Design

Planners, designers and developers review the chosen requirements, screens, components and acceptance evidence on the same Design page. The product graph is canonical. Cards and links on the review board keep the selected node IDs and the source SHA.

1. Pick the node IDs you need from the [feature graph](graph.json). A link appears on the board only when both of its ends are selected.
2. Create a plan for a fixed file and page.
3. Apply it with a `native-edit` task in the registered Design workspace. Check the actual board, its links and the result of a second run.

```sh
python3 -B tools/native_edit.py graph-review --graph specs/graph-review/graph.json \
  --node REQ-plan --node SCR-plan --node AC-plan --node TEST-design \
  --file-key FILE_KEY --page-id PAGE_ID --out reviewed-plan.json
```

The planner looks for acceptance criteria without evidence. The designer compares frames, main components and instances after a second run with the same input. The developer compares declared APIs with actual getter receipts. The [graph](graph.json) links each item to its source and evidence. For API records, see the [responsive web observations](../responsive-web/api-observations.json) and [API priority](../../docs/api-priority.md).

## Offline trace viewer

**REQ-trace-node-label** — For every node type of a valid graph, the selection detail shows a display name and the original `type`. A `reference` node, which holds observed evidence, never shows a missing property or `undefined`. The observed state and SSOT freshness stay as they are.

**AC-trace-node-label** — The [regression test](../../tests/test_trace_report.py) selects every type the graph schema allows and compares its display name. In the offline HTML made from a real observation graph, selecting a `reference` node shows its Korean label `참조 · reference`. A local check is not evidence of a native apply in Figma.

- `REQ-TRACE-QA-LABELS` — `trace_report.py` shows an unknown type with the fallback label `미정 유형` ("undetermined type") and offers `--serve`, which serves the report over loopback HTTP.
- `AC-TRACE-QA-LABELS` — `tests/test_trace_report.py` checks every label fallback and the loopback `--serve` mode.

<a id="traceable-project-handoff"></a>

## Handoff inside one project

When the designer selects the frame of a list screen in Design, the developer can find the code symbol that implements it in the same project, such as `app/app.js#render`. `REQ-dev-handoff` requires a signed selection read that binds the graph and a code baseline, and a state for each target.

`AC-dev-handoff` reads a real Design selection and checks that the file, page and node ID of the list screen and the code symbol agree in the report.

- `stale`: the source differs from the baseline, or the task is old.
- `missing-binding`: a required relationship or symbol is missing.
- `missing-getter`: the signature, read bytes or selected node do not match.

These marks never overwrite the original project check. [Steps](../../docs/guide.md#traceable-handoff) · [Test](../../tests/test_traceable_handoff.py)

## FR-001

When a user reviews an existing project, `inspect` must check the graph and evidence even if the brief contains a cancel action on a form, a note that implementation is on hold, or a request for both design and implementation. A saved review manifest is rechecked by the same rules.

`summary.json` records `design_completion` as `not-claimed`. A review result does not approve a design and gives no permission to create an app. Native evidence for declared Design inputs and the code handoff check stay required. On macOS, a recheck must find the same brief and graph even when an alias and the physical path of the system temporary folder are mixed.

## FR-002

After a web screen is imported into Figma, click links and actual text layout are reviewed separately. Color codes, centered numbers, quantities and long descriptions keep readable margins. Do not insert spaces that the source does not have, and do not shrink text to make it fit.

Break a line again at a space only when the capture shows why lines of the same paragraph were split. If the font changed, record the actual style. Do not overwrite a frame that was already edited. Do not count a missing measurement as a fixed error. [How to run and judge](../../docs/guide.md#inspect-flow)

Evenly spaced chart ticks keep their centers even when the real text widths differ. When rounding makes one line differ by less than 1 px, extend its transparent row only after checking for free space in the parent. Keep rows with a background or clipping and neighboring elements. For text that already crossed a boundary in the source, check extra overflow against the actual overhang on each side.

## FR-003

When the user creates a new screen, render the glyphs of text that mixes currency symbols or several languages before layout. Do not create measuring layers when only reading or reusing a screen. Check the font name and weight together. Do not apply the W numbers of Hiragino Sans to another font. If the sample changed, keep it and stop. Screens the user edits during an export stay protected.

## FR-004

Reviewers can find two texts that overlap in Figma even when each keeps its parent bounds and alignment. Compare ordinary text boxes with the same parent, in the source and in the readback. Text overlaps when both the horizontal and the vertical intersection exceed 0.5 px. An overlap that the source already has is not a new problem.

A screen with a new overlap fails the strict check. The report lists at most 50 pairs per screen in source element order, with their numbers and horizontal and vertical intersection, and states how many more there are. A missing measurement never counts as a resolved problem. Links and layers the user edited stay as they are.

## FR-005

When a web screen becomes native Figma Design layers, fonts and text length can differ from the source. Keep the source alignment and spacing within tolerance, create no new overlap with sibling text, and do not cross the parent bounds further than the source does.

When left-aligned text grows toward a measured neighbor, it first uses the spare space in its own source slot before it moves the neighbor. For centered or right-aligned text, and for vertical or diagonal neighbors whose native line boxes grew taller, adjust both positions within tolerance, the parent bounds and non-text boundaries. Keep overlaps that the source already has, text with a different parent, existing overhang and the input screen object.

When there is not enough room to avoid a new overlap within tolerance (±4 px), follow this order:

1. Do not change the text, text size, line breaks or the input `screen` object. Do not pass by ellipsis, clipping or hiding.
2. Do not cross the parent bounds, including the source overhang, or a non-text wall any further.
3. If there is room within rule 2, remove the new overlap even beyond the alignment tolerance. The review still fails with `text_misaligned`, and `layout_drifts` of the moved element records a `reason`.
4. An overlap remains only when there is no room within rule 2. Choose the placement with the narrowest overlap, keep the review failure and record the `reason` in `layout_drifts`.
