# Formal checks for live changes and recovery

Three TLA+ models and one Lean proof back these criteria of the [live sync specification](../spec.md):

- `AC-LIVE-10`: keep a web file that was saved after an interruption between the graph and the web. A new journal identifies the previous web state by its hash. An older journal uses `web.before.mjs` in the same folder.
- `AC-LIVE-11`: allow automatic apply only when a verified native change cursor matches the batch being watched.
- `AC-LIVE-12`: restore `applied: true` in the report after an interruption only when a record proves that the original import accepted the graph.

## Run the checks

You need Java 11 or later and `tla2tools.jar` from [TLA+ Tools v1.7.4](https://github.com/tlaplus/tlaplus/releases/tag/v1.7.4). The verifier checks the SHA-256 of the JAR and, in a temporary folder, runs the normal settings of the three models and the settings with a guard removed. It checks the exit code and invariant name of each counterexample. Pass `--java` if Java is in another location. To check the proof of the pure rules too, pass the `lean` executable of [Lean 4.36.0](https://github.com/leanprover/lean4/releases/tag/v4.36.0).

```sh
python3 -B specs/live-change-sync/formal/verify.py --jar PATH_TO/tla2tools.jar
python3 -B specs/live-change-sync/formal/verify.py --jar PATH_TO/tla2tools.jar --lean PATH_TO/lean
python3 -B tools/test_env.py python3 -B -m unittest \
  tests.test_graph_recovery tests.test_graph_recovery_race \
  tests.test_graph_recovery_missing tests.test_graph_sync \
  tests.test_figma_live_projection tests.test_figma_control \
  tests.test_live_recovery_roundtrip \
  tests.test_asset_publish_race
node --test tests/test_workspace_changes.cjs
```

The normal settings have 35,457 distinct states for web recovery, 2,081 for the read cursor and 62 for report recovery. Twelve counterexamples each broke the expected invariant. In Lean 4.36.0, the three theorems depend on no axioms.

## Web recovery: `ReverseSyncRecovery`

The model has three tokens and two writers that publish once each. A recovery record can run again. `Prepare` writes the graph value and web input to the journal. `WriteGraph` and `WriteWeb` run in order under the same graph lock. `Interrupt` stops between the two steps or after web publishing. An independent editor can replace the file even between the last recovery check and the actual swap.

| Check | Code | Observed condition |
| --- | --- | --- |
| Publishing order and interruption | [`import_values`](../../../tools/graph_sync.py), [`update_graph_values`](../../../tools/graph_design_system.py) | The graph stays canonical. After an interruption the web can lag, and the pairing does not advance. |
| Web file different from the start | [`recover_projection`](../../../tools/graph_sync.py), [test](../../../tests/test_graph_recovery.py) | Even with an old journal for the same graph, keep the new web file and existing record, and report a conflict. |
| Save right after the last comparison | [Conditional publish](../../../tools/conditional_publish.py), [test](../../../tests/test_graph_recovery_race.py) | Keep the displaced file in an owner-only recovery folder and give its path in the error. An edit found before the swap stays in place. |
| Stale input just before preparing or publishing | [Test](../../../tests/test_graph_recovery_missing.py) | If the graph reads differently partway, refuse before creating a recovery journal. If the web file disappears just before publishing, ask to check the new input instead of recovering. |
| Three-way comparison | [`merge_roots`](../../../tools/graph_sync.py), [test](../../../tests/test_graph_sync.py) | 27 combinations of base, local and Figma values are judged as independent change, convergence or conflict. |

`recovery.cfg` checks both rules together. `legacy-recovery.cfg` removes the check of the previous web state and reproduces a `NoStaleRecoveryStart` violation. `unguarded-swap.cfg` checks the previous web state but does not keep the displaced file, and reproduces a `NoRecoveryOverwrite` violation.

## Read cursor: `LiveChangeFence`

The model checks one signed read and one automatic apply decision. It uses two scopes of file, page, generation, session and cursor epoch, native sequence numbers 0 to 2 per scope and watcher journal numbers 1 to 3. The plugin queuing an event, the server storing it and the client confirming it are separate steps.

Read evidence exists only when the samples before and after have the same scope and confirmed cursor. The model also covers evidence received for a scope other than the claim. `Publish` is the moment when the authenticated read is compared with the current journal. The model assumes a batch that passed event mapping and local pairing checks.

It corresponds to the [listener and cursor](../../../figma-bridge/workspace_changes.js), the [samples around a read](../../../figma-bridge/workspace_control.js), [claim checks](../../../tools/figma_control.py), the [change journal](../../../tools/change_journal.py) and the [watcher decision](../../../tools/figma_follow.py).

## Report recovery: `AcceptedReportRecovery`

For one journal, the model checks a prepared, accepted, changed and missing report. `CommitGraph` includes accepting an unchanged CAS. `RecordAcceptance` records the acceptance of the original task inside the lock. If another writer reaches the same graph after an interruption, that record does not appear.

A journal without an acceptance record recovers only the web file, when the graph hash and web preconditions match. Promoting a report first checks the prepared and accepted evidence of the original bytes. It publishes the report conditionally after the web recovery succeeds. Report races and retries are checked at the file replacement boundary. For conflicts at the boundary itself, keeping the displaced bytes is left to the shared conditional publish model of `ReverseSyncRecovery` and its real tests.

It corresponds to the [canonical graph CAS](../../../tools/graph_design_system.py), the [acceptance record and report recovery](../../../tools/graph_sync.py) and [conditional publish](../../../tools/conditional_publish.py). `import_report_sha256` is the hash of the prepared report. `accepted_import_sha256` binds the hash of the accepted report to the apply information and report path of the journal.

## Removed guards

| Normal setting | Removed guard | Expected violation |
| --- | --- | --- |
| `live-fence.cfg` | Stable read sample | `StableSample` |
| `live-fence.cfg` | Compare the received read scope with the signed claim scope | `ScopeMatchesClaim` |
| `live-fence.cfg` | Compare the current scope with the journal batch | `CurrentBatchAtApply` |
| `live-fence.cfg` | Compare the authenticated read with the server's native cursor | `MatchingSourceAtApply` |
| `report-recovery.cfg` | Record graph acceptance before the first web publish | `AcceptanceBeforeOriginalWeb` |
| `report-recovery.cfg` | Original task acceptance needed to promote a report | `OnlyAcceptedReport` |
| `report-recovery.cfg` | Check the bytes of the authoritative report before web recovery | `CheckedReportBeforeRecoveryWeb` |
| `report-recovery.cfg` | Compare the existing file just before publishing the report | `KeepChangedReport` |
| `report-recovery.cfg` | Check the web result before promoting the report | `VerifiedBeforePromotion` |
| `report-recovery.cfg` | Do not rewrite a file equal to an accepted report | `IdempotentPromotion` |

## Pure rules: `RecoveryRule.lean`

For any hash type with decidable equality, the proof covers three rules. A different graph keeps the current value. An unknown web value keeps the current value. A retry with the same input gives the same result. The proof assumes that its input is what was observed in the files.

## Limits

- The finite TLC models and the pure Lean functions do not prove real file I/O, every way to stop or progress.
- Editor saves that replace a path atomically are reproduced in real tests. Editors that keep writing through an open file descriptor, durability on power loss and the native Figma runtime need separate observation.
- An authenticated plugin and read evidence do not prove who changed something in Figma. A change after the last journal lookup, or one that has not reached the listener, may be missing from the sample. Figma and local file publishing are not one transaction.
- Hashes are assumed to tell different bytes apart. A forged journal, and outside writes to the output folder managed by the original apply task, are out of scope.
- An accepted report is evidence of a local graph apply. It gives no permission to change Figma and records no effect there.

## When the code changes

If `import_values`, `recover_projection`, `recover_web_module`, conditional publish, the signed read cursor or an acceptance criterion in the graph changes, compare the samples, locks and interruption points of the models with the code again. Record the expected counterexamples, the normal settings and the results of the named real tests together. To view states and order as a diagram, use `/statechart` from pstack. To use these models in another repository, first fill in the templates of the [Verify Change Invariants skill](../../../skills/verify-change-invariants/SKILL.md) with its states and file contract.
