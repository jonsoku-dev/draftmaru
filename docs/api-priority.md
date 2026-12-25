# Plugin API evidence priority

This queue ranks Plugin API members that nobody has yet observed running in Figma. Use it to choose what to probe next. To see what Codex can create and edit on the canvas, read the [Figma Design capability list](figma-capabilities.md).

Run these commands in a clone of the repository. Do not run them in the installed plugin folder: the files in `.draftmaru/` would change the package, and the startup check would block.

```sh
python3 -B tools/api_priority.py build --out .draftmaru/api-priority.json
python3 -B tools/api_priority.py queue --inventory .draftmaru/api-priority.json --format graph > .draftmaru/ranked-graph.json
python3 -B tools/api_priority.py queue --inventory .draftmaru/api-priority.json --receiver TEXT --limit 30 --feasible-only
python3 -B tools/api_priority.py queue --inventory .draftmaru/api-priority.json --design-only --feasible-only
python3 -B tools/api_priority.py build --baseline-only --out .draftmaru/api-priority-baseline.json
python3 -B tools/api_priority.py build --observations specs/graph-review/api-observations.json \
  --overlay .draftmaru/new-sanitized-api-observations.json --out .draftmaru/api-priority-updated.json
```

## Current size

By default, `build` joins the pinned audit with the committed observations for editable web, responsive web, and Design scene, service, and value inspection. The overlays cover 557 of the 1,382 members, so the queue has 825 unobserved rows. `--baseline-only` gives the queue of the pinned audit alone, with 1,255 unobserved rows. Code that calls `build()` directly also gets the baseline.

The Design-only feasible queue has 12 rows:

- eight service or API properties
- two variant getters that threw on the owned fixtures
- two `TRANSFORM_GROUP` properties without a public factory

## Filters

| Option | Rows that stay |
| --- | --- |
| None | Every unobserved row, so blockers stay visible: unknown receivers, type-only declarations, and editor or permission limits. |
| `--feasible-only` | Readable properties, approved read-only methods, and approved methods that write to owned layers. |
| `--design-only` | Rows whose `design_scope` is `design-node`, `shared-node`, or `design-api`. |
| `--receiver TEXT` | Rows for one exact receiver type. |

`--limit` defaults to 50 rows for JSON and to the whole queue for `--format graph`.

Each row lists its receiver node types, matching user roles, editor and permission requirements, Design scope, evidence links, and the reason for its feasibility rank. A property can be readable even when the SDK also allows writes. Only methods that the tool maps explicitly enter the read-only or owned-write queue.

Four members need special handling:

- `InstanceNode.mainComponent` is `write-only-in-dynamic-page`. Read it with `getMainComponentAsync()` on an owned instance.
- `ComponentNode.instances` is `unavailable-in-dynamic-page`. Call `getInstancesAsync()` on the owned fixture component. The probe stores only a count.
- `UIAPI.onmessage` and `CodegenAPI.refresh` are functions. The property probe neither calls nor serializes them.

## What counts as evidence

The score orders the work. It does not show that a member works. A member counts as observed only when a test evidence node has an `observed member` edge to its exact `member:<hash>` audit key. An unlinked node with status `observed` adds nothing.

Each `--overlay` must have a timezone-aware `observed_at` that is not in the future, a SHA-256 receipt reference, and at least one successful getter call. Repeat `--overlay` to join more graphs. The tool checks unique IDs and edge endpoints. It does not compare the receipt hash with a raw receipt file, and it cannot prove that the plugin produced the overlay.

## Collect more observations

The [native API probe](native-api-probe.md) takes candidates from this queue and skips members that already have evidence. For service and value observations, build a file-scoped developer plugin with [`design_api_inspect.py`](../tools/design_api_inspect.py), which has no subcommands, or with the `prepare` command of [`native_value_paths.py`](../tools/native_value_paths.py). Run either tool with `--help` to see its inputs.

To check known members again on a newly installed version, add `recheck_member_ids` to the private probe selection, with 1–16 exact member keys that already have evidence. Set the candidate offset to zero and select nodes that support those members. Without this field, the probe continues with unobserved members.

Committed overlays keep timestamps, total getter counts, and receipt hashes. They omit file, page, and node IDs and raw readbacks.
