# Improvement loop

The loop finds defects in Draftmaru, fixes them, and improves itself on the way. It always ends: when nothing major is left, or at a fixed limit. Codex and Claude Code follow the same steps. A single fix or refactoring uses the same gate, without the rounds.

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

A finding is **major** when a user gets a wrong result, loses work, or is stuck without a message that helps. Everything else is **minor**. Minor findings are fixed too, but they do not keep the loop going.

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
3. **Find, fix, review.** In Claude Code, run the workflow [improvement-round](../.claude/workflows/improvement-round.js) with those arguments. In Codex, give each area to three agents one after the other, with the prompts of that file. The one who fixes reproduces the finding again, and the one who reviews tries to break the fix. A fix that breaks something gets one repair and a new reviewer. Agents that fix work in their own worktrees.
4. **Merge.** Cherry-pick the commits with the outcome `fixed`, each with its `repair`. Read the reasons of the dropped ones first: when a kept commit needs a dropped one, drop both. When two conflict, keep one and mark the other `dropped`.
5. **Gate.** Rebuild the generated files, run the coverage check and `python3 -B tools/maintenance.py check`. When a commit makes the gate fail, repair it once. If it fails again, revert it and mark it `dropped`.
6. **Record.** Save the result of the round as JSON and run `python3 -B tools/improvement_loop.py record RESULT`. It prints the decision, and signals about the loop itself. Remove the worktrees and the `loop/` branches of the round.
7. **Improve the loop.** Answer each signal: change the prompts, the areas or this document, commit that, and run `python3 -B tools/improvement_loop.py lesson TEXT` with what you changed, or why nothing had to change. `plan` refuses the next round before that.

| Signal | What it says |
|---|---|
| More than half of the findings were not real | The finders do not prove enough |
| A third or more of the fixes broke something | The fixers miss callers or formats |
| An area gave no result, or more than half of its unread files stayed unread | The area is too large for one agent |

## When it ends

The tool decides from the recorded rounds. Nobody ends a round early or calls the loop done by judgment.

| Decision | When | What to do |
|---|---|---|
| `continue` | None of the others | Start the next round |
| `done` | In every area, each file was read, and two rounds in a row found nothing major | [Finish](#finish) |
| `redesign` | 6 rounds were not enough, or two rounds in a row broke as much as they fixed, or two in a row gave no result for half of the areas | [Redesign the loop](#redesign) |
| `stopped` | The third attempt ended this way too | [Finish](#finish) with what is there, and report what is open |

Every retry has a limit, so the loop needs at most 3 attempts of 6 rounds:

- A finding whose fix was dropped twice becomes `deferred`.
- A commit that fails the gate is repaired once, then dropped.
- When the agents of a round give nothing new for two hours, stop them and resume the round once. After that, record the areas without a result as `failed`.
- When the gate fails on the commit from before the round, repair that first. It is not part of the round.

<a id="redesign"></a>

### Redesign the loop

Do not start the same loop again. Read the whole record of the attempt with `python3 -B tools/improvement_loop.py status`, and answer:

1. Which condition was not met, and in which areas? Were the last findings real and major?
2. Can the condition be met at all? A condition that depends on luck, on taste or on work outside a round cannot. Replace it with one that the tool can count.
3. What repeated? Look for the same finding, the same failed fix and the same unread files.
4. What do the areas, the prompts, the order of the steps and the limits have to be, if you design them again from these answers?

Commit the new design, then run `python3 -B tools/improvement_loop.py restart TEXT` with the cause and the change. It refuses when no file of the loop changed. The rounds start again, and what was rejected or deferred stays known.

A redesign may split areas, change prompts and replace a condition. It may not make "What counts" or the [limits](#limits) weaker, or call a major finding minor, only to end sooner. Say in the final report which conditions changed.

## Finish

1. Run `python3 -B tools/check.py` on the last commit.
2. When the panel, the control server or the setup changed, try the change in a real Figma file.
3. Report the rounds, the fixes and every `deferred` finding from `python3 -B tools/improvement_loop.py status`.
4. Release only when the person asked for it, as [CONTRIBUTING.md](../CONTRIBUTING.md#versions-and-github-releases) says.
5. Before the next loop, run `python3 -B tools/improvement_loop.py reset`. It keeps what was rejected or deferred, so the next loop does not report it again.

## Start prompt

Give this to Codex or Claude Code in a checkout of this repository:

```text
Run the improvement loop in docs/improvement-loop.md on a new branch until tools/improvement_loop.py says done or stopped. Do not ask between rounds. Improve the loop after each round, and redesign it when the tool says so. After each round, tell me in two or three sentences what was fixed, what changed in the loop and what comes next. At the end, finish as the document says and list the deferred findings. [Then release the next version and install it here.]
```
