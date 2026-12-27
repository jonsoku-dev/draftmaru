# Draftmaru 4.4.3 release candidate

If an exact edit cannot change a layer, Draftmaru now points to `tools/design_ops.py run`. For text inside a local main component, the error explains how to supply the component ID. See the [changelog](CHANGELOG.md) for the supported fields and the corrected 4.4.2 benchmark.

## Font validation

The editor looks up the available fonts for each layer. It stops searching as soon as it finds the requested family and style, and avoids a second search for the same pair on that layer. A later layer still gets a fresh list. The plan format, approval rules, and rollback steps stay the same.

| Local measurement | First candidate | Revised candidate |
| --- | ---: | ---: |
| Font entries read for 32 text edits | 65,536 | 39,328 |
| Median preflight time | 1.158 ms | 0.529 ms |
| Median apply time including readback | 2.056 ms | 1.417 ms |
| Apply range | 2.016 to 2.483 ms | 1.386 to 1.642 ms |

The comparison used Node.js 26.7.0 on Apple silicon and a simulated Figma API with 2,048 fonts. After warmup, the benchmark ran 11 pairs of batches, alternating which candidate ran first. Each sample is the mean time per transaction over 64 transactions. The table shows the median and range of these means, rounded once to the nearest 0.001 ms. Each apply transaction changed 32 text sizes and returned the expected values. The median apply time fell by 31%. With 64 fonts the ranges overlapped. These measurements exclude desktop and network latency.

## Changes made by someone else during an edit

After its last read, the editor now checks again that each text is still in the main component that the plan names and still has the new value. Before, a text that moved to another main component on the same page in that moment was reported as applied. Now the edit reports a conflict, restores its other edits and does not touch the moved text again. That text can still have the new value. The conflict shows the value it has at that moment and names the variable or style link that the edit removed. It cannot see a move after this last check. This was tested with a simulated Figma API only.

## Before publishing

Verify the [candidate commit and release assets](CONTRIBUTING.md#versions-and-github-releases). The browser tests use sample data. A real Figma session and the behavior of an installed 4.4.3 plugin require separate checks.
