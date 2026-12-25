# Draftmaru for Figma Design

Draftmaru (드래프트마루, ドラフトマル) is a plugin for **Figma Design** that runs in Codex and Claude Code. You describe a screen in the chat. The AI drafts it, builds it in your Figma file as editable layers, and reads the real values back to check the result. It also writes screen specifications and keeps Figma, a design graph and web code in step.

- You talk, choose and approve in Codex or Claude Code. The documentation says Codex for both. [What differs in Claude Code](docs/guide.md#claude-code)
- In Figma you register **one Draftmaru plugin** and open it once per session. Its panel is a **passive viewer**: it shows the current file, page, selection and connection state.
- Computer Use and the official Figma MCP server are not needed. Draftmaru works through a private connection on your own computer.

## Quick start

You need Codex or Claude Code, Figma Desktop, Python 3.13 or newer, and macOS or Linux. [Windows works through WSL2](docs/installation.md#windows), which nobody has confirmed on a real computer yet.

In Claude Code, install the plugin with this line and ask Claude to connect Figma. The [Claude Code guide](docs/installation.md#method-claude-code) has the details.

```text
/plugin install draftmaru --marketplace jonsoku-dev/draftmaru
```

In Codex:

1. Run the [setup command](docs/installation.md#quick-setup) in a terminal:

   ```sh
   curl -fsSL https://raw.githubusercontent.com/jonsoku-dev/draftmaru/main/install.sh | sh
   ```

   It installs the plugin, prepares your workspace and starts the local server. A page in your browser shows what is connected, what to do next, and prompts for Codex if something is stuck.
2. When the page asks for it, import the plugin in Figma Desktop and open it. You do this once.
3. Start a new Codex chat, open **Draftmaru** in your Figma file, and [put a web page into it](docs/guide.md#import-page). Your own site is a good start:

   ```text
   $draftmaru Put https://example.com into the open file.
   ```

   The page becomes a frame with editable text, shapes and pictures. Codex asks you to allow a command outside of its sandbox, and once to close Draftmaru and open it again.
4. Ask for a screen of your own. For example:

   ```text
   $draftmaru Design a sign-up screen for a weekend pottery workshop, for desktop and mobile.
   Use the text styles and colors that already exist in this file.
   ```

You can also hand the whole setup to Codex with the [setup prompt](docs/installation.md#setup-prompt).

### All ways to install

| Method | Guide |
|---|---|
| Setup command, all steps in one | [Setup in one command](docs/installation.md#quick-setup) |
| GitHub marketplace | [Method A](docs/installation.md#method-marketplace) |
| GitHub marketplace with a fixed version | [Method B](docs/installation.md#method-pinned) |
| Local clone of this repository | [Method C](docs/installation.md#method-clone) |
| ZIP file | [Method D](docs/installation.md#method-zip) |
| Personal marketplace file | [Method E](docs/installation.md#method-personal) |
| Team catalog | [Method F](docs/installation.md#method-catalog) |
| Claude Code | [Method G](docs/installation.md#method-claude-code) |
| Antigravity | [Method H](docs/installation.md#method-other-hosts) |

After methods A to H, [connect Figma](docs/installation.md#register-workspace): with the same setup command, or step by step. To update everything later, see [updates](docs/installation.md#updates).

## Documentation

| Document | Read it to |
|---|---|
| [Installation](docs/installation.md) | Install, connect Figma, update, roll back, and fix setup problems |
| [Usage guide](docs/guide.md) | Create, review, edit, inspect and sync designs |
| [Changelog](CHANGELOG.md) | See what changed in each version |
| [Contributing](CONTRIBUTING.md) | Change the code, run the tests, or publish your own copy |
| [Specifications](specs/README.md) | Look up requirements and acceptance criteria |
| [Figma API coverage](library/figma-api/audit/report.md) | See what the audit found for 1,382 of the 1,392 public Plugin API members. The other 10 came after this report. |
| [Product constitution](CONSTITUTION.md) | See the product's scope and fixed rules |

The plugin also contains this documentation as a website. Ask Codex to "open the Draftmaru docs". It works offline.

## Before each task

Codex runs a [startup check](docs/installation.md#automatic-startup) before it works in Figma. An install from this repository must match the latest stable release. Copies from anywhere else are not compared with this repository, so you can change them freely.

The plugin **detects your profile automatically** from the current account, file and page. It does not ask for your plan or seat.

## Use it in your own project or marketplace

Companies and individuals may use, fork, rename, change, bundle, sell and redistribute Draftmaru. You need no permission from this project. Keep the license notices, and give your copy [your own name](CONTRIBUTING.md#names). See [use Draftmaru in your own fork, copy or marketplace](CONTRIBUTING.md#forks).

## Example app

[Little Hands Coffee Workshop](apps/little-hands/README.md) is a separate Django and MySQL booking app that was designed with Draftmaru. The plugin does not depend on it.

## Your output

The license of Draftmaru covers Draftmaru, not the designs, specifications and code that you create with it. Templates and helper files that it copies into your project stay under MIT and bring their license file. [PRIVACY.md](PRIVACY.md) describes what it reads, stores and sends.

## License

The project code is under the [MIT license](LICENSE). The [OSS inventory](docs/oss-inventory.md) lists every library and bundled work with its license.

Draftmaru includes two design skills by other authors:

- [Impeccable](https://github.com/pbakaus/impeccable) by Paul Bakaus, under [Apache-2.0](vendor/skills/impeccable/LICENSE). See the [notice](vendor/skills/impeccable/NOTICE.md).
- [design-taste-frontend](https://github.com/Leonxlnx/taste-skill) by Leonxlnx, under [MIT](vendor/skills/design-taste-frontend/LICENSE).

If you redistribute Draftmaru, keep [all license and notice files](docs/oss-inventory.md#keep-notices).

Draftmaru is an independent project. Figma, OpenAI and Anthropic do not make, sponsor or endorse it. Figma is a trademark of Figma, Inc. Codex is a product of OpenAI. Claude Code is a product of Anthropic. Other names belong to their owners.
