# Turn a running web page into editable Figma layers

You open a page in a browser, measure it with the [capture function](../tools/web_design_capture.js), and apply the result to a Figma Design page. The capture changes neither the web app nor the Figma file.

The capture function runs inside the page. It does not send files or fetch URLs, and it does not read input values, cookies, storage, or hidden elements. It does export the visible text, so check first what the page shows.

For one page, [one command does all of this](guide.md#import-page). Use the steps below for several screens in one graph, for a page behind a sign-in, or for a state that needs clicks first.

## Capture the page

This example uses Playwright. `page` already shows the page you want.

```js
const { captureWebDesign } = require('./tools/web_design_capture.js');
const capture = await page.evaluate(captureWebDesign, {
  screenId: 'WEB-account',
  extent: 'document',
});
await require('node:fs/promises').writeFile('capture.json', JSON.stringify(capture), { flag: 'wx' });
```

- `screenId` identifies the screen when you capture it again. Use a different ID for each breakpoint and each sign-in state.
- `extent: 'document'` is the default and measures the whole page. `extent: 'viewport'` measures only the first screen. For tab captures, use `web_tabs_capture.mjs --extent viewport`.

Before you capture, scroll through the page and return to the top. Wait until fonts, lazy images, and entry animations have settled. A virtual list contains only the rows that are on screen, so open and capture each state you need. When the page itself hardly scrolls and a large area inside it does, the capture opens that area to its end. The same goes for a page that an open box has locked. What lies below the area moves down with it, and what stands beside it keeps its place. When several areas scroll, the one that hides the most opens. Content that is still loading, clipped, or inside another scroll area is recorded as a limit. `unshown` in the capture lists the hidden part of other scrolling areas, and text that the page keeps invisible.

One screen can have at most 5,000 layers. A larger page arrives down to the line where the layers run out, and `coverage` says so.

## Create the Figma frames

1. If the page has images, save the originals next to the graph you will create. Write an asset list whose items have `origin` and `requestTarget` from the capture, plus `path`, `mimeType`, and `sha256`. If there are no images, omit `--assets`. Figma takes PNG and JPEG. Pillow, from `requirements-optional.txt`, draws WebP, AVIF and GIF pictures anew, and also a picture with a side above 4,096 px, a photo that its file turns, and a picture with another color profile than sRGB. An animated picture arrives as its first frame. One import holds at most 8 MB of pictures. Larger pages get smaller copies, and the capture lists that. A picture that is still too large leaves a gap.
2. Create the graph, the plan, and the task. Every `--out` file must be new.

   ```sh
   python3 -B tools/web_design_source.py --capture capture.json --assets images.json \
     --id account-app --title "Account app" --out account-graph.json
   python3 -B tools/native_edit.py web-design --graph account-graph.json \
     --file-key FILE_KEY --page-id PAGE_ID --preview-width 460 --out account-plan.json
   python3 -B tools/figma_workspace.py prepare --workspace WORKSPACE --kind native-edit \
     --key account-signup --title "Account signup" --project "Account app" -- --plan account-plan.json
   ```

3. Open the target page in the registered Draftmaru and apply the task.
4. In the readback, check `web_design.screens` for the created frames, component links, replaced fonts, text width differences, and preview.
5. Check `coverage` for the requested extent, the applied height, the reasons for missing parts, and the position of the last captured text.

If you apply the same graph again, the frames are reused. Edits that a designer made to those frames stay and are reported as conflicts. A new capture creates a new graph hash.

## What becomes a layer

| On the page | In Figma |
| --- | --- |
| Text | Editable text per line, with the measured font, size, line height, weight, color, italics, underline or strikethrough, and supported `text-transform`. Placeholders use their `::placeholder` style. |
| Underline and strikethrough | In the color of the text. Another color, thickness, distance or style is listed. |
| `box-shadow: inset` that covers its whole box | A color over the background, as in the striped rows of Bootstrap |
| Letter spacing | Numeric values are kept. `normal` is omitted. |
| CSS variables | Variables of the file, bound to the layers that show their value. A translucent color stays a plain color if Figma does not keep its opacity with the variable. |
| Borders | Applied to the sides that have them. Sides with different solid colors become separate layers. |
| Corners | One radius, or one for each corner. The color and the line of an oval, or of a box with two different radii at a corner, become a vector shape. An oval also cuts its picture and its content. Any other such corner cuts them with a round corner of its smaller radius, and that is listed. |
| SVG icons: inline, sprite, file, `data:` URL, CSS background or CSS mask | Editable vectors at the measured size and place, with line ends, gradients and clip paths. Words in a chart become text layers over the shapes. A PNG pattern inside a supported inline SVG stays an image layer. |
| Icon fonts, also with a name of their own | Images at four times the size, because Figma does not have the font. A word that its font draws as one picture counts as an icon. A variable font keeps settings such as fill when the style sheet of the page gives the font file. Otherwise the icon arrives as an outline and is listed: take its pixels from your screenshot with `--canvas-id`. |
| `::before` and `::after` | Shapes, text and icons at their computed place, with counters and quotation marks. This includes the tick or knob that a style sheet draws on a checkbox, radio button or switch. A turned SVG icon stays turned. |
| List bullets, numbers, and the triangle of `<details>` | Shapes and text at the place where Chromium draws them. Picture bullets, right-to-left lists, numbers inside the text, and unusual counters are listed as left out. |
| Linear and radial gradients | Editable fills. More gradients behind one box become frames below its content. Conic and repeating gradients are listed as left out. |
| Gradient behind letters (`background-clip: text`) | A linear gradient on the text, with the colors that the page shows behind these words. Radial and conic gradients become one color and are listed. |
| Background picture that repeats | A tiled fill for PNG, JPEG and WebP. An SVG with up to 50 copies becomes one vector with all of them. A larger pattern is drawn once and listed. |
| Background of the whole page | A frame `page-background` behind everything. A background that stays in place while the page scrolls is drawn once inside its box and listed. |
| Order of the layers (`z-index`) | The order in which the browser paints. A layer in front of something that covers the rest of its row leaves the frame of that row. |
| `object-fit` and `object-position` | The picture at the size and place that the page shows, cut by its frame. An SVG file stays centered, and that is listed. |
| `mix-blend-mode`, and `backdrop-filter: blur()` on a see-through fill | The blend mode and the background blur of the layer |
| `clip-path: inset()` and `clip: rect()` | A frame that clips. A polygon on a plain box becomes a vector. |
| Text cut with an ellipsis | The words that show, with "…" at the end |
| Font | The font that the browser really drew, which is not always the first name in the CSS list. The system font becomes SF Pro or Segoe UI when Figma can draw it. |
| Font that Figma does not have, or lists but cannot draw | Inter in the nearest weight. Its letter spacing is set once for each font and size, so that lines keep the width that the browser measured. |
| Button or input without a style of its own | The thin round border that Chrome draws. The label of an `<input type="submit">` comes from its `value` attribute. |
| Same-origin images | Image layers from your local files. A turned picture stays turned. |

Other CSS masks, filters, and shadows, other background effects, video, canvas, complex SVG, and external images are listed separately. Embedded pages and controls that the browser draws itself, such as sliders, are listed too. Each gap gets a [mark in Figma](#not-imported). An effect that cannot be applied has a reason. For example, the soft shadow of a box without a fill is left out, because Figma would draw it around the icons and text inside the box. Observed API support for effects and video is in the [responsive web API observations](../specs/responsive-web/api-observations.json).

<a id="not-imported"></a>

## Marks for what could not be imported

[`import_page.py`](guide.md#import-page) puts a picture from the browser into most of these places, because it still has the page open. The steps below are for your own capture and for what is left.

Some content has no form that Figma can edit: an embedded page or file, an audio player, a canvas that the browser does not let the page read, a complex SVG, a picture without its file, or a control that the browser draws. The import puts a pink, dashed box in its place, with the same size.

- All boxes are uses of one shared component, so you can restyle or hide them together. The first one on the page is the main component.
- The layer name gives the reason and the ID, for example `Not imported: embedded page (iframe) · el-128`. A box that is too small for words shows only its outline.
- When the box itself came over and only something in it is missing, such as the text of a drop-down list, the layer keeps its look. Its name ends with `not imported: …`.
- Something smaller than 4 px, such as a tracking pixel, gets no box. Gradients, filters and other effects without a place of their own are only listed in `limitations`.

Codex and Claude Code read the list from the open file, also in a later conversation:

```sh
python3 -B tools/design_ops.py look --list not-imported \
  --workspace WORKSPACE --file-key FILE_KEY --page-id PAGE_ID
```

Each line has the layer ID, the ID in the capture, the size, the screen and the reason. The import result has the same list in `unsupported`, with `node_id`. The agent tells you what is missing, and one of these steps fills it:

| Reason | What to do |
| --- | --- |
| `embedded page (iframe)`, `embedded file, such as a PDF`, `audio player`, `canvas pixels unavailable`, `SVG has no vector form`, `form control drawn by the browser` | Take a screenshot and [cut out the place](#canvas-pixels) with the ID as `--canvas-id`. Then import again. |
| `unbound local image`, `unbound external media`, `unavailable media` | Give the file in the [asset map](html-asset-map.md). Then import again. |
| `unsupported SVG media`, `SVG refused`, `unsupported media type or signature` | [Cut out the place](#canvas-pixels) from a screenshot, or save the picture as PNG and give that file. |
| `text of a form control is not read` | Type the text on the layer. The capture does not read what a person entered or chose. |

If you draw the missing part yourself, delete the box. When you delete the main component, the other boxes stay.

## Shared buttons across screens

Import the screens that share buttons in one graph. Buttons with the same `componentKey` use one main component when their style, letter spacing, background, border, height, and layout match. Each instance keeps its own width and text. A different height, shadow, gradient, font, or letter spacing gets its own main component. The main component is placed where it is first used. With `--component-library-section`, all of them lie in the section `Web Components` above the screens.

If you later import more screens with the same graph, unchanged main components are reused. Existing designs are not moved or linked to another main component. If an import fails, the rollback keeps every main component that a modified instance still uses.

When a capture has a letter spacing value, the import reads it back from Figma in `PIXELS`. The import fails if the value differs or cannot be read.

## Text position check

A font can take more space in Figma than in the browser. The import centers each line on its original box and then removes new overlaps with neighboring text in the same parent:

1. It moves text within 4 px of its aligned position and inside the parent.
2. If 4 px is not enough, it moves the text further, still inside the parent.
3. If there is no room, it makes the overlap as small as possible.

It never deletes text or reduces the font size. In the import result, `last_text.status` is `verified`, `partially-visible` (the text crosses the edge), `outside-viewport` or `missing`. A `reason` appears only when the page shows more of the text than Figma. `layout_drifts` lists text whose width differs by more than 1 px, or that has a `reason` or `reflowed`. `layout_adjustments` lists text that moved by more than 0.01 px with a smaller width difference. [Check generated text placement](guide.md#generation-text-layout) explains each `reason` and `inspect-flow --require-text-geometry`.

## Color filters on SVG images

When an external `<img>` is an SVG and its CSS filter contains `brightness(0)`, the graph tool computes the final color of the filter chain. It writes that color to `fill`, `stroke`, and `stop-color`, and keeps alpha and group opacity. The CSS `opacity` of the `<img>` is applied to the vector root. The graph keeps hash-pinned paths to both the changed and the original SVG.

The original vector stays, with a recorded limit, when the filter uses `opacity()`, has no `brightness(0)`, or the SVG uses `currentColor` or paint-server references. A raster image keeps its original pixels, and its filter is recorded as a limit.

## Canvas pixels

The capture records the size, CSS box, device pixel ratio, and PNG of each `<canvas>`. The graph tool adds the PNG as an image layer with `sourceRole: "canvas"`. Those pixels do not include CSS masks, filters, opacity, or elements that cover the canvas.

The same command fills the place of an SVG that has no vector form, of an embedded page or file, of an audio player, and of a control that the browser draws. The capture lists it in `coverage.omissions` with its ID. It also replaces an icon font image: its ID is in `canvases`, with the capture mode `icon-font-glyph`. It can replace a picture in `images` whose file the import cannot use, such as an SVG badge with text, but not a turned one.

If the browser refuses to read the canvas, for example because it contains cross-origin images, take a screenshot with the same route, viewport, and scroll position. This command cuts out the canvas area and writes a new capture:

```sh
python3 -B tools/web_design_canvas_crop.py \
  --capture capture.json --screenshot page.png --canvas-id el-128 \
  --screenshot-extent viewport --out capture-with-canvas.png.json
python3 -B tools/web_design_source.py --capture capture-with-canvas.png.json \
  --id account-app --title "Account app" --out account-graph.json
```

Set `--screenshot-extent` to `viewport` or `document` to match the screenshot. Anything that covers the canvas in the screenshot is part of the cut-out, so check that area first. The graph records the source of the pixels as `canvas.toDataURL`, `user-supplied-screenshot-crop` or, from `import_page.py`, `browser-screenshot`, with the hash of the PNG.

## Preview images

`--preview-width` accepts 360–480 pixels and keeps the aspect ratio. An image can come out smaller because Figma limits it to 5,000,000 pixels. All previews of one task together can have at most 8 MB, and they must finish within 45 seconds.

A preview is a picture for review. It does not show that text is editable or that every CSS effect and font looks the same as in the browser. For a new frame with images or a video poster, the first export is discarded and the second one is used. The [preview test](../tests/test_web_design_preview.cjs) covers this rule.

## Several routes and responsive screens

Capture each address in each size with its own `screenId`, then join the captures with `--responsive`:

```sh
python3 -B tools/web_design_source.py --responsive \
  --capture blog-mobile.json --capture blog-desktop.json --assets media-index.json \
  --id publication --title "Publication" --out publication.json
python3 -B tools/native_edit.py web-design --graph publication.json \
  --screen WEB-blog-mobile --screen WEB-blog-desktop --readback-scope screens \
  --file-key FILE_KEY --page-id PAGE_ID --preview-width 420 --out blog-plan.json
```

- `--responsive` links each route to its captured viewports. The same path and viewport cannot appear twice. The query does not count, so `/item?id=1` and `/item?id=2` are the same path: put such pages in a graph without `--responsive`.
- A graph holds at most 256 screens. One task can apply at most 16.
- `--readback-scope screens` reads only the selected screens and their layers. Use it when the page also contains other work.

The viewport can be wider than the page content because of the scrollbar. The capture records both widths.
