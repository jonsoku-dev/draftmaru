# Build a separate widget with the Widget API

This tool creates a widget project that is separate from the Draftmaru plugin. The sample keeps a shared counter in `figma.widget.useSyncedState` and adds 1 when you click its `AutoLayout`. The manifest supports Figma Design. Inserting the widget in the editor and syncing it between collaborators have not been verified.

## Create and build

The destination must be a new folder. Symbolic links in the project or output path are refused.

```sh
python3 -B tools/figma_widget_project.py init ../my-widget
cd ../my-widget
npm install --ignore-scripts --no-audit --no-fund
npm run check
npm run build
```

`vendor/` holds the official Widget and Plugin type declarations and their MIT licenses. `vendor/LICENSE-draftmaru.txt` is the MIT license of the starter files. Keep all license files if you share the project. The install adds only TypeScript 7.1.2. JSX compiles to `figma.widget.h` and `figma.widget.Fragment`, so there is no bundler and no React runtime. Keep `package-lock.json`. With a filled npm cache, `npm ci --offline --ignore-scripts` works offline.

If you already have TypeScript 7.1.2, you can skip the install. Run these commands from the Draftmaru repository root. They also check the hashes of the declarations, licenses, and source records:

```sh
python3 -B tools/figma_widget_project.py check ../my-widget --typescript /path/to/typescript/lib/tsc.js
python3 -B tools/figma_widget_project.py build ../my-widget --typescript /path/to/typescript/lib/tsc.js
```

A build writes local files. It does not insert the widget in Figma.

## Import in Figma Desktop

1. Open a Figma Design file.
2. Create a widget with **Widgets → Development → New widget…**.
3. Copy the `id` from the manifest that Figma created. The field is `id`, not `widgetId`. Do not reuse the ID of your Draftmaru plugin.
4. In your project, copy `manifest.template.json` to `manifest.json` and put the ID in `id`. If you had the ID before `init`, you can pass it with `--widget-id` instead. The tool does not issue IDs or check who owns them.
5. Review `src/code.tsx` and build the project.
6. Choose **Widgets → Development → Import widget from manifest…** and select your `manifest.json`.
7. Insert the widget from the Development menu and click it. The counter must go up.
8. Before you report that syncing works, check the counter in two Design clients that share the file.

The manifest sets `containsWidget: true`, `widgetApi: "1.0.0"`, `documentAccess: "dynamic-page"`, and `allowedDomains: ["none"]`. It enables no private or proposed API and no user information permission. Figma documents the [setup](https://developers.figma.com/docs/widgets/setup-guide/) and the [manifest](https://developers.figma.com/docs/widgets/widget-manifest/).

## Search the API offline

```sh
python3 -B tools/figma_widget_project.py search useSyncedState --limit 0
python3 -B tools/figma_widget_project.py search AutoLayout
python3 -B tools/figma_widget_project.py verify
```

`search` returns matching source lines with their context and a link to the pinned commit. It searches text, so results can include examples from comments. A result does not show that an API works at runtime. `verify` checks the pinned files. Neither command uses the network.

The Widget types come from [figma/widget-typings](https://github.com/figma/widget-typings/tree/8815555bab1cf358ee9958fe2fa2cf46f77f3fb6) 1.13.0. `library/figma-widget/source.json` records the commit and a SHA-256 for each file. The Plugin API types come from `library/figma-api/source.json`.
