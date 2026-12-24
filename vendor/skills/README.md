# Pinned design skill sources

Figma Flow packages these upstream files as explicit dependencies. `manifest.json` records each repository, commit, original subtree, license files and SHA-256 for every packaged file. The packaged skill files are copied without modification; repository license and notice files are placed beside them. These third-party files retain their own licenses, independently of Figma Flow's MIT license.

| ID | Source pin | License |
| --- | --- | --- |
| `impeccable` | [Impeccable 4.13.16](https://github.com/pbakaus/impeccable/tree/df119e726bdb4cb2d3a86a9c45b91eaaaabb5135/.agents/skills/impeccable) | [Apache-2.0](impeccable/LICENSE) and [upstream notices](impeccable/NOTICE.md) |
| `design-taste-frontend` | [Taste Skill](https://github.com/Leonxlnx/taste-skill/tree/3c7017d636c3a4aad378433ea6d0cfa6c921da4a/skills/taste-skill) | [MIT](design-taste-frontend/LICENSE) |

Only the text and references are packaged. The upstream `scripts/` and `agents/` directories of Impeccable are left out: Figma Flow never calls them, and Impeccable's launcher downloads and runs a native program that contacts `impeccable.style` (update check, telemetry). A step in the originals that runs `scripts/…`, `impeccable <command>` or `npx impeccable` is therefore unavailable; skip it and do not fetch the missing files. Their text does not override the host's approval or subagent rules. Figma Flow's own workflow and the current user's instructions govern which guidance and tools apply.

Two more Impeccable files are left out: `reference/ios.md` and `reference/android.md`. They summarize platform guidelines from another collection, and Figma Flow does not use them. Other files still link to them; skip those links.

Credits and limits for Impeccable:

- Its [NOTICE.md](impeccable/NOTICE.md) is the complete upstream file. The browser-extension fonts (OFL-1.1) and the consent rules (MPL-2.0) that it names are not packaged here.
- Impeccable started from Anthropic's [frontend-design](https://github.com/anthropics/skills/tree/main/skills/frontend-design) skill, which is under Apache-2.0.
- The ten usability heuristics in `reference/critique-rubric.md` are by Jakob Nielsen: [nngroup.com/articles/ten-usability-heuristics](https://www.nngroup.com/articles/ten-usability-heuristics/).

Impeccable uses the pristine official release that npm publishes as `latest`, not a `beta` one; unrelated customizations from a developer's global skill directory are not included. The music/video skill whose exact ID is `taste` is not a dependency.

Taste Skill stays at the last commit before its version 2. From version 2 on (reviewed up to `bada7b70eb0c0f0d59ebfeac5c3022d54646b0eb`), the skill deals and checks every design with Node scripts, and its current `SKILL.md` registers a `Stop` hook that runs `gate.mjs` from the user's home or project folder. Figma Flow packages no scripts and needs no host hooks, so the text alone would not work here.

At first use, validate this bundle with `python3 tools/skill_dependencies.py --check` from the plugin root. Validation reads the packaged files and does not download newer versions or modify the installation. Read only the references needed for the requested task. Personal setup files and writable caches stay outside this directory.

To update a dependency, choose an explicit upstream commit, review its changes and redistribution terms, copy its skill subtree without `scripts/`, `agents/` and the two left-out Impeccable references, plus the listed repository-level files, then regenerate that dependency's file hashes in `manifest.json`. Run the dependency, review and routing tests before changing the plugin version. Keep the source, license and application-scope changes visible in the release notes; do not rewrite old review evidence to make it match a new source.
