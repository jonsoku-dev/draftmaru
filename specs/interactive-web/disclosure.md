# Turn a SaaS FAQ accordion into an editable Figma prototype

Figma Flow observes an FAQ or accordion that keeps at most one item open (`single-collapsible`). It links only observed clicks between states that a directed traversal can reach from the start state (`initialState`). Designers edit the question text, answer text and chevron vectors of each state frame. Planners play all six open, close and switch directions from the same `All closed` start frame. Developers check `answerSha256`, `contentSha256`, the `controlElementId` of each source screen, `autoClosedItem` and the target in the graph. [Guide](../../docs/guide.md#web-disclosure-quickstart) · [observation input format](../../docs/web-disclosure-input.md) · [canonical graph](graph.json)

## How it works

1. The user runs the local Node command `tools/web_disclosure_capture.mjs`. Headless Chromium opens the page in an isolated profile, waits for the full scroll and entry animations to settle and clicks the questions in the given `--click` order. It needs no Computer Use, hook, official Figma MCP or API token.
2. The capture checks the `single-collapsible` rules. There are 2 to 16 items with unique labels of at most 160 characters. At most one item is open in each state. `aria-expanded` and `data-state` match the answer text that is actually visible. The trigger box of an open item does not cover the whole item box. Each click passes the `hitTest`, and the scroll position stays fixed.
3. `native_edit.py web-disclosure` binds the record to the canonical graph. It rejects:
   - an unobserved transition, a self-loop or a repeated `expandedItem` state
   - a missing or different `answerSha256`, or a wrong `action` or `autoClosedItem`
   - a control that is not a frame, or a target outside the screen
   - a state that directed traversal cannot reach from `initialState`, such as a separate cycle
4. The plugin creates a frame for each state. Above the trigger header of each source state it places transparent top-level hotspot frames named `Open · <question>`, `Close · <question>` or `Switch · <question>`, with an `ON_CLICK` reaction that does an instant `NAVIGATE`. The `initialState` frame is the flow start. Figma may name it automatically (for example `Flow 8`), so identify it by `flow_start_node_id`, not by `flow_start.name`. A repeated apply reuses frame IDs and does not overwrite an edited reaction.
5. A real `read` confirms that the frames, hotspots and flow start are `current`. Play the six transitions in Figma presentation mode and compare them with the browser.

## Observed on a real SaaS FAQ

The run opened **2 of the 5 questions** in a local SaaS FAQ section, in a desktop layout of 1440 × 900 CSS px, DPR 1. The measured screen width was 1425 px, with a 15 px vertical scrollbar. The screens have 51 elements in `All closed`, 52 with question 1 open and 52 with question 2 open.

**Seven browser inputs** produced **3 states** and, without duplicates, **6 directed transitions**: two opens, two closes and two switches.

| Step | Browser input and result | Figma Design presentation |
| --- | --- | --- |
| 1 | Click question 1 in `All closed` (`open`) → first answer opens | `Open · <question 1>` → question 1 frame |
| 2 | Click question 1 again (`close`) → back to `All closed` | `Close · <question 1>` → `All closed` start frame |
| 3 | Click question 1 in `All closed` again, to return to the source state of the switch | `Open · <question 1>` → first answer frame again |
| 4 | Click question 2 while question 1 is open (`switch`; question 1 closes by itself) | `Switch · <question 2>` → third state frame |
| 5 | Click question 2 again (`close`) → back to `All closed` | `Close · <question 2>` → `All closed` start frame |
| 6 | Click question 2 in `All closed` (`open`) → second answer opens | `Open · <question 2>` → third state frame |
| 7 | Click question 1 while question 2 is open (`switch`; question 2 closes by itself) | `Switch · <question 1>` → second state frame |

The browser side used the mouse input of the capture CLI's headless Chrome (1440 × 900, DPR 1). The Figma side was checked in Figma Desktop: apply, repeated apply (`frame_ids_reused: true`), a real `read` (`status: "current"`) and clicks in all six directions in presentation mode.

## Known limits

The prototype does not cover combinations of the other 3 questions, the keyboard (`Enter`, `Space`, arrow keys), screen reader semantics, accordions with several open items (`multi-collapsible`) or the interpolation of CSS height animations.
