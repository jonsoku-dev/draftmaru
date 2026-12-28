# Draftmaru 4.5.0 handoff

Start with the [product constitution](CONSTITUTION.md). Codex and Claude Code handle decisions. The Figma Design panel shows the file, page, selection, and run state. The [feature registry](specs/README.md) identifies the canonical requirements and acceptance criteria.

## 4.5.0

4.5.0 is the last version from the first repository. Start with the [handover guide](docs/handover.md): it has the steps to make another repository the original, and the limits that remain with their reasons. Rules for later work:

- `CANONICAL_SLUG` in `tools/fork_release_policy.py` is the address of the original. Change it only with `tools/set_home.py`, which also changes the other places. `tests/test_set_home.py` checks the documents against it.
- In `figma-bridge/design_ops.js`, compare the page before an operation that only the undo of Figma takes back, and note the older values again after it. Otherwise the way back overwrites an edit of a person.
- Real Figma keeps the size of a side that hugs or fills when a variable is bound to it. `tests/helpers/fake_design_figma.cjs` now does the same.
- End a program and its children only with `end_group` in `tools/process_group.py`. On macOS one signal to the group can miss a child that starts in that moment.
- No `shortcut:` note is left in the code. When you leave a limit on purpose, name it there and in the [list of limits](docs/handover.md#limits).

### Real Figma, 4.5.0

On 2026-12-28 commit `11b3c0ef` ran in Figma Desktop on macOS, in a disposable Design file, with commands from a shell. The later commits change only documents, tests and the version.

| Case | Result |
| --- | --- |
| Width variable of 120 on an instance that hugged its content | 120 wide, the other side still hugs |
| Height variable of 50 on an instance that filled its parent | 50 high, the other side still fills |
| `text.ink` of a text in Inter 12 | Matches the picture |
| Batch with a changed opacity, a deleted instance and an error | Taken back by the undo of Figma. A `look` showed the page as before. |
| Edit by a person during such a batch | **Not tried.** The batch took 0.2 seconds. |

`tools/check.py` also ran on a clone after `tools/set_home.py Example-Org/draftmaru --private`. Nobody has tried a real private repository.

## 4.4.8

4.4.8 fixes what 4.4.7 left open. The [release notes](RELEASE_NOTES.md) have the limits. Rules for later work on it:

- The rules for a task that Figma has started are `AC-RELAY-RUNNING-TASK` and `AC-RELAY-RETRY-STATE` in the [relay specification](specs/codex-relay/spec.md).
- Only the late answer of the same claim may change a terminal state, only from `uncertain`, and only for a write that nobody has read back. `tests/test_operation_lifecycle_walks.py` checks this.
- Every layer that `code.js` or `direction_review.js` creates must go through `nativeDrew`. A layer that does not is taken for one of a person, and the page of a failed import then stays.
- `bindDeclaredComponentProperties` is also part of a recipe that has no `nativeDrew`.
- Call `nativeDrew` when the layer is created, not after a wait. Otherwise a layer that someone put inside meanwhile counts as drawn.
- Before a rollback removes a frame that the run made, call `nativeKeepOthers`. A rollback that runs earlier than the check of the page must do it too: the note board of the review did not, and lost a layer.

### Why Figma does not answer

On 2026-12-28 at 11:27 the screen of the Mac was locked. An import of 1,984 layers that started at 11:32 gave no answer within 120 seconds. This run says nothing about the life signs, because its panel was built before they were added. macOS had set the Figma process to priority 4, and its processor time then stood still. The same page needed 25 to 30 seconds before, also while other windows covered Figma.

This corrects 4.4.7, which named the size of the Figma page as a cause. A page with about 14,000 to 18,000 layers did not slow the imports. It is not proven that the screen was locked during the slow imports of 4.4.7.

### Real Figma

On 2026-12-28 these cases ran in Figma Desktop on macOS, in a disposable Design file. The commands ran from a shell, not from a conversation in Codex or Claude Code. The rows marked with a copy ran on a test copy that waits before its last read or fails on purpose. The copy is not in the release.

| Case | Code | Result |
| --- | --- | --- |
| Import of 4, 844 and 1,984 layers | `74761a67` | About 2, 9 and 20 seconds. With `--timeout 10`, the largest page succeeded in 17.7 seconds. |
| An answer that came 42 minutes late, after the screen was unlocked | server of `dca94e4a` or later | Settled as `ok` |
| `prepare` during an import | `74761a67` | Refused until the import had ended |
| Plugin started again 5 seconds after the start of an import | `74761a67` | `uncertain` after 22 seconds with the cause. One `read` settled it. |
| New frame moved during an import | copy | Success, and the new place stayed |
| Blend mode of the new frame changed during an import | copy | Reported with the name of the frame, and the change stayed |
| Web import fails, with a rectangle that someone drew in its frame | copy | The frame and the rectangle stayed |
| Direction review fails, with a rectangle in the note board and one in the palette | copy of `6a8bf3c0` | Both stayed at their place on the page. Before `6a8bf3c0`, the one in the note board was lost. |
| Component family fails, with a rectangle in the workbench | copy of `6a8bf3c0` | The rectangle stayed at its place, and the error named it |
| Direction review, component family twice, web import, exact edit of a font size | `6a8bf3c0` | Applied |

A failed design import was not tried, because `--kind import` needs a direction that a person really chose. It uses the same cleanup of the page as the review.

## 4.4.7

4.4.7 fixes the 11 defects of [issue 6](https://github.com/jonsoku-dev/draftmaru/issues/6). The [release notes](RELEASE_NOTES.md) have the limits. Rules for later work on it:

- An imported frame has the scene version 3, which leaves out its place on the page. Keep the rule for version 2 and for frames without a version.
- In `webApply`, look for the change of a person before the rollback. When a frame stays, its styles and variables must stay.
- `NO_REMOTE_CATALOG` in `tools/startup_host_adapter.py` goes with every start of Codex that only reads the plugin state. A fake Codex in a test must accept it.

### Real Figma, `15e61ce2`

On 2026-12-28 that commit was tried in Figma Desktop 126.12.8 on macOS, in a disposable Design file. The later commits of 4.4.7 change no file in `figma-bridge/`. The commands ran from a shell, not from a conversation in Codex or Claude Code. A second window with the released 4.4.6 made the edits.

| Case | Result |
| --- | --- |
| Import of 4, 363, 843 and 1,983 layers | Applied without a false conflict. The largest page took 27.3 seconds while the Figma page was nearly empty. |
| The largest page again, after its frame was moved | Applied in 26.0 seconds. The frame was used again and kept its new place. |
| Opacity of the new frame changed during an import of 363 layers | Reported as `rollback-conflict` with the name of the frame. The frame and the change stayed. |
| Blend mode or place changed during an import | **Not observed.** In six tries the edit came after the import had finished, or found no frame. Only the simulated tests prove these two. |
| No answer within 120 seconds | 5 of 14 imports ended as `uncertain`. The frame was in the file each time that this was checked, and a `read` with the same key settled all five. See [imports without an answer](#imports-without-an-answer). |

Not tried: a failed import with a layer that someone added, a failed design import or direction review, and the time of an import with 4.4.6 on an empty page.

### Imports without an answer

5 of 14 imports ended without an answer. Two of them ended because Figma started the plugin again after `figma_workspace.py prepare` had replaced its files, and one because Figma itself was restarted. The explanation that 4.4.7 gave for the others was wrong. See [why Figma does not answer](#why-figma-does-not-answer).

## 4.4.6

4.4.6 closes the gap of the asset placement that 4.4.5 left open, and fixes the token sync and the device overlay. The [release notes](RELEASE_NOTES.md) have the limits. Only simulated tests cover it, so try the three in a real Figma file with a second window.

In `figma-bridge/asset_place.js`, take every check of the layout before the first wait after a write, and note the written values there. From that moment on, an edit of another person must stay. In `figma-bridge/graph_token_sync.js`, nothing may wait between the last comparison and the marker.

## 4.4.5

4.4.5 closes the gaps that the open work of 4.4.4 listed, and the same gap in the web import. Its [release notes](https://github.com/jonsoku-dev/draftmaru/blob/v4.4.5/RELEASE_NOTES.md) have the limits. Each operation now notes what it wrote after its last write and compares it after its last read. When someone changed one of these values in between, the operation fails and names what changed, instead of reporting success. The shared code is `figma-bridge/native_last_read.js`. The tests are `tests/test_native_last_read.cjs` and the last tests of `tests/test_family_provision_runtime.cjs` and `tests/test_web_design.cjs`.

| Operation | After such a change |
| --- | --- |
| Refactor | Everything stays, because the way back would overwrite what the person just changed. The receipt keeps the `refactor` result, and `figma_refactor.py verify` lists the conflict. |
| Theme, adoption, platform review, component lab, graph review board, prototype links of a web import | Everything stays. |
| Component families | Everything stays. The status is `partial` instead of `rollback-conflict`. |
| Prototype flow | It takes its other clicks and its new starting point back, keeps the changed click, and has `applied: false`. A run that wrote nothing, or only took an orphan click away, has `applied: null` like the others. |

In 4.4.5 and 4.4.6, a frame of a web import that someone changed or moved failed an older scene check first, and `webRollback` removed the other new frames, styles and variables. 4.4.7 fixes this.

Rules for later work on it:

- Compare only what the operation wrote. Another edit in the same moment, such as a moved frame, a new layer beside it or a new mode, must still count as success. The tests have one such edit for each operation.
- Do not add the check of the page bindings to a variable edit after its last read. It would undo a correct edit when someone binds another variable in that moment.
- A change that someone makes while an operation is still writing is outside this check. Component families note their values only after the core has checked the workbench.
- In a refactor, the size of an instance does not count, because it follows from the layers around it. In a drawn component or instance, neither does a value that comes from a style or a variable that was there before: only the link to it counts. The values of the styles and variables that the run itself created do count.

### Real Figma, `d4d76481`

`tools/check.py` passed on `d4d76481` as one run: 14 light checks, 433 of 433 unit test files, 24 of 24 end-to-end files, and coverage of 91.4 % for Python and 85.7 % for JavaScript.

On 2026-12-27 that commit was then tried in Figma Desktop on macOS, in a disposable Design file. The commands ran from a shell, not from a conversation in Codex or Claude Code.

Without a change by someone else, no operation reported a false conflict: prototype flow, adoption, theme, graph review board, platform review and refactor. These six ran on `d4d76481`. The web import ran on the test copy below, with three pages of up to 1,851 layers.

For a change during the last read, a second Figma window with the released 4.4.4 changed a value while the operation ran. On `d4d76481` itself, 16 tries with the theme never hit that moment, because the read is too short on a small page. The next table therefore comes from a test copy that waits 3 seconds in the page read. The copy is not in the release, and its checks were the same.

| Operation | Result with the test copy |
| --- | --- |
| Theme, prototype flow, platform review, refactor | The change was reported as a conflict. |
| Adoption | Reported as a conflict. In an earlier try the change probably came before the last read, and the run reported success. |
| Graph review board | Reported as a conflict in 6 of 7 tries. The first try gave no result within 120 seconds, so the control server marked it `uncertain`. The board was drawn. The cause is not known, and it did not happen again. |
| Web import | **Not observed.** In the one try the change was not reported, and the import reported success. It is not known whether the change came during the last read. |

After these tries, a refactor also stopped comparing a corner radius, a stroke weight and a font that an existing variable gives. Only `tests/test_native_last_read.cjs` covers that.

Not tried in a real file: component lab and component families. Only the simulated tests prove the check for them and for the web import.

## 4.4.4

4.4.4 changes only the picture layer of the device comparison, in `tools/device_diff_imaging.py`. It scores equal tiles once. Its [release notes](https://github.com/jonsoku-dev/draftmaru/blob/v4.4.4/RELEASE_NOTES.md) have the figures and the limits. Rules for later work on it:

- The result must stay equal to the plain count in `tests/test_design_device_diff.py`, with and without Pillow.
- Measure a pair where only a narrow vertical strip changed, such as a scroll bar. The first version was up to 2.2 times slower there, and the other pairs did not show it.
- Go and Rust helpers were compared on the local branch `research/port-tiles-8e9e397a` and not taken. On the measured pairs they save at most about 0.12 s per comparison (390 × 844 pixels), and they need a binary for each system. Do not merge that branch, because a release packs the whole Git tree.
- Not verified: a screenshot of a real device, a picture from a real Figma file, and Windows.

Everything below up to [resources and cleanup](#resources-and-cleanup) is the record of 4.4.3, which was released on 2026-12-27.

## 4.4.3 candidate

The base is `v4.4.2` at `8e9e397a`. Keep the following commits together. Use `git log --reverse --oneline v4.4.2..v4.4.3` to check the sequence.

| Task | Depends on | What to check |
| --- | --- | --- |
| A | 4.4.2 | `4a57bd62` adds the [benchmark](docs/model-benchmark.md) and corrects the skill discovery figures. The benchmark ran on 4.4.2. |
| B | A | `e2b217f5` and `55bdac98` document [exact edits](docs/guide.md#prepared-native-edit), explain refusals, and prepare the manifests and built-in documentation. |
| C | B | `e1110461` directs standalone text to canvas operations. Confirm that refusal leaves the workspace unchanged and that a scoped text edit prepares. |
| D | C | `8552b10d` checks each font once per text layer. A font that disappears before the next layer must stop the batch before any write. |
| E | D | The commit "Check the owner of a text again" makes an exact edit stop when its target moved to another main component, or changed, during the last reads. Try it in a disposable Design file: move the text while the edit runs. |
| F | E | Check the final commit, then review [the release notes](https://github.com/jonsoku-dev/draftmaru/blob/v4.4.3/RELEASE_NOTES.md). The user asked for the push on 2026-12-27. Installation is a separate decision. |

## Baseline and verification

| Check, at `55bdac98` unless a row names another commit | Observation |
| --- | --- |
| Interrupted check | The last recorded step built a ZIP. No suite result was recorded. |
| First complete attempt | 431 of 432 unit test files and 24 of 24 end-to-end files passed. A test clone could not locate the Git upload helper. Five coverage data files were unreadable. |
| System Git launcher | All 456 files passed. The coverage gate still failed. `tools/native_edit.py` had 14 untested lines against a limit of 10 plus 3 lines of tolerance. |
| Full stages at `1ccb48a4`, as Codex recorded them | 432 of 432 unit test files, 24 of 24 end-to-end files and the coverage gate passed in an isolated copy. This does not count for later commits. |
| `11ea485c` | All 432 unit test files and 24 end-to-end files passed, one at a time in a worktree, because the computer was short of memory. One unit test file passed only after the panel packages were there. No coverage was measured. |
| `f7019437` | It changes the message and the lost link in the conflict of a moved text. Only the 61 test files near it ran. |
| The commit after `f7019437` | It corrects the message for a text that moves and changes at the same time, and adds a test. When it was committed, no test had run on it, not even the new one, and the hash in the API baseline had been replaced without the generator. See [Checks at `757a290c`](#checks-at-757a290c) for the four later runs. For the full set of test files, see [Checks at `956eb92a`](#checks-at-956eb92a). |
| Simulated only | The test of a change during the expert read calls the bridge directly. `tools/native_edit.py` refuses `include_expert_readback`, so no host can send that plan. No test here proves the path from a host to a real Figma file. |
| Additional architecture audit | The pre-existing device runner exceeds the 1,200-line limit. Its extraction is outside this patch. |

On an equipped development machine, run `python3 -B tools/check.py` from the candidate checkout. It prepares dependencies and removes its temporary checkout. See [the individual checks](CONTRIBUTING.md#every-check-before-a-push) when the environment restricts either operation.

For a live check, use a disposable Design file. With each host, change the font size of text inside a local main component, compare the readback, and confirm that a standalone text layer gets the alternative command. Verify the panel and both hosts separately from the automated [host checks](specs/design-specialization/spec.md#equal-hosts).

### Checks at `757a290c`

The four runs below used a clean worktree at `757a290c4cd52fbc5b2932ecfef14fb580826ff4` on 2026-12-27. They ran one at a time with a 60-second limit per run. This section was written after them, so a commit that contains it is not tested.

| Result logged (UTC) | Check | Result | Evidence |
| --- | --- | --- | --- |
| 00:27:41 | Only the case in `tests/test_native_edit.cjs` where text moves and changes at the same time | 1 of 1 test passed, none skipped | Exit code 0 in 0.25 s, about 156 MiB. |
| 00:29:06 | `tools/figma_api_inventory.py coverage --check-baseline` | Passed | Exit code 0 in 0.59 s, about 269 MiB, with `"baseline": "verified"`. It compares source text only. The baseline file did not change. |
| 00:31:36 | `tests/test_native_edit.cjs` | 25 of 25 tests passed, none skipped | Exit code 0 in 0.26 s, about 161 MiB. The 25 already include the case run at 00:27:41. |
| 00:34:22 | `tests/test_invariants_planners.cjs` | 7 of 7 tests passed, none skipped | Exit code 0 in 3.32 s, about 282 MiB. It has no text that moves. |

The memory is the highest sampled sum of all processes of the check, not an upper limit. Both test files use a simulated Figma API.

Not verified at `757a290c`:

- All other unit test files, the end-to-end files, the coverage gate and the full `tools/check.py`.
- A real Figma file, and the path from Codex and from Claude Code. These need their own check.

### Checks at `956eb92a`

This commit differs from `757a290c` only in this document. The checks ran in a clean worktree at `956eb92a80408f1c0785d983db73ba8a22fcb8a0` on 2026-12-27 and finished at 01:54 UTC. They use a simulated Figma. The commit that adds this section is not covered by them.

| Check | Result |
| --- | --- |
| 12 light checks: leaks, plugin manifests, version, code boundaries, skill dependencies, recipe helpers, both API lists, API baseline, panel graph, recipe bundle, release ZIP | Passed |
| Unit test files | 432 of 432 passed, no file skipped |
| End-to-end files | 24 of 24 passed, no file skipped |
| Coverage gate | Python 91.4 %, JavaScript 84.8 %, no file over its limit |

The files ran through a separate script, not as one run of `tools/check.py`. `tests/test_invariants_planners.cjs` ran without coverage, because it grew past 1.5 GiB with coverage. The coverage figures therefore leave out what only that file runs.

### Real Figma at `956eb92a`

These checks ran on 2026-12-27 from 02:06 to 02:18 UTC in Figma Desktop on macOS, in a disposable Design file. The candidate was installed apart from the released plugin, with the [maintainer procedure](docs/installation.md#canonical-checkout). The commands ran from a shell, not from a conversation in Codex or Claude Code.

| Case | Result |
| --- | --- |
| Font size of text in a local main component, 18 to 20 | Applied. The readback and a separate `look` show 20. |
| Left padding and corner radius of a main component | Applied and confirmed by a separate `look` |
| Exact edit of a standalone text | Refused. The message names `tools/design_ops.py run`, and the value did not change. |
| The command from that message, on the same text | Applied, 18 to 20 |
| Text moved to another main component before the write | Refused in three tries, and the value did not change |
| Text moved after the write, before the last check | **Not observed.** In five tries a second Figma window moved the text while the edit ran. Each time the readback was complete before the move arrived, so the edit correctly reported success. |

The last row is the case that `11ea485c` to `757a290c` change. Only the simulated tests prove it. The read gives other changes a chance to arrive only when it waits, for example for the bytes of an image that Draftmaru imported (`rasterAsset`). A page with many of those images is the next thing to try.

### Conversations in both hosts, at `69db817b`

`69db817b` adds only this document to `956eb92a`. `tools/check.py` passed on it as one run: 14 light checks, 432 of 432 unit test files, 24 of 24 end-to-end files, and coverage of 91.4 % for Python and 84.9 % for JavaScript.

On 2026-12-27 from 02:34 to 02:41 UTC, one conversation in Claude Code 2.1.348 and one in Codex CLI 0.180.0 did each task in a disposable Design file.

| Task | Claude Code | Codex |
| --- | --- | --- |
| Exact edit of text in a local main component, 18 to 24 | Passed | Passed |
| Exact edit of a standalone text, then the command that the refusal names, 18 to 22 | Passed | Passed |

A review after these conversations changed one message: a text that moves while a rollback restores its style is now reported as moved. That path ran in the test harness only.

Two earlier tries in Claude Code stopped before any edit, because the prompt did not explain the review mode:

- In review mode, `plugin_startup.py require` refuses a tool after `--` (`review-use-scoped-workspace-only`). Run it alone, then run the tools directly.
- Name the folder of the installed copy in the prompt. The model otherwise used the checkout around the test workspace, and the startup check blocked it (`development-checkout`).

Codex read the skill from `.agents/skills` in the test project, not from an installed plugin, because the separate Codex home has no sign-in.

Still not verified: a text that moves after the write in a real file, and an exact edit from a normally installed 4.4.3.

### Resources and cleanup

The earlier limits on memory pressure, swap, load and time per run no longer apply. The user removed them on 2026-12-27, because they stopped runs without need. Continue after a file that fails and collect the failures. Stop only when the commit or the worktree changes during a run.

For every test or build:

1. Before the start, write down the state of the computer. During the run, write down each process, port and container that you start.
2. After success, failure or cancellation, keep the logs and results that are needed.
3. Then stop and remove only what you clearly made and no longer need: temporary servers, browsers, workers, test containers, temporary files, and separate MCP servers that you started.
4. Keep shared or connected MCP servers, other sessions, databases, volumes and user files. Do not stop things in bulk, prune or restart. When the owner is unclear, leave it.
5. Check that the processes ended, and look at CPU, memory, swap and Docker again. Report briefly what you removed and what is left.

Put this section into every later handover.

## Open work

No known defect is open. These points are not proven in a real file or on a real computer:

- a design import and a refactor that fail while someone adds a layer, and a text that moves after the write of an exact edit
- the component lab, which needs a pinned source from outside
- an install from a private repository or from a repository with another address, and its updates
- an edit by a person during a batch that only the undo of Figma can take back
- Windows and Linux
