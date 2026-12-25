# Draftmaru

Before you push, turn on the hooks: `git config core.hooksPath .githooks`. They check for leaks and run every check on the commit you push. No CI service checks this repository.

## Product scope

Draftmaru is a Codex and Claude Code plugin for Figma Design only. Follow the [product constitution](CONSTITUTION.md) and the [Design specification](specs/design-specialization/spec.md).

- Conversation, selection, approval and results happen in Codex or Claude Code. Both hosts have equal standing: test a feature that depends on the host in both. The Figma panel is a viewer that shows the current file, page, selection and run state. Do not add chat input, task management, profile forms or a second approval to the Figma panel or to the status pane in `claude-status/`.
- Do not add code, menus, SDK generators or test apps for other editors. Check the scope with `python3 -B -m unittest tests.test_design_specialization`.
- A new feature must work without Computer Use and host hooks. Connect it to a real Figma Design editing or review scenario and to acceptance criteria in the canonical graph. Requirements and acceptance criteria are in [specs/README.md](specs/README.md).
- For every fix and refactoring, follow "What counts" and "Limits" in the [improvement loop](docs/improvement-loop.md). When you are asked to improve or clean up the repository in general, run that loop.
- Write all documentation in English. Installation goes in [docs/installation.md](docs/installation.md) and usage in [docs/guide.md](docs/guide.md). Do not put user home paths, real Figma file keys or account data in shared documents, examples or tests.

## Run the tests

Use Python and Node from the [supported versions](docs/installation.md#versions). `tools/check.py` installs what it needs in a cache. For the other commands, install `requirements-optional.txt`, `requirements-coverage.txt` and `library/figma-rest/requirements.txt` in a virtual environment outside the repository, and the panel dependencies with `npm --prefix panel-ui ci --ignore-scripts --no-audit --no-fund`.

```sh
python3 -B tools/check.py                # every check on the last commit; the pre-push hook runs the same
python3 -B tools/run_tests.py            # tests/test_*
python3 -B tools/run_tests.py --e2e      # tests/e2e_*, with a real Chrome, Codex and Claude Code
python3 -B tools/coverage_check.py       # both, and the lines that no test runs
python3 -B tools/maintenance.py check
python3 -B tools/plugin_manifest.py
python3 -B tools/publish_guard.py tree
```

The checks and the release procedure are in [CONTRIBUTING.md](CONTRIBUTING.md).
