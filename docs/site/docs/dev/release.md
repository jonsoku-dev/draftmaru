---
title: Release
slug: /dev/release
sidebar_position: 4
description: Set the version, build the ZIP and checksum, and check the installed copy.
---

This page is a summary for maintainers with permission to publish. The full steps and commands are in [Versions and GitHub Releases](https://github.com/jonsoku-dev/draftmaru/blob/main/CONTRIBUTING.md#versions-and-github-releases).

1. Write the changes in `CHANGELOG.md` under `## Unreleased`. Then run `python3 -B tools/set_version.py X.Y.Z`. It sets the version in `plugin.json`, the derived manifests and `CHANGELOG.md`, and rebuilds these docs. `--check` lists places that disagree.
2. Run `python3 -B tools/check.py` on the final commit and test a clean install.
3. Put an annotated tag on the `main` commit that passed. Outside the repository, build the ZIP from that tag with `tools/release_archive.py`, and create its SHA-256 checksum.
4. Create the list of changed files (`.files`) and the diff (`.diff`) from the previous stable tag. People who use a ZIP without Git history read these to pick changes.
5. Push `main` and the tag. Attach the ZIP, checksum, list and diff to the GitHub Release. Download the ZIP and the checksum again and verify them.

Never move a published tag or replace a published file. Changed files get a new version.

## Check the installed copy {#verify-installed-build}

1. Keep a copy of the old install and the whole workspace. Remove only the install that was replaced.
2. Update the existing Figma registration. Keep its ID and path.
3. Start the control server from the new `installedPath`. Compare `version`, `implementation` and `generation` of the running plugin with the release.
4. Read one selected layer and compare it with the open Figma document.

[Replace an install or roll back](https://github.com/jonsoku-dev/draftmaru/blob/main/docs/installation.md#install-replacement)
