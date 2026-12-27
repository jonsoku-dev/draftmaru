# Draftmaru 4.4.5

When someone changes your page in the moment Draftmaru finishes an operation, Draftmaru now tells you. Before, it could report the changed value as applied. The [changelog](CHANGELOG.md) lists every change.

## Who should update

Update if more than one person works in your Figma files, or if you edit a file by hand while Draftmaru runs. If nobody touches the page during a run, the results stay the same.

Use the [one update command](docs/installation.md#updates), then reopen the panel in Figma when the setup page tells you. Your plans, plugin ID and workspace stay the same.

## What changes for you

At the end, an operation reads the page once more to report what it did. A person or another plugin can change a value during this read. These operations now compare the values that they wrote again after it:

- cleanup of an existing page (refactor)
- theme, and adoption of variables
- prototype flow
- platform review and component lab
- component families
- graph review board
- web page import

When one of these values is different, the operation fails and names the layer or the variable. It does not overwrite the value that the person set. Read the page again before the next edit.

What happens to the other edits of the run:

| Operation | After such a conflict |
| --- | --- |
| Prototype flow | It takes its other clicks and its new starting point back, and keeps the changed click. A run that added or changed no click and added no starting point leaves everything as it is. |
| Web page import | When only a prototype link or the starting point changed, everything stays. When someone changed or moved an imported frame, that frame stays, and the import removes the other frames, styles and variables that it created. |
| All others | Everything stays on the page. |

An edit that has nothing to do with the run, such as a moved frame or a new layer beside it, does not cause a conflict. The web import is the exception: it also fails when someone moves an imported frame.

Two more corrections:

- When a prototype flow is taken back, the starting point that it added now goes too, unless someone renamed it.
- A graph review board that stayed on the page is no longer reported as `rolled-back`.

## What was tested

Every check of the repository passes on the released commit: the unit tests, the browser tests, the tests with Codex and Claude Code, and the coverage limits. Most of them use a simulated Figma.

The operations were also tried in a real Figma Design file on macOS:

- **Nobody else edits:** theme, adoption, prototype flow, platform review, refactor, graph review board and web import reported no false conflict.
- **Someone edits during the last read:** theme, adoption, prototype flow, platform review, refactor and graph review board reported the conflict. The read is too short to hit by hand, so this was tried with a test copy that waits 3 seconds there. That wait is not in the release.

## Known limits

- For the web import, the component lab and component families, only tests with a simulated Figma show that the conflict is reported. In a real file, one try with the web import reported success, and it is not known whether the change came during the last read.
- One of seven tries with the graph review board gave no result within 120 seconds and ended as `uncertain`, although the board was drawn. The cause is not known. When this happens, read the page before you run it again.
- Placing assets does not have this check yet. A change that someone makes at the end of that run can still be reported as `ok`.
- A change that someone makes while an operation is still writing, or after its last check, is not covered.
- Nobody has run this version on a real Windows computer.
