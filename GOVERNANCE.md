# Operating rules of the original repository

This document sets how the original repository, `https://github.com/jonsoku-dev/draftmaru`, is run. The [product constitution](CONSTITUTION.md) sets what the product does. [CONTRIBUTING](CONTRIBUTING.md) holds the development and release commands. If they disagree, follow this document and correct the others.

## Principles

1. **Downstream first.** Anyone may fork, clone or download Draftmaru, rename it, change it and sell it. They may distribute it on a private network, offline, on their own Git server or in any marketplace. The only license condition is the notices. The licenses [do not cover names](CONTRIBUTING.md#names). No code, tool, hook or CI job of the original prevents this. A check that only the original needs runs only in the original repository. Elsewhere it is skipped or only reports. See [use Draftmaru in your own fork, copy or marketplace](CONTRIBUTING.md#forks).
2. **Keep the history.** The original does not rewrite history, force-push, move or delete tags, or change the files of a published release. A mistake is fixed in a new version. A file may be removed when a valid claim to rights or the law requires it. There were two exceptions. On 2026-12-15 the repository was recreated for 1.13.0, so commits, tags and Releases of 1.12.0 and earlier are not public. On 2026-12-25 the history was rewritten for 4.0.0 to use one product name throughout. Commit IDs and the tags of 3.x changed, and the Releases of 3.x were withdrawn. A clone or fork from before that day needs a new clone.
3. **Records that work without commits.** Every release follows the [changelog format](CONTRIBUTING.md#changelog-format). Each Release has the ZIP, its `.sha256`, and the changes from the previous stable tag as `draftmaru-<previous>-to-<new>.files` and `.diff`. A breaking change comes with its migration steps. See [versions and GitHub Releases](CONTRIBUTING.md#versions-and-github-releases).
4. **Maintainers prevent leaks locally.** They turn on the pre-commit and pre-push hooks with `git config core.hooksPath .githooks`, which run `tools/publish_guard.py`. The pre-push hook also runs the end-to-end tests. The same check in CI only reports. No GitHub branch or tag protection rule or required check locks the original. See [leak check](CONTRIBUTING.md#publish-guard).

## Which rules apply where

Forks, mirrors, ZIP copies and private distributions may change or delete the rules marked "Original". The rules marked "Everyone" come from the code or the licenses and are the same everywhere.

| Rule | Applies to | Outside the original, and evidence |
|---|---|---|
| History, release procedure, changelog format, Release files | Original | A promise of its maintainers. A fork may release in its own way. |
| Push account check (`.github/push-accounts.json`) | Original | Runs only for a push to a github.com repository named in that file. Pushes to forks and other hosts do not need `gh`. `tests/test_publish_guard.py`: `test_registered_push_accounts_apply_only_to_their_repository`, `test_pushes_to_forks_and_non_github_hosts_need_no_gh` |
| Checks of private terms, commit emails and internal record paths | Original | Same condition. The term list is not in the repository. It is only in the maintainer's `~/.config/draftmaru/guard-terms` or a CI secret. `test_forks_mirrors_and_other_hosts_skip_maintainer_checks_but_keep_home_path_and_token_checks`, `test_ci_runs_maintainer_checks_only_in_the_listed_repository` |
| Warning that the hooks are off (`tools/test_env.py`) | Original | Appears only in a clone of the original. `test_hooks_reminder_appears_only_in_a_maintainer_clone` |
| Leak check step in CI (`test.yml`) | Original | `continue-on-error`, so it blocks no merge anywhere. The CI of a fork skips the maintainer checks. |
| Latest release and lineage in the startup check (`tools/plugin_startup.py require`) | Original (optional elsewhere) | Blocks only for an install from the original, a distribution with a snapshot marker, or a run with `--strict-source`. Other installs run as `ready-unverified-source`, whatever their files, versions, tags and names are, and are not updated. A catalog that pins a release of the original is treated the same way. `tests/test_startup_other_distributors.py`, `tests/test_startup_source_unverified.py`, and `test_any_catalog_may_list_the_original_at_its_latest_or_an_older_release` in `tests/test_split_marketplace.py` |
| Lineage check of the release ZIP (`tools/release_archive.py`) | Optional | Contacts the original only with `--verify-lineage` or a snapshot marker. Otherwise it packages your own commit. `tests/test_fork_archive_admission.py` |
| Organization lineage workflow (`fork-release-lineage.yml`) | Optional | Runs only when an organization calls it. It names the original because it downloads the checker from there. |
| Source links in the embedded documentation (`docs/site/release-links.cjs`) | Original | They point to the tag of the installed version in the original. If the original has no such version, the links do not open. Nothing else is affected. |
| Automatic update of a local clone whose `origin` is the original | Users of the original | The clone is updated only while it is exactly a release of the original, and the previous copy is kept for recovery. With uncommitted changes, untracked files or local commits, it is not updated and runs as `ready-unverified-source` (`reason: local-changes`). With `--strict-source` it blocks and overwrites nothing. To keep your own patches, point `origin` at your repository. `tests/test_startup_local_clone_changes.py` |
| Product scope (Figma Design only) | Original | A fork may replace the [product constitution](CONSTITUTION.md) and the scope checks. |
| Startup check for missing files, two enabled copies and a different plugin running in Figma | Everyone | Set by the code. [Startup check](docs/installation.md#automatic-startup), `test_changed_files_run_and_only_a_missing_file_blocks` in `tests/test_startup_other_distributors.py`, `test_only_a_second_loaded_copy_blocks` in `tests/test_startup_marketplace_scope.py` |
| Check for personal absolute paths and tokens | Everyone (optional) | Runs only in clones that turned on the hooks, and as a report in CI. `publish_guard.py tree` also works in a ZIP folder without Git. `test_without_git_the_tree_check_scans_files_on_disk` |
| License | Everyone | The code is [MIT](LICENSE). Ship the third-party notices. [Full list](CONTRIBUTING.md#forks) |

## Change this document

When you change a principle or add a row, include the code and test behind it in the same change. When you add behavior for the original only, add a test that it is skipped elsewhere.
