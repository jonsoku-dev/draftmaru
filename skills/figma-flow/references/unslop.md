# Unslop critique for this product

This document adapts [unslop](https://github.com/heydamir/unslop/tree/7b01aa91a3f0074dadc00d6d4b3d098ab12dcbfd/skills/unslop) by Damir Sokolovsky for choosing and reviewing directions in Figma Flow. From the original it uses the five direction items, the rule that the scope of a fix follows the size of the defect, and the nine-step critique. It was modified: the rules for grid, type, color, icons, motion and approval are the project rules below, and the text was rewritten in English for Figma Flow. This document is available under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). When you copy or adapt it, keep the name Damir Sokolovsky, the link to the original and a note about the changes.

The [bundled original](../../../vendor/skills/unslop/SKILL.md) is a separate document. Its references, images and license are kept at a pinned commit and checked by the [dependency check](skill-dependencies.md). Keeping the original does not mean that its tools ran or that its rules are approved for the current work.

## Scope and priority

Read this when you write drafts for a new UI or campaign, redesign an existing screen, or review a finished screen. Do not add design changes to a simple technical fix or a source comparison. Use it together with Impeccable, design-taste-frontend where it applies, and the [design review](design-review.md).

The user's request, the selected draft, the given design system and the project's accessibility and asset rules come first. Do not overwrite design tokens with example numbers from the original.

- **Grid:** follow the project tokens and [visual quality](visual-quality.md). Do not replace the 8px grid of a campaign with the 4px default of the original.
- **Type:** choose a typeface with real samples of heading, body and controls in the target language. A Latin recommendation does not replace a Korean or Japanese sample. For Korean, Japanese and Chinese screens read the original [CJK rules](../../../vendor/skills/unslop/references/cjk.md) first. For Arabic and Hebrew read the [right-to-left rules](../../../vendor/skills/unslop/references/rtl.md).
- **Color:** do not force one accent, a neutral background or light font weights on every product. Keep meaningful colors, heavy headings, gradients and motion of a game or brand as the selected direction needs, and check readability and focus.
- **Icons and logos:** an icon is an editable vector, a logo is an actual generated image. Keep existing assets that the user specified.
- **Differences between drafts:** with a given design system, make them in the composition, flow and hierarchy that it allows. Do not change color or type just to create a difference.

## 1. Write the direction in five items

Read the brief, the existing brand and the research. Record these for each candidate in its plan or in `research.md`. Do not add an approval document or a score.

| Item | Record |
| --- | --- |
| Product | One sentence: whose action does this screen help? |
| Character | 2 or 3 concrete qualities that suit the product, with the reason |
| World | The place or context that ties color, material and images to the product |
| Moment | 1 or 2 pieces of content that deserve attention, and why |
| Signature detail | One small expression that belongs to this product, and where it is used |

For drafts, make the candidates from this and wait for the user's selection as usual. In production, keep the selected direction. Do not ask for the same selection again because the original asks to confirm a direction. A proposal to change the direction after approval is a change of scope; never overwrite the current selection silently.

## 2. Set the scope from the real screen

First look at the real screen on desktop and mobile and in the states that matter. If you use a browser, finish [browser access](browser-access.md) first. For a Figma delivery, also check an actual Figma export and native readback. An HTML capture does not replace the check in Figma.

For each problem, record the actual element or node, the observed value and the effect on the user. If the problems spread over several areas, do the whole critique. If only a part is wrong, fix only that part. If there is no defect, record concrete observations and the final capture, and keep the design. Do not invent a defect or redesign anything to fill the record.

<a id="nine-steps"></a>

## 3. Critique and fix in nine steps

Check each item across the whole screen before the next one. For an item without a change, record the observation and why it stays.

| Step | Check |
| --- | --- |
| Spacing | Project grid, space inside and between groups, equal size for equal roles, alignment |
| Color | Hierarchy of content and controls, meaningful emphasis, contrast, competing decoration |
| Icons | Real meaning, one consistent style, source of the asset and its final place |
| Text | The user's action and result are clear; no unverified claims, needless exclamations or badges |
| Type | Glyphs of the target language load, hierarchy of roles, real line breaks, stroke density, aligned numbers |
| Composition | Order of reading and use, visual anchor, density that suits the product, mobile rearrangement |
| Detail | Relation of corners and padding; input, error, selected and focus states; click areas |
| Images | Content tied to the product and its world, real crop and readability, no meaningless filler |
| Motion | Explains an action or state, does not distract, respects reduced motion |

After you remove something, check that the screen does not now look like a template for any product. Do not solve that by changing the product name, content or behavior, or by inventing features, claims or data.

## 4. Connect to the existing review

- **Before the selection:** use the loop of preview → `design_quality.py` → fix, and the review note of each candidate. `python3 -B tools/design_quality.py --layout ... --aesthetic` also measures `weak-type-hierarchy`, `text-overcrowding`, `ai-slop-pattern`, `whitespace-imbalance` and `weak-cta-hierarchy`. These numbers support the self-critique. They do not replace looking at the screen or the user's acceptance.
- **After the selection:** record the place of the element, the observation, the changed value and the captures before and after in `critique.findings` or in the matching `critique.checks`. Do not enter `pass` for a check that you did not do.

After a fix, look again at the current output on desktop, mobile and in the affected states, then run `prepare_design_review.py` and `check_project.py`. Documents, hashes and checklists do not certify aesthetic quality or user acceptance. Do not list a bundled reference in `skills` of the receipt as if it were an installed skill.

`snapshot.mjs` and `story.mjs` of the original are [not bundled](skill-dependencies.md#sources-and-scope); do not run them. For a real browser review, use the host tool with its allowlist. If the user asks for an explainer video, treat it as separate scope and check the tool, access and result there.
