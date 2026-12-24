# Bundled documentation

The documentation site ships with the plugin. It runs on a local loopback address and works offline, including search.

Ask Codex to "open the Figma Flow docs", "open the user guide" or "open the developer docs". To open the site yourself, run one of these commands from the repository or the install folder:

```sh
python3 -B tools/open_docs.py
python3 -B tools/open_docs.py --audience user
python3 -B tools/open_docs.py --audience dev --no-open
```

`--no-open` prints the URL and does not start a browser. Press Ctrl-C to stop it. The server stops by itself after 15 minutes without a request.

## Edit and rebuild

The pages are in `docs/user/` and `docs/dev/`. Compare what they say with the [guide](../guide.md), the [contributing guide](../../CONTRIBUTING.md) and the [specifications](../../specs/README.md).

Use a [supported Node version](../installation.md#versions) and run these commands from the repository root:

```sh
npm --prefix docs/site ci --ignore-scripts --no-fund --no-audit
npm --prefix docs/site run build
npm --prefix docs/site run check
python3 -B -m unittest tests.test_docs_bundle tests.test_open_docs
```

The build replaces `library/docs-site/` only when the new site is complete. Commit the source and `library/docs-site/` together.

- Links to `blob/main/` on GitHub, and `v{{PLUGIN_VERSION}}` in a page, become the newest version in `CHANGELOG.md`. While `CHANGELOG.md` has an `## Unreleased` entry, the links stay on `main`, because the pages can name files that no release has yet. [`set_version.py`](../../CONTRIBUTING.md#set-the-version) rebuilds the site for a release.
- [docusaurus-plugin-llms](https://rachfop.github.io/docusaurus-plugin-llms/docs/overview) creates `llms.txt`, `llms-full.txt` and one Markdown file for each page.
- The site uses the system font of the reader. It ships no font files.
- [licenses-plugin.cjs](licenses-plugin.cjs) writes `LICENSES.txt` for all code in the browser bundle. The build stops if a package has no license file and no fixed notice there.
