# Draftmaru product constitution

**The product scope of Draftmaru is Figma Design.** The plugin makes screens and components that designers can edit and reuse. Planners and developers can trace the requirements, implementation and evidence of the same design.

This document applies only to the product that the original repository builds. A fork or ZIP copy may replace or delete it.

## When a feature is accepted

1. The specification names the target Design file or local design output, the editing or review task, and the acceptance criteria. For example, a designer changes the text of a button instance, a planner checks a state transition, and a developer compares the tokens and actual properties of the same component.
2. Record the relations between requirements, screens, components, states, code and observations in the canonical graph. The browser view, Design canvas, exports and reports derive from this graph.
3. Build repeated elements as editable main components and instances with a suitable layout. Keep the vectors, text, variables and styles that the source supports. When a raster image must replace something, record the source, the reason and an actual pixel comparison.
4. Accept web capture, local generators and checkers, prototypes and developer handoff when they are the input, output or evidence of a named Design task. The number of SDK declarations that nobody has observed is no reason to add a feature.
5. Verify a new feature in real use on its own path. Record the limits set by file permissions, the editor and the plan. Keep the source and the layers that the user edited.

## How the product works

The plugin detects the account, file, page and run mode automatically. It does not ask for the plan or seat.

Conversation, choice of work, approval of edits, results and error recovery happen in the conversation with the AI host. The hosts are Codex and Claude Code, on equal terms: a feature works in both, or its documentation names the difference. The registered Figma Design plugin relays requests in the current file and shows the file, page, selection and run state. The host fixes the scope to an exact file, page and work version, and compares the actual readback. The user opens the file and runs the registered plugin.

Web observation and local control must work without Computer Use and host hook permissions. A view that a host offers, such as the status pane in Claude Code, only shows the state. Nothing may depend on it. Evidence from inspecting a screen during development is separate from what a user must install.

<a id="canonical-release-lineage"></a>

## Original repository and release checks

Anyone may take Draftmaru as a fork, copy or ZIP, rename it, change it, bundle it, sell it and publish it in any marketplace. This needs no permission, no matching version and no proof of origin. The only license condition is to ship the MIT notice and the included third-party notices. The licenses [do not cover names](CONTRIBUTING.md#names). See [use Draftmaru in your own fork, copy or marketplace](CONTRIBUTING.md#forks).

The [startup check](docs/installation.md#automatic-startup) follows these rules:

1. **Every install.** Two enabled copies block. A Figma plugin that does not match the installed version blocks.
2. **Installed from anywhere other than the original.** This covers forks, ZIP copies, private repositories, other marketplaces, catalogs, the original registered with `--ref`, and hosts other than Codex. Files are not compared. Changed or added files, other versions, names and tags, and newer releases do not block. The result is `ready-unverified-source`, and nothing is updated. Only a missing file blocks, with `installed-files-missing`. Reinstall to fix it.
3. **Installed from the original.** The install must match the latest stable release. The highest three-number stable tag is the latest, and the files are compared with its commit. The check updates the install when that is safe. A local clone with its own changes is not overwritten. It runs with a notice. If the release source cannot be reached, rule 2 applies.
4. **The full release check is optional.** `--strict-source` or a snapshot marker from the distributor turns the notices of rule 2 into blocks and checks the lineage to the original. See [optional release verification](docs/release-lineage.md).
5. **Unreleased candidates of the original** run only from a commit fixed by a maintainer, in an isolated Codex and a development workspace. They do not count as a stable install or a release approval. See [original checkout and unreleased candidates](docs/installation.md#canonical-checkout).

While the check blocks, documentation and the allowed diagnosis, update and recovery commands still work. The [operating rules](GOVERNANCE.md) hold what only the maintainers of the original follow. The [startup specification](specs/startup-freshness/spec.md) holds the details of the check.

## Graph as single source of truth and code quality

[Graph SSoT and Code Quality Constitution 1.0.0](docs/graph-governance-constitution.md) was adopted on 2026-11-23. Record changes to its policy and automatic checks in the [panel graph](library/panel-design/governance.json) and the [verification procedure](docs/maintenance-verification.md#verify-the-figma-panel-graph). Acceptance of a feature, a run of the graph checks and a merge restriction on GitHub each need evidence from their own environment.

## Development limits

Shipped Figma plugins and widgets target `editorType: ["figma"]`. Do not build FigJam boards, Slides decks, Buzz documents, Make projects, Weave work or Sites publishing, and do not offer them through menus, aliases, generators or workarounds. Prototype presentation and playback checks inside a Design file are in scope. Do not add the official Figma MCP as a required dependency or an execution path.

Official types, licenses and pinned evidence of past releases may name other editors. They do not widen the scope or permissions. Do not add an out-of-scope request to the roadmap automatically. A change of product scope needs an explicit new direction from the owner. Update this constitution, the contract graph, the related checks and the specification in the same change.

[Specification and acceptance criteria](specs/design-specialization/spec.md) · [Contract graph](specs/design-specialization/graph.json)
