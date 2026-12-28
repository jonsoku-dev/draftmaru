# Draftmaru 4.5.0

This is the last version from this repository. An organization can now take Draftmaru over with one command. The simplifications that earlier versions left on purpose are gone where that was possible. The [changelog](CHANGELOG.md) lists every change.

## Who should update

Everyone. Later versions come from the organization that takes over, and this version explains how to do that.

Use the [one update command](docs/installation.md#updates), then reopen the panel in Figma when the setup page tells you. Your plans, plugin ID and workspace stay the same.

## What changes for you

**Handover**

- `tools/set_home.py OWNER/REPO` makes another repository the original. The [handover guide](docs/handover.md) has every step, also for a private repository.
- An install of this version keeps working when this repository is gone or private. It then gets no updates, and its startup check says so.

**Editing in Figma**

- When a batch fails after a step that only the undo of Figma can take back, an edit that someone made meanwhile stays.
- A variable for a width or height now changes the size also when the side hugged its content or filled its parent.

**Design check and preview**

- Slanted layers are compared by their real shape, and text by the letters that Figma drew. You get fewer false reports.
- A variable that points to another collection shows the value of the mode that is set for that collection.

**Captured pages**

- Several open dialogs and popovers lie in the right order.
- Plain buttons and fields of a dark page keep their dark colors.
- The page of a PDF has the right size when its box or rotation comes from the page tree.

**Live comparison**

- Any app can be compared with Figma when its elements have `data-element-id`.

**Generated apps and tests**

- After a time limit or an interruption, no program that was started goes on in the background.

## What was tested

Every check of the repository ran on the release commit: all test files, the tests with a real Chrome, Codex and Claude Code, and the coverage limits. The same checks ran on a copy after `tools/set_home.py` had set another address.

These cases ran in Figma Desktop on macOS, in a disposable file, with commands from a shell:

- A width variable of 120 made an instance that hugged its content 120 wide. A height variable of 50 made an instance that filled its parent 50 high.
- The place of the letters of a text matched its picture.
- A batch that deleted a layer and then failed left the page as it was before.

Only tests with a simulated Figma cover an edit that someone makes during such a batch, because it takes less than a second.

## Known limits

- The [handover guide](docs/handover.md#limits) lists the limits that stay, each with its reason.
- Figma has no lock for a page. A change that someone makes to a layer in the same moment in which Draftmaru writes it can be overwritten.
- Nobody has installed Draftmaru from a repository with another address on GitHub, or from a private one. The checks used a local copy.
- The component lab was not tried in a real file. Nobody has run this version on a real Windows or Linux computer.
