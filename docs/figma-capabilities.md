# Figma Design capabilities

This list groups what a designer does in Figma Design into 11 areas and says how far Codex and Figma Flow can go in each. To learn the commands, read [Draw and edit on the canvas](guide.md#design-operations).

- **Works**: `tools/design_ops.py` can read it, write it, and check it again.
- **Limits**: it works, with a condition or a gap.
- **Figma editor only**: the Plugin API does not offer it, so you do it in Figma. The code in parentheses is the ID in the catalog.

The [generated full list](figma-capabilities.generated.md) has every command, property, and Plugin API member. To see the format and an example of one entry, run `python3 -B tools/design_ops.py catalog NAME`.

This list comes from the pinned Plugin API declarations and the code. The tests use a mock Figma, so not every entry has run in a real Figma file. Your plan, seat, or edit permission can still refuse an action.

<!-- Each row follows groups and uiOnly in library/design-ops/catalog.json. tests/test_design_ops_docs.py finds a missing entry. -->

| Area | Works | Limits | Figma editor only |
| --- | --- | --- | --- |
| Layers and structure (`structure`) | Create frames, sections, shapes, lines, and text. Change properties, move, reorder, duplicate, delete, group, lock the aspect ratio, and scale. Create and reorder pages. | A line always has height 0. A section has no minimum or maximum size. | Sticky notes, code layers, and specs (`design-stickies`). Compare, rulers, snapping, and nudge settings (`panels`). |
| Auto layout and grid (`layout`) | Horizontal, vertical, wrapping, and 2D grid layouts. Padding, gaps, alignment, fill, hug, fixed, minimum and maximum sizes, and layout guides. | Grid row and column sizes cannot use a variable. A slot cannot be a grid. | Switch the auto layout version (`layout-version`). |
| Fill, stroke, effects and shape (`appearance`) | Solid, gradient, image, pattern, and shader fills. Stroke types and dashes. Shadow, blur, noise, texture, and glass effects. Masks and corners. | A video fill (MP4, MOV, WebM) needs a file on a paid plan and at most 3 MB per video. The own values of noise, texture, and glass effects cannot use a variable. The Splay value of glass is not available. 3D transform is in beta and needs Plugin API 1.143.0 or later. | File color profile and eyedropper (`colour-profile`). Generate, expand, or vectorize images and remove backgrounds (`image-ai`). |
| Typography (`type`) | Font, size, line height, and letter spacing. Style part of a text. Insert and replace text. Lists, links, truncation, wrapping, and text on a path. | To write text, the font must be available in Figma. If it is not, the batch stops with `font-unavailable`. OpenType features are read-only. The axes of a variable font cannot be read. | OpenType features (`opentype`). Right-to-left text (`rtl`). Font upload (`font-upload`). |
| Vector and boolean (`vector`) | Vector networks and paths, SVG import, union, subtract, intersect, exclude, flatten, outline strokes, and repeated placement. | Brush strokes and freehand drawing need computed coordinates. | Shape builder, cut, eraser, lasso, offset, simplify, and custom brushes (`draw-tools`). |
| Components, variants and slots (`components`) | Components and variant sets. Text, boolean, and instance swap properties. Set, swap, and detach instances. Slots, descriptions, and documentation links. | Resetting overrides applies to the whole instance. A library component needs its published key. The places that use a component and its publish status cannot be read. | Publish, enable, and update libraries, and swap a library in bulk (`library-publish`). |
| Styles (`styles`) | Create, change, delete, and reorder color, text, effect, grid, and animation styles. | You can apply a library style but not change it. The places that use a style and its publish status cannot be read. | None |
| Variables, modes and tokens (`variables`) | Create and change collections, modes, and variables. Aliases, scopes, code names, layer bindings, and a mode per frame. | The file's plan sets the number of modes. You can bind a library variable but not change its name or scope. For an enabled team library, find variables with `look --list library-variables` and use them as `key:`. A person enables the library in Figma. | Order of modes and collections, and the default mode (`mode-order`). Order and grouping of variables (`variable-reorder`). |
| Prototype (`prototype`) | Click, hover, delay, and other triggers. Navigate, overlay, back, set variable, and conditions. Smart animate, starting points, scrolling, and fixed layers. | An overlay takes only a relative `offset`. Check playback with Present in Figma. | Overlay position, background, and outside click (`overlay-settings`). Sticky scroll (`sticky-scroll`). Device, playback, and screen reader mode (`prototype-device`). Easing variables and video autoplay (`interaction-variables`). |
| Motion (`motion`) | Keyframes per field, apply and remove animation styles, and timeline length. | Figma's Motion API is in beta. MP4, GIF, and WebM export needs an animated frame directly on a page ([`ExportSettings`](https://developers.figma.com/docs/plugins/api/ExportSettings)). One response holds at most 8 MB, so export a larger video in Figma. Check playback in Figma. | Repeat mode, audio, curved paths, anchor point, and Lottie (`motion-extras`). |
| Handoff and file (`handoff`) | Annotations and categories, dev status, dev links, export settings, shared data, thumbnail, named versions, selection, and zoom. | The CSS that Figma generates cannot be read. | Measurements (`measurements`). Comments (`comments`). Branches (`branches`). Sharing and permissions (`sharing`). Restore a version (`version-restore`). |

## Update the list

After you change an operation or a property, regenerate the full list and update the table above. `observe` runs the tests and records the calls that the mock Figma receives. It fails when an operation, field, or property was never used in a batch that finished.

```sh
python3 -B tools/design_ops_coverage.py check
python3 -B tools/design_ops_coverage.py observe
python3 -B tools/design_ops_coverage.py markdown > docs/figma-capabilities.generated.md
```
