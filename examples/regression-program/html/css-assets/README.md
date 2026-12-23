# Photo and font linked from CSS

This page has the same Coffee Notes layout as [positive-assets](../positive-assets/README.md) and uses its photo, font, and script by relative path. It tests assets that the HTML does not name.

The HTML links only `entry.css`. From there, `@import url()` leads to `page.css` with the font, and a string `@import` leads to `media/photo.css` with the photo URL. The HTML has no photo reference and no font preload. The background photo has `role="img"` and an alternative text.

Start the [regression server](../../README.md#run-the-apps) and open `/html/css-assets/index.html`. On desktop and mobile, go from the essay to the sources and back. Check in the browser that the font and photo load.

When you record this page as an input, use `examples/regression-program` as the root, because the shared assets are in it. Local references are followed only inside that root. Create records again if they are older than input result v3.

The example tests whether CSS assets are found, current, and delivered. It does not test the full CSS cascade, other HTML pages, external assets, or a font upload to Figma.

The source, hashes, and license of the assets are in `sources.json` and `fonts/OFL.txt` of positive-assets.
