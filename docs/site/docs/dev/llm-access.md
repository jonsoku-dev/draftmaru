---
title: Docs for AI tools
slug: /dev/llm-access
sidebar_position: 5
description: Give an AI tool the page it needs with llms.txt, or all pages with llms-full.txt.
---

The site also serves its pages as plain text.

- `/llms.txt`: an index with a link to the Markdown of each page.
- `/llms-full.txt`: all pages in one file.

## Pass pages to a tool {#pass-pages-to-tools}

1. Add `/llms.txt` or `/llms-full.txt` to the address of the open docs site.
2. For a narrow question, such as a connection problem, pick a page from the index. For a whole procedure, such as a release, use `llms-full.txt`.
3. Tell the tool which plugin version you use. For the commands of another version, read `docs/installation.md`, `docs/guide.md` and `CONTRIBUTING.md` at that Git tag. The tags before 3.0.0 are in the [repository of the earlier name](https://github.com/jonsoku-dev/figma-flow), Figma Flow.

These files contain only the user guide and the developer docs. For the current Figma connection and task results, read the status and receipts in your workspace.
