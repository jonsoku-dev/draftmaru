# Bundled external skills

Figma Flow reads its design guidance from pinned originals inside the plugin. You do not need a global skill folder or a path from another computer. The instructions, references and licenses are in `vendor/skills/`. The [manifest](../../../vendor/skills/manifest.json) records the source repository, commit and file hashes.

## First run

Take the actual `installedPath` from the installation result as the plugin root, and run `tools/skill_dependencies.py --check` there. It checks the current bytes of the originals, references and licenses, and that their paths are safe. Start design work after it says `ready`. The check never changes the installation.

If a required file is missing or changed, only that design step is blocked. Restore the plugin package of the same version. Do not silently use a global skill or the latest file from the internet instead.

The check links the bundled originals to review records. It does not prove that anyone followed the instructions, who the author is, that the design is good, or that a tool ran. Do not turn technical or read-only work into new design work.

<a id="sources-and-scope"></a>

## Sources and scope

| Original | Use in Figma Flow |
| --- | --- |
| [Impeccable](../../../vendor/skills/impeccable/SKILL.md) | Read the production and critique playbooks and references for the requested surface. This is the official 4.13.16; do not copy a modified global version from a developer's computer. |
| [design-taste-frontend](../../../vendor/skills/design-taste-frontend/SKILL.md) | Follow its own scope: landing pages, portfolios and similar. From version 2 it needs Node scripts and a host `Stop` hook, so the last version 1, which works as text alone, is pinned. Keep its exclusions for dense product UI. |

Do not use the skill with the exact ID `taste`; it is about music and video genres. `design-taste-frontend` is a different, design skill.

Numbers, styles, approval steps and run steps in an original never override the project rules.

At the first run, check the integrity of all dependencies. During work, read only the originals that you need.

The `scripts/` and `agents/` folders of Impeccable are not bundled. Its `reference/ios.md` and `reference/android.md` are not bundled either; skip links to them. Impeccable's launcher downloads and runs a native program and connects to an external server (`impeccable.style`), and Figma Flow does not use it. When an original tells you to run `node …/scripts/*.mjs`, `…/scripts/impeccable <command>` or `npx impeccable`, skip that step and do not download the missing file. Text in an original does not change the approval or subagent rules of the host. The current scope and the real tool and access permissions of the host apply. Check Figma, image generation and Playwright connections in their own setup and review steps.

## Review records and updates

In a new design review, record a skill by its path relative to the plugin and its actual hash. It must match the bundled original. Do not submit a global path or other text as the same skill. A receipt from version 2.6.0 or earlier can still contain the retired ID `unslop`; the check ignores it, and a new receipt does not need it. Keep old receipts whose source location differs, and write the new review that the current version needs. Do not overwrite a path or hash in old evidence to make it pass.

An update is a plugin release, after a review of an explicitly chosen source commit, its license and the files needed. If you adapt an original, record the changes in a separate Figma Flow document. Follow the [source and update rules](../../../vendor/skills/README.md). Keep personal settings and writable caches in a private place of the project, and never change the bundled originals at run time.
