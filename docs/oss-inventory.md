# OSS inventory

This page lists the libraries that this repository uses, and the code, data, fonts and images that it includes, with their licenses. It was checked on 2026-12-22. Every declared item is in a table below. [oss-packages.csv](oss-packages.csv) lists all 1,310 packages, including indirect ones.

This is a record of the licenses that the packages declare. It is not legal advice.

## Summary

| Question | Answer |
|---|---|
| Licenses of third-party material shipped with the plugin | MIT, ISC, BSD-3-Clause, 0BSD, Apache-2.0, CC BY 4.0 (text), OFL-1.1 (fonts), CC0-1.0 (photo). Nothing shipped has a duty to publish source code (GPL family). |
| GPL items | One: `mysqlclient`, which the example app installs. It is not in the repository, and the plugin does not use it. |
| Known vulnerabilities | One without a fix: Pillow. This repository does not use the affected function. |
| npm packages marked as deprecated | None |

## What to keep when you redistribute

The same rule applies to a fork, a ZIP and another marketplace. Keep these files with your copy:

- [LICENSE](../LICENSE): the code of Figma Flow (MIT)
- [figma-bridge/assets/LICENSES.txt](../figma-bridge/assets/LICENSES.txt): libraries built into the panel
- [library/docs-site/LICENSES.txt](../library/docs-site/LICENSES.txt): libraries built into the offline documentation site
- `LICENSE`, `NOTICE.md`, `CITATION.cff`, `OFL.txt` and `SOURCES.txt` in `vendor/`, `library/figma-api/`, `library/figma-widget/`, `library/figma-rest/` and the font folders

`vendor/skills/unslop` and its adaptation [unslop.md](../skills/figma-flow/references/unslop.md) use CC BY 4.0. Keep the author, license and description of changes. `vendor/skills/impeccable` uses Apache-2.0 and must keep its `NOTICE.md`.

## Python packages of the plugin

[requirements-optional.txt](../requirements-optional.txt) lists them and you install them. They are not in the repository. The file declares version ranges. The table shows the version installed on the date of the check.

| Package | Version | License | Used for | Notes |
|---|---|---|---|---|
| networkx | 3.7 | BSD-3-Clause | Impact analysis in `skills/figma-flow/scripts/graph.py` | Latest. Without it, you only see how to install it. |
| Pillow | 13.0.0 | MIT-CMU | Screen comparison and reading images | Latest. `GHSA-rr9w-vmjp-9cg9` (integer division in ImageMath) has no fixed version yet. This repository does not use ImageMath. |
| fonttools | 4.69.1 | MIT | Font checks | Latest |
| Brotli | 1.2.1 | MIT | Reading WOFF2 fonts | Latest |
| tinycss2 | 1.5.1 | BSD-3-Clause | Reading CSS input | Latest |
| webencodings | 0.6.1 | BSD-3-Clause | Dependency of tinycss2 | Latest |
| zopfli | 0.4.3 | Apache-2.0 | Dependency of fonttools `woff` | Latest |
| PyYAML | 6.0.5 | MIT | [Regenerating the REST list](../library/figma-rest/requirements.txt), maintainers only | Latest. 6.0.2 or newer in version 6 is accepted. A test compares the output with the committed file. |

<a id="python-versions"></a>

### Python versions

The latest stable version on the date of the check was 3.15.3.

| Python | All tests | Example app | Used in |
|---|---|---|---|
| 3.13 | Pass | Pass | CI, the example app container, installation examples |
| 3.15 | Pass (3.15.3, macOS arm64) | Image build and app tests pass with `python:3.15-slim-trixie` and MySQL 9.7.4 | Your choice |

CI and the containers stay on 3.13. Nothing here needs 3.15, and testing on 3.13 protects people who use it. gunicorn, whitenoise, mysqlclient and argon2-cffi in the example app do not declare support for 3.15 yet. Python 3.13 gets security fixes until October 2029. To move, change `python` in `library/delivery/graph.json` and the pinned images in `apps/little-hands` together.

## Libraries built into the panel

[panel-ui/package.json](../panel-ui/package.json) declares them, and [package-lock.json](../panel-ui/package-lock.json) fixes every version. They ship inside `figma-bridge/assets/panels.js`.

| Package | Version | Latest | License |
|---|---|---|---|
| react | 19.3.1 | 19.3.1 | MIT |
| react-dom | 19.3.1 | 19.3.1 | MIT |
| scheduler | 0.28.0 | 0.28.0 | MIT |
| use-sync-external-store | 1.7.0 | 1.7.0 | MIT |
| @tanstack/react-query | 5.108.9 | 5.108.9 | MIT |
| @tanstack/react-table | 9.3.5 | 9.3.5 | MIT |
| @tanstack/react-store | 0.11.4 | 0.11.4 | MIT |
| @tanstack/store | 0.11.3 | 0.11.3 | MIT |
| @tanstack/query-core | 5.108.9 | 5.108.9 | MIT |
| @tanstack/table-core | 9.3.5 | 9.3.5 | MIT |
| lucide-react | 1.95.0 | 1.95.0 | ISC |

## Offline documentation site

[docs/site/package.json](site/package.json) declares these packages. Of the 1,157 packages installed for the build, the code of 37 ships in `library/docs-site`. Their names and license texts are in `LICENSES.txt`. When a version that Docusaurus or its dependencies ask for has a vulnerability, `overrides` sets a fixed version.

| Package | Version | Latest | License | Notes |
|---|---|---|---|---|
| @docusaurus/core | 3.10.2 | 3.10.2 | MIT | |
| @docusaurus/preset-classic | 3.10.2 | 3.10.2 | MIT | |
| docusaurus-plugin-llms | 0.7.0 | 0.7.0 | MIT | Used only during the build |
| react | 19.3.1 | 19.3.1 | MIT | |
| react-dom | 19.3.1 | 19.3.1 | MIT | |
| css-what | 8.1.0 | 8.1.0 | BSD-2-Clause | Set in `overrides`. Fixes 3 vulnerabilities. |
| parse5 | 8.1.1 | 8.1.1 | MIT | Set in `overrides`. Fixes 1 vulnerability. |
| tinypool | 2.2.0 | 2.2.0 | MIT | Set in `overrides`. Fixes 2 vulnerabilities. |
| serialize-javascript | 7.1.5 | 7.1.5 | BSD-3-Clause | Set in `overrides`. Fixes 3 vulnerabilities. |
| uuid | 14.0.3 | 14.0.3 | MIT | Set in `overrides`. Fixes 1 vulnerability. |
| websocket-driver | 0.8.3 | 0.8.3 | Apache-2.0 | Set in `overrides`. Fixes 8 vulnerabilities. |

Three build tools have no standard license field: `eval` 0.1.8, `format` 0.2.2 and `require-like` 0.1.2. The first two state MIT in an old format. `require-like` states nothing. None of them ships.

## Third-party code and data in the repository

| Item | Version or commit | License | Location | Notes |
|---|---|---|---|---|
| acorn | 8.19.2 | MIT | `vendor/acorn` | Reads JavaScript. Latest. |
| impeccable | 4.13.16, `df119e726bdb4cb2d3a86a9c45b91eaaaabb5135` | Apache-2.0 | `vendor/skills/impeccable` | Latest stable version. Text and references only, without scripts. |
| design-taste-frontend | `3c7017d636c3a4aad378433ea6d0cfa6c921da4a` | MIT | `vendor/skills/design-taste-frontend` | Last commit of version 1. Text only. Not raised, because version 2 needs a Node script and a `Stop` hook of the host (reviewed up to `bada7b70eb0c0f0d59ebfeac5c3022d54646b0eb`). |
| unslop | `7b01aa91a3f0074dadc00d6d4b3d098ab12dcbfd` | CC-BY-4.0 | `vendor/skills/unslop` | Latest. Text and reference images only. |
| @figma/plugin-typings | 1.143.0 | MIT | `library/figma-api` | Latest |
| @figma/widget-typings | 1.13.0 | MIT | `library/figma-widget` | Latest |
| figma/rest-api-spec | 0.47.0 | MIT | `library/figma-rest` | Latest |

The 68 icons in `library/design-ops/kit/icons.json` were drawn for this repository. They were overlaid on the 1,947 icons of Lucide 1.71.0. Only plus, minus and close matched, each made of at most two straight lines. The others differ in the position of their lines.

## Fonts and images

| Item | License | Location | Source record |
|---|---|---|---|
| Hahmlet | OFL-1.1 | `apps/little-hands`, `examples/regression-program` | `OFL.txt` in the same folder or app, `sources.json`, and the license data inside the font files |
| LINE Seed JP | OFL-1.1 | `docs/site/static/fonts`, `library/docs-site/fonts` | `OFL.txt`, `SOURCES.txt` |
| Coffee photo `coffee.jpg` | CC0-1.0 | `apps/little-hands`, `examples/regression-program` | `sources.json` (Wikimedia Commons) |
| Pixel pet and background PNGs | MIT (this project) | `library/panel-design/pets` | Made by the owner of this repository, not third-party (confirmed by the owner on 2026-12-22) |

## Tools for development and checks only

These do not ship. All were the latest stable version on the date of the check.

| Item | Version | License | Used for |
|---|---|---|---|
| esbuild | 0.28.2 | MIT | Building the panel |
| @biomejs/biome | 2.6.11 | MIT OR Apache-2.0 | Checking the panel |
| knip | 6.57.0 | ISC | Checking the panel |
| oxlint | 1.99.0 | MIT | Checking the panel |
| typescript | 7.1.2 | Apache-2.0 | Generating the API list, building SDK and widget projects and recipes |
| @playwright/mcp | 0.0.88 | Apache-2.0 | Browser connection, run with `npx` only when you turn it on |
| actions/checkout | v7.0.1, `3d3c42e5aac5ba805825da76410c181273ba90b1` | MIT | CI |
| actions/setup-python | v7.1.0, `6d4fd22b20465ccc0f7354476588e8df7c9ca0e0` | MIT | CI |
| actions/setup-node | v7.2.0, `8fccf151e3ba8038c300f83b40c8fd1e94f9c5ce` | MIT | CI |
| Codex CLI | 0.179.0 | Apache-2.0 | CI, after a SHA-256 check |
| FriBidi | Latest from Homebrew | LGPL-2.1-or-later | Text layout checks in CI |

`ffmpeg`, `adb`, `xcrun`, `gh` and Chrome are used only if they are already on your computer. The repository does not install or ship them.

## Example apps

The plugin does not need these.

[apps/little-hands](../apps/little-hands/README.md) uses these Python packages. `requirements.lock` fixes them with the SHA-256 of each file.

| Package | Version | Latest | License |
|---|---|---|---|
| Django | 6.1.4 | 6.1.4 | BSD-3-Clause |
| mysqlclient | 2.3.2 | 2.3.2 | **GPL-2.0-or-later** |
| argon2-cffi | 25.1.0 | 25.1.0 | MIT |
| argon2-cffi-bindings | 26.2.0 | 26.2.0 | MIT |
| asgiref | 3.14.0 | 3.14.0 | BSD-3-Clause |
| cffi | 2.1.1 | 2.1.1 | MIT-0 |
| django-axes | 9.1.1 | 9.1.1 | MIT |
| gunicorn | 27.0.1 | 27.0.1 | MIT |
| pycparser | 3.12 | 3.12 | BSD-3-Clause |
| sqlparse | 0.6.1 | 0.6.1 | BSD-3-Clause |
| whitenoise | 6.12.0 | 6.12.0 | MIT |

`mysqlclient` is GPL. You may run the app on a server without restriction. If you give others a container image with it installed, check the GPL terms or replace it with `PyMySQL` (MIT).

The containers use `python:3.13-slim-trixie` (3.13.18) and `mysql:9.7.4` (latest LTS), pinned by SHA-256. The MySQL server is GPL-2.0. The image is downloaded and run, not redistributed.

[examples/platform-design/android](../examples/platform-design/android) uses Android Gradle Plugin 9.5.3, the Kotlin Compose plugin 2.5.0, `androidx.activity:activity-compose` 1.13.1 and `androidx.compose.material3:material3` 1.5.0. All are the latest stable versions under Apache-2.0. The iOS example uses no external packages.

<a id="update"></a>

## Update this page

When you add a library or change a version, edit the tables here. Then list all packages and their known vulnerabilities again. The command sends only public package names and versions to PyPI and OSV.

```sh
python3 -B tools/oss_packages.py
```

It exits with 1 if any package has a known vulnerability. Indirect npm packages come from the committed `package-lock.json`. `tests/test_oss_inventory.py` checks that every declared library and version is in these tables.
