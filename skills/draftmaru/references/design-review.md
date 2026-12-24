# Build a UI and review the real design

Users need only the local plugin in Figma **Design mode**. Dev Mode, Computer Use, hooks and a remote MCP are not required. When Figma is requested, an exploration can wait for the user's selection only after these are verified: the actual native screens and annotations, a readable annotation board on the Design canvas with links to its targets, the palette, the tokens, and prototype links that go both ways. Do not say that native verification is complete if you only read local HTML. Tell an explicit exploratory Figma review before approval from full production before approval. Computer Use for development checks needs separate user permission and is never part of the normal path.

Apply the [direction and approval contract](direction-selection.md) first: `direct` for a concrete request, a reference or a single design; `compare` for a requested comparison or a needed choice of direction. Checks of fonts, critique and assets do not replace the evidence that the direction was accepted. Keep real renders and observations apart from text checks. If access is forbidden or the work is text only, do not run Figma, browser or image checks; leave them unverified. A permitted action or a structure check does not prove visual quality or a finished native read.

Follow this procedure by default when you make or redesign a web or front-end UI, with or without Figma. For plain reading, technical checks or backend work, do only that scope and claim no design completion. Without font samples, generated originals and review evidence, leave production `pending` or `blocked`.

## 1. Read the skills first and choose fonts first

Write these decisions in the plan of each candidate before you draw. They come from [when no pattern fits](design-ops.md#no-pattern-fits) and the [visual quality](visual-quality.md) requirements.

- Who opens the screen, and what they must learn or do there. The answer becomes the largest text.
- The real text, with the longest value and the empty value.
- The form that the content already has: an order, a time, a comparison or a position. Lay it out in that form.
- The type steps, and the one place for the accent color.
- What the visual anchor of a marketing or game entry screen shows (R1).
- How the candidate differs from the others (R8). If the project gives a design system, keep its colors and type, and differ in composition and flow.

A direction that the user selected stays as it is. If you need to observe a real browser, do the [access setup](browser-access.md) first.

Run `tools/skill_dependencies.py --check` ([bundled skills](skill-dependencies.md)), then read `vendor/skills/impeccable/SKILL.md` and `vendor/skills/design-taste-frontend/SKILL.md` of that plugin. Do not search for or install global skills. If you cannot read a verified original, block the creative step that needs it and restore a correct package. A recorded hash does not prove that you read or followed the text.

- **Impeccable.** Read the original, but do not use its steps or default fallbacks that run a hook or a GUI. Skip `…/scripts/impeccable <command>` steps, including `context` at the start, because they are [not bundled](skill-dependencies.md#sources-and-scope), and do not use `npx impeccable` instead. Read the existing documents directly, in the order of "Launcher unavailable" in the original. Read the playbook for making or redesigning, craft-floor right before you edit, and critique and critique-rubric afterward. Do real design evaluation and machine or browser checks within the permitted scope, and report their independence and limits.
- **`design-taste-frontend`** is the default creative guide for web landing pages, portfolios and their redesigns. Set the Design Read from the product, information, audience and existing visuals. For areas that it excludes, such as dashboards and dense product UI, record that and follow Impeccable's Operate guidance and the existing product rules. Do not force landing-page taste on a whole app. Its sample code uses GSAP. [GSAP is free but not open source](https://gsap.com/standard-license/), so prefer CSS scroll animation or an open library unless the user accepts its terms.
- **Icons are editable vectors.** Use the icon components of the file or kit first. Otherwise draw vectors on the same grid with the same stroke width. Do not use raster images, icon fonts or emoji. A generated image is only a reference sketch.
- **Logos and key art need real generated originals.** A hand-written or traced SVG path, a mark set in a font, or an emoji does not replace a logo.

Before you make the layout, render at least two font candidates in the real target language and choose the heading, body and control roles. Use a Korean sample for a Korean audience and real Japanese text for a Japanese one. On desktop and mobile, observe the real font loading, line breaks, stroke density and contrast between roles, and keep a decision file. If the request keeps the existing font, check the suitability and fallback of the font actually in use. A good-looking sample of digits or Latin text does not replace a Korean review.

<a id="text-by-script"></a>

### Text by script

Set the language of every web page and of every passage in another language with `lang`. Browsers use it to [choose the font](https://www.w3.org/International/questions/qa-lang-why). Then check the breaks with the longest real text, at each delivered width, in the browser and in the Figma export.

| Script | Rules |
| --- | --- |
| Korean | A line can break between words or between syllables ([Korean layout requirements](https://www.w3.org/TR/klreq/)). Choose one for the whole text. Prefer word breaks in headings and labels; on the web, use `word-break: keep-all` with `overflow-wrap: break-word` for long strings. |
| Japanese | A line must not start with a closing bracket, `、`, `。`, `ー` or a small kana, and must not end with an opening bracket ([Japanese layout requirements](https://www.w3.org/TR/jlreq/)). On the web, `line-break: strict` applies this. In a heading, also keep a word in one line. |
| Chinese | Know the region first. Simplified and Traditional Chinese need different fonts. Commas and full stops sit in the center of their square in Taiwan and Hong Kong, but not in mainland China. They and closing brackets do not start a line, and opening brackets do not end one ([Chinese layout requirements](https://www.w3.org/TR/clreq/)). |
| Arabic, Hebrew and other right-to-left text | Set `dir="rtl"` on the page, not only right alignment ([direction in HTML](https://www.w3.org/International/questions/qa-html-dir)). A web page then reverses its columns; in Figma, reverse the order of columns and steps yourself. Turn arrows that show a direction. Keep logos, photos and numbers as they are. Wrap a name, code or address in the other direction in `<bdi>` ([mixed direction](https://www.w3.org/International/articles/inline-bidi-markup/)). Do not add letter spacing to Arabic, because its letters join ([CSS Text](https://www.w3.org/TR/css-text-3/)). Leave more height than for Latin, because its strokes reach further up and down ([Arabic layout requirements](https://www.w3.org/TR/alreq/)). |

Korean, Chinese and Japanese characters share code points but not shapes. A Japanese font on a Chinese page, or the reverse, is a defect even when every character is visible. `design_craft.py theme --script ko` or `ja` gives line heights and letter spacing for Korean and Japanese. There is no preset for Chinese or right-to-left scripts, so set and check those values yourself.

<a id="concept-and-assets"></a>

## 2. Pin the game concept and all assets before generation

First set the concept ID and version of the game, the exact context file, the locked reference sheets and the list of roles. Include characters, key art, logo, section title decoration, button frames and the state stamps or decoration you need from the start. Separate roles by real action or section, such as `primary-confirm`, `destination-choice`, `rhythm-pad` and `navigation`. Reusing an asset on desktop and mobile for the same action is normal; you do not need a new asset for each width. Do not cover controls with different purposes with one generic button image.

```sh
python3 -B tools/asset_batch.py --concept /path/to/project/concept-v2.json --reference /path/to/project/reference.png --selection /path/to/project/proposals/review-001/selection.json --batch-id game-v2-b01 --game-id game --concept-id game/concept --version 2 --role hero:key_art --role lead:character --role brand:logo --role chapter-title:section_title --role primary-confirm:button_frame --out /path/to/project/production/v2
```

The output has `concept.*` with the original bytes, the reference images, `batch.json`, `shared-prompt.txt` with the full context, and `generation-requests.json` for each role. **The host agent calls the real `image_gen.imagegen` tool with the `args` of each request.** Packet files are not generated images. Generate every planned role with the same batch, context and references. Keep the original tool results and the originals at `~/.codex/generated_images/.../exec-....png` before you build the visual UI. Role calls can overlap or run as one limited batch; do not pretend that they ran at the same time. Retry only a failed role of the same batch, with the same context. If the concept, references or roles grow, pin a whole new batch version and keep the earlier drafts only as references.

For the logo of an ordinary website, `--profile website` limits the roles to what you need. Do not require game decoration there, and leave the reference option out if there is no reference. Omit the logo role only if neither the request nor the final screens have a real logo.

Link each result to the real tool run ID, the original file and hash, and the original prompt, context and references. Use rasters that equal the original or were only cropped, resized, or converted in color mode or file format. Do not redraw a logo as vector paths. An icon is not a batch role; `asset_batch.py` refuses `icon`. `crop` is `[left,top,right,bottom]` and `resize` uses `LANCZOS`. Optional Pillow repeats the operation on the original and compares exact RGBA pixels and size. A drawing, screenshot or hand-written manifest without a real generated original and tool record does not pass.

## 3. Generated decoration wraps real text

Do not bake the label into a section title or button image. Keep the decoration bitmap and the real HTML text or Figma TEXT separate. Declare the relation between a title and its content with `titleFor`. When the title wraps to more lines, the content wrapper and the sections below must move down with it.

- **HTML:** use an `inline-flex` or grid container around the real text, with width and height from its content. Apply the generated frame as a 9-slice `border-image`, or with repeating center and edges that keep the corners. Do not place text over a fixed-size `<img>`. The text wraps at the largest available width, and the real touch area of a button stays at least 44px.
- **Figma:** cut the corners, edges and center only from the same generated bitmap, and make the auto layout frame with the real TEXT hug on both axes. Keep the relation of content wrapper, title and following flow. Important controls keep their real component, state and variable links. Do not use one image that stretches well for controls of every meaning.
- **Mobile stress test:** on the real target, change a short text to long Korean text and to several lines. In the same viewport, measure that the frame really grows in width or height, the label and padding fit, the corners keep their physical size on both axes, and nothing below overlaps. Keep the real tool result and PNG, then restore the text. Mark the test capture `state: responsive-probe`; never deliver it as a finished screen.

`tools/content-skin.css` and `tools/content_skin.js` are reusable for the web. Copy them to the project and connect the real generated PNG with **measured** slice and cap values. Apply them only to real controls, for example:

```js
const confirm = createContentSkin({roleId: 'primary-confirm', label: 'Open the letter', imageUrl: 'assets/confirm-frame.png', slice: 48, cap: 16, padding: 6});
const content = document.createElement('div');
content.append(actualSectionContent);
const section = createTitledSection({id: 'program-content', roleId: 'program-heading', title: 'Today\'s program', content, imageUrl: 'assets/program-heading.png', slice: 48, cap: 16, padding: 6});
```

The numbers and paths are examples; measure your image. The title and its `titleFor` content are in one flow wrapper, so a long text pushes the content and the sections below down. Mark new observations as real static or native API results or as provided by the user, not as GUI automation, and report live behavior that you did not check as unverified. The numeric and fixture tests of this helper do not replace the real generated assets and the visual critique. Do not start a new browser driver from the shell.

`responsive_skins` is required only for the declared `section_title` and `button_frame` roles and for the real web or Figma surfaces that you deliver. A real text control without decoration can stay as it is.

## 4. Critique, fix and record final observations

Look at each screen from the seven aspects that the critique check (`tools/design_critique.py`) requires. The self-critique and the review of the finished UI below use the same aspects.

| `aspect` | Question | Rules |
| --- | --- | --- |
| `purpose` | Can the visitor do what the brief promises, and does the screen say what happens next? | Brief and graph |
| `content_hierarchy` | Is the answer to the visitor's question the largest text, and does one main action lead? | R4, `weak-cta-hierarchy` |
| `typography` | Does the chosen font load in every role, and do real lines break well? | R4, R5, R11, [text by script](#text-by-script) |
| `layout` | Are related parts closer together than unrelated ones, on the grid of the project? | R2, R3, R6, R7, R13 |
| `assets` | Does each image, logo and icon belong to this product, and is its subject still visible after the crop? | R1, [section 2](#concept-and-assets) |
| `responsive` | Is the narrow screen composed for its width, with nothing cut off or covered? | R12, `text-reflow-overlap-risk` |
| `interaction` | Are focus, error, loading and selected states drawn, readable and large enough to touch? Does motion explain a change, and is there a still version for reduced motion? | R9, R10 |

For each aspect, name the artifact, a place in it (`locator` with an `excerpt`, or a pixel region of a preview), what you saw, and why it is right or was changed. An aspect without a defect is `clean` and still needs its own observation. Change only what an observation names, then render again. Write the result in the review note of the candidate, or in `critique.findings` and `critique.checks`.

For a draft before the selection, the self-critique loop of [visual quality](visual-quality.md) comes first. Render the preview, run `python3 -B tools/design_quality.py --layout ... --expert --aesthetic` and the checklist, and fix. Prepare the review package only when no warning is left or each one has a recorded reason. Errors block and warnings do not, but do not leave a warning without a reason. The critique below is for the finished UI after the selection and does not replace this loop.

Look at the finished UI on real desktop and mobile. Critique the typography, composition, focal crop, treatment of sections and controls, and click areas. Fix each defect, and keep the changed values or nodes and captures before and after. Do not invent a defect or an unneeded change to make a good result pass. A clean review also needs a real locator, an observed value and a final capture for each criterion; a bare `pass` or "no problem" is not enough.

Register the current implementation, native readback and asset manifest in `artifacts`, and link the final captures to that list of current hashes. Link each generated role to its visible target, locator, bounds and image hash in the real final state. A hidden, preloaded or unused declaration is not evidence of use. Capture an asset for a certain state in the state where it is visible. `label_text` of a title or button decoration must be real text. If a frame is reused for different purposes, state those purposes and the reason from the final review.

## 5. Pin the observations in a receipt and check at the normal entry

Use the preparation tool, so that you do not write hashes by hand. Put the real observations and screenshot paths in the font, critique and skin JSON. The tool computes the skill locations, file hashes, image sizes and links to current output, and leaves fields that nobody observed as `PENDING`.

```sh
python3 -B tools/prepare_design_review.py --project /path/to/project --out /path/to/project/evidence/review-001 --target-kind game-campaign --game-id game --artifact app/index.html --artifact app/site.css --artifact evidence/native-readback.json --applications /path/to/project/evidence/skill-applications.json --font /path/to/project/evidence/font-observations.json --critique /path/to/project/evidence/creative-critique.json --assets /path/to/project/production/v2/asset-receipts.json --skin /path/to/project/evidence/skin-observations.json
```

Merge the output `bindings-design-review.json` into the project bindings. Do not overwrite hashes of original observations, the original batch or tool evidence with new values. If bindings in a handoff subfolder refer to the original project, state `design_review.project_root`. Only the receipt path is relative to the bindings; the artifacts in it are relative to that project root. If the original working directory of a frozen batch differs, describe it with `asset_batch.path_base`; if relative paths returned by the tool have another base, use `generation.path_base`. Keep the original file bytes and batch hash.

```json
{"design_review":{"operation":"create","target_kind":"game-campaign","game_id":"game","receipt":"evidence/review-001/design-review.json"}}
```

```sh
python3 -B tools/design_review.py --project /path/to/project --bindings /path/to/project/bindings.json --out /path/to/work/creative-check-001
python3 -B tools/check_project.py --init --intent create --brief /path/to/project/brief.md --graph /path/to/project/graph.json --bindings /path/to/project/bindings.json --out /path/to/work/check-001
```

Link the real selection receipt in `bindings.design_directions.selection`. The selection check also runs before the default `--init` creates output. In front-end and native work, `auto` of `check_project.py` blocks when the **whole review declaration is missing**. The app generator `promote_idea.py` pins the production intent before generation and runs the same gate with the default `create`; a generator cannot skip it by writing `technical` in the bindings. For real technical work the caller passes `--intent technical`, and for only reading or checking a past result `--intent inspect`. Both give `design_completion: not-claimed`. Do not use them to complete a new design or redesign.

The project output is `design-review.json`, and `design_review_status`, `design_completion` and `design_review_receipt` in `summary.json`. Success means that **the structure of the given evidence, the current bytes, and the links to generated originals and conversions were checked**. Hashes do not prove that a skill was followed, that a server confirms a tool run, that the design looks good, or that a screenshot is genuine. Report the scope and limits of the real generation session, browser and Figma observations separately. The required native Figma handoff gate must pass too.

`tools/design_review.py` checks the exact fields and gives the reasons for refusal. Do not deliver a fixture or a prepared template without real observations as product evidence.
