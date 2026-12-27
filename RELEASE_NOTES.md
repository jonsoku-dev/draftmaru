# Draftmaru 4.4.3

This version fixes the exact edit (`native-edit`). When a layer or a field is not one that it can change, it now names the command that can. It also no longer reports success for a text that someone moved while the edit ran. The [changelog](CHANGELOG.md) lists every change.

## Who should update

Update if Codex or Claude Code edits existing Figma files for you. If you only draw new screens or import web pages, nothing changes for you.

Use the [one update command](docs/installation.md#updates), then reopen the panel in Figma when the setup page tells you. Your plans, plugin ID and workspace stay the same.

## The right command for each layer

You ask for a change in the conversation as before. Codex or Claude Code picks the command.

| What you want to change | Command |
| --- | --- |
| Font size, font family or color of a text inside a local main component | `native-edit`, with the ID of the component in `main_id` |
| Background color, side padding or corner radius of a local main component | `native-edit`, without `main_id` |
| The words of a text | `design_ops.py run` |
| A text outside of a component, a normal frame or an instance | `design_ops.py run` |

Before 4.4.3, `native-edit` refused the last two rows without a way forward, and a small model stopped there. The refusal now names the other command. For a text outside of a component, it says:

```text
For text inside a local main component, set main_id to the component's exact ID. Omit main_id for component fields. For other text, use tools/design_ops.py run
```

For the words of a text, a normal frame or an instance, the message has other words and names the same command. Some layers in a main component are still refused without a command: a color that comes from a style, a layer with several fills, a text with mixed fonts, and corners with different radii. Use `design_ops.py run` for them too.

A refusal changes nothing in Figma. With `expect`, `design_ops.py` also protects the previous value: it stops when the value is no longer the one that you saw.

## When someone else works in the file

An exact edit writes the value, reads the page and then reports. During that read, another person can move the text to another main component. Before 4.4.3, the edit still reported success.

Now it checks each text again after the read. The text must still be in the component that the plan names, and must still have the new value. If not:

- The edit reports a conflict instead of success.
- It restores its other edits.
- It does not touch the moved text again. That text can still have the new value.
- The conflict shows the value that the text has at that moment, and names a variable or style link that the edit removed.

Read the page again before the next edit.

## Font validation

The editor looks up the available fonts for each layer. It stops searching as soon as it finds the requested family and style, and avoids a second search for the same pair on that layer. A later layer still gets a fresh list. The plan format, approval rules, and rollback steps stay the same.

| Local measurement | Before the font change | After the font change |
| --- | ---: | ---: |
| Font entries read for 32 text edits | 65,536 | 39,328 |
| Median preflight time | 1.158 ms | 0.529 ms |
| Median apply time including readback | 2.056 ms | 1.417 ms |
| Apply range | 2.016 to 2.483 ms | 1.386 to 1.642 ms |

The comparison used Node.js 26.7.0 on Apple silicon and a simulated Figma API with 2,048 fonts. After warmup, the benchmark ran 11 pairs of batches, alternating which version ran first. Each sample is the mean time per transaction over 64 transactions. The table shows the median and range of these means, rounded once to the nearest 0.001 ms. Each apply transaction changed 32 text sizes and returned the expected values. The median apply time fell by 31%. With 64 fonts the ranges overlapped. These measurements exclude desktop and network latency.

## What was tested

The exact edit ran in a real Figma file on macOS, in Figma Desktop, on 2026-12-27.

| Test in a real Figma file | Claude Code 2.1.348 | Codex CLI 0.180.0 |
| --- | --- | --- |
| "Change the font size of this text in the component from 18 to 24" | Applied, and read back as 24 | Applied, and read back as 24 |
| The same request for a text outside of a component, from 18 to 22 | Refused with the message above, then changed with `design_ops.py run` | Refused with the message above, then changed with `design_ops.py run` |

Each host finished each task once, in its own conversation (`claude-sonnet-5-5` and `gpt-6.3-astra`). Two earlier tries in Claude Code stopped at the startup check and changed nothing, because the prompt did not explain the test setup. A separate read confirmed every value. The conversations used the maintainer setup for an unreleased version. The prompts named the exact edit and explained this setup, so they do not show whether a model picks the command by itself.

Commands from a shell also changed the padding and corner radius of a component, and refused a text that had moved before the edit.

Every release also passes the unit tests, the browser tests, the tests with Codex and Claude Code, and the coverage limits before it is pushed. Most of them use a simulated Figma.

## Known limits

- **A move during the edit was tested with a simulated Figma only.** In five tries with two real Figma windows, the edit finished before the move arrived.
- The edit cannot see a move after its last check.
- Refactoring, theme changes, adopting components, prototype flows, platform reviews, the component lab, the graph review board and creating component families also read the page after their last change, and do not check again. When someone changes the page in that moment, they can report the change as applied. This is older than 4.4.3.
- Nobody has run this version on a real Windows computer.
