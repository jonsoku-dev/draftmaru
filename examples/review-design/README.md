# Flashcard design example

`design.json` holds editable tokens, component variants, and two screens. It refers to the screens, requirements, and actions in `product-graph.json`, a draft based on `cards.md`. The layout and sample text are design proposals.

## Create the previews

```sh
python3 -B tools/design_system.py --input examples/review-design/design.json --out /tmp/review-design-new
```

Use a new output folder each time. The command does not overwrite one. `preview/` holds the output for this example.

| File | Contents |
| --- | --- |
| `tokens.css`, `components.css` | Tokens and reusable component styles. Aliases stay as `var()`. |
| `resolved.json` | Final values with the path and alias of each token |
| `wireframe.html`, `styled.html` | Both screens on one page. These are pictures of the design, not a working app. |
| One SVG per screen | A simplified picture you can import into Figma. It has no variables or interaction. The size is 360×640, and the command fails when the content does not fit. |

`design.json` accepts these values:

- Colors with 6 or 8 hex digits, or DTCG 2025 sRGB color objects. Channels are rounded to 8 bits, so a value can change by up to 1/510. Other color spaces are not supported.
- Dimensions in px or rem, as a string or a `{value, unit}` object
- Finite numbers and single font names
- An alias that replaces the whole value with a token of the same type
- `$description`, and `$type` inherited from a group

Composite tokens are not supported. A component style can use only the allowed properties and token references.

## Create a full bundle without the Figma MCP

```sh
python3 -B tools/design_bundle.py --design examples/review-design/design.json --graph examples/review-design/product-graph.json --draft-only --out /tmp/review-design-bundle-001
```

Open `index.html` in the output to see where each token is used. The SVG files need no plugin ID.

With `--draft-only` there is no installable `figma-plugin/` folder. To import with variables, a person must first choose a direction. Then replace `--draft-only` with `--selection SELECTION.json` and `--plugin-id`, the ID that Figma Desktop issued. If the design needs generated assets, add `--batch` and `--asset-receipts`. See [Review and choose a direction](../../skills/draftmaru/references/direction-selection.md).
