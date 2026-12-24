# Compare two directions for a community workshop

This demo compares a welcome bulletin with a session agenda. Each direction has an overview, details, and a return action in desktop and mobile layouts. It is a test example, not a finished design.

## Create a review

You need Python, Pillow, and Node.js. Run these commands from the plugin root.

1. Copy the example to a new folder and check it:

   ```sh
   python3 -B examples/native-direction-review/demo.py --out ./workshop-review
   ```

   The command stops at `NATIVE_REVIEW_PENDING`. Nothing is selected, approved, or registered in Figma.

2. Prepare a review plugin with the ID of a development plugin you already have:

   ```sh
   python3 -B tools/design_actions.py prepare-native-review \
     --manifest workshop-review/review/directions.json \
     --out workshop-review/reviewer \
     --plugin-id YOUR_EXISTING_LOCAL_PLUGIN_ID
   ```

3. Open your own Design file and run that plugin from the returned `plugin/manifest.json`. Click **Create review drafts**, then **Save result JSON**. Read the notes and their links in Design mode. You do not need a paid Dev Mode, hooks, Computer Use, or the remote Figma API.

4. Check the saved result before you ask a person to choose:

   ```sh
   python3 -B tools/design_actions.py verify-native-review \
     --manifest workshop-review/review/directions.json \
     --readback PATH_TO_YOUR_SAVED_READBACK.json
   ```

A person must still choose a direction before production. The example contains no such choice.

## What the example contains

Both directions follow the [visual quality rules](../../skills/draftmaru/references/visual-quality.md). They differ in composition, type scale, and color. The bulletin has a sun made of `ellipse` layers. The agenda has a clock and a dotted timeline.

`python3 -B tools/design_quality.py --layout examples/native-direction-review/native-layout.json` reports 0 errors and two `no-visual-anchor` warnings. The agenda clock covers 24% of the short side on desktop and 29% on mobile, below the 30% limit.

- `native-layout.json` declares fonts, colors, layers, and preview hashes. `candidate-spec.json` pins the source files. Edit them in your copy, not here.
- `previews/*.png` are Pillow drawings. The Pillow previews show the same radius, stroke, ellipse, and opacity values, but they are not Figma rendering, browser captures, or finished artwork.
- The graph also pins these bindings on desktop and mobile. The button's vertical padding stays 14, and headings and notes are not part of the bindings.

| Token | Value | Used on |
| --- | --- | --- |
| `type/body → size/body` | FLOAT 16 | Body text and component labels |
| `type/family/body → font/family/body` | STRING Inter | The same text |
| `space/content → space/base` | FLOAT 24 | Left and right padding of controls |
| `radius/control → radius/base` | FLOAT 6 | Main components and instances |

## Rebuild and test the example

```sh
python3 -B examples/native-direction-review/demo.py --regenerate-fixture
python3 -B -m unittest discover -s examples/native-direction-review -p test_demo.py
```

The generator stops when a binding target is missing or its value differs. These tests check files only. They say nothing about Figma, a browser, or a person's choice.
