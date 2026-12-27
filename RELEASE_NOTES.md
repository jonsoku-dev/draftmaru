# Draftmaru 4.4.6

Draftmaru no longer hides or deletes what someone else changes while it places assets, syncs tokens or replaces a device overlay. The [changelog](CHANGELOG.md) lists every change.

## Who should update

Update if more than one person works in your Figma files, or if you edit a file by hand while Draftmaru runs.

Use the [one update command](docs/installation.md#updates), then reopen the panel in Figma when the setup page tells you. Your plans, plugin ID and workspace stay the same.

## What changes for you

**Placing assets**

- When someone changes a layer that the run has just placed, the run now fails and names the layer and the field. The item has the status `conflict`, and the change stays. Before, the item was reported as `ok`.
- An error no longer removes a placed layer that someone has edited. A neighbor that someone moves in the meantime is no error any more.
- When the open page changes in the middle of a batch, the receipt still lists which layers are already placed.

**Syncing tokens**

- A variable or a sync marker that someone changes during the last read is now reported as a conflict and stays. Before, the variable was reported as synced, and the marker was replaced.

**Device overlay**

- When Draftmaru replaces or clears the overlay, a layer that you put on it moves to the page and keeps its place. Before, it was deleted with the overlay.

After a conflict, look at the layer or read the page again before the next edit.

## What was tested

Every check of the repository passes on the released commit: the unit tests, the browser tests, the tests with Codex and Claude Code, and the coverage limits. Each correction has a test that failed before it.

## Known limits

- The corrections were tested with a simulated Figma only, not in a real Figma file.
- [Issue 6](https://github.com/jonsoku-dev/draftmaru/issues/6) lists 11 known defects that are not fixed yet. The most important one: when a web import fails because someone changed or moved one imported frame, it removes the other imported frames.
- The other [limits of 4.4.5](https://github.com/jonsoku-dev/draftmaru/blob/v4.4.5/RELEASE_NOTES.md#known-limits) still apply, except the one for placing assets.
- Nobody has run this version on a real Windows computer.
