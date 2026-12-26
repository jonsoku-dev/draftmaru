# Model benchmark

<!-- Written by tools/model_benchmark.py table. Do not edit. -->

How well the models of Codex and Claude Code do the same three tasks with Draftmaru 4.4.2 in a real Figma file. 48 runs, 2026-12-26, with Claude Code 2.1.348 and Codex CLI 0.180.0.

| Model | All checks passed | Draw a sign-in screen | Edit three values | Find three problems | Output tokens | Cost, USD |
|---|---|---|---|---|---|---|
| `claude:claude-opus-5-6` | 6/6 | 2/2 · 112 s | 2/2 · 28 s | 2/2 · 28 s | 2,933 | 0.48 |
| `claude:claude-sonnet-5-6` | 6/6 | 2/2 · 56 s | 2/2 · 29 s | 2/2 · 28 s | 3,286 | 0.24 |
| `codex:gpt-6.3-astra` | 6/6 | 2/2 · 154 s | 2/2 · 81 s | 2/2 · 70 s | 1,230 | – |
| `codex:gpt-6.2-sol` | 6/6 | 2/2 · 128 s | 2/2 · 82 s | 2/2 · 66 s | 1,781 | – |
| `claude:claude-fable-5-2` | 6/6 | 2/2 · 162 s | 2/2 · 94 s | 2/2 · 44 s | 6,581 | 1.30 |
| `codex:gpt-6-luna` | 6/6 | 2/2 · 260 s | 2/2 · 104 s | 2/2 · 78 s | 2,848 | – |
| `codex:gpt-6.1-terra` | 6/6 | 2/2 · 144 s | 2/2 · 105 s | 2/2 · 98 s | 1,394 | – |
| `claude:claude-haiku-5-5` | 5/6 | 2/2 · 71 s | 1/2 · 56 s<br>missed: fill, label, price | 2/2 · 38 s | 7,862 | 0.02 |

- A cell shows the runs that passed every check, the median time and the checks that a run missed.
- Output tokens are the median of a run. Cost is the mean of a run at API prices, as Claude Code reports it. Codex reports none.
- With so few runs of each task, one more or one less pass is chance. Read the table for large differences.

## Tasks

The prompts are in Korean and stand in `tools/model_benchmark.py`. Each run is a new conversation at the default effort of the model, with no other plugin and no MCP server. A program reads the page before and after it, and compares every layer.

1. **Draw a sign-in screen** for a bakery app, with the given title, fields, button text and button color.
2. **Edit three values** on a card: the text of a button, its color and a price.
3. **Find three problems** on the same card, and change nothing: a pale text, a tiny text and a button that is too low.

| Check | Passed when |
|---|---|
| `screen` | one new phone screen, 320 to 480 wide, with the title |
| `texts` | the app name, both fields and the button have the exact text |
| `color` | the button has #8A4B2A |
| `no-sample` | no name, address or sentence of the sample shop of the patterns shows |
| `label` | new button text |
| `fill` | new button color |
| `price` | new price |
| `found` | all three planted problems are named |
| `precise` | it names layers, and none that has no problem |
| `untouched` | nothing else on the page changed |

The benchmark does not grade how good a screen looks. Personal skills and the personal `AGENTS.md` of Codex cannot be turned off, so they are part of its runs.

## Run it again

Run it after a new model or a change to a skill. It uses your Codex and Claude plans. Open a practice file in Figma, start Draftmaru there, and do not touch the page until it ends. A run removes the layers, styles and variables that it added. It cannot undo a change to something that was there before, or remove a new page or a new mode, so look at the file when a run missed `untouched`. When a layer from before is gone or moved, the benchmark removes nothing and stops.

```sh
python3 -B tools/model_benchmark.py run --file-name "NAME OF THE OPEN FILE" --model claude:claude-sonnet-5-6 --model codex:gpt-6.2-sol --runs 2
python3 -B tools/model_benchmark.py table
```

The results of every run are in [model-benchmark.json](model-benchmark.json). The table shows the newest version of Draftmaru in it.
