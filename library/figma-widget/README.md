# Official Widget API typings

These are the unmodified, MIT-licensed declarations of Figma Widget API 1.13.0. `source.json` pins them to commit `8815555bab1cf358ee9958fe2fa2cf46f77f3fb6` with a SHA-256 for each file.

- `index.d.ts` extends the official Plugin API with `figma.widget`.
- `widget-api-standalone.d.ts` is for explicit type imports.
- `upstream-package.json` is the original package metadata.

Neither file is an implementation.

Use `tools/figma_widget_project.py` to verify or search the pinned source, or to create a separate local counter widget project. [Figma widgets](../../docs/figma-widget.md) has the steps to build it and import it in Figma Desktop. A generated widget does not share or replace the registered Figma Flow workspace.

Nothing updates the source or sends a remote request automatically. An update needs an explicit review of the upstream pin and hashes.
