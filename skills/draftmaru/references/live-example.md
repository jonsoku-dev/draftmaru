# Local exercise: brief → graph → screen specification → code → change review

This exercise shows what the tools really do, and their limits, without Figma. Use Python 3 and Node.js 18 or later from the plugin root. Replace an output path if it already exists. The exercise does not change an existing project or the original example.

## 1. Run once and read the evidence

```sh
python3 -B tools/run_local.py --out /tmp/figma-flow-study-001
```

The input is the [bundled brief](../../../examples/idea-notes/brief.md). The runner copies the example to the new path and saves the check results. In the output root, read `run.json`, `ssot-check.json`, `manifest-001.json`, `rendered/screen-graph.md` and `trace.html`. `trace.html` is an offline view of relations and runs no checks. The screen specification is `screen-spec.md`, the code is in `app/` and the tests in `tests/`.

Expected result:

- The runner exits with `0`, and `run.json` has the checks and commands that really ran.
- `validate --strict-local` of the graph passes: every declared requirement links to a screen and an acceptance criterion, and the code and test nodes have the required status.
- The Node tests pass. This covers only behavior checked on the test stand-ins.
- `ssot-check.json` is current for the local scope with exit code `0`: the registered files match the snapshot.

If it fails, do not reuse the same output path; find the cause in the saved results. Passing tests do not verify real IndexedDB, layout or browser input. The runner also checks that the past observation in the bundled `evidence/browser.json` matches the app hash, but it does not open a browser. Record current browser evidence in the next step.

Find the screen IDs of the specification in the graph. Follow the paths requirement → screen → code and requirement → acceptance → test. Compare each acceptance criterion of the brief with these paths yourself.

## 2. Check in a real browser

In the output folder, run `python3 -m http.server 8765 --bind 127.0.0.1 --directory app`, and open the address with an approved browser tool. Use another port if this one is busy. Check the empty list, the error and focus for a blank title, a valid save, the list after a reload, search by title and content with no result, and cancel. Check desktop, a narrow width and the keyboard, and record console errors and results in a separate file. Record several tabs or a failed save as verified only if you really checked them. Storage belongs to a browser origin, so use a new origin for the exercise and do not delete existing user data.

## 3. Make an intended change and look at stale

First keep the graph that matches the first manifest, and make a check result before the change. Do this right after step 1, before you edit the graph.

```sh
python3 - <<'PY_SAVE'
import shutil
shutil.copyfile('/tmp/figma-flow-study-001/graph.json', '/tmp/figma-flow-study-001/baseline-graph.json')
PY_SAVE
python3 -B tools/check_project.py /tmp/figma-flow-study-001/manifest-001.json --previous-graph /tmp/figma-flow-study-001/baseline-graph.json --intent inspect --out /tmp/figma-flow-before
```

The exit code before the change is `0`. Now add **a text clarification that changes no behavior** to the output copy only. A changed file hash makes the state stale; it does not decide whether the product behavior changed.

```sh
python3 - <<'PY_EDIT'
import json
from pathlib import Path
p = Path('/tmp/figma-flow-study-001/graph.json')
g = json.loads(p.read_text())
n = next(n for n in g['nodes'] if n['id'] == 'REQ-001')
n['detail'] = 'Exercise: describes the personal idea list and its empty state.'
p.write_text(json.dumps(g, ensure_ascii=False, indent=2) + '\n')
PY_EDIT
python3 -B tools/check_project.py /tmp/figma-flow-study-001/manifest-001.json --previous-graph /tmp/figma-flow-study-001/baseline-graph.json --intent inspect --out /tmp/figma-flow-after
```

The expected exit code is **2**. In `/tmp/figma-flow-after/summary.json`, see that the relationship check passes while freshness changed. In `graph-diff.html`, see `detail` of `REQ-001` before and after. In `trace.html`, select an affected code or test node and follow the declared dependency path; only declared paths are shown. `review_target_sha256` and `review_affected_ids` in `check.json` are the exact target of the next review. Without the previous graph, the report says that an exact field comparison is not possible. A wrong previous graph is refused with a hash mismatch. A new snapshot alone does not clear stale.

<a id="4-resume-after-a-real-review"></a>

## 4. Resume after a real review

Compare the added text in the brief or graph with the screen specification and the code, decide whether behavior changed, and run the tests again. In a separate file, record the real review result, commands, exit codes and limits. Do not copy an example sentence as review evidence.

```sh
node --test --test-reporter=tap /tmp/figma-flow-study-001/tests/app.test.cjs > /tmp/figma-flow-study-001/evidence/node-tests.tap
python3 -B skills/draftmaru/scripts/graph.py validate /tmp/figma-flow-study-001/graph.json --strict-local
python3 -B skills/draftmaru/scripts/ssot.py check /tmp/figma-flow-study-001/manifest-001.json > /tmp/figma-flow-study-001/check-reviewed.json
```

Run the last check **after** you rewrite registered files such as test results, so that it pins the current state. Save the real review evidence as `/tmp/figma-flow-study-001/revalidation-002.md`, then make the exact review fields with this code.

```sh
python3 - <<'PY'
import hashlib, json
from pathlib import Path
r = Path('/tmp/figma-flow-study-001')
c = json.loads((r / 'check-reviewed.json').read_text())
assert (r / 'revalidation-002.md').is_file(), 'Write the real review evidence first'
review = {
    'previous_manifest_sha256': json.loads((r / 'manifest-001.json').read_text())['manifest_sha256'],
    'current_state_sha256': c['review_target_sha256'],
    'affected_ids': c['review_affected_ids'],
    'evidence': 'revalidation-002.md',
    'evidence_sha256': hashlib.sha256((r / 'revalidation-002.md').read_bytes()).hexdigest(),
    'review_note': 'Reviewed the effect of the clarified graph text and the linked artifacts. See evidence for scope and results.'
}
(r / 'review-002.json').write_text(json.dumps(review, ensure_ascii=False, indent=2) + '\n')
PY
python3 -B skills/draftmaru/scripts/ssot.py snapshot --brief /tmp/figma-flow-study-001/brief.md --graph /tmp/figma-flow-study-001/graph.json --bindings /tmp/figma-flow-study-001/bindings.json --previous /tmp/figma-flow-study-001/manifest-001.json --review /tmp/figma-flow-study-001/review-002.json --out /tmp/figma-flow-study-001/manifest-002.json
python3 -B skills/draftmaru/scripts/ssot.py check /tmp/figma-flow-study-001/manifest-002.json
```

The expected result is a new manifest for the reviewed state and exit code `0` of the last check. The parent chain is kept. If a file changed after the review, do not expect success; check and review the new state. If you later change the review JSON or the evidence file, the check returns `2` with `changed_review_pins` and you cannot extend that chain. Keep the original record and write new review evidence in a separate file.

## Apply it to a new idea

The runner only reproduces the bundled example. For any other brief, the agent interprets it by the [local steps of the skill](../SKILL.md#routing-table) and writes the graph, specification, code and evidence. Apply the gate above and the local-only snapshot and check to the real files. The screen specification uses the same semantic IDs, and the bindings register the real sources and evidence.

If Figma is requested, add the [Figma workflow](figma-workflow.md) and collect evidence of real nodes, reactions and readbacks. Finishing this local exercise is not real use of Figma or acceptance of a whole product.

## 5. View features and screens of two projects together

Prepare `manifest-002.json` of the reviewed first project and a second exercise project. Here the same example is copied to another folder, so the IDs repeat. For real projects use manifests linked to their own briefs, code and evidence.

```sh
python3 -B tools/run_local.py --out /tmp/figma-flow-study-002
python3 -B tools/idea_catalog.py --project PersonalNotes /tmp/figma-flow-study-001/manifest-002.json --project WorkNotes /tmp/figma-flow-study-002/manifest-001.json --out /tmp/figma-flow-catalog-001
```

Open `/tmp/figma-flow-catalog-001/index.html`. Search for `검색` ("search"; the sample brief is in Korean), set the project filter to PersonalNotes, and set the type to screens. Clear the filters and see that `REQ-001` stays once for each project. Links on features and screens open the trace view of that project. `catalog.json`, `projects/001/summary.json` and `projects/002/summary.json` keep the results of each project apart. The declared status of a node and the freshness of registered files are different facts.

Next, add one line to `brief.md` of the second project and collect the same two manifests into a **new** output path. The first project must be current and the second stale, and the command returns `2`. The success of the first project does not cover the second. This does not run project tests or approve a review.

## Make the first baseline of your project

For a project without a manifest, prepare the real brief, graph, bindings and artifacts, then run this with your own paths.

```sh
python3 -B tools/check_project.py --init --brief /path/to/project/brief.md --graph /path/to/project/graph.json --bindings /path/to/project/bindings.json --out /tmp/my-first-baseline
python3 -B tools/check_project.py /tmp/my-first-baseline/manifest-001.json --previous-graph /tmp/my-first-baseline/baseline-graph.json --intent inspect --out /tmp/my-inspection-001
```

`--init` registers a prepared project that passes the strict-local check as local-only. It keeps `manifest-001.json`, `baseline-graph.json`, `check.json`, `summary.json` and `trace.html`. The exact bytes of the graph are pinned in the baseline hash, so do not edit the previous graph or replace it with the current one. If a review chain exists, continue it as in step 4. The default `--intent auto` treats a frontend or design_review project as new UI work and requires the current selection (`bindings.design_directions`); without it the exit code is 1 (`WAIT_SELECTION`). To only read the registered state use `--intent inspect`. For a real selection follow [direction and approval](direction-selection.md).

## Collect two ideas that are not implemented yet

```text
$draftmaru Turn each of these two ideas into its own graph and show them as one collection.
A: Neighborhood book swap: I want to list books and receive swap requests.
B: Personal workout log: I want to log workouts by date and see each week.
Link the requirements to proposed screens and mark assumed policies as proposals.
Do not record any implementation or tests, and make the collection with --idea.
```

The agent writes a structural graph with semantic IDs for each idea, and reviews the links between the text and the proposed screens. Then it collects them:

```sh
python3 -B tools/idea_catalog.py --idea BookSwap /path/to/draft-a/graph.json --idea WorkoutLog /path/to/draft-b/graph.json --out /tmp/figma-flow-drafts-001
```

A valid draft gives exit code `0` and shows as `기획 초안 · 구현/증거 미검증` (planning draft; implementation and evidence unverified). Success means only that the collection was made. A draft has no SSOT check and no implementation result, and each node counts as unverified. You can mix implemented projects (`--project`) and drafts (`--idea`). When the user asks for the implementation, follow [Apply it to a new idea](#apply-it-to-a-new-idea) to prepare the specification, code and evidence, then make the first baseline.
