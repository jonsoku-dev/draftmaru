# Improvement loop

The loop finds defects in Draftmaru, fixes them, and stops when nothing is left that is worth a change. Codex and Claude Code follow the same steps. A single fix or refactoring uses the same gate, without the rounds.

## Gate for every change

```sh
python3 -B tools/check.py
```

It runs all tests and measures which lines they run. A file in [coverage-baseline.json](../tools/coverage-baseline.json) may not get more lines without a test, and a new file starts at zero. When you cover more lines, lower the baseline with `python3 -B tools/coverage_check.py --update`. See [test coverage](../CONTRIBUTING.md#coverage).

## What counts

Change code only for one of these:

1. **Behavior.** You ran something that a user or a host can do, and the result was wrong. A test fails because of it.
2. **Failure.** You caused an interruption, a race, a full disk or malformed input, and work was lost, the state stayed broken, or the message sent the user the wrong way. A test fails because of it.
3. **Less code.** The code gets at least ten lines shorter or clearly faster, and behaves the same. You measured the time or showed that nothing can reach the code. The tests that cover it pass before and after.

These do not count: style, names, comments, a guess that something could fail, protection against input that no caller can send, a new feature, and a test that only calls code to raise a number.

## Limits

Nobody does the following in a round. Such a finding is `deferred`, and the person who started the loop decides.

- Change the product scope in the [constitution](../CONSTITUTION.md), or remove something that the documentation offers.
- Break a saved format, a command or an option of an earlier release.
- Weaken a check, a limit, a baseline or a test so that something passes.
- Add a dependency.
- Use the network, a real Figma file, or the real settings and workspaces of the user. Run tests and probes in the [isolated test environment](../CONTRIBUTING.md#verify-a-change), and put output in a temporary folder.

## A round

`tools/improvement_loop.py` splits the code into areas, remembers what was read and found, and decides when the loop ends. Its state stays in `.draftmaru/improvement-loop/` and is not committed.

1. **Measure.** Commit your work. Run `python3 -B tools/coverage_check.py --json COVERAGE`.
2. **Plan.** `python3 -B tools/improvement_loop.py plan --coverage COVERAGE --out PLAN` writes the open areas with their files, the lines that no test runs, and what is known. It prints the arguments for the workflow. Each round looks first at one kind of finding: behavior, then failure, then less code.
3. **Find, fix, review.** In Claude Code, run the workflow [improvement-round](../.claude/workflows/improvement-round.js) with those arguments. In Codex, give each area to three agents one after the other, with the prompts of that file. The one who fixes reproduces the finding again, and the one who reviews tries to break the fix. Agents that fix work in their own worktrees.
4. **Merge.** Cherry-pick the commits with the outcome `fixed`. When two conflict, keep one and mark the other `dropped`.
5. **Gate.** Rebuild the generated files, run the coverage check and `python3 -B tools/maintenance.py check`. When a commit makes the gate fail, repair it once. If it fails again, revert it and mark it `dropped`.
6. **Record.** Save the result of the round as JSON and run `python3 -B tools/improvement_loop.py record RESULT`. It prints what comes next. Remove the worktrees and the `loop/` branches of the round.

| Decision | When | What to do |
|---|---|---|
| `continue` | An area is still open | Start the next round |
| `done` | In every area, each file was read since its last change, and two rounds in a row fixed nothing | [Finish](#finish) |
| `pause` | Two rounds in a row dropped at least as many fixes as they kept, or 12 rounds were not enough | Stop. Report what is open and ask how to go on. |

Also stop and ask when the gate fails on a commit from before the round, or when a fix needs one of the [limits](#limits).

## Finish

1. Run `python3 -B tools/check.py` on the last commit.
2. When the panel, the control server or the setup changed, try the change in a real Figma file.
3. Report the rounds, the fixes and every `deferred` finding from `python3 -B tools/improvement_loop.py status`.
4. Release only when the person asked for it, as [CONTRIBUTING.md](../CONTRIBUTING.md#versions-and-github-releases) says.
5. Before the next loop, run `python3 -B tools/improvement_loop.py reset`. It keeps what was rejected or deferred, so the next loop does not report it again.

## Start prompt

Give this to Codex or Claude Code in a checkout of this repository:

```text
Run the improvement loop in docs/improvement-loop.md on a new branch until tools/improvement_loop.py says done or pause. Do not ask between rounds. After each round, tell me in two or three sentences what was fixed and what comes next. At the end, finish as the document says and list the deferred findings. [Then release the next version and install it here.]
```
