# Turn web tabs into an editable Figma prototype

When clicking a tab changes the panel beside it, Figma Flow observes the screen in the browser and links only the observed clicks as a Figma Design prototype. Designers edit the tab and code layers of each state frame. Planners play A→B→A from the same start frame. Developers check the panel content hash, clicked element ID and target of each state in the graph. [Guide](../../docs/guide.md#web-tabs-quickstart) · [observation input format](../../docs/web-tabs-input.md) · [canonical graph](graph.json)

## How it works

1. The user runs the local Node command `tools/web_tabs_capture.mjs`. Headless Chromium opens the page in an isolated profile, waits for entry animations to end and clicks the given tabs in order. It needs no Computer Use, hook, official Figma MCP or API token.
2. The hash of the visible text in `--panel` identifies a state. The selected state is never guessed from CSS classes. For each click, the capture checks the hit test at the center of the tab, the panel change and the fixed scroll position. It records the frame element ID that has the same box as the clicked tab.
3. `native_edit.py web-tabs` binds the record to the canonical graph. It rejects an unobserved transition, a click to the same state, a target that is not a frame and a target outside the screen.
4. The plugin creates a frame for each state. Above the clicked tab it places a transparent top-level `Click · <target>` frame with an `ON_CLICK` reaction that does an instant `NAVIGATE`. The first state is the flow start. A repeated apply compares existing frames and reactions and does not overwrite an edited reaction.
5. A real read confirms the frames and reactions. Play the same input in Figma presentation mode and compare it with the browser.

## What counts as a tab target

The capture picks one element that has the same size and position as the tab confirmed at the clicked point. The [tab target contract](../../tools/web-interaction-contract.json) supports normal frames and button components. If two elements match at one place, or only a decorative component is there, preparation stops. The [Chromium round trip test](../../tests/test_interactive_capture_release.py) and the [native target test](../../tests/test_web_design.cjs) cover content changes, pinned targets and rejected decorations.

## Observed on a real Devtool home page

The Magic UI Devtool template was opened in a desktop layout of 1440 × 900 CSS px, DPR 1. The measured screen width was 1435 px; the other 5 px are the vertical scrollbar. State A has 159 elements and state B has 175.

| Input | Browser (Chrome) | Figma Design presentation |
| --- | --- | --- |
| Start | First tab (state A) selected, first code panel shown | Same tab and code |
| Click the second tab (state B) | Changes to the second code panel | Moves to the frame with the same code |
| Click the first tab (state A) | Returns to the first code panel | Returns to the start frame |
| Click the unobserved third tab from state A | Not in this observation | Not in the graph, so not linked. Stays in state A |

The browser side was checked with the mouse input of the capture CLI's headless Chromium and by clicking in a signed-out Chrome window. The Figma side was applied with Figma Flow in Figma Desktop, then played by mouse from the prototype URL in the same Chrome. Both the read right after applying and a separate read reported the two state frames, the two hotspots and the flow start as `current`.

## Known limits

- The first version put the reaction on the tab layer itself. Figma Desktop rejected it twice with a 10-second `setReactionsAsync` timeout, and the new nodes were rolled back both times. The same reaction on a top-level hotspot succeeded in the same scene. In a small synthetic scene with the tab at the top of the screen, the direct link also succeeded. The cause inside Figma is not known.
- The logo strip changes all the time, regardless of the tabs. Each state frame keeps the logos from the moment of its capture, so the logo row of state B is mostly empty. Endless animations differ in pixels for the same reason. Panel text decides whether two states are the same.
- The browser changes the panel without animation, so the Figma transition is instant too. Scrolling inside the code panel, keyboard focus and screen reader semantics are not part of the prototype.
