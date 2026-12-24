# Visual quality requirements for direction drafts

The plugin does not design a draft. The agent writes `<letter>/source.py` and `native-layout.json` of a campaign. The plugin validates them, writes them to Figma and reads them back. So the quality of a draft depends on two things: following these requirements while you write, and the [quality gate](#quality-gate) that checks the result. Apply this document **before** you prepare the review package of [direction and review](direction-selection.md). Every item can be checked with a number or a layer property. "Make it look good" is not a requirement here.

Draw screens that you make directly on the canvas with [design-ops](design-ops.md). The `native-layout.json` syntax and `design_quality.py` below are for the review package. Check design-ops screens with `design_lint.py` and the PNG. The criteria for hierarchy, spacing, contrast and text are the same for both. To compose a screen without a pattern, see [when no pattern fits](design-ops.md#no-pattern-fits).

## Move a web screen to editable Figma layers

- **Text width.** The `w` of a text layer is the **actual content area** that the text can fill, not the bounds of the selected glyphs. Measure CSS padding, icons, badges and columns on the same row, line height and letter spacing together. For a separate one-line piece, set `max_lines: 1` with the exact `leading` and pixel `letter_spacing`. Give a paragraph the width and height for real line breaks. Figma's auto height does not push down the next text or button at absolute coordinates.
- **Nothing left out.** The import check does not bring back what the source conversion left out: outlines, notches, selection marks, error help, loading text. For each state, compare the visible elements of the source with the result.
- **Fonts.** Check the real family, style and weight in the browser and in Figma. For a measurable font, set `file` in its family record in `fonts/sources.json` next to the layout. For separate face files or a TTC, set `file` and `index` for each style inside `styles`, for example `{"Example Sans":{"styles":{"Bold":{"file":"fonts/bold.ttf","index":0}}}}`. Read a system font that you cannot distribute from its local installation. When you get an estimated-width warning, check the fit with the real font.

`product_buttons` in each state of `state_layouts` declares real, reusable instances of product buttons. This example has one state. Define `Primary` in the `control_styles` of that candidate and viewport.

```json
{
  "product_buttons": {
    "invite-submit": {
      "box": [24, 260, 342, 44],
      "variant": "Primary",
      "label": "Send invite"
    }
  }
}
```

Corners and the focus ring of an input field are part of the state. For a rounded outline on an opaque solid background, use a rectangle filled with that background color, with the actual radius and stroke. The optional `shadows` array of rectangles, ellipses and button styles lists the CSS shadows in order. For example, `[{"x":0,"y":0,"blur":0,"spread":3,"color":"#b91c1c","opacity":0.2}]` is one layer of an error focus ring. The Figma read check compares effect order, offset, blur, spread, color and alpha with the actual node.

A product instance gets its real label, centered alignment, padding, fill and any border it needs. A button in a loading state uses the loading variant and its text. Declare navigation that only lets a reviewer try the states as separate `control_boxes` with prototype links. Do not draw the button body again as a separate rectangle and text.

The import and `verify-native-review` check the width, height, line count and overlap of the real native text boxes, and the position and size of controls and labels. A fractional width with `max_lines: 1` is rounded up to the next whole pixel. If the real glyphs still overflow, the package fails. Then use **Save failure diagnostics JSON** to see the layer key and the authored and measured coordinates, and for a one-line overflow also the natural width. Fix the assigned space, line break or surrounding layout in the source, and make a new review. Compare every viewport and state in the output PNG with the real web screen. Record the measured check and your visual judgment separately.

## 1. Required checklist

Check every draft, viewport (desktop and mobile) and state. R1, R4 and R13 depend on the [surface kind](#surface-kind). A gate code marks the items that the gate decides. Check the items without a code yourself and record the result in the review note.

| # | Requirement | How to check | Gate code |
| --- | --- | --- | --- |
| R1 | **Visual anchor on entry screens** (marketing, game). Every entry state (cover, entry) has at least one of these: an exploratory (non-reference) image layer, a shape composition with `role: "illustration"` (2 or more circles or rounded shapes that show an object, person or light), or a `gradient`. Its size is at least 30% of the short side of the frame. | Take the union area of the visible visual layers inside the frame. Divide the side of a square with that area by the short side (`metrics.anchor_share`). Overlap counts once, and layers with 0 opacity do not count. | `no-visual-anchor` |
| R2 | **No meaningless bars.** Every layer that is not text declares a `role`, and you can say in one sentence what the shape is on the screen (curtain, front edge of the stage, pool of light). Do not decorate with horizontal bars that look like text lines (thickness ≤ 64px, length/thickness ≥ 6). Declare a separator as `role: "divider"` and place it only where it separates two areas. | See whether each layer has a `role`, and whether each bar shape is explained as a divider, frame or illustration. | `placeholder-bar`, `missing-role` |
| R3 | **Share of decoration.** Shapes without a role or with `ornament`: at most 8, and at most 25% of the frame area. Declare a structural shape, such as a screen border, as `frame`. | Count the shapes and add up the area. | `ornament-heavy` |
| R4 | **Type scale of 3 to 5 steps.** One state has 3 to 5 different font sizes (from 2 for product, form, data and game). A step above 20px is at least 1.25 times the step below it (1.125 for the other surface kinds). Steps up to 20px are at least 1.1 times apart (1.05). Example: 16 / 24 / 40 / 88. | Collect the `size` of the text layers and compare neighbors. Large steps get 1px of tolerance for rounding. The count warning starts at 7. | `type-scale` |
| R5 | **Minimum font size.** Every text `size` ≥ 12. For body text, 16 or more on desktop and 14 or more on mobile are recommended. | `size` | `tiny-text` |
| R6 | **8px grid.** `x, y, w, h` of layers and control boxes are multiples of 8. Only dividers of 1 to 4px and line `leading` are exempt. Record the reason for any other exception in the review note. | Look at the remainder after dividing by 8. `--expert` looks only at the alignment ratio of `x`, `y`, gaps and padding, so check `w` and `h` yourself. | `off-8px-grid` (`--expert`) |
| R7 | **Asymmetric composition.** At least one of the 2 or 3 drafts in a comparison is asymmetric, for example text aligned left and the visual anchor on the right. If 3 or more texts of a state all have `align: "center"` and the same x center, the state counts as monotonous symmetry. | `align` and `x + w/2` of the texts. | `all-centered` |
| R8 | **Difference between drafts.** All three must differ between drafts: composition (place of the visual anchor and the text columns), typography (display family or type steps), and color (HEX of the `bg` role and of the accent). The same layout with other color names is not another draft. | Compare `fonts`, `colors` and the layer coordinates of the entry state side by side for each candidate in `native-layout.json`. | (agent checks) |
| R9 | **WCAG contrast.** Text ink against the background directly below is at least 4.5:1, or 3.0:1 for `size` ≥ 24. The background is sampled over the whole text box and composited from the rect and ellipse fills at each point, or the `bg` of the state if nothing covers it. The lowest contrast among backgrounds that take more than 5% of the box decides. `divider` and lines up to 4px thick are not backgrounds. Over an image or gradient, pixels of the pinned source asset are measured. If that is not possible the result is `contrast-unknown`; check the render yourself. | Compute contrast from the HEX of the color roles. | `contrast`, `contrast-unknown` |
| R10 | **Touch area.** A control box is at least 44 high on mobile and 36 on desktop, and always at least 44 wide. It does not overlap a text layer; the control draws its own label. A button must be visible: the `fill` in `control_styles` differs from the background at its place by at least 1.25:1, and `ink` against `fill` is at least 4.5:1 (3.0:1 for `fontSize` ≥ 24). A "Back" button in the background color looks like floating text. | `control_boxes` values `[x, y, w, h]`, and the HEX of `fill` and `ink` in `control_styles`. | `control-size`, `control-text-overlap`, `control-invisible`, `control-label-contrast` |
| R11 | **Text boxes.** Texts do not overlap. Lines × `leading` ≤ `h`, and the longest line fits in `w`. Without the font file, the gate estimates 1.0em for CJK and 0.56em for the rest. | Intersection area of the boxes, line width. | `text-overlap`, `text-overflow`, `text-overflow-estimated` |
| R12 | **Inside the frame.** A layer goes at most 4px outside the frame. Only a background, decoration, illustration or image that is cropped on purpose (bleed) is exempt; declare its `role`. | Coordinates and frame size. | `off-canvas` |
| R13 | **Content density** (marketing, game). Text and visual elements (shapes with the role illustration or image, images, gradients) cover at least 12% of the frame. Do not leave only two lines of text on an empty stage. | Sum of areas / frame area. | `low-density` |
| R14 | **Real text.** Leave no filler such as lorem ipsum, asdf, test, "Text Text" or "Button 2" on the screen or in button labels. | Every `value`, and the `label` of `product_buttons`. | `placeholder-copy` |

<a id="surface-kind"></a>

### Surface kind (`surface_kind`)

Rules for a campaign landing page would warn about a good login form or dashboard. The gate decides the kind of surface first and then chooses the composition rules.

| Kind | Anchor and density (R1, R13) | Template look (equal cards, repeated labels, section numbers) | Number of font sizes without a warning | Minimum whitespace |
| --- | --- | --- | --- | --- |
| `marketing` | yes | yes | 3–6 | 20% |
| `game` | yes | no | 2–6 | 5% |
| `product` | no | no | 2–6 | 10% |
| `form` | no | no | 2–6 | 10% |
| `data` | no | no | 2–6 | 5% |

You can write the optional field `"surface_kind": "data"` at the top level, in a candidate or in a state of `native-layout.json`. The declaration closest to the state wins. A value outside the list is an error.

If you leave it out, the gate infers the kind from the content of the screen, in this order: game marks (HP, SCORE and so on); a large heading (44px or more on desktop, 34px on mobile) with a visual element; names of input fields; 3 or more numbers with a unit or separator; a large heading without a visual element, which counts as `marketing`; and 3 or more controls. A screen without evidence takes the kind of the entry screen, and otherwise `marketing`. `surface_kind` and `surface_kind_source` (`explicit`, `inferred`, `default`) in `metrics` show the result. If the inference is wrong, declare the field. Do not declare a landing page as `product` to avoid warnings.

More rules:

- An exploratory image asset can be a layer. A reference asset such as a browser screenshot (`"reference": true`) cannot; it is shown only as a separate reference. For a visual anchor, use an exploratory image or a shape composition.
- Every color role needs a use on a real screen. An unused role is blocked before any write to Figma. A `stroke` counts as a use.
- A role does not borrow the use of another role with the same HEX. If one color has two meanings, declare two roles and give each its own use.

## 2. Layer vocabulary

These optional properties are valid in `state_layouts[viewport][state].layers[]`.

| Property | Applies to | Value | In Figma |
| --- | --- | --- | --- |
| `role` | every layer except text | One of `background`, `surface`, `illustration`, `image`, `divider`, `ornament`, `frame`. Missing: warning `missing-role`. Another value is refused before any write to Figma | Not written (for validation and the gate) |
| `opacity` | every layer except text | 0 < opacity ≤ 1, default 1 | `node.opacity` |
| `radius` | `rect` | From 0 to min(w, h)/2 | `cornerRadius` |
| `stroke` | `rect`, `ellipse` | Name of a color role in `colors`; the same namespace as fill | Variable binding of `strokes`, `strokeAlign = INSIDE` |
| `stroke_width` | `rect`, `ellipse` | Required with `stroke`, not allowed without it. Above 0, up to min(w, h)/2 | `strokeWeight` |

An `ellipse` has the form `{id, kind: "ellipse", x, y, w, h, fill, stroke?, stroke_width?, opacity?, role?}` and is made with `figma.createEllipse()`. Numbers must be finite, and `w` and `h` above 0. `fill` and `stroke` must be declared color roles. An unknown kind (`Only declared native draft layer kinds allowed`) and a property that the kind does not have (`Undeclared native draft layer property …`) are refused before any write to Figma. The check does not stop at the first layout problem; it lists all of them under `Authored layout invalid (N)`. The read check confirms that a rect exists as RECTANGLE and an ellipse as ELLIPSE, and compares `cornerRadius`, `strokeWeight` and `opacity` within ±0.001.

This example shows some layers with rect radius, stroke and opacity together with ellipses.

```json
[
  {"id": "spot-halo", "kind": "ellipse", "x": 704, "y": 64, "w": 496, "h": 496, "fill": "paper", "opacity": 0.08, "role": "illustration"},
  {"id": "stage-pool", "kind": "ellipse", "x": 664, "y": 528, "w": 448, "h": 80, "fill": "paper", "opacity": 0.24, "stroke": "line", "stroke_width": 2, "role": "illustration"},
  {"id": "stage-mark", "kind": "rect", "x": 544, "y": 488, "w": 192, "h": 64, "fill": "ink", "radius": 8, "stroke": "accent", "stroke_width": 3, "role": "illustration"},
  {"id": "stage-lip", "kind": "rect", "x": 112, "y": 640, "w": 1056, "h": 8, "fill": "accent", "role": "divider"},
  {"id": "mark-caption", "kind": "text", "value": "The stage mark where the shadow stays", "x": 192, "y": 576, "w": 896, "h": 32, "size": 16, "leading": 24, "ink": "muted", "font": "body", "align": "center"}
]
```

The stage mark is one outlined `stage-mark`, not four 3px bars. The order of layers is the stacking order. Put the visual anchor first, and the stage frame and text above it.

<a id="quality-gate"></a>

## 3. Quality gate (`design_quality.py`)

### Preflight in Figma

Before it makes a review page, the Figma plugin checks that the fonts (family and style) are installed, and checks image asset keys, font roles of text, control boxes (4 finite numbers, w and h > 0) and state layouts. If anything is wrong, it creates no page, variable or style and lists all problems in one message, in the panel's language. The message says that the file was not changed.

Install the font or fix the layout for each item, then run the plugin again. Do not rename a font just to pass. If you have to change it, change `fonts` and the type specimen of the draft together.

### Run

Run from the plugin root.

```sh
python3 -B tools/design_quality.py --layout reviews/r1/native-layout.json --out reviews/r1/quality.json
python3 -B tools/design_quality.py --layout reviews/r1/native-layout.json --strict --expert --aesthetic
python3 -B tools/design_actions.py quality --manifest reviews/r1/directions.json --expert --aesthetic
python3 -B tools/design_actions.py prepare-native-review --manifest reviews/r1/directions.json --out reviews/r1/prepared --strict --expert --aesthetic
```

- The input is an authored native layout with the schema `figma-flow-authored-native-layout-v1`. `quality --manifest` finds the layout path declared in the manifest and runs the same check.
- The report is `{schema: "figma-flow-design-quality-v1", passed, errors, warnings, metrics}`. Each item has `code, severity, candidate, viewport, state, layer, message, fix`. `message` and `fix` are in Korean; explain them in the user's language. `metrics` has the numbers for each candidate, viewport and state.
- Exit code `0` means passed and `1` means errors. **Errors block. Warnings do not.** `--strict` also fails on warnings.
- `design_actions.py prepare-native-review` runs this gate on `--layout` (or the default layout of the manifest) **before** it makes a packet, and accepts `--strict`, `--expert` and `--aesthetic`. With an error, or a warning under `--strict`, it makes no packet, fails, and prints the report path and a summary. The `quality` object of the result has `warning_codes`, `expert_summary` and `aesthetic_summary`.

### Error codes (block the review package)

| Code | Meaning | Fix |
| --- | --- | --- |
| `contrast` | Contrast with one of the actual backgrounds below the text box is under 4.5:1 (3.0:1 from 24px). Also found when only half of the text crosses a dark surface | Change the HEX of the ink or background role, or move the text onto a surface with enough contrast. |
| `off-canvas` | A layer goes more than 4px outside the frame | Move or shrink it into the frame. For an intended bleed, declare the role `background`, `ornament`, `illustration` or `image`; then it is only a warning. |
| `text-overlap` | The intersection of two text boxes is more than 5% of the smaller box | Separate the boxes vertically or shorten one text. |
| `text-overflow` | The text does not fit in its box (measured with the font file) | Increase `w` or `h`, add a line break, or go one step down in `size`. |
| `tiny-text` | Font size under 12 | Set `size` to 12 or more. |
| `control-size` | Control box lower than 44 on mobile or 36 on desktop, or narrower than 44 | Enlarge it to the minimum. |
| `control-text-overlap` | A control box overlaps a text layer | Move the text. The control draws its own label, so do not add the label as a text layer. |
| `control-invisible` | The button `fill` differs from the background below it (the top opaque shape or the state `bg`) by less than 1.25:1. Buttons over an image or gradient are not judged | Give the variant a `fill` role that stands out. If backgrounds differ between screens, split the variant. |
| `control-label-contrast` | `ink` against `fill` of a button is under 4.5:1 (3.0:1 from 24px) | Choose an `ink` role that contrasts with `fill`. |

### Warning codes (do not block; fix them or record the reason)

| Code | Meaning | Fix |
| --- | --- | --- |
| `placeholder-bar` | A solid rect without a role, or with `ornament`, up to 64px thick with length/thickness of 6 or more, that overlaps no text or image. It looks like a placeholder | Remove it, use a meaningful form (light as an ellipse, a rounded shape, an image), or declare a real separator as `role: "divider"`. |
| `missing-role` | A layer that is not text has no `role` | Declare one of the 7 roles. If none fits, ask first whether the layer is needed. |
| `ornament-heavy` | Shapes with `ornament` or no role cover more than 25% of the frame, or there are more than 8 | Reduce the decoration. Declare structural shapes as `frame` or `surface`. |
| `no-visual-anchor` | A marketing or game entry state has no image, illustration, ellipse or gradient layer, or it is under 30% of the short side | Add an exploratory image or an illustration composition (R1). |
| `all-centered` | 3 or more texts are all centered with the same x center | Align the text column to one side, or place it asymmetrically to the visual anchor (R7). |
| `type-scale` | Fewer font sizes than the minimum of the surface kind (weak hierarchy), more than 6 (cluttered), or neighbors closer than R4 allows | Reduce to 3 to 5 steps (R4). |
| `low-density` | On marketing or game, text and visual elements cover under 12% of the frame | Enlarge the visual anchor or add content (R13). |
| `placeholder-copy` | Filler text such as lorem ipsum, keyboard mashing, test, or labels that only repeat or number | Use the real text or a draft of the same length (R14). |
| `contrast-unknown` | Text over an image or gradient; contrast cannot be decided automatically | Check the contrast in the rendered preview and record it in the review note. If unsure, put an opaque `surface` behind the text. |
| `text-overflow-estimated` | No font file, so overflow is an estimate | Run again where the font file and Pillow exist, or leave room in the box. |

`--expert` adds six [architecture warnings](#expert), and `--aesthetic` adds five [aesthetic warnings](#aesthetic) with `remediations`. They also look at shadows in `effects` (`DROP_SHADOW`, `INNER_SHADOW`).

## 4. Self-critique loop (required before the review package)

Always do this before you prepare a review package (`prepare-native-review`, `figma_draft.py prepare`). Repeat if one round is not enough.

1. **Render.** Make preview images of every draft for desktop and mobile and for all states, and open them yourself. Do not move on after reading only the code.
2. **Run the gate.** Run `python3 -B tools/design_quality.py --layout ... --expert --aesthetic --out ...` and read the report.
3. **Go through the checklist.** Check R1 to R14 one by one with the images and the report. `--expert` checks coordinates and gaps for R6. Look yourself at R8 (difference between drafts) and at every `contrast-unknown`, which the gate does not decide.
4. **Fix.** Fix all errors. Fix warnings by default. Change `source.py`, generate `native-layout.json` again, and restart from step 1.
5. **Give a reason for each warning that stays.** Fix until no warning is left, or record its code, layer and reason in the review note of that draft (the candidate's entry in `agent-review.json`). "Intended" is not a reason.
6. Only then prepare the review package.

For a draft that declares `mode`, write `agent-review.json` with the schema `figma-flow-artifact-critique-v3`. The critique check runs this gate as with `--expert --aesthetic`, so `warning_dispositions` needs a reason for every warning in that report. An existing `figma-flow-artifact-critique-v2` review is still checked with the basic rules of its time. Do not write a new review in v2.

Passing the gate means that there are no objective defects. It does not prove that the design is good, and it does not replace the user's selection.

## 5. Worked example: Shadow Theater A, "The night the curtain rises"

The source of this draft is not in the repository; the values that you need are here. It is the desktop cover state (1280×800, `bg: ink` `#151013`).

### What is wrong

The middle of the stage has three horizontal bars and one 1px line. The bars are plain `spot` `#3C2C31`.

| Layer | Size | Length/thickness | Contrast with `ink` |
| --- | --- | --- | --- |
| `upper-light` | 512×18 | 28 | 1.43:1 |
| `main-light` | 736×46 | 16 | 1.43:1 |
| `lower-light` | 448×14 | 32 | 1.43:1 |
| `light-edge` | 608×1 | 608 | `line` `#573B40`, 1.89:1 |

They are meant as stage lights, but they read as placeholders:

1. **They have the form of text lines.** Bars with a ratio of 16 to 32 stack on the same center axis as the text, where headings and body lines would be. They look like a loading skeleton or redacted text.
2. **The light is dark.** A light should be brighter than its surroundings. `spot` is only 1.43:1 against the background and darker than `accent`. There is no spread, no falloff and nothing that is lit.
3. **Nothing is related.** The idea of a shadow theater is light → object → shadow, and the cover has none of it. So there is no visual anchor (`no-visual-anchor`), and the four texts (`edition`, `headline`, `opening-copy`, `invitation`) are all centered at x 640 (`all-centered`).
4. **Many shapes have no name.** None of the 13 rects has a `role`. They cover 314,144px², 30.7% of the frame. Both the count (13 > 8) and the area (> 25%) exceed `ornament-heavy`. The curtain folds (`curtain-*-fold`, 32×800), `valance`, `proscenium-rule`, `stage-lip` and `stage-front` also match the bar rule.

The gate gives only warnings here; contrast, boxes and controls pass. But the warnings name the exact problem, so the self-critique loop must fix it. Expected warnings are `placeholder-bar`, `missing-role`, `ornament-heavy`, `no-visual-anchor` and `all-centered`. The gate report has the exact list.

### A version that is acceptable

Make the light a **shape of falling light** that lights something and throws a shadow. Move the text to a left column.

```json
{
  "width": 1280, "height": 800, "bg": "ink",
  "layers": [
    {"id": "spot-halo", "kind": "ellipse", "x": 704, "y": 64, "w": 496, "h": 496, "fill": "paper", "opacity": 0.08, "role": "illustration"},
    {"id": "spot-core", "kind": "ellipse", "x": 784, "y": 144, "w": 336, "h": 336, "fill": "paper", "opacity": 0.16, "role": "illustration"},
    {"id": "stage-pool", "kind": "ellipse", "x": 664, "y": 528, "w": 448, "h": 80, "fill": "paper", "opacity": 0.24, "stroke": "line", "stroke_width": 2, "role": "illustration"},
    {"id": "shadow-actor", "kind": "rect", "x": 848, "y": 336, "w": 80, "h": 224, "radius": 40, "fill": "velvet", "role": "illustration"},
    {"id": "curtain-left", "kind": "rect", "x": 0, "y": 0, "w": 112, "h": 800, "fill": "accent", "role": "frame"},
    {"id": "curtain-right", "kind": "rect", "x": 1168, "y": 0, "w": 112, "h": 800, "fill": "accent", "role": "frame"},
    {"id": "stage-lip", "kind": "rect", "x": 112, "y": 640, "w": 1056, "h": 8, "fill": "accent", "role": "divider"},
    {"id": "edition", "kind": "text", "value": "Shadow Theater  /  First show", "x": 176, "y": 136, "w": 432, "h": 24, "size": 16, "leading": 24, "ink": "muted", "font": "body", "align": "left"},
    {"id": "headline", "kind": "text", "value": "Shadow Theater", "x": 176, "y": 200, "w": 528, "h": 128, "size": 88, "leading": 120, "ink": "paper", "font": "display", "align": "left"},
    {"id": "opening-copy", "kind": "text", "value": "Move the light,\nand the shadow plays another part.", "x": 176, "y": 352, "w": 432, "h": 80, "size": 24, "leading": 40, "ink": "paper", "font": "body", "align": "left"}
  ],
  "control_boxes": {"a-open": [176, 688, 288, 56]}
}
```

What changed, and the check:

- **Visual anchor (R1).** Light from the upper right (`spot-halo`, `spot-core`, opacity 0.08 → 0.16) meets a pool of light on the floor (`stage-pool`), and the shadow of an actor stands on it (`shadow-actor`, a tall shape with radius 40). The picture shows what the text says. The halo of 496 is 62% of the short side of 800.
- **Bars removed (R2, R3).** The three bars and the line are gone. Every remaining shape has a role: the curtains are `frame`, the front edge is `divider`, light and shadow are `illustration`. The curtains are declared after the halo, so they cover its right side and the light seems to be inside the stage.
- **Asymmetry (R7).** The text column is left-aligned at x 176. The visual anchor is on the right, at x 704–1200.
- **Type scale (R4).** Three steps, 88 / 24 / 16, with ratios of 3.7 and 1.5.
- **Contrast (R9).** `paper` on `ink` is 15.47:1 and `muted` on `ink` 7.55:1. Light shapes with an opacity below 1 are composited too. A text box across the edge of the light has two backgrounds, so the text stays outside the light (x < 704).
- **8px grid (R6) and control (R10).** All coordinates and sizes are multiples of 8. The 288×56 control box exceeds the desktop minimum (36 high, 44 wide) and overlaps no text.
- **Color uses.** The example uses `paper`, `ink`, `muted`, `accent`, `velvet` and `line` (stroke). `spot` has no use now. Remove it from the color plan or give it a real use, or the unused-color check blocks the write to Figma.

Compose mobile (390×844) again on the same principle: light and shadow in the upper half, a left-aligned text column below, and control boxes at least 44 high. Make the change in the `source.py` of the campaign, then check the generated layout with the gate and the preview.

## Which variant a button uses

The gate reads `visual_variant` for each control ID from `annotations.json` in the candidate folder next to `native-layout.json`, and judges with the colors of that variant. Without the annotation file, it reports an error only if every declared variant has the same defect.

<a id="expert"></a>

## File architecture gate (`--expert`)

Use `--expert`, or `"expert_architecture": true` at the layout root, to also check the architecture of the file: responsive `layout_grids`, Auto Layout coverage, the 8px grid, componentization, consistent spacing tokens and overlap when text grows.

```sh
python3 -B tools/design_quality.py --layout reviews/r1/native-layout.json --expert --out reviews/r1/quality.json
```

The report then has `expert_architecture` and `expert_summary`; the basic report format does not change. `design_quality.expert_metrics` only reads them. The six warnings are:

| Code | Check | Improve |
| --- | --- | --- |
| `missing-layout-grid` | `layout_grids` is an empty list `[]`, which turns the grid off. Leaving the field out gives no warning, because the plugin adds a default column grid for the width | Remove the field, or declare 12 columns on desktop, 8 on tablet and 4 on mobile plus an 8px grid |
| `low-autolayout-coverage` | Under 50% of the non-background elements are in Auto Layout | Structure cards, lists and forms as `VERTICAL`, `HORIZONTAL` or `GRID` containers |
| `repeated-uncomponentized-pattern` | A shape of equal size and color repeats 3 or more times without a component (text excluded) | Extract a `ComponentSet` based on `component_id` or `cartesian_variants` |
| `off-8px-grid` | Under 75% of coordinates, gaps and padding align with 8px (4px for small values) | Align gaps and offsets with tokens in multiples of 8px |
| `magic-number-proliferation` | More than 8 different gap and padding values | Use one spacing scale |
| `text-reflow-overlap-risk` | A text that already wraps to two or more lines would overlap the text or button below if it grew by one line. One-line labels and boxes with one line of room are excluded | Group them in a `VERTICAL` hug Auto Layout, or leave one line of room |

<a id="aesthetic"></a>

## Aesthetic gate (`--aesthetic`)

Use `--aesthetic`, or `"aesthetic_quality": true`, to measure type hierarchy, text density, template patterns such as purple gradients and glassmorphism, whitespace balance and the dominance of the main CTA.

```sh
python3 -B tools/design_quality.py --layout reviews/r1/native-layout.json --expert --aesthetic --out reviews/r1/quality.json
```

The report then has `aesthetic_summary`, `aesthetic_quality` and structured `remediations`. The basic format and the number of architecture warnings in `expert_summary['expert_warnings']` do not change. `design_quality.aesthetic_metrics()` only reads them. The five warnings are:

| Code | Check | Improve (`remediations`) |
| --- | --- | --- |
| `weak-type-hierarchy` | Largest/smallest font size under 1.5; line height outside 1.15–2.0 for body (`<=20px`) or 0.95–1.7 for headings (`>20px`); or letter spacing outside -0.08 to 0.06 times the font size (up to 0.12 for 16px and below, 0.25 for capitals) | A display or heading contrast of at least 1.5×, and the recommended line height and letter spacing |
| `text-overcrowding` | Text covers more than 0.55 of the screen (`text_density`) | Shorten the main text, and move supporting text to cards with space |
| `ai-slop-pattern` | On every surface: mostly purple or indigo gradients, 6 or more shadows, or a cream background with terracotta or ocher accents. On marketing only: 4 or more cards of equal size, repeated equal large radii, more than one uppercase or letter-spaced label per 3 headings (from 3 labels), and 01/02/03 section numbers. A row of KPI cards on a dashboard does not count | A palette from the subject, a clear card hierarchy, restrained shadows |
| `whitespace-imbalance` | `whitespace_ratio` under the minimum of the surface kind, or above 0.88 on a marketing or game entry screen. A `surface` or `frame` that fills one axis of the frame, and a shape that covers the whole frame, count as background | Add breathing space and balance the density |
| `weak-cta-hierarchy` | Several emphasized CTAs in the same color, a background contrast `<3.0:1`, or an area `<0.85×` of the secondary button | One emphasized main CTA color per screen, at least 3.0:1 contrast, and a larger size |
