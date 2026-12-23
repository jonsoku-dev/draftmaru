---
name: figma-flow-docs
description: Open or read the installed Figma Flow documentation. Use for requests in any language to open the docs, the user guide or the developer docs when Figma Flow is the current subject. Also use for read-only questions about using or developing Figma Flow.
---

# Open the Figma Flow documentation

Two folders above this skill file, find `tools/open_docs.py` and `library/docs-site/`. If you need the install location, use the `installedPath` that the host returned.

To open the docs:

1. Choose the audience. Use `--audience user` for the user guide and `--audience dev` for the developer docs. Leave `--audience` out for the home page.
2. Run `python3 -B "<install root>/tools/open_docs.py" [--audience user|dev]` with the real path.
3. Give the user the local URL that it prints. If the browser did not start but a URL was printed, tell the user to open that URL.

To answer a question from the docs, find the page in `library/docs-site/llms.txt`. Then read that page, or `llms-full.txt` in the same folder. The docs are in English. Answer in the user's language.

You can open and read the docs even when the [startup check](../../docs/installation.md#automatic-startup) blocks work. The check applies when the user asks to run or resume work. For a docs request, do not run `plugin_startup.py`, connect to Figma, start the control server or install Node. If the tool reports incomplete documentation, tell the user which path is missing and to reinstall the plugin.
