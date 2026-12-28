# Draftmaru 4.4.7

A web import no longer deletes your imported frames when someone changes or moves one of them, and every start in Codex is about 20 seconds faster with Codex 0.180.0. The [changelog](CHANGELOG.md) lists every change.

## Who should update

Update if you import web pages into Figma, or if you use Draftmaru in Codex.

Use the [one update command](docs/installation.md#updates), then reopen the panel in Figma when the setup page tells you. Your plans, plugin ID and workspace stay the same.

## What changes for you

**Importing web pages**

- When someone changes an imported frame while the import still reads the page, all new frames, styles and variables stay, and the error names the changed frame. Before, the other new frames were removed.
- You can move an imported frame at any time. The import no longer fails because of it, and importing the same page again uses the moved frame.
- A change to the blend mode, auto layout, size limits, grids or variable mode in that moment is now reported. Before, the import reported success.
- A frame that stays after a failed import keeps its variables and styles.

**Failed design imports and direction reviews**

- A layer that you put on the new page stays when the run fails, and the page stays with it.

**Start and setup**

- Codex 0.180.0 no longer downloads its remote plugin catalog at each start of Draftmaru.
- The setup and the update stop after 300 seconds when a codex command does not answer, and say so. Before, they waited without end.

## What was tested

Every check of the repository passes on the released commit: the unit tests, the browser tests, the tests with Codex and Claude Code, and the coverage limits.

The web import was also tried in a real Figma file on macOS, with pages of 4 to 1,983 layers. A second import after a frame was moved, and a change of the opacity during an import, worked as described above.

## Known limits

- **An import can end without an answer.** 5 of 14 tries in the real file ended as `uncertain` after 120 seconds. The usual causes were a Figma page that already held many imported layers, and Figma starting the plugin again just after the import had begun. 4.4.6 has the same limit: it needed 176 seconds for a page of 1,983 layers in that file. Import large pages into an empty Figma page. After `uncertain`, ask Draftmaru to read the page before you import it again.
- A change of the blend mode or the place during the import, and the failed design imports, were tested with a simulated Figma only.
- This version compares every new layer once more. How much time that adds on an empty page was not measured.
- 4.4.6 and older versions see a frame that this version imported as edited, and keep it.
- When an import fails for another reason, a frame that was only moved is removed with the other new frames.
- A layer that already has a Draftmaru mark, or that someone put inside a generated frame, is still removed with a failed import. A style or variable that nothing uses can stay.
- The other [limits of 4.4.5](https://github.com/jonsoku-dev/draftmaru/blob/v4.4.5/RELEASE_NOTES.md#known-limits) still apply, except those for placing assets and for moving an imported frame.
- Nobody has run this version on a real Windows computer.
