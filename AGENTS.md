# Figma Flow

Before you push, turn on the leak check hooks: `git config core.hooksPath .githooks`

## Product scope

Figma Flow is a Codex plugin for Figma Design only. Follow the [product constitution](CONSTITUTION.md) and the [Design specification](specs/design-specialization/spec.md).

- Conversation, selection, approval and results happen in Codex. The Figma panel is a viewer that shows the current file, page, selection and run state. Do not add chat input, task management, profile forms or a second approval to the Figma panel.
- Do not add code, menus, SDK generators or test apps for other editors. Check the scope with `python3 -B -m unittest tests.test_design_specialization`.
- A new feature must work without Computer Use and host hooks. Connect it to a real Figma Design editing or review scenario and to acceptance criteria in the canonical graph. Requirements and acceptance criteria are in [specs/README.md](specs/README.md).
- Write all documentation in English. Installation goes in [docs/installation.md](docs/installation.md) and usage in [docs/guide.md](docs/guide.md). Do not put user home paths, real Figma file keys or account data in shared documents, examples or tests.

## Run the tests

Use Python and Node from the [supported versions](docs/installation.md#versions). Install `requirements-optional.txt` and `library/figma-rest/requirements.txt` in a virtual environment outside the repository. Install the panel dependencies with `npm --prefix panel-ui ci --ignore-scripts --no-audit --no-fund`.

```sh
python3 -B tools/test_env.py python3 -B -m unittest discover -s tests
python3 -B tools/test_env.py python3 -B -m unittest discover -s tests -p 'finalize_*.py'
python3 -B tools/test_env.py python3 -B tools/test_shards.py --start-dir tests --workers auto
python3 -B tools/test_env.py python3 -B tools/graph_governance.py test-other-suites
python3 -B tools/maintenance.py check
python3 -B tools/delivery_config.py
python3 -B tools/publish_guard.py tree
```

CI and the release procedure are in [CONTRIBUTING.md](CONTRIBUTING.md).
