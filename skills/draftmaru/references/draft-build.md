# Build a local app from a draft and run affected tests

This document makes a new app from one draft of a catalog, and runs the related tests again after a change. The [graph contract](graph-contract.md) covers project registration and the review chain. Its evidence rules and those of the [run record](run-record.md) apply. Run the commands from the plugin root, and use an output folder that does not exist yet each time.

## 1. Set the inputs of the chosen draft

Set the catalog item, brief, graph, selection record and output paths of the chosen draft. The distribution does not contain files of other projects, so use real file paths. Output paths must not exist yet.

```sh
export CATALOG_JSON=/path/to/reviewed/catalog.json
export IDEA_LABEL='exact label of the chosen catalog item'
export IDEA_GRAPH=/path/to/selected/graph.json
export BRIEF_PATH=/path/to/selected/brief.md
export SELECTION_PATH=/path/to/current/selection.json
export BUILD_OUT=/path/to/new/build-output
export PREPARED_OUT=/path/to/new/prepared-output
export PROJECT_ROOT=/path/to/selected/project
export MANIFEST_PATH=/path/to/selected/project/current/manifest.json
export PREVIOUS_GRAPH=/path/to/selected/project/current/baseline-graph.json
export TEST_MAPPING=/path/to/selected/project/test-mapping.json
export INSPECTION_OUT=/path/to/new/inspection-output
export PLAN_OUT=/path/to/new/affected-test-plan
export TEST_RUN_OUT=/path/to/new/affected-test-run
```

Replace each `/path/to/...` with a real input or a new output path. Read the exact label from the catalog. Do not add user decisions that are not in the graph or the brief. If the brief allows only a planning draft, you can implement it only when the current user separately asks to make it an app. Keep the bytes of the brief and the draft IDs. An open question that changes the meaning of the product blocks only the work that depends on it.

Take the scope of screens from the screen IDs in the chosen graph. Do not add another catalog item or a new screen silently. For a change to an existing implementation, first check the project that the user chose and its review chain. Do not guess that a neighboring folder or the newest file is the existing implementation or the approved baseline.

## 2. Create it with a click

```sh
python3 -B tools/serve_ideas.py --catalog "$CATALOG_JSON" --idea "$IDEA_LABEL" --graph "$IDEA_GRAPH" --brief "$BRIEF_PATH" --selection "$SELECTION_PATH" --out "$BUILD_OUT"
```

`--selection` is the selection record of the draft that the real user chose ([direction and approval](direction-selection.md)). If it is missing, or its brief or graph differs, **`앱 만들기`** (Build app) stops with `409 WAIT_SELECTION`. Open the full address that the command prints, `http://127.0.0.1:PORT/RANDOM/` (the path is new each time, and the short address does not work), and press that button on the chosen draft. Unlike the static catalog, this server starts local Codex and test runs. One server run creates only the one given output. When you stop the server, a running build stops too. The page shows the initial, running, success or failure state; confirm the real result in the state, logs and check report of the output folder. If the input changes after the start or the output already exists, find the cause; do not hide the state under a new name. To only read, use the static `index.html` that `idea_catalog.py` makes.

## 3. Prepare, create and finish on the command line

`promote_idea.py` takes `--catalog`, `--idea`, `--graph`, `--brief` and `--out`. `--catalog-sha256`, `--graph-sha256` and `--brief-sha256` pin the exact bytes that the user reviewed. This example reads the current files and computes the hashes; do not copy a hash or a success result from elsewhere.

```sh
python3 - <<'PY'
from pathlib import Path
import hashlib
import os
import subprocess
import sys

paths = {
    'catalog': Path(os.environ['CATALOG_JSON']),
    'graph': Path(os.environ['IDEA_GRAPH']),
    'brief': Path(os.environ['BRIEF_PATH']),
}
argv = [sys.executable, '-B', 'tools/promote_idea.py', '--idea', os.environ['IDEA_LABEL'],
        '--out', os.environ['PREPARED_OUT'], '--prepare-only']
for key, path in paths.items():
    argv += ['--' + key, str(path), '--' + key + '-sha256',
             hashlib.sha256(path.read_bytes()).hexdigest()]
subprocess.run(argv, check=True)
PY
```

`--prepare-only` also writes instructions to build the app. If the user asked only for a design, or put the work on hold, it makes no output folder. If the user asked for both design and development, pass the verified record with `--selection` after [the design is approved](direction-selection.md#design-and-development-together). When allowed, it leaves copies of the brief, draft and catalog, plus the request and prompt. It does not mean that an app or test passed. The agent of the current session reads `promotion-prompt.md` and the pinned request in this new folder, completes the permitted app, specification, graph, bindings and tests, and then runs:

```sh
python3 -B tools/promote_idea.py --finish --out "$PREPARED_OUT" --selection "$SELECTION_PATH"
```

To check a new project that `--finish` accepted, set these values for that output.

```sh
export PROJECT_ROOT="$PREPARED_OUT"
export MANIFEST_PATH="$PROJECT_ROOT/admission/manifest-001.json"
export PREVIOUS_GRAPH="$PROJECT_ROOT/admission/baseline-graph.json"
export TEST_MAPPING="$PROJECT_ROOT/test-mapping.json"
```

To create everything automatically from the start, leave `--prepare-only` out of the same command. This needs a signed-in Codex CLI or Claude Code and also `--selection`. In a Claude Code session, or without `codex`, the tool runs `claude -p` in the Claude Code sandbox; otherwise it runs `codex exec`. `--finish` uses the original pinned request, so it takes only `--out` and `--selection`. Use `--intent technical`, set in the prepare step, only for technical work without a UI. Resolve a partial failure from the existing output and logs; do not overwrite the folder with a new generation.

## 4. Write the specification and evidence

Make the real artifacts in the prepared project in this order. The relationship and hash checks of the scripts do not replace this review of meaning.

1. **Specification.** Compare the sentences of the brief with the draft IDs, and link each screen, state, action and acceptance criterion in `screen-spec.md`. Put an independent rule in its own file under `specs/` and refer to that file from the graph and bindings. The source of that requirement can also be this file, so that unrelated edits of the shared brief do not affect it. For example, write an approved retry policy in `specs/retry.md` and link it to `ACT-CARDS-RETRY` and its requirements and criteria. If you need a new requirement ID, record its basis and the approved scope. Keep existing IDs, types and links.
2. **Code.** Link the rule modules of the real app to code nodes. `authorities.intent` points to the preserved `brief.md`, and `authorities.implementation` to **`app/` files that you actually read**. Do not register a guess before the file exists or was read. A change of a shared implementation file can mark every node as affected, so express the path of each rule with its own code evidence and `depends-on`.
3. **Tests.** Write `tests/*.test.cjs` that check real behavior. In `test-mapping.json`, map every test ID of the graph to a real test file, and register each file as local evidence of its test node. Express the propagation from specification to implementation to test with allowed dependencies, for example `depends-on` from requirement → code → test. Keep relations of meaning apart from version dependencies.
4. **Results.** Keep test sources and results as separate evidence. Read the TAP files and receipts in `evidence/promotion-receipts/` and the `logs/` that the finish step left, and note what was really checked and its limits. `logs/tests.json` has the real run and isolation result of each file. `logs/acceptance.json` has the hashes of accepted inputs and outputs and the receipt references. A TAP file name is the first 16 characters of the SHA-256 of the exact project-relative test path in UTF-8, plus `.tap`. The `source` of a test node points to that TAP file. Its evidence points to its own mapping file and that TAP, and an acceptance criterion links only the evidence of its related files. TAP, standard error, hashes, commands and exit codes of affected tests go to the receipt of `affected_tests.py --run` below. A pass on a DOM stand-in does not prove browser, keyboard or layout behavior.
5. **Declarations.** For a user interface, declare the selection record in `bindings.json` as `design_directions.selection`, with its path relative to the project, and the [design review](design-review.md) as `design_review`. If the graph has states, write their names with `tools/app_states.py --graph graph.json --out app/state.js`, import `AppState` from that file, and declare both: `"app_state_ssot": {"exports": [{"path": "app/state.js"}], "consumers": [{"path": "app/main.js", "export": "app/state.js"}]}`.
6. **Status.** Read the evidence of each file, the strict-local relationship check and the local-only freshness report, and record the status. A draft is `planned` or `unverified`; a prepared one is `prepared`; a failure keeps its reason. `accepted` covers only what passed the real local tests and the content and relationship checks. Leave checks that did not run as not run. `unknown` or an invented pass message is not evidence. Figma is `not_requested`.

Project tests run in a read-only sandbox (`codex sandbox`, else `sandbox-exec` on macOS or `bwrap` on Linux) and the Node permission model, without reads outside the project, file writes, network, child processes or workers. Test file input and output with an in-memory stand-in. An isolation probe must pass before the run. If isolation is not supported, report the run as blocked; there is no automatic rerun without isolation. Browser and Figma checks need their own runs and evidence.

## 5. Plan and run affected tests from a baseline

Set the **baseline of the current review chain** of the project that the user chose. For a new output it is `$PREPARED_OUT/admission/manifest-001.json`. For an existing project, set `MANIFEST_PATH` to the manifest that the user chose. Do not assume that it is current or approved: check it with `check_project.py`, and see whether the chain continues after it. Do not erase a stale history with a new `--init`.

```sh
python3 -B tools/check_project.py "$MANIFEST_PATH" --previous-graph "$PREVIOUS_GRAPH" --out "$INSPECTION_OUT"
python3 -B tools/affected_tests.py "$MANIFEST_PATH" --project "$PROJECT_ROOT" --mapping "$TEST_MAPPING" --out "$PLAN_OUT"
python3 -B tools/affected_tests.py "$MANIFEST_PATH" --project "$PROJECT_ROOT" --mapping "$TEST_MAPPING" --out "$TEST_RUN_OUT" --run
```

These commands show the procedure and promise no success. If there is no mapping file, write it first from the real graph and test files of step 4. The form is below; the test IDs must match the real graph exactly.

```json
{
  "version": 1,
  "tests": {
    "TEST-CARDS-FLOW": ["tests/flow.test.cjs"],
    "TEST-CARDS-RETRY": ["tests/retry.test.cjs"]
  },
  "inputs": ["tests/harness.cjs"]
}
```

These IDs and files are only a format example. Register extra pinned files that tests read, such as shared modules, in `inputs` with real paths. An import that is not declared is outside the drift check.

The plan alone writes `plan.json` and runs no test. Read `scope`, `fallback`, `global_change`, the reasons and paths of the impact, `selected_tests`, the excluded list and the files really selected. If any branch of a change path does not reach a test, or the paths do not cover it, the plan widens to the whole mapping. A change of the shared source, brief or bindings, and `--all`, also select the whole mapping. Paths are declared candidates and do not guarantee completeness. Tell IDs that run only because of a shared test file, and IDs of a partial file run, apart.

`--run` runs the Node tests **for each selected file** and leaves TAP and standard error per file and a run log in `node-tests/`, plus a top-level `receipt.json`. Read the result, isolation check, command, hash and exit code per file, run errors, input hashes before and after, and `drift`. Find each piece of evidence relative to `receipt_directory`. Drift or a failure is not a pass. For an error before the run, report the real output, such as `error.json`, and the exit code; a missing receipt is not success. If nothing changed and no file is selected, the plan can be valid, but it is no new test pass.

## 6. Pin the receipt and continue the review chain

Keep the acceptance record of the generation and the receipt of affected tests as separate runs. In the real review evidence, record the chosen baseline, changed IDs, rule specification, changed files, reasons for selection and exclusion, the result of each file, the receipt path and SHA-256, and what is unverified, such as the browser. Link the new evidence in the graph and bindings, and only **then** save the last `ssot.py check OLD_MANIFEST`. Make the review JSON from its `review_target_sha256` and exact `review_affected_ids`, the `manifest_sha256` of the old manifest, and the SHA-256 of the review evidence bytes.

Follow the [review JSON contract](graph-contract.md#reviewed-resumption): run `snapshot --previous OLD_MANIFEST --review REVIEW_JSON --out NEW_MANIFEST`, then check the new manifest. Keep the manifests of a chain in one folder. Do not change the receipt, review evidence or review JSON afterward; if they change, review the new state. A test receipt does not update the graph status, clear stale or approve a review.

## Open a reviewed app again

Give `tools/serve_ideas.py` the same catalog, draft name, graph, brief and output path, and add `--open-reviewed` with `admission/manifest-NNN.json` of that project. The page checks the approval record made from the same draft, the file hashes and the manifest lineage. **`완성된 앱 열기`** (Open finished app) opens a separate loopback address without a control API. The preview ends when you stop the server. If the brief changed or evidence is old, do the change review of that project first.

After a recoverable contract error or a real test failure in a new draft, the generator can make one repair attempt. It keeps the log of each attempt and records only a passing test receipt for approval. A changed input pin or a failed isolation check stays a partial failure. When a declaration or the design review is missing or wrong, `--finish` names it, keeps the refused records in `logs/attempt-N`, and can run again on the same output after you correct it. When the computer stopped the check, for example a full disk, a missing or old Node, or no sandbox, repair that and run `--finish` again on the same output.

When you bind a new version of a test evidence file after a review, only the nodes of that evidence and their declared dependents need another review, if both manifests have the same policy hash and the authorities and policy did not change. If the baseline cannot prove an equal policy, as in the older format, or the whole brief or an authority changed, the scope widens.
