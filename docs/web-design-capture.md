# Turn a running web page into editable Figma layers

You open a page in a browser, measure it with the [capture function](../tools/web_design_capture.js), and apply the result to a Figma Design page. The capture changes neither the web app nor the Figma file.

The capture function runs inside the page. It does not send files or fetch URLs, and it does not read input values, cookies, storage, or hidden elements. It does export the visible text, so check first what the page shows.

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

Before you capture, scroll through the page and return to the top. Wait until fonts, lazy images, and entry animations have settled. A virtual list contains only the rows that are on screen, so open and capture each state you need. Content that is still loading, clipped, or inside an inner scroll area is recorded as a limit.

One screen can have at most 1,500 layers. Split a larger page into several captures.

## Create the Figma frames

1. If the page has images, save the PNG, JPEG, or WebP originals next to the graph you will create. Write an asset list whose items have `origin` and `requestTarget` from the capture, plus `path`, `mimeType`, and `sha256`. If there are no images, omit `--assets`.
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
| Text | Editable text per line, with the measured font, size, line height, weight, color, and supported `text-transform`. Placeholders use their `::placeholder` style. |
| Letter spacing | Numeric values are kept. `normal` is omitted. |
| Borders | Applied to the sides that have them. Sides with different solid colors become separate layers. |
| SVG icons: inline, sprite, file, `data:` URL, CSS background or CSS mask | Editable vectors at the measured size and place, with line ends, gradients and clip paths. A PNG pattern inside a supported inline SVG stays an image layer. |
| Icon fonts | Images at four times the size, because Figma does not have the font. |
| `::before` and `::after` | Shapes, text and icons at their computed place. |
| Radial gradient with percentage centers and color stops | An editable fill |
| Same-origin images | Image layers from your local files |

Other CSS masks, filters, and shadows, other background effects, video, canvas, complex SVG, and external images are listed separately. An effect that cannot be applied has a reason. Observed API support for effects and video is in the [responsive web API observations](../specs/responsive-web/api-observations.json).

## Shared buttons across screens

Import the screens that share buttons in one graph. Buttons with the same `componentKey` use one main component when their style, letter spacing, background, border, height, and layout match. Each instance keeps its own width and text. A different height, shadow, gradient, font, or letter spacing gets its own main component. The main component is placed where it is first used.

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

The same command fills the place of an SVG that has no vector form. The capture lists it in `coverage.omissions` with its ID.

If the browser refuses to read the canvas, for example because it contains cross-origin images, take a screenshot with the same route, viewport, and scroll position. This command cuts out the canvas area and writes a new capture:

```sh
python3 -B tools/web_design_canvas_crop.py \
  --capture capture.json --screenshot page.png --canvas-id el-128 \
  --screenshot-extent viewport --out capture-with-canvas.png.json
python3 -B tools/web_design_source.py --capture capture-with-canvas.png.json \
  --id account-app --title "Account app" --out account-graph.json
```

Set `--screenshot-extent` to `viewport` or `document` to match the screenshot. Anything that covers the canvas in the screenshot is part of the cut-out, so check that area first. The graph records the source of the pixels as `canvas.toDataURL` or `user-supplied-screenshot-crop`, with the hash of the PNG.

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

- `--responsive` links each route to its captured viewports. The same address and viewport cannot appear twice.
- A graph holds at most 256 screens. One task can apply at most 16.
- `--readback-scope screens` reads only the selected screens and their layers. Use it when the page also contains other work.

The viewport can be wider than the page content because of the scrollbar. The capture records both widths.
