# Development and releases

<a id="forks"></a>

## Use Draftmaru in your own fork, copy or marketplace

You may fork this repository, copy it or download it as a ZIP. You may rename it, change it, bundle it, sell it and publish it in any public or private marketplace. You need no permission from this project, no matching version and no proof of where your copy came from. Each marketplace has its own rules.

**The only license condition is the notices.** Ship these files with your copy:

- [`LICENSE`](LICENSE), the MIT license of this project. Add your own copyright line below the existing one. The panel generator needs this file.
- the third-party notices: every `LICENSE`, `LICENSES.txt` and `NOTICE` file under `vendor/` and `library/`, the [panel library notices](figma-bridge/assets/LICENSES.txt) and the `OFL.txt` of each font

The [OSS inventory](docs/oss-inventory.md) lists what is included under which license. Every release in this repository can be passed on.

<a id="names"></a>

### Names and trademarks

The licenses cover code and content. They give no right to names or logos: not to those of Figma, OpenAI, Apple or other companies, and not to those of the bundled skills. Draftmaru is an independent project. Figma and OpenAI do not make, sponsor or endorse it.

Give your copy your own name. [Figma's brand rules](https://www.figma.com/using-the-figma-brand/) do not allow "Figma" in the name of a product. They allow a description such as "NAME for Figma Design".

<a id="figma-terms"></a>

### Terms of Figma

The MIT license covers this code only. Everyone who uses the plugin needs a Figma account and accepts [Figma's terms](https://www.figma.com/legal/tos/). Everyone who offers it to others also accepts the [Developer Terms](https://www.figma.com/legal/developer-terms/). For an integration that you offer outside your own organization, these ask for a privacy policy and safeguards. [PRIVACY.md](PRIVACY.md) describes what the plugin reads, stores and sends.

Import the plugin locally, or publish it privately in your Figma organization. Do not count on a public listing in Figma Community: [its review rules](https://help.figma.com/hc/en-us/articles/360039958914-Plugin-and-widget-review-guidelines) say that plugins which give an AI programmatic access to files are generally not approved.

<a id="startup-from-other-sources"></a>

### What the startup check does with your copy

The check does not compare your files with the original. Changed files, added files, other names, other versions and newer releases never block. It reports `ready-unverified-source`, continues, and updates nothing. Three problems stop it:

- A file is missing from the install (`installed-files-missing`). Reinstall the plugin.
- Two copies of the plugin are enabled. Turn one off.
- The plugin running in Figma does not match the installed version. Start the control server from the installed copy, then run the plugin in Figma again.

See the [startup check](docs/installation.md#automatic-startup) for the commands.

### Publish in your own marketplace

1. Set `name`, `version`, `displayName`, `developerName` and `repository` in the root `plugin.json`. Use [your own name](#names) and address. A version starts with three numbers, such as `2.5.0` or `0.1.0-acme.1`, and does not have to follow the original.
2. Set the top-level `name` in `.agents/plugins/marketplace.json` to your marketplace name. You may keep it, but use a name other than `draftmaru-local` if people also register the original marketplace.
3. Regenerate the derived files. The command writes the Codex and Claude Code manifests, and the plugin name in `.agents/plugins/marketplace.json`.

   ```sh
   python3 -B tools/plugin_manifest.py --write
   ```

4. Commit and push. If you turned on the hooks, the push also runs [every check](#end-to-end-tests) of the original. Your version then needs an entry in `CHANGELOG.md` and a [rebuilt documentation site](#set-the-version), and the links under `com.anthropic` in `plugin.json` must start with your `repository`. Or remove the steps that you do not want from `tools/check.py`, or leave the hooks off. People install with `codex plugin marketplace add OWNER/REPO` and `codex plugin add PLUGIN@MARKETPLACE`. Without a remote repository, give the folder path instead of `OWNER/REPO`.

<a id="separate-git-catalog"></a>

### Add it to an existing catalog

Add one entry to the catalog's `plugins` array. The URL may be your fork or the original.

```json
{
  "name": "draftmaru",
  "source": {
    "source": "url",
    "url": "https://git.example.org/design/draftmaru.git",
    "ref": "v<release version>",
    "sha": "<full SHA of the commit the tag points to>"
  },
  "policy": {"installation": "AVAILABLE", "authentication": "ON_INSTALL"},
  "category": "Productivity"
}
```

- `sha` is optional. With it, exactly that commit is installed. Without it, the install follows the tag or branch in `ref`. Get the value with `git rev-parse 'v<release version>^{commit}'` in the plugin repository.
- To stay on one release of the original, use the original URL with that tag. Registering the original with `codex plugin marketplace add ... --ref TAG` does the same.
- If the plugin is in a subfolder, set `source.source` to `git-subdir` and add `"path": "./plugins/draftmaru"`.

<a id="other-hosts"></a>

### Hosts other than Codex

Draftmaru supports Codex and Claude Code. The table names what was checked on each host other than Codex. Editing a real Figma file was not tested on any of them.

| Host | Install | Checked |
|---|---|---|
| Claude Code 2.1.348 | `claude plugin marketplace add OWNER/REPO`, then `claude plugin install PLUGIN@MARKETPLACE` | `claude plugin validate --profile directory --strict` passes; installs from a Git repository and a local folder; 8 skills load; the startup check runs without `codex`; a missing file blocks and a reinstall fixes it; one app was generated from a draft without `codex`, and its tests ran confined; the status pane passes its tests |
| Antigravity CLI 1.6.1 | `agy plugin install FOLDER` | `agy plugin validate` passes; 8 skills install; the startup check runs without `codex`; a missing startup module is reported |
| GitHub Copilot CLI, Cursor | Not tested | Their documentation says that both read the root `plugin.json`. The `.cursor-plugin/` files that the Cursor marketplace needs are not included. |

- These installs report `ready-unverified-source` and are not updated automatically. `--strict-source` blocks them.
- Antigravity does not record where a plugin came from. There the check finds a missing startup module, but no other missing file.
- [Automatic draft generation](skills/draftmaru/references/draft-build.md) and Figma change notices need Codex or Claude Code. [What differs in Claude Code](docs/guide.md#claude-code)
- `extensions.com.anthropic` in `plugin.json` holds what only Claude Code and its [plugin directory](https://claude.com/docs/plugins/submit) read: icon, links, version range, hosts and the status pane. In a fork, change its links to your own.

<a id="fork-checklist"></a>

### Where to look when you maintain a fork

- Licenses and notices: [OSS inventory](docs/oss-inventory.md)
- Settings that survive an update: [customize without changing the core](#downstream-customization)
- Tests and checks: [verify a change](#verify-a-change), [every check before a push](#end-to-end-tests), [manifests](#manifests), [leak check](#publish-guard)
- Releases: [versions and GitHub Releases](#versions-and-github-releases), [changelog format](#changelog-format)
- New releases of the original: [changelog](CHANGELOG.md)
- Embedded documentation: its version and source links follow the newest release in `CHANGELOG.md`. After you add your own release, set your repository URL in `docs/site/release-links.cjs` and [rebuild the site](docs/site/README.md).

The tests of the original still pass after you change the name and version. The rest of this page is for contributors to the original, and for forks that want the same process.

## Before you start

Turn on the leak check hooks with `git config core.hooksPath .githooks`. See [leak check](#publish-guard).

## Change how Figma work runs

Figma Desktop starts from the fixed `manifest.json` in the private workspace. The plugin source holds the generators and panel templates. Project data and results stay in the workspace.

| Change | Code | What to verify |
|---|---|---|
| Prepare and update work | [figma_workspace.py](tools/figma_workspace.py) | Allowed generators, source selection and file pins; the revision before the change; recovery to the same manifest after an interruption |
| Run work and show its state | [workspace_host.js](figma-bridge/workspace_host.js) | Runs only in the named file; rejects a second request while one runs; ignores responses of an earlier job |
| Design work | `figma_bridge.py`, `figma_draft.py`, `graph_sync.py` and the [native runners](figma-bridge/) | Actual Figma readback, scope of the change, saved JSON contract |
| Theme and panel | [React components](panel-ui/src/components.jsx), [CSS layers](panel-ui/src/styles/index.css), [offline renderer](tools/plugin_panel.py) | Generated HTML in light and dark themes, at narrow width, by keyboard, and in progress, failure and recovery states |

To add a type of work, first pass the input validation of its original generator. Then open it from the work list under the same registration.

Immutable host properties, data owned by a plugin ID, fonts and bindings can behave differently in Figma than in a browser or a fake host. Check the panel and the native work separately. Keep example JSON apart from evidence of a real run. See the [user guide](docs/guide.md).

For React panels, follow [panel build and state ownership](panel-ui/README.md). All integrated UI uses the shared React shell and Lucide React icons.

## Verify a change

Install the environment first:

- Python 3.13 or newer, with `requirements-optional.txt` and `library/figma-rest/requirements.txt` in a virtual environment outside the repository. [The containers use 3.13](docs/oss-inventory.md#python-versions).
- Node.js 24.20 or newer in version 24, or 26.6 or newer. `.nvmrc` selects version 26. Install panel packages with `npm --prefix panel-ui ci --ignore-scripts`.
- For the end-to-end tests: Google Chrome (or another Chromium in `CHROME_BIN`), Codex CLI 0.140.0 or newer and Claude Code 2.1.287 or newer.

Use ranges for everything that runs on another person's computer: the first version that works, without those that are known to fail, and no upper limit for Python or Codex. The [supported versions](docs/installation.md#versions) and `tools/host_versions.py` hold them. Use fixed versions for lockfiles, containers and generated files, where the result must be the same each time. A command that a skill or the user documentation names starts with `host_versions.use_environment()`, and a test checks this.

Run these commands from the repository root:

```sh
python3 -B skills/python-modular-architecture/scripts/audit_python_architecture.py --root . --max-lines 1200 --check
python3 -B tools/run_tests.py
python3 -B tools/run_tests.py --e2e
```

- `tests/test_*` needs no browser, no Codex and no Figma. `tests/e2e_*` starts a real Chrome or Codex. Give a new test the prefix that fits. To run one file, add its name: `python3 -B tools/run_tests.py test_graph.py`.
- Add a test only when it fails for a mistake that no other test finds.

- `tools/test_env.py` gives each command a temporary XDG configuration folder (mode 0700) and removes it afterwards. Use it for local reproductions and probes too. To test permanent registration, use a synthetic workspace and registry inside it.
- `run_tests.py`, `maintenance.py verify` and `graph_governance.py verify` isolate their own test processes.
- Check the exit code and the skip reasons of each command. A pipe shows only the exit code of its last command.
- If a shell alias gets in the way, use `command grep` or call `python3 -B` from the virtual environment.
- A clean clone does not hold the regression layouts of external campaigns or native readbacks supplied by an operator. To run those optional checks, set `FIGMA_DRAFT_LIVE_MANIFEST` and `FIGMA_DRAFT_LIVE_READBACK` to draft files that you may use.
- Keep evidence, output, reference ZIPs, extracted folders and captures outside the repository. The leak check rejects them.

Follow the [python-modular-architecture](skills/python-modular-architecture/SKILL.md) rules: flat sibling modules in `tools/`, at most `1,200` lines per file, no circular imports, and the functions named in `graphDecoding` stay top-level functions.

When you add a library or change its version, update the [OSS inventory](docs/oss-inventory.md#update). Commit `panel-ui/package-lock.json` and `docs/site/package-lock.json`. Every address in them must be on `registry.npmjs.org`. Do not commit pnpm, Yarn or Bun lock files. The root has no `package.json`. For a company registry, see [Node, Python and company npm](docs/installation.md#environment), and keep credentials out of the repository.

<a id="coverage"></a>

### Test coverage

Python code in `tools/` and `skills/` keeps these levels. Measure them yourself when you need to. `tools/check.py` does not run coverage, and `requirements-optional.txt` does not include it.

| Scope | Lines | Branches |
|---|---|---|
| Total | 90% or more | 82% or more |
| Each module | 80% or more | - |
| `design_craft`, `design_kit*`, `design_lint*`, `design_ops*`, `design_pattern*`, `design_preview*`, `plugin_startup`, `startup_host_adapter` | 95% or more | - |

Install `coverage` 7.13 or later in the test environment and run this from the repository root. It also measures subprocesses and writes its results outside the repository.

```sh
out="$(mktemp -d)"
cat > "$out/rc" <<EOF
[run]
branch = True
parallel = True
sigterm = True
patch = subprocess
source = $PWD/tools,$PWD/skills
data_file = $out/data
EOF
run() { python3 -B tools/test_env.py python3 -B -m coverage run --rcfile="$out/rc" "$@"; }
run tools/run_tests.py
run tools/run_tests.py --e2e
python3 -m coverage combine -q --rcfile="$out/rc"
python3 -m coverage json -q --rcfile="$out/rc" -o "$out/coverage.json"
python3 - "$out/coverage.json" <<'EOF'
import json, sys
data = json.load(open(sys.argv[1]))
print('total lines {percent_statements_covered:.1f}% branches {percent_branches_covered:.1f}%'.format(**data['totals']))
for name, file in sorted(data['files'].items(), key=lambda item: item[1]['summary']['percent_statements_covered']):
    if file['summary']['percent_statements_covered'] < 95:
        print('{:.1f}% {} missing lines {}'.format(file['summary']['percent_statements_covered'], name, file['missing_lines']))
EOF
```

Coverage loads extra modules, so one or two lazy-loading checks in `tests/test_command_startup.py` can fail under it. They pass without coverage. Do not write a test that only calls code to raise the number. Assert a result or a refusal, and delete code that cannot be reached.

### Evidence

Run the profile for your change in [maintenance verification](docs/maintenance-verification.md), and start the PR description with the results. For a panel or its contracts, run the [panel graph check](docs/maintenance-verification.md#verify-the-figma-panel-graph) against the base commit. A PR that changes a check, an exception or generator settings describes the case that reproduced the failure.

Delete temporary logs, captures, archives and backups once you have the result. See [clean up verification output](docs/maintenance-verification.md#clean-up-verification-output).

<a id="publish-guard"></a>

## Leak check before publishing

`tools/publish_guard.py` looks for personal absolute paths, tokens and keys, private terms and internal record paths in tracked files and build output. It also checks the author and committer email of each commit to push, and the account that pushes.

Turn it on once per clone with `git config core.hooksPath .githooks`. `pre-commit` checks the tree. `pre-push` checks the push account, every pushed commit, and the message and tagger of annotated tags. A finding stops the commit or push. Then `pre-push` runs [every check](#end-to-end-tests). `tools/test_env.py` warns when the hooks are off.

```sh
python3 -B tools/publish_guard.py tree                       # the tree before a commit
python3 -B tools/publish_guard.py commits origin/main..HEAD   # commits not pushed yet
```

- **Everywhere:** personal paths and tokens are checked, also in a ZIP folder without Git. Text in UTF-16 or UTF-32, such as PowerShell redirect output, is read as well.
- **Maintainers only:** emails, private terms, internal record paths, the push account and the hooks warning apply only to a github.com repository listed in [.github/push-accounts.json](.github/push-accounts.json). Forks, mirrors, other Git hosts and copies without a remote skip them.
- **Private terms** are never written in the repository. List them one per line in `~/.config/draftmaru/guard-terms`, or in the environment variable `PUBLISH_GUARD_TERMS`. Without either, this check is skipped.
- **Commit emails** must be the noreply address of the current `gh` account or an address you added with `git config --local --add draftmaru.allowedEmail ADDRESS`.
- **Pushes** are allowed for the owner of the target repository, a member of the owning organization, or an account listed for that repository in `.github/push-accounts.json`. Add one with `python3 -B tools/publish_guard.py accounts add OWNER/REPO LOGIN`. If the push stops because `gh` is missing or signed out, run `gh auth login` and push again. Pushes to unlisted repositories do not need `gh`.
- **Intended exceptions**, such as synthetic test values, go in `tools/publish-guard-allow.json` by file and line.

<a id="end-to-end-tests"></a>

## Every check before a push

No CI service checks this repository. One command runs every check on your computer:

```sh
python3 -B tools/check.py         # the last commit
python3 -B tools/check.py --app   # only the example app
```

It checks the commit in a clean temporary copy, so changes that you have not committed do not count. It looks for leaks, compares the generated files, versions and manifests, checks the code boundaries and the panel graph, runs `tests/test_*` and `tests/e2e_*`, and builds the release ZIP. It compares with the point where the branch left `origin/main`, or with the release before a commit that is in `origin/main` already. This takes a few minutes. The first run also downloads the Python packages and TypeScript to `~/.cache/draftmaru/check`, which you can delete at any time.

The `pre-push` hook runs the same checks for each branch that you push.

- A failed check stops the push. A test that cannot run, because Chrome, Codex or Claude Code is missing, stops it too.
- Content that passed is not checked again with the same base, steps and versions of Python and Node, for example when you push the same commit to `main` after a PR. Tags and deleted branches need no check.
- The steps come from the `tools/check.py` of your checkout, so check out the branch that you push.
- A commit that changes `apps/little-hands` or `tools/check.py` also needs Docker. The app tests run against the MySQL version of the app, and the image is built for `linux/amd64`.
- `git push --no-verify`, a clone without the hooks and an edit on the GitHub website skip the hook. For this reason, a [release](#versions-and-github-releases) needs its own run.
- A PR from another person arrives unchecked. Read the diff first, because the checks run its code on your computer. Then fetch it, and before you merge run `python3 -B tools/publish_guard.py commits origin/main..COMMIT`, which also reads earlier commits and messages. If you set `draftmaru.allowedEmail`, it reports the address of the contributor, which is expected. Then run `python3 -B tools/check.py COMMIT`.
- The checks cover only your operating system and your versions of Python and Node, which the first line shows. Nothing runs them on Linux or [Windows](docs/maintenance-verification.md#windows) for you.

<a id="claude-evals"></a>

### Claude Code: evals and the plugin directory

`evals/` checks whether the skills change what Claude does. Each case runs with and without the plugin. The runs use your Claude plan, so no hook starts them. Run them after you change a skill description or a core rule:

```sh
claude plugin eval . --no-publish --runs 3 -j 5 --max-cost-usd 10
```

Before you submit to Anthropic's plugin directory, `python3 -B tools/run_tests.py e2e_claude_plugin.py` runs its local checks on the files that Git would hold. The directory also [holds a version for a reviewer](https://claude.com/docs/plugins/pre-submission-checklist) when it has more than 512 files or a text file over 256 KiB. This repository has both, so expect that hold.

<a id="manifests"></a>

## Manifests

To change the version, use [`tools/set_version.py`](#set-the-version). For other shared metadata, edit `plugin.json` and run `python3 -B tools/plugin_manifest.py --write`. It generates `.codex-plugin/plugin.json` and both files in `.claude-plugin/`, and copies the product name and category into the local entry of `.agents/plugins/marketplace.json`. It keeps the marketplace name and installation policy. Without arguments, it only reports differences. The marketplace name and the versions of independent packages belong to their owners.

## Versions and GitHub Releases

The original repository keeps its history as [its operating rules](GOVERNANCE.md) require. Never move or delete a tag, and never change the files of a published Release.

1. Raise the patch version for compatible fixes and documentation, and the minor version for compatible features. For a breaking change, describe the effect and the migration in the release notes. [Set the version](#set-the-version) with the tool. Its check must print `[]`.
2. Commit, then run `python3 -B tools/check.py` on the final commit. If you changed the setup or the server, also do the [check on Windows](docs/maintenance-verification.md#windows). Check the panel in a real Figma file. Test a first install: build the workshop example in a clean clone, up to the `manifest.json` for Figma. Check the target branch and the email that will be public.
3. Tag the `main` commit that passed with an annotated tag `vX.Y.Z`. Use its `CHANGELOG.md` entry as the Release text, and add the test scope and remaining limits. A changed build gets a new version.
4. Before you publish, check out the tag in a new isolated clone (`--no-local`, in a temporary folder) and build the ZIP and checksum outside the repository. ZIP entry times are in UTC, so the same commit and tools give the same SHA-256 in any time zone.

   ```sh
   TAG=vX.Y.Z
   ASSET="draftmaru-plugin-${TAG#v}.zip"
   python3 -B tools/release_archive.py --ref "$TAG" --archive "../$ASSET"
   (cd .. && shasum -a 256 "$ASSET" > "$ASSET.sha256")
   ```

5. Create the list of changed files and the diff from the previous stable tag. People who use a ZIP without Git history read these to pick changes.

   ```sh
   PREV=$(git tag -l 'v*' | sort -V | grep -Fxv "$TAG" | tail -1)
   CHANGES="draftmaru-${PREV#v}-to-${TAG#v}"
   git diff --name-status "$PREV" "$TAG" > "../$CHANGES.files"
   git diff --binary "$PREV" "$TAG" > "../$CHANGES.diff"
   ```

6. Push only `main` and the tag. The hook checks the commit before it leaves your computer. Attach the ZIP, checksum, `.files` and `.diff` to the GitHub Release. Download the ZIP and checksum again and run `shasum -a 256 -c FILE.zip.sha256` (`sha256sum -c` on Linux). The code is under `draftmaru-plugin/` in the ZIP.

<a id="set-the-version"></a>

### Set the version

While you work, write your changes in `CHANGELOG.md` under `## Unreleased`. For the release, run:

```sh
python3 -B tools/set_version.py X.Y.Z
```

`plugin.json` owns the version. The tool brings every other place to it:

| Place | What happens |
|---|---|
| `plugin.json` | Gets the new version |
| `.codex-plugin/plugin.json`, `.claude-plugin/plugin.json` | Are generated again |
| `CHANGELOG.md` | `## Unreleased` becomes `## X.Y.Z · DATE` |
| `library/docs-site` | Is built again, because its footer shows the version and its links use the newest version in `CHANGELOG.md`. Before the release its links go to `main`. Install the site's packages first with `npm --prefix docs/site ci --ignore-scripts`. |

`python3 -B tools/set_version.py --check` lists the places that disagree and changes nothing. Do not change text that records history, such as "since 2.5.0" or "tested with 2.5.0". Users bring their own installs to the new version with [one command](docs/installation.md#updates).

<a id="changelog-format"></a>

### Changelog format

People who patch their own copy read `CHANGELOG.md` to decide what to take. Write each release like this. Before the release, the heading is `## Unreleased`.

```md
## X.Y.Z · YYYY-MM-DD

One or two sentences: what changed and why.

- Areas: those that apply, from plugin core · panel · startup check · skills · tools · library · docs · tests
- Changes: what changed and why, one item each
- If you patched your copy: moved or renamed files, changed setting formats and breaking changes, or "None"
```

<a id="downstream-customization"></a>

## Customize without changing the core

If you change only these places, updates from the original cause fewer conflicts.

- Plugin name, version and description, and the marketplace name: see [publish in your own marketplace](#publish-in-your-own-marketplace). The startup check uses the name in the installed manifest.
- Checks: change the steps in `tools/check.py`. The repository has no CI workflow. If you want one, run `tools/check.py` in it, on a machine with Chrome, Codex, Claude Code and the full Git history.
- Panel colors and spacing: edit the tokens in `library/panel-design/tokens.json` and run `node panel-ui/build.mjs`.
- Leak check: to use the maintainer checks in your repository, add `"OWNER/REPO": [...]` to `.github/push-accounts.json` and turn on the hooks.

## Issues and pull requests

What you contribute is licensed under the [MIT license](LICENSE) of this project. Contribute only what you have the right to license this way, and name the source and license of anything made by others. Parts of the code and documentation were written with AI coding tools. The commit messages name them.

Report a security problem as [SECURITY.md](SECURITY.md) says.

Give the step that failed (registration, import, read or verification), the version, the command, its exit code, and the expected and actual results. Do not attach account data, real file keys, invitation links, conversations or selection records to a public issue.

Before you send a PR to the original, run [the checks](#verify-a-change). A fork does not have to send issues or PRs to the original or pass its checks.

## Optional: prove which original release a copy came from

An organization that needs a machine check of this can follow [optional release verification](docs/release-lineage.md). Nothing else requires it.
