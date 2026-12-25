---
title: Local development
slug: /dev/local-development
sidebar_position: 3
description: Set up the repository, build the panel, run the tests and check the result in Figma Design.
---

Work from the repository root. Use Python and Node from the [supported versions](https://github.com/jonsoku-dev/draftmaru/blob/main/docs/installation.md#versions). Install the Python packages in a virtual environment outside the repository. The panel is its own npm project in `panel-ui/`. [Contributing guide](https://github.com/jonsoku-dev/draftmaru/blob/main/CONTRIBUTING.md)

## Leak check and basic checks {#publish-guard-and-checks}

```sh
git config core.hooksPath .githooks
python3 -B tools/publish_guard.py tree
python3 -B tools/maintenance.py check
```

The first command turns on the hooks. They check for leaks before each commit and push, and run every check before each push. The second looks for personal paths, tokens and internal records in the tracked files. The third checks the code boundaries.

## Build the panel and run the tests {#build-and-isolated-tests}

If you change the panel source, rebuild it and review the output with your change.

```sh
npm --prefix panel-ui ci --ignore-scripts
npm --prefix panel-ui run build
git diff -- figma-bridge/assets
```

Run the tests in the virtual environment. Each test file gets its own temporary XDG folders.

```sh
python -m pip install -r requirements-optional.txt
python3 -B tools/check.py              # every check on the last commit
python3 -B tools/run_tests.py          # tests without a browser or a host
python3 -B tools/run_tests.py --e2e    # with a real Chrome, Codex and Claude Code
```

If you change a graph or a verification rule, also run `python3 -B tools/graph_governance.py verify --base origin/main`. Replace `origin/main` with the commit or branch that you compare with. [Verification procedure](https://github.com/jonsoku-dev/draftmaru/blob/main/docs/maintenance-verification.md)

## Check acceptance criteria in Figma {#verify-in-figma}

1. Use a Design file and a workspace that are only for tests. Check the version, implementation and generation that Figma loaded.
2. Run the user flow with Computer Use and hooks off, because users do not need them. In the panel, check rendering, themes, keyboard use and errors. For Figma work, compare the node values that the run returned.
3. Record static checks, automated tests, browser checks and Figma Desktop checks separately. If an optional test was skipped, give the reason. Remove the temporary files that your run made.
