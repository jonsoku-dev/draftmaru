# Alignment audit

Codex measures the baseline the user intended on the actual screen and explains the deviation and its position. The registered Figma plugin uses the existing Design read path. Each result records its rules and screen scope. [Feature graph](graph.json)

| User task | Passes when | Evidence |
|---|---|---|
| Check that the header and rows of a table on a local screen line up | One reference and the targets that are actually visible are measured in the same screen state at each given width. A missing or duplicate reference, or a missing target, is unverified. | Original and guide images per width, and JSON with the rule hash, signed distance and tolerance |
| Check an intended indent | The target gap is a signed value. The judged deviation is the measured distance minus the target. | Reference, target, axis and edge, target gap |
| Compare the ink of text and an icon inside CSS boxes | A web rule with `measurement: "paint"` measures the real browser pixel bounds of simple text elements and SVGs. The reference and target boxes are kept separately. `expectedOffset` and `tolerance` apply to the signed difference of the ink bounds. | CSS `rect` of both, `paintedRect` computed from pixels, the captures before, hidden and restored, and the rule hash |
| Check that two nodes in a Design file share a line | Uses the absolute bounding boxes in a read receipt whose file, page and task version match. Reads only the requested IDs. Keeps the selection and design values. | Node IDs, coordinate system, absolute values, deviation and receipt identity |
| Compare before and after fixing shared spacing | Measures again with the same rules, browser, logical screen path and viewport. If a local screen moved to another port, Codex confirms that it is the same target. | Before and after HTML that open on their own, with their check state |

## Boxes and ink

The default web check measures the CSS box of an element. With `measurement: "paint"`, it also records the ink bounds seen in real screen pixels, only for visible simple text elements and supported SVGs. The bounds come from captures of one target while visible, hidden and restored.

The result is unverified when the target area differs before and after restoring, or when the target is empty, dynamic, clipped or unsupported. Decorated HTML elements are rejected so that backgrounds and borders are not mixed into the ink. `paintedRect` is the bounds of the actual pixel change. It does not judge visual center of mass or optical balance, so the report keeps `perceivedBalance` as `not-assessed`.

Checks in the Figma page coordinate system use the axis-aligned bounding boxes of the read receipt. A web pixel check says nothing about the optical size of a Figma node.

When the user asks for a fix, Codex changes the value where it is owned: the shared container, the design token or the project graph. State an intended optical correction in the target gap or range of the rule.

## Acceptance for the registered viewer

The status title, body and selection table of the registered viewer share the same inner margin. At 320px and 400px, the baseline deviation is at most 0.5px, nothing overflows horizontally, and each column header lines up with its data. [Viewer rules](../../tools/relay_alignment_rules.json) · [example rules for a review workspace](owned-workspace.rules.json)
