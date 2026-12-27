# Draftmaru 4.4.3 handoff

Start with the [product constitution](CONSTITUTION.md). Codex and Claude Code handle decisions. The Figma Design panel shows the file, page, selection, and run state. The [feature registry](specs/README.md) identifies the canonical requirements and acceptance criteria.

## Local candidate

The base is `v4.4.2` at `8e9e397a`. Keep the following commits together. Use `git log --reverse --oneline v4.4.2..HEAD` to check the sequence.

| Task | Depends on | What to check |
| --- | --- | --- |
| A | 4.4.2 | `4a57bd62` adds the [benchmark](docs/model-benchmark.md) and corrects the skill discovery figures. The benchmark ran on 4.4.2. |
| B | A | `e2b217f5` and `55bdac98` document [exact edits](docs/guide.md#prepared-native-edit), explain refusals, and prepare the manifests and built-in documentation. |
| C | B | `e1110461` directs standalone text to canvas operations. Confirm that refusal leaves the workspace unchanged and that a scoped text edit prepares. |
| D | C | `8552b10d` checks each font once per text layer. A font that disappears before the next layer must stop the batch before any write. |
| E | D | The commit "Check the owner of a text again" makes an exact edit stop when its target moved to another main component, or changed, during the last reads. Try it in a disposable Design file: move the text while the edit runs. |
| F | E | Check the final commit, then review [the release notes](RELEASE_NOTES.md). Publication and installation require a separate decision. |

## Baseline and verification

| Check, at `55bdac98` unless a row names another commit | Observation |
| --- | --- |
| Interrupted check | The last recorded step built a ZIP. No suite result was recorded. |
| First complete attempt | 431 of 432 unit test files and 24 of 24 end-to-end files passed. A test clone could not locate the Git upload helper. Five coverage data files were unreadable. |
| System Git launcher | All 456 files passed. The coverage gate still failed. `tools/native_edit.py` had 14 untested lines against a limit of 10 plus 3 lines of tolerance. |
| Full stages at `1ccb48a4`, as Codex recorded them | 432 of 432 unit test files, 24 of 24 end-to-end files and the coverage gate passed in an isolated copy. This does not count for later commits. |
| `11ea485c` | All 432 unit test files and 24 end-to-end files passed, one at a time in a worktree, because the computer was short of memory. One unit test file passed only after the panel packages were there. No coverage was measured. |
| `f7019437` | It changes the message and the lost link in the conflict of a moved text. Only the 61 test files near it ran. |
| The commit after `f7019437` | It corrects the message for a text that moves and changes at the same time, and adds a test. When it was committed, no test had run on it, not even the new one, and the hash in the API baseline had been replaced without the generator. See [Checks at `757a290c`](#checks-at-757a290c) for the four later runs. The full `tools/check.py` with the coverage gate is still open. |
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

Before the next test, look at the computer again. During these checks the memory pressure stayed at the warning level (yellow), and no new swap was written. Just before the last one, the one-minute load rose from 5.6 to 11.5 within 30 seconds. The cause is not known. Start only when:

- the commit is the expected one, the worktree has no changes, and no other heavy test runs
- two samples 30 seconds apart show a pressure of yellow or better, no new swap writes and a stable amount of free memory
- the load is not rising, or the cause of the rise is known

## Open work

These operations also read the page after their last write and then report success without another check. A change that someone makes during this read is reported as applied. All of them are older than 4.4.3.

| Operation | Where | Seen |
| --- | --- | --- |
| Refactor | The end of `nativeRefactorRun` in `figma-bridge/native_refactor.js` | In the test harness |
| Theme, adoption, prototype flow | `finish` in `runNativeEdit`, `figma-bridge/native_edit.js` | Theme in the test harness, the others by reading the code |
| Component families | The end of `nativeFamilyProvisionRun` in `figma-bridge/native_provision.js` | In the test harness |

Do not add the check of the page bindings to a variable edit after its last read. It would undo a correct edit when someone binds another variable in that moment.
