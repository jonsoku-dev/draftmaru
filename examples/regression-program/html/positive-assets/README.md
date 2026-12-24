# Page with a real photo and font

This test page links a real coffee photo and the variable font Hahmlet. Compare it with `atlas/linked`, where the assets are missing on purpose.

Start the [regression server](../../README.md#run-the-apps) and open `/html/positive-assets/index.html#read`. Use the links to go to the sources screen and back to the essay. `#credits` opens the sources screen directly. There is no payment, sign-in, or upload.

- `@font-face` and the font preload use the same WOFF2 file.
- The photo, CSS, JavaScript, and font have a version query, so the page tests both loading and the tracking of local references.
- To bring the design into Figma, use the layout you see in the browser with the same photo and font. This example does not import arbitrary HTML or CSS, and it does not upload the font file to Figma.

The page alone does not show that a browser or Figma run succeeded. Keep those results with each run.

## Sources

- The photo is [Coffee cup seen from above](https://commons.wikimedia.org/wiki/File:Coffee_cup_seen_from_above.jpg) by Justin Leibow, CC0. Wikimedia Commons took it from a re-upload on Flickr by Pixel.la. It was reduced to a 1,600×900 JPEG, within Figma's limit of 4,096 px.
- The font is [Hahmlet from Google Fonts](https://github.com/google/fonts/tree/main/ofl/hahmlet), encoded as WOFF2 under the [OFL license](fonts/OFL.txt).

`sources.json` records the URLs, original hashes and sizes, and how the photo was reduced.
