# Draftmaru 4.4.8

A web import no longer gives up while Figma still works, and an answer that comes late still counts. This version fixes the limits that 4.4.7 named. The [changelog](CHANGELOG.md) lists every change.

## Who should update

Update if you import web pages into Figma, or if a task ever ended as `uncertain`.

Use the [one update command](docs/installation.md#updates), then reopen the panel in Figma when the setup page tells you. Your plans, plugin ID and workspace stay the same.

## What changes for you

**Long tasks**

- Draftmaru waits as long as Figma works on a task, up to one hour. Before, it stopped after 120 seconds.
- macOS almost stops Figma while the screen is locked. The wait can still end then, and the error says so. Unlock the screen and show Figma. When the answer arrives, the task is settled without another step.
- When Figma starts the plugin again in the middle of a task, you hear it at once and not after the full wait.

**Failed imports**

- A layer that you put inside a new frame stays. After a web import the frame stays with it. After a design import, a direction review, a component family or a refactor, the layer moves to the page and keeps its place.
- A component label with several styles gets all of them back.

**Captured pages**

- A capital letter no longer appears inside a word, an open dialog inside a web component is found on the back of a flip card, and an SVG picture without `.svg` in its address keeps its border.

## What was tested

Every check of the repository ran on the release commit: all test files, the tests with a real Chrome, Codex and Claude Code, and the coverage limits.

These cases ran in Figma Desktop on macOS, in a disposable file, with commands from a shell:

- Imports of 4, 844 and 1,984 layers took about 2, 9 and 20 seconds. One of 1,984 layers succeeded with a time limit of 10 seconds, because the wait goes on while Figma works.
- An import whose answer came 42 minutes late, after the screen was unlocked, was settled as successful.
- The plugin was started again during an import. The task ended with the cause as soon as the plugin reported again, and one `read` settled it.
- A second window changed the file during an import. A moved frame kept its new place, and a changed blend mode was reported and stayed.
- A web import, a direction review and a component family were made to fail in a test copy. Each time, the rectangle that someone had drawn inside a new frame stayed at its place.
- A direction review, a component family, a web import and an exact edit then ran normally with the released code.

Only tests with a simulated Figma cover a design import and a refactor that fail, and a result that the server did not take at the first try. The component lab was not tried in a real file.

## Known limits

- Figma has no lock for a page. A change that someone makes to a layer in the same moment in which Draftmaru writes it can be overwritten.
- When an import fails, a new frame that someone only moved is removed with the others, because the import is undone. A style or variable that nothing uses can stay, and the next import uses it again.
- An Android device with several languages gets only the first one back after a comparison. The result names the others.
- 4.4.6 and older versions see a frame that this version imported as edited, and keep it.
- Nobody has run this version on a real Windows or Linux computer.
