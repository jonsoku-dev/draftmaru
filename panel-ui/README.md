# Draftmaru panels

Two React views run in Figma's iframe. The registered workspace shows the relay viewer, and a reviewed production candidate shows the review panel. The import and graph panels are plain HTML in `figma-bridge/`.

The plugin sandbox owns the Figma API, the file and page checks, and transactions. The Python compiler embeds the built JS, CSS and translated messages, so designers can use the installed package offline.

## Build

From the repository root:

```sh
npm --prefix panel-ui ci --ignore-scripts
npm --prefix panel-ui run build
git diff -- figma-bridge/assets
```

Commit the generated assets together with the source change. `tools/check.py` rebuilds and compares them. The build writes the license notices of React, React DOM, Scheduler, Lucide, TanStack and their bundled runtime dependencies to `figma-bridge/assets/LICENSES.txt`.

`package-lock.json` is committed, and every address in it is on `registry.npmjs.org`. After you change `package.json`, update the lock file with this command and commit both files:

```sh
npm --prefix panel-ui install --package-lock-only --ignore-scripts --registry=https://registry.npmjs.org
```

## Components and state

- [app.jsx](src/app.jsx) is the entry point. It chooses the view for the prepared task and handles locale changes.
- [components.jsx](src/components.jsx) has the shell, language selection, actions, sections, notices, disclosures and preview strip. Use these components in each view.
- For an icon, use a named import from `lucide-react` with visible text or an accessible name.

A view subscribes to native messages and shows the state that it observes. Treat user content and identifiers as data. A queued action, an actual readback and a verified receipt mean different things; do not mix them. The host writes bounded operation metadata to the history of the file. The local control relay saves private readback files for Codex.

The relay view uses TanStack Query for the Figma message subscription and heartbeat, and TanStack Table for the bounded selection in its details section. The query cache lives in the running iframe, and the local transport keeps polling while the user is in Codex. The table shows live layer names, types and IDs in the native selection order.

## Styles and languages

[styles/index.css](src/styles/index.css) sets the order of the cascade. Change the semantic palette and spacing in `tokens.css`, defaults of native controls in `base.css`, and shared component styles in `components.css`.

Put product text in the [message catalogues](../figma-bridge/locales/). Each key has Korean, English and Japanese values with the same named placeholders. Keep task titles, file and page names, user input and readback data in their original language. In a real generated panel, check keyboard navigation, focus, text scaling, visible status and error recovery in both themes.
