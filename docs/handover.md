# Hand Draftmaru over to an organization

This page is for the person who takes over Draftmaru for one organization. After the handover, the organization's repository is the original: installs are compared with its releases and updated from it. The first repository gets no more changes.

## Decide first

| Decision | What it changes |
| --- | --- |
| Transfer the repository, or start a new one | A transfer on GitHub keeps the releases, the issues and a redirect from the old address. A new repository gets only the Git history. |
| Visibility | In a private repository, each user needs Git access to it. The documents then use the GitHub CLI for the setup command. |
| Who may push and release | Members of the owning organization may push. Name others with `--accounts`. |
| License | The code is under the [MIT license](../LICENSE), and so are all copies that people already have. The organization can keep its later changes private without another license. Keep the notices of [other projects](oss-inventory.md). |

## Do it

1. Create the repository, or transfer this one. For a new one, push `main` and all tags. The startup check needs the tags.

   ```sh
   git push https://github.com/OWNER/REPO.git main --tags
   ```

2. In a new clone of it, install the packages of the documentation site and set the address. Leave `--private` out for a public repository.

   ```sh
   npm --prefix docs/site ci --ignore-scripts --no-audit --no-fund
   python3 -B tools/set_home.py OWNER/REPO --private --accounts LOGIN,LOGIN
   ```

3. Read the changes. Then adapt the rules of the first repository to yours: [operating rules](../GOVERNANCE.md), [security reports](../SECURITY.md) and [contributions](../CONTRIBUTING.md).
4. Turn on the hooks with `git config core.hooksPath .githooks`, commit, and run `python3 -B tools/check.py`.
5. Release a new version with the [release steps](../CONTRIBUTING.md#versions-and-github-releases). Only this version knows the new address.
6. On each computer, [remove the old install](installation.md#uninstall) and [install from the new address](installation.md#quick-setup). An older install still asks the first repository for updates. When it cannot reach that one, it goes on without updates and its startup check reports `source-unverified`.

The address must be on `github.com`. For another Git server, follow [private distribution](installation.md#private-distribution): people can install from there, but the plugin does not update itself.

## Where to continue

- [HANDOFF.md](../HANDOFF.md): the state of the last version, rules for later work and what was tried in a real Figma file.
- [Requirements and acceptance criteria](../specs/README.md), [product constitution](../CONSTITUTION.md) and [improvement loop](improvement-loop.md).
- [Checks and releases](../CONTRIBUTING.md). No CI service runs them. They run on the computer of the person who pushes.
- After a Figma, Codex or Claude Code update, run the end-to-end tests and try one edit in a disposable Design file. The tests use a simulated Figma, which can differ from the real one.

<a id="limits"></a>

## Limits that remain

Each of these stays because another program does not give the information, or because a fix would do more harm.

| Where | Limit | Why it stays |
| --- | --- | --- |
| Undo of a batch in Figma | Before an operation that only Figma can undo, the whole page is read. This can take seconds on a very large page. | The Plugin API does not say which changes the plugin made itself. |
| Publishing files | When another program keeps the old file open and writes into it later, that text is lost. | No system call reports such a write. |
| Device tests | A clock or an animation that moves right after a touch counts as an answer to it. | The device does not say what a touch caused. To wait before each touch would slow all tests down and still miss a clock that changes once a minute. |
| Web import | A side of a flip card that is seen almost edge-on can be shown or hidden wrongly when the page uses `perspective`. | The browser does not tell where the eye is. |
| Web import | Of several open popovers under a modal dialog, those keep the order of the page. | The browser does not tell the order of opening, and a click does not reach them. |
| Removing secrets from reports | A random string without a name, a known form or a known value stays. | A check of its randomness would also remove the digests and IDs that the reports need. |
| Design check | The width of a cut-off text and the letters per line are estimated from averages. | Figma gives plugins no metrics of a font. |

Not tried on a real computer or in a real file: see [open work](../HANDOFF.md#open-work).
