# Bundled documentation

A new user opens the user guide from Codex, connects Figma and does the first read. A developer uses the same site to find the relay contract, the tests and the release steps. The site is in English. [Acceptance graph](graph.json)

## Requirements

- `REQ-DOC-01`: The installed plugin opens local documentation for the chosen audience.
- `REQ-DOC-02`: One Docusaurus site separates user and developer pages, and provides offline search. It uses the system font and ships no font files.
- `REQ-DOC-03`: A Docusaurus plugin creates the LLM index and the full text.
- `REQ-DOC-QA-ANCHORS`: Section links keep working. A link to a missing section shows a notice. The build replaces `v{{PLUGIN_VERSION}}` with the release version.

## Acceptance criteria

- `AC-DOC-01`: The launcher serves the complete site from the package on a loopback address. It opens the home, user or developer page directly. It does not serve other workspaces or other paths. It needs neither Figma nor a separate Node runtime.
- `AC-DOC-02`: Each page has its title and navigation. A search result opens in the browser. After the user edits a search, a reload or Back restores that search. The site ships no font files, and `LICENSES.txt` names the copyright holder of each package in the browser bundle.
- `AC-DOC-03`: Each link in `llms.txt` returns local Markdown, and `llms-full.txt` is available. The build check fails if a source page has no HTML or Markdown. Repository links and the version in the quickstart use the tag (`v<version>`) of the newest release in `CHANGELOG.md`.
- `AC-DOC-QA-ANCHORS`: `node docs/site/build.mjs --check` and `tests/test_docs_bundle.py` check that every section ID in a source page is in the built page, that no raw ID syntax remains, and that the version is replaced.

## FR-001 · Installation docs for a stable release

The quickstart shows the release tag that it describes. A release check compares the Codex manifest, the bundled docs, the release links and the change log with `plugin.json`. Examples for an organization use its own repository address and a commit resolved from the matching tag there.
