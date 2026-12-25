# HTML asset map format

Saved HTML often points to images by a root-absolute path such as `/_next/image?...`, which the normal local path check rejects. An asset map binds each of those requests to a local file, so `input_effect.project()` can use it. The map is optional.

You need these files in the project before you start:

- the exact saved HTML body
- a page response metadata file
- one or more asset response capture files
- the local source files
- the map

The projector reads local files only. It never performs HTTP requests, does not run JavaScript, and does not find references that a script creates. It follows `img` and `source` `srcset` candidates, `imagesrcset` of a `link`, `video` and `audio` files, `video` posters, SVG `image` `href` and `xlink:href` values, linked stylesheets, and CSS `@import` and `url()`.

## Add the map to a project spec

Set `inputs.html-asset-map` next to `inputs.html`:

```python
spec = {
    'schema': 'draftmaru-input-effect-v1',
    'brief': 'brief.md',
    'facts': 'facts.json',
    'authority': 'authority.json',
    'inputs': {
        'html': 'captures/index.html',
        'html-asset-map': 'captures/html-asset-map.json',
    },
}
record = input_effect.project(project_root, spec)
input_effect.write_record(project_root, record, 'evidence/input-record.json')
```

The map needs an HTML input. A root-absolute path without a map entry stays `rejected`. A remote URL stays `external-unverified` and cannot be in a map.

## Write the map

```json
{
  "schema": "draftmaru-html-asset-map-v1",
  "page_capture": {
    "metadata_path": "captures/http-response.json",
    "metadata_sha256": "<sha256 of the metadata file>"
  },
  "local_root": "app",
  "assets": [
    {
      "id": "hero-image-1x",
      "capture_path": "captures/asset-responses.json",
      "capture_sha256": "<sha256 of the capture file>",
      "reference": "/_next/image?url=%2Fimages%2Fhero.png&w=640&q=75",
      "request_target": "/_next/image?url=%2Fimages%2Fhero.png&w=640&q=75",
      "local_app_path": "public/images/hero.png",
      "mapping": "transformed",
      "reason": "The same-origin image optimizer changed the response bytes; this points to the pinned local original."
    }
  ]
}
```

| Field | Rule |
| --- | --- |
| Page metadata file | Records `url_final`, `http_status: 200`, and `body_sha256`. The hash must match the saved HTML. |
| Asset capture file | Has an `origin` equal to the page origin, `external_assets_requested: 0`, and an `assets` array. |
| Row in `assets` of the capture file | Has the exact `reference`, `http_status: 200`, the byte count and SHA-256 of the response, `local_app_path`, `local_sha256`, and `bytes_match_local`. |
| `request_target` | The exact path and query sent to the server, without scheme, host, or fragment. The order and values of the query must match `reference`. |
| `base_target` | For a relative URL in CSS, the path and query of the stylesheet request. For a relative URL in a page with `<base href>`, the path of that base. |
| `local_root` | A directory in the project. |
| `local_app_path` | A file inside `local_root`. Its hash must match the capture row. Symbolic links, `..`, and missing files are rejected. |
| `mapping` | `byte-identical` when the response and the local file have the same bytes. `transformed` when a same-origin service changed them. |
| `reason` | Required for `transformed`. |

The projector rejects a map with an unused or duplicate target, capture data that does not match, or a cross-origin reference. It also rejects a `/_next/image` entry whose `url` parameter points to another origin.

## Freshness and limits

The result uses `draftmaru-input-effect-result-v4`. It pins the HTML, the map, the capture files, and each mapped local file. `input_effect.freshness(record, root)` returns `stale` when any of them changes. `draftmaru-input-effect-result-v3` records stay readable. Create v1 and v2 records again.

The record shows where assets came from and whether the local files changed. The projector does not check who produced the capture files. It does not render HTML, check the CSS cascade, compare pixels, or import assets into Figma, so `visual_quality` stays `unverified`.
