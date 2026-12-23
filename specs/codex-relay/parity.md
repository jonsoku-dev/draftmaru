# Panel and Codex parity inventory

`parity-inventory.json` is the source inventory of panel actions and the way to reach the same result in Codex or Figma. It covers the published import, graph and review panels, the removed workspace and chat panels, and actions that exist only in Figma. Removed controls keep their rows, so their absence is never counted as a replacement.

The inventory records evidence from the checked-out source. It is not a claim that an old screenshot or a CLI parser option proves a live native operation.

## Status meanings

- `codex_route`: Codex has a documented path to the same user outcome. The row states its limits.
- `figma_runtime_or_direct_interaction`: the outcome needs the actual Figma plugin, canvas or Present. A readback or command receipt can support it but does not replace it.
- `retained_panel_control`: the panel still shows this control. A Codex path may also exist but does not recreate the same interaction.
- `no_equivalent`: no path in the current source reaches the whole outcome. `codexPath` may record a parser option or partial protocol as evidence of an incomplete route.

## Updating a row

Update a row only after you trace the selector through task admission, signed request, host dispatch, native result and user-visible outcome. Matching operation names do not prove equivalence. Keep the file and page scope, user confirmation, partial or full behavior, and readback limits on the row.
